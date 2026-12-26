"""Compact, statistically principled forecasting models for short & medium EV time series.

Includes:
- `naive`: Random-walk last value
- `drift`: Linear drift through first & last observed points
- `seasonal_naive`: Last observed value from same season `m` steps back (when seasonal)
- `holt_linear`: Exponential smoothing with additive linear trend (`statsmodels`)
- `damped_holt`: Exponential smoothing with damped additive trend (`statsmodels`)
- `restricted_arima`: Low-order non-seasonal ARIMA `(0,1,1)`, `(1,1,0)`, `(1,1,1)`, `(0,2,1)` (`statsmodels`)
- `logistic_diffusion`: Bounded 3-parameter Logistic S-curve (`scipy.optimize.curve_fit`)
- `gompertz_diffusion`: Bounded 3-parameter Gompertz S-curve (`scipy.optimize.curve_fit`)

Never introduces deep learning (`LSTM`/`GCN`/`TensorFlow`/`PyTorch`), and handles
convergence failures cleanly without silent fabrication.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import curve_fit
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.holtwinters import ExponentialSmoothing

MODEL_ORDER: Tuple[str, ...] = (
    "naive",
    "drift",
    "seasonal_naive",
    "holt_linear",
    "damped_holt",
    "restricted_arima",
    "logistic_diffusion",
    "gompertz_diffusion",
)

MODEL_DISPLAY_NAMES: Dict[str, str] = {
    "naive": "Naive (Son Değer)",
    "drift": "Drift (Doğrusal Eğilim)",
    "seasonal_naive": "Mevsimsel Naive",
    "holt_linear": "Holt Doğrusal Trend",
    "damped_holt": "Sönümlü Holt Trend (Damped)",
    "restricted_arima": "Kısıtlı Karmaşıklık ARIMA",
    "logistic_diffusion": "Lojistik S-Eğrisi (Difüzyon)",
    "gompertz_diffusion": "Gompertz S-Eğrisi (Difüzyon)",
}

# Simpler models win exact MASE/MAE ties
MODEL_COMPLEXITY_RANK: Dict[str, int] = {
    "naive": 0,
    "drift": 1,
    "seasonal_naive": 2,
    "damped_holt": 3,
    "holt_linear": 4,
    "restricted_arima": 5,
    "logistic_diffusion": 6,
    "gompertz_diffusion": 7,
}


@dataclass
class ModelFitOutput:
    """Forecast output for a single model fit on `train_y` over `1..horizon` steps."""

    model_id: str
    forecasts: np.ndarray  # shape (horizon,)
    lower_80: Optional[np.ndarray] = None
    upper_80: Optional[np.ndarray] = None
    lower_95: Optional[np.ndarray] = None
    upper_95: Optional[np.ndarray] = None
    has_parametric_intervals: bool = False
    model_detail: str = ""
    converged: bool = True
    failure_reason: Optional[str] = None


def clip_to_bounds(arr: np.ndarray, bounds: Tuple[float, Optional[float]]) -> np.ndarray:
    lo, hi = bounds
    out = np.asarray(arr, dtype=float).copy()
    if lo is not None:
        out = np.maximum(out, float(lo))
    if hi is not None:
        out = np.minimum(out, float(hi))
    return out


def is_model_structurally_eligible(
    model_id: str,
    n_train: int,
    *,
    seasonal_period: Optional[int],
    is_diffusion_eligible: bool,
) -> Tuple[bool, str]:
    """Determines whether a model has sufficient training observations & structural fit."""
    if model_id in ("naive", "drift"):
        return (n_train >= 3, "Requires >= 3 training observations.")
    if model_id == "seasonal_naive":
        if seasonal_period is None or seasonal_period < 2:
            return False, "No seasonal cycle defined for this frequency."
        req = 2 * seasonal_period
        if n_train < req:
            return False, f"Requires >= {req} observations (2 full cycles of m={seasonal_period}); available={n_train}."
        return True, "Eligible."
    if model_id == "holt_linear":
        return (n_train >= 7, "Requires >= 7 training observations for Holt linear trend.")
    if model_id == "damped_holt":
        return (n_train >= 8, "Requires >= 8 training observations for Damped Holt.")
    if model_id == "restricted_arima":
        req = 14 if seasonal_period else 10
        return (n_train >= req, f"Requires >= {req} training observations for restricted ARIMA.")
    if model_id in ("logistic_diffusion", "gompertz_diffusion"):
        if not is_diffusion_eligible:
            return False, "Diffusion S-curves apply only to stock, infrastructure, or share targets."
        if n_train < 10:
            return False, "Requires >= 10 observations for identifiable S-curve parameters."
        return True, "Eligible."
    return False, f"Unknown model '{model_id}'."


def _fit_naive(y: np.ndarray, horizon: int) -> ModelFitOutput:
    preds = np.full(horizon, float(y[-1]), dtype=float)
    return ModelFitOutput(model_id="naive", forecasts=preds, model_detail="y_T")


def _fit_drift(y: np.ndarray, horizon: int) -> ModelFitOutput:
    slope = (float(y[-1]) - float(y[0])) / float(max(len(y) - 1, 1))
    steps = np.arange(1, horizon + 1, dtype=float)
    preds = float(y[-1]) + steps * slope
    return ModelFitOutput(model_id="drift", forecasts=preds, model_detail="Random walk with drift")


def _fit_seasonal_naive(y: np.ndarray, horizon: int, m: int) -> ModelFitOutput:
    preds = np.array([float(y[-m + ((h - 1) % m)]) for h in range(1, horizon + 1)], dtype=float)
    return ModelFitOutput(model_id="seasonal_naive", forecasts=preds, model_detail=f"Seasonal Naive (m={m})")


def _fit_holt(y: np.ndarray, horizon: int, *, damped: bool) -> ModelFitOutput:
    model_id = "damped_holt" if damped else "holt_linear"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = ExponentialSmoothing(
                y,
                trend="add",
                damped_trend=damped,
                seasonal=None,
                initialization_method="estimated",
            )
            fit = model.fit(optimized=True)
            preds = np.asarray(fit.forecast(horizon), dtype=float)
            if not np.all(np.isfinite(preds)):
                return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason="Non-finite forecasts.")
            phi = getattr(fit, "params", {}).get("damping_trend") if damped else None
            detail = f"Damped Holt (phi={phi:.2f})" if (damped and phi is not None) else ("Damped Holt" if damped else "Holt Linear")
            return ModelFitOutput(model_id=model_id, forecasts=preds, model_detail=detail)
    except Exception as exc:
        return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason=str(exc))


def _fit_restricted_arima(y: np.ndarray, horizon: int) -> ModelFitOutput:
    candidate_orders = ((0, 1, 1), (1, 1, 0), (1, 1, 1), (0, 2, 1))
    best_aicc = float("inf")
    best_fit = None
    best_order = None

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for order in candidate_orders:
            try:
                mod = ARIMA(y, order=order, enforce_stationarity=True, enforce_invertibility=True)
                res = mod.fit()
                if not bool(getattr(res, "mle_retvals", {}).get("converged", True)):
                    continue
                n = float(len(y))
                k = float(len(res.params))
                aicc = float(res.aic) + (2.0 * k * (k + 1.0)) / max(n - k - 1.0, 1.0)
                if np.isfinite(aicc) and aicc < best_aicc:
                    best_aicc = aicc
                    best_fit = res
                    best_order = order
            except Exception:
                continue

    if best_fit is None or best_order is None:
        return ModelFitOutput(
            model_id="restricted_arima",
            forecasts=np.empty(0),
            converged=False,
            failure_reason="No restricted ARIMA order converged cleanly.",
        )

    try:
        fc_obj = best_fit.get_forecast(steps=horizon)
        preds = np.asarray(fc_obj.predicted_mean, dtype=float)
        ci80 = np.asarray(fc_obj.conf_int(alpha=0.20), dtype=float)
        ci95 = np.asarray(fc_obj.conf_int(alpha=0.05), dtype=float)
        if not np.all(np.isfinite(preds)):
            return ModelFitOutput(model_id="restricted_arima", forecasts=np.empty(0), converged=False, failure_reason="Non-finite ARIMA output.")
        return ModelFitOutput(
            model_id="restricted_arima",
            forecasts=preds,
            lower_80=ci80[:, 0],
            upper_80=ci80[:, 1],
            lower_95=ci95[:, 0],
            upper_95=ci95[:, 1],
            has_parametric_intervals=bool(np.all(np.isfinite(ci80)) and np.all(np.isfinite(ci95))),
            model_detail=f"ARIMA{best_order}",
        )
    except Exception as exc:
        return ModelFitOutput(model_id="restricted_arima", forecasts=np.empty(0), converged=False, failure_reason=str(exc))


def _logistic_fn(t: np.ndarray, cap: float, k: float, t0: float) -> np.ndarray:
    z = np.clip(-k * (t - t0), -60.0, 60.0)
    return cap / (1.0 + np.exp(z))


def _gompertz_fn(t: np.ndarray, cap: float, b: float, c: float) -> np.ndarray:
    z = np.clip(-c * t, -60.0, 60.0)
    return cap * np.exp(-b * np.exp(z))


def _fit_diffusion(y: np.ndarray, horizon: int, *, kind: str, bounds: Tuple[float, Optional[float]]) -> ModelFitOutput:
    model_id = f"{kind}_diffusion"
    y_max = float(np.max(y))
    if y_max <= 0 or float(y[-1]) <= float(y[0]):
        return ModelFitOutput(
            model_id=model_id,
            forecasts=np.empty(0),
            converged=False,
            failure_reason="Series does not exhibit positive net diffusion growth.",
        )

    t = np.arange(len(y), dtype=float)
    t_future = np.arange(len(y), len(y) + horizon, dtype=float)
    cap_hi = float(bounds[1]) if bounds[1] is not None else max(y_max * 20.0, y_max * 2.0 + 1.0)
    cap_lo = min(max(y_max * 1.02, 1e-6), cap_hi * 0.999)
    if cap_lo >= cap_hi:
        return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason="Saturated upper bound.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if kind == "logistic":
                p0 = [min(y_max * 1.8, cap_hi * 0.95), 0.35, float(len(y))]
                popt, pcov = curve_fit(
                    _logistic_fn,
                    t,
                    y,
                    p0=p0,
                    bounds=([cap_lo, 0.02, -10.0], [cap_hi, 3.0, float(len(y) * 4)]),
                    maxfev=4000,
                )
                preds = _logistic_fn(t_future, *popt)
                in_sample = _logistic_fn(t, *popt)
                detail = f"Logistic (K={popt[0]:,.0f})"
            else:
                p0 = [min(y_max * 1.8, cap_hi * 0.95), 3.0, 0.25]
                popt, pcov = curve_fit(
                    _gompertz_fn,
                    t,
                    y,
                    p0=p0,
                    bounds=([cap_lo, 0.05, 0.02], [cap_hi, 30.0, 2.5]),
                    maxfev=4000,
                )
                preds = _gompertz_fn(t_future, *popt)
                in_sample = _gompertz_fn(t, *popt)
                detail = f"Gompertz (K={popt[0]:,.0f})"

        ss_res = float(np.sum((y - in_sample) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
        if not np.all(np.isfinite(preds)) or not np.all(np.isfinite(pcov)) or r2 < 0.70:
            return ModelFitOutput(
                model_id=model_id,
                forecasts=np.empty(0),
                converged=False,
                failure_reason=f"Diffusion curve unidentifiable or poor fit (R2={r2:.2f}).",
            )
        return ModelFitOutput(model_id=model_id, forecasts=preds, model_detail=detail)
    except Exception as exc:
        return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason=str(exc))


def fit_and_forecast_model(
    model_id: str,
    train_y: np.ndarray,
    horizon: int,
    *,
    seasonal_period: Optional[int],
    is_diffusion_eligible: bool,
    value_bounds: Tuple[float, Optional[float]],
) -> ModelFitOutput:
    """Fits a single candidate model on `train_y` and returns bounded `1..horizon` forecasts."""
    y = np.asarray(train_y, dtype=float)
    eligible, reason = is_model_structurally_eligible(
        model_id,
        len(y),
        seasonal_period=seasonal_period,
        is_diffusion_eligible=is_diffusion_eligible,
    )
    if not eligible:
        return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason=reason)

    if model_id == "naive":
        out = _fit_naive(y, horizon)
    elif model_id == "drift":
        out = _fit_drift(y, horizon)
    elif model_id == "seasonal_naive":
        out = _fit_seasonal_naive(y, horizon, int(seasonal_period or 1))
    elif model_id == "holt_linear":
        out = _fit_holt(y, horizon, damped=False)
    elif model_id == "damped_holt":
        out = _fit_holt(y, horizon, damped=True)
    elif model_id == "restricted_arima":
        out = _fit_restricted_arima(y, horizon)
    elif model_id == "logistic_diffusion":
        out = _fit_diffusion(y, horizon, kind="logistic", bounds=value_bounds)
    elif model_id == "gompertz_diffusion":
        out = _fit_diffusion(y, horizon, kind="gompertz", bounds=value_bounds)
    else:
        return ModelFitOutput(model_id=model_id, forecasts=np.empty(0), converged=False, failure_reason="Unknown model.")

    if not out.converged:
        return out

    # Guard against numerical blow-up before applying domain bounds
    y_scale = max(float(np.max(np.abs(y))), 1.0)
    if not np.all(np.isfinite(out.forecasts)) or float(np.max(np.abs(out.forecasts))) > y_scale * 1e4:
        return ModelFitOutput(
            model_id=model_id,
            forecasts=np.empty(0),
            converged=False,
            failure_reason="Numerical divergence detected in multi-step forecast.",
        )

    out.forecasts = clip_to_bounds(out.forecasts, value_bounds)
    if out.lower_80 is not None and out.upper_80 is not None:
        out.lower_80 = clip_to_bounds(out.lower_80, value_bounds)
        out.upper_80 = clip_to_bounds(out.upper_80, value_bounds)
    if out.lower_95 is not None and out.upper_95 is not None:
        out.lower_95 = clip_to_bounds(out.lower_95, value_bounds)
        out.upper_95 = clip_to_bounds(out.upper_95, value_bounds)
    return out
