"""Tests for build_dataset. Integration tests need the raw data and reference dataset on disk."""
import csv
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from begad_original import build_dataset as bd

CONFIG = Path(__file__).resolve().parents[1] / "config.toml"


@pytest.fixture(scope="module")
def cfg():
    return bd.load_config(CONFIG)


@pytest.mark.parametrize("name,key,second", [
    ("201", ("BEG", 201), False),
    ("BEG450", ("BEG", 450), False),
    ("BEGCO-004 20.6.2018 RM", ("BEGCO", 4), False),
    ("BEGCO-004,2 20.6.2018 RM", ("BEGCO", 4), False),
    ("BEGMCI-015, 1.8.2018 MK", ("BEGMCI", 15), False),
    ("BEGAD019 II", ("BEGAT", 19), True),
    ("BEGAD-006 II", ("BEGAT", 6), True),
    ("BEGCo-029 II", ("BEGCO", 29), True),
    ("BEGAD-001", ("BEGAT", 1), False),
    ("230_3", ("BEG", 230), False),
    ("302-2", ("BEG", 302), False),
    ("BEGAT-001 4.7.2018 LJ", ("BEGAT", 1), False),
    ("BEG 27.7.2018 LP", None, False),
    ("Rec 01", None, False),
    ("testi22", None, False),
    ("Sami_BRIO2", None, False),
    ("BEG 1/8/2018", None, False),
    ("BEG-012/3", None, False),
    ("BEGCO-007 ii", ("BEGCO", 7), True),
    ("BEGCO-007_II", ("BEGCO", 7), True),
    ("BEGCO-007,II 2019", ("BEGCO", 7), True),
    ("BEGCO-007 III", ("BEGCO", 7), False),
    ("BEG-007 xiii", ("BEG", 7), False),
])
def test_parse_name(cfg, name, key, second):
    assert bd.parse_name(name, cfg) == (key, second)


def test_numeric_coercion(cfg):
    cog = bd.load_cogdata(cfg, [])
    assert cog["cdr_global"].dropna().isin([0, 0.5, 1, 2]).all()
    assert cog["age"].notna().sum() > 200 and cog["cog_id"].is_unique


def reference_dir(cfg) -> Path:
    """reference_dir from config, resolved against the config directory when relative."""
    d = Path(cfg["paths"]["reference_dir"])
    return d if d.is_absolute() else Path(cfg["_root"]) / d


def first_row_duration(path: Path) -> float:
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.reader(f)
        header, row = next(r), next(r)
    return float(row[header.index("RecordingDuration")])


@pytest.fixture(scope="module")
def built(cfg, tmp_path_factory):
    cfg = {**cfg, "paths": {**cfg["paths"], "out_dir": str(tmp_path_factory.mktemp("out"))}}
    return bd.build_metadata(cfg)


def test_outputs(built):
    part, pairs, rep = built
    assert part.session_id.is_unique
    assert set(part.visit) == {"baseline", "followup"}
    assert len(pairs) == 44
    assert set(rep.level) <= {"info", "warning", "error"}
    assert not (rep.level == "error").any(), rep[rep.level == "error"].to_string()
    chosen = part.dropna(subset=["recording_id"])
    assert chosen.recording_id.is_unique


def test_chosen_recording_matches_reference(cfg, built):
    """Every session with a reference file must resolve to the recording used there (+-tolerance)."""
    part, _, _ = built
    ref_dir, pattern = reference_dir(cfg), cfg["paths"]["reference_pattern"]
    if not ref_dir.exists():
        pytest.skip("reference dataset not available")
    tol, bad, checked, with_ref = cfg["resolution"]["match_tolerance_ms"], [], 0, 0
    for _, r in part.iterrows():
        ref = ref_dir / pattern.format(session_id=r.session_id)
        if not ref.exists():
            continue
        with_ref += 1
        if pd.isna(r.recording_id):
            bad.append((r.session_id, "no recording matched"))
            continue
        checked += 1
        d = first_row_duration(ref)
        if pd.isna(r.duration_ms) or abs(r.duration_ms - d) > tol:
            bad.append((r.session_id, r.raw_recording_name, r.duration_ms, d))
    assert checked == with_ref > 0      # every session with a reference file matches
    assert not bad, bad


# ---------------------------------------------------------------- Part 1 unit tests

def test_group_label_case_insensitive(cfg):
    assert bd.group_label(" co ", cfg) == "CN" and bd.group_label("mci", cfg) == "MCI"
    assert bd.group_label("Probable dementia (to confirm)", cfg) == "UNKNOWN"


def test_sex_label(cfg):
    assert bd.sex_label(0.0, cfg) == "female" and bd.sex_label(1, cfg) == "male"
    assert pd.isna(bd.sex_label(float("nan"), cfg))


def _tsv(path, name, dur):
    path.write_text(f"RecordingName\tRecordingDuration\n{name}\t{dur}\n", encoding="utf-8")


def test_match_tsv_best_duration(cfg, tmp_path):
    """Two same-name recordings 1 ms apart: each TSV takes its closest duration whatever the file order."""
    _tsv(tmp_path / "a.tsv", "X", "1000.9")      # closer to rec2 (1001.0)
    _tsv(tmp_path / "b.tsv", "X", "1000.0")      # closer to rec1
    c = {**cfg, "_root": tmp_path, "paths": {**cfg["paths"], "tsv_dir": "."}, "resolution": {**cfg["resolution"], "match_tolerance_ms": 2}}
    rec = pd.DataFrame({"recording_id": ["r1", "r2"], "name": ["X", "X"], "duration_ms": [1000.0, 1001.0]})
    out = bd.match_tsv(c, rec, [])
    assert out == ["b.tsv", "a.tsv"]


def test_match_tsv_dir_outside_config_root(cfg, tmp_path):
    """tsv_dir given as an absolute path outside the config directory: stored path still resolves from _root."""
    root, data = tmp_path / "cfgdir", tmp_path / "data"
    root.mkdir(), data.mkdir()
    _tsv(data / "a.tsv", "X", "1000.0")
    c = {**cfg, "_root": root, "paths": {**cfg["paths"], "tsv_dir": str(data)}, "resolution": {**cfg["resolution"], "match_tolerance_ms": 2}}
    rec = pd.DataFrame({"recording_id": ["r1"], "name": ["X"], "duration_ms": [1000.0]})
    out = bd.match_tsv(c, rec, [])
    assert out == [str(Path("..") / "data" / "a.tsv")]
    assert (root / out[0]).resolve() == (data / "a.tsv").resolve()


def _recs(rows):
    return pd.DataFrame(rows, columns=["recording_id", "name", "recording_date", "duration_ms", "is_second_visit", "key"])


def test_followup_second_visit_only_if_configured(cfg):
    recs = _recs([("a", "BEG-1 II", "2019-02-01", 200000.0, True, ("BEG", 1))])
    assert bd.pick_recording("BEG-1", "baseline", ("BEG", 1), recs, recs, cfg, []) is None
    assert bd.pick_recording("BEG-1", "followup", ("BEG", 1), recs, recs, cfg, []) is None
    c = {**cfg, "resolution": {**cfg["resolution"], "followup_allow_second_visit": True}}
    assert bd.pick_recording("BEG-1", "followup", ("BEG", 1), recs, recs, c, [])[0]["recording_id"] == "a"
    assert bd.pick_recording("BEG-1", "baseline", ("BEG", 1), recs, recs, c, []) is None


def test_override_is_validated(cfg):
    recs = _recs([("a", "BEG-2", "2019-02-01", 50000.0, False, ("BEG", 2)),
                  ("b", "BEG-3", "2019-02-01", 200000.0, False, ("BEG", 3))])
    c = {**cfg, "recording_overrides": {"BEG-2": {"name": "BEG-2"}, "BEG-9": {"name": "BEG-3"},
                                         "BEG-8": {"name": "BEG-3", "key_mismatch_ok": True}}}
    rep = []
    assert bd.pick_recording("BEG-2", "baseline", ("BEG", 2), recs, recs, c, rep) is None       # too short
    assert bd.pick_recording("BEG-9", "baseline", ("BEG", 9), recs, recs, c, rep) is None       # wrong key
    assert bd.pick_recording("BEG-8", "baseline", ("BEG", 8), recs, recs, c, rep) is not None   # waived
    assert [r[0] for r in rep] == ["error", "error"]


def test_duplicate_recording_not_assigned_twice(cfg):
    rec = pd.DataFrame({"recording_id": ["r"], "name": ["BEG-5"], "recording_date": ["2020"], "duration_ms": [200000.0],
                        "tsv_path": ["x"], "audio_source": ["a"], "has_gaze": [True], "has_audio": [True],
                        "key": [("BEG", 5)], "is_second_visit": [False]})
    ses = pd.DataFrame({"session_id": ["BEG-5", "BEG-5b"], "subject_id": ["BEG-5"] * 2, "visit": ["baseline", "followup"],
                        "key": [("BEG", 5)] * 2, "used_in_analysis": [pd.NA, True]})
    rep = []
    out = bd.resolve_sessions(cfg, rec, ses, rep)
    assert out.recording_id.tolist()[0] == "r" and pd.isna(out.recording_id.tolist()[1])
    assert any(l == "error" and "already assigned" in m for l, _, m in rep)


def test_load_pairs_blank_ids(cfg, tmp_path):
    cols = list(cfg["pairs"]["columns"])
    df = pd.DataFrame([["BEG-1", "BEG-2", "CO", "CO", "yes", "yes", ""], [None, "BEG-4", "CO", "CO", "yes", "yes", ""],
                       ["BEG-5", " ", "CO", "CO", "yes", "yes", ""], [None] * 7], columns=cols)
    df.to_excel(tmp_path / "p.xlsx", index=False)
    c = {**cfg, "_root": tmp_path, "paths": {**cfg["paths"], "pairs_xlsx": "p.xlsx"}}
    rep = []
    x = bd.load_pairs(c, rep)
    assert x.followup_id.tolist() == ["BEG-1"]
    assert len(rep) == 2 and all(r[0] == "warning" for r in rep)


def test_cog_lookup_precedence_and_duplicates(cfg):
    cog = pd.DataFrame({"cog_id": ["A", "B", "OLD-1"], "cog_original_tag": ["B", "OLD-1", "OLD-1"]})
    c = {**cfg, "cogdata": {**cfg["cogdata"], "cog_id_alias": {"S1": "B", "S2": "OLD-1x", "S3": "Q"}}}
    assert bd.cog_lookup(c, cog, "A") == 0                       # own PotNumero first
    assert bd.cog_lookup(c, cog, "S1") == 1                      # alias as PotNumero beats alias as OriginalTag
    c2 = {**c, "cogdata": {**c["cogdata"], "cog_id_alias": {"S": "OLD-1"}}}
    assert bd.cog_lookup(c2, cog.drop(index=2), "S") == 1        # PotNumero 'OLD-1' absent -> tag match
    rep = []
    cog2 = cog.assign(cog_id=["A", "B", "C"])
    assert bd.cog_lookup(c2, cog2, "S", rep) == 1 and rep[0][0] == "error"   # 2 tag matches
    assert bd.cog_lookup(c, cog, "ZZ") is None


# ---------------------------------------------------------------- Part 2: gaze

NAN = float("nan")
ONE_TASK = pd.DataFrame({"task_idx": [0], "task_name": ["A"], "start_ms": [0.0], "end_ms": [1000.0]})
TASKS = pd.DataFrame({"task_idx": [0, 1], "task_name": ["A", "B"], "start_ms": [0.0, 10.0], "end_ms": [10.0, 100.0]})


def make_samples(rows, dt=3.0, t0=0.0):
    """rows: (type, index, gaze_x_mm, gaze_y_mm, validity) per sample; both eyes at (0, 0, 600) mm."""
    n = len(rows)
    d = pd.DataFrame({"t": t0 + np.arange(n) * dt, "media_name": "m", "etype": [r[0] for r in rows],
                      "fix_idx": [r[1] if r[0] == "Fixation" else NAN for r in rows],
                      "sac_idx": [r[1] if r[0] == "Saccade" else NAN for r in rows], "gdur": 10.0, "fpx": 5.0, "fpy": 6.0})
    gx = np.array([r[2] for r in rows], float)
    gy = np.array([r[3] for r in rows], float)
    for side in ("left", "right"):
        d[f"gaze_point_{side}_x_adcs_mm"], d[f"gaze_point_{side}_y_adcs_mm"] = gx, gy
        d[f"eye_pos_{side}_x_adcs_mm"], d[f"eye_pos_{side}_y_adcs_mm"], d[f"eye_pos_{side}_z_adcs_mm"] = 0.0, 0.0, 600.0
        d[f"validity_{side}"] = [r[4] for r in rows]
        d[f"pupil_{side}"] = 3.0
        d[f"distance_{side}"] = 600.0
    d["gaze_point_x_adcs_px"], d["gaze_point_y_adcs_px"] = gx * 3, gy * 3
    d["strict_average_gaze_point_x_adcs_mm"], d["strict_average_gaze_point_y_adcs_mm"] = gx, gy
    for name in bd.SAMPLE_NAMES:                                       # every other raw column present and non-empty
        if name not in d.columns:
            d[name] = 1.0
    return d


def test_snake_names():
    assert bd.snake("GazePointLeftX (ADCSpx)") == "gaze_point_left_x_adcs_px"
    assert bd.snake("StrictAverageGazePointY (ADCSmm)") == "strict_average_gaze_point_y_adcs_mm"
    assert bd.snake("EyePosRightZ (ADCSmm)") == "eye_pos_right_z_adcs_mm"
    assert bd.snake("GazePointX (MCSpx)") == "gaze_point_x_mcs_px" and bd.snake("DistanceLeft") == "distance_left"
    assert len(set(bd.SAMPLE_NAMES)) == len(bd.SAMPLE_NAMES) == 32


def test_angular_amplitude_synthetic():
    d = 600.0
    assert bd.angular_amplitude((0, 0), (d * np.tan(np.radians(10)), 0), (0, 0, d)) == pytest.approx(10.0)
    x = d * np.tan(np.radians(5))
    assert bd.angular_amplitude((-x, 0), (x, 0), (0, 0, d)) == pytest.approx(10.0)


def test_events_first_last_usable_and_dropping():
    rows = ([("Unclassified", NAN, 0, 0, 0)] * 2
            + [("Fixation", 1, 0, 0, 4), ("Fixation", 1, 0, 0, 0), ("Fixation", 1, 0, 0, 4), ("Fixation", 1, 0, 0, 0),
               ("Fixation", 1, 0, 0, 4)]
            + [("Saccade", 1, 0, 0, 4)] * 3                         # no usable sample: event dropped
            + [("Fixation", 2, 0, 0, 0)])
    ev = bd.build_events(make_samples(rows), ONE_TASK)
    assert ev.event_type.tolist() == ["Fixation", "Fixation"]       # Unclassified and the all-invalid saccade dropped
    assert ev.start_ms.iloc[0] == apply_t(3) and ev.end_ms.iloc[0] == apply_t(5)   # first/last USABLE sample (rows 3 and 5)
    assert ev.start_validity_left.iloc[0] == 0 and ev.end_validity_left.iloc[0] == 0
    assert ev.event_index.tolist() == [1, 2]
    assert ev.attrs["dropped_events"] == 1
    kept = bd.build_events(make_samples(rows), ONE_TASK, keep_unclassified=True)
    assert kept.event_type.iloc[0] == "Unclassified" and len(kept) == 3
    # one-eye-valid sample counts as usable, validity 1 does not (sample_valid_max = 0)
    one = make_samples([("Fixation", 1, 0, 0, 0)] * 2)
    one["validity_right"] = [4.0, 1.0]
    assert len(bd.build_events(one, ONE_TASK)) == 1
    one["validity_left"] = [4.0, 1.0]
    assert len(bd.build_events(one, ONE_TASK)) == 0


def apply_t(i, dt=3.0):
    return i * dt


def test_events_not_split_at_task_boundary_and_end_task():
    rows = [("Fixation", 1, 0, 0, 0)] * 6                              # t = 0,3,6,9,12,15; boundary at 10
    ev = bd.build_events(make_samples(rows), TASKS)
    assert len(ev) == 1 and ev.task_idx.iloc[0] == 0 and ev.end_task_idx.iloc[0] == 1
    assert ev.task_name.iloc[0] == "A" and ev.end_task_name.iloc[0] == "B"


def test_gap_splits_event_but_invalid_samples_do_not():
    rows = [("Fixation", 1, 0, 0, 0)] * 6
    d = make_samples(rows)
    d.loc[3:, "t"] += 60.0                                             # rows missing from the export
    ev = bd.build_events(d, ONE_TASK)
    assert len(ev) == 2 and ev.attrs["gap_splits"] == 1
    rows2 = [("Fixation", 1, 0, 0, 0), ("Fixation", 1, 0, 0, 4), ("Fixation", 1, 0, 0, 4), ("Fixation", 1, 0, 0, 0)]
    assert len(bd.build_events(make_samples(rows2), ONE_TASK)) == 1


def test_missing_event_index_is_counted_not_merged_with_numbered_events():
    d = make_samples([("Fixation", 1, 0, 0, 0)] * 2 + [("Fixation", 2, 0, 0, 0)] * 2)
    d.loc[2:3, "fix_idx"] = NAN
    ev = bd.build_events(d, ONE_TASK)
    assert ev.event_index.tolist() == [1, -1] and ev.attrs["missing_index_samples"] == 2


def test_has_nulls_follows_reference_semantics():
    d = make_samples([("Fixation", 1, 0, 0, 0)] * 3)
    d.loc[2, "pupil_left"] = NAN                                       # last sample: a null in a checked column
    d["media_name"] = NAN                                              # media columns are not checked
    ev = bd.build_events(d, ONE_TASK)
    assert (ev.has_nulls_start.iloc[0], ev.has_nulls_end.iloc[0], ev.has_nulls.iloc[0]) == (False, True, True)
    d["fpx"] = NAN                                                     # FixationPoint is checked
    assert bd.build_events(d, ONE_TASK).has_nulls_start.iloc[0]


def test_saccade_row_metrics_and_fixation_centroid_columns():
    d600 = 600.0
    x2 = d600 * np.tan(np.radians(2))
    # fixation A at (0,0), saccade to the right, fixation B 2 deg right, saccade down, fixation C 2 deg below B
    y2 = d600 * np.tan(np.radians(2))
    rows = ([("Fixation", 1, 0, 0, 0)] * 3 + [("Saccade", 1, 0, 0, 0), ("Saccade", 1, x2, 0, 0)]
            + [("Fixation", 2, x2, 0, 0)] * 3 + [("Saccade", 2, x2, 0, 0), ("Saccade", 2, x2, y2, 0)]
            + [("Fixation", 3, x2, y2, 0)] * 3)
    ev = bd.build_events(make_samples(rows), ONE_TASK)
    assert ev.event_type.tolist() == ["Fixation", "Saccade", "Fixation", "Saccade", "Fixation"]
    s1, s2 = ev[ev.event_type == "Saccade"].itertuples()
    assert s1.amplitude_deg == pytest.approx(2.0, abs=1e-6) and s1.absolute_direction_deg == pytest.approx(0.0)
    assert s2.absolute_direction_deg == pytest.approx(90.0) and s2.relative_direction_deg == pytest.approx(90.0)
    assert np.isnan(s1.relative_direction_deg)
    f = ev[ev.event_type == "Fixation"].reset_index(drop=True)
    assert f.saccadic_amplitude.isna().tolist() == [True, False, False]
    assert f.saccadic_amplitude.iloc[1:].tolist() == pytest.approx([2.0, 2.0], abs=5e-3)
    assert f.absolute_saccadic_direction.iloc[1:].tolist() == pytest.approx([0.0, 90.0])
    assert f.relative_saccadic_direction.iloc[2] == pytest.approx(90.0) and np.isnan(f.relative_saccadic_direction.iloc[1])
    assert ev[ev.event_type == "Saccade"].saccadic_amplitude.isna().all()
    # up = 270 (screen y down convention)
    up = bd.build_events(make_samples([("Saccade", 1, 0, 0, 0), ("Saccade", 1, 0, -y2, 0)]), ONE_TASK)
    assert up.absolute_direction_deg.iloc[0] == pytest.approx(270.0)
    cp = bd.build_events(make_samples(rows), ONE_TASK, saccadic_method="saccade_samples")
    assert cp[cp.event_type == "Fixation"].saccadic_amplitude.iloc[1:].tolist() == pytest.approx([2.0, 2.0], abs=5e-3)


def test_assign_tasks_boundaries():
    t = np.array([-5.0, 0.0, 9.9, 10.0, 99.9, 100.0, 500.0])
    assert bd.assign_tasks(t, TASKS).tolist() == [-1, 0, 0, 1, 1, -1, -1]


def test_session_tasks_from_db_fallback_and_overlap(cfg):
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.executescript("""
    CREATE TABLE Recording (RecordingId, Start); CREATE TABLE Media (MediaId, Name);
    CREATE TABLE MediaSeq (RecordingId, MediaId, MediaType, Start, Stop);
    INSERT INTO Recording VALUES ('r', 1000000);
    INSERT INTO Media VALUES ('m1','Instruction Element'),('m2','KD_1.png'),('m3','snd');
    INSERT INTO MediaSeq VALUES ('r','m2',1,1500000,1900000),('r','m1',10,1100000,1400000),('r','m3',3,1000000,2000000);
    """)
    assert bd.session_tasks(con, "r", cfg).task_name.tolist() == ["Instruction Element", "KD_1.png"]
    t = bd.session_tasks(con, "r", cfg)
    assert t.start_ms.tolist() == [100.0, 500.0] and t.end_ms.tolist() == [400.0, 900.0]
    con.execute("UPDATE MediaSeq SET Start = 1300000 WHERE MediaId = 'm2'")
    rep = []
    bd.session_tasks(con, "r", cfg, report=rep, session_id="S")
    assert len(rep) == 1 and rep[0][0] == "warning" and "overlap" in rep[0][2]
    # fallback: last sample of each run and one-sample runs are inside their interval
    ts = np.arange(10.0)
    media = np.array([None, "a", "a", None, "b", None, "a", "a", "a", "a"], dtype=object)
    f = bd.session_tasks(None, "x", cfg, ts, media)
    assert f.task_name.tolist() == ["a", "b", "a"] and f.start_ms.tolist() == [1, 4, 6]
    assert f.end_ms.tolist() == [3, 5, 10]                          # next sample ts / last + step
    assert bd.assign_tasks(ts, f).tolist() == [-1, 0, 0, -1, 1, -1, 2, 2, 2, 2]


def test_detect_decimal(cfg, tmp_path):
    hdr = "GazePointLeftX (ADCSmm)\tEyePosLeftX (ADCSmm)\n"
    (tmp_path / "c.tsv").write_text(hdr + "230,17\t12,5\n", encoding="utf-8")
    (tmp_path / "d.tsv").write_text(hdr + "230.17\t12.5\n", encoding="utf-8")
    lead = hdr + "\t\n" * 25000 + "230,17\t12,5\n"                 # evidence only after the first chunk
    (tmp_path / "e.tsv").write_text(lead, encoding="utf-8")
    (tmp_path / "f.tsv").write_text(hdr + "1,5\t1.5\n", encoding="utf-8")
    assert bd.detect_decimal(tmp_path / "c.tsv") == "," and bd.detect_decimal(tmp_path / "d.tsv") == "."
    assert bd.detect_decimal(tmp_path / "e.tsv") == "," and bd.detect_decimal(tmp_path / "d.tsv", ",") == ","
    with pytest.raises(ValueError):
        bd.detect_decimal(tmp_path / "f.tsv")


# ---------------------------------------------------------------- Part 3: sound

def test_classify_audio_thresholds_and_borderline(cfg):
    sd = cfg["sound"]
    ok = bd.classify_audio(-19.0, -42.0, 0.999, sd)
    assert ok == (None, [])
    low = bd.classify_audio(-90.3, -109.7, 0.999, sd)
    assert low[0] and "peak" in low[0] and "RMS" in low[0]
    trunc = bd.classify_audio(-5.0, -30.0, 0.33, sd)
    assert "truncated" in trunc[0]
    reason, notes = bd.classify_audio(-55.0, -62.0, 0.999, sd)       # within 10 dB above the thresholds
    assert reason is None and len(notes) == 2


def test_validate_wav_rejects_bad_files(tmp_path):
    import wave
    good, empty, stereo = tmp_path / "g.wav", tmp_path / "e.wav", tmp_path / "s.wav"
    for path, ch, n in ((good, 1, 100), (empty, 1, 0), (stereo, 2, 100)):
        with wave.open(str(path), "wb") as w:
            w.setnchannels(ch); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x01\x00" * ch * n)
    assert bd.validate_wav(good, 16000) is None
    assert "zero frames" in bd.validate_wav(empty, 16000)
    assert "mono" in bd.validate_wav(stereo, 16000) and bd.validate_wav(good, 8000) is not None
    (tmp_path / "x.wav").write_bytes(b"junk")
    assert bd.validate_wav(tmp_path / "x.wav", 16000) is not None


def test_audio_stats():
    x = np.full(1000, 0.1, np.float32)
    peak, rms = bd.audio_stats(x)
    assert peak == pytest.approx(-20.0, abs=0.01) and rms == pytest.approx(-20.0, abs=0.01)
    assert bd.audio_stats(np.zeros(10, np.float32)) == (-120.0, -120.0)


def test_task_timing_clipping_and_key():
    tasks = pd.DataFrame({"task_idx": [0, 1, 2], "task_name": ["a", "b", "c"], "start_ms": [100.0, 5000.0, 9500.0],
                          "end_ms": [4000.0, 9000.0, 9600.0]})
    ev = pd.DataFrame({"event_code": [4, 4, 4, 4], "text": ["Space", "Space", "B", "Space"],
                       "t_ms": [3900.0, 8000.0, 8900.0, 4050.0]})
    meta = dict(session_id="s", subject_id="s", visit="baseline", group="CN")
    tt = bd.task_timing(meta, tasks, ev, offset_ms=500.0, wav_dur_s=8.0)
    assert tt.audio_start_s.tolist() == [0.0, 4.5, 8.0]          # 100-500 clipped to 0; beyond the WAV clipped
    assert tt.audio_end_s.tolist() == [3.5, 8.0, 8.0]
    # 'B' does not count; 8000 is 1000 ms early; the press at 4050 is before task 2 and not in task 1's end window
    assert tt.ended_by_key.tolist() == [True, False, False]


def test_convert_audio_roundtrip_and_failure_leaves_nothing(tmp_path):
    """ffmpeg is available through imageio-ffmpeg; a generated WAV 'converts' to 16 kHz mono."""
    import wave
    src = tmp_path / "in.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes((np.sin(np.arange(44100) / 20) * 8000).astype("<i2").repeat(2).tobytes())
    assert bd.convert_audio(src, tmp_path / "out.wav", 16000) is None
    assert bd.wav_duration_s(tmp_path / "out.wav") == pytest.approx(1.0, abs=0.01)
    with wave.open(str(tmp_path / "out.wav")) as w:
        assert (w.getnchannels(), w.getframerate()) == (1, 16000)
    assert bd.convert_audio(tmp_path / "missing.asf", tmp_path / "x.wav", 16000) is not None
    assert not (tmp_path / "x.wav").exists()
    assert bd.convert_audio(src, tmp_path / "y.wav", 16000, "0:a:5") is not None        # explicit stream selection
    assert not (tmp_path / "y.wav").exists()


def test_audio_offset_fields():
    info = dict(rec_start=1_000_000, start=3_127_385, stream_start=3_000_000)
    assert bd.audio_offset_ms(info, "stream_start") == pytest.approx(2000.0)
    assert bd.audio_offset_ms(info, "start") == pytest.approx(2127.385)
    with pytest.raises(ValueError):
        bd.audio_offset_ms(info, "x")


# ---------------------------------------------------------------- integration: gaze vs reference

def test_gaze_events_reproduce_reference_rows(cfg, tmp_path):
    """start_*/end_* are verbatim equal to the reference first/last rows (BEGAD_ETRA25), also Task and HasNulls."""
    ref_dir, pattern = reference_dir(cfg), cfg["paths"]["reference_pattern"]
    if not ref_dir.exists():
        pytest.skip("reference dataset not available")
    c = {**cfg, "paths": {**cfg["paths"], "out_dir": str(tmp_path)}}
    part = pd.read_csv(bd.p(cfg, "out_dir") / "participants.csv")
    if not part.has_gaze.any():
        pytest.skip("run metadata first")
    num = lambda s: pd.to_numeric(s.astype(str).str.replace(",", "."), errors="coerce")  # noqa: E731
    for sid in ["BEG-201", "BEGCO-001"]:
        meta = part[part.session_id == sid].iloc[0].to_dict()
        summ, rep = bd.gaze_session(c, meta)
        assert not summ.get("failed"), rep
        assert summ["task_mismatch_frac"] < 0.01 and summ["n_tasks"] == 11
        ev = pd.read_csv(tmp_path / "gaze_dataset" / "file" / f"{sid}.csv")
        ref = pd.read_csv(ref_dir / pattern.format(session_id=sid), dtype=str, keep_default_na=False, na_values=[""])
        n = min(len(ev), len(ref) // 2)
        r0, r1 = ref.iloc[0:2 * n:2].reset_index(drop=True), ref.iloc[1:2 * n:2].reset_index(drop=True)
        assert abs(len(ev) - (len(ref) + 1) // 2) <= 1
        for raw, name in zip(bd.SAMPLE_RAW, bd.SAMPLE_NAMES):
            if raw == "MediaName":
                continue
            for pre, r in (("start_", r0), ("end_", r1)):
                a, b = num(ev[pre + name].iloc[:n]), num(r[raw])
                assert (((a - b).abs() < 1e-6) | (a.isna() & b.isna())).all(), (sid, pre + name)
        assert (ev.task_idx.iloc[:n] == num(r0.Task)).all() and (ev.end_task_idx.iloc[:n] == num(r1.Task)).all()
        assert (ev.has_nulls_start.iloc[:n].astype(str) == r0.HasNulls).all()
        assert (ev.has_nulls_end.iloc[:n].astype(str) == r1.HasNulls).all()
        fx = (ev.event_type.iloc[:n] == "Fixation") & ev.saccadic_amplitude.iloc[:n].notna() & num(r0.SaccadicAmplitude).notna()
        assert (ev.saccadic_amplitude.iloc[:n][fx] - num(r0.SaccadicAmplitude)[fx]).abs().median() < 0.05


# ---------------------------------------------------------------- phase D

def test_used_in_analysis_semantics(built):
    part, _, _ = built
    base = part[part.visit == "baseline"]
    assert base.used_in_analysis.notna().all()
    assert base.loc[base.group_source == "participants", "used_in_analysis"].all()
    assert not base.loc[base.group_source == "pairs", "used_in_analysis"].any()
    assert set(base.loc[base.group_source == "pairs", "session_id"]) == {"BEGCO-006", "BEGCO-012", "BEGMCI-003"}


def test_merge_segments_and_coverage():
    pk = np.array([[0.0, 1.0], [1.02, 1.0], [2.04, 1.0], [6.0, 1.0], [7.0, 1.0]])    # 1 s packets, jitter, 3.96 s gap
    segs = bd.merge_segments(pk, 0.1)
    assert segs == [(0.0, 3.04), (6.0, 8.0)]
    assert bd.interval_coverage(0.0, 3.04, segs, 8.0) == pytest.approx(1.0)
    assert bd.interval_coverage(2.0, 6.0, segs, 8.0) == pytest.approx(1.04 / 4.0)
    assert bd.interval_coverage(7.0, 10.0, segs, 8.0) == pytest.approx(1.0 / 3.0)       # beyond the WAV end
    assert np.isnan(bd.interval_coverage(5.0, 5.0, segs, 8.0))


def test_task_timing_audio_coverage():
    tasks = pd.DataFrame({"task_idx": [0, 1], "task_name": ["a", "b"], "start_ms": [0.0, 5000.0], "end_ms": [4000.0, 12000.0]})
    ev = pd.DataFrame({"event_code": [], "text": [], "t_ms": []})
    meta = dict(session_id="s", subject_id="s", visit="baseline", group="CN")
    tt = bd.task_timing(meta, tasks, ev, 0.0, 10.0)                                   # WAV ends at 10 s
    assert tt.audio_coverage.tolist() == pytest.approx([1.0, 5.0 / 7.0])
    tt = bd.task_timing(meta, tasks, ev, 0.0, 10.0, segments=[(0.0, 2.0), (5.0, 10.0)])
    assert tt.audio_coverage.tolist() == pytest.approx([0.5, 5.0 / 7.0])


def test_timestamp_gaps_are_filled_not_truncated(tmp_path):
    """An ASF whose packet timestamps jump (dropped packets) decodes to the full timeline, not to the packet total."""
    import subprocess
    src = tmp_path / "gap.asf"
    subprocess.run([bd.ffmpeg_exe(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=6:sample_rate=22050",
                    "-af", "asetpts='if(gte(T,3),PTS+4/TB,PTS)'", "-c:a", "pcm_s16le", "-f", "asf", str(src)], check=True)
    pk = bd.audio_packets(src)
    assert (pk[:, 0] + pk[:, 1]).max() == pytest.approx(10.0, abs=0.1)
    segs = bd.merge_segments(pk)
    assert len(segs) == 2 and sum(b - a for a, b in segs) == pytest.approx(6.0, abs=0.1)
    warns = []
    assert bd.convert_audio(src, tmp_path / "filled.wav", 16000, warnings=warns) is None
    assert bd.wav_duration_s(tmp_path / "filled.wav") == pytest.approx(10.0, abs=0.1)
    assert bd.convert_audio(src, tmp_path / "plain.wav", 16000, fill_gaps=False) is None
    assert bd.wav_duration_s(tmp_path / "plain.wav") == pytest.approx(6.0, abs=0.1)     # the old, truncating behaviour


def test_empty_source_file_is_classified_not_failed(cfg, tmp_path):
    src = Path(cfg["_root"]) / cfg["paths"]["sounds_dir"]
    c = {**cfg, "paths": {**cfg["paths"], "out_dir": str(tmp_path)}}
    part = pd.read_csv(bd.p(cfg, "out_dir") / "participants.csv")
    row = part[part.session_id == "BEGMCI-002"]
    if row.empty or not (src / str(row.iloc[0].audio_source)).exists():
        pytest.skip("raw data / metadata not available")
    summ, rep, tt, ev = bd.sound_session(c, row.iloc[0].to_dict())
    assert summ["status"] == "empty_source" and tt is None and ev is None
    assert rep[0][0] == "warning" and "empty source" in rep[0][2]
    assert not (tmp_path / "sound_dataset" / "file" / "BEGMCI-002.wav").exists()
    assert not list((tmp_path / "sound_dataset" / "file").glob(".*"))                 # no temp file left behind


def test_fixation_centroids_use_previous_index_and_fallback_validity():
    d600 = 600.0
    x2 = d600 * np.tan(np.radians(2))
    # fixations 1 (only validity-1 samples -> fallback), 2 (no usable sample, so no row, but centroid still used), 3
    rows = ([("Fixation", 1, 0, 0, 1)] * 3 + [("Fixation", 2, x2, 0, 1)] * 3 + [("Fixation", 3, 2 * x2, 0, 0)] * 3)
    ev = bd.build_events(make_samples(rows), ONE_TASK)
    assert ev.event_index.tolist() == [3]                                              # only fixation 3 has a usable sample
    assert ev.saccadic_amplitude.iloc[0] == pytest.approx(2.0, abs=0.01)               # from fixation 2 (k-1), not skipped
    # a glitch where the previous index is missing from the recording entirely gives no value
    rows2 = [("Fixation", 1, 0, 0, 0)] * 3 + [("Fixation", 3, x2, 0, 0)] * 3
    ev2 = bd.build_events(make_samples(rows2), ONE_TASK)
    assert ev2.saccadic_amplitude.isna().all()


def test_classify_audio_truncated_message(cfg):
    reason, _ = bd.classify_audio(-5.0, -30.0, 0.333, cfg["sound"])
    assert "shorter than the recording" in reason and "truncated" in reason
    assert bd.classify_audio(-5.0, -30.0, 0.978, cfg["sound"])[0] is None


def test_subjects_run_still_writes_full_metadata_and_full_run_clears_stale(cfg, tmp_path):
    c = {**cfg, "paths": {**cfg["paths"], "out_dir": str(tmp_path)}}
    part, pairs, _ = bd.build_metadata(c, ["BEG-201"])
    assert len(part) == 1 or part.subject_id.eq("BEG-201").all()                    # returned frames are filtered
    assert len(pd.read_csv(tmp_path / "participants.csv")) == 204                  # the file is always complete
    (tmp_path / "gaze_dataset" / "file").mkdir(parents=True)
    stale = tmp_path / "gaze_dataset" / "file" / "STALE.csv"
    stale.write_text("x\n")
    nogaze = pd.read_csv(tmp_path / "participants.csv").query("not has_gaze").head(1)
    bd.build_gaze(c, nogaze, workers=1, full=False)
    assert stale.exists()                                                           # subset run keeps other files
    bd.build_gaze(c, nogaze, workers=1, full=True)
    assert not stale.exists()                                                       # full run removes stale files
