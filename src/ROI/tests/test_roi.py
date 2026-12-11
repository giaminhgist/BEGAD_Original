"""Tests for src/ROI/roi.py on the real stimulus PNGs (skipped when they are absent)."""
import importlib.util
import sys
from pathlib import Path

import cv2
import pandas as pd
import pytest

HERE = Path(__file__).resolve()
spec = importlib.util.spec_from_file_location("roi", HERE.parents[1] / "roi.py")
R = importlib.util.module_from_spec(spec)
sys.modules["roi"] = R
spec.loader.exec_module(R)

CFG = R.load_config(HERE.parents[3] / "config.toml")
S = R.cfg_path(CFG, "stimuli_dir")
SPEC = R.load_spec(R.cfg_path(CFG, "spec"))
STIMS = list(SPEC["stimuli"])
pytestmark = pytest.mark.skipif(not all((S / f).exists() for f in STIMS), reason="stimulus PNGs missing")

# Words per line counted by eye on the images (BEGAD_Working_v2 feasibility notes).
EXPECTED_WORDS = {"lukeminen_1.png": [11, 11, 9, 8, 9, 8, 7, 10, 1, 7, 10, 9, 10, 8, 9, 3, 9, 9, 9, 10],
                  "lukeminen_harj.png": [4, 6, 10, 9, 10, 3]}

_cache = {}


def seg(f):
    if f not in _cache:
        _cache[f] = R.segment(S / f, f, SPEC)
    return _cache[f]


@pytest.mark.parametrize("n", [1, 2, 3])
def test_kd_has_40_digits_8x5(n):
    df = seg(f"KD_{n}_highres.png")
    assert len(df) == 40 and df.line.nunique() == 8
    assert (df.groupby("line").size() == 5).all()
    for _, g in df.groupby("line"):
        assert g.sort_values("order").x0.is_monotonic_increasing


def test_kd_demo_25_digits_5x5():
    df = seg("KD_demo_highres.png")
    assert len(df) == 25 and (df.groupby("line").size() == 5).all()


@pytest.mark.parametrize("f", list(EXPECTED_WORDS))
def test_word_counts_per_line(f):
    df = seg(f)
    assert df[df.level == "word"].groupby("line").size().tolist() == EXPECTED_WORDS[f]
    assert (df.level == "line").sum() == len(EXPECTED_WORDS[f])


@pytest.mark.parametrize("f", STIMS)
def test_tight_inside_padded_inside_image(f):
    H, W = cv2.imread(str(S / f)).shape[:2]
    df = seg(f)
    assert (df.x1 > df.x0).all() and (df.y1 > df.y0).all()
    assert (df.px0 <= df.x0).all() and (df.px1 >= df.x1).all() and (df.py0 <= df.y0).all() and (df.py1 >= df.y1).all()
    assert (df.px0 >= 0).all() and (df.py0 >= 0).all() and (df.px1 <= W).all() and (df.py1 <= H).all()
    assert df.roi_id.is_unique


@pytest.mark.parametrize("f", STIMS)
def test_padded_items_do_not_overlap(f):
    b = seg(f).query("level != 'line'")[["px0", "py0", "px1", "py1"]].values
    for i in range(len(b)):
        ox = (b[i, 0] < b[:, 2]) & (b[:, 0] < b[i, 2])
        oy = (b[i, 1] < b[:, 3]) & (b[:, 1] < b[i, 3])
        assert (ox & oy).sum() == 1


def test_padding_synthetic():
    df = pd.DataFrame([["s", "a", "word", 1, 1, "", 10, 10, 20, 20],
                       ["s", "b", "word", 1, 2, "", 30, 12, 40, 20],
                       ["s", "c", "word", 2, 1, "", 10, 40, 20, 50]], columns=R.COLS)
    p = R.add_padding(df, 100, 100).set_index("roi_id")
    # x: boundary at floor((20+30)/2)=25, outer pads by inner half gap 5; single-word line 2 uses median gap/2 = 5
    assert p.loc["a", ["px0", "px1"]].tolist() == [5, 25] and p.loc["b", ["px0", "px1"]].tolist() == [25, 45]
    assert p.loc["c", ["px0", "px1"]].tolist() == [5, 25]
    # y: bands [10,20) and [40,50); boundary 30; outer edges pad by 10
    assert p.loc["a", ["py0", "py1"]].tolist() == [0, 30] and p.loc["c", ["py0", "py1"]].tolist() == [30, 60]


def test_run_writes_outputs(tmp_path):
    allr = R.run(CFG, tmp_path, overlays=False)
    assert (tmp_path / "rois.csv").exists() and (tmp_path / "roi_run_report.md").exists()
    assert len(allr) == 380
    for f in STIMS:
        t = pd.read_csv(tmp_path / "rois" / f"{Path(f).stem}.csv", keep_default_na=False)
        assert t.columns.tolist() == R.PCOLS and len(t) == len(seg(f))
