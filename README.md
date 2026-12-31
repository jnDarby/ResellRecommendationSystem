# Resale Finder

A small command-line tool that finds products that sell well on eBay (and other marketplaces covered by a sold-data API), then ranks them by demand and estimated margin to help decide what to buy and resell.

## How it works

1. **discover** pulls recent sold listings from the CompsAPI `/v1/sold` endpoint, groups them by model number (or a short title fallback), and estimates profit using a configurable maximum buy cost. Sold-row counts are only a sample, not the true sales volume.
2. **validate** takes the top products from the latest discovered CSV, calls CompsAPI `/v1/trends` for sold volume and sell-through, optionally adds current active listings from eBay Browse, and ranks products by trend-based profit potential.

`profit_potential` = max(profit per unit, 0) x trend units per day x sell-through share.
`profit per unit` = median sold price x (1 - fee rate) - shipping - estimated buy cost.
Estimated buy cost is `median sold price x --max-buy-pct / 100`; it is a buying limit, not a known actual purchase price.

The trends endpoint distinguishes **units** from **listings**: `total_sold` is units sold, while `sold_listings` and `unsold_listings` count listings and determine sell-through. Discovery deduplicates repeated item IDs where available and reports how many remaining rows included a usable `units_sold` value.

The HTML scraper from earlier versions was removed because eBay blocks it with 403 errors.

## Requirements

- Python 3.9+
- `pip install requests pandas`
- A CompsAPI key (free tier: 100 requests/month at the time of writing)
- Optional: an eBay developer keyset (client ID and secret) for active-listing counts

## Files

| File | Purpose |
|---|---|
| `main.py` | The whole program |
| `apikeys.txt` | Your API keys (you create this; never commit it) |
| `cache/` | Cached API responses (auto-created) |
| `discovered.csv` | Output of `discover` |
| `validated.csv` | Output of `validate` |
| `runs/trends_sample_<timestamp>.json` | Raw `/v1/trends` responses used by validation |

## Setup

Create `apikeys.txt` next to `main.py`. Format is `key # email`, grouped under `#/ Area Name` headers:

```text
#/ CompsAPI
your_compsapi_key # you@example.com
another_key # other@example.com

#/ eBay
client_id:client_secret # you@example.com
```

Notes:
- The header must match the area name in `main.py` (case-insensitive): `CompsAPI` and `eBay`.
- Several keys under one header are tried in order; a key that hits its quota is skipped for the rest of the run.
- Check each vendor's terms before using multiple accounts to extend a free tier.
- `apikeys.txt`, `cache/`, and `runs/` are ignored by Git. On Windows, restrict `apikeys.txt` access using its Properties > Security settings.

## Usage

```bash
# 1. Find candidates (increase pages to fetch more sold results per seed)
python main.py discover "lego star wars" "nikon lens" "dewalt 20v" --pages 3 --max-buy-pct 50

# 2. Validate the top results with sell-through data
python main.py validate --top 15 --days 90 --max-buy-pct 50

# Optionally add active listing counts from the eBay Browse API
python main.py validate --top 15 --active

# Testing all functionaliy
python main.py discover "lego star wars" "lego technic" --days 90 --min-price 15 --min-sales 3
```

With no seeds, `discover` prompts for comma-separated keywords.

### discover options

| Option | Default | Meaning |
|---|---|---|
| `--days` | 90 | Sold-history window |
| `--condition` | none | `new`, `open_box`, `refurbished`, `used`, `parts` |
| `--min-price` | 15 | Ignore cheaper sales |
| `--min-sales` | 5 | Minimum sampled sold rows for a product to be ranked |
| `--pages` | 1 | Maximum sold-result pages per seed |
| `--max-buy-pct` | 50 | Buy-cost limit as a percentage of median sold price |

### validate options

| Option | Default | Meaning |
|---|---|---|
| `--top` | 15 | How many products from `discovered.csv` to check |
| `--days` | 90 | Trends window |
| `--max-buy-pct` | 50 | Buy-cost limit as a percentage of median sold price |
| `--active` | off | Add eBay active-listing count |

## Output columns

The console shows demand/listing data and pricing/profitability as two tables, joined by `product`. The saved CSV remains one combined table with the same columns and row order.

- `sold_listing_rows`: distinct sold item IDs observed in the `/v1/sold` sample; this is not market-wide demand
- `reported_units_sold`: sum of per-row `units_sold` values that the API returned; missing quantities are not guessed
- `unknown_quantity_rows`, `quantity_coverage_pct`: how many sampled rows lack a usable quantity and the proportion with reported quantity
- `median_price`, `revenue`: price statistics from the sampled sold rows
- `net_before_cost`: median price minus estimated fees and shipping
- `max_buy_cost`, `profit_per_unit`: estimated buy limit and profit after that limit
- `price_iqr_pct`: interquartile price spread as a percentage of the median; the median is used so isolated high sales do not set the profit estimate
- `trend_units_sold`, `units_per_day`: `/v1/trends` `total_sold` units over its returned window
- `trend_sold_listings`, `trend_unsold_listings`, `sell_through_pct`: listing counts and sell-through share from `/v1/trends`
- `profit_potential`: estimated profit per unit x daily trend units x sell-through share
- `active_now`, `months_of_supply`: optional active count and active listings divided by monthly trend sales

## Configuration

Edit constants at the top of `main.py`:
- `FEE_RATE` (default 0.1325) and `SHIP_COST` (default 6.0) are rough estimates; adjust per category.

## Known limitations

- Product grouping uses model-number-like tokens in titles. It works for LEGO sets, tools, and lenses, but poorly for clothing and collectibles.
- Seed keywords bias results: you only discover products related to what you search.
- `/v1/trends` field meanings were checked against a live response and the CompsAPI reference: `total_sold` is units, `sold_listings`/`unsold_listings` are listings, and `sell_through_days` reports the window for listing counts. Validation saves each raw response under `runs/` so results remain auditable.
- Trend counts apply to the API search query, not a guaranteed canonical eBay product ID. Model-number grouping and title matching can still combine variants or miss relevant listings; inspect the query and example title before buying.
- Discovery is still a sampled candidate-finding stage. Its `sold_listing_rows` and `reported_units_sold` are not exhaustive market totals; use trend units for demand ranking.
- Sold prices are not your profit. Check your actual buy cost and verify top picks manually (for example in Terapeak) before buying inventory.
- Cached responses never expire; delete `cache/` to refetch.

## Planned

- Buy-side scraper (clearance sources) to feed real buy costs into the score
- Cross-platform comparison (Poshmark, Mercari) through the sold-data API
- Better title filtering and grouping
- Project restructuring into modules
