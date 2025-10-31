# strategies/ema_atr.py
import pandas as pd

def ema(x: pd.Series, n: int): return x.ewm(span=n, adjust=False).mean()

def atr(df: pd.DataFrame, n: int = 14):
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([(high - low).abs(),
                    (high - prev_close).abs(),
                    (low - prev_close).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=1).mean()

def add_indicators(df: pd.DataFrame, min_atr_bps: float):
    out = df.copy()
    out["ema_fast"] = ema(out["close"], 12)
    out["ema_slow"] = ema(out["close"], 26)
    out["atr"] = atr(out, 14)
    out["atr_bps"] = (out["atr"] / out["close"]).fillna(0) * 10_000
    out["long_signal"] = (
        (out["ema_fast"] > out["ema_slow"])
        & (out["ema_fast"].shift(1) <= out["ema_slow"].shift(1))
        & (out["atr_bps"] >= float(min_atr_bps))
    )
    return out