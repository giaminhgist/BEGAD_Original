# Đặc trưng gaze theo ROI (198 đặc trưng)

`src/ROI_Features/roi_features.py` tính 198 đặc trưng cho mỗi phiên × ROI và ghi ra `datasets/ROI_Features/`. 198 đặc trưng là 198 mục trong catalogue `src/features/features.yaml`: 177 họ đặc trưng theo task và 21 đặc trưng chung (xem [docs/features.md](../features.md)). ROI lấy từ `datasets/ROI/rois.csv` (xem [docs/ROI.md](../ROI.md)).

## 1. Ý tưởng

Ở mức task, `src/features/features.py` lấy mọi event (Fixation, Saccade) của một task trong một phiên rồi gọi 198 hàm. Ở mức ROI, code gọi **cùng các hàm đó**, nhưng chỉ đưa vào các event được gán cho ROI. Mỗi dòng output là một phiên × một ROI, với 198 cột đặt theo tên mục catalogue, không có hậu tố task: `fix_dur_mean`, `sacc_amp_mean`, `blink_rate_pm`, …

`src/features/` không bị sửa. Các hàm được lấy từ `src/ROI_Features/roi_feature_funcs.py`, là bản sao riêng của `features.py` chỉ khác ở ngưỡng số event tối thiểu (mục 3). `features.yaml` chỉ được đọc làm catalogue (tên, công thức, đơn vị).

Cách làm này được kiểm chứng như sau. Khi "ROI" chứa mọi event của task và không đặt trần ngưỡng, code ROI phải cho ra đúng giá trị `<family>__<task>` của `datasets/features/participant_features.csv`. Trên 4 phiên (BEG-101, BEG-201, BEGMCI-005, BEG-214), 3796/3796 giá trị trùng khớp; test giữ lại kiểm tra này cho BEG-101.

Mọi tham số nằm trong `src/ROI_Features/roi_features.yaml`.

## 2. Gán event vào ROI

**Fixation.** Một fixation thuộc ROI khi điểm (`fix_x_mcs`, `fix_y_mcs`) nằm trong hộp đã nới (`box: padded`), với cạnh trái/trên tính vào hộp còn cạnh phải/dưới thì không: `px0 <= x < px1`, `py0 <= y < py1`. Toạ độ MCS trùng pixel PNG nên không cần đổi. Fixation không có toạ độ không thuộc ROI nào. Có thể dùng hộp sát chữ bằng `box: tight`.

Các hộp đã nới của chữ số/từ trong một ảnh không chồng nhau, nên mỗi fixation thuộc tối đa một ROI chữ số/từ. ROI dòng là hợp các hộp từ của dòng đó, nên một fixation trên văn bản thuộc cả ROI từ lẫn ROI dòng chứa từ đó. Test kiểm tra: tổng fixation của các từ trong một dòng bằng số fixation của ROI dòng.

**Saccade** (`assignment.saccade`):

| Giá trị | Saccade thuộc ROI nào |
|---|---|
| `launch` (mặc định) | ROI của fixation gần nhất **trước** nó trong task, tức ROI mà mắt rời đi. Saccade trước fixation đầu tiên của task không thuộc ROI nào. |
| `landing` | ROI của fixation gần nhất **sau** nó, tức ROI mà mắt đi tới. |
| `start_point` | Mẫu đầu của saccade: `start_gaze_point_*_adcs_px − start_media_pos_*_adcs_px`. |
| `none` | Không gán saccade; các đặc trưng saccade thành NaN. |

Mặc định dùng `launch` vì điểm đầu/cuối saccade là mẫu thô, nhiễu, còn fixation hai bên saccade thì ổn định hơn. Với `launch`, các đặc trưng saccade của ROI mô tả những saccade rời khỏi chữ số/từ đó.

Event của ROI giữ nguyên thứ tự trong task (theo `start_ms`, rồi `end_ms`), giống bước tính đặc trưng task.

## 3. Những chỗ cần quy tắc riêng cho ROI

**Ngưỡng số event tối thiểu** (`min_events_cap: 2`). Mỗi hàm có ngưỡng đếm được đặt cho cả một task. Ví dụ ≥ 10 fixation cho trung bình/tỉ lệ, ≥ 9 transition, ≥ 20 cho skew/kurtosis/entropy, ≥ 50 cho hai đặc trưng chung dạng tương quan. Một ROI chữ số/từ chỉ có khoảng 2 fixation, nên ở mức ROI mọi ngưỡng đếm lớn hơn 2 được hạ xuống 2:
- Trong `roi_feature_funcs.py`, 168 chỗ so sánh số lượng (`len(d) >= 10`, `c.n_trans < 9`, `ok.sum() < 10`, …) được viết thành `_n(c, K)`. Hàm `_n` trả `K` khi không có trần, và trả `min(K, trần)` khi có.
- Ngưỡng ≤ 2 giữ nguyên.
- Không đổi: các ngưỡng theo giá trị (ms, độ, px, ví dụ saccade > 10° là "lớn") và mức tối thiểu bên trong các hàm phụ (`_dfa_alpha` cần ≥ 50 điểm, `_sampen`, `_permutation_entropy`, `_kurtosis`, `_rqa`, `_ellipse`, …). Các đặc trưng dùng những hàm phụ này vẫn có thể NaN ở ROI nhỏ.
- Một mức sàn toán học: `scanpath_recurrence_rate` chia cho n − 2, nên luôn cần ≥ 3 fixation.
- `min_events_cap: null` dùng lại đúng ngưỡng của mức task.

Hệ quả cần nhớ: với 2 giá trị, các thống kê vẫn tính được nhưng rất kém ổn định. CV, SD, percentile từ 2 điểm hầu như chỉ phản ánh hai giá trị đó. Tương quan/xu hướng Spearman từ 2–3 điểm gần như chỉ nhận ±1. Skew/kurtosis với n nhỏ thường ra NaN do công thức. Nên coi những đặc trưng này ở mức ROI là mô tả thô, và lọc theo `n_fix` khi phân tích.


**Khoảng trống giữa các event** (`gaps: adjacent`). Các đặc trưng blink/mất tín hiệu dựa trên khoảng trống giữa hai event liên tiếp (75–500 ms là blink, > 500 ms là mất tín hiệu dài). Danh sách event của một ROI bỏ qua thời gian mắt ở chỗ khác. Vì vậy khoảng trống giữa hai lần ghé ROI là thời gian nhìn nơi khác, không phải blink. Với `adjacent`, chỉ những khoảng trống giữa hai event của ROI **liền nhau trong task** mới được tính. Quy tắc này áp dụng cho:
- 7 hàm task: `blink_dur_cv`, `blink_interval_cv`, `blink_rate_trend`, `blink_burst_rate`, `long_loss_dur_mean`, `long_loss_rate`, `post_blink_fix_dur`;
- 3 hàm chung: `blink_rate_pm`, `blink_dur_mean`, `long_loss_frac`.

Bốn hàm đọc trực tiếp thời gian event (`blink_interval_cv`, `blink_rate_trend`, `blink_burst_rate`, `post_blink_fix_dur`) được viết lại trong `roi_features.py` với cùng công thức, chỉ thêm mặt nạ "liền nhau". Khi mọi event liền nhau, kết quả bằng hàm gốc (đã kiểm ở mục 1). `gaps: literal` tắt quy tắc này.

**Họ đặc trưng chỉ dành cho một số task.** Trong `features.yaml`, 20 họ chỉ dành cho văn bản, 14 họ chỉ dành cho KD, và `long_loss_dur_mean` chỉ dành cho `lukeminen_1`. Với ROI của task khác, các họ này là NaN. `apply_all_families: true` tính mọi họ cho mọi ROI.

**Đặc trưng chung (21).** Hàm phiên được gọi trên event của ROI. Ngoại lệ:
- `total_duration_s` và `total_fixation_count` vốn là tổng qua 6 task. Ở mức ROI, chúng bằng `task_duration_s` và `fix_count` của chính ROI.
- `blink_rate_kd_vs_reading_diff` và `kd_card_movement_similarity` cần nhiều task, nên luôn NaN.

**Giá trị tham chiếu của phiên.** Trung vị pupil của phiên (dùng cho `pupil_rel`, …) và hệ số px/độ của phiên được tính từ mọi event của phiên, giống `features.py`, rồi dùng chung cho mọi ROI của phiên đó.

**Hình học kích thích.** Các hàm dùng `stimulus_geometry` của task (kích thước ảnh, vị trí dòng/hàng, khoảng cách dòng) như ở mức task. Ví dụ, chuẩn hoá theo đường chéo ảnh vẫn dùng đường chéo của cả ảnh, không phải của ROI.

## 4. Đọc kết quả cho đúng

ROI chữ số/từ được ghé thường chỉ có 1–3 fixation (trung vị 2); ROI dòng có trung vị 13 fixation. Với trần ngưỡng 2 (mục 3), trên các dòng có ít nhất một fixation (lần chạy 2026-12-11):

| Cấp ROI | Số đặc trưng có giá trị ở ≥ 50% dòng | ≥ 10% dòng | > 0 dòng |
|---|---|---|---|
| digit | 110 | 146 | 165 |
| word | 111 | 150 | 172 |
| line | 153 | 166 | 181 |

So với ngưỡng gốc của mức task: digit 19 / 24 / 158, word 18 / 26 / 150, line 130 / 157 / 176. Số đặc trưng luôn NaN giảm từ 14 xuống 5.

- 5 đặc trưng luôn NaN:
  - `line_final_fix_count`, `kd_row_transition_mean`, `kd_row_transition_cv`: cần từ hai dòng/hàng trở lên, hoặc một dòng đã đọc hết, mà ROI không có.
  - `blink_rate_kd_vs_reading_diff`, `kd_card_movement_similarity`: đặc trưng chung cần nhiều task.
- Các đặc trưng có giá trị ở dưới 10% số ROI được ghé phần lớn dùng hàm phụ có mức tối thiểu riêng (DFA, sample entropy, RQA, ellipse, …), hoặc cần các sự kiện hiếm trong một ROI (blink, return sweep, regression). Số liệu theo từng đặc trưng: `roi_features_run_report.md`.
- Một số đặc trưng có giá trị nhưng ý nghĩa thay đổi khi chuyển từ task sang ROI:
  - `task_duration_s` là khoảng từ event đầu đến event cuối của ROI, gồm cả thời gian nhìn nơi khác giữa các lần ghé. Nó không phải thời gian dừng trên ROI; tổng thời lượng fixation là `fix_count` × `fix_dur_mean`. Các tỉ lệ "theo phút" (`blink_rate_pm`, `long_loss_rate`, …) chia cho khoảng này.
  - `fixation_onset_latency_ms` đo từ event đầu tiên của ROI, nên với `launch` luôn bằng 0. Nó **không** phải thời điểm mắt đến ROI tính từ đầu task.
  - Các đặc trưng chuỗi/đường đi (`gaze_path_length`, transition, …) nối các event của ROI theo thứ tự, kể cả khi giữa chúng mắt đã đi nơi khác.
- ROI không có event nào có `n_events = 0` và mọi đặc trưng là NaN, kể cả `fix_count`, vì hàm task trả NaN khi không có event. Dùng `n_fix` (luôn có giá trị) khi cần đếm 0.

Trước khi dùng cho mô hình, nên lọc các cột theo tỉ lệ có giá trị và theo cấp ROI.

## 5. Output: `datasets/ROI_Features/`

| File | Nội dung |
|---|---|
| `<ảnh>.csv` | Một file cho mỗi ảnh (`KD_demo_highres`, `KD_1_highres`, `KD_2_highres`, `KD_3_highres`, `lukeminen_harj`, `lukeminen_1`). Một dòng = một phiên × một ROI. |
| `roi_feature_dictionary.csv` | 198 dòng: `name, family, source_scope (task/common), applicable_tasks, formula, unit, min_events, missing_value_handling, roi_rule, roi_min_events_cap`. Cột `min_events` là ngưỡng gốc của mức task; ở mức ROI, mọi ngưỡng đếm lớn hơn `roi_min_events_cap` được hạ xuống bằng giá trị đó. |
| `roi_features_run_report.md` | Hash của code/spec/config/ROI, quy tắc đang dùng, số dòng theo ảnh, tỉ lệ ROI được ghé, các đặc trưng ít giá trị nhất. |

Lần chạy đầy đủ: 203 phiên × 380 ROI = 77.140 dòng (25/40/40/40/48/187 ROI theo ảnh, bao gồm ROI dòng).

Cột của mỗi file `<ảnh>.csv` (213 cột):

| Cột | Ý nghĩa |
|---|---|
| `session_id, subject_id, visit, group, group_code, used_in_analysis` | Metadata của phiên, lấy từ `participants.csv`. Code tính đặc trưng không đọc các cột này. |
| `stimulus, task` | Tên ảnh và task id tương ứng (`KD_1_highres.png` → `KD_1`). |
| `roi_id, level, line, order` | Định danh ROI, giống `datasets/ROI/rois.csv`. Toạ độ hộp không chép lại; ghép theo `roi_id` khi cần. |
| `n_events, n_fix, n_sacc` | Số event, fixation, saccade được gán cho ROI (0 nếu không ghé). |
| 198 cột đặc trưng | Theo thứ tự trong `features.yaml`: 177 họ task rồi 21 đặc trưng chung. |

Thứ tự dòng: phiên theo `participants.csv`, ROI theo `rois.csv`.

## 6. Chạy và kiểm tra

```bash
uv run python src/ROI_Features/roi_features.py                     # đầy đủ, khoảng 6–7 phút với 6 tiến trình
uv run python src/ROI_Features/roi_features.py --sessions BEG-101 --out /tmp/roi_feat
uv run python src/ROI_Features/roi_features.py --workers 1         # một tiến trình
uv run pytest src/ROI_Features/tests -q
```

- `--sessions` bắt buộc phải có `--out` ở thư mục khác `out_dir`, để không ghi đè bộ đầy đủ.
- Không có bước ngẫu nhiên. Kết quả chạy song song và chạy một tiến trình giống hệt nhau (đã so cho BEG-101).
- Thứ tự phụ thuộc: `src/ROI/roi.py` (tạo `rois.csv`) và bước preprocess phải chạy trước. Nếu đổi `features.yaml` hoặc `features.py`, đặc trưng ROI đổi theo; `roi_features_run_report.md` ghi hash của cả hai file.

Test kiểm tra: đủ 198 tên duy nhất; trần ngưỡng (`_n`, và `fix_dur_mean` của ROI 2 fixation có giá trị khi trần là 2, NaN khi không có trần); gán saccade theo cả 4 chế độ trên ví dụ tự dựng; cạnh hộp; quy tắc khoảng trống; ROI = cả task, không trần, cho đúng đặc trưng task; và output của một phiên (số dòng/cột, `fix_count = n_fix`, ROI rỗng là NaN, họ giới hạn theo task là NaN, tổng fixation của các từ bằng ROI dòng).

## 7. Giới hạn

- Không hiệu chỉnh lệch dọc. Một số phiên lệch có hệ thống, nên fixation có thể rơi sang dòng/hàng bên cạnh (xem docs/ROI.md).
- Trên thẻ KD, hộp đã nới phủ gần hết thẻ, nên mọi fixation trong ảnh đều thuộc một chữ số nào đó. Việc gán vì thế khá thô.
- Tổng dung lượng khoảng 60 MB; lớn nhất là `lukeminen_1.csv`, khoảng 29 MB.
- `roi_feature_funcs.py` là bản sao, không tự cập nhật theo `src/features/features.py`. Nếu sửa hàm ở đó, phải sửa tương ứng ở đây; test so với `datasets/features/` sẽ báo lệch.
- Đây là việc áp dụng catalogue task cho ROI. Các đặc trưng ROI chuẩn trong nghiên cứu đọc (gaze duration, first-pass, regression vào/ra, thời điểm vào ROI tính từ đầu task) không có trong 198 mục này.
