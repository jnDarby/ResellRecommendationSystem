# main.py  -  pip install requests pandas
from datetime import datetime
import argparse, base64, hashlib, json, math, pathlib, re, sys, time
import requests
import pandas as pd

FEE_RATE = 0.1325        # approx eBay final value fee; adjust per category
SHIP_COST = 6.0          # flat shipping guess
DEFAULT_MAX_BUY_PCT = 50.0
CACHE = pathlib.Path("cache"); CACHE.mkdir(exist_ok=True)
OUT = pathlib.Path("runs"); OUT.mkdir(exist_ok=True)
KEYFILE = "apikeys.txt"

DEFAULT_SEEDS = ["lego star wars", "nikon lens", "dewalt 20v"]

# ---------- key pool ----------
class KeyPool:
    def __init__(self, area, path=KEYFILE):
        self.area, self.dead = area, set()
        self.entries = self._load(path)

    def _load(self, path):
        entries, current = [], None
        p = pathlib.Path(path)
        if not p.exists():
            return entries
        for line in p.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#/"):
                current = line[2:].strip().lower()
                continue
            if line.startswith("#") or current != self.area.lower():
                continue
            key, _, email = line.partition("#")
            if key.strip():
                entries.append((key.strip(), email.strip()))
        return entries

    def get(self):
        for key, email in self.entries:
            if key not in self.dead:
                return key, email
        raise RuntimeError(f"No usable '{self.area}' keys in {KEYFILE}")

    def mark_dead(self, key):
        self.dead.add(key)


comps_pool = KeyPool("CompsAPI")
ebay_pool = KeyPool("eBay")       # entries formatted client_id:client_secret


# ---------- Input ----------
def prompt_seeds():
    raw = input("Enter seed keywords (comma-separated, Enter for defaults): ").strip()
    if not raw:
        print(f"Using defaults: {', '.join(DEFAULT_SEEDS)}")
        return DEFAULT_SEEDS
    seeds = [s.strip() for s in raw.split(",") if s.strip()]
    return seeds or DEFAULT_SEEDS


def prompt_int(label, default, minimum=1):
    raw = input(f"{label} [{default}]: ").strip()
    try:
        value = int(raw) if raw else default
        if value < minimum:
            raise ValueError
        return value
    except ValueError:
        print(f"Invalid number, using {default}")
        return default


def prompt_float(label, default):
    raw = input(f"{label} [{default:g}]: ").strip()
    try:
        value = float(raw) if raw else default
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError
        return value
    except ValueError:
        print(f"Invalid percentage, using {default:g}")
        return default


# ---------- Output ----------
def stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def emit(df, path, table_groups):
    for heading, columns in table_groups:
        visible_columns = [column for column in columns if column in df.columns]
        if not visible_columns:
            continue
        print(f"\n{heading}")
        print(df[visible_columns].to_string(index=False, max_colwidth=50))
    df.to_csv(path, index=False)
    print(f"\nSaved: {path}")


def latest(prefix):
    files = sorted(OUT.glob(f"{prefix}_*.csv"))
    if not files:
        raise FileNotFoundError(f"No {prefix}_*.csv in {OUT}/. Run 'discover' first.")
    return files[-1]

# ---------- CompsAPI ----------
def cache_path(tag, params):
    h = hashlib.md5((tag + json.dumps(params, sort_keys=True)).encode()).hexdigest()
    return CACHE / f"{h}.json"


def comps(path, **params):
    f = cache_path(path, params)
    if f.exists():
        return json.loads(f.read_text())
    while True:
        key, _ = comps_pool.get()
        for wait in (2, 4, None):
            r = requests.get(f"https://api.compsapi.com{path}", params=params,
                             headers={"Authorization": f"Bearer {key}"}, timeout=120)
            if r.status_code == 200:
                f.write_text(r.text)
                return r.json()
            if "quota_reached" in r.text:
                comps_pool.mark_dead(key)
                break
            if wait is None or r.status_code not in (429, 503):
                raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
            time.sleep(int(r.headers.get("Retry-After", wait)))


# ---------- eBay Browse API (active listings, optional) ----------
_ebay_token = {"v": None, "t": 0}


def ebay_token():
    if _ebay_token["v"] and time.time() - _ebay_token["t"] < 6600:
        return _ebay_token["v"]
    cred, _ = ebay_pool.get()
    auth = base64.b64encode(cred.encode()).decode()
    r = requests.post("https://api.ebay.com/identity/v1/oauth2/token",
                      headers={"Authorization": f"Basic {auth}",
                               "Content-Type": "application/x-www-form-urlencoded"},
                      data={"grant_type": "client_credentials",
                            "scope": "https://api.ebay.com/oauth/api_scope"},
                      timeout=20)
    r.raise_for_status()
    _ebay_token.update(v=r.json()["access_token"], t=time.time())
    return _ebay_token["v"]


def active_count(query):
    f = cache_path("browse", {"q": query})
    if f.exists():
        return json.loads(f.read_text())["total"]
    r = requests.get("https://api.ebay.com/buy/browse/v1/item_summary/search",
                     headers={"Authorization": f"Bearer {ebay_token()}",
                              "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"},
                     params={"q": query, "limit": 1,
                             "filter": "buyingOptions:{FIXED_PRICE}"}, timeout=20)
    r.raise_for_status()
    total = r.json().get("total", 0)
    f.write_text(json.dumps({"total": total}))
    return total


# ---------- discover ----------
BAD = re.compile(r"\b(?:lot|bundle|for parts|parts only|broken|untested|empty box|case only)\b", re.I)
MODEL = re.compile(r"\b(?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{4,}\b")
ORDINAL = re.compile(r"\d+(?:ST|ND|RD|TH)", re.I)
TITLE_STOPWORDS = {
    "a", "an", "and", "for", "from", "in", "new", "of", "on", "or", "the",
    "to", "with", "used", "brand", "genuine", "authentic", "original",
}


def product_key(title):
    title = str(title or "")
    for token in MODEL.findall(title):
        if not ORDINAL.fullmatch(token):
            return token.upper()
    fallback = [
        token.upper()
        for token in re.findall(r"[A-Za-z0-9]+", title)
        if token.lower() not in TITLE_STOPWORDS and not ORDINAL.fullmatch(token)
    ]
    return " ".join(fallback[:3]) or None


def collect(seed, days=90, condition=None, min_price=15, pages=1):
    rows = []
    cursor = None
    for _ in range(pages):
        params = dict(q=seed, site="US", days=days, min_price=min_price, size=240)
        if cursor:
            params["cursor"] = cursor
        else:
            params["page"] = 1
        if condition:
            params["condition"] = condition
        response = comps("/v1/sold", **params)
        items = response.get("items", [])
        rows += items
        cursor = response.get("next_cursor")
        if len(items) < 240 or not response.get("next_page") or not cursor:
            break
    for r in rows:
        r["seed"] = seed
        r["search_condition"] = condition
    return rows


def rank(rows, min_sales=5, max_buy_pct=DEFAULT_MAX_BUY_PCT):
    cols = [
        "product", "sold_listing_rows", "reported_units_sold",
        "unknown_quantity_rows", "quantity_coverage_pct", "median_price",
        "revenue", "net_before_cost", "max_buy_cost", "profit_per_unit",
        "profit_potential_sample", "price_iqr_pct", "seed",
        "search_condition", "example",
    ]
    if not rows:
        print("No sold rows returned; nothing to rank.")
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    if "seed" not in df:
        df["seed"] = ""
    if "search_condition" not in df:
        df["search_condition"] = None
    df = df[~df["title"].fillna("").astype(str).str.contains(BAD)]
    df["units_sold"] = pd.to_numeric(
        df.get("units_sold", pd.Series(index=df.index, dtype="float64")),
        errors="coerce",
    )
    df.loc[df["units_sold"] <= 0, "units_sold"] = float("nan")
    if "item_id" not in df:
        df["item_id"] = pd.NA
    df["item_id"] = df["item_id"].map(
        lambda value: str(value) if pd.notna(value) else None
    )
    with_ids = df["item_id"].notna()
    identified_rows = df.loc[with_ids].copy()
    identified_rows["_has_known_quantity"] = identified_rows["units_sold"].notna()
    identified_rows = identified_rows.sort_values(
        "_has_known_quantity", ascending=False, kind="mergesort"
    ).drop_duplicates(subset=["item_id"], keep="first")
    df = pd.concat(
        [
            identified_rows.drop(columns=["_has_known_quantity"]),
            df.loc[~with_ids],
        ],
        ignore_index=True,
    )
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df = df[df["price"].gt(0)]
    df["product"] = df["title"].map(product_key)
    df = df.dropna(subset=["product"])
    g = df.groupby("product").agg(sold_listing_rows=("price", "size"),
                                  reported_units_sold=(
                                      "units_sold",
                                      lambda quantities: quantities.sum(min_count=1),
                                  ),
                                  unknown_quantity_rows=(
                                      "units_sold", lambda quantities: quantities.isna().sum(),
                                  ),
                                  quantity_coverage_pct=(
                                      "units_sold", lambda quantities: quantities.notna().mean() * 100,
                                  ),
                                  median_price=("price", "median"),
                                  revenue=("price", "sum"),
                                  price_q1=("price", lambda prices: prices.quantile(0.25)),
                                  price_q3=("price", lambda prices: prices.quantile(0.75)),
                                  example=("title", "first"),
                                  seed=("seed", "first"),
                                  search_condition=("search_condition", "first")).reset_index()
    g = g[g["sold_listing_rows"] >= min_sales].copy()
    g["net_before_cost"] = g["median_price"] * (1 - FEE_RATE) - SHIP_COST
    g["max_buy_cost"] = g["median_price"] * max_buy_pct / 100
    g["profit_per_unit"] = g["net_before_cost"] - g["max_buy_cost"]
    g["profit_potential_sample"] = g["profit_per_unit"] * g["sold_listing_rows"]
    g["price_iqr_pct"] = (
        (g["price_q3"] - g["price_q1"]) / g["median_price"] * 100
    )
    g["example"] = g["example"].str.slice(0, 50)
    g = g.round({
        "reported_units_sold": 1, "quantity_coverage_pct": 1,
        "median_price": 2, "revenue": 2, "net_before_cost": 2,
        "max_buy_cost": 2, "profit_per_unit": 2,
        "profit_potential_sample": 2, "price_iqr_pct": 1,
    })
    return g[cols].sort_values(
        "profit_potential_sample", ascending=False
    ).reset_index(drop=True)


def cmd_discover(args):
    rows = []
    seeds = args.seeds or DEFAULT_SEEDS
    for s in seeds:
        print(f"Collecting: {s}")
        rows += collect(s, days=args.days, condition=args.condition,
                        min_price=args.min_price, pages=args.pages)
    print(f"Total sold rows collected: {len(rows)}")
    emit(
        rank(rows, args.min_sales, args.max_buy_pct),
        OUT / f"discovered_{stamp()}.csv",
        [
            ("DEMAND & LISTING DATA", [
                "product", "seed", "search_condition", "sold_listing_rows",
                "reported_units_sold", "unknown_quantity_rows",
                "quantity_coverage_pct", "example",
            ]),
            ("PRICING & PROFITABILITY", [
                "product", "median_price", "price_iqr_pct", "revenue",
                "net_before_cost", "max_buy_cost", "profit_per_unit",
                "profit_potential_sample",
            ]),
        ],
    )


# ---------- validate ----------
def trend_metrics(trends):
    def numeric(field, required=True):
        value = trends.get(field)
        if value is None and not required:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(
                f"The /v1/trends response must contain numeric '{field}'; "
                "inspect the saved trends_sample JSON."
            )
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"The /v1/trends '{field}' value must be non-negative.")
        return value

    units_sold = numeric("total_sold")
    sold_listings = numeric("sold_listings")
    unsold_listings = numeric("unsold_listings")
    days = numeric("days")
    sell_through_days = numeric("sell_through_days")
    sell_through = trends.get("sell_through_pct")
    if isinstance(sell_through, bool) or not isinstance(sell_through, (int, float)):
        total_listings = sold_listings + unsold_listings
        sell_through = (
            sold_listings / total_listings * 100 if total_listings else 0.0
        )
    else:
        sell_through = float(sell_through)
        if not math.isfinite(sell_through) or not 0 <= sell_through <= 100:
            raise ValueError(
                "The /v1/trends 'sell_through_pct' value must be between 0 and 100."
            )
    if days < 1 or sell_through_days < 1:
        raise ValueError("The /v1/trends response must report positive window lengths.")
    return (
        units_sold, sold_listings, unsold_listings, sell_through,
        days, sell_through_days,
    )


def cmd_validate(args):
    src = latest("discovered")
    print(f"Reading: {src}")
    df = pd.read_csv(src).head(args.top)
    ts = stamp()
    out, trend_samples = [], {}
    for _, row in df.iterrows():
        trend_params = {"q": row["product"], "site": "US", "days": args.days}
        search_condition = row.get("search_condition", None)
        if pd.notna(search_condition):
            trend_params["condition"] = search_condition
        t = comps("/v1/trends", **trend_params)
        trend_samples[row["product"]] = t
        (OUT / f"trends_sample_{ts}.json").write_text(
            json.dumps(trend_samples, indent=2)
        )
        units_sold, sold_listings, unsold_listings, st, trend_days, sell_through_days = trend_metrics(t)
        profit_per_unit = (
            float(row["median_price"]) * (1 - FEE_RATE) - SHIP_COST
            - float(row["median_price"]) * args.max_buy_pct / 100
        )
        units_per_day = units_sold / trend_days
        listings_per_day = sold_listings / sell_through_days
        sampled_rows = row.get("sold_listing_rows", row.get("units", None))
        rec = {
            "product": row["product"],
            "sampled_sold_listing_rows": sampled_rows,
            "sample_reported_units_sold": row.get("reported_units_sold", None),
            "sample_unknown_quantity_rows": row.get("unknown_quantity_rows", None),
            "sample_quantity_coverage_pct": row.get("quantity_coverage_pct", None),
            "trend_units_sold": units_sold,
            "trend_sold_listings": sold_listings,
            "trend_unsold_listings": unsold_listings,
            "trend_days": trend_days,
            "sell_through_days": sell_through_days,
            "units_per_day": units_per_day,
            "sold_listings_per_day": listings_per_day,
            "median_price": row["median_price"],
            "sell_through_pct": st,
            "net_before_cost": float(row["median_price"]) * (1 - FEE_RATE) - SHIP_COST,
            "max_buy_cost": float(row["median_price"]) * args.max_buy_pct / 100,
            "profit_per_unit": profit_per_unit,
            "profit_potential": max(profit_per_unit, 0) * units_per_day * st / 100,
            "price_iqr_pct": row.get("price_iqr_pct", None),
            "example": row["example"],
        }
        if args.active and ebay_pool.entries:
            active = active_count(row["product"])
            rec["active_now"] = active
            rec["months_of_supply"] = (
                active / (listings_per_day * 30) if listings_per_day else None
            )
        out.append(rec)
    res = pd.DataFrame(out).round({
        "sample_reported_units_sold": 1, "sample_unknown_quantity_rows": 1,
        "sample_quantity_coverage_pct": 1,
        "trend_units_sold": 1, "trend_sold_listings": 1,
        "trend_unsold_listings": 1, "units_per_day": 3,
        "sold_listings_per_day": 3, "median_price": 2,
        "sell_through_pct": 1, "net_before_cost": 2, "max_buy_cost": 2,
        "profit_per_unit": 2, "profit_potential": 2,
        "price_iqr_pct": 1, "months_of_supply": 1,
    })
    res = res.sort_values("profit_potential", ascending=False).reset_index(drop=True)
    emit(
        res,
        OUT / f"validated_{ts}.csv",
        [
            ("DEMAND & MARKET SUPPLY", [
                "product", "sampled_sold_listing_rows",
                "sample_reported_units_sold", "sample_unknown_quantity_rows",
                "sample_quantity_coverage_pct", "trend_units_sold",
                "trend_sold_listings", "trend_unsold_listings", "trend_days",
                "sell_through_days", "units_per_day", "sold_listings_per_day",
                "sell_through_pct", "active_now", "months_of_supply", "example",
            ]),
            ("PRICING & PROFITABILITY", [
                "product", "median_price", "price_iqr_pct", "net_before_cost",
                "max_buy_cost", "profit_per_unit", "profit_potential",
            ]),
        ],
    )


# ---------- cli ----------
def percentage(value):
    try:
        result = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number from 0 to 100") from exc
    if not math.isfinite(result) or not 0 <= result <= 100:
        raise argparse.ArgumentTypeError("must be a number from 0 to 100")
    return result


def positive_int(value):
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if result < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return result


def nonnegative_int(value):
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative integer") from exc
    if result < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return result


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")

    d = sub.add_parser("discover")
    d.add_argument("seeds", nargs="*")
    d.add_argument("--days", type=positive_int, default=90)
    d.add_argument("--condition", default=None)
    d.add_argument("--min-price", type=float, default=15)
    d.add_argument("--min-sales", type=nonnegative_int, default=5)
    d.add_argument("--pages", type=positive_int, default=1,
                   help="maximum sold-result pages to fetch per seed")
    d.add_argument("--max-buy-pct", type=percentage, default=DEFAULT_MAX_BUY_PCT,
                   help="maximum purchase cost as a percentage of median sold price")
    d.set_defaults(func=cmd_discover)

    v = sub.add_parser("validate")
    v.add_argument("--top", type=positive_int, default=15)
    v.add_argument("--days", type=positive_int, default=90)
    v.add_argument("--max-buy-pct", type=percentage, default=DEFAULT_MAX_BUY_PCT,
                   help="maximum purchase cost as a percentage of median sold price")
    v.add_argument("--active", action="store_true",
                   help="also fetch active count via Browse API")
    v.set_defaults(func=cmd_validate)

    argv = sys.argv[1:]
    if not argv:
        seeds = prompt_seeds()
        days = prompt_int("Days to look back", 90)
        min_sales = prompt_int("Minimum sampled sales per product", 5, minimum=0)
        max_buy_pct = prompt_float("Maximum buy cost (% of median sold price)", DEFAULT_MAX_BUY_PCT)
        argv = ["discover", *seeds,
                "--days", str(days), "--min-sales", str(min_sales),
                "--max-buy-pct", str(max_buy_pct)]

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()