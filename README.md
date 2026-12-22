# Finance KPI Pipeline — Automated Portfolio Analytics

[![Python](https://img.shields.io/badge/Python-3.12%2B-blue)](#6-getting-started--verify)
[![Yahoo Finance](https://img.shields.io/badge/Data-Yahoo%20Finance%20API-orange)](#3-data--methodology)
[![Analytics](https://img.shields.io/badge/KPIs-CAGR%20%7C%20Sharpe%20%7C%20Sortino%20%7C%20Calmar-10b981)](#4-results--evaluation)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An automated financial analytics pipeline that downloads adjusted daily market data via Yahoo Finance, computes quantitative risk-return KPIs (CAGR, Annualized Sharpe, Sortino, Calmar, Maximum Drawdown, and drawdown recovery metrics), generates 4-panel equity diagnostic dashboards, and exports consolidated CSV + JSON summaries in a single command.

## Quick Start & Repo Layout

```bash
pip install -r requirements.txt pytest
python kpi_pipeline.py --check          # offline verification of outputs & README.md
python -m pytest -q                     # run offline unit tests
python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS "^NSEI" --start 2014-01-01 --end 2026-02-28
```

- `kpi_pipeline.py` — main CLI pipeline (download, KPI math, 4-panel charts, CSV/JSON export, `--check`)
- `tests/test_kpi_pipeline.py` — offline unit and artifact-sync tests
- `outputs/` — saved benchmark `results.json` and `kpi_summary_combined.csv`
- `main.ipynb` — interactive exploratory notebook

## Table of Contents

- [1. Overview & Architecture](#1-overview--architecture)
- [2. Tech Stack](#2-tech-stack)
- [3. Data & Methodology](#3-data--methodology)
- [4. Results & Evaluation](#4-results--evaluation)
- [5. Project Structure](#5-project-structure)
- [6. Getting Started & Verify](#6-getting-started--verify)
- [7. CLI Reference & Outputs](#7-cli-reference--outputs)
- [8. Connected Portfolio Projects](#8-connected-portfolio-projects)
- [9. Limitations](#9-limitations)
- [10. License & Disclaimer](#10-license--disclaimer)

---

## 1. Overview & Architecture

Given one or more tickers and a date window, `kpi_pipeline.py`:
1. **Downloads Adjusted Data**: Fetches daily OHLCV via `yfinance` (`auto_adjust=True`) and drops rows with missing `Close` (no forward-filling).
2. **Computes Risk-Return KPIs**: Calculates CAGR, Sharpe, Sortino, Calmar, Maximum Drawdown, and drawdown recovery (`max_dd_peak_date`, `max_dd_recovery_date`, `max_dd_recovery_days`) per ticker with graceful per-symbol error isolation.
3. **Exports Dashboards & Summaries**: Renders a 4-panel PNG (`Price vs CAGR`, `Drawdown`, `252-day Rolling Sharpe`, `Compounded Calendar-Year Returns`) per ticker and writes `outputs/kpi_summary_combined.csv` plus `outputs/results.json`.

```text
CLI (--tickers, --start, --end, --risk_free, --output_dir, --check)
   └─► yfinance Fetcher (auto_adjust=True, dropna on Close)
          └─► Quantitative KPI Engine (CAGR, Sharpe, Sortino, Calmar, Max DD & Recovery)
                 ├─► outputs/kpi_summary_combined.csv + outputs/results.json
                 └─► outputs/kpi_report_*.png (4-panel chart per ticker)
```

---

## 2. Tech Stack

| Library / Tool | Version / Spec (`requirements.txt`) | Purpose |
|---|---|---|
| **Python** | `3.12+` (CI on `3.12`; benchmarked on `3.15.2`) | Core runtime |
| **yfinance** | `>=0.2.54,<2` (benchmarked `1.8.0`) | Split- and dividend-adjusted OHLCV ingestion |
| **pandas** | `>=2.1.0,<4` (benchmarked `3.1.1`) | Time-series alignment and CSV export |
| **numpy** | `>=1.26.0,<3` (benchmarked `2.5.5`) | Vectorized return and drawdown calculations |
| **matplotlib** | `>=3.8.0,<4` (benchmarked `3.11.2`) | 4-panel diagnostic PNG dashboards |
| **jupyter** | `>=1.0.0` (optional for `main.ipynb`) | Interactive exploratory notebook |

---

## 3. Data & Methodology

- **Universe & Horizon**: Any valid Yahoo Finance ticker (e.g., `"^NSEI"`, `RELIANCE.NS`, `TCS.NS`, `AAPL`). The benchmark run loaded 3,001 rows for `RELIANCE.NS` and `TCS.NS`, and 2,988 rows for `"^NSEI"` (2014-01-01 to 2026-02-27).

| Metric | Formula | Notes |
|---|---|---|
| **CAGR** | $(P_{\text{end}} / P_{\text{start}})^{1/\text{years}} - 1$ | $\text{years} = \text{calendar days} / 365.25$ |
| **Sharpe Ratio** | $\dfrac{\overline{r_t - r_f}}{\sigma(r_t - r_f)} \times \sqrt{252}$ | Daily simple returns; $r_f = R_f / 252$ (default $R_f = 6.5\%$) |
| **Sortino Ratio** | $\dfrac{\overline{e_t}}{\sqrt{\overline{\min(e_t, 0)^2}}} \times \sqrt{252}$ | $e_t = r_t - r_f$; downside deviation over full sample |
| **Calmar Ratio** | $\text{CAGR} / \lvert \text{Max DD} \rvert$ | Uses the same close-based Max DD below |
| **Max Drawdown** | $\min_t \left(\frac{P_t - \max_{\tau \le t} P_\tau}{\max_{\tau \le t} P_\tau}\right)$ | High-water mark decline + peak/recovery date & duration tracking |

---

## 4. Results & Evaluation

### Benchmark Run (2014–2026 Evaluation, $R_f = 6.5\%$)

```bash
python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS "^NSEI" --start 2014-01-01 --end 2026-02-28
```

`--end` is exclusive, so `2026-02-28` (Saturday) ends on Friday `2026-02-27`. This command produced `outputs/results.json` on `2026-12-10` (`2026-12-10T11:45:49+00:00`), verified offline via `python kpi_pipeline.py --check`.

| Ticker | Asset Name | CAGR | Sharpe ($R_f=6.5\%$) | Sortino ($R_f=6.5\%$) | Calmar | Max Drawdown |
|---|---| :---: | :---: | :---: | :---: | :---: |
| `"^NSEI"` | Nifty 50 Benchmark Index | **12.19%** | **0.412** | **0.564** | **0.317** | **-38.44%** |
| `RELIANCE.NS` | Reliance Industries Ltd | **17.9%** | **0.519** | **0.774** | **0.397** | **-45.09%** |
| `TCS.NS` | Tata Consultancy Services | **10.19%** | **0.262** | **0.375** | **0.253** | **-40.31%** |

**Evidence & Caveats**:
- `outputs/results.json` and `outputs/kpi_summary_combined.csv` record all saved benchmark metrics (`"RELIANCE.NS"` and `"TCS.NS"` use split/dividend-adjusted closes; `"^NSEI"` is a price index excluding dividends; `TCS.NS` Max DD trough occurred on `2026-02-24`).
- `tests/test_kpi_pipeline.py` verifies edge-case safety (single-day `n_years=0`, all-NaN `Close`, zero downside volatility, full-sample Sortino, and `--check` consistency).

---

## 5. Project Structure

```text
Finance_KPI/
├── .github/workflows/
│   └── ci.yml                       # Offline verification & pytest CI
├── outputs/
│   ├── kpi_summary_combined.csv     # Consolidated multi-asset metrics table
│   └── results.json                 # Run record: parameters, versions, all KPIs
├── tests/
│   └── test_kpi_pipeline.py         # Offline unit & artifact-sync tests
├── fresh_clone_test.sh              # Clean-clone verification script
├── kpi_pipeline.py                  # Production CLI pipeline script
├── main.ipynb                       # Interactive exploratory notebook
├── requirements.txt                 # Version-ranged Python dependencies
├── LICENSE                          # MIT License
└── README.md                        # Project documentation
```

---

## 6. Getting Started & Verify

```bash
git clone https://github.com/RaajitSingh1306/Finance_Kpi.git
cd Finance_Kpi
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\Activate.ps1
# Linux / macOS:        source .venv/bin/activate
pip install -r requirements.txt pytest

# Run offline verification & unit tests (matches .github/workflows/ci.yml & fresh_clone_test.sh)
python kpi_pipeline.py --check
python -m pytest -q

# Run pipeline on default or custom tickers
python kpi_pipeline.py
python kpi_pipeline.py --tickers RELIANCE.NS TCS.NS "^NSEI" --start 2014-01-01 --end 2026-02-28
python kpi_pipeline.py --tickers "^NSEI" --start 2014-01-01 --risk_free 0.07 --output_dir my_reports/
```

---

## 7. CLI Reference & Outputs

| Argument | Type | Default | Description |
|---|---|---|---|
| `--tickers` | `str` (list) | `"^NSEI"` | One or more space-separated Yahoo Finance symbols |
| `--start` | `str` | `2014-01-01` | Start date (`YYYY-MM-DD`) |
| `--end` | `str` | Today (pin for repeatability) | Exclusive end date (`YYYY-MM-DD`) |
| `--risk_free` | `float` | `0.065` | Annualized risk-free rate in decimal (`0.065` = 6.5%) |
| `--output_dir` | `str` | `outputs/` | Target directory for PNG dashboards, CSV, and `results.json` |
| `--check` | `flag` | `False` | Offline check verifying `outputs/results.json`, CSV, and `README.md` |

**CSV Output (`outputs/kpi_summary_combined.csv`)**: Fresh runs write 15 columns: `ticker, start_date, end_date, start_price, end_price, cagr_pct, sharpe, sortino, calmar, max_dd_pct, max_dd_date, n_years` plus 3 drawdown-recovery columns (`max_dd_peak_date`, `max_dd_recovery_date`, `max_dd_recovery_days`), alongside `outputs/results.json`. (The committed benchmark CSV retains the 12 core columns.)

---

## 8. Connected Portfolio Projects

- [Global Market HeatMap](https://github.com/RaajitSingh1306/Global-Equity-Market-Dashboard)
- [Nifty Sector Rotation](https://github.com/RaajitSingh1306/Nifty-Sector-Rotation)
- [Volatility Intelligence Platform](https://github.com/RaajitSingh1306/volatility-intelligence-platform)

---

## 9. Limitations

- **Batch EOD & Local Currency**: Processes daily EOD closes without intraday feeds or FX normalization across USD/INR tickers.
- **Independent Assets**: Computes per-ticker KPIs (Sharpe, Sortino, Calmar, Max DD) without portfolio covariance or Omega ratio.
- **Constant $R_f$ & 252-Day Convention**: Applies a flat $R_f$ (default 6.5%) and $\sqrt{252}$ annualization across all markets.
- **Index vs. Total Return & Data Vintage**: `"^NSEI"` excludes dividends while stock closes are dividend-adjusted; Yahoo Finance history revisions can shift reruns relative to `outputs/results.json`.

---

## 10. License & Disclaimer

Licensed under the [MIT License](LICENSE). Built for quantitative research and portfolio diagnostics; not investment advice.
