# KhaaliNahi customer app implementation checklist

## Assessment

- [x] Inspect repository, existing API/models/migrations/tests, Expo version and current working-tree changes.
- [x] Confirm the current identity creation gate remains OFF and production identity infrastructure is not present.
- [x] Identify existing Dining inventory (`FlashOffer`, `CapacityWindow`, `CapacityAllocation`) and public reservation/payment authorization gaps.
- [x] Confirm Movies booking has no existing domain models or API.

## Build stages

- [x] Add additive Dining idempotency/slot support and Movies schema/API; prepare but do not run a migration.
- [x] Add customer-only local demo session, without creating User/Consumer records or changing merchant token behavior.
- [x] Secure customer booking/history/cancel APIs; retain merchant redemption and merchant APIs.
- [x] Add test-mode payment, QR confirmation and server-side redemption/validation.
- [x] Build Expo discovery, details, checkout, ticket and history flows backed by APIs.
- [x] Add explicit synthetic seed procedure; never reset or seed automatically.
- [x] Run isolated unit tests and TypeScript checks; PostgreSQL concurrency tests remain skipped without the explicit demo-test database URL.
- [ ] Run lint checks (blocked: Expo CLI could not bootstrap ESLint without registry access; no dependency was added).
- [x] Document run commands and external startup/migration prerequisites.
- [x] Set KhaaliNahi Android display name, app scheme, package identifier, version code, and APK/AAB build profiles.

## Verification notes

- Backend focused suite after Phase 2 hardening: 109 passed, 2 PostgreSQL integration tests skipped.
- Mobile `npx tsc --noEmit`: passed.
- Backend `compileall`: passed.
- Expo Metro started in web mode and reported `Waiting on http://localhost:19007`; an HTTP status probe from this environment timed out, so the UI/API connection was not verified.
- Trust protocol now checks bundle expiry on each manifest signature verification, limits trust bundles to 24 hours, binds expected issuer and trust domain, enforces timestamp ordering, and bounds/type-checks lifetime and skew. Inventory attestation remains a provider contract only.
- Local demo auth is rejected outside `APP_ENV=development`; no OTP route was connected.
- Resolver creation no longer accepts a caller-supplied boolean and requires a short-lived capability. No production trust validator issues capabilities, so the gate remains OFF; tests use a private synthetic fixture only.
- `npm audit` could not reach registry.npmjs.org in this environment. Offline audit has no authoritative advisory data; the prior 3 moderate findings remain unresolved.
- ESLint is absent; lint was not run and no dependency was installed.
- No database connection or migration was performed. The prepared migration is not applied.
- Android release assets are now branded. Release remains blocked by missing Android SDK/ADB and the unconfigured production HTTPS API URL.
- Backend application startup still requires independently trusted keyring/manifest providers; no provider or bypass was added. Durable revision-floor integration and authenticated inventory attestation remain prerequisites.
- Added a separate local demo migration runner requiring its own explicit loopback-only URL, exact parent revision and PostGIS preflight; it was not executed.

## Safety boundaries

- No `.env` contents, credential values, database connections, migrations, destructive Git actions, real payment/email services, production customer registration, or automatic Consumer linking.
- Existing modified and untracked files from earlier milestones are preserved.

## Milestone 2 verification (2026-12-10)

- Backend independent tests: 151 passed; one async engine pooling test was deselected after Windows Application Control blocked the asyncpg native `pgproto` DLL. Re-running it without this exclusion fails for that environment reason.
- Phase 1B PostgreSQL schema checks require `PHASE1B_TEST_DATABASE_URL`; it is not configured, so eight checks could not start. The customer PostgreSQL integration tests require `LOCAL_DEMO_INTEGRATION_DATABASE_URL`; it is not configured, so four integration tests were skipped. No database was contacted.
- Mobile journey tests: 20 passed. `npx tsc --noEmit` passed. Expo config reports the expected name, slug, scheme, Android package and version code.
- Lint could not run: Expo attempted to bootstrap ESLint, but registry access is disabled. No dependency was added.
- No APK or Android bundle was generated: Android SDK/ADB are absent. Java is present. Expo export failed in the OneDrive workspace with a Metro EINVAL readlink error on app.json. The preview APK profile is configured but needs an EAS project and production HTTPS API URL. Original icon/adaptive/splash assets are configured.
- Pilot readiness: not ready for real-world pilot. Local synthetic demo flows are implemented; production customer authentication/trust infrastructure and live database concurrency verification remain unavailable.