import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.types import TypeDecorator
from pgvector.sqlalchemy import Vector

from backend.auth import hash_password

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", "storage"))
DATABASE_PATH = STORAGE_DIR / "study_app.db"

if not os.getenv("DATABASE_URL"):
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

VECTOR_DIMENSIONS = 768


@compiles(Vector, "postgresql")
def compile_supabase_vector(type_, _compiler, **_kwargs):
    return f"extensions.vector({type_.dim})"


DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL:
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
    elif DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    elif DATABASE_URL.startswith("postgresql+psycopg2://"):
        DATABASE_URL = DATABASE_URL.replace(
            "postgresql+psycopg2://", "postgresql+psycopg://", 1
        )
else:
    DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"


class EmbeddingVector(TypeDecorator):
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(VECTOR_DIMENSIONS))
        return dialect.type_descriptor(JSON())


engine_options = {"pool_pre_ping": True}
connect_args = {}
if DATABASE_URL.startswith("sqlite:"):
    connect_args["check_same_thread"] = False
else:
    if DATABASE_URL.startswith("postgresql+psycopg://"):
        connect_args["prepare_threshold"] = None
    engine_options.update(pool_size=1, max_overflow=0, pool_recycle=300)

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    **engine_options,
)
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


class MaterialChunk(Base):
    __tablename__ = "material_chunks"
    __table_args__ = (
        Index("ix_material_chunks_user_doc_type", "user_id", "doc_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    content = Column(Text, nullable=False)
    doc_type = Column(String, nullable=False)
    source_filename = Column(String, nullable=False)
    page_number = Column(Integer, nullable=False)
    embedding = Column(EmbeddingVector(), nullable=False)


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
    try:
        if not db.query(User).filter(User.email == "student@demo.com").first():
            db.add(User(
                email="student@demo.com",
                password=hash_password("demo123"),
                name="Demo Student",
            ))
            db.commit()
    finally:
        db.close()
