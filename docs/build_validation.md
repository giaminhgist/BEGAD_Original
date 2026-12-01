# BEGAD_Dataset build validation (checklist step 9)

Build: army run_id `20261128-202852-b1f4` (log `.agent-army/runs/20261128-202852-b1f4.log`; Phase D code, BEGAD_Dataset deleted before the build; supersedes earlier run 20261128-200245-e05b), command
`uv run python -m begad_original.build_dataset --config config.toml --overwrite --workers 4`, exit 0,
wall time 241.3 s, git_sha b0aa529 (working tree dirty). Stage order metadata -> gaze -> sound -> stimuli -> readme.
Per session: gaze 1.4-3.7 s (mean 2.4), sound 0-3.7 s (mean 2.2).
Validation scripts (scratch, not in repo): scratchpad val.py, val2.py, val3.py. All numbers below come from the run above, except where marked "Update 2026-12-01".

**Update 2026-12-01 (rebuild with the same command, exit 0).** The TSV `King_devick_20190208_KD_214.tsv` is now present in `BEGAD_Raw/exported_data` (RecordingName 214, 227440 ms vs DB 227440.087 ms), so BEG-214 now has gaze. Changes against the numbers below: gaze files 203 (missing only BEG-111), 417,319 events, 17,664 dropped; build_report metadata warnings 6 and gaze warnings 1 (BEG-214 rows gone). BEG-214 checked against `BEGAD_ETRA25_BEG-214.csv`: 535 fixations and 695 saccades on both sides; 0 start and 0 end timestamp mismatches over 1,180 events with a reference start row. Everything else (participants, sound, stimuli) is unchanged apart from per-session processing times.

## Counts
- used_in_analysis: True 196, False 8 (baseline 157 True / 3 False: BEGCO-006, BEGCO-012, BEGMCI-003; followup 39 True / 5 False: BEG-111, BEG-117, BEG-137, BEG-140, BEG-154). No longer NaN.
- participants.csv: 204 sessions (no duplicate session_id / recording_id): baseline 160, followup 44.

| visit | CN | MCI | AD | UNKNOWN | total |
|---|---|---|---|---|---|
| baseline | 102 | 42 | 16 | 0 | 160 |
| followup | 27 | 15 | 1 | 1 (BEG-111) | 44 |
| total | 129 | 57 | 17 | 1 | 204 |

- group_source: participants 157, pairs 47. longitudinal_pairs.csv: 44 pairs.
- Gaze files 202 = has_gaze (set-equal). Missing only BEG-214, BEG-111 as expected (BEG-214 added on 2026-12-01, see update above). 416,089 events in total, 17,598 events dropped (no usable sample) across sessions.
- WAV files 124 = has_audio (set-equal). 80 sessions without WAV:
  - 68 excluded, source audio silent (peak -90.3 dBFS, RMS -109.7 dBFS, identical for all). All BEG-2xx (BEG-203 ... BEG-304).
  - 9 excluded, audio shorter than the recording (real audio 0.333 of expected; timeline 0.60-0.66 after gap filling, 28-31 dropped-packet gaps each): BEGAD-010, -012, -014, -020, BEGCO-013, -016, -021, -029, BEGMCI-013.
  - 2 empty_source (4808-byte source file, no packets): BEGMCI-002, BEGMCI-008.
  - 1 no_audio_file: BEG-111.
  - Total 68 + 9 + 2 + 1 = 80, matching expectation.
- BEGAD-002 kept (status ok) with a warning: 2 dropped-packet gaps (6.6 s total, max 6.4 s) filled with silence; real audio 294.6 of 301.2 s, wav_duration 301.2 s (duration_ratio 0.9994, data_ratio 0.9775).
- task_timing.csv: 1364 rows = 11 x 124, no exceptions. events.csv: 33 events/session in 121 sessions, 34 in 3 (BEG-110, BEG-143: one extra KeyPress; BEGMCI-018: one inferred MouseClick1 event). Event names: KeyPress 1366, ImageStart/End 744 each, InstructionStart/End 620 each, MouseClick1_inferred 1.
- sound sessions.csv statuses: ok 124, excluded 77, empty_source 2, no_audio_file 1 (204 rows). duration_ratio for ok sessions 0.6-1.008 is not meaningful alone for the 9 excluded; for ok sessions see data_ratio and task_timing.audio_coverage (mean 0.99995, min 0.930 = BEGAD-002 task 9; all other rows 1.0).
- Size: total 1.3 GB (gaze 259 MB, sound 1.1 GB, stimuli 344 KB, 7 files incl. stimuli.csv).

## build_report.csv (error rows: 0)
| stage | info | warning | error |
|---|---|---|---|
| metadata | 188 | 7 | 0 |
| gaze | 0 | 2 | 0 |
| sound | 201 | 91 | 0 |
| stimuli | 4 | 0 | 0 |

Non-info rows: metadata warnings: BEGCO-006, BEGCO-012, BEGMCI-003 (baseline not in participants file; group from pairs); BEG-214 (no exported gaze TSV); BEG-111 (no usable recording); BEG-297 copy_fig4 above expected max (kept); BEGMCI-015 wordlist_savings_pct above max (kept). Gaze warnings: BEG-214, BEG-111 skipped. Sound warnings (91): 68 silent-source exclusions; 9 short-audio exclusions plus 9 matching gap warnings; BEGAD-002 gap warning; BEGCO-018 ffmpeg decode warning ("Guessed Channel Layout: stereo", harmless, ratio 1.008); 2 empty_source; BEG-111 no_audio_file.

## Gaze vs reference (BEGAD_ETRA25_<id>.csv, 20250305)
Reference exists for 192 of 202 gaze sessions; none for BEGCO-006, BEGCO-012, BEGMCI-003, BEG-106, BEG-110, BEG-117, BEG-133, BEG-137, BEG-140, BEG-154 (10 sessions not compared). Reference events matched by (type, index): start = Final=False row, end = Final=True row.
- Unique Fixation and Saccade counts: identical in all 192 sessions (reference total 160,841 fixations, 235,226 saccades). No events only in one side.
- Start timestamps (RecordingTimestamp, Final=False): 0 mismatches over 160,774 fixation and 218,671 saccade events with a start row in the reference (the remainder of reference events have only a Final=True row there).
- End timestamps: 0 mismatches.
- Task index: first-sample mismatches 4 fixations + 4 saccades; last-sample mismatches 5 fixations + 2 saccades; 15 events in 14 sessions (as expected), at most 2 per session: BEG-212, BEG-219, BEG-223, BEG-226, BEG-235, BEG-299, BEGAD-005, BEGAD-016, BEGCO-008, BEGCO-016, BEGCO-036, BEGMCI-002, BEG-112, BEG-144. Likely task-boundary events; not inspected individually.
- saccadic_amplitude on fixation rows (192 sessions, 160,550 fixations with a value on both sides): median of per-session median |diff| 0.0085 deg (range 0.006-0.018; previously 0.0094, max 0.049); 0.43% of fixations differ by more than 0.5 deg (110/192 sessions have at least one; previously a several-degree tail in many sessions); per-session correlation median 0.99995, mean 0.990, min 0.69; sessions with r < 0.99: 29 (previously 65). Worst r: BEG-248 (0.69, one outlier of 57.7 deg), BEGMCI-016 (0.75, 84 fixations >0.5 deg, p95 8.7 deg), BEG-202 (0.82), BEG-211 (0.88), BEG-114 (0.88). Per-session max |diff| median 0.68 deg (previously 8.6). NaN where reference has a value: 36 fixations total (0 the other way). Remaining outliers not diagnosed; BEGMCI-016 stands out.

## Sanity
- gaze: duration_ms > 0 everywhere, end_ms >= start_ms, start_ms non-decreasing, event types only Fixation/Saccade, task_idx and end_task_idx in -1..10, n_tasks = 11 for all 202 sessions, max task_mismatch_frac 0.00043.
- task_timing (now with audio_coverage): task_idx 0..10, no NaN, duration_ms > 0, start < end, audio_end > audio_start for all rows (the earlier BEGAD-002 zero-length task 10 is fixed by gap filling; its task 9 has audio_coverage 0.930).
- participants: no NaN in session_id, subject_id, visit, group. Expected NaNs: age/sex/sex_label/scores for the 16 baseline sessions not in COGDATA (in_cogdata False; age NaN == not in_cogdata exactly); group_code, duration_ms, recording_id NaN only for BEG-111. Aggregate missing counts per score column: 17-23 of 204 (cdr_* 23).
- WAV: all 124 are 16 kHz mono int16 (checked all, not just 5; spot-listed BEG-123, BEGAD-017, BEGMCI-003, BEGCO-035, BEGCO-028, BEG-101).

## Spot checks (random seed 7, sessions with gaze and audio)
- BEGCO-015 (baseline CN), BEG-154 (followup MCI), BEGAD-001 (baseline AD): each has 11 task_timing rows, 33 events, gaze covers task_idx -1..10, task_timing group equals participants group, gaze last end (260.5/295.4/347.6 s) is shortly before recording duration (261.8/299.5/351.1 s), WAV duration matches expected within 0.1% (258.46 vs 258.64, 290.59 vs 290.77, 347.56 vs 347.73), task 10 ends near WAV end (258.0 vs 258.5; 290.6 vs 290.6; 347.1 vs 347.6 s), median (task start - audio start) equals audio_offset_ms (0.19, 1.48, 0.18 s).

## Things that look wrong or deserve a decision
1. The 68 BEG-2xx sessions are digital silence at source (-90.3 dBFS); not verified against a raw ASF with ffprobe.
2. The 9 short-audio sessions keep real audio of exactly 0.333 of the expected duration even after packet-gap filling; the exact 1/3 is suspicious (ASF stream/packet structure) but they are now excluded by an explicit rule.
3. BEGAD-002 kept with 6.6 s of silence-filled gap (task 9 coverage 0.93).
4. Amplitude: much improved, but BEGMCI-016 and a few single-fixation outliers (up to 57.7 deg, BEG-248) remain.
5. 10 gaze sessions have no reference file and were not compared. used_in_analysis is False for 7 of them (plus BEG-111) but True for BEG-106, BEG-110, BEG-133; check that is intended.
6. Two source-data range warnings are kept as is (BEG-297 copy_fig4=11, BEGMCI-015 savings 250%).
