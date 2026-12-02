import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve()
spec = importlib.util.spec_from_file_location("preprocess", HERE.parents[1] / "preprocess.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["preprocess"] = pp
spec.loader.exec_module(pp)
CFG = pp.load_config(None)


def ev(**kw):
    """One valid Fixation event; override fields via kw."""
    base = dict(
        session_id="S1", subject_id="SUB1", visit="baseline", group="MCI", group_code=1, age=70.0,
        task_idx=3, task_name="KD_1_highres.png", end_task_idx=3, end_task_name="KD_1_highres.png",
        event_type="Fixation", event_index=1, start_ms=100, end_ms=200, duration_ms=100,
        fix_x_mcs=10.5, fix_y_mcs=20.25,
        start_gaze_point_x_adcs_px=500.0, start_gaze_point_y_adcs_px=300.0,
        end_gaze_point_x_adcs_px=510.0, end_gaze_point_y_adcs_px=310.0,
        start_gaze_point_x_mcs_px=10.0, start_gaze_point_y_mcs_px=20.0,
        end_gaze_point_x_mcs_px=11.0, end_gaze_point_y_mcs_px=21.0,
        start_media_width=918.0, start_media_height=917.0, end_media_width=918.0, end_media_height=917.0,
        start_pupil_left=3.1, start_pupil_right=3.0, start_validity_left=0, start_validity_right=0,
        end_pupil_left=3.2, end_pupil_right=3.1, end_validity_left=0, end_validity_right=0,
    )
    base.update(kw)
    return base


def frame(*events):
    return pd.DataFrame(list(events))


def reasons(df):
    _, r = pp.apply_filters(df, CFG)
    return r.tolist()


def test_invalid_event_type():
    assert reasons(frame(ev(event_type="Unclassified"), ev(event_type=np.nan, event_index=2))) == ["invalid_event_type"] * 2


@pytest.mark.parametrize("kw", [dict(start_ms=np.nan), dict(end_ms=-1, start_ms=-5), dict(duration_ms=-1),
                                dict(end_ms=50), dict(duration_ms=np.nan)])
def test_invalid_timestamp(kw):
    assert reasons(frame(ev(**kw))) == ["invalid_timestamp"]


def test_duplicates_keep_first():
    a = ev()
    b = ev(fix_x_mcs=99.0)  # same key, different content
    r = reasons(frame(a, a, b, ev(event_index=2, start_ms=300, end_ms=400)))
    assert r == ["", "duplicate", "duplicate", ""]


def test_missing_xy_fixation_and_saccade():
    f = ev(fix_x_mcs=np.nan)
    s_ok = ev(event_type="Saccade", event_index=2, start_ms=300, end_ms=310, fix_x_mcs=np.nan, fix_y_mcs=np.nan)
    s_bad = ev(event_type="Saccade", event_index=3, start_ms=400, end_ms=410, end_gaze_point_y_adcs_px=np.nan)
    f_inf = ev(event_index=4, start_ms=500, end_ms=510, fix_y_mcs=np.inf)
    assert reasons(frame(f, s_ok, s_bad, f_inf)) == ["missing_xy", "", "missing_xy", "missing_xy"]


def test_no_valid_pupil_and_one_eye_keep():
    both_bad = ev(start_pupil_left=np.nan, end_pupil_left=0.0, start_validity_right=4, end_validity_right=3)
    right_only = ev(event_index=2, start_ms=300, end_ms=400, start_pupil_left=np.nan, end_pupil_left=np.nan,
                    start_validity_left=4, end_validity_left=4)
    end_sample_only = ev(event_index=3, start_ms=500, end_ms=600, start_validity_left=3,
                         start_validity_right=3)  # end samples valid for both
    df = frame(both_bad, right_only, end_sample_only)
    f, r = pp.apply_filters(df, CFG)
    assert r.tolist() == ["no_valid_pupil", "", ""]
    assert not f.loc[1, "pupil_left_valid"] and f.loc[1, "pupil_right_valid"]


def test_first_failing_rule_wins():
    bad = ev(event_type="Other", start_ms=np.nan, fix_x_mcs=np.nan)
    assert reasons(frame(bad)) == ["invalid_event_type"]
    bad2 = ev(start_ms=np.nan, fix_x_mcs=np.nan, start_pupil_left=np.nan, start_pupil_right=np.nan,
              end_pupil_left=np.nan, end_pupil_right=np.nan)
    assert reasons(frame(bad2)) == ["invalid_timestamp"]


def test_accounting_metadata_and_no_value_modification():
    rows = [ev(), ev(event_index=2, start_ms=300, end_ms=400, fix_x_mcs=np.nan),
            ev(event_type="Junk", event_index=3), ev(event_index=4, start_ms=500, end_ms=600,
                                                     start_pupil_left=np.nan, end_pupil_left=np.nan,
                                                     start_pupil_right=np.nan, end_pupil_right=np.nan),
            ev(event_index=5, start_ms=700, end_ms=800, start_pupil_left=np.nan, end_pupil_left=np.nan)]
    df = frame(*rows)
    kept, dropped, st = pp.process_events(df, CFG, "BEGAD_Dataset")
    assert st["n_events_in"] == 5 == st["n_events_out"] + sum(st[f"n_{r}"] for r in pp.DROP_REASONS)
    assert len(dropped) == 3 and st["n_one_eye_valid"] == 1
    assert (kept["session_id"] == "S1").all() and (kept["group"] == "MCI").all() and (kept["group_code"] == 1).all()
    assert (kept["subject_id"] == "SUB1").all() and (kept["visit"] == "baseline").all()
    orig = df.loc[kept.index, df.columns]
    pd.testing.assert_frame_equal(kept[df.columns], orig)  # nothing modified, NaN pupil stays NaN
    assert kept.loc[kept.index[-1], "start_pupil_left"] != kept.loc[kept.index[-1], "start_pupil_left"]
    assert kept["task_id"].tolist() == ["KD", "KD"] and kept["trial_id"].tolist() == ["KD_1", "KD_1"]


def test_unknown_task_name_raises():
    with pytest.raises(ValueError):
        pp.label_task(3, "mystery.png")


def test_task_labels():
    assert pp.label_task(-1, np.nan) == ("none", "")
    assert pp.label_task(0, "Instruction Element 2") == ("instruction", "")
    assert pp.label_task(1, "KD_demo_highres.png") == ("KD", "KD_demo")
    assert pp.label_task(7, "lukeminen_harj.png") == ("reading", "lukeminen_harj")
    assert pp.label_task(9, "lukeminen_1.png") == ("reading", "lukeminen_1")


def test_flags_non_monotonic_overlap_bounds_never_drop():
    df = frame(ev(start_ms=100, end_ms=300), ev(event_index=2, start_ms=50, end_ms=80),
               ev(event_index=3, start_ms=400, end_ms=500, fix_x_mcs=5000.0),
               ev(event_index=4, start_ms=600, end_ms=700, start_gaze_point_x_adcs_px=-50.0))
    kept, _, st = pp.process_events(df, CFG, "BEGAD_Dataset")
    assert len(kept) == 4
    assert kept["ts_non_monotonic"].tolist() == [False, True, False, False]
    assert st["n_overlaps"] == 1 and st["n_ts_non_monotonic"] == 1
    assert kept["xy_out_of_bounds"].tolist() == [False, False, True, True]


def test_bounds_zero_based_and_per_endpoint():
    cfg = CFG
    base = dict(start_media_width=100.0, start_media_height=50.0, end_media_width=200.0, end_media_height=80.0,
                fix_x_mcs=0.0, fix_y_mcs=0.0, start_gaze_point_x_mcs_px=99.0, start_gaze_point_y_mcs_px=49.0,
                end_gaze_point_x_mcs_px=150.0, end_gaze_point_y_mcs_px=70.0,
                start_gaze_point_x_adcs_px=0.0, start_gaze_point_y_adcs_px=0.0,
                end_gaze_point_x_adcs_px=1919.0, end_gaze_point_y_adcs_px=1079.0)
    cases = [({}, False),
             (dict(fix_x_mcs=100.0), True),                       # x >= W
             (dict(start_gaze_point_y_mcs_px=50.0), True),        # y >= H
             (dict(end_gaze_point_x_mcs_px=199.0), False),        # fits end media (200) though > start media
             (dict(end_gaze_point_x_mcs_px=200.0), True),
             (dict(end_gaze_point_x_adcs_px=1920.0), True),
             (dict(start_gaze_point_y_adcs_px=-1.0), True)]
    df = pd.DataFrame([{**base, **kw} for kw, _ in cases])
    assert pp.flag_bounds(df, cfg).tolist() == [x for _, x in cases]


def test_duplicate_only_among_eligible_rows():
    # same key + start_ms; first has end_ms 99 < start (invalid_timestamp), second is valid and must be kept
    r = reasons(frame(ev(end_ms=99), ev(end_ms=200)))
    assert r == ["invalid_timestamp", ""]


HEADER = pd.read_csv(sorted((pp._p(CFG, "begad_dir") / "gaze_dataset" / "file").glob("*.csv"))[0], nrows=0).columns.tolist()

ORIG = """RecordingDuration,MediaName,MediaWidth,RecordingTimestamp,FixationIndex,SaccadeIndex,GazeEventType,GazeEventDuration,FixationPointX (MCSpx),FixationPointY (MCSpx),GazePointX (ADCSpx),GazePointY (ADCSpx),PupilLeft,PupilRight,ValidityLeft,ValidityRight,Task,Final,HasNulls,Group
1000,,,100,,1.00000,Saccade,10,,,"500.0","300.0","3,19","3,10",0.00000,0.00000,-1,False,True,0
1000,,,110,,1.00000,Saccade,10,,,"510.0","310.0","3,20","3,12",0.00000,0.00000,-1,True,False,0
1000,KD_1_highres.png,918,200,1.00000,,Fixation,50,"12,5","20,25","520.0","320.0","3,30","3,10",0.00000,1.00000,3,False,False,0
1000,KD_2_highres.png,918,250,1.00000,,Fixation,50,"12,5","20,25","530.0","330.0","3,35","3,15",0.00000,1.00000,4,True,False,0
1000,KD_2_highres.png,918,300,2.00000,,Fixation,50,"1,5","2,5","540.0","340.0","3,30","3,10",0.00000,1.00000,4,False,False,0
"""
ORIG_SINGLE = """GazeEventType,SaccadeIndex,FixationIndex,RecordingTimestamp,Final
Saccade,25.00000,,4442,True
Saccade,25.00000,,4442,True
Saccade,26.00000,,4499,False
Saccade,26.00000,,4509,True
Fixation,,3.00000,4600,False
"""


def _write(text, name="x.csv"):
    import tempfile
    p = Path(tempfile.mkdtemp()) / name
    p.write_text(text)
    return p


def test_pairing_true_true_single_sample():
    raw = pp.read_original(_write(ORIG_SINGLE))
    assert pp.pair_original_events(raw) == [(0, 1), (2, 3), (4, None)]


def test_original_two_row_conversion_schema_and_text():
    raw = pp.read_original(_write(ORIG))
    assert pp.pair_original_events(raw) == [(0, 1), (2, 3), (4, None)]
    cdir = pp._p(CFG, "begad_dir") / "gaze_dataset" / "columns.csv"
    meta = pd.Series({"session_id": "BEG-X", "subject_id": "BEG-X", "visit": "baseline", "group": "CN",
                      "group_code": "0.0", "age": "64.0", "sex": "0.0"})
    out, mism = pp.convert_original(raw, "BEG-X", meta, CFG, HEADER, pp._reference_map(cdir))
    assert out.columns.tolist() == HEADER and len(HEADER) == 127  # identical to a primary header
    assert out.loc[1, "fix_x_mcs"] == "12.5" and out.loc[1, "start_pupil_left"] == "3.30"
    assert out.loc[1, "end_pupil_left"] == "3.35" and out.loc[1, "end_ms"] == "250"
    assert out.loc[0, "task_idx"] == "-1" and out.loc[0, "task_name"] == ""
    assert out.loc[1, "task_name"] == "KD_1_highres.png" and out.loc[1, "end_task_name"] == "KD_2_highres.png"
    assert out.loc[2, "end_ms"] == "" and out.loc[2, "end_pupil_left"] == ""
    assert out.loc[0, "event_type"] == "Saccade"
    assert out["group"].eq("CN").all() and out["group_code"].eq("0").all() and out["sex"].eq("0").all()
    kept, dropped, st = pp.process_events(out, CFG, pp.SRC_ORIG)
    assert dropped["drop_reason"].tolist() == ["invalid_timestamp"]  # unpaired last event: end_ms NaN
    assert len(kept) == 2 and kept["source"].eq(pp.SRC_ORIG).all()
    assert kept.columns.tolist() == HEADER + pp.ADDED_COLS
    assert st["n_events_in"] == st["n_events_out"] + sum(st[f"n_{r}"] for r in pp.DROP_REASONS)


# ------------------------------------------------ synthetic primary dir: selection + serialization
def make_project(tmp: Path, sessions: dict[str, str], extras=("BEG-X",), orig_ids=("BEG-X",)):
    """Synthetic begad/original dirs. sessions: id -> group. Returns cfg with absolute paths."""
    b, o = tmp / "begad", tmp / "orig"
    (b / "gaze_dataset" / "file").mkdir(parents=True)
    (o / "20250305").mkdir(parents=True)
    rows = [ev(session_id=s, group=g) for s, g in sessions.items()]
    cols = list(frame(ev()).columns)
    for s, g in sessions.items():
        txt = pd.DataFrame([
            {**ev(session_id=s, group=g), "start_ms": 100, "fix_x_mcs": "537", "start_gaze_point_x_adcs_px": "1.50"},
            {**ev(session_id=s, group=g, event_index=2), "start_ms": 300, "end_ms": 400, "fix_x_mcs": "1e3", "age": "70.0"},
            {**ev(session_id=s, group=g, event_index=3), "start_ms": 500, "end_ms": 600, "fix_x_mcs": ""},
        ])
        txt.to_csv(b / "gaze_dataset" / "file" / f"{s}.csv", index=False)
    pd.DataFrame({"session_id": list(sessions), "group": list(sessions.values())}).to_csv(b / "participants.csv", index=False)
    pd.DataFrame({"name": cols, "unit": "", "description": ""}).to_csv(b / "gaze_dataset" / "columns.csv", index=False)
    for s in orig_ids:
        (o / "20250305" / f"BEGAD_ETRA25_{s}.csv").write_text(ORIG)
    cfg = pp.load_config(None)
    cfg["paths"] = {"begad_dir": str(b), "original_dir": str(o), "out_dir": str(tmp / "out")}
    cfg["sessions"]["extra_from_original"] = list(extras)
    return cfg


def test_session_selection_exclusions_and_primary_precedence(tmp_path):
    cfg = make_project(tmp_path, {"S1": "CN", "NPH-9": "CN", "S2": "UNKNOWN", "BEG-243": "CN", "BEG-X": "MCI"},
                       extras=("BEG-X", "BEG-300", "Nph-5"), orig_ids=("BEG-X", "BEG-300", "Nph-5"))
    final, excl, conflicts = pp.list_sessions(cfg)
    assert final == [("BEG-X", pp.SRC_BEGAD), ("S1", pp.SRC_BEGAD)]  # one source, primary wins
    assert any("BEG-X" in c and "primary" in c for c in conflicts)
    ids = {e["session_id"] for e in excl}
    assert {"NPH-9", "S2", "BEG-243", "BEG-300", "Nph-5"} <= ids


def test_extra_original_session_included_and_excluded(tmp_path):
    cfg = make_project(tmp_path, {"S1": "CN"}, extras=("BEG-X", "NPH-7"), orig_ids=("BEG-X", "NPH-7"))
    final, excl, _ = pp.list_sessions(cfg)
    assert ("BEG-X", pp.SRC_ORIG) in final and "NPH-7" not in [s for s, _ in final]


def test_serialization_roundtrip_text_identical(tmp_path):
    cfg = make_project(tmp_path, {"S1": "CN", "S2": "AD"}, extras=(), orig_ids=())
    pp.run(cfg)
    src = pd.read_csv(tmp_path / "begad/gaze_dataset/file/S1.csv", dtype=str, na_filter=False)
    out = pd.read_csv(tmp_path / "out/file/S1.csv", dtype=str, na_filter=False)
    kept = src[src["event_index"] != "3"]  # event 3 has empty fix_x -> missing_xy
    assert out[src.columns].to_dict("records") == kept.to_dict("records")
    assert out["fix_x_mcs"].tolist() == ["537", "1e3"]  # no float reformatting
    raw_lines = (tmp_path / "begad/gaze_dataset/file/S1.csv").read_text().splitlines()
    out_lines = (tmp_path / "out/file/S1.csv").read_text().splitlines()
    assert out_lines[1].startswith(raw_lines[1])  # verbatim prefix of the line
    q = pd.read_csv(tmp_path / "out/qc_summary.csv")
    assert (q.n_events_in == q.n_events_out + q.n_missing_xy).all()


def test_subset_validation_no_writes(tmp_path):
    cfg = make_project(tmp_path, {"S1": "CN"}, extras=(), orig_ids=())
    with pytest.raises(ValueError):
        pp.run(cfg, only=["S1", "NOPE"], out=tmp_path / "sub")
    assert not (tmp_path / "sub").exists()
    with pytest.raises(ValueError):  # subset into default out dir refused
        pp.run(cfg, only=["S1"])
    assert not (tmp_path / "out").exists()
    with pytest.raises(SystemExit):
        pp.main(["--sessions", "BEG-101"])


def test_intify_whole_numbers_only():
    df = pd.DataFrame({"event_index": ["1.00000", "12", ""], "pupil": ["3.30", "2.0", "x"]})
    out = pp.intify(df, ["event_index"])
    assert out["event_index"].tolist() == ["1", "12", ""] and out["pupil"].tolist() == df["pupil"].tolist()
    with pytest.raises(ValueError):
        pp.intify(pd.DataFrame({"event_index": ["1.5"]}), ["event_index"])


def test_integer_columns_from_primary_schema(tmp_path):
    a = tmp_path / "a.csv"; b = tmp_path / "b.csv"
    a.write_text("i,f,e\n1,3.5,\n2,4,\n")
    b.write_text("i,f,e\n-7,1,\n")
    assert pp.integer_columns([a, b]) == ["i"]  # f has a decimal; e is always empty


def test_converted_session_integer_text_and_note(tmp_path):
    cfg = make_project(tmp_path, {"S1": "CN"}, extras=("BEG-X",), orig_ids=("BEG-X",))
    # participants row for the converted session
    pd.DataFrame({"session_id": ["S1", "BEG-X"], "group": ["CN", "CN"]}).to_csv(
        tmp_path / "begad" / "participants.csv", index=False)
    pp.run(cfg)
    x = pd.read_csv(tmp_path / "out/file/BEG-X.csv", dtype=str, na_filter=False)
    P = pd.read_csv(tmp_path / "out/participants.csv", dtype=str, na_filter=False).set_index("session_id")
    assert P.loc["BEG-X", "conversion_note"] == pp.CONVERSION_NOTE and P.loc["S1", "conversion_note"] == ""
    assert "conversion_note" not in x.columns
    d = pd.read_csv(tmp_path / "out/dropped_events.csv", dtype=str, na_filter=False)
    assert d.loc[d.session_id == "BEG-X", "event_index"].tolist() == ["1", "1", "2"]  # not "1.00000"
