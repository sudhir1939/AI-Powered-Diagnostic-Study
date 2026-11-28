import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine, Column, Integer, String, Float, Text, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", "storage"))
UPLOADS_DIR = STORAGE_DIR / "uploads"
CHROMA_DIR = STORAGE_DIR / "chroma_db"
DATABASE_PATH = STORAGE_DIR / "study_app.db"

os.makedirs(UPLOADS_DIR, exist_ok=True)
os.makedirs(CHROMA_DIR, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL is None:
    DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite:") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    password = Column(String)
    name = Column(String)


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    filename = Column(String)
    doc_type = Column(String)  # syllabus | notes | past_paper
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Topic(Base):
    __tablename__ = "topics"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    name = Column(String)
    subtopics = Column(Text)  # comma-separated
    past_paper_frequency = Column(Integer, default=0)


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    topic_id = Column(Integer, ForeignKey("topics.id"))
    topic_name = Column(String)
    correct = Column(Integer)
    total = Column(Integer)
    accuracy = Column(Float)
    missed_details = Column(Text)  # JSON string of wrong answers
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class RevisionPlan(Base):
    __tablename__ = "revision_plans"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    days = Column(Integer)
    hours_per_day = Column(Float)
    plan_json = Column(Text)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_db():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    if not db.query(User).filter(User.email == "student@demo.com").first():
        db.add(User(email="student@demo.com", password="demo123", name="Demo Student"))
        db.commit()
    db.close()
