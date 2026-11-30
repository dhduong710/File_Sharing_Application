# Hoàn thiện M3 phần Đức

Ngày 30/11/2026, Asia/Bangkok. Baseline `0149826abfb82567dfd4b4b3d6523a1803f3faab`, nhánh `feat/resources-gui`, cộng các sửa đổi M0/M1/M2 và M3 trong working tree. Đối chiếu Volume I §6 và Volume II §8.2–§8.3 từ bản trích xuất đã lưu.

**M3 kỹ thuật phần Đức: hoàn thành. 119 test regression và 1 test deadline production đạt, không lỗi hoặc bỏ qua.**

## Phần có sẵn và phần hoàn thiện

Baseline đã có reservation, kiểm tra quyền toàn cây, transaction metadata, crash recovery, fault shim và các test M3 trong `test_hardening.py`. Giữ lại các triển khai này. Không coi báo cáo lịch sử của Dương là kết quả chạy mới trên máy Đức.

Trong lượt M3 chỉ sửa production **`server/src/db.c` và `server/src/resource.c`**, đều thuộc Đức. Thêm `tests/test_m3_duc.py` (7 test), fixture C `tests/fixtures/duc_m3_storage.c` và báo cáo/log riêng. Giữ nguyên network/frame/dispatch/reservation/transfer, Python connection/controller/transfer/folder/transfer_view, ACL/auth, Makefile, fault shim, shared headers/schema và migrations. Các diff M0/M1/M2 trước đó vẫn được giữ, kể cả test consumer trong `test_contracts.py`; chúng không phải sửa đổi mới của M3.

## Lỗi tái hiện và sửa

Các hàm `verify_blobs`, `resource_open_read`, `storage_promote` mở file bằng `O_RDONLY` rồi mới `fstat` để kiểm tra regular file. Khi đối tượng trên ổ đĩa bị thay thành FIFO, `openat` chờ writer vô hạn trước khi tới bước kiểm tra. Điều này làm treo startup hoặc giữ namespace lock khi download/COPY. Đây là tình huống data directory bị hỏng hoặc bị thay đổi bên ngoài; giao thức không cung cấp lệnh tạo FIFO.

Thêm `O_NONBLOCK` vào ba lần mở trên, giữ `O_NOFOLLOW`, kiểm tra regular file và size. FIFO bị từ chối bằng `IO_ERROR`; startup không phát READY, request lỗi không làm mất kết nối khỏe và không publish dữ liệu. `O_NONBLOCK` không thay đổi cách đọc regular file. API, mã lỗi và wire format giữ nguyên.

Trước sửa, bộ test đã hiệu chỉnh tái hiện **4 timeout tại 3 nhóm test**: startup, DOWNLOAD_INIT, COPY và staging promotion. Bốn test còn lại về tranh chấp/quyền đã đạt trên implementation có sẵn. Sau sửa cả 7 test mới đạt. Xem [log tái hiện trước sửa](m3-duc-before.txt) và [log toàn bộ sau sửa](m3-duc-test.txt).

## Kiểm chứng phần Đức

| Scenario | Bằng chứng chạy thật | Kết quả |
| --- | --- | --- |
| S08 — cùng tên | Test mới cho hai user MKDIR đồng thời: đúng một OK, một ALREADY_EXISTS, chỉ một node; test upload race có sẵn | PASS |
| S09 — reservation | Test có sẵn pin download chặn sửa file/ancestor; test mới chặn RENAME ancestor khi COPY đang dừng ở bulk I/O; sau thất bại RENAME/MKDIR hoạt động lại | PASS |
| S11/S19 — quyền và atomicity cây | Pause COPY sau lần ghi staging đầu tiên; thu hồi quyền descendant hoặc hạ quyền destination; ACCESS_DENIED, không có cây đích, staging/orphan được dọn, DB/FK hợp lệ | PASS |
| S12 — đường dẫn/storage | Các test traversal, shared anchor, symlink có sẵn; test mới từ chối FIFO/symlink/directory/blob sai size lúc startup, không đổi target ngoài, khởi động lại được sau khôi phục blob | PASS |
| S18 — selection/version cũ | Test mới tăng version descendant trong lúc COPY vẫn giữ quyền đọc: STALE_RESOURCE, không publish; test search/download/GUI stale selection của M2 tiếp tục đạt | PASS |
| S19 — cycle/full tree | Test có sẵn reject copy/move vào descendant, kiểm tra quyền toàn cây trước mutation, không partial metadata | PASS |
| S20 — GUI | Cả 8 test Tk thật dưới Xvfb đạt, gồm đóng cửa sổ khi upload, cancel, workspace refresh và stale search download | PASS |
| S23 — crash/restart | Các crash point upload/COPY có sẵn chạy lại; bổ sung fail-closed committed blob không hợp lệ và staging FIFO không publish | PASS |
| S24 — giới hạn | Chạy lại node/depth/byte boundaries, 10000 node và sparse 10 GiB, cùng streaming 100 MiB thật | PASS |
| S26 — Unicode | Chạy lại UTF-8 byte boundary, search Unicode, roundtrip tên Unicode và báo lỗi filename local không biểu diễn được trong manifest/GUI | PASS |

Các test COPY mới dùng `stage_written pause` của fault shim có sẵn, không sửa shim hoặc thêm hook production. Socket của từng worker được tạo trong chính thread đó. Test quan sát marker trước khi đổi ACL, luôn resume/join worker, kiểm tra phản hồi, namespace, reservation và cleanup. Phiên bản C staging fixture link provider thật, không mock DB/resource.

## Kết quả trên working tree hiện tại

- `xvfb-run -a make test`: **119/119 PASS**, 0 lỗi, 0 skip, **103.873 giây**. Bao gồm build C với `-Wall -Wextra -Werror`, contract/framing, integration, fault/crash/limits, các test riêng của Đức và GUI thật. [Log đầy đủ](m3-duc-test.txt).
- Truyền 100 MiB thật: SHA-256 `4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0`, Python peak **332399 byte**, server VmHWM **8636 KiB**.
- `make slow-test`: **1/1 PASS**, 0 skip, **121.086 giây**. Idle **120.124 s**, upload không tiến triển **29.989 s**, partial header **30.149 s**, trickle absolute deadline **60.007 s**. Kết nối có heartbeat vẫn hoạt động; tài khoản bị timeout đăng nhập lại và tạo thư mục được. Không giảm timeout production. [Log deadline](m3-duc-deadlines.txt).
- `make server` tại repo Windows qua WSL: PASS, binary làm việc đã được cập nhật. `git diff --check`: PASS. `git diff --exit-code` cho các module Dương, shared contracts, Makefile và baseline fault/test harness: PASS, không thay đổi.

Môi trường WSL Ubuntu, GCC 13.3, Python 3.12, SQLite 3.45, Xvfb. Full suite chạy từ snapshot working tree trong `/tmp/fsp-duc-m3-verify-.../repo`, không phải clean Git clone: các thay đổi hiện chưa commit. Snapshot tránh dấu cách trong đường dẫn vì `LD_PRELOAD` tách đường dẫn thư viện theo dấu cách. Source repo vẫn ở thư mục Windows ban đầu; thư mục test/snapshot được tự dọn. Cảnh báo WSL về `D:\Kotlin\jbr\bin` không ảnh hưởng kết quả.

Để chạy lại trên checkout Linux có đường dẫn không chứa dấu cách:

```sh
make server build/io_faults.so
PYTHONPATH=tests python3 -m unittest test_m3_duc -v
xvfb-run -a make test
make slow-test
```

Phạm vi bằng chứng: crash injection là process crash, không giả lập mất điện phần cứng; giới hạn 10 GiB dùng sparse files, không truyền 10 GiB qua TCP. GUI là tự động hóa Tk thật dưới Xvfb, không thay cho buổi trình bày/sign-off của thành viên. Không chạy lại sanitizer hoặc toàn bộ release-check/demo release riêng trong lượt M3 này. M4 clean clone/tag/release và Git commit/push chưa thực hiện.
