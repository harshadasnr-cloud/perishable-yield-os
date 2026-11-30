# API & Integration Design Specification

**Framework:** FastAPI (Python 3.12, Pydantic v2, OpenAPI 3.1)  
**Base Prefix:** `/api/v1`  
**Auth:** OAuth2 / JWT Bearer (Merchant, Consumer, Ops Admin) + HMAC-SHA256 (Third-Party Webhooks)

---

## 1. API Design Principles

1. **Versioned, Resource-Oriented Contracts:** Every endpoint lives under `/api/v1` with explicit Pydantic v2 request/response schemas (`backend/app/schemas/`).
2. **Idempotency on All Mutating State Transitions:** Inventory batch ingestion, offer publication, reservation creation, and payment webhooks require an `Idempotency-Key` header (24-hour Redis + DB deduplication).
3. **Zero PII in URLs or Logs:** Phone numbers and coordinates are never placed in query strings for persisted analytics; consumer discovery uses `POST /api/v1/offers/nearby` or ephemeral coordinate headers stripped from access logs.
4. **Explicit Integration Simulation Flags:** Responses and webhook diagnostics surface `"integration_mode": "simulated" | "live"` so clients and auditors always know whether a third-party step used an MVP simulator.

---

## 2. Authentication, Rate Limiting & Error Envelope

### 2.1 Auth Scopes
- `merchant:read`, `merchant:write` — Store profile, catalog, inventory batches, offer overrides, pickup redemption.
- `consumer:read`, `consumer:write` — Nearby discovery, consent toggles, reservations, pickup QR/OTP view.
- `ops:admin` — Fraud quarantine review, audit trace inspection, prior calibration overrides.
- `webhook:pos`, `webhook:payment` — Verified strictly via `X-PYOS-Signature` (HMAC-SHA256 over `timestamp + "." + raw_body`) and `X-PYOS-Timestamp` (`±300s` replay window).

### 2.2 Standard Error Response (`application/problem+json` style)
```json
{
  "error": {
    "code": "INSUFFICIENT_OFFER_STOCK",
    "message": "Only 1 unit remains for this flash offer.",
    "correlation_id": "9f1c2e44-7b1a-4b11-9c0d-123456789abc",
    "details": { "requested": 3, "available": 1 }
  }
}
```

---

## 3. Core API Surface

### 3.1 Health & Platform Metadata
| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/health/live` | Public | Process liveness check |
| `GET` | `/api/v1/health/ready` | Public | Checks PostgreSQL+PostGIS, Redis, and integration adapter mode status |

---

### 3.2 Merchant Onboarding & Catalog (`/api/v1/merchants`)
Triggers **Merchant Onboarding Agent** (`Agent 6`) via Orchestrator.

| Method | Path | Scope | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/merchants/onboard` | `merchant:write` | Submit business details, GSTIN, FSSAI, store coordinates, and initial SKU list; runs KYB (simulated) & catalog normalization. |
| `GET` | `/api/v1/merchants/{merchant_id}/onboarding-status` | `merchant:read` | Returns `OnboardingReadinessReport` (`kyb_status`, `kyb_mode`, normalized SKUs, blocking gaps). |
| `POST` | `/api/v1/stores/{store_id}/catalog/import` | `merchant:write` | Bulk import/normalize SKUs with dietary tags & INR cost floors. |
| `PATCH` | `/api/v1/stores/{store_id}/guardrails` | `merchant:write` | Configure `default_min_margin_pct`, `max_concurrent_pickups`, IST operating hours. |

---

### 3.3 Inventory Ingestion & Autonomous Yield Trigger (`/api/v1/inventory`)
Triggers **Orchestrator -> Yield Pricing -> Proximity & Geofence -> Fraud -> Personalization**.

| Method | Path | Scope | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/stores/{store_id}/batches` | `merchant:write` | Manually ingest or update a perishable batch (`expires_at`, `quantity_initial`, `cost_floor_inr`). Requires `Idempotency-Key`. |
| `POST` | `/api/v1/stores/{store_id}/batches/{batch_id}/trigger-yield` | `merchant:write` | Explicitly invokes the 7-agent LangGraph pipeline to evaluate & publish a flash offer. |
| `GET` | `/api/v1/stores/{store_id}/batches` | `merchant:read` | List active, flashing, depleted, and expired batches. |

**Sample `POST /api/v1/stores/{store_id}/batches/{batch_id}/trigger-yield` Response (`201 Created`):**
```json
{
  "correlation_id": "2c8a4a2e-5f41-4a7d-b8d0-0a9e8b7c6d5e",
  "decision_status": "approved",
  "offer": {
    "offer_id": "7a1d2c3b-4e5f-6789-abcd-ef0123456789",
    "offer_title": "Evening Artisanal Bakery Box (4 pcs)",
    "original_price_inr": "400.00",
    "offer_price_inr": "149.00",
    "discount_pct": "62.75",
    "units_allocated": 6,
    "current_radius_meters": 750,
    "max_radius_meters": 2500,
    "ends_at": "2026-11-29T17:30:00Z",
    "fraud_verdict": "allow"
  },
  "dispatch_summary": {
    "eligible_consumers": 42,
    "suppressed_fatigue_or_consent": 19,
    "notification_mode": "simulated"
  }
}
```

---

### 3.4 Hyperlocal Consumer Discovery & Consent (`/api/v1/offers`, `/api/v1/consumers`)

| Method | Path | Scope | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/offers/nearby` | `consumer:read` | Body contains ephemeral `{lat, lng, radius_meters, dietary_filters, category}`. Coordinates are used in-memory/ephemeral Redis (`TTL 300s`) and never logged raw. |
| `GET` | `/api/v1/offers/{offer_id}` | `consumer:read` | Detailed offer card, pickup window (IST), dietary tags, remaining units, store pickup instructions. |
| `PUT` | `/api/v1/consumers/me/consents` | `consumer:write` | DPDPA consent management (`geo_opt_in`, `push_opt_in`, `whatsapp_opt_in`, `quiet_hours_enabled`, `policy_version`). |
| `DELETE` | `/api/v1/consumers/me` | `consumer:write` | DPDPA right-to-erasure / anonymization request workflow. |

---

### 3.5 Reservations, Simulated UPI & Pickup Redemption (`/api/v1/reservations`)

| Method | Path | Scope | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/reservations` | `consumer:write` | Atomic Redis stock lock + Fraud Agent claim check. Requires `Idempotency-Key`. Returns hold expiry, payment intent (`simulated_upi`), and pickup OTP/QR token. |
| `POST` | `/api/v1/reservations/{reservation_id}/confirm-payment` | `consumer:write` | Confirms payment via `PaymentGatewayProtocol` (simulated deterministic settlement in MVP). |
| `POST` | `/api/v1/reservations/{reservation_id}/redeem` | `merchant:write` | Merchant verifies 6-digit pickup OTP or signed QR payload; marks units `redeemed` and emits attribution event to **Feedback Agent**. |
| `POST` | `/api/v1/reservations/{reservation_id}/cancel` | `consumer:write` | Releases Redis lock atomically if within allowed cancellation window. |

---

### 3.6 Third-Party Integration & Webhook APIs (`/api/v1/integrations`)

Designed cleanly for external partners (POS vendors, payment gateways, notification providers) while providing **sandbox/simulation endpoints** for MVP testing.

| Method | Path | Auth | Simulated in MVP? | Description |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/integrations/webhooks/pos/{provider}` | HMAC-SHA256 | **Yes (`SimulatedPOSAdapter` supported)** | Receives normalized POS inventory/expiry/sale events (`sku_expiring`, `stock_adjusted`, `order_closed`). |
| `POST` | `/api/v1/integrations/webhooks/payments/{provider}` | HMAC-SHA256 | **Yes (`SimulatedUPIAdapter` supported)** | Receives async UPI `payment.captured` / `payment.failed` / `refund.processed` callbacks. |
| `POST` | `/api/v1/integrations/simulate/pos-batch` | `ops:admin` or Dev Mode | **Simulator Only** | Injects synthetic Indian merchant expiring batches (disabled automatically when `APP_ENV=production`). |
| `GET` | `/api/v1/integrations/status` | `ops:admin` | N/A | Reports active mode (`simulated` vs `live`) for POS, Maps, UPI, Push, WhatsApp, and KYB adapters. |

---

### 3.7 Operations, Fraud Review & Audit APIs (`/api/v1/admin`)

| Method | Path | Scope | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/admin/fraud-queue` | `ops:admin` | Lists quarantined offers or throttled accounts with `FraudAssessment.triggered_rules`. |
| `POST` | `/api/v1/admin/fraud-queue/{entity_id}/resolve` | `ops:admin` | Approve or confirm block with mandatory `resolution_reason` written to `audit_logs`. |
| `GET` | `/api/v1/admin/traces/{correlation_id}` | `ops:admin` | Full 7-agent LangGraph decision trace replay (`agent_decision_traces`). |
| `GET` | `/api/v1/admin/impact-metrics` | `ops:admin` / `merchant:read` | Aggregated yield recovered (INR), waste avoided (kg), and sell-through rate (%). |

---

## 4. Third-Party Adapter Protocols (`backend/app/integrations/`)

To guarantee zero vendor lock-in between MVP simulation and live Indian enterprise providers, every external call passes through a Python `Protocol`:

```python
# Conceptual boundary in backend/app/integrations/protocols.py
class POSConnectorProtocol(Protocol):
    async def fetch_expiring_batches(self, store_id: str) -> list[NormalizedBatchEvent]: ...
    async def ack_offer_sync(self, store_id: str, offer_id: str) -> AdapterAck: ...

class SpatialRoutingProtocol(Protocol):
    async def estimate_travel_minutes(
        self, origin: GeoPoint, destination: GeoPoint, mode: Literal["walk", "two_wheeler"]
    ) -> TravelEstimate: ...

class PaymentGatewayProtocol(Protocol):
    async def create_upi_intent(self, reservation_id: str, amount_inr: Decimal) -> PaymentIntentResult: ...
    async def verify_payment(self, provider_txn_ref: str) -> PaymentStatusResult: ...

class NotificationDispatcherProtocol(Protocol):
    async def dispatch_flash_alert(
        self, channel: Literal["push", "whatsapp"], consumer_pseudo_id: str, template_key: str, context: dict
    ) -> DeliveryReceipt: ...

class KYBVerificationProtocol(Protocol):
    async def verify_indian_merchant(self, gstin: str | None, fssai_no: str | None) -> KYBResult: ...
```

- **MVP Behavior:** When `INTEGRATION_DEFAULT_MODE=simulated`, FastAPI dependency injection binds `SimulatedPOSAdapter`, `SimulatedMapsAdapter`, `SimulatedUPIAdapter`, `SimulatedNotificationAdapter`, and `SimulatedKYBAdapter`.
- **Production Cutover:** Replacing any single adapter (e.g., switching `PAYMENT_INTEGRATION_MODE=live` for Razorpay UPI) requires zero changes to `api/`, `services/`, or `agents/`.
