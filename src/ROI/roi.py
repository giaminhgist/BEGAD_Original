"""BEGAD_Original ROI segmentation (standalone).

Builds the regions of interest of the six stimulus images: one ROI per digit on the King-Devick
cards, one per word (plus one per line) on the reading texts. Each ROI has a tight box (around
the ink) and a padded box (half-gap rule; padded boxes of one stimulus tile without overlap).
The method is the classical (no OCR) segmentation of BEGAD_Working_v2 src/ROI/segment.py,
ported with its parameters moved to roi.yaml; the output equals that version's ROI tables.

Input : stimulus PNGs in [roi.paths] stimuli_dir (datasets/BEGAD_Dataset/stimuli) + stimuli.csv.
Output: [roi.paths] out_dir (datasets/ROI):
  rois/<stimulus stem>.csv   one table per stimulus
  rois.csv                   all stimuli in one table
  overlays/<stem>.png        tight boxes (red) over padded boxes (alternating fill), for checking
  roi_run_report.md          hashes, counts, image sizes

Run:
  uv run python src/ROI/roi.py [--config config.toml] [--out DIR] [--no-overlays]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sys
import tomllib
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parents[1]
DEFAULT_CONFIG = PROJECT_ROOT / "config.toml"

COLS = ["stimulus", "roi_id", "level", "line", "order", "text", "x0", "y0", "x1", "y1"]
PCOLS = COLS + ["px0", "py0", "px1", "py1"]
FILL = [(255, 160, 60), (60, 200, 90)]  # BGR, alternating padded-box fill in overlays


# ------------------------------------------------------------------ config
def load_config(path: Path | str | None = None) -> dict:
    """[roi] section of the shared config.toml; relative paths resolve against its directory."""
    p = Path(path).resolve() if path else DEFAULT_CONFIG
    try:
        with open(p, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ValueError(f"config not found: {p}") from None
    if "roi" not in data:
        raise ValueError(f"{p}: missing [roi] section")
    cfg = data["roi"]
    cfg["_root"] = p.parent
    cfg["_config_path"] = p
    for key in ("stimuli_dir", "spec", "out_dir"):
        if key not in cfg.get("paths", {}):
            raise ValueError(f"config [roi.paths] is missing {key!r}")
    return cfg


def cfg_path(cfg: dict, key: str) -> Path:
    return Path(cfg["_root"]) / cfg["paths"][key]


def load_spec(path: Path | str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# ------------------------------------------------------------------ image helpers
def _kernel(wh) -> np.ndarray:
    """uint8 ones kernel from a (width, height) pair."""
    w, h = wh
    return np.ones((h, w), np.uint8)


def _binarise(path: Path) -> np.ndarray:
    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if g is None:
        raise ValueError(f"cannot read image: {path}")
    _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return b


def _components(b: np.ndarray, min_area: int, connectivity: int) -> list[tuple[int, int, int, int]]:
    _, _, st, _ = cv2.connectedComponentsWithStats(b, connectivity=connectivity)
    return [(int(x), int(y), int(x + w), int(y + h)) for x, y, w, h, a in st[1:] if a >= min_area]


def _merge_overlap_x(boxes):
    """Merge boxes whose x-ranges overlap (fragments of one glyph)."""
    out = []
    for b in sorted(boxes):
        if out and b[0] < out[-1][2]:
            o = out[-1]
            out[-1] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
        else:
            out.append(b)
    return out


# ------------------------------------------------------------------ segmentation
def segment_kd(path: Path, stim: str, kd: dict, demo: dict | None = None) -> pd.DataFrame:
    """Digits of a King-Devick card: remove connector lines, connected components, rows by centre y."""
    b = _binarise(path)
    lines = cv2.morphologyEx(b, cv2.MORPH_OPEN, _kernel(kd["line_open_kernel"]))
    lines = cv2.dilate(lines, _kernel(kd["line_dilate_kernel"]))
    d = cv2.subtract(b, lines)
    d = cv2.morphologyEx(d, cv2.MORPH_CLOSE, _kernel(kd["close_kernel"]))
    if demo is not None:  # zig-zag diagonals and arrows: erase long Hough lines
        m = np.zeros_like(b)
        hl = cv2.HoughLinesP(b, demo["hough_rho"], np.pi / demo["hough_theta_div"], demo["hough_threshold"],
                             minLineLength=demo["hough_min_line_length"], maxLineGap=demo["hough_max_line_gap"])
        if hl is not None:
            for x0, y0, x1, y1 in hl.reshape(-1, 4):
                cv2.line(m, (int(x0), int(y0)), (int(x1), int(y1)), 255, demo["erase_thickness"])
        d = cv2.subtract(d, m)
    bx = [q for q in _components(d, kd["min_area"], kd["connectivity"]) if (q[3] - q[1]) >= kd["min_height"]]
    if not bx:
        raise ValueError(f"{stim}: no digit found")
    bx.sort(key=lambda q: (q[1] + q[3]) / 2)
    rows, cur = [], [bx[0]]
    for q in bx[1:]:
        c = np.mean([(p[1] + p[3]) / 2 for p in cur])
        if (q[1] + q[3]) / 2 - c > kd["row_gap"]:
            rows.append(cur)
            cur = [q]
        else:
            cur.append(q)
    rows.append(cur)
    recs = []
    for r, row in enumerate(rows, 1):
        for c, q in enumerate(_merge_overlap_x(row), 1):
            recs.append([stim, f"{stim}_r{r}c{c}", "digit", r, c, "", *q])
    return pd.DataFrame(recs, columns=COLS)


def segment_text(path: Path, stim: str, tx: dict) -> pd.DataFrame:
    """Lines by row projection, words by column gaps >= word_gap inside each line."""
    b = _binarise(path)
    H, W = b.shape
    prof = (cv2.dilate(b, _kernel([tx["line_smooth_width"], 1])) > 0).sum(1)
    ink = prof > tx["line_ink_frac"] * W
    runs, s = [], None
    for y in range(H):
        if ink[y] and s is None:
            s = y
        if not ink[y] and s is not None:
            runs.append([s, y])
            s = None
    if s is not None:
        runs.append([s, H])
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] < tx["line_merge_gap"]:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    if not merged:
        raise ValueError(f"{stim}: no text line found")
    med = np.median([r[1] - r[0] for r in merged])
    merged = [r for r in merged if r[1] - r[0] > tx["line_min_height_frac"] * med]
    recs = []
    for li, (y0, y1) in enumerate(merged, 1):
        strip = b[y0:y1]
        xs = np.where(strip.sum(0) > 0)[0]
        segs, start, prev = [], xs[0], xs[0]   # runs of ink columns
        for x in xs[1:]:
            if x - prev > 1:
                segs.append((start, prev + 1))
                start = x
            prev = x
        segs.append((start, prev + 1))
        words, cs, ce = [], segs[0][0], segs[0][1]
        for a, e in segs[1:]:
            if a - ce >= tx["word_gap"]:
                words.append((cs, ce))
                cs = a
            ce = e
        words.append((cs, ce))
        lx0, lx1 = words[0][0], words[-1][1]
        ry = np.where(strip[:, lx0:lx1].sum(1) > 0)[0]
        recs.append([stim, f"{stim}_L{li}", "line", li, li, "", int(lx0), int(y0 + ry[0]), int(lx1), int(y0 + ry[-1] + 1)])
        for wi, (a, e) in enumerate(words, 1):
            ry = np.where(strip[:, a:e].sum(1) > 0)[0]
            recs.append([stim, f"{stim}_L{li}W{wi}", "word", li, wi, "", int(a), int(y0 + ry[0]), int(e), int(y0 + ry[-1] + 1)])
    return pd.DataFrame(recs, columns=COLS)


def add_padding(df: pd.DataFrame, W: int, H: int, default_half_gap: float = 5.0) -> pd.DataFrame:
    """Half-gap padding.

    Vertical: every item of a line/row gets the line band (min y0 .. max y1 of its items); the boundary
    between two bands is floor of the midpoint of their gap; the first band pads upward and the last band
    downward by their inner half gap. Horizontal: the boundary between neighbours on a line is floor of the
    midpoint of their gap; the first/last item pads outward by its inner half gap (single-item lines: half
    the median in-line gap). Line-level rows get the union of their items' padded boxes. Clipped to the image.
    """
    df = df.copy()
    items = df[df.level != "line"]
    bands = items.groupby("line").agg(y0=("y0", "min"), y1=("y1", "max"))
    ids = list(bands.index)
    top, bot = {}, {}
    for k in range(len(ids) - 1):
        a, c = ids[k], ids[k + 1]
        bot[a] = top[c] = int(np.floor((bands.y1[a] + bands.y0[c]) / 2))
    if len(ids) > 1:
        first, second, last, prev = ids[0], ids[1], ids[-1], ids[-2]
        top[first] = int(np.floor(bands.y0[first] - (bands.y0[second] - bands.y1[first]) / 2))
        bot[last] = int(np.ceil(bands.y1[last] + (bands.y0[last] - bands.y1[prev]) / 2))
    else:
        top[ids[0]], bot[ids[0]] = int(bands.y0[ids[0]]), int(bands.y1[ids[0]])
    gaps = []
    for _, g in items.groupby("line"):
        g = g.sort_values("order")
        gaps.extend(g.x0.values[1:] - g.x1.values[:-1])
    half = float(np.median(gaps)) / 2 if gaps else float(default_half_gap)
    for c in ("px0", "py0", "px1", "py1"):
        df[c] = 0
    for li, g in items.groupby("line"):
        g = g.sort_values("order")
        x0, x1 = g.x0.values, g.x1.values
        mids = np.floor((x1[:-1] + x0[1:]) / 2).astype(int)
        inner_l = (x0[1] - x1[0]) / 2 if len(g) > 1 else half
        inner_r = (x0[-1] - x1[-2]) / 2 if len(g) > 1 else half
        px0 = np.r_[int(np.floor(x0[0] - inner_l)), mids]
        px1 = np.r_[mids, int(np.ceil(x1[-1] + inner_r))]
        df.loc[g.index, "px0"] = np.clip(px0, 0, W)
        df.loc[g.index, "px1"] = np.clip(px1, 0, W)
        df.loc[g.index, "py0"] = max(top[li], 0)
        df.loc[g.index, "py1"] = min(bot[li], H)
    for li, g in df[df.level == "line"].groupby("line"):
        ix = df.loc[items[items.line == li].index]
        df.loc[g.index, ["px0", "py0", "px1", "py1"]] = [ix.px0.min(), ix.py0.min(), ix.px1.max(), ix.py1.max()]
    return df[PCOLS]


def segment(path: Path, stim: str, spec: dict) -> pd.DataFrame:
    method = spec["stimuli"][stim]
    if method == "kd":
        df = segment_kd(path, stim, spec["kd"])
    elif method == "kd_demo":
        df = segment_kd(path, stim, spec["kd"], spec["kd_demo"])
    elif method == "text":
        df = segment_text(path, stim, spec["text"])
    else:
        raise ValueError(f"{stim}: unknown method {method!r}")
    H, W = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE).shape
    return add_padding(df, W, H, spec["padding"]["default_half_gap"])


# ------------------------------------------------------------------ outputs
def draw_overlay(path: Path, df: pd.DataFrame, alpha: float = 0.30) -> np.ndarray:
    im = cv2.imread(str(path))
    lay = im.copy()
    it = df[df.level != "line"]
    for r in it.itertuples():
        cv2.rectangle(lay, (r.px0, r.py0), (r.px1 - 1, r.py1 - 1), FILL[(r.order + r.line) % 2], -1)
    im = cv2.addWeighted(lay, alpha, im, 1 - alpha, 0)
    for r in it.itertuples():
        cv2.rectangle(im, (r.x0, r.y0), (r.x1 - 1, r.y1 - 1), (0, 0, 255), 1)
    return im


def check_sizes(stim_dir: Path, sizes: dict) -> list[str]:
    """Compare PNG size with stimuli.csv width/height (the MCS frame); return mismatch messages."""
    p = stim_dir / "stimuli.csv"
    if not p.exists():
        return [f"{p.name} not found: PNG px == MCS px not checked"]
    tab = pd.read_csv(p).set_index("media_name")
    msgs = []
    for stim, (W, H) in sizes.items():
        if stim not in tab.index:
            msgs.append(f"{stim}: not in stimuli.csv")
        elif (int(tab.at[stim, "width"]), int(tab.at[stim, "height"])) != (W, H):
            msgs.append(f"{stim}: PNG {W}x{H} != stimuli.csv {tab.at[stim, 'width']}x{tab.at[stim, 'height']}")
    return msgs


def _sha256(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def run(cfg: dict, out: Path | None = None, overlays: bool = True) -> pd.DataFrame:
    stim_dir = cfg_path(cfg, "stimuli_dir")
    spec_path = cfg_path(cfg, "spec")
    spec = load_spec(spec_path)
    out = Path(out) if out else cfg_path(cfg, "out_dir")
    (out / "rois").mkdir(parents=True, exist_ok=True)
    if overlays:
        (out / "overlays").mkdir(exist_ok=True)
    tables, sizes = [], {}
    for stim in spec["stimuli"]:
        p = stim_dir / stim
        if not p.exists():
            raise ValueError(f"stimulus image not found: {p}")
        df = segment(p, stim, spec)
        H, W = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE).shape
        sizes[stim] = (W, H)
        df.to_csv(out / "rois" / f"{p.stem}.csv", index=False)
        if overlays:
            cv2.imwrite(str(out / "overlays" / f"{p.stem}.png"), draw_overlay(p, df))
        tables.append(df)
    allr = pd.concat(tables, ignore_index=True)
    allr.to_csv(out / "rois.csv", index=False)
    warnings = check_sizes(stim_dir, sizes)

    rep = [f"# ROI run report", "",
           f"- time: {dt.datetime.now().isoformat(timespec='seconds')}",
           f"- config: {cfg['_config_path']} (sha256 {_sha256(cfg['_config_path'])})",
           f"- spec: {spec_path} (sha256 {_sha256(spec_path)})",
           f"- script: {Path(__file__).resolve()} (sha256 {_sha256(Path(__file__))})",
           f"- stimuli_dir: {stim_dir}",
           f"- OpenCV {cv2.__version__}, numpy {np.__version__}, pandas {pd.__version__}", "",
           "| stimulus | method | width | height | lines/rows | ROIs (digit/word) | line ROIs |",
           "|---|---|---|---|---|---|---|"]
    for stim in spec["stimuli"]:
        d = allr[allr.stimulus == stim]
        it = d[d.level != "line"]
        rep.append(f"| {stim} | {spec['stimuli'][stim]} | {sizes[stim][0]} | {sizes[stim][1]} | "
                   f"{it.line.nunique()} | {len(it)} | {(d.level == 'line').sum()} |")
    rep += ["", f"Total rows in rois.csv: {len(allr)}", "",
            "Size check (PNG vs stimuli.csv): " + ("OK" if not warnings else "; ".join(warnings))]
    (out / "roi_run_report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    for w in warnings:
        print("WARNING:", w, file=sys.stderr)
    return allr


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--out", default=None, help="output directory override")
    ap.add_argument("--no-overlays", action="store_true", help="do not write overlay PNGs")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config)
        allr = run(cfg, a.out, overlays=not a.no_overlays)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for stim, d in allr.groupby("stimulus", sort=False):
        print(stim, d.level.value_counts().to_dict())
    return 0


if __name__ == "__main__":
    sys.exit(main())
