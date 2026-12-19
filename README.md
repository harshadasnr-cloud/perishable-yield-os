# KhaaliNahi — India Real-Time Perishable Yield & Hyperlocal Proximity OS

**Never Let Capacity Go Unused.**

An AI-native platform that helps Indian businesses—bakeries, restaurants, cloud kitchens, QSRs, supermarkets, fresh-produce retailers, florists, cinemas, and pharmacies—monetize soon-to-expire or unused time-bound capacity through dynamic flash offers, real-time reservations, and hyperlocal discovery.

> **Project Phase:** Local MVP & Customer Demo Implementation (Simulated Payments / Synthetic Demo Auth).  
> Production customer OTP registration, independent trust-bundle infrastructure, real payment gateways, and production API hosting are intentionally **not** enabled yet. See [Current Readiness Limits](#7-security-privacy--current-readiness-limits) and [docs/customer-app-local-development.md](docs/customer-app-local-development.md).

---

## 1. Core Value Proposition

Perishable inventory and time-bound capacity (dining tables, cinema seats, surplus food batches) lose 100% of their economic value once the service window or shelf-life cutoff passes. Meanwhile, nearby urban consumers within a 500 m – 5 km radius actively look for high-value local deals when surfaced at the right moment.

**KhaaliNahi (`perishable-yield-os`)** combines:
1. **Merchant Marketplace & Capacity Web App (`frontend/`)** — Merchant auth, store management, capacity windows, flash-offer creation, reservation management, analytics/forecasting views, and QR code redemption scanning.
2. **Customer Mobile App (`mobile/`)** — React Native + Expo (`KhaaliNahi`, Android package `com.khaalinahi.customer`) for discovering nearby dining offers and movies, booking tables/seats, simulated checkout, booking history, cancellation, QR confirmation codes, and opt-in nearby offer push alerts.
3. **FastAPI + PostgreSQL/PostGIS Backend (`backend/`)** — Async SQLAlchemy 2.0, Alembic migrations, tenant-isolated merchant RBAC, transaction-safe dining/movie bookings, idempotency, opt-in Expo push device registration, and guarded local-demo scripts.
4. **Target Architecture & Compliance** — 7-agent LangGraph orchestration blueprint, PostGIS + Redis Geo hyperlocal matching, DPDPA 2023 consent/privacy safeguards, immutable audit trails, and explicit isolation between simulated adapters and production integrations.

---

## 2. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend API & Services** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), AsyncPG, Alembic |
| **Spatial & Transactional DB** | PostgreSQL 16 + PostGIS 3.4 |
| **Real-Time State & Geo Cache** | Redis 7+ (configured; target for Geo sets, rate limits, inventory locks, pub/sub) |
| **AI & Agent Orchestration** | LangGraph (dependency installed; 7-agent architecture documented) |
| **Merchant Web App (`frontend/`)** | React 19, Vite 8, Lucide React, `qrcode.react`, `html5-qrcode` |
| **Consumer Mobile App (`mobile/`)** | React Native 0.88, Expo SDK 58, Expo Router, TypeScript, `expo-location`, `expo-notifications`, `react-native-qrcode-svg` |
| **Mobile Builds & Distribution** | EAS Build (`preview` APK, `production` AAB) or local Gradle `assembleRelease` |

---

## 3. Repository Structure

```text
perishable-yield-os/
├── backend/
│   ├── app/
│   │   ├── api/              # Auth, RBAC, customer demo session, v1 routers (health, auth, marketplace, movies, notifications)
│   │   ├── agents/           # Placeholder for LangGraph 7-agent workflows
│   │   ├── core/             # Config, security, identity email, trust protocol, Redis, logging
│   │   ├── database/         # SQLAlchemy async engine, PostGIS helpers, Alembic migrations
│   │   ├── integrations/     # Placeholder for third-party & simulated adapters
│   │   ├── models/           # ORM models (identity, consumer, offer, capacity, reservation, payment, movie, push_device, audit, feedback, agent)
│   │   ├── schemas/          # Pydantic v2 contracts (auth, health, marketplace, notifications)
│   │   └── services/         # Booking maintenance, identity resolver, nearby offer notifications, trust interfaces
│   ├── scripts/              # Guarded local-demo bootstrap, migration, push-device migration, seed, and backend launcher
│   ├── tests/                # Unit, safety, contract, trust-protocol, schema, and PostgreSQL integration tests
│   └── pyproject.toml
├── frontend/                 # React + Vite Merchant & Ops Web App (offers, stores, capacity, reservations, QR scanner)
├── mobile/                   # KhaaliNahi Expo/React Native Customer App (Android APK/AAB configured via EAS)
│   ├── assets/               # KhaaliNahi icon, adaptive foreground, and light/dark splash assets
│   ├── src/
│   │   ├── app/              # Expo Router screens: home, dining, offers, movies, bookings, profile, auth, checkout
│   │   ├── components/       # Shared UI primitives and bottom tab bar
│   │   ├── contexts/         # In-memory customer session context
│   │   └── services/         # API client, session store, dining reservation, geohash, navigation helpers
│   ├── tests/                # Node test suite for customer journeys
│   ├── app.json              # Expo config (name: KhaaliNahi, package: com.khaalinahi.customer, EAS project ID)
│   ├── app.config.js         # Enforces HTTPS EXPO_PUBLIC_API_URL on EAS/release Android builds
│   └── eas.json              # preview (internal APK) and production (AAB) build profiles
├── apps/                     # Legacy placeholder directories (.gitkeep)
├── docs/
│   ├── architecture/
│   │   ├── system-overview.md
│   │   └── database-design.md
│   ├── agents/
│   │   └── agent-architecture.md
│   ├── api/
│   │   └── api-design.md
│   ├── security/
│   │   └── phase1c3_trust_infrastructure.md
│   ├── customer-app-local-development.md
│   └── customer-app-implementation-checklist.md
├── infrastructure/           # Placeholder for Dockerfiles / compose manifests
├── scripts/                  # Placeholder for root dev utilities
├── .env.example              # Safe environment variable template (never commit real .env)
└── README.md
```

---

## 4. Quick Start (Local Demo)

For full safety rules, isolated database provisioning, migration preflights, and troubleshooting, follow [docs/customer-app-local-development.md](docs/customer-app-local-development.md).

### A. Backend (Isolated Local Demo DB)

Use a separately provisioned loopback PostGIS database named `perishable_yield_os_demo`. The demo scripts never read `.env` or fall back to `DATABASE_URL`.

```powershell
# 1. Run guarded migrations and additive synthetic seed (see docs/customer-app-local-development.md for exact env vars)
cd backend
..\.venv\Scripts\python.exe scripts\bootstrap_local_demo.py --apply   # empty DB -> 1b01c0ffee03
..\.venv\Scripts\python.exe scripts\migrate_local_demo.py --apply     # 1b01c0ffee03 -> 1c34a11c0001
..\.venv\Scripts\python.exe scripts\migrate_local_demo_push_devices.py --apply  # 1c34a11c0001 -> 202612170001
..\.venv\Scripts\python.exe scripts\seed_local_demo.py --apply        # prints synthetic CUSTOMER_DEMO_CONSUMER_ID

# 2. Launch the local demo backend (--phone binds 0.0.0.0:8000 on trusted private Wi-Fi)
$env:APP_ENV = 'development'
$env:LOCAL_SYNTHETIC_TRUST_ENABLED = 'true'
$env:LOCAL_DEMO_DATABASE_URL = '<loopback URL for perishable_yield_os_demo>'
$env:CUSTOMER_DEMO_AUTH_ENABLED = 'true'
$env:CUSTOMER_DEMO_CONSUMER_ID = '<synthetic demo Consumer UUID>'
..\.venv\Scripts\python.exe -m scripts.run_local_demo_backend --phone
```

### B. Merchant Web App (`frontend/`)

```powershell
cd frontend
npm install
npm run dev
```

### C. Customer Mobile App (`mobile/`)

```powershell
cd mobile
npm install
# Physical Android phone on the same private Wi-Fi:
$env:EXPO_PUBLIC_API_URL = 'http://<your-lan-ip>:8000/api/v1'
# Android emulator: http://10.0.2.2:8000/api/v1
npx expo start --lan --clear
```

---

## 5. Building an Installable Android APK (`KhaaliNahi`)

See [mobile/README.md](mobile/README.md) for full details.

`mobile/eas.json` defines two Android profiles:
- `preview` — internal distribution **installable APK** (`"buildType": "apk"`)
- `production` — store-ready **Android App Bundle** (`"buildType": "app-bundle"`)

> **Important:** `mobile/app.config.js` rejects release/EAS builds unless `EXPO_PUBLIC_API_URL` is set to a valid **HTTPS** base URL (no `localhost`, `127.0.0.1`, credentials, query string, or fragment). No production API host or Android signing keystore is committed to this repository.

```powershell
cd mobile
$env:EXPO_PUBLIC_API_URL = 'https://<your-deployed-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx eas-cli login
npx eas-cli build --platform android --profile preview
```

For a **local** APK build (requires Android SDK, `ANDROID_HOME`, and Java 17/21):

```powershell
cd mobile
$env:EXPO_PUBLIC_API_URL = 'https://<your-deployed-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx expo prebuild --platform android
cd android
.\gradlew.bat assembleRelease
# Output: mobile/android/app/build/outputs/apk/release/app-release.apk
```

---

## 6. Architecture & Project Documentation

| Document | Scope |
| :--- | :--- |
| [Customer App Local Development](docs/customer-app-local-development.md) | Isolated demo DB setup, migrations, guarded backend launcher, Expo LAN setup, Android APK/AAB builds, and tests. |
| [Customer App Implementation Checklist](docs/customer-app-implementation-checklist.md) | Build stages, verification status, safety boundaries, and pilot-readiness notes. |
| [Phase 1C.3 Trust Infrastructure](docs/security/phase1c3_trust_infrastructure.md) | Keyring/manifest trust requirements and identity creation gate policy. |
| [System Overview](docs/architecture/system-overview.md) | End-to-end architecture, domain boundaries, India hyperlocal considerations, privacy/DPDPA safeguards, and auditability. |
| [Agent Architecture](docs/agents/agent-architecture.md) | LangGraph topology and specs for the **7 autonomous agents** (Orchestrator, Yield Pricing, Proximity & Geofence, Consumer Personalization, Fraud Detection, Merchant Onboarding, Feedback). |
| [Database Design](docs/architecture/database-design.md) | PostgreSQL + PostGIS schema, spatial indexes (`GIST`), Redis keyspaces, consent/PII handling, and Alembic migration strategy. |
| [API Design](docs/api/api-design.md) | FastAPI REST contracts, merchant/consumer/admin surfaces, idempotency, rate limiting, and webhook verification. |
| [Mobile App README](mobile/README.md) | KhaaliNahi Expo app setup, routes, tests, and Android APK/AAB build guide. |

---

## 7. Security, Privacy & Current Readiness Limits

- **Python Runtime:** Target **Python 3.12** for backend services.
- **No Hardcoded Secrets:** All credentials, signing keys, and API tokens stay in environment variables (`.env` is gitignored). `EXPO_PUBLIC_*` values are embedded publicly in the app bundle and must never contain secrets.
- **Privacy by Design (DPDPA 2023):** Nearby location lookup avoids persisting raw GPS coordinates; push alerts and geo preferences use append-only consent records (`dpdpa-2026-v1`).
- **Identity Creation Gate Remains OFF:** Customer OTP registration is intentionally unavailable until independent email-keyring, durable revision-floor, and authenticated inventory-attestation providers are wired in. Local demo sign-in works only with explicit `APP_ENV=development` and `CUSTOMER_DEMO_AUTH_ENABLED=true`.
- **Simulated Payments Only:** Checkout and refunds in both Dining and Movies flows are recorded in test/simulated mode; no real card/UPI/bank gateway is connected.
- **7 Autonomous Agents:** Documented in `docs/agents/agent-architecture.md`; runtime LangGraph agent implementations under `backend/app/agents/` are planned next milestones.

---

## 8. Running Tests

```powershell
# Backend unit/safety tests (no DB required)
cd backend
..\.venv\Scripts\python.exe -m pytest tests\test_customer_demo_auth.py tests\test_customer_booking_contracts.py tests\test_trust_protocol.py tests\test_trust_interfaces.py tests\test_local_demo_migration_safety.py -q

# Mobile typecheck & customer journey tests
cd ..\mobile
npx tsc --noEmit
node --test tests\dining-reservation.test.mjs
```

PostgreSQL schema and integration tests (`test_phase1b_schema.py`, `test_booking_postgres_integration.py`) require the isolated `perishable_yield_os_test` database configured as described in [docs/customer-app-local-development.md](docs/customer-app-local-development.md).
