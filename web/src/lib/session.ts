import type { AuthResponse, UserProfile } from "@/lib/types";

const TOKEN_KEY = "gapfinder_token";
const USER_KEY = "gapfinder_user";
const SESSION_EVENT = "gapfinder-session-change";

export function subscribeToSession(onChange: () => void) {
  window.addEventListener(SESSION_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(SESSION_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function getSessionSnapshot(): string | null {
  return window.localStorage.getItem(USER_KEY);
}

export function getServerSessionSnapshot(): null {
  return null;
}

export function readUserProfile(snapshot: string | null): UserProfile | null {
  if (!snapshot) return null;
  try {
    const value: unknown = JSON.parse(snapshot);
    if (
      typeof value === "object" &&
      value !== null &&
      "user_id" in value &&
      typeof value.user_id === "number" &&
      "name" in value &&
      typeof value.name === "string" &&
      "email" in value &&
      typeof value.email === "string"
    ) {
      return {
        user_id: value.user_id,
        name: value.name,
        email: value.email,
      };
    }
  } catch {
    return null;
  }
  return null;
}

export function saveSession(session: AuthResponse) {
  const profile: UserProfile = {
    user_id: session.user_id,
    name: session.name,
    email: session.email,
  };
  window.localStorage.setItem(TOKEN_KEY, session.access_token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(profile));
  window.dispatchEvent(new Event(SESSION_EVENT));
}

export function clearSession() {
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
  window.dispatchEvent(new Event(SESSION_EVENT));
}
