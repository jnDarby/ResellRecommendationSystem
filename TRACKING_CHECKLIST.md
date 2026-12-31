# Product Performance Tracking Checklist

## Purpose

Build a repeatable, auditable history of the products the tool expects to perform well. Tracking measures market-reported demand and estimated profit potential over time; it does not prove that the user realized a profit.

Complete the sections in order. Later steps depend on reliable product identity and trustworthy, fresh observations.

## 1. Define product identity and the watchlist

**Goal:** Keep observations for the same sellable product together, while keeping variants that behave differently separate.

- [ ] Define a canonical tracking key. Include the model or product identifier, variant where relevant, eBay site, condition, and other material search filters.
- [ ] Store the exact trends query and its normalized form with each tracked product. Do not treat a fuzzy title fallback as verified identity.
- [ ] Define how to handle ambiguous candidates: flag for review or exclude them from automated ranking rather than silently merging them.
- [ ] Add a persistent watchlist/registry with the canonical key, query, example title, source seed, first-seen time, and active/paused status.
- [ ] Let discovery add newly found candidates without replacing existing tracked products or their history.
- [ ] Document that changing a product's query, site, condition, or identity creates a new tracking identity or an explicit reviewed migration.

**Verification**

- [ ] A known product with multiple title wordings maps to one identity when its model and variant match.
- [ ] Different storage sizes, generations, conditions, and bundles do not map to the same identity.
- [ ] Ambiguous title-only candidates are visibly marked as uncertain.
- [ ] Re-discovering an existing candidate updates its last-seen information without creating a duplicate watchlist entry.

**Tests**

- [ ] Add fixture cases for title variation, missing model numbers, ordinals, model variants, bundles, and condition differences.
- [ ] Test watchlist uniqueness and candidate re-discovery.

## 2. Store fresh, auditable snapshots

**Goal:** Persist each successful observation and ensure a tracking run actually fetches new data.

- [ ] Add a local SQLite database under `runs/` (keep it ignored by Git) with schema versioning.
- [ ] Store run metadata: run ID, observation timestamp, requested and actual date windows, query, site, condition/filters, API status, and scoring formula version.
- [ ] Store per-product snapshot metrics separately: `total_sold`, `sold_listings`, `unsold_listings`, `sell_through_days`, median price, active count when available, and calculated rates/scores.
- [ ] Store the raw trends response or a durable reference to it, plus its `daily` observations, so results can be audited and recalculated.
- [ ] Save the scoring assumptions used for each observation, including fee rate, shipping estimate, buy-cost limit, and any category-specific settings.
- [ ] Make snapshot writes idempotent. Define a unique key so a retry cannot accidentally create duplicate observations for the same run/product/window.
- [ ] Add a tracking-specific cache bypass or refresh policy. Existing cached responses do not expire; tracking must not mistake a cached response for a new observation.
- [ ] Surface API and storage failures explicitly. A failed request must not be recorded as a successful zero-sales snapshot.
- [ ] Keep existing `discover` and `validate` CSV formats unchanged unless a separate, intentional migration is approved.

**Verification**

- [ ] Two runs at different observation times create two distinct snapshots for the same tracked product.
- [ ] Retrying the same run does not duplicate its snapshot or daily rows.
- [ ] A tracking run with refresh enabled makes a fresh request; ordinary cached behavior remains unchanged where intended.
- [ ] The database and raw responses remain local and are ignored by Git.
- [ ] Each stored score can be traced to its query, window, response, and assumptions.

**Tests**

- [ ] Test database creation and schema upgrade from an empty database.
- [ ] Test idempotent insert/retry behavior and preservation of historical snapshots.
- [ ] Mock fresh and cached API responses; assert tracking does not report stale data as newly observed.
- [ ] Mock an API error and a malformed response; assert neither produces a success-shaped snapshot.

## 3. Calculate comparable history and rankings

**Goal:** Compare demand and expected performance over time without confusing listings with units or overlapping rolling windows.

- [ ] Use CompsAPI `total_sold` as reported units sold; keep `sold_listings` and `unsold_listings` as listing counts.
- [ ] Record and use the response's actual `days` and `sell_through_days`, not only the requested window.
- [ ] Normalize the daily series by its reported dates/time zone and retain partial-day information.
- [ ] Calculate consistent 7-, 30-, and 90-day units-per-day and price metrics from daily observations where coverage permits.
- [ ] Do not subtract consecutive rolling 90-day totals to estimate new sales; those windows overlap. Use daily observations or explicitly non-overlapping windows.
- [ ] Report both absolute levels and changes: units/day, sell-through, median price, estimated profit/unit, profit potential, and rank movement.
- [ ] Compare scores only when the query identity, window, and scoring assumptions are compatible. Mark incompatible comparisons instead of implying a trend.
- [ ] Keep the existing demand score interpretable and version it if its formula changes.
- [ ] Keep listing-based supply calculations based on sold-listing velocity, not units-per-day.

**Verification**

- [ ] Stored daily unit counts reconcile with the API's `total_sold` for the same response/window.
- [ ] Listing-based sell-through and unit-based velocity remain separate in saved metrics and reports.
- [ ] A change in the latest daily data changes the appropriate recent rate without rewriting older snapshots.
- [ ] Comparisons correctly identify changed windows, missing days, or changed scoring assumptions.

**Tests**

- [ ] Test overlapping rolling windows, non-overlapping windows, missing days, and partial latest days.
- [ ] Test zero sales, zero sold listings, shortened `sell_through_days`, and missing price data.
- [ ] Test that one multi-quantity listing affects units/day by its quantity but affects listing counts only once.
- [ ] Test that score/rank changes are reproducible from the stored metrics and formula version.

## 4. Add a tracking command and schedule

**Goal:** Make snapshot collection repeatable, quota-aware, and suitable for Windows automation.

- [ ] Add a `track` command that refreshes active watchlist products and writes snapshots without overwriting the discovery or validation CSVs.
- [ ] Provide controls for which products to refresh, the observation window, and a maximum number of API requests per run.
- [ ] Show the expected request count before execution; support a no-network dry run.
- [ ] Handle product-level failures independently, report them, and allow safe retries without duplicating successful snapshots.
- [ ] Print a concise run summary: timestamp, products attempted/succeeded/failed, data window, and saved history location.
- [ ] Make filesystem paths stable when run from Task Scheduler: anchor paths to the project directory or document/set the task's working directory.
- [ ] Document a Windows Task Scheduler setup with the selected Python executable, project working directory, command, cadence, and log location.
- [ ] Choose an initial cadence and watchlist size that fit the user's CompsAPI request allowance; make both easy to change.

**Verification**

- [ ] A manual `track` run stores fresh observations and reports its results.
- [ ] A dry run performs no API calls and accurately reports planned calls.
- [ ] A scheduled-style invocation from a different current directory still reads credentials and writes under the intended project paths.
- [ ] Re-running after a partial failure retries only failed products or safely upserts prior successes.
- [ ] Estimated and actual API usage are visible and within the configured budget.

**Tests**

- [ ] Mock multiple watchlist products with success, API failure, timeout, and malformed response cases.
- [ ] Assert API call count respects the configured cap.
- [ ] Assert rerunning a partially failed batch does not duplicate successful observations.
- [ ] Test path resolution from a working directory outside the repository.

## 5. Improve estimates and compare predictions with outcomes

**Goal:** Make expected profit estimates more realistic and learn whether recommendations perform in practice.

- [ ] Replace or supplement the default percentage buy limit with an optional actual per-product acquisition cost.
- [ ] Improve fee and shipping estimates by category and marketplace; store each estimate/version with the snapshot.
- [ ] Decide whether sell-through should directly multiply expected profit potential or be shown as a separate risk/quality signal. Document and version the choice.
- [ ] Decide whether price stability should affect ranking or remain a warning metric; define thresholds from observed data rather than arbitrary constants.
- [ ] Optionally record realized outcomes for purchased products: quantity bought, actual cost, sale date/price, fees, shipping, returns, and unsold inventory.
- [ ] Keep predictions immutable; store realized results separately and compare them against the prediction made at purchase time.
- [ ] Add periodic reports showing prediction-versus-outcome error and whether rank/velocity changes preceded actual results.

**Verification**

- [ ] Historical expected-profit calculations can be reproduced from saved assumptions.
- [ ] Changing an assumption affects new predictions without silently rewriting prior scores.
- [ ] Realized profit includes recorded purchase cost, fees, shipping, and returns, and is distinguishable from estimated profit.
- [ ] Backtesting uses only information that would have been available at the prediction timestamp.

**Tests**

- [ ] Test actual-cost overrides, missing cost values, negative-profit cases, and changed fee/shipping assumptions.
- [ ] Test realized outcomes with returns, partial quantities, unsold items, and missing cost components.
- [ ] Test that backtests do not use future snapshots or future sales data.

## Overall definition of done

- [ ] A tracked item has a stable, reviewable identity and query.
- [ ] Each snapshot is fresh, timestamped, windowed, auditable, and stored without duplication.
- [ ] Reports distinguish units sold from listings sold and compare like-for-like periods.
- [ ] Scheduled collection is safe, quota-aware, and documented for Windows.
- [ ] Expected performance is clearly labeled as an estimate; actual outcomes can be recorded separately.
- [ ] Focused tests pass, README usage and limitations are current, and generated tracking data remains uncommitted.
