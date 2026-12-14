import datetime
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import kpi_pipeline as kp  # noqa: E402


def test_sortino_full_sample_downside_formula():
    # Known returns: 4 days with rf=0 -> downside sq mean includes positive days as 0
    rets = pd.Series([0.02, -0.01, 0.03, -0.03])
    # mean = 0.0025; downside_sq = [0, 0.0001, 0, 0.0009] -> mean = 0.00025 -> sqrt = 0.0158113883
    expected = (0.0025 * 252) / (math.sqrt(0.00025) * math.sqrt(252))
    got = kp.sortino_ratio(rets, rf=0.0, trading_days=252)
    assert math.isclose(got, expected, rel_tol=1e-9)

    # Custom trading_days parameter is honored
    got_365 = kp.sortino_ratio(rets, rf=0.0, trading_days=365)
    expected_365 = (0.0025 * 365) / (math.sqrt(0.00025) * math.sqrt(365))
    assert math.isclose(got_365, expected_365, rel_tol=1e-9)


def test_sortino_handles_nan_empty_and_zero_downside():
    assert math.isnan(kp.sortino_ratio(pd.Series([], dtype=float)))
    assert math.isnan(kp.sortino_ratio(pd.Series([np.nan, np.nan])))
    # Strictly positive excess returns -> zero downside deviation -> NaN instead of ZeroDivisionError
    assert math.isnan(kp.sortino_ratio(pd.Series([0.01, 0.02, 0.015]), rf=0.0))

    with_nans = pd.Series([np.nan, 0.02, -0.01, np.inf, 0.03, -0.03])
    clean = pd.Series([0.02, -0.01, 0.03, -0.03])
    assert math.isclose(kp.sortino_ratio(with_nans, rf=0.0), kp.sortino_ratio(clean, rf=0.0), rel_tol=1e-9)


def test_calculate_kpis_single_day_no_zero_division(tmp_path):
    idx = pd.to_datetime(["2026-01-05"])
    df = pd.DataFrame({"Close": [100.0], "returns": [np.nan]}, index=idx)
    kpis, dd, ex = kp.calculate_kpis(df, "SINGLE", risk_free_rate=0.065)
    assert kpis["n_years"] == 0.0
    assert math.isnan(kpis["cagr_pct"])
    assert math.isnan(kpis["sharpe"])
    assert math.isnan(kpis["sortino"])
    assert math.isnan(kpis["calmar"])
    assert kpis["max_dd_pct"] == 0.0

    # Chart generation also succeeds on single-day series
    chart = kp.generate_report(df, kpis, dd, ex, tmp_path)
    assert chart.exists()


def test_calculate_kpis_all_nan_raises_clean_value_error():
    idx = pd.to_datetime(["2026-01-05", "2026-01-06"])
    df = pd.DataFrame({"Close": [np.nan, np.nan]}, index=idx)
    with pytest.raises(ValueError, match="No valid non-NaN Close"):
        kp.calculate_kpis(df, "ALLNAN")


def test_calculate_kpis_drawdown_recovery_and_chart(tmp_path):
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    prices = [100.0, 120.0, 90.0, 95.0, 110.0, 125.0, 130.0, 128.0, 135.0, 140.0]
    df = pd.DataFrame({"Close": prices}, index=dates)
    df["returns"] = df["Close"] / df["Close"].shift(1) - 1.0
    kpis, dd, ex = kp.calculate_kpis(df, "TEST.NS", risk_free_rate=0.065)

    # Peak 120 on Jan 2 -> Trough 90 (-25%) on Jan 3 -> Recovered >=120 (125) on Jan 6 (4 days from peak)
    assert kpis["max_dd_pct"] == -25.0
    assert kpis["max_dd_peak_date"] == datetime.date(2024, 1, 2)
    assert kpis["max_dd_date"] == datetime.date(2024, 1, 3)
    assert kpis["max_dd_recovery_date"] == datetime.date(2024, 1, 6)
    assert kpis["max_dd_recovery_days"] == 4

    chart = kp.generate_report(df, kpis, dd, ex, tmp_path)
    assert chart.exists() and chart.stat().st_size > 1000


def test_offline_check_saved_artifacts_and_readme():
    assert kp.run_offline_check() == 0
    r = subprocess.run([sys.executable, "kpi_pipeline.py", "--check"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
