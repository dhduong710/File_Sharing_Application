# Hoàn thiện M1 phần Đức

Ngày 30/11/2026, Asia/Bangkok. **M1 kỹ thuật phần Đức đạt trên Ubuntu WSL:** server khởi động được, luồng đăng ký/đăng nhập/tạo thư mục/duyệt/đăng xuất chạy bằng implementation thật. Đã sửa hai lỗi trong module Đức và bổ sung sáu test riêng. Các nhóm kiểm thử được chạy trong lượt này có tổng cộng 100 test đạt sau khi xử lý môi trường fault-injection như mô tả bên dưới.

Baseline `0149826abfb82567dfd4b4b3d6523a1803f3faab`, nhánh `feat/resources-gui`, cộng các thay đổi M0/M1 chưa commit. [Báo cáo M1 gốc](m1.md) là kết quả lịch sử của Dương; báo cáo này ghi kết quả mới trên máy Đức.

## Phạm vi và phần đã có

M1 theo Volume II §8.2 là luồng thật PING → REGISTER → LOGIN → MKDIR → LIST → CD/PWD → LOGOUT, hai tài khoản và xử lý đăng nhập trùng. Phần Đức cung cấp DB/resource/path, personal root, metadata/Entry và các thao tác điều hướng. GUI đầy đủ, search và mutation cây thuộc M2; baseline đã có các phần này nên không tạo implementation song song.

| Hạng mục của Đức | Baseline có sẵn | Hoàn thiện và kiểm tra lần này |
| --- | --- | --- |
| DB startup, migrations, per-worker connection | `db.c`, hai migration SQL | Sửa lỗi mở DB với SQLite 3.45; xác nhận WAL/FULL/FK/busy timeout trên hai connection riêng |
| Root trong transaction đăng ký | `resource_create_root`, gọi từ auth | Test thật xác nhận không tự commit; rollback cả user/root; connection khác chỉ thấy dữ liệu sau commit |
| Namespace và parent resolver | `path.c` | Sửa output còn sót khi resolve_parent thất bại; test success/failure và path UTF-8 |
| PWD/CD/LIST/MKDIR/STAT | `ops.c`, resource/path | Luồng TCP thật đạt; CD thất bại giữ CWD; không để lại row khi MKDIR không hợp lệ |
| Shared alias và read ACL | Resolver/resource tích hợp ACL của Bảo | Test filter trước cursor, Entry không lộ trường nội bộ, revoke CWD trả về personal root và không đổi CWD người khác |
| Storage startup/recovery | DB recovery và tests có sẵn | Kiểm tra restart, schema không hỗ trợ, committed blob thiếu, symlink và lock data directory |
| Client điều hướng | Connection/controller của Dương, app/browser của Đức đã có | Dùng nguyên code hiện có; test M1, connection và controller đạt |

## Hai sửa đổi production

### Mở SQLite từ thư mục đã xác minh

Trước sửa, cả 15 test integration M1 đều thất bại ở startup với `IO_ERROR`. Probe độc lập cho thấy SQLite mở `/proc/self/fd/<fd>/app.db` với `SQLITE_OPEN_NOFOLLOW` trả mã 14, trong khi mở đường dẫn thật của cùng thư mục thành công. SQLite trên máy này kiểm tra cả symlink trong thành phần cha; `/proc/self/fd/<fd>` chính là symlink.

Trong [db.c](../../server/src/db.c), giữ bước mở thư mục bằng `O_DIRECTORY|O_NOFOLLOW`, đọc đường dẫn của directory descriptor đã mở bằng `readlink`, kiểm tra độ dài rồi thêm `/app.db`. Tiếp tục bật `SQLITE_OPEN_NOFOLLOW` khi mở SQLite. Không tắt bảo vệ symlink. Test mới kiểm tra root/staging/blobs/app.db trỏ bằng symlink đều bị từ chối, database ngoài thư mục không bị thay đổi.

### Output của resolve_parent khi lỗi

Trước sửa, `/missing/child` trả NOT_FOUND nhưng `name` vẫn chứa `child`; trường hợp synthetic/reserved parent còn có thể để lại ResourceRef. Điều này trái hợp đồng Volume II §3.3 về output rỗng/zero khi thất bại.

Trong [path.c](../../server/src/path.c), resolve và kiểm tra giới hạn bằng biến local; chỉ gán `parent` và `name` sau khi tất cả kiểm tra thành công. Test provider đã thất bại trước sửa và đạt sau sửa. Chữ ký API, mã lỗi và đường dẫn thành công giữ nguyên.

## Test riêng của Đức

[test_m1_duc.py](../test_m1_duc.py) được unittest discovery tự nhận; không sửa Makefile hoặc test có sẵn của Dương. [duc_m1_provider.c](../fixtures/duc_m1_provider.c) link với các module production thật, loại `main.c`, không dùng mock DB/path/ACL. Executable và dữ liệu test được tạo trong thư mục tạm rồi dọn.

Sáu test kiểm tra:

1. Cấu hình mỗi Db và quyền sở hữu transaction user/root, gồm visibility trước/sau commit.
2. Output của resolve_parent được xóa khi lỗi, và kết quả parent/name đúng khi thành công.
3. LIST bỏ mục bị deny trước phân trang; cursor tính trên mục được phép, Entry chỉ có trường wire.
4. CWD bị revoke được reset về personal root; phiên người khác vẫn giữ CWD riêng.
5. Tên đúng 255 byte UTF-8 được chấp nhận, 256 byte bị từ chối; lỗi CD/MKDIR không làm sai state/DB.
6. Startup từ chối symlink tại bốn vị trí storage, không sửa dữ liệu bên ngoài.

## Kết quả thực chạy

Môi trường: Ubuntu WSL, GCC 13.3.0, Python 3.12.3, SQLite 3.45.1, cJSON 1.7.17, OpenSSL development package đã cài ở M0. Test tạo DB/data trong `/tmp` Linux; không dùng tài khoản hoặc dữ liệu thật.

```sh
make server
PYTHONPATH=tests python3 -m unittest test_m1_duc test_integration test_connection test_controller -v
make contract-test build/io_faults.so
PYTHONPATH=tests python3 -m unittest test_m2 test_hardening -v
```

| Nhóm | Kết quả xác nhận |
| --- | --- |
| Build server | PASS, C11 `-Wall -Wextra -Werror` |
| M1 mới + integration + connection + controller | 31/31 PASS, 19.016 giây |
| M0 contracts/framing | 26/26 PASS, không skip |
| M2 thực tế | 22/22 PASS, gồm roundtrip 100 MiB |
| Hardening trên snapshot nguồn tại đường dẫn Linux không có dấu cách | 21/21 PASS, 34.852 giây |
| Tổng các test khác nhau trong các nhóm trên | 100 PASS |
| `git diff --check` | PASS |

100 MiB thực truyền có SHA-256 `4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0`; Python allocation peak 333441 byte, server VmHWM 8656 KiB ở lần chạy này. Đây là số đo một test, không phải benchmark tổng quát.

Lần đầu chạy chung M2/hardening tại `/mnt/c/.../Project Computer Network/...` kết thúc với failures=4, errors=15 ở các ca fault injection. Loader tách đường dẫn `LD_PRELOAD` tại dấu cách, nên không nạp `io_faults.so`; đã xác nhận trực tiếp qua stderr của loader. 22 ca M2 đều đạt trong lần đó. Sau đó sao chép snapshot nguồn hiện tại (gồm thay đổi chưa commit, bỏ `.git/build/data/.venv/__pycache__`) vào thư mục tạm `/tmp/fsp-duc-regression-.../repo`, build lại rồi chạy nguyên 21 test hardening: tất cả đạt. Snapshot được dọn sau chạy; không di chuyển repo làm việc và không sửa shim/test Dương để né lỗi.

Khi chạy hardening hoặc release-check từ repo có dấu cách, dùng một checkout/snapshot trong Linux tại đường dẫn không có dấu cách. M1 và M0 vẫn chạy trực tiếp tại repo hiện tại. GUI/Xvfb, deadline production hai phút và toàn bộ release-check chưa được chạy trong lượt này; test controller là headless, không được tính thành GUI acceptance.

## Phạm vi thay đổi để tránh xung đột

Production chỉ đổi `server/src/db.c` và `server/src/path.c`, thuộc Đức theo Volume II. Không đổi network/frame/main/dispatch/reservation/transfer, common headers, wire/schema, Makefile hoặc client connection/controller/transfer/folder của Dương. Không đổi auth/session/ACL/audit của Bảo. README và báo cáo được bổ sung; các sửa đổi M0 đã có trước lượt này được giữ nguyên.

Không thay đổi tag, commit hoặc push. Kết quả kỹ thuật không thay thế việc từng thành viên tự chạy và sign-off của nhóm.
