# Agent Architecture — 7-Agent LangGraph Multi-Agent System

**Orchestration Engine:** LangGraph (`StateGraph` with PostgreSQL Checkpointing)  
**Target Runtime:** Python 3.12  
**Design Goal:** Autonomous, auditable, latency-bounded dynamic yield optimization and hyperlocal matching with deterministic financial, spatial, and privacy guardrails.

---

## 1. Orchestration Philosophy

Rather than a single monolithic prompt, the platform uses **LangGraph** to model business workflows as explicit stateful graphs composed of **7 specialized autonomous agents**.

Key architectural rules:
- **Structured State & Contracts:** Agents communicate exclusively through a strongly typed `YieldOSGraphState` (`TypedDict` / Pydantic v2 models)—never free-form unstructured text.
- **Hybrid Intelligence (Deterministic Math + LLM Reasoning):** Numerical operations (PostGIS distances, GST/margin floor arithmetic, Haversine/isochrone bounds, statistical fraud z-scores) execute in deterministic Python 3.12 tools; LLMs synthesize ambiguous trade-offs (e.g., bundling copy, catalog taxonomy normalization, merchant onboarding gap resolution, qualitative anomaly explanations).
- **Hard Guardrail Veto Layer:** Even if an LLM node proposes an aggressive discount or broad broadcast, downstream deterministic validators enforce `offer_price_inr >= cost_floor_inr * (1 + min_margin_pct)`, `fraud_score < block_threshold`, and DPDPA consent rules.
- **Full Decision Traceability:** Every node execution appends a `NodeTraceEntry` (inputs hash, output decision, latency ms, model/rule mode, rationale) persisted to `agent_decision_traces`.

---

## 2. LangGraph Workflows & Topology

The platform runs **three primary graph entrypoints** coordinated by the **Orchestrator Agent**:

1. **Live Yield & Flash-Offer Graph** (triggered on inventory expiry threshold, POS stock update, or demand decay).
2. **Merchant Onboarding Graph** (triggered when a new business registers or uploads an initial SKU catalog).
3. **Post-Window Feedback & Calibration Graph** (triggered when an offer window closes, sells out, or expires).

```mermaid
flowchart TD
    TRIGGER(["Event Trigger:<br/>Expiry Window / POS Update / Onboarding / Offer Close"]) --> ORCH["1. Orchestrator Agent<br/>(Route, Budget SLA, Context Hydration, Trace Init)"]

    ORCH -->|Onboarding Flow| ONB["6. Merchant Onboarding Agent<br/>(Catalog Normalize, Simulated KYB, Floor Setup)"]
    ONB --> ORCH

    ORCH -->|Live Yield Flow| PRICE["2. Yield Pricing Agent<br/>(Decay Curve, Elasticity, INR Margin Floor)"]
    PRICE --> GEO["3. Proximity & Geofence Agent<br/>(PostGIS Rings, Pickup Capacity, ETA)"]
    GEO --> FRAUD["5. Fraud Detection Agent<br/>(Stock Spike, Self-Dealing, GPS Spoof Check)"]

    FRAUD -->|Flagged / Blocked| VETO["Deterministic Quarantine & Alert<br/>(Audit Log + Ops Review)"]
    FRAUD -->|Approved| PERS["4. Consumer Personalization Agent<br/>(DPDPA Consent, Veg/Jain Match, Fatigue Cap)"]

    PERS --> PUBLISH["Commit Offer + Redis Stock Lock + Simulated Dispatch"]

    ORCH -->|Post-Window Flow| FDBK["7. Feedback Agent<br/>(Sell-Through, Waste Avoided, Prior Calibration)"]
    FDBK --> END_NODE(["Persist Trace & Metrics"])
    VETO --> END_NODE
    PUBLISH --> END_NODE
```

---

## 3. Shared LangGraph State Schema (`YieldOSGraphState`)

```python
# Conceptual contract (to be implemented in backend/app/agents/state.py)
class YieldOSGraphState(TypedDict):
    correlation_id: str
    workflow_type: Literal["live_yield", "merchant_onboarding", "post_window_feedback", "claim_risk_check"]
    merchant_id: str
    store_id: str
    batch_id: str | None
    offer_id: str | None

    # Hydrated Domain Snapshots (PII-stripped)
    inventory_snapshot: dict
    store_geo_context: dict
    historical_priors: dict

    # Agent Outputs
    pricing_decision: dict | None       # Yield Pricing Agent
    geofence_plan: dict | None          # Proximity & Geofence Agent
    fraud_assessment: dict | None       # Fraud Detection Agent
    audience_matches: list[dict]        # Consumer Personalization Agent
    onboarding_report: dict | None      # Merchant Onboarding Agent
    feedback_summary: dict | None       # Feedback Agent

    # Control & Audit
    sla_deadline_ms: int
    guardrail_violations: list[str]
    decision_status: Literal["approved", "quarantined", "rejected", "completed"]
    trace_entries: list[dict]
```

---

## 4. Detailed Responsibilities of the Seven Autonomous Agents

### 4.1 Agent 1: Orchestrator Agent
- **Role:** Chief workflow router, SLA governor, and graph state supervisor.
- **Triggers:**
  - `inventory.expiring_soon` / `inventory.pos_updated`
  - `merchant.onboarding_submitted`
  - `reservation.anomaly_check`
  - `offer.window_closed`
- **Inputs:** Event envelope (`correlation_id`, `workflow_type`, entity IDs), system load state, agent SLA budget (`AGENT_ORCHESTRATION_TIMEOUT_MS=4500`).
- **Core Responsibilities:**
  1. Validate event idempotency so duplicate POS webhooks do not trigger double markdowns.
  2. Hydrate sanitized context from PostgreSQL/Redis (stripping consumer PII before graph execution).
  3. Select the execution path (e.g., skip Onboarding on live yield; fast-path Fraud check on reservation claim).
  4. Enforce per-node timeout fallbacks (if LLM inference degrades or times out, fall back gracefully to deterministic policy mode and tag `fallback_used=True`).
  5. Aggregate final decision status (`approved`, `quarantined`, `rejected`) and flush `agent_decision_traces`.
- **Outputs:** Routed graph execution plan, final `OrchestratorVerdict`, immutable trace bundle.
- **Guardrails & Failure Mode:** Never permits an offer publication without both `pricing_decision` and a passing `fraud_assessment` (`risk_score < 0.70`).

---

### 4.2 Agent 2: Yield Pricing Agent
- **Role:** Dynamic markdown and salvage-value strategist.
- **Inputs:** `mrp_inr`, `base_selling_price_inr`, `cost_floor_inr`, `quantity_available`, `manufactured_at`, `expires_at`, `category` (bakery, dairy, produce, prepared_meal, pharmacy), store closing time (IST), and category price-elasticity priors from the Feedback Agent.
- **Core Responsibilities:**
  1. Compute time-decay urgency ratio $u = 1 - \frac{t_{\text{remaining}}}{t_{\text{window}}}$.
  2. Generate stepped markdown schedules (e.g., `25% off` at T-4h -> `45% off` at T-2h -> `65% off` at T-45m) tuned to clear inventory before hard FSSAI/quality cutoff.
  3. Recommend bundle packaging when single-unit value is low (e.g., "Assorted Evening Bakery Box — ₹149 instead of ₹380") to raise average order value and simplify merchant counter handoff.
  4. Respect GST-inclusive pricing conventions in India (clean consumer prices ending in ₹9 or ₹0, e.g., ₹99, ₹140).
- **Outputs:** `YieldPricingDecision` (`offer_price_inr`, `discount_pct`, `bundle_strategy`, `price_step_schedule`, `expected_sell_through_prob`, `pricing_rationale`).
- **Guardrails:**
  - Hard floor: `offer_price_inr >= max(cost_floor_inr, mrp_inr * (1 - MAX_FLASH_DISCOUNT_PCT / 100))`.
  - Never prices below ₹19 or above `base_selling_price_inr`.
  - No predatory/below-cost dumping beyond merchant-configured `min_margin_floor_pct`.

---

### 4.3 Agent 3: Proximity & Geofence Agent
- **Role:** Hyperlocal spatial optimizer and store capacity planner.
- **Inputs:** Store `GEOGRAPHY(Point, 4326)`, city/zone density tier, current time-of-day (IST traffic factor), `expires_at`, remaining pickup slots at store counter, and active consumer density from Redis Geo (`GEOSEARCH` counts only—no PII).
- **Core Responsibilities:**
  1. Determine concentric geofence expansion rings (e.g., Ring 1: `750 m` walking radius for first 20 min; Ring 2: `2000 m` cycle/two-wheeler; Ring 3: up to `5000 m` if clearance velocity lags).
  2. Validate **pickup feasibility**: ensures `estimated_travel_time + counter_buffer < time_to_expiry` using `SpatialRoutingProtocol` (simulated urban speed matrix in MVP).
  3. Prevent store counter bottlenecks by capping concurrent flash reservations per 15-minute pickup slot.
  4. Detect overlapping competing flash offers in the same ward/PIN code to advise on radius narrowing or bundle differentiation.
- **Outputs:** `GeofencePlan` (`initial_radius_meters`, `max_radius_meters`, `expansion_schedule`, `pickup_window_end`, `max_concurrent_claims`, `estimated_reachable_audience`).
- **Guardrails:**
  - Hard cap `max_radius_meters <= DEFAULT_MAX_GEOFENCE_RADIUS_METERS` (5,000 m default).
  - Never emits offers if remaining time is less than minimum safe pickup travel buffer (default 15 minutes).

---

### 4.4 Agent 4: Consumer Personalization Agent
- **Role:** Consent-first relevance ranker and notification fatigue protector.
- **Inputs:** `YieldPricingDecision`, `GeofencePlan`, offer metadata (category, `dietary_tags`: `veg`, `eggless`, `jain`, `gluten_free`), and anonymized consumer preference profiles inside the geofence.
- **Core Responsibilities:**
  1. Filter strictly to consumers with active DPDPA opt-in (`geo_opt_in=True` and channel opt-in for `push` or `whatsapp`).
  2. Enforce hard dietary & allergen compatibility (never send non-veg flash deals to `veg_only` or `jain_friendly` profiles).
  3. Score affinity using recency, category affinity, historical discount sensitivity, and walking-distance convenience.
  4. Apply **Notification Fatigue Caps** (e.g., max 2 flash push alerts/day, max 3 WhatsApp alerts/week, quiet hours 22:30–07:30 IST unless user opted into late-night clearance).
  5. Generate concise, multilingual-ready offer copy hints (English / Hinglish / regional template keys) without exposing merchant cost data.
- **Outputs:** `AudienceDispatchPlan` (`ranked_consumer_ids`, `channel_assignments`, `template_key`, `suppressed_count_by_reason`).
- **Guardrails:**
  - Zero raw PII (`phone`, `email`, `name`, exact `lat/lng`) enters LLM context; agent operates solely on `consumer_pseudo_id` and preference vectors.
  - Hard block if `consent_policy_version` is outdated or revoked.

---

### 4.5 Agent 5: Fraud Detection Agent
- **Role:** Real-time marketplace integrity, anti-abuse, and anomaly guardian.
- **Inputs:** Merchant historical baseline volume, incoming batch quantity & discount request, reservation velocity, device/account graph signals (salted device hash, IP subnet hash, reservation-to-no-show ratio), and consumer GPS jump velocity.
- **Core Responsibilities:**
  1. **Merchant-Side Fraud Checks:**
     - *Phantom Surplus / Bait-and-Switch:* Flags merchants repeatedly listing 50+ units at 70% off and canceling at pickup.
     - *Fake MRP Inflation:* Compares declared `mrp_inr` against category median and merchant's 30-day POS baseline.
     - *Self-Dealing / Promo Washing:* Detects high overlap between merchant staff devices/UPI IDs and reservation claimants.
  2. **Consumer-Side Fraud Checks:**
     - *GPS Spoofing / Teleportation:* Flags impossible velocity jumps between consecutive geospatial pings (`> 120 km/h` urban jump in < 5 min).
     - *Hoarding / No-Show Griefing:* Throttles accounts with repeated unredeemed reservations locking out genuine buyers.
     - *Multi-Account Sybil Rings:* Flags clustered claims from identical device fingerprints or UPI handle prefixes.
- **Outputs:** `FraudAssessment` (`risk_score` `0.0–1.0`, `verdict`: `allow | challenge | quarantine | block`, `triggered_rules`, `explanation`).
- **Guardrails:**
  - Any `verdict in ("quarantine", "block")` immediately halts offer publication or reservation lock and creates a high-priority ops review item.
  - Automated blocks always store human-readable `triggered_rules` for dispute resolution.

---

### 4.6 Agent 6: Merchant Onboarding Agent
- **Role:** Automated catalog normalizer, compliance checker, and pricing-baseline advisor.
- **Inputs:** Merchant registration payload (legal name, store coordinates, operating hours IST, GSTIN, FSSAI license number), raw CSV/JSON menu or SKU list, POS vendor identifier.
- **Core Responsibilities:**
  1. Verify store geolocation validity (within supported Indian city polygons) and validate GSTIN (15-char format) + FSSAI (14-digit format) via `KYBVerificationProtocol` (**Simulated KYB Adapter** in MVP).
  2. Normalize messy merchant SKU catalogs into standard perishable taxonomy (`category`, `sub_category`, `default_shelf_life_hours`, `dietary_tags`, `unit_weight_grams`).
  3. Propose initial safe `cost_floor_inr` and markdown window defaults per category when merchants lack historical cost data.
  4. Validate POS connector readiness (runs a simulated handshake/webhook test event via `POSConnectorProtocol`).
- **Outputs:** `OnboardingReadinessReport` (`kyb_status`, `normalized_skus`, `recommended_pricing_rules`, `pos_test_status`, `blocking_gaps`).
- **Guardrails:**
  - Never activates a food merchant for live consumer offers if `fssai_status != "verified_or_simulated_pass"`.
  - Clearly tags simulated KYB passes (`kyb_mode="simulated"`) so production rollout enforces real registry re-verification.

---

### 4.7 Agent 7: Feedback Agent
- **Role:** Closed-loop attribution, waste-impact accounting, and continuous model calibration.
- **Inputs:** Closed `flash_offer` outcome (`units_listed`, `units_reserved`, `units_redeemed`, `units_expired_unsold`), redemption timestamps, consumer pickup ratings, merchant fulfillment feedback, and original `YieldPricingDecision` + `GeofencePlan`.
- **Core Responsibilities:**
  1. Compute realized KPIs per offer: **Sell-Through Rate (%)**, **Net Yield Recovered (INR)**, **Estimated Food/Inventory Waste Avoided (kg)**, and **Time-to-50%-Claim (minutes)**.
  2. Compare predicted vs. actual sell-through to compute calibration residuals by `(city_zone, category, hour_bucket_ist, discount_tier)`.
  3. Update structured prior tables (`yield_priors`) used by the **Yield Pricing Agent** and **Proximity & Geofence Agent** on subsequent days.
  4. Surface merchant coaching insights (e.g., *"Triggering pastries at 20:00 IST instead of 21:00 IST lifts sell-through from 48% to 81%"*).
- **Outputs:** `FeedbackAttributionRecord` (`sell_through_pct`, `yield_recovered_inr`, `waste_avoided_kg`, `prior_adjustments`, `merchant_insight_summary`).
- **Guardrails:**
  - Prior updates use bounded exponential smoothing (e.g., max `±10%` shift per cycle) to prevent a single anomalous rainy day from destabilizing future pricing.

---

## 5. Failure Modes, Latency Budgets & Fallback Matrix

| Failure / Degradation Scenario | Detection | Automated Fallback |
| :--- | :--- | :--- |
| LLM Provider Timeout / Rate Limit | Node exceeds `LLM_TIMEOUT_SECONDS` or raises transport error | Deterministic rule engine executes pricing curve & preference SQL scoring; trace tagged `execution_mode="deterministic_fallback"`. |
| Redis Unavailable | Redis connection error on geo/stock check | Reads fall back to PostGIS `ST_DWithin`; reservation locks fall back to PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` with degraded RPS warning. |
| Simulated Adapter Error | Integration adapter raises `IntegrationTransientError` | Retries with exponential backoff (max 2); notification dispatch queued in `outbox_events` rather than failing offer creation. |
| High Fraud Uncertainty (`0.45 <= risk <= 0.69`) | Fraud Detection Agent score in grey zone | Allow offer with reduced `max_radius_meters` and `OTP + QR` mandatory pickup verification (`verdict="challenge"`). |
