"""Statistical Demand Forecasting engine (zero heavy binary dependencies).

Implements:
- Additive Holt-Winters Triple Exponential Smoothing (level + trend + weekly seasonality)
- Holt Double Exponential Smoothing fallback for short histories
- Holdout backtesting reporting MAPE & RMSE against a moving-average baseline
- Safety Stock & Reorder Point (ROP) computation with stockout risk classification
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Sequence

Z_SCORE_BY_SERVICE_LEVEL = {
    0.90: 1.282,
    0.95: 1.645,
    0.98: 2.054,
    0.99: 2.326,
}


def _holt_winters_additive(
    series: Sequence[float],
    horizon: int,
    season_length: int = 7,
    alpha: float = 0.35,
    beta: float = 0.08,
    gamma: float = 0.25,
) -> tuple[list[float], list[float]]:
    """Return (fitted_values, forecasts) using additive Holt-Winters."""
    n = len(series)
    m = season_length
    first_avg = sum(series[:m]) / m
    second_avg = sum(series[m : 2 * m]) / m
    level = first_avg
    trend = (second_avg - first_avg) / m
    seasonals = [series[i] - first_avg for i in range(m)]

    fitted: list[float] = []
    for t in range(n):
        s_prev = seasonals[t % m]
        pred = level + trend + s_prev
        fitted.append(max(0.0, pred))
        y = series[t]
        prev_level = level
        level = alpha * (y - s_prev) + (1.0 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * trend
        seasonals[t % m] = gamma * (y - level) + (1.0 - gamma) * s_prev

    forecasts = [
        max(0.0, level + (h + 1) * trend + seasonals[(n + h) % m])
        for h in range(horizon)
    ]
    return fitted, forecasts


def _holt_linear(
    series: Sequence[float],
    horizon: int,
    alpha: float = 0.4,
    beta: float = 0.1,
) -> tuple[list[float], list[float]]:
    level = series[0]
    trend = (series[1] - series[0]) if len(series) > 1 else 0.0
    fitted: list[float] = []
    for y in series:
        fitted.append(max(0.0, level + trend))
        prev_level = level
        level = alpha * y + (1.0 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * trend
    forecasts = [max(0.0, level + (h + 1) * trend) for h in range(horizon)]
    return fitted, forecasts


def _compute_errors(actual: Sequence[float], predicted: Sequence[float]) -> tuple[float, float]:
    if not actual or len(actual) != len(predicted):
        return 0.0, 0.0
    sq_sum = 0.0
    ape_sum = 0.0
    ape_count = 0
    for a, p in zip(actual, predicted):
        err = a - p
        sq_sum += err * err
        if a > 0:
            ape_sum += abs(err) / a
            ape_count += 1
    rmse = math.sqrt(sq_sum / len(actual))
    mape = (ape_sum / ape_count * 100.0) if ape_count else 0.0
    return round(rmse, 2), round(mape, 2)


def _moving_average_forecast(series: Sequence[float], horizon: int, window: int = 7) -> list[float]:
    w = min(window, len(series))
    avg = sum(series[-w:]) / max(1, w)
    return [max(0.0, avg) for _ in range(horizon)]


def forecast_demand(
    history_dates: Sequence[date],
    history_values: Sequence[float],
    current_available: int,
    horizon_days: int = 14,
    lead_time_days: int = 5,
    service_level: float = 0.95,
    season_length: int = 7,
) -> dict[str, object]:
    """Generate SKU demand forecast, accuracy metrics, and reorder recommendation."""
    if not history_values:
        raise ValueError("Cannot forecast with empty demand history.")

    values = [max(0.0, float(v)) for v in history_values]
    use_hw = len(values) >= 2 * season_length
    model_name = (
        "holt_winters_additive_weekly" if use_hw else "holt_double_exponential"
    )

    # Backtest on last min(7, len//4) days
    holdout = min(7, max(2, len(values) // 4))
    if len(values) - holdout >= (2 * season_length if use_hw else 3):
        train = values[:-holdout]
        test = values[-holdout:]
        if use_hw:
            _, bt_preds = _holt_winters_additive(train, holdout, season_length)
        else:
            _, bt_preds = _holt_linear(train, holdout)
        ma_preds = _moving_average_forecast(train, holdout, window=7)
        rmse, mape = _compute_errors(test, bt_preds)
        _, baseline_mape = _compute_errors(test, ma_preds)
    else:
        rmse, mape, baseline_mape = 0.0, 0.0, 0.0

    # Fit on full history
    if use_hw:
        fitted, future = _holt_winters_additive(values, horizon_days, season_length)
    else:
        fitted, future = _holt_linear(values, horizon_days)

    residuals = [a - f for a, f in zip(values, fitted)]
    mean_res = sum(residuals) / len(residuals)
    var = sum((r - mean_res) ** 2 for r in residuals) / max(1, len(residuals) - 1)
    resid_std = math.sqrt(max(0.0, var))

    z = Z_SCORE_BY_SERVICE_LEVEL.get(round(service_level, 2), 1.645)
    last_date = history_dates[-1] if history_dates else date.today()

    forecast_points: list[dict[str, object]] = []
    for h, yhat in enumerate(future, start=1):
        # Forecast error band widens with sqrt(horizon)
        margin = z * resid_std * math.sqrt(1.0 + 0.12 * (h - 1))
        forecast_points.append(
            {
                "date": (last_date + timedelta(days=h)).isoformat(),
                "predicted": round(yhat, 1),
                "lower_95": round(max(0.0, yhat - margin), 1),
                "upper_95": round(yhat + margin, 1),
            }
        )

    history_points = [
        {
            "date": d.isoformat(),
            "actual": round(v, 1),
            "fitted": round(f, 1),
        }
        for d, v, f in zip(history_dates, values, fitted)
    ]

    avg_daily_demand = sum(future) / len(future)
    total_horizon_demand = sum(future)
    lead_time_demand = sum(future[: min(lead_time_days, len(future))])
    if lead_time_days > len(future):
        lead_time_demand += avg_daily_demand * (lead_time_days - len(future))

    # Daily demand std dev across recent 28 days for safety stock
    recent = values[-min(28, len(values)) :]
    rmean = sum(recent) / len(recent)
    sigma_d = math.sqrt(
        sum((x - rmean) ** 2 for x in recent) / max(1, len(recent) - 1)
    )
    safety_stock = math.ceil(z * sigma_d * math.sqrt(lead_time_days))
    reorder_point = math.ceil(lead_time_demand + safety_stock)
    recommended_order_qty = max(
        0, math.ceil(total_horizon_demand + safety_stock - current_available)
    )

    days_of_supply = (
        round(current_available / avg_daily_demand, 1)
        if avg_daily_demand > 0.01
        else 999.0
    )

    if current_available < lead_time_demand:
        risk_level = "CRITICAL"
    elif current_available < reorder_point:
        risk_level = "WARNING"
    else:
        risk_level = "HEALTHY"

    return {
        "model": model_name,
        "horizon_days": horizon_days,
        "lead_time_days": lead_time_days,
        "service_level": service_level,
        "backtest_rmse": rmse,
        "backtest_mape_pct": mape,
        "moving_avg_baseline_mape_pct": baseline_mape,
        "avg_daily_forecast": round(avg_daily_demand, 1),
        "total_horizon_demand": round(total_horizon_demand, 1),
        "current_available": current_available,
        "safety_stock": safety_stock,
        "reorder_point": reorder_point,
        "recommended_order_qty": recommended_order_qty,
        "days_of_supply": days_of_supply,
        "stockout_risk": risk_level,
        "history": history_points[-30:],
        "forecast": forecast_points,
    }
