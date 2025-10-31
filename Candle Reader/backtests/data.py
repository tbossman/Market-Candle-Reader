# backtests/data.py
import time, math, ccxt
import pandas as pd
from ccxt.base.errors import BadRequest

def _tf_to_ms(tf: str) -> int:
    n, u = int(tf[:-1]), tf[-1]
    mult = {"m":60_000, "h":3_600_000, "d":86_400_000}[u]
    return n * mult

def _tf_to_minutes(tf: str) -> int:
    n, u = int(tf[:-1]), tf[-1]
    mult = {"m":1, "h":60, "d":1440}[u]
    return n * mult

def _bars_needed(years: float, timeframe: str) -> int:
    return int(math.ceil(years * 365.25 * 24 * 60 / _tf_to_minutes(timeframe)))

def _dedupe_sort(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty: return df
    df = df.drop_duplicates(subset=["ts"], keep="last").sort_values("ts")
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True, errors="coerce")
    return df

def fetch_ccxt(ex, symbol, timeframe, years, limit_per_call=1000, sleep_sec=0.4, max_rows=120000):
    tf_ms = _tf_to_ms(timeframe)
    need  = _bars_needed(years, timeframe)
    now_ms = lambda: int(pd.Timestamp.utcnow().value // 1_000_000)
    target_start = now_ms() - int(years * 365.25 * 24 * 3600 * 1000)

    rows = []
    since = target_start
    prev_last = None

    print("[FETCH] smart clamp enabled")

    while True:
        # clamp since to avoid "start in the future"
        latest_allowed = now_ms() - tf_ms
        if since > latest_allowed:
            since = latest_allowed

        try:
            batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=limit_per_call)
        except (BadRequest, ccxt.RequestTimeout) as e:
            print(f"[WARN] {e.__class__.__name__} – retrying in {sleep_sec * 3:.1f}s")
            time.sleep(sleep_sec * 3)
            continue
        except BadRequest as e:
            # Coinbase often says: start must not be in the future
            # Retry once with a hard clamp to the last complete bar
            latest_allowed = now_ms() - tf_ms
            if since > latest_allowed:
                since = latest_allowed
                time.sleep(0.2)
                batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=limit_per_call)
            else:
                raise

        if not batch:
            print("[FETCH] forward: empty batch, stop.")
            break

        rows += batch
        last_ts = batch[-1][0]
        first_ts = batch[0][0]

        # progress / stop conditions
        if prev_last is not None and last_ts <= prev_last:
            print("[FETCH] forward: no progress, stop.")
            break
        prev_last = last_ts

        # advance cursor
        since = last_ts + tf_ms

        # periodic log
        if len(rows) % (limit_per_call * 5) < limit_per_call:
            f = pd.to_datetime(first_ts, unit="ms", utc=True)
            l = pd.to_datetime(last_ts, unit="ms", utc=True)
            print(f"[FETCH] rows={len(rows)} window={f} → {l}")

        # reached our goals?
        if len(rows) >= min(max_rows, int(need * 1.1)):
            print(f"[FETCH] forward: hit target rows (~{need}).")
            break

        # if we’re already at the last complete bar, stop
        if last_ts >= latest_allowed:
            print("[FETCH] forward: reached last complete bar.")
            break

        time.sleep(sleep_sec)

    df = pd.DataFrame(rows, columns=["ts","open","high","low","close","volume"])
    df = _dedupe_sort(df)
    return df