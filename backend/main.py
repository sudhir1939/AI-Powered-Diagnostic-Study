import logging
import json
import os
import tempfile
from pathlib import Path
from fastapi import (
    FastAPI,
    UploadFile,
    File,
    Form,
    Depends,
    Header,
    HTTPException,
    Request,
)
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from backend.auth import (
    InvalidAccessToken,
    create_access_token,
    hash_password,
    read_access_token,
    verify_password,
)
from backend.database import (
    init_db,
    SessionLocal,
    User,
    Document,
    Topic,
    QuizAttempt,
    RevisionPlan,
)
from backend.ingestion import extract_chunks_with_metadata
from backend.rag_engine import (
    GeminiGenerationError,
    index_chunks,
    generate_grounded_chat,
)
from backend.diagnostic import (
    extract_syllabus_and_weightage,
    generate_diagnostic_quiz,
    classify_topic_gap,
    generate_gap_reason,
    build_adaptive_plan,
)

init_db()
app = FastAPI(title="GapFinder AI API")
logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 4 * 1024 * 1024
allowed_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "FRONTEND_URL",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(GeminiGenerationError)
async def handle_gemini_generation_error(request: Request, exc: GeminiGenerationError):
    logger.warning("Gemini generation failed for %s: %s", request.url.path, exc)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    scheme, separator, token = (authorization or "").partition(" ")
    if not separator or scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="A valid login is required.")

    try:
        user_id = read_access_token(token)
    except InvalidAccessToken as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="The account for this token no longer exists.")
    return user


def ensure_user_access(requested_user_id: int, current_user: User):
    if requested_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="You cannot access another student's data.")


@app.get("/health")
def health():
    return {"status": "ok"}


class LoginReq(BaseModel):
    email: str
    password: str


class RegisterReq(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class QuizSubmitReq(BaseModel):
    user_id: int
    topic_id: int
    topic_name: str
    answers: list[dict]


class PlanReq(BaseModel):
    user_id: int
    days: int = Field(ge=1, le=30)
    hours_per_day: float = Field(ge=0.5, le=12)


class ChatReq(BaseModel):
    user_id: int
    topic_name: str
    question: str


@app.post("/login")
def login(req: LoginReq, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(req.password, user.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.password.startswith("pbkdf2_sha256$"):
        user.password = hash_password(req.password)
        db.commit()
    return {
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "access_token": create_access_token(user.id),
    }


@app.post("/register")
def register(req: RegisterReq, db: Session = Depends(get_db)):
    email = req.email.strip().lower()
    name = req.name.strip()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if not name:
        raise HTTPException(status_code=422, detail="Enter your name.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(email=email, password=hash_password(req.password), name=name)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "access_token": create_access_token(user.id),
    }


@app.post("/upload")
async def upload_document(
    user_id: int = Form(...),
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    filename = file.filename or "uploaded-material.txt"
    suffix = Path(filename).suffix
    if suffix.lower() not in {".pdf", ".txt"}:
        raise HTTPException(status_code=415, detail="Upload a PDF or TXT file.")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Files must be 4 MB or smaller on this deployment.",
        )

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
            temp_path = temp_file.name
            temp_file.write(content)
        chunks = extract_chunks_with_metadata(temp_path, filename, doc_type)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)

    count = index_chunks(user_id, chunks, db=db)
    db.add(Document(user_id=user_id, filename=filename, doc_type=doc_type))
    db.commit()
    return {"filename": filename, "doc_type": doc_type, "chunks_indexed": count}


@app.post("/build-topic-map/{user_id}")
def build_topic_map(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    topics_data = extract_syllabus_and_weightage(user_id, db=db)
    if not topics_data:
        raise HTTPException(status_code=400, detail="Upload a syllabus first.")

    db.query(Topic).filter(Topic.user_id == user_id).delete()
    saved = []
    for t in topics_data:
        obj = Topic(
            user_id=user_id,
            name=t["name"],
            subtopics=", ".join(t.get("subtopics", [])),
            past_paper_frequency=t.get("past_paper_frequency", 0),
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        saved.append({
            "id": obj.id,
            "name": obj.name,
            "subtopics": obj.subtopics,
            "past_paper_frequency": obj.past_paper_frequency,
        })
    return {"topics": saved}


@app.get("/topics/{user_id}")
def get_topics(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    topics = db.query(Topic).filter(Topic.user_id == user_id).all()
    return [
        {"id": t.id, "name": t.name, "subtopics": t.subtopics, "past_paper_frequency": t.past_paper_frequency}
        for t in topics
    ]


@app.get("/quiz/{user_id}/{topic_id}")
def get_quiz(
    user_id: int,
    topic_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    topic = db.query(Topic).filter(Topic.id == topic_id, Topic.user_id == user_id).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    questions = generate_diagnostic_quiz(
        user_id,
        topic.name,
        num_questions=3,
        db=db,
    )
    return {"topic_id": topic.id, "topic_name": topic.name, "questions": questions}


@app.post("/quiz/submit")
def submit_quiz(
    req: QuizSubmitReq,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(req.user_id, current_user)
    correct = 0
    feedback = []
    missed = []

    for item in req.answers:
        is_right = item["selected"] == item["correct_answer"]
        if is_right:
            correct += 1
        else:
            missed.append(item["question"])
        feedback.append({
            "question": item["question"],
            "selected": item["selected"],
            "correct_answer": item["correct_answer"],
            "is_correct": is_right,
            "explanation": item["explanation"],
            "citation": item["citation"],
        })

    total = len(req.answers)
    acc = (correct / total) if total > 0 else 0.0

    attempt = QuizAttempt(
        user_id=req.user_id,
        topic_id=req.topic_id,
        topic_name=req.topic_name,
        correct=correct,
        total=total,
        accuracy=round(acc * 100, 1),
        missed_details=json.dumps(missed),
    )
    db.add(attempt)
    db.commit()
    updated_plan = _refresh_saved_revision_plan(db, req.user_id)
    return {
        "score": f"{correct}/{total}",
        "accuracy": round(acc * 100, 1),
        "feedback": feedback,
        "updated_plan": updated_plan,
    }


@app.get("/gap-report/{user_id}")
def get_gap_report(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    return {"gap_report": _build_gap_report(db, user_id)}


def _build_gap_report(db: Session, user_id: int) -> list[dict]:
    topics = db.query(Topic).filter(Topic.user_id == user_id).all()
    report = []

    for t in topics:
        latest = (
            db.query(QuizAttempt)
            .filter(QuizAttempt.user_id == user_id, QuizAttempt.topic_id == t.id)
            .order_by(QuizAttempt.created_at.desc())
            .first()
        )
        correct = latest.correct if latest else 0
        total = latest.total if latest else 0
        missed = json.loads(latest.missed_details) if latest else []

        metrics = classify_topic_gap(correct, total, t.past_paper_frequency)
        reason = generate_gap_reason(t.name, correct, total, missed)

        report.append({
            "topic_id": t.id,
            "topic_name": t.name,
            "past_paper_frequency": t.past_paper_frequency,
            **metrics,
            "reason": reason,
        })

    report.sort(key=lambda x: x["priority_score"], reverse=True)
    return report


def _refresh_saved_revision_plan(db: Session, user_id: int):
    saved_plan = (
        db.query(RevisionPlan)
        .filter(RevisionPlan.user_id == user_id)
        .order_by(RevisionPlan.created_at.desc(), RevisionPlan.id.desc())
        .first()
    )
    if not saved_plan:
        return None

    gap_data = _build_gap_report(db, user_id)
    plan = build_adaptive_plan(gap_data, saved_plan.days, saved_plan.hours_per_day)
    saved_plan.plan_json = json.dumps(plan)
    db.commit()
    return plan


@app.get("/revision-plan/{user_id}")
def get_revision_plan(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    return {"plan": _refresh_saved_revision_plan(db, user_id)}

@app.post("/revision-plan")
def create_revision_plan(
    req: PlanReq,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(req.user_id, current_user)
    gap_data = _build_gap_report(db, req.user_id)
    plan = build_adaptive_plan(gap_data, req.days, req.hours_per_day)

    saved_plan = (
        db.query(RevisionPlan)
        .filter(RevisionPlan.user_id == req.user_id)
        .order_by(RevisionPlan.created_at.desc(), RevisionPlan.id.desc())
        .first()
    )
    if saved_plan:
        saved_plan.days = req.days
        saved_plan.hours_per_day = req.hours_per_day
        saved_plan.plan_json = json.dumps(plan)
    else:
        db.add(RevisionPlan(
            user_id=req.user_id,
            days=req.days,
            hours_per_day=req.hours_per_day,
            plan_json=json.dumps(plan),
        ))
    db.commit()
    return {"plan": plan}


@app.post("/chat")
def grounded_chat(
    req: ChatReq,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(req.user_id, current_user)
    return generate_grounded_chat(
        req.user_id,
        req.topic_name,
        req.question,
        db=db,
    )


@app.get("/progress/{user_id}")
def get_progress(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ensure_user_access(user_id, current_user)
    attempts = (
        db.query(QuizAttempt)
        .filter(QuizAttempt.user_id == user_id)
        .order_by(QuizAttempt.created_at.asc(), QuizAttempt.id.asc())
        .all()
    )
    topic_attempts = {}
    progress = []
    for attempt in attempts:
        attempt_number = topic_attempts.get(attempt.topic_name, 0) + 1
        topic_attempts[attempt.topic_name] = attempt_number
        progress.append({
            "attempt_id": attempt.id,
            "attempt_number": attempt_number,
            "topic": attempt.topic_name,
            "accuracy": attempt.accuracy,
            "score": f"{attempt.correct}/{attempt.total}",
            "timestamp": attempt.created_at.strftime("%Y-%m-%d %H:%M"),
        })
    return progress
