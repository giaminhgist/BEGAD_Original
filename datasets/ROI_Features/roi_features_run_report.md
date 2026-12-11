# ROI feature run report

- time: 2026-12-11T12:38:07
- features_spec: /home/hoang_giaminh190596/BEGAD_Original/src/features/features.yaml (sha256 74676177a6c983ff)
- spec: /home/hoang_giaminh190596/BEGAD_Original/src/ROI_Features/roi_features.yaml (sha256 1b3409f9e20d700c)
- rois_csv: /home/hoang_giaminh190596/BEGAD_Original/datasets/ROI/rois.csv (sha256 17a9b170f8a753b9)
- feature functions: /home/hoang_giaminh190596/BEGAD_Original/src/ROI_Features/roi_feature_funcs.py (sha256 d8952703a93a8e53)
- script: /home/hoang_giaminh190596/BEGAD_Original/src/ROI_Features/roi_features.py (sha256 c4dec72b997063a9)
- config: /home/hoang_giaminh190596/BEGAD_Original/config.toml (sha256 42036e5d37dd56e1)
- events_dir: /home/hoang_giaminh190596/BEGAD_Original/datasets/preprocessed_dataset/file
- rules: box=padded, saccade=launch, gaps=adjacent, levels=['digit', 'word', 'line'], apply_all_families=False, min_events_cap=2
- numpy 2.5.5, pandas 3.1.1

Sessions: 203. Rows: 77140. Feature columns: 198.

| stimulus | ROIs | rows | ROI rows with >= 1 fixation | median fixations per visited ROI |
|---|---|---|---|---|
| KD_demo_highres.png | 25 | 5075 | 4552 (89.7%) | 2 |
| KD_1_highres.png | 40 | 8120 | 6985 (86.0%) | 2 |
| KD_2_highres.png | 40 | 8120 | 6894 (84.9%) | 2 |
| KD_3_highres.png | 40 | 8120 | 6440 (79.3%) | 2 |
| lukeminen_harj.png | 48 | 9744 | 7492 (76.9%) | 2 |
| lukeminen_1.png | 187 | 37961 | 27327 (72.0%) | 2 |

Features with a value in no row (all NaN): 5

Share of rows with a value, per feature (lowest 30):

| feature | share non-NaN |
|---|---|
| kd_card_movement_similarity | 0.000 |
| kd_row_transition_cv | 0.000 |
| kd_row_transition_mean | 0.000 |
| blink_rate_kd_vs_reading_diff | 0.000 |
| line_final_fix_count | 0.000 |
| scanpath_dfa_alpha | 0.000 |
| fix_dur_dfa_alpha | 0.000 |
| first_arrival_regression_rate | 0.000 |
| kd_row_visit_frequency_entropy | 0.000 |
| kd_row_dwell_trend | 0.000 |
| kd_row_dwell_cv | 0.000 |
| kd_column_progression_slope | 0.000 |
| kd_row_landing_x | 0.000 |
| repeat_line_visit_fix_prop | 0.001 |
| line_dwell_cv | 0.001 |
| line_dwell_trend | 0.001 |
| line_revisit_rate | 0.001 |
| line_initial_fix_count | 0.001 |
| kd_upward_line_vertical_displacement_mean_norm | 0.002 |
| rs_corrective_prop | 0.003 |
| fix_per_line_median | 0.004 |
| rs_landing_fixdur | 0.004 |
| rs_landing_x | 0.004 |
| rs_launch_x | 0.004 |
| line_transition_time | 0.004 |
| scanpath_sample_entropy | 0.007 |
| fix_dur_sample_entropy | 0.007 |
| kd_downward_line_vertical_displacement_mean_norm | 0.008 |
| gaze_dispersion_cv | 0.008 |
| post_blink_fix_dur | 0.012 |
