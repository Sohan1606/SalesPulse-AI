# Architecture Notes

Supplementary detail to the README. Focuses on *why* rather than *what*.

## Request lifecycle

```
Browser fetch (relative URL)
  → CORS middleware
  → timing middleware (records latency + status into a bounded deque)
  → SanitizingRoute (normalises numpy/pandas scalars in the return value)
  → route handler
      → resolve_dataset()   -> (id, DataFrame) from cache or disk
      → apply_filters()     -> dimension + date filtering
      → resolve_period()    -> current + comparable previous window
      → analytics / ml / ai
  → SafeJSONResponse
```

### Why `SanitizingRoute` exists

FastAPI serialises the return value with Pydantic *before* any custom
`Response` class renders. A stray `numpy.bool_` therefore raises
`PydanticSerializationError` deep in the stack and returns a 500 — which is
exactly what happened on `/anomalies` during development.

Rather than defensively casting at hundreds of call sites (easy to forget, and
the failure mode is a production 500), the route class wraps every endpoint
callable and passes its return value through `to_jsonable()`.

The subtlety: these modules use `from __future__ import annotations`, so
annotations are strings that must be resolved against the *endpoint's* module
globals. The wrapper calls `get_type_hints()` and rebuilds the signature with
concrete types, otherwise FastAPI's dependency injection and OpenAPI generation
break with `PydanticUserError: not fully defined`.

## Period comparison

Every delta in the product compares equal-length adjacent windows:

```
previous_end   = current_start - 1 day
previous_start = previous_end - (span - 1) days
```

This keeps comparisons apples-to-apples. A "last 90 days vs previous 90 days"
comparison is meaningful; "last 90 days vs the same 90 days last year" would be
a different (also valid) choice, but mixing them silently would not.

## Why the funnel is sorted

The dataset contains completed transactions only, so there is no CRM pipeline
to read. Rather than invent Lead/Qualified/Proposal stages, the funnel is built
from **observable behavioural cohorts** (engaged → ordered → multi-product →
repeat → high-value), each with a printed definition.

These cohorts overlap rather than strictly nest, so raw counts can be
non-monotonic — during development "Multi-product" (4,612) came out below
"Repeat buyers" (4,849), producing a funnel that visually went back up. Stages
are therefore sorted by size, and the API labels the basis as
`derived_from_transactions` so nobody mistakes it for CRM data.

## Anomaly detection: the partial-bucket trap

Resampling daily data to `W-MON` creates a final bucket that may cover only one
or two days. Its total is mechanically low, and a naive detector flags every
entity as "dropping 80%" in the most recent week.

`_drop_partial_tail()` computes the true end of the final bucket and discards it
when it extends beyond the last observed date. This was caught by inspecting
output that looked wrong, and is now locked in by
`test_no_false_drop_on_partial_trailing_week`.

## Deduplication and synthetic IDs

`order_id` is synthesised when absent — but assigning it from the row index
*before* deduplication makes every row unique on the dedup key, so genuine
duplicates survive. Synthetic IDs are now excluded from the dedup key set, and
assigned sequentially *after* deduplication. Covered by
`test_synthetic_order_id_does_not_mask_duplicates`.

## Model caching strategy

Training takes several seconds on ~75k rows. Models are cached against
`(dataset_id, data_version)` where `data_version` is a content hash of shape,
columns, date range and revenue total.

Consequences:
- The MLOps page is fast on repeat visits.
- Changing the data invalidates the cache automatically.
- Re-uploading identical data reuses the existing models.

A `_training` set guards against concurrent retraining of the same dataset
(returns HTTP 409).

## Frontend state flow

One-directional, no framework:

```
user action → api call → setState(patch) → subscribers notified → page re-render
```

`store.js` holds dataset selection, window, filters and health. Pages are plain
objects with `render(root, ctx)` and an optional `destroy()`. The router calls
`destroy()` before swapping pages so canvas animation loops and observers are
torn down — this is what prevents the leak that unbounded `requestAnimationFrame`
loops would otherwise cause.

Charts register cleanup callbacks in a `WeakMap` keyed by host element, so
re-rendering a chart always removes the previous pointer listeners.

## CSS layout invariants

Two rules prevent the entire class of horizontal-overflow bugs found during the
audit:

1. `.grid > *, .stack > *, .row > *, .row-between > * { min-width: 0 }` —
   flex/grid children default to `min-width: auto` and refuse to shrink below
   their content, so a wide table widens the page instead of scrolling.
2. `[hidden] { display: none !important }` — the `hidden` attribute is otherwise
   silently overridden by component rules like `.filters-bar { display: flex }`.

Wide content (tables, segmented controls) scrolls inside its own container
rather than escaping it.
