# util/config.py
import os, yaml

_ENV_MAP = {
    "EXCHANGE": ("exchange",),
    "SYMBOL": ("symbol",),
    "TIMEFRAME": ("timeframe",),
    "DATA_SOURCE": ("data_source",),
    "YEARS": ("years",),
    "CSV_PATH": ("csv_path",),
    "TAKER_FEE_RATE": ("fees","taker_fee_rate"),
    "SLIPPAGE_BPS": ("fees","slippage_bps"),
    "FIXED_SPEND_QUOTE": ("sizing","fixed_spend_quote"),
    "MIN_ATR_BPS": ("gates","min_atr_bps"),
    "SL_ATR_MULT": ("stops_targets","sl_atr_mult"),
    "TP_ATR_MULT": ("stops_targets","tp_atr_mult"),
    "TP_MIN_ABS": ("stops_targets","tp_min_abs"),
    "TP_MIN_BPS": ("stops_targets","tp_min_bps"),
    "RR_MIN": ("stops_targets","rr_min"),
    "RR_MAX": ("stops_targets","rr_max"),
}

def _coerce(v):
    if v is None: return None
    s = str(v).strip()
    if s.lower() in ("true","false"): return s.lower()=="true"
    try:
        if "." in s: return float(s)
        return int(s)
    except: return s

def load_config(path="config.yml"):
    with open(path, "r") as f:
        cfg = yaml.safe_load(f) or {}
    for env_key, path in _ENV_MAP.items():
        if env_key in os.environ:
            node = cfg
            for k in path[:-1]:
                node = node.setdefault(k, {})
            node[path[-1]] = _coerce(os.environ[env_key])
    return cfg