# backtests/run_sweep.py
import os, json
import pandas as pd
from util.config import load_config
from backtests.data import fetch_ccxt
from backtests.sweep import FeeModel, sweep_grid

def _get_exchange_client(name: str):
    import ccxt
    klass = getattr(ccxt, name)
    ex = klass({
        "apiKey": os.environ.get("API_KEY"),
        "secret": os.environ.get("API_SECRET"),
    })
    ex.load_markets()
    return ex

def main():
    cfg = load_config("config.yml")
    exchange  = cfg.get("exchange", "coinbase")
    symbol    = cfg.get("symbol", "DOGE/USD")
    timeframe = cfg.get("timeframe", "15m")
    years     = int(cfg.get("years", 2))

    # Data
    data_cfg = cfg.get("data", {}) or {}
    limit_per_call = int(data_cfg.get("limit_per_call", 1000))
    sleep_sec      = float(data_cfg.get("sleep_sec", 0.35))
    max_rows       = int(data_cfg.get("max_rows", 180000))

    # Fees & spend
    fees_cfg = cfg.get("fees", {}) or {}
    taker_fee_rate = float(fees_cfg.get("taker_fee_rate", 0.004))
    slippage_bps   = int(fees_cfg.get("slippage_bps", 3))
    spend_quote    = float(cfg.get("sizing", {}).get("fixed_spend_quote", 50.0))

    # Sweep ranges (you can also override via env)
    sweep_cfg = cfg.get("sweep", {}) or {}
    p_start = float(os.environ.get("P_START", sweep_cfg.get("price_start", 0.60)))
    p_stop  = float(os.environ.get("P_STOP",  sweep_cfg.get("price_stop",  1.20)))
    p_step  = float(os.environ.get("P_STEP",  sweep_cfg.get("price_step",  0.01)))

    g_start = float(os.environ.get("G_START", sweep_cfg.get("growth_start", 0.1)))
    g_stop  = float(os.environ.get("G_STOP",  sweep_cfg.get("growth_stop",  4.0)))
    g_step  = float(os.environ.get("G_STEP",  sweep_cfg.get("growth_step",  0.1)))

    hold_bars = int(os.environ.get("HOLD_BARS", sweep_cfg.get("hold_bars", 96)))  # ~1 day on 15m

    # Load candles
    ex = _get_exchange_client(exchange)
    print(f"[LOAD] {exchange} • {symbol} • {timeframe} • {years}y (limit={limit_per_call}, max_rows={max_rows})")
    df = fetch_ccxt(ex, symbol, timeframe, years, limit_per_call, sleep_sec, max_rows)
    if df.empty:
        raise SystemExit("No candles loaded.")

    # Run sweep
    fee = FeeModel(taker_fee_rate=taker_fee_rate, slippage_bps=slippage_bps)
    summary_df, trades_df = sweep_grid(
        df=df,
        price_start=p_start, price_stop=p_stop, price_step=p_step,
        growth_start=g_start, growth_stop=g_stop, growth_step=g_step,
        spend_quote=spend_quote,
        hold_bars=hold_bars,
        fee=fee,
    )

    # Save
    os.makedirs("out", exist_ok=True)
    base = f"sweep_{exchange}_{symbol.replace('/','-')}_{timeframe}_{years}y"
    sum_csv = os.path.join("out", f"{base}_summary.csv")
    trd_csv = os.path.join("out", f"{base}_trades.csv")

    summary_df.to_csv(sum_csv, index=False)
    trades_df.to_csv(trd_csv, index=False)

    # Print top 10 combos
    topn = min(10, len(summary_df))
    print(f"[TOP {topn}] anchor,growth_pct,trades,pnl,win_rate,profit_factor,avg_hold_bars")
    print(summary_df.head(topn).to_string(index=False))
    print(f"[SAVE] {sum_csv}")
    print(f"[SAVE] {trd_csv}")

if __name__ == "__main__":
    main()