# Hoàn thiện M2 phần Đức

Ngày 30/11/2026, Asia/Bangkok. Baseline `0149826`, nhánh `feat/resources-gui`, tiếp tục trên các sửa đổi M0/M1 của Đức. Phạm vi M2 là thao tác file/thư mục, tìm kiếm/chọn kết quả và GUI tích hợp theo Volume I §3–§6, Volume II §7.3 và §8.2.

**M2 kỹ thuật phần Đức: hoàn thành. Toàn bộ 112 test đạt, 0 lỗi, 0 bỏ qua, gồm GUI Tk thật dưới Xvfb.**

## Phần có sẵn và phần bổ sung

| Phạm vi | Baseline đã có | Hoàn thiện trong lượt này |
| --- | --- | --- |
| File/directory operations | MKDIR/STAT/RENAME/MOVE/COPY/DELETE, guard, reservation, transaction và cleanup | Sửa RENAME/MOVE/COPY file nhận destination có slash cuối; thêm test không phát sinh metadata/blob |
| Search | Filename substring, ASCII folding, ACL filtering, alias dedup, pagination | Kiểm tra query literal `%`/`_`, Unicode exact, dedup trước pagination và guard khi download kết quả cũ |
| Browser | CD/PWD/LIST, bảng Entry, selection | Tách ô địa chỉ đang nhập khỏi CWD server đã xác nhận; lỗi điều hướng khôi phục ô địa chỉ, giữ đúng đích mặc định của MKDIR/upload |
| Search GUI | Form tìm kiếm và chọn download | Xóa kết quả/selection cũ khi bắt đầu query mới, kể cả khi query mới thất bại |
| Operation GUI | Dialog tạo/rename/copy/move/delete và guard | Refresh workspace khi bị STALE_RESOURCE/NOT_FOUND/ACCESS_DENIED; không replay mutation |
| Main GUI integration | Ghép các panel qua AppController | Bổ sung refresh workspace khi transfer bị từ chối vì selection cũ, qua subclass trong app.py; giữ nguyên TransferView của Dương |

Server search và các luồng nghiệp vụ đã đúng được tái sử dụng. Demo tích hợp hiện có trong `scripts/demo_m2.py`/`scripts/demo_checkpoint2.py` tiếp tục dùng được; không tạo demo hoặc codec thứ hai chỉ để đổi tên file theo layout đề xuất.

## Những lỗi đã tái hiện và sửa

1. Gõ `/not-visited` trong ô địa chỉ khi đang duyệt `/docs` từng đổi ngay biến CWD, dù chưa gửi CD. `BrowserView.address` nay giữ nội dung đang nhập; `cwd` chỉ cập nhật sau kết quả server. Go và Enter sử dụng address. Lỗi CD trả ô nhập về CWD đã xác nhận.
2. Query mới rỗng/không hợp lệ từng để lại kết quả của query trước, có thể chọn download dưới một query khác. Search nay xóa kết quả khi nhận một lượt tìm kiếm mới, giữ thông báo lỗi và cho phép retry trên kết nối còn khỏe.
3. File bị người khác rename rồi rename lại có cùng ID/path nhưng version mới. DELETE với selection cũ từng chỉ báo STALE_RESOURCE và giữ selection lỗi. GUI nay refresh Entry/quyền, xóa selection, giữ thông báo và không tự DELETE lại.
4. Search-to-download bị STALE_RESOURCE từng giữ kết quả cũ. `WorkspaceTransferView` trong `app.py` gọi xử lý lỗi gốc rồi refresh workspace với các lỗi selection; file đích và `.part` không tồn tại sau thất bại. Không sửa transfer service/view hoặc controller của Dương.
5. COPY/MOVE/RENAME file tới `/target/` từng được resolve như `/target`. `mutation.c` nay trả INVALID_PATH trước mutation khi nguồn là file và destination kết thúc bằng `/`. Directory destination có một slash cuối vẫn hợp lệ, đúng Volume I §3.2. Phạm vi sửa này là ba mutation nêu trên, không thay đổi API resolve_parent dùng chung.

Các regression về năm lỗi trên đều được chạy trước sửa và thất bại ở hành vi tương ứng, sau đó chạy đạt.

## Test mới

- [test_ops.py](../test_ops.py): 2 test cho file destination slash, directory mutation, ID/version/hash và cleanup DB/blob.
- [test_search.py](../test_search.py): 2 test cho literal/Unicode query, files-only, ACL, alias dedup, pagination và stale download guard.
- [test_gui_duc.py](../test_gui_duc.py): 5 test Tk thật cho địa chỉ/CWD, tìm kiếm lỗi, stale DELETE, đầy đủ dialog directory mutations và stale search download.
- [duc_support.py](../duc_support.py): fixture riêng của Đức, gọi server TCP và TransferService thật. GUI tests tái sử dụng fixture hai cửa sổ hiện có; chỉ thay phản hồi dialog bằng mock để tự động hóa thao tác, không mock network/handler/DB.

Xvfb đã được cài trong Ubuntu WSL. Chạy riêng nhóm M2 Đức và GUI baseline bằng:

```sh
make server
PYTHONPATH=tests xvfb-run -a python3 -m unittest test_ops test_search test_gui_duc test_gui_smoke -v
```

## Phạm vi thay đổi

Lượt M2 chỉ sửa production `server/src/mutation.c`, `client/app.py`, `client/browser.py`, `client/search.py`, `client/operations.py`, thuộc phần Đức theo hợp đồng. Các thay đổi `db.c`/`path.c` và test contract là từ M1/M0 trước đó.

Đã kiểm tra diff với HEAD: giữ nguyên main/net/frame/dispatch/reservation/transfer, json/context/codes, private headers, public headers, shared protocol/schema, Makefile và client models/errors/protocol/connection/controller/transfer/folder/local/transfer_view của Dương. Không sửa các module Bảo. Không đổi tag, commit hoặc push.

## Kiểm tra toàn bộ

Chạy snapshot của working tree hiện tại tại thư mục tạm Linux không có dấu cách bằng `xvfb-run -a make test`. Snapshot bao gồm các thay đổi chưa commit, bỏ `.git/build/data/.venv/__pycache__`, build lại từ source, rồi được dọn. Đây không phải tuyên bố clean clone từ một commit đã push.

Đường dẫn không có dấu cách là cần thiết cho LD_PRELOAD của bộ hardening hiện có. Không sửa fault shim/test Dương để né lỗi đường dẫn. Log lần chạy được lưu tại [m2-duc-test.txt](m2-duc-test.txt).

| Nhóm trong lần chạy toàn bộ | Kết quả |
| --- | --- |
| Contract/header/schema/SQL và framing | 26 PASS |
| Connection và controller | 10 PASS |
| Integration M1 và provider Đức | 21 PASS |
| M2 transfers/resources/folder/ACL/search | 22 PASS |
| Hardening | 21 PASS |
| Ops/search mới của Đức | 4 PASS |
| GUI baseline và GUI mới của Đức | 8 PASS |
| Tổng | 112 PASS, 95.845 giây, exit code 0 |

Build dùng C11 `-Wall -Wextra -Werror`. Môi trường Ubuntu WSL, GCC 13.3.0, Python 3.12.3, SQLite 3.45.1; Xvfb chạy Tk trên display ảo. File 100 MiB được truyền thật và khớp SHA-256 `4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0`; Python peak 332187 byte, server VmHWM 8528 KiB ở lần đo này.

Mốc này kiểm chứng kỹ thuật phần Đức và khả năng tích hợp. Deadline production ở `tests/slow`, demo release riêng và sign-off/trình bày của từng thành viên không được suy ra từ bộ `make test`.
