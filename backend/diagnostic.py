from sqlalchemy.orm import Session

from backend.rag_engine import (
    retrieve_context,
    get_all_chunks_by_type,
    generate_json,
)


def extract_syllabus_and_weightage(
    user_id: int,
    db: Session | None = None,
) -> list[dict]:
    syllabus_chunks = get_all_chunks_by_type(user_id, "syllabus", db=db)
    if not syllabus_chunks:
        return []

    past_chunks = get_all_chunks_by_type(user_id, "past_paper", db=db)
    syllabus_text = "\n".join(syllabus_chunks)
    past_paper_text = "\n".join(past_chunks) if past_chunks else "Not provided."
    prompt = f"""
    Extract a structured syllabus topic list from the text below.
    For each topic, count how many individual past-paper questions are most
    relevant to it. Do not count a question more than once.
    Return a JSON list in this format:
    [{{"name": "Topic Name", "subtopics": ["Subtopic 1"], "past_paper_frequency": 0}}]

    Syllabus:
    {syllabus_text}
    Past paper:
    {past_paper_text}
    """
    topics = generate_json(prompt)

    for t in topics:
        t["past_paper_frequency"] = int(t.get("past_paper_frequency", 0))
    return topics


def generate_diagnostic_quiz(
    user_id: int,
    topic_name: str,
    num_questions: int = 3,
    db: Session | None = None,
) -> list[dict]:
    blocks = retrieve_context(
        user_id,
        topic_name,
        doc_type="notes",
        top_k=4,
        db=db,
    )
    if not blocks:
        return []

    context_str = "\n\n".join([f"[Source: {b['citation']}]\n{b['content']}" for b in blocks])
    prompt = f"""
    Create {num_questions} diagnostic multiple-choice questions on "{topic_name}".
    STRICT RULES:
    1. Use ONLY the Context below. No outside knowledge.
    2. Include the exact citation string from [Source: ...] for every question.
    3. Return JSON list:
    [{{
      "question": "...",
      "options": ["A) ...", "B) ...", "C) ...", "D) ..."],
      "correct_answer": "A) ...",
      "explanation": "Why this is right and others are wrong...",
      "citation": "filename, Page X"
    }}]

    Context:
    {context_str}
    """
    return generate_json(prompt)


def classify_topic_gap(correct: int, total: int, exam_frequency: int) -> dict:
    accuracy = (correct / total) if total > 0 else 0.0
    if accuracy < 0.50:
        status, color = "Weak", "red"
    elif accuracy < 0.80:
        status, color = "Medium", "yellow"
    else:
        status, color = "Strong", "green"

    priority_score = round((1.0 - accuracy) * (1 + exam_frequency * 0.25), 2)
    return {
        "accuracy_pct": round(accuracy * 100, 1),
        "status": status,
        "badge_color": color,
        "priority_score": priority_score,
    }


def generate_gap_reason(topic_name: str, correct: int, total: int, missed_questions: list[str]) -> str:
    if total == 0:
        return "Not attempted yet. High priority to establish baseline."
    if not missed_questions:
        return f"Scored {correct}/{total}. Strong conceptual grasp across tested subtopics."

    missed_summary = "; ".join(missed_questions)
    return (
        f"{topic_name}: scored {correct}/{total}. "
        f"Review these missed questions: {missed_summary}"
    )


def build_adaptive_plan(gap_items: list[dict], days: int, hours_per_day: float) -> list[dict]:
    if not 1 <= days <= 30:
        raise ValueError("days must be between 1 and 30")
    if not 0.5 <= hours_per_day <= 12:
        raise ValueError("hours_per_day must be between 0.5 and 12")

    sorted_items = sorted(gap_items, key=lambda x: x["priority_score"], reverse=True)
    daily_minutes = round(hours_per_day * 60)
    if sorted_items:
        weights = [
            max(float(item.get("priority_score", 0)), 0.01)
            for item in sorted_items
        ]
        exact_minutes = [daily_minutes * weight / sum(weights) for weight in weights]
        topic_minutes = [int(minutes) for minutes in exact_minutes]
        remaining_minutes = daily_minutes - sum(topic_minutes)
        remainder_order = sorted(
            range(len(exact_minutes)),
            key=lambda index: exact_minutes[index] - topic_minutes[index],
            reverse=True,
        )
        for index in remainder_order[:remaining_minutes]:
            topic_minutes[index] += 1
    else:
        topic_minutes = []

    plan = []
    for day in range(1, days + 1):
        tasks = []
        for item, minutes in zip(sorted_items, topic_minutes):
            topic_name = item["topic_name"]
            tasks.append(
                f"Spend {minutes} minutes reviewing uploaded notes "
                f"and practicing recall for {topic_name}."
            )
        daily_topic_minutes = {
            item["topic_name"]: minutes
            for item, minutes in zip(sorted_items, topic_minutes)
        }
        if not tasks:
            tasks = ["Upload study materials and build a topic map to get started."]
        plan.append({
            "day": day,
            "focus_topics": [item["topic_name"] for item in sorted_items],
            "hours": round(daily_minutes / 60, 2),
            "topic_minutes": daily_topic_minutes,
            "tasks": tasks,
        })
    return plan
