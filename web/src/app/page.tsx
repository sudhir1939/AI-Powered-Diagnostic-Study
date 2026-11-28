"use client";

import Link from "next/link";
import {
  type FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";
import { api } from "@/lib/api";
import {
  clearSession,
  getServerSessionSnapshot,
  getSessionSnapshot,
  readUserProfile,
  saveSession,
  subscribeToSession,
} from "@/lib/session";
import type {
  AuthResponse,
  ChatResponse,
  GapReportItem,
  ProgressAttempt,
  Quiz,
  QuizResult,
  RevisionDay,
  Topic,
  UserProfile,
} from "@/lib/types";

type TabKey =
  | "overview"
  | "materials"
  | "quiz"
  | "diagnosis"
  | "plan"
  | "tutor"
  | "progress";

const navigation: { id: TabKey; label: string; icon: string }[] = [
  { id: "overview", label: "Overview", icon: "◫" },
  { id: "materials", label: "Study material", icon: "▤" },
  { id: "quiz", label: "Diagnostic quiz", icon: "✳" },
  { id: "diagnosis", label: "Gap report", icon: "⌁" },
  { id: "plan", label: "Revision plan", icon: "▦" },
  { id: "tutor", label: "Ask your notes", icon: "✦" },
  { id: "progress", label: "Progress", icon: "↗" },
];

function showError(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function statusClass(status: GapReportItem["status"]): string {
  return `status status-${status.toLowerCase()}`;
}

export default function Home() {
  const sessionSnapshot = useSyncExternalStore(
    subscribeToSession,
    getSessionSnapshot,
    getServerSessionSnapshot,
  );
  const user = useMemo(
    () => readUserProfile(sessionSnapshot),
    [sessionSnapshot],
  );
  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("student@demo.com");
  const [password, setPassword] = useState("demo123");
  const [topics, setTopics] = useState<Topic[]>([]);
  const [report, setReport] = useState<GapReportItem[]>([]);
  const [progress, setProgress] = useState<ProgressAttempt[]>([]);
  const [plan, setPlan] = useState<RevisionDay[]>([]);
  const [loadingWorkspace, setLoadingWorkspace] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [documentType, setDocumentType] = useState("syllabus");
  const [quizTopicId, setQuizTopicId] = useState<number | null>(null);
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [quizAnswers, setQuizAnswers] = useState<Record<number, string>>({});
  const [quizResult, setQuizResult] = useState<QuizResult | null>(null);
  const [days, setDays] = useState(5);
  const [hoursPerDay, setHoursPerDay] = useState(2);
  const [chatTopic, setChatTopic] = useState("");
  const [question, setQuestion] = useState("");
  const [chatResponse, setChatResponse] = useState<ChatResponse | null>(null);

  const refreshWorkspace = useCallback(async (profile: UserProfile) => {
    setLoadingWorkspace(true);
    setError("");
    try {
      const [nextTopics, gapResponse, nextProgress, planResponse] =
        await Promise.all([
          api<Topic[]>(`/topics/${profile.user_id}`),
          api<{ gap_report: GapReportItem[] }>(
            `/gap-report/${profile.user_id}`,
          ),
          api<ProgressAttempt[]>(`/progress/${profile.user_id}`),
          api<{ plan: RevisionDay[] | null }>(
            `/revision-plan/${profile.user_id}`,
          ),
        ]);
      setTopics(nextTopics);
      setReport(gapResponse.gap_report);
      setProgress(nextProgress);
      setPlan(planResponse.plan ?? []);
      setQuizTopicId((current) =>
        current && nextTopics.some((topic) => topic.id === current)
          ? current
          : (nextTopics[0]?.id ?? null),
      );
      setChatTopic((current) =>
        current && nextTopics.some((topic) => topic.name === current)
          ? current
          : (nextTopics[0]?.name ?? ""),
      );
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setLoadingWorkspace(false);
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    const timer = window.setTimeout(() => {
      void refreshWorkspace(user);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshWorkspace, user]);

  const averageAccuracy = useMemo(() => {
    if (!progress.length) return 0;
    return Math.round(
      progress.reduce((sum, item) => sum + item.accuracy, 0) / progress.length,
    );
  }, [progress]);

  async function handleAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy("auth");
    setError("");
    try {
      const session = await api<AuthResponse>(
        authMode === "login" ? "/login" : "/register",
        {
          method: "POST",
          body: JSON.stringify(
            authMode === "login"
              ? { email, password }
              : { name, email, password },
          ),
        },
      );
      saveSession(session);
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  function logout() {
    clearSession();
    setTopics([]);
    setReport([]);
    setProgress([]);
    setPlan([]);
    setQuiz(null);
    setQuizResult(null);
    setChatResponse(null);
    setError("");
    setNotice("");
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fileInput = form.elements.namedItem("study-file");
    if (!(fileInput instanceof HTMLInputElement) || !fileInput.files?.[0] || !user) {
      setError("Choose a PDF or TXT file to upload.");
      return;
    }
    const file = fileInput.files[0];
    if (file.size > 4 * 1024 * 1024) {
      setError("Files must be 4 MB or smaller on the free Vercel deployment.");
      return;
    }

    const data = new FormData();
    data.set("user_id", String(user.user_id));
    data.set("doc_type", documentType);
    data.set("file", file);
    setBusy("upload");
    setError("");
    setNotice("");
    try {
      const response = await api<{
        filename: string;
        chunks_indexed: number;
      }>("/upload", { method: "POST", body: data });
      setNotice(
        `Indexed ${response.chunks_indexed} chunks from ${response.filename}.`,
      );
      form.reset();
      await refreshWorkspace(user);
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  async function buildTopicMap() {
    if (!user) return;
    setBusy("topic-map");
    setError("");
    setNotice("");
    try {
      await api(`/build-topic-map/${user.user_id}`, { method: "POST" });
      setNotice("Your topic map is ready.");
      await refreshWorkspace(user);
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  async function generateQuiz() {
    if (!user || quizTopicId === null) return;
    setBusy("quiz");
    setError("");
    setQuizResult(null);
    try {
      const nextQuiz = await api<Quiz>(
        `/quiz/${user.user_id}/${quizTopicId}`,
      );
      setQuiz(nextQuiz);
      setQuizAnswers({});
      if (!nextQuiz.questions.length) {
        setNotice("No matching notes found. Upload notes for this topic first.");
      } else {
        setNotice("");
      }
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  async function submitQuiz() {
    if (!user || !quiz) return;
    if (quiz.questions.some((_, index) => !quizAnswers[index])) {
      setError("Answer every question before submitting.");
      return;
    }

    setBusy("submit-quiz");
    setError("");
    try {
      const result = await api<QuizResult>("/quiz/submit", {
        method: "POST",
        body: JSON.stringify({
          user_id: user.user_id,
          topic_id: quiz.topic_id,
          topic_name: quiz.topic_name,
          answers: quiz.questions.map((item, index) => ({
            ...item,
            selected: quizAnswers[index],
          })),
        }),
      });
      setQuizResult(result);
      if (result.updated_plan) setPlan(result.updated_plan);
      setNotice(`Quiz saved — you scored ${result.score} (${result.accuracy}%).`);
      await refreshWorkspace(user);
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  async function createPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;
    setBusy("plan");
    setError("");
    setNotice("");
    try {
      const response = await api<{ plan: RevisionDay[] }>("/revision-plan", {
        method: "POST",
        body: JSON.stringify({
          user_id: user.user_id,
          days,
          hours_per_day: hoursPerDay,
        }),
      });
      setPlan(response.plan);
      setNotice("Your personalized revision plan has been saved.");
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  async function askTutor(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user || !question.trim()) return;
    setBusy("chat");
    setError("");
    setChatResponse(null);
    try {
      const response = await api<ChatResponse>("/chat", {
        method: "POST",
        body: JSON.stringify({
          user_id: user.user_id,
          topic_name: chatTopic || "General",
          question: question.trim(),
        }),
      });
      setChatResponse(response);
    } catch (requestError) {
      setError(showError(requestError));
    } finally {
      setBusy("");
    }
  }

  if (!user) {
    return (
      <main className="auth-page">
        <div className="auth-story">
          <Link className="brand brand-light" href="/">
            <span className="brand-mark">g</span>
            <span>gapfinder</span>
          </Link>
          <div className="story-copy">
            <div className="eyebrow eyebrow-light">YOUR PERSONAL STUDY DOCTOR</div>
            <h1>Find the gaps.<br />Close them with a plan.</h1>
            <p>
              Turn your own course materials into a clear diagnosis, focused
              practice, and a revision plan that adapts as you improve.
            </p>
            <div className="story-points">
              <span><b>01</b> Upload your course material</span>
              <span><b>02</b> Find your weakest topics</span>
              <span><b>03</b> Study, retest, and improve</span>
            </div>
          </div>
          <div className="story-foot">Grounded in your materials. Built around your time.</div>
        </div>
        <section className="auth-panel">
          <div className="auth-card">
            <div className="eyebrow">WELCOME TO GAPFINDER</div>
            <h2>{authMode === "login" ? "Pick up where you left off." : "Create your study space."}</h2>
            <p className="muted">
              {authMode === "login"
                ? "Sign in to see your study diagnosis and progress."
                : "Your uploaded materials and progress stay in your account."}
            </p>
            <div className="auth-switch" role="tablist" aria-label="Account options">
              <button
                className={authMode === "login" ? "selected" : ""}
                onClick={() => {
                  setAuthMode("login");
                  setEmail("student@demo.com");
                  setPassword("demo123");
                  setError("");
                }}
                role="tab"
                aria-selected={authMode === "login"}
                type="button"
              >
                Sign in
              </button>
              <button
                className={authMode === "register" ? "selected" : ""}
                onClick={() => {
                  setAuthMode("register");
                  setName("");
                  setEmail("");
                  setPassword("");
                  setError("");
                }}
                role="tab"
                aria-selected={authMode === "register"}
                type="button"
              >
                Create account
              </button>
            </div>
            <form className="form-stack" onSubmit={handleAuth}>
              {authMode === "register" && (
                <label>
                  Your name
                  <input
                    autoComplete="name"
                    onChange={(event) => setName(event.target.value)}
                    placeholder="Alex Morgan"
                    required
                    value={name}
                  />
                </label>
              )}
              <label>
                Email address
                <input
                  autoComplete="email"
                  onChange={(event) => setEmail(event.target.value)}
                  required
                  type="email"
                  value={email}
                />
              </label>
              <label>
                Password
                <input
                  autoComplete={authMode === "login" ? "current-password" : "new-password"}
                  minLength={authMode === "register" ? 8 : undefined}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                  type="password"
                  value={password}
                />
              </label>
              {error && <div className="alert alert-error" role="alert">{error}</div>}
              <button className="button button-primary button-wide" disabled={busy === "auth"}>
                {busy === "auth"
                  ? "Please wait…"
                  : authMode === "login"
                    ? "Sign in"
                    : "Create account"}
                <span aria-hidden="true">→</span>
              </button>
            </form>
            {authMode === "login" && (
              <div className="demo-hint">
                <span className="demo-dot" />
                Demo access: <strong>student@demo.com</strong> / <strong>demo123</strong>
              </div>
            )}
          </div>
          <div className="auth-legal">Your study data is private to your account.</div>
        </section>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link className="brand" href="/" onClick={() => setActiveTab("overview")}>
          <span className="brand-mark">g</span>
          <span>gapfinder</span>
        </Link>
        <div className="side-label">YOUR WORKSPACE</div>
        <nav className="side-nav" aria-label="Study sections">
          {navigation.map((item) => (
            <button
              className={activeTab === item.id ? "nav-item active" : "nav-item"}
              key={item.id}
              onClick={() => {
                setActiveTab(item.id);
                setError("");
                setNotice("");
              }}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              <span>{item.label}</span>
              {item.id === "diagnosis" && report.some((topic) => topic.status === "Weak") && (
                <span className="nav-dot" />
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="account-card">
            <div className="avatar">{user.name.slice(0, 1).toUpperCase()}</div>
            <div className="account-copy">
              <strong>{user.name}</strong>
              <span>Student account</span>
            </div>
            <button className="logout-button" onClick={logout} title="Sign out" aria-label="Sign out">
              ↗
            </button>
          </div>
          <div className="sidebar-note">Made for focused, evidence-based study.</div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span><span className="crumb-slash">/</span>
            <strong>{navigation.find((item) => item.id === activeTab)?.label}</strong>
          </div>
          <div className="topbar-right">
            <span className="save-status"><span /> Your progress is saved</span>
            <div className="top-avatar">{user.name.slice(0, 1).toUpperCase()}</div>
          </div>
        </header>

        <div className="page-content">
          {error && <div className="alert alert-error page-alert" role="alert">{error}</div>}
          {notice && <div className="alert alert-success page-alert" role="status">{notice}</div>}
          {loadingWorkspace && <div className="loading-line">Updating your study workspace…</div>}

          {activeTab === "overview" && (
            <section>
              <div className="welcome-row">
                <div>
                  <div className="eyebrow">YOUR STUDY SNAPSHOT</div>
                  <h1>Good to see you, {user.name.split(" ")[0]}.</h1>
                  <p className="page-lede">A clear view of what you know — and what to work on next.</p>
                </div>
                <button className="button button-primary" onClick={() => setActiveTab("materials")}>
                  Continue studying <span aria-hidden="true">→</span>
                </button>
              </div>

              <div className="metric-grid">
                <article className="metric-card">
                  <div className="metric-label">Topics mapped <span className="metric-symbol">◫</span></div>
                  <div className="metric-value">{topics.length}</div>
                  <div className="metric-foot">{topics.length ? "Ready for diagnosis" : "Upload a syllabus to begin"}</div>
                </article>
                <article className="metric-card">
                  <div className="metric-label">Quiz attempts <span className="metric-symbol">✳</span></div>
                  <div className="metric-value">{progress.length}</div>
                  <div className="metric-foot">Across all your topics</div>
                </article>
                <article className="metric-card metric-card-accent">
                  <div className="metric-label">Average accuracy <span className="metric-symbol">↗</span></div>
                  <div className="metric-value">{averageAccuracy}<small>%</small></div>
                  <div className="metric-foot">{progress.length ? "Across saved attempts" : "Your baseline starts with a quiz"}</div>
                </article>
                <article className="metric-card">
                  <div className="metric-label">Needs attention <span className="metric-symbol">⌁</span></div>
                  <div className="metric-value">{report.filter((item) => item.status === "Weak").length}</div>
                  <div className="metric-foot">Weak topics, prioritized by exam weight</div>
                </article>
              </div>

              <div className="overview-grid">
                <article className="panel priority-panel">
                  <div className="panel-heading">
                    <div>
                      <div className="eyebrow">YOUR NEXT BEST STEP</div>
                      <h2>Priority topics</h2>
                    </div>
                    <button className="text-button" onClick={() => setActiveTab("diagnosis")}>View diagnosis →</button>
                  </div>
                  {report.length ? (
                    <div className="priority-list">
                      {report.slice(0, 4).map((item, index) => (
                        <div className="priority-row" key={item.topic_id}>
                          <span className="priority-rank">0{index + 1}</span>
                          <div className="priority-info">
                            <strong>{item.topic_name}</strong>
                            <span>{item.reason}</span>
                          </div>
                          <span className={statusClass(item.status)}>{item.status}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="empty-state compact">
                      <span className="empty-icon">✳</span>
                      <strong>Your diagnosis will appear here.</strong>
                      <p>Upload a syllabus and notes, then take a diagnostic quiz.</p>
                      <button className="text-button" onClick={() => setActiveTab("materials")}>Add study material →</button>
                    </div>
                  )}
                </article>
                <article className="panel plan-preview">
                  <div className="panel-heading">
                    <div>
                      <div className="eyebrow">STAY ON TRACK</div>
                      <h2>Revision plan</h2>
                    </div>
                    <span className="plan-icon">▦</span>
                  </div>
                  {plan.length ? (
                    <>
                      <p className="muted">Your next study day is ready.</p>
                      <div className="mini-plan">
                        <span className="day-tag">DAY 01</span>
                        <strong>{plan[0].focus_topics.join(" · ") || "Build your topic map"}</strong>
                        <span>{plan[0].hours} hours planned</span>
                      </div>
                      <button className="button button-soft button-wide" onClick={() => setActiveTab("plan")}>Open full plan →</button>
                    </>
                  ) : (
                    <>
                      <p className="muted">Get a realistic schedule based on your weak spots and available time.</p>
                      <button className="button button-soft button-wide" onClick={() => setActiveTab("plan")}>Create a revision plan →</button>
                    </>
                  )}
                </article>
              </div>

              <div className="flow-strip">
                <div><span>01</span><strong>Upload</strong><small>Your syllabus, notes & past papers</small></div>
                <b aria-hidden="true">→</b>
                <div><span>02</span><strong>Diagnose</strong><small>Find the topics that need attention</small></div>
                <b aria-hidden="true">→</b>
                <div><span>03</span><strong>Improve</strong><small>Retest and watch your plan adapt</small></div>
              </div>
            </section>
          )}

          {activeTab === "materials" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">START WITH YOUR COURSE</div>
                <h1>Build your study library.</h1>
                <p className="page-lede">GapFinder uses only the material you upload to build questions and explain topics.</p>
              </div>
              <div className="materials-grid">
                <article className="panel upload-panel">
                  <div className="section-number">01 / ADD MATERIAL</div>
                  <h2>Upload a file</h2>
                  <p className="muted">PDF or plain text, up to 4 MB. Your extracted study text is saved privately to your account.</p>
                  <form className="form-stack" onSubmit={handleUpload}>
                    <label>
                      Material type
                      <select value={documentType} onChange={(event) => setDocumentType(event.target.value)}>
                        <option value="syllabus">Syllabus</option>
                        <option value="notes">Study notes</option>
                        <option value="past_paper">Past paper</option>
                      </select>
                    </label>
                    <label className="file-drop">
                      <span className="upload-icon">↑</span>
                      <strong>Choose a PDF or TXT file</strong>
                      <small>Click to browse your device</small>
                      <input name="study-file" type="file" accept=".pdf,.txt,application/pdf,text/plain" required />
                    </label>
                    <button className="button button-primary" disabled={busy === "upload"}>
                      {busy === "upload" ? "Uploading and indexing…" : "Upload & index"}
                      <span aria-hidden="true">→</span>
                    </button>
                  </form>
                </article>
                <article className="panel topic-map-panel">
                  <div className="section-number">02 / MAP YOUR SYLLABUS</div>
                  <h2>Find topics and exam weight.</h2>
                  <p className="muted">We compare your syllabus with past papers to identify the topics most likely to matter.</p>
                  <div className="map-steps">
                    <div><span>✓</span><div><strong>Read syllabus topics</strong><small>Extract the subjects and subtopics</small></div></div>
                    <div><span>✓</span><div><strong>Match past-paper frequency</strong><small>Estimate exam importance from your uploads</small></div></div>
                    <div><span>✓</span><div><strong>Prepare a diagnostic</strong><small>Use notes to create cited questions</small></div></div>
                  </div>
                  <button className="button button-dark button-wide" disabled={busy === "topic-map"} onClick={buildTopicMap}>
                    {busy === "topic-map" ? "Mapping your material…" : "Build topic map"}
                    <span aria-hidden="true">→</span>
                  </button>
                </article>
              </div>
              <article className="panel table-panel">
                <div className="panel-heading">
                  <div><div className="eyebrow">YOUR MATERIALS, ORGANIZED</div><h2>Topic map</h2></div>
                  <span className="count-pill">{topics.length} topics</span>
                </div>
                {topics.length ? (
                  <div className="table-scroll">
                    <table>
                      <thead><tr><th>Topic</th><th>Subtopics</th><th>Past paper appearances</th></tr></thead>
                      <tbody>{topics.map((topic) => (
                        <tr key={topic.id}><td><strong>{topic.name}</strong></td><td>{topic.subtopics || "—"}</td><td><span className="frequency-pill">{topic.past_paper_frequency}</span></td></tr>
                      ))}</tbody>
                    </table>
                  </div>
                ) : <div className="empty-inline">Your topics will appear here after you upload a syllabus and build the map.</div>}
              </article>
            </section>
          )}

          {activeTab === "quiz" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">KNOW WHAT YOU KNOW</div>
                <h1>Take a quick diagnosis.</h1>
                <p className="page-lede">Questions are generated from your uploaded notes and include source citations.</p>
              </div>
              <article className="panel quiz-panel">
                <div className="quiz-toolbar">
                  <label>
                    Choose a topic
                    <select
                      disabled={!topics.length}
                      onChange={(event) => setQuizTopicId(Number(event.target.value))}
                      value={quizTopicId ?? ""}
                    >
                      {!topics.length && <option value="">Build your topic map first</option>}
                      {topics.map((topic) => <option key={topic.id} value={topic.id}>{topic.name}</option>)}
                    </select>
                  </label>
                  <button className="button button-primary" disabled={!topics.length || busy === "quiz"} onClick={generateQuiz}>
                    {busy === "quiz" ? "Preparing questions…" : "Generate quiz"} <span aria-hidden="true">→</span>
                  </button>
                </div>
                {!quiz && (
                  <div className="quiz-empty">
                    <span className="quiz-empty-icon">✳</span>
                    <h2>Your next step starts with a baseline.</h2>
                    <p>Choose a topic and answer a few questions to reveal what needs more practice.</p>
                  </div>
                )}
                {quiz && quiz.questions.length > 0 && (
                  <div className="questions">
                    <div className="quiz-title-row">
                      <div><span className="eyebrow">DIAGNOSTIC CHECK</span><h2>{quiz.topic_name}</h2></div>
                      <span className="count-pill">{quiz.questions.length} questions</span>
                    </div>
                    {quiz.questions.map((item, index) => (
                      <fieldset className="question-card" key={`${quiz.topic_id}-${index}`}>
                        <legend><span>Q{String(index + 1).padStart(2, "0")}</span>{item.question}</legend>
                        <div className="answer-options">
                          {item.options.map((option) => (
                            <label className={quizAnswers[index] === option ? "answer-option chosen" : "answer-option"} key={option}>
                              <input
                                checked={quizAnswers[index] === option}
                                name={`answer-${index}`}
                                onChange={() => setQuizAnswers((current) => ({ ...current, [index]: option }))}
                                type="radio"
                                value={option}
                              />
                              <span>{option}</span>
                            </label>
                          ))}
                        </div>
                        <div className="citation">SOURCE <span>{item.citation}</span></div>
                      </fieldset>
                    ))}
                    <button className="button button-primary" disabled={busy === "submit-quiz"} onClick={submitQuiz}>
                      {busy === "submit-quiz" ? "Saving your result…" : "Submit diagnosis"} <span aria-hidden="true">→</span>
                    </button>
                  </div>
                )}
                {quizResult && (
                  <div className="result-panel">
                    <div className="result-score"><strong>{quizResult.accuracy}%</strong><span>{quizResult.score} correct</span></div>
                    <div className="result-feedback">
                      <h3>Learn from each answer</h3>
                      {quizResult.feedback.map((item, index) => (
                        <div className="feedback-row" key={`${item.question}-${index}`}>
                          <span className={item.is_correct ? "feedback-icon correct" : "feedback-icon incorrect"}>{item.is_correct ? "✓" : "×"}</span>
                          <div><strong>{item.question}</strong><p>{item.explanation}</p><small>Source: {item.citation}</small></div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </article>
            </section>
          )}

          {activeTab === "diagnosis" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">THE MAIN OUTPUT</div>
                <h1>Your learning diagnosis.</h1>
                <p className="page-lede">Topics are ranked by learning gaps and how often they appear in your past papers.</p>
              </div>
              {report.length ? (
                <div className="diagnosis-list">
                  {report.map((item, index) => (
                    <article className="panel diagnosis-card" key={item.topic_id}>
                      <div className="diagnosis-rank">{String(index + 1).padStart(2, "0")}</div>
                      <div className="diagnosis-main">
                        <div className="diagnosis-title">
                          <h2>{item.topic_name}</h2>
                          <span className={statusClass(item.status)}>{item.status}</span>
                        </div>
                        <p>{item.reason}</p>
                        <div className="diagnosis-meta">
                          <span>{item.past_paper_frequency} past-paper appearances</span>
                          <span>Priority score {item.priority_score}</span>
                        </div>
                      </div>
                      <div className="accuracy-block">
                        <strong>{item.accuracy_pct}%</strong>
                        <span>latest accuracy</span>
                        <div className="progress-track"><span style={{ width: `${item.accuracy_pct}%` }} /></div>
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="panel empty-state">
                  <span className="empty-icon">⌁</span>
                  <h2>No diagnosis yet.</h2>
                  <p>Build your topic map and take a quiz to see your strengths and gaps.</p>
                  <button className="button button-primary" onClick={() => setActiveTab("materials")}>Add materials →</button>
                </div>
              )}
            </section>
          )}

          {activeTab === "plan" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">SMALL STEPS, CLEAR PRIORITIES</div>
                <h1>A plan that fits your time.</h1>
                <p className="page-lede">Your weakest and most exam-important topics get the most attention. Retest to update the plan.</p>
              </div>
              <article className="panel plan-controls">
                <form className="plan-form" onSubmit={createPlan}>
                  <label>Days until your exam<input max="30" min="1" onChange={(event) => setDays(Number(event.target.value))} type="number" value={days} /></label>
                  <label>Hours available each day<input max="12" min="0.5" onChange={(event) => setHoursPerDay(Number(event.target.value))} step="0.5" type="number" value={hoursPerDay} /></label>
                  <button className="button button-primary" disabled={busy === "plan"}>{busy === "plan" ? "Building your schedule…" : "Generate / update plan"} <span aria-hidden="true">→</span></button>
                </form>
              </article>
              {plan.length ? (
                <div className="plan-days">
                  {plan.map((day) => (
                    <article className="panel plan-day" key={day.day}>
                      <div className="day-number"><span>DAY</span><strong>{String(day.day).padStart(2, "0")}</strong></div>
                      <div className="day-content">
                        <div className="day-heading"><div><h2>{day.focus_topics.join(" · ") || "Get started"}</h2><span>{day.hours} hours planned</span></div><span className="day-check">✓</span></div>
                        {Object.keys(day.topic_minutes).length > 0 && (
                          <div className="time-split">
                            {Object.entries(day.topic_minutes).map(([topic, minutes]) => (
                              <div className="time-split-row" key={topic}><span>{topic}</span><strong>{minutes} min</strong></div>
                            ))}
                          </div>
                        )}
                        <ul>{day.tasks.map((task, index) => <li key={`${day.day}-${index}`}>{task}</li>)}</ul>
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="panel empty-state">
                  <span className="empty-icon">▦</span>
                  <h2>Make room for what matters.</h2>
                  <p>Generate a plan now. You can update it after each new quiz attempt.</p>
                  <button className="button button-primary" onClick={() => setActiveTab("diagnosis")}>Review diagnosis →</button>
                </div>
              )}
            </section>
          )}

          {activeTab === "tutor" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">GROUNDED IN YOUR OWN MATERIAL</div>
                <h1>Ask your study notes.</h1>
                <p className="page-lede">The tutor retrieves relevant parts of your uploads first and cites the material it uses.</p>
              </div>
              <div className="tutor-layout">
                <article className="panel tutor-panel">
                  <div className="tutor-icon">✦</div>
                  <h2>What would you like explained?</h2>
                  <p className="muted">Answers are based only on the notes you uploaded. If the material doesn’t cover it, the tutor will say so.</p>
                  <form className="form-stack" onSubmit={askTutor}>
                    <label>
                      Topic
                      <select onChange={(event) => setChatTopic(event.target.value)} value={chatTopic}>
                        {!topics.length && <option value="">General</option>}
                        {topics.map((topic) => <option key={topic.id} value={topic.name}>{topic.name}</option>)}
                      </select>
                    </label>
                    <label>
                      Your question
                      <textarea onChange={(event) => setQuestion(event.target.value)} placeholder="For example: Explain the relationship between electric field and potential…" required rows={4} value={question} />
                    </label>
                    <button className="button button-primary" disabled={busy === "chat" || !question.trim()}>
                      {busy === "chat" ? "Searching your notes…" : "Explain from my notes"} <span aria-hidden="true">→</span>
                    </button>
                  </form>
                </article>
                <article className="panel answer-panel">
                  <div className="eyebrow">STUDY DOCTOR</div>
                  {chatResponse ? (
                    <>
                      <h2>Here’s what your material says.</h2>
                      <p className="answer-text">{chatResponse.answer}</p>
                      {chatResponse.citations.length > 0 && (
                        <div className="answer-citations"><strong>Sources</strong><div>{chatResponse.citations.map((citation) => <span key={citation}>{citation}</span>)}</div></div>
                      )}
                    </>
                  ) : (
                    <div className="answer-placeholder">
                      <span>✧</span>
                      <strong>Your explanation will appear here.</strong>
                      <small>Answers include citations from your uploaded material.</small>
                    </div>
                  )}
                </article>
              </div>
            </section>
          )}

          {activeTab === "progress" && (
            <section>
              <div className="page-heading">
                <div className="eyebrow">EVERY ATTEMPT COUNTS</div>
                <h1>Your progress, over time.</h1>
                <p className="page-lede">See how your understanding changes with each diagnostic quiz.</p>
              </div>
              {progress.length ? (
                <>
                  <article className="panel progress-summary">
                    <div><span className="eyebrow">AVERAGE ACCURACY</span><strong>{averageAccuracy}%</strong></div>
                    <p>You’ve completed <b>{progress.length}</b> {progress.length === 1 ? "attempt" : "attempts"}. Keep revising and retesting to see your progress.</p>
                  </article>
                  <div className="progress-list">
                    {progress.map((item) => (
                      <article className="panel progress-item" key={item.attempt_id}>
                        <div className="progress-topic-mark">{item.topic.slice(0, 1).toUpperCase()}</div>
                        <div className="progress-topic"><strong>{item.topic}</strong><span>Attempt {item.attempt_number} · {item.timestamp}</span></div>
                        <span className="progress-score">{item.score}</span>
                        <div className="progress-accuracy"><strong>{item.accuracy}%</strong><div className="progress-track"><span style={{ width: `${item.accuracy}%` }} /></div></div>
                      </article>
                    ))}
                  </div>
                </>
              ) : (
                <div className="panel empty-state">
                  <span className="empty-icon">↗</span>
                  <h2>Your first quiz is your baseline.</h2>
                  <p>Take a diagnostic quiz to start tracking improvement by topic.</p>
                  <button className="button button-primary" onClick={() => setActiveTab("quiz")}>Take a quiz →</button>
                </div>
              )}
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
