# Hướng dẫn sửa `config.toml`

Tài liệu này giải thích từng mục trong `config.toml` và cách sửa chúng khi chạy builder trên một folder dữ liệu raw mới. Phần quan trọng nhất là **prefix và ID** (mục 2), vì nếu sai ở đây thì các phiên không tìm được recording, hoặc bị ghép nhầm recording.

Quy trình chung khi đổi dataset:

1. Copy `config.toml` thành `config_<ten>.toml`.
2. Sửa `[paths]` (mục 1).
3. Xem trước các ID mà code đọc ra từ tên recording (mục 2.5) rồi chỉnh `[ids]`.
4. Chạy bước metadata và đọc `build_report.csv` (mục 9).
5. Thêm `[recording_overrides]` hoặc alias cho những trường hợp còn lại (mục 3).
6. Build đầy đủ.

---

## 1. `[paths]`: đường dẫn

```toml
[paths]
db = "NEW_Raw/database.db3"              # SQLite của Tobii Studio
tsv_dir = "NEW_Raw/exported_data"        # thư mục chứa *.tsv export
tsv_prefix = "Proj_Test_"                # chỉ để ghi chú, code không dùng (xem bên dưới)
sounds_dir = "NEW_Raw/Sounds"            # *.asf
images_dir = "NEW_Raw/IMAGE"             # *.png của stimulus
participants_csv = "NEW_Participant/participants.csv"
pairs_xlsx = "NEW_Participant/pairs.xlsx"
cogdata_csv = "NEW_Participant/COGDATA.csv"
out_dir = "NEW_Dataset"
reference_dir = "none"                   # không có bộ tham chiếu → các test so sánh tự skip
reference_pattern = "BEGAD_ETRA25_{session_id}.csv"
```

- Mọi đường dẫn tương đối được tính từ **thư mục chứa file config**, không phải thư mục bạn đang đứng khi chạy lệnh.
- `tsv_dir` và `out_dir` nên nằm bên trong thư mục chứa config. Code ghi đường dẫn TSV dưới dạng tương đối so với thư mục đó, nên một `tsv_dir` tuyệt đối nằm ngoài sẽ gây lỗi.
- **`tsv_prefix` không ảnh hưởng gì.** Code đọc mọi `*.tsv` trong `tsv_dir`, lấy `RecordingName` và `RecordingDuration` ở dòng dữ liệu đầu tiên của file, rồi ghép với recording trong database có cùng tên và thời lượng chênh nhau tối đa `match_tolerance_ms`. Vì vậy đổi tên file TSV không làm hỏng việc ghép. Ngược lại, file nào thiếu hai cột trên sẽ không ghép được.
- Hiện **không có tuỳ chọn để bỏ hẳn** file pairs hay COGDATA. Nếu dataset mới không có follow-up, tạo một file xlsx chỉ có dòng tiêu đề với đúng các cột khai báo trong `[pairs] columns`. Nếu không có điểm nhận thức, tạo một CSV có cột ID, cột tag và các cột trong `[cogdata.columns]` nhưng không có dòng dữ liệu nào; khi đó mọi cột điểm sẽ là NaN.

---

## 2. `[ids]`: prefix và cách nhận diện ID (quan trọng nhất)

### 2.1. Code nhận diện ID như thế nào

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

### 2.2. `name_regex` và `default_prefix`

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

### 2.3. `[ids.prefix_alias]`

```toml
[ids.prefix_alias]
BEGAD = "BEGAT"
```

Bảng này dùng khi **cùng một người** được viết với prefix khác nhau ở hai nơi. Với BEGAD, file participants ghi `BEGAD-xxx` nhưng tên recording lại là `BEGAT-xxx`. Mình đã xác nhận đây là cùng người vì thời lượng recording khớp với bộ tham chiếu.

- Alias được áp lên **cả hai phía**: tên recording và ID người tham gia. Như vậy `BEGAD-001` (participants), `BEGAT-001` (recording) và `BEGAD019 II` (recording) đều có prefix `BEGAT` sau khi chuẩn hoá.
- Khoá viết bằng chữ hoa, vì prefix đã được đổi sang chữ hoa trước khi tra bảng.
- `session_id` trong đầu ra vẫn giữ nguyên ID gốc của file participants (ví dụ `BEGAD-001`). Alias chỉ dùng để tìm recording.
- Có thể khai báo nhiều cặp, ví dụ `{ CTRL = "CO", PAT = "MCI" }`. Bảng này **không đổi chuỗi**: alias A → B và B → C không tạo thành A → C.

### 2.4. `listed_prefixes` và `second_visit_regex`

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

### 2.5. Xem trước khoá của mọi recording trước khi build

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

Với BEGAD, lệnh cho 199 `BEG`, 44 `BEGCO`, 23 `BEGAT`, 20 `BEGMCI`, 4 `BEGNPH` và 55 recording không có khoá. Mục cần soát kỹ là danh sách tên **không có khoá**. Trong đó có thể có người thật. Ví dụ `BEGMCI 1.8.2018 SK` thực ra là BEGMCI-005, nhưng tên không có số nên phải chỉ định tay bằng override (mục 3).

Có thể kiểm tra từng tên một bằng:

```bash
uv run python -c "import sys; sys.path.insert(0,'src'); from begad_original.build_dataset import load_config, parse_name; c=load_config('config_<ten>.toml'); print(parse_name('ABC-012 II', c))"
```

---

## 3. `[resolution]` và `[recording_overrides]`: một người có nhiều recording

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
| `name` | Tên recording trong database (cột Name), viết đúng từng ký tự. Lấy từ lệnh ở mục 2.5 hoặc từ `build_report.csv`. |
| `duration_ms` | Chỉ cần khi có nhiều recording **cùng tên**. Override phải khớp đúng 1 recording, sai số theo `match_tolerance_ms`. |
| `key_mismatch_ok = true` | Cho phép recording có khoá khác khoá của phiên, hoặc không có khoá. |
| `allow_short = true` | Cho phép recording ngắn hơn `min_duration_s`. |
| `allow_second_visit = true` | Cho phép dùng recording lần đo thứ hai làm baseline. |

Nếu override không khớp đúng 1 recording hoặc không qua các kiểm tra trên, phiên đó **không được gán recording nào** và report có dòng `error`.

Một recording không bao giờ được gán cho hai phiên. Nếu xảy ra, phiên xử lý sau bị bỏ trống và report có dòng `error ... already assigned to ...`.

---

## 4. Các file người tham gia

### 4.1. `[participants]`

```toml
[participants]
id_col = "participant_id"     # cột ID, giá trị trở thành session_id của baseline
group_col = "group_label"     # cột nhãn nhóm
```

Mỗi dòng trong file là một phiên baseline, với `used_in_analysis = True`.

### 4.2. `[pairs] columns`: file cặp baseline ↔ follow-up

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

### 4.3. `[groups]`

```toml
[groups]
label_map = { CO = "CN", Control = "CN", CN = "CN", MCI = "MCI", AD = "AD" }
unknown = "UNKNOWN"
codes = { CN = 0, MCI = 1, AD = 2 }
```

- `label_map` ánh xạ nhãn trong file sang nhãn đầu ra, không phân biệt hoa thường và bỏ khoảng trắng hai đầu. Nhãn nào không có trong bảng sẽ thành `unknown`.
- `codes` cho ra `group_code`. Cột `converter` trong `longitudinal_pairs.csv` bằng True khi mã ở follow-up **lớn hơn** mã ở baseline. Vì vậy hãy đánh mã theo thứ tự mức độ bệnh tăng dần.

Ví dụ thêm nhóm NPH: `label_map = { ..., NPH = "NPH" }` và `codes = { CN = 0, MCI = 1, AD = 2, NPH = 3 }`. Lưu ý là với cách đánh mã này, một người chuyển từ AD sang NPH cũng bị tính là converter.

### 4.4. `[cogdata]`: điểm nhận thức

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

### 4.5. `[sex]`

```toml
[sex]
labels = { "0" = "female", "1" = "male" }
```

Khoá là mã viết dưới dạng chuỗi. Mã không có trong bảng sẽ cho `sex_label` = NaN.

---

## 5. `[tasks]`: các stimulus của paradigm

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

---

## 6. `[gaze]`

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
| `meta_columns` | | Các cột metadata chép vào mỗi file gaze. Xem mục 4.4. |

---

## 7. `[sound]`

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

---

## 8. `[events.names]`

Bảng ánh xạ mã `EventData.EventType` của Tobii sang tên sự kiện. Mã không có trong bảng vẫn được giữ trong `events.csv`, với `event_name = "unknown"`. Để xem các mã mà project mới dùng:

```bash
uv run python -c "import sqlite3; c=sqlite3.connect('file:NEW_Raw/database.db3?mode=ro', uri=True); print(c.execute('SELECT EventType, COUNT(*), MIN(TextData) FROM EventData GROUP BY 1').fetchall())"
```

---

## 9. Đọc `build_report.csv` sau khi chạy metadata

```bash
uv run python -m begad_original.build_dataset --config config_<ten>.toml --only metadata --overwrite
uv run python -c "import pandas as pd; r=pd.read_csv('NEW_Dataset/build_report.csv'); print(r[r.level!='info'].to_string())"
```

| Thông báo | Nguyên nhân | Cách sửa |
|---|---|---|
| `ID cannot be normalised` | ID trong participants hoặc pairs không khớp `name_regex` | Sửa `name_regex` (mục 2.2) |
| `no usable recording for key (X, n) (0 raw candidates)` | Không có recording nào cùng khoá | Kiểm tra prefix và alias (mục 2.3), xem danh sách tên không có khoá (mục 2.5), hoặc thêm override |
| `no usable recording ... (k raw candidates)` | Có recording nhưng tất cả đều quá ngắn hoặc là lần đo thứ hai | Hạ `min_duration_s`, hoặc dùng override kèm `allow_short` / `allow_second_visit` |
| `duplicate decision: ... reason: latest ...` (info) | Quy tắc mặc định đã chọn một trong nhiều recording | Kiểm tra lại. Thêm override nếu chọn sai |
| `override ... matches 0/2 recordings` | `name` viết sai, hoặc có nhiều recording cùng tên | Chép đúng tên, thêm `duration_ms` |
| `override ... has ID key ... != session key` | Recording được chỉ định có khoá khác phiên | Thêm `key_mismatch_ok = true` nếu bạn chắc chắn đúng |
| `already assigned to ...` | Hai phiên cùng trỏ tới một recording | Thường do hai ID khác nhau có cùng khoá sau chuẩn hoá, ví dụ `101` và `BEG-101`. Sửa ID hoặc dùng override |
| `TSV ...: no free DB recording` | TSV không ghép được với recording nào trong database | TSV export từ project khác, hoặc tên recording đã bị đổi sau khi export |
| `chosen recording ... has no exported gaze TSV` | Recording có trong database nhưng chưa được export | Export lại từ Tobii Studio, hoặc chấp nhận phiên không có gaze |
| `not in COGDATA` (info) | ID trong COGDATA viết khác | Thêm `[cogdata.cog_id_alias]` (mục 4.4) |
| `baseline group differs` | File participants và file pairs ghi nhóm khác nhau | Sửa file nguồn. Đầu ra lấy nhóm theo file participants |
| `unused raw recording [junk/unlisted/...]` (info) | Các recording không được dùng | Soát nhóm `unlisted`, vì đó có thể là người thật bị thiếu trong file participants |

---

## 10. Checklist khi đổi sang dataset mới

- [ ] `[paths]` trỏ đúng thư mục; `out_dir` là thư mục mới; `reference_dir = "none"` nếu không có bộ tham chiếu.
- [ ] Đã chạy đoạn lệnh ở mục 2.5: mọi người thật đều có khoá, và danh sách tên không có khoá chỉ còn recording test.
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
