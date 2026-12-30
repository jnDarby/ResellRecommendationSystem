# Resale Finder

A small command-line tool that finds products that sell well on eBay (and other marketplaces covered by a sold-data API), then ranks them by demand and estimated margin to help decide what to buy and resell.

## How it works

1. **discover** pulls recent sold listings from the CompsAPI `/v1/sold` endpoint for broad seed keywords, groups them into products by model number, and ranks them by units sold and median price.
2. **validate** takes the top products from `discovered.csv`, calls CompsAPI `/v1/trends` for sell-through data, optionally adds the current active-listing count from the eBay Browse API, and computes a score.

Score = (median sold price x (1 - fee rate) - shipping) x sell-through.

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
| `trends_sample.json` | Last raw `/v1/trends` response, for checking field names |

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
- Add `apikeys.txt` and `cache/` to `.gitignore` and run `chmod 600 apikeys.txt`.

## Usage

```bash
# 1. Find and rank products from broad seed terms
python main.py discover "lego star wars" "nikon lens" "dewalt 20v"

# 2. Validate the top results with sell-through data
python main.py validate --top 15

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
| `--min-sales` | 5 | Minimum units for a product to be ranked |

### validate options

| Option | Default | Meaning |
|---|---|---|
| `--top` | 15 | How many products from `discovered.csv` to check |
| `--days` | 90 | Trends window |
| `--active` | off | Add eBay active-listing count |

## Output columns

- `units`, `median_price`, `revenue`: from sold listings in the window
- `net_before_cost`: median price minus fees and shipping, before what you pay for the item
- `sell_through_pct`: sold / (sold + unsold) from `/v1/trends`
- `score`: net_before_cost x sell-through (higher is better)

## Configuration

Edit constants at the top of `main.py`:
- `FEE_RATE` (default 0.1325) and `SHIP_COST` (default 6.0) are rough estimates; adjust per category.

## Known limitations

- Product grouping uses model-number-like tokens in titles. It works for LEGO sets, tools, and lenses, but poorly for clothing and collectibles.
- Seed keywords bias results: you only discover products related to what you search.
- `/v1/trends` field names are based on vendor documentation; if `sell_through_pct` is empty, inspect `trends_sample.json` and adjust `cmd_validate`.
- Sold prices are not your profit. Check your actual buy cost and verify top picks manually (for example in Terapeak) before buying inventory.
- Cached responses never expire; delete `cache/` to refetch.

## Planned

- Buy-side scraper (clearance sources) to feed real buy costs into the score
- Cross-platform comparison (Poshmark, Mercari) through the sold-data API
- Better title filtering and grouping
- Project restructuring into modules
