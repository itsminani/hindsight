import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { api, type Schemas } from "../api/client";
import {
  ApiProblem,
  keys,
  unwrap,
  useDebounced,
  useLotPreview,
  usePlan,
  usePortfolio,
  useValuation,
} from "../api/queries";
import { HoldingTimeline, PortfolioValueChart, TickerChip } from "../components/charts";
import { Dialog, PageHead } from "../components/ui";
import { formatDate, formatDay, formatMoney, formatPercent, holdingPeriod, plural } from "../lib/format";

/** One portfolio: when each lot was held, the lots themselves, and "run a hindsight report". */
export function PortfolioPage() {
  const { portfolioId = "" } = useParams();
  const portfolio = usePortfolio(portfolioId);
  const valuation = useValuation(portfolioId);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [confirming, setConfirming] = useState(false);

  if (portfolio.isLoading) return <p className="muted">Loading…</p>;
  if (portfolio.isError || !portfolio.data) {
    return (
      <div className="panel empty">
        <h3>Portfolio not found</h3>
        <p>
          It doesn't exist, or it isn't yours. <Link to="/portfolios">Back to portfolios</Link>
        </p>
      </div>
    );
  }

  const p = portfolio.data;
  const sold = p.positions.filter((x) => x.sellDate);
  const chosen = p.positions.filter((x) => picked.has(x.id));
  const lotValues = new Map((valuation.data?.lots ?? []).map((lot) => [lot.positionId, lot]));

  /** Tick or untick a sold lot for the next report. */
  function toggle(id: string) {
    setPicked((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <>
      <PageHead
        crumb={
          <Link to="/portfolios" className="crumb">
            ← Portfolios
          </Link>
        }
        title={p.name}
        subtitle={`${plural(p.positions.length, "lot")} · ${sold.length} sold · created ${formatDay(p.createdAt)}`}
        actions={
          <>
            <button className="btn" onClick={() => setAdding(true)}>
              Add a lot
            </button>
            <button
              className="btn primary"
              disabled={chosen.length === 0}
              onClick={() => setConfirming(true)}
            >
              {chosen.length === 0 ? "Run hindsight report" : `Run report on ${plural(chosen.length, "lot")}`}
            </button>
          </>
        }
      />

      <div className="stack">
        {p.positions.length > 0 && <ValueSummary portfolioId={p.id} />}

        {p.positions.length > 0 && (
          <section className="panel panel-pad">
            <h2 style={{ marginBottom: 4 }}>When you owned each lot</h2>
            <p className="small muted">Bars run from the purchase to the sale.</p>
            <HoldingTimeline positions={p.positions} />
          </section>
        )}

        <section className="panel">
          <div className="panel-head">
            <h2>Lots</h2>
            <span className="small muted">Tick sold lots to include them in a report.</span>
          </div>
          {p.positions.length === 0 ? (
            <div className="empty">
              <h3>No lots yet</h3>
              <p>Add a stock you bought, with the date you sold it if you did.</p>
            </div>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th style={{ width: 40 }} />
                    <th>Stock</th>
                    <th className="right">Shares</th>
                    <th>Owned</th>
                    <th className="right">Paid</th>
                    <th className="right">Value</th>
                    <th className="right">Gain</th>
                  </tr>
                </thead>
                <tbody>
                  {p.positions.map((x) => (
                    <tr
                      key={x.id}
                      className={x.sellDate ? "clickable" : ""}
                      onClick={() => x.sellDate && toggle(x.id)}
                    >
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Include ${x.ticker} in a report`}
                          disabled={!x.sellDate}
                          checked={picked.has(x.id)}
                          onChange={() => toggle(x.id)}
                          onClick={(e) => e.stopPropagation()}
                        />
                      </td>
                      <td>
                        <span className="row" style={{ gap: 10 }}>
                          <TickerChip ticker={x.ticker} />
                          <span className="ticker">{x.ticker}</span>
                        </span>
                      </td>
                      <td className="right num">{x.shares}</td>
                      <td className="num nowrap">
                        {formatDate(x.buyDate)} → {x.sellDate ? formatDate(x.sellDate) : "today"}
                        <div className="small muted">
                          {x.sellDate ? "Sold after " : "Held for "}
                          {holdingPeriod(x.buyDate, x.sellDate)}
                        </div>
                      </td>
                      <LotMoney lot={lotValues.get(x.id)} loading={valuation.isLoading} />
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      {adding && <AddLotDialog portfolioId={p.id} onClose={() => setAdding(false)} />}
      {confirming && <RunReportDialog portfolio={p} lots={chosen} onClose={() => setConfirming(false)} />}
    </>
  );
}

/**
 * The portfolio's value at a glance: total value, gain since purchase, and the weekly chart.
 * "Value" counts lots still held at today's price plus what sold lots brought in.
 */
function ValueSummary({ portfolioId }: { portfolioId: string }) {
  const valuation = useValuation(portfolioId);
  if (valuation.isLoading) {
    return <section className="panel panel-pad muted">Pricing your lots…</section>;
  }
  if (!valuation.data) {
    return (
      <section className="panel panel-pad muted">Prices are unavailable right now. Try again soon.</section>
    );
  }
  const v = valuation.data;
  const up = Number(v.gain) >= 0;
  const unpriced = v.lots.filter((lot) => !lot.priced);
  const sales = v.lots.flatMap((lot) =>
    lot.priced && lot.sellDate ? [{ ticker: lot.ticker, sellDate: lot.sellDate }] : [],
  );
  // What selling cost (positive) or saved (negative): the value had you kept everything, minus today's.
  const sellingCost = Number(v.valueIfKept) - Number(v.value);
  return (
    <section className="panel panel-pad">
      <div className="value-head">
        <div className="row" style={{ gap: 32, alignItems: "flex-end" }}>
          <div>
            <span className="small muted">Total value</span>
            <div className="hero-figure">{formatMoney(v.value)}</div>
            <span className={`delta ${up ? "up" : "down"}`}>
              {up ? "▲" : "▼"} {formatMoney(String(Math.abs(Number(v.gain))))} (
              {formatPercent(v.gain, v.cost)})
            </span>
            <span className="small muted"> since you bought · paid {formatMoney(v.cost)}</span>
          </div>
          {sales.length > 0 && (
            <div className="what-if">
              <span className="small muted">If you had never sold</span>
              <div className="figure">{formatMoney(v.valueIfKept)}</div>
              <span className={`small delta ${sellingCost > 0 ? "down" : "up"}`}>
                Selling {sellingCost > 0 ? "cost you" : "saved you"}{" "}
                {formatMoney(Math.abs(sellingCost).toFixed(2))}
              </span>
            </div>
          )}
        </div>
        {v.priceSource === "demo" && (
          <Link
            to="/settings"
            className="pill pending"
            title="Add your free Tiingo key in Settings for real data"
          >
            Demo prices, not real market data
          </Link>
        )}
      </div>
      {v.needsOwnKey && (
        <p className="notice" style={{ marginTop: 12 }}>
          You've priced your free stocks with Hindsight's market data, so some lots have no price. Add your
          own free Tiingo key, or switch to demo prices, in <Link to="/settings">Settings</Link>.
        </p>
      )}
      {unpriced.length > 0 && !v.needsOwnKey && (
        <p className="notice" style={{ marginTop: 12 }}>
          No prices for {unpriced.map((lot) => lot.ticker).join(", ")}, so{" "}
          {unpriced.length === 1 ? "it is" : "they are"} left out of the total. Check the ticker symbol.
        </p>
      )}
      <PortfolioValueChart history={v.history} sales={sales} />
    </section>
  );
}

/** The Paid / Value / Gain cells of one lot row. */
function LotMoney({ lot, loading }: { lot?: Schemas["LotValuation"]; loading: boolean }) {
  if (!lot?.priced || !lot.cost || !lot.value || !lot.gain) {
    const text = loading ? "…" : "n/a";
    return (
      <>
        <td className="right muted">{text}</td>
        <td className="right muted">{text}</td>
        <td className="right muted">{text}</td>
      </>
    );
  }
  const up = Number(lot.gain) >= 0;
  return (
    <>
      <td className="right num" title={`${formatMoney(lot.boughtAt ?? "0")} a share`}>
        {formatMoney(lot.cost)}
      </td>
      <td className="right num" title={lot.valueOn ? `On ${formatDate(lot.valueOn)}` : undefined}>
        {formatMoney(lot.value)}
        {lot.valueIfKept && (
          <div className="small muted" title="What the same shares would be worth today">
            {formatMoney(lot.valueIfKept)} if kept
          </div>
        )}
      </td>
      <td className={`right num delta ${up ? "up" : "down"}`}>{formatPercent(lot.gain, lot.cost)}</td>
    </>
  );
}

/**
 * Form for a new lot. While you type, a preview shows what you paid and what it is worth
 * (GET /tickers/{ticker}/lot-value), so mistakes like a wrong ticker or date show up before saving.
 */
function AddLotDialog({ portfolioId, onClose }: { portfolioId: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  const today = new Date().toISOString().slice(0, 10);
  const [form, setForm] = useState({ ticker: "", shares: "", buyDate: "", sellDate: "", stillOwn: true });
  const lot = {
    ticker: form.ticker.trim().toUpperCase(),
    shares: Number(form.shares),
    buyDate: form.buyDate,
    sellDate: form.stillOwn ? null : form.sellDate || null,
  };
  const preview = useLotPreview(useDebounced(lot));
  const add = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/portfolios/{portfolioId}/positions", {
          params: { path: { portfolioId } },
          body: lot,
        }),
      ),
    onSuccess: (saved) => {
      toast.success(`${saved.ticker} added`);
      void queryClient.invalidateQueries({ queryKey: keys.portfolios });
      onClose();
    },
    onError: (error) => toast.error(error.message),
  });
  // A symbol we know has no prices would only show up as "n/a" later, so don't save it.
  const unknownSymbol = preview.error instanceof ApiProblem && preview.error.problem.code === "not_found";
  const ready =
    lot.ticker && lot.shares > 0 && lot.buyDate && (form.stillOwn || lot.sellDate) && !unknownSymbol;

  return (
    <Dialog
      title="Add a lot"
      onClose={onClose}
      footer={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" disabled={!ready || add.isPending} onClick={() => add.mutate()}>
            Add to portfolio
          </button>
        </>
      }
    >
      <div className="row" style={{ flexWrap: "nowrap" }}>
        <div className="field" style={{ flex: 1 }}>
          <label htmlFor="lot-ticker">Stock symbol</label>
          <input
            id="lot-ticker"
            className="input"
            autoFocus
            placeholder="e.g. AAPL"
            value={form.ticker}
            onChange={(e) => setForm({ ...form, ticker: e.target.value.toUpperCase() })}
          />
        </div>
        <div className="field" style={{ width: 120 }}>
          <label htmlFor="lot-shares">Shares</label>
          <input
            id="lot-shares"
            className="input"
            type="number"
            min={1}
            placeholder="10"
            value={form.shares}
            onChange={(e) => setForm({ ...form, shares: e.target.value })}
          />
        </div>
      </div>
      <div className="field">
        <label htmlFor="lot-bought">Bought on</label>
        <input
          id="lot-bought"
          className="input"
          type="date"
          max={today}
          value={form.buyDate}
          onChange={(e) => setForm({ ...form, buyDate: e.target.value })}
        />
      </div>
      <label className="row" style={{ gap: 8, cursor: "pointer" }}>
        <input
          type="checkbox"
          checked={form.stillOwn}
          onChange={(e) => setForm({ ...form, stillOwn: e.target.checked })}
        />
        I still own these shares
      </label>
      {!form.stillOwn && (
        <div className="field">
          <label htmlFor="lot-sold">Sold on</label>
          <input
            id="lot-sold"
            className="input"
            type="date"
            min={form.buyDate || undefined}
            max={today}
            value={form.sellDate}
            onChange={(e) => setForm({ ...form, sellDate: e.target.value })}
          />
        </div>
      )}
      <LotPreviewCard preview={preview} />
    </Dialog>
  );
}

/** The live preview under the add-lot form. */
function LotPreviewCard({ preview }: { preview: ReturnType<typeof useLotPreview> }) {
  if (preview.fetchStatus === "idle" && !preview.data && !preview.error) {
    return <p className="hint">Fill in the symbol, shares and date to see what this lot is worth.</p>;
  }
  if (preview.isLoading) return <div className="preview muted">Looking up prices…</div>;
  if (preview.error) {
    const code = preview.error instanceof ApiProblem ? preview.error.problem.code : undefined;
    const message =
      code === "not_found"
        ? "We couldn't find prices for that symbol. Check the spelling (for example AAPL, not Apple)."
        : code === "tiingo_key_needed"
          ? "You've used your free stocks on Hindsight's market data. Add your own free Tiingo key in Settings (or use demo prices) to price new stocks."
          : code === "price_provider_unavailable"
            ? "Prices are unavailable right now. You can still add the lot."
            : preview.error.message;
    return <div className="preview notice">{message}</div>;
  }
  const v = preview.data!;
  const up = Number(v.gain) >= 0;
  return (
    <div className="preview">
      <div className="line">
        <span>
          Paid {formatMoney(v.boughtAt)} a share on {formatDate(v.buyDate)}
        </span>
        <span className="num">{formatMoney(v.cost)}</span>
      </div>
      <div className="line">
        <span>{v.sellDate ? `Sold on ${formatDate(v.sellDate)} for` : "Worth today"}</span>
        <span className="num">{formatMoney(v.value)}</span>
      </div>
      <div className={`line big delta ${up ? "up" : "down"}`}>
        <span>{up ? "Gain" : "Loss"}</span>
        <span className="num">
          {formatMoney(String(Math.abs(Number(v.gain))))} ({formatPercent(v.gain, v.cost)})
        </span>
      </div>
      {v.priceSource === "demo" && <span className="small muted">Demo prices, not real market data.</span>}
    </div>
  );
}

/** Shows what the report will cost, then requests it (with an Idempotency-Key) and opens it. */
function RunReportDialog({
  portfolio,
  lots,
  onClose,
}: {
  portfolio: Schemas["Portfolio"];
  lots: Schemas["Position"][];
  onClose: () => void;
}) {
  const plan = usePlan();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  // One key per confirmation: a double click or a network retry never charges twice.
  const [idempotencyKey] = useState(() => crypto.randomUUID());
  const tickers = [...new Set(lots.map((l) => l.ticker))];
  const cost = tickers.length;
  const available = plan.data?.creditsAvailable ?? 0;

  const run = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/portfolios/{portfolioId}/hindsight-reports", {
          params: { path: { portfolioId: portfolio.id }, header: { "Idempotency-Key": idempotencyKey } },
          body: { positionIds: lots.map((l) => l.id) },
        }),
      ),
    onSuccess: (accepted) => {
      void queryClient.invalidateQueries({ queryKey: keys.plan });
      void queryClient.invalidateQueries({ queryKey: keys.reports });
      navigate(`/reports/${accepted.id}`);
    },
    onError: (error) => toast.error(error.message),
  });

  return (
    <Dialog
      title="Run a hindsight report"
      onClose={onClose}
      footer={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            className="btn primary"
            disabled={run.isPending || cost > available}
            onClick={() => run.mutate()}
          >
            {run.isPending ? "Starting…" : `Use ${plural(cost, "credit")}`}
          </button>
        </>
      }
    >
      <p className="muted">
        We'll compare what you sold {tickers.join(", ")} for with what the same shares are worth today,
        adjusted for splits.
      </p>
      <div>
        <div className="summary-line">
          <span>Lots</span>
          <span className="num">{lots.length}</span>
        </div>
        <div className="summary-line">
          <span>Cost (1 credit per stock)</span>
          <span className="num">{plural(cost, "credit")}</span>
        </div>
        <div className="summary-line">
          <span>Credits left after</span>
          <span className="num">{plan.isSuccess ? Math.max(available - cost, 0) : "…"}</span>
        </div>
      </div>
      {plan.isSuccess && cost > available && (
        <p className="notice error">
          Your plan has {plural(available, "credit")}. Pick fewer stocks, or ask your plan owner for more
          credits.
        </p>
      )}
    </Dialog>
  );
}
