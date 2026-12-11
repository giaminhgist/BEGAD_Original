"""ROI copy of the BEGAD_Original feature functions (used only by roi_features.py).

Generated from src/features/features.py (unchanged there) on 2026-12-11. Differences:
  * every minimum-event-count threshold K of a feature (e.g. `len(d) >= 10`, `c.n_trans < 9`) is
    written `_n(c, K)` (168 lines). `_n` returns K unless the context carries `min_n_cap`; then any
    K above the cap becomes the cap (roi_features.yaml `min_events_cap`). Value thresholds (ms, deg,
    px) and the internal minimums of helper routines (_dfa_alpha, _sampen, _permutation_entropy,
    _kurtosis, _rqa, _ellipse, ...) are unchanged. One mathematical floor is added:
    scanpath_recurrence_rate divides by n - 2, so it needs n >= 3 whatever the cap.
  * the module name / paths below refer to src/features; nothing else differs. With no cap the
    functions return exactly the task-level values (tested in src/ROI_Features/tests).
Original module docstring follows.

BEGAD_Original eye-tracking feature extraction (standalone).

Implements features.yaml (same directory) literally: one row per session, task features named
<family>__<trial_id>, then the common features, in YAML order. The catalogue and feature math are
ported unchanged from BEGAD_v1/src/original_features.

Inputs are the BEGAD_Original preprocessed data only:
  datasets/preprocessed_dataset/file/<session_id>.csv  (event columns below)
  datasets/preprocessed_dataset/participants.csv       (META_COLUMNS only)
Outputs: datasets/features/participant_features.csv, feature_dictionary.csv,
features_run_report.md. Paths come from the shared config.toml [features] section.

Run:
  uv run python src/features/features.py [--config config.toml]
  uv run python src/features/features.py --sessions BEG-101 --out /tmp/features_subset

Ambiguities resolved literally (also reported to the caller):
  * Fixations with NaN fix_x_mcs/fix_y_mcs are left out of every transition / grid feature (the YAML
    rule "events with a NaN in an input column needed by a feature are excluded from that feature only");
    they still count for fix_count, duration, pupil and gap features.
  * Transitions link consecutive fixations that have valid coordinates.
  * Return-sweep landing/launch/corrective/segment features require only >= 2 return sweeps (their own
    min_events), not additionally 9 transitions.
  * dir_entropy: dx = dy = 0 gives atan2 = 0 deg, i.e. sector 0.
  * total_task_time_ms (blink/loss denominators) sums t1 - t0 over every task that has >= 1 event.
  * Validity code NaN counts as invalid. Pupil/valid-eye logic is applied per sample.
Only event columns (EVENT_COLUMNS) are ever read from the gaze files; diagnosis/metadata columns are
never loaded (read_events uses usecols) and compute_session_features rejects any other column.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import platform
import sys
import tomllib
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.stats import kurtosis, rankdata, skew, spearmanr

HERE = Path(__file__).resolve().parents[1] / "features"   # catalogue location (src/features)
PROJECT_ROOT = HERE.parents[1]
DEFAULT_CONFIG = PROJECT_ROOT / "config.toml"
SPEC_PATH = HERE / "features.yaml"

META_COLUMNS = ["session_id", "subject_id", "visit", "group", "group_code", "used_in_analysis"]

EVENT_COLUMNS = [
    "trial_id", "event_type", "start_ms", "end_ms", "duration_ms", "fix_x_mcs", "fix_y_mcs",
    "amplitude_deg", "saccadic_amplitude",
    "start_pupil_left", "end_pupil_left", "start_pupil_right", "end_pupil_right",
    "start_validity_left", "end_validity_left", "start_validity_right", "end_validity_right",
    "pupil_left_valid", "pupil_right_valid", "xy_out_of_bounds",
    "start_eye_pos_left_z_adcs_mm", "start_eye_pos_right_z_adcs_mm",
    "start_gaze_point_left_x_adcs_mm", "start_gaze_point_right_x_adcs_mm",
    "start_gaze_point_x_adcs_px", "start_gaze_point_y_adcs_px",
    "start_media_pos_x_adcs_px", "start_media_pos_y_adcs_px", "start_media_width", "start_media_height",
    # event-end sample of the combined ADCS gaze point: needed to rebuild the legacy two-row-per-event
    # retained sequence for the gaze/pupil features (see _retained_rows).
    "end_gaze_point_x_adcs_px", "end_gaze_point_y_adcs_px",
]
# Columns that identify the subject, diagnosis or clinical state: never read by feature code.
FORBIDDEN_COLUMNS = [
    "session_id", "subject_id", "visit", "group", "group_code", "group_source", "age", "sex", "sex_label",
    "used_in_analysis", "mmse", "mmse_flag", "verbal_fluency", "naming", "clock_drawing", "cdr_global",
    "cdr_memory", "cdr_orientation", "cdr_judgment", "cdr_community", "cdr_home_hobbies",
    "cdr_personal_care", "cdr_sob", "cog_original_tag", "wordlist_total", "copy_total",
]

NAN = float("nan")
FIX, SAC = "Fixation", "Saccade"
PROG, REG, REFIX, ILR, RS = 0, 1, 2, 3, 4


# ------------------------------------------------------------------ spec
def load_spec(path: Path = SPEC_PATH) -> dict:
    with open(path) as fh:
        return yaml.safe_load(fh)


def feature_defs(spec: dict) -> list[dict]:
    """One dict per output column in YAML order (task families x applicable tasks, then common).

    A task family with an explicit ``tasks`` list emits only those columns; otherwise all tasks.
    """
    tasks = spec["globals"]["input"]["tasks"]
    defs = []
    for fam in spec["task_families"]:
        for t in fam.get("tasks", tasks):
            defs.append({**fam, "column": f"{fam['name']}__{t}", "task": t, "base": fam["name"]})
    for c in spec["common_features"]:
        defs.append({**c, "column": c["name"], "task": "", "base": c["name"]})
    return defs


def feature_names(spec: dict) -> list[str]:
    return [d["column"] for d in feature_defs(spec)]


# ------------------------------------------------------------------ small helpers
def _f(x) -> float:
    return NAN if x is None else float(x)


def _n(ctx, k: int) -> int:
    """Minimum-event threshold k; lowered to ctx.min_n_cap when the ROI code sets one (k <= cap unchanged)."""
    cap = getattr(ctx, "min_n_cap", None)
    return k if cap is None or k <= cap else cap


def _mean(a):
    return float(np.mean(a)) if len(a) else NAN


def _sd_over_mean(a):
    a = np.asarray(a, float)
    m = a.mean()
    return float(a.std(ddof=1) / m) if m != 0 else NAN


def _flag(s: pd.Series) -> np.ndarray:
    """Tri-state flag: 1.0 true, 0.0 false, NaN missing/unparseable."""
    def one(v):
        t = str(v).strip().lower()
        if t in ("true", "1", "1.0"):
            return 1.0
        if t in ("false", "0", "0.0"):
            return 0.0
        return NAN
    return s.map(one).to_numpy(float)


# ------------------------------------------------------------------ pupil
def _eye_value(df: pd.DataFrame, side: str) -> np.ndarray:
    vals, ok = [], []
    for pre in ("start", "end"):
        p = df[f"{pre}_pupil_{side}"].to_numpy(float)
        v = df[f"{pre}_validity_{side}"].to_numpy(float)
        good = (p > 0) & (v <= 1)          # NaN comparisons are False
        vals.append(np.where(good, p, np.nan))
        ok.append(good)
    stack = np.vstack(vals)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(stack, axis=0)


def add_pupil_columns(ev: pd.DataFrame) -> pd.DataFrame:
    ev = ev.copy()
    pl, pr = _eye_value(ev, "left"), _eye_value(ev, "right")
    ev["pupil_L"], ev["pupil_R"] = pl, pr
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ev["event_pupil"] = np.nanmean(np.vstack([pl, pr]), axis=0)
    # within-fixation change: per eye |end - start| if both samples valid
    ch = []
    for side in ("left", "right"):
        ps, pe = ev[f"start_pupil_{side}"].to_numpy(float), ev[f"end_pupil_{side}"].to_numpy(float)
        vs, ve = ev[f"start_validity_{side}"].to_numpy(float), ev[f"end_validity_{side}"].to_numpy(float)
        good = (ps > 0) & (pe > 0) & (vs <= 1) & (ve <= 1)
        ch.append(np.where(good, np.abs(pe - ps), np.nan))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ev["pupil_change"] = np.nanmean(np.vstack(ch), axis=0)
    return ev


# ------------------------------------------------------------------ transitions
def _transitions(fx, fy, geo, params):
    """Return dx, dy, dist, class codes for consecutive fixations (arrays of length n-1)."""
    dx, dy = np.diff(fx), np.diff(fy)
    dist = np.hypot(dx, dy)
    w_text = geo["text_right"] - geo["text_left"]
    cls = np.select(
        [
            (dx < -params["rs_dx_frac"] * w_text) & (dy > params["rs_dy_min_frac"] * geo["line_spacing"]),
            dy < params["ilr_dy_frac"] * geo["line_spacing"],
            dist < params["refix_dist_frac"] * geo["media_w"],
            dx < 0,
        ],
        [RS, ILR, REFIX, REG],
        default=PROG,
    )
    return dx, dy, dist, cls


def _grid_cells(fx, fy, geo):
    w_text = geo["text_right"] - geo["text_left"]
    line_y = np.asarray(geo["line_y"], float)
    line_idx = np.argmin(np.abs(fy[:, None] - line_y[None, :]), axis=1)
    col_idx = np.clip(np.floor((fx - geo["text_left"]) / w_text * 8), 0, 7).astype(int)
    return line_idx, col_idx


class TaskCtx:
    """Everything a task-level feature may use: this task's events only (plus the session pupil median)."""

    def __init__(self, ev: pd.DataFrame, task: str, spec: dict, session_pupil_median: float,
                 session_px_per_deg: float = NAN):
        g = spec["globals"]
        self.task, self.geo, self.params = task, g["stimulus_geometry"][task], g["transitions"]["params"]
        self.ev = ev
        self.n_events = len(ev)
        self.session_pupil_median = session_pupil_median
        self.session_px_per_deg = session_px_per_deg
        if self.n_events >= 2:
            st = ev["start_ms"].to_numpy(float)
            en = ev["end_ms"].to_numpy(float)
            gaps = st[1:] - en[:-1]
            self.gaps = gaps[~np.isnan(gaps)]
        else:
            self.gaps = np.array([])
        if self.n_events:
            self.t0, self.t1 = float(ev["start_ms"].min()), float(ev["end_ms"].max())
        else:
            self.t0 = self.t1 = NAN
        self.fix = ev[ev["event_type"] == FIX]
        self.sac = ev[ev["event_type"] == SAC]
        xy = self.fix[["fix_x_mcs", "fix_y_mcs"]].to_numpy(float)
        ok = ~np.isnan(xy).any(axis=1)
        self.fxy = self.fix[ok]
        self.fx, self.fy = xy[ok, 0], xy[ok, 1]
        self.fdur = self.fxy["duration_ms"].to_numpy(float)
        self.n_trans = max(len(self.fx) - 1, 0)
        if self.n_trans:
            self.dx, self.dy, self.dist, self.cls = _transitions(self.fx, self.fy, self.geo, self.params)
        else:
            self.dx = self.dy = self.dist = np.array([])
            self.cls = np.array([], dtype=int)

    @property
    def w_text(self):
        return self.geo["text_right"] - self.geo["text_left"]


TASK_FUNCS: dict = {}
COMMON_FUNCS: dict = {}


def task_feature(fn):
    TASK_FUNCS[fn.__name__] = fn
    return fn


def common_feature(fn):
    COMMON_FUNCS[fn.__name__] = fn
    return fn


# ------------------------------------------------------------------ A/B. timing and fixation durations
@task_feature
def task_duration_s(c: TaskCtx):
    return (c.t1 - c.t0) / 1000 if c.n_events else NAN


@task_feature
def fix_count(c: TaskCtx):
    return float(len(c.fix)) if c.n_events else NAN


def _fdur(c):
    return c.fix["duration_ms"].dropna().to_numpy(float)


@task_feature
def fix_dur_mean(c):
    d = _fdur(c)
    return float(d.mean()) if len(d) >= _n(c, 10) else NAN


@task_feature
def fix_dur_cv(c):
    d = _fdur(c)
    return _sd_over_mean(d) if len(d) >= _n(c, 10) else NAN


@task_feature
def fix_dur_skew(c):
    d = _fdur(c)
    return float(skew(d, bias=False)) if len(d) >= _n(c, 20) else NAN


@task_feature
def fix_short_prop(c):
    d = _fdur(c)
    return float((d < 150).sum() / len(d)) if len(d) >= _n(c, 10) else NAN


@task_feature
def fix_long_prop(c):
    d = _fdur(c)
    return float((d >= 500).sum() / len(d)) if len(d) >= _n(c, 10) else NAN


# ------------------------------------------------------------------ C. saccades
def _sacc_amp(c):
    s = c.sac[c.sac["amplitude_deg"].notna()]
    return s["amplitude_deg"].to_numpy(float), s["duration_ms"].to_numpy(float)


@task_feature
def sacc_amp_mean(c):
    a, _ = _sacc_amp(c)
    return float(a.mean()) if len(a) >= _n(c, 10) else NAN


@task_feature
def sacc_small_prop(c):
    a, _ = _sacc_amp(c)
    return float((a < 1.0).sum() / len(a)) if len(a) >= _n(c, 10) else NAN


def _sdur(c):
    return c.sac["duration_ms"].dropna().to_numpy(float)


@task_feature
def sacc_dur_mean(c):
    d = _sdur(c)
    return float(d.mean()) if len(d) >= _n(c, 10) else NAN


@task_feature
def sacc_dur_cv(c):
    d = _sdur(c)
    return _sd_over_mean(d) if len(d) >= _n(c, 10) else NAN


@task_feature
def sacc_vel_mean(c):
    a, d = _sacc_amp(c)
    ok = d > 0
    a, d = a[ok], d[ok]
    return float(np.mean(a / (d / 1000))) if len(a) >= _n(c, 10) else NAN


# ------------------------------------------------------------------ D. line structure
def _prop(c, code):
    if c.n_trans < _n(c, 9):
        return NAN
    den = c.n_trans - int((c.cls == RS).sum())
    return float((c.cls == code).sum() / den) if den > 0 else NAN


@task_feature
def rs_count(c):
    return float((c.cls == RS).sum()) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def regression_prop(c):
    return _prop(c, REG)


@task_feature
def refix_prop(c):
    return _prop(c, REFIX)


@task_feature
def ilr_prop(c):
    return _prop(c, ILR)


@task_feature
def prog_amp_px(c):
    m = c.cls == PROG
    return float(c.dx[m].mean()) if m.sum() >= _n(c, 5) else NAN


@task_feature
def reg_amp_px(c):
    m = c.cls == REG
    return float((-c.dx[m]).mean()) if m.sum() >= _n(c, 3) else NAN


@task_feature
def line_dev(c):
    m = c.cls == PROG
    return float((np.abs(c.dy[m]) / c.geo["line_spacing"]).mean()) if m.sum() >= _n(c, 5) else NAN


def _rs_idx(c):
    return np.flatnonzero(c.cls == RS)   # 0-based transition index k -> F_k .. F_{k+1}


@task_feature
def rs_landing_x(c):
    k = _rs_idx(c)
    if len(k) < 2:
        return NAN
    return float(((c.fx[k + 1] - c.geo["text_left"]) / c.w_text).mean())


@task_feature
def rs_launch_x(c):
    k = _rs_idx(c)
    if len(k) < 2:
        return NAN
    return float(((c.geo["text_right"] - c.fx[k]) / c.w_text).mean())


@task_feature
def rs_corrective_prop(c):
    k = _rs_idx(c)
    k = k[k + 1 < c.n_trans]          # return sweeps that have a following transition
    if len(k) < 2:
        return NAN
    nxt = k + 1
    return float(((c.dx[nxt] < 0) & (c.cls[nxt] != RS)).sum() / len(k))


@task_feature
def rs_landing_fixdur(c):
    k = _rs_idx(c)
    if len(k) < 2:
        return NAN
    d = c.fdur[k + 1]
    d = d[~np.isnan(d)]               # landings with NaN duration are dropped before min_events
    return float(d.mean()) if len(d) >= 2 else NAN


@task_feature
def fix_per_line_median(c):
    k = _rs_idx(c)
    if len(k) < 2:
        return NAN
    return float(np.median(np.diff(k)))


# ------------------------------------------------------------------ E. scanpath
@task_feature
def scanpath_norm(c):
    return float(c.dist.sum() / c.w_text) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def spatial_entropy(c):
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    li, ci = _grid_cells(c.fx, c.fy, c.geo)
    _, counts = np.unique(li * 8 + ci, return_counts=True)
    p = counts / n
    n_lines = len(c.geo["line_y"])
    return float(-(p * np.log2(p)).sum() / math.log2(n_lines * 8))


@task_feature
def dir_entropy(c):
    if c.n_trans < _n(c, 9):
        return NAN
    ang = np.degrees(np.arctan2(c.dy, c.dx)) % 360
    sector = np.floor(ang / 45).astype(int) % 8      # %8 guards a float result of exactly 360.0
    _, counts = np.unique(sector, return_counts=True)
    p = counts / counts.sum()
    return float(-(p * np.log2(p)).sum() / 3)


@task_feature
def revisit_prop(c):
    # visit = maximal run of consecutive fixations in the same grid cell; revisit = visit whose
    # cell appeared in any earlier visit.
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    li, ci = _grid_cells(c.fx, c.fy, c.geo)
    cell = li * 8 + ci
    visits = [cell[0]] + [cell[i] for i in range(1, n) if cell[i] != cell[i - 1]]
    seen, rev = set(), 0
    for v in visits:
        rev += v in seen
        seen.add(v)
    return float(rev / len(visits)) if visits else NAN


# ------------------------------------------------------------------ F. pupil
def _task_pupil(c, need_time=False):
    if "event_pupil" not in c.fix:
        return np.array([]), np.array([])
    p = c.fix["event_pupil"].to_numpy(float)
    t = (c.fix["start_ms"].to_numpy(float) - c.t0) / 1000
    ok = ~np.isnan(p)
    if need_time:                        # joint mask: pupil and time must both be present (pupil_slope)
        ok &= ~np.isnan(t)
    return p[ok], t[ok]


@task_feature
def pupil_rel(c):
    p, _ = _task_pupil(c)
    if len(p) < _n(c, 10) or not np.isfinite(c.session_pupil_median) or c.session_pupil_median == 0:
        return NAN
    return float(np.median(p) / c.session_pupil_median)


@task_feature
def pupil_cv(c):
    p, _ = _task_pupil(c)
    return _sd_over_mean(p) if len(p) >= _n(c, 10) else NAN


@task_feature
def pupil_slope(c):
    p, t = _task_pupil(c, need_time=True)
    if len(p) < _n(c, 10) or np.ptp(t) == 0 or not np.isfinite(c.session_pupil_median) or c.session_pupil_median == 0:
        return NAN
    slope = np.polyfit(t, p, 1)[0]
    return float(slope / c.session_pupil_median * 100)


# ------------------------------------------------------------------ G. BEGAD_Working families (49)
# Appended after the original 31 task families; existing formulas above are unchanged.
def _valid_fix(c):
    """Fixations with both fix_x_mcs and fix_y_mcs non-NaN (c.fx, c.fy, c.fdur)."""
    return c.fx, c.fy


def _fix_amp_vals(c):
    """saccadic_amplitude (incoming saccade) on fixation rows, non-NaN."""
    return c.fix["saccadic_amplitude"].dropna().to_numpy(float)


def _span_ms(c):
    """Retained timestamp span: max event-end sample - min event-start sample (t1_ms - t0_ms)."""
    return c.t1 - c.t0 if c.n_events else NAN


def _norm_cells(c):
    """3x3 equal bins of x/media_w and y/media_h: cell = cx*3 + cy, floor(3*u) clipped 0..2."""
    cx = np.clip(np.floor(c.fx / c.geo["media_w"] * 3), 0, 2).astype(int)
    cy = np.clip(np.floor(c.fy / c.geo["media_h"] * 3), 0, 2).astype(int)
    return cx * 3 + cy


@task_feature
def saccade_count(c):
    return float(len(c.sac)) if c.n_events else NAN


@task_feature
def fixation_onset_latency_ms(c):
    st = c.fix["start_ms"].dropna()
    return float(st.min() - c.t0) if len(st) else NAN


def _first_last_fix(c):
    d = c.fix[c.fix["start_ms"].notna()]
    return d


@task_feature
def fixation_first_duration_ms(c):
    d = _first_last_fix(c)
    return _f(d["duration_ms"].iloc[0]) if len(d) else NAN


@task_feature
def fixation_last_duration_ms(c):
    d = _first_last_fix(c)
    return _f(d["duration_ms"].iloc[-1]) if len(d) else NAN


@task_feature
def fixation_duration_min(c):
    d = _fdur(c)
    return float(d.min()) if len(d) else NAN


@task_feature
def fixation_x_iqr_norm(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    x = c.fx / c.geo["media_w"]
    return float(np.quantile(x, 0.75) - np.quantile(x, 0.25))


@task_feature
def fixation_centroid_distance_from_center_frac_diag(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    w, h = c.geo["media_w"], c.geo["media_h"]
    dx, dy = float(c.fx.mean()) - w / 2, float(c.fy.mean()) - h / 2
    return float(math.hypot(dx, dy) / math.hypot(w, h))


@task_feature
def fixation_grid_occupancy_ratio(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    return float(len(np.unique(_norm_cells(c))) / 9)


@task_feature
def fixation_xy_correlation(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    x, y = c.fx / c.geo["media_w"], c.fy / c.geo["media_h"]
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        return NAN
    r = float(np.corrcoef(x, y)[0, 1])
    return r if np.isfinite(r) else NAN


@task_feature
def pre_fixation_saccade_amplitude_p10_deg(c):
    a = _fix_amp_vals(c)
    return float(np.percentile(a, 10)) if len(a) >= _n(c, 10) else NAN


@task_feature
def pre_fixation_saccade_amplitude_p90_deg(c):
    a = _fix_amp_vals(c)
    return float(np.percentile(a, 90)) if len(a) >= _n(c, 10) else NAN


@task_feature
def pre_fixation_saccade_amplitude_trend_rho(c):
    a = _fix_amp_vals(c)
    if len(a) < _n(c, 10) or np.ptp(a) == 0:
        return NAN
    return _spearman(np.arange(1, len(a) + 1, dtype=float), a)


@task_feature
def fixation_transition_amplitude_median_px(c):
    return float(np.median(c.dist)) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def fixation_transition_amplitude_p90_px(c):
    return float(np.percentile(c.dist, 90)) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def fixation_transition_amplitude_p10_px(c):
    return float(np.percentile(c.dist, 10)) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def fixation_transition_dx_sd_px(c):
    return float(np.std(c.dx, ddof=1)) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def fixation_transition_amplitude_trend_rho(c):
    if c.n_trans < _n(c, 9) or np.ptp(c.dist) == 0:
        return NAN
    return _spearman(np.arange(1, c.n_trans + 1, dtype=float), c.dist)


@task_feature
def fixation_transition_dy_mean_px(c):
    return float(c.dy.mean()) if c.n_trans >= _n(c, 9) else NAN


@task_feature
def fixation_transition_speed_mean_px_s(c):
    # Legacy parity uses the duration-based event end, not the retained last-sample end_ms:
    # g = start(F_{i+1}) - (start(F_i) + duration(F_i)). Reverse-engineered and verified exactly
    # against BEGAD_Working features.csv for all 205 old sessions of tasks 1/3/4/5/7/9.
    # The 9-transition minimum is applied AFTER filtering positive gaps.
    st = c.fxy["start_ms"].to_numpy(float)
    dur = c.fxy["duration_ms"].to_numpy(float)
    if len(st) < 2:
        return NAN
    g = st[1:] - (st[:-1] + dur[:-1])
    m = g > 0
    if m.sum() < _n(c, 9):
        return NAN
    return float(np.mean(c.dist[m] / (g[m] / 1000)))


@task_feature
def fixation_grid_transition_conditional_entropy_bits(c):
    if c.n_trans < _n(c, 9):
        return NAN
    cells = _norm_cells(c)
    cur, nxt = cells[:-1], cells[1:]
    n = len(cur)
    h = 0.0
    for cell in np.unique(cur):
        m = cur == cell
        p_c = m.sum() / n
        _, counts = np.unique(nxt[m], return_counts=True)
        p_next = counts / m.sum()
        h -= p_c * float(np.sum(p_next * np.log2(p_next)))
    return float(h)


@task_feature
def scanpath_path_area_norm(c):
    if c.n_trans < _n(c, 9):
        return NAN
    x = c.fx / c.geo["media_w"]
    y = c.fy / c.geo["media_h"]
    i = np.arange(len(x))
    j = (i + 1) % len(x)
    return float(abs(0.5 * np.sum(x[i] * y[j] - x[j] * y[i])))


@task_feature
def pupil_skewness(c):
    # Legacy used the full retained row sequence (start and end samples of every Fixation and Saccade
    # event), with the per-row two-eye value and population moments. See _retained_rows.
    p = _retained_rows(c)["pupil"]
    p = p[~np.isnan(p)]
    if len(p) < _n(c, 10):
        return NAN
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # constant pupil: scipy returns NaN
        return float(skew(p, bias=True))


def _event_pupil_timestamp_first(sub: pd.DataFrame) -> np.ndarray:
    """Legacy per-event pupil: mean valid eyes at each retained timestamp (start, then end),
    then mean of the non-NaN timestamp values. Local to pupil_fixation_minus_saccade_mm; the shared
    add_pupil_columns/event_pupil helper (and the existing 205 columns) is deliberately unchanged."""
    ts_vals = []
    for pre in ("start", "end"):
        left = sub[f"{pre}_pupil_left"].to_numpy(float)
        right = sub[f"{pre}_pupil_right"].to_numpy(float)
        vl = sub[f"{pre}_validity_left"].to_numpy(float)
        vr = sub[f"{pre}_validity_right"].to_numpy(float)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            ts_vals.append(np.nanmean(np.vstack([
                np.where((left > 0) & (vl <= 1), left, np.nan),
                np.where((right > 0) & (vr <= 1), right, np.nan),
            ]), axis=0))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ev = np.nanmean(np.vstack(ts_vals), axis=0)
    return ev[~np.isnan(ev)]


@task_feature
def pupil_fixation_minus_saccade_mm(c):
    f = _event_pupil_timestamp_first(c.fix)
    s = _event_pupil_timestamp_first(c.sac)
    if len(f) < _n(c, 10) or len(s) < _n(c, 10):
        return NAN
    return float(f.mean() - s.mean())


@task_feature
def fixation_y_span(c):
    return float(np.ptp(c.fy)) if len(c.fy) >= _n(c, 10) else NAN


@task_feature
def fixation_count_top_half(c):
    if len(c.fx) == 0:
        return NAN
    return float((c.fy < c.geo["media_h"] / 2).sum())


@task_feature
def fixation_count_left_half(c):
    if len(c.fx) == 0:
        return NAN
    return float((c.fx < c.geo["media_w"] / 2).sum())


@task_feature
def fixation_count_right_half(c):
    if len(c.fx) == 0:
        return NAN
    return float((c.fx >= c.geo["media_w"] / 2).sum())


@task_feature
def std_fixation_gap(c):
    # All fixations with non-NaN start_ms (valid coordinates not required), in task order.
    st = c.fix["start_ms"].dropna().to_numpy(float)
    if len(st) < _n(c, 10):
        return NAN
    return float(np.std(np.diff(st), ddof=1))


@task_feature
def fixation_nn_mean_distance(c):
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    d = np.hypot(c.fx[:, None] - c.fx[None, :], c.fy[:, None] - c.fy[None, :])
    np.fill_diagonal(d, np.inf)
    return float(d.min(axis=1).mean())


@task_feature
def saccade_amplitude_median(c):
    # Legacy uses the incoming saccadic_amplitude on Fixation rows, not amplitude_deg on Saccade rows.
    a = _fix_amp_vals(c)
    return float(np.median(a)) if len(a) >= _n(c, 10) else NAN


@task_feature
def large_saccade_proportion(c):
    a = _fix_amp_vals(c)
    return float((a > 10.0).sum() / len(a)) if len(a) >= _n(c, 10) else NAN


@task_feature
def saccade_amplitude_total_per_min(c):
    a = _fix_amp_vals(c)
    if len(a) < _n(c, 10) or not c.n_events:
        return NAN
    minutes = _span_ms(c) / 60000
    return float(a.sum() / minutes) if minutes > 0 else NAN


@task_feature
def fixation_to_saccade_time_ratio(c):
    fd = c.fix["duration_ms"].dropna().to_numpy(float)
    sd = c.sac["duration_ms"].dropna().to_numpy(float)
    if len(fd) < _n(c, 10) or len(sd) < _n(c, 10):
        return NAN
    sacc_time = float(sd.sum())
    return float(fd.sum() / sacc_time) if sacc_time != 0 else NAN


@task_feature
def saccade_time_proportion(c):
    sd = c.sac["duration_ms"].dropna().to_numpy(float)
    if len(sd) < _n(c, 10) or not c.n_events:
        return NAN
    span = _span_ms(c)
    return float(sd.sum() / span) if span > 0 else NAN


def _retained_rows(c):
    """Rebuild the legacy two-row-per-event retained sequence.

    Legacy BEGAD_Working gaze/pupil features used the retained sample rows: the start sample and
    the end sample of every Fixation and Saccade event, sorted by timestamp. New preprocessed files
    carry one row per event, so the start and end samples are interleaved here; equal timestamps are
    collapsed keeping the first row (legacy rows are unique by timestamp). Empty arrays are returned
    for a task with no events. Deviation: task-boundary assignment can differ by one event from the
    legacy files.
    """
    cache = getattr(c, "_retained_cache", None)
    if cache is not None:
        return cache
    ev = c.ev

    def both(start_col, end_col):
        out = np.empty(2 * len(ev), float)
        out[0::2] = ev[start_col].to_numpy(float)
        out[1::2] = ev[end_col].to_numpy(float)
        return out

    ts = both("start_ms", "end_ms")
    x = both("start_gaze_point_x_adcs_px", "end_gaze_point_x_adcs_px")
    y = both("start_gaze_point_y_adcs_px", "end_gaze_point_y_adcs_px")
    pl, pr = both("start_pupil_left", "end_pupil_left"), both("start_pupil_right", "end_pupil_right")
    vl, vr = both("start_validity_left", "end_validity_left"), both("start_validity_right", "end_validity_right")
    order = np.argsort(ts, kind="stable")
    ts, x, y, pl, pr, vl, vr = (a[order] for a in (ts, x, y, pl, pr, vl, vr))
    keep = np.ones(len(ts), dtype=bool)
    keep[1:] = ts[1:] != ts[:-1]                 # unique retained timestamps, keep first
    ts, x, y, pl, pr, vl, vr = (a[keep] for a in (ts, x, y, pl, pr, vl, vr))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        eye_l = np.where((pl > 0) & (vl <= 1), pl, np.nan)
        eye_r = np.where((pr > 0) & (vr <= 1), pr, np.nan)
        pupil = np.nanmean(np.vstack([eye_l, eye_r]), axis=0)
    cache = {"x": x, "y": y, "pupil": pupil}
    c._retained_cache = cache
    return cache


@task_feature
def gaze_path_length(c):
    r = _retained_rows(c)
    ok = ~(np.isnan(r["x"]) | np.isnan(r["y"]))
    x, y = r["x"][ok], r["y"][ok]
    if len(x) < _n(c, 10):
        return NAN
    return float(np.hypot(np.diff(x), np.diff(y)).sum())


@task_feature
def gaze_point_std_x(c):
    x = _retained_rows(c)["x"]
    x = x[~np.isnan(x)]
    return float(np.std(x, ddof=1)) if len(x) >= _n(c, 10) else NAN


@task_feature
def gaze_cog_shift_x(c):
    x = _retained_rows(c)["x"]
    x = x[~np.isnan(x)]
    n = len(x)
    if n < _n(c, 10):
        return NAN
    h = n // 2
    return float(x[h:].mean() - x[:h].mean())      # second half includes the middle row when n is odd


@task_feature
def gaze_centroid_y(c):
    y = _retained_rows(c)["y"]
    y = y[~np.isnan(y)]
    return float(y.mean()) if len(y) >= _n(c, 10) else NAN


@task_feature
def gaze_quadrant_prop_bottom_left(c):
    # Leakage-safe replacement of the old globally pooled ADCS box: the box is taken per event.
    # Eligible rows must be inside their media box and the media box must have positive dimensions.
    x = c.ev["start_gaze_point_x_adcs_px"].to_numpy(float)
    y = c.ev["start_gaze_point_y_adcs_px"].to_numpy(float)
    mx = c.ev["start_media_pos_x_adcs_px"].to_numpy(float)
    my = c.ev["start_media_pos_y_adcs_px"].to_numpy(float)
    mw = c.ev["start_media_width"].to_numpy(float)
    mh = c.ev["start_media_height"].to_numpy(float)
    ok = ~(np.isnan(x) | np.isnan(y) | np.isnan(mx) | np.isnan(my) | np.isnan(mw) | np.isnan(mh))
    ok &= (mw > 0) & (mh > 0)
    ok &= (x >= mx) & (x <= mx + mw) & (y >= my) & (y <= my + mh)
    if ok.sum() < _n(c, 10):
        return NAN
    mid_x = mx[ok] + mw[ok] / 2
    mid_y = my[ok] + mh[ok] / 2
    return float(((x[ok] < mid_x) & (y[ok] >= mid_y)).mean())


@task_feature
def fixation_point_mean_y(c):
    return float(c.fy.mean()) if len(c.fy) >= _n(c, 10) else NAN


@task_feature
def fixation_aspect_ratio(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    y_span = float(np.ptp(c.fy))
    return float(np.ptp(c.fx) / y_span) if y_span != 0 else NAN


@task_feature
def reading_return_sweep_amplitude_mean(c):
    # Reverse-engineered from BEGAD_Working: band_i = floor(fix_y_mcs / 40); return when band
    # decreases; mean incoming saccadic_amplitude (drop NaN), min 2 returns. Matches features.csv
    # exactly on tasks 7 and 9 (all 205 sessions).
    y = c.fix["fix_y_mcs"].to_numpy(float)
    amp = c.fix["saccadic_amplitude"].to_numpy(float)
    ok = ~np.isnan(y)
    y, amp = y[ok], amp[ok]
    if len(y) < 2:
        return NAN
    band = np.floor(y / 40)
    vals = amp[1:][band[1:] < band[:-1]]
    vals = vals[~np.isnan(vals)]
    return float(vals.mean()) if len(vals) >= 2 else NAN


@task_feature
def fixation_x_progression_slope(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    return float(np.polyfit(np.arange(len(c.fx), dtype=float), c.fx, 1)[0])


@task_feature
def fixation_prop_top_third(c):
    if len(c.fy) < _n(c, 10):
        return NAN
    return float((c.fy < c.geo["media_h"] / 3).mean())


@task_feature
def fixation_prop_bottom_third(c):
    if len(c.fy) < _n(c, 10):
        return NAN
    return float((c.fy >= 2 * c.geo["media_h"] / 3).mean())


@task_feature
def kd_downward_line_vertical_displacement_mean_norm(c):
    h = c.geo["media_h"]
    m = c.dy > 0.10 * h
    return float(c.dy[m].mean() / h) if m.sum() >= 1 else NAN


@task_feature
def kd_upward_line_vertical_displacement_mean_norm(c):
    h = c.geo["media_h"]
    m = c.dy < -0.10 * h
    return float((-c.dy[m]).mean() / h) if m.sum() >= 1 else NAN


def _kd_quadrants(c, fx=None, fy=None):
    fx = c.fx if fx is None else fx
    fy = c.fy if fy is None else fy
    qx = (fx >= c.geo["media_w"] / 2).astype(int)
    qy = (fy >= c.geo["media_h"] / 2).astype(int)
    return qx * 2 + qy


@task_feature
def kd_quadrant_transition_count(c):
    if c.n_trans < _n(c, 9):
        return NAN
    q = _kd_quadrants(c)
    return float((np.diff(q) != 0).sum())


@task_feature
def kd_quadrant_duration_std(c):
    # Minimum counts duration-valid fixations AFTER dropping missing durations (and valid coordinates).
    dur_ok = ~np.isnan(c.fdur)
    if dur_ok.sum() < _n(c, 10):
        return NAN
    fx, fy, dur = c.fx[dur_ok], c.fy[dur_ok], c.fdur[dur_ok]
    q = _kd_quadrants(c, fx, fy)
    means = [float(dur[q == qv].mean()) for qv in np.unique(q) if len(dur[q == qv])]
    return float(np.std(means, ddof=1)) if len(means) >= 2 else NAN


# ------------------------------------------------------------------ 99 new families (2026-12-03)
# All helper code is deliberately kept in this module: features.py is the single implementation
# entry point (no auxiliary modules). The catalogue is .agent-army/notes/new_feature_families_100.md.
# Event-level inputs only; no RNG; deterministic tie-breaking as documented in the YAML.

def _nan_sd(a):
    a = np.asarray(a, float)
    return float(np.std(a, ddof=1)) if a.size >= 2 else NAN


def _kurtosis(values):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # constant sample -> scipy NaN
        v = float(kurtosis(np.asarray(values, float), fisher=True, bias=False))
    return v if np.isfinite(v) else NAN


def _hist_entropy(values, bin_width, offset=None, fixed_bins=None):
    """Normalised histogram entropy of the non-NaN values.

    fixed_bins=None: b = floor((v-offset)/width), B = max(b)+1 (family-specific support).
    fixed_bins=M:    b = floor((v-offset)/width), clipped to 0..M-1 (last bin is the overflow bin).
    Returns NaN for <2 non-empty bins and for an empty input; 0 log 0 = 0.
    """
    v = np.asarray(values, float)
    v = v[~np.isnan(v)]
    if v.size == 0:
        return NAN
    off = 0.0 if offset is None else float(offset)
    b = np.floor((v - off) / float(bin_width)).astype(int)
    if fixed_bins is None:
        B = int(b.max()) + 1
    else:
        B = int(fixed_bins)
        b = np.clip(b, 0, B - 1)
    counts = np.bincount(b, minlength=B)
    # Catalogue section 2: a one-bin distribution returns NaN for normalised entropy. The
    # variable-bin entries write "B = max(b)+1; NaN if B<2", which is not the number of occupied
    # bins; the stated intent ("all values in one bin") is applied here while B=max(b)+1 is kept
    # as the normaliser (flagged in the engineer note).
    if np.count_nonzero(counts) < 2:
        return NAN
    p = counts[counts > 0] / v.size
    return float(-(p * np.log2(p)).sum() / math.log2(B))


def _sampen(x, m=2, r_factor=0.2):
    """Sample entropy, catalogue A6/C3/D12 definition.

    The same extendable starts 0..N-m-1 are used for both template lengths so A is a subset of B;
    overlapping templates are counted and self-matches excluded. SampEn = -ln(A/B).
    """
    x = np.asarray(x, float)
    n = x.size
    if n < m + 1 or n < 2:
        return NAN
    sd = float(np.std(x, ddof=1))
    if not np.isfinite(sd) or sd == 0:
        return NAN
    r = r_factor * sd
    starts = np.arange(n - m)
    if starts.size < 2:
        return NAN
    b = a = 0
    for ii in range(starts.size):
        i = starts[ii]
        for jj in range(ii + 1, starts.size):
            j = starts[jj]
            if np.max(np.abs(x[i:i + m] - x[j:j + m])) <= r:
                b += 1
                if np.max(np.abs(x[i:i + m + 1] - x[j:j + m + 1])) <= r:
                    a += 1
    if b == 0 or a == 0:
        return NAN
    return float(-math.log(a / b))


def _dfa_alpha(x, minimum=50):
    """Detrended fluctuation analysis with integer log-spaced boxes 4..floor(N/4)."""
    x = np.asarray(x, float)
    n = x.size
    if n < minimum:
        return NAN
    max_box = n // 4
    if max_box < 4:
        return NAN
    sizes = np.unique(np.round(np.geomspace(4, max_box, 8)).astype(int))
    sizes = sizes[(sizes >= 4) & (sizes <= max_box)]
    logs = []
    for s in sizes:
        nbox = n // s
        if nbox < 1:
            continue
        mses = []
        t = np.arange(s, dtype=float)
        y = np.cumsum(x - x.mean())
        for b in range(nbox):
            seg = y[b * s:(b + 1) * s]
            coef = np.polyfit(t, seg, 1)
            resid = seg - np.polyval(coef, t)
            mses.append(float(np.mean(resid ** 2)))   # residual MSE, denominator = box size
        f = math.sqrt(float(np.mean(mses))) if mses else NAN
        if np.isfinite(f) and f > 0:
            logs.append((float(s), f))
    if len(logs) < 4:
        return NAN
    arr = np.asarray(logs, float)
    return float(np.polyfit(np.log(arr[:, 0]), np.log(arr[:, 1]), 1)[0])


_PERM3 = {p: i for i, p in enumerate(
    ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)))}


def _permutation_entropy(x, m=3):
    """Bandt-Pompe permutation entropy, order m=3, ties broken by time (rankdata ordinal)."""
    x = np.asarray(x, float)
    n = x.size
    if n < m:
        return NAN
    counts = np.zeros(math.factorial(m), dtype=float)
    for k in range(n - m + 1):
        ranks = tuple(rankdata(x[k:k + m], method="ordinal").astype(int) - 1)
        counts[_PERM3[ranks]] += 1.0
    p = counts[counts > 0] / counts.sum()
    return float(-(p * np.log2(p)).sum() / math.log2(math.factorial(m)))


def _circ_stats(theta_rad):
    """Return (mean angle rad, circular SD rad, resultant length R), catalogue edge rules."""
    th = np.asarray(theta_rad, float)
    if th.size == 0:
        return NAN, NAN, NAN
    c, s = float(np.mean(np.cos(th))), float(np.mean(np.sin(th)))
    R = min(max(math.hypot(c, s), 0.0), 1.0)
    if R < 1e-12:
        return NAN, NAN, R
    mean = math.atan2(s, c) % (2 * math.pi)
    sd = math.sqrt(max(-2.0 * math.log(R), 0.0))
    return mean, sd, R


def _rqa(points, radius):
    """Upper-triangle recurrence runs: (determinism, laminarity, total recurrent points)."""
    p = np.asarray(points, float)
    n = p.shape[0]
    if n < 2:
        return NAN, NAN, 0
    d = np.hypot(p[:, None, 0] - p[None, :, 0], p[:, None, 1] - p[None, :, 1])
    R = np.zeros((n, n), dtype=bool)
    iu = np.triu_indices(n, 1)
    R[iu] = d[iu] <= radius
    total = int(R.sum())
    det = 0
    for delta in range(1, n):                 # each recurrent point: one unique diagonal run
        i = 0
        while i < n - delta:
            if R[i, i + delta]:
                j = i
                while j < n - delta and R[j, j + delta]:
                    j += 1
                if j - i >= 2:
                    det += j - i
                i = j
            else:
                i += 1
    lam = 0
    for col in range(1, n):                   # each recurrent point: one unique vertical run
        i = 0
        while i < col:
            if R[i, col]:
                j = i
                while j < col and R[j, col]:
                    j += 1
                if j - i >= 2:
                    lam += j - i
                i = j
            else:
                i += 1
    return (det / total if total else NAN), (lam / total if total else NAN), total


def _ellipse(x, y):
    """Population covariance eigen-descriptors (eccentricity, axial orientation in degrees)."""
    cov = np.cov(np.vstack([x, y]), bias=True)
    vx, vy, cxy = float(cov[0, 0]), float(cov[1, 1]), float(cov[0, 1])
    disc = math.sqrt(max((vx - vy) ** 2 + 4.0 * cxy * cxy, 0.0))
    lmax, lmin = (vx + vy + disc) / 2.0, (vx + vy - disc) / 2.0
    lmax_c, lmin_c = max(lmax, 0.0), max(lmin, 0.0)
    if lmax_c <= 0.0 or (lmax_c < 1e-12 and lmin_c < 1e-12):
        ecc = NAN
    else:
        ecc = math.sqrt(max(1.0 - lmin_c / lmax_c, 0.0))
    if abs(lmax - lmin) < 1e-12:              # isotropic covariance: orientation undefined
        ang = NAN
    else:
        ang = math.degrees(0.5 * math.atan2(2.0 * cxy, vx - vy)) % 180.0
    return ecc, ang


def _nearest_line(y, line_y):
    return np.argmin(np.abs(np.asarray(y, float)[:, None] - np.asarray(line_y, float)[None, :]), axis=1)


def _robust_segmentation(fx, fy, dur, geo, params, title_index=None):
    """Robust line/row visits, catalogue section 2.

    Steps: nearest-line assignment (ties lower index), optional title exclusion, iterative merging
    of adjacent runs (|median y difference| < 0.5 line spacing and separating transition not RS/ILR;
    merged run assigned to the line with the larger fixation overlap, ties lower index), then
    rejection of runs with <2 fixations or <100 ms dwell. Rejected fixations are dropped and are
    not reassigned. Transitions used for merging are recomputed on the retained eligible sequence
    (title fixations removed) so a title run can never be merged into the first body line.
    """
    fx = np.asarray(fx, float)
    fy = np.asarray(fy, float)
    dur = np.asarray(dur, float)
    assign = _nearest_line(fy, geo["line_y"]) if fy.size else np.array([], dtype=int)
    keep = np.ones(fy.size, dtype=bool)
    if title_index is not None:
        keep = assign != int(title_index)
    x, y, d, assign = fx[keep], fy[keep], dur[keep], assign[keep]
    n = x.size
    if n == 0:
        return {"x": x, "y": y, "dur": d, "assign": assign, "visits": []}
    if n >= 2:
        _, _, _, cls = _transitions(x, y, geo, params)
    else:
        cls = np.array([], dtype=int)
    runs = [[int(assign[0]), 0, 0]]
    for i in range(1, n):
        if assign[i] == runs[-1][0]:
            runs[-1][2] = i
        else:
            runs.append([int(assign[i]), i, i])
    spacing = float(geo["line_spacing"])
    changed = True
    while changed:
        changed = False
        for r in range(len(runs) - 1):
            a, b = runs[r], runs[r + 1]
            sep = a[2]                                  # transition a.end -> b.start
            if sep < len(cls) and cls[sep] in (ILR, RS):
                continue
            ma = float(np.median(y[a[1]:a[2] + 1]))
            mb = float(np.median(y[b[1]:b[2] + 1]))
            if abs(mb - ma) < 0.5 * spacing:
                seg_assign = assign[a[1]:b[2] + 1]
                ca, cb = int((seg_assign == a[0]).sum()), int((seg_assign == b[0]).sum())
                if ca > cb:
                    line = a[0]
                elif cb > ca:
                    line = b[0]
                else:
                    line = min(a[0], b[0])
                runs[r:r + 2] = [[line, a[1], b[2]]]
                changed = True
                break
    visits = []
    for line, s, e in runs:
        nfix = e - s + 1
        dd = d[s:e + 1]
        dwell = float(np.nansum(dd)) if np.isfinite(dd).any() else 0.0
        if nfix >= 2 and dwell >= 100.0:
            visits.append({"line": int(line), "start": int(s), "end": int(e), "n": int(nfix)})
    return {"x": x, "y": y, "dur": d, "assign": assign, "visits": visits}


def _naive_visits(fx, fy, geo, title_index=None):
    """Naive nearest-line maximal runs (validation comparison only; never a production feature)."""
    fx, fy = np.asarray(fx, float), np.asarray(fy, float)
    assign = _nearest_line(fy, geo["line_y"]) if fy.size else np.array([], dtype=int)
    keep = np.ones(fy.size, dtype=bool)
    if title_index is not None:
        keep = assign != int(title_index)
    assign = assign[keep]
    if assign.size == 0:
        return []
    out = [{"line": int(assign[0]), "n": 1}]
    for v in assign[1:]:
        if int(v) == out[-1]["line"]:
            out[-1]["n"] += 1
        else:
            out.append({"line": int(v), "n": 1})
    return out


def _seg_sequence(seg):
    """Accepted visit fixations in task order -> (x, y, dur, line)."""
    xs, ys, ds, ls = [], [], [], []
    for v in seg["visits"]:
        sl = slice(v["start"], v["end"] + 1)
        xs.append(seg["x"][sl])
        ys.append(seg["y"][sl])
        ds.append(seg["dur"][sl])
        ls.append(np.full(v["n"], v["line"], dtype=int))
    if not xs:
        e = np.array([], dtype=float)
        return e, e, e, np.array([], dtype=int)
    return (np.concatenate(xs), np.concatenate(ys), np.concatenate(ds), np.concatenate(ls))


def _seg_visits(c, reading):
    title = 0 if (reading and c.task == "lukeminen_harj") else None
    return _robust_segmentation(c.fx, c.fy, c.fdur, c.geo, c.params, title)


def _line_visits(seg):
    """Ordered per-line list of visit fixation counts."""
    out = {}
    for v in seg["visits"]:
        out.setdefault(v["line"], []).append(v["n"])
    return out


def _dwell_per_line(seg):
    """Sum of duration-valid fixation durations per visited line (accepted fixations only)."""
    x, y, d, line = _seg_sequence(seg)
    out = {}
    for li in np.unique(line):
        dd = d[line == li]
        dd = dd[~np.isnan(dd)]
        if dd.size:
            out[int(li)] = float(dd.sum())
    return out


def _final_body_line(c, reading):
    return len(c.geo["line_y"]) - 1


# ---------------------------------------------------------------- A. fixation timing / distribution
@task_feature
def fix_dur_kurtosis(c):
    d = _fdur(c)
    return _kurtosis(d) if len(d) >= _n(c, 20) else NAN


@task_feature
def fix_dur_entropy(c):
    d = _fdur(c)
    return _hist_entropy(d, 50.0) if len(d) >= _n(c, 10) else NAN


@task_feature
def fix_dur_trend_rho(c):
    d = _fdur(c)
    if len(d) < _n(c, 10) or np.ptp(d) == 0:
        return NAN
    return _spearman(np.arange(1, len(d) + 1, dtype=float), d)


@task_feature
def fix_dur_first_last_ratio(c):
    d = _fdur(c)
    n = len(d)
    if n < _n(c, 10):
        return NAN
    w = max(1, int(math.floor(0.25 * n)))
    den = float(d[-w:].mean())
    return float(d[:w].mean() / den) if den != 0 else NAN


@task_feature
def fix_dur_lag2_rho(c):
    d = _fdur(c)
    if len(d) < _n(c, 20):
        return NAN
    a, b = d[:-2], d[2:]
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < _n(c, 18) or np.ptp(a[ok]) == 0 or np.ptp(b[ok]) == 0:
        return NAN
    return _spearman(a[ok], b[ok])


@task_feature
def fix_dur_sample_entropy(c):
    d = _fdur(c)
    return _sampen(d) if len(d) >= _n(c, 20) else NAN


@task_feature
def fix_dur_dfa_alpha(c):
    return _dfa_alpha(_fdur(c))


@task_feature
def fix_dur_permutation_entropy(c):
    d = _fdur(c)
    return _permutation_entropy(d) if len(d) >= _n(c, 20) else NAN


@task_feature
def fix_dur_alternation_rate(c):
    d = _fdur(c)
    if len(d) < _n(c, 20):
        return NAN
    s = np.sign(d - float(np.median(d)))
    elig = (s[:-1] != 0) & (s[1:] != 0)
    if not elig.any():
        return NAN
    return float(((s[:-1] * s[1:]) < 0)[elig].sum() / elig.sum())


# ---------------------------------------------------------------- B. saccade kinematics
def _sacc_amp_series(c):
    return c.sac["amplitude_deg"].dropna().to_numpy(float)


def _sacc_dur(c):
    return c.sac["duration_ms"].dropna().to_numpy(float)


def _sacc_vel(c):
    s = c.sac
    a = s["amplitude_deg"].to_numpy(float)
    d = s["duration_ms"].to_numpy(float)
    ok = ~(np.isnan(a) | np.isnan(d)) & (a > 0) & (d >= 5)
    return a[ok] / (d[ok] / 1000.0)


def _sacc_vectors(c):
    s = c.sac
    x0 = s["start_gaze_point_x_adcs_px"].to_numpy(float)
    y0 = s["start_gaze_point_y_adcs_px"].to_numpy(float)
    x1 = s["end_gaze_point_x_adcs_px"].to_numpy(float)
    y1 = s["end_gaze_point_y_adcs_px"].to_numpy(float)
    ok = ~(np.isnan(x0) | np.isnan(y0) | np.isnan(x1) | np.isnan(y1))
    dx, dy = x1 - x0, y1 - y0
    norm = np.hypot(dx, dy)
    ok &= np.isfinite(dx) & np.isfinite(dy) & (norm > 0)
    return dx, dy, norm, ok


def _main_seq_task(c):
    """Within-task centred main-sequence fit -> (slope, intercept at median amplitude, residuals)."""
    s = c.sac
    a = s["amplitude_deg"].to_numpy(float)
    d = s["duration_ms"].to_numpy(float)
    ok = ~(np.isnan(a) | np.isnan(d)) & (a >= 1) & (a <= 20)
    if int(ok.sum()) < _n(c, 20):
        return NAN, NAN, np.array([])
    aa, dd = a[ok], d[ok]
    a0 = float(np.median(aa))
    centred = aa - a0
    if np.ptp(centred) == 0:
        return NAN, NAN, np.array([])
    slope, intercept = np.polyfit(centred, dd, 1)
    resid = dd - (intercept + slope * centred)
    return float(slope), float(intercept), resid


@task_feature
def sacc_amp_entropy(c):
    a = _sacc_amp_series(c)
    return _hist_entropy(a, 1.0, 0.0, fixed_bins=21) if len(a) >= _n(c, 10) else NAN


@task_feature
def sacc_amp_cv(c):
    a = _sacc_amp_series(c)
    return _sd_over_mean(a) if len(a) >= _n(c, 10) else NAN


@task_feature
def sacc_dur_skew(c):
    d = _sacc_dur(c)
    if len(d) < _n(c, 20):
        return NAN
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        v = float(skew(d, bias=False))
    return v if np.isfinite(v) else NAN


@task_feature
def sacc_vel_cv(c):
    v = _sacc_vel(c)
    return _sd_over_mean(v) if len(v) >= _n(c, 10) else NAN


@task_feature
def sacc_vel_p90(c):
    v = _sacc_vel(c)
    return float(np.percentile(v, 90)) if len(v) >= _n(c, 10) else NAN


@task_feature
def sacc_main_seq_residual_sd(c):
    _, _, r = _main_seq_task(c)
    return _nan_sd(r) if len(r) >= _n(c, 10) else NAN


@task_feature
def sacc_direction_circular_sd(c):
    dx, dy, _, ok = _sacc_vectors(c)
    if int(ok.sum()) < _n(c, 10):
        return NAN
    theta = np.arctan2(dy[ok], dx[ok])
    _, sd, _ = _circ_stats(theta)
    return float(math.degrees(sd)) if np.isfinite(sd) else NAN


@task_feature
def sacc_leftward_prop(c):
    s = c.sac
    x0 = s["start_gaze_point_x_adcs_px"].to_numpy(float)
    x1 = s["end_gaze_point_x_adcs_px"].to_numpy(float)
    dx = x1 - x0
    dx = dx[~np.isnan(dx)]
    if len(dx) < _n(c, 10):
        return NAN
    return float((dx < 0).sum() / len(dx))


@task_feature
def sacc_horizontal_amp_mean(c):
    dx, dy, norm, ok = _sacc_vectors(c)
    a = c.sac["amplitude_deg"].to_numpy(float)
    ok &= ~np.isnan(a)
    if int(ok.sum()) < _n(c, 10):
        return NAN
    return float(np.mean(a[ok] * np.abs(dx[ok]) / norm[ok]))


@task_feature
def sacc_vertical_amp_mean(c):
    dx, dy, norm, ok = _sacc_vectors(c)
    a = c.sac["amplitude_deg"].to_numpy(float)
    ok &= ~np.isnan(a)
    if int(ok.sum()) < _n(c, 10):
        return NAN
    return float(np.mean(a[ok] * np.abs(dy[ok]) / norm[ok]))


def _turning_angles(c):
    dx, dy, norm, ok = _sacc_vectors(c)
    ang = []
    for k in range(len(ok) - 1):
        if ok[k] and ok[k + 1]:
            cosv = (dx[k] * dx[k + 1] + dy[k] * dy[k + 1]) / (norm[k] * norm[k + 1])
            ang.append(math.degrees(math.acos(min(max(cosv, -1.0), 1.0))))
    return np.asarray(ang, float)


@task_feature
def sacc_direction_reversal_rate(c):
    ang = _turning_angles(c)
    if len(ang) < _n(c, 9):
        return NAN
    return float((ang > 135.0).sum() / len(ang))


@task_feature
def sacc_dur_kurtosis(c):
    d = _sacc_dur(c)
    return _kurtosis(d) if len(d) >= _n(c, 20) else NAN


@task_feature
def sacc_dur_p90(c):
    d = _sacc_dur(c)
    return float(np.percentile(d, 90)) if len(d) >= _n(c, 10) else NAN


@task_feature
def sacc_amp_asymmetry_lr(c):
    s = c.sac
    a = s["amplitude_deg"].to_numpy(float)
    x0 = s["start_gaze_point_x_adcs_px"].to_numpy(float)
    x1 = s["end_gaze_point_x_adcs_px"].to_numpy(float)
    dx = x1 - x0
    ok = ~(np.isnan(a) | np.isnan(dx)) & (dx != 0)
    if int(ok.sum()) < _n(c, 10):
        return NAN
    right, left = a[ok & (dx > 0)], a[ok & (dx < 0)]
    if right.size < 2 or left.size < 2:
        return NAN
    r, l = float(right.mean()), float(left.mean())
    return float((r - l) / (r + l)) if (r + l) != 0 else NAN


@task_feature
def sacc_main_seq_slope_task(c):
    return _main_seq_task(c)[0]


@task_feature
def sacc_main_seq_intercept_task(c):
    return _main_seq_task(c)[1]


# ---------------------------------------------------------------- C. saccade dynamics / complexity
@task_feature
def sacc_dur_trend_rho(c):
    d = _sacc_dur(c)
    if len(d) < _n(c, 10) or np.ptp(d) == 0:
        return NAN
    return _spearman(np.arange(1, len(d) + 1, dtype=float), d)


@task_feature
def sacc_amp_autocorr_lag1(c):
    a = _sacc_amp_series(c)
    if len(a) < _n(c, 20) or np.ptp(a) == 0:
        return NAN
    return _spearman(a[:-1], a[1:])


@task_feature
def sacc_amp_sample_entropy(c):
    a = _sacc_amp_series(c)
    return _sampen(a) if len(a) >= _n(c, 20) else NAN


@task_feature
def sacc_turning_entropy(c):
    ang = _turning_angles(c)
    if len(ang) < _n(c, 9):
        return NAN
    b = np.clip(np.floor(ang / 30.0).astype(int), 0, 5)   # 180 degrees in the last bin
    counts = np.bincount(b, minlength=6)
    if np.count_nonzero(counts) < 2:                      # section 2 one-bin rule
        return NAN
    p = counts[counts > 0] / len(b)
    return float(-(p * np.log2(p)).sum() / math.log2(6))


@task_feature
def sacc_dur_entropy(c):
    d = _sacc_dur(c)
    return _hist_entropy(d, 10.0) if len(d) >= _n(c, 10) else NAN


@task_feature
def sacc_vel_entropy(c):
    v = _sacc_vel(c)
    return _hist_entropy(v, 50.0) if len(v) >= _n(c, 10) else NAN


@task_feature
def sacc_amp_trend_rho(c):
    a = _sacc_amp_series(c)
    if len(a) < _n(c, 10) or np.ptp(a) == 0:
        return NAN
    return _spearman(np.arange(1, len(a) + 1, dtype=float), a)


# ---------------------------------------------------------------- D. scanpath geometry / recurrence
def _media_diag(c):
    return math.hypot(c.geo["media_w"], c.geo["media_h"])


@task_feature
def scanpath_directness(c):
    n = len(c.fx)
    if c.n_trans < _n(c, 9):
        return NAN
    path = float(c.dist.sum())
    if path == 0:
        return NAN
    net = math.hypot(c.fx[-1] - c.fx[0], c.fy[-1] - c.fy[0])
    return float(net / path)


@task_feature
def gaze_dispersion_rms(c):
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    mx, my = float(c.fx.mean()), float(c.fy.mean())
    rms = math.sqrt(float(np.mean((c.fx - mx) ** 2 + (c.fy - my) ** 2)))
    return float(rms / _media_diag(c))


@task_feature
def gaze_dispersion_cv(c):
    n = len(c.fx)
    if n < _n(c, 20):
        return NAN
    diag = _media_diag(c)
    vals = []
    for w in range(n // 10):
        x = c.fx[w * 10:(w + 1) * 10]
        y = c.fy[w * 10:(w + 1) * 10]
        rms = math.sqrt(float(np.mean((x - x.mean()) ** 2 + (y - y.mean()) ** 2)))
        vals.append(rms / diag)
    return _sd_over_mean(vals)


@task_feature
def fixation_centroid_x(c):
    return float(c.fx.mean() / c.geo["media_w"]) if len(c.fx) >= _n(c, 10) else NAN


@task_feature
def fixation_ellipse_eccentricity(c):
    if len(c.fx) < _n(c, 20):
        return NAN
    return _ellipse(c.fx / c.geo["media_w"], c.fy / c.geo["media_h"])[0]


@task_feature
def fixation_ellipse_orientation(c):
    if len(c.fx) < _n(c, 20):
        return NAN
    return _ellipse(c.fx / c.geo["media_w"], c.fy / c.geo["media_h"])[1]


@task_feature
def fixation_gini_occupied(c):
    n = len(c.fx)
    if n < _n(c, 20):
        return NAN
    li, ci = _grid_cells(c.fx, c.fy, c.geo)
    _, counts = np.unique(li * 8 + ci, return_counts=True)
    counts = counts.astype(float)
    M, N = counts.size, counts.sum()
    if M == 0 or N == 0:
        return NAN
    diff = np.abs(counts[:, None] - counts[None, :]).sum()
    return float(diff / (2.0 * M * N))


def _recurrence(c, r):
    """Recurrent pairs (j, k) with 0-based j <= k-2 and dist <= r; returns list of (j, k)."""
    n = len(c.fx)
    pairs = []
    for k in range(2, n):
        j = np.arange(0, k - 1)
        d = np.hypot(c.fx[j] - c.fx[k], c.fy[j] - c.fy[k])
        if (d <= r).any():
            pairs.append((k, j[d <= r]))
    return pairs


@task_feature
def scanpath_recurrence_rate(c):
    n = len(c.fx)
    r = c.session_px_per_deg
    if n < max(_n(c, 10), 3) or not np.isfinite(r):   # ROI copy: rate divides by n - 2, needs n >= 3
        return NAN
    rec = sum(1 for _, js in _recurrence(c, r) if len(js) > 0)
    return float(rec / (n - 2))


@task_feature
def scanpath_recurrence_lag(c):
    n = len(c.fx)
    r = c.session_px_per_deg
    if n < _n(c, 10) or not np.isfinite(r):
        return NAN
    lags = [k - int(j) for k, js in _recurrence(c, r) for j in js]
    return float(np.mean(lags)) if lags else NAN


@task_feature
def scanpath_determinism(c):
    n = len(c.fx)
    r = c.session_px_per_deg
    if n < _n(c, 20) or not np.isfinite(r):
        return NAN
    det, _, total = _rqa(np.column_stack([c.fx, c.fy]), r)
    return det if total >= _n(c, 10) else NAN


@task_feature
def scanpath_laminarity(c):
    n = len(c.fx)
    r = c.session_px_per_deg
    if n < _n(c, 20) or not np.isfinite(r):
        return NAN
    _, lam, total = _rqa(np.column_stack([c.fx, c.fy]), r)
    return lam if total >= _n(c, 10) else NAN


@task_feature
def scanpath_sample_entropy(c):
    if len(c.fx) < _n(c, 30):
        return NAN
    sx, sy = _sampen(c.fx), _sampen(c.fy)
    if not (np.isfinite(sx) and np.isfinite(sy)):
        return NAN
    return float((sx + sy) / 2.0)


@task_feature
def scanpath_dfa_alpha(c):
    steps = c.dist / _media_diag(c)
    return _dfa_alpha(steps)


@task_feature
def scanpath_position_autocorr(c):
    if len(c.fx) < _n(c, 20):
        return NAN
    rx = _spearman(c.fx[:-1], c.fx[1:])
    ry = _spearman(c.fy[:-1], c.fy[1:])
    return float((rx + ry) / 2.0) if (np.isfinite(rx) and np.isfinite(ry)) else NAN


@task_feature
def scanpath_max_distance(c):
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    d = np.hypot(c.fx - c.fx[0], c.fy - c.fy[0])
    return float(d.max() / _media_diag(c))


@task_feature
def scanpath_vertical_drift(c):
    n = len(c.fx)
    if n < _n(c, 10):
        return NAN
    slope = float(np.polyfit(np.arange(n, dtype=float), c.fy, 1)[0])
    return float(slope / c.geo["media_h"])


@task_feature
def scanpath_acceleration(c):
    st = c.fxy["start_ms"].to_numpy(float)
    dur = c.fxy["duration_ms"].to_numpy(float)
    if len(st) < 2:
        return NAN
    g = st[1:] - (st[:-1] + dur[:-1])
    ok = ~np.isnan(g) & (g >= 5.0)
    if int(ok.sum()) < _n(c, 9):
        return NAN
    speed = (c.dist[ok] / _media_diag(c)) / (g[ok] / 1000.0)
    t = st[1:][ok] / 1000.0
    if len(speed) < 2:
        return NAN
    dt = np.diff(t)
    good = dt > 0
    if int(good.sum()) < _n(c, 8):
        return NAN
    acc = np.abs(np.diff(speed)[good]) / dt[good]
    return float(acc.mean())


@task_feature
def scanpath_entropy_rate(c):
    # D18 uses the ORIGINAL Fixation row adjacency: a fixation with missing coordinates breaks
    # the chain, so no transition pair is formed across it. Do not use c.dx/c.dy, which are built
    # on the coordinate-valid subsequence and would bridge such fixations.
    fx = c.fix["fix_x_mcs"].to_numpy(float)
    fy = c.fix["fix_y_mcs"].to_numpy(float)
    if fx.size < _n(c, 3):
        return NAN
    dx = np.diff(fx)
    dy = np.diff(fy)
    dist = np.hypot(dx, dy)
    valid = np.isfinite(dx) & np.isfinite(dy) & np.isfinite(dist) & (dist > 0)
    sector = np.zeros(dx.size, dtype=int)
    sector[valid] = np.floor(
        (np.degrees(np.arctan2(dy[valid], dx[valid])) % 360.0) / 45.0).astype(int) % 8
    pairs = [(int(sector[k]), int(sector[k + 1])) for k in range(dx.size - 1)
             if valid[k] and valid[k + 1]]
    if len(pairs) < _n(c, 9) or len(set(pairs)) < _n(c, 5):
        return NAN
    cur = np.asarray([p[0] for p in pairs], int)
    nxt = np.asarray([p[1] for p in pairs], int)
    h = 0.0
    for cc in np.unique(cur):
        m = cur == cc
        p_c = m.sum() / len(pairs)
        _, counts = np.unique(nxt[m], return_counts=True)
        p_next = counts / m.sum()
        h -= p_c * float(np.sum(p_next * np.log2(p_next)))
    return float(h / 3.0)


# ---------------------------------------------------------------- E. AOI / spatial descriptors
def _cell_runs(c):
    li, ci = _grid_cells(c.fx, c.fy, c.geo)
    cell = li * 8 + ci
    if cell.size == 0:
        return np.array([], dtype=int), cell
    visits = [int(cell[0])] + [int(cell[i]) for i in range(1, cell.size) if cell[i] != cell[i - 1]]
    return np.asarray(visits, int), cell


@task_feature
def aoi_visit_frequency_entropy(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    visits, _ = _cell_runs(c)
    V = len(visits)
    if V < 2:
        return NAN
    _, counts = np.unique(visits, return_counts=True)
    if counts.size < 2:                                   # section 2 one-bin rule
        return NAN
    p = counts / V
    B = min(V, len(c.geo["line_y"]) * 8)
    return float(-(p * np.log2(p)).sum() / math.log2(B))


@task_feature
def aoi_transition_diagonality(c):
    if c.n_trans < _n(c, 9):
        return NAN
    _, cell = _cell_runs(c)
    return float((cell[1:] == cell[:-1]).sum() / len(cell[:-1]))


@task_feature
def aoi_visit_duration_mean(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    _, cell = _cell_runs(c)
    runs, s = [], 0
    for i in range(1, len(cell)):
        if cell[i] != cell[i - 1]:
            runs.append((s, i - 1))
            s = i
    runs.append((s, len(cell) - 1))
    dwells = []
    for a, b in runs:
        dd = c.fdur[a:b + 1]
        dd = dd[~np.isnan(dd)]
        if dd.size:
            dwells.append(float(dd.sum()))
    return float(np.mean(dwells)) if dwells else NAN


@task_feature
def central_bias_index(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    w, h = c.geo["media_w"], c.geo["media_h"]
    m = (c.fx >= w / 4) & (c.fx < 3 * w / 4) & (c.fy >= h / 4) & (c.fy < 3 * h / 4)
    return float(m.mean())


@task_feature
def fixation_eccentricity_cv(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    w, h = c.geo["media_w"], c.geo["media_h"]
    e = np.hypot(c.fx - w / 2, c.fy - h / 2) / _media_diag(c)
    return _sd_over_mean(e)


@task_feature
def fixation_quadrant_transition_rate(c):
    if c.n_trans < _n(c, 9):
        return NAN
    minutes = (c.t1 - c.t0) / 60000.0
    if not np.isfinite(minutes) or minutes <= 0:
        return NAN
    qx = (c.fx >= c.geo["media_w"] / 2).astype(int)
    qy = (c.fy >= c.geo["media_h"] / 2).astype(int)
    q = qx * 2 + qy
    return float((np.diff(q) != 0).sum() / minutes)


@task_feature
def gaze_angle_circular_mean(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    theta = np.arctan2(c.fy - c.geo["media_h"] / 2, c.fx - c.geo["media_w"] / 2)
    mean, _, _ = _circ_stats(theta)
    return float(math.degrees(mean) % 360.0) if np.isfinite(mean) else NAN


@task_feature
def gaze_angle_circular_sd(c):
    if len(c.fx) < _n(c, 10):
        return NAN
    theta = np.arctan2(c.fy - c.geo["media_h"] / 2, c.fx - c.geo["media_w"] / 2)
    _, sd, _ = _circ_stats(theta)
    return float(math.degrees(sd)) if np.isfinite(sd) else NAN


# ---------------------------------------------------------------- F. reading line structure
@task_feature
def line_transition_time(c):
    k = _rs_idx(c)
    if len(k) == 0:
        return NAN
    st = c.fxy["start_ms"].to_numpy(float)
    dur = c.fxy["duration_ms"].to_numpy(float)
    g = st[k + 1] - (st[k] + dur[k])
    g = g[g > 0]
    return float(g.mean()) if len(g) >= 2 else NAN


@task_feature
def line_initial_fix_count(c):
    seg = _seg_visits(c, reading=True)
    per = _line_visits(seg)
    if len(per) < _n(c, 3):
        return NAN
    return float(np.mean([v[0] for v in per.values()]))


@task_feature
def line_final_fix_count(c):
    seg = _seg_visits(c, reading=True)
    per = _line_visits(seg)
    vals = [v[-1] for v in per.values() if len(v) >= 2]
    return float(np.mean(vals)) if len(vals) >= 2 else NAN


@task_feature
def line_revisit_rate(c):
    seg = _seg_visits(c, reading=True)
    per = _line_visits(seg)
    if len(per) < _n(c, 3):
        return NAN
    return float(sum(1 for v in per.values() if len(v) >= 2) / len(per))


def _first_arrival(seg, c):
    """(j_star 1-based, n accepted, completion, final body line)."""
    x, y, d, line = _seg_sequence(seg)
    n = int(line.size)
    if n == 0:
        return NAN, 0, False, None
    final = _final_body_line(c, True)
    line_last = int(line.max())
    completion = line_last == final
    j = 1
    j_star = NAN
    for v in seg["visits"]:
        if v["line"] == line_last:
            j_star = j
            break
        j += v["n"]
    return j_star, n, completion, final


@task_feature
def first_arrival_fix_prop(c):
    seg = _seg_visits(c, reading=True)
    j, n, completion, _ = _first_arrival(seg, c)
    if not completion or n < _n(c, 10) or not np.isfinite(j):
        return NAN
    return float(j / n)


@task_feature
def repeat_line_visit_fix_prop(c):
    seg = _seg_visits(c, reading=True)
    per = _line_visits(seg)
    _, n, _, _ = _first_arrival(seg, c)
    if n < _n(c, 10) or len(per) < 2:
        return NAN
    repeat = 0
    for counts in per.values():
        repeat += sum(counts[1:])
    return float(repeat / n)


def _accepted_transitions(seg, c):
    x, y, d, line = _seg_sequence(seg)
    if x.size < 2:
        return x, y, d, line, np.array([]), np.array([])
    dx, dy, dist, cls = _transitions(x, y, c.geo, c.params)
    return x, y, d, line, cls, dist


@task_feature
def first_arrival_regression_rate(c):
    seg = _seg_visits(c, reading=True)
    j, n, completion, _ = _first_arrival(seg, c)
    if not completion or not np.isfinite(j):
        return NAN
    x, y, d, line, cls, _ = _accepted_transitions(seg, c)
    if cls.size == 0:
        return NAN
    arrival = np.arange(2, cls.size + 2)          # 1-based arrival fixation index
    elig = arrival < j
    if int(elig.sum()) < _n(c, 9):
        return NAN
    return float((cls[elig] == REG).sum() / elig.sum())


@task_feature
def line_direction_reversal_rate(c):
    seg = _seg_visits(c, reading=True)
    num = den = 0
    for v in seg["visits"]:
        xs = seg["x"][v["start"]:v["end"] + 1]
        dxv = np.diff(xs)
        for i in range(len(dxv) - 1):
            if np.isfinite(dxv[i]) and np.isfinite(dxv[i + 1]) and dxv[i] != 0 and dxv[i + 1] != 0:
                den += 1
                num += dxv[i] * dxv[i + 1] < 0
    return float(num / den) if den >= _n(c, 9) else NAN


@task_feature
def line_dwell_cv(c):
    seg = _seg_visits(c, reading=True)
    dwell = _dwell_per_line(seg)
    if len(dwell) < _n(c, 3):
        return NAN
    return _sd_over_mean(np.asarray(list(dwell.values()), float))


@task_feature
def line_dwell_trend(c):
    seg = _seg_visits(c, reading=True)
    dwell = _dwell_per_line(seg)
    if len(dwell) < _n(c, 3):
        return NAN
    lines = np.asarray(sorted(dwell), float)
    vals = np.asarray([dwell[int(k)] for k in sorted(dwell)], float)
    if np.ptp(vals) == 0:
        return NAN
    return _spearman(lines, vals)


# ---------------------------------------------------------------- G. King-Devick row structure
def _kd_seg(c):
    return _seg_visits(c, reading=False)


def _kd_dwell(c):
    return _dwell_per_line(_kd_seg(c))


@task_feature
def kd_row_dwell_cv(c):
    seg = _kd_seg(c)
    x, y, d, line = _seg_sequence(seg)
    if int(np.isfinite(d).sum()) < _n(c, 10):                 # duration-valid accepted fixations only
        return NAN
    dwell = _dwell_per_line(seg)
    if len(dwell) < _n(c, 3):
        return NAN
    return _sd_over_mean(np.asarray(list(dwell.values()), float))


@task_feature
def kd_row_dwell_trend(c):
    seg = _kd_seg(c)
    x, y, d, line = _seg_sequence(seg)
    if int(np.isfinite(d).sum()) < _n(c, 10):                 # duration-valid accepted fixations only
        return NAN
    dwell = _kd_dwell(c)
    if len(dwell) < _n(c, 3):
        return NAN
    rows = np.asarray(sorted(dwell), float)
    vals = np.asarray([dwell[int(k)] for k in sorted(dwell)], float)
    if np.ptp(vals) == 0:
        return NAN
    return _spearman(rows, vals)


def _kd_next_row_gaps(c):
    seg = _kd_seg(c)
    xs, ys, ds, ls = _seg_sequence(seg)
    if xs.size < 2:
        return np.array([])
    all_starts = c.fxy["start_ms"].to_numpy(float)
    starts = np.concatenate([all_starts[v["start"]:v["end"] + 1] for v in seg["visits"]])
    g = starts[1:] - (starts[:-1] + ds[:-1])
    m = (ls[1:] == ls[:-1] + 1) & (g > 0)
    return g[m]


@task_feature
def kd_row_transition_mean(c):
    g = _kd_next_row_gaps(c)
    return float(g.mean()) if len(g) >= 2 else NAN


@task_feature
def kd_row_transition_cv(c):
    g = _kd_next_row_gaps(c)
    return _sd_over_mean(g) if len(g) >= _n(c, 3) else NAN


@task_feature
def kd_row_regression_count(c):
    seg = _kd_seg(c)
    x, y, d, line = _seg_sequence(seg)
    if line.size < _n(c, 10):                 # fewer than 9 accepted transitions
        return NAN
    dy = np.diff(y)
    m = (line[1:] < line[:-1]) & (np.abs(dy) > 0.5 * c.geo["line_spacing"])
    return float(m.sum())


@task_feature
def kd_unvisited_rows(c):
    seg = _kd_seg(c)
    x, y, d, line = _seg_sequence(seg)
    if line.size < 1:
        return NAN
    visited = set(int(v["line"]) for v in seg["visits"])
    return float(len(c.geo["line_y"]) - len(visited))


@task_feature
def kd_row_visit_frequency_entropy(c):
    seg = _kd_seg(c)
    x, y, d, line = _seg_sequence(seg)
    if line.size < _n(c, 10):
        return NAN
    visits = np.asarray([v["line"] for v in seg["visits"]], int)
    V = visits.size
    if V < 2:
        return NAN
    _, counts = np.unique(visits, return_counts=True)
    if counts.size < 2:                                   # section 2 one-bin rule
        return NAN
    p = counts / V
    B = min(V, len(c.geo["line_y"]))
    return float(-(p * np.log2(p)).sum() / math.log2(B))


@task_feature
def kd_column_progression_slope(c):
    seg = _kd_seg(c)
    slopes = []
    for v in seg["visits"]:
        if v["n"] >= _n(c, 3):
            xs = seg["x"][v["start"]:v["end"] + 1]
            slopes.append(float(np.polyfit(np.arange(v["n"], dtype=float), xs, 1)[0]))
    return float(np.mean(slopes)) if len(slopes) >= 2 else NAN


@task_feature
def kd_horizontal_scan_speed(c):
    seg = _kd_seg(c)
    speeds = []
    starts = c.fxy["start_ms"].to_numpy(float)
    durs = c.fxy["duration_ms"].to_numpy(float)
    for v in seg["visits"]:
        xs = seg["x"][v["start"]:v["end"] + 1]
        st = starts[v["start"]:v["end"] + 1]
        du = durs[v["start"]:v["end"] + 1]
        if v["n"] < 2:
            continue
        g = st[1:] - (st[:-1] + du[:-1])
        ok = ~np.isnan(g) & (g >= 5.0)
        if ok.any():
            speed = (np.abs(np.diff(xs))[ok] / c.w_text) / (g[ok] / 1000.0)
            speeds.extend(speed.tolist())
    return float(np.mean(speeds)) if len(speeds) >= _n(c, 9) else NAN


@task_feature
def kd_row_landing_x(c):
    seg = _kd_seg(c)
    vals = []
    seen = set()
    for v in seg["visits"]:
        if v["line"] in seen:
            continue
        seen.add(v["line"])
        vals.append((seg["x"][v["start"]] - c.geo["text_left"]) / c.w_text)
    return float(np.mean(vals)) if len(vals) >= 2 else NAN


# ---------------------------------------------------------------- H. pupil
def _pupil_vals(c, sac=False):
    df = c.sac if sac else c.fix
    return df["event_pupil"].dropna().to_numpy(float)


@task_feature
def pupil_kurtosis(c):
    p = _pupil_vals(c)
    return _kurtosis(p) if len(p) >= _n(c, 20) else NAN


@task_feature
def pupil_entropy(c):
    p = _pupil_vals(c)
    if len(p) < _n(c, 10):
        return NAN
    return _hist_entropy(p, 0.1, offset=float(np.min(p)))


@task_feature
def pupil_p90(c):
    p = _pupil_vals(c)
    return float(np.percentile(p, 90)) if len(p) >= _n(c, 10) else NAN


def _pupil_sorted(c):
    d = c.fix[c.fix["event_pupil"].notna() & c.fix["start_ms"].notna()]
    return d.sort_values(["start_ms", "end_ms"], kind="mergesort")["event_pupil"].to_numpy(float)


@task_feature
def pupil_initial(c):
    p = _pupil_sorted(c)
    return float(np.median(p[:10])) if len(p) >= _n(c, 10) else NAN


@task_feature
def pupil_final(c):
    p = _pupil_sorted(c)
    return float(np.median(p[-10:])) if len(p) >= _n(c, 10) else NAN


@task_feature
def pupil_cv_saccade(c):
    p = _pupil_vals(c, sac=True)
    return _sd_over_mean(p) if len(p) >= _n(c, 10) else NAN


@task_feature
def pupil_change_saccade(c):
    d = c.sac["pupil_change"].dropna().to_numpy(float)
    return float(d.mean()) if len(d) >= _n(c, 10) else NAN


@task_feature
def pupil_asym_cv(c):
    a = np.abs(c.fix["pupil_L"] - c.fix["pupil_R"]).dropna().to_numpy(float)
    return _sd_over_mean(a) if len(a) >= _n(c, 10) else NAN


def _pupil_deltas(c):
    # Original Fixation row adjacency: a missing pupil value or timestamp in the middle breaks
    # both adjacent pairs; do not bridge across it by filtering the sequence first.
    p = c.fix["event_pupil"].to_numpy(float)
    t = c.fix["start_ms"].to_numpy(float)
    if p.size < 2:
        return np.array([]), np.array([])
    dp = np.diff(p)
    dt = np.diff(t) / 1000.0
    ok = np.isfinite(dp) & np.isfinite(dt) & (dt > 0)
    return dp[ok], dt[ok]


@task_feature
def pupil_dilation_rate(c):
    dp, dt = _pupil_deltas(c)
    if len(dp) < _n(c, 10):
        return NAN
    m = dp > 0
    return float(np.mean(dp[m] / dt[m])) if int(m.sum()) >= _n(c, 3) else NAN


@task_feature
def pupil_constriction_rate(c):
    dp, dt = _pupil_deltas(c)
    if len(dp) < _n(c, 10):
        return NAN
    m = dp < 0
    return float(np.mean(np.abs(dp[m]) / dt[m])) if int(m.sum()) >= _n(c, 3) else NAN


# ---------------------------------------------------------------- I. blink / data loss
def _blink_starts(c):
    st = c.ev["start_ms"].to_numpy(float)
    en = c.ev["end_ms"].to_numpy(float)
    if len(st) < 2:
        return np.array([])
    g = st[1:] - en[:-1]
    m = np.isfinite(g) & (g >= 75) & (g <= 500)
    return en[:-1][m]


@task_feature
def blink_dur_cv(c):
    g = c.gaps[(c.gaps >= 75) & (c.gaps <= 500)]
    return _sd_over_mean(g) if len(g) >= _n(c, 3) else NAN


@task_feature
def blink_interval_cv(c):
    s = _blink_starts(c)
    if len(s) < _n(c, 4):
        return NAN
    return _sd_over_mean(np.diff(s))


@task_feature
def blink_rate_trend(c):
    g = c.gaps[(c.gaps >= 75) & (c.gaps <= 500)]
    if len(g) < _n(c, 3) or not np.isfinite(c.t0) or c.t1 <= c.t0:
        return NAN
    st = c.ev["start_ms"].to_numpy(float)
    en = c.ev["end_ms"].to_numpy(float)
    m = (st[1:] - en[:-1] >= 75) & (st[1:] - en[:-1] <= 500)
    mid = (en[:-1][m] + st[1:][m]) / 2.0
    width = (c.t1 - c.t0) / 4.0
    idx = np.clip(np.floor((mid - c.t0) / width).astype(int), 0, 3)
    counts = np.bincount(idx, minlength=4).astype(float)
    rates = counts / (width / 60000.0)
    if np.ptp(rates) == 0:
        return NAN
    return _spearman(np.arange(1, 5, dtype=float), rates)


@task_feature
def blink_burst_rate(c):
    s = _blink_starts(c)
    minutes = (c.t1 - c.t0) / 60000.0
    if len(s) < _n(c, 3) or not np.isfinite(minutes) or minutes <= 0:
        return NAN
    return float((np.diff(s) < 2000.0).sum() / minutes)


@task_feature
def long_loss_dur_mean(c):
    g = c.gaps[c.gaps > 500]
    return float(g.mean()) if len(g) >= 1 else NAN


@task_feature
def long_loss_rate(c):
    if c.n_events < 2:
        return NAN
    minutes = (c.t1 - c.t0) / 60000.0
    if not np.isfinite(minutes) or minutes <= 0:
        return NAN
    return float((c.gaps > 500).sum() / minutes)


@task_feature
def post_blink_fix_dur(c):
    st = c.ev["start_ms"].to_numpy(float)
    en = c.ev["end_ms"].to_numpy(float)
    if len(st) < 2:
        return NAN
    gaps = st[1:] - en[:-1]
    fix_st = c.fix["start_ms"].to_numpy(float)
    fix_dur = c.fix["duration_ms"].to_numpy(float)
    ok_fix = ~np.isnan(fix_st)
    fix_st, fix_dur = fix_st[ok_fix], fix_dur[ok_fix]
    if fix_st.size == 0:
        return NAN
    vals, seen = [], set()
    for i in np.flatnonzero(np.isfinite(gaps) & (gaps >= 75) & (gaps <= 500)):
        threshold = st[i + 1]
        j = int(np.argmax(fix_st >= threshold))
        if fix_st[j] < threshold:                 # no fixation at or after the following event
            continue
        if j in seen:
            continue
        seen.add(j)
        if np.isnan(fix_dur[j]):
            continue                              # do not advance to a later fixation
        vals.append(float(fix_dur[j]))
    return float(np.mean(vals)) if len(vals) >= _n(c, 3) else NAN


# ---------------------------------------------------------------- J. quality / confound
@task_feature
def fixation_floor_prop(c):
    d = _fdur(c)
    if len(d) < _n(c, 10):
        return NAN
    return float(((d >= 60) & (d <= 80)).sum() / len(d))


@task_feature
def view_dist_slope(c):
    ev = c.ev
    zl = ev["start_eye_pos_left_z_adcs_mm"].to_numpy(float)
    zr = ev["start_eye_pos_right_z_adcs_mm"].to_numpy(float)
    vl = ev["start_validity_left"].to_numpy(float)
    vr = ev["start_validity_right"].to_numpy(float)
    zl = np.where(vl <= 1, zl, np.nan)
    zr = np.where(vr <= 1, zr, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        z = np.nanmean(np.vstack([zl, zr]), axis=0) if len(zl) else np.array([])
    st = ev["start_ms"].to_numpy(float)
    ok = ~np.isnan(z) & ~np.isnan(st)
    if int(ok.sum()) < _n(c, 10):
        return NAN
    t = (st[ok] - c.t0) / 1000.0
    if np.ptp(t) == 0:
        return NAN
    return float(np.polyfit(t, z[ok], 1)[0])


# ------------------------------------------------------------------ common features
class SessionCtx:
    def __init__(self, ev: pd.DataFrame, tasks: list[str]):
        self.ev = ev                                  # all task rows, sorted per task
        self.tasks = tasks
        self.by_task = {t: ev[ev["trial_id"] == t] for t in tasks}
        self.fix = ev[ev["event_type"] == FIX]
        self.sac = ev[ev["event_type"] == SAC]
        gaps, total = [], 0.0
        self.any_gap_task = False
        for t, d in self.by_task.items():
            if len(d) == 0:
                continue
            total += float(d["end_ms"].max() - d["start_ms"].min())
            if len(d) >= 2:
                self.any_gap_task = True
                gaps.append(d["start_ms"].to_numpy(float)[1:] - d["end_ms"].to_numpy(float)[:-1])
        self.gaps = np.concatenate(gaps) if gaps else np.array([])
        self.gaps = self.gaps[~np.isnan(self.gaps)]
        self.total_ms = total


@common_feature
def blink_rate_pm(s):
    if not s.any_gap_task or s.total_ms <= 0:
        return NAN
    n = int(((s.gaps >= 75) & (s.gaps <= 500)).sum())
    return float(n / (s.total_ms / 60000))


@common_feature
def blink_dur_mean(s):
    g = s.gaps[(s.gaps >= 75) & (s.gaps <= 500)]
    return float(g.mean()) if len(g) >= _n(s, 3) else NAN


@common_feature
def long_loss_frac(s):
    if not s.any_gap_task or s.total_ms <= 0:
        return NAN
    return float(s.gaps[s.gaps > 500].sum() / s.total_ms)


def session_pupil_median(fix: pd.DataFrame) -> float:
    p = fix["event_pupil"].dropna().to_numpy(float) if "event_pupil" in fix else np.array([])
    return float(np.median(p)) if len(p) else NAN


@common_feature
def pupil_median_mm(s):
    p = s.fix["event_pupil"].dropna().to_numpy(float)
    return float(np.median(p)) if len(p) >= _n(s, 10) else NAN


@common_feature
def pupil_asym_mm(s):
    d = np.abs(s.fix["pupil_L"] - s.fix["pupil_R"]).dropna().to_numpy(float)
    return float(np.median(d)) if len(d) >= _n(s, 10) else NAN


@common_feature
def pupil_fix_change_mm(s):
    d = s.fix["pupil_change"].dropna().to_numpy(float)
    return float(np.median(d)) if len(d) >= _n(s, 10) else NAN


@common_feature
def monocular_frac(s):
    if len(s.ev) == 0:
        return NAN
    # events with a NaN flag (either eye) are excluded from numerator and denominator
    l, r = _flag(s.ev["pupil_left_valid"]), _flag(s.ev["pupil_right_valid"])
    ok = ~(np.isnan(l) | np.isnan(r))
    return float((l[ok] != r[ok]).mean()) if ok.any() else NAN


@common_feature
def oob_frac(s):
    f = _flag(s.ev["xy_out_of_bounds"])
    f = f[~np.isnan(f)]               # NaN flags excluded from numerator and denominator
    return float(f.mean()) if len(f) else NAN


def _view_dist(s):
    zl = s.ev["start_eye_pos_left_z_adcs_mm"].to_numpy(float)
    zr = s.ev["start_eye_pos_right_z_adcs_mm"].to_numpy(float)
    vl = s.ev["start_validity_left"].to_numpy(float)
    vr = s.ev["start_validity_right"].to_numpy(float)
    zl = np.where(vl <= 1, zl, np.nan)
    zr = np.where(vr <= 1, zr, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        v = np.nanmean(np.vstack([zl, zr]), axis=0) if len(zl) else np.array([])
    return v[~np.isnan(v)]


@common_feature
def view_dist_mm(s):
    v = _view_dist(s)
    return float(np.median(v)) if len(v) >= 1 else NAN


@common_feature
def view_dist_iqr_mm(s):
    v = _view_dist(s)
    return float(np.quantile(v, 0.75) - np.quantile(v, 0.25)) if len(v) >= _n(s, 10) else NAN


def _sac_ad(s):
    d = s.sac[s.sac["amplitude_deg"].notna() & s.sac["duration_ms"].notna()]
    return d["amplitude_deg"].to_numpy(float), d["duration_ms"].to_numpy(float)


def _main_seq(s):
    a, d = _sac_ad(s)
    m = (a >= 1) & (a <= 20)
    if m.sum() < _n(s, 30) or np.ptp(a[m]) == 0:
        return NAN, NAN
    slope, icpt = np.polyfit(a[m], d[m], 1)
    return float(slope), float(icpt)


@common_feature
def main_seq_slope(s):
    return _main_seq(s)[0]


@common_feature
def main_seq_intercept(s):
    return _main_seq(s)[1]


@common_feature
def vel_large_median(s):
    a, d = _sac_ad(s)
    m = (a >= 5) & (d > 0)
    return float(np.median(a[m] / (d[m] / 1000))) if m.sum() >= _n(s, 10) else NAN


@common_feature
def single_sample_sacc_frac(s):
    d = s.sac["duration_ms"].dropna().to_numpy(float)
    return float((d < 5).sum() / len(d)) if len(d) >= _n(s, 10) else NAN


def _spearman(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 2 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return NAN
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return float(spearmanr(x, y)[0])


@common_feature
def fix_dur_lag1(s):
    a, b = [], []
    for t in s.tasks:
        d = s.by_task[t]
        d = d[d["event_type"] == FIX]["duration_ms"].to_numpy(float)
        a.append(d[:-1])
        b.append(d[1:])
    a, b = np.concatenate(a), np.concatenate(b)
    ok = ~(np.isnan(a) | np.isnan(b))
    return _spearman(a[ok], b[ok]) if ok.sum() >= _n(s, 50) else NAN


@common_feature
def fix_amp_coupling(s):
    amp, dur = [], []
    for t in s.tasks:
        d = s.by_task[t]
        d = d[d["event_type"] == FIX].iloc[1:]
        amp.append(d["saccadic_amplitude"].to_numpy(float))
        dur.append(d["duration_ms"].to_numpy(float))
    amp, dur = np.concatenate(amp), np.concatenate(dur)
    ok = ~(np.isnan(amp) | np.isnan(dur))
    return _spearman(amp[ok], dur[ok]) if ok.sum() >= _n(s, 50) else NAN


@common_feature
def binoc_disp_mm(s):
    f = s.fix
    ok = (f["start_validity_left"].to_numpy(float) <= 1) & (f["start_validity_right"].to_numpy(float) <= 1)
    d = np.abs(f["start_gaze_point_left_x_adcs_mm"].to_numpy(float)
               - f["start_gaze_point_right_x_adcs_mm"].to_numpy(float))[ok]
    d = d[~np.isnan(d)]
    return float(np.median(d)) if len(d) >= _n(s, 10) else NAN


# ------------------------------------------------------------------ new common features (99-family round)
def session_px_per_deg(s) -> float:
    """Within-session path-to-chord px/deg scale, catalogue section 2.

    q = d/amplitude_deg for Saccade rows with non-NaN amplitude, 1 <= amplitude <= 20 and a
    positive ADCS endpoint displacement; median(q) if >= 10 such saccades, otherwise repeat with
    0.5 <= amplitude <= 20; NaN if still fewer than 10.
    """
    sac = s.sac
    amp = sac["amplitude_deg"].to_numpy(float)
    x0 = sac["start_gaze_point_x_adcs_px"].to_numpy(float)
    y0 = sac["start_gaze_point_y_adcs_px"].to_numpy(float)
    x1 = sac["end_gaze_point_x_adcs_px"].to_numpy(float)
    y1 = sac["end_gaze_point_y_adcs_px"].to_numpy(float)
    d = np.hypot(x1 - x0, y1 - y0)
    ok = ~(np.isnan(amp) | np.isnan(d)) & np.isfinite(d) & (d > 0)
    q = np.divide(d, amp, out=np.full_like(d, NAN), where=(amp != 0))
    for lo in (1.0, 0.5):
        m = ok & (amp >= lo) & (amp <= 20.0)
        if int(m.sum()) >= 10:
            return float(np.median(q[m]))
    return NAN


@common_feature
def blink_rate_kd_vs_reading_diff(s):
    kd_tasks = ["KD_demo", "KD_1", "KD_2", "KD_3"]
    reading_tasks = ["lukeminen_harj", "lukeminen_1"]

    def pool(tasks):
        count, total = 0, 0.0
        for t in tasks:
            d = s.by_task[t]
            if len(d) == 0:
                continue
            total += float(d["end_ms"].max() - d["start_ms"].min())
            if len(d) >= 2:
                st = d["start_ms"].to_numpy(float)
                en = d["end_ms"].to_numpy(float)
                g = st[1:] - en[:-1]
                count += int(((g >= 75) & (g <= 500)).sum())
        return count, total

    nk, tk = pool(kd_tasks)
    nr, tr = pool(reading_tasks)
    if nk < 3 or nr < 3 or tk <= 0 or tr <= 0:
        return NAN
    return float(nk / (tk / 60000.0) - nr / (tr / 60000.0))


def _kd_card_points(df: pd.DataFrame):
    """Eligible K5 fixation sequence (Revision 5.1 eligibility).

    Only Fixation rows; finite x/y, finite start and end timestamps, and finite positive per-event
    media width/height. Sorted by start_ms, end_ms, then original row index.
    """
    df = df[df["event_type"] == FIX]
    x = df["fix_x_mcs"].to_numpy(float)
    y = df["fix_y_mcs"].to_numpy(float)
    st = df["start_ms"].to_numpy(float)
    en = df["end_ms"].to_numpy(float)
    mw = df["start_media_width"].to_numpy(float)
    mh = df["start_media_height"].to_numpy(float)
    ok = (np.isfinite(x) & np.isfinite(y) & np.isfinite(st) & np.isfinite(en)
          & np.isfinite(mw) & np.isfinite(mh))
    ok &= (mw > 0) & (mh > 0)
    idx = np.flatnonzero(ok)
    if idx.size == 0:
        return np.array([]), np.array([])
    order = np.lexsort((idx, en[ok], st[ok]))      # primary start, then end, then original index
    return x[ok][order], y[ok][order]


def _kd_card_path(x, y):
    """Collapse zero-length arc-length knots, return (x, y, arc, total length) or None."""
    if x.size < 2:
        return None
    knots = np.concatenate(([0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))))
    keep = np.concatenate(([True], np.diff(knots) > 0))
    xx, yy, ss = x[keep], y[keep], knots[keep]
    if ss.size < 2:
        return None
    total = float(ss[-1])
    if not np.isfinite(total) or total <= 0:
        return None
    return xx, yy, ss, total


def _kd_pair_similarity(pa, pb, n_points):
    xa, ya, sa, la = pa
    xb, yb, sb, lb = pb
    ua = np.linspace(0.0, la, n_points)
    ub = np.linspace(0.0, lb, n_points)
    xia, yia = np.interp(ua, sa, xa), np.interp(ua, sa, ya)
    xib, yib = np.interp(ub, sb, xb), np.interp(ub, sb, yb)
    vax, vay = np.diff(xia), np.diff(yia)
    vbx, vby = np.diff(xib), np.diff(yib)
    na, nb = np.hypot(vax, vay), np.hypot(vbx, vby)
    mask = np.isfinite(na) & np.isfinite(nb) & (na > 0) & (nb > 0)
    if not mask.any():
        return NAN
    cosang = (vax[mask] * vbx[mask] + vay[mask] * vby[mask]) / (na[mask] * nb[mask])
    direction = (float(np.mean(np.clip(cosang, -1.0, 1.0))) + 1.0) / 2.0
    # Revision 5.1: length uses the full path length AFTER resampling, i.e. the sum of segment
    # lengths between the N aligned points, not the source polyline length. At a corner the
    # resampled chord is shorter than the two source segments it replaces.
    la_res = float(np.hypot(np.diff(xia), np.diff(yia)).sum())
    lb_res = float(np.hypot(np.diff(xib), np.diff(yib)).sum())
    if not (np.isfinite(la_res) and np.isfinite(lb_res) and la_res > 0 and lb_res > 0):
        return NAN
    length = 1.0 - abs(la_res - lb_res) / max(la_res, lb_res)
    if not (np.isfinite(direction) and np.isfinite(length)):
        return NAN
    return float((direction + length) / 2.0)


@common_feature
def kd_card_movement_similarity(s):
    cards = ["KD_demo", "KD_1", "KD_2", "KD_3"]
    points = {}
    for t in cards:
        x, y = _kd_card_points(s.by_task[t])
        if x.size < _n(s, 10):
            return NAN
        points[t] = (x, y)
    paths = {t: _kd_card_path(*points[t]) for t in cards}
    sims = []
    for i, a in enumerate(cards):
        for b in cards[i + 1:]:
            if paths[a] is None or paths[b] is None:
                return NAN
            n_points = min(points[a][0].size, points[b][0].size)
            val = _kd_pair_similarity(paths[a], paths[b], n_points)
            if not np.isfinite(val):
                return NAN
            sims.append(val)
    return float(np.mean(sims)) if len(sims) == 6 else NAN


# total_* are computed from the task columns in compute_session_features (user-requested sums).
DERIVED_COMMON = {"total_duration_s": "task_duration_s", "total_fixation_count": "fix_count"}


def assert_registry_complete(spec: dict) -> None:
    task_names = {f["name"] for f in spec["task_families"]}
    common_names = {f["name"] for f in spec["common_features"]}
    assert task_names == set(TASK_FUNCS), (task_names ^ set(TASK_FUNCS))
    assert common_names == set(COMMON_FUNCS) | set(DERIVED_COMMON), (common_names ^ set(COMMON_FUNCS))


# ------------------------------------------------------------------ session level
def compute_session_features(events: pd.DataFrame, spec: dict) -> dict:
    """events: DataFrame with exactly EVENT_COLUMNS (one row per event). Returns {column: value}."""
    extra = [c for c in events.columns if c not in EVENT_COLUMNS]
    if extra:
        raise ValueError(f"non-event columns passed to feature code: {extra}")
    tasks = spec["globals"]["input"]["tasks"]
    ev = events[events["trial_id"].isin(tasks)]
    parts = []
    for t in tasks:    # stable sort: start_ms then end_ms
        parts.append(ev[ev["trial_id"] == t].sort_values(["start_ms", "end_ms"], kind="mergesort"))
    ev = pd.concat(parts, ignore_index=True) if parts else ev
    ev = add_pupil_columns(ev)
    spm = session_pupil_median(ev[ev["event_type"] == FIX])
    sctx = SessionCtx(ev, tasks)
    spd = session_px_per_deg(sctx)
    ctx_by_task = {t: TaskCtx(ev[ev["trial_id"] == t], t, spec, spm, spd) for t in tasks}
    out: dict = {}
    for fam in spec["task_families"]:
        fn = TASK_FUNCS[fam["name"]]
        for t in fam.get("tasks", tasks):
            out[f"{fam['name']}__{t}"] = _f(fn(ctx_by_task[t]))
    for c in spec["common_features"]:
        name = c["name"]
        if name in DERIVED_COMMON:
            vals = [out[f"{DERIVED_COMMON[name]}__{t}"] for t in tasks]
            out[name] = float(np.sum(vals)) if not np.isnan(vals).any() else NAN   # NaN propagation
        else:
            out[name] = _f(COMMON_FUNCS[name](sctx))
    return out


def read_events(path: Path) -> pd.DataFrame:
    """Read ONLY the event columns of a gaze file (metadata columns are never loaded)."""
    df = pd.read_csv(path, usecols=EVENT_COLUMNS)
    return df[EVENT_COLUMNS]


def build_feature_table(participants: pd.DataFrame, file_dir: Path, spec: dict) -> pd.DataFrame:
    rows = []
    for _, m in participants.iterrows():
        feats = compute_session_features(read_events(Path(file_dir) / f"{m['session_id']}.csv"), spec)
        rows.append({**{c: m[c] for c in META_COLUMNS}, **feats})
    out = pd.DataFrame(rows, columns=META_COLUMNS + feature_names(spec))
    return out


def _norm(text) -> str:
    return " ".join(str(text).split())


def feature_dictionary(spec: dict) -> pd.DataFrame:
    recs = []
    for d in feature_defs(spec):
        recs.append({
            "name": d["column"], "family": d["family"], "scope": d["scope"], "task": d["task"],
            "formula": _norm(d["formula"]), "unit": d["unit"],
            "required_inputs": ";".join(d["required_inputs"]), "min_events": _norm(d["min_events"]),
            "missing_value_handling": _norm(d["missing_value_handling"]),
        })
    return pd.DataFrame(recs)


# ------------------------------------------------------------------ config / paths
def load_config(path: Path | str | None = None) -> dict:
    """Load the [features] section of the shared project config.toml.

    Relative paths in the section are resolved against the config file's directory.
    """
    p = Path(path).resolve() if path else DEFAULT_CONFIG
    try:
        with open(p, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ValueError(f"config not found: {p}") from None
    if "features" not in data:
        raise ValueError(f"{p}: missing [features] section")
    cfg = data["features"]
    cfg["_root"] = p.parent
    cfg["_config_path"] = p
    return cfg


def _p(cfg: dict, key: str) -> Path:
    """Absolute path for cfg['paths'][key] (relative to the config file's directory)."""
    paths = cfg.get("paths", {})
    if key not in paths:
        raise ValueError(f"config [features.paths] is missing {key!r}")
    return Path(cfg["_root"]) / paths[key]


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_participants(cfg: dict, sessions: list[str] | None = None) -> pd.DataFrame:
    """Read only META_COLUMNS at the participants.csv boundary; never clinical columns."""
    part = pd.read_csv(_p(cfg, "participants_csv"), usecols=META_COLUMNS)
    meta = part[META_COLUMNS].copy()
    if meta["session_id"].duplicated().any():
        dups = sorted(meta.loc[meta["session_id"].duplicated(), "session_id"].unique())
        raise ValueError(f"duplicate session_id in participants.csv: {dups[:10]}")
    if meta["group_code"].isna().any():
        raise ValueError("participants.csv has missing group_code values")
    meta["group_code"] = meta["group_code"].astype(int)
    if sessions is not None:
        ids = list(sessions)
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate session ids in --sessions")
        unknown = sorted(set(ids) - set(meta["session_id"]))
        if unknown:
            raise ValueError(f"session(s) not in participants.csv: {unknown}")
        meta = meta[meta["session_id"].isin(set(ids))].reset_index(drop=True)
    if meta.empty:
        raise ValueError("no sessions selected")
    return meta


def validate_event_files(meta: pd.DataFrame, file_dir: Path) -> None:
    """Fail fast before computing: every selected session needs a readable event file."""
    if not file_dir.is_dir():
        raise ValueError(f"event directory not found: {file_dir}")
    missing = [sid for sid in meta["session_id"] if not (file_dir / f"{sid}.csv").is_file()]
    if missing:
        raise ValueError(f"missing event file(s) in {file_dir}: {missing[:10]}")
    for sid in meta["session_id"]:
        header = pd.read_csv(file_dir / f"{sid}.csv", nrows=0).columns
        absent = [c for c in EVENT_COLUMNS if c not in header]
        if absent:
            raise ValueError(f"{sid}.csv is missing event columns: {absent}")


# ------------------------------------------------------------------ output report
def _md_table(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in row) + " |")
    return "\n".join(lines)


def build_run_report(cfg: dict, spec: dict, spec_path: Path, table: pd.DataFrame,
                     meta: pd.DataFrame, file_dir: Path, out_dir: Path,
                     sessions: list[str] | None) -> str:
    names = feature_names(spec)
    feats = table[names]
    vals = feats.to_numpy(float)
    nan_total = int(np.isnan(vals).sum())
    nan_pct = 100.0 * nan_total / vals.size
    nan_cols = feats.isna().sum()
    inf_total = int(np.isinf(vals).sum())
    tasks = spec["globals"]["input"]["tasks"]
    per_task = {t: sum(1 for d in feature_defs(spec) if d["task"] == t) for t in tasks}
    common = spec["n_common_features"]
    task_cols = len(names) - common
    top = nan_cols.sort_values(ascending=False).head(10)
    top = top[top > 0]

    lines = [
        "# BEGAD_Original features run report",
        "",
        f"- Generated (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Config: `{cfg['_config_path']}` (sha256 `{_sha256(cfg['_config_path'])}`)",
        f"- Spec: `{spec_path}` (sha256 `{_sha256(spec_path)}`, version {spec['version']})",
        f"- Script: `{Path(__file__).resolve()}` (sha256 `{_sha256(Path(__file__).resolve())}`)",
        f"- Event input: `{file_dir}` ({len(meta)} session files)",
        f"- Participants: `{_p(cfg, 'participants_csv')}` ({len(meta)} rows)",
        f"- Session scope: {'subset ' + ', '.join(sessions) if sessions else 'all participants.csv rows'}",
        f"- Tasks: {', '.join(tasks)}",
        "",
        "## Output",
        "",
        f"- Rows: {len(table)}",
        f"- Columns: {len(table.columns)} = {len(META_COLUMNS)} metadata + "
        f"{len(names)} features ({task_cols} task + {common} common)",
        "- Task columns: " + ", ".join(f"{t} {n}" for t, n in per_task.items()),
        "- Files: `participant_features.csv`, `feature_dictionary.csv`, `features_run_report.md`",
        f"- Out directory: `{out_dir}`",
        "",
        "## Data quality (feature columns only)",
        "",
        f"- NaN cells: {nan_total} / {vals.size} ({nan_pct:.4f}%)",
        f"- Columns with any NaN: {int((nan_cols > 0).sum())} / {len(names)}",
        f"- All-NaN columns: {int((nan_cols == len(table)).sum())}",
        f"- Infinite values: {inf_total}",
        "",
        "Versions: "
        f"Python {platform.python_version()}, pandas {pd.__version__}, "
        f"numpy {np.__version__}, PyYAML {yaml.__version__}.",
    ]
    if len(top):
        lines += ["", "## Columns with most NaN", "",
                  "| Column | NaN | NaN % |", "|---|---:|---:|"]
        for name, n in top.items():
            lines.append(f"| `{name}` | {int(n)} | {100.0 * n / len(table):.2f}% |")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ writer / CLI
def write_feature_outputs(cfg: dict, sessions: list[str] | None = None,
                          out_dir: Path | str | None = None) -> pd.DataFrame:
    """Compute all features and write the CSV outputs plus the run report."""
    spec_path = _p(cfg, "spec")
    spec = load_spec(spec_path)
    assert_registry_complete(spec)
    names = feature_names(spec)
    if len(names) != spec["n_columns_total"]:
        raise ValueError(f"spec has {len(names)} columns, expected {spec['n_columns_total']}")

    file_dir = _p(cfg, "events_dir")
    default_out = _p(cfg, "out_dir")
    out = Path(out_dir) if out_dir is not None else default_out
    if sessions is not None and out.resolve() == default_out.resolve():
        raise ValueError("--sessions requires --out different from the default output dir")

    meta = read_participants(cfg, sessions)
    validate_event_files(meta, file_dir)
    table = build_feature_table(meta, file_dir, spec)
    if len(table) != len(meta) or list(table["session_id"]) != list(meta["session_id"]):
        raise RuntimeError("feature table rows do not match the selected participants")

    values = table[names].to_numpy(float)
    bad = [n for n, hit in zip(names, np.isinf(values).any(axis=0)) if hit]
    if bad:
        raise ValueError(f"infinite feature values in columns: {bad[:10]}")

    report = build_run_report(cfg, spec, spec_path, table, meta, file_dir, out, sessions)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "participant_features.csv", index=False)
    feature_dictionary(spec).to_csv(out / "feature_dictionary.csv", index=False)
    (out / "features_run_report.md").write_text(report, encoding="utf-8")

    print(f"participant_features.csv: {len(table)} rows x {len(table.columns)} columns")
    print(f"feature_dictionary.csv:  {len(names)} features")
    print(f"output: {out}")
    return table


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--sessions", nargs="*", default=None,
                    help="subset of session ids (requires --out)")
    ap.add_argument("--out", default=None, help="output directory override")
    a = ap.parse_args(argv)
    if a.sessions is not None and len(a.sessions) == 0:
        ap.error("--sessions requires at least one session id")
    if a.sessions is not None and a.out is None:
        ap.error("--sessions requires --out (a subset must not overwrite the full output)")
    try:
        write_feature_outputs(load_config(a.config), sessions=a.sessions, out_dir=a.out)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
