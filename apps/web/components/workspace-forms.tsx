"use client";

import { api, merchantPurposeLabels, type Claims, type MerchantPurpose, type Verification } from "@proofscan/api-client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Copy } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ErrorNote } from "./shared";
import { Button, buttonVariants } from "./ui/button";

type Created = Verification & { guest_url: string };
type RequestDetails = { label: string; claims: Claims };
type MerchantDetails = RequestDetails & { purpose: MerchantPurpose; inventory_ref: string };
type ClaimSuggestions = Claims & { evidence?: Partial<Record<keyof Claims, string>> };

const inspectionGuidance: Record<MerchantPurpose, string> = {
  intake: "Record the device as received. Use the expected specification if you have one.",
  sale: "Use the specifications you plan to advertise, then check the signed report before publishing your listing.",
  return: "Inspect the returned unit and note anything that needs follow-up. Use a handoff for a signed before-and-after comparison.",
};

function optionalNumber(form: FormData, name: string) {
  const value = form.get(name);
  return value ? Number(value) : undefined;
}

export function NewVerification({ onClose, onComplete, listingAssistance }: { onClose: () => void; onComplete: () => void; listingAssistance: boolean }) {
  const client = useQueryClient();
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [listing, setListing] = useState("");
  const [purpose, setPurpose] = useState<MerchantPurpose | "buyer">("buyer");
  const [specs, setSpecs] = useState({ memory: "", storage: "", battery: "" });
  const suggest = useMutation({
    gcTime: 0,
    mutationFn: (text: string) => api<ClaimSuggestions>("/claims/suggest", { listing: text }),
  });
  const evidence = Object.values(suggest.data?.evidence ?? {});
  function applySuggestedClaims() {
    const claims = suggest.data;
    if (!claims) return;
    setSpecs(previous => ({
      memory: claims.memory_gib != null ? String(claims.memory_gib) : previous.memory,
      storage: claims.storage_gb != null ? String(claims.storage_gb) : previous.storage,
      battery: claims.battery_percent != null ? String(claims.battery_percent) : previous.battery,
    }));
  }
  const create = useMutation({
    mutationFn: (data: RequestDetails | MerchantDetails) =>
      api<Created>("purpose" in data ? "/verifications/merchant" : "/verifications", data),
    onSuccess: () => client.invalidateQueries({ queryKey: ["verifications"] }),
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const details = { label: String(form.get("label")), claims: {
      memory_gib: optionalNumber(form, "memory"), storage_gb: optionalNumber(form, "storage"),
      battery_percent: optionalNumber(form, "battery"),
    } };
    create.mutate(purpose === "buyer" ? details : { ...details, purpose, inventory_ref: String(form.get("inventory_ref")) });
  }
  if (create.data) return <div className="dialog-form">
    <div className="verification-success" role="status">
      <div className="icon-tile mint"><Check size={22} aria-hidden /></div>
      <div><h2>{create.data.merchant_purpose ? "Your inspection link is ready" : "Your seller link is ready"}</h2>
        <p>{create.data.merchant_purpose ? "Open the link on the device being inspected or send it directly to the person collecting evidence." : "Send this link directly to the seller."} It expires in 48 hours.</p></div>
    </div>
    <label>Private seller link<input readOnly value={create.data.guest_url} onFocus={event => event.currentTarget.select()} /></label>
    <div className="actions">
      <Button onClick={async () => {
        try { await navigator.clipboard.writeText(create.data.guest_url); setCopied(true); setCopyFailed(false); }
        catch { setCopyFailed(true); }
      }}><Copy size={17} aria-hidden />{copied ? "Copied" : "Copy link"}</Button>
      <a className={buttonVariants({ variant: "outline" })} href={create.data.guest_url} rel="noreferrer">Open seller link</a>
      <Button variant="quiet" onClick={onComplete}>Done</Button>
    </div>
    {copyFailed && <p className="notice" role="status">Select the link above and copy it manually.</p>}
  </div>;
  return <form className="dialog-form" onSubmit={submit}>
    <label>Device name<input data-dialog-autofocus name="label" placeholder="e.g. ThinkPad T14 Gen 3" maxLength={120} required /></label>
    <label>Request type<select value={purpose} onChange={event => setPurpose(event.target.value as MerchantPurpose | "buyer")}>
      <option value="buyer">Buyer verification</option>
      {Object.entries(merchantPurposeLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {purpose !== "buyer" && <><p>{inspectionGuidance[purpose]}</p>
      <label>Inventory reference<input name="inventory_ref" placeholder="e.g. LAP-1042" maxLength={60} required /></label>
      <p>Use your internal asset tag or SKU. The reference stays in your workspace.</p>
    </>}
    <fieldset className="verification-fields"><legend>{purpose === "buyer" ? "Seller’s advertised specs" : "Expected device specs"}</legend>
    <p>Enter the values you want compared with the scan. Unspecified values are optional.</p>
    {listingAssistance && purpose === "buyer" && <details><summary>Suggest claims from listing text</summary>
      <div className="form"><label>Listing text<textarea value={listing} disabled={suggest.isPending} onChange={event => {
        setListing(event.target.value);
        if (suggest.data || suggest.isError) suggest.reset();
      }} maxLength={2400} rows={4} /></label>
        <p>ProofScan looks for explicit memory, storage, and battery health claims. Review the matching text before using the suggestions.</p>
        <Button variant="outline" disabled={listing.trim().length < 8 || suggest.isPending} onClick={() => suggest.mutate(listing)}>Suggest claims</Button>
        <ErrorNote error={suggest.error} />
        {suggest.isSuccess && (evidence.length ? <>
          <ul aria-label="Matching listing text">{evidence.map(source => <li key={source}>{source}</li>)}</ul>
          <Button variant="outline" onClick={applySuggestedClaims}>Use suggestions</Button>
        </> : <p role="status">No explicit claims found. You can enter the values manually.</p>)}
      </div></details>}
    <div className="input-grid">
      <label>Memory (GiB)<input name="memory" type="number" min={1} max={1024} placeholder="16" value={specs.memory} onChange={event => setSpecs({ ...specs, memory: event.target.value })} /></label>
      <label>Largest drive (GB)<input name="storage" type="number" min={1} max={10000000} placeholder="1000" value={specs.storage} onChange={event => setSpecs({ ...specs, storage: event.target.value })} /></label>
      <label>Minimum battery health (%)<input name="battery" type="number" min={0} max={100} placeholder="85" value={specs.battery} onChange={event => setSpecs({ ...specs, battery: event.target.value })} /></label>
    </div>
    </fieldset>
    <ErrorNote error={create.error} />
    <div className="actions"><Button type="submit" disabled={create.isPending}>{purpose === "buyer" ? "Create seller link" : "Create inspection link"}</Button><Button variant="quiet" onClick={onClose}>Cancel</Button></div>
  </form>;
}


