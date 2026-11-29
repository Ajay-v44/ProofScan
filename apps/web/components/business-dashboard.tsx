"use client";

import { api, ApiError, type BusinessOverview, type BusinessPeriod } from "@proofscan/api-client";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { accountHref } from "./account-navigation";
import { ErrorNote } from "./shared";
import { Button, buttonVariants } from "./ui/button";
import { WorkspaceFrame } from "./workspace-frame";
import "./business-dashboard.css";

const number = new Intl.NumberFormat();
const percentage = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
const shortDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: "UTC" });

function shareRate(period: BusinessPeriod) {
  return period.request_count ? percentage.format(period.shared_request_count / period.request_count) : "Unavailable";
}

function shareDuration(minutes: number | null) {
  if (minutes === null) return "Unavailable";
  if (minutes < 1) return "<1 min";
  return minutes < 60 ? number.format(Math.round(minutes)) + " min" : number.format(Math.round(minutes / 6) / 10) + " hr";
}

function Funnel({ title, note, stages }: { title: string; note: string; stages: [string, number][] }) {
  const total = stages[0][1];
  return <section className="panel form">
    <h2>{title}</h2>
    <p>{note}</p>
    <ol className="business-funnel">{stages.map(([label, count]) => <li key={label}>
      <span>{label}</span><strong>{number.format(count)}</strong>
      <progress aria-label={label} max={Math.max(total, 1)} value={count} />
    </li>)}</ol>
  </section>;
}

function DashboardData({ data }: { data: BusinessOverview }) {
  const { current, previous, trend, verification, handoff, attention } = data;
  const cards = [
    { label: "Completed workflows", value: number.format(current.purchases + current.handoffs),
      detail: number.format(current.purchases) + " verifications · " + number.format(current.handoffs) + " handoffs",
      previous: number.format(previous.purchases + previous.handoffs) },
    { label: "Active merchant workspaces", value: number.format(current.active_merchant_workspaces),
      detail: "Accounts that shared a merchant inspection", previous: number.format(previous.active_merchant_workspaces) },
    { label: "Request-to-share rate", value: shareRate(current),
      detail: number.format(current.shared_request_count) + " of " + number.format(current.request_count) + " mature requests",
      previous: shareRate(previous) },
    { label: "Median time to share", value: shareDuration(current.median_share_minutes),
      detail: "Original verification request to signed report", previous: shareDuration(previous.median_share_minutes) },
    { label: "Variable cost per completion", value: "Unavailable", detail: "Add direct cost data to calculate it." },
  ];
  const max = Math.max(1, ...trend.map(week => week.purchases + week.handoffs));
  return <>
    <section aria-label="Business metrics" className="business-cards">
      {cards.map(card => <article className="panel business-card" key={card.label}>
        <h2>{card.label}</h2>
        <strong className="business-value">{card.value}</strong>
        <p>{card.detail}</p>
        {card.previous !== undefined && <p className="business-previous">Prior period · {card.previous}</p>}
      </article>)}
    </section>
    <section className="panel form">
      <h2>Weekly completions</h2>
      <p>Original verifications and signed return comparisons. Pickup rechecks are shown separately.</p>
      <div className="business-legend" aria-hidden="true"><span>Verifications</span><span>Handoffs</span></div>
      <ul className="business-trend">{trend.map(week => <li key={week.start}>
        <span>From {shortDate.format(new Date(week.start))}</span>
        <div className="business-track" aria-hidden="true">
          <span style={{ width: (100 * week.purchases / max) + "%" }} />
          <span style={{ width: (100 * week.handoffs / max) + "%" }} />
        </div>
        <span>{number.format(week.purchases)} verifications · {number.format(week.handoffs)} handoffs · {number.format(week.pickups)} pickups</span>
      </li>)}</ul>
    </section>
    <div className="business-pair">
      <Funnel title="Verification funnel"
        note="Original requests with 48 hours to finish. An unfiltered view includes requests that never selected a scan platform."
        stages={[["Requested", verification.requested], ["Opened", verification.opened], ["Consented", verification.consented],
          ["Submitted", verification.submitted], ["Shared", verification.shared]]} />
      <Funnel title="Handoff funnel" note="Handoffs created in this period. Return may fall in a later period."
        stages={[["Created", handoff.created], ["Baseline recorded", handoff.baseline], ["Issued", handoff.issued],
          ["Return recorded", handoff.returned], ["Comparison ready", handoff.comparison_ready]]} />
    </div>
    <div className="business-pair">
      <section className="panel form">
        <h2>Needs attention</h2>
        <ul className="business-rows">
          <li><span>Open merchant requests waiting over 24 hours</span><strong>{number.format(attention.merchant_requests_waiting)}</strong></li>
          <li><span>Overdue handoffs</span><strong>{number.format(attention.overdue_handoffs)}</strong></li>
          <li><span>Reports invalidated in this period</span><strong>{number.format(attention.invalidated_reports)}</strong></li>
        </ul>
        <Link href="/admin" className="quiet-link">Open operator tools <ArrowUpRight size={14} aria-hidden /></Link>
      </section>
      <section className="panel form">
        <h2>Workflow follow-through</h2>
        <ul className="business-rows">
          <li><span>Pickup rechecks completed</span><strong>{number.format(current.pickups)}</strong></li>
          <li><span>Receiver acknowledgments in the handoff cohort</span><strong>{number.format(handoff.acknowledged)}</strong></li>
          <li><span>Verification requests declined</span><strong>{number.format(verification.declined)}</strong></li>
          <li><span>Verification requests expired</span><strong>{number.format(verification.expired)}</strong></li>
          <li><span>Reported purchase outcomes</span><strong>{attention.bought} bought · {attention.passed} passed · {attention.deciding} deciding</strong></li>
        </ul>
      </section>
    </div>
  </>;
}

export function BusinessDashboard() {
  const [days, setDays] = useState("28");
  const [platform, setPlatform] = useState("");
  const parameters = new URLSearchParams({ days });
  if (platform) parameters.set("platform", platform);
  const overview = useQuery({
    queryKey: ["admin", "business", days, platform],
    queryFn: () => api<BusinessOverview>("/admin/business?" + parameters),
    gcTime: 0,
  });
  const needsSignIn = overview.error instanceof ApiError && overview.error.status === 401;
  return <WorkspaceFrame page="Business overview">
    <div className="business-header">
      <div className="page-title"><h1>Business overview</h1><p>Track completed checks, partner activity, and where workflows slow down.</p></div>
      <Link href="/admin" className={buttonVariants({ variant: "outline" })}>Operator console</Link>
    </div>
    {needsSignIn ? <section className="panel form">
      <h2>Operator sign-in</h2><Link href={accountHref("sign-in", "/admin/business")} className={buttonVariants()}>Sign in</Link>
    </section> : <ErrorNote error={overview.error} />}
    {!(overview.error instanceof ApiError && [401, 403].includes(overview.error.status)) && <div className="business-content" aria-busy={overview.isFetching}>
      <div className="panel business-controls">
        <label>Period<select value={days} onChange={event => setDays(event.target.value)}>
          <option value="7">Last 7 days</option><option value="28">Last 28 days</option><option value="56">Last 56 days</option>
        </select></label>
        <label>Platform<select value={platform} onChange={event => setPlatform(event.target.value)}>
          <option value="">All platforms</option><option value="windows">Windows</option><option value="macos">macOS</option>
          <option value="android">Android</option><option value="ios">iOS</option><option value="visual">Photo-only handoff</option>
        </select></label>
        <Button variant="outline" disabled={overview.isFetching} onClick={() => void overview.refetch()}>
          <RefreshCw size={16} aria-hidden /> Refresh
        </Button>
      </div>
      {overview.isPending && <p role="status">Loading business metrics…</p>}
      {overview.data && <>
        <p className="business-period">From {shortDate.format(new Date(overview.data.current_start))} UTC · Updated{" "}
          <time dateTime={overview.data.generated_at}>{new Date(overview.data.generated_at).toLocaleString()}</time></p>
        <DashboardData data={overview.data} />
      </>}
    </div>}
  </WorkspaceFrame>;
}
