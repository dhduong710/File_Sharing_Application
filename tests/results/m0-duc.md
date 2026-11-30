# Nghiệm thu M0 phần Đức trên repo Dương

Ngày 30/11/2026, Asia/Bangkok. **M0 kỹ thuật của Đức: hoàn thành — 26/26 test đạt, không lỗi, không bỏ qua; server C build thành công.**

Kiểm tra tại checkout `feat/resources-gui`, baseline `0149826abfb82567dfd4b4b3d6523a1803f3faab`, cộng thay đổi chưa commit được liệt kê dưới đây. Đây là lần chạy tại máy Đức, độc lập với báo cáo M0 lịch sử của Dương trong [m0.md](m0.md).

## Đối chiếu yêu cầu M0

Căn cứ Volume II §1.2, §3, §4.1, §5.2, §5.4 và gate §8.2. M0 là bàn giao hợp đồng và kiểm tra tương thích; triển khai nghiệp vụ DB/path/ops/search và GUI thuộc các mốc sau, dù baseline hiện tại đã có các phần đó.

| Hạng mục | Đã có trong code Dương | Kết quả kiểm tra lần này |
| --- | --- | --- |
| `db.h` | 7 API lifecycle/transaction | Đúng chữ ký Volume II; header độc lập và consumer compile đạt |
| `resource.h` | 11 API raw lookup/root/staging/read/publish/JSON | Đúng chữ ký; không lộ định nghĩa Db/TransferContext qua header |
| `path.h` | 5 API resolve/parent/ref/CWD/guard | Đúng chữ ký, gồm `const` và output pointer |
| `ops.h`, `search.h` | 2 handler theo giao diện chung | Đúng chữ ký dispatcher; compile đạt |
| `001_core.sql` | users/resources, root index, parent/name uniqueness, FK, metadata constraints | Fresh migration và chạy DDL lại đạt; rollback, cascade và ID không tái sử dụng đạt |
| Ghép `002_acl_log.sql` của Bảo | Có migration ACL/activity | Cả hai migration chạy cùng transaction; FK/ACL checks đạt |
| Shared Node/ResourceRef/Entry/Guard | Dùng duy nhất `fsp_types.h` | 17 public header compile riêng và chung, include lặp hợp lệ |
| Contract JSON và fixtures | Đủ 21 command, Entry, guard, pagination, error và event | Generated artifacts đồng bộ; schema và fixture checks đạt |
| Golden frame C/Python, mock PING | Có peer test dùng net/frame thật, mock business chỉ trả lỗi | 9 test framing đạt; peer không được link vào production server |
| Consumer của API Đức | Các module thật đã dùng API; chưa có fixture compile riêng kiểm tra đủ chữ ký | Bổ sung fixture và test tự động trong lần này |
| Build tại máy Đức | Lần trước thiếu `-lcrypto` | Đã cài `libssl-dev`; contract peer và production server link thành công |

Năm header của Đức và `001_core.sql` không có diff so với `fsp-contract-v1` (`05ec7aaadf2c5c386f25b2b4557c73d25845f5ce`). Không cần sửa production API hoặc migration để đạt M0.

## Phần bổ sung cho Đức

1. [duc_api_consumer.c](../fixtures/duc_api_consumer.c): kiểm tra 25 chữ ký API bằng C11 `_Generic`/`_Static_assert`, đối chiếu độc lập với Volume II. Việc chỉ include header có thể vẫn compile khi một chữ ký bị đổi; test này phát hiện kiểu trả về/tham số/const bị lệch.
2. Trong fixture có ví dụ consumer `resolve → guard_check → resource_stat → entry_to_json`, giữ namespace lock cho kiểm tra metadata và chuyển quyền sở hữu JSON cho caller. Ví dụ chỉ được compile, không tuyên bố đã chạy luồng này bằng test M0.
3. [test_contracts.py](../test_contracts.py): thêm `test_duc_provider_signatures_and_consumer_compile`; tự chạy trong `make contract-test` và `make test`, không cần sửa Makefile.
4. Báo cáo này và liên kết README ghi rõ trạng thái M0 tại máy Đức. Giữ nguyên báo cáo lịch sử và tag đã có.

Không tạo stub thay thế các implementation hiện tại. Fixture không định nghĩa mock handler, không được link vào server và không thay đổi wire/schema.

## Kết quả thực chạy

Lệnh trong Ubuntu WSL, tại thư mục repo:

```sh
make contract-test server
```

| Bước | Kết quả |
| --- | --- |
| Build contract peer | PASS, C11 `-Wall -Wextra -Werror`, SQLite/OpenSSL/cJSON/pthreads |
| `generate_contract.py --check` | PASS |
| `test_contract*.py` | 17 test PASS, 2.072 giây |
| `test_framing.py` | 9 test PASS, 0.229 giây |
| Production server | PASS, toàn bộ `server/src/*.c`, không link test mocks |
| Exit code toàn lệnh | 0 |
| `git diff --check` | PASS |

Môi trường: Ubuntu WSL, Python package 3.12.3-0ubuntu2.1, GCC toolchain package 4:13.2.0-7ubuntu1, SQLite 3.45.1-1ubuntu2.11, libssl-dev 3.0.13-0ubuntu3.16, libcjson-dev 1.7.17-1, python3-jsonschema 4.10.3-2ubuntu1. Gói được bổ sung ở lượt này là `libssl-dev`; không cần Xvfb cho M0.

## Quy tắc bàn giao Đức cần giữ

- `Db` thuộc một worker; `db_sql` trả pointer mượn. Không chia sẻ connection giữa worker.
- `resource_create_root` chạy trong transaction đăng ký do auth sở hữu; không tự commit. `resource_publish` sở hữu transaction riêng nhưng không release reservation của transfer.
- `node_*` và `ref_validate` không gọi ACL; resolver/resource được gọi ACL, ACL chỉ gọi raw lookup/ref_validate để tránh vòng đệ quy.
- Caller giữ namespace lock cho path/resource/ACL/reservation theo hợp đồng. Staging create/discard không yêu cầu lock; không giữ lock khi network I/O/hash/bulk copy.
- `Entry` JSON không chứa blob ID, physical path hoặc SHA nội bộ; STAT trả SHA riêng. Selection thật dùng cặp expected_id/expected_version; synthetic không dùng guard.

M0 kỹ thuật của Đức không còn mục thiếu sau lần này. Báo cáo chỉ xác nhận contract tests và build; chưa chạy lại toàn bộ M1–M4/GUI/release. Sign-off của ba thành viên đã được repo nguồn ghi trong `docs/contracts.md`; lượt này không tạo xác nhận thay các thành viên và không di chuyển tag.
