# System Overview — India Real-Time Perishable Yield & Hyperlocal Proximity OS

**Version:** 1.0 (MVP Architecture Blueprint)  
**Target Runtime:** Python 3.12 | FastAPI | PostgreSQL 16 + PostGIS 3.4 | Redis 7 | LangGraph  
**Client Surfaces:** Next.js + TypeScript + Tailwind CSS (`apps/web`), React Native + Expo (`apps/mobile`)

---

## 1. Executive Summary

Indian urban food & retail businesses (artisanal bakeries, QSRs, cloud kitchens, dairy booths, fresh produce vendors, supermarkets, and short-shelf-life pharmacies) routinely suffer **12%–30% end-of-day perishable spoilage** while nearby consumers within 500 m – 5 km remain unaware of real-time surplus.

**India Real-Time Perishable Yield & Hyperlocal Proximity OS** is an AI-native yield recovery and hyperlocal demand-matching operating system. It ingests time-sensitive inventory telemetry, runs a **7-agent LangGraph decision pipeline** to compute safe dynamic markdowns and geofenced flash offers, dispatches consent-gated notifications to nearby consumers, enforces atomic inventory reservation locks, and captures verifiable pickup/settlement feedback.

---

## 2. Architectural Principles

1. **Modular Monolith First, Clean Domain Boundaries:**  
   `backend/app/` separates transport (`api/`, `schemas/`), business services (`services/`), AI workflows (`agents/`), persistence (`models/`, `database/`), cross-cutting security/audit (`core/`), and external/simulated connectors (`integrations/`). Individual high-throughput workers (e.g., geo-broadcast or pricing sweepers) can be extracted later without rewriting domain contracts.
2. **Deterministic Guardrails Around Probabilistic AI:**  
   LLM reasoning never bypasses hard business invariants. Margin floors, maximum discount caps, FSSAI expiry cutoffs, fraud blocks, and DPDPA consent filters are enforced deterministically in Python 3.12 code around LangGraph nodes.
3. **Hyperlocal Spatial Precision Without Surveillance:**  
   Exact store coordinates live in PostGIS (`GEOGRAPHY(Point, 4326)`). Consumer proximity uses ephemeral Redis Geo indexes (short TTL) and quantized geohashes for analytics—never storing historical consumer GPS trails.
4. **Protocol-First Integrations (Simulated vs. Production):**  
   Every external dependency (POS/ERP, Maps/Isochrone, UPI Payments, FCM/WhatsApp, GSTIN/FSSAI KYB) is accessed strictly through Python `typing.Protocol` interfaces in `backend/app/integrations/`, defaulting to deterministic **Simulated Adapters** in the MVP.
5. **End-to-End Auditability:**  
   Every price change, flash offer publication, fraud veto, and claim state transition emits an immutable audit record tied to `correlation_id` and `trace_id`.

---

## 3. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Surfaces"]
        WEB["Merchant & Ops Console<br/>(Next.js + React + TS + Tailwind)"]
        MOB["Consumer Hyperlocal App<br/>(React Native + Expo)"]
        POS["External Merchant POS / ERP<br/>(Webhooks / Simulated Adapter)"]
    end

    subgraph Edge["API & Security Gateway (FastAPI - Python 3.12)"]
        API["REST & Webhook Routers<br/>(JWT Auth, HMAC Verify, Idempotency, Rate Limits)"]
    end

    subgraph Core["Domain & AI Orchestration Core"]
        SVC["Domain Services<br/>(Inventory, Offers, Reservations, Settlements)"]
        LG["LangGraph Multi-Agent Engine<br/>(7 Specialized Autonomous Agents)"]
        GUARD["Deterministic Guardrails<br/>(Margin Floor, Expiry Cutoff, DPDPA Consent)"]
    end

    subgraph Data["Persistence & Real-Time State"]
        PG[("PostgreSQL 16 + PostGIS 3.4<br/>Transactional, Spatial GIST, Audit Logs")]
        RD[("Redis 7<br/>Geo Index, Atomic Stock Locks, Rate Limits")]
    end

    subgraph Integrations["Integration Adapter Layer (Simulated in MVP)"]
        SIM_POS["POS Adapter (Simulated)"]
        SIM_MAP["Maps / ETA Adapter (Simulated)"]
        SIM_PAY["UPI Payment Adapter (Simulated)"]
        SIM_MSG["FCM / WhatsApp Adapter (Simulated)"]
        SIM_KYB["GSTIN / FSSAI Adapter (Simulated)"]
    end

    WEB --> API
    MOB --> API
    POS --> API

    API --> SVC
    SVC --> LG
    LG <--> GUARD
    SVC --> PG
    SVC --> RD
    LG --> PG
    LG --> RD
    SVC --> Integrations
    LG --> Integrations
```

---

## 4. Backend Module Responsibilities (`backend/app/`)

| Package | Responsibility | Key Boundaries |
| :--- | :--- | :--- |
| `api/` | FastAPI routers (`/v1/merchants`, `/v1/inventory`, `/v1/offers`, `/v1/reservations`, `/v1/integrations`, `/v1/admin`), auth dependencies, rate-limit hooks. | No raw SQL or LLM calls inside route handlers; delegates to `services/` and `agents/`. |
| `agents/` | LangGraph state graph, node implementations for all 7 agents, deterministic policy validators, prompt templates (PII-free). | Reads sanitized context; outputs structured decisions (`YieldDecision`, `GeoRing`, `FraudVerdict`). |
| `core/` | Pydantic Settings (`BaseSettings`), JWT/HMAC utilities, structured JSON logging, correlation ID middleware, audit event emitter, exception hierarchy. | Zero domain-specific business rules; pure platform infrastructure. |
| `database/` | Async SQLAlchemy 2.0 engine (`asyncpg`), session lifecycle, Alembic environment, PostGIS helper expressions, LangGraph checkpointer setup. | Single source of DB connectivity and transaction boundaries. |
| `integrations/` | Abstract `Protocol` definitions + **Simulated MVP Adapters** for POS, Maps, UPI, Push/WhatsApp, and KYB registries. | Swappable via environment flags (`*_INTEGRATION_MODE=simulated|live`). |
| `models/` | SQLAlchemy ORM models with GeoAlchemy2 spatial columns, audit tables, and DB constraints. | Pure persistence schema; no HTTP or Pydantic serialization logic. |
| `schemas/` | Pydantic v2 request/response DTOs, webhook payload validators, agent I/O contracts. | Strict input validation, `INR` decimal precision, IST timezone normalization. |
| `services/` | Transactional orchestration: stock ingestion, atomic Redis-backed reservation claiming, QR/OTP pickup verification, audit logging. | Owns DB transactions and bridges `api/` with `agents/` and `integrations/`. |

---

## 5. End-to-End Core Workflows

### 5.1 Real-Time Surplus Ingestion -> Flash Offer Publication
1. **Trigger:** Merchant POS emits an expiring-batch webhook (or merchant updates surplus via `apps/web`), or a scheduled decay sweep detects items within their markdown window (e.g., 3 hours before `expires_at`).
2. **Orchestration:** `InventoryService` persists/updates `inventory_batches` and invokes the LangGraph **Orchestrator Agent**.
3. **Agent Pipeline:**
   - **Yield Pricing Agent** calculates the dynamic INR markdown respecting cost floor (`MIN_MARGIN_FLOOR_PCT`), decay velocity, and time-to-expiry.
   - **Proximity & Geofence Agent** queries PostGIS/Redis Geo to determine optimal radius rings (e.g., 750 m walk-in ring first, expanding to 2.5 km two-wheeler ring) adjusted by store pickup capacity.
   - **Fraud Detection Agent** validates stock plausibility (e.g., flags sudden 10x phantom inventory spikes or suspicious merchant self-buy patterns).
   - **Consumer Personalization Agent** ranks opted-in, non-fatigued consumers inside the active geofence matching dietary/category preferences (e.g., vegetarian/eggless/Jain filters).
4. **Publication & Lock:** Approved flash offer is persisted in PostgreSQL, remaining units are seeded into a Redis atomic counter (`offer:stock:{offer_id}`), and eligible notifications are dispatched via simulated FCM/WhatsApp adapters.

### 5.2 Hyperlocal Discovery -> Atomic Reservation -> Pickup Verification
1. **Discovery:** Consumer opens `apps/mobile`, grants temporary location permission; app sends quantized coordinates (`lat, lng` rounded/checked ephemerally) to `GET /api/v1/offers/nearby`.
2. **Spatial Query:** PostGIS `ST_DWithin` / Redis `GEOSEARCH` returns active offers ordered by distance, expiry urgency, and discount value.
3. **Atomic Claim:** Consumer reserves 1–N units (`POST /api/v1/reservations` with `Idempotency-Key`). Redis `DECRBY` (Lua atomic check-and-decrement) prevents overselling during flash concurrency; PostgreSQL creates a `PENDING_PICKUP` reservation with a short hold TTL and a 6-digit pickup OTP / signed QR payload.
4. **Settlement & Pickup:** In MVP, UPI payment intent is handled by the **Simulated UPI Adapter**. At the store counter, merchant scans QR / verifies OTP (`POST /api/v1/reservations/{id}/redeem`), marking units `REDEEMED`.
5. **Feedback Loop:** **Feedback Agent** records actual sell-through, time-to-claim, waste avoided (kg & INR), and updates merchant/category elasticity priors.

---

## 6. India-Specific Domain Design

- **Currency & Tax Semantics:** All monetary fields use `NUMERIC(12, 2)` in **INR** (never floats), explicitly tracking `mrp_inr`, `cost_floor_inr`, `offer_price_inr`, and GST-inclusive display price.
- **Timezone & Operating Windows:** All business cutoffs (e.g., bakery 21:30–23:00 IST clearance, lunch tiffin 14:30 IST cutoff) evaluate in `Asia/Kolkata` (`IST`, UTC+05:30) while storing UTC timestamps (`TIMESTAMPTZ`) in PostgreSQL.
- **Dietary & Cultural Metadata:** First-class attributes for Indian F&B (`veg`, `non_veg`, `vegan`, `eggless`, `jain_friendly`, `fssai_license_no`).
- **Dense Urban Radii:** Default geofence tiers reflect Indian neighborhood density (`500 m` hyperlocal walk, `1.5 km` quick walk/cycle, `3 km`–`5 km` two-wheeler pickup), rather than car-centric 20 km radii.

---

## 7. Security, Privacy (DPDPA 2023) & Auditability Safeguards

| Safeguard | Implementation Design |
| :--- | :--- |
| **No Hardcoded Secrets** | All secrets loaded via `pydantic-settings` from environment variables; `.env` excluded in `.gitignore`. |
| **Webhook Integrity** | Inbound POS and payment webhooks require HMAC-SHA256 signature headers + timestamp replay tolerance (`±300s`). |
| **Consent-First Outreach** | Every notification dispatch checks `consumer_consents` (`push_opt_in`, `whatsapp_opt_in`, `geo_opt_in`, `policy_version`). |
| **Location Minimization** | Consumer live coordinates are held in Redis with `EPHEMERAL_LOCATION_TTL_SECONDS=300` and never written raw to analytics or LLM prompts; analytics store 7-char geohash (~150 m cell) only. |
| **PII Isolation from LLMs** | LangGraph agent prompts receive pseudonymous UUIDs, category tags, and aggregate neighborhood metrics—never phone numbers, names, emails, or exact home coordinates. |
| **Immutable Audit Trail** | `audit_logs` and `agent_decision_traces` are append-only tables capturing actor, action, before/after state hashes, pricing rationale, and `correlation_id`. |

---

## 8. Simulated vs. Production Integrations Matrix

In the MVP phase, external third-party systems are **explicitly simulated** behind typed adapters so the full end-to-end OS can be tested deterministically without live vendor credentials or financial risk.

| Capability | MVP Simulated Adapter | Production Target Partners | Integration Boundary |
| :--- | :--- | :--- | :--- |
| **Merchant POS / ERP** | `SimulatedPOSAdapter` (replays synthetic SKU/expiry batches & stock decrements) | Petpooja, UrbanPiper, Ginesys, Shopify POS | `POSConnectorProtocol` + normalized webhook schema |
| **Maps & Travel ETA** | `SimulatedMapsAdapter` (Haversine + Indian urban speed heuristic by time-of-day) | MapmyIndia (Mappls), Google Maps Routes API, OSRM | `SpatialRoutingProtocol` |
| **UPI / Payments** | `SimulatedUPIAdapter` (instant deterministic intent/webhook state machine) | Razorpay, Cashfree, NPCI UPI Autopay/Intent | `PaymentGatewayProtocol` |
| **Push & WhatsApp** | `SimulatedNotificationAdapter` (structured log + DB delivery receipt table) | Firebase Cloud Messaging (FCM), Meta/Gupshup WhatsApp API | `NotificationDispatcherProtocol` |
| **Merchant KYB** | `SimulatedKYBAdapter` (format validation for 15-char GSTIN & 14-digit FSSAI) | Protean/NSDL GST API, FoSCoS FSSAI Registry | `KYBVerificationProtocol` |
| **LLM Inference** | `SimulatedLLMMode` (deterministic rule-backed fallback) or configured LLM | Gemini / OpenAI / Anthropic via LangGraph | `LLMProviderFactory` |
