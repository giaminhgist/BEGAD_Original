"""Tests for src/ROI_Features/roi_features.py. Real-data tests skip when the inputs are absent."""
import importlib.util
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve()
_s = importlib.util.spec_from_file_location("roi_features", HERE.parents[1] / "roi_features.py")
R = importlib.util.module_from_spec(_s)
sys.modules["roi_features"] = R
_s.loader.exec_module(R)

CFG = R.load_config(HERE.parents[3] / "config.toml")
F = R.load_features_module()
SPEC = F.load_spec(R.cfg_path(CFG, "features_spec"))
RSPEC = R.load_rspec(R.cfg_path(CFG, "spec"))
TASKS = SPEC["globals"]["input"]["tasks"]
EV_DIR = R.cfg_path(CFG, "events_dir")
REF = R.cfg_path(CFG, "events_dir").parents[1] / "features" / "participant_features.csv"
SID = "BEG-101"
real = pytest.mark.skipif(not (EV_DIR / f"{SID}.csv").exists() or not R.cfg_path(CFG, "rois_csv").exists(),
                          reason="preprocessed events or ROI table missing")


def ev_rows(rows):
    """Minimal event table: rows = (type, start, end, x, y); other event columns NaN."""
    recs = []
    for t, s, e, x, y in rows:
        r = {c: np.nan for c in F.EVENT_COLUMNS}
        r.update(trial_id="KD_1", event_type=t, start_ms=s, end_ms=e, duration_ms=e - s, fix_x_mcs=x, fix_y_mcs=y)
        recs.append(r)
    return pd.DataFrame(recs)[F.EVENT_COLUMNS]


ROIS = pd.DataFrame({"x0": [0, 50], "y0": [0, 0], "x1": [50, 100], "y1": [50, 50],
                     "px0": [0, 50], "py0": [0, 0], "px1": [50, 100], "py1": [50, 50]})


def test_198_unique_names():
    names = [f["name"] for f in SPEC["task_families"]] + [f["name"] for f in SPEC["common_features"]]
    assert len(names) == len(set(names)) == 198


@pytest.mark.parametrize("mode,expected", [
    ("launch", [[1, 1, 0, 0, 0], [0, 0, 1, 1, 0]]),
    ("landing", [[1, 0, 0, 0, 0], [0, 1, 1, 0, 0]]),
    ("none", [[1, 0, 0, 0, 0], [0, 0, 1, 0, 0]]),
])
def test_saccade_assignment(mode, expected):
    evt = ev_rows([("Fixation", 0, 100, 10, 10), ("Saccade", 100, 130, np.nan, np.nan),
                   ("Fixation", 130, 300, 60, 10), ("Saccade", 300, 320, np.nan, np.nan),
                   ("Fixation", 320, 400, 10, 90)])     # last fixation outside both boxes
    m = R.roi_masks(evt, ROIS, {**RSPEC, "assignment": {"saccade": mode}}, F)
    assert m.astype(int).tolist() == expected


def test_box_half_open():
    evt = ev_rows([("Fixation", 0, 100, 50, 10), ("Fixation", 100, 200, 49.9, 10), ("Fixation", 200, 300, 100, 10)])
    m = R.roi_masks(evt, ROIS, RSPEC, F)
    assert m.astype(int).tolist() == [[0, 1, 0], [1, 0, 0]]


def test_adjacent_gap_rule_drops_time_away():
    # ROI events at task positions 0,1 and 3,4: gap 1->3 (200 ms, blink-sized) is time away, not a blink.
    sub = ev_rows([("Fixation", 0, 100, 10, 10), ("Fixation", 400, 500, 10, 10),
                   ("Fixation", 700, 800, 10, 10), ("Fixation", 1000, 1100, 10, 10)])
    adj = np.array([True, False, True])
    c = R.make_task_ctx(F, sub, "KD_1", SPEC, np.nan, np.nan, adj)
    assert c.gaps.tolist() == [300.0, 200.0]
    c2 = R.make_task_ctx(F, sub, "KD_1", SPEC, np.nan, np.nan, None)
    assert c2.gaps.tolist() == [300.0, 200.0, 200.0]


def test_threshold_cap():
    class C:
        pass
    c = C()
    assert F._n(c, 10) == 10                      # no cap: task-level threshold
    c.min_n_cap = 2
    assert (F._n(c, 10), F._n(c, 3), F._n(c, 2), F._n(c, 1)) == (2, 2, 2, 1)
    sub = ev_rows([("Fixation", 0, 100, 10, 10), ("Fixation", 150, 400, 20, 10)])
    sub = F.add_pupil_columns(sub)
    lo = R.roi_feature_values(F, SPEC, RSPEC, sub, "KD_1", np.nan, np.nan, np.array([True]), R.make_overrides(F))
    hi = R.roi_feature_values(F, SPEC, {**RSPEC, "min_events_cap": None}, sub, "KD_1", np.nan, np.nan,
                              np.array([True]), R.make_overrides(F))
    assert RSPEC["min_events_cap"] == 2
    assert lo["fix_dur_mean"] == pytest.approx(175.0) and np.isnan(hi["fix_dur_mean"])
    assert np.isnan(lo["scanpath_recurrence_rate"])   # needs >= 3 fixations whatever the cap


@real
def test_whole_task_roi_equals_task_features():
    """With every task event in the 'ROI' and no threshold cap, the ROI code (roi_feature_funcs.py)
    must reproduce datasets/features exactly."""
    if not REF.exists():
        pytest.skip("datasets/features/participant_features.csv missing")
    ref = pd.read_csv(REF).set_index("session_id")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ev, spm, spd = R.prepare_events(F, F.read_events(EV_DIR / f"{SID}.csv"), SPEC)
        ov = R.make_overrides(F)
        for t in TASKS:
            evt = ev[ev.trial_id == t].reset_index(drop=True)
            v = R.roi_feature_values(F, SPEC, {**RSPEC, "min_events_cap": None}, evt, t, spm, spd,
                                     np.ones(max(len(evt) - 1, 0), bool), ov)
            for fam in SPEC["task_families"]:
                if t in fam.get("tasks", TASKS):
                    a, b = v[fam["name"]], ref.at[SID, f"{fam['name']}__{t}"]
                    assert (np.isnan(a) and np.isnan(b)) or np.isclose(a, b, rtol=1e-9), (t, fam["name"], a, b)


@real
def test_subset_run_outputs(tmp_path):
    res = R.run(CFG, [SID], tmp_path, workers=1)
    t = res["table"]
    rois = R.load_rois(R.cfg_path(CFG, "rois_csv"), RSPEC)
    assert len(t) == len(rois) and t.roi_id.tolist() == rois.roi_id.tolist()
    assert len(res["dictionary"]) == 198 and (tmp_path / "roi_features_run_report.md").exists()
    for stim, p in res["files"].items():
        d = pd.read_csv(p)
        assert d.shape[1] == 6 + len(R.ROI_COLS) + len(R.COUNT_COLS) + 198
        assert (d.stimulus == stim).all()
    # counts agree with the features; empty ROIs have NaN features and zero counts
    vis = t[t.n_fix > 0]
    assert (vis.fix_count == vis.n_fix).all()
    assert t.loc[t.n_events == 0, "fix_dur_mean"].isna().all()
    # task-restricted families are NaN on other tasks
    assert t.loc[t.task.str.startswith("KD"), "line_revisit_rate"].isna().all()
    # fixations of word ROIs of a line add up to the line ROI (padded word boxes tile the line box)
    lk = t[t.task == "lukeminen_1"]
    words = lk[lk.level == "word"].groupby("line").n_fix.sum()
    lines = lk[lk.level == "line"].set_index("line").n_fix
    assert (words == lines.loc[words.index]).all()


def test_subset_requires_out():
    with pytest.raises(ValueError):
        R.run(CFG, [SID], None)
