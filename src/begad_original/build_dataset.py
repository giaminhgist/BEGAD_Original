"""Build the BEGAD_Dataset from the raw Tobii Studio export.

    uv run python -m begad_original.build_dataset --config config.toml
        [--only metadata|gaze|sound|stimuli|readme|align] [--subjects ID,...] [--overwrite] [--workers N]

Pipeline: index_recordings -> load_sessions -> resolve_sessions -> build_metadata (phase A),
then build_gaze (one row per gaze event), build_sound (WAV + task timing + events),
build_stimuli, build_readme. All dataset-specific values live in config.toml.
Every skipped/failed item goes to build_report.csv (column `stage` = metadata/gaze/sound/stimuli).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import subprocess
import tomllib
import time
import wave
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

REPORT_COLS = ["stage", "level", "session_id", "message"]


# --------------------------------------------------------------------------- config / helpers

def load_config(path: str | Path) -> dict:
    """Read config.toml; paths are resolved against its directory (stored as cfg['_root'])."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_root"] = path.parent
    cfg["_hash"] = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    return cfg


def p(cfg: dict, key: str) -> Path:
    """Absolute path for cfg['paths'][key]."""
    return cfg["_root"] / cfg["paths"][key]


def log(report: list, level: str, session_id: str, message: str) -> None:
    report.append((level, session_id, message))


def parse_name(name: str, cfg: dict) -> tuple[tuple[str, int] | None, bool]:
    """Raw recording name / subject ID -> ((PREFIX, number) or None, is_second_visit).

    The number must not be followed by a digit, '.' or '/' (date-like names such as
    'BEG 1/8/2018' or 'BEG 27.7.2018' have no ID). The second-visit marker is configured
    (case-insensitive, separator-agnostic, see config.toml).
    """
    ids = cfg["ids"]
    m = re.match(ids["name_regex"], name.strip(), flags=re.I)
    if not m:
        return None, False
    prefix = (m.group(1) or ids["default_prefix"]).upper()
    prefix = ids["prefix_alias"].get(prefix, prefix)
    second = bool(re.search(ids["second_visit_regex"], m.group(3), flags=re.I))
    return (prefix, int(m.group(2))), second


def id_key(subject_id: str, cfg: dict) -> tuple[str, int] | None:
    return parse_name(subject_id, cfg)[0]


def group_label(raw, cfg: dict) -> str:
    """Participants/xlsx group label -> output label (case-insensitive, whitespace-trimmed)."""
    g = cfg["groups"]
    table = {str(k).strip().lower(): v for k, v in g["label_map"].items()}
    return table.get(str(raw).strip().lower(), g["unknown"])


def sex_label(code, cfg: dict):
    """0/1 sex code -> label via config [sex.labels]; NaN when missing or unknown."""
    if pd.isna(code):
        return np.nan
    return cfg.get("sex", {}).get("labels", {}).get(str(int(code)), np.nan)


# --------------------------------------------------------------------------- report io

def write_report(cfg: dict, stage: str, report: list, session_ids: list[str] | None = None) -> pd.DataFrame:
    """Store report rows of one stage in build_report.csv, keeping the other stages.

    With session_ids (subset run) only rows of those sessions (and of the stage) are replaced.
    """
    path = p(cfg, "out_dir") / "build_report.csv"
    new = pd.DataFrame([(stage, *r) for r in report], columns=REPORT_COLS)
    if path.exists():
        old = pd.read_csv(path, dtype=str, keep_default_na=False)
        if "stage" not in old.columns:
            old.insert(0, "stage", "metadata")
        same = old["stage"] == stage
        drop = same if session_ids is None else same & old["session_id"].isin(session_ids)
        new = pd.concat([old[~drop], new], ignore_index=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    new.to_csv(path, index=False)
    return new


def upsert_csv(path: Path, df: pd.DataFrame, session_ids: list[str], full: bool) -> None:
    """Write df; on subset runs keep the rows of sessions that were not processed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not full:
        old = pd.read_csv(path)
        df = pd.concat([old[~old["session_id"].isin(session_ids)], df], ignore_index=True)
    df.to_csv(path, index=False)


# --------------------------------------------------------------------------- step 3: index

def read_tsv_head(path: Path) -> tuple[str, float]:
    """(RecordingName, RecordingDuration ms) from the first data row (files are huge)."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter="\t")
        header = next(rows)
        first = next(rows)
    dur = first[header.index("RecordingDuration")].replace(",", ".")
    return first[header.index("RecordingName")], float(dur)


def index_recordings(cfg: dict, report: list | None = None) -> pd.DataFrame:
    """One row per DB recording with parsed ID key, audio file and matching exported TSV."""
    report = [] if report is None else report
    con = sqlite3.connect(f"file:{p(cfg, 'db')}?mode=ro", uri=True)
    try:
        rec = pd.read_sql(
            "SELECT RecordingId AS recording_id, Name AS name, CreationDate AS recording_date,"
            " (Stop - Start) / 1000.0 AS duration_ms FROM Recording", con)
        audio = pd.read_sql(
            "SELECT ms.RecordingId AS recording_id, f.FileName AS audio_source FROM MediaSeq ms"
            " JOIN Media m ON m.MediaId = ms.MediaId JOIN File f ON f.FileId = m.FileId"
            " WHERE ms.MediaType = 3", con).drop_duplicates("recording_id")
    finally:
        con.close()
    rec = rec.merge(audio, on="recording_id", how="left")
    parsed = [parse_name(n, cfg) for n in rec["name"]]
    rec["key"] = [k for k, _ in parsed]
    rec["is_second_visit"] = [s for _, s in parsed]
    sounds = p(cfg, "sounds_dir")
    rec["has_audio"] = [isinstance(a, str) and (sounds / a).exists() for a in rec["audio_source"]]
    rec["tsv_path"] = match_tsv(cfg, rec, report)
    rec["has_gaze"] = rec["tsv_path"].notna()
    return rec.sort_values(["name", "recording_date"]).reset_index(drop=True)


def match_tsv(cfg: dict, rec: pd.DataFrame, report: list) -> list:
    """Match exported TSVs to recordings by (RecordingName, RecordingDuration).

    All (TSV, recording) pairs with equal name and |duration difference| <= tolerance are
    candidates; they are assigned in ascending |difference| order (one TSV per recording and
    one recording per TSV), so the closest duration wins whatever the file order.
    """
    tol = cfg["resolution"]["match_tolerance_ms"]
    root = cfg["_root"]
    by_name = {n: g for n, g in rec.groupby("name")}
    cands, heads = [], {}
    for tsv in sorted(p(cfg, "tsv_dir").glob("*.tsv")):
        name, dur = read_tsv_head(tsv)
        heads[tsv] = (name, dur)
        g = by_name.get(name)
        if g is None:
            continue
        for _, r in g.iterrows():
            d = abs(r["duration_ms"] - dur)
            if d <= tol:
                cands.append((d, tsv.name, r["recording_id"], tsv))
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    used_tsv, out = set(), {}
    for d, _, rid, tsv in cands:
        if tsv in used_tsv or rid in out:
            continue
        used_tsv.add(tsv)
        out[rid] = os.path.relpath(tsv, root)  # works for tsv_dir outside the config dir
    for tsv, (name, dur) in heads.items():
        if tsv not in used_tsv:
            log(report, "warning", "", f"TSV {tsv.name}: no free DB recording with name {name!r} and duration {dur} ms")
    return [out.get(r) for r in rec["recording_id"]]


# --------------------------------------------------------------------------- sessions

def load_pairs(cfg: dict, report: list | None = None) -> pd.DataFrame:
    """Longitudinal pairs from the xlsx (columns renamed via config). Rows with a blank
    follow-up or baseline ID are skipped with a report warning; fully blank rows silently."""
    cols = cfg["pairs"]["columns"]
    x = pd.read_excel(p(cfg, "pairs_xlsx"), dtype=str)
    missing = [c for c in cols if c not in x.columns]
    if missing:
        raise KeyError(f"pairs xlsx lacks columns {missing}")
    x = x.rename(columns=cols)[list(cols.values())]
    x = x.apply(lambda c: c.str.strip()).replace("", pd.NA)
    x = x.dropna(how="all")
    bad = x["followup_id"].isna() | x["baseline_id"].isna()
    for i in x.index[bad]:
        if report is not None:
            what = "follow-up" if pd.isna(x.at[i, "followup_id"]) else "baseline"
            log(report, "warning", "", f"pairs xlsx row {i + 2}: blank {what} ID (follow-up={x.at[i, 'followup_id']!r},"
                f" baseline={x.at[i, 'baseline_id']!r}); row skipped")
    return x[~bad].reset_index(drop=True)


def load_sessions(cfg: dict, report: list) -> pd.DataFrame:
    """Baseline sessions (participants file + baseline IDs of the pairs file) and follow-up sessions."""
    pc = cfg["participants"]
    part = pd.read_csv(p(cfg, "participants_csv"), dtype=str)
    pairs = load_pairs(cfg, report)
    rows = []
    for _, r in part.iterrows():
        pid = r[pc["id_col"]]
        rows.append(dict(session_id=pid, subject_id=pid, visit="baseline",
                         group=group_label(r[pc["group_col"]], cfg), group_source="participants",
                         used_in_analysis=True))
    known = set(part[pc["id_col"]])
    for _, r in pairs.iterrows():
        if r.baseline_id not in known:
            known.add(r.baseline_id)
            rows.append(dict(session_id=r.baseline_id, subject_id=r.baseline_id, visit="baseline",
                             group=group_label(r.group_baseline, cfg), group_source="pairs",
                             used_in_analysis=False))
            log(report, "warning", r.baseline_id, "baseline not in participants file; group taken from pairs file")
    base_group = {r["session_id"]: r["group"] for r in rows}
    for _, r in pairs.iterrows():
        used = str(r.used_in_analysis).strip().lower() == "yes"
        rows.append(dict(session_id=r.followup_id, subject_id=r.baseline_id, visit="followup",
                         group=group_label(r.group_followup, cfg), group_source="pairs",
                         used_in_analysis=used))
        if group_label(r.group_baseline, cfg) != base_group[r.baseline_id]:
            log(report, "warning", r.baseline_id,
                f"baseline group differs: participants/pairs say {base_group[r.baseline_id]} vs {group_label(r.group_baseline, cfg)}")
    s = pd.DataFrame(rows)
    for sid in s.loc[s.session_id.duplicated(), "session_id"]:
        log(report, "error", sid, "duplicate session_id")
    s["group_code"] = s["group"].map(cfg["groups"]["codes"]).astype("Int64")
    s["key"] = [id_key(i, cfg) for i in s["session_id"]]
    for _, r in s[s["key"].isna()].iterrows():
        log(report, "error", r.session_id, "ID cannot be normalised")
    return s


def describe(r) -> str:
    return f"{r['name']!r} ({r['duration_ms']:.0f} ms, {str(r['recording_date'])[:19]})"


def validate_override(sid, visit, row, ov, key, cfg, report) -> bool:
    """Overrides skip the default choice, not the sanity checks (each can be waived per override)."""
    ok = True
    if row["key"] != key and not ov.get("key_mismatch_ok", False):
        log(report, "error", sid, f"override {row['name']!r} has ID key {row['key']} != session key {key} (set key_mismatch_ok to waive)")
        ok = False
    if row["duration_ms"] < cfg["resolution"]["min_duration_s"] * 1000 and not ov.get("allow_short", False):
        log(report, "error", sid, f"override {row['name']!r} is shorter than min_duration_s (set allow_short to waive)")
        ok = False
    if row["is_second_visit"] and visit == "baseline" and not ov.get("allow_second_visit", False):
        log(report, "error", sid, f"override {row['name']!r} is a second-visit recording for a baseline (set allow_second_visit to waive)")
        ok = False
    return ok


def pick_recording(sid: str, visit: str, key, cands: pd.DataFrame, all_recs: pd.DataFrame, cfg: dict, report: list):
    """Choose one recording for a session: override (validated), else default rule.

    Default: drop recordings shorter than min_duration_s; drop second-visit recordings unless the
    session is a follow-up and resolution.followup_allow_second_visit is true; take the latest
    CreationDate. Returns (row, reason) or None."""
    res = cfg["resolution"]
    ov = cfg.get("recording_overrides", {}).get(sid)
    if ov:
        hit = all_recs[all_recs["name"] == ov["name"]]       # may be a name without a parsable ID
        if "duration_ms" in ov:
            hit = hit[(hit["duration_ms"] - ov["duration_ms"]).abs() <= res["match_tolerance_ms"]]
        if len(hit) != 1:
            log(report, "error", sid, f"override {ov} matches {len(hit)} recordings (need exactly 1)")
            return None
        if not validate_override(sid, visit, hit.iloc[0], ov, key, cfg, report):
            return None
        return hit.iloc[0], "override"
    allow_second = visit == "followup" and res.get("followup_allow_second_visit", False)
    ok = cands[(allow_second | ~cands["is_second_visit"]) & (cands["duration_ms"] >= res["min_duration_s"] * 1000)]
    if ok.empty:
        return None
    reason = "only eligible candidate" if len(ok) == 1 else "latest recording_date among eligible"
    return ok.sort_values("recording_date").iloc[-1], reason


def resolve_sessions(cfg: dict, rec_index: pd.DataFrame, sessions: pd.DataFrame, report: list) -> pd.DataFrame:
    """Attach the chosen recording to each session; log every duplicate decision and unused recording.

    A recording is never assigned to two sessions: the later session is left unassigned (error)."""
    keyed = rec_index.dropna(subset=["key"])
    chosen_rows, chosen_ids = [], {}
    for _, s in sessions.iterrows():
        sid = s.session_id
        cands = keyed[keyed["key"] == s.key] if isinstance(s.key, tuple) else keyed.iloc[0:0]
        has_ov = sid in cfg.get("recording_overrides", {})
        pick = pick_recording(sid, s.visit, s.key, cands, rec_index, cfg, report) if (len(cands) or has_ov) else None
        if pick is None:
            nobody_expected = s.visit == "followup" and pd.notna(s.used_in_analysis) and not s.used_in_analysis
            msg = f"no usable recording for key {s.key} ({len(cands)} raw candidates)"
            if nobody_expected and len(cands) == 0:
                msg = f"no raw recording for key {s.key} (follow-up not recorded)"
            log(report, "warning" if nobody_expected else "error", sid, msg)
            chosen_rows.append(None)
            continue
        row, reason = pick
        if len(cands) > 1 or reason == "override":
            lst = "; ".join(describe(c) for _, c in cands.sort_values("recording_date").iterrows())
            log(report, "info", sid, f"duplicate decision: candidates [{lst}]; chosen {describe(row)}; reason: {reason}")
        if row.recording_id in chosen_ids:
            log(report, "error", sid, f"recording {row['name']!r} already assigned to {chosen_ids[row.recording_id]}; session left unassigned")
            chosen_rows.append(None)
            continue
        chosen_ids[row.recording_id] = sid
        if not row.has_gaze:
            log(report, "warning", sid, f"chosen recording {describe(row)} has no exported gaze TSV")
        chosen_rows.append(row)
    cols = ["recording_id", "name", "recording_date", "duration_ms", "tsv_path", "audio_source", "has_gaze", "has_audio"]
    got = pd.DataFrame([r[cols] if r is not None else pd.Series(dtype=object) for r in chosen_rows], index=sessions.index)
    out = sessions.join(got.reindex(columns=cols)).rename(columns={"name": "raw_recording_name"})
    for c in ("has_gaze", "has_audio"):
        out[c] = out[c].fillna(False).astype(bool)
    report_unused(cfg, rec_index, sessions, chosen_ids, report)
    return out


def report_unused(cfg, rec_index, sessions, chosen_ids, report) -> None:
    wanted = set(sessions["key"].dropna())
    listed = set(cfg["ids"]["listed_prefixes"])
    override_keys = {id_key(sid, cfg) for sid in cfg.get("recording_overrides", {})}
    chosen_date = rec_index[rec_index.recording_id.isin(chosen_ids)].groupby("key")["recording_date"].min().to_dict()
    for _, r in rec_index[~rec_index.recording_id.isin(chosen_ids)].iterrows():
        if r.key is None or r.key[0] not in listed:
            cat = "junk"
        elif r.is_second_visit:
            cat = "second_visit"
        elif r.key not in wanted:
            cat = "unlisted"
        elif r.key in override_keys:
            earlier = r.recording_date < chosen_date.get(r.key, r.recording_date)
            cat = f"duplicate ({'earlier' if earlier else 'later'} session, not used)"
        else:
            cat = "duplicate"
        log(report, "info", "", f"unused raw recording [{cat}]: {describe(r)}; gaze_tsv={'yes' if r.has_gaze else 'no'}")


# --------------------------------------------------------------------------- step 5: metadata

def load_cogdata(cfg: dict, report: list) -> pd.DataFrame:
    """COGDATA with English column names, numeric scores (blank -> NaN).

    Duplicate id values (PotNumero): error in the report, the first row is kept."""
    c = cfg["cogdata"]
    raw = pd.read_csv(p(cfg, "cogdata_csv"), dtype=str, encoding="utf-8-sig")
    raw = raw.apply(lambda col: col.str.strip()).replace("", pd.NA)
    dup = raw[c["id_col"]].notna() & raw[c["id_col"]].duplicated()
    for i in raw.index[dup]:
        log(report, "error", raw.at[i, c["id_col"]], f"duplicate {c['id_col']} in COGDATA (row {i + 2}); first row kept")
    raw = raw[~dup]
    out = pd.DataFrame({"cog_id": raw[c["id_col"]], "cog_original_tag": raw[c["tag_col"]]})
    for fin, eng in c["columns"].items():
        num = pd.to_numeric(raw[fin], errors="coerce")        # '.5' -> 0.5
        for i in raw.index[raw[fin].notna() & num.isna()]:
            log(report, "warning", raw.at[i, c["id_col"]], f"COGDATA {fin}={raw.at[i, fin]!r} not numeric -> NaN")
        for i in num.index[num > c.get("warn_above", {}).get(eng, float("inf"))]:
            log(report, "warning", raw.at[i, c["id_col"]], f"COGDATA {eng}={num[i]} above expected maximum (kept as is)")
        out[eng] = num
    return out


def cog_lookup(cfg: dict, cog: pd.DataFrame, sid: str, report: list | None = None):
    """Row index in COGDATA for a session. Precedence:
    1. the session id as PotNumero; 2. cog_id_alias[sid] as PotNumero; 3. cog_id_alias[sid] as
    OriginalTag (several matches: error in the report, first used). None when nothing matches."""
    by_id = dict(zip(cog["cog_id"], cog.index))
    if sid in by_id:
        return by_id[sid]
    alias = cfg["cogdata"]["cog_id_alias"].get(sid)
    if alias is None:
        return None
    if alias in by_id:
        return by_id[alias]
    tags = cog.index[cog["cog_original_tag"] == alias]
    if len(tags) > 1 and report is not None:
        log(report, "error", sid, f"alias {alias!r} matches {len(tags)} COGDATA OriginalTag rows; first used")
    return tags[0] if len(tags) else None


def build_longitudinal_pairs(cfg: dict, resolved: pd.DataFrame, report: list) -> pd.DataFrame:
    x = load_pairs(cfg)
    gaze = resolved.set_index("session_id")["has_gaze"]
    out = pd.DataFrame({"followup_id": x.followup_id, "baseline_id": x.baseline_id,
                        "group_baseline": [group_label(g, cfg) for g in x.group_baseline],
                        "group_followup": [group_label(g, cfg) for g in x.group_followup]})
    codes = cfg["groups"]["codes"]
    gb, gf = out.group_baseline.map(codes), out.group_followup.map(codes)
    out["converter"] = [pd.NA if pd.isna(a) or pd.isna(b) else bool(b > a) for a, b in zip(gb, gf)]
    out["converter"] = out["converter"].astype("boolean")
    out["used_in_analysis"] = x.used_in_analysis.str.strip().str.lower().eq("yes")
    out["reading_at_both_visits"] = x.reading_at_both_visits.str.strip().str.lower().map({"yes": True, "no": False}).astype("boolean")
    out["has_gaze_baseline"] = out.baseline_id.map(gaze).fillna(False).astype(bool)
    out["has_gaze_followup"] = out.followup_id.map(gaze).fillna(False).astype(bool)
    out["comment"] = x.comment.fillna("").values
    for _, r in out.iterrows():
        if r.used_in_analysis and not (r.has_gaze_baseline and r.has_gaze_followup):
            log(report, "error", r.followup_id, "pair used in analysis but a visit has no gaze TSV")
    # sanity: aliases in config agree with the xlsx comments ("... under a later ID (BEGMCI-023)")
    for _, r in x.dropna(subset=["comment"]).iterrows():
        m = re.search(r"later ID \(([^)]+)\)", r.comment)
        if m and cfg["cogdata"]["cog_id_alias"].get(r.followup_id) != m.group(1):
            log(report, "warning", r.followup_id, f"xlsx comment names {m.group(1)} but cog_id_alias differs")
    return out


def build_metadata(cfg: dict, subjects: list[str] | None = None, write: bool = True):
    """Phase A. Returns (participants, pairs, report) DataFrames; writes CSVs to out_dir if write."""
    report: list = []
    rec_index = index_recordings(cfg, report)
    sessions = load_sessions(cfg, report)
    resolved = resolve_sessions(cfg, rec_index, sessions, report)

    cog = load_cogdata(cfg, report)
    score_cols = list(cfg["cogdata"]["columns"].values())
    idx = [cog_lookup(cfg, cog, s, report) for s in resolved.session_id]
    scores = cog.reindex([i if i is not None else -1 for i in idx])[["cog_original_tag"] + score_cols]
    scores.index = resolved.index
    resolved = resolved.join(scores)
    resolved["sex_label"] = [sex_label(v, cfg) for v in resolved["sex"]]
    resolved["in_cogdata"] = [i is not None for i in idx]
    used = {cog.at[i, "cog_id"] for i in idx if i is not None}
    for cid in cog["cog_id"]:
        if cid not in used:
            log(report, "info", cid, "COGDATA row not used by any session")
    for _, r in resolved[~resolved.in_cogdata].iterrows():
        log(report, "info", r.session_id, "not in COGDATA: score columns are NaN")

    cols = (["session_id", "subject_id", "visit", "group", "group_code", "group_source", "age", "sex", "sex_label"]
            + [c for c in score_cols if c not in ("age", "sex")] + ["cog_original_tag",
               "raw_recording_name", "recording_id", "recording_date", "duration_ms", "tsv_path",
               "audio_source", "has_gaze", "has_audio", "used_in_analysis", "in_cogdata"])
    # has_audio = raw ASF exists now; the sound step narrows it to usable audio (audio_file_exists stays)
    resolved["audio_file_exists"] = resolved["has_audio"]
    resolved["audio_exclusion_reason"] = ""
    cols = cols + ["audio_file_exists", "audio_exclusion_reason"]
    participants = resolved[cols].copy()
    participants["used_in_analysis"] = participants["used_in_analysis"].astype("boolean")
    pairs = build_longitudinal_pairs(cfg, resolved, report)

    report_df = pd.DataFrame([("metadata", *r) for r in report], columns=REPORT_COLS)
    if write:                                  # always the full tables, never a --subjects subset
        out = p(cfg, "out_dir")
        out.mkdir(parents=True, exist_ok=True)
        participants.to_csv(out / "participants.csv", index=False)
        pairs.to_csv(out / "longitudinal_pairs.csv", index=False)
        write_report(cfg, "metadata", report)
    if subjects:
        keep = participants.session_id.isin(subjects) | participants.subject_id.isin(subjects)
        participants = participants[keep]
        pairs = pairs[pairs.followup_id.isin(subjects) | pairs.baseline_id.isin(subjects)]
    return participants, pairs, report_df


# --------------------------------------------------------------------------- tasks (shared by gaze and sound)

def connect_db(cfg: dict) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p(cfg, 'db')}?mode=ro", uri=True)


def session_tasks(con: sqlite3.Connection | None, recording_id: str, cfg: dict,
                  ts: np.ndarray | None = None, media: np.ndarray | None = None,
                  report: list | None = None, session_id: str = "") -> pd.DataFrame:
    """Task intervals of one recording on the recording timeline (ms since Recording.Start).

    From the DB: MediaSeq rows whose MediaType is in cfg tasks.media_types (1 = image,
    10 = instruction element) ordered by Start -> task_idx 0..N-1, task_name = Media.Name,
    interval (Start - Recording.Start)/1000 .. (Stop - Recording.Start)/1000 (DB units are us).
    Fallback (no such rows, or no DB): contiguous runs of non-empty MediaName in the gaze samples
    (ts = RecordingTimestamp, media = MediaName); the end of a run is the timestamp of the next sample
    (or last + median step), so the last sample of a run and one-sample runs are inside the interval.
    Columns: task_idx, task_name, start_ms, end_ms, source.
    Overlapping DB intervals are reported (warning); precedence in assign_tasks: the task that starts
    later wins inside an overlap.
    """
    types = list(cfg["tasks"]["media_types"])
    df = pd.DataFrame()
    if con is not None:
        q = ("SELECT m.Name AS task_name, (ms.Start - r.Start) / 1000.0 AS start_ms,"
             " (ms.Stop - r.Start) / 1000.0 AS end_ms FROM MediaSeq ms"
             " JOIN Media m ON m.MediaId = ms.MediaId JOIN Recording r ON r.RecordingId = ms.RecordingId"
             f" WHERE ms.RecordingId = ? AND ms.MediaType IN ({','.join('?' * len(types))}) ORDER BY ms.Start")
        df = pd.read_sql(q, con, params=[recording_id, *types])
        df["source"] = "db"
    if df.empty and ts is not None and media is not None:
        ts = np.asarray(ts, float)
        m = pd.Series(media).fillna("").to_numpy()
        change = np.r_[True, m[1:] != m[:-1]]
        run = np.cumsum(change)
        step = float(np.median(np.diff(ts))) if len(ts) > 1 else 1.0
        nxt = np.r_[ts[1:], ts[-1] + step] if len(ts) else ts
        d = pd.DataFrame({"run": run, "t": ts, "end": nxt, "m": m})
        d = d[d["m"] != ""].groupby("run").agg(task_name=("m", "first"), start_ms=("t", "min"), end_ms=("end", "max"))
        df = d.reset_index(drop=True)
        df["source"] = "media_runs"
    df.insert(0, "task_idx", np.arange(len(df)))
    if report is not None and len(df) > 1:
        bad = np.flatnonzero(df["start_ms"].to_numpy()[1:] < df["end_ms"].to_numpy()[:-1]) + 1
        for i in bad:
            log(report, "warning", session_id, f"task intervals overlap: {df.at[i - 1, 'task_name']!r} ends "
                f"{df.at[i - 1, 'end_ms']:.1f} ms after {df.at[i, 'task_name']!r} starts {df.at[i, 'start_ms']:.1f} ms; later task wins")
    return df.reset_index(drop=True)


def assign_tasks(t: np.ndarray, tasks: pd.DataFrame) -> np.ndarray:
    """Task index of each timestamp (ms): start <= t < end, otherwise -1."""
    if tasks.empty:
        return np.full(len(t), -1)
    starts, ends = tasks["start_ms"].to_numpy(), tasks["end_ms"].to_numpy()
    i = np.searchsorted(starts, t, side="right") - 1
    ok = (i >= 0) & (t < ends[np.clip(i, 0, None)])
    return np.where(ok, tasks["task_idx"].to_numpy()[np.clip(i, 0, None)], -1)


# --------------------------------------------------------------------------- step 6: gaze

def snake(raw: str) -> str:
    """Raw Tobii column -> snake_case with unit suffix: 'GazePointLeftX (ADCSpx)' -> 'gaze_point_left_x_adcs_px'."""
    base, _, unit = raw.partition(" (")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", base).lower()
    unit = {"ADCSpx": "adcs_px", "MCSpx": "mcs_px", "ADCSmm": "adcs_mm"}.get(unit.rstrip(")"), unit.rstrip(")").lower())
    return f"{s}_{unit}" if unit else s


# Sample-level columns copied verbatim from the first/last sample of an event (reference BEGAD_ETRA25 columns).
SAMPLE_RAW = (
    ["MediaName", "MediaPosX (ADCSpx)", "MediaPosY (ADCSpx)", "MediaWidth", "MediaHeight", "GazePointIndex"]
    + [f"GazePoint{s}{a} (ADCSpx)" for s in ("Left", "Right") for a in "XY"]
    + [f"GazePoint{a} (ADCSpx)" for a in "XY"] + [f"GazePoint{a} (MCSpx)" for a in "XY"]
    + [f"GazePoint{s}{a} (ADCSmm)" for s in ("Left", "Right") for a in "XY"]
    + [f"StrictAverageGazePoint{a} (ADCSmm)" for a in "XY"]
    + [f"EyePos{s}{a} (ADCSmm)" for s in ("Left", "Right") for a in "XYZ"]
    + ["DistanceLeft", "DistanceRight", "PupilLeft", "PupilRight", "ValidityLeft", "ValidityRight"])
SAMPLE_NAMES = [snake(r) for r in SAMPLE_RAW]
# Event-level raw columns (short internal names)
EVENT_RAW = {"RecordingTimestamp": "t", "FixationIndex": "fix_idx", "SaccadeIndex": "sac_idx",
             "GazeEventType": "etype", "GazeEventDuration": "gdur",
             "FixationPointX (MCSpx)": "fpx", "FixationPointY (MCSpx)": "fpy"}
RAW_GAZE_COLS = {**EVENT_RAW, **{r: snake(r) for r in SAMPLE_RAW}}
NUMERIC_SAMPLE_COLS = [c for c in RAW_GAZE_COLS.values() if c not in ("media_name", "etype")]
# Reference HasNulls (verified on 4 sessions, 100 % of rows): a row has nulls when FixationPoint X/Y or any
# GazePoint*/StrictAverage*/EyePos*/Distance*/Pupil*/Validity* column (not GazePointIndex, not Media*) is empty.
NULL_CHECK = ["fpx", "fpy"] + [n for n in SAMPLE_NAMES if n.startswith(
    ("gaze_point_", "strict_average", "eye_pos_", "distance_", "pupil_", "validity_")) and n != "gaze_point_index"]


def detect_decimal(path: Path, setting: str = "auto") -> str:
    """'.' or ','. 'auto' scans the ADCSmm columns in chunks until a value with a separator is found
    (a leading all-empty stretch does not matter); both separators in one file is an error;
    no evidence in the whole file -> '.'. The reference export uses ','."""
    if setting in (",", "."):
        return setting
    comma = dot = False
    for chunk in pd.read_csv(path, sep="\t", usecols=lambda c: "(ADCSmm)" in c, dtype=str,
                             chunksize=20000, encoding="utf-8-sig"):
        flat = pd.concat([chunk[c] for c in chunk.columns]).dropna()
        comma |= bool(flat.str.contains(r"\d,\d", regex=True).any())
        dot |= bool(flat.str.contains(r"\d\.\d", regex=True).any())
        if comma or dot:
            break
    if comma and dot:
        raise ValueError(f"{path.name}: both ',' and '.' occur in numeric columns")
    return "," if comma else "."


def read_gaze_tsv(path: Path, cfg: dict) -> tuple[pd.DataFrame, str]:
    """Selected columns of a Tobii export under short names; returns (samples, decimal separator)."""
    dec = detect_decimal(path, cfg["gaze"].get("decimal", "auto"))
    df = pd.read_csv(path, sep="\t", usecols=lambda c: c in RAW_GAZE_COLS, decimal=dec,
                     encoding="utf-8-sig", low_memory=False)
    df = df.rename(columns=RAW_GAZE_COLS)
    for c in RAW_GAZE_COLS.values():
        if c not in df.columns:
            df[c] = np.nan
    for c in NUMERIC_SAMPLE_COLS:
        if df[c].dtype == object or str(df[c].dtype) in ("str", "string"):
            raise ValueError(f"{path.name}: column {c} not numeric with decimal {dec!r}")
    return df, dec


def angle_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Angle in degrees between row vectors a and b (n, 3); NaN rows give NaN."""
    cross = np.linalg.norm(np.cross(a, b), axis=1)
    return np.degrees(np.arctan2(cross, (a * b).sum(axis=1)))


def angular_amplitude(g1, g2, eye) -> float:
    """Visual angle (deg) between two gaze points on the screen plane (ADCSmm x, y; z = 0) seen from
    an eye at (x, y, z) mm (z = distance in front of the screen)."""
    g1, g2, e = (np.asarray(v, float) for v in (g1, g2, eye))
    a = np.array([[g1[0] - e[0], g1[1] - e[1], -e[2]]])
    b = np.array([[g2[0] - e[0], g2[1] - e[1], -e[2]]])
    return float(angle_deg(a, b)[0])


def _mean2(l: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Element-wise mean of two arrays ignoring NaN; NaN when both are NaN."""
    n = np.isfinite(l).astype(float) + np.isfinite(r)
    s = np.nan_to_num(l) + np.nan_to_num(r)
    return np.where(n > 0, s / np.where(n > 0, n, 1), np.nan)


def _pair_angle(x0, y0, x1, y1, ex, ey, ez) -> np.ndarray:
    return angle_deg(np.c_[x0 - ex, y0 - ey, -ez], np.c_[x1 - ex, y1 - ey, -ez])


def _dir360(dx, dy) -> np.ndarray:
    """Direction of (dx, dy) in degrees [0, 360), screen y DOWN: 0 = right, 90 = down, 180 = left, 270 = up."""
    return np.degrees(np.arctan2(dy, dx)) % 360.0


EVENT_COLS = (["task_idx", "task_name", "end_task_idx", "end_task_name", "event_type", "event_index",
               "start_ms", "end_ms", "duration_ms", "fix_x_mcs", "fix_y_mcs",
               "has_nulls", "has_nulls_start", "has_nulls_end",
               "amplitude_deg", "absolute_direction_deg", "relative_direction_deg",
               "saccadic_amplitude", "absolute_saccadic_direction", "relative_saccadic_direction"]
              + [f"start_{n}" for n in SAMPLE_NAMES] + [f"end_{n}" for n in SAMPLE_NAMES])


def _fixation_centroids(df: pd.DataFrame, etype: np.ndarray, idx: np.ndarray, valid_max: int, fallback: int,
                        minor_eye_fraction: float = 0.05) -> pd.DataFrame:
    """Centroid of every Fixation index (also of fixations without a usable sample), as Tobii's saccadic
    columns need the previous fixation: per-eye mean of the gaze point (mm) and eye position over the
    samples where that eye is valid (Validity <= valid_max), then the mean of the two eye centroids; a
    fixation with no such sample uses Validity <= fallback. An eye with fewer than minor_eye_fraction x the
    samples of the other eye (e.g. one bogus sample of the second eye) is ignored: Tobii is not moved by such
    glitches (BEGMCI-016, BEG-248: 40-60 deg errors without this rule). Index: fixation index; columns gx, gy, ex, ey, ez."""
    n = len(df)
    nan = np.nan
    col = lambda c: df[c].to_numpy(float) if c in df.columns else np.full(n, nan)  # noqa: E731
    sel = (etype == "Fixation") & (idx >= 0)
    if not sel.any():
        return pd.DataFrame(columns=["gx", "gy", "ex", "ey", "ez"], dtype=float)
    out = []
    for vm in (valid_max, fallback):
        parts = {}
        for side in ("left", "right"):
            ok = col(f"validity_{side}") <= vm
            for nm, src in (("gx", f"gaze_point_{side}_x_adcs_mm"), ("gy", f"gaze_point_{side}_y_adcs_mm"),
                            ("ex", f"eye_pos_{side}_x_adcs_mm"), ("ey", f"eye_pos_{side}_y_adcs_mm"),
                            ("ez", f"eye_pos_{side}_z_adcs_mm")):
                parts[f"{nm}_{side}"] = np.where(ok, col(src), nan)
        t = pd.DataFrame(parts)[sel]
        t["idx"] = idx[sel].astype(int)
        g_ = t.groupby("idx")
        m = g_.mean()
        cnt = g_.count()
        nl, nr = cnt["gx_left"], cnt["gx_right"]
        for side, mine, other in (("left", nl, nr), ("right", nr, nl)):       # ignore a glitch eye with very few samples
            drop = (mine > 0) & (other > 0) & (mine < minor_eye_fraction * other)
            for c in ("gx", "gy", "ex", "ey", "ez"):
                m.loc[drop, f"{c}_{side}"] = nan
        out.append(pd.DataFrame({c: _mean2(m[f"{c}_left"].to_numpy(), m[f"{c}_right"].to_numpy())
                                 for c in ("gx", "gy", "ex", "ey", "ez")}, index=m.index))
    prim, fb = out
    return prim.where(prim["gx"].notna(), fb)


def build_events(df: pd.DataFrame, tasks: pd.DataFrame, valid_max: int = 0, keep_unclassified: bool = False,
                 max_gap_factor: float = 3.0, saccadic_method: str = "fixation_centroids",
                 centroid_fallback_valid_max: int = 1, minor_eye_fraction: float = 0.05) -> pd.DataFrame:
    """One row per gaze event, a lossless equivalent of the two reference (BEGAD_ETRA25) rows.

    Events: runs of consecutive raw samples with the same (GazeEventType, event index), also broken at raw
    time gaps > max_gap_factor * median step (rows missing from the export); a Fixation/Saccade sample with
    a missing index has index -1. A sample is *usable* when at least one eye has Validity <= valid_max
    (reference rule: 0; verified, it reproduces the reference first/last timestamps). The row of an event
    uses its first and last usable sample (`start_*`, `end_*` columns, verbatim); events without a usable
    sample are dropped, like Unclassified events unless keep_unclassified. Events are NOT split at task
    boundaries: task_idx is the task of the first sample, end_task_idx of the last.
    has_nulls_start / has_nulls_end reproduce the reference HasNulls of the first / last row (see NULL_CHECK).

    Saccadic metrics (degrees; direction 0 = right, 90 = down, in [0, 360); relative = change of direction
    to the previous one in [0, 360)):
    - amplitude_deg, absolute_direction_deg, relative_direction_deg on Saccade rows: between the first and
      last usable sample (mm gaze point of the valid eyes, seen from the mean eye position of the two samples).
    - saccadic_amplitude, absolute_saccadic_direction, relative_saccadic_direction on Fixation rows mirror
      Tobii's columns of the reference: with saccadic_method 'fixation_centroids' (default; reproduces the
      reference, median |diff| 0.01 deg) from the centroid of fixation index k-1 to that of fixation k (also
      when k-1 has no usable sample, so no row exists for it); centroid = mean of the per-eye centroids over
      samples with that eye valid (Validity <= valid_max; fallback Validity <= centroid_fallback_valid_max if
      none). With 'saccade_samples' the values are copied from the immediately preceding Saccade row.
    """
    n = len(df)
    nan = np.nan
    col = lambda c: df[c].to_numpy(float) if c in df.columns else np.full(n, nan)  # noqa: E731
    t = col("t")
    task = assign_tasks(t, tasks)
    names = dict(zip(tasks["task_idx"], tasks["task_name"]))
    etype = df["etype"].fillna("Unclassified").astype(str).to_numpy()
    classified = (etype == "Fixation") | (etype == "Saccade")
    raw_idx = np.where(etype == "Fixation", col("fix_idx"), np.where(etype == "Saccade", col("sac_idx"), nan))
    missing_index = int((classified & np.isnan(raw_idx)).sum())
    idx = np.nan_to_num(raw_idx, nan=-1)
    dt_all = np.diff(t)
    pos_dt = dt_all[dt_all > 0]
    step = float(np.median(pos_dt)) if len(pos_dt) else 0.0
    gap = np.r_[False, dt_all > max_gap_factor * step] if step > 0 else np.zeros(n, bool)
    pkey = pd.Series(list(zip(etype, idx)))
    change = (pkey != pkey.shift()).to_numpy()
    run = (change | gap).cumsum()
    n_gap_splits = int((gap & ~change).sum())

    vl, vr = col("validity_left"), col("validity_right")
    okl, okr = vl <= valid_max, vr <= valid_max
    usable = okl | okr
    keep_type = np.ones(n, bool) if keep_unclassified else classified
    kept = usable & keep_type
    pos = np.flatnonzero(kept)
    out_cols = EVENT_COLS
    all_runs = len(np.unique(run[keep_type])) if n else 0
    if len(pos) == 0:
        e = pd.DataFrame(columns=out_cols)
        e.attrs.update(missing_index_samples=missing_index, dropped_events=all_runs, gap_splits=n_gap_splits)
        return e
    rr = run[pos]
    is_first = np.r_[True, rr[1:] != rr[:-1]]
    is_last = np.r_[rr[1:] != rr[:-1], True]
    fi, la = pos[is_first], pos[is_last]

    gl = okl & np.isfinite(col("gaze_point_left_x_adcs_mm")) & np.isfinite(col("gaze_point_left_y_adcs_mm"))
    gr = okr & np.isfinite(col("gaze_point_right_x_adcs_mm")) & np.isfinite(col("gaze_point_right_y_adcs_mm"))
    el = okl & np.isfinite(col("eye_pos_left_x_adcs_mm")) & np.isfinite(col("eye_pos_left_z_adcs_mm"))
    er = okr & np.isfinite(col("eye_pos_right_x_adcs_mm")) & np.isfinite(col("eye_pos_right_z_adcs_mm"))
    m = lambda a, b, la_, lb_: _mean2(np.where(la_, col(a), nan), np.where(lb_, col(b), nan))  # noqa: E731
    gx = m("gaze_point_left_x_adcs_mm", "gaze_point_right_x_adcs_mm", gl, gr)
    gy = m("gaze_point_left_y_adcs_mm", "gaze_point_right_y_adcs_mm", gl, gr)
    ex = m("eye_pos_left_x_adcs_mm", "eye_pos_right_x_adcs_mm", el, er)
    ey = m("eye_pos_left_y_adcs_mm", "eye_pos_right_y_adcs_mm", el, er)
    ez = m("eye_pos_left_z_adcs_mm", "eye_pos_right_z_adcs_mm", el, er)

    null_row = np.zeros(n, bool)
    for c in NULL_CHECK:
        null_row |= ~np.isfinite(col(c))

    e = pd.DataFrame({"event_type": etype[fi], "event_index": idx[fi].astype(int),
                      "task_idx": task[fi], "end_task_idx": task[la],
                      "start_ms": t[fi], "end_ms": t[la], "duration_ms": col("gdur")[fi],
                      "fix_x_mcs": col("fpx")[fi], "fix_y_mcs": col("fpy")[fi],
                      "has_nulls_start": null_row[fi], "has_nulls_end": null_row[la]})
    e["has_nulls"] = e["has_nulls_start"] | e["has_nulls_end"]
    e["task_name"] = e["task_idx"].map(names).fillna("")
    e["end_task_name"] = e["end_task_idx"].map(names).fillna("")
    unc = ~e["event_type"].isin(["Fixation", "Saccade"])
    e.loc[unc, "event_index"] = np.arange(1, unc.sum() + 1)

    # saccade rows: first/last usable sample
    sac = (e["event_type"] == "Saccade").to_numpy()
    mx_, my_, mz_ = (_mean2(v[fi], v[la]) for v in (ex, ey, ez))
    amp = _pair_angle(gx[fi], gy[fi], gx[la], gy[la], mx_, my_, mz_)
    adir = _dir360(gx[la] - gx[fi], gy[la] - gy[fi])
    e["amplitude_deg"] = np.where(sac, amp, nan)
    e["absolute_direction_deg"] = np.where(sac, adir, nan)
    rel = np.full(len(e), nan)
    si = np.flatnonzero(sac)
    if len(si) > 1:
        rel[si[1:]] = (adir[si[1:]] - adir[si[:-1]]) % 360.0
    e["relative_direction_deg"] = rel

    # fixation rows: Tobii-style saccadic columns
    fxm = (e["event_type"] == "Fixation").to_numpy()
    s_amp, s_abs, s_rel = (np.full(len(e), nan) for _ in range(3))
    if saccadic_method == "fixation_centroids":
        cen = _fixation_centroids(df, etype, idx, valid_max, centroid_fallback_valid_max, minor_eye_fraction)
        if len(cen):
            k = e["event_index"].to_numpy()[fxm]
            cur = cen.reindex(k)
            prv = cen.reindex(k - 1)
            ex_, ey_, ez_ = ((cur[c].to_numpy() + prv[c].to_numpy()) / 2 for c in ("ex", "ey", "ez"))
            s_amp[fxm] = _pair_angle(prv["gx"].to_numpy(), prv["gy"].to_numpy(), cur["gx"].to_numpy(),
                                     cur["gy"].to_numpy(), ex_, ey_, ez_)
            # direction of the move into every fixation index; relative = change to the previous move
            dirs = pd.Series(_dir360(cen["gx"].to_numpy() - cen["gx"].shift().where(cen.index.to_series().diff() == 1).to_numpy(),
                                     cen["gy"].to_numpy() - cen["gy"].shift().where(cen.index.to_series().diff() == 1).to_numpy()),
                             index=cen.index)
            s_abs[fxm] = dirs.reindex(k).to_numpy()
            s_rel[fxm] = ((dirs.reindex(k) - dirs.reindex(k - 1).to_numpy()) % 360.0).to_numpy()
    elif saccadic_method == "saccade_samples":
        fx = np.flatnonzero(fxm)
        prev_is_sac = fx > 0
        prev = fx[prev_is_sac] - 1
        ok = sac[prev]
        tgt = fx[prev_is_sac][ok]
        s_amp[tgt], s_abs[tgt], s_rel[tgt] = (e[c_].to_numpy()[tgt - 1] for c_ in
                                              ("amplitude_deg", "absolute_direction_deg", "relative_direction_deg"))
    e["saccadic_amplitude"], e["absolute_saccadic_direction"], e["relative_saccadic_direction"] = s_amp, s_abs, s_rel

    for nme in SAMPLE_NAMES:
        if nme in df.columns:
            arr = df[nme].to_numpy()
        else:
            arr = np.full(n, nan)
        e[f"start_{nme}"] = arr[fi]
        e[f"end_{nme}"] = arr[la]
    e = e[out_cols].reset_index(drop=True)
    e.attrs.update(missing_index_samples=missing_index, dropped_events=all_runs - len(e), gap_splits=n_gap_splits)
    return e


def tidy(e: pd.DataFrame) -> pd.DataFrame:
    """Integral float columns -> Int64 (verbatim integers stay '1754'), derived angles rounded to 4 decimals."""
    out = e.copy()
    for c in out.columns:
        if pd.api.types.is_float_dtype(out[c]):
            v = out[c]
            if v.notna().any() and (v.dropna() % 1 == 0).all() and not c.endswith(("_deg",)) and not c.startswith(("saccadic", "absolute_s", "relative_s")):
                out[c] = v.astype("Int64")
            elif c.endswith("_deg") or c.startswith(("saccadic", "absolute_s", "relative_s")):
                out[c] = v.round(4)
    return out


GAZE_COLUMNS = [  # name, unit, description (session metadata columns are described separately)
    ("task_idx", "", "Task number of the FIRST sample from the stimulus intervals in the DB (-1 = outside every task; 0..N-1 in time order). Reference column: Task"),
    ("task_name", "", "Media name of task_idx (Instruction Element, KD_demo_highres.png, ...); empty for -1"),
    ("end_task_idx", "", "Task of the LAST sample (differs from task_idx for the 17 or so events crossing a task boundary; the reference has Task per row)"),
    ("end_task_name", "", "Media name of end_task_idx"),
    ("event_type", "", "Fixation | Saccade (| Unclassified if gaze.keep_unclassified). Reference: GazeEventType"),
    ("event_index", "", "FixationIndex / SaccadeIndex of the export (-1 if missing); running count for Unclassified"),
    ("start_ms", "ms", "RecordingTimestamp of the first usable sample (ms since Recording.Start). Reference: RecordingTimestamp, row Final=False"),
    ("end_ms", "ms", "RecordingTimestamp of the last usable sample. Reference: RecordingTimestamp, row Final=True. The last event of each reference session has only its first row (cut short); ours has the full end time"),
    ("duration_ms", "ms", "GazeEventDuration of the export (Tobii). Reference: GazeEventDuration"),
    ("fix_x_mcs", "px", "FixationPointX (MCSpx) of the event; empty for saccades and outside media. Reference: FixationPointX (MCSpx)"),
    ("fix_y_mcs", "px", "FixationPointY (MCSpx)"),
    ("has_nulls", "", "has_nulls_start or has_nulls_end"),
    ("has_nulls_start", "", "Reference HasNulls of the first row: FixationPoint X/Y or any GazePoint*/StrictAverage*/EyePos*/Distance*/Pupil*/Validity* value of the first usable sample is empty (reproduces the reference on 100% of rows in 4 sessions)"),
    ("has_nulls_end", "", "Same for the last usable sample. Residual: differs from the reference HasNulls on 8 early fixations in 5 sessions (BEG-225, BEGMCI-001, BEGMCI-018, BEG-114, BEG-144)"),
    ("amplitude_deg", "deg", "Saccade rows: visual angle between first and last usable sample (mm gaze point of valid eyes, from the mean eye position of both samples)"),
    ("absolute_direction_deg", "deg", "Saccade rows: direction first -> last sample in [0, 360), screen y DOWN: 0 = right, 90 = down, 180 = left, 270 = up"),
    ("relative_direction_deg", "deg", "Saccade rows: (absolute direction - previous saccade's absolute direction) mod 360"),
    ("saccadic_amplitude", "deg", "Fixation rows (mirrors reference SaccadicAmplitude = Tobii: the saccade leading to this fixation): angle between the previous fixation's centroid and this fixation's centroid (mean mm gaze of usable samples) seen from the mean eye position; empty for the first fixation"),
    ("absolute_saccadic_direction", "deg", "Fixation rows (reference AbsoluteSaccadicDirection): direction previous -> this fixation centroid in [0, 360), y down"),
    ("relative_saccadic_direction", "deg", "Fixation rows (reference RelativeSaccadicDirection): (absolute direction - the previous fixation's absolute direction) mod 360"),
]
for _raw, _name in zip(SAMPLE_RAW, SAMPLE_NAMES):
    GAZE_COLUMNS.append((f"start_{_name}", "", f"{_raw} of the first usable sample, verbatim (reference column {_raw}, row Final=False)"))
    GAZE_COLUMNS.append((f"end_{_name}", "", f"{_raw} of the last usable sample, verbatim (reference row Final=True)"))
META_DESCRIPTIONS = {
    "session_id": "Session identifier (reference: RealTag)",
    "subject_id": "Subject identifier (baseline ID; equal to session_id for baseline sessions)",
    "visit": "baseline | followup (reference: IsFollowup 0/1)", "group": "CN | MCI | AD (UNKNOWN if not classifiable)",
    "group_code": "0 = CN, 1 = MCI, 2 = AD (reference: Group)", "age": "Age in years (COGDATA)",
    "sex": "Raw code from COGDATA (0 = female, 1 = male)", "sex_label": "female | male (from sex via config [sex.labels])",
    "cdr_sob": "CDR sum of boxes from COGDATA_20260930. NOT identical to the reference column SOB: differs in 63 of 193 compared sessions (ours higher by 0.5-8) and is empty where the reference had a value in 23 sessions (16 AD + 7 others)",
}


def gaze_columns_table(cfg: dict) -> pd.DataFrame:
    rows = [(c, "", META_DESCRIPTIONS.get(c, "Cognitive/clinical score from COGDATA (see participants.csv)"))
            for c in cfg["gaze"]["meta_columns"]]
    rows += GAZE_COLUMNS
    rows.append(("(not included)", "", "Reference PupilLeftBaseline/PupilRightBaseline: not reproducible (see README); RecordingDuration: see gaze_dataset/sessions.csv"))
    return pd.DataFrame(rows, columns=["name", "unit", "description"])


def gaze_session(cfg: dict, meta: dict) -> tuple[dict, list]:
    """Process one session: read TSV, segment tasks, build event rows, write the CSV."""
    sid, report, t0 = meta["session_id"], [], time.time()
    summary = {"session_id": sid}
    try:
        df, dec = read_gaze_tsv(cfg["_root"] / meta["tsv_path"], cfg)
        con = connect_db(cfg)
        try:
            tasks = session_tasks(con, meta["recording_id"], cfg, df["t"].to_numpy(float), df["media_name"].to_numpy(),
                                  report, sid)
        finally:
            con.close()
        names = list(tasks["task_name"])
        exp = cfg["tasks"].get("expected_names")
        if exp and names != exp:
            log(report, "warning", sid, f"task names differ from expected: {names}")
        if tasks["source"].eq("media_runs").any():
            log(report, "warning", sid, "no task rows in DB: tasks from contiguous MediaName runs")
        task = assign_tasks(df["t"].to_numpy(float), tasks)
        db_name = pd.Series(task).map(dict(zip(tasks["task_idx"], tasks["task_name"]))).fillna("")
        mism = float((db_name.to_numpy() != df["media_name"].fillna("").to_numpy()).mean())
        if mism > cfg["gaze"].get("task_mismatch_warn", 0.01):
            log(report, "warning", sid, f"DB task intervals disagree with TSV MediaName for {mism:.1%} of samples")
        gc = cfg["gaze"]
        ev = build_events(df, tasks, gc["sample_valid_max"], gc.get("keep_unclassified", False),
                          gc.get("max_gap_factor", 3.0), gc.get("saccadic_method", "fixation_centroids"),
                          gc.get("centroid_fallback_valid_max", 1), gc.get("minor_eye_fraction", 0.05))
        attrs = dict(ev.attrs)
        if attrs["missing_index_samples"]:
            log(report, "warning", sid, f"{attrs['missing_index_samples']} Fixation/Saccade samples without an event index (index -1)")
        ev = tidy(ev)
        for c in reversed(gc["meta_columns"]):
            v = meta.get(c, np.nan)
            ev.insert(0, c, int(v) if c in ("group_code", "sex") and pd.notna(v) else v)
        out = p(cfg, "out_dir") / "gaze_dataset" / "file"
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / f".{sid}.{os.getpid()}.tmp"
        ev.to_csv(tmp, index=False)
        os.replace(tmp, out / f"{sid}.csv")
        summary.update(n_samples=len(df), n_events=len(ev), n_dropped_events_no_usable_sample=attrs["dropped_events"],
                       n_gap_splits=attrs["gap_splits"], n_end_task_differs=int((ev["task_idx"] != ev["end_task_idx"]).sum()),
                       n_tasks=len(tasks), decimal=dec, task_mismatch_frac=round(mism, 5),
                       seconds=round(time.time() - t0, 2))
    except Exception as exc:  # noqa: BLE001 - per-session failure goes to the report
        log(report, "error", sid, f"gaze failed: {type(exc).__name__}: {exc}")
        summary.update(failed=True, seconds=round(time.time() - t0, 2))
    return summary, report


def _meta_dicts(participants: pd.DataFrame) -> list[dict]:
    return participants.to_dict("records")


def run_parallel(fn, cfg: dict, items: list[dict], workers: int):
    if workers <= 1:
        return [fn(cfg, it) for it in items]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, [cfg] * len(items), items, chunksize=1))


def build_gaze(cfg: dict, participants: pd.DataFrame, workers: int = 1, full: bool = False) -> pd.DataFrame:
    report: list = []
    todo = participants[participants["has_gaze"]]
    for _, r in participants[~participants["has_gaze"]].iterrows():
        log(report, "warning", r.session_id, "gaze skipped: " + ("no raw recording (follow-up not recorded)" if pd.isna(r.get("recording_id")) else "no exported TSV for the chosen recording"))
    results = run_parallel(gaze_session, cfg, _meta_dicts(todo), workers)
    summ = []
    for s, rep in results:
        summ.append(s)
        report.extend(rep)
    summary = pd.DataFrame(summ)
    out = p(cfg, "out_dir") / "gaze_dataset"
    ids = list(participants["session_id"])
    if full:                                   # no stale gaze file of a session not produced by this run
        made = {r["session_id"] for r in summ if not r.get("failed")}
        for old in (out / "file").glob("*.csv") if (out / "file").exists() else []:
            if old.stem not in made:
                old.unlink()
    upsert_csv(out / "sessions.csv", summary, ids, full)
    gaze_columns_table(cfg).to_csv(out / "columns.csv", index=False)
    write_report(cfg, "gaze", report, None if full else ids)
    return summary


# --------------------------------------------------------------------------- step 7: sound
#
# Alignment of the audio with the recording timeline (see ALIGNMENT_NOTES, filled from `--only align`).
# DB units are microseconds. For each recording: MediaSeq(type 3).Start/Stop = placement of the
# sound on the recording timeline, StreamStart/StreamEnd = the position of the stream in the
# recorder clock, SoundSeq.Start/Stop = length of the sound (0 .. Stop).

ALIGNMENT_NOTES = (
    "Audio t = 0 is the recorder clock value `MediaSeq.StreamStart` (DB, type-3 row), NOT `MediaSeq.Start`: "
    "`audio_offset_ms = (StreamStart - Recording.Start) / 1000` (per session, `sound_dataset/sessions.csv`); "
    "audio time = recording time - audio_offset_ms. StreamStart is 100-130 ms earlier than MediaSeq.Start. "
    "Evidence (`--only align`, 40 evenly spaced sessions, 26 usable after the exclusion rule): the Space presses that end "
    "each task are audible as keyboard clicks; lag = (peak of the averaged click envelope, 5 ms resolution, +-300 ms search) "
    "minus (press time predicted by the hypothesis); positive lag = the assumed t0 is too late. Measured |lag| over the 26 sessions "
    "(11 clicks each, 25 sessions with all 11): t0 = StreamStart: median 25 ms, quartiles 6 / 81 ms, max 295 ms; "
    "t0 = MediaSeq.Start: median 127.5 ms, quartiles 120 / 195 ms, max 280 ms, none within 10 ms. By era: 2023 recordings (13 sessions) "
    "StreamStart median 5 ms (all 13 within 10 ms) versus Start 125 ms (= the Start - StreamStart difference); 2018 recordings (11 sessions) "
    "StreamStart median 85 ms (spread -60..+130 ms) versus Start 200 ms; 2019 (2 sessions) 175 ms versus 170 ms, i.e. no "
    "discrimination there. The older recordings are therefore only coarsely aligned (click timing scatters by 50-300 ms, cause unknown: "
    "keyboard/microphone latency or a different clock offset), and the residual is not removed. "
    "Durations: SoundSeq.Stop = MediaSeq.Stop - Start exactly; StreamEnd - StreamStart is about 28 ms longer; the decoded WAV is 0.158-0.191 s "
    "shorter than SoundSeq in every complete file (ffmpeg reads the ASF/MP3 stream as start = 0, first PTS 0; where the "
    "missing 0.16-0.19 s belongs, start or end, is UNRESOLVED; the click check already includes any such shift for 2023). "
    "Speech-energy check: mean RMS (25 ms frames) during reading tasks (KD_1-3, lukeminen) is 4.0 dB above instruction screens on average; "
    "this cannot resolve 100 ms. "
    "Audio exclusion (config [sound]): files with peak < -60 dBFS or overall RMS < -70 dBFS (the affected files have peak -90.3 dBFS, "
    "RMS -109.7 dBFS, a few non-zero samples: very low level, not digital zero) or decoded/expected duration < 0.9 are excluded entirely "
    "(no WAV, no timing/event rows, has_audio = False, reason in participants.csv `audio_exclusion_reason`, sessions.csv and build_report.csv). "
    "In the 40-session check, 13 silent (BEG-230 ... BEG-301, 2023-2024) and 1 truncated (BEGAD-010) were excluded. "
    "Dropped packets: some ASF files lack audio packets for stretches of the recording while the packet timestamps continue "
    "(BEGAD-010: 3472 packets = 90.7 s of audio spread over a 179.9 s timeline in 29 gaps of up to 19.7 s; the recording lasted 272.4 s). "
    "Plain decoding concatenates the packets (shorter WAV, everything after a gap shifted early); the converter therefore fills timestamp gaps "
    "with silence (`aresample=async=1:first_pts=0`, config sound.fill_timestamp_gaps) so that WAV time = stream time, and the exclusion rule uses "
    "min(timeline, real audio) / expected duration. Ten of 203 source files have gaps totalling > 0.3 s: the nine excluded (ratio 0.60-0.66 timeline, "
    "0.333 real audio) and BEGAD-002 (two gaps, 6.6 s, kept; task_timing.audio_coverage < 1 for the affected task). "
    "Gaps of 0.1 s or less are bridged as packet jitter; counting them as missing would lower the real-audio ratio of every kept file by "
    "0.47% at most (packet durations are rounded to 26 ms), so it is not done."
)


def audio_info(con: sqlite3.Connection, recording_id: str) -> dict | None:
    """Sound placement of a recording from the DB (all times in microseconds)."""
    r = con.execute(
        "SELECT r.Start, ms.Start, ms.Stop, ms.StreamStart, ms.StreamEnd, s.Stop, f.FileName FROM MediaSeq ms"
        " JOIN Recording r ON r.RecordingId = ms.RecordingId JOIN Media m ON m.MediaId = ms.MediaId"
        " JOIN File f ON f.FileId = m.FileId LEFT JOIN SoundSeq s ON s.MediaSeqId = ms.MediaSeqId"
        " WHERE ms.RecordingId = ? AND ms.MediaType = 3", (recording_id,)).fetchone()
    if r is None:
        return None
    return dict(rec_start=r[0], start=r[1], stop=r[2], stream_start=r[3], stream_end=r[4], sound_stop=r[5], file=r[6])


def audio_offset_ms(info: dict, field: str = "start") -> float:
    """Recording time (ms) of audio t = 0. field: 'start' (MediaSeq.Start) or 'stream_start'."""
    if field not in ("start", "stream_start"):
        raise ValueError(field)
    return (info[field] - info["rec_start"]) / 1000.0


def ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def count_audio_streams(src: Path) -> int:
    """Number of audio streams in a container (ffmpeg -i banner; 8 of the ASF files have two)."""
    res = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(src)], capture_output=True,
                         text=True, stdin=subprocess.DEVNULL)
    return len(re.findall(r"Stream #\d+:\d+[^\n]*: Audio", res.stderr))


def validate_wav(path: Path, sr: int) -> str | None:
    """None if path is a PCM WAV with >= 1 frame, mono, 16-bit, sr Hz; else an error message."""
    try:
        with wave.open(str(path), "rb") as w:
            ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    except (wave.Error, EOFError, OSError) as exc:
        return f"not a readable WAV: {exc}"
    if n <= 0:
        return "WAV has zero frames"
    if (ch, sw, rate) != (1, 2, sr):
        return f"WAV format channels={ch} sampwidth={sw} rate={rate}, expected mono 16-bit {sr} Hz"
    return None


def convert_audio(src: Path, dst: Path, sr: int, stream: str = "0:a:0", fill_gaps: bool = True,
                  warnings: list | None = None) -> str | None:
    """ASF -> mono 16-bit PCM WAV at sr Hz written to dst (callers pass a unique temp path).

    Stream selection is explicit (`-map stream`, default the first audio stream). ASF packets carry
    timestamps and the recorder sometimes dropped packets (gaps of up to ~20 s in some files, see
    audio_packets): plain decoding concatenates the packets, so the WAV is shorter than the timeline and
    everything after a gap is shifted early. With fill_gaps the `aresample=async=1:first_pts=0` filter
    inserts silence for timestamp gaps (> 0.1 s), so WAV time = stream time. Decoder warnings (rc 0) are
    appended to `warnings`; a non-zero exit code or an invalid WAV is an error (dst removed).
    Returns an error message or None."""
    af = f"aresample={sr}:async=1:first_pts=0" if fill_gaps else f"aresample={sr}"
    cmd = [ffmpeg_exe(), "-y", "-v", "warning", "-nostdin", "-i", str(src), "-map", stream, "-vn",
           "-ac", "1", "-af", af, "-c:a", "pcm_s16le", "-f", "wav", str(dst)]
    res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    err = None
    if res.returncode != 0:
        err = f"ffmpeg failed (rc={res.returncode}): {res.stderr.strip()[:200] or 'no output'}"
    elif not dst.exists():
        err = "ffmpeg produced no file"
    else:
        err = validate_wav(dst, sr)
    if res.returncode == 0 and res.stderr.strip() and warnings is not None:
        warnings.append(res.stderr.strip().replace("\n", " | ")[:300])
    if err:
        dst.unlink(missing_ok=True)
    return err


def audio_packets(src: Path, stream: str = "0:a:0") -> np.ndarray:
    """Audio packets of a container as an (n, 2) array [pts_s, duration_s] (ffmpeg -c copy -f framecrc).
    An empty array means no audio packets (e.g. the 4808-byte header-only ASF files)."""
    res = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-v", "error", "-i", str(src), "-map", stream,
                          "-c", "copy", "-f", "framecrc", "-"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    rows = [l.split(",") for l in res.stdout.splitlines() if l and not l.startswith("#")]
    if not rows:
        return np.zeros((0, 2))
    tb = re.search(r"#tb 0: (\d+)/(\d+)", res.stdout)                 # time base differs per container (ASF 1/1000, WAV 1/44100)
    scale = int(tb.group(1)) / int(tb.group(2)) if tb else 1e-3
    return np.array([[int(r[2]) * scale, int(r[3]) * scale] for r in rows])


def merge_segments(pk: np.ndarray, min_gap_s: float = 0.1) -> list[tuple[float, float]]:
    """Intervals [start, end] (s) covered by audio packets; gaps <= min_gap_s are bridged (packet jitter)."""
    segs: list[list[float]] = []
    for pts, dur in pk[np.argsort(pk[:, 0])] if len(pk) else []:
        if segs and pts - segs[-1][1] <= min_gap_s:
            segs[-1][1] = max(segs[-1][1], pts + dur)
        else:
            segs.append([pts, pts + dur])
    return [(a, b) for a, b in segs]


def interval_coverage(a: float, b: float, segs: list[tuple[float, float]], wav_dur_s: float) -> float:
    """Fraction of [a, b] (audio seconds) covered by audio data segments inside [0, wav_dur_s]; NaN if b <= a."""
    if b <= a:
        return float("nan")
    cov = sum(max(0.0, min(b, e, wav_dur_s) - max(a, s0, 0.0)) for s0, e in segs)
    return cov / (b - a)


def wav_duration_s(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sr, raw = w.getframerate(), w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, sr


def audio_stats(x: np.ndarray) -> tuple[float, float]:
    """(peak dBFS, overall RMS dBFS) of float samples in [-1, 1]; floor -120 dBFS."""
    if len(x) == 0:
        return -120.0, -120.0
    peak = float(np.abs(x).max())
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    return max(20 * np.log10(peak + 1e-12), -120.0), max(20 * np.log10(rms + 1e-12), -120.0)


def classify_audio(peak_db: float, rms_db: float, ratio: float, sd: dict) -> tuple[str | None, list[str]]:
    """Exclusion rule. Returns (exclusion reason or None, borderline notes).

    Excluded when peak < min_peak_dbfs, or overall RMS < min_rms_dbfs, or decoded/expected duration
    < min_duration_ratio. Values within `borderline_db` dB above a level threshold (or within 0.05 of
    the ratio threshold) are returned as notes (reported as warnings, session kept)."""
    reasons, notes = [], []
    mp, mr, mq, m = sd["min_peak_dbfs"], sd["min_rms_dbfs"], sd["min_duration_ratio"], sd.get("borderline_db", 10)
    if peak_db < mp:
        reasons.append(f"source audio silent: peak {peak_db:.1f} dBFS < {mp}")
    elif peak_db < mp + m:
        notes.append(f"peak {peak_db:.1f} dBFS within {m} dB of threshold {mp}")
    if rms_db < mr:
        reasons.append(f"source audio silent: RMS {rms_db:.1f} dBFS < {mr}")
    elif rms_db < mr + m:
        notes.append(f"RMS {rms_db:.1f} dBFS within {m} dB of threshold {mr}")
    if ratio < mq:
        reasons.append(f"audio shorter than the recording: min(timeline, real audio)/expected {ratio:.3f} < {mq} (truncated)")
    elif ratio < mq + 0.05:
        notes.append(f"decoded/expected duration {ratio:.3f} close to threshold {mq}")
    return ("; ".join(reasons) or None), notes


def task_timing(sid_meta: dict, tasks: pd.DataFrame, events: pd.DataFrame, offset_ms: float,
                wav_dur_s: float, key_window_ms: float = 200.0,
                segments: list[tuple[float, float]] | None = None) -> pd.DataFrame:
    """task_timing rows for one session (recording time + clipped audio time + ended_by_key).

    ended_by_key: a Space press inside the task interval and at most key_window_ms before its end.
    audio_coverage: fraction of the (unclipped) task interval that lies inside the WAV and, when the
    audio data segments are given, is covered by real audio rather than silence filled into a gap."""
    out = tasks[["task_idx", "task_name", "start_ms", "end_ms"]].copy()
    out["duration_ms"] = out["end_ms"] - out["start_ms"]
    out["audio_start_s"] = ((out["start_ms"] - offset_ms) / 1000.0).clip(0, wav_dur_s)
    out["audio_end_s"] = ((out["end_ms"] - offset_ms) / 1000.0).clip(0, wav_dur_s)
    segs = segments if segments is not None else [(0.0, wav_dur_s)]
    out["audio_coverage"] = [interval_coverage((a - offset_ms) / 1000.0, (e - offset_ms) / 1000.0, segs, wav_dur_s)
                             for a, e in zip(out["start_ms"], out["end_ms"])]
    keys = events.loc[(events["event_code"] == 4) & (events["text"] == "Space"), "t_ms"].to_numpy()
    out["ended_by_key"] = [bool(((keys >= a) & (keys <= e) & (e - keys <= key_window_ms)).any())
                           for a, e in zip(out["start_ms"], out["end_ms"])]
    for c in reversed(["session_id", "subject_id", "visit", "group"]):
        out.insert(0, c, sid_meta[c])
    return out


def session_events(con: sqlite3.Connection, recording_id: str, offset_ms: float, cfg: dict) -> pd.DataFrame:
    names = {int(k): v for k, v in cfg["events"]["names"].items()}
    e = pd.read_sql(
        "SELECT (e.TimeStamp - r.Start) / 1000.0 AS t_ms, e.EventType AS event_code, e.TextData AS text,"
        " e.NumericData1 AS numeric1, e.NumericData2 AS numeric2 FROM EventData e"
        " JOIN Recording r ON r.RecordingId = e.RecordingId WHERE e.RecordingId = ? ORDER BY e.TimeStamp",
        con, params=[recording_id])
    e["t_audio_s"] = (e["t_ms"] - offset_ms) / 1000.0
    e["event_name"] = e["event_code"].map(names).fillna("unknown")
    return e[["t_ms", "t_audio_s", "event_code", "event_name", "text", "numeric1", "numeric2"]]


TASK_TIMING_COLS = ["session_id", "subject_id", "visit", "group", "task_idx", "task_name", "start_ms", "end_ms",
                    "duration_ms", "audio_start_s", "audio_end_s", "ended_by_key", "audio_coverage"]
EVENTS_COLS = ["session_id", "t_ms", "t_audio_s", "event_code", "event_name", "text", "numeric1", "numeric2"]


def sound_session(cfg: dict, meta: dict) -> tuple[dict, list, pd.DataFrame | None, pd.DataFrame | None]:
    """Convert and check one session's audio. status: ok | excluded | empty_source | failed | no_audio_file.

    The WAV is converted to a unique temp file, checked and used for timing/events; only an 'ok'
    session publishes file/<sid>.wav (atomic rename). Any other status removes an existing WAV and
    returns no rows, so nothing of an excluded session stays in the dataset."""
    sid, report, t0 = meta["session_id"], [], time.time()
    sd = cfg["sound"]
    out = p(cfg, "out_dir") / "sound_dataset" / "file"
    out.mkdir(parents=True, exist_ok=True)
    final = out / f"{sid}.wav"
    summary = {"session_id": sid, "status": "failed", "reason": ""}
    fd, tmpname = tempfile.mkstemp(dir=out, prefix=f".{sid}.", suffix=".tmp.wav")
    os.close(fd)
    tmp = Path(tmpname)

    def reject(status: str, reason: str, level: str = "warning"):
        final.unlink(missing_ok=True)
        summary.update(status=status, reason=reason, seconds=round(time.time() - t0, 2))
        log(report, level, sid, f"sound {status}: {reason}")
        return summary, report, None, None

    try:
        src = p(cfg, "sounds_dir") / str(meta.get("audio_source"))
        if not meta.get("audio_file_exists", meta.get("has_audio")) or not src.is_file():
            return reject("no_audio_file", "no audio file for the chosen recording")
        con = connect_db(cfg)
        try:
            info = audio_info(con, meta["recording_id"])
            off = audio_offset_ms(info, sd["t0_field"])
            tasks = session_tasks(con, meta["recording_id"], cfg, report=report, session_id=sid)
            ev = session_events(con, meta["recording_id"], off, cfg)
        finally:
            con.close()
        n_streams = count_audio_streams(src)
        summary["n_audio_streams"] = n_streams
        if n_streams > 1:
            log(report, "info", sid, f"audio file has {n_streams} audio streams; using {sd['audio_stream']}")
        pk = audio_packets(src, sd["audio_stream"])
        if len(pk) == 0:
            return reject("empty_source", f"empty source file ({src.stat().st_size} bytes, no audio packets)")
        segs = merge_segments(pk, sd.get("gap_min_s", 0.1))
        span = float((pk[:, 0] + pk[:, 1]).max())                 # container timeline length (ffmpeg's own)
        data_s = float(sum(e_ - s_ for s_, e_ in segs))
        gaps = [(segs[i + 1][0] - segs[i][1]) for i in range(len(segs) - 1)]
        summary.update(stream_span_s=round(span, 3), stream_data_s=round(data_s, 3), n_stream_gaps=len(gaps),
                       stream_gap_total_s=round(sum(gaps), 3), stream_gap_max_s=round(max(gaps), 3) if gaps else 0.0)
        if sum(gaps) > sd.get("gap_warn_s", 0.5):
            log(report, "warning", sid, f"audio timeline has {len(gaps)} gap(s) > {sd.get('gap_min_s', 0.1)} s totalling "
                f"{sum(gaps):.1f} s (max {max(gaps):.1f} s): dropped audio packets, filled with silence; "
                f"real audio {data_s:.1f} of {span:.1f} s")
        reuse = final.exists() and not meta.get("_overwrite") and validate_wav(final, sd["sample_rate"]) is None \
            and wav_duration_s(final) >= span - 1.0
        wav = final
        if not reuse:
            warns: list = []
            err = convert_audio(src, tmp, sd["sample_rate"], sd["audio_stream"], sd.get("fill_timestamp_gaps", True), warns)
            for w_ in warns:
                log(report, "warning", sid, f"ffmpeg decode warnings: {w_}")
            if err:
                return reject("failed", f"conversion of {src.name}: {err}", "error")
            if wav_duration_s(tmp) < span - 1.0:
                return reject("failed", f"decoded WAV {wav_duration_s(tmp):.1f} s shorter than the container timeline {span:.1f} s", "error")
            wav = tmp
        x, _ = read_wav(wav)
        dur = len(x) / sd["sample_rate"]
        expected = ((info["sound_stop"] if info["sound_stop"] else info["stop"] - info["start"])) / 1e6
        ratio = dur / expected if expected > 0 else 0.0
        peak, rms = audio_stats(x)
        summary.update(wav_duration_s=round(dur, 3), expected_s=round(expected, 3), duration_ratio=round(ratio, 4),
                       data_ratio=round(data_s / expected, 4) if expected > 0 else 0.0,
                       peak_dbfs=round(peak, 2), rms_dbfs=round(rms, 2))
        log(report, "info", sid, f"audio levels: peak {peak:.1f} dBFS, RMS {rms:.1f} dBFS, decoded/expected {ratio:.3f}")
        data_ratio = data_s / expected if expected > 0 else 0.0
        reason, notes = classify_audio(peak, rms, min(ratio, data_ratio), sd)
        if reason and "truncated" in reason:
            reason += f" (timeline {ratio:.3f}, real audio {data_ratio:.3f} of the expected {expected:.1f} s)"
        for note in notes:
            log(report, "warning", sid, f"audio borderline: {note}")
        if reason:
            return reject("excluded", reason)
        tt = task_timing(meta, tasks, ev, off, dur, sd.get("key_window_ms", 200), segs).round(4)
        ev = ev.round(4)
        ev.insert(0, "session_id", sid)
        if wav == tmp:
            os.replace(tmp, final)
        summary.update(status="ok", audio_offset_ms=round(off, 3), n_tasks=len(tasks), n_events=len(ev),
                       seconds=round(time.time() - t0, 2))
        return summary, report, tt, ev
    except Exception as exc:  # noqa: BLE001
        return reject("failed", f"{type(exc).__name__}: {exc}", "error")
    finally:
        tmp.unlink(missing_ok=True)


def update_participants_audio(cfg: dict, summary: pd.DataFrame) -> None:
    """has_audio = usable audio (status ok) for the processed sessions; reason otherwise (participants.csv)."""
    path = p(cfg, "out_dir") / "participants.csv"
    if not path.exists() or summary.empty:
        return
    part = pd.read_csv(path)
    st = summary.set_index("session_id")
    m = part["session_id"].isin(st.index)
    prev = part["audio_exclusion_reason"] if "audio_exclusion_reason" in part.columns else pd.Series("", index=part.index)
    part["audio_exclusion_reason"] = prev.astype(object).where(prev.notna(), "")
    part.loc[m, "has_audio"] = part.loc[m, "session_id"].map(st["status"]).eq("ok")
    part.loc[m, "audio_exclusion_reason"] = [
        "" if st.at[i, "status"] == "ok" else f"{st.at[i, 'status']}: {st.at[i, 'reason']}" for i in part.loc[m, "session_id"]]
    part.to_csv(path, index=False)


def build_sound(cfg: dict, participants: pd.DataFrame, workers: int = 1, overwrite: bool = False,
                full: bool = False) -> pd.DataFrame:
    items = [{**m, "_overwrite": overwrite} for m in _meta_dicts(participants)]
    results = run_parallel(sound_session, cfg, items, workers)
    report, summ, tts, evs = [], [], [], []
    for s, rep, tt, ev in results:
        summ.append(s)
        report.extend(rep)
        if tt is not None:
            tts.append(tt)
            evs.append(ev)
    out = p(cfg, "out_dir") / "sound_dataset"
    ids = list(participants["session_id"])
    summary = pd.DataFrame(summ)
    keep = set(summary.loc[summary["status"] == "ok", "session_id"])
    if full:                                   # rewrite from scratch: no WAV of a non-ok session survives
        for w in (out / "file").glob("*.wav"):
            if w.stem not in keep:
                w.unlink()
    tt_all = pd.concat(tts, ignore_index=True) if tts else pd.DataFrame(columns=TASK_TIMING_COLS)
    ev_all = pd.concat(evs, ignore_index=True) if evs else pd.DataFrame(columns=EVENTS_COLS)
    upsert_csv(out / "task_timing.csv", tt_all, ids, full)       # rows of every processed session are replaced
    upsert_csv(out / "events.csv", ev_all, ids, full)
    upsert_csv(out / "sessions.csv", summary, ids, full)
    update_participants_audio(cfg, summary)
    write_report(cfg, "sound", report, None if full else ids)
    return summary


def audio_alignment_check(cfg: dict, participants: pd.DataFrame, n: int | None = None,
                          select: str | None = None, min_clicks: int = 5) -> tuple[pd.DataFrame, dict]:
    """Evidence for the audio t=0 rule, from the WAVs already in sound_dataset/file (usable sessions only).

    Sessions: participants with has_audio and a WAV; n of them (config sound.align_n; 'even' = evenly
    spaced over the list, 'first' = first n; sound.align_select). Sessions below the silence thresholds
    are skipped (counted in the summary).
    Click lag: the Space presses (EventData code 4) are audible as transients. Under each hypothesis
    (audio t0 = MediaSeq.Start or StreamStart) the predicted audio time of a press is
    t_press - offset; the 5 ms envelope of |first difference| of the audio around the predicted time is
    averaged over the presses of a session and lag = (time of the envelope peak) - (predicted time),
    searched in +-300 ms. POSITIVE lag = the click is later in the audio than predicted = the hypothesised
    t0 is too late (too large an offset); 0 = aligned.
    Also: durations vs DB, and mean RMS (25 ms frames) in reading tasks vs instruction screens.
    Returns (per-session table, aggregate dict).
    """
    sd = cfg["sound"]
    n = n or sd.get("align_n", 40)
    select = select or sd.get("align_select", "even")
    wavs = p(cfg, "out_dir") / "sound_dataset" / "file"
    cand = participants[participants["has_audio"] & participants["session_id"].map(lambda s: (wavs / f"{s}.wav").exists())]
    if select == "even" and len(cand) > n:
        cand = cand.iloc[np.unique(np.linspace(0, len(cand) - 1, n).round().astype(int))]
    else:
        cand = cand.head(n)
    con = connect_db(cfg)
    rows, skipped = [], 0
    for _, m in cand.iterrows():
        x, sr = read_wav(wavs / f"{m.session_id}.wav")
        peak, rms = audio_stats(x)
        info = audio_info(con, m.recording_id)
        expected = (info["sound_stop"] or (info["stop"] - info["start"])) / 1e6
        reason, _ = classify_audio(peak, rms, len(x) / sr / expected, sd)
        if reason:
            skipped += 1
            continue
        tasks = session_tasks(con, m.recording_id, cfg)
        ev = session_events(con, m.recording_id, 0.0, cfg)
        keys_ms = ev.loc[(ev.event_code == 4) & (ev.text == "Space"), "t_ms"].to_numpy()
        hop = sr // 200                                            # 5 ms
        hp = np.abs(np.diff(x, prepend=0.0))
        env = hp[: len(hp) // hop * hop].reshape(-1, hop).mean(axis=1)
        row = {"session_id": m.session_id, "year": str(m.recording_date)[:4], "wav_s": len(x) / sr,
               "mediaseq_s": (info["stop"] - info["start"]) / 1e6, "stream_s": (info["stream_end"] - info["stream_start"]) / 1e6,
               "soundseq_s": (info["sound_stop"] or 0) / 1e6,
               "start_minus_streamstart_ms": (info["start"] - info["stream_start"]) / 1000.0, "n_keys": len(keys_ms)}
        for field in ("start", "stream_start"):
            off = audio_offset_ms(info, field)
            lags = np.arange(-60, 61)                               # +-300 ms in 5 ms steps
            acc, cnt = np.zeros(len(lags)), 0
            for k in keys_ms:
                c = int(round((k - off) / 5.0))
                if c + lags[0] < 0 or c + lags[-1] >= len(env):
                    continue
                seg = env[c + lags[0]: c + lags[-1] + 1]
                acc += (seg - np.median(seg)) / (np.median(seg) + 1e-9)
                cnt += 1
            row[f"n_clicks_{field}"] = cnt
            row[f"lag_ms_{field}"] = float(lags[int(np.argmax(acc))] * 5) if cnt >= min_clicks else np.nan
            if field == "start":
                fr = sr // 40
                rmsf = 20 * np.log10(np.sqrt((x[: len(x) // fr * fr].reshape(-1, fr) ** 2).mean(axis=1)) + 1e-6)
                reading = tasks["task_name"].str.contains("KD_[123]|lukeminen_1|lukeminen_harj", regex=True).to_numpy()
                instr = tasks["task_name"].str.startswith("Instruction").to_numpy()

                def avg(mask):
                    v = [rmsf[int(a_ * 40): int(b_ * 40)] for a_, b_, k in zip((tasks["start_ms"] - off) / 1000, (tasks["end_ms"] - off) / 1000, mask)
                         if k and b_ * 40 > a_ * 40 >= 0]
                    return float(np.mean(np.concatenate(v))) if v else np.nan
                row["rms_db_reading"], row["rms_db_instruction"] = avg(reading), avg(instr)
        rows.append(row)
    con.close()
    df = pd.DataFrame(rows)
    agg = {"n_selected": len(cand), "n_skipped_low_audio": skipped, "n_used": len(df)}
    for field in ("start", "stream_start"):
        v = df[f"lag_ms_{field}"].dropna().abs() if len(df) else pd.Series(dtype=float)
        agg[field] = dict(n=int(len(v)), median_abs=float(v.median()) if len(v) else np.nan,
                          p25=float(v.quantile(.25)) if len(v) else np.nan, p75=float(v.quantile(.75)) if len(v) else np.nan,
                          max=float(v.max()) if len(v) else np.nan, within_10ms=int((v <= 10).sum()),
                          median_signed=float(df[f"lag_ms_{field}"].median()) if len(v) else np.nan)
        if len(df):
            for yr, g in df.groupby("year"):
                agg[f"{field}_{yr}"] = (int(g[f"lag_ms_{field}"].notna().sum()), float(g[f"lag_ms_{field}"].abs().median()))
    if len(df):
        agg["rms_reading_minus_instruction_db_mean"] = float((df.rms_db_reading - df.rms_db_instruction).mean())
        agg["wav_minus_soundseq_s"] = (float((df.wav_s - df.soundseq_s).min()), float((df.wav_s - df.soundseq_s).max()))
    return df, agg


# --------------------------------------------------------------------------- step 8: stimuli, README

def png_size(path: Path) -> tuple[int, int]:
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def build_stimuli(cfg: dict, overwrite: bool = False) -> pd.DataFrame:
    """Copy IMAGE/*.png to stimuli/<media name> and write stimuli.csv (media_name, file, size, position)."""
    report: list = []
    con = connect_db(cfg)
    try:
        d = pd.read_sql(
            "SELECT DISTINCT m.Name AS media_name, m.MediaType AS media_type, f.FileName AS source_file,"
            " i.X AS pos_x, i.Y AS pos_y, i.Width AS width, i.Height AS height FROM MediaSeq ms"
            " JOIN Media m ON m.MediaId = ms.MediaId LEFT JOIN File f ON f.FileId = m.FileId"
            " LEFT JOIN ImageSeq i ON i.MediaSeqId = ms.MediaSeqId WHERE ms.MediaType IN (1, 10)", con)
    finally:
        con.close()
    img_dir, out = p(cfg, "images_dir"), p(cfg, "out_dir") / "stimuli"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, g in d.groupby("media_name"):
        if len(g) > 1:
            log(report, "info", "", f"stimulus {name!r}: {len(g)} distinct (file, position, size) variants; first kept")
        r = g.sort_values(["source_file", "pos_x", "pos_y"]).iloc[0]
        src = img_dir / f"{r.source_file}" if isinstance(r.source_file, str) else None
        row = dict(media_name=name, file="", width=r.width, height=r.height, pos_x=r.pos_x, pos_y=r.pos_y,
                   file_width_px=np.nan, file_height_px=np.nan)
        if src is None or not src.exists():
            log(report, "info", "", f"stimulus {name!r}: no image file in IMAGE (instruction element or missing); not copied")
        else:
            dst = out / name
            if overwrite or not dst.exists():
                shutil.copyfile(src, dst)
            row.update(file=name, file_width_px=png_size(src)[0], file_height_px=png_size(src)[1])
        rows.append(row)
    df = pd.DataFrame(rows)
    df.to_csv(out / "stimuli.csv", index=False)
    write_report(cfg, "stimuli", report)
    return df


SOUND_COLUMNS = {
    "task_timing.csv": [
        ("session_id, subject_id, visit, group", "session metadata as in participants.csv"),
        ("task_idx, task_name", "same numbering and names as gaze_dataset"),
        ("start_ms, end_ms, duration_ms", "task interval on the recording timeline (ms since Recording.Start)"),
        ("audio_start_s, audio_end_s", "task interval in the WAV (s), clipped to [0, WAV duration]"),
        ("ended_by_key", "True if a Space press inside the task interval occurred within 200 ms before the task end"),
        ("audio_coverage", "fraction of the task interval inside the WAV and covered by real audio (not silence filled into a timestamp gap); < 1 means the audio ends before the task or has dropped packets"),
    ],
    "events.csv": [
        ("session_id", "session"), ("t_ms", "event time on the recording timeline (ms)"),
        ("t_audio_s", "event time in the WAV (s); not clipped, negative = before audio start"),
        ("event_code, event_name", "Tobii Studio event type code and name (config [events])"),
        ("text", "TextData (key name, media name)"), ("numeric1, numeric2", "NumericData1/2 (key code; mouse x/y for codes 1, 2)"),
    ],
}


def _md_table(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(str(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join(lines)


def build_readme(cfg: dict) -> Path:
    """Generate BEGAD_Dataset/README.md from what is on disk (participants, columns.csv, report)."""
    out = p(cfg, "out_dir")
    part = pd.read_csv(out / "participants.csv")
    rep = pd.read_csv(out / "build_report.csv", keep_default_na=False) if (out / "build_report.csv").exists() else pd.DataFrame(columns=REPORT_COLS)
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=cfg["_root"], capture_output=True, text=True).stdout.strip()
    except OSError:
        commit = ""
    tree = []
    for sub in sorted(x for x in out.iterdir() if x.is_dir()):
        tree.append(f"{sub.name}/  ({sum(1 for f in sub.rglob('*') if f.is_file())} files)")
        for f in sorted(sub.iterdir()):
            if f.is_file():
                tree.append(f"    {f.name}")
            else:
                tree.append(f"    {f.name}/  ({sum(1 for _ in f.iterdir())} files)")
    tree += [f.name for f in sorted(out.iterdir()) if f.is_file()]
    counts = (part.groupby(["visit", "group"]).agg(sessions=("session_id", "size"), gaze=("has_gaze", "sum"),
                                                   audio=("has_audio", "sum"), cogdata=("in_cogdata", "sum")).reset_index())
    no_gaze = part.loc[~part.has_gaze, "session_id"].tolist()
    no_cog = part[~part.in_cogdata].groupby("group").session_id.apply(list)
    gaze_cols = out / "gaze_dataset" / "columns.csv"
    sex_map = cfg.get("sex", {}).get("labels", {})
    L = [f"# BEGAD_Dataset", "",
         "Eye-tracking (Tobii Studio export, King-Devick and reading tasks) with audio, derived from the raw BEGAD data. "
         "Auto-generated by `src/begad_original/build_dataset.py`; do not edit by hand.", "",
         "## Provenance", "",
         f"- Build date (UTC): {datetime.now(timezone.utc):%Y-%m-%d %H:%M}",
         f"- Code commit: {commit or 'n/a (uncommitted)'}; config.toml sha256[:12]: `{cfg['_hash']}`",
         "- Inputs (read-only): " + ", ".join(f"`{cfg['paths'][k]}`" for k in
                                             ("db", "tsv_dir", "sounds_dir", "images_dir", "participants_csv", "pairs_xlsx", "cogdata_csv")), "",
         "## Folder tree", "", "```", *tree, "```", "",
         "## Counts per visit and group", "", _md_table(counts), "",
         f"Total sessions: {len(part)}; with gaze: {int(part.has_gaze.sum())}; with audio: {int(part.has_audio.sum())}.", "",
         "## Files and columns", "",
         "- `participants.csv`: one row per session (metadata, scores, chosen raw recording); `longitudinal_pairs.csv`: baseline/follow-up pairs.",
         "- `gaze_dataset/file/<session_id>.csv`: one row per gaze event (Fixation, Saccade; Unclassified only if gaze.keep_unclassified), "
         "a lossless equivalent of the two rows (first/last usable sample) of the previous BEGAD_ETRA25 files: `start_<col>` / `end_<col>` "
         "hold the reference columns verbatim (mapping in columns.csv), events are not split at task boundaries (`task_idx` of the first, `end_task_idx` of the last sample). "
         "Column dictionary: [`gaze_dataset/columns.csv`](gaze_dataset/columns.csv) (also below). `gaze_dataset/sessions.csv`: per-session QC "
         "(samples, events, task agreement with the TSV MediaName, run time).",
         "- `sound_dataset/file/<session_id>.wav`: 16 kHz mono PCM; `task_timing.csv`, `events.csv`, `sessions.csv` (WAV duration, `audio_offset_ms`).",
         "- `participants.csv` notes: `used_in_analysis` = for follow-up rows the pairs file column 'Used in analysis' (yes = True); for baseline rows True when the subject is in the analysed baseline list `participants_20250305.csv`, False for baselines that appear only in the pairs file (BEGCO-006, BEGCO-012, BEGMCI-003). `sex` raw code, `sex_label` female/male.",
         "- `stimuli/`: images renamed to the media name + `stimuli.csv`.", "- `participants.csv` columns `has_audio` (usable audio after the sound step), `audio_file_exists` (raw file present) and `audio_exclusion_reason`.", "- `build_report.csv`: every skipped/failed/ambiguous item (stage, level, session, message).", ""]
    if gaze_cols.exists():
        L += ["### Gaze columns", "", _md_table(pd.read_csv(gaze_cols, keep_default_na=False)), ""]
    for fn, cols in SOUND_COLUMNS.items():
        L += [f"### sound_dataset/{fn}", "", _md_table(pd.DataFrame(cols, columns=["column", "description"])), ""]
    L += ["## Conventions", "",
          "- Time: ms since Recording.Start on the recording timeline (gaze `start_ms`, sound `t_ms`/`start_ms`); WAV time in seconds. DB times are microseconds.",
          "- Coordinates: ADCS px = screen pixels, origin top-left, x right, y down; MCS px = media coordinates; ADCS mm = millimetres on the screen plane (z = distance towards the participant). Direction angles use y down (0 = right, 90 = down).",
          "- Usable sample (start_*/end_* are the first/last usable sample of an event): Validity <= " + str(cfg["gaze"]["sample_valid_max"]) + " for at least one eye (0 = found ... 4 = not found).",
          "- Task numbering: -1 = outside any task, then 0..N-1 in presentation order: " + ", ".join(cfg["tasks"].get("expected_names", [])) + ".",
          "- Groups: CN = 0, MCI = 1, AD = 2. Sex: " + ", ".join(f"{k} = {v}" for k, v in sex_map.items()) + " (`sex` = raw code, `sex_label` = label).",
          "- Event codes in `sound_dataset/events.csv`: " + ", ".join(f"{k} = {v}" for k, v in cfg["events"]["names"].items()) + ".", "",
          "## Audio alignment", "", ALIGNMENT_NOTES, "",
          "## Known issues", ""]
    if no_gaze:
        nogaze_raw = [i for i in no_gaze if not part.loc[part.session_id == i, "recording_id"].notna().iloc[0]]
        nogaze_tsv = [i for i in no_gaze if i not in nogaze_raw]
        if nogaze_tsv:
            L.append(f"- No exported gaze TSV for: {', '.join(nogaze_tsv)}.")
        if nogaze_raw:
            L.append(f"- No raw recording (follow-up not recorded) for: {', '.join(nogaze_raw)}; no gaze, no audio.")
    for g, ids in no_cog.items():
        L.append(f"- {len(ids)} {g} session(s) without COGDATA scores (columns NaN): {', '.join(ids[:12])}{' ...' if len(ids) > 12 else ''}.")
    ss = out / "sound_dataset" / "sessions.csv"
    if ss.exists():
        sess = pd.read_csv(ss, keep_default_na=False)
        for st, txt in (("excluded", "excluded from sound_dataset (no WAV, no timing/event rows; has_audio = False)"),
                        ("empty_source", "empty source file, header only (excluded)"),
                        ("failed", "audio conversion failed (excluded)"), ("no_audio_file", "no audio file (excluded)")):
            sub = sess[sess["status"] == st]
            if st == "excluded":
                silent_re = r"silent|dBFS <"
                sil = sub[sub["reason"].str.contains(silent_re)]
                sub = sub[~sub["reason"].str.contains(silent_re)]
                if len(sil):
                    L.append(f"- {len(sil)} session(s) excluded from sound_dataset because the source audio is silent (raw channels peak about -88 dBFS, RMS about -100 dBFS; "
                             "verified for BEG-230 by decoding the full stream): " + ", ".join(sil.session_id.head(30))
                             + (" ..." if len(sil) > 30 else "") + ". No WAV, no timing/event rows, has_audio = False.")
            if len(sub):
                L.append(f"- {len(sub)} session(s) {txt}: " + "; ".join(f"{r.session_id} ({r.reason})" for r in sub.head(25).itertuples())
                         + (" ..." if len(sub) > 25 else "") + ".")
        L.append(f"- Audio exclusion rule (config [sound]): peak < {cfg['sound']['min_peak_dbfs']} dBFS or overall RMS < "
                 f"{cfg['sound']['min_rms_dbfs']} dBFS or min(timeline, real audio)/expected duration < {cfg['sound']['min_duration_ratio']}; "
                 "levels of every session are in build_report.csv and sound_dataset/sessions.csv; values within "
                 f"{cfg['sound'].get('borderline_db', 10)} dB of a threshold are warnings. Excluded files are very low-level (-90.3 dBFS peak is the value after the 16 kHz mono int16 conversion; raw channels about -88 dBFS) "
                 "audio with a few non-zero samples, not necessarily digital zero.")
    ev_path = out / "sound_dataset" / "events.csv"
    mouse = ""
    if ev_path.exists():
        e = pd.read_csv(ev_path, usecols=["session_id", "event_code"])
        m = e[e.event_code.isin([1, 2])]
        mouse = (f" In the selected recordings of this build: code 1 in {m[m.event_code == 1].session_id.nunique()}, "
                 f"code 2 in {m[m.event_code == 2].session_id.nunique()} session(s).")
    L += ["- Reference columns PupilLeftBaseline / PupilRightBaseline are NOT in the gaze files: the value (a mean of three 2-decimal numbers, "
          "constant per session) could not be reproduced within 0.01 mm from the raw samples (tried per-task means/medians of valid samples for all task "
          "subsets of size 3, whole-recording statistics, first/last N samples, percentiles; best maximum error about 0.03 mm over 8 sessions).",
          "- Fixation-row `saccadic_*` columns follow Tobii's definition (centroid of fixation k-1 to centroid of fixation k; centroid = mean of the per-eye centroids) and "
          "agree with the reference (median |diff| about 0.01 deg amplitude, about 0.2 deg direction); about 1% of fixations differ by more than 0.5 deg: "
          "glitch fixations (one bogus sample of the second eye; ours ignores an eye with < 5% of the other eye's samples, the reference is partly pulled by it) and large peripheral amplitudes (> 25 deg, ours 3-6% larger; Tobii's exact eye-position "
          "geometry is unknown). Amplitudes from saccade start/end samples (saccade rows) are a different quantity and differ by a median of 0.3-1 deg.",
          "- Task index vs the previous reference files: 15 of about 790,000 reference rows (14 sessions) differ, all within 0.45 ms of a task boundary "
          "(sub-millisecond rounding of the stimulus times: the reference labels differ by one sample at a boundary). No rule (rounding, inclusive/exclusive "
          "ends, TSV MediaName runs) removes all differences, so the DB interval rule is kept.",
          "- Mouse events (codes 1 and 2) occur in only a few recordings of the raw DB; their meaning is inferred (see config)." + mouse,
          "- Cognitive-score values above the expected maximum are kept as is and listed in the build report."]
    if len(rep):
        c = rep.groupby(["stage", "level"]).size().reset_index(name="n")
        L += ["", "## Build report summary", "", _md_table(c)]
    path = out / "README.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # Default to the project-root config, not the current directory's config.toml,
    # so running from e.g. src/preprocessed cannot pick up the preprocessor config.
    ap.add_argument("--config", default=str(Path(__file__).resolve().parents[2] / "config.toml"))
    ap.add_argument("--only", choices=["metadata", "gaze", "sound", "stimuli", "readme", "align"])
    ap.add_argument("--subjects", help="comma-separated session or subject IDs")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--align-n", type=int, help="sessions for --only align (default config sound.align_n)")
    ap.add_argument("--align-select", choices=["even", "first"], help="selection for --only align")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    subjects = [s.strip() for s in a.subjects.split(",")] if a.subjects else None
    out = p(cfg, "out_dir")
    full = subjects is None

    def phase(name):
        return a.only in (None, name)

    if phase("metadata"):
        if (out / "participants.csv").exists() and not a.overwrite and a.only is None and subjects:
            print(f"{out}/participants.csv exists; use --overwrite to rebuild metadata")
        else:
            part, pairs, rep = build_metadata(cfg, subjects)
            print(f"participants.csv: {len(part)} sessions; longitudinal_pairs.csv: {len(pairs)} pairs")
            snd = out / "sound_dataset" / "sessions.csv"
            if snd.exists():        # keep has_audio / audio_exclusion_reason of an existing sound stage
                update_participants_audio(cfg, pd.read_csv(snd, keep_default_na=False))
            print(rep.level.value_counts().to_string())
    participants = pd.read_csv(out / "participants.csv") if (out / "participants.csv").exists() else None
    if participants is not None and subjects:
        participants = participants[participants.session_id.isin(subjects) | participants.subject_id.isin(subjects)]
    if phase("gaze") and participants is not None:
        s = build_gaze(cfg, participants, a.workers, full)
        print(s.to_string())
    if phase("sound") and participants is not None:
        s = build_sound(cfg, participants, a.workers, a.overwrite, full)
        print(s.to_string())
    if a.only == "align":
        pd.set_option("display.width", 250)
        tab, agg = audio_alignment_check(cfg, participants, a.align_n, a.align_select)
        print(tab.round(1).to_string())
        for k, v in agg.items():
            print(k, v)
    if phase("stimuli"):
        print(build_stimuli(cfg, a.overwrite).to_string())
    if phase("readme"):
        print(build_readme(cfg))


if __name__ == "__main__":
    main()
