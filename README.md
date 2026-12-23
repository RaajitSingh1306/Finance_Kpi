# Finance KPI Pipeline — Automated Portfolio Analytics

**Status:** Working   ·   **Demo:** none (CLI tool exporting CSV, JSON, and 4-panel PNG charts)   ·   **Repo:** [GitHub](https://github.com/RaajitSingh1306/Finance_Kpi)

Downloads adjusted daily OHLCV from Yahoo Finance and computes standardized risk-return KPIs (CAGR, Sharpe, Sortino, Calmar, Max Drawdown & recovery days) with 4-panel diagnostic charts in one command. On the saved 2014–2026 benchmark (`R_f = 6.5%`), **`RELIANCE.NS` achieves 17.9% CAGR / 0.519 Sharpe** vs **`^NSEI` 12.19% CAGR / 0.412 Sharpe** and **`TCS.NS` 10.19% CAGR / 0.262 Sharpe**.

## Problem

Individual investors and portfolio analysts repeatedly recompute inconsistent CAGR, Sharpe, Sortino, and drawdown metrics across tickers. This project provides a **single, tested reference CLI** producing reproducible JSON/CSV tables and charts (formulas reused in `Nifty Sector Rotation` and `Global Market HeatMap`).

## Dataset

- **Source:** Yahoo Finance (`yfinance`, `auto_adjust=True`).
- **Benchmark run:** `RELIANCE.NS` (3,001 rows), `TCS.NS` (3,001 rows), `^NSEI` (2,988 rows), `2014-01-01` to `2026-02-27` (`--end 2026-02-28` exclusive).
- **Target:** Portfolio KPI summary (`outputs/results.json`, `outputs/kpi_summary_combined.csv`).
- **License:** Yahoo Finance public market data terms.

## Data transformations

- **Cleaning:** Drops rows with missing `Close` (no forward-filling).
- **Metrics:** Calendar-year CAGR (`days / 365.25`), daily simple returns, Sharpe & full-sample Sortino (`R_f / 252`), close-based Max Drawdown and recovery duration.
- **Validation:** Per-symbol error isolation; edge-case tests for single-day windows, all-NaN series, and zero downside volatility.

## Data limitations

- **Dividends mismatch:** Equity tickers use split/dividend-adjusted closes, whereas `^NSEI` is a price index excluding dividends.
- **Flat risk-free rate:** Uses a constant `R_f = 6.5%` rather than historical T-bill yields.

## Approach

- **Design:** Pure vectorized pandas/numpy CLI (`kpi_pipeline.py`) with `--check` offline verification against saved outputs.

## System design and implementation

```mermaid
flowchart LR
    A[Yahoo Finance API] --> B[Fetch & dropna Close<br/>kpi_pipeline.py]
    B --> C[KPI Engine<br/>CAGR / Sharpe / Sortino / DD]
    C --> D[outputs/results.json + CSV<br/>+ 4-panel PNGs]
```

| Layer | Stack |
| --- | --- |
| Analytics & Charts | Python, yfinance, pandas, numpy, matplotlib |
| Verification | pytest, GitHub Actions CI (`kpi_pipeline.py --check`) |

## Repository layout

```text
Finance_KPI/
├── kpi_pipeline.py   # Main CLI (download, KPIs, charts, --check)
├── main.ipynb        # Exploratory notebook
├── outputs/          # results.json & kpi_summary_combined.csv
└── tests/            # Offline unit & sync tests (test_kpi_pipeline.py)
```

## How to run

```bash
# 1. Install dependencies
pip install -r requirements.txt pytest

# 2. Offline check & unit tests (matches CI)
python kpi_pipeline.py --check
python -m pytest -q

# 3. Run pipeline on custom tickers
python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS "^NSEI" --start 2014-01-01 --end 2026-02-28
```

**Expected output:** `kpi_pipeline.py --check` prints `PASS: Finance_KPI offline check (3 tickers verified against JSON, CSV, and README.md).`

## Results and findings

Benchmark run (`outputs/results.json`, run date `2026-12-10`, window `2014-01-01` to `2026-02-27`, `R_f = 6.5%`):

| Ticker | Asset Name | CAGR | Sharpe ($R_f=6.5\%$) | Sortino ($R_f=6.5\%$) | Calmar | Max Drawdown |
|---|---| :---: | :---: | :---: | :---: | :---: |
| `"^NSEI"` | Nifty 50 Benchmark Index | **12.19%** | **0.412** | **0.564** | **0.317** | **-38.44%** |
| `RELIANCE.NS` | Reliance Industries Ltd | **17.9%** | **0.519** | **0.774** | **0.397** | **-45.09%** |
| `TCS.NS` | Tata Consultancy Services | **10.19%** | **0.262** | **0.375** | **0.253** | **-40.31%** |

![Nifty 50 4-panel KPI diagnostic chart](outputs/kpi_report_NSEI.png)

**What didn't work / caveats:** `^NSEI` excludes dividends while stock tickers include them; `TCS.NS` Max DD trough occurred on `2026-02-24`.

## Project limitations

- **No local CSV caching:** Re-runs fetch fresh data from Yahoo Finance.
- **No portfolio weighting/correlation matrix:** Computes single-asset KPIs only.

## Possible upgrades

1. **Add local parquet/CSV caching** with `--offline` flag for deterministic reruns.
2. **Add historical T-bill `R_f` series** instead of a flat 6.5% rate.
3. **Add multi-asset correlation matrix & equal-weight/risk-parity portfolio summary**.
4. **Support benchmark beta & information ratio** automatically against a chosen index.

## License

[MIT License](LICENSE). Research and educational code, not investment advice.
