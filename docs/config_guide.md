# Hướng dẫn cấu hình BEGAD_Original

Repo dùng **một file config chung**: `config.toml` ở gốc project.

| Phần | Code | Vai trò |
|---|---|---|
| Phần A: các bảng cấp cao nhất (`[paths]`, `[ids]`, `[gaze]`, …) | `src/begad_original/build_dataset.py` | Dựng `datasets/BEGAD_Dataset/` từ dữ liệu Tobii Studio thô |
| Phần B: bảng `[preprocess]` | `src/preprocessed/preprocess.py` | Lọc event gaze thành `datasets/preprocessed_dataset/` |
| Phần C: bảng `[features]` | `src/features/features.py` | Tính đặc trưng gaze thành `datasets/features/` |
| Phần D: bảng `[roi]` | `src/ROI/roi.py` | Tách ROI (chữ số, từ, dòng) trên ảnh kích thích thành `datasets/ROI/` |
| Phần E: bảng `[roi_features]` | `src/ROI_Features/roi_features.py` | Tính 198 đặc trưng cho mỗi phiên × ROI thành `datasets/ROI_Features/` |

Mọi đường dẫn tương đối trong cả năm phần đều được tính từ **thư mục chứa `config.toml`**. Ba bước độc lập: builder tạo input cho preprocessor, preprocessor tạo input cho feature extractor; mỗi bước chỉ đọc dữ liệu đã có trong `datasets/`. Bước ROI chỉ cần ảnh kích thích do builder tạo (`datasets/BEGAD_Dataset/stimuli/`), không phụ thuộc preprocessor hay feature extractor. Bước ROI features cần output của preprocessor và của bước ROI; nó đọc catalogue `src/features/features.yaml` nhưng dùng bản hàm riêng `src/ROI_Features/roi_feature_funcs.py`, không sửa gì trong `src/features/`.

## Cấu trúc project hiện tại

```
BEGAD_Original/
├── config.toml                     # config chung: Phần A + [preprocess] + [features] + [roi] + [roi_features]
├── datasets/
│   ├── BEGAD_Dataset/              # builder tạo ra
│   ├── original_dataset/           # chỉ đọc: tham chiếu + bảng người tham gia
│   │   ├── 20250305/BEGAD_ETRA25_<id>.csv
│   │   ├── participants_20250305.csv
│   │   ├── BEGAD_longitudinal_pairs.xlsx
│   │   └── COGDATA_20260930.csv
│   ├── preprocessed_dataset/       # preprocessor tạo ra
│   ├── features/                   # feature extractor tạo ra
│   ├── ROI/                        # ROI segmentation tạo ra (mô tả: docs/ROI.md)
│   └── ROI_Features/               # ROI features tạo ra (mô tả: docs/ROI_Features/roi_features.md)
├── BEGAD_Raw/                      # project Tobii Studio gốc (chỉ đọc)
└── src/
    ├── begad_original/build_dataset.py
    ├── preprocessed/preprocess.py
    ├── features/
    │   ├── features.py
    │   └── features.yaml
    ├── ROI/
    │   ├── roi.py
    │   └── roi.yaml
    └── ROI_Features/
        ├── roi_features.py
        ├── roi_feature_funcs.py
        └── roi_features.yaml
```

- `BEGAD_Raw/` nằm trong `.gitignore` và **không được commit** (dữ liệu thô). `datasets/original_dataset/` được commit cùng repo (bộ tham chiếu + bảng người tham gia).
- `datasets/BEGAD_Dataset/` là output của builder; `datasets/preprocessed_dataset/` là output của preprocessor; `datasets/features/` là output của feature extractor.
- Thư mục `BEGAD_Participant/` cũ đã bị bỏ; ba file participants/pairs/COGDATA hiện nằm trong `datasets/original_dataset/`.

---

# Phần A — Các bảng builder trong `config.toml`

Tài liệu này giải thích từng mục trong `config.toml` và cách sửa chúng khi chạy builder trên một folder dữ liệu raw mới. Phần quan trọng nhất là **prefix và ID** (mục A.2), vì nếu sai ở đây thì các phiên không tìm được recording, hoặc bị ghép nhầm recording.

Quy trình chung khi đổi dataset:

1. Copy `config.toml` thành `config_<ten>.toml`.
2. Sửa `[paths]` (mục A.1).
3. Xem trước các ID mà code đọc ra từ tên recording (mục A.2.5) rồi chỉnh `[ids]`.
4. Chạy bước metadata và đọc `build_report.csv` (mục A.9).
5. Thêm `[recording_overrides]` hoặc alias cho những trường hợp còn lại (mục A.3).
6. Build đầy đủ.

## A.1. `[paths]`: đường dẫn

Config hiện tại:

```toml
[paths]
db = "BEGAD_Raw/database.db3"            # SQLite của Tobii Studio
tsv_dir = "BEGAD_Raw/exported_data"      # thư mục chứa *.tsv export
tsv_prefix = "King_devick_20190208_KD_"  # chỉ để ghi chú, code không dùng (xem bên dưới)
sounds_dir = "BEGAD_Raw/Sounds"          # *.asf
images_dir = "BEGAD_Raw/IMAGE"           # *.png của stimulus
participants_csv = "datasets/original_dataset/participants_20250305.csv"
pairs_xlsx = "datasets/original_dataset/BEGAD_longitudinal_pairs.xlsx"
cogdata_csv = "datasets/original_dataset/COGDATA_20260930.csv"
out_dir = "datasets/BEGAD_Dataset"
reference_dir = "datasets/original_dataset/20250305"   # chỉ dùng cho test
reference_pattern = "BEGAD_ETRA25_{session_id}.csv"
```

Khi chạy trên folder raw mới, copy `config.toml` thành `config_<ten>.toml` rồi thay các giá trị trên (ví dụ `BEGAD_Raw/` → `NEW_Raw/`, `datasets/original_dataset/` → `NEW_Participant/`, `datasets/BEGAD_Dataset` → `NEW_Dataset`).

- Mọi đường dẫn tương đối được tính từ **thư mục chứa file config**, không phải thư mục bạn đang đứng khi chạy lệnh. Đường dẫn tuyệt đối cũng được chấp nhận. `[preprocess.paths]` dùng cùng quy ước này.
- `tsv_dir` có thể nằm ngoài thư mục chứa config. Đường dẫn TSV được ghi vào `participants.csv` dưới dạng tương đối so với thư mục config (có thể chứa `../`) và được đọc lại đúng như vậy.
- **`tsv_prefix` không ảnh hưởng gì.** Code đọc mọi `*.tsv` trong `tsv_dir`, lấy `RecordingName` và `RecordingDuration` ở dòng dữ liệu đầu tiên của file, rồi ghép với recording trong database có cùng tên và thời lượng chênh nhau tối đa `match_tolerance_ms`. Vì vậy đổi tên file TSV không làm hỏng việc ghép. Ngược lại, file nào thiếu hai cột trên sẽ không ghép được.
- `reference_dir` chỉ được **test** dùng để so sánh; builder không đọc thư mục này. Đặt một đường dẫn không tồn tại (ví dụ `"none"`) để bỏ qua các test tích hợp. Nếu là đường dẫn tương đối, test resolve theo thư mục chứa config.
- Hiện **không có tuỳ chọn để bỏ hẳn** file pairs hay COGDATA. Nếu dataset mới không có follow-up, tạo một file xlsx chỉ có dòng tiêu đề với đúng các cột khai báo trong `[pairs] columns`. Nếu không có điểm nhận thức, tạo một CSV có cột ID, cột tag và các cột trong `[cogdata.columns]` nhưng không có dòng dữ liệu nào; khi đó mọi cột điểm sẽ là NaN.
- `BEGAD_Raw/` đã nằm trong `.gitignore`: dữ liệu thô, không commit. `datasets/original_dataset/` được commit cùng repo.

## A.2. `[ids]`: prefix và cách nhận diện ID (quan trọng nhất)

### A.2.1. Code nhận diện ID như thế nào

Mỗi **tên recording** trong database và mỗi **ID người tham gia** (trong participants CSV và file pairs) đều đi qua cùng một hàm `parse_name`. Hàm này rút ra một **khoá** gồm hai phần, `(PREFIX, số)`:

1. Áp `name_regex` lên tên, không phân biệt hoa thường. Regex chia tên thành 3 nhóm: nhóm 1 là prefix (có thể vắng), nhóm 2 là số, nhóm 3 là phần còn lại (suffix).
2. Nếu tên không có prefix thì dùng `default_prefix`. Prefix luôn được đổi sang chữ hoa.
3. Đổi prefix theo bảng `[ids.prefix_alias]`.
4. Số được chuyển sang số nguyên, nên **số 0 ở đầu bị bỏ**: `BEGCO-001`, `BEGCO-01` và `BEGCO-1` cho cùng một khoá.
5. Nếu suffix khớp `second_visit_regex` thì recording được đánh dấu là **lần đo thứ hai**.

Một phiên đo được gán các recording có **cùng khoá**. Phần đứng sau số (ngày, chữ viết tắt tên người, `,2`, `_3`, `(2)`, …) không ảnh hưởng tới khoá.

Ví dụ với config BEGAD hiện tại (kết quả lấy từ chính hàm `parse_name`):

| Tên recording hoặc ID | Khoá | Lần đo thứ hai? |
|---|---|---|
| `201`, `BEG-201`, `BEG201` | `(BEG, 201)` | không |
| `BEGCO-004,2 20.6.2018 RM` | `(BEGCO, 4)` | không |
| `BEGCO-001`, `BEGCO-1` | `(BEGCO, 1)` | không |
| `BEGAD-001` | `(BEGAT, 1)`, do alias BEGAD → BEGAT | không |
| `BEGAD019 II` | `(BEGAT, 19)` | **có** |
| `BEGCo-029 II (2)` | `(BEGCO, 29)` | **có** |
| `230_3`, `302-2` | `(BEG, 230)`, `(BEG, 302)` | không |
| `BEG 27.7.2018 LP` | không có khoá (số đứng trước `.` nên bị coi là ngày) | |
| `NPH-007`, `testi003`, `Rec 01` | không có khoá (không bắt đầu bằng `BEG` hoặc không có số) | |

### A.2.2. `name_regex` và `default_prefix`

```toml
name_regex = '^(BEG[A-Za-z]*)?[\s-]*(\d+)(?![\d./])(.*)$'
default_prefix = "BEG"
```

Các thành phần của regex:

| Thành phần | Ý nghĩa |
|---|---|
| `(BEG[A-Za-z]*)?` | Nhóm 1 là prefix. Phải bắt đầu bằng `BEG`, theo sau là chữ cái tuỳ ý (`BEGCO`, `BEGMCI`, `BEGAT`, …). Dấu `?` cho phép tên không có prefix, ví dụ `201`. |
| `[\s-]*` | Khoảng trắng hoặc dấu gạch nằm giữa prefix và số. |
| `(\d+)` | Nhóm 2 là số. |
| `(?![\d./])` | Ngay sau số không được là chữ số, `.` hay `/`. Điều kiện này loại các tên có dạng ngày, như `BEG 1/8/2018`. |
| `(.*)$` | Nhóm 3 là suffix, dùng để tìm dấu hiệu lần đo thứ hai. |

**Bạn phải sửa regex khi prefix không bắt đầu bằng `BEG`.** Regex luôn phải giữ đúng 3 nhóm theo thứ tự prefix, số, suffix. Các ví dụ dưới đây đã được thử bằng `parse_name`:

- **Dataset mới có prefix `ABC`** (ví dụ `ABC-012`, `ABCMCI-7`, hay chỉ `45`):
  ```toml
  name_regex = '^(ABC[A-Za-z]*)?[\s_-]*(\d+)(?![\d./])(.*)$'
  default_prefix = "ABC"
  listed_prefixes = ["ABC", "ABCCO", "ABCMCI"]
  [ids.prefix_alias]          # để trống nếu không cần
  ```
  Kết quả: `ABC012 3.2.2027 KL` → `(ABC, 12)`, `ABCco_003 (2)` → `(ABCCO, 3)`, `45` → `(ABC, 45)`, `test12` → không có khoá.

- **Hai họ prefix cùng lúc**, ví dụ thêm nhóm NPH:
  ```toml
  name_regex = '^((?:BEG|NPH)[A-Za-z]*)?[\s_-]*(\d+)(?![\d./])(.*)$'
  ```
  Kết quả: `NPH-007 16.7.2019 UU` → `(NPH, 7)`, `Nph-101` → `(NPH, 101)`. Nhớ thêm `"NPH"` vào `listed_prefixes`.

- **Tên có dấu `_` giữa prefix và số** (ví dụ `ABC_012`): dùng `[\s_-]*` thay cho `[\s-]*`, như hai ví dụ trên.

Lưu ý về `default_prefix`: tên chỉ có số như `101` được hiểu là `default_prefix` + số. Vì thế recording `101` sẽ khớp với ID `BEG-101`. Nếu dataset mới có những tên chỉ có số mà **không** phải người tham gia (ví dụ số thứ tự lần test), các recording đó sẽ bị ghép nhầm vào người có cùng số. Khi đó hãy đổi regex để bắt buộc phải có prefix (bỏ dấu `?` sau nhóm 1), hoặc chỉ định tay bằng `[recording_overrides]`.

### A.2.3. `[ids.prefix_alias]`

```toml
[ids.prefix_alias]
BEGAD = "BEGAT"
```

Bảng này dùng khi **cùng một người** được viết với prefix khác nhau ở hai nơi. Với BEGAD, file participants ghi `BEGAD-xxx` nhưng tên recording lại là `BEGAT-xxx`. Mình đã xác nhận đây là cùng người vì thời lượng recording khớp với bộ tham chiếu.

- Alias được áp lên **cả hai phía**: tên recording và ID người tham gia. Như vậy `BEGAD-001` (participants), `BEGAT-001` (recording) và `BEGAD019 II` (recording) đều có prefix `BEGAT` sau khi chuẩn hoá.
- Khoá viết bằng chữ hoa, vì prefix đã được đổi sang chữ hoa trước khi tra bảng.
- `session_id` trong đầu ra vẫn giữ nguyên ID gốc của file participants (ví dụ `BEGAD-001`). Alias chỉ dùng để tìm recording.
- Có thể khai báo nhiều cặp, ví dụ `{ CTRL = "CO", PAT = "MCI" }`. Bảng này **không đổi chuỗi**: alias A → B và B → C không tạo thành A → C.

### A.2.4. `listed_prefixes` và `second_visit_regex`

```toml
listed_prefixes = ["BEG", "BEGCO", "BEGMCI", "BEGAT"]
second_visit_regex = '(?:^|[\s_,\-])II(?![A-Za-z0-9])'
```

- `listed_prefixes` **không ảnh hưởng tới việc ghép recording**. Danh sách này chỉ dùng để phân loại các recording **không được dùng** trong `build_report.csv`:
  - prefix không có trong danh sách → `junk`;
  - có trong danh sách nhưng không phải người được liệt kê → `unlisted`;
  - lần đo thứ hai → `second_visit`;
  - recording trùng → `duplicate`.

  Ghi prefix **sau khi đã áp alias**, nên danh sách ở đây có `BEGAT` chứ không có `BEGAD`.
- `second_visit_regex` được áp lên **suffix**, không phân biệt hoa thường. Recording là lần đo thứ hai thì không bao giờ được chọn làm baseline. Follow-up cũng không được chọn recording loại này, trừ khi bật `[resolution] followup_allow_second_visit = true`. Nếu dataset mới đánh dấu lần đo thứ hai bằng `V2` hoặc `FU`:
  ```toml
  second_visit_regex = '(?:^|[\s_,\-])(II|V2|FU)(?![A-Za-z0-9])'
  ```
  Kết quả: `BEG-201 V2`, `BEG-201_FU` và `BEG-201 II` đều được đánh dấu. `BEG-201 v2x` thì không, vì ngay sau `V2` là một chữ cái.

  Nếu dataset không phân biệt lần đo thứ hai qua tên recording, đặt một regex không bao giờ khớp: `second_visit_regex = '(?!)'`.

### A.2.5. Xem trước khoá của mọi recording trước khi build

Chạy lệnh sau, thay `config_<ten>.toml` bằng file config của bạn. Lệnh chỉ đọc dữ liệu, không ghi gì:

```bash
uv run python - <<'EOF'
import sys; sys.path.insert(0, "src")
from begad_original.build_dataset import load_config, index_recordings
cfg = load_config("config_<ten>.toml")
rec = index_recordings(cfg)
rec["prefix"] = rec["key"].map(lambda k: k[0] if k else None)
print(rec["prefix"].value_counts(dropna=False))           # bao nhiêu recording mỗi prefix
print(rec.loc[rec["key"].isna(), "name"].tolist())        # tên KHÔNG có khoá -> kiểm tra có người thật nào không
print(rec[["name", "key", "is_second_visit", "duration_ms", "has_gaze"]].to_string())
EOF
```

Với BEGAD, lệnh cho 199 `BEG`, 44 `BEGCO`, 23 `BEGAT`, 20 `BEGMCI`, 4 `BEGNPH` và 55 recording không có khoá. Mục cần soát kỹ là danh sách tên **không có khoá**. Trong đó có thể có người thật. Ví dụ `BEGMCI 1.8.2018 SK` thực ra là BEGMCI-005, nhưng tên không có số nên phải chỉ định tay bằng override (mục A.3).

Có thể kiểm tra từng tên một bằng:

```bash
uv run python -c "import sys; sys.path.insert(0,'src'); from begad_original.build_dataset import load_config, parse_name; c=load_config('config_<ten>.toml'); print(parse_name('ABC-012 II', c))"
```

## A.3. `[resolution]` và `[recording_overrides]`: một người có nhiều recording

```toml
[resolution]
followup_allow_second_visit = false
min_duration_s = 100          # recording ngắn hơn ngưỡng này (giây) bị bỏ, coi như bị huỷ giữa chừng
match_tolerance_ms = 2        # sai số khi ghép TSV với database theo thời lượng
```

Khi một phiên có nhiều recording cùng khoá, **quy tắc mặc định** là:

1. Bỏ các recording là lần đo thứ hai (riêng follow-up thì tuỳ `followup_allow_second_visit`).
2. Bỏ các recording ngắn hơn `min_duration_s`.
3. Trong số còn lại, chọn recording có `CreationDate` **mới nhất**.

Mọi quyết định đều được ghi vào `build_report.csv` dưới dòng `duplicate decision: candidates [...]; chosen ...`.

Khi quy tắc mặc định chọn sai, chỉ định tay bằng override. **Khoá của override là `session_id` viết đúng như trong file participants hoặc pairs**, không phải dạng đã chuẩn hoá:

```toml
[recording_overrides]
"BEG-272"    = { name = "272", duration_ms = 239650 }                   # 2 recording cùng tên → phân biệt bằng thời lượng
"BEGCO-006"  = { name = "BEGCO-006 11.2.2019" }                         # chọn bản cũ hơn bản mới nhất
"BEGMCI-005" = { name = "BEGMCI 1.8.2018 SK", key_mismatch_ok = true }  # tên recording không có số
```

| Trường | Ý nghĩa |
|---|---|
| `name` | Tên recording trong database (cột Name), viết đúng từng ký tự. Lấy từ lệnh ở mục A.2.5 hoặc từ `build_report.csv`. |
| `duration_ms` | Chỉ cần khi có nhiều recording **cùng tên**. Override phải khớp đúng 1 recording, sai số theo `match_tolerance_ms`. |
| `key_mismatch_ok = true` | Cho phép recording có khoá khác khoá của phiên, hoặc không có khoá. |
| `allow_short = true` | Cho phép recording ngắn hơn `min_duration_s`. |
| `allow_second_visit = true` | Cho phép dùng recording lần đo thứ hai làm baseline. |

Nếu override không khớp đúng 1 recording hoặc không qua các kiểm tra trên, phiên đó **không được gán recording nào** và report có dòng `error`.

Một recording không bao giờ được gán cho hai phiên. Nếu xảy ra, phiên xử lý sau bị bỏ trống và report có dòng `error ... already assigned to ...`.

## A.4. Các file người tham gia

Với BEGAD hiện tại, ba file dưới đây nằm trong `datasets/original_dataset/` (xem `[paths]` ở A.1). Thư mục `BEGAD_Participant/` cũ đã bị bỏ.

### A.4.1. `[participants]`

```toml
[participants]
id_col = "participant_id"     # cột ID, giá trị trở thành session_id của baseline
group_col = "group_label"     # cột nhãn nhóm
```

Mỗi dòng trong file là một phiên baseline, với `used_in_analysis = True`.

### A.4.2. `[pairs] columns`: file cặp baseline ↔ follow-up

Phía trái là tên cột trong file xlsx, phía phải là tên nội bộ. **Không được đổi tên nội bộ**, chỉ sửa phía trái cho khớp file của bạn:

```toml
[pairs]
columns = { "Follow-up ID" = "followup_id", "Baseline ID" = "baseline_id",
            "Group at baseline" = "group_baseline", "Group at follow-up" = "group_followup",
            "Used in analysis" = "used_in_analysis", "Reading at both visits" = "reading_at_both_visits",
            "Comment" = "comment" }
```

- Mỗi dòng tạo một phiên follow-up. `session_id` là Follow-up ID, còn `subject_id` là Baseline ID.
- Một Baseline ID không có trong file participants vẫn được thêm làm phiên baseline, với `group_source = pairs` và `used_in_analysis = False`. Report sẽ có cảnh báo cho trường hợp này.
- `used_in_analysis` chỉ đúng khi ô ghi `yes` (không phân biệt hoa thường).
- Code chỉ đọc **sheet đầu tiên** của file xlsx.

### A.4.3. `[groups]`

```toml
[groups]
label_map = { CO = "CN", Control = "CN", CN = "CN", MCI = "MCI", AD = "AD" }
unknown = "UNKNOWN"
codes = { CN = 0, MCI = 1, AD = 2 }
```

- `label_map` ánh xạ nhãn trong file sang nhãn đầu ra, không phân biệt hoa thường và bỏ khoảng trắng hai đầu. Nhãn nào không có trong bảng sẽ thành `unknown`.
- `codes` cho ra `group_code`. Cột `converter` trong `longitudinal_pairs.csv` bằng True khi mã ở follow-up **lớn hơn** mã ở baseline. Vì vậy hãy đánh mã theo thứ tự mức độ bệnh tăng dần.

Ví dụ thêm nhóm NPH: `label_map = { ..., NPH = "NPH" }` và `codes = { CN = 0, MCI = 1, AD = 2, NPH = 3 }`. Lưu ý là với cách đánh mã này, một người chuyển từ AD sang NPH cũng bị tính là converter.

### A.4.4. `[cogdata]`: điểm nhận thức

```toml
[cogdata]
id_col = "PotNumero"          # cột ID trong COGDATA
tag_col = "OriginalTag"       # cột chứa ID cũ (dùng cho alias); nếu file không có, tạo một cột rỗng cùng tên
```

- **Điểm được ghép bằng chuỗi ID khớp chính xác**, không qua `parse_name`. Như vậy `BEGCO-001` trong participants **không** khớp với `BEGCO-1` hay `BEGCO001` trong COGDATA.
- Nếu ID trong COGDATA viết khác, dùng bảng alias:
  ```toml
  [cogdata.cog_id_alias]
  "BEG-103" = "BEGMCI-023"      # session_id -> ID trong COGDATA
  ```
  Thứ tự tra cứu là:
  1. `session_id` khớp `id_col`;
  2. alias khớp `id_col`;
  3. alias khớp `tag_col`.
- Phiên không tìm được dòng điểm nào sẽ có mọi cột điểm là NaN, và report ghi `info: not in COGDATA`.
- `[cogdata.columns]` ánh xạ **tên cột gốc sang tên đầu ra**. Ô trống hoặc giá trị không phải số được chuyển thành NaN (`.5` được đọc là 0.5). Hai tên đầu ra `age` và `sex` là bắt buộc, vì `sex_label` được tính từ `sex`.
- `[cogdata.warn_above]` chỉ ghi cảnh báo khi một giá trị vượt ngưỡng. Giá trị vẫn được giữ nguyên.

**Đổi bộ test nhận thức thì phải sửa cả hai nơi:** `[cogdata.columns]` và `[gaze] meta_columns`, là danh sách cột metadata được chép vào mỗi file gaze. Một tên cột có trong `meta_columns` mà không có trong `participants.csv` sẽ **không gây lỗi**, nhưng cột đó toàn NaN trong mọi file gaze. Vì không có gì báo hiệu, hãy tự kiểm tra lại tên cột.

### A.4.5. `[sex]`

```toml
[sex]
labels = { "0" = "female", "1" = "male" }
```

Khoá là mã viết dưới dạng chuỗi. Mã không có trong bảng sẽ cho `sex_label` = NaN.

## A.5. `[tasks]`: các stimulus của paradigm

```toml
[tasks]
media_types = [1, 10]          # MediaSeq.MediaType: 1 = ảnh, 10 = instruction element
expected_names = ["Instruction Element", "KD_demo_highres.png", ...]
```

- Mỗi task là một dòng `MediaSeq` của recording có `MediaType` thuộc `media_types`. Các task được đánh số từ 0 đến N−1 theo thứ tự thời gian bắt đầu. Mẫu gaze nằm ngoài mọi task có `task_idx = -1`.
- `expected_names` **chỉ dùng để kiểm tra**: khi danh sách task thực tế khác, report ghi cảnh báo. Với paradigm mới, liệt kê tên stimulus theo đúng thứ tự trình chiếu, hoặc đặt `expected_names = []` để tắt kiểm tra.
- Để xem các `MediaType` mà project mới dùng (máy không có lệnh `sqlite3`, nên dùng Python):
  ```bash
  uv run python -c "import sqlite3; c=sqlite3.connect('file:NEW_Raw/database.db3?mode=ro', uri=True); print(c.execute('SELECT ms.MediaType, m.Name, COUNT(*) FROM MediaSeq ms JOIN Media m USING(MediaId) GROUP BY 1, 2').fetchall())"
  ```
  (`3` = audio, `7` = một luồng khác không có file đi kèm. Không đưa hai loại này vào `media_types`.)

## A.6. `[gaze]`

| Khoá | Mặc định | Khi nào sửa |
|---|---|---|
| `decimal` | `"auto"` | Đặt `","` hoặc `"."` nếu chế độ tự nhận dạng đoán sai dấu thập phân của bản export. |
| `sample_valid_max` | `0` | Một mẫu được coi là dùng được khi ít nhất một mắt có Validity ≤ giá trị này (thang Tobii 0–4). Giá trị 0 tái tạo đúng BEGAD_ETRA25. |
| `keep_unclassified` | `false` | Đặt `true` để giữ cả event Unclassified. |
| `max_gap_factor` | `3` | Một event bị tách đôi khi khoảng trống thời gian vượt quá hệ số này nhân với bước lấy mẫu trung vị. |
| `saccadic_method` | `"fixation_centroids"` | Cách tính biên độ saccade trên dòng fixation. `fixation_centroids` theo định nghĩa của Tobii; `saccade_samples` chép từ dòng saccade đứng trước. |
| `minor_eye_fraction` | `0.05` | Khi tính tâm fixation, bỏ qua mắt có ít hơn tỉ lệ này số mẫu so với mắt kia. Mục đích là loại các mẫu nhiễu đơn lẻ. |
| `centroid_fallback_valid_max` | `1` | Ngưỡng Validity dự phòng cho tâm fixation, dùng khi không có mẫu nào đạt `sample_valid_max`. |
| `task_mismatch_warn` | `0.01` | Ghi cảnh báo khi các interval task trong database lệch với cột MediaName của TSV ở nhiều hơn tỉ lệ mẫu này. |
| `meta_columns` | | Các cột metadata chép vào mỗi file gaze. Xem mục A.4.4. |

## A.7. `[sound]`

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `sample_rate` | `16000` | Tần số lấy mẫu của WAV đầu ra (luôn là mono PCM16). |
| `t0_field` | `"stream_start"` | Trường trong database đánh dấu t=0 của audio. Nên chạy `--only align` để xác nhận lại với dữ liệu mới. |
| `fill_timestamp_gaps` | `true` | Lấp những chỗ mất gói ASF bằng khoảng lặng. **Nên luôn bật.** Nếu tắt, phần audio phía sau chỗ mất gói sẽ bị lệch sớm. |
| `gap_min_s` | `0.1` | Khoảng trống timestamp lớn hơn giá trị này mới được tính là mất gói. |
| `gap_warn_s` | `0.5` | Ghi cảnh báo khi tổng các khoảng mất gói của một file vượt giá trị này. |
| `audio_stream` | `"0:a:0"` | Luồng audio được dùng, theo cú pháp `-map` của ffmpeg. |
| `min_peak_dbfs` | `-60` | Peak thấp hơn ngưỡng này thì phiên bị loại vì im lặng. |
| `min_rms_dbfs` | `-70` | RMS thấp hơn ngưỡng này thì phiên bị loại vì im lặng. |
| `min_duration_ratio` | `0.9` | Tỉ lệ audio thật so với thời lượng mong đợi. Thấp hơn thì phiên bị loại. |
| `borderline_db` | `10` | Phiên có mức âm nằm trong khoảng này phía trên ngưỡng được giữ nhưng có cảnh báo. |
| `key_window_ms` | `200` | Một lần bấm Space trong khoảng này trước khi task kết thúc được coi là kết thúc task (`ended_by_key`). |
| `align_n`, `align_select` | `40`, `"even"` | Số phiên và cách chọn phiên cho `--only align`. |
| `duration_tol_s` | `1.0` | Sai số cho phép giữa độ dài WAV và timeline của file audio gốc. |

Với dữ liệu mới, kiểm tra các ngưỡng loại audio bằng cách xem cột mức âm trong `sound_dataset/sessions.csv` sau khi chạy thử. Các phiên dùng được và các phiên im lặng thường cách nhau rất xa. Với BEGAD, khoảng cách là khoảng 40 dB.

## A.8. `[events.names]`

Bảng ánh xạ mã `EventData.EventType` của Tobii sang tên sự kiện. Mã không có trong bảng vẫn được giữ trong `events.csv`, với `event_name = "unknown"`. Để xem các mã mà project mới dùng:

```bash
uv run python -c "import sqlite3; c=sqlite3.connect('file:NEW_Raw/database.db3?mode=ro', uri=True); print(c.execute('SELECT EventType, COUNT(*), MIN(TextData) FROM EventData GROUP BY 1').fetchall())"
```

## A.9. Đọc `build_report.csv` sau khi chạy metadata

```bash
uv run python -m begad_original.build_dataset --config config.toml --only metadata --overwrite
uv run python -c "import pandas as pd; r=pd.read_csv('datasets/BEGAD_Dataset/build_report.csv'); print(r[r.level!='info'].to_string())"
```

Với dataset mới, thay `config.toml` bằng `config_<ten>.toml` và đường dẫn `datasets/BEGAD_Dataset/build_report.csv` bằng `out_dir` tương ứng.

| Thông báo | Nguyên nhân | Cách sửa |
|---|---|---|
| `ID cannot be normalised` | ID trong participants hoặc pairs không khớp `name_regex` | Sửa `name_regex` (mục A.2.2) |
| `no usable recording for key (X, n) (0 raw candidates)` | Không có recording nào cùng khoá | Kiểm tra prefix và alias (mục A.2.3), xem danh sách tên không có khoá (mục A.2.5), hoặc thêm override |
| `no usable recording ... (k raw candidates)` | Có recording nhưng tất cả đều quá ngắn hoặc là lần đo thứ hai | Hạ `min_duration_s`, hoặc dùng override kèm `allow_short` / `allow_second_visit` |
| `duplicate decision: ... reason: latest ...` (info) | Quy tắc mặc định đã chọn một trong nhiều recording | Kiểm tra lại. Thêm override nếu chọn sai |
| `override ... matches 0/2 recordings` | `name` viết sai, hoặc có nhiều recording cùng tên | Chép đúng tên, thêm `duration_ms` |
| `override ... has ID key ... != session key` | Recording được chỉ định có khoá khác phiên | Thêm `key_mismatch_ok = true` nếu bạn chắc chắn đúng |
| `already assigned to ...` | Hai phiên cùng trỏ tới một recording | Thường do hai ID khác nhau có cùng khoá sau chuẩn hoá, ví dụ `101` và `BEG-101`. Sửa ID hoặc dùng override |
| `TSV ...: no free DB recording` | TSV không ghép được với recording nào trong database | TSV export từ project khác, hoặc tên recording đã bị đổi sau khi export |
| `chosen recording ... has no exported gaze TSV` | Recording có trong database nhưng chưa được export | Export lại từ Tobii Studio, hoặc chấp nhận phiên không có gaze |
| `not in COGDATA` (info) | ID trong COGDATA viết khác | Thêm `[cogdata.cog_id_alias]` (mục A.4.4) |
| `baseline group differs` | File participants và file pairs ghi nhóm khác nhau | Sửa file nguồn. Đầu ra lấy nhóm theo file participants |
| `unused raw recording [junk/unlisted/...]` (info) | Các recording không được dùng | Soát nhóm `unlisted`, vì đó có thể là người thật bị thiếu trong file participants |

## A.10. Checklist khi đổi sang dataset mới

- [ ] `[paths]` trỏ đúng thư mục; `out_dir` là thư mục mới; `reference_dir = "none"` nếu không có bộ tham chiếu.
- [ ] `[preprocess.paths]` cũng trỏ đúng `datasets/BEGAD_Dataset`/`datasets/preprocessed_dataset` của dataset mới (nếu chạy preprocessor).
- [ ] Đã chạy đoạn lệnh ở mục A.2.5: mọi người thật đều có khoá, và danh sách tên không có khoá chỉ còn recording test.
- [ ] `name_regex`, `default_prefix`, `listed_prefixes` và `prefix_alias` khớp với cách đặt tên của dataset mới.
- [ ] `second_visit_regex` đúng với cách đánh dấu lần đo thứ hai.
- [ ] Tên cột trong `[participants]`, `[pairs] columns` và `[cogdata]` khớp với file nguồn.
- [ ] `[groups]` có đủ mọi nhãn nhóm, và `codes` tăng dần theo mức độ bệnh.
- [ ] `[cogdata.columns]` và `[gaze] meta_columns` đồng bộ với nhau.
- [ ] `[tasks] media_types` và `expected_names` đúng với paradigm.
- [ ] `--only metadata`: `build_report.csv` không còn dòng `error`, và đã soát mọi `warning`.
- [ ] Đã chạy thử `--subjects` trên 3–5 phiên, mở file gaze và WAV ra xem.
- [ ] `--only align`: độ lệch nhỏ, nghĩa là `t0_field` đúng.
- [ ] Đã build đầy đủ và kiểm tra số phiên trong `participants.csv` cùng các ghi chú trong `README.md` tự sinh.

---

# Phần B — `[preprocess]` trong `config.toml`: lọc event gaze

Bước này đọc các file event gaze do builder tạo ra, áp dụng các bộ lọc cố định, gắn nhãn task/trial và ghi ra một file CSV cho mỗi phiên cùng các bảng QC. Code: `src/preprocessed/preprocess.py`. Config: bảng `[preprocess]` trong `config.toml`. Test: `src/preprocessed/tests/test_preprocess.py`.

## B.1. Vị trí trong pipeline

```
BEGAD_Original/
├── config.toml                     # Phần A (builder) + [preprocess] (Phần B)
├── datasets/
│   ├── BEGAD_Dataset/              # input chính của preprocessor (builder tạo ra)
│   │   ├── participants.csv
│   │   └── gaze_dataset/{file/<session_id>.csv, columns.csv}
│   ├── original_dataset/           # chỉ đọc: tham chiếu + bảng người tham gia
│   │   ├── 20250305/BEGAD_ETRA25_<id>.csv
│   │   ├── participants_20250305.csv
│   │   ├── BEGAD_longitudinal_pairs.xlsx
│   │   └── COGDATA_20260930.csv
│   └── preprocessed_dataset/       # output
└── src/preprocessed/
    ├── preprocess.py
    └── tests/test_preprocess.py
```

Preprocessor chỉ đọc `original_dataset/20250305/`; các file participants/pairs/COGDATA trong cùng thư mục là input của builder (xem Phần A).

- Nguồn chính: `datasets/BEGAD_Dataset/gaze_dataset/file/<session_id>.csv` — mỗi dòng là một Fixation hoặc Saccade, đã có sẵn cột `start_*`/`end_*`.
- Nguồn phụ: `datasets/original_dataset/20250305/BEGAD_ETRA25_<session_id>.csv` — bản export Tobii cũ, hai dòng cho mỗi event. Chỉ dùng để:
  1. chuyển các phiên được liệt kê trong `[preprocess.sessions] extra_from_original`;
  2. đối chiếu số lượng event và metadata trong `crosscheck_original.csv`.
- Nếu không có `datasets/original_dataset/20250305/`, pipeline vẫn chạy, nhưng `crosscheck_original.csv` sẽ không có dòng dữ liệu và không thể thêm phiên từ nguồn phụ.

## B.2. `[preprocess.paths]`

```toml
[preprocess.paths]
begad_dir = "datasets/BEGAD_Dataset"
original_dir = "datasets/original_dataset"
out_dir = "datasets/preprocessed_dataset"
```

- Đường dẫn tương đối được tính từ **thư mục chứa `config.toml`**, giống builder. Với config mặc định ở gốc project, đó chính là `BEGAD_Original/`.
- `begad_dir` phải chứa:
  - `participants.csv` (metadata theo phiên, cột `session_id`, `group`, `visit`, …);
  - `gaze_dataset/file/*.csv`;
  - `gaze_dataset/columns.csv` (mô tả cột, dùng khi chuyển định dạng 2-row).
- `original_dir` phải chứa `20250305/BEGAD_ETRA25_*.csv` nếu muốn dùng `extra_from_original` hoặc crosscheck. Với BEGAD, thư mục này còn chứa `participants_20250305.csv`, file pairs và COGDATA cho builder. Đường dẫn tuyệt đối cũng được chấp nhận.
- `out_dir` bị tạo nếu chưa có. `--out` ghi ra thư mục khác; nếu dùng `--sessions` thì bắt buộc phải có `--out`. Đường dẫn `--out` tương đối được tính từ thư mục đang đứng, nên hãy chạy lệnh từ gốc project.

## B.3. `[preprocess.sessions]`: chọn phiên và loại trừ

```toml
[preprocess.sessions]
extra_from_original = []

[preprocess.sessions.exclude]
"BEG-243" = "Group=-11, unknown diagnosis, not in analysis list"

[preprocess.sessions.exclude_prefix]
"NPH-" = "NPH cohort, not in analysis"
```

- **Danh sách chính** là tất cả file `*.csv` trong `begad_dir/gaze_dataset/file/`. Mỗi phiên chỉ có một nguồn; nếu một ID vừa có file chính vừa có trong `extra_from_original`, nguồn chính thắng và một cảnh báo được in ra stderr.
- `extra_from_original`: các ID **chỉ** có trong `original_dir/20250305`. Chúng được chuyển từ định dạng 2 dòng/event sang schema của file chính (xem B.6). Nếu ID không có file gốc, phiên bị bỏ qua với cảnh báo.
- `[preprocess.sessions.exclude]`: loại trừ chính xác theo `session_id`, kèm lý do ghi vào `excluded_sessions.csv`.
- `[preprocess.sessions.exclude_prefix]`: loại trừ theo prefix. Phép khớp là `str.startswith` **phân biệt hoa thường**, nên phải khai báo đủ các biến thể, ví dụ cả `"NPH-"` và `"Nph-"`.
- **Tự động loại trừ:** phiên có `group` trong `participants.csv` không thuộc `CN`/`MCI`/`AD` (ví dụ `UNKNOWN`) bị loại. Áp dụng cho mọi nguồn.
- Các phiên trong `participants.csv` nhưng không có file gaze ở bất kỳ nguồn nào được ghi vào `excluded_sessions.csv` với lý do `no gaze file in any source`.
- Các ID chỉ có trong `original_dataset`, không nằm trong danh sách chính và không có trong `extra_from_original`, được ghi vào `excluded_sessions.csv` với lý do `only in original_dataset, not in session set` (trừ khi khớp prefix hoặc exclusion ở trên).
- Với BEGAD hiện tại, `extra_from_original = []` vì BEG-214 đã có gaze file chính trong `datasets/BEGAD_Dataset` (bản rebuild 01/12/2026). Cấu hình này cho 203 phiên được xử lý và 13 dòng trong `excluded_sessions.csv`.

## B.4. `[preprocess.filters]`: các bộ lọc event

```toml
[preprocess.filters]
event_types = ["Fixation", "Saccade"]
pupil_min = 0.0
validity_max = 1
```

- `event_types`: chỉ giữ các loại event này. Mọi loại khác bị drop với lý do `invalid_event_type`.
- Một mẫu pupil được coi là dùng được khi `pupil > pupil_min` (so sánh **chặt**) và `validity <= validity_max` (thang Tobii 0–4). Event được giữ nếu **ít nhất một mắt** hợp lệ ở mẫu start hoặc mẫu end. Nếu không, drop với lý do `no_valid_pupil`.

Thứ tự áp dụng và ý nghĩa từng lý do (mỗi event chỉ nhận lý do đầu tiên nó vi phạm):

| # | `drop_reason` | Event bị drop khi |
|---|---|---|
| a | `invalid_event_type` | `event_type` không nằm trong `event_types`. |
| b | `invalid_timestamp` | `start_ms`, `end_ms` hoặc `duration_ms` không phải số hữu hạn, hoặc âm, hoặc `end_ms < start_ms`. |
| c | `duplicate` | Trùng một dòng đã giữ, hoặc trùng bộ `(session_id, event_type, event_index, start_ms)`. Chỉ các dòng đã qua (a) và (b) mới tham gia kiểm tra; dòng đầu được giữ. |
| d | `missing_xy` | Fixation thiếu `fix_x_mcs`/`fix_y_mcs` hữu hạn; Saccade thiếu một trong bốn cột `start_/end_gaze_point_{x,y}_adcs_px`. |
| e | `no_valid_pupil` | Không mắt nào hợp lệ ở cả mẫu start và end (định nghĩa như trên). |

Các giá trị **không** bị sửa: không nội suy, không làm mượt, không loại outlier. Mọi ô được giữ nguyên văn bản như file nguồn (trừ các cột số nguyên của phiên chuyển từ bản 2-row được chuẩn hoá, xem B.6).

Các cột được thêm vào mỗi file event (không drop):

| Cột | Ý nghĩa |
|---|---|
| `task_id`, `trial_id` | Nhãn task/trial suy ra từ `task_idx`/`task_name` (xem B.6). |
| `pupil_left_valid`, `pupil_right_valid` | Hai mắt có ít nhất một mẫu hợp lệ (start hoặc end) hay không. |
| `xy_out_of_bounds` | Toạ độ nằm ngoài biên (xem B.5). Chỉ flag, không drop. |
| `ts_non_monotonic` | `start_ms` nhỏ hơn event đã giữ ngay trước đó. Chỉ flag. |
| `source` | `BEGAD_Dataset` hoặc `original_20250305`. |

Ngoài ra `qc_summary.csv` có `n_ts_non_monotonic`, `n_overlaps` (event bắt đầu trước khi event trước kết thúc) và `n_one_eye_valid` (chỉ một mắt hợp lệ).

## B.5. `[preprocess.screen]`: biên toạ độ ADCS

```toml
[preprocess.screen]
width = 1920
height = 1080
```

- Toạ độ MCS (`fix_*_mcs`, `start_/end_gaze_point_*_mcs_px`) được so với **kích thước media của chính endpoint** (`start_media_width/height`, `end_media_width/height`). Điểm fixation dùng media của mẫu start. Biên là 0-based: ngoài nếu `x < 0`, `y < 0`, `x >= width` hoặc `y >= height`.
- Toạ độ ADCS (`start_/end_gaze_point_*_adcs_px`) được so với `width`/`height` ở đây, cũng 0-based.
- Đặt `width = 0` và `height = 0` để **tắt** kiểm tra ADCS; kiểm tra MCS vẫn chạy.
- Đây chỉ là cờ `xy_out_of_bounds`; event không bị drop.

## B.6. `[preprocess.tasks]` và nhãn task/trial

```toml
[preprocess.tasks]
names = ["Instruction Element", "KD_demo_highres.png", "Instruction Element 2",
         "KD_1_highres.png", "KD_2_highres.png", "KD_3_highres.png",
         "Instruction Element", "lukeminen_harj.png", "Instruction Element",
         "lukeminen_1.png", "Instruction Element 2"]
```

- `names[i]` là tên stimulus ứng với `task_idx = i` trong `BEGAD_Dataset`. Danh sách này **chỉ được dùng khi chuyển phiên từ `original_dataset` 2-row**, vì file 2-row chỉ có `Task` dạng số; file chính đã có sẵn `task_name`.
- Với mọi phiên, `task_id`/`trial_id` được suy ra từ `task_name`:
  - `KD_*.png` (kể cả `_highres`) → `task_id = "KD"`, `trial_id` là tên bỏ đuôi `.png`/`_highres.png`;
  - `lukeminen_*.png` → `task_id = "reading"`, `trial_id` tương tự;
  - `Instruction Element*` → `task_id = "instruction"`, `trial_id = ""`;
  - `task_idx = -1` hoặc tên rỗng → `task_id = "none"`, `trial_id = ""`.
- **Tên task khác các mẫu trên sẽ làm pipeline dừng với `ValueError`.** Nếu paradigm mới dùng tên stimulus khác, phải sửa `label_task()` trong `preprocess.py`, không chỉ sửa config.
- Khi chuyển phiên 2-row, code còn kiểm tra `MediaName` của bản gốc có khớp `names[Task]` không; số lần lệch được ghi ở cột `n_task_medianame_mismatch` trong `participants.csv`.
- Hai dòng của một event được ghép theo **cặp dòng liên tiếp cùng `GazeEventType` và cùng event index**, không dựa vào `Final=False/True` (event một mẫu có thể có hai dòng `Final=True`). Dòng đầu cho `start_*`, dòng sau cho `end_*`.
- Nếu event cuối cùng chỉ có một dòng, `end_ms` để trống và event đó bị drop với lý do `invalid_timestamp`; vì vậy số event giữ lại có thể ít hơn bản gốc 1 event.
- Dấu thập phân dạng phẩy được đổi thành dấu chấm. Các cột số nguyên được chuẩn hoá (ví dụ `1.00000` → `1`).
- Ba cột `amplitude_deg`, `absolute_direction_deg`, `relative_direction_deg` không có trong bản 2-row nên để trống, không được tính lại. Ghi chú này nằm ở cột `conversion_note` của `participants.csv`.

## B.7. `[preprocess.groups]`

```toml
[preprocess.groups]
code_to_group = { "0" = "CN", "1" = "MCI", "2" = "AD" }
```

- `code_to_group` được dùng **chỉ trong `crosscheck_original.csv`**: mã `Group` trong bản export 2-row được đổi sang nhãn để so với `group` của phiên trong `BEGAD_Dataset`.
- Nhãn nhóm dùng cho việc loại trừ phiên lấy trực tiếp từ `participants.csv` (B.3); không cần bảng nhãn riêng ở đây.

## B.8. Output và cách kiểm tra

Chạy đầy đủ:

```bash
uv run python src/preprocessed/preprocess.py
uv run pytest src/preprocessed/tests -q
```

Chạy thử một vài phiên ra thư mục tạm (bắt buộc phải có `--out` khác output mặc định):

```bash
uv run python src/preprocessed/preprocess.py --sessions BEG-101 BEGAD-001 --out /tmp/prep_subset
```

Output:

| File | Nội dung |
|---|---|
| `file/<session_id>.csv` | Event đã lọc. Cột = cột của file chính + các cột thêm ở B.4. |
| `participants.csv` | Metadata của `datasets/BEGAD_Dataset/participants.csv` + `source`, `n_task_medianame_mismatch`, các cột đếm `n_*`, và `conversion_note`. |
| `qc_summary.csv` | Một dòng/phiên: `session_id`, `source`, `n_events_in`, `n_events_out`, số event theo từng `drop_reason`, `n_ts_non_monotonic`, `n_overlaps`, `n_xy_out_of_bounds`, `n_one_eye_valid`. |
| `dropped_events.csv` | Mọi event bị drop: `session_id`, `event_type`, `event_index`, `start_ms`, `drop_reason`. |
| `excluded_sessions.csv` | Phiên không được xử lý: `session_id`, `reason`, `where` (`BEGAD_Dataset`, `original_20250305`, `participants.csv` hoặc `config`). |
| `crosscheck_original.csv` | So sánh với bản `BEGAD_ETRA25` cho các phiên lấy từ nguồn chính: nhóm, visit, RealTag, số Fixation/Saccade và các cột `diff_*`, `counts_match`. Nếu không có `datasets/original_dataset/`, file này rỗng (không có dòng dữ liệu). |

Điều cần kiểm tra sau một lần chạy:

1. `participants.csv` có đúng số phiên mong đợi, và `source` đúng với nguồn từng phiên.
2. `qc_summary.csv`: `n_events_in = n_events_out + Σ n_<drop_reason>` cho mọi dòng.
3. `dropped_events.csv`: lý do drop tập trung ở `missing_xy`/`no_valid_pupil`; nếu có `invalid_event_type` hoặc `invalid_timestamp` hàng loạt, kiểm tra định dạng input.
4. Nếu có `datasets/original_dataset/`: `crosscheck_original.csv` phải có `counts_match = True` cho mọi dòng (số Fixation/Saccade khớp bản tham chiếu).
5. So sánh với một lần chạy trước: các phiên không đổi nguồn phải giống **byte-for-byte**.

## B.9. Checklist khi đổi sang dataset mới

- [ ] `[preprocess.paths]` trỏ đúng `datasets/BEGAD_Dataset`, `datasets/original_dataset` và thư mục output mới.
- [ ] `begad_dir` trỏ đúng `datasets/BEGAD_Dataset` mới; `participants.csv` có cột `session_id` và `group`.
- [ ] Mọi file trong `gaze_dataset/file/` có **cùng header**; header khác sẽ làm pipeline dừng.
- [ ] `columns.csv` đúng mô tả cột của file chính (dùng khi chuyển phiên 2-row).
- [ ] `original_dir` trỏ đúng bộ `20250305` nếu muốn crosscheck hoặc dùng `extra_from_original`; nếu không có, để trống danh sách extras.
- [ ] `[preprocess.sessions]` loại trừ đúng các nhóm ngoài phân tích; kiểm tra lại `excluded_sessions.csv`.
- [ ] `[preprocess.tasks] names` khớp `task_idx` của dataset mới, và `label_task()` xử lý được mọi `task_name` (nếu không, pipeline dừng).
- [ ] `[preprocess.filters] pupil_min`/`validity_max` đúng thang validity của thiết bị.
- [ ] `[preprocess.screen] width/height` đúng độ phân giải; đặt 0 nếu không muốn kiểm tra ADCS.
- [ ] Đã chạy `--sessions` trên vài phiên ra `/tmp`, mở file event ra xem.
- [ ] Chạy đầy đủ, kiểm tra `qc_summary.csv`, `dropped_events.csv`, `excluded_sessions.csv`.
- [ ] Nếu có bộ tham chiếu: mọi dòng trong `crosscheck_original.csv` có `counts_match = True`.

---

# Phần C — `[features]` trong `config.toml`: trích xuất đặc trưng gaze

## C.1. Vị trí trong pipeline

```
datasets/preprocessed_dataset/file/<session_id>.csv
        + datasets/preprocessed_dataset/participants.csv
        ↓  src/features/features.py
datasets/features/participant_features.csv, feature_dictionary.csv, features_run_report.md
```

Bước này chỉ đọc dữ liệu đã có trong `datasets/`; không đọc `BEGAD_Raw/` và không phụ thuộc BEGAD_v1. Danh mục 970 đặc trưng (định nghĩa, công thức, đơn vị, input) nằm trong `src/features/features.yaml` và được mô tả chi tiết ở **[docs/features.md](features.md)**.

## C.2. `[features.paths]`

| Key | Giá trị hiện tại | Ý nghĩa |
|---|---|---|
| `events_dir` | `datasets/preprocessed_dataset/file` | Thư mục chứa `<session_id>.csv` (một dòng/event). Mỗi phiên trong `participants_csv` phải có file tương ứng. |
| `participants_csv` | `datasets/preprocessed_dataset/participants.csv` | Chỉ đọc 6 cột metadata: `session_id`, `subject_id`, `visit`, `group`, `group_code`, `used_in_analysis`. |
| `spec` | `src/features/features.yaml` | Catalogue: 177 họ đặc trưng theo task + 21 đặc trưng chung, hình học kích thích, ngưỡng chuyển tiếp. |
| `out_dir` | `datasets/features` | Thư mục output mặc định. |

Đường dẫn tương đối được tính từ thư mục chứa `config.toml`. Nếu thiếu một key, chương trình dừng với `ERROR: config [features.paths] is missing ...`.

## C.3. Chạy

```bash
uv run python src/features/features.py --config config.toml                 # đầy đủ
uv run python src/features/features.py --sessions BEG-101 --out /tmp/feat_subset
uv run pytest src/features/tests -q
```

- `--config` mặc định là `config.toml` ở gốc project (tính theo vị trí script).
- `--sessions` chạy một tập con. Bắt buộc phải có `--out`, và `--out` không được trỏ vào `out_dir` mặc định (tránh ghi đè output đầy đủ).
- `--out` có thể dùng cho cả lần chạy đầy đủ để ghi ra thư mục khác.
- Danh sách phiên con giữ thứ tự trong `participants.csv`, không theo thứ tự gõ trên dòng lệnh.
- Phiên không có trong `participants.csv`, thiếu file event, hoặc thiếu cột event bắt buộc sẽ dừng với `ERROR:` và exit code 2; không ghi output dở dang.

## C.4. Output và điều kiện kiểm tra

| File | Nội dung |
|---|---|
| `participant_features.csv` | 203 × 976: 6 cột metadata + 970 đặc trưng, theo thứ tự YAML. `group_code` là số nguyên. |
| `feature_dictionary.csv` | 970 dòng × 9 cột: `name, family, scope, task, formula, unit, required_inputs, min_events, missing_value_handling`. |
| `features_run_report.md` | Thời điểm chạy, hash của config/spec/script, đường dẫn input, số dòng/cột, số cột theo task, thống kê NaN, số giá trị inf, top cột nhiều NaN. |

Điều kiện sau một lần chạy:

1. `participant_features.csv` có đúng 976 cột; 970 cột đặc trưng trùng khớp `feature_dictionary.csv`.
2. Không có cột đặc trưng toàn NaN; không có giá trị vô cực (writer từ chối ghi nếu có inf).
3. Số dòng bằng số dòng của `participants.csv` (203 ở lần chạy đầy đủ).
4. Chạy lại cùng config và cùng input cho ra hai file CSV giống hệt nhau (báo cáo có timestamp nên chỉ dùng để đối chiếu nội dung).
5. Metadata (`group`, `group_code`, `mmse`, …) chỉ được ghép sau khi tính đặc trưng; `read_events` chỉ đọc 32 cột event, và `compute_session_features` từ chối mọi cột ngoài danh sách này.

## C.5. Checklist khi đổi sang dataset mới

- [ ] `[features.paths] events_dir` trỏ đúng thư mục `file/` của bộ preprocessed mới.
- [ ] `participants_csv` có đủ 6 cột metadata và `group_code` chuyển được sang số nguyên.
- [ ] Mọi `session_id` trong `participants.csv` có file `<session_id>.csv` trong `events_dir`.
- [ ] Mọi file event có đủ 32 cột trong `EVENT_COLUMNS` (xem docs/features.md mục 2.1).
- [ ] `spec` trỏ đúng catalogue; `n_columns_total` trong YAML khớp số cột sinh ra (970).
- [ ] Nếu dùng task mới hoặc kích thích mới: cập nhật `globals.input.tasks` và `globals.stimulus_geometry` trong YAML, cùng danh sách task trong `src/features/features.py` nếu có hard-code.
- [ ] Chạy `--sessions` trên vài phiên ra `/tmp`, kiểm tra số cột, NaN và báo cáo.
- [ ] Chạy đầy đủ, kiểm tra `features_run_report.md` và `feature_dictionary.csv`.

---

# Phần D — `[roi]` trong `config.toml`: ROI trên ảnh kích thích

## D.1. Vị trí trong pipeline

```
datasets/BEGAD_Dataset/stimuli/*.png + stimuli.csv
        ↓  src/ROI/roi.py  (tham số: src/ROI/roi.yaml)
datasets/ROI/rois/<ảnh>.csv, rois.csv, overlays/<ảnh>.png, roi_run_report.md
```

Bước này chỉ đọc ảnh kích thích trong `datasets/`. Phương pháp tách ROI và mô tả cột output: **[docs/ROI.md](ROI.md)**.

## D.2. `[roi.paths]`

| Key | Giá trị hiện tại | Ý nghĩa |
|---|---|---|
| `stimuli_dir` | `datasets/BEGAD_Dataset/stimuli` | Chứa các PNG liệt kê trong `roi.yaml` và `stimuli.csv` (dùng để kiểm tra kích thước PNG = kích thước MCS). |
| `spec` | `src/ROI/roi.yaml` | Danh sách ảnh → phương pháp (`kd`, `kd_demo`, `text`) và mọi ngưỡng tách/nới. |
| `out_dir` | `datasets/ROI` | Thư mục output mặc định. |

Thiếu một key thì chương trình dừng với `ERROR: config [roi.paths] is missing ...` (exit code 2). Ảnh khai báo trong `roi.yaml` mà không có trong `stimuli_dir` cũng dừng với `ERROR:`. Nếu kích thước PNG khác `stimuli.csv`, chương trình in `WARNING:` và ghi vào `roi_run_report.md` nhưng vẫn ghi output.

## D.3. Chạy

```bash
uv run python src/ROI/roi.py --config config.toml
uv run python src/ROI/roi.py --out /tmp/roi_test --no-overlays
uv run pytest src/ROI/tests -q
```

## D.4. Checklist khi đổi sang bộ ảnh mới

- [ ] `stimuli_dir` trỏ đúng thư mục ảnh; tên ảnh trong `roi.yaml` (mục `stimuli`) trùng tên file và trùng `media_name` trong `stimuli.csv`.
- [ ] Mỗi ảnh được gán đúng phương pháp. Thẻ có đường chéo/mũi tên dùng `kd_demo`.
- [ ] Chạy rồi mở `overlays/` để kiểm tra bằng mắt. Nếu chữ số bị tách đôi hoặc gộp hàng, chỉnh `kd.row_gap`, `kd.min_height`; nếu từ bị gộp/tách sai, chỉnh `text.word_gap`.
- [ ] Cập nhật số chữ số/số từ mong đợi trong `src/ROI/tests/test_roi.py`.

---

# Phần E — `[roi_features]` trong `config.toml`: 198 đặc trưng theo ROI

## E.1. Vị trí trong pipeline

```
datasets/preprocessed_dataset/file/<session_id>.csv + participants.csv
datasets/ROI/rois.csv
src/features/features.yaml                    (catalogue, chỉ đọc)
        ↓  src/ROI_Features/roi_features.py  (hàm: roi_feature_funcs.py; quy tắc: roi_features.yaml)
datasets/ROI_Features/<ảnh>.csv, roi_feature_dictionary.csv, roi_features_run_report.md
```

Chạy sau preprocessor và sau `src/ROI/roi.py`. Bước này không cần `datasets/features/`; file đó chỉ được test dùng để so sánh. Phương pháp, quy tắc gán event và cách đọc kết quả: **[docs/ROI_Features/roi_features.md](ROI_Features/roi_features.md)**.

## E.2. `[roi_features.paths]`

| Key | Giá trị hiện tại | Ý nghĩa |
|---|---|---|
| `events_dir` | `datasets/preprocessed_dataset/file` | `<session_id>.csv`; chỉ đọc 32 cột event (`features.EVENT_COLUMNS`). |
| `participants_csv` | `datasets/preprocessed_dataset/participants.csv` | Danh sách phiên và 6 cột metadata. |
| `rois_csv` | `datasets/ROI/rois.csv` | Hộp ROI (output Phần D). |
| `features_spec` | `src/features/features.yaml` | Catalogue 177 họ task + 21 đặc trưng chung (chỉ đọc). Code dừng nếu không đủ 198 tên duy nhất. |
| `spec` | `src/ROI_Features/roi_features.yaml` | Ảnh → task, cấp ROI, loại hộp, cách gán saccade, quy tắc khoảng trống, trần ngưỡng số event (`min_events_cap`, hiện là 2), `apply_all_families`, định dạng số. |
| `out_dir` | `datasets/ROI_Features` | Thư mục output mặc định. |

Thiếu key thì chương trình dừng với `ERROR: config [roi_features.paths] is missing ...` (exit code 2). Một số lỗi khác cũng dừng với `ERROR:` và không ghi output: phiên không có trong `participants.csv`, thiếu file event, ảnh trong `rois.csv` không có task trong `roi_features.yaml`, giá trị không hợp lệ trong `roi_features.yaml`, hoặc có giá trị vô cực.

## E.3. Chạy

```bash
uv run python src/ROI_Features/roi_features.py --config config.toml
uv run python src/ROI_Features/roi_features.py --sessions BEG-101 --out /tmp/roi_feat --workers 1
uv run pytest src/ROI_Features/tests -q
```

`--sessions` bắt buộc phải có `--out` khác `out_dir`. `--workers` mặc định bằng số CPU.

## E.4. Checklist khi đổi dataset

- [ ] Đã chạy preprocessor và `src/ROI/roi.py` cho dataset mới.
- [ ] `stimulus_to_task` trong `roi_features.yaml` phủ mọi `stimulus` của `rois.csv`, và task id trùng `trial_id` của file event và `globals.input.tasks` trong `features.yaml`.
- [ ] `stimulus_geometry` trong `features.yaml` đúng cho ảnh mới (các hàm dùng nó cả ở mức ROI).
- [ ] Nếu sửa hàm trong `src/features/features.py`, sửa tương ứng trong `src/ROI_Features/roi_feature_funcs.py` (bản sao, không tự cập nhật). Test `test_whole_task_roi_equals_task_features` sẽ báo lệch.
- [ ] Đọc `roi_features_run_report.md`: tỉ lệ ROI được ghé, và các đặc trưng hầu như toàn NaN.
