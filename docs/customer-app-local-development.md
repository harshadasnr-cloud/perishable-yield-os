# KhaaliNahi customer app: local development

The Dining and Movies customer flows use the existing PostgreSQL marketplace data and a new additive migration. All checkout is marked and stored as simulated. No card, bank, email-provider, or payment-provider integration is included.

## Current readiness limits

- Customer OTP registration is intentionally unavailable. The legacy identity inventory is unresolved, the global identity creation gate remains OFF, and the independent manifest/revision/inventory trust adapters are not wired into this repository. Do not work around that gate.
- A local demo session is available only when `APP_ENV=development` is explicitly set, `CUSTOMER_DEMO_AUTH_ENABLED=true` is explicitly set, and `CUSTOMER_DEMO_CONSUMER_ID` explicitly names the synthetic Consumer created by the seed script. If `APP_ENV` is unset, demo auth stays unavailable even though the application settings default to development. It is rejected in test, staging, and production. It creates no User and links no Consumer to a User.
- Optionally, local demo sign-in can require `CUSTOMER_DEMO_LOGIN_EMAIL` and `CUSTOMER_DEMO_LOGIN_PASSWORD` together. The launcher hashes the password with Argon2 in memory and accepts the credentials only for the configured synthetic Consumer. This creates no account and does not enable customer registration. Leave both unset to keep the one-tap demo session.
- The ordinary `uvicorn app.main:app` entrypoint requires independently supplied email-keyring providers and fails closed if they are unavailable. Local development has a separate opted-in launcher, `scripts.run_local_demo_backend`, which uses synthetic-only trust material and accepts requests only against the isolated demo database after its read-only schema/fixture preflight. This local trust path is not production trust and does not enable identity creation.
- Manifest verification checks trust-bundle expiry on each use, limits bundle lifetime to 24 hours, binds issuer and trust domain, enforces `issued_at <= not_before < expires_at`, and bounds/type-checks lifetime and skew. These are protocol primitives only. There is no durable revision-floor implementation or authenticated inventory-attestation provider/verifier. Identity creation remains unavailable.
- The customer inventory migration is `1c34a11c0001` with parent `1b01c0ffee03`. This document does not assert the current live revision; the guarded runner verifies the exact expected head before serving requests.

## Database and migration

Use a separately provisioned local PostGIS database named `perishable_yield_os_demo`. Do not point these commands at `perishable_yield_os` or a production database. Migration `1c34a11c0001` has parent `1b01c0ffee03`; the isolated demo database must already report exactly that parent and have PostGIS installed. Do not stamp or guess a revision. After separately approving the schema change, set `LOCAL_DEMO_MIGRATION_DATABASE_URL` explicitly in the backend terminal without printing it. The dedicated runner refuses other hosts or database names, performs a read-only database/revision/PostGIS check, and repeats it on Alembic's migration connection. It never reads `.env` or falls back to `DATABASE_URL`.

```powershell
cd backend
..\.venv\Scripts\python.exe scripts\migrate_local_demo.py
..\.venv\Scripts\python.exe scripts\migrate_local_demo.py --apply
```

The upgrade adds nullable Dining slot/idempotency fields, booking idempotency, and Movies catalog/showtime/seat/booking/payment/refund tables. Downgrade removes these new tables and added columns, including any data written to them after upgrade. Do not downgrade after real bookings exist without a deliberate data-retention plan.

The seed script does not read `.env`, refuses any database except loopback `perishable_yield_os_demo`, and inserts only missing deterministic synthetic rows. Re-running it adds missing catalog fixtures without updating or deleting existing records, bookings, capacity allocations, or customer rows:

```powershell
# Set LOCAL_DEMO_DATABASE_URL explicitly in this terminal. Never copy DATABASE_URL.
cd backend
..\.venv\Scripts\python.exe scripts\seed_local_demo.py --apply
```

The seed command prints the synthetic Consumer UUID required for `CUSTOMER_DEMO_CONSUMER_ID`. Configure that value only in the local backend process environment. Demo auth is available only with `APP_ENV=development`; it is rejected in test, staging, and production. Do not copy a real Consumer ID.

## Backend

For the local Android demo, set these process variables in the backend PowerShell terminal. Set `LOCAL_DEMO_DATABASE_URL` to the loopback URL for `perishable_yield_os_demo` only; never use `DATABASE_URL` as a fallback. Use the synthetic Consumer UUID printed by the seed script.

```powershell
$env:APP_ENV = 'development'
$env:LOCAL_SYNTHETIC_TRUST_ENABLED = 'true'
$env:LOCAL_DEMO_DATABASE_URL = '<loopback URL for perishable_yield_os_demo>'
$env:CUSTOMER_DEMO_AUTH_ENABLED = 'true'
$env:CUSTOMER_DEMO_CONSUMER_ID = '<synthetic demo Consumer UUID>'
Set-Location -LiteralPath 'C:\Users\CA SIMRAN\OneDrive\Desktop\harshada\Harshada\Projects\perishable-yield-os\backend'
..\.venv\Scripts\python.exe -m scripts.run_local_demo_backend --phone
```

The launcher binds `0.0.0.0:8000` only when `--phone` is explicitly passed. Use it only on a trusted private Wi-Fi network. It refuses non-development mode, non-loopback or non-demo database targets, an unexpected Alembic head, missing PostGIS, existing User rows, and a non-synthetic Consumer. It does not use `.env` or `DATABASE_URL`. The normal production-style entrypoint remains fail-closed without independent trust providers; do not replace those providers with this local synthetic path.

## Mobile

With the backend serving on the host machine, run the Expo app:

```powershell
Set-Location -LiteralPath 'C:\Users\CA SIMRAN\OneDrive\Desktop\harshada\Harshada\Projects\perishable-yield-os\mobile'
$env:EXPO_PUBLIC_API_URL = 'http://192.168.29.234:8000/api/v1'
npx expo start --lan --clear
```

For a physical Android phone, set `EXPO_PUBLIC_API_URL` to the Windows machine's current private LAN address, for example `http://192.168.29.234:8000/api/v1`, then run `npx expo start --lan --clear`. The phone and computer must be on the same trusted private Wi-Fi network, and Windows Firewall must permit private-network access to port 8000. For an Android emulator use `http://10.0.2.2:8000/api/v1`. `EXPO_PUBLIC_API_URL` is public routing configuration, not a credential.

The UI shows onboarding, sign-in/demo notice, Home, Dining, Movies, search, offer and showtime detail, capacity/seat selection, simulated checkout, booking history, cancellation, QR confirmation, profile, and logout. Demo tokens are held in memory and disappear when the app process restarts. The QR contains only a high-entropy random booking code and merchant redemption still validates against PostgreSQL.

### Android release build

The Expo config uses the `KhaaliNahi` display name and Android ID `com.khaalinahi.customer`. Release builds must receive an HTTPS `EXPO_PUBLIC_API_URL` for the deployed customer API at build time. Never use a phone LAN URL or localhost in a distributable build, and never put credentials in this public variable. Original KhaaliNahi launcher, adaptive foreground, and light/dark splash artwork are configured. The repository does not include a production API host or Android signing key.

The `preview` EAS profile is configured to produce an installable APK, and `production` produces an Android App Bundle. An EAS cloud build requires an Expo account/project setup and network access:

```powershell
cd mobile
$env:EXPO_PUBLIC_API_URL = 'https://<your-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx eas-cli build --platform android --profile preview
```

For a local APK with Android SDK/Java installed, generate the native project and assemble a release build:

```powershell
cd mobile
$env:EXPO_PUBLIC_API_URL = 'https://<your-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx expo prebuild --platform android
cd android
.\gradlew.bat assembleRelease
```

The expected artifact is `mobile/android/app/build/outputs/apk/release/app-release.apk`. Prebuild generates the native `android/` project from Expo config; do not hand-edit generated native files.
## Tests

Pure demo-auth, schema-contract, trust-protocol, and migration-target checks can run without a database. PostgreSQL checks use only the separate `perishable_yield_os_test` database configured below; they never fall back to `DATABASE_URL` or connect to `perishable_yield_os_demo`.

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest tests\test_customer_demo_auth.py tests\test_customer_booking_contracts.py tests\test_trust_protocol.py tests\test_trust_interfaces.py tests\test_local_demo_migration_safety.py -q
```

Mobile strict TypeScript check:

```powershell
cd mobile
npx tsc --noEmit
```

## Isolated PostgreSQL test database

Both PostgreSQL test URL variables are explicit allowlists. `PHASE1B_TEST_DATABASE_URL` accepts only `postgresql+asyncpg` at `localhost`, `127.0.0.1`, or `::1` for `perishable_yield_os_test`. Before migrations, the schema fixture also verifies `current_database()`, a read-only transaction, PostGIS, and the actual server IP returned by PostgreSQL is loopback. It then runs Alembic `upgrade head` (never `stamp`).

`LOCAL_DEMO_INTEGRATION_DATABASE_URL` accepts the same driver, loopback hosts, and exact `perishable_yield_os_test` name, then each test rechecks the connected database and PostgreSQL server address. It does not read `DATABASE_URL`. Never point either variable at `perishable_yield_os_demo` or a production database.

The schema tests run DDL migrations; their test DML runs in a transaction that is rolled back. One schema test issues a `DELETE FROM users`, but the fixture rollback prevents that delete from persisting. Integration tests create reservations, bookings and mock payments; cancellation updates booking/payment/allocation statuses, writes mock refund rows, restores capacity, and deletes movie seat-lock rows. They do not delete booking history. Therefore these tests are only safe on `perishable_yield_os_test`. The integration seed is additive and inserts missing deterministic synthetic fixtures only; it never updates or deletes existing rows.

Prepare the dedicated test database using your existing local PostgreSQL role (these commands do not use project `.env` values):

Run `createdb` only if `perishable_yield_os_test` does not already exist. No command here drops, recreates, or resets an existing database.

```powershell
createdb -h 127.0.0.1 -p 5432 perishable_yield_os_test
psql -h 127.0.0.1 -p 5432 -d perishable_yield_os_test -c "CREATE EXTENSION IF NOT EXISTS postgis;"
```

Set both variables to the same locally supplied URL; do not copy `DATABASE_URL` or print the URL:

```powershell
$env:PHASE1B_TEST_DATABASE_URL = '<explicit postgresql+asyncpg loopback URL for perishable_yield_os_test>'
$env:LOCAL_DEMO_INTEGRATION_DATABASE_URL = $env:PHASE1B_TEST_DATABASE_URL
cd backend
..\.venv\Scripts\python.exe -m pytest tests\test_phase1b_schema.py -q
..\.venv\Scripts\python.exe -m scripts.seed_local_demo --integration-test-database --apply
..\.venv\Scripts\python.exe -m pytest tests\test_booking_postgres_integration.py -q
```

The schema suite applies the additive Alembic chain to `head`; the seed command refuses any database except loopback `perishable_yield_os_test` already at `1c34a11c0001` with PostGIS. Do not drop or reset this database between runs. Repeated booking tests leave cancelled history/payment/refund rows in this isolated database while releasing capacity and seat locks.

## EAS release API configuration

The EAS preview and production profiles require `EXPO_PUBLIC_API_URL` during config resolution. Set it in the EAS `preview` or `production` environment for the matching profile. It is a public API base URL and is embedded in the app bundle. The dynamic Expo config rejects missing URLs, embedded credentials, localhost, query/fragment, and non-HTTPS URLs for all Android release builds. Do not put database URLs, signing secrets, or backend credentials in any `EXPO_PUBLIC_` variable. No production API URL is supplied by this repository.
