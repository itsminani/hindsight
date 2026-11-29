import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { api, type Schemas } from "../api/client";
import { keys, unwrap, usePortfolios, useReports, useValuation } from "../api/queries";
import { TickerChip } from "../components/charts";
import { Dialog, PageHead } from "../components/ui";
import { formatMoney, formatPercent, plural } from "../lib/format";
import { SAMPLE_LOTS, SAMPLE_NAME } from "../lib/sample";

/** All of the user's portfolios as cards with their value, plus first-run guidance. */
export function PortfoliosPage() {
  const portfolios = usePortfolios();
  const [creating, setCreating] = useState(false);
  const sample = useSamplePortfolio();
  const list = portfolios.data ?? [];
  const soldLots = list.flatMap((p) => p.positions).filter((p) => p.sellDate).length;

  return (
    <>
      <PageHead
        title="Portfolios"
        subtitle={`${plural(list.length, "portfolio")} · ${plural(soldLots, "sold lot")} you can look back on`}
        actions={
          <button className="btn primary" onClick={() => setCreating(true)}>
            New portfolio
          </button>
        }
      />

      {portfolios.isLoading && <p className="muted">Loading…</p>}
      {portfolios.isError && <p className="error-text">{portfolios.error.message}</p>}
      {portfolios.isSuccess && list.length === 0 && (
        <Welcome
          onCreate={() => setCreating(true)}
          onSample={() => sample.mutate()}
          busy={sample.isPending}
        />
      )}
      {portfolios.isSuccess && list.length > 0 && <GettingStarted portfolios={list} />}

      <div className="grid grid-3">
        {list.map((p) => (
          <PortfolioCard key={p.id} portfolio={p} />
        ))}
      </div>

      {creating && <NewPortfolioDialog onClose={() => setCreating(false)} />}
    </>
  );
}

/** First visit: what Hindsight does, in three steps, and two ways to start. */
function Welcome({
  onCreate,
  onSample,
  busy,
}: {
  onCreate: () => void;
  onSample: () => void;
  busy: boolean;
}) {
  return (
    <section className="panel panel-pad welcome">
      <h2>See what your past trades are worth today</h2>
      <p className="muted">
        Add the stocks you bought (and sold), and Hindsight shows what they cost, what they are worth now, and
        what selling early cost you.
      </p>
      <ol className="steps">
        <li>
          <strong>Create a portfolio</strong>
          <span className="small muted">A folder for related trades, like "Retirement".</span>
        </li>
        <li>
          <strong>Add your lots</strong>
          <span className="small muted">A stock, how many shares, and when you bought or sold them.</span>
        </li>
        <li>
          <strong>Run a hindsight report</strong>
          <span className="small muted">See what your sold shares would be worth if you had kept them.</span>
        </li>
      </ol>
      <div className="row" style={{ gap: 10 }}>
        <button className="btn primary" onClick={onCreate}>
          Create a portfolio
        </button>
        <button className="btn" onClick={onSample} disabled={busy}>
          {busy ? "Adding sample…" : "Try a sample portfolio"}
        </button>
      </div>
    </section>
  );
}

/** A short checklist until the user has added a lot and run a report; then it disappears. */
function GettingStarted({ portfolios }: { portfolios: Schemas["Portfolio"][] }) {
  const reports = useReports();
  const steps = [
    { label: "Create a portfolio", done: portfolios.length > 0 },
    { label: "Add a lot", done: portfolios.some((p) => p.positions.length > 0) },
    { label: "Run a hindsight report", done: (reports.data?.length ?? 0) > 0 },
  ];
  if (!reports.isSuccess || steps.every((s) => s.done)) return null;
  const next = steps.find((s) => !s.done)!;
  return (
    <section className="panel panel-pad getting-started">
      <div>
        <strong>Getting started</strong>
        <span className="small muted">
          {" "}
          · Next: {next.label.toLowerCase()}
          {next.label.startsWith("Run") && " (open a portfolio and tick a sold lot)"}
        </span>
      </div>
      <ol className="checklist">
        {steps.map((s) => (
          <li key={s.label} className={s.done ? "done" : ""}>
            {s.done ? "✓" : "○"} {s.label}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** One portfolio card: name, tickers, and its current value and gain. */
function PortfolioCard({ portfolio: p }: { portfolio: Schemas["Portfolio"] }) {
  const tickers = [...new Set(p.positions.map((x) => x.ticker))];
  const sold = p.positions.filter((x) => x.sellDate).length;
  return (
    <Link
      to={`/portfolios/${p.id}`}
      className="panel panel-pad"
      style={{ textDecoration: "none", color: "inherit" }}
    >
      <h3>{p.name}</h3>
      <p className="small muted" style={{ marginTop: 2 }}>
        {plural(p.positions.length, "lot")} · {sold} sold
      </p>
      {p.positions.length > 0 ? (
        <CardValue portfolioId={p.id} />
      ) : (
        <p className="small muted" style={{ marginTop: 14 }}>
          Empty: open it to add your first lot.
        </p>
      )}
      <div className="row" style={{ marginTop: 14, gap: 6 }}>
        {tickers.slice(0, 5).map((t) => (
          <TickerChip key={t} ticker={t} />
        ))}
        {tickers.length > 5 && <span className="small muted">+{tickers.length - 5}</span>}
      </div>
    </Link>
  );
}

/** The value line of a card (its own query, so slow prices never block the page). */
function CardValue({ portfolioId }: { portfolioId: string }) {
  const valuation = useValuation(portfolioId);
  if (!valuation.data)
    return (
      <p className="small muted" style={{ marginTop: 14 }}>
        …
      </p>
    );
  const v = valuation.data;
  const up = Number(v.gain) >= 0;
  return (
    <div style={{ marginTop: 14 }}>
      <div className="card-value">{formatMoney(v.value)}</div>
      <span className={`small delta ${up ? "up" : "down"}`}>
        {up ? "▲" : "▼"} {formatPercent(v.gain, v.cost)} since bought
      </span>
    </div>
  );
}

/** Creates the sample portfolio (a few well-known stocks) through the normal API, then opens it. */
function useSamplePortfolio() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const portfolio = unwrap(await api.POST("/portfolios", { body: { name: SAMPLE_NAME } }));
      for (const lot of SAMPLE_LOTS) {
        unwrap(
          await api.POST("/portfolios/{portfolioId}/positions", {
            params: { path: { portfolioId: portfolio.id } },
            body: lot,
          }),
        );
      }
      return portfolio;
    },
    onSuccess: (portfolio) => {
      void queryClient.invalidateQueries({ queryKey: keys.portfolios });
      toast.success("Sample portfolio added. Explore it, then make your own.");
      navigate(`/portfolios/${portfolio.id}`);
    },
    onError: (error) => toast.error(error.message),
  });
}

/** Asks for a name, creates the portfolio, then opens it. */
function NewPortfolioDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: async () => unwrap(await api.POST("/portfolios", { body: { name: name.trim() } })),
    onSuccess: (portfolio) => {
      void queryClient.invalidateQueries({ queryKey: keys.portfolios });
      navigate(`/portfolios/${portfolio.id}`);
    },
    onError: (error) => toast.error(error.message),
  });

  /** Submit on Enter as well as on the button. */
  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate();
  }

  return (
    <Dialog
      title="New portfolio"
      onClose={onClose}
      footer={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            className="btn primary"
            disabled={!name.trim() || create.isPending}
            onClick={() => create.mutate()}
          >
            Create
          </button>
        </>
      }
    >
      <form className="field" onSubmit={submit}>
        <label htmlFor="portfolio-name">Name</label>
        <input
          id="portfolio-name"
          className="input"
          autoFocus
          maxLength={100}
          placeholder="e.g. Retirement, Tech picks"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </form>
      <p className="hint">Next you'll add the stocks in it, one lot at a time.</p>
    </Dialog>
  );
}
