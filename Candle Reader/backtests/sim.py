# backtests/sim.py

import math
import pandas as pd, os, json
from dataclasses import dataclass

@dataclass
class FeeModel:
    taker_fee_rate: float = 0.004   # 0.40% per side
    slippage_bps: int = 3           # entry/exit slippage (bps)

def simulate_long(df: pd.DataFrame, *,
                  sl_atr_mult: float, tp_atr_mult: float,
                  tp_min_abs: float, tp_min_bps: int,
                  rr_min: float, rr_max: float,
                  spend_quote: float, fee: FeeModel,
                  fee_edge_buffer: float = 1.05):
    """
    Long-only simulation with ATR SL/TP, fees, slippage, and a fee-aware TP floor.
    'tp_hit' vs PnL can differ; win_rate is PnL-based truth. Also returns tp_rate.
    """
    rows = []
    # pull arrays for speed
    ts   = df["ts"].values
    o    = df["open"].values
    hi   = df["high"].values
    lo   = df["low"].values
    cl   = df["close"].values
    atr  = df["atr"].values
    sig  = df["long_signal"].values

    n, i = len(df), 1
    slip_frac = fee.slippage_bps / 10_000.0

    while i < n:
        if not bool(sig[i]):
            i += 1
            continue

        price  = float(cl[i])        # enter at close of signal bar (use open[i+1] if you prefer)
        atr_i  = float(atr[i])
        if price <= 0 or atr_i <= 0:
            i += 1
            continue

        # Base distances from ATR
        sl_dist = sl_atr_mult * atr_i
        tp_dist = tp_atr_mult * atr_i

        # TP floors
        # 1) absolute floor and bps floor
        tp_floor_abs = max(tp_min_abs, price * (tp_min_bps / 10_000.0))
        # 2) fee-aware: both sides taker fees + both sides slippage, with cushion
        fee_floor_frac = (fee.taker_fee_rate * 2.0) + (slip_frac * 2.0)
        tp_floor_fee   = price * fee_floor_frac * float(fee_edge_buffer)

        # Enforce the strongest floor
        tp_dist = max(tp_dist, tp_floor_abs, tp_floor_fee)

        # R-band check after floors
        netR = tp_dist / max(sl_dist, 1e-12)
        if not (rr_min <= netR <= rr_max):
            i += 1
            continue

        # Entry with pessimistic slippage
        entry_px = price * (1 + slip_frac)
        qty = spend_quote / entry_px

        # Levels (reference on mid; slippage applied on execution below)
        sl_px = price - sl_dist
        tp_px = price + tp_dist

        # Walk forward to first hit (conservative: SL wins ties within a bar)
        j = i + 1
        exit_px = None
        reason  = None
        while j < n:
            sl_hit = float(lo[j]) <= sl_px
            tp_hit = float(hi[j]) >= tp_px
            if sl_hit or tp_hit:
                if sl_hit:   # SL first on same-bar conflict
                    exit_px = sl_px * (1 - slip_frac)
                    reason  = "sl_hit"
                else:
                    exit_px = tp_px * (1 - slip_frac)
                    reason  = "tp_hit"
                break
            j += 1

        if reason is None:
            # No hit by the end; close at last close with exit slippage
            exit_px = float(cl[-1]) * (1 - slip_frac)
            reason  = "eod_close"
            j = n - 1

        # Fees (taker on notional in/out)
        fee_entry = spend_quote * fee.taker_fee_rate
        fee_exit  = (exit_px * qty) * fee.taker_fee_rate

        # Realized PnL for a long
        realized = (exit_px - entry_px) * qty - fee_entry - fee_exit

        rows.append({
            "entry_ts": pd.to_datetime(ts[i]),
            "exit_ts":  pd.to_datetime(ts[j]),
            "entry_px": entry_px,
            "exit_px":  exit_px,
            "qty":      qty,
            "spend_quote": spend_quote,
            "sl": sl_px,
            "tp": tp_px,
            "reason": reason,
            "realized_pnl_usd": realized,
            "r_multiple": (exit_px - entry_px) / max(sl_dist, 1e-12),
            # helpful audit fields:
            "tp_floor_abs": tp_floor_abs,
            "tp_floor_fee": tp_floor_fee,
            "netR": netR,
        })

        # advance beyond exit bar
        i = max(j, i + 1)

    trades = pd.DataFrame(rows)
    return trades, summarize(trades)

def summarize(trades: pd.DataFrame) -> dict:
    """PnL-based win rate + raw TP frequency (tp_rate)."""
    if trades.empty:
        return {
            "trades": 0, "win_rate": 0.0, "tp_rate": 0.0,
            "profit_factor": 0.0, "sharpe": 0.0, "max_dd": 0.0, "pnl": 0.0
        }
    pnl = trades["realized_pnl_usd"]
    wins   = pnl[pnl > 0].sum()
    losses = -pnl[pnl < 0].sum()
    profit_factor = (wins / losses) if losses > 0 else float("inf")
    win_rate = float((pnl > 0).mean())
    tp_rate  = float((trades["reason"] == "tp_hit").mean())
    sharpe = pnl.mean() / (pnl.std(ddof=1) + 1e-12) * (len(pnl) ** 0.5)
    eq = pnl.cumsum()
    max_dd = (eq - eq.cummax()).min()
    return {
        "trades": int(len(trades)),
        "win_rate": win_rate,
        "tp_rate": tp_rate,
        "profit_factor": float(profit_factor),
        "sharpe": float(sharpe),
        "max_dd": float(max_dd),
        "pnl": float(pnl.sum()),
    }
    
def save_results(trades_df: pd.DataFrame, summary: dict, out_dir: str, base_name: str, save_equity: bool = True):
    """
    Saves:
      - trades CSV   -> {out_dir}/{base_name}_trades.csv
      - summary JSON -> {out_dir}/{base_name}_summary.json
      - equity CSV   -> {out_dir}/{base_name}_equity.csv
    """
    os.makedirs(out_dir, exist_ok=True)

    trades_path = os.path.join(out_dir, f"{base_name}_trades.csv")
    trades_df.to_csv(trades_path, index=False)

    summary_path = os.path.join(out_dir, f"{base_name}_summary.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    equity_path = None
    if save_equity:
        if not trades_df.empty:
            eq = trades_df["realized_pnl_usd"].cumsum().rename("equity")
            eq_df = pd.DataFrame({"exit_ts": trades_df["exit_ts"], "equity": eq})
        else:
            eq_df = pd.DataFrame(columns=["exit_ts","equity"])
        equity_path = os.path.join(out_dir, f"{base_name}_equity.csv")
        eq_df.to_csv(equity_path, index=False)

    return {"trades": trades_path, "summary": summary_path, "equity": equity_path}