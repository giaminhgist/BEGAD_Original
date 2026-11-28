# BEGAD_Dataset build — checklist

Code: `src/begad_original/build_dataset.py` + `config.toml` (dataset-specific settings).
Decisions (user, 2026-11-28): 1 row per gaze event · listed subjects only · WAV 16 kHz mono · BEGAD-xxx → BEGAT-xxx.

- [x] 1. Environment: add pandas, openpyxl, imageio-ffmpeg via uv
- [x] 2. `config.toml`: paths, ID normalisation + aliases, duplicate rules/overrides, cognitive column map, event codes
- [x] 3. Recording index from Tobii DB (Recording, MediaSeq, EventData) + exported TSV filenames
- [x] 4. Subject → recording mapping (baseline + follow-up), duplicate resolution, check against BEGAD_ETRA25 durations
- [x] **4R. Codex review: ID mapping and duplicate logic**
- [x] 5. Metadata: `participants.csv` (group, age, sex, cognitive scores, NaN when missing), `longitudinal_pairs.csv`
- [x] 6. Gaze: 1 row per fixation/saccade, task index from stimulus intervals, amplitude / velocity / pupil / validity
- [x] **6R. Codex review: event aggregation and derived metrics**
- [x] 7. Sound: ASF → WAV renamed by session, `task_timing.csv`, `events.csv`, alignment sanity check
- [x] **7R. Codex review: audio time alignment**
- [x] 8. `stimuli/`, auto `README.md`, `build_report.csv`
- [x] 9. Full run, validate counts and spot-check outputs
- [x] **9R. Codex final review of the whole code**
- [x] 10. Summary to user
