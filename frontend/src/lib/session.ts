/** Who is signed in (email); the token itself is kept by the API client. */
import { setToken } from "../api/client";

const EMAIL_KEY = "hindsight.email";

/** The signed-in user's email, or "" if unknown. */
export function currentEmail(): string {
  return sessionStorage.getItem(EMAIL_KEY) ?? "";
}

/** Remember who signed in (the token itself is kept by the API client). */
export function rememberSignIn(email: string, accessToken: string): void {
  sessionStorage.setItem(EMAIL_KEY, email);
  setToken(accessToken);
}

/** Forget the token and the email. */
export function signOut(): void {
  sessionStorage.removeItem(EMAIL_KEY);
  setToken(null);
}
