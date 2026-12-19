# Phase F2A — Inventory Transfer Backend

Backend foundation for safely moving existing household inventory between Grocy storage locations (backend portion of GitHub Issue #1). Uses Grocy's native stock transfer endpoint (`POST /api/stock/products/{productId}/transfer`) — never simulates transfers via consume + purchase. Real-Grocy v4.5.0 live integration remains **UNVERIFIED** (deferred to public release preparation).

## Implemented API contract

Both endpoints live on the existing inventory router (`backend/app/routes/inventory.py`), return `Cache-Control: no-store` via `get_grocy`, and use `InventoryRoute` validation formatting (`422` `{ detail: { code: "validation", message } }`).

| Method | Route | Status | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/inventory/products/{product_id}/transfer/preview` | `200` | Read-only preflight validation and confirmation summary (zero Grocy writes) |
| `POST` | `/api/inventory/products/{product_id}/transfer` | `200` | Serialized native Grocy transfer with transaction-log verification and authoritative read-back |

### Request schema (`StockTransfer`)

```json
{
  "entry_id": 201,
  "source_location_id": 1,
  "destination_location_id": 2,
  "amount": 1.5,
  "unit_id": 5,
  "expected_version": "<64-hex sha256 from StockProduct.version>"
}
```

- `extra="forbid"` rejects unsupported keys (`stock_id`, `stock_entry_id`, `best_before_date`, `transaction_type`, etc.) with `422`.
- `source_location_id == destination_location_id` is rejected with `422`.
- `amount` must be a finite positive JSON number (`> 0`, `<= 1_000_000_000`, non-boolean, non-string) in canonical stock units; remaining calculations use exact `Decimal` arithmetic.
- Private Grocy `stock_id` lineage strings are never accepted from clients — Pantrybox resolves `entry_id` (`stock.id`) against fresh Grocy entries.

### Preview response (`StockTransferPreview`)

Returns all fields required for an explicit frontend confirmation screen:
- `product_id`, `product_name`, `entry_id`, `unit_id`, `unit_name`
- `source_location_id`, `source_location_name`, `destination_location_id`, `destination_location_name`
- `available_amount`, `transfer_amount`, `remaining_source_amount`, `full_batch`
- `current_due_date`, `current_never_expires`
- `freezer_effect` (`"none" | "freeze" | "thaw"`), `date_will_change`, `date_change_days`, `expected_due_date`, `expected_never_expires`, `should_not_be_frozen`, `date_note`
- `expected_version`

### Transfer response (`StockTransferResult`)

Returns:
- `ok: true`, `transaction_id` (verified upstream Grocy `transaction_id`)
- `product_id`, `entry_id`, `source_location_id`, `destination_location_id`
- `transferred_amount`, `remaining_source_amount`, `full_batch`
- `resulting_due_date`, `resulting_never_expires`, `date_changed`
- `product` (authoritative post-transfer `StockProduct` read-back snapshot with refreshed `version`)

## Verified upstream Grocy v4.5.0 source references

Verified directly against tagged Grocy `v4.5.0` upstream source (source verification, distinct from mock testing and live integration testing):

- **Route & controller:** `routes.php` (L182) → `controllers/StockApiController.php::TransferProduct` (L811–854) & `StockTransactions` (L793–803). Requires `PERMISSION_STOCK_TRANSFER`, accepts `{ amount, location_id_from, location_id_to, stock_entry_id? }`, and returns all `stock_log` rows for the generated `transaction_id`.
- **Service logic:** `services/StockService.php::TransferProduct` (L1241–1458), `LocationExists` (L1780–1784), `ProductExists` (L1786–1790), `GetProductStockEntriesForLocation` (L869–873), and transaction constants (L11–19: `transfer_from`, `transfer_to`).
- **Config defaults:** `config-dist.php` (L132–147: `FEATURE_FLAG_STOCK`, `FEATURE_FLAG_STOCK_LOCATION_TRACKING`, `FEATURE_FLAG_STOCK_BEST_BEFORE_DATE_TRACKING`, `FEATURE_FLAG_STOCK_PRODUCT_FREEZING`).
- **Native UI reference:** `public/viewjs/transfer.js` (L60–115: frozen/thawed notices and `should_not_be_frozen` warning).

### Key upstream findings that shaped Pantrybox safeguards

1. **Both source and destination must be active in Grocy v4.5.0:** `LocationExists($locationId)` queries `locations WHERE id = ? AND active = 1` for **both** `locationIdFrom` and `locationIdTo` (`StockService.php:1248–1256, 1780–1784`). Grocy rejects native transfers out of an inactive source location (`"Source location does not exist"`). Pantrybox therefore rejects inactive destinations (`422 validation`) and explicitly rejects inactive sources (`409 unsupported`, directing users to reactivate the location in Grocy first).
2. **OpenAPI doc inaccuracy on partial/fractional `stock_entry_id` transfers:** `grocy.openapi.json` states `"if used, the amount has to be 1"`, but `StockService.php:1283–1455` supports any positive float/fractional amount `<= $stockEntry->amount` when `stock_entry_id` is supplied.
3. **Total-at-location vs. specific-batch insufficiency gap:** `StockService.php:1275–1286` checks `$amount > $productStockAmountAtFromLocation` (total across all batches at `locationIdFrom`) *before* filtering by `stock_id`. If another batch exists at the source location and an external client shrinks the selected batch before `POST`, Grocy silently under-transfers only the remaining batch amount and returns HTTP `200`! Pantrybox closes this gap by validating `Decimal(amount) <= Decimal(entry.amount)` before writing AND strictly verifying `sum(transfer_from) == -requested`, `sum(transfer_to) == +requested`, and authoritative post-transfer totals (`502 uncertain` on any mismatch).
4. **No explicit SQLite transaction wrapper:** `TransferProduct` saves `transfer_from`, `transfer_to`, source row update, and (on partial transfers) destination row insert as separate ORM calls (`StockService.php:1348–1452`).

## Supported and unsupported transfer scenarios

**Supported:**
- Full-batch transfers of a uniquely selectable batch (`entry.selectable == True`) between two distinct active locations when `FEATURE_FLAG_STOCK_LOCATION_TRACKING` is enabled.
- Partial-batch transfers, including fractional stock-unit quantities, preserving total household stock and batch metadata.
- Freezer-boundary transfers (non-freezer → freezer and freezer → non-freezer) when `FEATURE_FLAG_STOCK_PRODUCT_FREEZING` is explicitly known from `system/config`.

**Rejected before writing:**
- Inactive products, tare-weight products (`enable_tare_weight_handling = 1`, which Grocy hard-fails at `StockService.php:1263`), `no_own_stock = 1`, missing units, or missing product flags (`409 unsupported`).
- Disabled location tracking (`FEATURE_FLAG_STOCK_LOCATION_TRACKING = false`) (`409 configuration`).
- Identical source and destination locations, nonexistent locations, or inactive destination locations (`422 validation`).
- Inactive source locations (`409 unsupported` — blocked by Grocy v4.5.0 `LocationExists`).
- Missing batches, entries belonging to another product, entries no longer at `source_location_id`, or stale `expected_version` / `unit_id` (`409 stale`).
- Ambiguous batches where multiple rows share the same `(stock_id, source_location_id)`, or rows with missing/`"default"` `stock_id` (`409 unsupported`).
- Quantities `<= 0`, non-numeric/boolean/non-finite (`422 validation`), or exceeding the selected batch's available stock (`422 insufficient`).
- Freezer-boundary transfers when `FEATURE_FLAG_STOCK_PRODUCT_FREEZING` is absent/conflicting in `system/config` (`409 unsupported`).

## Batch identity and lineage behavior

- `stock.id` is the unique row primary key; `stock.stock_id` is the batch lineage string passed as `stock_entry_id` to Grocy.
- **Full-batch transfer:** Grocy updates the existing row in place (`location_id` and `best_before_date`), preserving `id`, `stock_id`, `purchased_date`, `price`, `shopping_location_id`, `open`, `opened_date`, and `note`.
- **Partial-batch transfer:** Grocy reduces the source row's `amount` and inserts a new row at `location_id_to` carrying the **same `stock_id`** plus copied `purchased_date`, `price`, `shopping_location_id`, `open`, `opened_date`, and `note`.
- Because Grocy filters by `location_id_from` before matching `stock_id`, two split rows in **different** locations remain uniquely selectable (`groups[(stock_id, location_id)] == 1`). If a subsequent transfer places two rows with the same `stock_id` into the **same** location, both rows automatically become `selectable = False` and Pantrybox blocks further targeted transfers/consumption on those rows until reconciled in Grocy.

## Freezer and date handling

Per `StockService.php:1300–1324`, when `FEATURE_FLAG_STOCK_PRODUCT_FREEZING` is enabled:
- **Non-freezer → Freezer (`freezer_effect: "freeze"`):**
  - `default_best_before_days_after_freezing == -1`: sets `best_before_date = 2999-12-31` (never expires).
  - `default_best_before_days_after_freezing > 0`: sets `best_before_date` to `+N days` from Grocy's server-local date.
  - `default_best_before_days_after_freezing == 0`: preserves existing date.
  - `should_not_be_frozen == 1`: surfaced in preview (`should_not_be_frozen: true`) so F2B can warn the user before confirmation (Grocy does not block the transfer).
- **Freezer → Non-freezer (`freezer_effect: "thaw"`):**
  - `default_best_before_days_after_thawing > 0`: sets `best_before_date` to `+N days` from Grocy's server-local date.
  - `<= 0`: preserves existing date.
- **Non-freezer ↔ Non-freezer** or **Freezer ↔ Freezer** or freezing flag disabled: `freezer_effect: "none"`, date unchanged (verified on transaction response).
- `FEATURE_FLAG_STOCK_PRODUCT_FREEZING` is hashed into `StockProduct.version`, so toggling the flag invalidates stale reviews (`409 stale`).

## Concurrency and mutation recovery

- **Per-product lock:** `POST /api/inventory/products/{product_id}/transfer` acquires `request.app.state.inventory_locks[product_id]` — the exact same `asyncio.Lock` used by `add`, `consume`, and `purchase_measurement` — serializing concurrent Pantrybox stock writes on the same product so stale concurrent requests fail with `409 stale` without writing.
- **External Grocy writers:** Process-local locks do not lock external Grocy UI/API clients. Pantrybox mitigates external races via:
  1. Fresh preflight read + `expected_version` check before `POST`.
  2. Strict verification of returned `stock_log` rows (`transaction_id`, `product_id`, `stock_id`, `transfer_from`/`transfer_to` types, source/destination `location_id`, exact `-requested`/`+requested` sums, and expected date invariants).
  3. Authoritative post-transfer `details(product_id)` read-back verifying preserved total household stock, exact source decrease, exact destination increase, source row removal/remainder, and transferred lineage presence at destination.
- **Uncertain outcomes:** Any upstream error, timeout, malformed response, partial under-transfer, or read-back mismatch returns `502` `{ detail: { code: "uncertain", message } }` with **zero automatic retries**, **zero speculative rollback writes**, and sanitized errors (never exposing credentials or upstream bodies).

## Test results

All tests below are **mock-Grocy unit/API tests** (not live Grocy integration tests); `MockGrocy._transfer_stock` was implemented to match verified Grocy v4.5.0 `StockService::TransferProduct` behavior (including `LocationExists(active=1)`, in-place full transfer vs. split partial row sharing `stock_id`, freezer date rules, and total-at-location pre-check):

- **Focused transfer suite** (`python -m unittest discover -s tests -p test_inventory_transfers.py -v`): **8 / 8 passed** (`0.541s`).
  - Covers full-batch transfer, partial & fractional transfers, preserved totals and metadata, multi-batch isolation, shared `stock_id` lineage across vs. within locations, source/destination/inactive/disabled-tracking/insufficient/stale validation, freezer freeze/thaw/never-expires/`should_not_be_frozen`/missing-flag behavior, concurrent transfer + consume lock serialization, Grocy unavailability, timeout-after-commit, simulated silent under-transfer detection, read-back failure uncertainty without retries, and F1A location creation/rename compatibility.
- **Full backend regression suite** (`python -m unittest discover -s tests -v`): **232 / 232 passed** (`8.980s`).

## Known limitations

- **Real-Grocy v4.5.0 integration remains UNVERIFIED** until disposable-instance verification during public release preparation (verify `stock_log` `transaction_id` casing/serialization, fractional decimal formatting, freezer server-date alignment across timezones, and `PERMISSION_STOCK_TRANSFER`).
- **Inactive source locations cannot be transferred out** via Grocy v4.5.0's native transfer endpoint (`LocationExists` requires `active = 1`).
- **Ambiguous same-location lineage rows** (`selectable == False`) cannot be individually targeted through Grocy's `stock_entry_id` (`stock_id`) contract and must be managed in Grocy.
- **Stock units only:** Transfers operate in canonical product stock units (alternate measurement preview/conversion for transfers is not included in F2A).
- **Server-clock timezone difference:** Preview computes `expected_due_date` from `HOUSEHOLD_TIMEZONE`; if Grocy's server clock uses a different timezone near midnight, Grocy's recorded `resulting_due_date` can differ by ±1 day (returned authoritatively in `StockTransferResult`).

## Frontend integration instructions for F2B

1. **Entry & eligibility:** Offer transfer only when `details.track_locations === true`, `!details.product.manage_reason`, and the selected batch has `entry.selectable === true` and its source location is active (`active === true` from `/api/locations`). Filter destination choices to active locations (`active === true`) excluding `entry.location_id`, and reuse `LocationCreateForm` if offering contextual destination creation.
2. **Two-step reviewed flow:**
   - Step 1 (Review): Call read-only `POST /api/inventory/products/{product_id}/transfer/preview` with `{ entry_id, source_location_id, destination_location_id, amount, unit_id, expected_version }`.
   - Display `product_name`, `source_location_name`, `destination_location_name`, `available_amount`, `transfer_amount`, `remaining_source_amount`, `full_batch`, and — when `date_will_change` or `should_not_be_frozen` is true — prominently display `date_note`, `expected_due_date` / `expected_never_expires`, and the `"should not be frozen"` warning before enabling confirmation.
   - Step 2 (Confirm): Submit the identical payload to `POST /api/inventory/products/{product_id}/transfer`.
3. **Recovery & refresh:**
   - On `200`: update displayed product state from `result.product`, refresh `/api/inventory` overview, and report `result.resulting_due_date` / `result.date_changed` when applicable.
   - On `409 stale`: prompt an explicit refresh (`GET /api/inventory/products/{id}`) and re-review before confirming.
   - On `502 uncertain` or network failure: **never auto-retry**; persist the existing inventory recovery lock (`inventory.recovery`) and require explicit inventory refresh + comparison of batch locations and quantities before allowing further stock mutations.
