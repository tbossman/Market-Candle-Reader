# backtests/run_backtest.py
import os
import sys
from util.config import load_config
from backtests.data import fetch_ccxt
from backtests.sim import FeeModel, simulate_long, save_results
from strategies.ema_atr import add_indicators


def _get_exchange_client(name: str):
    """
    Build a ccxt client only when data_source=ccxt.
    API keys are read from environment if present (API_KEY, API_SECRET).
    """
    try:
        import ccxt  # imported lazily to allow csv-only runs without ccxt installed
    except Exception as e:
        raise SystemExit(f"ccxt is required for data_source=ccxt: {e}")
    klass = getattr(ccxt, name)
    key = os.environ.get("API_KEY")
    secret = os.environ.get("API_SECRET")
    ex = klass({"apiKey": key, "secret": secret})
    ex.load_markets()
    return ex

def main():
    # --- Load config ---
    cfg = load_config("config.yml")

    exchange   = cfg.get("exchange", "kraken")
    symbol     = cfg.get("symbol", "DOGE/USD")
    timeframe  = cfg.get("timeframe", "15m")
    years      = int(cfg.get("years", 2))
    source     = (cfg.get("data_source", "ccxt") or "ccxt").lower()

    data_cfg   = cfg.get("data", {}) or {}
    limit_per_call = int(data_cfg.get("limit_per_call", 1000))
    sleep_sec      = float(data_cfg.get("sleep_sec", 0.4))
    max_rows       = int(data_cfg.get("max_rows", 120000))
    csv_path       = cfg.get("csv_path", "")

    fees_cfg   = cfg.get("fees", {}) or {}
    taker_fee_rate = float(fees_cfg.get("taker_fee_rate", 0.004))
    slippage_bps   = int(fees_cfg.get("slippage_bps", 3))
    fee_edge_buffer = float(fees_cfg.get("fee_edge_buffer", 1.05))

    sizing_cfg = cfg.get("sizing", {}) or {}
    fixed_spend_quote = float(sizing_cfg.get("fixed_spend_quote", 50.0))

    gates_cfg  = cfg.get("gates", {}) or {}
    min_atr_bps = float(gates_cfg.get("min_atr_bps", 8))

    st_cfg = cfg.get("stops_targets", {}) or {}
    sl_atr_mult = float(st_cfg.get("sl_atr_mult", 1.0))
    tp_atr_mult = float(st_cfg.get("tp_atr_mult", 1.5))
    tp_min_abs  = float(st_cfg.get("tp_min_abs", 0.0))
    tp_min_bps  = int(st_cfg.get("tp_min_bps", 0))
    rr_min      = float(st_cfg.get("rr_min", 1.40))
    rr_max      = float(st_cfg.get("rr_max", 1.55))

    # --- Load candles ---
    if source == "ccxt":
        ex = _get_exchange_client(exchange)
        print(f"[LOAD] {exchange} • {symbol} • {timeframe} • {years}y (limit={limit_per_call}, max_rows={max_rows})")
        df = fetch_ccxt(
            ex, symbol, timeframe,
            years=years,
            limit_per_call=limit_per_call,
            sleep_sec=sleep_sec,
            max_rows=max_rows,
        )
    elif source == "csv":
        if not csv_path:
            raise SystemExit("Set csv_path in config.yml (or CSV_PATH env) when data_source=csv.")
        print(f"[LOAD] csv • {csv_path}")
        df = load_csv(csv_path)
    else:
        raise SystemExit(f"Unknown data_source '{source}'. Use 'ccxt' or 'csv'.")

    if df.empty:
        raise SystemExit("No candles loaded. Try increasing YEARS/max_rows or verify CSV path.")

    # --- Indicators / signals (define feats BEFORE anything else uses it) ---
    feats = add_indicators(df, min_atr_bps=min_atr_bps)

    # --- Span info (safe now that feats exists) ---
    first_ts = feats["ts"].iloc[0]
    last_ts  = feats["ts"].iloc[-1]
    bars     = len(feats)
    print(f"[SPAN] {first_ts} → {last_ts}  bars={bars}")

    # --- Simulation ---
    fee = FeeModel(taker_fee_rate=taker_fee_rate, slippage_bps=slippage_bps)
    trades, summary = simulate_long(
        feats,
        sl_atr_mult=sl_atr_mult,
        tp_atr_mult=tp_atr_mult,
        tp_min_abs=tp_min_abs,
        tp_min_bps=tp_min_bps,
        rr_min=rr_min,
        rr_max=rr_max,
        spend_quote=fixed_spend_quote,
        fee=fee,
        fee_edge_buffer=fee_edge_buffer,
    )

    # --- Save results ---
    base  = f"{exchange}_{symbol.replace('/','-')}_{timeframe}_{years}y"
    paths = save_results(trades, summary, out_dir="out", base_name=base, save_equity=True)

    # --- Report ---
    tp_rate_pct = summary.get("tp_rate", 0.0) * 100.0
    print(
        f"[DONE] trades={summary['trades']} pnl={summary['pnl']:.2f} "
        f"win={summary['win_rate']*100:.1f}% (tp_rate={tp_rate_pct:.1f}%) "
        f"PF={summary['profit_factor']:.2f} Sharpe={summary['sharpe']:.2f} MaxDD={summary['max_dd']:.2f}"
    )
    print(f"[SAVE] {paths['trades']}")
    print(f"[SAVE] {paths['summary']}")
    if paths.get("equity"):
        print(f"[SAVE] {paths['equity']}")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[INTERRUPTED] Exiting.", file=sys.stderr)
        sys.exit(130)