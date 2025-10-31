# backtests/sweep.py
from dataclasses import dataclass
import math
import numpy as np
import pandas as pd

@dataclass
class FeeModel:
    taker_fee_rate: float = 0.004   # 0.40% per side
    slippage_bps: int = 3           # per fill

def _slip(px: float, bps: float, is_entry: bool):
    # pessimistic: long entry worse (+), long exit worse (-)
    frac = (bps / 10_000.0)
    return px * (1 + (frac if is_entry else -frac))

def _to_grid(start: float, stop: float, step: float):
    n = int(round((stop - start) / step)) + 1
    return [start + i * step for i in range(n)]

def simulate_anchor_growth(
    df: pd.DataFrame,
    anchor_price: float,
    growth_pct: float,
    spend_quote: float,
    hold_bars: int,
    fee: FeeModel,
):
    """
    Strategy:
      - Enter long at CLOSE when price CLOSE crosses up through anchor_price
      - Take profit when HIGH >= entry * (1 + growth_pct%)
      - If not hit within 'hold_bars', exit at CLOSE of timeout bar
    Returns trades DataFrame and summary metrics
    """
    ts = df["ts"].to_numpy()
    o  = df["open"].to_numpy(dtype=float)
    h  = df["high"].to_numpy(dtype=float)
    l  = df["low"].to_numpy(dtype=float)
    c  = df["close"].to_numpy(dtype=float)

    rows = []
    i = 1
    n = len(df)
    slip = fee.slippage_bps

    while i < n:
        # wait for first cross above anchor
        if not (c[i-1] < anchor_price <= c[i]):
            i += 1
            continue

        # enter at close with slippage
        entry_px = _slip(c[i], slip, is_entry=True)
        if entry_px <= 0:
            i += 1; continue
        qty = spend_quote / entry_px
        target = (1.0 + growth_pct / 100.0) * entry_px  # target on *executed* entry
        # Walk forward until TP or timeout
        exit_j = None
        reason = None
        j = i + 1
        bound = min(n - 1, i + hold_bars)

        while j <= bound:
            # TP check (use HIGH and apply exit slippage)
            if h[j] >= target:
                exit_px = _slip(target, slip, is_entry=False)
                reason = "tp_hit"
                exit_j = j
                break
            j += 1

        if exit_j is None:
            # timeout: exit at close of bound bar with exit slippage
            exit_j = bound
            exit_px = _slip(c[exit_j], slip, is_entry=False)
            reason = "timeout"

        # fees on notional both sides
        fee_entry = spend_quote * fee.taker_fee_rate
        fee_exit  = (exit_px * qty) * fee.taker_fee_rate
        realized  = (exit_px - entry_px) * qty - fee_entry - fee_exit

        rows.append({
            "anchor": anchor_price,
            "growth_pct": growth_pct,
            "entry_ts": pd.to_datetime(ts[i]),
            "exit_ts":  pd.to_datetime(ts[exit_j]),
            "entry_px": entry_px,
            "exit_px":  exit_px,
            "qty": qty,
            "spend_quote": spend_quote,
            "reason": reason,
            "realized_pnl_usd": realized,
            "hold_bars": exit_j - i,
        })

        # advance to the bar after exit to avoid overlapping trades
        i = exit_j + 1

    trades = pd.DataFrame(rows)
    if trades.empty:
        summary = {
            "anchor": anchor_price,
            "growth_pct": growth_pct,
            "trades": 0,
            "pnl": 0.0,
            "win_rate": 0.0,
            "tp_rate": 0.0,
            "avg_hold_bars": 0.0,
            "profit_factor": 0.0,
        }
    else:
        pnl = trades["realized_pnl_usd"]
        wins = pnl[pnl > 0].sum()
        losses = -pnl[pnl < 0].sum()
        pf = (wins / losses) if losses > 0 else (float("inf") if wins > 0 else 0.0)
        summary = {
            "anchor": anchor_price,
            "growth_pct": growth_pct,
            "trades": int(len(trades)),
            "pnl": float(pnl.sum()),
            "win_rate": float((pnl > 0).mean()),
            "tp_rate": float((trades["reason"] == "tp_hit").mean()),
            "avg_hold_bars": float(trades["hold_bars"].mean()),
            "profit_factor": float(pf),
        }
    return trades, summary

def sweep_grid(
    df: pd.DataFrame,
    price_start: float, price_stop: float, price_step: float,
    growth_start: float, growth_stop: float, growth_step: float,
    spend_quote: float,
    hold_bars: int,
    fee: FeeModel,
):
    price_levels = _to_grid(price_start, price_stop, price_step)
    growth_pcts  = _to_grid(growth_start, growth_stop, growth_step)

    all_summ = []
    # (Optional) collect all trades if you want one big CSV later
    all_trades = []

    for p in price_levels:
        for g in growth_pcts:
            trades, summary = simulate_anchor_growth(
                df=df,
                anchor_price=p,
                growth_pct=g,
                spend_quote=spend_quote,
                hold_bars=hold_bars,
                fee=fee,
            )
            all_summ.append(summary)
            if not trades.empty:
                all_trades.append(trades)

    summary_df = pd.DataFrame(all_summ).sort_values(["pnl","profit_factor","win_rate"], ascending=[False, False, False])
    trades_df = pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame(columns=[
        "anchor","growth_pct","entry_ts","exit_ts","entry_px","exit_px","qty","spend_quote","reason","realized_pnl_usd","hold_bars"
    ])
    return summary_df, trades_df