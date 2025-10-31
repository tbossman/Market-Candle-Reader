# backtests/run_capital_sweep_sl.py
import os
import pandas as pd
from util.config import load_config
from backtests.data import fetch_ccxt
from backtests.capital_sweep import FeeModel, sweep_capital_growth_sl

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
    data_cfg  = cfg.get("data", {}) or {}
    limit_per_call = int(data_cfg.get("limit_per_call", 1000))
    sleep_sec      = float(data_cfg.get("sleep_sec", 0.35))
    max_rows       = int(data_cfg.get("max_rows", 180000))

    fees_cfg = cfg.get("fees", {}) or {}
    taker_fee_rate = float(fees_cfg.get("taker_fee_rate", 0.004))
    slippage_bps   = int(fees_cfg.get("slippage_bps", 3))

    # Sweep ranges
    sw = cfg.get("capital_sweep_sl", {}) or {}
    invest_start = float(os.environ.get("INVEST_START", sw.get("invest_start", 100.0)))
    invest_stop  = float(os.environ.get("INVEST_STOP",  sw.get("invest_stop",  400.0)))
    invest_step  = float(os.environ.get("INVEST_STEP",  sw.get("invest_step",   50.0)))

    growth_start = float(os.environ.get("GROWTH_START", sw.get("growth_start", 0.5)))
    growth_stop  = float(os.environ.get("GROWTH_STOP",  sw.get("growth_stop",  4.0)))
    growth_step  = float(os.environ.get("GROWTH_STEP",  sw.get("growth_step",  0.1)))

    # Dynamic SL = sl_ratio * TP (default 2/3)
    sl_ratio = float(os.environ.get("SL_RATIO", sw.get("sl_ratio", (2.0/3.0))))

    ex = _get_exchange_client(exchange)
    print(f"[LOAD] {exchange} • {symbol} • {timeframe} • {years}y")
    df = fetch_ccxt(ex, symbol, timeframe, years, limit_per_call, sleep_sec, max_rows)
    if df.empty:
        raise SystemExit("No candles loaded.")

    fee = FeeModel(taker_fee_rate=taker_fee_rate, slippage_bps=slippage_bps)
    summary_df, trades_df = sweep_capital_growth_sl(
        df=df,
        invest_start=invest_start, invest_stop=invest_stop, invest_step=invest_step,
        growth_start=growth_start, growth_stop=growth_stop, growth_step=growth_step,
        fee=fee,
        target_rr=0.31,   # <-- dynamic SL applied inside the sweep
    )

    os.makedirs("out", exist_ok=True)
    base = f"capitalSL_{exchange}_{symbol.replace('/','-')}_{timeframe}_{years}y"
    sum_csv = os.path.join("out", f"{base}_summary.csv")
    trd_csv = os.path.join("out", f"{base}_trades.csv")

    summary_df.to_csv(sum_csv, index=False)
    trades_df.to_csv(trd_csv, index=False)

    topn = min(10, len(summary_df))
    print(f"[TOP {topn}] investment,growth_pct,trades,pnl,win_rate,profit_factor")
    if topn:
        print(summary_df.head(topn).to_string(index=False))
    print(f"[SAVE] {sum_csv}")
    print(f"[SAVE] {trd_csv}")

if __name__ == "__main__":
    main()