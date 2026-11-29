import type { Metadata } from "next";
import Link from "next/link";
import { PublicShell } from "../../components/shared";

export const metadata: Metadata = { title: "Privacy in ProofScan" };

export default function PrivacyPage() {
  return <PublicShell>
    <div className="page-title"><h1>Privacy in ProofScan</h1><p>How device readings, photos and report sharing work in the app.</p></div>
    <div className="panel form product-copy">
      <section><h2>What a check collects</h2><p>ProofScan collects the supported device readings shown during consent. A new purchase check includes exterior photos. Keep faces, documents and private labels out of the frame.</p></section>
      <section><h2>What gets shared</h2><p>Sellers can review the purchase report before sharing it. A shared report is available to the requester. Checking its signature by report ID shows validity information and keeps detailed readings and photos private.</p>
        <p>If the seller gives permission and the requester publishes a public check summary, anyone with its link can see the scan date, platform, and check counts. The requester can withdraw the summary.</p>
      </section>
      <section><h2>Photo retention</h2><p>Private photos and their visual descriptors expire according to the workspace’s retention settings. Signed reports preserve the recorded findings and photo digests.</p></section>
      <section><h2>Account deletion</h2><p>Deleting an account removes its workspace records, signed reports, and private links. ProofScan retains the account identifier to prevent old sessions from reopening the workspace, plus existing operator audit entries and aggregate usage totals. Older backups are subject to the deployment’s backup retention window.</p><Link href="/account/delete">Delete your account</Link></section>
      <section><h2>Buyer Chat</h2><p>Buyer Chat uses your shared reports by default. Optional Moonshot comparisons use structured data about the devices, prices and recognized preferences. The ProofScan operator dashboard shows aggregate agent usage.</p></section>
    </div>
  </PublicShell>;
}
