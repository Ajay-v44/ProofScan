"use client";

import { api, type BuyerOutcome, type PublicCheckSummary, type SignedReport, type VerificationResult } from "@proofscan/api-client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, ShieldX } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReportDetails } from "./report";
import { EvidenceGallery } from "./evidence-gallery";
import { angleName } from "./photo-capture";
import { ErrorNote, PublicShell } from "./shared";
import { WorkspaceFrame } from "./workspace-frame";
import { Button } from "./ui/button";

export function BuyerReport({ id }: { id: string }) {
  const report = useQuery({ queryKey: ["report", id], queryFn: () => api<SignedReport>("/verifications/" + id + "/report") });
  const recheck = useMutation({
    mutationFn: () => api<{ guest_url: string }>("/verifications/" + id + "/recheck", {}),
  });
  const payload = report.data?.payload;
  const pickup = payload?.pickup;
  const baselineId = pickup?.baseline_verification_id;
  const baseline = useQuery({
    queryKey: ["report", baselineId],
    enabled: Boolean(baselineId) && report.data?.baseline_valid !== false,
    queryFn: () => api<SignedReport>("/verifications/" + baselineId + "/report"),
  });
  return <WorkspaceFrame page="Purchase report"><div className="page-title"><h1>{report.data?.payload.label ?? "Device verification report"}</h1>
    {payload && <p>Captured {new Date(payload.captured_at).toLocaleString()}</p>}</div>
    <ErrorNote error={report.error} />
    {report.isPending && <p role="status">Loading report…</p>}
    {report.data && <div className="report-layout"><section className="panel form">
      <h2>Verification results</h2>
      <ReportDetails report={report.data.payload} photoPath={"/verifications/" + id + "/photos"} />
      {pickup && <section className="flow-section">
        <h3>Pickup comparison</h3>
        <Link href={"/reports/" + pickup.baseline_verification_id}>Open the original signed report</Link>
        {report.data.baseline_valid === false && <p className="notice warning">The original report is no longer valid. Review the new scan on its own.</p>}
        <p>{pickup.changed_hardware.length
          ? "Hardware differences to inspect: " + pickup.changed_hardware.join(", ")
          : pickup.compared_hardware.length ? "No differences in the fields checked." : "No hardware fields were recorded as compared."}</p>
        {!!pickup.compared_hardware.length && <p>Fields checked include {pickup.compared_hardware.join(", ")}.</p>}
        <div className="comparison-views">{pickup.visuals.map(view => {
          const before = baseline.data?.payload.visual_evidence?.find(photo => photo.angle === view.angle);
          const after = payload?.visual_evidence?.find(photo => photo.angle === view.angle);
          return <div key={view.angle}><h4>{angleName[view.angle]}</h4><p>{view.detail}</p>
            <EvidenceGallery thumbnails items={[
              ...(before ? [{ href: "/api/v1/verifications/" + baselineId + "/photos/" + before.id, label: "Original " + view.angle + " view" }] : []),
              ...(after ? [{ href: "/api/v1/verifications/" + id + "/photos/" + after.id, label: "Pickup " + view.angle + " view" }] : []),
            ]} />
          </div>;
        })}</div>
        <p>Check the item in person. Matching readings and photos cannot establish that it is the same physical unit.</p>
      </section>}
    </section><aside className="report-actions">
      <section className="panel form">
        <h2>Report signature</h2>
        <p className={report.data.valid ? "notice good" : "notice warning"}>{report.data.valid ? "Signature verified" : "This signature is no longer valid"}</p>
        <Link className="quiet-link" href={"/verify/" + report.data.payload.report_id}>Open public signature check</Link>
      </section>
      {report.data.valid && report.data.payload.assurance === "COLLECTOR_REPORTED" && <section className="panel form">
        <h2>Check the device at pickup</h2>
        <p>When you have the device in hand, collect fresh readings and photos using a private recheck link. The new report compares them with this one.</p>
        {!recheck.data && <Button variant="outline" disabled={recheck.isPending} onClick={() => recheck.mutate()}>Create pickup recheck link</Button>}
        {recheck.data && <label>Private pickup link<input readOnly value={recheck.data.guest_url} onFocus={event => event.currentTarget.select()} /></label>}
        <ErrorNote error={recheck.error} />
      </section>}
      <ReportFollowUp id={id} report={report.data} />
    </aside></div>}
  </WorkspaceFrame>;
}

function ReportFollowUp({ id, report }: { id: string; report: SignedReport }) {
  const client = useQueryClient();
  const root = "/verifications/" + id;
  const refreshReport = () => client.invalidateQueries({ queryKey: ["report", id] });
  const outcome = useMutation({
    mutationFn: (value: BuyerOutcome | null) => api<void>(root + "/outcome", { outcome: value }),
    onSuccess: refreshReport,
  });
  const publish = useMutation({
    mutationFn: (value: boolean) => api<void>(root + "/public-summary", { published: value }),
    onSuccess: async () => {
      await Promise.all([
        refreshReport(),
        client.invalidateQueries({ queryKey: ["public-summary", report.payload.report_id] }),
      ]);
    },
  });
  return <>
    {report.outcome_available && <section className="panel form">
      <h2>Purchase outcome</h2>
      <label>What did you decide?<select value={report.buyer_outcome ?? ""}
        disabled={outcome.isPending} onChange={event => outcome.mutate((event.target.value || null) as BuyerOutcome | null)}>
        <option value="">Prefer to leave blank</option>
        <option value="bought">Bought it</option><option value="passed">Passed on it</option><option value="deciding">Still deciding</option>
      </select></label>
      {outcome.isSuccess && <p role="status">Outcome saved.</p>}
      <ErrorNote error={outcome.error} />
    </section>}
    {report.summary_allowed && (report.valid || report.summary_published) && <section className="panel form">
      <h2>Public check summary</h2>
      <p>Anyone with the link can see the scan date, platform, and check counts. The seller gave permission for this summary.</p>
      {report.summary_published && <Link className="quiet-link" href={"/summary/" + report.payload.report_id}>Open public summary</Link>}
      <Button variant="outline" disabled={publish.isPending} onClick={() => publish.mutate(!report.summary_published)}>
        {report.summary_published ? "Unpublish summary" : "Publish summary"}
      </Button>
      <ErrorNote error={publish.error} />
    </section>}
  </>;
}

const platformNames = { windows: "Windows", macos: "macOS", android: "Android", ios: "iOS", simulator: "Simulator" };

export function PublicSummary({ id }: { id: string }) {
  const summary = useQuery({
    queryKey: ["public-summary", id], queryFn: () => api<PublicCheckSummary>("/reports/" + id + "/summary"),
    staleTime: 0, gcTime: 0,
  });
  const result = summary.isSuccess && !summary.isFetching ? summary.data : undefined;
  const checks = result?.checks;
  return <PublicShell><section className="panel form">
    <h1>Public check summary</h1>
    {summary.isFetching && <p role="status">Checking report validity…</p>}
    <ErrorNote error={summary.error} />
    {result && !result.valid && <p className="notice warning">This report can no longer be verified.</p>}
    {result?.valid && checks && <>
      <p className="notice good">Report signature verified</p>
      <dl className="technical">
        <dt>Captured</dt><dd><time dateTime={checks.captured_at}>{new Date(checks.captured_at).toLocaleString()}</time></dd>
        <dt>Platform</dt><dd>{platformNames[checks.platform]}</dd>
        <dt>Claims matched</dt><dd>{checks.matched_claims}</dd>
        <dt>Claims differing</dt><dd>{checks.differing_claims}</dd>
        <dt>Claims unavailable</dt><dd>{checks.unavailable_claims}</dd>
        <dt>Seller-observed functional checks</dt><dd>{checks.functional_checks} ({checks.functional_issues} with issues)</dd>
        <dt>Exterior views at capture</dt><dd>{checks.exterior_views}</dd>
      </dl>
      <p>Device readings came from the collector. Check the device in person to confirm its identity and current condition.</p>
    </>}
    {result && <Link className="quiet-link" href={"/verify/" + id}>Open public signature check</Link>}
  </section></PublicShell>;
}

export function VerifyReport({ id }: { id?: string }) {
  const router = useRouter();
  const result = useQuery({ queryKey: ["verify", id], enabled: !!id, staleTime: 0, queryFn: () => api<VerificationResult>("/reports/" + id + "/verify") });
  return <PublicShell wide><div className="signature-lookup">
    <section className="panel form signature-panel">
      <div className="page-title"><span className="icon-tile mint"><ShieldCheck size={21} aria-hidden /></span>
        <h1>Check a report</h1><p>Look up a report ID to check its signature and current validity.</p></div>
      <form className="form" key={id ?? "lookup"} onSubmit={event => {
      event.preventDefault();
      const value = String(new FormData(event.currentTarget).get("report") ?? "").trim();
      if (value === id) void result.refetch();
      else router.push("/verify/" + encodeURIComponent(value));
    }}>
      <label>Report ID<input name="report" defaultValue={id} placeholder="Paste the report ID" required pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}" /></label>
        <Button type="submit" disabled={result.isFetching}>{result.isFetching ? "Checking…" : "Check signature"}</Button>
      </form>
      <ErrorNote error={result.error} />
    </section>
    <aside className="panel signature-help">
      <Image src="/workspace/verify.webp" width={840} height={560} alt="" unoptimized />
      <div><h2>Where to find the ID</h2><p>Open the signed report shared with you and copy its report ID from the signature section.</p></div>
    </aside>
    </div>
    {id && result.isPending && <p role="status">Checking signature…</p>}
    {result.data && <section className="panel form">
      <div className={"icon-tile " + (result.data.valid ? "mint" : "clay")}>{result.data.valid ? <ShieldCheck size={24} aria-hidden /> : <ShieldX size={24} aria-hidden />}</div>
      <div><h2>{result.data.valid ? "Signature verified" : result.data.invalidated ? "Report invalidated" : "Signature could not be verified"}</h2>
        <p>This check covers the integrity and current validity of the signed report. The buyer keeps the detailed readings private.</p></div>
      <details><summary>Technical details</summary><dl className="technical"><dt>Report ID</dt><dd>{result.data.report_id}</dd><dt>Key</dt><dd>{result.data.key_id}</dd><dt>SHA-256</dt><dd>{result.data.digest}</dd><dt>Ed25519 signature</dt><dd>{result.data.signature}</dd></dl></details>
    </section>}
  </PublicShell>;
}
