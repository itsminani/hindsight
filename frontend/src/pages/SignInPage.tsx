import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, describeProblem } from "../api/client";
import { Logo } from "../components/ui";
import { rememberSignIn } from "../lib/session";

/** Minimum password length for new accounts (the contract says the same). */
const MIN_PASSWORD = 12;

/**
 * Sign in (POST /auth/token) or create an account (POST /auth/signup), then into the app.
 * Both return the same token, so one form serves both; `mode` picks the wording and the endpoint.
 */
export function SignInPage({ mode = "signin" }: { mode?: "signin" | "signup" }) {
  const signingUp = mode === "signup";
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /** Exchange the credentials for an access token. */
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { data, error: problem } = signingUp
      ? await api.POST("/auth/signup", { body: { email, password } })
      : await api.POST("/auth/token", { body: { email, password } });
    setBusy(false);
    if (!data) return setError(describeProblem(problem));
    rememberSignIn(email, data.accessToken);
    navigate("/portfolios");
  }

  return (
    <div className="auth">
      <section className="auth-story">
        <div className="wordmark">
          <Logo /> Hindsight
        </div>
        <div>
          <blockquote>Every sale has a price you never see. Hindsight shows it to you.</blockquote>
          <div className="example">
            <span className="small">Example: 50 shares sold in June 2017</span>
            <div className="line">
              <span>Sold for</span>
              <span className="num">$7,612.50</span>
            </div>
            <div className="line">
              <span>The same shares today</span>
              <span className="num">$45,210.00</span>
            </div>
            <div className="line big">
              <span>What selling cost</span>
              <span className="num">$37,597.50</span>
            </div>
          </div>
        </div>
        <span className="small" style={{ color: "#9a9993" }}>
          Illustrative figures. Not investment advice.
        </span>
      </section>

      <section className="auth-form">
        <form onSubmit={submit}>
          <div>
            <h1>{signingUp ? "Create your account" : "Welcome back"}</h1>
            <p className="muted" style={{ marginTop: 6 }}>
              {signingUp
                ? "Free to start: 3 report credits, and real prices for 10 stocks. Add your own free Tiingo key for more."
                : "Sign in to your Hindsight account."}
            </p>
          </div>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input
              id="email"
              className="input"
              type="email"
              autoComplete="username"
              autoFocus
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              className="input"
              type="password"
              autoComplete={signingUp ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {signingUp && (
              <span className="small muted">
                At least {MIN_PASSWORD} characters. A short phrase is easiest to remember.
              </span>
            )}
          </div>
          {error && <p className="error-text">{error}</p>}
          <button
            className="btn primary"
            style={{ justifyContent: "center" }}
            disabled={busy || !email || !password || (signingUp && password.length < MIN_PASSWORD)}
          >
            {signingUp ? (busy ? "Creating account…" : "Create account") : busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="small muted" style={{ textAlign: "center" }}>
            {signingUp ? (
              <>
                Already have an account? <Link to="/signin">Sign in</Link>
              </>
            ) : (
              <>
                New to Hindsight? <Link to="/signup">Create an account</Link>
              </>
            )}
          </p>
        </form>
      </section>
    </div>
  );
}
