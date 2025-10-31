# backtests/capital_sweep.py
from dataclasses import dataclass
import pandas as pd

@dataclass
class FeeModel:
    taker_fee_rate: float = 0.004   # e.g., 0.40% taker
    slippage_bps: int = 3           # per fill, in bps

def _slip(px: float, bps: int, is_entry: bool) -> float:
    frac = (bps / 10_000.0)
    return px * (1 + (frac if is_entry else -frac))

def simulate_capital_growth(
    df: pd.DataFrame,
    investment_usd: float,
    growth_pct: float,
    hold_bars: int,
    fee: FeeModel,
):
    """
    Rolling long-only simulation:
      - Enter at the next bar's CLOSE (with entry slippage) after being flat.
      - TP when HIGH >= entry_px * (1 + growth_pct/100).
      - If not hit within 'hold_bars', exit at CLOSE of timeout bar (with exit slippage).
      - On exit, immediately re-enter on the next bar's CLOSE, repeating the process.
    invest is fixed per trade (no compounding of stake; PnL accumulates separately).
    Returns: (trades_df, summary_dict)
    """
    if df.empty:
        return pd.DataFrame(), {
            "investment": investment_usd, "growth_pct": growth_pct, "trades": 0,
            "pnl": 0.0, "win_rate": 0.0, "tp_rate": 0.0, "avg_hold_bars": 0.0, "profit_factor": 0.0,
        }

    ts = df["ts"].to_numpy()
    hi = df["high"].to_numpy(dtype=float)
    cl = df["close"].to_numpy(dtype=float)

    rows = []
    i, n = 1, len(df)
    slip = fee.slippage_bps

    # start flat → first entry on bar 1 close (bar 0 is only for history)
    while i < n:
        # enter at close with slippage
        entry_px = _slip(cl[i], slip, is_entry=True)
        if entry_px <= 0: i += 1; continue
        qty = (investment_usd / entry_px) * (1 - fee.taker_fee_rate)        
        tp_px = entry_px * (1.0 + growth_pct / 100.0)

        # search forward up to hold_bars
        j = i + 1
        bound = min(n - 1, i + hold_bars)
        reason = None
        exit_px = None

        while j <= bound:
            if hi[j] >= tp_px:
                exit_px = _slip(tp_px, slip, is_entry=False)
                reason = "tp_hit"
                break
            j += 1

        if reason is None:
            # timeout
            j = bound
            exit_px = _slip(cl[j], slip, is_entry=False)
            reason = "timeout"

        # taker fees on notional both sides
        fee_entry = investment_usd * fee.taker_fee_rate
        fee_exit  = (exit_px * qty) * fee.taker_fee_rate
        realized  = (exit_px - entry_px) * qty - fee_entry - fee_exit

        rows.append({
            "investment": investment_usd,
            "growth_pct": growth_pct,
            "entry_ts": pd.to_datetime(ts[i]),
            "exit_ts":  pd.to_datetime(ts[j]),
            "entry_px": entry_px,
            "exit_px":  exit_px,
            "qty": qty,
            "reason": reason,
            "realized_pnl_usd": realized,
            "hold_bars": j - i,
        })

        # re-enter on the bar after exit
        i = j + 1

    trades = pd.DataFrame(rows)
    if trades.empty:
        summ = { "investment": investment_usd, "growth_pct": growth_pct, "trades": 0,
                 "pnl": 0.0, "win_rate": 0.0, "tp_rate": 0.0, "avg_hold_bars": 0.0, "profit_factor": 0.0 }
    else:
        pnl = trades["realized_pnl_usd"]
        wins = pnl[pnl > 0].sum()
        losses = -pnl[pnl < 0].sum()
        pf = (wins / losses) if losses > 0 else (float("inf") if wins > 0 else 0.0)
        summ = {
            "investment": investment_usd,
            "growth_pct": growth_pct,
            "trades": int(len(trades)),
            "pnl": float(pnl.sum()),
            "win_rate": float((pnl > 0).mean()),
            "tp_rate": float((trades["reason"] == "tp_hit").mean()),
            "avg_hold_bars": float(trades["hold_bars"].mean()),
            "profit_factor": float(pf),
        }
    return trades, summ

def _grid(start: float, stop: float, step: float):
    # inclusive grid with step; works for ints/floats
    if step <= 0: raise ValueError("step must be > 0")
    n = int(round((stop - start) / step)) + 1
    return [start + i * step for i in range(n)]

def sweep_capital_growth(
    df: pd.DataFrame,
    invest_start: float, invest_stop: float, invest_step: float,
    growth_start: float, growth_stop: float, growth_step: float,
    hold_bars: int,
    fee: FeeModel,
):
    inv_grid = _grid(invest_start, invest_stop, invest_step)
    g_grid   = _grid(growth_start, growth_stop, growth_step)

    all_summ = []
    all_trades = []

    for inv in inv_grid:
        for g in g_grid:
            trades, summ = simulate_capital_growth(
                df=df,
                investment_usd=float(inv),
                growth_pct=float(g),
                hold_bars=int(hold_bars),
                fee=fee,
            )
            all_summ.append(summ)
            if not trades.empty:
                all_trades.append(trades)

    summary_df = pd.DataFrame(all_summ).sort_values(
        ["pnl","profit_factor","win_rate"], ascending=[False, False, False]
    )
    trades_df = pd.concat(all_trades, ignore_index=True) if all_trades else pd.DataFrame(columns=[
        "investment","growth_pct","entry_ts","exit_ts","entry_px","exit_px","qty","reason","realized_pnl_usd","hold_bars"
    ])
    return summary_df, trades_df

# --- SL-only variants (no timeout) ---

def simulate_capital_growth_sl_only(
    df: pd.DataFrame,
    investment_usd: float,
    growth_pct: float,
    stop_loss_pct: float,
    fee: FeeModel,
):
    """
    Rolling long-only:
      - Enter next bar's CLOSE with slippage
      - Exit ONLY on TP (HIGH >= entry*(1+g)) or SL (LOW <= entry*(1-s))
      - If neither occurs by end of data, close at last close with reason='eod'
    Fixed investment per trade (no compounding).
    """
    if df.empty:
        return pd.DataFrame(), {
            "investment": investment_usd, "growth_pct": growth_pct, "stop_loss_pct": stop_loss_pct,
            "trades": 0, "pnl": 0.0, "win_rate": 0.0, "tp_rate": 0.0, "sl_rate": 0.0,
            "profit_factor": 0.0, "avg_hold_bars": 0.0,
        }

    ts = df["ts"].to_numpy()
    hi = df["high"].to_numpy(dtype=float)
    lo = df["low"].to_numpy(dtype=float)
    cl = df["close"].to_numpy(dtype=float)

    rows = []
    i, n = 1, len(df)
    slip = fee.slippage_bps

    def _slip(px: float, bps: int, is_entry: bool) -> float:
        frac = (bps / 10_000.0)
        return px * (1 + (frac if is_entry else -frac))

    while i < n:
        # Enter at next bar's close
       # Enter at next bar's close
        entry_px = _slip(cl[i], slip, is_entry=True)
        if entry_px <= 0:
            i += 1; continue

        # ✅ Full qty; fees charged separately below
        qty = investment_usd / entry_px
        tp_px = entry_px * (1.0 + growth_pct / 100.0)
        sl_px = entry_px * (1.0 - stop_loss_pct / 100.0)

        # Walk forward until TP or SL
        j = i + 1
        reason, exit_px = None, None
        while j < n:
            tp_hit = hi[j] >= tp_px
            sl_hit = lo[j] <= sl_px
            if tp_hit or sl_hit:
                if tp_hit and sl_hit:
                    # ✅ Neutral handling when both happen in same bar
                    exit_px = _slip( (tp_px + sl_px) / 2.0, slip, is_entry=False )
                    reason = "both_hit"
                elif tp_hit:
                    exit_px = _slip(tp_px, slip, is_entry=False)
                    reason = "tp_hit"
                else:
                    exit_px = _slip(sl_px, slip, is_entry=False)
                    reason = "sl_hit"
                break
            j += 1

        if reason is None:
            # End of data safety close (rare, only last trade)
            j = n - 1
            exit_px = _slip(cl[j], slip, is_entry=False)
            reason = "eod"

        # ✅ Fees once per side, qty unchanged
        fee_entry = investment_usd * fee.taker_fee_rate
        fee_exit  = (exit_px * qty) * fee.taker_fee_rate
        realized  = (exit_px - entry_px) * qty - fee_entry - fee_exit

        rows.append({
            "investment": investment_usd,
            "growth_pct": growth_pct,
            "stop_loss_pct": stop_loss_pct,
            "entry_ts": pd.to_datetime(ts[i]),
            "exit_ts":  pd.to_datetime(ts[j]),
            "entry_px": entry_px,
            "exit_px":  exit_px,
            "qty": qty,
            "reason": reason,
            "realized_pnl_usd": realized,
            "hold_bars": j - i,
        })

        i = j + 1  # re-enter the bar after exit

    trades = pd.DataFrame(rows)
    if trades.empty:
        summary = {
            "investment": investment_usd, "growth_pct": growth_pct, "stop_loss_pct": stop_loss_pct,
            "trades": 0, "pnl": 0.0, "win_rate": 0.0, "tp_rate": 0.0, "sl_rate": 0.0,
            "profit_factor": 0.0, "avg_hold_bars": 0.0,
        }
    else:
        pnl = trades["realized_pnl_usd"]
        wins   = pnl[pnl > 0].sum()
        losses = -pnl[pnl < 0].sum()
        pf = (wins / losses) if losses > 0 else (float("inf") if wins > 0 else 0.0)
        summary = {
            "investment": investment_usd,
            "growth_pct": growth_pct,
            "stop_loss_pct": stop_loss_pct,
            "trades": int(len(trades)),
            "pnl": float(pnl.sum()),
            "win_rate": float((pnl > 0).mean()),
            "tp_rate": float((trades["reason"] == "tp_hit").mean()),
            "sl_rate": float((trades["reason"] == "sl_hit").mean()),
            "profit_factor": float(pf),
            "avg_hold_bars": float(trades["hold_bars"].mean()),
        }
    return trades, summary

# backtests/capital_sweep.py

def sweep_capital_growth_sl(
    df: pd.DataFrame,
    invest_start: float, invest_stop: float, invest_step: float,
    growth_start: float, growth_stop: float, growth_step: float,
    fee: FeeModel,
    target_rr: float = 0.31,   # net R:R target
):
    def _grid(start: float, stop: float, step: float):
        if step <= 0:
            raise ValueError("step must be > 0")
        n = int(round((stop - start) / step)) + 1
        return [start + i * step for i in range(n)]

    inv_grid = _grid(invest_start, invest_stop, invest_step)
    g_grid = _grid(growth_start, growth_stop, growth_step)

    # round-trip friction in % (both sides)
    C = 2.0 * (fee.taker_fee_rate + fee.slippage_bps / 10_000.0) * 100.0

    all_summ, all_trades = [], []
    for inv in inv_grid:
        for g in g_grid:
            # required SL so that (g - C) / (sl + C) = target_rr
            sl = (g - (target_rr + 1.0) * C) / target_rr

            # skip impossible TPs (g too small to beat fees for this RR)
            if sl < 0:
                continue

            tr, sm = simulate_capital_growth_sl_only(
                df=df,
                investment_usd=float(inv),
                growth_pct=float(g),
                stop_loss_pct=float(sl),
                fee=fee,
            )
            sm["sl_pct"] = float(sl)
            sm["target_rr_net"] = float(target_rr)
            sm["friction_pct_roundtrip"] = float(C)

            pnl = tr["realized_pnl_usd"] if not tr.empty else pd.Series(dtype=float)
            if not tr.empty:
                wins = pnl[pnl > 0].mean() if (pnl > 0).any() else float("nan")
                losses = -pnl[pnl < 0].mean() if (pnl < 0).any() else float("nan")
                sm["avg_rr_net_realized"] = (
                    wins / losses if (wins == wins and losses and losses > 0) else float("nan")
                )
            else:
                sm["avg_rr_net_realized"] = float("nan")

            all_summ.append(sm)
            if not tr.empty:
                all_trades.append(tr)

    summary_df = pd.DataFrame(all_summ).sort_values(
        ["pnl", "profit_factor", "win_rate"], ascending=[False, False, False]
    )
    trades_df = (
        pd.concat(all_trades, ignore_index=True)
        if all_trades
        else pd.DataFrame(
            columns=[
                "investment", "growth_pct", "stop_loss_pct", "entry_ts", "exit_ts",
                "entry_px", "exit_px", "qty", "reason", "realized_pnl_usd", "hold_bars",
            ]
        )
    )

    return summary_df, trades_df