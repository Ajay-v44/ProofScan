# ProofScan release test report

**29 November 2026 · `production` at `5ab47d719d51ec47fa5796f189ec0452355de3a5`**

**Release sign-off withheld.** Buyer Chat can show specifications and prices for the wrong product, and the enabled AI review can discard an exact match from ProofScan’s own help guides. The current checkout also fails two release checks. Public signup and native distribution require the staging and device evidence in the exit criteria below. The following results certify only the checks that were run on this revision.

## Test coverage and results

Tests used a production Next.js standalone build, local FastAPI, and disposable PostgreSQL 19 databases with synthetic accounts, devices, and pictures. The Windows collector test used real CIM readings from the test machine, with synthetic exterior photos. Live Moonshot checks sent fictional listings and public device questions. GitHub Actions specifies Node 22 and PostgreSQL 17. The local build used Node 26.13.1, Python 3.12.16, and PostgreSQL 19, so CI on its prescribed versions remains a separate gate.

| Area | Result and evidence |
| --- | --- |
| Python and API | **73 passed, zero skipped**, including the pgvector integration test. Ruff lint and mypy passed. Ruff formatting failed on seven files. |
| Database upgrade | Clean install to `0013` and upgrade from `0012` passed. The upgrade fixture confirmed that duplicate legacy open events backfill the earliest timestamp and that the first share timestamp is preserved. `alembic check` passed on both databases. API and web readiness returned HTTP 200. |
| Browser regression | **48 passed, 3 failed** across 51 configured scenarios. Chrome passed 18 of 18, Firefox 15 of 16, and WebKit 15 of 17. The real Windows collector ran in Chrome. The photo-only camera test ran in Chrome and WebKit because the existing fixture needs mobile emulation. |
| Responsive UI and accessibility | 210 viewport checks across 14 routes, three engines, and five screen sizes from 320 × 568 to 1440 × 900 had no document-width overflow or missing main landmark. The matrix included a short landscape viewport. Chrome accessibility scans reported zero automated violations on nine selected screens. Manual exploration and Playwright still found the narrow-screen, recovery-status, and focus problems documented below. |
| Purchase and pickup | API and browser tests exercised consent, scanned readings, photo-only camera access, acceptance and refusal, private report sharing, public signature verification, and report invalidation. A real Windows collector test produced a signed buyer report, created a pickup link, and retrieved the report from Buyer Chat. The matching-photo and changed-reading pickup comparison ran at API level. |
| Handoffs and merchant checks | Exercised owner and receiver views, acknowledgment, return and signed comparison, accessories, repeated handoffs, seller-authorized summary publication and withdrawal, redaction, and business metrics. The browser operator test used an actual allowlisted test account. |
| Account and security | Tested registration, sign-in, recovery, profile changes, deletion and revocation, owner and operator isolation, token and scan-ticket scope and expiry, request limits, validation, and report signature tampering and rotation. Supabase recovery and deletion failures were tested through provider fixtures. |
| AI and computer vision | Tested Buyer Chat routing, refusal, source filtering, pricing abstention, owner-scoped recommendations, guided-scan approval and fallback, provider degradation, and telemetry filtering. Actual FastEmbed generated 384-dimensional vectors and ranked the relevant owned listing first in pgvector while excluding a closer match from another account. Live public search returned sources for a pricing question and a specification question. The pricing response withheld a current range when comparable quotes were insufficient. Image tests covered normalization, quality, angle alignment, and reused frames with a small synthetic sample. |
| Build and packaging | Production web build, workspace typecheck, web lint, desktop frontend build, four mobile configuration tests, and Expo iOS and Android bundle exports passed. Expo Doctor passed 19 of 20 checks. Compose configuration parsed with temporary settings. The local Docker Desktop engine was unavailable for a container startup test. Native Tauri compilation, signed packages, and native installation remain open. |
| Dependency advisories | `uv audit --locked` found no known vulnerabilities or adverse statuses in 112 packages. `npm audit --omit=dev` flagged three moderate entries that trace to one `minimatch` advisory via Expo’s fingerprint dependency. [GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249) |

## Developer findings

P1 findings block public rollout of the affected feature. P2 findings require remediation or an explicit release decision from the responsible owner.

### QA-01 · P1 · Buyer Chat attributes another variant’s prices and specs to the requested phone

**Reproduced with controlled search responses.** Ask for the iPhone 15 Pro display size. Give the search adapter a correctly titled iPhone 15 Pro results page whose snippet mentions the iPhone 15 Pro Max’s 6.7-inch display first and the Pro’s 6.1-inch display second. The answer labels `Display size 6.7 in` as evidence for the Pro. In a separate US fixture, two eligible retailer titles name a refurbished 128 GB iPhone 15 Pro while the snippets assign $449.99 and $479.99 to the base iPhone 15. Buyer Chat published a two-retailer range for the Pro.

**Expected.** Each quoted field is supported for the exact model, variant, configuration, and condition. Mixed evidence without a reliable match leaves the field blank and withholds the range. Bind values to the matching product record or sentence, reject ambiguous results, and recheck the exact quote before allowing it into a price estimate. Test mixed products, trade-in values, financing, accessories, and stale availability as separate fixtures. [Result parsing](../apps/api/proofscan/agent/market.py#L141) · [Chat assembly](../apps/api/proofscan/agent/chat.py#L325)

### QA-02 · P1 · Buyer Chat substitutes unsupported markets and silently drops budget constraints

**Reproduced with controlled catalog and search responses.** With India selected, ask “What does an iPhone 15 Pro cost in Malaysia?” The answer displays India’s launch evidence. The equivalent Canada question correctly asks for a supported market. “Which of my phones is less than $500?” and “Which of my phones is under CAD 500?” both reach catalog retrieval with empty currency and budget fields. “Under $500” applies a USD limit. “Under $499.99” is reduced to $499.

**Expected.** An explicit unsupported market or unhandled currency prompts for clarification. Enforce supported price constraints at the intended currency, precision, and comparison boundary. If the catalog supports only whole units, make its handling of decimal limits explicit. Add held-out wording and follow-up cases across markets. [Market and budget parsing](../apps/api/proofscan/agent/chat.py#L19) · [Catalog eligibility](../apps/api/proofscan/agent/catalog.py#L158)

### QA-03 · P1 · Listing assistance can prefill unsupported claims

**Reproduced at the provider adapter with a controlled response.** Use a fictional listing that states memory, storage, and battery health are unknown. Return valid provider JSON containing 32 GiB, 512 GB, and 95%. The adapter accepts all three as suggestions. A human reviews the suggestions before creating a verification. Four live extraction cases passed on the configured model, including missing and contradictory input. They do not exercise every possible provider answer.

**Expected.** A proposed claim must link to an explicit span in the listing that supports the value and its meaning. Unmatched, ambiguous, and conflicting claims stay empty. Keep human review and display the supporting text alongside each accepted suggestion. [Provider validation](../apps/api/proofscan/providers.py#L39) · [Listing endpoint](../apps/api/proofscan/suggestions.py#L27)

### QA-04 · P1 for enabled AI review · A live review discarded the exact pickup guide

**Reproduced with the configured provider.** Ask “How do I recheck a device at pickup?” with Moonshot review enabled. In one live batch, selection was unavailable and local fallback correctly returned **Compare evidence at pickup**. A separate run received two successful provider responses, but the reviewed answer dropped the guide and asked the user to be more specific. The public price and specification probes in the first batch also fell back to local evidence selection. The separate production-model tool probe succeeded.

**Expected.** An exact, approved first-party guide remains available for a matching help intent. Restrict optional review to cases where it improves evidence selection, distinguish provider fallbacks from explicit rejection, and track correct citation and false abstention rates by intent. [Review and fallback logic](../apps/api/proofscan/agent/chat.py#L231)

### QA-05 · P1 · Release CI fails on Python formatting and Expo dependency checks

**Reproduced.** `ruff format --check apps/api apps/worker` identified `0013_business_workflows.py`, `business.py`, `handoff.py`, `handoff_models.py`, `reports.py`, `verification.py`, and `test_api.py`. Expo Doctor reported expected Expo `~58.1.0` versus installed `58.0.26` and patch mismatches for `expo-dev-client`, `expo-file-system`, `expo-router`, and `expo-splash-screen`. The checks are required in the repository workflow.

**Expected.** Format the named sources, align packages with the supported Expo SDK, and get clean web/API, mobile, Windows, and macOS jobs on the candidate SHA. Check whether the SDK-compatible update also removes the vulnerable `minimatch` version. [Release CI workflow](../.github/workflows/checks.yml)

### QA-06 · P1 before public hosting · Session and abuse controls need a verified production policy

**Confirmed by defensive code review.** Sign-out clears the app cookie. The endpoint does not revoke the underlying session at the application server or contact the hosted identity provider. Password recovery and account deletion have separate invalidation mechanisms. Request size and duration limits and per-account agent quotas exist. The release candidate still needs evidence of distributed ingress throttling around public authentication, guest exchange, and uploads, and of provider spend controls across accounts.

**Expected.** Document and verify sign-out and token revocation for local and hosted sessions. Add route-specific ingress throttling, concurrency limits, and provider budget alerts. Verify these on staging under the production proxy and across replicas. [Session validation and sign-out](../apps/api/proofscan/auth.py#L79) · [Request policy](../apps/api/proofscan/request_policy.py#L66) · [Deployment guidance](deployment/README.md#hosted-environment)

### QA-07 · P2 · Listing redaction leaves private details in the provider request

**Confirmed by defensive code review.** Listing assistance redacts URLs, emails, and phone-like patterns. It still forwards remaining free text, which can contain names, addresses, device serials, or purchase details. Buyer Chat’s curated and owner-scoped evidence paths use different processing rules.

**Expected.** Send candidate claim snippets with the relevant units and context. Verify handling of realistic pasted listings with a synthetic privacy dataset and keep the consent notice aligned with the data actually sent. [Redaction and provider call](../apps/api/proofscan/suggestions.py#L18)

### QA-08 · P2 · Narrow-phone chat layout clips the heading and breaks a navigation label

**Observed at 320 × 568 in Chrome.** Sign in, open Buyer Chat, and submit a question with Enter. In the captured answer view the sticky header partly obscures the **Buyer chat** heading and the bottom navigation wraps the final `s` of **Verifications** onto a line by itself. Whole-page horizontal overflow checks passed.

**Expected.** Keep intact navigation labels and preserve a visible heading when focus moves to the composer. Recheck small portrait viewports, landscape, long text, text scaling, and opening and closing the keyboard on physical devices. [Workspace responsive styles](../apps/web/app/styles.css#L303) · [Chat composer](../apps/web/components/device-advisor.tsx#L156)

### QA-09 · P2 · Recovery can show a stale loading message after password reset succeeds

**Reproduced in Firefox and WebKit during the existing account journey.** Generate a local recovery code, sign out, follow **Forgot password?** and **Use a recovery code**, and submit the new password. The Playwright trace captured **Checking recovery options…** and **Your password has been updated.** at the same time. The strict status assertion failed because both are live status regions. A follow-up confirmed successful reset and sign-in with the replacement password in both engines.

**Expected.** Keep recovery options out of the success state and expose a single actionable status. Assert the exact success message and verify sign-in with the replacement password in each browser engine. [Account UI](../apps/web/components/account-pages.tsx#L108) · [Browser regression](../apps/web/tests/account.spec.ts#L70)

### QA-10 · P2 · WebKit can lose the options button’s focus after closing its dialog

**Reproduced in the workspace browser test and independently in the signed-in workspace.** At phone width, click **Workspace options**, then press Escape. The dialog closes. Playwright waited 15 seconds for the trigger to regain focus in WebKit. Chrome and Firefox passed the same test. The WebKit follow-up returned focus when the dialog had been opened with Enter and lost it when the dialog had been opened with a click.

**Expected.** Return focus to the button that opened the dialog after both pointer and keyboard activation. Keep a reference to the trigger and cover Escape, Close, and outside-click behavior on WebKit and real Safari. [Dialog focus handling](../apps/web/components/ui/dialog.tsx#L16) · [Browser assertion](../apps/web/tests/workspace.spec.ts#L137)

## Release exit criteria

1. **Protect evidence integrity.** Fix QA-01 through QA-04 or disable the affected optional paths for the intended release. Maintain a labeled corpus for exact and nearby models, contradictory sources, missing claims, unsupported markets, stale prices, and out-of-scope queries. Before release, require zero wrong model, price, or owner citations on that corpus. Track citation precision, correct abstention, false refusals, and provider fallback rates. Repeat live cases on the selected models to detect variance and drift. Benchmark resale estimates separately against held-out sold transactions.
2. **Prove deployment behavior.** Obtain clean CI on the release SHA. Verify hosted Supabase signup, email delivery, recovery, logout, deletion and provider cleanup. Run the production Compose topology with Redis, Celery, and Beat. Exercise retention end to end, backup restore, signing-key rotation, ingress limits, and alert delivery. Measure p50 and p95 latency, error rate, provider tokens and spend, and database usage under a representative staging workload. The `0013` downgrade restores the old single-handoff constraint and can fail after repeat handoffs exist. Use a tested forward-fix or restore plan that accounts for writes made after rollout. [Migration](../apps/api/migrations/versions/0013_business_workflows.py#L66) · [Launch gates](release-readiness.md#public-launch-gates)
3. **Prove the supported device matrix.** Test signed Android and iOS builds on phones and tablets, including a low-memory Android, iPad, rotation, text scaling, screen readers, permission denial, background and resume, second-device photography, and install and update. Test the signed Windows and notarized macOS desktop installers, WebViews, and real collectors. Test keyboard navigation, zoom, voice control, touch targets, and real Safari on representative devices. Measure visual comparison on diverse real photos with reliable labels for angle, lighting, wear, and swaps.
4. **Re-run and sign off.** Verify fixes with the documented reproductions. Repeat the functional, AI, privacy, browser, and platform gates on the same build that will ship. Assign each outstanding finding an owner and publish the remaining risks with the release decision.

## Remediation in the working tree

- **QA-01 and QA-02.** Buyer Chat discards numerical facts from mixed-model snippets, withholds disputed specs, and uses eligible retailer quotes for market prices. It asks about an explicit unresolved market and validates common whole-unit budget comparisons, currencies, and ambiguous limits before searching the private catalog.
- **QA-03, QA-04, and QA-07.** Listing suggestions now run inside ProofScan. Buyers see the matched phrases and choose whether to apply the suggestions. Curated help stays available regardless of the optional public-evidence reviewer.
- **QA-05.** Applied Ruff formatting, aligned mobile packages with Expo SDK 58, and pinned the patched minimatch version within Expo Fingerprint. The supported platform jobs in GitHub Actions remain the release gate.
- **QA-06.** Migration `0014` adds access-token revocation across API replicas. The worker removes expired digests. Production has shared Redis limits for sensitive public writes and outbound Moonshot requests. Per-client ingress controls, live hosted authentication, and provider spending controls require staging verification. [Deployment requirements](deployment/README.md#hosted-environment)
- **QA-08 through QA-10.** Adjusted compact navigation and chat sizing, kept recovery steps out of the success state, and restored focus to the workspace options trigger after dismissal. Browser regression cases cover all three changes.

The final API suite passed 93 tests with pgvector enabled. The shared-counter integration test requires a live Redis fixture and is wired into CI. The local Docker engine was unavailable for that test. Fresh migrations and the upgrade from `0013` to `0014` passed schema checks on disposable PostgreSQL. Ruff, mypy, workspace lint and type checks, the standalone web build, desktop frontend build, four mobile configuration tests, Expo Doctor, Expo Fingerprint, and iOS and Android bundle exports passed. Current npm and Python scans reported zero known advisories for the audited dependencies.

The full cross-browser rerun passed 53 of 54 scenarios, including the real Windows collector. A WebKit merchant test timed out in that run. The final build passed all 15 focused Chrome, Firefox, and WebKit scenarios, including the merchant case and the 320-pixel heading and navigation checks. Hosted Supabase, production ingress, Redis with the worker and scheduler, signed installers, and physical mobile and macOS acceptance remain open release gates.
