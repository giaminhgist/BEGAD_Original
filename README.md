# BEGAD_Original: Tobii Studio → `datasets/BEGAD_Dataset/` → `datasets/preprocessed_dataset/` → `datasets/features/`

Bộ code gồm ba bước. **Builder** đọc một project **Tobii Studio 3.x** (database, TSV export, audio) cùng các bảng thông tin người tham gia và ghi dataset đã chuẩn hoá vào `datasets/BEGAD_Dataset/`:

- `participants.csv` chứa nhãn nhóm, tuổi, giới tính và điểm nhận thức.
- `gaze_dataset/` chứa dữ liệu fixation/saccade, mỗi event là một dòng.
- `sound_dataset/` chứa audio WAV đã đổi tên theo phiên đo, kèm mốc thời gian của từng task.

**Preprocessor** đọc event gaze từ `datasets/BEGAD_Dataset/`, lọc event lỗi và ghi kết quả vào `datasets/preprocessed_dataset/`.

**Feature extractor** đọc event đã tiền xử lý và tính 970 đặc trưng gaze (177 họ đặc trưng theo task + 21 đặc trưng chung), ghi vào `datasets/features/`.

Các file chính:

| File | Vai trò |
|---|---|
| `src/begad_original/build_dataset.py` | Builder: thư viện và CLI. Không chứa giá trị riêng của dataset nào. |
| `config.toml` | Mọi giá trị riêng của cả ba bước: builder ở các bảng đầu, preprocessor ở `[preprocess]`, feature extractor ở `[features]`. |
| `src/preprocessed/preprocess.py` | Preprocessor: lọc event gaze, gắn nhãn task/trial, ghi QC. |
| `src/features/features.py`, `src/features/features.yaml` | Feature extractor: code tính đặc trưng và catalogue (định nghĩa, công thức, đơn vị, input). |

Cả ba bước dùng chung một `config.toml`. Hướng dẫn chi tiết ở **[docs/config_guide.md](docs/config_guide.md)** (Phần A: builder, Phần B: `[preprocess]`, Phần C: `[features]`); danh mục đặc trưng đầy đủ ở **[docs/features.md](docs/features.md)**.

---

## 1. Cài đặt

Cần Python ≥ 3.14 và [uv](https://docs.astral.sh/uv/).

```bash
uv sync                # cài pandas, openpyxl, imageio-ffmpeg (+ pytest cho dev)
```

Gói `imageio-ffmpeg` đã kèm sẵn binary ffmpeg, nên không cần cài ffmpeg hay có quyền root.

## 2. Dữ liệu đầu vào

Đường dẫn tương đối trong config được tính từ **thư mục chứa file config**. Cấu trúc mặc định:

```
BEGAD_Original/
├── config.toml
├── datasets/                       # dữ liệu sinh ra + bộ tham chiếu (xem mục 4–5)
│   ├── BEGAD_Dataset/              # builder tạo ra
│   ├── preprocessed_dataset/       # preprocessor tạo ra
│   └── original_dataset/           # bộ tham chiếu + bảng người tham gia (chỉ đọc)
│       ├── 20250305/*.csv          # BEGAD_ETRA25 tham chiếu
│       ├── participants_YYYYMMDD.csv
│       ├── *_longitudinal_pairs.xlsx
│       └── COGDATA_YYYYMMDD.csv
└── BEGAD_Raw/                      # project Tobii Studio (chỉ đọc)
    ├── database.db3                # SQLite của Tobii Studio
    ├── exported_data/*.tsv         # TSV export: <tsv_prefix><RecordingName>[ (n)].tsv
    ├── Sounds/*.asf                # audio của từng recording (tên GUID)
    └── IMAGE/*.png                 # ảnh kích thích (tên GUID)
```

Code chỉ đọc dữ liệu đầu vào, không bao giờ ghi vào `BEGAD_Raw/` hay `datasets/original_dataset/`. `BEGAD_Raw/` nằm trong `.gitignore` và **không được commit**; `datasets/original_dataset/` (bộ tham chiếu + bảng người tham gia) được commit cùng repo.

Lưu ý khi export TSV từ Tobii Studio: bật đủ các cột dùng trong `gaze_dataset/columns.csv`, gồm RecordingTimestamp, MediaName, FixationIndex, SaccadeIndex, GazeEventType, GazeEventDuration, FixationPoint, GazePoint*, EyePos*, Distance*, Pupil* và Validity*.

## 3. Chạy

```bash
# Build đầy đủ (metadata → gaze → sound → stimuli → readme), khoảng 4 phút cho 204 phiên
uv run python -m begad_original.build_dataset --config config.toml --overwrite --workers 4
```

Nếu bỏ `--config`, builder luôn đọc `config.toml` ở **gốc project** (theo vị trí script), không phụ thuộc thư mục đang đứng. Preprocessor đọc phần `[preprocess]` của cùng file này.

| Tuỳ chọn | Ý nghĩa |
|---|---|
| `--only metadata\|gaze\|sound\|stimuli\|readme` | Chỉ chạy một bước. Phải chạy `metadata` trước, vì các bước khác đọc `participants.csv`. |
| `--only align` | Chỉ kiểm tra cách căn thời gian audio (độ lệch giữa tiếng click phím Space và thời điểm bấm ghi trong log). Không ghi dữ liệu. |
| `--subjects BEG-201,BEGCO-001` | Chỉ xử lý một số phiên hoặc người. Dùng để thử nhanh. |
| `--overwrite` | Ghi đè đầu ra cũ. Nếu không có, các file đã tồn tại sẽ được giữ nguyên. |
| `--workers N` | Số tiến trình song song cho bước gaze và sound. |

Một lần build đầy đủ (không có `--subjects`) luôn dựng lại metadata từ dữ liệu đầu vào và xoá các file gaze/WAV không thuộc lần build đó. Nếu muốn chắc chắn không lẫn đầu ra cũ, xoá hẳn thư mục `datasets/BEGAD_Dataset/` trước khi build.

Kiểm tra:

```bash
uv run pytest -q
```

Một số test so kết quả với bộ tham chiếu `paths.reference_dir`. Các test đó tự bỏ qua (skip) nếu không có thư mục này.

Test trong `tests/` có hai loại:
- **Unit test**, dùng dữ liệu tổng hợp: chạy được với mọi dataset.
- **Integration test**, đọc `config.toml` mặc định: có kiểm tra con số riêng của BEGAD, ví dụ 204 phiên và 44 cặp, nên sẽ fail trên dataset khác.

Với dataset mới, chỉ cần các unit test pass. Sau đó kiểm tra bằng `build_report.csv` như ở mục 6.

## 4. Đầu ra

```
datasets/BEGAD_Dataset/
├── README.md                 # tự sinh: nguồn dữ liệu, số lượng, từ điển cột, quy ước, vấn đề đã biết
├── participants.csv          # 1 dòng / phiên đo (baseline + follow-up)
├── longitudinal_pairs.csv    # cặp baseline ↔ follow-up, cờ converter
├── build_report.csv          # mọi quyết định / bỏ qua / cảnh báo (stage, level, session_id, message)
├── stimuli/                  # ảnh kích thích đã đổi tên + stimuli.csv
├── gaze_dataset/
│   ├── file/<session_id>.csv # 1 dòng / Fixation hoặc Saccade
│   ├── columns.csv           # tên cột, đơn vị, mô tả, cột tương ứng trong Tobii / BEGAD_ETRA25
│   └── sessions.csv          # QC theo phiên
└── sound_dataset/
    ├── file/<session_id>.wav # 16 kHz mono PCM16
    ├── task_timing.csv       # phiên × task: thời gian theo recording (ms) và theo audio (s), audio_coverage
    ├── events.csv            # log sự kiện Tobii (ImageStart/End, KeyPress, ...)
    └── sessions.csv          # trạng thái audio, offset, mức âm, gap, lý do loại
```

Các quy ước chính (chi tiết xem `datasets/BEGAD_Dataset/README.md` tự sinh):

- **Thời gian.** `*_ms` tính bằng mili giây từ lúc bắt đầu recording. Thời gian audio `*_s` tính bằng giây từ mẫu đầu tiên của file WAV. Quan hệ giữa hai mốc: `audio_s = (ms − audio_offset_ms) / 1000`.
- **Gaze.** Mỗi event lấy giá trị thô từ mẫu dùng được đầu tiên (`start_*`) và cuối cùng (`end_*`). Mẫu dùng được là mẫu có ít nhất một mắt có Validity ≤ 0. Cách lấy này cho kết quả tương đương với 2 dòng/event của BEGAD_ETRA25.
- **Audio.** Những chỗ recorder làm rơi gói được lấp bằng khoảng lặng, nên thời gian trong WAV trùng với thời gian của stream. Một phiên bị loại hẳn (không có WAV và không có dòng nào trong timing/events) khi audio gốc im lặng, rỗng, hoặc có ít hơn 90% audio thật. Lý do loại ghi trong `participants.csv → audio_exclusion_reason`.

## 5. Tiền xử lý gaze

Preprocessor đọc `datasets/BEGAD_Dataset/gaze_dataset/file/<session_id>.csv`, áp dụng các bộ lọc event cố định và ghi ra `datasets/preprocessed_dataset/`. Nguồn phụ `datasets/original_dataset/20250305/` chỉ dùng để crosscheck và chuyển các phiên được khai báo trong `extra_from_original`. Cấu hình của bước này nằm trong `[preprocess]` của `config.toml`.

```bash
uv run python src/preprocessed/preprocess.py                 # chạy đầy đủ
uv run python src/preprocessed/preprocess.py --sessions BEG-101 --out /tmp/prep_subset
uv run pytest src/preprocessed/tests -q
```

Output: `file/<session_id>.csv`, `participants.csv`, `qc_summary.csv`, `dropped_events.csv`, `excluded_sessions.csv`, `crosscheck_original.csv`. Quy tắc lọc, cách chọn phiên và ý nghĩa từng cột được mô tả ở **Phần B** của [docs/config_guide.md](docs/config_guide.md).

## 6. Dùng cho một folder raw mới

> Hướng dẫn chi tiết từng mục config (nhất là cách sửa prefix, regex ID, alias, override) và bảng tra lỗi trong `build_report.csv` nằm ở **[docs/config_guide.md](docs/config_guide.md)**.

### Bước 1: Đặt dữ liệu và tạo config

Có hai cách:

- Copy `config.toml` thành `config_<ten>.toml`, rồi sửa `[paths]` cho đúng thư mục mới. Đường dẫn tương đối được tính từ vị trí file config.
- Hoặc đặt file config ngay trong thư mục chứa dữ liệu mới.

```toml
[paths]
db = "NEW_Raw/database.db3"
tsv_dir = "NEW_Raw/exported_data"
tsv_prefix = "<TenProject>_<TenTest>_"      # phần trước RecordingName trong tên file TSV
sounds_dir = "NEW_Raw/Sounds"
images_dir = "NEW_Raw/IMAGE"
participants_csv = "NEW_Participant/participants.csv"
pairs_xlsx = "NEW_Participant/pairs.xlsx"   # file cặp baseline ↔ follow-up
cogdata_csv = "NEW_Participant/COGDATA.csv"
out_dir = "NEW_Dataset"
reference_dir = "none"                      # đường dẫn không tồn tại → test so với bộ tham chiếu tự skip
```

Code **không dùng** `tsv_prefix`, chỉ giữ để ghi chú. TSV được ghép với recording bằng cột `RecordingName` và `RecordingDuration` đọc bên trong file, nên tên file TSV không quan trọng.

### Bước 2: Chạy riêng bước metadata và đọc `build_report.csv`

```bash
uv run python -m begad_original.build_dataset --config config_<ten>.toml --only metadata --overwrite
```

Lọc các dòng `level = warning/error` trong `build_report.csv`. Hầu hết những gì cần chỉnh ở các bước sau đều hiện ra ở đây: ID không khớp, recording trùng, recording bị xếp vào junk.

### Bước 3: Chỉnh các mục trong config theo dữ liệu mới

| Mục | Khi nào cần sửa |
|---|---|
| `[ids] name_regex`, `default_prefix`, `listed_prefixes` | Tên recording hoặc ID người tham gia có dạng khác. Ví dụ prefix mới như `XYZ-001`, hoặc số không có prefix. |
| `[ids] second_visit_regex` | Cách đánh dấu lần đo thứ hai khác hậu tố `II`. |
| `[ids.prefix_alias]` | Prefix trong bảng người tham gia khác prefix trong tên recording. Ví dụ hiện tại là BEGAD → BEGAT. |
| `[groups] label_map`, `codes` | Nhãn nhóm khác CO/MCI/AD. |
| `[participants]`, `[pairs] columns`, `[cogdata] id_col/tag_col` | Tên cột trong các file CSV/XLSX thay đổi. |
| `[cogdata.columns]` | Cột điểm nhận thức khác. Đây là ánh xạ từ tên gốc sang tên tiếng Anh. Phải đồng bộ với `[gaze] meta_columns`. |
| `[cogdata.cog_id_alias]` | Một số người có ID trong COGDATA khác với ID phiên đo. |
| `[sex] labels` | Mã giới tính khác. |
| `[resolution]` | Quy tắc chọn recording khi một người có nhiều recording. Mặc định: bỏ lần đo thứ hai, bỏ recording ngắn hơn `min_duration_s`, rồi lấy bản mới nhất. |
| `[recording_overrides]` | Chỉ định tay recording cho từng phiên khi quy tắc mặc định chọn sai: `"ID" = { name = "<RecordingName>", duration_ms = ... }`. |
| `[tasks] media_types`, `expected_names` | Paradigm khác KD/đọc. `expected_names` là thứ tự stimulus dự kiến. Nếu thực tế khác, code chỉ ghi cảnh báo. |
| `[gaze]` | Dấu thập phân (`decimal`), có giữ event Unclassified không, ngưỡng validity. |
| `[sound]` | Tần số lấy mẫu, ngưỡng loại audio (`min_peak_dbfs`, `min_rms_dbfs`, `min_duration_ratio`), luồng audio. |
| `[events.names]` | Mã EventType của Tobii, nếu project dùng thêm loại event khác. |

### Bước 4: Thử trên vài phiên, kiểm tra, rồi build đầy đủ

```bash
uv run python -m begad_original.build_dataset --config config_<ten>.toml --subjects ID1,ID2 --overwrite
uv run python -m begad_original.build_dataset --config config_<ten>.toml --only align   # kiểm tra căn audio
uv run python -m begad_original.build_dataset --config config_<ten>.toml --overwrite --workers 4
```

Nên kiểm tra mấy điểm sau:

1. Số phiên theo nhóm và lần đo trong `participants.csv` khớp với danh sách người tham gia.
2. Mỗi phiên có đủ số task mong đợi trong `task_timing.csv`.
3. `--only align` cho độ lệch nhỏ. Với dữ liệu BEGAD năm 2023, độ lệch trung vị khoảng 5 ms.
4. `build_report.csv` không có dòng `error`.

### Những phần đang giả định theo Tobii Studio 3.x

Nếu dữ liệu mới không đến từ Tobii Studio 3.x, các phần sau có thể phải sửa code:

- Cấu trúc database: các bảng `Recording`, `MediaSeq`, `Media`, `File`, `EventData`, `ImageSeq`, `SoundSeq`, với thời gian tính bằng µs.
- Audio nằm ở `MediaSeq.MediaType = 3`, và mốc t=0 của audio là `MediaSeq.StreamStart` (`[sound] t0_field`).
- Tên cột trong TSV theo đúng định dạng export của Tobii Studio.

Dữ liệu từ Tobii Pro Lab hoặc thiết bị khác sẽ cần viết lại các hàm `index_recordings`, `session_tasks` và phần đọc TSV.

## 7. Ghi chú về dữ liệu BEGAD hiện tại

- **Thiếu gaze:** BEG-111 không có recording. (BEG-214 đã có TSV export và gaze từ bản build 01/12/2026.)
- **80/204 phiên không có audio:**
  - 68 phiên BEG-2xx/3xx ghi năm 2023–2024 có audio gốc im lặng.
  - 9 phiên ghi năm 2018–2019 bị recorder làm rơi khoảng 2/3 số gói.
  - 2 file gốc rỗng.
  - BEG-111 không có recording.
- **Căn thời gian audio:** recording 2023 lệch khoảng 5 ms, recording 2018 lệch khoảng 85 ms (chưa rõ nguyên nhân).
- **`cdr_sob`:** lấy từ COGDATA_20260930. Giá trị khác `SOB` của BEGAD_ETRA25 ở 63/193 phiên.
- **`PupilBaseline`:** không có trong dataset, vì không tái tạo được công thức của bộ tham chiếu.
- **Kiểm chứng:** kết quả kiểm tra đầy đủ nằm ở `docs/build_validation.md`.

## 8. Trích xuất features

Feature extractor đọc `datasets/preprocessed_dataset/file/<session_id>.csv` và `participants.csv`, tính 970 đặc trưng cho 6 task (`KD_demo`, `KD_1`, `KD_2`, `KD_3`, `lukeminen_harj`, `lukeminen_1`) rồi ghi ra `datasets/features/`. Cấu hình nằm trong `[features]` của `config.toml`; code và catalogue ở `src/features/`.

```bash
uv run python src/features/features.py --config config.toml              # chạy đầy đủ (203 phiên)
uv run python src/features/features.py --sessions BEG-101 --out /tmp/features_subset
uv run pytest src/features/tests -q
```

Output: `participant_features.csv` (203 × 976: 6 cột metadata + 970 đặc trưng), `feature_dictionary.csv` (970 dòng: tên, họ, công thức, đơn vị, input, min events) và `features_run_report.md` (thống kê lần chạy, NaN/inf, hash). Định nghĩa, cách tính, đơn vị và input của từng đặc trưng ở **[docs/features.md](docs/features.md)**.
