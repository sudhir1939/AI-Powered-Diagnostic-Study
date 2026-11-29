import unittest
from unittest.mock import patch
from unittest.mock import sentinel

from backend.diagnostic import (
    build_adaptive_plan,
    extract_syllabus_and_weightage,
    generate_gap_reason,
)
from backend.rag_engine import (
    FALLBACK_MODELS,
    GeminiGenerationError,
    _generate_with_fallback,
)
import requests


class AdaptivePlanTests(unittest.TestCase):
    def test_plan_respects_daily_time_and_prioritizes_highest_gap(self):
        gap_items = [
            {"topic_name": "Optics", "priority_score": 1.0},
            {"topic_name": "Thermodynamics", "priority_score": 3.0},
        ]

        plan = build_adaptive_plan(gap_items, days=5, hours_per_day=2)

        self.assertEqual(len(plan), 5)
        for day in plan:
            self.assertEqual(day["hours"], 2)
            self.assertEqual(sum(day["topic_minutes"].values()), 120)
            self.assertEqual(day["focus_topics"][0], "Thermodynamics")
            self.assertGreater(
                day["topic_minutes"]["Thermodynamics"],
                day["topic_minutes"]["Optics"],
            )

    def test_plan_without_topics_still_has_requested_days_and_time(self):
        plan = build_adaptive_plan([], days=2, hours_per_day=1.5)

        self.assertEqual(len(plan), 2)
        self.assertTrue(all(day["hours"] == 1.5 for day in plan))
        self.assertTrue(all(day["focus_topics"] == [] for day in plan))
        self.assertTrue(all(day["topic_minutes"] == {} for day in plan))

    def test_gap_reason_reports_missed_questions(self):
        reason = generate_gap_reason(
            "Optics",
            correct=1,
            total=3,
            missed_questions=["Question 1", "Question 2"],
        )

        self.assertIn("1/3", reason)
        self.assertIn("Question 1", reason)
        self.assertIn("Question 2", reason)

    def test_generation_timeout_uses_next_model(self):
        response = object()
        with patch(
            "backend.rag_engine.client.models.generate_content",
            side_effect=[requests.exceptions.ReadTimeout("timed out"), response],
        ) as generate_content:
            result = _generate_with_fallback("test prompt")

        self.assertIs(result, response)
        self.assertEqual(generate_content.call_count, 2)
        self.assertEqual(
            generate_content.call_args_list[1].kwargs["model"],
            FALLBACK_MODELS[1],
        )

    def test_exhausted_model_fallback_has_clear_error(self):
        with patch(
            "backend.rag_engine.client.models.generate_content",
            side_effect=requests.exceptions.ReadTimeout("timed out"),
        ):
            with self.assertRaises(GeminiGenerationError):
                _generate_with_fallback("test prompt")

    def test_topic_map_uses_one_generation_for_syllabus_and_paper(self):
        response = [{
            "name": "Optics",
            "subtopics": ["Interference"],
            "past_paper_frequency": 2,
        }]
        with patch(
            "backend.diagnostic.get_all_chunks_by_type",
            side_effect=[["Syllabus content"], ["Past paper content"]],
        ), patch("backend.diagnostic.generate_json", return_value=response) as generate:
            topics = extract_syllabus_and_weightage(user_id=1)

        self.assertEqual(generate.call_count, 1)
        self.assertEqual(topics[0]["past_paper_frequency"], 2)
        self.assertIn("Syllabus content", generate.call_args.args[0])
        self.assertIn("Past paper content", generate.call_args.args[0])

    def test_topic_map_reuses_the_request_database_session(self):
        with patch(
            "backend.diagnostic.get_all_chunks_by_type",
            side_effect=[["Syllabus content"], ["Past paper content"]],
        ) as get_chunks, patch("backend.diagnostic.generate_json", return_value=[]):
            extract_syllabus_and_weightage(user_id=1, db=sentinel.request_db)

        self.assertEqual(get_chunks.call_count, 2)
        self.assertTrue(all(
            call.kwargs["db"] is sentinel.request_db
            for call in get_chunks.call_args_list
        ))


if __name__ == "__main__":
    unittest.main()
