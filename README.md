# India Real-Time Perishable Yield & Hyperlocal Proximity OS

An enterprise-grade, AI-native platform that helps Indian businesses—bakeries, cloud kitchens, QSRs, supermarkets, fresh-produce retailers, florists, and pharmacies—monetize soon-to-expire or unused time-bound inventory through **autonomous dynamic pricing** and **hyperlocal flash offers**.

> **Project Phase:** Architecture & Foundation Blueprint (Pre-Implementation). Application source code is intentionally deferred until architecture, schema, agent contracts, and API specifications are reviewed and approved.

---

## 1. Core Value Proposition

Perishable inventory loses 100% of its economic value once a shelf-life, batch-expiry, or service-window cutoff passes. Meanwhile, price-sensitive urban consumers within a 500 m – 5 km radius actively seek high-value local deals when notified at the right moment.

**India Real-Time Perishable Yield & Hyperlocal Proximity OS** bridges this gap by combining:
1. **Real-Time Inventory & Expiry Telemetry** from merchant POS/ERP webhooks or manual merchant portal updates.
2. **Autonomous Multi-Agent Orchestration (LangGraph)** across 7 specialized agents that price markdowns dynamically, compute geofenced eligibility, personalize opt-in consumer outreach, detect fraud/abuse, onboard merchants, and continuously learn from redemption outcomes.
3. **Hyperlocal Proximity Engine (PostGIS + Redis Geo)** optimized for dense Indian micro-markets (ward/PIN-code/geohash granularity, walking vs. two-wheeler travel radii, IST operating windows).
4. **India-First Compliance & Privacy Safeguards** aligned with the Digital Personal Data Protection Act (DPDPA 2023), immutable pricing/offer audit trails, and explicit separation between **simulated MVP adapters** and production third-party integrations.

---

## 2. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend API & Services** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic |
| **Spatial & Transactional DB** | PostgreSQL 16 + PostGIS 3.4 |
| **Real-Time State & Geo Cache** | Redis 7+ (Geo sets, sliding-window rate limits, flash-offer inventory locks, pub/sub) |
| **AI & Agent Orchestration** | LangGraph (stateful cyclic/DAG workflows, checkpointing, deterministic guardrails) |
| **Merchant & Ops Web App** | Next.js (App Router), React, TypeScript, Tailwind CSS |
| **Consumer Mobile App** | React Native, Expo, TypeScript |
| **Infrastructure & Tooling** | Docker / Compose (target), environment-driven config, third-party webhook adapters |

---

## 3. Repository Structure

```text
perishable-yield-os/
├── apps/
│   ├── web/                  # Next.js + TypeScript + Tailwind CSS (Merchant & Ops Dashboard)
│   └── mobile/               # React Native + Expo (Consumer Hyperlocal Discovery App)
├── backend/
│   ├── app/
│   │   ├── api/              # FastAPI routers, dependency injection, webhook endpoints
│   │   ├── agents/           # LangGraph graph definition & 7 specialized agent nodes
│   │   ├── core/             # Config, security, logging, audit middleware, constants
│   │   ├── database/         # SQLAlchemy async engine, session factory, Alembic migrations
│   │   ├── integrations/     # Third-party & simulated adapters (POS, UPI, Maps, FCM, WhatsApp)
│   │   ├── models/           # SQLAlchemy ORM + GeoAlchemy2 spatial models
│   │   ├── schemas/          # Pydantic v2 request/response & event payload contracts
│   │   └── services/         # Domain business logic (inventory, reservations, settlements)
│   └── tests/                # Unit, integration, spatial, and agent simulation test suites
├── docs/
│   ├── architecture/
│   │   ├── system-overview.md
│   │   └── database-design.md
│   ├── agents/
│   │   └── agent-architecture.md
│   └── api/
│       └── api-design.md
├── infrastructure/           # Dockerfiles, compose manifests, local PostGIS/Redis init scripts
├── scripts/                  # Seed scripts, synthetic POS/geo load generators, dev utilities
├── .env.example              # Safe environment variable template (never commit real .env)
├── .gitignore                # Git exclusion rules for Python, Node, Expo, secrets, artifacts
└── README.md                 # Project overview and architectural index
```

---

## 4. Architecture Documentation

| Document | Scope |
| :--- | :--- |
| [System Overview](docs/architecture/system-overview.md) | End-to-end architecture, domain boundaries, data flows, India hyperlocal considerations, privacy/DPDPA safeguards, auditability, and simulated vs. production integrations. |
| [Agent Architecture](docs/agents/agent-architecture.md) | LangGraph orchestration topology, shared state schema, guardrails, and full specifications for all **7 autonomous agents** (Orchestrator, Yield Pricing, Proximity & Geofence, Consumer Personalization, Fraud Detection, Merchant Onboarding, Feedback). |
| [Database Design](docs/architecture/database-design.md) | PostgreSQL + PostGIS schema, spatial indexes (`GIST`), Redis keyspaces, row-level auditability, consent/PII handling, and Alembic migration strategy. |
| [API Design](docs/api/api-design.md) | RESTful FastAPI contracts, merchant/consumer/admin surfaces, third-party integration & webhook interfaces, idempotency, rate limiting, and webhook signature verification. |

---

## 5. Seven Autonomous Agents Summary

1. **Orchestrator Agent** — Coordinates the LangGraph execution graph, enforces SLA budgets, routes events (expiry triggers, demand spikes, onboarding requests), and records immutable decision traces.
2. **Yield Pricing Agent** — Computes dynamic markdown curves (INR) using shelf-life decay, unit cost floors, local velocity, and merchant margin guardrails.
3. **Proximity & Geofence Agent** — Resolves PostGIS / Redis Geo eligibility rings (500 m to 5 km), travel-time feasibility, and store pickup capacity windows.
4. **Consumer Personalization Agent** — Matches active flash offers to opted-in consumers using privacy-preserving dietary, category, time-of-day, and notification-fatigue constraints.
5. **Fraud Detection Agent** — Scores anomalies across fake stock inflation, self-dealing/wash reservations, multi-account promo abuse, and GPS spoofing before offer publication or claim fulfillment.
6. **Merchant Onboarding Agent** — Automates merchant catalog normalization, FSSAI/GST metadata validation (simulated in MVP), baseline price-floor setup, and POS connector readiness checks.
7. **Feedback Agent** — Closes the loop post-expiry or post-pickup, attributing sell-through rate, realized margin recovery, waste avoided (kg / INR), and model calibration signals.

---

## 6. Security, Privacy & Simulation Policy

- **Python Runtime:** Strictly target **Python 3.12** for backend services and agent workflows.
- **No Hardcoded Secrets:** All credentials, signing keys, salts, and API tokens are injected via environment variables (`.env`, excluded from Git).
- **Privacy by Design (DPDPA 2023):** Raw GPS coordinates are never persisted in long-term analytics; spatial matching uses quantized geohashes/ephemeral Redis Geo keys with explicit opt-in consent records and salted PII hashes.
- **Simulated Integrations Clearly Isolated:** In the MVP, external POS systems, UPI payment verification, WhatsApp/FCM push dispatch, GST/FSSAI registry checks, and commercial routing APIs run through deterministic **simulated adapters** inside `backend/app/integrations/` behind clean interface protocols.

---

## 7. Next Milestone

1. Provision a Python 3.12 virtual environment and local Docker Compose stack (`PostgreSQL + PostGIS`, `Redis`).
2. Initialize `backend/` project configuration (`pyproject.toml`), FastAPI core settings, and Alembic initial PostGIS migration.
3. Implement simulated integration interfaces and unit-test the LangGraph 7-agent state machine before scaffolding `apps/web` and `apps/mobile`.
