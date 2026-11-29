import { Link, useNavigate } from "react-router";
import { type Schemas } from "../api/client";
import { useReports } from "../api/queries";
import { TickerChip } from "../components/charts";
import { PageHead, StatusPill } from "../components/ui";
import { formatDateTime, formatMoney, plural } from "../lib/format";

/** The caller's reports from the server (GET /hindsight-reports), newest first. */
export function ReportsPage() {
  const reports = useReports();
  const items = reports.data ?? [];

  return (
    <>
      <PageHead title="Reports" subtitle="What your past sales cost you, one report at a time." />
      <section className="panel">
        {reports.isLoading ? (
          <p className="muted panel-pad">Loading…</p>
        ) : items.length === 0 ? (
          <div className="empty">
            <h3>No reports yet</h3>
            <p>
              Open a <Link to="/portfolios">portfolio</Link>, tick the lots you sold, and run a report.
            </p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Stocks</th>
                  <th>Portfolio</th>
                  <th>Requested</th>
                  <th className="right">Credits</th>
                  <th className="right">Selling cost you</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <ReportRow key={r.id} report={r} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

/** One row; click to open the report. */
function ReportRow({ report }: { report: Schemas["ReportSummary"] }) {
  const navigate = useNavigate();
  const total = report.totalDifference;
  return (
    <tr className="clickable" onClick={() => navigate(`/reports/${report.id}`)}>
      <td>
        <span className="row" style={{ gap: 6 }}>
          {report.tickers.slice(0, 4).map((t) => (
            <TickerChip key={t} ticker={t} />
          ))}
        </span>
      </td>
      <td>{report.portfolioName}</td>
      <td className="num muted">{formatDateTime(report.createdAt)}</td>
      <td className="right num">{plural(report.credits, "credit")}</td>
      <td className={`right num ${total && Number(total) > 0 ? "delta down" : ""}`}>
        {total ? formatMoney(total) : <span className="muted">-</span>}
      </td>
      <td>
        <StatusPill status={report.status} />
      </td>
    </tr>
  );
}
