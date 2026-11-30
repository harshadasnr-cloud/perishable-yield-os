# Database & Spatial Data Design

**Primary Store:** PostgreSQL 16 + PostGIS 3.4  
**ORM & Migrations:** SQLAlchemy 2.0 (async `asyncpg`) + GeoAlchemy2 + Alembic  
**Real-Time Cache & Geo Layer:** Redis 7+

---

## 1. Data Architecture Principles

1. **Spatial Accuracy in PostGIS (`SRID 4326`):** Store locations use `GEOGRAPHY(Point, 4326)` so `ST_DWithin` and `ST_Distance` compute true geodesic distances in meters across Indian latitudes without manual projection math.
2. **Exact INR Financial Precision:** All prices, cost floors, margins, and settlements use `NUMERIC(12, 2)`—never floating-point types.
3. **UTC Storage, IST Presentation:** All database timestamps are `TIMESTAMPTZ` (UTC); store operating windows and business analytics bucket into `Asia/Kolkata` (`IST`).
4. **DPDPA 2023 Privacy by Schema:**
   - Consumer PII (`phone_hash`, `email_hash`) is stored using salted HMAC-SHA256 digests alongside encrypted/minimal contact fields where strictly required for delivery.
   - Consumer **live GPS coordinates are NEVER persisted in PostgreSQL tables**. Ephemeral proximity lives only in Redis with a `300s` TTL; historical demand heatmaps store only 7-character geohashes (`~150 m` cell).
5. **Immutable Auditability:** `audit_logs` and `agent_decision_traces` are append-only (`INSERT` only; application DB role has no `UPDATE`/`DELETE` privilege on audit tables).

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    MERCHANTS ||--o{ STORES : owns
    STORES ||--o{ CATALOG_ITEMS : defines
    STORES ||--o{ INVENTORY_BATCHES : holds
    CATALOG_ITEMS ||--o{ INVENTORY_BATCHES : categorizes
    INVENTORY_BATCHES ||--o{ FLASH_OFFERS : spawns
    FLASH_OFFERS ||--o{ RESERVATIONS : receives
    CONSUMERS ||--o{ RESERVATIONS : claims
    CONSUMERS ||--o{ CONSUMER_CONSENTS : grants
    RESERVATIONS ||--o| PAYMENT_TRANSACTIONS : settles
    FLASH_OFFERS ||--o{ NOTIFICATION_DISPATCHES : triggers
    FLASH_OFFERS ||--o| OFFER_FEEDBACK_METRICS : evaluates
    MERCHANTS ||--o{ AGENT_DECISION_TRACES : audited_by
```

---

## 3. Core PostgreSQL + PostGIS Tables

### 3.1 Merchants & Hyperlocal Stores

#### `merchants`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK (`uuidv4` / `gen_random_uuid()`) |
| `legal_name` | `VARCHAR(255)` | Not null |
| `brand_name` | `VARCHAR(255)` | Not null |
| `gstin` | `VARCHAR(15)` | Nullable, unique when set, format-checked |
| `fssai_license_no` | `VARCHAR(14)` | Nullable (required for F&B categories) |
| `kyb_status` | `VARCHAR(32)` | `pending \| simulated_verified \| verified \| rejected` |
| `kyb_mode` | `VARCHAR(16)` | `simulated \| live` |
| `pos_provider` | `VARCHAR(64)` | `manual \| simulated_pos \| petpooja \| urbanpiper \| custom_webhook` |
| `webhook_secret_hash` | `VARCHAR(128)` | Encrypted / hashed secret reference |
| `status` | `VARCHAR(24)` | `onboarding \| active \| suspended` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | Not null |

#### `stores`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `merchant_id` | `UUID` | FK -> `merchants.id` |
| `store_code` | `VARCHAR(64)` | Unique per merchant |
| `display_name` | `VARCHAR(255)` | Not null |
| `location` | `GEOGRAPHY(Point, 4326)` | **GIST spatial index** (`idx_stores_location_gist`) |
| `geohash_7` | `VARCHAR(12)` | Indexed for fast regional bucketing |
| `city` | `VARCHAR(64)` | e.g., `Bengaluru`, `Mumbai`, `Delhi` |
| `pincode` | `VARCHAR(6)` | Indian 6-digit PIN code |
| `operating_hours_ist` | `JSONB` | Per-weekday open/close windows in `Asia/Kolkata` |
| `max_concurrent_pickups` | `INTEGER` | Counter throughput guardrail (default `15`) |
| `default_min_margin_pct` | `NUMERIC(5,2)` | Guardrail override (default `15.00`) |
| `is_active` | `BOOLEAN` | Default `true` |

---

### 3.2 Catalog, Perishable Batches & Dynamic Flash Offers

#### `catalog_items`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `store_id` | `UUID` | FK -> `stores.id` |
| `external_sku` | `VARCHAR(128)` | Unique per `(store_id, external_sku)` |
| `name` | `VARCHAR(255)` | Normalized display name |
| `category` | `VARCHAR(64)` | `bakery \| dairy \| fresh_produce \| prepared_meal \| pharmacy \| floral` |
| `dietary_tags` | `TEXT[]` | GIN indexed (`veg`, `eggless`, `jain_friendly`, `vegan`, `non_veg`) |
| `mrp_inr` | `NUMERIC(12,2)` | `CHECK (mrp_inr > 0)` |
| `cost_floor_inr` | `NUMERIC(12,2)` | `CHECK (cost_floor_inr >= 0)` |
| `gst_rate_pct` | `NUMERIC(5,2)` | e.g., `5.00`, `12.00`, `18.00` |
| `unit_weight_grams` | `INTEGER` | Used for waste-avoided (`kg`) attribution |
| `default_shelf_life_hrs` | `INTEGER` | Fallback expiry horizon |

#### `inventory_batches`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `store_id` | `UUID` | FK -> `stores.id` |
| `catalog_item_id` | `UUID` | FK -> `catalog_items.id` |
| `batch_code` | `VARCHAR(64)` | Merchant batch / lot ID |
| `quantity_initial` | `INTEGER` | `CHECK (quantity_initial > 0)` |
| `quantity_remaining` | `INTEGER` | `CHECK (quantity_remaining >= 0)` |
| `manufactured_at` | `TIMESTAMPTZ` | Optional |
| `expires_at` | `TIMESTAMPTZ` | Indexed (`idx_batches_expires_at`) |
| `ingestion_source` | `VARCHAR(32)` | `manual \| simulated_pos \| webhook_pos` |
| `idempotency_key` | `VARCHAR(128)` | Unique per store to prevent duplicate POS ingestion |
| `status` | `VARCHAR(24)` | `available \| flashing \| depleted \| expired \| quarantined` |

#### `flash_offers`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `batch_id` | `UUID` | FK -> `inventory_batches.id` |
| `store_id` | `UUID` | FK -> `stores.id` (denormalized for spatial join speed) |
| `offer_title` | `VARCHAR(255)` | Consumer-facing title (e.g., surprise box / batch deal) |
| `original_price_inr` | `NUMERIC(12,2)` | Base/MRP reference |
| `offer_price_inr` | `NUMERIC(12,2)` | Dynamically computed price (`CHECK (offer_price_inr > 0)`) |
| `discount_pct` | `NUMERIC(5,2)` | `CHECK (discount_pct BETWEEN 0 AND 75)` |
| `units_allocated` | `INTEGER` | Units exposed to flash sale |
| `units_remaining` | `INTEGER` | Synced with Redis atomic stock key |
| `current_radius_meters` | `INTEGER` | Active geofence radius (`<= 5000`) |
| `max_radius_meters` | `INTEGER` | Ceiling set by Proximity Agent |
| `starts_at` | `TIMESTAMPTZ` | Activation timestamp |
| `ends_at` | `TIMESTAMPTZ` | Hard pickup/expiry cutoff |
| `pricing_schedule` | `JSONB` | Stepped markdown checkpoints |
| `fraud_risk_score` | `NUMERIC(4,3)` | Output of Fraud Detection Agent (`0.000`–`1.000`) |
| `status` | `VARCHAR(24)` | `draft \| active \| paused \| quarantined \| sold_out \| expired` |
| `correlation_id` | `UUID` | Links directly to `agent_decision_traces` |

---

### 3.3 Consumers, Consents, Reservations & Settlements

#### `consumers`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `consumer_pseudo_id` | `VARCHAR(64)` | Unique pseudonymous ID exposed to AI agents |
| `phone_hmac` | `VARCHAR(64)` | Unique salted HMAC-SHA256 of E.164 phone (`+91...`) |
| `dietary_preferences` | `TEXT[]` | GIN indexed (`veg_only`, `eggless`, `jain_friendly`) |
| `preferred_categories` | `TEXT[]` | Category affinities |
| `home_geohash_6` | `VARCHAR(8)` | Coarse neighborhood cell (~1.2 km x 0.6 km), optional |
| `trust_score` | `NUMERIC(4,3)` | Anti-abuse score (`1.000` default, reduced on no-shows) |
| `status` | `VARCHAR(24)` | `active \| throttled \| blocked` |

#### `consumer_consents`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `consumer_id` | `UUID` | FK -> `consumers.id` |
| `policy_version` | `VARCHAR(32)` | e.g., `dpdpa-2026-v1` |
| `geo_opt_in` | `BOOLEAN` | Required for proximity matching |
| `push_opt_in` | `BOOLEAN` | Required for FCM push |
| `whatsapp_opt_in` | `BOOLEAN` | Required for WhatsApp alerts |
| `quiet_hours_enabled` | `BOOLEAN` | Default `true` (22:30–07:30 IST) |
| `granted_at` / `revoked_at` | `TIMESTAMPTZ` | Full consent lifecycle history |

#### `reservations`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `offer_id` | `UUID` | FK -> `flash_offers.id` |
| `consumer_id` | `UUID` | FK -> `consumers.id` |
| `quantity` | `INTEGER` | `CHECK (quantity > 0)` |
| `unit_price_inr` | `NUMERIC(12,2)` | Locked price at reservation time |
| `total_amount_inr` | `NUMERIC(12,2)` | `quantity * unit_price_inr` |
| `pickup_otp_hash` | `VARCHAR(128)` | Hashed 6-digit pickup verification code |
| `idempotency_key` | `VARCHAR(128)` | Unique per consumer (`uq_reservations_idempotency`) |
| `hold_expires_at` | `TIMESTAMPTZ` | Unpaid/unclaimed lock release time |
| `status` | `VARCHAR(24)` | `hold \| confirmed \| redeemed \| expired \| cancelled` |
| `redeemed_at` | `TIMESTAMPTZ` | Nullable |

#### `payment_transactions`
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `reservation_id` | `UUID` | FK -> `reservations.id` (unique) |
| `provider` | `VARCHAR(32)` | `simulated_upi \| razorpay \| cashfree` |
| `provider_txn_ref` | `VARCHAR(128)` | Unique external/simulated reference |
| `amount_inr` | `NUMERIC(12,2)` | Exact settled amount |
| `status` | `VARCHAR(24)` | `initiated \| authorized \| captured \| refunded \| failed` |
| `is_simulated` | `BOOLEAN` | Explicitly `true` in MVP |

---

### 3.4 Auditability, Notifications & Feedback Learning

#### `agent_decision_traces` (Append-Only)
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `UUID` | PK |
| `correlation_id` | `UUID` | Indexed; ties all 7 agents in one workflow run |
| `workflow_type` | `VARCHAR(48)` | `live_yield \| merchant_onboarding \| post_window_feedback \| claim_risk_check` |
| `agent_name` | `VARCHAR(48)` | `orchestrator \| yield_pricing \| proximity_geofence \| consumer_personalization \| fraud_detection \| merchant_onboarding \| feedback` |
| `execution_mode` | `VARCHAR(32)` | `llm \| hybrid \| deterministic_fallback` |
| `input_hash` | `VARCHAR(64)` | SHA-256 of PII-stripped input payload |
| `decision_payload` | `JSONB` | Structured decision output & rationale |
| `guardrail_flags` | `TEXT[]` | Any clamped/overridden constraints |
| `latency_ms` | `INTEGER` | Execution duration |
| `created_at` | `TIMESTAMPTZ` | Partitionable by month |

#### `audit_logs` (Append-Only)
| Column | Type | Constraints / Notes |
| :--- | :--- | :--- |
| `id` | `BIGINT` | Generated always as identity PK |
| `correlation_id` | `UUID` | Request/event correlation |
| `actor_type` | `VARCHAR(24)` | `merchant \| consumer \| agent \| ops_admin \| webhook` |
| `actor_id` | `VARCHAR(64)` | Pseudonymous/entity ID |
| `action` | `VARCHAR(64)` | e.g., `offer.published`, `price.stepped`, `fraud.quarantined`, `consent.revoked` |
| `entity_type` | `VARCHAR(48)` | Target table name |
| `entity_id` | `UUID` | Target primary key |
| `before_state` / `after_state` | `JSONB` | Redacted state diff |
| `created_at` | `TIMESTAMPTZ` | Immutable creation timestamp |

#### `offer_feedback_metrics` & `yield_priors`
- `offer_feedback_metrics`: Per-offer closed-loop metrics (`sell_through_pct`, `yield_recovered_inr`, `waste_avoided_kg`, `time_to_50_pct_claim_sec`, `consumer_rating_avg`).
- `yield_priors`: Aggregated elasticity and sell-through priors keyed by `(city, geohash_5, category, hour_bucket_ist, discount_tier)` updated with bounded smoothing by the **Feedback Agent**.

---

## 4. Spatial & Performance Indexing Strategy

```sql
-- PostGIS spatial index for sub-10ms radius lookup
CREATE INDEX idx_stores_location_gist ON stores USING GIST (location);

-- Active flash offer fast path
CREATE INDEX idx_flash_offers_active_window
    ON flash_offers (status, ends_at, store_id)
    WHERE status = 'active';

-- Dietary & category filtering
CREATE INDEX idx_catalog_dietary_gin ON catalog_items USING GIN (dietary_tags);
CREATE INDEX idx_consumers_dietary_gin ON consumers USING GIN (dietary_preferences);

-- Audit & trace lookup
CREATE INDEX idx_agent_traces_corr ON agent_decision_traces (correlation_id, created_at);
```

---

## 5. Redis Keyspaces & Concurrency Patterns

| Key Pattern | Data Type | TTL | Purpose |
| :--- | :--- | :--- | :--- |
| `geo:stores:active` | `GEO` (`ZSET`) | Persistent (synced on store/offer update) | Ultra-fast `GEOSEARCH` pre-filter before PostGIS enrichment |
| `geo:consumer:ephemeral:{pseudo_id}` | `HASH` (`geohash_7`, `ts`) | `300s` | Ephemeral proximity & GPS-spoof velocity check (zero DB persistence) |
| `offer:stock:{offer_id}` | `STRING` (integer) | `offer.ends_at + 1h` | Atomic Lua `DECRBY` stock lock preventing oversells |
| `ratelimit:{scope}:{id}` | `STRING` / Sliding ZSET | `60s`–`86400s` | API rate limits & consumer notification fatigue caps |
| `idemp:{route}:{key}` | `STRING` (JSON response) | `86400s` | Idempotent reservation & webhook replay protection |

---

## 6. Alembic Migration Strategy

- **Single Source of Truth:** All schema evolution managed via Alembic (`backend/app/database/migrations/`), configured with `GeoAlchemy2` type rendering (`alembic_helpers`).
- **Extension Bootstrap:** Initial migration explicitly executes `CREATE EXTENSION IF NOT EXISTS postgis;` and `CREATE EXTENSION IF NOT EXISTS pgcrypto;`.
- **LangGraph Checkpointing:** Dedicated schema/tables (`langgraph_checkpoints`) managed cleanly in PostgreSQL so multi-step agent runs (e.g., Merchant Onboarding or delayed Feedback attribution) survive process restarts.
- **Zero Destructive Auto-Drops:** Production migrations follow expand-and-contract (additive columns -> backfill -> code cutover -> cleanup).
