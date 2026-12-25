import math
from datetime import date, timedelta

from app.domains.forecasting.forecaster import forecast_demand


def test_holt_winters_weekly_seasonality_and_risk_levels():
    start = date.today() - timedelta(days=56)
    dates = [start + timedelta(days=i) for i in range(56)]
    values = [
        round(40 + 0.3 * i + 10 * math.sin(2 * math.pi * i / 7.0), 1)
        for i in range(56)
    ]

    low = forecast_demand(dates, values, current_available=100, horizon_days=14, lead_time_days=5)
    assert low["model"] == "holt_winters_additive_weekly"
    assert low["stockout_risk"] == "CRITICAL"
    assert low["recommended_order_qty"] > 0
    assert len(low["forecast"]) == 14
    assert low["backtest_mape_pct"] < 20.0

    high = forecast_demand(dates, values, current_available=5000, horizon_days=14, lead_time_days=5)
    assert high["stockout_risk"] == "HEALTHY"
    assert high["recommended_order_qty"] == 0


def test_short_history_falls_back_to_holt_linear():
    start = date.today() - timedelta(days=8)
    dates = [start + timedelta(days=i) for i in range(8)]
    values = [10, 12, 13, 15, 16, 18, 19, 21]
    res = forecast_demand(dates, values, current_available=50, horizon_days=7, lead_time_days=3)
    assert res["model"] == "holt_double_exponential"
    assert res["forecast"][-1]["predicted"] > res["forecast"][0]["predicted"]
