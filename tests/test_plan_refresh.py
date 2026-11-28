import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, Topic, User
from backend.main import app, get_db
from backend.rag_engine import GeminiGenerationError


class PlanRefreshTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        db = self.session_factory()
        user = User(email="plan-test@example.com", password="test", name="Test")
        db.add(user)
        db.flush()
        db.add_all([
            Topic(
                user_id=user.id,
                name="Algebra",
                subtopics="Equations",
                past_paper_frequency=4,
            ),
            Topic(
                user_id=user.id,
                name="Geometry",
                subtopics="Angles",
                past_paper_frequency=0,
            ),
        ])
        db.commit()
        self.user_id = user.id
        db.close()

        def override_get_db():
            session = self.session_factory()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def test_quiz_improvement_refreshes_saved_plan(self):
        initial_response = self.client.post(
            "/revision-plan",
            json={"user_id": self.user_id, "days": 5, "hours_per_day": 2},
        )
        self.assertEqual(initial_response.status_code, 200)
        initial_plan = initial_response.json()["plan"]

        quiz_response = self.client.post(
            "/quiz/submit",
            json={
                "user_id": self.user_id,
                "topic_id": 1,
                "topic_name": "Algebra",
                "answers": [{
                    "question": "Solve the equation",
                    "selected": "A",
                    "correct_answer": "A",
                    "explanation": "Correct",
                    "citation": "notes.txt, Page 1",
                }],
            },
        )
        self.assertEqual(quiz_response.status_code, 200)
        updated_plan = quiz_response.json()["updated_plan"]
        self.assertNotEqual(
            initial_plan[0]["topic_minutes"],
            updated_plan[0]["topic_minutes"],
        )

        saved_response = self.client.get(f"/revision-plan/{self.user_id}")
        self.assertEqual(saved_response.status_code, 200)
        self.assertEqual(saved_response.json()["plan"], updated_plan)

        progress = self.client.get(f"/progress/{self.user_id}").json()
        self.assertEqual(progress[0]["attempt_number"], 1)

    def test_gemini_failure_returns_service_unavailable(self):
        error = GeminiGenerationError("Gemini is temporarily unavailable.")
        with patch("backend.main.extract_syllabus_and_weightage", side_effect=error):
            topic_map_response = self.client.post(
                f"/build-topic-map/{self.user_id}"
            )
        self.assertEqual(topic_map_response.status_code, 503)
        self.assertIn(
            "temporarily unavailable",
            topic_map_response.json()["detail"],
        )

        with patch("backend.main.generate_grounded_chat", side_effect=error):
            chat_response = self.client.post(
                "/chat",
                json={
                    "user_id": self.user_id,
                    "topic_name": "Algebra",
                    "question": "Explain this topic",
                },
            )
        self.assertEqual(chat_response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
