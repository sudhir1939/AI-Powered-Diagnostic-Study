import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.auth import hash_password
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
        user = User(
            email="plan-test@example.com",
            password=hash_password("test-password"),
            name="Test",
        )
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
        login_response = self.client.post(
            "/login",
            json={"email": "plan-test@example.com", "password": "test-password"},
        )
        self.assertEqual(login_response.status_code, 200)
        self.headers = {
            "Authorization": f"Bearer {login_response.json()['access_token']}"
        }

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()

    def test_quiz_improvement_refreshes_saved_plan(self):
        initial_response = self.client.post(
            "/revision-plan",
            json={"user_id": self.user_id, "days": 5, "hours_per_day": 2},
            headers=self.headers,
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
            headers=self.headers,
        )
        self.assertEqual(quiz_response.status_code, 200)
        updated_plan = quiz_response.json()["updated_plan"]
        self.assertNotEqual(
            initial_plan[0]["topic_minutes"],
            updated_plan[0]["topic_minutes"],
        )

        saved_response = self.client.get(
            f"/revision-plan/{self.user_id}",
            headers=self.headers,
        )
        self.assertEqual(saved_response.status_code, 200)
        self.assertEqual(saved_response.json()["plan"], updated_plan)

        progress = self.client.get(
            f"/progress/{self.user_id}",
            headers=self.headers,
        ).json()
        self.assertEqual(progress[0]["attempt_number"], 1)

    def test_gemini_failure_returns_service_unavailable(self):
        error = GeminiGenerationError("Gemini is temporarily unavailable.")
        with patch("backend.main.extract_syllabus_and_weightage", side_effect=error):
            topic_map_response = self.client.post(
                f"/build-topic-map/{self.user_id}",
                headers=self.headers,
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
                headers=self.headers,
            )
        self.assertEqual(chat_response.status_code, 503)

    def test_user_cannot_access_another_students_records(self):
        db = self.session_factory()
        other_user = User(
            email="another-student@example.com",
            password=hash_password("another-password"),
            name="Another Student",
        )
        db.add(other_user)
        db.commit()
        other_user_id = other_user.id
        db.close()

        response = self.client.get(
            f"/topics/{other_user_id}",
            headers=self.headers,
        )

        self.assertEqual(response.status_code, 403)

    def test_student_data_routes_reject_missing_access_token(self):
        response = self.client.get(f"/topics/{self.user_id}")

        self.assertEqual(response.status_code, 401)

    def test_registration_hashes_password_and_returns_a_working_token(self):
        response = self.client.post(
            "/register",
            json={
                "name": "New Student",
                "email": " NEW-STUDENT@example.com ",
                "password": "secure-password",
            },
        )

        self.assertEqual(response.status_code, 200)
        session = response.json()
        self.assertEqual(session["email"], "new-student@example.com")
        self.assertTrue(session["access_token"])

        db = self.session_factory()
        registered = db.query(User).filter_by(email=session["email"]).one()
        self.assertTrue(registered.password.startswith("pbkdf2_sha256$"))
        self.assertNotEqual(registered.password, "secure-password")
        db.close()

        topics_response = self.client.get(
            f"/topics/{session['user_id']}",
            headers={"Authorization": f"Bearer {session['access_token']}"},
        )
        self.assertEqual(topics_response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
