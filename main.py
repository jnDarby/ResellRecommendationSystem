# main.py  -  pip install requests pandas
from datetime import datetime
import argparse, base64, hashlib, json, pathlib, re, sys, time
import requests
import pandas as pd

FEE_RATE = 0.1325        # approx eBay final value fee; adjust per category
SHIP_COST = 6.0          # flat shipping guess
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

# ---------- Output ----------
def stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def emit(df, path):
    print(df.to_string(index=False))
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
BAD = re.compile(r"\b(lot|bundle|for parts|parts only|broken|untested|empty box|case only)\b", re.I)
MODEL = re.compile(r"\b(?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{4,}\b")


def product_key(title):
    for t in MODEL.findall(title):
        if not t.isdigit() or len(t) >= 4:
            return t.upper()
    return None


def collect(seed, days=90, condition=None, min_price=15, pages=1):
    rows = []
    for p in range(1, pages + 1):
        params = dict(q=seed, days=days, min_price=min_price, size=240, page=p)
        if condition:
            params["condition"] = condition
        items = comps("/v1/sold", **params).get("items", [])
        rows += items
        if len(items) < 240:
            break
    for r in rows:
        r["seed"] = seed
    return rows


def rank(rows, min_sales=5):
    cols = ["product", "units", "median_price", "revenue", "net_before_cost", "seed", "example"]
    if not rows:
        print("No sold rows returned; nothing to rank.")
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    df = df[~df["title"].str.contains(BAD)]
    df["product"] = df["title"].map(product_key)
    df = df.dropna(subset=["product"])
    g = df.groupby("product").agg(units=("price", "size"),
                                  median_price=("price", "median"),
                                  revenue=("price", "sum"),
                                  example=("title", "first"),
                                  seed=("seed", "first")).reset_index()
    g = g[g["units"] >= min_sales].copy()
    g["net_before_cost"] = g["median_price"] * (1 - FEE_RATE) - SHIP_COST
    g["example"] = g["example"].str.slice(0, 50)
    g = g.round({"median_price": 2, "revenue": 2, "net_before_cost": 2})
    return g[cols].sort_values("revenue", ascending=False).reset_index(drop=True)


def cmd_discover(args):
    rows = []
    for s in args.seeds:
        print(f"Collecting: {s}")
        rows += collect(s, days=args.days, condition=args.condition,
                        min_price=args.min_price)
    emit(rank(rows, args.min_sales), OUT / f"discovered_{stamp()}.csv")


# ---------- validate ----------
def cmd_validate(args):
    src = latest("discovered")
    print(f"Reading: {src}")
    df = pd.read_csv(src).head(args.top)
    ts = stamp()
    out = []
    for _, row in df.iterrows():
        t = comps("/v1/trends", q=row["product"], days=args.days)
        (OUT / f"trends_sample_{ts}.json").write_text(json.dumps(t, indent=2))
        st = t.get("sell_through_pct") or 0
        rec = {
            "product": row["product"],
            "units": row["units"],
            "median_price": row["median_price"],
            "sell_through_pct": st,
            "expected_revenue": row["units"] * row["median_price"] * st / 100,
            "net_before_cost": row["net_before_cost"],
            "example": row["example"],
        }
        if args.active and ebay_pool.entries:
            rec["active_now"] = active_count(row["product"])
        out.append(rec)
    res = pd.DataFrame(out).round({"expected_revenue": 2, "sell_through_pct": 1})
    res = res.sort_values("expected_revenue", ascending=False).reset_index(drop=True)
    emit(res, OUT / f"validated_{ts}.csv")


# ---------- cli ----------
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")

    d = sub.add_parser("discover")
    d.add_argument("seeds", nargs="*")
    d.add_argument("--days", type=int, default=90)
    d.add_argument("--condition", default=None)
    d.add_argument("--min-price", type=float, default=15)
    d.add_argument("--min-sales", type=int, default=5)
    d.set_defaults(func=cmd_discover)

    v = sub.add_parser("validate")
    v.add_argument("--top", type=int, default=15)
    v.add_argument("--days", type=int, default=90)
    v.add_argument("--active", action="store_true",
                   help="also fetch active count via Browse API")
    v.set_defaults(func=cmd_validate)

    argv = sys.argv[1:]
    if not argv:
        raw = input("Enter seed keywords (comma-separated, Enter for defaults): ")
        seeds = [k.strip() for k in raw.split(",") if k.strip()]
        if not seeds:
            seeds = DEFAULT_SEEDS
        argv = ["discover"] + seeds

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()