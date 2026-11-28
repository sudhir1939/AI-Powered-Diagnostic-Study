import os
import requests
import pandas as pd
import streamlit as st

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
if not API.startswith(("http://", "https://")):
    API = f"http://{API}"

st.set_page_config(page_title="GapFinder AI", page_icon="🩺", layout="wide")

if "user" not in st.session_state:
    st.session_state.user = None

if not st.session_state.user:
    st.title("🩺 GapFinder AI — Study Doctor")
    st.caption("Diagnose what you don't know using grounded RAG over your own study material.")
    with st.form("login_form"):
        email = st.text_input("Email", value="student@demo.com")
        password = st.text_input("Password", value="demo123", type="password")
        if st.form_submit_button("Login"):
            res = requests.post(f"{API}/login", json={"email": email, "password": password})
            if res.status_code == 200:
                st.session_state.user = res.json()
                st.rerun()
            else:
                st.error("Invalid credentials")
    st.stop()

user = st.session_state.user
uid = user["user_id"]

st.sidebar.title(f"👋 {user['name']}")
if st.sidebar.button("Logout"):
    st.session_state.user = None
    st.rerun()

tabs = st.tabs([
    "1. Upload & Topic Map",
    "2. Diagnostic Quiz",
    "3. Gap Report (Core)",
    "4. Adaptive Plan",
    "5. Explain Topic (RAG Chat)",
    "6. Progress Dashboard",
])

with tabs[0]:
    st.subheader("Upload Course Material")
    doc_type = st.selectbox("Document Category", ["syllabus", "notes", "past_paper"])
    uploaded = st.file_uploader("Upload PDF or TXT", type=["pdf", "txt"])
    if st.button("Upload & Index") and uploaded:
        files = {"file": (uploaded.name, uploaded.getvalue())}
        res = requests.post(f"{API}/upload", data={"user_id": uid, "doc_type": doc_type}, files=files)
        if res.status_code == 200:
            st.success(f"Indexed {res.json()['chunks_indexed']} chunks from {uploaded.name}")
        else:
            st.error(res.text)

    st.divider()
    if st.button("🗺️ Build Syllabus Topic Map & Exam Weightage"):
        with st.spinner("Extracting topics and matching past-paper frequency..."):
            res = requests.post(f"{API}/build-topic-map/{uid}")
            if res.status_code == 200:
                st.success("Topic Map built!")
            else:
                st.error(res.text)

    topics = requests.get(f"{API}/topics/{uid}").json()
    if topics:
        st.dataframe(pd.DataFrame(topics), use_container_width=True)

with tabs[1]:
    st.subheader("Grounded Diagnostic Quiz")
    topics = requests.get(f"{API}/topics/{uid}").json()
    if not topics:
        st.info("Build your Topic Map first in Tab 1.")
    else:
        t_map = {t["name"]: t["id"] for t in topics}
        chosen = st.selectbox("Select Topic to Test", list(t_map.keys()))
        if st.button("Generate Grounded Quiz"):
            with st.spinner("Retrieving study notes & generating cited questions..."):
                response = requests.get(f"{API}/quiz/{uid}/{t_map[chosen]}")
                if response.status_code == 200:
                    st.session_state.active_quiz = response.json()
                else:
                    st.error(
                        f"Quiz generation failed ({response.status_code}): "
                        f"{response.text}"
                    )

        if "active_quiz" in st.session_state and st.session_state.active_quiz["questions"]:
            quiz = st.session_state.active_quiz
            st.markdown(f"### Topic: {quiz['topic_name']}")
            selections = []
            for idx, q in enumerate(quiz["questions"]):
                st.markdown(f"**Q{idx+1}. {q['question']}**")
                st.caption(f"📌 Source: `{q['citation']}`")
                ans = st.radio("Choose answer:", q["options"], key=f"q_{idx}")
                selections.append({**q, "selected": ans})

            if st.button("Submit Quiz"):
                response = requests.post(f"{API}/quiz/submit", json={
                    "user_id": uid,
                    "topic_id": quiz["topic_id"],
                    "topic_name": quiz["topic_name"],
                    "answers": selections,
                })
                if response.status_code == 200:
                    res = response.json()
                    if res["updated_plan"] is not None:
                        st.session_state.plan = res["updated_plan"]
                    st.success(f"Score: {res['score']} ({res['accuracy']}%)")
                    for fb in res["feedback"]:
                        icon = "✅" if fb["is_correct"] else "❌"
                        st.markdown(f"{icon} **{fb['question']}**")
                        st.write(f"Explanation: {fb['explanation']} *(Source: {fb['citation']})*")
                else:
                    st.error(f"Backend error ({response.status_code}): {response.text}")

with tabs[2]:
    st.subheader("🩺 Diagnostic Gap Report")
    if st.button("Refresh Gap Report"):
        st.session_state.gap_report = requests.get(f"{API}/gap-report/{uid}").json()["gap_report"]

    report = st.session_state.get("gap_report", [])
    for item in report:
        badge = {"Weak": "🔴", "Medium": "🟡", "Strong": "🟢"}[item["status"]]
        with st.container(border=True):
            c1, c2, c3 = st.columns([3, 1, 1])
            c1.markdown(f"### {badge} {item['topic_name']} ({item['status']})")
            c2.metric("Accuracy", f"{item['accuracy_pct']}%")
            c3.metric("Priority Score", item["priority_score"])
            st.write(f"**Diagnosis:** {item['reason']}")
            st.caption(f"Past-paper appearances: {item['past_paper_frequency']}")

with tabs[3]:
    st.subheader("📅 Adaptive Revision Plan")
    c1, c2 = st.columns(2)
    days = c1.number_input("Days until exam", min_value=1, max_value=30, value=5)
    hrs = c2.number_input("Hours per day", min_value=0.5, max_value=12.0, value=2.0, step=0.5)
    saved_plan_response = requests.get(f"{API}/revision-plan/{uid}")
    if saved_plan_response.status_code == 200:
        saved_plan = saved_plan_response.json()["plan"]
        if saved_plan is not None:
            st.session_state.plan = saved_plan
    else:
        st.error(f"Backend error ({saved_plan_response.status_code}): {saved_plan_response.text}")

    if st.button("Generate / Update Plan"):
        with st.spinner("Building priority-weighted schedule..."):
            resp = requests.post(f"{API}/revision-plan", json={"user_id": uid, "days": days, "hours_per_day": hrs})
            if resp.status_code == 200:
                st.session_state.plan = resp.json()["plan"]
            else:
                st.error(f"Backend error ({resp.status_code}): {resp.text}")

    for day in st.session_state.get("plan", []):
        with st.expander(f"Day {day['day']} — {', '.join(day['focus_topics'])} ({day['hours']} hrs)", expanded=True):
            topic_minutes = day.get("topic_minutes", {})
            if topic_minutes:
                allocation = " | ".join(
                    f"{topic}: {minutes} min"
                    for topic, minutes in topic_minutes.items()
                )
                st.caption(f"Time split: {allocation}")
            for task in day["tasks"]:
                st.write(f"- {task}")

with tabs[4]:
    st.subheader("💬 Explain This Topic (Strictly Grounded)")
    topics = requests.get(f"{API}/topics/{uid}").json()
    t_names = [t["name"] for t in topics] if topics else ["General"]
    topic_pick = st.selectbox("Topic", t_names, key="chat_topic")
    q_input = st.text_input("Ask a question about your uploaded notes:")
    if st.button("Ask Study Doctor") and q_input:
        response = requests.post(
            f"{API}/chat",
            json={"user_id": uid, "topic_name": topic_pick, "question": q_input},
        )
        if response.status_code == 200:
            res = response.json()
            st.markdown(res["answer"])
            if res["citations"]:
                st.caption("Sources used: " + " | ".join(res["citations"]))
        else:
            st.error(
                f"Study Doctor is unavailable ({response.status_code}): "
                f"{response.text}"
            )

with tabs[5]:
    st.subheader("📈 Progress Across Attempts")
    hist = requests.get(f"{API}/progress/{uid}").json()
    if hist:
        df = pd.DataFrame(hist)
        attempts_by_topic = df.pivot(
            index="attempt_number",
            columns="topic",
            values="accuracy",
        )
        st.line_chart(attempts_by_topic)
        st.dataframe(df, use_container_width=True)
    else:
        st.info("Complete a diagnostic quiz to track progress.")
