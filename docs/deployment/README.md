# Deployment

## Local Compose

Copy `.env.example` to `.env`, generate the two secrets and set `COMPOSE_DATABASE_URL` to the internal `db` hostname and matching `POSTGRES_*` values. Enable the simulator only when needed.

```powershell
docker compose config --quiet
docker compose build
docker compose up
```

Compose creates a local PostgreSQL volume and starts a one-shot migration before starting the API and worker. The web and API are exposed on loopback. Check `docker compose ps` and `docker compose logs --tail=50` to verify startup.

## Hosted environment

Use HTTPS, a restricted database role on an isolated application database or schema, and separate migration credentials. Grant the runtime role the required table permissions and RLS access. Keep secrets outside the source and image layers. Set `WEB_ORIGIN` to the exact public origin, and use the internal API address when building Next.js. Deploy the worker and a single scheduler with private Redis access. Validate login, seller expiry, certificate trust and public signature verification before routing user traffic.

Set `DEPLOYMENT_ENVIRONMENT=production` for the public release. This requires HTTPS, Supabase Auth, and the simulator disabled. The API can still use your own PostgreSQL server. Complete the [public launch gates](../release-readiness.md#public-launch-gates) before enabling public traffic.

Apply migration `0014` before starting this API and worker. With separate database roles, grant the API `SELECT` and `INSERT` and the worker `SELECT` and `DELETE` on `revoked_sessions`, with matching RLS policies. ProofScan sign-out revokes the presented access token within the app. Password recovery and account deletion retain their broader invalidation behavior. The hourly retention job removes expired token digests.

Production readiness requires Redis. Use a private, persistent Redis 7 database or instance shared by the API replicas, with a separate database or instance per environment. `AUTH_REQUESTS_PER_MINUTE` applies independently to login, registration, recovery, and reset. `GUEST_REQUESTS_PER_MINUTE` and `PHOTO_REQUESTS_PER_MINUTE` bound guest writes and photo uploads. `MOONSHOT_REQUESTS_PER_DAY` bounds outbound model and search requests across all users and resets at midnight UTC. Configure the limits using staging traffic measurements. Keep per-client limits at the public proxy to prevent one client from consuming the shared allowance. Alert on rate-limit and quota-service warnings, and configure a separate provider spending cap before enabling public device research.

Set `SUPABASE_SECRET_KEY` in the server environment for the Auth Admin API. ProofScan deletes the workspace data and revokes app access in one transaction. The worker removes the Supabase identity on the next scheduled run and retries provider failures. Monitor pending rows in `deleted_accounts` with a non-null `provider_retry_at` and watch for hosted deletion retry events. After restoring an older backup, reconcile account deletions against the current deletion records before accepting traffic. [Supabase Auth Admin deletion](https://supabase.com/docs/reference/python/auth-admin-deleteuser)

### Public marketing and downloads

The public pitch is available at `/` and `/home`, with `/` as the canonical URL. The buyer app starts at `/workspace` and the operator dashboard remains at `/admin` for authorized accounts. The presentation at `/home#demo` uses clearly labeled illustrative reports, so it works without signing in or enabling the API simulator.

Set `PROOFSCAN_SITE_URL` to the final public HTTPS origin **before building the web app**. That origin supplies the canonical URL, absolute social image URL, structured data and sitemap. Local or unconfigured builds are excluded from indexing. For `npm run build -w @proofscan/web`, export the values to the web build environment. Compose passes the same values as Docker build arguments. Rebuild the web app when changing them.

| Build variable | Public destination |
| --- | --- |
| `PROOFSCAN_WINDOWS_DOWNLOAD_URL` | Windows installer. The built-in PowerShell collector is linked when the variable is absent. |
| `PROOFSCAN_MACOS_DOWNLOAD_URL` | Signed macOS installer. A setup guide is linked when the variable is absent. |
| `PROOFSCAN_ANDROID_DOWNLOAD_URL` | Public Play Store listing or Android installer. A setup guide is linked when the variable is absent. |
| `PROOFSCAN_IOS_DOWNLOAD_URL` | Public App Store or TestFlight link. A setup guide is linked when the variable is absent. |

Use public HTTPS destinations without private credentials or expiring tokens in those variables. After release, verify that each download reaches the intended package and that `/robots.txt`, `/sitemap.xml`, `/manifest.webmanifest` and the share image respond from the final domain. [Google canonical URL guidance](https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls) · [Next.js metadata and Open Graph](https://nextjs.org/docs/app/getting-started/metadata-and-og-images)

Use `/health/live` for process liveness and `/health` for readiness. Readiness requires the Alembic head packaged with that API version and `SELECT` access to `alembic_version` for the API role. Production readiness also requires Redis. Ingress should only route to ready instances. Use a planned cutover for schema changes because versions with different Alembic heads cannot both report ready against the same database. The application allows five pooled connections and five overflow connections per process by default. Budget `DATABASE_POOL_SIZE` and `DATABASE_MAX_OVERFLOW` across all API replicas and Celery processes against the server connection limit. Plan a migration window for index creation on large tables.

The expiry worker commits batches of up to 250 verification rows. Evidence retention batches remove bytes in a separate transaction from serving requests, preserving photo digests. Keep a single scheduler and monitor worker latency so pending jobs drain. Keep deployment-level connection and request rate limits in place around public traffic.

For Supabase Auth, supply `SUPABASE_URL` for the project and its publishable browser-safe key as `SUPABASE_PUBLISHABLE_KEY`. Use asymmetric JWT signing and set `AUTH_MODE=supabase`. To exercise hosted PostgreSQL, also supply a restricted `DATABASE_URL`. These credentials are available from Supabase Project Settings. Storage provisioning and live integrations require separate validation.

### Account recovery

- Apply Alembic revision `0011` before deploying the account pages. In local mode, sign in, open **Profile**, and choose **Generate recovery code**. Save the code privately. Recovery at `/forgot-password` uses the saved code and a new password. Replacing a code invalidates the previous one. A successful reset consumes the code and revokes existing local sessions.
- In Supabase mode, configure the **Reset Password** email template to display `{{ .Token }}` and link to `{{ .SiteURL }}/reset-password`. Set the Site URL to the HTTPS ProofScan origin. Use the email settings and SMTP delivery appropriate for your project. Test an actual message and one-time code before enabling account recovery publicly. [Supabase email templates](https://supabase.com/docs/guides/auth/auth-email-templates) · [Supabase Auth rate limits](https://supabase.com/docs/guides/auth/rate-limits)

Moonshot inference, hosted storage, store attestation and telemetry services require their own configuration at their integration milestones.
