import logging
import json
from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from backend.database import (
    UPLOADS_DIR,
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


@app.get("/health")
def health():
    return {"status": "ok"}


class LoginReq(BaseModel):
    email: str
    password: str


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
    user = db.query(User).filter(User.email == req.email, User.password == req.password).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return {"user_id": user.id, "name": user.name, "email": user.email}


@app.post("/upload")
async def upload_document(
    user_id: int = Form(...),
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    save_path = UPLOADS_DIR / f"{user_id}_{file.filename}"
    with open(save_path, "wb") as f:
        f.write(await file.read())

    chunks = extract_chunks_with_metadata(str(save_path), file.filename, doc_type)
    count = index_chunks(user_id, chunks)

    db.add(Document(user_id=user_id, filename=file.filename, doc_type=doc_type))
    db.commit()
    return {"filename": file.filename, "doc_type": doc_type, "chunks_indexed": count}


@app.post("/build-topic-map/{user_id}")
def build_topic_map(user_id: int, db: Session = Depends(get_db)):
    topics_data = extract_syllabus_and_weightage(user_id)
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
def get_topics(user_id: int, db: Session = Depends(get_db)):
    topics = db.query(Topic).filter(Topic.user_id == user_id).all()
    return [
        {"id": t.id, "name": t.name, "subtopics": t.subtopics, "past_paper_frequency": t.past_paper_frequency}
        for t in topics
    ]


@app.get("/quiz/{user_id}/{topic_id}")
def get_quiz(user_id: int, topic_id: int, db: Session = Depends(get_db)):
    topic = db.query(Topic).filter(Topic.id == topic_id, Topic.user_id == user_id).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    questions = generate_diagnostic_quiz(user_id, topic.name, num_questions=3)
    return {"topic_id": topic.id, "topic_name": topic.name, "questions": questions}


@app.post("/quiz/submit")
def submit_quiz(req: QuizSubmitReq, db: Session = Depends(get_db)):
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
def get_gap_report(user_id: int, db: Session = Depends(get_db)):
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
    return {"gap_report": report}


def _refresh_saved_revision_plan(db: Session, user_id: int):
    saved_plan = (
        db.query(RevisionPlan)
        .filter(RevisionPlan.user_id == user_id)
        .order_by(RevisionPlan.created_at.desc(), RevisionPlan.id.desc())
        .first()
    )
    if not saved_plan:
        return None

    gap_data = get_gap_report(user_id, db)["gap_report"]
    plan = build_adaptive_plan(gap_data, saved_plan.days, saved_plan.hours_per_day)
    saved_plan.plan_json = json.dumps(plan)
    db.commit()
    return plan


@app.get("/revision-plan/{user_id}")
def get_revision_plan(user_id: int, db: Session = Depends(get_db)):
    return {"plan": _refresh_saved_revision_plan(db, user_id)}


@app.post("/revision-plan")
def create_revision_plan(req: PlanReq, db: Session = Depends(get_db)):
    gap_data = get_gap_report(req.user_id, db)["gap_report"]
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
def grounded_chat(req: ChatReq):
    return generate_grounded_chat(req.user_id, req.topic_name, req.question)


@app.get("/progress/{user_id}")
def get_progress(user_id: int, db: Session = Depends(get_db)):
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
