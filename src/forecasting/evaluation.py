"""Chronological rolling-origin evaluation, leak-free model selection, reconciliation, and vintage tracking.

Implements forecasting evaluation following Hyndman & Athanasopoulos (FPP3 tscv):
- No random time-series splitting and no future-data leakage.
- Multi-step purge gap `t_hold_first >= t_sel_last + horizon` prevents selection/holdout target overlap.
- Compares all candidate models on identical rolling origins per horizon.
- Computes MAE, RMSE, and MASE (falling back to MAE when Naive 1-step in-sample denominator is zero/undefined).
- Marks short exploratory series clearly and suppresses parametric/empirical prediction intervals
  unless statistical holdout depth (`>= 6` purged holdout origins and `>= 20` observations) supports them.
- Keeps historical backtest assumptions explicit (evaluates on stored latest snapshots rather than as-of publication vintages).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.forecasting.models import (
    MODEL_COMPLEXITY_RANK,
    MODEL_DISPLAY_NAMES,
    MODEL_ORDER,
    ModelFitOutput,
    clip_to_bounds,
    fit_and_forecast_model,
    is_model_structurally_eligible,
)
from src.forecasting.series_catalog import (
    ForecastSeriesSpec,
    RollingSplitPlan,
    advance_periods,
    compute_rolling_origin_plan,
)
from src.global_data.forecast_lifecycle import ForecastLifecycleManager, ForecastVintage
from src.global_data.registry import REPO_ROOT, SourceState


@dataclass(frozen=True)
class CandidateEvalResult:
    """Rolling-origin evaluation metrics for one candidate model on a `(series, horizon)`."""

    model_id: str
    model_label: str
    complexity_rank: int
    eligible: bool
    ineligibility_reason: str
    selection_mae: Optional[float]
    selection_rmse: Optional[float]
    selection_mase: Optional[float]
    selection_n_origins: int
    selection_failed_origins: int
    holdout_mae: Optional[float]
    holdout_rmse: Optional[float]
    holdout_mase: Optional[float]
    holdout_n_origins: int
    holdout_failed_origins: int
    skill_vs_naive_selection: Optional[float]
    skill_vs_naive_holdout: Optional[float]
    is_selected: bool = False


@dataclass(frozen=True)
class ForecastPoint:
    """Single step ahead forecast point with explicit observation stage and reconciliation."""

    period: str
    step_ahead: int
    observation_stage: str  # unpublished_period_estimate | future_forecast
    point_forecast: float
    reconciled_forecast: Optional[float] = None
    lower_80: Optional[float] = None
    upper_80: Optional[float] = None
    lower_95: Optional[float] = None
    upper_95: Optional[float] = None


@dataclass(frozen=True)
class BacktestPoint:
    """Single rolling-origin forecast vs observed realization."""

    origin_period: str
    target_period: str
    split: str  # selection | holdout
    model_id: str
    actual: float
    predicted: float
    naive_predicted: float
    error: float
    abs_error: float


@dataclass
class ForecastRunResult:
    """Complete reproducible forecast & rolling-origin backtest artifact."""

    spec: ForecastSeriesSpec
    horizon: int
    split_plan: RollingSplitPlan
    selected_model_id: str
    selected_model_label: str
    selection_criterion: str  # mase | mae
    selection_reason: str
    intervals_reliable: bool
    interval_note: str
    reconciled_applied: bool
    reconciliation_note: Optional[str]
    cutoff_period: str
    vintage_note: str
    candidates: List[CandidateEvalResult]
    forecasts: List[ForecastPoint]
    backtest_rows: List[BacktestPoint]
    final_fit_detail: str
    reconciled_components: Dict[str, List[ForecastPoint]] = field(default_factory=dict)


def _compute_mase_scale(train_y: np.ndarray) -> Optional[float]:
    """1-step non-seasonal Naive in-sample MAE scale from `train_y` only (zero leakage)."""
    if len(train_y) < 2:
        return None
    diffs = np.abs(np.diff(train_y))
    scale = float(np.mean(diffs))
    if not np.isfinite(scale) or scale <= 1e-12:
        return None
    return scale


def _evaluate_model_on_origins(
    spec: ForecastSeriesSpec,
    horizon: int,
    model_id: str,
    origins: Tuple[int, ...],
    split_label: str,
    naive_preds_by_origin: Mapping[int, float],
) -> Tuple[Optional[float], Optional[float], Optional[float], int, List[BacktestPoint]]:
    """Evaluates `model_id` strictly across identical `origins` at exact `horizon`-step target."""
    if not origins:
        return None, None, None, 0, []

    errors: List[float] = []
    abs_errors: List[float] = []
    scaled_errors: List[float] = []
    mase_valid = True
    failed = 0
    rows: List[BacktestPoint] = []

    for origin_idx in origins:
        train_y = spec.values[: origin_idx + 1]
        out = fit_and_forecast_model(
            model_id,
            train_y,
            horizon,
            seasonal_period=spec.seasonal_period,
            is_diffusion_eligible=spec.is_diffusion_eligible,
            value_bounds=spec.value_bounds,
        )
        if not out.converged or len(out.forecasts) < horizon:
            failed += 1
            continue

        target_idx = origin_idx + horizon
        actual = float(spec.values[target_idx])
        pred = float(out.forecasts[horizon - 1])
        if not np.isfinite(pred) or not np.isfinite(actual):
            failed += 1
            continue

        err = actual - pred
        abs_err = abs(err)
        errors.append(err)
        abs_errors.append(abs_err)

        scale = _compute_mase_scale(train_y)
        if scale is None:
            mase_valid = False
        else:
            scaled_errors.append(abs_err / scale)

        naive_val = float(naive_preds_by_origin.get(origin_idx, spec.values[origin_idx]))
        rows.append(
            BacktestPoint(
                origin_period=spec.periods[origin_idx],
                target_period=spec.periods[target_idx],
                split=split_label,
                model_id=model_id,
                actual=actual,
                predicted=pred,
                naive_predicted=naive_val,
                error=err,
                abs_error=abs_err,
            )
        )

    if failed > 0 or len(errors) != len(origins):
        return None, None, None, failed, []

    mae = float(np.mean(abs_errors))
    rmse = float(np.sqrt(np.mean(np.square(errors))))
    mase = float(np.mean(scaled_errors)) if (mase_valid and len(scaled_errors) == len(origins)) else None
    return mae, rmse, mase, 0, rows


def _selection_sort_key(
    candidate: CandidateEvalResult,
    use_mase: bool,
) -> Tuple[int, float, int]:
    """Ranks complete converged candidates by selection score then parsimony."""
    if not candidate.eligible or candidate.selection_failed_origins > 0:
        return (2, float("inf"), candidate.complexity_rank)
    metric_val = candidate.selection_mase if use_mase else candidate.selection_mae
    if metric_val is None or not np.isfinite(metric_val):
        return (1, float("inf"), candidate.complexity_rank)
    # Round to 9 decimals so exact ties resolve cleanly to simpler models
    return (0, round(float(metric_val), 9), candidate.complexity_rank)


def run_series_forecast(
    spec: ForecastSeriesSpec,
    horizon: int,
    *,
    force_model_id: Optional[str] = None,
) -> ForecastRunResult:
    """Runs chronological rolling-origin comparison, selects best candidate, and generates forecasts."""
    split_plan = compute_rolling_origin_plan(spec.n_obs, horizon, spec.frequency)
    if not split_plan.eligible:
        raise ValueError(
            f"Series '{spec.series_id}' is ineligible for horizon={horizon}: {split_plan.reason}"
        )

    first_sel_n_train = split_plan.selection_origins[0] + 1
    naive_sel_preds = {t: float(spec.values[t]) for t in split_plan.selection_origins}
    naive_hold_preds = {t: float(spec.values[t]) for t in split_plan.holdout_origins}

    raw_candidates: List[Dict[str, Any]] = []
    backtest_by_model: Dict[str, List[BacktestPoint]] = {}

    for model_id in MODEL_ORDER:
        struct_ok, reason = is_model_structurally_eligible(
            model_id,
            first_sel_n_train,
            seasonal_period=spec.seasonal_period,
            is_diffusion_eligible=spec.is_diffusion_eligible,
        )
        if not struct_ok:
            raw_candidates.append(
                {
                    "model_id": model_id,
                    "eligible": False,
                    "reason": reason,
                    "sel": (None, None, None, 0),
                    "hold": (None, None, None, 0),
                }
            )
            continue

        sel_mae, sel_rmse, sel_mase, sel_failed, sel_rows = _evaluate_model_on_origins(
            spec,
            horizon,
            model_id,
            split_plan.selection_origins,
            "selection",
            naive_sel_preds,
        )
        hold_mae, hold_rmse, hold_mase, hold_failed, hold_rows = (
            _evaluate_model_on_origins(
                spec,
                horizon,
                model_id,
                split_plan.holdout_origins,
                "holdout",
                naive_hold_preds,
            )
            if split_plan.has_independent_holdout
            else (None, None, None, 0, [])
        )
        raw_candidates.append(
            {
                "model_id": model_id,
                "eligible": True,
                "reason": "" if sel_failed == 0 else f"Failed convergence on {sel_failed} selection origin(s).",
                "sel": (sel_mae, sel_rmse, sel_mase, sel_failed),
                "hold": (hold_mae, hold_rmse, hold_mase, hold_failed),
            }
        )
        backtest_by_model[model_id] = sel_rows + hold_rows

    naive_entry = next((c for c in raw_candidates if c["model_id"] == "naive"), None)
    naive_sel_mae = naive_entry["sel"][0] if naive_entry else None
    naive_hold_mae = naive_entry["hold"][0] if naive_entry else None

    converged_sel = [
        c for c in raw_candidates if c["eligible"] and c["sel"][3] == 0 and c["sel"][0] is not None
    ]
    # Use MASE when well-defined across all converged candidates; otherwise strictly fall back to MAE
    use_mase = bool(converged_sel) and all(c["sel"][2] is not None for c in converged_sel)
    selection_criterion = "mase" if use_mase else "mae"

    prelim_candidates: List[CandidateEvalResult] = []
    for item in raw_candidates:
        m_id = item["model_id"]
        s_mae, s_rmse, s_mase, s_fail = item["sel"]
        h_mae, h_rmse, h_mase, h_fail = item["hold"]

        skill_sel = None
        if s_mae is not None and naive_sel_mae is not None and naive_sel_mae > 1e-12:
            skill_sel = float(1.0 - (s_mae / naive_sel_mae))

        skill_hold = None
        if h_mae is not None and naive_hold_mae is not None and naive_hold_mae > 1e-12:
            skill_hold = float(1.0 - (h_mae / naive_hold_mae))

        prelim_candidates.append(
            CandidateEvalResult(
                model_id=m_id,
                model_label=MODEL_DISPLAY_NAMES.get(m_id, m_id),
                complexity_rank=MODEL_COMPLEXITY_RANK.get(m_id, 99),
                eligible=item["eligible"],
                ineligibility_reason=item["reason"],
                selection_mae=s_mae,
                selection_rmse=s_rmse,
                selection_mase=s_mase,
                selection_n_origins=len(split_plan.selection_origins) if item["eligible"] else 0,
                selection_failed_origins=s_fail,
                holdout_mae=h_mae,
                holdout_rmse=h_rmse,
                holdout_mase=h_mase,
                holdout_n_origins=len(split_plan.holdout_origins) if (item["eligible"] and split_plan.has_independent_holdout) else 0,
                holdout_failed_origins=h_fail,
                skill_vs_naive_selection=skill_sel,
                skill_vs_naive_holdout=skill_hold,
                is_selected=False,
            )
        )

    ranked = sorted(prelim_candidates, key=lambda c: _selection_sort_key(c, use_mase))
    if force_model_id and any(c.model_id == force_model_id and c.eligible for c in ranked):
        ordered_for_final = [c for c in ranked if c.model_id == force_model_id] + [
            c for c in ranked if c.model_id != force_model_id
        ]
    else:
        ordered_for_final = ranked

    chosen_cand: Optional[CandidateEvalResult] = None
    final_fit: Optional[ModelFitOutput] = None
    fallback_note = ""

    for cand in ordered_for_final:
        if not cand.eligible:
            continue
        fit_out = fit_and_forecast_model(
            cand.model_id,
            spec.values,
            horizon,
            seasonal_period=spec.seasonal_period,
            is_diffusion_eligible=spec.is_diffusion_eligible,
            value_bounds=spec.value_bounds,
        )
        if fit_out.converged and len(fit_out.forecasts) == horizon and np.all(np.isfinite(fit_out.forecasts)):
            chosen_cand = cand
            final_fit = fit_out
            break
        fallback_note = f" (Fallback applied after final full-series fit failure on '{cand.model_id}')"

    if chosen_cand is None or final_fit is None:
        chosen_cand = next(c for c in prelim_candidates if c.model_id == "naive")
        final_fit = fit_and_forecast_model(
            "naive",
            spec.values,
            horizon,
            seasonal_period=spec.seasonal_period,
            is_diffusion_eligible=spec.is_diffusion_eligible,
            value_bounds=spec.value_bounds,
        )

    final_candidates = [
        replace(c, is_selected=(c.model_id == chosen_cand.model_id)) for c in prelim_candidates
    ]

    # Strict statistical threshold before claiming reliable 80%/95% intervals
    intervals_reliable = bool(
        split_plan.has_independent_holdout
        and len(split_plan.holdout_origins) >= 6
        and spec.n_obs >= 20
    )
    if not split_plan.has_independent_holdout:
        interval_note = (
            "Keşifsel seri (bağımsız arındırılmış holdout ayrımı yok): güven aralığı bastırıldı; yalnızca nokta tahmin ve geriye dönük hata sunulur."
        )
    elif not intervals_reliable:
        interval_note = (
            f"Kısa seri ({spec.n_obs} gözlem, {len(split_plan.holdout_origins)} holdout kaynağı < 6): istatistiksel olarak güvenilir %80/%95 tahmin aralığı üretmek için yeterli bağımsız artık yok."
        )
    else:
        if final_fit.has_parametric_intervals:
            interval_note = (
                f"Doğrulanmış seri ({spec.n_obs} gözlem, {len(split_plan.holdout_origins)} arındırılmış holdout kaynağı): model tabanlı parametrik %80/%95 tahmin aralığı gösterilir."
            )
        else:
            interval_note = (
                f"Doğrulanmış seri ({spec.n_obs} gözlem, {len(split_plan.holdout_origins)} arındırılmış holdout kaynağı): parametrik aralık mevcut olmadığından bağımsız holdout RMSE ölçekli deneysel aralık kullanıldı."
            )

    future_periods = advance_periods(spec.cutoff_period, spec.frequency, horizon)
    holdout_rmse_scale = chosen_cand.holdout_rmse or chosen_cand.selection_rmse or 0.0

    forecast_points: List[ForecastPoint] = []
    for idx, period_str in enumerate(future_periods):
        step = idx + 1
        point_val = float(final_fit.forecasts[idx])
        stage = (
            "unpublished_period_estimate"
            if (spec.reference_current_period and period_str <= spec.reference_current_period)
            else "future_forecast"
        )

        l80 = u80 = l95 = u95 = None
        if intervals_reliable:
            if (
                final_fit.has_parametric_intervals
                and final_fit.lower_80 is not None
                and final_fit.upper_80 is not None
                and final_fit.lower_95 is not None
                and final_fit.upper_95 is not None
            ):
                l80 = float(final_fit.lower_80[idx])
                u80 = float(final_fit.upper_80[idx])
                l95 = float(final_fit.lower_95[idx])
                u95 = float(final_fit.upper_95[idx])
            elif holdout_rmse_scale > 0 and np.isfinite(holdout_rmse_scale):
                step_sigma = holdout_rmse_scale * math.sqrt(step / max(horizon, 1))
                l80_raw = clip_to_bounds(np.array([point_val - 1.2816 * step_sigma]), spec.value_bounds)[0]
                u80_raw = clip_to_bounds(np.array([point_val + 1.2816 * step_sigma]), spec.value_bounds)[0]
                l95_raw = clip_to_bounds(np.array([point_val - 1.9600 * step_sigma]), spec.value_bounds)[0]
                u95_raw = clip_to_bounds(np.array([point_val + 1.9600 * step_sigma]), spec.value_bounds)[0]
                l80, u80, l95, u95 = float(l80_raw), float(u80_raw), float(l95_raw), float(u95_raw)

        forecast_points.append(
            ForecastPoint(
                period=period_str,
                step_ahead=step,
                observation_stage=stage,
                point_forecast=point_val,
                reconciled_forecast=None,
                lower_80=l80,
                upper_80=u80,
                lower_95=l95,
                upper_95=u95,
            )
        )

    score_txt = (
        f"MASE={chosen_cand.selection_mase:.3f}"
        if (use_mase and chosen_cand.selection_mase is not None)
        else f"MAE={chosen_cand.selection_mae:.2f}"
        if chosen_cand.selection_mae is not None
        else "Naive fallback"
    )
    sel_reason = (
        f"{len(split_plan.selection_origins)} seçim kaynağında (h={horizon}) "
        f"{'MASE' if use_mase else 'MAE (sabit seri nedeniyle MASE tanımlı değil -> MAE yedek)'} "
        f"ölçütüyle seçildi ({score_txt}).{fallback_note}"
    )

    combined_bt: List[BacktestPoint] = []
    for m_id in MODEL_ORDER:
        combined_bt.extend(backtest_by_model.get(m_id, []))

    return ForecastRunResult(
        spec=spec,
        horizon=horizon,
        split_plan=split_plan,
        selected_model_id=chosen_cand.model_id,
        selected_model_label=chosen_cand.model_label,
        selection_criterion=selection_criterion,
        selection_reason=sel_reason,
        intervals_reliable=intervals_reliable,
        interval_note=interval_note,
        reconciled_applied=False,
        reconciliation_note=None,
        cutoff_period=spec.cutoff_period,
        vintage_note=(
            "Tarihsel geriye dönük testler, o günkü gerçek zamanlı yayım revizyonları (as-of vintage) "
            "yerine mevcut doğrulanmış en güncel anlık veri revizyonları üzerinden değerlendirilmiştir."
        ),
        candidates=final_candidates,
        forecasts=forecast_points,
        backtest_rows=combined_bt,
        final_fit_detail=final_fit.model_detail,
    )


def run_forecast_with_reconciliation(
    spec: ForecastSeriesSpec,
    horizon: int,
    all_specs: Sequence[ForecastSeriesSpec],
    *,
    force_model_id: Optional[str] = None,
) -> ForecastRunResult:
    """Runs `run_series_forecast` and reconciles AC+DC/charging-tier sums where coherent."""
    primary = run_series_forecast(spec, horizon, force_model_id=force_model_id)
    if not spec.reconciliation_group:
        return primary

    by_id: Dict[str, ForecastSeriesSpec] = {s.series_id: s for s in all_specs}
    group_specs = [
        s for s in all_specs if s.reconciliation_group == spec.reconciliation_group
    ]
    parent_spec = next((s for s in group_specs if s.reconciliation_role == "total"), None)
    if parent_spec is None or not parent_spec.reconciliation_children:
        return primary

    child_specs: List[ForecastSeriesSpec] = []
    for cid in parent_spec.reconciliation_children:
        cspec = by_id.get(cid)
        if cspec is None:
            return primary
        if cspec.frequency != parent_spec.frequency or cspec.cutoff_period != parent_spec.cutoff_period:
            return primary
        cplan = compute_rolling_origin_plan(cspec.n_obs, horizon, cspec.frequency)
        if not cplan.eligible:
            return primary
        child_specs.append(cspec)

    pplan = compute_rolling_origin_plan(parent_spec.n_obs, horizon, parent_spec.frequency)
    if not pplan.eligible or len(child_specs) < 2:
        return primary

    parent_res = (
        primary
        if parent_spec.series_id == spec.series_id
        else run_series_forecast(parent_spec, horizon)
    )
    child_results: Dict[str, ForecastRunResult] = {}
    for cspec in child_specs:
        if cspec.series_id == spec.series_id:
            child_results[cspec.series_id] = primary
        else:
            child_results[cspec.series_id] = run_series_forecast(cspec, horizon)

    reconciled_by_id: Dict[str, List[ForecastPoint]] = {
        parent_spec.series_id: [],
        **{cspec.series_id: [] for cspec in child_specs},
    }

    for idx in range(horizon):
        tot_hat = max(0.0, float(parent_res.forecasts[idx].point_forecast))
        raw_children = [
            max(0.0, float(child_results[cspec.series_id].forecasts[idx].point_forecast))
            for cspec in child_specs
        ]
        child_sum = sum(raw_children)
        p_pt = parent_res.forecasts[idx]
        reconciled_by_id[parent_spec.series_id].append(
            replace(p_pt, reconciled_forecast=tot_hat)
        )
        for cspec, raw_c in zip(child_specs, raw_children):
            c_pt = child_results[cspec.series_id].forecasts[idx]
            if child_sum > 1e-12:
                rec_val = tot_hat * (raw_c / child_sum)
            elif tot_hat > 1e-12:
                rec_val = tot_hat / len(child_specs)
            else:
                rec_val = 0.0
            rec_val = float(clip_to_bounds(np.array([rec_val]), cspec.value_bounds)[0])
            reconciled_by_id[cspec.series_id].append(
                replace(c_pt, reconciled_forecast=rec_val)
            )

    comp_labels = ", ".join(cs.metric_label for cs in child_specs)
    rec_note = (
        f"Alt bileşenler ({comp_labels}) toplam tahmin ({parent_spec.metric_label}) ile "
        "orantısal olarak uzlaştırıldı; toplam tutarlılık ve negatif olmama korundu."
    )
    primary.forecasts = reconciled_by_id[spec.series_id]
    primary.reconciled_applied = True
    primary.reconciliation_note = rec_note
    primary.reconciled_components = {
        cs.metric_label: reconciled_by_id[cs.series_id] for cs in child_specs
    }
    return primary


def run_compatible_country_comparison(
    base_spec: ForecastSeriesSpec,
    country_codes: Sequence[str],
    horizon: int,
    all_specs: Sequence[ForecastSeriesSpec],
) -> pd.DataFrame:
    """Compares forecasts across countries sharing exact source, metric, category, powertrain, and frequency."""
    wanted = [str(cc) for cc in country_codes]
    compatible = [
        s
        for s in all_specs
        if s.country_code in wanted
        and s.source_id == base_spec.source_id
        and s.metric_id == base_spec.metric_id
        and s.vehicle_category == base_spec.vehicle_category
        and s.powertrain == base_spec.powertrain
        and s.frequency == base_spec.frequency
    ]

    rows: List[Dict[str, Any]] = []
    for cspec in compatible:
        plan = compute_rolling_origin_plan(cspec.n_obs, horizon, cspec.frequency)
        if not plan.eligible:
            continue
        res = run_series_forecast(cspec, horizon)
        last_val = float(cspec.values[-1])
        for pt in res.forecasts:
            f_val = pt.reconciled_forecast if pt.reconciled_forecast is not None else pt.point_forecast
            idx_100 = (f_val / last_val * 100.0) if last_val > 1e-12 else None
            rows.append(
                {
                    "country_code": cspec.country_code,
                    "country_name": cspec.country_name,
                    "cutoff_period": res.cutoff_period,
                    "period": pt.period,
                    "step_ahead": pt.step_ahead,
                    "observation_stage": pt.observation_stage,
                    "selected_model": res.selected_model_label,
                    "evaluation_tier": res.split_plan.evaluation_tier,
                    "last_observed": last_val,
                    "forecast_value": f_val,
                    "index_vs_cutoff_100": idx_100,
                    "unit": cspec.unit,
                }
            )
    return pd.DataFrame(rows)


def record_forecast_vintage(
    result: ForecastRunResult,
    *,
    root_dir: Optional[Path] = None,
) -> Tuple[bool, str, Optional[ForecastVintage]]:
    """Persists forecast vintage into `ForecastLifecycleManager` when upstream data changed."""
    mgr = ForecastLifecycleManager(root_dir or (REPO_ROOT / "data" / "global"))
    spec = result.spec
    state = SourceState(
        source_id=spec.source_id,
        dataset_version=spec.dataset_version,
        sha256=spec.source_sha256,
    )
    if not mgr.needs_retrain(state, spec.country_code, f"{spec.metric_id}__h{result.horizon}"):
        active = mgr.get_active_vintage(spec.source_id, spec.country_code, f"{spec.metric_id}__h{result.horizon}")
        return False, "Mevcut aktif tahmin vintage'ı güncel veri sürümüyle eşleşiyor.", active

    sel_cand = next((c for c in result.candidates if c.is_selected), None)
    naive_cand = next((c for c in result.candidates if c.model_id == "naive"), None)
    cand_mae = (
        sel_cand.holdout_mae
        if (sel_cand and sel_cand.holdout_mae is not None)
        else (sel_cand.selection_mae if sel_cand else None)
    )
    base_mae = (
        naive_cand.holdout_mae
        if (naive_cand and naive_cand.holdout_mae is not None)
        else (naive_cand.selection_mae if naive_cand else None)
    )
    if cand_mae is None or base_mae is None:
        return False, "Geçerli MAE bilgisi bulunamadığından vintage kaydedilmedi.", None

    sig_input = f"{spec.series_id}|{spec.dataset_version}|{spec.source_sha256}|h{result.horizon}|{result.selected_model_id}"
    vid = hashlib.sha256(sig_input.encode("utf-8")).hexdigest()[:12]
    vintage = ForecastVintage(
        forecast_vintage_id=f"{spec.source_id}_{spec.country_code}_{spec.metric_id}_h{result.horizon}_{vid}",
        source_id=spec.source_id,
        country_code=spec.country_code,
        target_metric=f"{spec.metric_id}__h{result.horizon}",
        temporal_granularity=spec.frequency,
        model_name=result.selected_model_id,
        trained_on_dataset_version=spec.dataset_version,
        trained_on_sha256=spec.source_sha256,
        trained_on_period_max=result.cutoff_period,
        backtest_mae=float(cand_mae),
        baseline_mae=float(base_mae),
        backtest_smape=None,
        status="active",
        created_at_utc=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        notes=f"tier={result.split_plan.evaluation_tier}; intervals_reliable={result.intervals_reliable}",
    )
    published, msg = mgr.publish_vintage(vintage)
    return published, msg, vintage
