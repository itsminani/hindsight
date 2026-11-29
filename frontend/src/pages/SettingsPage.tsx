import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { api, type Schemas } from "../api/client";
import { ApiProblem, keys, unwrap, useTiingoKey } from "../api/queries";
import { PageHead } from "../components/ui";
import { currentEmail } from "../lib/session";

/** What each price source means, in the words the page shows. */
const SOURCES: Record<
  Schemas["TiingoKeyStatus"]["pricesFrom"],
  { label: string; text: string; tone: string }
> = {
  own_key: {
    label: "Your own Tiingo key",
    text: "Real market data, fetched with your key. Your reports and charts use it.",
    tone: "done",
  },
  server_key: {
    label: "Hindsight's shared key",
    text: "Real market data through this server's key. Add your own so you don't share its limits.",
    tone: "done",
  },
  demo: {
    label: "Demo prices",
    text: "Generated prices, not real market data. Add a free Tiingo key to see what your sales really cost.",
    tone: "pending",
  },
};

/** Account details and the user's own market-data key. */
export function SettingsPage() {
  const status = useTiingoKey();
  return (
    <>
      <PageHead title="Settings" subtitle="Your account and where your prices come from" />
      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1.4fr) minmax(0, 1fr)" }}>
        <section className="panel panel-pad stack" style={{ alignContent: "start" }}>
          <div>
            <h2>Market data</h2>
            <p className="small muted" style={{ marginTop: 4 }}>
              Hindsight prices your lots with daily closes from{" "}
              <a href="https://www.tiingo.com" target="_blank" rel="noreferrer">
                Tiingo
              </a>
              . A free account is enough.
            </p>
          </div>
          {status.isLoading && <p className="muted">Loading…</p>}
          {status.isError && <p className="notice error">{status.error.message}</p>}
          {status.data && <KeyStatus status={status.data} />}
          {status.data && <KeyForm saved={status.data.saved} />}
        </section>

        <section className="panel panel-pad stack" style={{ alignContent: "start" }}>
          <h2>Account</h2>
          <div className="summary-line">
            <span className="muted">Signed in as</span>
            <span>{currentEmail()}</span>
          </div>
          <div className="stack small muted" style={{ gap: 8 }}>
            <strong style={{ color: "var(--ink-2)" }}>How we keep your key safe</strong>
            <span>We check it with Tiingo before saving, so a typo never gets stored.</span>
            <span>It is encrypted before it reaches our database (AES with an HMAC seal).</span>
            <span>It is never shown again or sent back to the browser; only its last 4 characters.</span>
            <span>Remove it at any time; your prices go back to the default.</span>
          </div>
        </section>
      </div>
    </>
  );
}

/** Where the user's prices come from right now. */
function KeyStatus({ status }: { status: Schemas["TiingoKeyStatus"] }) {
  const source = SOURCES[status.pricesFrom];
  return (
    <div className="key-status">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="small muted">Prices come from</span>
        <span className={`pill ${source.tone}`}>{source.label}</span>
      </div>
      {status.saved && status.last4 && (
        <div className="key-mask num" aria-label={`Saved key ending in ${status.last4}`}>
          ••••••••••••••••••••••••••••••••••••{status.last4}
        </div>
      )}
      <p className="small muted">{source.text}</p>
    </div>
  );
}

/** Paste a key (checked with Tiingo, then saved encrypted), or remove the saved one. */
function KeyForm({ saved }: { saved: boolean }) {
  const queryClient = useQueryClient();
  const [apiKey, setApiKey] = useState("");
  const [visible, setVisible] = useState(false);
  const trimmed = apiKey.trim();
  const wellFormed = /^[A-Za-z0-9]{20,64}$/.test(trimmed);

  /** Prices changed source: refresh the key status and every valuation and chart. */
  function refresh() {
    void queryClient.invalidateQueries({ queryKey: keys.tiingoKey });
    void queryClient.invalidateQueries({ queryKey: keys.portfolios });
  }

  const save = useMutation({
    mutationFn: async () => unwrap(await api.PUT("/me/tiingo-key", { body: { apiKey: trimmed } })),
    onSuccess: () => {
      toast.success("Key checked with Tiingo and saved");
      setApiKey("");
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: async () => {
      const { error } = await api.DELETE("/me/tiingo-key");
      if (error) throw new ApiProblem(error);
    },
    onSuccess: () => {
      toast.success("Key removed");
      refresh();
    },
    onError: (error) => toast.error(error.message),
  });

  /** Submit the key. */
  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  const code = save.error instanceof ApiProblem ? save.error.problem.code : undefined;
  const message =
    code === "tiingo_key_rejected"
      ? "Tiingo didn't accept this key. Copy it again from your Tiingo account (API > Token)."
      : code === "price_provider_unavailable"
        ? "We couldn't reach Tiingo to check the key. Nothing was saved; try again in a minute."
        : save.error?.message;

  return (
    <form className="stack" style={{ gap: 12 }} onSubmit={submit}>
      <div className="field">
        <label htmlFor="tiingo-key">{saved ? "Replace your Tiingo API key" : "Your Tiingo API key"}</label>
        <div className="row" style={{ flexWrap: "nowrap" }}>
          <input
            id="tiingo-key"
            className="input num"
            type={visible ? "text" : "password"}
            autoComplete="off"
            spellCheck={false}
            placeholder="40 letters and digits"
            value={apiKey}
            onChange={(e) => {
              setApiKey(e.target.value);
              save.reset();
            }}
          />
          <button type="button" className="btn ghost" onClick={() => setVisible(!visible)}>
            {visible ? "Hide" : "Show"}
          </button>
        </div>
        <span className="hint">
          Find it at tiingo.com, under Account &gt; API &gt; Token.
          {trimmed && !wellFormed && " That doesn't look like a key yet."}
        </span>
      </div>
      {message && <p className="notice error">{message}</p>}
      <div className="row">
        <button className="btn primary" disabled={!wellFormed || save.isPending}>
          {save.isPending ? "Checking with Tiingo…" : saved ? "Check and replace" : "Check and save"}
        </button>
        {saved && (
          <button
            type="button"
            className="btn ghost"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Remove key
          </button>
        )}
      </div>
    </form>
  );
}
