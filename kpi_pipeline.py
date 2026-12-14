"""
kpi_pipeline.py
---------------
Automated finance KPI pipeline (portfolio metrics reference engine).
Downloads OHLCV data for one or more tickers, computes key financial KPIs,
generates a 4-panel chart per ticker, and saves a combined CSV & JSON summary.

Usage:
    python kpi_pipeline.py
    python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS --start 2014-01-01
    python kpi_pipeline.py --check   # fast offline verification of saved outputs & Readme.md
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

DEFAULT_TICKERS = ["^NSEI"]
DEFAULT_START = "2014-01-01"
DEFAULT_RISK_FREE = 0.065  # India 10yr G-Sec proxy (annualised)
TRADING_DAYS = 252
OUTPUT_DIR = Path("outputs")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Finance KPI Pipeline — CAGR, Sharpe, Sortino, Calmar, Max Drawdown"
    )
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=DEFAULT_TICKERS,
        help="Yahoo Finance ticker symbols (e.g. RELIANCE.NS TCS.NS ^NSEI)",
    )
    parser.add_argument(
        "--start",
        type=str,
        default=DEFAULT_START,
        help="Start date in YYYY-MM-DD format (default: %(default)s)",
    )
    parser.add_argument(
        "--end",
        type=str,
        default=datetime.today().strftime("%Y-%m-%d"),
        help="End date in YYYY-MM-DD format (default: today)",
    )
    parser.add_argument(
        "--risk_free",
        type=float,
        default=DEFAULT_RISK_FREE,
        help="Annualised risk-free rate as a decimal (default: %(default)s)",
    )
    parser.add_argument(
        "--output_dir",
        type=str,
        default=str(OUTPUT_DIR),
        help="Directory for output files (default: %(default)s)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Offline check: verify saved outputs/results.json, CSV, and Readme.md consistency",
    )
    return parser.parse_args(argv)


def load_data(ticker: str, start: str, end: str) -> pd.DataFrame:
    """Download daily OHLCV and compute simple returns."""
    log.info("[1/4] Downloading %s ...", ticker)
    df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=True)
    if df.empty:
        raise ValueError(f"No data returned for {ticker!r}. Check symbol and date range.")

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    if "Close" not in df.columns:
        raise ValueError(f"'Close' column missing for {ticker!r}.")

    df = df[["Close"]].dropna().copy()
    if df.empty:
        raise ValueError(f"All Close prices are NaN for {ticker!r}.")

    df.index = pd.to_datetime(df.index)
    df["returns"] = df["Close"] / df["Close"].shift(1) - 1.0
    log.info("      %d rows loaded (%s -> %s)", len(df), df.index[0].date(), df.index[-1].date())
    return df


def sortino_ratio(
    returns: pd.Series,
    rf: float = DEFAULT_RISK_FREE,
    trading_days: int = TRADING_DAYS,
) -> float:
    """Annualised Sortino ratio using full-sample downside semi-deviation below daily rf.

    Formula:
        e_t = r_t - rf / trading_days
        DD  = sqrt( (1/T) * sum( min(e_t, 0)^2 ) ) * sqrt(trading_days)
        Sortino = (mean(e_t) * trading_days) / DD
    """
    if trading_days <= 0:
        raise ValueError("trading_days must be positive")
    clean = pd.Series(returns, dtype=float).replace([np.inf, -np.inf], np.nan).dropna()
    if clean.empty:
        return float("nan")
    excess = clean - (rf / trading_days)
    downside_sq = np.minimum(excess.to_numpy(dtype=float), 0.0) ** 2
    downside_std = float(np.sqrt(downside_sq.mean()) * np.sqrt(trading_days))
    if downside_std <= 0.0 or math.isnan(downside_std):
        return float("nan")
    return float((excess.mean() * trading_days) / downside_std)


def calmar_ratio(cagr: float, max_dd: float) -> float:
    """Calmar = CAGR / |max drawdown|; returns NaN when cagr is NaN or max_dd == 0."""
    if cagr is None or math.isnan(cagr) or max_dd == 0 or math.isnan(max_dd):
        return float("nan")
    return float(cagr / abs(max_dd))


def drawdown_recovery_info(close: pd.Series) -> dict:
    """Compute peak, trough, and recovery date/duration for the worst historical drawdown."""
    rolling_max = close.cummax()
    dd = (close - rolling_max) / rolling_max
    trough_ts = dd.idxmin()
    peak_slice = close.loc[:trough_ts]
    peak_ts = peak_slice.idxmax()
    peak_val = float(close.loc[peak_ts])
    after_trough = close.loc[trough_ts:]
    recovered = after_trough[after_trough >= peak_val]
    if len(recovered) > 0 and float(dd.min()) < 0:
        rec_ts = recovered.index[0]
        rec_days: int | None = int((rec_ts - peak_ts).days)
        rec_date = rec_ts.date()
    else:
        rec_days = 0 if float(dd.min()) == 0 else None
        rec_date = peak_ts.date() if float(dd.min()) == 0 else None
    return {
        "max_dd_peak_date": peak_ts.date(),
        "max_dd_recovery_date": rec_date,
        "max_dd_recovery_days": rec_days,
    }


def _round_or_nan(val: float, digits: int) -> float:
    return float("nan") if (val is None or math.isnan(val)) else round(float(val), digits)


def calculate_kpis(
    df: pd.DataFrame,
    ticker: str,
    risk_free_rate: float = DEFAULT_RISK_FREE,
    trading_days: int = TRADING_DAYS,
) -> tuple[dict, pd.Series, pd.Series]:
    """Compute CAGR, annualised Sharpe, Sortino, Calmar, Max Drawdown, and recovery duration."""
    log.info("[2/4] Computing KPIs for %s ...", ticker)

    if "Close" not in df.columns:
        raise ValueError(f"'Close' column missing for {ticker!r}.")

    close = pd.to_numeric(df["Close"], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if close.empty:
        raise ValueError(f"No valid non-NaN Close prices for {ticker!r}.")
    close.index = pd.to_datetime(close.index)

    start_price = float(close.iloc[0])
    end_price = float(close.iloc[-1])
    if start_price <= 0 or end_price <= 0:
        raise ValueError(f"Close prices must be positive for {ticker!r}.")

    elapsed_days = (close.index[-1] - close.index[0]).days
    n_years = elapsed_days / 365.25
    cagr = (end_price / start_price) ** (1.0 / n_years) - 1.0 if n_years > 0 else float("nan")

    if "returns" in df.columns:
        raw_ret = pd.to_numeric(df["returns"], errors="coerce")
    else:
        raw_ret = close / close.shift(1) - 1.0
    returns_clean = raw_ret.replace([np.inf, -np.inf], np.nan).dropna()

    risk_free_daily = risk_free_rate / trading_days
    excess_returns = returns_clean - risk_free_daily
    ex_std = float(excess_returns.std(ddof=1)) if len(excess_returns) > 1 else 0.0
    sharpe = (
        float((excess_returns.mean() / ex_std) * np.sqrt(trading_days))
        if ex_std > 0 and not math.isnan(ex_std)
        else float("nan")
    )
    sortino = sortino_ratio(returns_clean, risk_free_rate, trading_days=trading_days)

    rolling_max = close.cummax()
    drawdown = (close - rolling_max) / rolling_max
    max_dd = float(drawdown.min())
    max_dd_date = drawdown.idxmin()
    calmar = calmar_ratio(cagr, max_dd)
    rec_info = drawdown_recovery_info(close)

    kpis: dict = {
        "ticker": ticker,
        "start_date": close.index[0].date(),
        "end_date": close.index[-1].date(),
        "start_price": round(start_price, 2),
        "end_price": round(end_price, 2),
        "cagr_pct": _round_or_nan(cagr * 100, 2),
        "sharpe": _round_or_nan(sharpe, 3),
        "sortino": _round_or_nan(sortino, 3),
        "calmar": _round_or_nan(calmar, 3),
        "max_dd_pct": round(max_dd * 100, 2),
        "max_dd_date": max_dd_date.date(),
        "n_years": round(n_years, 2),
        **rec_info,
    }
    return kpis, drawdown, excess_returns


def generate_report(
    df: pd.DataFrame,
    kpis: dict,
    drawdown: pd.Series,
    excess_returns: pd.Series,
    output_dir: Path,
) -> Path:
    """Render a 4-panel KPI chart and save as PNG."""
    log.info("[3/4] Generating chart ...")

    ticker_safe = kpis["ticker"].replace("^", "").replace(".", "_")
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    fig.suptitle(
        f"{kpis['ticker']}  |  CAGR: {kpis['cagr_pct']}%  "
        f"Sharpe: {kpis['sharpe']}  Max DD: {kpis['max_dd_pct']}%",
        fontsize=12,
    )

    # Panel 1 — Price vs exact unrounded CAGR trendline
    close = pd.to_numeric(df["Close"], errors="coerce").dropna()
    close.index = pd.to_datetime(close.index)
    days = (close.index - close.index[0]).days.values
    total_days = int(days[-1]) if len(days) else 0
    start_p = float(close.iloc[0])
    end_p = float(close.iloc[-1])
    if total_days > 0 and start_p > 0 and end_p > 0:
        exact_cagr = (end_p / start_p) ** (365.25 / total_days) - 1.0
        cagr_line = start_p * (1.0 + exact_cagr) ** (days / 365.25)
    else:
        cagr_line = np.full(len(close), start_p, dtype=float)
    axes[0, 0].plot(close.index, close, color="steelblue", linewidth=0.8, label="Close")
    axes[0, 0].plot(
        close.index,
        cagr_line,
        color="coral",
        linewidth=1.5,
        linestyle="--",
        label=f"CAGR {kpis['cagr_pct']}%",
    )
    axes[0, 0].set_title("Price vs CAGR Trendline")
    axes[0, 0].legend()

    # Panel 2 — Drawdown
    axes[0, 1].fill_between(drawdown.index, drawdown * 100, 0, color="coral", alpha=0.6)
    axes[0, 1].axhline(
        y=kpis["max_dd_pct"],
        color="red",
        linestyle="--",
        label=f"Max DD: {kpis['max_dd_pct']}%",
    )
    axes[0, 1].set_title("Drawdown (%)")
    axes[0, 1].legend()

    # Panel 3 — Rolling Sharpe (252-day)
    if len(excess_returns) >= TRADING_DAYS:
        roll = excess_returns.rolling(TRADING_DAYS)
        rolling_sharpe = (roll.mean() / roll.std()) * np.sqrt(TRADING_DAYS)
        axes[1, 0].plot(rolling_sharpe.index, rolling_sharpe, color="teal", linewidth=0.8)
    axes[1, 0].axhline(y=1, color="green", linestyle="--", alpha=0.5, label="Sharpe = 1")
    axes[1, 0].axhline(y=0, color="gray", linewidth=0.8)
    axes[1, 0].set_title(f"Rolling Sharpe — {TRADING_DAYS}d  (overall: {kpis['sharpe']})")
    axes[1, 0].legend()

    # Panel 4 — Calendar-year compounded returns bar chart
    ret_series = close / close.shift(1) - 1.0
    df_tmp = pd.DataFrame({"returns": ret_series}).dropna()
    if not df_tmp.empty:
        df_tmp["year"] = df_tmp.index.year
        annual = (1.0 + df_tmp["returns"]).groupby(df_tmp["year"]).prod() - 1.0
        counts = df_tmp.groupby("year")["returns"].size()
        labels = [f"{y}\n(YTD)" if counts.loc[y] < 200 else str(y) for y in annual.index]
        bar_colors = ["steelblue" if r > 0 else "coral" for r in annual]
        axes[1, 1].bar(range(len(annual)), annual * 100, color=bar_colors, edgecolor="white")
        axes[1, 1].set_xticks(range(len(annual)))
        axes[1, 1].set_xticklabels(labels, fontsize=8)
    if not math.isnan(kpis["cagr_pct"]):
        axes[1, 1].axhline(
            y=kpis["cagr_pct"],
            color="coral",
            linestyle="--",
            label=f"CAGR {kpis['cagr_pct']}%",
        )
        axes[1, 1].legend()
    axes[1, 1].set_title("Calendar-Year Returns (%)")

    plt.tight_layout()
    output_dir.mkdir(parents=True, exist_ok=True)
    chart_path = output_dir / f"kpi_report_{ticker_safe}.png"
    plt.savefig(chart_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    log.info("      Chart saved -> %s", chart_path)
    return chart_path


def save_summary(all_kpis: list[dict], output_dir: Path) -> Path:
    log.info("[4/4] Saving KPI summary ...")
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = output_dir / "kpi_summary_combined.csv"
    pd.DataFrame(all_kpis).to_csv(summary_path, index=False)
    log.info("      Saved -> %s", summary_path)
    return summary_path


def save_run_record(
    all_kpis: list[dict],
    failed: list[str],
    args: argparse.Namespace,
    output_dir: Path,
) -> Path:
    record = {
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python kpi_pipeline.py " + " ".join(sys.argv[1:]),
        "params": {
            "tickers": args.tickers,
            "start": args.start,
            "end": args.end,
            "risk_free": args.risk_free,
            "trading_days": TRADING_DAYS,
        },
        "env": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "yfinance": yf.__version__,
            "matplotlib": matplotlib.__version__,
        },
        "failed": failed,
        "results": all_kpis,
    }
    path = output_dir / "results.json"
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    log.info("      Run record saved -> %s", path)
    return path


def run_offline_check(output_dir: Path = OUTPUT_DIR) -> int:
    """Verify saved outputs/results.json, outputs/kpi_summary_combined.csv, and Readme.md match."""
    root = Path(__file__).resolve().parent
    res_path = root / output_dir / "results.json"
    csv_path = root / output_dir / "kpi_summary_combined.csv"
    readme_path = root / "Readme.md"

    if not res_path.exists() or not csv_path.exists():
        print("FAIL: Missing outputs/results.json or outputs/kpi_summary_combined.csv")
        return 1

    rec = json.loads(res_path.read_text(encoding="utf-8"))
    csv_df = pd.read_csv(csv_path).set_index("ticker")
    readme_txt = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""

    bad = 0
    if rec["run_utc"][:10] not in readme_txt:
        print(f"FAIL: run_utc date {rec['run_utc'][:10]} missing from Readme.md")
        bad += 1

    for item in rec["results"]:
        t = item["ticker"]
        if t not in csv_df.index:
            print(f"FAIL: ticker {t} missing from CSV")
            bad += 1
            continue
        row = csv_df.loc[t]
        for col in ("cagr_pct", "sharpe", "sortino", "calmar", "max_dd_pct", "n_years"):
            if abs(float(row[col]) - float(item[col])) > 1e-6:
                print(f"FAIL: {t} {col} mismatch CSV={row[col]} vs JSON={item[col]}")
                bad += 1
        # Verify Calmar mathematical consistency on saved numbers
        exp_calmar = round((item["cagr_pct"] / 100.0) / abs(item["max_dd_pct"] / 100.0), 3)
        if abs(exp_calmar - item["calmar"]) > 2e-3:
            print(f"FAIL: {t} Calmar={item['calmar']} inconsistent with CAGR/MaxDD={exp_calmar}")
            bad += 1
        # Verify headline numbers appear in Readme.md
        for val_str in (f"{item['cagr_pct']}%", f"{item['sharpe']:.3f}", f"{item['sortino']:.3f}", f"{item['max_dd_pct']}%"):
            if val_str not in readme_txt:
                print(f"FAIL: {t} value {val_str} missing from Readme.md")
                bad += 1

    if bad == 0:
        print(f"PASS: Finance_KPI offline check ({len(rec['results'])} tickers verified against JSON, CSV, and Readme.md).")
    return bad


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    outdir = Path(args.output_dir)
    if args.check:
        sys.exit(1 if run_offline_check(outdir) else 0)

    all_kpis: list[dict] = []
    failed: list[str] = []

    for ticker in args.tickers:
        log.info("=" * 52)
        log.info("Processing: %s", ticker)
        log.info("=" * 52)
        try:
            df = load_data(ticker, args.start, args.end)
            kpis, drawdown, excess_ret = calculate_kpis(df, ticker, args.risk_free)
            generate_report(df, kpis, drawdown, excess_ret, outdir)
            all_kpis.append(kpis)
        except Exception as exc:  # noqa: BLE001
            log.error("Failed to process %s: %s", ticker, exc)
            failed.append(ticker)

    if all_kpis:
        save_summary(all_kpis, outdir)
        save_run_record(all_kpis, failed, args, outdir)
        log.info("Done — %d ticker(s) processed.", len(all_kpis))
    else:
        log.warning("No tickers processed successfully.")

    if failed:
        log.error("Failed tickers: %s", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
