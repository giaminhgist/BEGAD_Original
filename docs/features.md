# BEGAD_Original eye-tracking features

This document describes the feature extractor in `src/features/features.py` and the
catalogue in `src/features/features.yaml`. The feature definitions are ported
unchanged from `BEGAD_v1/src/original_features` (catalogue version 1, 177 task
families + 21 common features). It has no inputs outside BEGAD_Original, uses the
project `.venv` and the shared `config.toml`, and writes to
`datasets/features/`.

Run:

```bash
uv run python src/features/features.py --config config.toml
uv run python src/features/features.py --sessions BEG-101 --out /tmp/features_subset
```

The first command writes the full 203-session matrix. A subset run requires
`--out` and must not resolve to the default output directory.

## 1. What is computed

One row per session (participants.csv row order) and **970 feature columns**:

| Scope | Count | Naming |
|---|---:|---|
| Task features | 949 | `<family>__<task>`, e.g. `fix_dur_mean__KD_1` |
| Common (session-level) features | 21 | `<name>`, e.g. `blink_rate_pm` |
| **Total** | **970** | |

The six task ids are `KD_demo`, `KD_1`, `KD_2`, `KD_3`, `lukeminen_harj`,
`lukeminen_1`. A family without a `tasks` restriction emits all six columns;
restricted families emit only their listed tasks. The task column counts are
`KD_demo` 156, `KD_1` 156, `KD_2` 156, `KD_3` 156, `lukeminen_harj` 162,
`lukeminen_1` 163.

## 2. Inputs

### 2.1 Event files

`datasets/preprocessed_dataset/file/<session_id>.csv`, one row per Fixation or
Saccade event. Only these **32 event columns** are read; the other columns of the
134-column preprocessed schema (including age, sex, group, MMSE and CDR) are
never loaded by the feature code:

```text
trial_id, event_type, start_ms, end_ms, duration_ms, fix_x_mcs, fix_y_mcs,
amplitude_deg, saccadic_amplitude,
start_pupil_left, end_pupil_left, start_pupil_right, end_pupil_right,
start_validity_left, end_validity_left, start_validity_right, end_validity_right,
pupil_left_valid, pupil_right_valid, xy_out_of_bounds,
start_eye_pos_left_z_adcs_mm, start_eye_pos_right_z_adcs_mm,
start_gaze_point_left_x_adcs_mm, start_gaze_point_right_x_adcs_mm,
start_gaze_point_x_adcs_px, start_gaze_point_y_adcs_px,
start_media_pos_x_adcs_px, start_media_pos_y_adcs_px,
start_media_width, start_media_height,
end_gaze_point_x_adcs_px, end_gaze_point_y_adcs_px
```

`read_events` reads with `usecols=EVENT_COLUMNS`, and
`compute_session_features` raises `ValueError` if any other column reaches it.

Key semantics:

- `trial_id` is the task label written by preprocessing (task of the first
  sample). `instruction`, `none` and empty labels are ignored everywhere.
- `event_type` is `Fixation` or `Saccade`.
- `start_ms`/`end_ms` are recording timestamps; `duration_ms` is Tobii's event
  duration and is not exactly `end_ms - start_ms`.
- `fix_x_mcs`/`fix_y_mcs` are the fixation point in media pixels (equal to the
  stimulus PNG pixels). They are empty on Saccade rows.
- `amplitude_deg` is the saccade visual angle on Saccade rows;
  `saccadic_amplitude` is the incoming saccade amplitude attached to Fixation
  rows. They are different columns and different features use different ones.
- `start_media_width`/`start_media_height` and `start_media_pos_*` locate the
  media box of the event's first sample.
- `end_gaze_point_x/y_adcs_px` are used only to rebuild the retained start+end
  sample sequence described in section 3.5.

### 2.2 Participants metadata

`datasets/preprocessed_dataset/participants.csv` is read with
`usecols=META_COLUMNS` only:

```text
session_id, subject_id, visit, group, group_code, used_in_analysis
```

These six columns are joined **after** the features are computed and are never
visible to the feature functions. `group_code` is cast to integer. The output
keeps every row of participants.csv (203 rows); `used_in_analysis` is carried as
metadata and is not used as a filter.

### 2.3 Task ids

| `task_idx` | `task_name` | `trial_id` | Events in the current build |
|---:|---|---|---:|
| 1 | `KD_demo_highres.png` | `KD_demo` | 25,493 |
| 3 | `KD_1_highres.png` | `KD_1` | 32,584 |
| 4 | `KD_2_highres.png` | `KD_2` | 34,577 |
| 5 | `KD_3_highres.png` | `KD_3` | 35,745 |
| 7 | `lukeminen_harj.png` | `lukeminen_harj` | 37,292 |
| 9 | `lukeminen_1.png` | `lukeminen_1` | 134,413 |

Instruction screens (`task_id=instruction`) and events outside any task
(`task_id=none`) are excluded from every feature, including the common features.

### 2.4 Stimulus geometry

The geometry was measured on the stimulus PNGs by ink projection and is stored in
`features.yaml` under `globals.stimulus_geometry`. Media pixels equal PNG pixels.

| Task | media_w | media_h | text_left | text_right | W_text | line_y count | line_spacing |
|---|---:|---:|---:|---:|---:|---:|---:|
| `KD_demo` | 748 | 564 | 36 | 720 | 684 | 5 rows | 123.75 |
| `KD_1` | 746 | 566 | 29 | 702 | 673 | 8 rows | 66.0 |
| `KD_2` | 744 | 525 | 38 | 694 | 656 | 8 rows | 62.0 |
| `KD_3` | 737 | 508 | 18 | 705 | 687 | 8 rows | 31.5 |
| `lukeminen_harj` | 950 | 417 | 51 | 876 | 825 | title + 5 lines | 46.0 |
| `lukeminen_1` | 918 | 917 | 46 | 875 | 829 | 20 lines | 45.5 |

Geometry is used only for normalisation and line/row assignment; it was tuned on
stimulus geometry, never on group differences.

### 2.5 Outputs

| File | Content |
|---|---|
| `participant_features.csv` | 203 x 976: the six metadata columns + 970 features, in YAML order |
| `feature_dictionary.csv` | 970 rows x 9 columns: `name, family, scope, task, formula, unit, required_inputs, min_events, missing_value_handling` |
| `features_run_report.md` | Generated run report: timestamps, hashes, input paths, row/column counts, per-task column counts, NaN/inf summary, top NaN columns |

Missing values are written as empty CSV fields. There is no imputation, zero
filling, winsorising or outlier removal. The writer refuses to write infinite
feature values.

## 3. Conventions

### 3.1 Filtering, ordering and task window

Within each `(session, task)`, events are sorted by `start_ms` ascending, ties by
`end_ms` ascending (stable sort). `F_1..F_n` are the task's Fixation rows in this
order and `S_1..S_m` its Saccade rows. No event is removed for being short or
long.

The task window is `t0 = min(start_ms)` and `t1 = max(end_ms)` over all events
(Fixation and Saccade) carrying the task label. It includes blinks and track-loss
gaps inside the task. The stimulus onset/offset is not in the gaze files, so this
window is recording-relative, not stimulus-relative.

### 3.2 Transitions between consecutive fixations

A transition links two consecutive **valid-coordinate** fixations (`fix_x_mcs`
and `fix_y_mcs` both non-NaN). For transition `k`:

```text
dx = x(F_{k+1}) - x(F_k)        dy = y(F_{k+1}) - y(F_k)
dist = hypot(dx, dy)
```

Each transition gets exactly one class, tested in this order:

| Class | Rule |
|---|---|
| `return_sweep` (RS) | `dx < -0.4 * W_text` and `dy > -0.5 * line_spacing` |
| `interline_regression` (ILR) | `dy < -1.0 * line_spacing` |
| `refixation` | `dist < 0.04 * media_w` (about 1 deg) |
| `regression` | `dx < 0` |
| `progressive` | otherwise (`dx >= 0`) |

`W_text = text_right - text_left`; `line_spacing` and `media_w` come from the
stimulus geometry. The thresholds are stored in
`globals.transitions.params` as `rs_dx_frac = 0.4`, `rs_dy_min_frac = -0.5`,
`ilr_dy_frac = -1.0`, `refix_dist_frac = 0.04`.

`n_trans` is the number of transitions between valid-coordinate fixations.
Distribution families require at least 9 transitions (10 valid fixations).
Fixations with missing coordinates still count for `fix_count`, duration, pupil
and gap features; they are simply absent from the transition sequence.

### 3.3 Statistics

| Quantity | Definition |
|---|---|
| SD | sample standard deviation, `ddof = 1` |
| CV | `sd / mean`; NaN when the mean is 0 |
| Skewness | adjusted Fisher-Pearson, `scipy.stats.skew(x, bias=False)` |
| Kurtosis | excess kurtosis, `scipy.stats.kurtosis(x, fisher=True, bias=False)` |
| Quantiles | numpy default (linear interpolation) |
| Spearman rho | `scipy.stats.spearmanr`, rho only; NaN for a constant series |
| OLS | `numpy.polyfit(x, y, 1)` -> slope, intercept |
| Proportion | `count / denominator`; NaN when the denominator is 0 |

### 3.4 Sequence and information measures

- **Normalised entropy.** Unless a fixed support is stated, `H = -sum_b p_b log2(p_b) / log2(B)`
  with `B` the number of non-empty bins; one non-empty bin returns NaN, not 0.
  `0 log 0 = 0`.
- **Fixed-support entropy.** `sacc_amp_entropy` uses 21 fixed bins (1-deg bins
  `[0,1) ... [19,20)` plus `[20, inf)`) so sessions are comparable.
- **Sample entropy (SampEn).** `m = 2`, `r = 0.2 * SD` (ddof=1), Chebyshev
  distance. Extendable template starts `i = 1..N-2` are used for both lengths, so
  the length-3 match set is a subset of the length-2 set; overlapping templates
  count and self-matches are excluded. `SampEn = -ln(A/B)`; NaN if `B=0`, `A=0`
  or `SD=0`.
- **DFA alpha.** Mean-centre the series, integrate it, split into
  `floor(N/s)` non-overlapping boxes per size `s`, detrend each box by OLS, and
  take `F(s) = sqrt(mean residual MSE)`. Box sizes are 8 integers log-spaced from
  4 to `floor(N/4)`, deduplicated; at least 4 usable sizes with `F(s)>0` are
  required. Alpha is the OLS slope of `log F(s)` on `log s`.
- **Permutation entropy.** Order `m=3`; each triple maps to one of 6 ordinal
  patterns using `rankdata(..., method="ordinal")` (ties broken by time order);
  `PE = -sum p log2(p) / log2(6)`.
- **Recurrence (RQA).** A recurrence point is a pair of valid-coordinate
  fixations within `r = 1.0 * px_per_deg`; `px_per_deg` is the within-session
  median ratio of ADCS endpoint displacement to `amplitude_deg` for 1-20 deg
  saccades (fallback 0.5-20 deg; >=10 saccades). The recurrence matrix is
  upper-triangular. Determinism and laminarity count recurrent points on
  diagonal and vertical runs of length >= 2.
- **Circular statistics.** Mean resultant length
  `R = sqrt((mean cos theta)^2 + (mean sin theta)^2)`; circular SD
  `sqrt(-2 ln R)` radians, converted to degrees.
- **Ellipse.** Covariance of standardised fixation coordinates with population
  moments (ddof=0); eigenvalues `lmax >= lmin`; eccentricity
  `sqrt(1 - lmin/lmax)`; orientation `0.5 * atan2(2 cov_xy, var_x - var_y)`
  reduced mod 180 deg.
- **Gini.** Over occupied AOI cells only:
  `G = sum_i sum_j abs(c_i - c_j) / (2 M N)` with `M` occupied cells and
  `N = sum c_i`.

### 3.5 Pupil and the retained sample sequence

A pupil sample is valid when `pupil > 0` **and** the matching validity code is
`<= 1` (Tobii 0-4 scale; NaN validity is invalid).

- `pupil_L` / `pupil_R`: mean of the valid values among the event's start and end
  sample for that eye; NaN if neither is valid.
- `event_pupil`: mean of the non-NaN values among `pupil_L` and `pupil_R`.
- `session_pupil_median`: median `event_pupil` over all Fixation rows of the six
  tasks (non-NaN).
- **Retained sequence** (used by `pupil_skewness`, the `gaze_*` task families
  and `pupil_fixation_minus_saccade_mm`): take the start sample and the end
  sample of every Fixation and Saccade event, sort by timestamp, and keep one row
  per unique timestamp. At each row the two-eye pupil value or the combined ADCS
  gaze point is the mean of the valid eye values; NaN if neither eye is valid.
  This reconstructs the legacy two-row-per-event file semantics.

Pupil is sampled only at event start and end; there is no within-fixation pupil
trace.

### 3.6 Gaps, blinks and track loss

Within one task, for consecutive events (Fixation and Saccade together, sorted):

```text
gap_i = start_ms(e_{i+1}) - end_ms(e_i)
```

Gaps are never computed across task boundaries. A gap of 75-500 ms is a
**blink-like gap** (Tobii does not label blinks, so this is a proxy); a gap
`> 500 ms` is a **long loss**. `total_task_time_ms` is the sum of `t1 - t0` over
the six tasks that have at least one event. A task is gap-eligible when it has at
least two events.

### 3.7 Spatial normalisation

Fixation coordinates are media pixels. Normalised coordinates divide x by
`media_w`, y by `media_h`, or distances by the media diagonal
`sqrt(media_w^2 + media_h^2)`. The AOI grids are:

- **line x 8-column grid** (`spatial_entropy`, `revisit_prop`, `fixation_gini_occupied`,
  `aoi_*`): `line_idx = argmin_j abs(fix_y_mcs - line_y[j])`;
  `col = clip(floor((fix_x_mcs - text_left) / W_text * 8), 0, 7)`.
- **3 x 3 grid** (`fixation_grid_occupancy_ratio`,
  `fixation_grid_transition_conditional_entropy_bits`):
  `cx = clip(floor(3 * x / media_w), 0, 2)`, `cy = clip(floor(3 * y / media_h), 0, 2)`.
- **2 x 2 quadrants** (`kd_quadrant_*`, `fixation_quadrant_transition_rate`):
  split at `media_w/2` and `media_h/2`.
- **Halves, thirds and central band** (`fixation_count_*_half`,
  `fixation_prop_*_third`, `central_bias_index`): split as named.

### 3.8 Robust line/row visits

The reading families (`line_*`, `first_arrival_*`, `repeat_line_visit_fix_prop`,
`line_direction_reversal_rate`, `line_dwell_*`) and the KD row families
(`kd_row_*`, `kd_column_progression_slope`, `kd_horizontal_scan_speed`,
`kd_row_landing_x`) use a robust segmentation instead of a naive nearest-line
split:

1. Assign each valid-coordinate fixation to the nearest `line_y` (ties lower
   index). For `lukeminen_harj`, the title line (index 0) is excluded.
2. Merge adjacent runs when the median y of the two runs differs by less than
   0.5 line spacings and the separating transition is not a return sweep or an
   interline regression. The merged run takes the line with more fixations
   (ties lower index). Repeat until no merge applies.
3. Reject runs with fewer than 2 fixations or less than 100 ms total dwell.
   Rejected fixations are dropped and are not reassigned.

A **visit** is one accepted run. The visit sequence preserves task order.
`_final_body_line` is the last `line_y` index; a session is a "completer" for the
`first_arrival_*` families only if the final body line is reached.

### 3.9 Missing values and minimum events

A feature value is NaN when:

- its own `min_events` condition is not met;
- a required input column is NaN for all eligible events (for example
  `amplitude_deg` on sessions converted from the 2-row export);
- the task has no events at all;
- the statistic is undefined (zero variance, zero denominator, zero mean in a
  ratio, isotropic covariance for orientation).

Events with a NaN in an input column needed by a feature are excluded from that
feature only. Defaults in `globals.min_events_defaults`: 10 fixations for
distribution statistics, 20 for skewness/kurtosis, 9 transitions for
proportions, 5 progressive transitions, 3 regressions, 2 return sweeps,
10 saccades, 10 valid pupil fixations. The per-feature `min_events` column in the
tables below overrides these defaults.

### 3.10 Units

`media px` is a pixel in stimulus/media coordinates (`fix_x_mcs`, `fix_y_mcs`);
`ADCS px` is a pixel in the eye-tracker's active-display coordinate system
(`start_/end_gaze_point_*_adcs_px`). `proportion` is a share in [0,1]; `ratio` is
a dimensionless quotient; `rho` is a Spearman correlation; `bits` and `nats` are
entropy units. All other units are stated per feature (`ms`, `s`, `deg`, `deg/s`,
`mm`, `mm/s`, `ms/deg`, `per min`, etc.).

## 4. Task feature catalogue

The 177 task families are grouped by the YAML `family` field. The group index:

| Section | Group | Families | Columns |
|---|---|---:|---:|
| 4.1 | `timing` | 2 | 12 |
| 4.2 | `fixation_duration` | 8 | 48 |
| 4.3 | `saccade` | 9 | 54 |
| 4.4 | `line_structure` | 12 | 72 |
| 4.5 | `scanpath` | 4 | 24 |
| 4.6 | `pupil` | 15 | 90 |
| 4.7 | `fixation_timing` | 11 | 66 |
| 4.8 | `fixation_spatial` | 11 | 66 |
| 4.9 | `saccade_amplitude_proxy` | 3 | 18 |
| 4.10 | `fixation_transition` | 7 | 42 |
| 4.11 | `scanpath_sequence` | 2 | 12 |
| 4.12 | `saccade_timing` | 2 | 12 |
| 4.13 | `gaze_scanpath` | 5 | 30 |
| 4.14 | `reading` | 14 | 28 (reading tasks only) |
| 4.15 | `king_devick` | 4 | 16 (KD tasks only) |
| 4.16 | `saccade_kinematics` | 16 | 96 |
| 4.17 | `saccade_dynamics` | 7 | 42 |
| 4.18 | `scanpath_geometry` | 18 | 108 |
| 4.19 | `aoi_spatial` | 8 | 44 (one reading-only family) |
| 4.20 | `kd_row_structure` | 10 | 40 (KD tasks only) |
| 4.21 | `blink_loss` | 7 | 17 (five reading-only, one `lukeminen_1`-only, one all-task) |
| 4.22 | `data_quality` | 2 | 12 |
| | **Total** | **177** | **949** |

In the tables below, **all 6** means `KD_demo`, `KD_1`, `KD_2`, `KD_3`,
`lukeminen_harj`, `lukeminen_1`; **reading** means `lukeminen_harj` and
`lukeminen_1`; **KD** means `KD_demo`, `KD_1`, `KD_2`, `KD_3`.

### 4.1 Timing

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `task_duration_s` | Time from the first to the last retained event of the task (recording-relative task window). | `(t1_ms - t0_ms) / 1000` with `t0=min(start_ms)`, `t1=max(end_ms)`. | s | `trial_id`, `start_ms`, `end_ms` | 1 event | all 6 |
| `fix_count` | Number of fixation events in the task. | `n` Fixation rows | count | `trial_id`, `event_type` | 1 event (0 fixations -> 0) | all 6 |

### 4.2 Fixation duration

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fix_dur_mean` | Mean fixation duration. | `mean(duration_ms)` over `F_1..F_n` | ms | `event_type`, `duration_ms` | 10 fixations | all 6 |
| `fix_dur_cv` | Relative variability of fixation duration. | `sd(duration_ms) / mean(duration_ms)` | ratio | `event_type`, `duration_ms` | 10 fixations | all 6 |
| `fix_dur_skew` | Shape of the right tail of the fixation-duration distribution. | `skew(duration_ms, bias=False)` | dimensionless | `event_type`, `duration_ms` | 20 fixations | all 6 |
| `fix_short_prop` | Share of short fixations. | `count(duration_ms < 150) / n` | proportion | `event_type`, `duration_ms` | 10 fixations | all 6 |
| `fix_long_prop` | Share of very long fixations. | `count(duration_ms >= 500) / n` | proportion | `event_type`, `duration_ms` | 10 fixations | all 6 |
| `fixation_first_duration_ms` | Duration of the first fixation by start time (all fixations, not only valid-coordinate ones). | `duration_ms` of `F_1` | ms | `event_type`, `start_ms`, `duration_ms` | 1 fixation with `start_ms` | all 6 |
| `fixation_last_duration_ms` | Duration of the last fixation by start time (all fixations). | `duration_ms` of `F_n` | ms | `event_type`, `start_ms`, `duration_ms` | 1 fixation with `start_ms` | all 6 |
| `fixation_duration_min` | Shortest fixation duration. | `min(duration_ms)` over fixations | ms | `event_type`, `duration_ms` | 1 fixation with duration | all 6 |

### 4.3 Saccades

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `sacc_amp_mean` | Mean saccade amplitude from Saccade rows. | `mean(amplitude_deg)` over Saccade rows with non-NaN amplitude | deg | `event_type`, `amplitude_deg` | 10 saccades | all 6 |
| `sacc_small_prop` | Share of small saccades. | `count(amplitude_deg < 1.0) / count(non-NaN amplitude)` | proportion | `event_type`, `amplitude_deg` | 10 saccades | all 6 |
| `sacc_dur_mean` | Mean saccade duration. | `mean(duration_ms)` over all Saccade rows | ms | `event_type`, `duration_ms` | 10 saccades | all 6 |
| `sacc_dur_cv` | Relative variability of saccade duration. | `sd(duration_ms) / mean(duration_ms)` over Saccade rows | ratio | `event_type`, `duration_ms` | 10 saccades | all 6 |
| `sacc_vel_mean` | Mean per-saccade velocity (not peak velocity). | `mean(amplitude_deg / (duration_ms/1000))` over saccades with `duration_ms > 0` | deg/s | `event_type`, `amplitude_deg`, `duration_ms` | 10 eligible saccades | all 6 |
| `saccade_count` | Number of Saccade rows in the task. | `m` Saccade rows | count | `trial_id`, `event_type` | 1 event (0 saccades -> 0) | all 6 |
| `saccade_amplitude_median` | Median amplitude of the incoming saccade attached to Fixation rows. | `median(saccadic_amplitude)` over Fixation rows | deg | `event_type`, `saccadic_amplitude` | 10 fixation rows | all 6 |
| `large_saccade_proportion` | Share of large incoming saccades. | `count(saccadic_amplitude > 10) / count(non-NaN)` | proportion | `event_type`, `saccadic_amplitude` | 10 fixation rows | all 6 |
| `saccade_amplitude_total_per_min` | Total incoming-saccade amplitude swept per minute. | `sum(saccadic_amplitude) / (span_ms/60000)`; `span_ms = t1_ms - t0_ms` | deg/min | `event_type`, `start_ms`, `end_ms`, `saccadic_amplitude` | 10 fixation rows | all 6 |

### 4.4 Line structure

All families in this group use transitions between consecutive valid-coordinate
fixations (section 3.2). Proportions use the denominator
`n_trans - count(return_sweep)`.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `rs_count` | Number of return-sweep transitions (line changes). | `count(class == return_sweep)` | count | `event_type`, `fix_x_mcs`, `fix_y_mcs`, `start_ms`, `end_ms` | 9 transitions | all 6 |
| `regression_prop` | Share of within-line leftward transitions. | `count(regression) / (n_trans - count(RS))` | proportion | coordinates, `start_ms`, `end_ms` | 9 transitions | all 6 |
| `refix_prop` | Share of refixations of about the same location. | `count(refixation) / (n_trans - count(RS))` | proportion | coordinates, `start_ms`, `end_ms` | 9 transitions | all 6 |
| `ilr_prop` | Share of inter-line regressions (upward jumps). | `count(interline_regression) / (n_trans - count(RS))` | proportion | coordinates, `start_ms`, `end_ms` | 9 transitions | all 6 |
| `prog_amp_px` | Mean forward saccade length along the line. | `mean(dx)` over progressive transitions | media px | coordinates, `start_ms`, `end_ms` | 5 progressive | all 6 |
| `reg_amp_px` | Mean size of leftward regressions. | `mean(-dx)` over regression transitions | media px | coordinates, `start_ms`, `end_ms` | 3 regressions | all 6 |
| `line_dev` | Vertical scatter while moving along a line. | `mean(abs(dy) / line_spacing)` over progressive transitions | line spacings | coordinates, `start_ms`, `end_ms` | 5 progressive | all 6 |
| `rs_landing_x` | Normalised x of the fixation after a return sweep (landing position). | `mean((x_{k+1} - text_left) / W_text)` over RS transitions | fraction of text width | coordinates, `start_ms`, `end_ms` | 2 return sweeps | all 6 |
| `rs_launch_x` | How early the line is left before its end (launch position). | `mean((text_right - x_k) / W_text)` over RS transitions | fraction of text width | coordinates, `start_ms`, `end_ms` | 2 return sweeps | all 6 |
| `rs_corrective_prop` | Share of return sweeps followed by a corrective leftward saccade. | Among RS transitions with a following transition: share where `dx_{k+1} < 0` and class is not RS | proportion | coordinates, `start_ms`, `end_ms` | 2 return sweeps | all 6 |
| `rs_landing_fixdur` | Duration of the line-initial fixation after a return sweep. | `mean(duration_ms of F_{k+1})` over RS transitions, NaN durations dropped | ms | coordinates, `duration_ms`, `start_ms`, `end_ms` | 2 return sweeps | all 6 |
| `fix_per_line_median` | Median number of fixations per completed line/row. | Segment between consecutive RS landings; `median(k_{j+1} - k_j)` | fixations per line | coordinates, `start_ms`, `end_ms` | 2 return sweeps | all 6 |

### 4.5 Scanpath summaries

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `scanpath_norm` | Total fixation-to-fixation path length in text widths. | `sum(dist_k) / W_text` over all transitions | text widths | transition inputs | 9 transitions | all 6 |
| `spatial_entropy` | Spread of fixations over the line x 8-column grid. | `H = -sum_c p_c log2(p_c) / log2(n_lines * 8)` | normalised entropy (0-1) | `event_type`, `fix_x_mcs`, `fix_y_mcs` | 10 fixations | all 6 |
| `dir_entropy` | Orderliness of transition directions. | `angle = atan2(dy, dx)` mod 360; 8 sectors of 45 deg; `H / 3` | normalised entropy (0-1) | transition inputs | 9 transitions | all 6 |
| `revisit_prop` | Share of visits to a grid cell that was already visited earlier. | Visits are maximal runs in the same line x 8 cell; `count(revisits) / count(visits)` | proportion | transition inputs | 10 fixations | all 6 |

**Transition inputs** in this section: `event_type`, `fix_x_mcs`, `fix_y_mcs`,
`start_ms`, `end_ms`.

### 4.6 Pupil (task level)

**Pupil inputs** in this table: `event_type`, `start_pupil_left`,
`end_pupil_left`, `start_pupil_right`, `end_pupil_right`,
`start_validity_left`, `end_validity_left`, `start_validity_right`,
`end_validity_right`. Valid samples and `event_pupil` follow section 3.5.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `pupil_rel` | Task pupil level relative to the person's session level. | `median(event_pupil) / session_pupil_median` | ratio | pupil inputs | 10 fixations | all 6 |
| `pupil_cv` | Relative variability of event pupil. | `sd(event_pupil) / mean(event_pupil)` | ratio | pupil inputs | 10 fixations | all 6 |
| `pupil_slope` | Drift of pupil size over the task. | OLS slope of `event_pupil` on `(start_ms - t0)/1000`, divided by `session_pupil_median` and multiplied by 100 | percent of session median per s | pupil inputs + `start_ms` | 10 fixations | all 6 |
| `pupil_skewness` | Skewness of the retained-sample two-eye pupil distribution. | `skew(row_pupil, bias=True)` over non-NaN retained rows | dimensionless | pupil inputs + `start_ms`, `end_ms` | 10 retained rows | all 6 |
| `pupil_fixation_minus_saccade_mm` | Pupil level during fixations minus during saccades. | Mean of timestamp-first event values for Fixation rows minus the same for Saccade rows | mm | pupil inputs | 10 fixations and 10 saccades | all 6 |
| `pupil_kurtosis` | Tail weight of the event-pupil distribution. | `kurtosis(event_pupil, fisher=True, bias=False)` | dimensionless (excess kurtosis) | pupil inputs | 20 fixations | all 6 |
| `pupil_entropy` | Dispersion of event pupil over 0.1 mm bins. | `H / log2(B)` with 0.1 mm bins | ratio (normalised entropy) | pupil inputs | 10 fixations, 2 bins | all 6 |
| `pupil_p90` | Upper tail of event pupil. | 90th percentile (linear) | mm | pupil inputs | 10 fixations | all 6 |
| `pupil_initial` | Median pupil over the first 10 valid fixations by start time. | `median(event_pupil of first 10)` | mm | pupil inputs + `start_ms` | 10 fixations | all 6 |
| `pupil_final` | Median pupil over the last 10 valid fixations by start time. | `median(event_pupil of last 10)` | mm | pupil inputs + `start_ms` | 10 fixations | all 6 |
| `pupil_cv_saccade` | Relative variability of event pupil on Saccade rows. | `sd/mean` over Saccade-row `event_pupil` | ratio | pupil inputs | 10 saccades | all 6 |
| `pupil_change_saccade` | Within-saccade absolute pupil change. | Mean over saccades of `abs(end_pupil - start_pupil)` averaged over eyes with both samples valid | mm | pupil inputs | 10 saccades | all 6 |
| `pupil_asym_cv` | Variability of the inter-eye pupil difference. | `sd/mean` of `abs(pupil_L - pupil_R)` over fixations with both eyes | ratio | pupil inputs | 10 fixations | all 6 |
| `pupil_dilation_rate` | Speed of positive pupil change between consecutive fixations. | Mean of `delta/dt` over pairs with `delta > 0` | mm/s | pupil inputs + `start_ms` | 10 pairs, 3 positive | all 6 |
| `pupil_constriction_rate` | Speed of negative pupil change between consecutive fixations. | Mean of `abs(delta)/dt` over pairs with `delta < 0` | mm/s | pupil inputs + `start_ms` | 10 pairs, 3 negative | all 6 |

### 4.7 Fixation timing and duration-sequence shape

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_onset_latency_ms` | Delay from the first task event to the first fixation onset. | `start_ms(F_1) - t0` | ms | `event_type`, `start_ms` | 1 fixation | all 6 |
| `std_fixation_gap` | Variability of fixation-to-fixation onset intervals. | `sd(start_ms(F_{i+1}) - start_ms(F_i))` (ddof=1) | ms | `event_type`, `start_ms` | 10 fixations | all 6 |
| `fix_dur_kurtosis` | Tail weight of the fixation-duration distribution. | `kurtosis(duration_ms, bias=False)` | dimensionless (excess kurtosis) | `event_type`, `duration_ms` | 20 fixations | all 6 |
| `fix_dur_entropy` | Dispersion of durations over 50 ms bins. | `H / log2(B)`, 50 ms bins; one bin -> NaN | ratio (normalised entropy) | `event_type`, `duration_ms` | 10 fixations, 2 bins | all 6 |
| `fix_dur_trend_rho` | Whether fixations lengthen or shorten over the task. | `spearmanr(duration_ms, 1..n)` in task order | rho | `event_type`, `duration_ms`, `start_ms` | 10 fixations, non-constant | all 6 |
| `fix_dur_first_last_ratio` | Start-versus-end duration contrast. | Mean of first `max(1, floor(0.25n))` fixations divided by mean of last `max(1, floor(0.25n))` | ratio | `event_type`, `duration_ms`, `start_ms` | 10 fixations | all 6 |
| `fix_dur_lag2_rho` | Serial dependence of duration at lag 2. | `spearmanr(duration_k, duration_{k+2})` | rho | `event_type`, `duration_ms`, `start_ms` | 20 fixations (18 pairs) | all 6 |
| `fix_dur_sample_entropy` | Regularity of the duration sequence. | SampEn(m=2, r=0.2 SD) | nats (SampEn) | `event_type`, `duration_ms`, `start_ms` | 20 fixations | all 6 |
| `fix_dur_dfa_alpha` | Long-range correlation of the duration sequence. | DFA scaling exponent (section 3.4) | scaling exponent | `event_type`, `duration_ms`, `start_ms` | 50 fixations, 4 box sizes | all 6 |
| `fix_dur_permutation_entropy` | Ordinal-pattern complexity of the duration sequence. | `PE / log2(6)` with order 3 | ratio (normalised entropy) | `event_type`, `duration_ms`, `start_ms` | 20 fixations | all 6 |
| `fix_dur_alternation_rate` | How often consecutive fixations alternate above/below the task median duration. | `count(sign pairs < 0) / count(eligible pairs)`, `s_k = sign(duration_k - median)` | proportion | `event_type`, `duration_ms`, `start_ms` | 20 fixations | all 6 |

### 4.8 Fixation spatial distribution

All families use valid-coordinate fixations (both `fix_x_mcs` and `fix_y_mcs`
non-NaN).

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_x_iqr_norm` | Horizontal spread of fixations. | `p75 - p25` of `x / media_w` | fraction of media width | `event_type`, `fix_x_mcs`, `fix_y_mcs` | 10 fixations | all 6 |
| `fixation_centroid_distance_from_center_frac_diag` | Distance of the fixation centroid from the stimulus centre. | `hypot(mean(x)-media_w/2, mean(y)-media_h/2) / diag` | fraction of media diagonal | coordinates | 10 fixations | all 6 |
| `fixation_grid_occupancy_ratio` | Fraction of a 3x3 grid looked at at least once. | `count(distinct cells) / 9` | ratio (0-1) | coordinates | 10 fixations | all 6 |
| `fixation_xy_correlation` | Diagonal structure of the scanpath. | Pearson r between `x/media_w` and `y/media_h` | dimensionless (r) | coordinates | 10 fixations, non-constant | all 6 |
| `fixation_y_span` | Vertical extent of the scanpath. | `max(y) - min(y)` | media px | coordinates | 10 fixations | all 6 |
| `fixation_count_top_half` | Fixations in the top half of the media. | `count(y < media_h/2)` | count | coordinates | 1 fixation | all 6 |
| `fixation_count_left_half` | Fixations in the left half. | `count(x < media_w/2)` | count | coordinates | 1 fixation | all 6 |
| `fixation_count_right_half` | Fixations in the right half. | `count(x >= media_w/2)` | count | coordinates | 1 fixation | all 6 |
| `fixation_nn_mean_distance` | Mean nearest-neighbour distance between fixation points. | Mean over points of distance to the nearest other point | media px | coordinates | 10 fixations | all 6 |
| `fixation_point_mean_y` | Mean vertical fixation position. | `mean(y)` | media px | coordinates | 10 fixations | all 6 |
| `fixation_aspect_ratio` | Aspect ratio of the fixation bounding box. | `(max(x)-min(x)) / (max(y)-min(y))` | ratio | coordinates | 10 fixations | all 6 |

**Coordinates** in this section: `event_type`, `fix_x_mcs`, `fix_y_mcs`.

### 4.9 Incoming-saccade amplitude proxies

These families use `saccadic_amplitude`, the incoming-saccade amplitude attached
to Fixation rows.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `pre_fixation_saccade_amplitude_p10_deg` | Lower tail of incoming-saccade amplitudes. | 10th percentile (linear) of `saccadic_amplitude` | deg | `event_type`, `saccadic_amplitude` | 10 fixation rows | all 6 |
| `pre_fixation_saccade_amplitude_p90_deg` | Upper tail of incoming-saccade amplitudes. | 90th percentile (linear) | deg | `event_type`, `saccadic_amplitude` | 10 fixation rows | all 6 |
| `pre_fixation_saccade_amplitude_trend_rho` | Within-task trend of incoming-saccade size. | `spearmanr(fixation ordinal, saccadic_amplitude)` | rho | `event_type`, `saccadic_amplitude` | 10 fixation rows, non-constant | all 6 |

### 4.10 Fixation transitions

All families use transitions between consecutive valid-coordinate fixations;
`d_k = hypot(dx_k, dy_k)`. Inputs are `event_type`, `fix_x_mcs`, `fix_y_mcs`
(plus the columns named in the row).

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_transition_amplitude_median_px` | Typical fixation-to-fixation jump length. | `median(d_k)` | media px | coordinates | 9 transitions | all 6 |
| `fixation_transition_amplitude_p90_px` | Upper tail of jump lengths. | 90th percentile of `d_k` | media px | coordinates | 9 transitions | all 6 |
| `fixation_transition_amplitude_p10_px` | Lower tail of jump lengths. | 10th percentile of `d_k` | media px | coordinates | 9 transitions | all 6 |
| `fixation_transition_dx_sd_px` | Variability of signed horizontal jumps. | `sd(dx_k)` (ddof=1) | media px | coordinates | 9 transitions | all 6 |
| `fixation_transition_amplitude_trend_rho` | Within-task trend of jump length. | `spearmanr(transition ordinal, d_k)` | rho | coordinates | 9 transitions, non-constant | all 6 |
| `fixation_transition_dy_mean_px` | Mean signed vertical displacement (y grows downward). | `mean(dy_k)` | media px | coordinates | 9 transitions | all 6 |
| `fixation_transition_speed_mean_px_s` | Inter-fixation displacement speed. | `mean(d_k / (g_k/1000))` over `g_k > 0`, where `g_k = start_ms(F_{k+1}) - (start_ms(F_k) + duration_ms(F_k))` | media px/s | coordinates + `start_ms`, `duration_ms` | 9 positive-gap transitions | all 6 |

### 4.11 Transition order and path area

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_grid_transition_conditional_entropy_bits` | Predictability of the next 3x3 cell given the current one. | `H(next given current) = -sum_c p(c) sum_c' p(c' given c) log2 p(c' given c)` over transition pairs | bits | `event_type`, `fix_x_mcs`, `fix_y_mcs` | 9 transitions | all 6 |
| `scanpath_path_area_norm` | Area enclosed by the fixation polyline as a fraction of media area. | Shoelace area of the closed polygon of normalised `(x/media_w, y/media_h)` | fraction of media area | `event_type`, `fix_x_mcs`, `fix_y_mcs` | 9 transitions | all 6 |

### 4.12 Fixation versus saccade time

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_to_saccade_time_ratio` | Balance of dwell time versus movement time. | `sum(fixation duration_ms) / sum(saccade duration_ms)` | ratio | `event_type`, `duration_ms` | 10 fixations and 10 saccades | all 6 |
| `saccade_time_proportion` | Share of retained task time spent in saccades. | `sum(saccade duration_ms) / span_ms`, `span_ms = t1_ms - t0_ms` | proportion | `event_type`, `start_ms`, `end_ms`, `duration_ms` | 10 saccades | all 6 |

### 4.13 Gaze-point scanpath (retained two-row sequence)

These families rebuild the legacy start+end sample sequence described in section
3.5 and use the combined ADCS gaze point. Inputs include `start_ms`, `end_ms`
and the `start_/end_gaze_point_*_adcs_px` columns listed per row.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `gaze_path_length` | Path length of the combined ADCS gaze point over the retained sequence. | `sum(hypot(dx, dy))` between consecutive retained rows | ADCS px | `start_ms`, `end_ms`, `start/end_gaze_point_x_adcs_px`, `start/end_gaze_point_y_adcs_px` | 10 retained rows | all 6 |
| `gaze_point_std_x` | Horizontal dispersion of the combined gaze point. | `sd(x, ddof=1)` over retained rows | ADCS px | `start_ms`, `end_ms`, `start/end_gaze_point_x_adcs_px` | 10 retained rows | all 6 |
| `gaze_cog_shift_x` | Horizontal centre-of-gravity shift from the first to the second half of the retained sequence. | `mean(x[h:]) - mean(x[:h])`, `h = floor(n/2)` (middle row included in the second half when n is odd) | ADCS px | `start_ms`, `end_ms`, `start/end_gaze_point_x_adcs_px` | 10 retained rows | all 6 |
| `gaze_centroid_y` | Mean vertical gaze position on the ADCS scale. | `mean(y)` over retained rows | ADCS px | `start_ms`, `end_ms`, `start/end_gaze_point_y_adcs_px` | 10 retained rows | all 6 |
| `gaze_quadrant_prop_bottom_left` | Share of gaze in the bottom-left quadrant of the event's media box. | Fraction of eligible event-start rows with `x < midX` and `y >= midY`, using each event's own media box | proportion | `start_gaze_point_x/y_adcs_px`, `start_media_pos_x/y_adcs_px`, `start_media_width`, `start_media_height` | 10 eligible rows | all 6 |

### 4.14 Reading (multi-line text)

These families apply to `lukeminen_harj` and `lukeminen_1`. They use the robust
line visits of section 3.8. Unless stated otherwise, inputs are `event_type`,
`fix_x_mcs`, `fix_y_mcs`, `start_ms`, `duration_ms`.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `reading_return_sweep_amplitude_mean` | Mean incoming-saccade amplitude on 40-px line-band returns. | `band = floor(y/40)`; mean `saccadic_amplitude` at fixations where `band` decreases | deg | `event_type`, `fix_y_mcs`, `saccadic_amplitude` | 2 returns | reading |
| `fixation_x_progression_slope` | Left-to-right progression per fixation. | OLS slope of `x` on fixation order `0..n-1` | media px per fixation | coordinates | 10 fixations | reading |
| `fixation_prop_top_third` | Share of fixations in the top third of the page. | `count(y < media_h/3) / n` | proportion | coordinates | 10 fixations | reading |
| `fixation_prop_bottom_third` | Share of fixations in the bottom third. | `count(y >= 2*media_h/3) / n` | proportion | coordinates | 10 fixations | reading |
| `line_transition_time` | Between-fixation gap on a return-sweep-classified line change. | `mean(g)` over RS transitions with `g = start_ms(F_{k+1}) - (start_ms(F_k)+duration_ms(F_k)) > 0` | ms | coordinates + `duration_ms` | 2 return sweeps with positive gap | reading |
| `line_initial_fix_count` | Mean fixations in the first visit to each line. | Mean fixation count of the first visit per line | fixations | robust visits | 3 lines with a first visit | reading |
| `line_final_fix_count` | Mean fixations in the last visit to re-read lines. | Mean fixation count of the last visit, for lines with >=2 visits | fixations | robust visits | 2 lines with >=2 visits | reading |
| `line_revisit_rate` | Share of visited lines that are re-read. | `lines with >=2 visits / lines with >=1 visit` | proportion | robust visits | 3 lines visited | reading |
| `first_arrival_fix_prop` | Share of eligible fixations through the first arrival at the furthest line. | `j*/n`, where `j*` is the ordered index of the first fixation on `line_last` (included) | proportion of eligible fixation index | robust visits, completion | 10 fixations | reading |
| `repeat_line_visit_fix_prop` | Share of fixations spent in repeat visits to a line. | `count(fixations in repeat visits) / count(all eligible fixations)` | proportion | robust visits | 10 fixations, 2 lines | reading |
| `first_arrival_regression_rate` | Regressions before the first arrival at the furthest line. | Regressions among transitions with arrival index `< j*`, divided by their count | proportion | robust visits, completion | 9 eligible transitions | reading |
| `line_direction_reversal_rate` | Within-line back-and-forth scanning. | Among adjacent displacement pairs within a visit, `count(dx_i*dx_{i+1} < 0) / count(eligible pairs)` | proportion | robust visits | 9 eligible pairs | reading |
| `line_dwell_cv` | Variability of time spent per line. | `sd(dwell_line) / mean(dwell_line)`, `dwell = sum(duration_ms)` | ratio | robust visits + `duration_ms` | 3 lines | reading |
| `line_dwell_trend` | Whether later lines are read more slowly. | `spearmanr(line_idx, dwell_line)` | rho | robust visits + `duration_ms` | 3 lines, non-constant | reading |

**Completion** for `first_arrival_*` means the final body line (`line_y` index
`n_lines - 1`) was reached. Non-completers return NaN for the primary version.

### 4.15 King-Devick row structure

These families apply to the four KD tasks and use the robust row visits of
section 3.8. Inputs are `event_type`, `fix_x_mcs`, `fix_y_mcs`, `start_ms`,
`duration_ms` unless stated otherwise.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `kd_downward_line_vertical_displacement_mean_norm` | Mean size of large downward row jumps. | `mean(dy) / media_h` over transitions with `dy > 0.10*media_h` | fraction of media height | coordinates | 1 qualifying transition | KD |
| `kd_upward_line_vertical_displacement_mean_norm` | Mean size of large upward row jumps. | `mean(abs(dy)) / media_h` over transitions with `dy < -0.10*media_h` | fraction of media height | coordinates | 1 qualifying transition | KD |
| `kd_quadrant_transition_count` | Number of 2x2 quadrant changes. | `count(consecutive pairs with a different quadrant)` | count | coordinates | 9 transitions | KD |
| `kd_quadrant_duration_std` | Heterogeneity of dwell time across quadrants. | `sd(mean duration per occupied quadrant)` (ddof=1) | ms | coordinates + `duration_ms` | 10 fixations, 2 quadrants | KD |

### 4.16 Saccade kinematics

Directional families use ADCS endpoints (`start/end_gaze_point_x/y_adcs_px`,
plus `start_ms` where ordering matters). All others use `event_type`,
`amplitude_deg`, `duration_ms` as listed.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `sacc_amp_entropy` | Spread of saccade amplitudes across a fixed 21-bin support. | `H / log2(21)`, 1-deg bins `[0,1)..[19,20)` plus `[20,inf)` | ratio (normalised entropy) | `event_type`, `amplitude_deg` | 10 saccades, 2 bins | all 6 |
| `sacc_amp_cv` | Relative variability of saccade amplitude. | `sd(amplitude)/mean(amplitude)` | ratio | `event_type`, `amplitude_deg` | 10 saccades | all 6 |
| `sacc_dur_skew` | Shape of the saccade-duration distribution. | `skew(duration_ms, bias=False)` | dimensionless | `event_type`, `duration_ms` | 20 saccades | all 6 |
| `sacc_vel_cv` | Relative variability of per-saccade velocity. | `sd(v)/mean(v)`, `v = amplitude/(duration/1000)` for `amplitude>0` and `duration>=5` ms | ratio | `event_type`, `amplitude_deg`, `duration_ms` | 10 eligible saccades | all 6 |
| `sacc_vel_p90` | Upper tail of per-saccade velocity (peak-velocity proxy). | 90th percentile of `v` | deg/s | `event_type`, `amplitude_deg`, `duration_ms` | 10 eligible saccades | all 6 |
| `sacc_main_seq_residual_sd` | Dispersion around the within-task duration-amplitude main sequence. | `sd(residuals)` (ddof=1) from the per-task fit `duration ~ amplitude` | ms | `event_type`, `amplitude_deg`, `duration_ms` | 20 in-range saccades, 10 residuals | all 6 |
| `sacc_direction_circular_sd` | Directional dispersion of saccades on screen. | Circular SD of `atan2(dy, dx)` from ADCS endpoints | deg | ADCS endpoints | 10 non-zero displacements | all 6 |
| `sacc_leftward_prop` | Share of leftward saccades. | `count(dx < 0) / count(non-NaN dx)` | proportion | `event_type`, `start/end_gaze_point_x_adcs_px` | 10 saccades | all 6 |
| `sacc_horizontal_amp_mean` | Mean horizontal component of saccade amplitude. | `mean(amplitude * abs(dx) / hypot(dx,dy))` | deg | `amplitude_deg`, ADCS endpoints | 10 eligible saccades | all 6 |
| `sacc_vertical_amp_mean` | Mean vertical component of saccade amplitude. | `mean(amplitude * abs(dy) / hypot(dx,dy))` | deg | `amplitude_deg`, ADCS endpoints | 10 eligible saccades | all 6 |
| `sacc_direction_reversal_rate` | How often the saccade direction reverses. | `count(turning angle > 135 deg) / count(valid consecutive pairs)` | proportion | ADCS endpoints + `start_ms` | 9 valid pairs | all 6 |
| `sacc_dur_kurtosis` | Tail weight of the saccade-duration distribution. | `kurtosis(duration_ms, fisher=True, bias=False)` | dimensionless | `event_type`, `duration_ms` | 20 saccades | all 6 |
| `sacc_dur_p90` | Upper tail of saccade duration. | 90th percentile of `duration_ms` | ms | `event_type`, `duration_ms` | 10 saccades | all 6 |
| `sacc_amp_asymmetry_lr` | Left-right asymmetry of saccade amplitude. | `(R - L) / (R + L)`, means over rightward and leftward saccades | ratio | `amplitude_deg`, `start/end_gaze_point_x_adcs_px` | 10 saccades, 2 per direction | all 6 |
| `sacc_main_seq_slope_task` | Within-task duration-amplitude main-sequence slope. | OLS slope of `duration_ms ~ (amplitude_deg - a0)`, `a0` = task-median in-range amplitude, 1-20 deg | ms/deg | `event_type`, `amplitude_deg`, `duration_ms` | 20 in-range saccades | all 6 |
| `sacc_main_seq_intercept_task` | Within-task duration at the task-median amplitude. | Intercept of the same fit at `amplitude = a0` | ms | `event_type`, `amplitude_deg`, `duration_ms` | 20 in-range saccades | all 6 |

### 4.17 Saccade dynamics

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `sacc_dur_trend_rho` | Whether saccade durations drift over the task. | `spearmanr(duration_ms, 1..m)` in task order | rho | `event_type`, `duration_ms`, `start_ms` | 10 saccades, non-constant | all 6 |
| `sacc_amp_autocorr_lag1` | Persistence of saccade size from one saccade to the next. | `spearmanr(amplitude_k, amplitude_{k+1})` | rho | `event_type`, `amplitude_deg`, `start_ms` | 20 saccades (19 pairs) | all 6 |
| `sacc_amp_sample_entropy` | Regularity of the saccade-amplitude sequence. | SampEn(m=2, r=0.2 SD) | nats (SampEn) | `event_type`, `amplitude_deg`, `start_ms` | 20 saccades | all 6 |
| `sacc_turning_entropy` | Disorder of the turning-angle sequence. | `H / log2(6)` with 30-deg bins over `[0,180]` | ratio (normalised entropy) | ADCS endpoints + `start_ms` | 9 valid angles | all 6 |
| `sacc_dur_entropy` | Disorder of saccade durations. | `H / log2(B)` with 10 ms bins | ratio (normalised entropy) | `event_type`, `duration_ms` | 10 saccades, 2 bins | all 6 |
| `sacc_vel_entropy` | Disorder of per-saccade velocities. | `H / log2(B)` with 50 deg/s bins | ratio (normalised entropy) | `amplitude_deg`, `duration_ms` | 10 eligible saccades, 2 bins | all 6 |
| `sacc_amp_trend_rho` | Whether saccades shrink or grow over the task. | `spearmanr(amplitude_deg, 1..m)` | rho | `event_type`, `amplitude_deg`, `start_ms` | 10 saccades, non-constant | all 6 |

### 4.18 Scanpath geometry and recurrence

Unless stated otherwise, inputs are `event_type`, `fix_x_mcs`, `fix_y_mcs`,
`start_ms`. The recurrence families additionally need the ADCS endpoints and
`amplitude_deg` to estimate the within-session px-per-degree scale
(`start/end_gaze_point_x/y_adcs_px`, `amplitude_deg`).

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `scanpath_directness` | Net progress from first to last fixation relative to path length. | `dist(F_1,F_n) / sum(dist)` | ratio | coordinates | 9 transitions | all 6 |
| `gaze_dispersion_rms` | Two-dimensional spread of fixations around their centroid. | `sqrt(mean((x-mx)^2 + (y-my)^2)) / diag`, population mean | fraction of media diagonal | coordinates | 10 fixations | all 6 |
| `gaze_dispersion_cv` | Stability of dispersion over 10-fixation windows. | `sd(window RMS)/mean(window RMS)`, incomplete last window dropped | ratio | coordinates | 20 fixations | all 6 |
| `fixation_centroid_x` | Horizontal centre of gaze. | `mean(x) / media_w` | fraction of media width | coordinates | 10 fixations | all 6 |
| `fixation_ellipse_eccentricity` | Elongation of the 2D fixation distribution. | `sqrt(1 - lmin/lmax)` from the standardised covariance | ratio | coordinates | 20 fixations | all 6 |
| `fixation_ellipse_orientation` | Orientation of the main axis of fixation spread. | `0.5*atan2(2cov_xy, var_x-var_y)` mod 180 | deg | coordinates | 20 fixations | all 6 |
| `fixation_gini_occupied` | Inequality of fixation counts across occupied grid cells. | Gini over occupied line x 8 cells (section 3.4) | Gini coefficient | coordinates | 20 fixations | all 6 |
| `scanpath_recurrence_rate` | How often gaze returns to a previously fixated location. | `count(k>=3 with min_{j<=k-2} dist(F_j,F_k) <= r) / (n-2)`, `r = px_per_deg` | proportion | coordinates + ADCS endpoints | 10 fixations, finite px/deg | all 6 |
| `scanpath_recurrence_lag` | Mean lag of recurrent returns. | `mean(k-j)` over recurrent pairs `(j,k)` | fixations (lag) | coordinates + ADCS endpoints | 10 fixations, 1 pair | all 6 |
| `scanpath_determinism` | RQA determinism (regularity of the recurrence plot). | Share of upper-triangle recurrent points on diagonal runs of length >=2 | proportion | coordinates + ADCS endpoints | 20 fixations, 10 recurrent points | all 6 |
| `scanpath_laminarity` | RQA laminarity (stationary episodes). | Share of upper-triangle recurrent points on vertical runs of length >=2 | proportion | coordinates + ADCS endpoints | 20 fixations, 10 recurrent points | all 6 |
| `scanpath_sample_entropy` | Regularity of the 2D fixation-position series. | `mean(SampEn(x), SampEn(y))`, m=2, r=0.2 SD | nats (SampEn) | coordinates | 30 fixations | all 6 |
| `scanpath_dfa_alpha` | Long-range correlation of scanpath step lengths. | DFA alpha of `dist(F_k,F_{k+1}) / diag` | scaling exponent | coordinates | 50 steps | all 6 |
| `scanpath_position_autocorr` | Persistence of gaze position across consecutive fixations. | `mean(spearmanr(x_k,x_{k+1}), spearmanr(y_k,y_{k+1}))` | rho | coordinates | 20 fixations | all 6 |
| `scanpath_max_distance` | Maximum excursion from the first fixation. | `max(dist(F_k,F_1)) / diag` | fraction of media diagonal | coordinates | 10 fixations | all 6 |
| `scanpath_vertical_drift` | Vertical drift of gaze over the task. | OLS slope of `y` on fixation order, divided by `media_h` | media height per fixation | coordinates | 10 fixations | all 6 |
| `scanpath_acceleration` | Change in transition speed along the scanpath. | Mean `abs(speed_{k+1}-speed_k)/(t_{k+1}-t_k)` for gaps `>=5` ms | media diagonal/s^2 | coordinates + `start_ms`, `duration_ms` | 9 positive-gap transitions, 8 speed pairs | all 6 |
| `scanpath_entropy_rate` | Predictability of the next movement direction given the current direction. | Normalised conditional entropy of consecutive 45-deg sector pairs | ratio (normalised entropy) | coordinates | 9 valid pairs, 5 distinct sector-pairs | all 6 |

### 4.19 AOI and polar position

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `aoi_visit_frequency_entropy` | Unevenness of visit frequency across line x 8 cells. | `H / log2(min(V, n_lines*8))` over the visit sequence | ratio (normalised entropy) | coordinates + `start_ms` | 10 fixations, 2 visits | all 6 |
| `aoi_transition_diagonality` | Tendency to stay in the same AOI. | `count(same-cell pairs) / count(all pairs)` | proportion | coordinates + `start_ms` | 9 transitions | all 6 |
| `aoi_visit_duration_mean` | Dwell time per AOI visit. | Mean `sum(duration_ms)` per visit | ms | coordinates + `start_ms`, `duration_ms` | 10 fixations, 1 visit | all 6 |
| `central_bias_index` | Concentration of fixations in the central half rectangle. | Share with `media_w/4 <= x < 3media_w/4` and `media_h/4 <= y < 3media_h/4` | proportion | coordinates | 10 fixations | all 6 |
| `fixation_eccentricity_cv` | Variability of fixation distance from the stimulus centre. | `sd(e)/mean(e)`, `e = dist(fixation, centre)/diag` | ratio | coordinates | 10 fixations | all 6 |
| `fixation_quadrant_transition_rate` | Quadrant changes per minute. | `count(quadrant changes) / (task_duration_s/60)` | transitions/min | coordinates + `start_ms`, `end_ms` | 9 transitions, positive duration | reading |
| `gaze_angle_circular_mean` | Mean polar angle of fixations around the media centre. | Circular mean of `atan2(y-media_h/2, x-media_w/2)` | deg | coordinates | 10 fixations | all 6 |
| `gaze_angle_circular_sd` | Directional dispersion of fixations around the centre. | `sqrt(-2 ln R)` in degrees | deg | coordinates | 10 fixations | all 6 |

### 4.20 KD row structure

These families use the robust row visits of section 3.8 and apply to the four KD
tasks. Inputs are `event_type`, `fix_x_mcs`, `fix_y_mcs`, `start_ms`,
`duration_ms`.

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `kd_row_dwell_cv` | Variability of total time spent per row. | `sd(dwell_row)/mean(dwell_row)`, `dwell = sum(duration_ms)` | ratio | robust visits | 10 fixations, 3 rows | KD |
| `kd_row_dwell_trend` | Whether rows slow down toward the end of the card. | `spearmanr(row_idx, dwell_row)` | rho | robust visits | 10 fixations, 3 rows | KD |
| `kd_row_transition_mean` | Next-row gap time. | `mean(g)` for `row_{k+1} = row_k + 1`, `g = start_{k+1} - (start_k + duration_k) > 0` | ms | robust visits | 2 next-row transitions | KD |
| `kd_row_transition_cv` | Variability of next-row gap times. | `sd(g)/mean(g)` over the same gaps | ratio | robust visits | 3 next-row transitions | KD |
| `kd_row_regression_count` | Returns to a previously read row. | `count(row_{k+1} < row_k and abs(dy) > 0.5*line_spacing)` | count | robust visits | 9 transitions | KD |
| `kd_unvisited_rows` | Rows with no valid-coordinate fixation. | `count(row indices with zero fixations)` | rows | robust visits | 1 fixation | KD |
| `kd_row_visit_frequency_entropy` | Unevenness of row visit frequency. | `H / log2(min(V, n_rows))` over the visit sequence | ratio (normalised entropy) | robust visits | 10 fixations, 2 visits | KD |
| `kd_column_progression_slope` | Horizontal progression within a row. | Mean OLS slope of `x` on within-visit order, for visits with >=3 fixations | px/fixation | robust visits | 2 visits | KD |
| `kd_horizontal_scan_speed` | Horizontal scanning speed along a row. | Mean `(abs(dx)/W_text)/(g/1000)` for same-row gaps `>=5` ms | text widths/s | robust visits | 9 same-row pairs | KD |
| `kd_row_landing_x` | Where gaze lands at the start of each row. | Mean `(x-text_left)/W_text` of the first fixation of each row's first visit | fraction of text width | robust visits | 2 rows | KD |

### 4.21 Blink and track-loss proxies

A blink-like gap is 75-500 ms; a long loss is `> 500 ms` (section 3.6).

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `blink_dur_cv` | Variability of blink-like gap duration. | `sd(gap)/mean(gap)` over 75-500 ms gaps | ratio | `trial_id`, `start_ms`, `end_ms` | 3 blink gaps | reading |
| `blink_interval_cv` | Regularity of blinking. | `sd(interval)/mean(interval)`, interval between consecutive blink gap starts | ratio | `trial_id`, `start_ms`, `end_ms` | 4 blink gaps | reading |
| `blink_rate_trend` | Whether blinking increases or decreases over the task. | `spearmanr(bin index, blink rate)` over 4 equal-duration bins | rho | `trial_id`, `start_ms`, `end_ms` | 3 blink gaps, 4 bins | reading |
| `blink_burst_rate` | Clustering of blinks. | `count(consecutive blink gaps < 2000 ms apart) / task minutes` | bursts/min | `trial_id`, `start_ms`, `end_ms` | 3 blink gaps | reading |
| `long_loss_dur_mean` | Mean duration of long track-loss episodes. | `mean(gap)` over gaps `> 500 ms` | ms | `trial_id`, `start_ms`, `end_ms` | 1 long gap | `lukeminen_1` |
| `long_loss_rate` | Long track-loss episodes per minute. | `count(gaps > 500 ms) / task minutes` | episodes/min | `trial_id`, `start_ms`, `end_ms` | 2 events, positive duration | all 6 |
| `post_blink_fix_dur` | Duration of the first fixation after a blink-like gap. | Mean `duration_ms` over distinct qualifying following fixations | ms | `trial_id`, `event_type`, `start_ms`, `end_ms`, `duration_ms` | 3 fixations | reading |

### 4.22 Data quality

| Family | Definition | Formula | Unit | Inputs | Min events | Tasks |
|---|---|---|---|---|---|---|
| `fixation_floor_prop` | Share of fixations at the I-VT duration floor (60-80 ms). | `count(60 <= duration_ms <= 80) / count(non-NaN duration)` | proportion | `event_type`, `duration_ms` | 10 fixations | all 6 |
| `view_dist_slope` | Drift of viewing distance over the task. | OLS slope of per-event mean valid eye z on `(start_ms-t0)/1000` | mm/s | `start_eye_pos_*_z_adcs_mm`, `start_validity_left/right`, `start_ms` | 10 valid events | all 6 |

## 5. Common (session-level) features

The 21 common features pool data across the six tasks as stated in their
formulas. They do not emit a task suffix. Unless stated otherwise, **gap inputs**
are `trial_id`, `start_ms`, `end_ms` and **pupil inputs** are the eight pupil and
validity columns listed in section 4.6. `total_task_time_ms` is the sum of
`t1 - t0` over the six tasks that have at least one event.

| Feature | Definition | Formula | Unit | Inputs | Min events |
|---|---|---|---|---|---|
| `blink_rate_pm` | Blink-like gaps per minute of task time. | `count(75 <= gap <= 500) / (total_task_time_ms/60000)` | per min | gap inputs | 1 gap-eligible task |
| `blink_dur_mean` | Mean duration of blink-like gaps. | `mean(gap)` over 75-500 ms gaps | ms | gap inputs | 3 blink gaps |
| `long_loss_frac` | Share of task time in long track loss. | `sum(gap_ms for gaps > 500) / total_task_time_ms` | proportion of task time | gap inputs | 1 gap-eligible task |
| `pupil_median_mm` | Person's session-level pupil median. | `session_pupil_median` | mm | pupil inputs | 10 fixations |
| `pupil_asym_mm` | Median inter-eye pupil difference. | `median(abs(pupil_L - pupil_R))` over fixations with both eyes | mm | pupil inputs | 10 fixations |
| `pupil_fix_change_mm` | Median within-fixation pupil change. | Median over fixations of mean `abs(end_pupil - start_pupil)` over eyes valid at both samples | mm | pupil inputs | 10 fixations |
| `monocular_frac` | Share of events tracked with exactly one eye. | `count(exactly one of the two flags true) / count(both flags non-NaN)` | proportion | `pupil_left_valid`, `pupil_right_valid` | 1 event |
| `oob_frac` | Share of events flagged out of bounds. | `count(xy_out_of_bounds true) / count(non-NaN flag)` | proportion | `xy_out_of_bounds` | 1 event |
| `view_dist_mm` | Median viewing distance. | Median over events of mean valid eye z | mm | `start_eye_pos_left/right_z_adcs_mm`, `start_validity_left/right` | 1 valid event |
| `view_dist_iqr_mm` | Interquartile range of viewing distance. | `q75 - q25` of the per-event values used by `view_dist_mm` | mm | same as `view_dist_mm` | 10 valid events |
| `main_seq_slope` | Pooled duration-amplitude main-sequence slope. | OLS slope of `duration_ms` on `amplitude_deg` for 1-20 deg saccades, six tasks pooled | ms/deg | `event_type`, `amplitude_deg`, `duration_ms` | 30 in-range saccades |
| `main_seq_intercept` | Duration at zero amplitude from the pooled fit. | OLS intercept of the same fit | ms | `event_type`, `amplitude_deg`, `duration_ms` | 30 in-range saccades |
| `vel_large_median` | Median velocity of large saccades (peak-velocity proxy). | `median(amplitude/(duration/1000))` for `amplitude >= 5` | deg/s | `event_type`, `amplitude_deg`, `duration_ms` | 10 such saccades |
| `single_sample_sacc_frac` | Share of one-sample saccades. | `count(duration_ms < 5) / count(saccades)` | proportion | `event_type`, `duration_ms` | 10 saccades |
| `fix_dur_lag1` | Serial dependence of fixation duration at lag 1. | `spearmanr(duration_k, duration_{k+1})`, within-task pairs pooled over six tasks | rho | `event_type`, `duration_ms`, `start_ms` | 50 pairs |
| `fix_amp_coupling` | Coupling between incoming saccade size and following fixation duration. | `spearmanr(saccadic_amplitude, duration_ms)` over all fixations except each task's first | rho | `event_type`, `saccadic_amplitude`, `duration_ms`, `start_ms` | 50 fixations |
| `binoc_disp_mm` | Median horizontal disagreement between the two eyes' gaze points. | `median(abs(left_x_mm - right_x_mm))` over fixations with both eyes valid | mm | `event_type`, `start_gaze_point_left/right_x_adcs_mm`, `start_validity_left/right` | 10 fixations |
| `total_duration_s` | Sum of the six task durations. | `sum(task_duration_s__<task>)` | s | the six `task_duration_s` columns | all six non-NaN |
| `total_fixation_count` | Sum of the six task fixation counts. | `sum(fix_count__<task>)` | count | the six `fix_count` columns | all six non-NaN |
| `blink_rate_kd_vs_reading_diff` | Task-dependent blink modulation (KD minus reading). | `rate_KD - rate_read`, each rate = blink gaps / group minutes | blinks/min | gap inputs | 3 blink gaps in each group |
| `kd_card_movement_similarity` | Similarity of movement direction and path length between paired KD cards. | Mean over the six card pairs of `mean(direction, length)`; `direction = (mean cos(angle difference)+1)/2`; `length = 1 - abs(L_a-L_b)/max(L_a,L_b)`; any invalid pair -> NaN | similarity in [0,1] | `trial_id`, `event_type`, `fix_x_mcs`, `fix_y_mcs`, `start_ms`, `start_media_width`, `start_media_height` | 10 eligible fixations per card, all six pairs valid |

`total_duration_s` and `total_fixation_count` are deterministic sums of task
columns and propagate NaN: if any of the six task values is NaN, the total is
NaN. `kd_card_movement_similarity` requires at least 10 eligible fixations on
each card; the paths are resampled to the shorter card's fixation count along
cumulative arc length before comparison.
## Appendix A. Full 970-column index

The lists below are in output order (`feature_defs` order: task families in YAML order, each with its applicable tasks in task order).

### A.1 `KD_demo` (156 columns)

```text
task_duration_s__KD_demo, fix_count__KD_demo, fix_dur_mean__KD_demo, fix_dur_cv__KD_demo,
fix_dur_skew__KD_demo, fix_short_prop__KD_demo, fix_long_prop__KD_demo, sacc_amp_mean__KD_demo,
sacc_small_prop__KD_demo, sacc_dur_mean__KD_demo, sacc_dur_cv__KD_demo, sacc_vel_mean__KD_demo,
rs_count__KD_demo, regression_prop__KD_demo, refix_prop__KD_demo, ilr_prop__KD_demo,
prog_amp_px__KD_demo, reg_amp_px__KD_demo, line_dev__KD_demo, rs_landing_x__KD_demo,
rs_launch_x__KD_demo, rs_corrective_prop__KD_demo, rs_landing_fixdur__KD_demo,
fix_per_line_median__KD_demo, scanpath_norm__KD_demo, spatial_entropy__KD_demo,
dir_entropy__KD_demo, revisit_prop__KD_demo, pupil_rel__KD_demo, pupil_cv__KD_demo,
pupil_slope__KD_demo, saccade_count__KD_demo, fixation_onset_latency_ms__KD_demo,
fixation_first_duration_ms__KD_demo, fixation_last_duration_ms__KD_demo,
fixation_x_iqr_norm__KD_demo, fixation_centroid_distance_from_center_frac_diag__KD_demo,
fixation_grid_occupancy_ratio__KD_demo, fixation_xy_correlation__KD_demo,
pre_fixation_saccade_amplitude_p10_deg__KD_demo, pre_fixation_saccade_amplitude_p90_deg__KD_demo,
pre_fixation_saccade_amplitude_trend_rho__KD_demo, fixation_transition_amplitude_median_px__KD_demo,
fixation_transition_amplitude_p90_px__KD_demo, fixation_transition_amplitude_p10_px__KD_demo,
fixation_transition_dx_sd_px__KD_demo, fixation_transition_amplitude_trend_rho__KD_demo,
fixation_transition_dy_mean_px__KD_demo, fixation_transition_speed_mean_px_s__KD_demo,
fixation_grid_transition_conditional_entropy_bits__KD_demo, scanpath_path_area_norm__KD_demo,
pupil_skewness__KD_demo, pupil_fixation_minus_saccade_mm__KD_demo, fixation_duration_min__KD_demo,
fixation_y_span__KD_demo, fixation_count_top_half__KD_demo, fixation_count_left_half__KD_demo,
fixation_count_right_half__KD_demo, std_fixation_gap__KD_demo, fixation_nn_mean_distance__KD_demo,
saccade_amplitude_median__KD_demo, large_saccade_proportion__KD_demo,
saccade_amplitude_total_per_min__KD_demo, fixation_to_saccade_time_ratio__KD_demo,
gaze_path_length__KD_demo, gaze_point_std_x__KD_demo, gaze_cog_shift_x__KD_demo,
gaze_centroid_y__KD_demo, gaze_quadrant_prop_bottom_left__KD_demo, fixation_point_mean_y__KD_demo,
fixation_aspect_ratio__KD_demo, saccade_time_proportion__KD_demo,
kd_downward_line_vertical_displacement_mean_norm__KD_demo,
kd_upward_line_vertical_displacement_mean_norm__KD_demo, kd_quadrant_transition_count__KD_demo,
kd_quadrant_duration_std__KD_demo, fix_dur_kurtosis__KD_demo, fix_dur_entropy__KD_demo,
fix_dur_trend_rho__KD_demo, fix_dur_first_last_ratio__KD_demo, fix_dur_lag2_rho__KD_demo,
fix_dur_sample_entropy__KD_demo, fix_dur_dfa_alpha__KD_demo, fix_dur_permutation_entropy__KD_demo,
fix_dur_alternation_rate__KD_demo, sacc_amp_entropy__KD_demo, sacc_amp_cv__KD_demo,
sacc_dur_skew__KD_demo, sacc_vel_cv__KD_demo, sacc_vel_p90__KD_demo,
sacc_main_seq_residual_sd__KD_demo, sacc_direction_circular_sd__KD_demo,
sacc_leftward_prop__KD_demo, sacc_horizontal_amp_mean__KD_demo, sacc_vertical_amp_mean__KD_demo,
sacc_direction_reversal_rate__KD_demo, sacc_dur_kurtosis__KD_demo, sacc_dur_p90__KD_demo,
sacc_amp_asymmetry_lr__KD_demo, sacc_main_seq_slope_task__KD_demo,
sacc_main_seq_intercept_task__KD_demo, sacc_dur_trend_rho__KD_demo, sacc_amp_autocorr_lag1__KD_demo,
sacc_amp_sample_entropy__KD_demo, sacc_turning_entropy__KD_demo, sacc_dur_entropy__KD_demo,
sacc_vel_entropy__KD_demo, sacc_amp_trend_rho__KD_demo, scanpath_directness__KD_demo,
gaze_dispersion_rms__KD_demo, gaze_dispersion_cv__KD_demo, fixation_centroid_x__KD_demo,
fixation_ellipse_eccentricity__KD_demo, fixation_ellipse_orientation__KD_demo,
fixation_gini_occupied__KD_demo, scanpath_recurrence_rate__KD_demo,
scanpath_recurrence_lag__KD_demo, scanpath_determinism__KD_demo, scanpath_laminarity__KD_demo,
scanpath_sample_entropy__KD_demo, scanpath_dfa_alpha__KD_demo, scanpath_position_autocorr__KD_demo,
scanpath_max_distance__KD_demo, scanpath_vertical_drift__KD_demo, scanpath_acceleration__KD_demo,
scanpath_entropy_rate__KD_demo, aoi_visit_frequency_entropy__KD_demo,
aoi_transition_diagonality__KD_demo, aoi_visit_duration_mean__KD_demo, central_bias_index__KD_demo,
fixation_eccentricity_cv__KD_demo, gaze_angle_circular_mean__KD_demo,
gaze_angle_circular_sd__KD_demo, kd_row_dwell_cv__KD_demo, kd_row_dwell_trend__KD_demo,
kd_row_transition_mean__KD_demo, kd_row_transition_cv__KD_demo, kd_row_regression_count__KD_demo,
kd_unvisited_rows__KD_demo, kd_row_visit_frequency_entropy__KD_demo,
kd_column_progression_slope__KD_demo, kd_horizontal_scan_speed__KD_demo, kd_row_landing_x__KD_demo,
pupil_kurtosis__KD_demo, pupil_entropy__KD_demo, pupil_p90__KD_demo, pupil_initial__KD_demo,
pupil_final__KD_demo, pupil_cv_saccade__KD_demo, pupil_change_saccade__KD_demo,
pupil_asym_cv__KD_demo, pupil_dilation_rate__KD_demo, pupil_constriction_rate__KD_demo,
long_loss_rate__KD_demo, fixation_floor_prop__KD_demo, view_dist_slope__KD_demo
```

### A.2 `KD_1` (156 columns)

```text
task_duration_s__KD_1, fix_count__KD_1, fix_dur_mean__KD_1, fix_dur_cv__KD_1, fix_dur_skew__KD_1,
fix_short_prop__KD_1, fix_long_prop__KD_1, sacc_amp_mean__KD_1, sacc_small_prop__KD_1,
sacc_dur_mean__KD_1, sacc_dur_cv__KD_1, sacc_vel_mean__KD_1, rs_count__KD_1, regression_prop__KD_1,
refix_prop__KD_1, ilr_prop__KD_1, prog_amp_px__KD_1, reg_amp_px__KD_1, line_dev__KD_1,
rs_landing_x__KD_1, rs_launch_x__KD_1, rs_corrective_prop__KD_1, rs_landing_fixdur__KD_1,
fix_per_line_median__KD_1, scanpath_norm__KD_1, spatial_entropy__KD_1, dir_entropy__KD_1,
revisit_prop__KD_1, pupil_rel__KD_1, pupil_cv__KD_1, pupil_slope__KD_1, saccade_count__KD_1,
fixation_onset_latency_ms__KD_1, fixation_first_duration_ms__KD_1, fixation_last_duration_ms__KD_1,
fixation_x_iqr_norm__KD_1, fixation_centroid_distance_from_center_frac_diag__KD_1,
fixation_grid_occupancy_ratio__KD_1, fixation_xy_correlation__KD_1,
pre_fixation_saccade_amplitude_p10_deg__KD_1, pre_fixation_saccade_amplitude_p90_deg__KD_1,
pre_fixation_saccade_amplitude_trend_rho__KD_1, fixation_transition_amplitude_median_px__KD_1,
fixation_transition_amplitude_p90_px__KD_1, fixation_transition_amplitude_p10_px__KD_1,
fixation_transition_dx_sd_px__KD_1, fixation_transition_amplitude_trend_rho__KD_1,
fixation_transition_dy_mean_px__KD_1, fixation_transition_speed_mean_px_s__KD_1,
fixation_grid_transition_conditional_entropy_bits__KD_1, scanpath_path_area_norm__KD_1,
pupil_skewness__KD_1, pupil_fixation_minus_saccade_mm__KD_1, fixation_duration_min__KD_1,
fixation_y_span__KD_1, fixation_count_top_half__KD_1, fixation_count_left_half__KD_1,
fixation_count_right_half__KD_1, std_fixation_gap__KD_1, fixation_nn_mean_distance__KD_1,
saccade_amplitude_median__KD_1, large_saccade_proportion__KD_1,
saccade_amplitude_total_per_min__KD_1, fixation_to_saccade_time_ratio__KD_1, gaze_path_length__KD_1,
gaze_point_std_x__KD_1, gaze_cog_shift_x__KD_1, gaze_centroid_y__KD_1,
gaze_quadrant_prop_bottom_left__KD_1, fixation_point_mean_y__KD_1, fixation_aspect_ratio__KD_1,
saccade_time_proportion__KD_1, kd_downward_line_vertical_displacement_mean_norm__KD_1,
kd_upward_line_vertical_displacement_mean_norm__KD_1, kd_quadrant_transition_count__KD_1,
kd_quadrant_duration_std__KD_1, fix_dur_kurtosis__KD_1, fix_dur_entropy__KD_1,
fix_dur_trend_rho__KD_1, fix_dur_first_last_ratio__KD_1, fix_dur_lag2_rho__KD_1,
fix_dur_sample_entropy__KD_1, fix_dur_dfa_alpha__KD_1, fix_dur_permutation_entropy__KD_1,
fix_dur_alternation_rate__KD_1, sacc_amp_entropy__KD_1, sacc_amp_cv__KD_1, sacc_dur_skew__KD_1,
sacc_vel_cv__KD_1, sacc_vel_p90__KD_1, sacc_main_seq_residual_sd__KD_1,
sacc_direction_circular_sd__KD_1, sacc_leftward_prop__KD_1, sacc_horizontal_amp_mean__KD_1,
sacc_vertical_amp_mean__KD_1, sacc_direction_reversal_rate__KD_1, sacc_dur_kurtosis__KD_1,
sacc_dur_p90__KD_1, sacc_amp_asymmetry_lr__KD_1, sacc_main_seq_slope_task__KD_1,
sacc_main_seq_intercept_task__KD_1, sacc_dur_trend_rho__KD_1, sacc_amp_autocorr_lag1__KD_1,
sacc_amp_sample_entropy__KD_1, sacc_turning_entropy__KD_1, sacc_dur_entropy__KD_1,
sacc_vel_entropy__KD_1, sacc_amp_trend_rho__KD_1, scanpath_directness__KD_1,
gaze_dispersion_rms__KD_1, gaze_dispersion_cv__KD_1, fixation_centroid_x__KD_1,
fixation_ellipse_eccentricity__KD_1, fixation_ellipse_orientation__KD_1,
fixation_gini_occupied__KD_1, scanpath_recurrence_rate__KD_1, scanpath_recurrence_lag__KD_1,
scanpath_determinism__KD_1, scanpath_laminarity__KD_1, scanpath_sample_entropy__KD_1,
scanpath_dfa_alpha__KD_1, scanpath_position_autocorr__KD_1, scanpath_max_distance__KD_1,
scanpath_vertical_drift__KD_1, scanpath_acceleration__KD_1, scanpath_entropy_rate__KD_1,
aoi_visit_frequency_entropy__KD_1, aoi_transition_diagonality__KD_1, aoi_visit_duration_mean__KD_1,
central_bias_index__KD_1, fixation_eccentricity_cv__KD_1, gaze_angle_circular_mean__KD_1,
gaze_angle_circular_sd__KD_1, kd_row_dwell_cv__KD_1, kd_row_dwell_trend__KD_1,
kd_row_transition_mean__KD_1, kd_row_transition_cv__KD_1, kd_row_regression_count__KD_1,
kd_unvisited_rows__KD_1, kd_row_visit_frequency_entropy__KD_1, kd_column_progression_slope__KD_1,
kd_horizontal_scan_speed__KD_1, kd_row_landing_x__KD_1, pupil_kurtosis__KD_1, pupil_entropy__KD_1,
pupil_p90__KD_1, pupil_initial__KD_1, pupil_final__KD_1, pupil_cv_saccade__KD_1,
pupil_change_saccade__KD_1, pupil_asym_cv__KD_1, pupil_dilation_rate__KD_1,
pupil_constriction_rate__KD_1, long_loss_rate__KD_1, fixation_floor_prop__KD_1,
view_dist_slope__KD_1
```

### A.3 `KD_2` (156 columns)

```text
task_duration_s__KD_2, fix_count__KD_2, fix_dur_mean__KD_2, fix_dur_cv__KD_2, fix_dur_skew__KD_2,
fix_short_prop__KD_2, fix_long_prop__KD_2, sacc_amp_mean__KD_2, sacc_small_prop__KD_2,
sacc_dur_mean__KD_2, sacc_dur_cv__KD_2, sacc_vel_mean__KD_2, rs_count__KD_2, regression_prop__KD_2,
refix_prop__KD_2, ilr_prop__KD_2, prog_amp_px__KD_2, reg_amp_px__KD_2, line_dev__KD_2,
rs_landing_x__KD_2, rs_launch_x__KD_2, rs_corrective_prop__KD_2, rs_landing_fixdur__KD_2,
fix_per_line_median__KD_2, scanpath_norm__KD_2, spatial_entropy__KD_2, dir_entropy__KD_2,
revisit_prop__KD_2, pupil_rel__KD_2, pupil_cv__KD_2, pupil_slope__KD_2, saccade_count__KD_2,
fixation_onset_latency_ms__KD_2, fixation_first_duration_ms__KD_2, fixation_last_duration_ms__KD_2,
fixation_x_iqr_norm__KD_2, fixation_centroid_distance_from_center_frac_diag__KD_2,
fixation_grid_occupancy_ratio__KD_2, fixation_xy_correlation__KD_2,
pre_fixation_saccade_amplitude_p10_deg__KD_2, pre_fixation_saccade_amplitude_p90_deg__KD_2,
pre_fixation_saccade_amplitude_trend_rho__KD_2, fixation_transition_amplitude_median_px__KD_2,
fixation_transition_amplitude_p90_px__KD_2, fixation_transition_amplitude_p10_px__KD_2,
fixation_transition_dx_sd_px__KD_2, fixation_transition_amplitude_trend_rho__KD_2,
fixation_transition_dy_mean_px__KD_2, fixation_transition_speed_mean_px_s__KD_2,
fixation_grid_transition_conditional_entropy_bits__KD_2, scanpath_path_area_norm__KD_2,
pupil_skewness__KD_2, pupil_fixation_minus_saccade_mm__KD_2, fixation_duration_min__KD_2,
fixation_y_span__KD_2, fixation_count_top_half__KD_2, fixation_count_left_half__KD_2,
fixation_count_right_half__KD_2, std_fixation_gap__KD_2, fixation_nn_mean_distance__KD_2,
saccade_amplitude_median__KD_2, large_saccade_proportion__KD_2,
saccade_amplitude_total_per_min__KD_2, fixation_to_saccade_time_ratio__KD_2, gaze_path_length__KD_2,
gaze_point_std_x__KD_2, gaze_cog_shift_x__KD_2, gaze_centroid_y__KD_2,
gaze_quadrant_prop_bottom_left__KD_2, fixation_point_mean_y__KD_2, fixation_aspect_ratio__KD_2,
saccade_time_proportion__KD_2, kd_downward_line_vertical_displacement_mean_norm__KD_2,
kd_upward_line_vertical_displacement_mean_norm__KD_2, kd_quadrant_transition_count__KD_2,
kd_quadrant_duration_std__KD_2, fix_dur_kurtosis__KD_2, fix_dur_entropy__KD_2,
fix_dur_trend_rho__KD_2, fix_dur_first_last_ratio__KD_2, fix_dur_lag2_rho__KD_2,
fix_dur_sample_entropy__KD_2, fix_dur_dfa_alpha__KD_2, fix_dur_permutation_entropy__KD_2,
fix_dur_alternation_rate__KD_2, sacc_amp_entropy__KD_2, sacc_amp_cv__KD_2, sacc_dur_skew__KD_2,
sacc_vel_cv__KD_2, sacc_vel_p90__KD_2, sacc_main_seq_residual_sd__KD_2,
sacc_direction_circular_sd__KD_2, sacc_leftward_prop__KD_2, sacc_horizontal_amp_mean__KD_2,
sacc_vertical_amp_mean__KD_2, sacc_direction_reversal_rate__KD_2, sacc_dur_kurtosis__KD_2,
sacc_dur_p90__KD_2, sacc_amp_asymmetry_lr__KD_2, sacc_main_seq_slope_task__KD_2,
sacc_main_seq_intercept_task__KD_2, sacc_dur_trend_rho__KD_2, sacc_amp_autocorr_lag1__KD_2,
sacc_amp_sample_entropy__KD_2, sacc_turning_entropy__KD_2, sacc_dur_entropy__KD_2,
sacc_vel_entropy__KD_2, sacc_amp_trend_rho__KD_2, scanpath_directness__KD_2,
gaze_dispersion_rms__KD_2, gaze_dispersion_cv__KD_2, fixation_centroid_x__KD_2,
fixation_ellipse_eccentricity__KD_2, fixation_ellipse_orientation__KD_2,
fixation_gini_occupied__KD_2, scanpath_recurrence_rate__KD_2, scanpath_recurrence_lag__KD_2,
scanpath_determinism__KD_2, scanpath_laminarity__KD_2, scanpath_sample_entropy__KD_2,
scanpath_dfa_alpha__KD_2, scanpath_position_autocorr__KD_2, scanpath_max_distance__KD_2,
scanpath_vertical_drift__KD_2, scanpath_acceleration__KD_2, scanpath_entropy_rate__KD_2,
aoi_visit_frequency_entropy__KD_2, aoi_transition_diagonality__KD_2, aoi_visit_duration_mean__KD_2,
central_bias_index__KD_2, fixation_eccentricity_cv__KD_2, gaze_angle_circular_mean__KD_2,
gaze_angle_circular_sd__KD_2, kd_row_dwell_cv__KD_2, kd_row_dwell_trend__KD_2,
kd_row_transition_mean__KD_2, kd_row_transition_cv__KD_2, kd_row_regression_count__KD_2,
kd_unvisited_rows__KD_2, kd_row_visit_frequency_entropy__KD_2, kd_column_progression_slope__KD_2,
kd_horizontal_scan_speed__KD_2, kd_row_landing_x__KD_2, pupil_kurtosis__KD_2, pupil_entropy__KD_2,
pupil_p90__KD_2, pupil_initial__KD_2, pupil_final__KD_2, pupil_cv_saccade__KD_2,
pupil_change_saccade__KD_2, pupil_asym_cv__KD_2, pupil_dilation_rate__KD_2,
pupil_constriction_rate__KD_2, long_loss_rate__KD_2, fixation_floor_prop__KD_2,
view_dist_slope__KD_2
```

### A.4 `KD_3` (156 columns)

```text
task_duration_s__KD_3, fix_count__KD_3, fix_dur_mean__KD_3, fix_dur_cv__KD_3, fix_dur_skew__KD_3,
fix_short_prop__KD_3, fix_long_prop__KD_3, sacc_amp_mean__KD_3, sacc_small_prop__KD_3,
sacc_dur_mean__KD_3, sacc_dur_cv__KD_3, sacc_vel_mean__KD_3, rs_count__KD_3, regression_prop__KD_3,
refix_prop__KD_3, ilr_prop__KD_3, prog_amp_px__KD_3, reg_amp_px__KD_3, line_dev__KD_3,
rs_landing_x__KD_3, rs_launch_x__KD_3, rs_corrective_prop__KD_3, rs_landing_fixdur__KD_3,
fix_per_line_median__KD_3, scanpath_norm__KD_3, spatial_entropy__KD_3, dir_entropy__KD_3,
revisit_prop__KD_3, pupil_rel__KD_3, pupil_cv__KD_3, pupil_slope__KD_3, saccade_count__KD_3,
fixation_onset_latency_ms__KD_3, fixation_first_duration_ms__KD_3, fixation_last_duration_ms__KD_3,
fixation_x_iqr_norm__KD_3, fixation_centroid_distance_from_center_frac_diag__KD_3,
fixation_grid_occupancy_ratio__KD_3, fixation_xy_correlation__KD_3,
pre_fixation_saccade_amplitude_p10_deg__KD_3, pre_fixation_saccade_amplitude_p90_deg__KD_3,
pre_fixation_saccade_amplitude_trend_rho__KD_3, fixation_transition_amplitude_median_px__KD_3,
fixation_transition_amplitude_p90_px__KD_3, fixation_transition_amplitude_p10_px__KD_3,
fixation_transition_dx_sd_px__KD_3, fixation_transition_amplitude_trend_rho__KD_3,
fixation_transition_dy_mean_px__KD_3, fixation_transition_speed_mean_px_s__KD_3,
fixation_grid_transition_conditional_entropy_bits__KD_3, scanpath_path_area_norm__KD_3,
pupil_skewness__KD_3, pupil_fixation_minus_saccade_mm__KD_3, fixation_duration_min__KD_3,
fixation_y_span__KD_3, fixation_count_top_half__KD_3, fixation_count_left_half__KD_3,
fixation_count_right_half__KD_3, std_fixation_gap__KD_3, fixation_nn_mean_distance__KD_3,
saccade_amplitude_median__KD_3, large_saccade_proportion__KD_3,
saccade_amplitude_total_per_min__KD_3, fixation_to_saccade_time_ratio__KD_3, gaze_path_length__KD_3,
gaze_point_std_x__KD_3, gaze_cog_shift_x__KD_3, gaze_centroid_y__KD_3,
gaze_quadrant_prop_bottom_left__KD_3, fixation_point_mean_y__KD_3, fixation_aspect_ratio__KD_3,
saccade_time_proportion__KD_3, kd_downward_line_vertical_displacement_mean_norm__KD_3,
kd_upward_line_vertical_displacement_mean_norm__KD_3, kd_quadrant_transition_count__KD_3,
kd_quadrant_duration_std__KD_3, fix_dur_kurtosis__KD_3, fix_dur_entropy__KD_3,
fix_dur_trend_rho__KD_3, fix_dur_first_last_ratio__KD_3, fix_dur_lag2_rho__KD_3,
fix_dur_sample_entropy__KD_3, fix_dur_dfa_alpha__KD_3, fix_dur_permutation_entropy__KD_3,
fix_dur_alternation_rate__KD_3, sacc_amp_entropy__KD_3, sacc_amp_cv__KD_3, sacc_dur_skew__KD_3,
sacc_vel_cv__KD_3, sacc_vel_p90__KD_3, sacc_main_seq_residual_sd__KD_3,
sacc_direction_circular_sd__KD_3, sacc_leftward_prop__KD_3, sacc_horizontal_amp_mean__KD_3,
sacc_vertical_amp_mean__KD_3, sacc_direction_reversal_rate__KD_3, sacc_dur_kurtosis__KD_3,
sacc_dur_p90__KD_3, sacc_amp_asymmetry_lr__KD_3, sacc_main_seq_slope_task__KD_3,
sacc_main_seq_intercept_task__KD_3, sacc_dur_trend_rho__KD_3, sacc_amp_autocorr_lag1__KD_3,
sacc_amp_sample_entropy__KD_3, sacc_turning_entropy__KD_3, sacc_dur_entropy__KD_3,
sacc_vel_entropy__KD_3, sacc_amp_trend_rho__KD_3, scanpath_directness__KD_3,
gaze_dispersion_rms__KD_3, gaze_dispersion_cv__KD_3, fixation_centroid_x__KD_3,
fixation_ellipse_eccentricity__KD_3, fixation_ellipse_orientation__KD_3,
fixation_gini_occupied__KD_3, scanpath_recurrence_rate__KD_3, scanpath_recurrence_lag__KD_3,
scanpath_determinism__KD_3, scanpath_laminarity__KD_3, scanpath_sample_entropy__KD_3,
scanpath_dfa_alpha__KD_3, scanpath_position_autocorr__KD_3, scanpath_max_distance__KD_3,
scanpath_vertical_drift__KD_3, scanpath_acceleration__KD_3, scanpath_entropy_rate__KD_3,
aoi_visit_frequency_entropy__KD_3, aoi_transition_diagonality__KD_3, aoi_visit_duration_mean__KD_3,
central_bias_index__KD_3, fixation_eccentricity_cv__KD_3, gaze_angle_circular_mean__KD_3,
gaze_angle_circular_sd__KD_3, kd_row_dwell_cv__KD_3, kd_row_dwell_trend__KD_3,
kd_row_transition_mean__KD_3, kd_row_transition_cv__KD_3, kd_row_regression_count__KD_3,
kd_unvisited_rows__KD_3, kd_row_visit_frequency_entropy__KD_3, kd_column_progression_slope__KD_3,
kd_horizontal_scan_speed__KD_3, kd_row_landing_x__KD_3, pupil_kurtosis__KD_3, pupil_entropy__KD_3,
pupil_p90__KD_3, pupil_initial__KD_3, pupil_final__KD_3, pupil_cv_saccade__KD_3,
pupil_change_saccade__KD_3, pupil_asym_cv__KD_3, pupil_dilation_rate__KD_3,
pupil_constriction_rate__KD_3, long_loss_rate__KD_3, fixation_floor_prop__KD_3,
view_dist_slope__KD_3
```

### A.5 `lukeminen_harj` (162 columns)

```text
task_duration_s__lukeminen_harj, fix_count__lukeminen_harj, fix_dur_mean__lukeminen_harj,
fix_dur_cv__lukeminen_harj, fix_dur_skew__lukeminen_harj, fix_short_prop__lukeminen_harj,
fix_long_prop__lukeminen_harj, sacc_amp_mean__lukeminen_harj, sacc_small_prop__lukeminen_harj,
sacc_dur_mean__lukeminen_harj, sacc_dur_cv__lukeminen_harj, sacc_vel_mean__lukeminen_harj,
rs_count__lukeminen_harj, regression_prop__lukeminen_harj, refix_prop__lukeminen_harj,
ilr_prop__lukeminen_harj, prog_amp_px__lukeminen_harj, reg_amp_px__lukeminen_harj,
line_dev__lukeminen_harj, rs_landing_x__lukeminen_harj, rs_launch_x__lukeminen_harj,
rs_corrective_prop__lukeminen_harj, rs_landing_fixdur__lukeminen_harj,
fix_per_line_median__lukeminen_harj, scanpath_norm__lukeminen_harj, spatial_entropy__lukeminen_harj,
dir_entropy__lukeminen_harj, revisit_prop__lukeminen_harj, pupil_rel__lukeminen_harj,
pupil_cv__lukeminen_harj, pupil_slope__lukeminen_harj, saccade_count__lukeminen_harj,
fixation_onset_latency_ms__lukeminen_harj, fixation_first_duration_ms__lukeminen_harj,
fixation_last_duration_ms__lukeminen_harj, fixation_x_iqr_norm__lukeminen_harj,
fixation_centroid_distance_from_center_frac_diag__lukeminen_harj,
fixation_grid_occupancy_ratio__lukeminen_harj, fixation_xy_correlation__lukeminen_harj,
pre_fixation_saccade_amplitude_p10_deg__lukeminen_harj,
pre_fixation_saccade_amplitude_p90_deg__lukeminen_harj,
pre_fixation_saccade_amplitude_trend_rho__lukeminen_harj,
fixation_transition_amplitude_median_px__lukeminen_harj,
fixation_transition_amplitude_p90_px__lukeminen_harj,
fixation_transition_amplitude_p10_px__lukeminen_harj, fixation_transition_dx_sd_px__lukeminen_harj,
fixation_transition_amplitude_trend_rho__lukeminen_harj,
fixation_transition_dy_mean_px__lukeminen_harj, fixation_transition_speed_mean_px_s__lukeminen_harj,
fixation_grid_transition_conditional_entropy_bits__lukeminen_harj,
scanpath_path_area_norm__lukeminen_harj, pupil_skewness__lukeminen_harj,
pupil_fixation_minus_saccade_mm__lukeminen_harj, fixation_duration_min__lukeminen_harj,
fixation_y_span__lukeminen_harj, fixation_count_top_half__lukeminen_harj,
fixation_count_left_half__lukeminen_harj, fixation_count_right_half__lukeminen_harj,
std_fixation_gap__lukeminen_harj, fixation_nn_mean_distance__lukeminen_harj,
saccade_amplitude_median__lukeminen_harj, large_saccade_proportion__lukeminen_harj,
saccade_amplitude_total_per_min__lukeminen_harj, fixation_to_saccade_time_ratio__lukeminen_harj,
gaze_path_length__lukeminen_harj, gaze_point_std_x__lukeminen_harj,
gaze_cog_shift_x__lukeminen_harj, gaze_centroid_y__lukeminen_harj,
gaze_quadrant_prop_bottom_left__lukeminen_harj, fixation_point_mean_y__lukeminen_harj,
fixation_aspect_ratio__lukeminen_harj, saccade_time_proportion__lukeminen_harj,
reading_return_sweep_amplitude_mean__lukeminen_harj, fixation_x_progression_slope__lukeminen_harj,
fixation_prop_top_third__lukeminen_harj, fixation_prop_bottom_third__lukeminen_harj,
fix_dur_kurtosis__lukeminen_harj, fix_dur_entropy__lukeminen_harj,
fix_dur_trend_rho__lukeminen_harj, fix_dur_first_last_ratio__lukeminen_harj,
fix_dur_lag2_rho__lukeminen_harj, fix_dur_sample_entropy__lukeminen_harj,
fix_dur_dfa_alpha__lukeminen_harj, fix_dur_permutation_entropy__lukeminen_harj,
fix_dur_alternation_rate__lukeminen_harj, sacc_amp_entropy__lukeminen_harj,
sacc_amp_cv__lukeminen_harj, sacc_dur_skew__lukeminen_harj, sacc_vel_cv__lukeminen_harj,
sacc_vel_p90__lukeminen_harj, sacc_main_seq_residual_sd__lukeminen_harj,
sacc_direction_circular_sd__lukeminen_harj, sacc_leftward_prop__lukeminen_harj,
sacc_horizontal_amp_mean__lukeminen_harj, sacc_vertical_amp_mean__lukeminen_harj,
sacc_direction_reversal_rate__lukeminen_harj, sacc_dur_kurtosis__lukeminen_harj,
sacc_dur_p90__lukeminen_harj, sacc_amp_asymmetry_lr__lukeminen_harj,
sacc_main_seq_slope_task__lukeminen_harj, sacc_main_seq_intercept_task__lukeminen_harj,
sacc_dur_trend_rho__lukeminen_harj, sacc_amp_autocorr_lag1__lukeminen_harj,
sacc_amp_sample_entropy__lukeminen_harj, sacc_turning_entropy__lukeminen_harj,
sacc_dur_entropy__lukeminen_harj, sacc_vel_entropy__lukeminen_harj,
sacc_amp_trend_rho__lukeminen_harj, scanpath_directness__lukeminen_harj,
gaze_dispersion_rms__lukeminen_harj, gaze_dispersion_cv__lukeminen_harj,
fixation_centroid_x__lukeminen_harj, fixation_ellipse_eccentricity__lukeminen_harj,
fixation_ellipse_orientation__lukeminen_harj, fixation_gini_occupied__lukeminen_harj,
scanpath_recurrence_rate__lukeminen_harj, scanpath_recurrence_lag__lukeminen_harj,
scanpath_determinism__lukeminen_harj, scanpath_laminarity__lukeminen_harj,
scanpath_sample_entropy__lukeminen_harj, scanpath_dfa_alpha__lukeminen_harj,
scanpath_position_autocorr__lukeminen_harj, scanpath_max_distance__lukeminen_harj,
scanpath_vertical_drift__lukeminen_harj, scanpath_acceleration__lukeminen_harj,
scanpath_entropy_rate__lukeminen_harj, aoi_visit_frequency_entropy__lukeminen_harj,
aoi_transition_diagonality__lukeminen_harj, aoi_visit_duration_mean__lukeminen_harj,
central_bias_index__lukeminen_harj, fixation_eccentricity_cv__lukeminen_harj,
fixation_quadrant_transition_rate__lukeminen_harj, gaze_angle_circular_mean__lukeminen_harj,
gaze_angle_circular_sd__lukeminen_harj, line_transition_time__lukeminen_harj,
line_initial_fix_count__lukeminen_harj, line_final_fix_count__lukeminen_harj,
line_revisit_rate__lukeminen_harj, first_arrival_fix_prop__lukeminen_harj,
repeat_line_visit_fix_prop__lukeminen_harj, first_arrival_regression_rate__lukeminen_harj,
line_direction_reversal_rate__lukeminen_harj, line_dwell_cv__lukeminen_harj,
line_dwell_trend__lukeminen_harj, pupil_kurtosis__lukeminen_harj, pupil_entropy__lukeminen_harj,
pupil_p90__lukeminen_harj, pupil_initial__lukeminen_harj, pupil_final__lukeminen_harj,
pupil_cv_saccade__lukeminen_harj, pupil_change_saccade__lukeminen_harj,
pupil_asym_cv__lukeminen_harj, pupil_dilation_rate__lukeminen_harj,
pupil_constriction_rate__lukeminen_harj, blink_dur_cv__lukeminen_harj,
blink_interval_cv__lukeminen_harj, blink_rate_trend__lukeminen_harj,
blink_burst_rate__lukeminen_harj, long_loss_rate__lukeminen_harj,
post_blink_fix_dur__lukeminen_harj, fixation_floor_prop__lukeminen_harj,
view_dist_slope__lukeminen_harj
```

### A.6 `lukeminen_1` (163 columns)

```text
task_duration_s__lukeminen_1, fix_count__lukeminen_1, fix_dur_mean__lukeminen_1,
fix_dur_cv__lukeminen_1, fix_dur_skew__lukeminen_1, fix_short_prop__lukeminen_1,
fix_long_prop__lukeminen_1, sacc_amp_mean__lukeminen_1, sacc_small_prop__lukeminen_1,
sacc_dur_mean__lukeminen_1, sacc_dur_cv__lukeminen_1, sacc_vel_mean__lukeminen_1,
rs_count__lukeminen_1, regression_prop__lukeminen_1, refix_prop__lukeminen_1, ilr_prop__lukeminen_1,
prog_amp_px__lukeminen_1, reg_amp_px__lukeminen_1, line_dev__lukeminen_1, rs_landing_x__lukeminen_1,
rs_launch_x__lukeminen_1, rs_corrective_prop__lukeminen_1, rs_landing_fixdur__lukeminen_1,
fix_per_line_median__lukeminen_1, scanpath_norm__lukeminen_1, spatial_entropy__lukeminen_1,
dir_entropy__lukeminen_1, revisit_prop__lukeminen_1, pupil_rel__lukeminen_1, pupil_cv__lukeminen_1,
pupil_slope__lukeminen_1, saccade_count__lukeminen_1, fixation_onset_latency_ms__lukeminen_1,
fixation_first_duration_ms__lukeminen_1, fixation_last_duration_ms__lukeminen_1,
fixation_x_iqr_norm__lukeminen_1, fixation_centroid_distance_from_center_frac_diag__lukeminen_1,
fixation_grid_occupancy_ratio__lukeminen_1, fixation_xy_correlation__lukeminen_1,
pre_fixation_saccade_amplitude_p10_deg__lukeminen_1,
pre_fixation_saccade_amplitude_p90_deg__lukeminen_1,
pre_fixation_saccade_amplitude_trend_rho__lukeminen_1,
fixation_transition_amplitude_median_px__lukeminen_1,
fixation_transition_amplitude_p90_px__lukeminen_1,
fixation_transition_amplitude_p10_px__lukeminen_1, fixation_transition_dx_sd_px__lukeminen_1,
fixation_transition_amplitude_trend_rho__lukeminen_1, fixation_transition_dy_mean_px__lukeminen_1,
fixation_transition_speed_mean_px_s__lukeminen_1,
fixation_grid_transition_conditional_entropy_bits__lukeminen_1,
scanpath_path_area_norm__lukeminen_1, pupil_skewness__lukeminen_1,
pupil_fixation_minus_saccade_mm__lukeminen_1, fixation_duration_min__lukeminen_1,
fixation_y_span__lukeminen_1, fixation_count_top_half__lukeminen_1,
fixation_count_left_half__lukeminen_1, fixation_count_right_half__lukeminen_1,
std_fixation_gap__lukeminen_1, fixation_nn_mean_distance__lukeminen_1,
saccade_amplitude_median__lukeminen_1, large_saccade_proportion__lukeminen_1,
saccade_amplitude_total_per_min__lukeminen_1, fixation_to_saccade_time_ratio__lukeminen_1,
gaze_path_length__lukeminen_1, gaze_point_std_x__lukeminen_1, gaze_cog_shift_x__lukeminen_1,
gaze_centroid_y__lukeminen_1, gaze_quadrant_prop_bottom_left__lukeminen_1,
fixation_point_mean_y__lukeminen_1, fixation_aspect_ratio__lukeminen_1,
saccade_time_proportion__lukeminen_1, reading_return_sweep_amplitude_mean__lukeminen_1,
fixation_x_progression_slope__lukeminen_1, fixation_prop_top_third__lukeminen_1,
fixation_prop_bottom_third__lukeminen_1, fix_dur_kurtosis__lukeminen_1,
fix_dur_entropy__lukeminen_1, fix_dur_trend_rho__lukeminen_1, fix_dur_first_last_ratio__lukeminen_1,
fix_dur_lag2_rho__lukeminen_1, fix_dur_sample_entropy__lukeminen_1, fix_dur_dfa_alpha__lukeminen_1,
fix_dur_permutation_entropy__lukeminen_1, fix_dur_alternation_rate__lukeminen_1,
sacc_amp_entropy__lukeminen_1, sacc_amp_cv__lukeminen_1, sacc_dur_skew__lukeminen_1,
sacc_vel_cv__lukeminen_1, sacc_vel_p90__lukeminen_1, sacc_main_seq_residual_sd__lukeminen_1,
sacc_direction_circular_sd__lukeminen_1, sacc_leftward_prop__lukeminen_1,
sacc_horizontal_amp_mean__lukeminen_1, sacc_vertical_amp_mean__lukeminen_1,
sacc_direction_reversal_rate__lukeminen_1, sacc_dur_kurtosis__lukeminen_1,
sacc_dur_p90__lukeminen_1, sacc_amp_asymmetry_lr__lukeminen_1,
sacc_main_seq_slope_task__lukeminen_1, sacc_main_seq_intercept_task__lukeminen_1,
sacc_dur_trend_rho__lukeminen_1, sacc_amp_autocorr_lag1__lukeminen_1,
sacc_amp_sample_entropy__lukeminen_1, sacc_turning_entropy__lukeminen_1,
sacc_dur_entropy__lukeminen_1, sacc_vel_entropy__lukeminen_1, sacc_amp_trend_rho__lukeminen_1,
scanpath_directness__lukeminen_1, gaze_dispersion_rms__lukeminen_1, gaze_dispersion_cv__lukeminen_1,
fixation_centroid_x__lukeminen_1, fixation_ellipse_eccentricity__lukeminen_1,
fixation_ellipse_orientation__lukeminen_1, fixation_gini_occupied__lukeminen_1,
scanpath_recurrence_rate__lukeminen_1, scanpath_recurrence_lag__lukeminen_1,
scanpath_determinism__lukeminen_1, scanpath_laminarity__lukeminen_1,
scanpath_sample_entropy__lukeminen_1, scanpath_dfa_alpha__lukeminen_1,
scanpath_position_autocorr__lukeminen_1, scanpath_max_distance__lukeminen_1,
scanpath_vertical_drift__lukeminen_1, scanpath_acceleration__lukeminen_1,
scanpath_entropy_rate__lukeminen_1, aoi_visit_frequency_entropy__lukeminen_1,
aoi_transition_diagonality__lukeminen_1, aoi_visit_duration_mean__lukeminen_1,
central_bias_index__lukeminen_1, fixation_eccentricity_cv__lukeminen_1,
fixation_quadrant_transition_rate__lukeminen_1, gaze_angle_circular_mean__lukeminen_1,
gaze_angle_circular_sd__lukeminen_1, line_transition_time__lukeminen_1,
line_initial_fix_count__lukeminen_1, line_final_fix_count__lukeminen_1,
line_revisit_rate__lukeminen_1, first_arrival_fix_prop__lukeminen_1,
repeat_line_visit_fix_prop__lukeminen_1, first_arrival_regression_rate__lukeminen_1,
line_direction_reversal_rate__lukeminen_1, line_dwell_cv__lukeminen_1,
line_dwell_trend__lukeminen_1, pupil_kurtosis__lukeminen_1, pupil_entropy__lukeminen_1,
pupil_p90__lukeminen_1, pupil_initial__lukeminen_1, pupil_final__lukeminen_1,
pupil_cv_saccade__lukeminen_1, pupil_change_saccade__lukeminen_1, pupil_asym_cv__lukeminen_1,
pupil_dilation_rate__lukeminen_1, pupil_constriction_rate__lukeminen_1, blink_dur_cv__lukeminen_1,
blink_interval_cv__lukeminen_1, blink_rate_trend__lukeminen_1, blink_burst_rate__lukeminen_1,
long_loss_dur_mean__lukeminen_1, long_loss_rate__lukeminen_1, post_blink_fix_dur__lukeminen_1,
fixation_floor_prop__lukeminen_1, view_dist_slope__lukeminen_1
```

### A.7 Common (21 columns)

```text
blink_rate_pm, blink_dur_mean, long_loss_frac, pupil_median_mm, pupil_asym_mm, pupil_fix_change_mm,
monocular_frac, oob_frac, view_dist_mm, view_dist_iqr_mm, main_seq_slope, main_seq_intercept,
vel_large_median, single_sample_sacc_frac, fix_dur_lag1, fix_amp_coupling, binoc_disp_mm,
total_duration_s, total_fixation_count, blink_rate_kd_vs_reading_diff, kd_card_movement_similarity
```

## Appendix B. Column-count arithmetic

| Source | Families | Columns |
|---|---:|---:|
| Families applying to all six tasks | 142 | 142 x 6 = 852 |
| Reading-only families (`lukeminen_harj`, `lukeminen_1`) | 20 | 20 x 2 = 40 |
| KD-only families (`KD_demo`..`KD_3`) | 14 | 14 x 4 = 56 |
| `lukeminen_1`-only family (`long_loss_dur_mean`) | 1 | 1 |
| **Task columns** | **177** | **949** |
| Common features | 21 | 21 |
| **Total** | **198 entries** | **970** |

Per task: `KD_demo` 156, `KD_1` 156, `KD_2` 156, `KD_3` 156,
`lukeminen_harj` 162, `lukeminen_1` 163. Adding the 21 common columns gives the
976-column output matrix (six metadata columns + 970 features).

## Appendix C. Provenance and maintenance

- Catalogue: `src/features/features.yaml`, ported from
  `BEGAD_v1/src/original_features/features.yaml` on 2026-12-03. The 177 task
  families, 21 common features, formulas, units, inputs and thresholds are
  unchanged. Text-only adaptations: the input path now points to
  `datasets/preprocessed_dataset/file/`, and v1-data-specific BEG-214 wording was
  replaced by export-format wording. The `stats:` section is retained as
  catalogue metadata; the group-comparison script `compare.py` is not ported.
- Code: `src/features/features.py`. The feature functions are unchanged; only the
  I/O layer (config, paths, writer, CLI, run report) was adapted.
- Verification against BEGAD_v1's reference matrix: for the 202 sessions whose
  preprocessed files are byte-identical, all 970 feature values and the six
  metadata columns match exactly. BEG-214 differs because BEGAD_Original's
  preprocessed BEG-214 has `amplitude_deg` populated and updated
  `saccadic_amplitude` values; 127 columns become newly defined, 33 change, 793
  are identical, 17 remain NaN in both, and no column is lost.
- `features.yaml` is the executable source of truth. If a family or threshold
  changes, update the YAML and the code registry together (`assert_registry_complete`),
  then update this document and the seven lists in Appendix A.
- The pipeline never writes this file; `features_run_report.md` in
  `datasets/features/` records the numbers and hashes of each run.
