# Phase F1B — Storage Location Management Frontend

Consumer-facing storage location management, contextual location creation, and stable ID-based Pantry location grouping built on the Phase F1A backend (GitHub Issue #2). Grocy remains the sole source of truth for storage locations. Real-Grocy v4.5.0 integration remains **UNVERIFIED** (deferred to public release preparation).

## Implemented workflows

1. **Settings storage location management (`Settings.tsx` + `LocationManager.tsx`):**
   - Added a prominent **Manage storage locations** action inside **Settings → Pantry preferences & measurements** without adding a new primary navigation destination.
   - Lists all household storage locations (active and inactive) sorted alphabetically with prominent location names, optional descriptions, `Freezer` badges/icons (`is_freezer`), and `Inactive` badges (`active === false`).
   - Supports creating new locations (toolbar button and extended bottom-right FAB when the manager is open), renaming existing locations while preserving their stable Grocy ID, editing or clearing optional descriptions, and toggling `"This is a freezer"`.
   - Includes dedicated loading, empty, error, and retry states.
   - Intentionally exposes **no delete, activate, or deactivate controls** (matching F1A backend constraints).
2. **Contextual storage location creation (`LocationCreateForm.tsx`):**
   - Reuses one shared inline creation component inside Settings, new product creation, existing product editing, `ProductCreationDialog` (including recipe creation/editing, shopping, inventory, and saved lists), and Pantry's **Bought some** purchased-stock workflow (when location tracking is enabled).
   - Never opens a nested native `<dialog>` or submits the parent form.
3. **Stable ID-based Pantry location grouping (`Inventory.tsx` + `pantryLocations.ts`):**
   - Replaced slug-based grouping (`locationGroupSlug`) and name-based filtering with stable Grocy location IDs (`id:<location_id>`) and reserved synthetic identifiers (`special:multiple`, `special:unavailable`).

## API integration (`frontend/src/locationsApi.ts`)

Typed client strictly mapped to the F1A endpoints:

| Function | Endpoint | Behavior |
| --- | --- | --- |
| `getLocations(signal?)` | `GET /api/locations` | Validates response array of `LocationDetails`; forwards `AbortSignal` |
| `getLocation(id, signal?)` | `GET /api/locations/{location_id}` | Validates positive integer ID and returned ID; maps `404` to `not_found` |
| `createLocation(entry)` | `POST /api/locations` | Sends trimmed `name`, optional `description`, and boolean `is_freezer`; validates returned `LocationDetails`; never retries |
| `updateLocation(id, patch)` | `PATCH /api/locations/{location_id}` | Requires 64-hex `expected_version` and sends only changed editable fields (`buildLocationPatch`); clears description with `null`; never retries |

Supported `LocationDetails` fields: `id`, `name`, `description`, `is_freezer`, `active`, `version`. No `DELETE`, activation, or deactivation helpers exist.

## Location identity and grouping changes

- **Real location keys:** `id:<positive_int>` → Collapsible section ID `pantry.location.id:<id>`. Two distinct Grocy location IDs whose names normalize to the same slug (for example, `Garage-Freezer` and `Garage Freezer`) stay in separate groups and separate filter chips.
- **Reserved synthetic keys:** `special:multiple` (`pantry.location.special:multiple`, label `"Multiple locations"`) and `special:unavailable` (`pantry.location.special:unavailable`, label `"Location unavailable"`). Reserved `special:*` keys can never collide with numeric `id:*` keys.
- **Rename stability:** Renaming a location keeps its `id:<id>` key, preserving both its Pantry filter selection and its per-device section expansion preference (`pantry.location.id:<id>`).
- **Single-occurrence multi-location products:** Products with batches in more than one distinct location key appear once in **Multiple locations** with per-location badges keyed by location ID.
- **Unavailable locations:** Entries with null `location_id` or missing `location_name` render under **Location unavailable** rather than being assigned to a guessed location.
- **Legacy expansion preference migration (`sectionExpansion.ts`):** `migratePantryLocationExpansion` migrates unambiguous legacy slug keys (`pantry.location.fridge` → `pantry.location.id:1`, `pantry.location.multiple-locations` → `pantry.location.special:multiple`, `pantry.location.location-unavailable` → `pantry.location.special:unavailable`) while refusing to guess ambiguous slugs (2+ matching locations) and leaving all unrelated dashboard, settings, saved-list, and theme preferences untouched.

## Contextual draft preservation

- **Product forms (`ProductForm.tsx`, `Products.tsx`, `ProductCreationDialog.tsx`):** Opening **Add a storage location** replaces only the form view with `LocationCreateForm` (outside `<form className="product-form">`), keeping all product fields in React state and `useSessionDraft`. On save, available options refresh, the new location is selected by its stable `id`, and focus returns to the `"Where do you normally keep it?"` select. On cancel, the original draft is returned unchanged and focus returns to `"Add a storage location"`. Added `textarea` to `ProductCreationDialog`'s keyboard focus trap so Tab navigation works inside the dialog. Existing inactive location assignments remain displayed as `"<name> (inactive)"` without silent reassignment.
- **Purchased stock additions (`Inventory.tsx`):** Opening **Add a storage location** inside **Bought some** renders `LocationCreateForm` outside `<form onSubmit={prepare}>`, preserving product, quantity, measurement draft, expiry/never-expires, and note values. On save, `getStockDetails` refreshes both `details.locations` and `details.product.version` so the subsequent reviewed stock addition succeeds with the new location selected by ID.
- **Cross-screen refresh (`App.tsx`):** A shared `locationRevision` counter refreshes Settings, Products (setup + catalog + open detail without discarding drafts), and Inventory (overview + stock details without discarding drafts) after any confirmed location creation or edit.

## Error and recovery behavior

- **Validation (`422` + client pre-checks):** Rejects blank/whitespace names, names without letters/numbers, control characters, >100-char names, and >500-char descriptions with accessible `role="alert"` messages and field focus.
- **Duplicate names (`409 duplicate`):** Preserves the draft, explains that a matching location already exists (noting if inactive), and in contextual creation offers an explicit `"Use <name>"` button when the conflict is an active location.
- **Stale versions (`409 stale` on `PATCH`):** Preserves unfinished edits, disables `"Save changes"`, and requires an explicit `"Refresh location"` read (`GET /api/locations/{id}`). Displays the latest saved Grocy values alongside the draft (with an optional `"Load latest values into form"` helper) before allowing edits to be reapplied — never silently overwriting another user's changes.
- **Uncertain mutation outcomes (`502 uncertain` or network error):** Never retries `POST` or `PATCH`. Persists a workflow-scoped recovery lock in `sessionStorage`, disables additional writes until explicit `"Refresh locations"` succeeds, displays the refreshed list of saved locations, and warns that a matching name alone does not confirm whether the previous write succeeded while preserving parent drafts throughout recovery.
- **Double-submission protection:** Pending refs and disabled controls prevent concurrent duplicate submissions across all create and edit forms.

## Automated test results

- **Frontend unit tests** (`npm test`): **86 / 86 passed** (including 4 new tests in `tests/locations-api.test.mjs` and 5 new tests in `tests/pantry-locations.test.mjs`).
- **Frontend lint** (`npm run lint`): **0 errors** (10 pre-existing warnings; 0 warnings in new/modified files).
- **Frontend typecheck** (`npm run typecheck`): **passed** (`tsc -b`, 0 errors).
- **Frontend production build** (`npm run build`): **passed** (`dist/` built cleanly in 280 ms).
- **Focused Playwright suites** (`locations.spec.ts` + `expandable-sections.spec.ts` + `products.spec.ts`): all desktop-chromium (1280×900) and mobile-chromium (390×844) tests passed.
- **Complete Playwright regression suite** (`npm run test:browser`): **300 / 300 passed** (`7.3m`) across both desktop-chromium and mobile-chromium, including theme overflow verification across Blush, Midnight, and Custom themes.
- **Backend regression suite** (`python -m unittest discover -s tests`): **224 / 224 passed** (`8.07s`) after extending `backend/tests/preview.py` with test-only location state and scenario helpers.

## Known limitations

- **Real-Grocy v4.5.0 integration remains UNVERIFIED** until public release preparation against an authorized disposable Grocy instance.
- **No deletion, activation, or deactivation:** Intentionally unavailable per F1A safety findings on Grocy v4.5.0.
- **Inactive locations on legacy endpoints:** `ProductService.setup()` and `InventoryService.details()` still return Grocy's raw `objects/locations`; the frontend enriches them with `/api/locations` metadata to distinguish active vs. inactive locations gracefully while falling back cleanly if `/api/locations` is unavailable.

## Recommendations for F2A (inventory transfers)

1. **Reuse `locationsApi.ts` and `LocationCreateForm.tsx`:** Destination-location pickers for transfers should offer only active locations (`active === true`), allow contextual location creation via `LocationCreateForm` with draft preservation, and key every source/destination selection strictly by stable Grocy location ID (`location_id`).
2. **Surface freezer-status changes during transfer review:** Because `LocationDetails.is_freezer` is now available in the frontend (and Grocy v4.5.0 adjusts product due dates on freeze/thaw transfers when `FEATURE_FLAG_STOCK_PRODUCT_FREEZING` is enabled), F2A should inspect source and destination `is_freezer` flags plus Grocy's freezing feature flag and clearly preview any expected due-date impact before confirming a transfer.
3. **Preserve batch-level location integrity:** Reuse `pantryLocations.ts` (`resolveEntryLocation`, `locationGroupKey`, `UNAVAILABLE_LOCATION_KEY`) so batches with missing/unavailable location metadata stay visibly blocked from transfer unless handled explicitly in Grocy, and refresh both `inventory` and `stockDetails` (including `product.version`) after a confirmed transfer.
4. **Keep uncertain-write non-retry discipline:** Apply the same explicit refresh + comparison lock on uncertain transfer writes, since Grocy stock transfers create paired stock-log entries and mutate batch locations.
