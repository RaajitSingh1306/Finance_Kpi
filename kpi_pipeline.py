"""
kpi_pipeline.py
---------------
Automated finance KPI pipeline (portfolio metrics reference engine).
Downloads OHLCV data for one or more tickers, computes key financial KPIs,
generates a 4-panel chart per ticker, and saves a combined CSV & JSON summary.

Usage:
    python kpi_pipeline.py
    python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS --start 2014-01-01
    python kpi_pipeline.py --check   # fast offline verification of saved outputs & README.md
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
    """Parse command-line arguments for the KPI pipeline."""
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
        help="Offline check: verify saved outputs/results.json, CSV, and README.md consistency",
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
    clean_returns = pd.Series(returns, dtype=float).replace([np.inf, -np.inf], np.nan).dropna()
    if clean_returns.empty:
        return float("nan")
    excess_returns = clean_returns - (rf / trading_days)
    downside_squared = np.minimum(excess_returns.to_numpy(dtype=float), 0.0) ** 2
    downside_std = float(np.sqrt(downside_squared.mean()) * np.sqrt(trading_days))
    if downside_std <= 0.0 or math.isnan(downside_std):
        return float("nan")
    return float((excess_returns.mean() * trading_days) / downside_std)


def calmar_ratio(cagr: float, max_dd: float) -> float:
    """Calmar = CAGR / |max drawdown|; returns NaN when cagr is NaN or max_dd == 0."""
    if cagr is None or math.isnan(cagr) or max_dd == 0 or math.isnan(max_dd):
        return float("nan")
    return float(cagr / abs(max_dd))


def drawdown_recovery_info(close: pd.Series) -> dict:
    """Compute peak, trough, and recovery date/duration for the worst historical drawdown."""
    rolling_max = close.cummax()
    drawdown = (close - rolling_max) / rolling_max
    trough_timestamp = drawdown.idxmin()
    peak_slice = close.loc[:trough_timestamp]
    peak_timestamp = peak_slice.idxmax()
    peak_price = float(close.loc[peak_timestamp])
    after_trough = close.loc[trough_timestamp:]
    recovered = after_trough[after_trough >= peak_price]
    if len(recovered) > 0 and float(drawdown.min()) < 0:
        recovery_timestamp = recovered.index[0]
        recovery_days: int | None = int((recovery_timestamp - peak_timestamp).days)
        recovery_date = recovery_timestamp.date()
    else:
        recovery_days = 0 if float(drawdown.min()) == 0 else None
        recovery_date = peak_timestamp.date() if float(drawdown.min()) == 0 else None
    return {
        "max_dd_peak_date": peak_timestamp.date(),
        "max_dd_recovery_date": recovery_date,
        "max_dd_recovery_days": recovery_days,
    }


def _round_or_nan(value: float, digits: int) -> float:
    """Round a finite float to `digits` decimal places, or return NaN if missing."""
    return float("nan") if (value is None or math.isnan(value)) else round(float(value), digits)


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
        raw_returns = pd.to_numeric(df["returns"], errors="coerce")
    else:
        raw_returns = close / close.shift(1) - 1.0
    returns_clean = raw_returns.replace([np.inf, -np.inf], np.nan).dropna()

    risk_free_daily = risk_free_rate / trading_days
    excess_returns = returns_clean - risk_free_daily
    excess_std = float(excess_returns.std(ddof=1)) if len(excess_returns) > 1 else 0.0
    sharpe = (
        float((excess_returns.mean() / excess_std) * np.sqrt(trading_days))
        if excess_std > 0 and not math.isnan(excess_std)
        else float("nan")
    )
    sortino = sortino_ratio(returns_clean, risk_free_rate, trading_days=trading_days)

    rolling_max = close.cummax()
    drawdown = (close - rolling_max) / rolling_max
    max_drawdown = float(drawdown.min())
    max_drawdown_date = drawdown.idxmin()
    calmar = calmar_ratio(cagr, max_drawdown)
    recovery_info = drawdown_recovery_info(close)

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
        "max_dd_pct": round(max_drawdown * 100, 2),
        "max_dd_date": max_drawdown_date.date(),
        "n_years": round(n_years, 2),
        **recovery_info,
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
    start_price = float(close.iloc[0])
    end_price = float(close.iloc[-1])
    if total_days > 0 and start_price > 0 and end_price > 0:
        exact_cagr = (end_price / start_price) ** (365.25 / total_days) - 1.0
        cagr_line = start_price * (1.0 + exact_cagr) ** (days / 365.25)
    else:
        cagr_line = np.full(len(close), start_price, dtype=float)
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
        rolling_returns = excess_returns.rolling(TRADING_DAYS)
        rolling_sharpe = (rolling_returns.mean() / rolling_returns.std()) * np.sqrt(TRADING_DAYS)
        axes[1, 0].plot(rolling_sharpe.index, rolling_sharpe, color="teal", linewidth=0.8)
    axes[1, 0].axhline(y=1, color="green", linestyle="--", alpha=0.5, label="Sharpe = 1")
    axes[1, 0].axhline(y=0, color="gray", linewidth=0.8)
    axes[1, 0].set_title(f"Rolling Sharpe — {TRADING_DAYS}d  (overall: {kpis['sharpe']})")
    axes[1, 0].legend()

    # Panel 4 — Calendar-year compounded returns bar chart
    return_series = close / close.shift(1) - 1.0
    annual_df = pd.DataFrame({"returns": return_series}).dropna()
    if not annual_df.empty:
        annual_df["year"] = annual_df.index.year
        annual_returns = (1.0 + annual_df["returns"]).groupby(annual_df["year"]).prod() - 1.0
        trading_day_counts = annual_df.groupby("year")["returns"].size()
        labels = [
            f"{year}\n(YTD)" if trading_day_counts.loc[year] < 200 else str(year)
            for year in annual_returns.index
        ]
        bar_colors = ["steelblue" if ret > 0 else "coral" for ret in annual_returns]
        axes[1, 1].bar(
            range(len(annual_returns)), annual_returns * 100, color=bar_colors, edgecolor="white"
        )
        axes[1, 1].set_xticks(range(len(annual_returns)))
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
    """Write the combined KPI summary table to CSV."""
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
    """Write run metadata, environment versions, and KPI results to JSON."""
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
    record_path = output_dir / "results.json"
    record_path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    log.info("      Run record saved -> %s", record_path)
    return record_path


def run_offline_check(output_dir: Path = OUTPUT_DIR) -> int:
    """Verify saved outputs/results.json, outputs/kpi_summary_combined.csv, and README.md match."""
    root = Path(__file__).resolve().parent
    results_path = root / output_dir / "results.json"
    csv_path = root / output_dir / "kpi_summary_combined.csv"
    readme_path = root / "README.md"

    if not results_path.exists() or not csv_path.exists():
        print("FAIL: Missing outputs/results.json or outputs/kpi_summary_combined.csv")
        return 1

    record = json.loads(results_path.read_text(encoding="utf-8"))
    csv_df = pd.read_csv(csv_path).set_index("ticker")
    readme_text = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""

    failures = 0
    if record["run_utc"][:10] not in readme_text:
        print(f"FAIL: run_utc date {record['run_utc'][:10]} missing from README.md")
        failures += 1

    for item in record["results"]:
        ticker = item["ticker"]
        if ticker not in csv_df.index:
            print(f"FAIL: ticker {ticker} missing from CSV")
            failures += 1
            continue
        row = csv_df.loc[ticker]
        for column in ("cagr_pct", "sharpe", "sortino", "calmar", "max_dd_pct", "n_years"):
            if abs(float(row[column]) - float(item[column])) > 1e-6:
                print(f"FAIL: {ticker} {column} mismatch CSV={row[column]} vs JSON={item[column]}")
                failures += 1
        # Verify Calmar mathematical consistency on saved numbers
        expected_calmar = round((item["cagr_pct"] / 100.0) / abs(item["max_dd_pct"] / 100.0), 3)
        if abs(expected_calmar - item["calmar"]) > 2e-3:
            print(f"FAIL: {ticker} Calmar={item['calmar']} inconsistent with CAGR/MaxDD={expected_calmar}")
            failures += 1
        # Verify headline numbers appear in README.md
        for value_str in (f"{item['cagr_pct']}%", f"{item['sharpe']:.3f}", f"{item['sortino']:.3f}", f"{item['max_dd_pct']}%"):
            if value_str not in readme_text:
                print(f"FAIL: {ticker} value {value_str} missing from README.md")
                failures += 1

    if failures == 0:
        print(f"PASS: Finance_KPI offline check ({len(record['results'])} tickers verified against JSON, CSV, and README.md).")
    return failures


def main(argv: list[str] | None = None) -> None:
    """Run the KPI pipeline CLI or perform an offline consistency check."""
    args = parse_args(argv)
    output_dir = Path(args.output_dir)
    if args.check:
        sys.exit(1 if run_offline_check(output_dir) else 0)

    all_kpis: list[dict] = []
    failed: list[str] = []

    for ticker in args.tickers:
        log.info("=" * 52)
        log.info("Processing: %s", ticker)
        log.info("=" * 52)
        try:
            df = load_data(ticker, args.start, args.end)
            kpis, drawdown, excess_returns = calculate_kpis(df, ticker, args.risk_free)
            generate_report(df, kpis, drawdown, excess_returns, output_dir)
            all_kpis.append(kpis)
        except Exception as exc:  # noqa: BLE001
            log.error("Failed to process %s: %s", ticker, exc)
            failed.append(ticker)

    if all_kpis:
        save_summary(all_kpis, output_dir)
        save_run_record(all_kpis, failed, args, output_dir)
        log.info("Done — %d ticker(s) processed.", len(all_kpis))
    else:
        log.warning("No tickers processed successfully.")

    if failed:
        log.error("Failed tickers: %s", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
