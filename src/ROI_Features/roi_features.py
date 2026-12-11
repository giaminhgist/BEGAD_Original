"""BEGAD_Original ROI-level gaze features (standalone).

Computes the 198 catalogue features of src/features/features.yaml (177 task families + 21 common
features) for every session x ROI. The feature functions come from roi_feature_funcs.py (same
directory): a copy of src/features/features.py whose minimum-event thresholds can be lowered
(roi_features.yaml `min_events_cap`). They are applied to the events assigned to the ROI instead of
all events of the task. src/features is only read (catalogue), never changed. Assignment and the
ROI-specific rules are set in roi_features.yaml and described in docs/ROI_Features/roi_features.md.

Inputs (all inside BEGAD_Original, paths from config.toml [roi_features.paths]):
  datasets/preprocessed_dataset/file/<session_id>.csv   events (only features.EVENT_COLUMNS are read)
  datasets/preprocessed_dataset/participants.csv        6 metadata columns (features.META_COLUMNS)
  datasets/ROI/rois.csv                                 ROI boxes (src/ROI/roi.py)
  src/features/features.yaml                            catalogue (names, formulas, units)
  src/ROI_Features/roi_feature_funcs.py                 feature functions (ROI copy)
Outputs (datasets/ROI_Features/):
  <stimulus stem>.csv          one row per session x ROI of that stimulus
  roi_feature_dictionary.csv   the 198 features
  roi_features_run_report.md   hashes, counts, NaN summary

Run:
  uv run python src/ROI_Features/roi_features.py [--config config.toml] [--workers N]
  uv run python src/ROI_Features/roi_features.py --sessions BEG-101 --out /tmp/roi_feat_subset
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import multiprocessing as mp
import os
import sys
import tomllib
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
FUNCS_PATH = HERE / "roi_feature_funcs.py"
PROJECT_ROOT = HERE.parents[1]
DEFAULT_CONFIG = PROJECT_ROOT / "config.toml"
NAN = float("nan")
ROI_COLS = ["stimulus", "task", "roi_id", "level", "line", "order"]
COUNT_COLS = ["n_events", "n_fix", "n_sacc"]
GAP_FEATURES = ["blink_dur_cv", "blink_interval_cv", "blink_rate_trend", "blink_burst_rate",
                "long_loss_dur_mean", "long_loss_rate", "post_blink_fix_dur",
                "blink_rate_pm", "blink_dur_mean", "long_loss_frac"]


# ------------------------------------------------------------------ config
def load_config(path: Path | str | None = None) -> dict:
    """[roi_features] section of the shared config.toml; relative paths resolve against its directory."""
    p = Path(path).resolve() if path else DEFAULT_CONFIG
    try:
        with open(p, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ValueError(f"config not found: {p}") from None
    if "roi_features" not in data:
        raise ValueError(f"{p}: missing [roi_features] section")
    cfg = data["roi_features"]
    cfg["_root"] = p.parent
    cfg["_config_path"] = p
    for key in ("events_dir", "participants_csv", "rois_csv", "features_spec", "spec", "out_dir"):
        if key not in cfg.get("paths", {}):
            raise ValueError(f"config [roi_features.paths] is missing {key!r}")
    return cfg


def cfg_path(cfg: dict, key: str) -> Path:
    return Path(cfg["_root"]) / cfg["paths"][key]


def load_features_module(path: Path = FUNCS_PATH):
    """Import roi_feature_funcs.py (this directory) as module `roi_feature_funcs`."""
    name = "roi_feature_funcs"
    if name in sys.modules and Path(sys.modules[name].__file__).resolve() == Path(path).resolve():
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def load_rspec(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        r = yaml.safe_load(fh)
    if r["assignment"]["saccade"] not in ("launch", "landing", "start_point", "none"):
        raise ValueError(f"roi_features.yaml: unknown assignment.saccade {r['assignment']['saccade']!r}")
    if r["gaps"] not in ("adjacent", "literal"):
        raise ValueError(f"roi_features.yaml: unknown gaps {r['gaps']!r}")
    cap = r.get("min_events_cap")
    if cap is not None and (not isinstance(cap, int) or cap < 1):
        raise ValueError(f"roi_features.yaml: min_events_cap must be a positive integer or null, got {cap!r}")
    if r["box"] not in ("padded", "tight"):
        raise ValueError(f"roi_features.yaml: unknown box {r['box']!r}")
    return r


def load_rois(path: Path, rspec: dict) -> pd.DataFrame:
    rois = pd.read_csv(path, keep_default_na=False)
    rois = rois[rois.level.isin(rspec["levels"])].copy()
    unknown = sorted(set(rois.stimulus) - set(rspec["stimulus_to_task"]))
    if unknown:
        raise ValueError(f"stimuli in rois.csv without a task in roi_features.yaml: {unknown}")
    rois["task"] = rois.stimulus.map(rspec["stimulus_to_task"])
    return rois.reset_index(drop=True)


# ------------------------------------------------------------------ assignment
def _in_box(x, y, box) -> np.ndarray:
    x0, y0, x1, y1 = box
    with np.errstate(invalid="ignore"):
        return (x >= x0) & (x < x1) & (y >= y0) & (y < y1)


def roi_masks(evt: pd.DataFrame, rois: pd.DataFrame, rspec: dict, F) -> np.ndarray:
    """Boolean matrix (n_rois, n_events): event i of the task (evt order) belongs to ROI r."""
    n = len(evt)
    cols = ["px0", "py0", "px1", "py1"] if rspec["box"] == "padded" else ["x0", "y0", "x1", "y1"]
    boxes = rois[cols].to_numpy(float)
    is_fix = (evt["event_type"] == F.FIX).to_numpy()
    is_sac = (evt["event_type"] == F.SAC).to_numpy()
    fx, fy = evt["fix_x_mcs"].to_numpy(float), evt["fix_y_mcs"].to_numpy(float)
    m = np.zeros((len(boxes), n), dtype=bool)
    for r, b in enumerate(boxes):
        m[r] = is_fix & _in_box(fx, fy, b)
    mode = rspec["assignment"]["saccade"]
    if mode in ("launch", "landing") and n:
        fix_pos = np.flatnonzero(is_fix)
        if len(fix_pos):
            idx = np.arange(n)
            if mode == "launch":   # last fixation at or before each row
                k = np.searchsorted(fix_pos, idx, side="right") - 1
                ok = k >= 0
            else:                  # first fixation at or after each row
                k = np.searchsorted(fix_pos, idx, side="left")
                ok = k < len(fix_pos)
            src = np.where(ok, fix_pos[np.clip(k, 0, len(fix_pos) - 1)], -1)
            sel = is_sac & ok
            m[:, sel] = m[:, src[sel]]
    elif mode == "start_point":
        sx = evt["start_gaze_point_x_adcs_px"].to_numpy(float) - evt["start_media_pos_x_adcs_px"].to_numpy(float)
        sy = evt["start_gaze_point_y_adcs_px"].to_numpy(float) - evt["start_media_pos_y_adcs_px"].to_numpy(float)
        for r, b in enumerate(boxes):
            m[r] |= is_sac & _in_box(sx, sy, b)
    return m


# ------------------------------------------------------------------ ROI context and gap rule
def make_task_ctx(F, sub, task, spec, spm, spd, adj, cap=None):
    """TaskCtx on the ROI events; with adj (bool, len n-1) only adjacent gaps are kept;
    cap lowers the minimum-event thresholds (roi_feature_funcs._n)."""
    c = F.TaskCtx(sub, task, spec, spm, spd)
    c.adj = adj
    c.min_n_cap = cap
    if adj is not None and len(sub) >= 2:
        st, en = sub["start_ms"].to_numpy(float), sub["end_ms"].to_numpy(float)
        g = (st[1:] - en[:-1])[adj]
        c.gaps = g[~np.isnan(g)]
    return c


def _blink_mask(c):
    st, en = c.ev["start_ms"].to_numpy(float), c.ev["end_ms"].to_numpy(float)
    g = st[1:] - en[:-1]
    m = np.isfinite(g) & (g >= 75) & (g <= 500)
    if c.adj is not None:
        m &= c.adj
    return st, en, m


def _blink_starts_roi(c):
    if c.n_events < 2:
        return np.array([])
    _, en, m = _blink_mask(c)
    return en[:-1][m]


def make_overrides(F) -> dict:
    """Gap-rule versions of the task functions that read event times directly (same math otherwise)."""

    def blink_interval_cv(c):
        s = _blink_starts_roi(c)
        return F._sd_over_mean(np.diff(s)) if len(s) >= F._n(c, 4) else NAN

    def blink_burst_rate(c):
        s = _blink_starts_roi(c)
        minutes = (c.t1 - c.t0) / 60000.0
        if len(s) < F._n(c, 3) or not np.isfinite(minutes) or minutes <= 0:
            return NAN
        return float((np.diff(s) < 2000.0).sum() / minutes)

    def blink_rate_trend(c):
        g = c.gaps[(c.gaps >= 75) & (c.gaps <= 500)]
        if len(g) < F._n(c, 3) or not np.isfinite(c.t0) or c.t1 <= c.t0:
            return NAN
        st, en, m = _blink_mask(c)
        mid = (en[:-1][m] + st[1:][m]) / 2.0
        width = (c.t1 - c.t0) / 4.0
        idx = np.clip(np.floor((mid - c.t0) / width).astype(int), 0, 3)
        rates = np.bincount(idx, minlength=4).astype(float) / (width / 60000.0)
        if np.ptp(rates) == 0:
            return NAN
        return F._spearman(np.arange(1, 5, dtype=float), rates)

    def post_blink_fix_dur(c):
        if c.n_events < 2:
            return NAN
        st, _, m = _blink_mask(c)
        fix_st = c.fix["start_ms"].to_numpy(float)
        fix_dur = c.fix["duration_ms"].to_numpy(float)
        ok = ~np.isnan(fix_st)
        fix_st, fix_dur = fix_st[ok], fix_dur[ok]
        if fix_st.size == 0:
            return NAN
        vals, seen = [], set()
        for i in np.flatnonzero(m):
            threshold = st[i + 1]
            j = int(np.argmax(fix_st >= threshold))
            if fix_st[j] < threshold or j in seen:
                continue
            seen.add(j)
            if np.isnan(fix_dur[j]):
                continue
            vals.append(float(fix_dur[j]))
        return float(np.mean(vals)) if len(vals) >= F._n(c, 3) else NAN

    return {"blink_interval_cv": blink_interval_cv, "blink_burst_rate": blink_burst_rate,
            "blink_rate_trend": blink_rate_trend, "post_blink_fix_dur": post_blink_fix_dur}


def roi_feature_values(F, spec, rspec, sub, task, spm, spd, adj, overrides) -> dict:
    """The 198 values for one ROI event table `sub` (task-ordered rows of one task)."""
    tasks = spec["globals"]["input"]["tasks"]
    cap = rspec.get("min_events_cap")
    c = make_task_ctx(F, sub, task, spec, spm, spd, adj, cap)
    out = {}
    for fam in spec["task_families"]:
        name = fam["name"]
        if not rspec["apply_all_families"] and task not in fam.get("tasks", tasks):
            out[name] = NAN
            continue
        fn = overrides.get(name, F.TASK_FUNCS[name])
        out[name] = F._f(fn(c))
    s = F.SessionCtx(sub, tasks)
    s.min_n_cap = cap
    if adj is not None:
        s.gaps = c.gaps
    for cf in spec["common_features"]:
        name = cf["name"]
        if name in F.DERIVED_COMMON:   # session sum over tasks -> the ROI's own value
            out[name] = out[F.DERIVED_COMMON[name]]
        else:
            out[name] = F._f(F.COMMON_FUNCS[name](s))
    return out


# ------------------------------------------------------------------ per session
def prepare_events(F, events: pd.DataFrame, spec: dict):
    """Same filtering, ordering and pupil columns as features.compute_session_features."""
    tasks = spec["globals"]["input"]["tasks"]
    ev = events[events["trial_id"].isin(tasks)]
    parts = [ev[ev["trial_id"] == t].sort_values(["start_ms", "end_ms"], kind="mergesort") for t in tasks]
    ev = pd.concat(parts, ignore_index=True)
    ev = F.add_pupil_columns(ev)
    spm = F.session_pupil_median(ev[ev["event_type"] == F.FIX])
    spd = F.session_px_per_deg(F.SessionCtx(ev, tasks))
    return ev, spm, spd


def session_rows(F, spec, rspec, events: pd.DataFrame, rois: pd.DataFrame) -> list[dict]:
    """One dict per ROI (rois order): ROI columns, counts and the 198 features."""
    ev, spm, spd = prepare_events(F, events, spec)
    overrides = make_overrides(F) if rspec["gaps"] == "adjacent" else {}
    rows = []
    for task, rt in rois.groupby("task", sort=False):
        evt = ev[ev["trial_id"] == task].reset_index(drop=True)
        masks = roi_masks(evt, rt, rspec, F)
        is_fix = (evt["event_type"] == F.FIX).to_numpy()
        empty = None
        for (_, roi), m in zip(rt.iterrows(), masks):
            pos = np.flatnonzero(m)
            base = {k: roi[k] for k in ROI_COLS}
            base.update(n_events=len(pos), n_fix=int(is_fix[pos].sum()), n_sacc=int(len(pos) - is_fix[pos].sum()))
            if len(pos) == 0:
                if empty is None:
                    empty = roi_feature_values(F, spec, rspec, evt.iloc[0:0], task, spm, spd,
                                               np.zeros(0, bool) if overrides else None, overrides)
                vals = empty
            else:
                adj = (np.diff(pos) == 1) if rspec["gaps"] == "adjacent" else None
                vals = roi_feature_values(F, spec, rspec, evt.iloc[pos], task, spm, spd, adj, overrides)
            rows.append({**base, **vals})
    return rows


# ------------------------------------------------------------------ driver
_W: dict = {}


def _init_worker(cfg):
    F = load_features_module()
    _W.update(F=F, spec=F.load_spec(cfg_path(cfg, "features_spec")), rspec=load_rspec(cfg_path(cfg, "spec")),
              rois=load_rois(cfg_path(cfg, "rois_csv"), load_rspec(cfg_path(cfg, "spec"))),
              events_dir=cfg_path(cfg, "events_dir"))


def _one_session(meta: dict) -> list[dict]:
    F = _W["F"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        events = F.read_events(_W["events_dir"] / f"{meta['session_id']}.csv")
        rows = session_rows(F, _W["spec"], _W["rspec"], events, _W["rois"])
    return [{**meta, **r} for r in rows]


def read_participants(F, cfg, sessions=None) -> pd.DataFrame:
    meta = pd.read_csv(cfg_path(cfg, "participants_csv"), usecols=F.META_COLUMNS)[F.META_COLUMNS]
    if sessions:
        missing = sorted(set(sessions) - set(meta.session_id))
        if missing:
            raise ValueError(f"sessions not in participants.csv: {missing}")
        meta = meta[meta.session_id.isin(sessions)]
    d = cfg_path(cfg, "events_dir")
    missing = [s for s in meta.session_id if not (d / f"{s}.csv").exists()]
    if missing:
        raise ValueError(f"event files missing in {d}: {missing[:10]}")
    meta = meta.copy()
    meta["group_code"] = meta["group_code"].astype("Int64")
    return meta


def feature_dictionary(F, spec, rspec) -> pd.DataFrame:
    tasks = spec["globals"]["input"]["tasks"]
    recs = []
    for d in spec["task_families"]:
        appl = d.get("tasks", tasks) if not rspec["apply_all_families"] else tasks
        note = "ROI events of the task"
        if d["name"] in GAP_FEATURES and rspec["gaps"] == "adjacent":
            note = "ROI events; only gaps between events adjacent in the task"
        recs.append((d, "task", ";".join(appl), note))
    for d in spec["common_features"]:
        if d["name"] in F.DERIVED_COMMON:
            note = f"equals {F.DERIVED_COMMON[d['name']]} of the ROI (session sum not applicable)"
        elif d["name"] in ("blink_rate_kd_vs_reading_diff", "kd_card_movement_similarity"):
            note = "needs several tasks; NaN for a single ROI"
        elif d["name"] in GAP_FEATURES and rspec["gaps"] == "adjacent":
            note = "session function on ROI events; only gaps between events adjacent in the task"
        else:
            note = "session function on ROI events"
        recs.append((d, "common", ";".join(tasks), note))
    return pd.DataFrame([{
        "name": d["name"], "family": d["family"], "source_scope": scope, "applicable_tasks": appl,
        "formula": F._norm(d["formula"]), "unit": d["unit"], "min_events": F._norm(d["min_events"]),
        "missing_value_handling": F._norm(d["missing_value_handling"]), "roi_rule": note,
        "roi_min_events_cap": rspec.get("min_events_cap"),
    } for d, scope, appl, note in recs])


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def run(cfg: dict, sessions=None, out: Path | None = None, workers: int | None = None) -> dict:
    F = load_features_module()
    spec = F.load_spec(cfg_path(cfg, "features_spec"))
    F.assert_registry_complete(spec)
    rspec = load_rspec(cfg_path(cfg, "spec"))
    rois = load_rois(cfg_path(cfg, "rois_csv"), rspec)
    names = [f["name"] for f in spec["task_families"]] + [f["name"] for f in spec["common_features"]]
    if len(names) != 198 or len(set(names)) != 198:
        raise ValueError(f"expected 198 unique catalogue entries, got {len(set(names))}")
    meta = read_participants(F, cfg, sessions)
    default_out = cfg_path(cfg, "out_dir").resolve()
    out = Path(out).resolve() if out else default_out
    if sessions and out == default_out:
        raise ValueError("--sessions needs --out pointing outside the default out_dir")
    out.mkdir(parents=True, exist_ok=True)

    metas = meta.to_dict("records")
    workers = workers or min(len(metas), os.cpu_count() or 1)
    if workers > 1:
        with ProcessPoolExecutor(workers, mp_context=mp.get_context("fork"),
                                 initializer=_init_worker, initargs=(cfg,)) as ex:
            results = list(ex.map(_one_session, metas, chunksize=1))
    else:
        _init_worker(cfg)
        results = [_one_session(m) for m in metas]
    table = pd.DataFrame([r for rs in results for r in rs], columns=F.META_COLUMNS + ROI_COLS + COUNT_COLS + names)
    table["group_code"] = table["group_code"].astype("Int64")
    vals = table[names].to_numpy(float)
    if np.isinf(vals).any():
        bad = [n for n, b in zip(names, np.isinf(vals).any(0)) if b]
        raise ValueError(f"infinite values in {bad}")

    ff = rspec["output"]["float_format"]
    files = {}
    for stim in rois.stimulus.unique():
        p = out / f"{Path(stim).stem}.csv"
        table[table.stimulus == stim].to_csv(p, index=False, float_format=ff)
        files[stim] = p
    fd = feature_dictionary(F, spec, rspec)
    fd.to_csv(out / "roi_feature_dictionary.csv", index=False)
    write_report(cfg, rspec, out, table, names, len(metas))
    return {"table": table, "files": files, "dictionary": fd}


def write_report(cfg, rspec, out, table, names, n_sessions):
    rep = ["# ROI feature run report", "",
           f"- time: {dt.datetime.now().isoformat(timespec='seconds')}"]
    for k in ("features_spec", "spec", "rois_csv"):
        rep.append(f"- {k}: {cfg_path(cfg, k)} (sha256 {_sha(cfg_path(cfg, k))})")
    rep.append(f"- feature functions: {FUNCS_PATH} (sha256 {_sha(FUNCS_PATH)})")
    rep += [f"- script: {Path(__file__).resolve()} (sha256 {_sha(Path(__file__))})",
            f"- config: {cfg['_config_path']} (sha256 {_sha(cfg['_config_path'])})",
            f"- events_dir: {cfg_path(cfg, 'events_dir')}",
            f"- rules: box={rspec['box']}, saccade={rspec['assignment']['saccade']}, gaps={rspec['gaps']}, "
            f"levels={rspec['levels']}, apply_all_families={rspec['apply_all_families']}, "
            f"min_events_cap={rspec.get('min_events_cap')}",
            f"- numpy {np.__version__}, pandas {pd.__version__}", "",
            f"Sessions: {n_sessions}. Rows: {len(table)}. Feature columns: {len(names)}.", "",
            "| stimulus | ROIs | rows | ROI rows with >= 1 fixation | median fixations per visited ROI |",
            "|---|---|---|---|---|"]
    for stim, d in table.groupby("stimulus", sort=False):
        vis = d[d.n_fix > 0]
        rep.append(f"| {stim} | {d.roi_id.nunique()} | {len(d)} | {len(vis)} ({len(vis) / len(d):.1%}) | "
                   f"{vis.n_fix.median() if len(vis) else NAN:.0f} |")
    nn = table[names].notna().mean().sort_values()
    rep += ["", f"Features with a value in no row (all NaN): {int((nn == 0).sum())}",
            "", "Share of rows with a value, per feature (lowest 30):", "",
            "| feature | share non-NaN |", "|---|---|"]
    rep += [f"| {k} | {v:.3f} |" for k, v in nn.head(30).items()]
    (out / "roi_features_run_report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--sessions", nargs="*", default=None)
    ap.add_argument("--out", default=None, help="output directory override (required with --sessions)")
    ap.add_argument("--workers", type=int, default=None, help="processes (default: CPU count)")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
        res = run(cfg, a.sessions, a.out, a.workers)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    t = res["table"]
    print(f"{t.session_id.nunique()} sessions, {len(t)} rows, 198 features")
    for stim, p in res["files"].items():
        print(f"  {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
