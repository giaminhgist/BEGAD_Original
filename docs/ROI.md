# ROI của các ảnh kích thích (stimulus)

Tài liệu này mô tả cách `src/ROI/roi.py` tìm vùng quan tâm (ROI) trên 6 ảnh kích thích của BEGAD (`datasets/BEGAD_Dataset/stimuli/`) và bộ dữ liệu ROI được lưu ở `datasets/ROI/`. Phương pháp lấy nguyên từ BEGAD_Working_v2 (`src/ROI/segment.py`); code ở đây là bản port độc lập, các tham số chuyển sang `src/ROI/roi.yaml`. Lần chạy ngày 2026-12-11 cho ra 6 bảng ROI giống hệt từng byte với `BEGAD_Working_v2/dataset/ROI/rois/` (cùng OpenCV 5.1.0).

## 1. ROI là gì ở đây

| Ảnh | Loại | ROI |
|---|---|---|
| `KD_demo_highres.png` | King-Devick, thẻ mẫu | 25 chữ số (5 hàng × 5) |
| `KD_1_highres.png`, `KD_2_highres.png`, `KD_3_highres.png` | King-Devick | 40 chữ số mỗi thẻ (8 hàng × 5) |
| `lukeminen_harj.png` | Văn bản đọc thử | 42 từ trên 6 dòng, cộng 6 ROI cấp dòng |
| `lukeminen_1.png` | Văn bản đọc chính | 167 từ trên 20 dòng, cộng 20 ROI cấp dòng |

Tổng cộng 380 dòng trong `rois.csv` (354 ROI chữ số/từ + 26 ROI dòng).

Mỗi ROI có hai hộp:

- **Hộp sát chữ** `x0, y0, x1, y1`: hình chữ nhật nhỏ nhất bao lấy phần mực của chữ số hoặc từ.
- **Hộp đã nới** `px0, py0, px1, py1`: hộp sát chữ được mở rộng theo quy tắc nửa khoảng trống (mục 3). Các hộp đã nới của cùng một ảnh nằm sát nhau nhưng không chồng lên nhau, nên mỗi điểm nhìn rơi vào tối đa một ROI.

Toạ độ tính theo pixel của file PNG, gốc ở góc trên bên trái, x sang phải, y xuống dưới. Cạnh phải và cạnh dưới **không** thuộc hộp: một điểm (x, y) nằm trong hộp khi `x0 <= x < x1` và `y0 <= y < y1` (tương tự với hộp đã nới).

## 2. Tách chữ số và từ

Code không dùng OCR. Cột `text` vì thế để trống: code không biết chữ số là số mấy hay từ là từ gì.

Bước chung: đọc ảnh xám, nhị phân hoá bằng ngưỡng Otsu (mực = trắng).

**Thẻ King-Devick (`kd`).**

1. Lấy các đường nối ngang giữa các chữ số bằng phép mở (opening) với nhân ngang 30×1, nở thêm 1 px theo chiều dọc để phủ mép khử răng cưa, rồi trừ khỏi ảnh.
2. Phép đóng (closing) 1×3 nối lại nét chữ số bị đứt sau khi trừ.
3. Tìm thành phần liên thông (8 lân cận). Bỏ thành phần dưới 8 px hoặc thấp hơn 15 px.
4. Sắp theo tâm y; một hàng mới bắt đầu khi tâm của thành phần tiếp theo thấp hơn trung bình hàng hiện tại quá 15 px.
5. Trong mỗi hàng, gộp các mảnh có khoảng x chồng nhau (mảnh của cùng một chữ số), đánh số cột từ trái sang phải.

**Thẻ mẫu (`kd_demo`).** Thẻ này có đường chéo zig-zag và mũi tên. Trước bước 3, code tìm các đoạn thẳng dài bằng Hough (dài ≥ 100 px) và xoá chúng bằng nét dày 5 px. Đầu mũi tên còn sót lại thấp hơn 15 px nên bị bỏ ở bước 3.

**Văn bản (`text`).**

1. Dòng: nở ảnh theo chiều ngang 25 px, đếm số pixel mực trên mỗi hàng ảnh. Hàng có trên 2% chiều rộng ảnh là mực. Các đoạn mực cách nhau dưới 4 px được gộp (dấu, phần chân chữ). Bỏ đoạn thấp hơn một nửa chiều cao trung vị.
2. Từ: trong mỗi dòng, chiếu theo cột. Khoảng trống ≥ 5 px tách hai từ. Histogram khoảng trống trong dòng có hai đỉnh rõ (giữa các chữ cái 1–4 px, dấu cách ≥ 6 px), nên ngưỡng cố định 5 px tách đúng.
3. Hộp dòng bao từ đầu đến cuối dòng; hộp từ bao phần mực của từ.

Số từ trên mỗi dòng đã được đếm bằng mắt và ghim trong test (`lukeminen_1`: 11, 11, 9, 8, 9, 8, 7, 10, 1, 7, 10, 9, 10, 8, 9, 3, 9, 9, 9, 10; `lukeminen_harj`: 4, 6, 10, 9, 10, 3).

## 3. Nới hộp theo nửa khoảng trống

Quy tắc áp dụng cho ROI chữ số và ROI từ (không áp dụng trực tiếp cho ROI dòng):

- **Theo chiều dọc.** Mọi ROI của một hàng/dòng dùng chung một dải: từ `y0` nhỏ nhất đến `y1` lớn nhất của các ROI trong dòng đó. Ranh giới giữa hai dải liền kề là `floor((y1 dải trên + y0 dải dưới) / 2)`. Dải đầu nới lên trên, dải cuối nới xuống dưới, mỗi dải một lượng bằng nửa khoảng trống phía trong của chính nó (`floor` cho cạnh trên, `ceil` cho cạnh dưới).
- **Theo chiều ngang.** Ranh giới giữa hai ROI liền nhau trên cùng dòng là `floor((x1 trái + x0 phải) / 2)`. ROI đầu dòng nới sang trái và ROI cuối dòng nới sang phải bằng nửa khoảng trống phía trong. Dòng chỉ có một từ dùng nửa trung vị các khoảng trống trong dòng của cả ảnh.
- Mọi hộp bị cắt theo biên ảnh.
- ROI dòng: hộp đã nới là hợp của các hộp đã nới của các từ trong dòng.

Hệ quả cần biết:

- Trên thẻ KD, khoảng cách giữa các chữ số lớn (khoảng 150 px), nên hộp đã nới phủ gần hết thẻ. Mọi điểm nhìn nằm trong ảnh đều thuộc một ROI chữ số, nên gán điểm nhìn cho chữ số ở mức hộp đã nới khá thô.
- Dòng tiêu đề của `lukeminen_harj` cách đoạn văn xa nên dải của nó rất cao.
- Gạch nối cuối dòng (`leh-`, `Ke-`) nằm trong hộp của từ cuối dòng và không được nối với phần chữ ở dòng sau.

## 4. Liên hệ với toạ độ gaze

Kích thước PNG bằng `width`/`height` trong `datasets/BEGAD_Dataset/stimuli/stimuli.csv`, tức bằng MediaWidth/MediaHeight của Tobii. Vì vậy toạ độ MCS (`fix_x_mcs`, `fix_y_mcs` và các cột `*_mcs` khác) dùng trực tiếp với hộp ROI, không cần đổi. Code kiểm tra điều này ở mỗi lần chạy và ghi kết quả vào `roi_run_report.md`.

Nếu cần toạ độ màn hình (ADCS), cộng `pos_x`, `pos_y` của ảnh trong `stimuli.csv`: `x_screen = x + pos_x`, `y_screen = y + pos_y`.

Bước này chỉ tạo ROI. Gán fixation vào ROI và tính đặc trưng theo ROI chưa có trong repo này.

## 5. Output: `datasets/ROI/`

### File

| File | Nội dung |
|---|---|
| `rois/<tên ảnh>.csv` | Một bảng cho mỗi ảnh: `KD_demo_highres`, `KD_1_highres`, `KD_2_highres`, `KD_3_highres`, `lukeminen_harj`, `lukeminen_1`. |
| `rois.csv` | 6 bảng trên gộp lại, 380 dòng. |
| `overlays/<tên ảnh>.png` | Ảnh kiểm tra: viền đỏ = hộp sát chữ, nền xen kẽ xanh dương/xanh lá = hộp đã nới. |
| `roi_run_report.md` | Thời điểm chạy, hash của config/spec/script, phiên bản OpenCV, số ROI theo ảnh, kết quả kiểm tra kích thước ảnh. |

Số ROI:

| Ảnh | Kích thước (px) | Hàng/dòng | Chữ số/từ | ROI dòng |
|---|---|---|---|---|
| KD_demo_highres.png | 748 × 564 | 5 | 25 | 0 |
| KD_1_highres.png | 746 × 566 | 8 | 40 | 0 |
| KD_2_highres.png | 744 × 525 | 8 | 40 | 0 |
| KD_3_highres.png | 737 × 508 | 8 | 40 | 0 |
| lukeminen_harj.png | 950 × 417 | 6 | 42 | 6 |
| lukeminen_1.png | 918 × 917 | 20 | 167 | 20 |

### Cột

| Cột | Ý nghĩa |
|---|---|
| `stimulus` | Tên file ảnh, trùng với `task_name`/MediaName của gaze. |
| `roi_id` | `<stimulus>_r<hàng>c<cột>` cho chữ số, `<stimulus>_L<dòng>W<từ>` cho từ, `<stimulus>_L<dòng>` cho dòng. Duy nhất trong toàn bảng. |
| `level` | `digit`, `word` hoặc `line`. |
| `line` | Số hàng (KD) hoặc số dòng (văn bản), từ 1, trên xuống dưới. |
| `order` | Thứ tự trong hàng/dòng, từ 1, trái sang phải. Với ROI dòng, `order` = `line`. |
| `text` | Để trống (không có OCR). |
| `x0, y0, x1, y1` | Hộp sát chữ: hình chữ nhật nhỏ nhất bao phần mực. |
| `px0, py0, px1, py1` | Hộp đã nới theo quy tắc nửa khoảng trống. Các hộp chữ số/từ của cùng một ảnh không chồng nhau. |

Khi gán điểm nhìn cho ROI chữ số/từ, lọc `level != "line"` trước; ROI dòng chồng lên các từ của dòng đó.

## 6. Chạy và kiểm tra

```bash
uv run python src/ROI/roi.py                       # đọc config.toml [roi], ghi datasets/ROI/
uv run python src/ROI/roi.py --out /tmp/roi_test   # ghi sang thư mục khác
uv run python src/ROI/roi.py --no-overlays         # không vẽ ảnh kiểm tra
uv run pytest src/ROI/tests -q
```

Code chỉ đọc `datasets/BEGAD_Dataset/stimuli/` (đường dẫn lấy từ `config.toml`) và `src/ROI/roi.yaml`. Không có bước ngẫu nhiên; chạy lại cho ra cùng các file CSV. Kết quả phụ thuộc phiên bản OpenCV (Otsu, Hough), nên `roi_run_report.md` ghi lại phiên bản đã dùng.

Test kiểm tra: số chữ số và bố cục hàng/cột của các thẻ KD, số từ trên từng dòng của hai văn bản, hộp sát chữ nằm trong hộp đã nới và hộp đã nới nằm trong ảnh, các hộp đã nới không chồng nhau, quy tắc nới trên một ví dụ tự dựng, và các file output.

Khi kiểm tra bằng mắt, mở `datasets/ROI/overlays/<ảnh>.png`: viền đỏ là hộp sát chữ, nền xanh dương/xanh lá xen kẽ là hộp đã nới.

## 7. Giới hạn

- Không có OCR: không có giá trị chữ số, nội dung từ, hay liên kết gạch nối.
- Tham số trong `roi.yaml` được chỉnh cho 6 ảnh hiện tại. Với ảnh khác (cỡ chữ, khoảng cách dòng khác), cần xem lại `row_gap`, `min_height`, `word_gap` và kiểm tra overlay.
- Theo ghi chú của BEGAD_Working_v2, một số phiên có lệch dọc có hệ thống (rõ nhất ở KD_3, khoảng cách hàng 31 px). ROI ở đây không hiệu chỉnh lệch; việc đó thuộc bước gán fixation.
