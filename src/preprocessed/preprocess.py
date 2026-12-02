#!/usr/bin/env python
"""Eye-tracking event preprocessing.

Reads BEGAD_Dataset gaze event files (and, when configured, sessions from the
older original_dataset 2-row format), labels task/trial, applies fixed ordered
drop filters, flags (never fixes) odd values, and writes per-session CSVs plus
QC tables. Rules and paths live in the [preprocess] section of the project config.toml.
No imputation, smoothing, or outlier removal is done. Every file is read as text and
kept cells are written back as the same text; numeric views are used for filtering only.
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config.toml"

DROP_REASONS = ["invalid_event_type", "invalid_timestamp", "duplicate", "missing_xy", "no_valid_pupil"]
ADDED_COLS = ["task_id", "trial_id", "pupil_left_valid", "pupil_right_valid",
              "xy_out_of_bounds", "ts_non_monotonic", "source"]
SRC_BEGAD, SRC_ORIG = "BEGAD_Dataset", "original_20250305"
CONVERSION_NOTE = ("converted from original_dataset/20250305 2-row export; "
                   "amplitude_deg/absolute_direction_deg/relative_direction_deg not available (NaN, not derived); "
                   "last event has no end row and is dropped as invalid_timestamp")
META_END = "cdr_sob"  # last session-metadata column of the event schema
INT_META = ["group_code", "sex"]  # integer-formatted in primary files
DIAGNOSES = {"CN", "MCI", "AD"}
ORIG_TEXT_COLS = ("MediaName", "GazeEventType", "RealTag", "Final", "HasNulls")


def load_config(path: Path | str | None) -> dict:
    """Load the [preprocess] section of the shared project config.toml."""
    p = Path(path).resolve() if path else DEFAULT_CONFIG
    with open(p, "rb") as f:
        data = tomllib.load(f)
    if "preprocess" not in data:
        raise ValueError(f"{p}: missing [preprocess] section")
    cfg = data["preprocess"]
    cfg["_root"] = p.parent  # paths are resolved against the config file's directory
    return cfg


def _p(cfg: dict, key: str) -> Path:
    return cfg["_root"] / cfg["paths"][key]


def read_text(path: Path) -> pd.DataFrame:
    """Read a CSV keeping every cell as its original text ('' for empty)."""
    return pd.read_csv(path, dtype=str, na_filter=False)


def N(df: pd.DataFrame, col: str) -> pd.Series:
    """Numeric view of a column (non-numeric/empty -> NaN)."""
    return pd.to_numeric(df[col], errors="coerce")


# ----------------------------------------------------------------- labelling
def label_task(task_idx, task_name) -> tuple[str, str]:
    """Return (task_id, trial_id) from the first-sample task. Unknown names raise."""
    idx = pd.to_numeric(task_idx, errors="coerce")
    empty = pd.isna(task_name) or str(task_name) == ""
    if pd.isna(idx) or int(idx) == -1 or empty:
        return "none", ""
    n = str(task_name)
    if n.startswith("KD_"):
        return "KD", re.sub(r"(_highres)?\.png$", "", n)
    if n.startswith("lukeminen_"):
        return "reading", re.sub(r"(_highres)?\.png$", "", n)
    if n.startswith("Instruction Element"):
        return "instruction", ""
    raise ValueError(f"unrecognized task_name {n!r} (task_idx={task_idx})")


# ------------------------------------------------------------------ filters
def _finite(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").map(np.isfinite).fillna(False).astype(bool)


def _eye_valid(df: pd.DataFrame, eye: str, cfg: dict) -> pd.Series:
    pmin, vmax = cfg["filters"]["pupil_min"], cfg["filters"]["validity_max"]
    ok = pd.Series(False, index=df.index)
    for pre in ("start", "end"):
        ok |= (N(df, f"{pre}_pupil_{eye}") > pmin) & (N(df, f"{pre}_validity_{eye}") <= vmax)
    return ok


def apply_filters(df: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.Series]:
    """Return (df with pupil_*_valid columns, drop_reason Series; '' = kept). Input order kept."""
    df = df.copy()
    reason = pd.Series("", index=df.index, dtype=object)

    def mark(mask, name):
        mask = mask & (reason == "")
        reason[mask] = name

    et = df["event_type"]
    mark(~et.isin(cfg["filters"]["event_types"]), "invalid_event_type")

    s, e, d = N(df, "start_ms"), N(df, "end_ms"), N(df, "duration_ms")
    bad = ~(_finite(s) & _finite(e) & _finite(d)) | (s < 0) | (e < 0) | (d < 0) | (e < s)
    mark(bad, "invalid_timestamp")

    # duplicates: only rows still eligible after (a),(b) take part; keep first
    elig = df[reason == ""]
    dup = elig.duplicated(keep="first") | elig.duplicated(
        subset=["session_id", "event_type", "event_index", "start_ms"], keep="first")
    dup = dup.reindex(df.index, fill_value=False)
    mark(dup, "duplicate")

    fix_ok = _finite(df["fix_x_mcs"]) & _finite(df["fix_y_mcs"])
    sac_ok = pd.Series(True, index=df.index)
    for c in ("start_gaze_point_x_adcs_px", "start_gaze_point_y_adcs_px",
              "end_gaze_point_x_adcs_px", "end_gaze_point_y_adcs_px"):
        sac_ok &= _finite(df[c])
    xy_ok = np.where(et == "Fixation", fix_ok, np.where(et == "Saccade", sac_ok, True))
    mark(~pd.Series(xy_ok, index=df.index), "missing_xy")

    df["pupil_left_valid"] = _eye_valid(df, "left", cfg)
    df["pupil_right_valid"] = _eye_valid(df, "right", cfg)
    mark(~(df["pupil_left_valid"] | df["pupil_right_valid"]), "no_valid_pupil")
    return df, reason


def flag_bounds(df: pd.DataFrame, cfg: dict) -> pd.Series:
    """True if any coordinate is outside its bounds (0-based: x<0 or x>=W). Flag only.
    MCS: each endpoint vs its own media size (fixation point uses the start media).
    ADCS: vs the configured screen size."""
    out = pd.Series(False, index=df.index)
    for xc, yc, pre in (("fix_x_mcs", "fix_y_mcs", "start"),
                        ("start_gaze_point_x_mcs_px", "start_gaze_point_y_mcs_px", "start"),
                        ("end_gaze_point_x_mcs_px", "end_gaze_point_y_mcs_px", "end")):
        x, y = N(df, xc), N(df, yc)
        w, h = N(df, f"{pre}_media_width"), N(df, f"{pre}_media_height")
        out |= (x < 0) | (y < 0) | (x >= w) | (y >= h)
    sw, sh = cfg.get("screen", {}).get("width", 0), cfg.get("screen", {}).get("height", 0)
    if sw and sh:
        for pre in ("start", "end"):
            x, y = N(df, f"{pre}_gaze_point_x_adcs_px"), N(df, f"{pre}_gaze_point_y_adcs_px")
            out |= (x < 0) | (y < 0) | (x >= sw) | (y >= sh)
    return out.fillna(False)


# --------------------------------------------------------- original format
def read_original(path: Path) -> pd.DataFrame:
    """Original 2-row export as text, comma decimals converted to dots (string-level, verbatim digits)."""
    df = read_text(path)
    for c in df.columns:
        if c not in ORIG_TEXT_COLS:
            df[c] = df[c].str.replace(r"^(-?\d+),(\d+)$", r"\1.\2", regex=True)
    return df


def _event_idx(raw: pd.DataFrame) -> list[str]:
    return np.where(raw["GazeEventType"] == "Fixation", raw["FixationIndex"], raw["SaccadeIndex"]).tolist()


def pair_original_events(raw: pd.DataFrame) -> list[tuple[int, int | None]]:
    """Pair row positions (first, second|None); second is None if the last event has one row only."""
    pairs, i, n = [], 0, len(raw)
    typ = raw["GazeEventType"].tolist()
    idx = _event_idx(raw)
    while i < n:
        # same type and index on consecutive rows = first and last sample of one event
        # (some events have two Final=True rows, e.g. single-sample events)
        if i + 1 < n and typ[i + 1] == typ[i] and idx[i + 1] == idx[i]:
            pairs.append((i, i + 1)); i += 2
        else:
            pairs.append((i, None)); i += 1
    return pairs


def _reference_map(columns_csv: Path) -> dict[str, str]:
    """start_/end_ column -> original column name, parsed from columns.csv descriptions."""
    cols = pd.read_csv(columns_csv, dtype=str, na_filter=False)
    m = {}
    for name, desc in zip(cols["name"], cols["description"]):
        r = re.search(r"reference column (.+?), row Final=(False|True)\)", desc)
        if r and name.startswith("start_"):
            m[name] = r.group(1)
            m["end_" + name[len("start_"):]] = r.group(1)  # end_* mirrors start_* (row Final=True)
    return m


def _int_text(v: str) -> str:
    return re.sub(r"^(-?\d+)\.0+$", r"\1", v)


_INT_RE = re.compile(r"^-?\d+$")
_WHOLE_RE = re.compile(r"^(-?\d+)(?:\.0+)?$")


def integer_columns(files: list[Path]) -> list[str]:
    """Columns whose non-empty cells are integer text in every primary file (and not all empty)."""
    ok: dict[str, bool] = {}
    seen: set[str] = set()
    for f in files:
        df = read_text(f)
        for c in df.columns:
            v = df[c]
            v = v[v != ""]
            ok.setdefault(c, True)
            if len(v):
                seen.add(c)
                ok[c] = ok[c] and bool(v.str.match(_INT_RE).all())
    return [c for c in ok if ok[c] and c in seen]


def intify(df: pd.DataFrame, int_cols: list[str]) -> pd.DataFrame:
    """Rewrite 'N.000' as 'N' in integer-typed columns; non-whole values raise."""
    df = df.copy()
    for c in int_cols:
        if c not in df.columns:
            continue
        def fix(v: str, c=c) -> str:
            if v == "":
                return v
            m = _WHOLE_RE.match(v)
            if not m:
                raise ValueError(f"column {c}: value {v!r} is not an exact whole number")
            return m.group(1)
        df[c] = df[c].map(fix)
    return df


def _task_name(names: list[str], t: str) -> str:
    try:
        i = int(float(t))
    except ValueError:
        return ""
    return names[i] if 0 <= i < len(names) else ""


def convert_original(raw: pd.DataFrame, session_id: str, meta_row: pd.Series, cfg: dict,
                     columns: list[str], refmap: dict[str, str]) -> tuple[pd.DataFrame, int]:
    """2-row original format -> BEGAD_Dataset event schema, all cells text. Returns (df, n task-name mismatches)."""
    names = cfg["tasks"]["names"]
    idx = _event_idx(raw)
    recs, mism = [], 0
    for a, b in pair_original_events(raw):
        r1 = raw.iloc[a]
        r2 = raw.iloc[b] if b is not None else None
        g1 = lambda k: r1[k] if k in raw.columns else ""
        g2 = lambda k: (r2[k] if k in raw.columns else "") if r2 is not None else ""
        typ = g1("GazeEventType")
        rec = {c: "" for c in columns}
        for c in (columns[: columns.index(META_END) + 1] if META_END in columns else columns):
            if c in meta_row.index and pd.notna(meta_row[c]):
                rec[c] = _int_text(str(meta_row[c])) if c in INT_META else str(meta_row[c])
        rec["session_id"] = session_id
        t1, t2 = g1("Task"), g2("Task")
        rec["task_idx"], rec["end_task_idx"] = t1, t2
        rec["task_name"], rec["end_task_name"] = _task_name(names, t1), _task_name(names, t2)
        if g1("MediaName") != rec["task_name"]:
            mism += 1
        rec["event_type"] = typ
        rec["event_index"] = idx[a]
        rec["start_ms"], rec["end_ms"] = g1("RecordingTimestamp"), g2("RecordingTimestamp")
        rec["duration_ms"] = g1("GazeEventDuration")
        rec["fix_x_mcs"], rec["fix_y_mcs"] = g1("FixationPointX (MCSpx)"), g1("FixationPointY (MCSpx)")
        rec["has_nulls_start"], rec["has_nulls_end"] = g1("HasNulls"), g2("HasNulls")
        rec["has_nulls"] = str("True" in (g1("HasNulls"), g2("HasNulls")))
        rec["saccadic_amplitude"] = g1("SaccadicAmplitude")
        rec["absolute_saccadic_direction"] = g1("AbsoluteSaccadicDirection")
        rec["relative_saccadic_direction"] = g1("RelativeSaccadicDirection")
        for col, ref in refmap.items():
            if col in rec:
                rec[col] = g1(ref) if col.startswith("start_") else g2(ref)
        recs.append(rec)
    return pd.DataFrame(recs, columns=columns, dtype=str), mism


# ------------------------------------------------------------ per session
def process_events(df: pd.DataFrame, cfg: dict, source: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Return (kept events with added columns, dropped events table, stats dict)."""
    n_in = len(df)
    df = df.reset_index(drop=True)
    f, reason = apply_filters(df, cfg)
    kept_mask = reason == ""
    kept = f[kept_mask].copy()
    tl = [label_task(i, n) for i, n in zip(kept["task_idx"], kept["task_name"])]
    kept["task_id"] = [t[0] for t in tl]
    kept["trial_id"] = [t[1] for t in tl]
    kept["xy_out_of_bounds"] = flag_bounds(kept, cfg)
    s, e = N(kept, "start_ms"), N(kept, "end_ms")
    nonmono = s < s.shift(1)
    kept["ts_non_monotonic"] = nonmono.fillna(False)
    overlaps = int((s < e.shift(1)).sum())
    kept["source"] = source
    kept = kept[list(df.columns) + ADDED_COLS]
    dropped = pd.DataFrame({
        "session_id": df.loc[~kept_mask, "session_id"],
        "event_type": df.loc[~kept_mask, "event_type"],
        "event_index": df.loc[~kept_mask, "event_index"],
        "start_ms": df.loc[~kept_mask, "start_ms"],
        "drop_reason": reason[~kept_mask],
    })
    stats = {"n_events_in": n_in, "n_events_out": int(kept_mask.sum())}
    for r in DROP_REASONS:
        stats[f"n_{r}"] = int((reason == r).sum())
    stats.update(n_ts_non_monotonic=int(nonmono.sum()), n_overlaps=overlaps,
                 n_xy_out_of_bounds=int(kept["xy_out_of_bounds"].sum()),
                 n_one_eye_valid=int((kept["pupil_left_valid"] ^ kept["pupil_right_valid"]).sum()))
    assert stats["n_events_in"] == stats["n_events_out"] + sum(stats[f"n_{r}"] for r in DROP_REASONS)
    return kept, dropped, stats


def exclusion_reason(sid: str, cfg: dict, group: str | None = None) -> str | None:
    """Reason a session id must be excluded from the final list (any source), else None."""
    r = cfg["sessions"]["exclude"].get(sid)
    for pre, rr in cfg["sessions"]["exclude_prefix"].items():
        if r is None and sid.startswith(pre):
            r = rr
    if r is None and group is not None and group not in DIAGNOSES:
        r = f"unknown diagnosis (group={group!r})"
    return r


def list_sessions(cfg: dict) -> tuple[list[tuple[str, str]], list[dict], list[str]]:
    """Return (final [(session_id, source)], excluded rows, conflict log lines).
    Exclusions apply to the final list whatever the source; one source per session, primary wins."""
    bdir, odir = _p(cfg, "begad_dir"), _p(cfg, "original_dir")
    parts = pd.read_csv(bdir / "participants.csv", dtype=str, na_filter=False)
    pgroup = dict(zip(parts["session_id"], parts["group"]))
    primary = {p.stem for p in (bdir / "gaze_dataset" / "file").glob("*.csv")}
    orig = {p.stem.replace("BEGAD_ETRA25_", "") for p in (odir / "20250305").glob("BEGAD_ETRA25_*.csv")}
    candidates = {s: SRC_BEGAD for s in primary}
    conflicts = []
    for s in cfg["sessions"]["extra_from_original"]:
        if s in primary:
            conflicts.append(f"{s}: in both sources; primary {SRC_BEGAD} used, original ignored")
        elif s in orig:
            candidates[s] = SRC_ORIG
        else:
            conflicts.append(f"{s}: listed as extra_from_original but no original file; skipped")
    final, excl = [], []
    for sid in sorted(candidates):
        r = exclusion_reason(sid, cfg, pgroup.get(sid))
        if r:
            excl.append({"session_id": sid, "reason": r, "where": candidates[sid]})
        else:
            final.append((sid, candidates[sid]))
    for sid in sorted(set(parts["session_id"]) - set(candidates)):
        if sid not in orig:
            excl.append({"session_id": sid, "reason": "no gaze file in any source", "where": "participants.csv"})
    for sid in sorted(orig - set(candidates)):
        excl.append({"session_id": sid, "reason": exclusion_reason(sid, cfg) or
                     "only in original_dataset, not in session set", "where": SRC_ORIG})
    for sid, r in cfg["sessions"]["exclude"].items():
        if not any(x["session_id"] == sid for x in excl):
            excl.append({"session_id": sid, "reason": r, "where": "config"})
    return final, excl, conflicts


def crosscheck(sid: str, begad: pd.DataFrame, cfg: dict) -> dict | None:
    p = _p(cfg, "original_dir") / "20250305" / f"BEGAD_ETRA25_{sid}.csv"
    if not p.exists():
        return None
    raw = read_original(p)
    types = raw["GazeEventType"].iloc[[a for a, _ in pair_original_events(raw)]]
    g = N(raw, "Group").dropna().unique()
    gcode = g[0] if len(g) == 1 else np.nan
    ogroup = cfg["groups"]["code_to_group"].get(str(int(gcode)), "UNKNOWN") if pd.notna(gcode) else "UNKNOWN"
    bg = begad["group"].iloc[0] if len(begad) else None
    bvisit = begad["visit"].iloc[0] if len(begad) else None
    fol = N(raw, "IsFollowup").dropna().unique()
    tags = set(raw["RealTag"])
    row = {"session_id": sid, "begad_group": bg, "orig_group_code": gcode, "orig_group": ogroup,
           "group_match": bg == ogroup, "n_orig_group_values": len(g),
           "orig_realtag": ";".join(sorted(tags)), "realtag_match": tags == {sid},
           "begad_visit": bvisit, "orig_isfollowup": fol[0] if len(fol) == 1 else np.nan,
           "isfollowup_match": len(fol) == 1 and (("followup" if fol[0] == 1 else "baseline") == bvisit)}
    for t in ("Fixation", "Saccade"):
        nb, no = int((begad["event_type"] == t).sum()), int((types == t).sum())
        row.update({f"begad_n_{t.lower()}": nb, f"orig_n_{t.lower()}": no, f"diff_{t.lower()}": nb - no})
    row["counts_match"] = row["diff_fixation"] == 0 and row["diff_saccade"] == 0
    return row


def run(cfg: dict, only: list[str] | None = None, out: Path | None = None) -> dict:
    bdir, odir = _p(cfg, "begad_dir"), _p(cfg, "original_dir")
    default_out = _p(cfg, "out_dir")
    out = Path(out) if out else default_out
    sessions, excluded, conflicts = list_sessions(cfg)
    for c in conflicts:
        print("WARNING:", c, file=sys.stderr)
    if only:
        unknown = sorted(set(only) - {s for s, _ in sessions})
        if unknown:
            raise ValueError(f"unknown/excluded session ids: {unknown}")
        if out.resolve() == default_out.resolve():
            raise ValueError("--sessions requires --out different from the default output dir")
        sessions = [s for s in sessions if s[0] in set(only)]
    primaries = sorted((bdir / "gaze_dataset" / "file").glob("*.csv"))
    header = pd.read_csv(primaries[0], nrows=0).columns.tolist()  # schema = primary header
    (out / "file").mkdir(parents=True, exist_ok=True)
    refmap = _reference_map(bdir / "gaze_dataset" / "columns.csv")
    parts = pd.read_csv(bdir / "participants.csv", dtype=str, na_filter=False).set_index("session_id", drop=False)
    prows, drops, cross = [], [], []
    int_cols = None  # derived lazily from the primary files, only if a converted session exists
    for sid, src in sessions:
        if src == SRC_BEGAD:
            ev = read_text(bdir / "gaze_dataset" / "file" / f"{sid}.csv")
            if ev.columns.tolist() != header:
                raise ValueError(f"{sid}: header differs from primary header")
            mism = 0
        else:
            raw = read_original(odir / "20250305" / f"BEGAD_ETRA25_{sid}.csv")
            ev, mism = convert_original(raw, sid, parts.loc[sid], cfg, header, refmap)
            if int_cols is None:
                int_cols = integer_columns(primaries)
            ev = intify(ev, int_cols)
        kept, dropped, stats = process_events(ev, cfg, src)
        kept.to_csv(out / "file" / f"{sid}.csv", index=False)
        drops.append(dropped)
        row = parts.loc[sid].to_dict() if sid in parts.index else {"session_id": sid}
        row.update(source=src, n_task_medianame_mismatch=mism, **stats)
        row["conversion_note"] = CONVERSION_NOTE if src == SRC_ORIG else ""
        prows.append(row)
        if src == SRC_BEGAD:
            c = crosscheck(sid, ev, cfg)
            if c:
                cross.append(c)
    P = pd.DataFrame(prows)
    P.to_csv(out / "participants.csv", index=False)
    qc_cols = ["session_id", "source", "n_events_in", "n_events_out"] + [f"n_{r}" for r in DROP_REASONS] + \
              ["n_ts_non_monotonic", "n_overlaps", "n_xy_out_of_bounds", "n_one_eye_valid"]
    P[qc_cols].to_csv(out / "qc_summary.csv", index=False)
    D = pd.concat(drops) if drops else pd.DataFrame(columns=["session_id", "event_type", "event_index", "start_ms", "drop_reason"])
    D.to_csv(out / "dropped_events.csv", index=False)
    ex = pd.DataFrame(excluded, columns=["session_id", "reason", "where"])
    ex.to_csv(out / "excluded_sessions.csv", index=False)
    pd.DataFrame(cross).to_csv(out / "crosscheck_original.csv", index=False)
    return {"participants": P, "dropped": D, "crosscheck": pd.DataFrame(cross), "excluded": excluded,
            "conflicts": conflicts}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None)
    ap.add_argument("--sessions", nargs="*", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.sessions and not a.out:
        ap.error("--sessions requires --out (a subset must not overwrite the full output)")
    try:
        res = run(load_config(a.config), a.sessions, a.out)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    P = res["participants"]
    cols = ["n_events_in", "n_events_out"] + [f"n_{r}" for r in DROP_REASONS] + ["n_xy_out_of_bounds"]
    print(f"sessions: {len(P)}")
    print(P[cols].astype(int).sum().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
