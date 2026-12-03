"""Smoke tests for the BEGAD_Original feature extractor.

Synthetic event tables use hand-computed expectations; the real-data test skips when
datasets/preprocessed_dataset is absent. The full v1 test suite is not ported.
"""
import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve()
spec = importlib.util.spec_from_file_location("features", HERE.parents[1] / "features.py")
F = importlib.util.module_from_spec(spec)
sys.modules["features"] = F
spec.loader.exec_module(F)

SPEC = F.load_spec(F.SPEC_PATH)
CONFIG_PATH = HERE.parents[3] / "config.toml"
NAN = float("nan")


# ---------------------------------------------------------------- helpers
def ev(task, etype, start, end, x=NAN, y=NAN, **kw):
    row = {c: NAN for c in F.EVENT_COLUMNS}
    row.update(trial_id=task, event_type=etype, start_ms=start, end_ms=end,
               duration_ms=end - start, fix_x_mcs=x, fix_y_mcs=y,
               start_validity_left=0, end_validity_left=0,
               start_validity_right=0, end_validity_right=0,
               pupil_left_valid=True, pupil_right_valid=True, xy_out_of_bounds=False)
    row.update(kw)
    return row


def table(rows):
    return pd.DataFrame(rows, columns=F.EVENT_COLUMNS)


def fixseq(task, pts, dur=100, step=1000, start0=0, **kw):
    return [ev(task, "Fixation", start0 + i * step, start0 + i * step + dur, x, y, **kw)
            for i, (x, y) in enumerate(pts)]


def pupil_fix(task, i, pupil, **kw):
    return ev(task, "Fixation", i * 1000, i * 1000 + 100, 100, 100,
              start_pupil_left=pupil, end_pupil_left=pupil,
              start_pupil_right=pupil, end_pupil_right=pupil, **kw)


def feats(rows):
    return F.compute_session_features(table(rows), SPEC)


def approx(v):
    return pytest.approx(v, rel=1e-9, abs=1e-12)


def make_project(tmp_path, n_sessions=2, extra_participant_columns=True):
    """Write a minimal [features] project with synthetic sessions; return its config path."""
    fdir = tmp_path / "file"
    fdir.mkdir()
    meta = []
    for i in range(n_sessions):
        sid = f"S{i}"
        rows = []
        for j in range(12):
            rows.append(pupil_fix("KD_2", j, 3.0 + 0.1 * j))
            rows[-1]["trial_id"] = "KD_2"
        pd.DataFrame(rows, columns=F.EVENT_COLUMNS).to_csv(fdir / f"{sid}.csv", index=False)
        meta.append({"session_id": sid, "subject_id": f"P{i}", "visit": "baseline",
                     "group": ["CN", "MCI", "AD"][i % 3], "group_code": i % 3,
                     "used_in_analysis": True})
    part = pd.DataFrame(meta)
    if extra_participant_columns:
        part["age"] = 70.0
        part["mmse"] = 25.0
    part.to_csv(tmp_path / "participants.csv", index=False)
    out = tmp_path / "out"
    cfg_text = f"""
[features.paths]
events_dir = "{fdir}"
participants_csv = "{tmp_path / 'participants.csv'}"
spec = "{F.SPEC_PATH}"
out_dir = "{out}"
"""
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(cfg_text)
    return cfg_path, fdir, out


# ---------------------------------------------------------------- structure
def test_spec_counts_order_and_registry():
    names = F.feature_names(SPEC)
    assert len(names) == 970 == SPEC["n_columns_total"]
    assert len(set(names)) == 970
    assert len(SPEC["task_families"]) == 177
    assert len(SPEC["common_features"]) == 21
    assert len(F.feature_defs(SPEC)) == 970

    defs = [d for d in F.feature_defs(SPEC) if d["scope"] == "task"]
    assert len(defs) == 949
    for d in defs:
        assert d["column"] == f"{d['base']}__{d['task']}"
    assert all("__" not in c["name"] for c in SPEC["common_features"])

    assert names[0] == "task_duration_s__KD_demo"
    assert names[5] == "task_duration_s__lukeminen_1"
    assert names.index("pupil_slope__lukeminen_1") == 185
    assert names[186] == "saccade_count__KD_demo"
    assert names[455] == "kd_quadrant_duration_std__KD_3"
    assert names[456] == "fix_dur_kurtosis__KD_demo"
    assert names[949] == "blink_rate_pm"
    assert names[-4:] == ["total_duration_s", "total_fixation_count",
                          "blink_rate_kd_vs_reading_diff", "kd_card_movement_similarity"]
    F.assert_registry_complete(SPEC)


def test_task_applicability():
    tasks = SPEC["globals"]["input"]["tasks"]
    defs = [(d["base"], d["task"]) for d in F.feature_defs(SPEC) if d["scope"] == "task"]
    reading = {"lukeminen_harj", "lukeminen_1"}
    kd = {"KD_demo", "KD_1", "KD_2", "KD_3"}
    assert len([f for f in SPEC["task_families"] if "tasks" not in f]) == 142
    assert len([f for f in SPEC["task_families"] if set(f.get("tasks", [])) == reading]) == 20
    assert len([f for f in SPEC["task_families"] if set(f.get("tasks", [])) == kd]) == 14
    assert len([f for f in SPEC["task_families"] if f.get("tasks") == ["lukeminen_1"]]) == 1
    for fam in ("reading_return_sweep_amplitude_mean", "line_revisit_rate", "blink_dur_cv"):
        assert {t for b, t in defs if b == fam} == reading
    for fam in ("kd_quadrant_transition_count", "kd_row_landing_x"):
        assert {t for b, t in defs if b == fam} == kd
    assert {t for b, t in defs if b == "long_loss_dur_mean"} == {"lukeminen_1"}
    out = feats([ev("KD_1", "Fixation", 0, 100, 100, 62),
                 ev("lukeminen_1", "Fixation", 0, 100, 100, 62)])
    assert "line_revisit_rate__KD_1" not in out
    assert "line_revisit_rate__lukeminen_1" in out
    assert "long_loss_dur_mean__lukeminen_harj" not in out


# ---------------------------------------------------------------- hand-computed math
def test_hand_computed_fixation_and_pupil_features():
    rows = [pupil_fix("KD_2", i, 3.0 + 0.1 * i) for i in range(12)]
    o = feats(rows)
    assert o["task_duration_s__KD_2"] == approx(11.1)
    assert o["fix_count__KD_2"] == 12
    assert o["fix_dur_mean__KD_2"] == approx(100.0)
    assert o["fix_dur_cv__KD_2"] == approx(0.0)
    assert o["pupil_median_mm"] == approx(3.55)
    assert math.isnan(o["task_duration_s__KD_1"])
    assert math.isnan(o["sacc_amp_mean__KD_2"])          # no saccades


KD1_PTS = [(100, 62), (200, 62), (300, 62), (250, 62), (260, 62), (500, 80),
           (60, 130), (160, 130), (160, 62), (300, 62), (40, 62)]


def test_hand_computed_transition_features():
    o = feats(fixseq("KD_1", KD1_PTS))
    assert o["rs_count__KD_1"] == 1
    assert o["regression_prop__KD_1"] == approx(2 / 9)
    assert o["refix_prop__KD_1"] == approx(1 / 9)
    assert o["ilr_prop__KD_1"] == approx(1 / 9)
    assert o["prog_amp_px__KD_1"] == approx(np.mean([100, 100, 240, 100, 140]))
    assert math.isnan(o["reg_amp_px__KD_1"])             # 2 regressions < 3


KD2_PTS = [(50, 20), (200, 20), (350, 20), (600, 20), (60, 82), (40, 82), (400, 82),
           (650, 82), (45, 144), (150, 144), (300, 144), (620, 144)]


def test_hand_computed_return_sweeps():
    o = feats(fixseq("KD_2", KD2_PTS))
    assert o["rs_count__KD_2"] == 2
    assert o["rs_landing_x__KD_2"] == approx((22 + 7) / 2 / 656)
    assert o["rs_launch_x__KD_2"] == approx((94 + 44) / 2 / 656)
    assert o["rs_corrective_prop__KD_2"] == approx(0.5)
    assert o["fix_per_line_median__KD_2"] == approx(4)


def test_gap_common_features_are_within_task():
    rows = [
        ev("KD_1", "Fixation", 0, 100, 100, 62),
        ev("KD_1", "Fixation", 200, 300, 100, 62),       # gap 100 ms -> blink
        ev("KD_1", "Fixation", 400, 500, 100, 62),       # gap 100 ms -> blink
        ev("KD_1", "Fixation", 600, 700, 100, 62),       # gap 100 ms -> blink
        ev("KD_1", "Fixation", 1400, 1500, 100, 62),     # gap 700 ms -> long loss
    ]
    o = feats(rows)
    assert o["blink_rate_pm"] == approx(3 / (1500 / 60000))
    assert o["blink_dur_mean"] == approx(100.0)
    assert o["long_loss_frac"] == approx(700 / 1500)


# ---------------------------------------------------------------- metadata isolation / IO
def test_compute_rejects_metadata_columns():
    assert set(F.EVENT_COLUMNS).isdisjoint(F.FORBIDDEN_COLUMNS)
    df = table(fixseq("KD_2", [(100, 100)]))
    df["group"] = "AD"
    with pytest.raises(ValueError):
        F.compute_session_features(df, SPEC)


def test_read_events_reads_only_event_columns(tmp_path, monkeypatch):
    df = table(fixseq("KD_2", [(100, 100), (200, 100)]))
    df["group"] = "AD"
    df["mmse"] = 20.0
    df["subject_id"] = "X"
    p = tmp_path / "S0.csv"
    df.to_csv(p, index=False)
    seen = {}
    real = F.pd.read_csv

    def spy(filepath, *args, **kwargs):
        seen["usecols"] = kwargs.get("usecols")
        return real(filepath, *args, **kwargs)

    monkeypatch.setattr(F.pd, "read_csv", spy)
    loaded = F.read_events(p)
    assert seen["usecols"] == F.EVENT_COLUMNS
    assert list(loaded.columns) == F.EVENT_COLUMNS


def test_writer_synthetic_end_to_end(tmp_path, monkeypatch):
    cfg_path, fdir, out = make_project(tmp_path, n_sessions=2)
    seen = {}
    real = F.pd.read_csv

    def spy(filepath, *args, **kwargs):
        if str(filepath).endswith("participants.csv"):
            seen["usecols"] = kwargs.get("usecols")
        return real(filepath, *args, **kwargs)

    monkeypatch.setattr(F.pd, "read_csv", spy)
    cfg = F.load_config(cfg_path)
    tbl = F.write_feature_outputs(cfg)

    assert seen["usecols"] == F.META_COLUMNS
    assert tbl.shape == (2, 976)
    assert list(tbl.columns) == F.META_COLUMNS + F.feature_names(SPEC)
    assert tbl["group_code"].dtype.kind == "i"
    disk = pd.read_csv(out / "participant_features.csv")
    assert disk.shape == (2, 976)
    assert len(pd.read_csv(out / "feature_dictionary.csv")) == 970
    report = (out / "features_run_report.md").read_text()
    assert "Rows: 2" in report
    assert "Infinite values: 0" in report


def test_cli_subset_safety(tmp_path):
    cfg_path, _, out = make_project(tmp_path, n_sessions=2)
    with pytest.raises(SystemExit) as exc:
        F.main(["--config", str(cfg_path), "--sessions", "S0"])
    assert exc.value.code == 2
    assert not out.exists()

    # subset cannot target the default out dir (ValueError -> exit code 2, not parser error)
    assert F.main(["--config", str(cfg_path), "--sessions", "S0", "--out", str(out)]) == 2
    assert not out.exists()

    subset = tmp_path / "subset"
    assert F.main(["--config", str(cfg_path), "--sessions", "S0",
                   "--out", str(subset)]) == 0
    assert pd.read_csv(subset / "participant_features.csv").shape == (1, 976)

    assert F.main(["--config", str(cfg_path), "--sessions", "NOPE",
                   "--out", str(tmp_path / "x")]) == 2


def test_real_config_has_features_section():
    cfg = F.load_config(CONFIG_PATH)
    for key in ("events_dir", "participants_csv", "spec", "out_dir"):
        assert F._p(cfg, key)
    assert F._p(cfg, "spec").is_file()


# ---------------------------------------------------------------- real data (skips if absent)
def test_real_data_beg101_and_beg214():
    cfg = F.load_config(CONFIG_PATH)
    file_dir = F._p(cfg, "events_dir")
    if not (file_dir / "BEG-101.csv").is_file():
        pytest.skip("preprocessed dataset not available")
    o = F.compute_session_features(F.read_events(file_dir / "BEG-101.csv"), SPEC)
    assert len(o) == 970
    assert o["task_duration_s__KD_demo"] == approx(14.161)
    assert o["fix_count__KD_demo"] == 44
    assert o["fix_dur_mean__KD_demo"] == approx(248.11363636363637)
    assert o["rs_count__KD_1"] == 7
    assert o["pupil_median_mm"] == approx(2.3775)
    assert o["total_duration_s"] == approx(197.90999999999997)
    if (file_dir / "BEG-214.csv").is_file():
        b = F.compute_session_features(F.read_events(file_dir / "BEG-214.csv"), SPEC)
        assert not math.isnan(b["sacc_amp_mean__KD_1"])   # amplitude_deg is exported here
