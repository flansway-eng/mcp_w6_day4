import json
import os
from datetime import date
from pathlib import Path
import requests

CACHE_DIR = Path("cache")
CACHE_DIR.mkdir(exist_ok=True)

BASE_URL = (os.getenv("POLYGON_BASE_URL") or "https://api.polygon.io").strip()

def _api_key() -> str:
    k = (os.getenv("POLYGON_API_KEY") or "").strip()
    if not k:
        raise RuntimeError("POLYGON_API_KEY manquant (.env)")
    return k

def _cache_path(name: str) -> Path:
    return CACHE_DIR / name

def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))

def _save(p: Path, data: dict) -> None:
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

def _get_json(path: str, params: dict) -> dict:
    """
    Appel HTTP Polygon sans jamais exposer apiKey dans les erreurs.
    """
    url = f"{BASE_URL}{path}"
    r = requests.get(url, params=params, timeout=25)
    if r.status_code >= 400:
        head = (r.text or "")[:250].replace("\n", " ")
        raise RuntimeError(f"Polygon HTTP {r.status_code} on {path} | body_head={head!r}")
    return r.json()

def fetch_full_market_snapshot(today: date) -> dict:
    """
    Full market snapshot (souvent restreint selon plan)
    GET /v2/snapshot/locale/us/markets/stocks/tickers
    """
    p = _cache_path(f"full_{today.isoformat()}.json")
    if p.exists():
        return _load(p)
    data = _get_json(
        "/v2/snapshot/locale/us/markets/stocks/tickers",
        {"apiKey": _api_key()},
    )
    _save(p, data)
    return data

def fetch_prev_day_bar(symbol: str) -> dict:
    """
    Previous day bar (fallback)
    GET /v2/aggs/ticker/{ticker}/prev
    """
    sym = symbol.upper().strip()
    p = _cache_path(f"prev_{sym}_{date.today().isoformat()}.json")
    if p.exists():
        return _load(p)
    data = _get_json(
        f"/v2/aggs/ticker/{sym}/prev",
        {"apiKey": _api_key()},
    )
    _save(p, data)
    return data

def _extract_price_from_full_snapshot(data: dict, symbol: str) -> float:
    sym = symbol.upper().strip()
    tickers = data.get("tickers") or data.get("results") or []
    if not isinstance(tickers, list):
        raise RuntimeError("Full snapshot: format inattendu (tickers/results).")

    for t in tickers:
        if not isinstance(t, dict):
            continue
        if t.get("ticker") == sym or t.get("symbol") == sym:
            # champs fréquents
            for a, b in [("prevDay", "c"), ("day", "c"), ("lastTrade", "p")]:
                obj = t.get(a)
                if isinstance(obj, dict) and isinstance(obj.get(b), (int, float)):
                    return float(obj[b])
    raise RuntimeError(f"Full snapshot: ticker {sym} introuvable.")

def _extract_close_from_prev_bar(data: dict) -> float:
    results = data.get("results") or []
    if not results:
        raise RuntimeError("Prev bar: results vide.")
    bar = results[0]
    if not isinstance(bar, dict) or "c" not in bar:
        raise RuntimeError("Prev bar: champ close 'c' absent.")
    return float(bar["c"])

def get_share_price_auto(symbol: str) -> dict:
    """
    Retour dict:
      ok=True, price, source
      ok=False, error
    Stratégie:
      1) tente full snapshot (cache)
      2) si 403 -> fallback prev-day-bar (cache)
    """
    sym = symbol.upper().strip()

    # 1) tenter snapshot complet
    try:
        snap = fetch_full_market_snapshot(date.today())
        price = _extract_price_from_full_snapshot(snap, sym)
        return {"ok": True, "symbol": sym, "price": price, "source": "full_snapshot_cached"}
    except RuntimeError as e:
        msg = str(e)

        # 2) fallback si 403 (forbidden)
        if "HTTP 403" in msg:
            try:
                prev = fetch_prev_day_bar(sym)
                price = _extract_close_from_prev_bar(prev)
                return {"ok": True, "symbol": sym, "price": price, "source": "prev_day_bar_cached"}
            except RuntimeError as e2:
                return {"ok": False, "symbol": sym, "error": f"Fallback prev-day failed: {e2}"}

        # autre erreur
        return {"ok": False, "symbol": sym, "error": msg}
