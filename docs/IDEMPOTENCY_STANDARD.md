# Lumina Studio — Platform-Wide Idempotency Standard

Every mutating API across Lumina's **28 microservices** must be **strictly idempotent** (just like `lumina-gpu-provisioner` and `lumina-billing`), ensuring safe retries on mobile networks, double-clicks, webhook replays, and distributed job retries without duplicate renders, duplicate records, or double billing.

## Standard Contract
1. **Header:** Clients send `Idempotency-Key: <unique-uuid-or-deterministic-key>` on any `POST` / `PUT` request.
2. **PostgreSQL Ledger (`idempotency_keys`):**
   ```sql
   CREATE TABLE IF NOT EXISTS idempotency_keys (
       scope_key TEXT PRIMARY KEY,
       status_code INTEGER NOT NULL,
       response_body TEXT NOT NULL,
       content_type TEXT NOT NULL DEFAULT 'application/json',
       created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
   );
   ```
   - `scope_key = "{service}:{method}:{path}:{idempotency_key}"`
3. **Replay Behavior:**
   - First request executes normally, stores `(scope_key, status_code, response_body)` in PostgreSQL, and returns `X-Idempotent-Replay: false`.
   - Any duplicate retry with the same `Idempotency-Key` short-circuits before executing business logic, GPU jobs, FFmpeg renders, or payment charges, returning the exact original response with `X-Idempotent-Replay: true`.
4. **Already Enforced On:**
   - `lumina-gpu-provisioner` (`:8767`) & `vast-gpu-provisioner` (`:8768`) — idempotent GPU provisioning & destroy
   - `lumina-billing` (`:8769`) — idempotent credit deduction (`idempotency_key` unique ledger) & checkout
   - `lumina-gateway` (`:8080`) — gateway-wide `Idempotency-Key` middleware for all `/api/v1/*` mutations
   - `lumina-ui` (`:8765`) — BFF-wide `Idempotency-Key` middleware covering all UI mutations (`productions`, `ingest-dub`, `enhancer`, `personalization`, `marketplace`, `governance`, `cinema`)
   - `lumina-room-studio` (`:8791`) & `lumina-cinema-director` (`:8792`) — native `Idempotency-Key` middleware
