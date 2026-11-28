export interface UserProfile {
  user_id: number;
  name: string;
  email: string;
}

export interface AuthResponse extends UserProfile {
  access_token: string;
}

export interface Topic {
  id: number;
  name: string;
  subtopics: string;
  past_paper_frequency: number;
}

export interface GapReportItem {
  topic_id: number;
  topic_name: string;
  past_paper_frequency: number;
  accuracy_pct: number;
  status: "Weak" | "Medium" | "Strong";
  badge_color: string;
  priority_score: number;
  reason: string;
}

export interface QuizQuestion {
  question: string;
  options: string[];
  correct_answer: string;
  explanation: string;
  citation: string;
}

export interface Quiz {
  topic_id: number;
  topic_name: string;
  questions: QuizQuestion[];
}

export interface QuizFeedback extends QuizQuestion {
  selected: string;
  is_correct: boolean;
}

export interface QuizResult {
  score: string;
  accuracy: number;
  feedback: QuizFeedback[];
  updated_plan: RevisionDay[] | null;
}

export interface RevisionDay {
  day: number;
  focus_topics: string[];
  hours: number;
  topic_minutes: Record<string, number>;
  tasks: string[];
}

export interface ProgressAttempt {
  attempt_id: number;
  attempt_number: number;
  topic: string;
  accuracy: number;
  score: string;
  timestamp: string;
}

export interface ChatResponse {
  answer: string;
  citations: string[];
}
