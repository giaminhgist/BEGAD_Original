# BEGAD_Original features run report

- Generated (UTC): 2026-12-03 17:53:04
- Config: `/home/hoang_giaminh190596/BEGAD_Original/config.toml` (sha256 `569ec80adbf87a79e0ca6b66d858aca80f1795c324a48df2e67efd0cd629e1a3`)
- Spec: `/home/hoang_giaminh190596/BEGAD_Original/src/features/features.yaml` (sha256 `74676177a6c983ff18a38071d12303e90d72c67f06c74aafc5189f0c5b4c52fa`, version 1)
- Script: `/home/hoang_giaminh190596/BEGAD_Original/src/features/features.py` (sha256 `30f00f24e7a6a478c07f1a29dcbcff3c20a069c43d66bfdd9c3db802d82738b4`)
- Event input: `/home/hoang_giaminh190596/BEGAD_Original/datasets/preprocessed_dataset/file` (203 session files)
- Participants: `/home/hoang_giaminh190596/BEGAD_Original/datasets/preprocessed_dataset/participants.csv` (203 rows)
- Session scope: all participants.csv rows
- Tasks: KD_demo, KD_1, KD_2, KD_3, lukeminen_harj, lukeminen_1

## Output

- Rows: 203
- Columns: 976 = 6 metadata + 970 features (949 task + 21 common)
- Task columns: KD_demo 156, KD_1 156, KD_2 156, KD_3 156, lukeminen_harj 162, lukeminen_1 163
- Files: `participant_features.csv`, `feature_dictionary.csv`, `features_run_report.md`
- Out directory: `/home/hoang_giaminh190596/BEGAD_Original/datasets/features`

## Data quality (feature columns only)

- NaN cells: 2674 / 196910 (1.3580%)
- Columns with any NaN: 498 / 970
- All-NaN columns: 0
- Infinite values: 0

Versions: Python 3.14.10, pandas 3.1.1, numpy 2.5.5, PyYAML 6.0.4.

## Columns with most NaN

| Column | NaN | NaN % |
|---|---:|---:|
| `scanpath_dfa_alpha__KD_demo` | 135 | 66.50% |
| `fix_dur_dfa_alpha__KD_demo` | 126 | 62.07% |
| `line_final_fix_count__lukeminen_harj` | 104 | 51.23% |
| `kd_downward_line_vertical_displacement_mean_norm__KD_3` | 91 | 44.83% |
| `blink_interval_cv__lukeminen_harj` | 80 | 39.41% |
| `first_arrival_regression_rate__lukeminen_harj` | 71 | 34.98% |
| `first_arrival_fix_prop__lukeminen_harj` | 70 | 34.48% |
| `post_blink_fix_dur__lukeminen_harj` | 69 | 33.99% |
| `blink_rate_trend__lukeminen_harj` | 64 | 31.53% |
| `blink_dur_cv__lukeminen_harj` | 62 | 30.54% |
