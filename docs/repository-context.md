# Ngữ cảnh repo và phần việc của Đức

Ghi nhận ngày 30/11/2026, múi giờ Asia/Bangkok, theo yêu cầu đọc hiểu và ghi nhớ repo Dương vừa clone. Baseline: nhánh `feat/resources-gui`, HEAD `0149826` — `Record checkpoint 2 technical acceptance and final handover`. Working tree sạch trước khi thêm ghi chú này. Mọi commit trong lịch sử hiện có đều mang author `Duong`; đây là thông tin Git, không phải bằng chứng độc lập về ai đã viết từng dòng.

Repo đã có server C, client Python/Tk, đủ 21 command handler, test tích hợp, kiểm thử lỗi và tài liệu bàn giao. Công việc tiếp theo của Đức phải xuất phát từ bản tích hợp này. Các file M0 của checkout cũ không còn là baseline để chép đè vào repo mới.

## Nguồn yêu cầu và tình trạng tài liệu

- `Group_14_System_Design_and_Protocol_Specification.docx` (Volume I): kiến trúc, nghiệp vụ, giao thức, S01–S26 và kịch bản demo.
- `Group_14_Detailed_Implementation_and_Integration_Contract.docx` (Volume II): phân công file, chữ ký API, quyền sở hữu bộ nhớ, khóa, SQL, Python interface và gate M0–M4.
- `Barem.png`: tiêu chí chấm điểm đã xem ở lần làm việc trước.
- Chín PDF lý thuyết: danh sách và nội dung liên hệ ở phần cuối.

Các DOCX/PDF/Barem gốc không có trong workspace sau khi clone lại và đường dẫn cũ không còn hợp lệ. Hai bản trích xuất DOCX còn ở `%TEMP%/codex-network-project-review-v2/`; các bản trích xuất PDF và ảnh tổng hợp trang slide còn ở `%TEMP%/codex-network-project-review/`. Đã đối chiếu lại phần phân công, giao thức và milestone từ bản trích xuất. Nội dung barem được giữ từ lần xem trước, không phải một lần mở lại ảnh gốc trong checkout này. Ghi chú này không thay thế các tài liệu gốc; thư mục TEMP có thể bị dọn.

Tài liệu repo cần đọc cùng code: `README.md`, `docs/protocol.md`, `docs/contracts.md`, `docs/checkpoint2-handover.md`, `tests/results/checkpoint2.md`. Đoạn nói về stub trong `docs/contracts.md` mô tả tag M0 lịch sử; đoạn kế tiếp giải thích checkout hiện tại đã triển khai thật.

## Phân công và code đã có

| Thành viên | Phạm vi theo hợp đồng | Hiện trạng trong repo |
| --- | --- | --- |
| Dương, 20235922 | Network, frame, dispatcher, reservation, transfer; shared contract; Python connection/controller/transfer/folder | Có triển khai C/Python và test; các helper bổ sung gồm `json.c`, `internal.h`, `io_internal.h`, `client/local.py` |
| Bảo, 20235897 | Auth, session, ACL, audit; migration ACL/log; account/sharing/activity panels | Đã có handler thật và panel tích hợp trong baseline Dương bàn giao |
| Đức, 20235913 | DB, resource tree, path, ops, search; migration core; main GUI/browser/search/operations, README và test | Đã có các module này, gồm thêm `mutation.c`; cần nắm code và kiểm chứng khi tiếp tục, không triển khai lại từ đầu |

Điểm rubric phần Đức: thao tác file 2, thao tác thư mục 2, tìm kiếm/chọn kết quả 3, GUI 3; tổng phạm vi 10 điểm, không phải điểm đã được chấm. Tổng phân bổ nhóm 28–32, phụ thuộc mức ACL. Volume II §1.1 ghi Đức review Dương nhưng §7.3 lại ghi cross-review Bảo; cần phân biệt hai chỗ này khi lập checklist review.

Lịch sử đáng nhớ: `5144b9e` triển khai M1; `b9ff857` giữ kết nối khi đối số local sai; `28d9204` triển khai M2 và Tk; `84e5332` bỏ kết quả ACL đến muộn của selection cũ; `d0e49dc` hardening M3/M4; `0149826` ghi bằng chứng bàn giao. Có tag `fsp-contract-v1` và `checkpoint2-demo`; không suy ra trạng thái remote/CI từ tag local.

## Luồng chương trình của Dương

Server: `main.c` nhận kết nối, giới hạn 32 worker, mỗi worker có socket/Session/Db riêng. `net.c` xử lý partial I/O, EINTR/EAGAIN, poll và deadline monotonic. `frame.c` đọc header rồi kiểm tra độ dài trước cấp phát. `json.c` cùng `dispatch.c` kiểm tra lexical JSON, schema, rid và state rồi gọi handler. Worker gửi reply hoặc stream download; cleanup theo thứ tự transfer → session → DB → socket, sau đó trả slot. Shutdown dùng signal/self-pipe và đợi worker.

Client: panel Tk → `AppController.submit` → một worker → `FspConnection`/`TransferService` → queue callback → Tk `after`. Chỉ một job và một request đang chờ trên một kết nối; heartbeat khi idle. Cancel dùng Event và shutdown socket, worker chịu trách nhiệm dọn/close. Progress tối đa khoảng 10 lần/giây; progress chưa có nghĩa là publish thành công. `ValueError` do đối số local sai không tiêu thụ rid và không làm mất kết nối khỏe; reply sai giao thức làm đóng kết nối.

Upload: hash nguồn trước, kiểm tra stat/fingerprint, INIT → DATA tuần tự → COMMIT. Server giữ WRITE(parent), ghi staging, kiểm tra ACL theo chunk và commit, xác minh size/hash, fsync và publish blob/metadata. Download giữ READ(file), mở blob bất biến, gửi READY/DATA/DONE; client kiểm tra toàn bộ rồi publish file local không ghi đè. COMMIT đã gửi nhưng mất reply tạo `UncertainUploadError` kèm `UploadIntent`; đăng nhập lại và STAT size/hash, không replay mù.

`folder.py` điều phối MKDIR/LIST/STAT và truyền từng file, giữ cả thư mục rỗng. Manifest lưu completed/skipped/failed và trạng thái interrupted sau từng mục, không chứa credentials. Retry kiểm tra hash trước khi skip. Folder không atomic toàn cây và không resume theo offset. `local.py` sử dụng dirfd, O_NOFOLLOW, O_DIRECTORY và đường dẫn POSIX; baseline client truyền file dành cho Linux/WSL, chưa phải bản hỗ trợ Windows native đầy đủ.

## Các module Đức cần hiểu để làm tiếp

| File | Trách nhiệm và điểm tích hợp |
| --- | --- |
| `server/src/db.c`, `server/include/db.h` | Db opaque; per-worker connection; WAL, FULL, foreign keys, busy timeout 3000 ms; migration, khóa data directory và recovery startup |
| `server/schema/001_core.sql` | users/resources, unique username, một root mỗi owner, unique(parent_id,name), FK và ràng buộc metadata/blob; root cùng transaction đăng ký |
| `server/src/resource.c` | Raw node lookup, ancestry, Entry, staging, mở blob, publish; tên blob opaque; raw lookup không tự cấp quyền |
| `server/src/path.c` | Resolve đường dẫn ảo và parent, shared alias, chống vượt anchor, ref_validate, cwd_validate, guard id/version |
| `server/src/ops.c` | PWD/CD/LIST/MKDIR/STAT; LIST lọc quyền trước pagination và giới hạn JSON reply |
| `server/src/mutation.c` | Handler riêng cho RENAME/MOVE/COPY/DELETE, được dispatch trực tiếp; đây là thay đổi tổ chức code so với danh sách file ban đầu |
| `server/src/search.c` | Duyệt route được phép; substring filename với ASCII case folding; chỉ file; dedup real ID bằng path nhỏ nhất, sort rồi paginate |
| `client/app.py` | Ghép Account, Browse, Search, Sharing, Activity, Transfers; busy/session state, đóng cửa sổ, refresh sau thay đổi |
| `client/browser.py`, `client/search.py` | Browse CD/PWD/LIST và SEARCH phân trang; giữ Entry của selection; chọn search result để download |
| `client/operations.py`, `client/ui_common.py` | Dialog CRUD, guard selection, helper pagination và submit job; không gọi network trên Tk thread |

COPY thu thập toàn cây và kiểm tra quyền, reserve source/destination, nhả namespace mutex khi copy/hash/stage, khóa lại để kiểm tra quyền/version rồi insert metadata trong một transaction. Owner đích sở hữu bản sao; không copy explicit ACL. DELETE commit xóa metadata trước khi unlink blob. MOVE/RENAME giữ ID, tăng version; không overwrite, không tạo cycle; RENAME cùng parent, MOVE cùng owner. Không cho xóa/di chuyển root hoặc shared alias anchor. Tạo Entry JSON trước COMMIT để lỗi cấp phát có thể rollback.

Đường dẫn `/shared/<owner>/<resource_id>` là route ảo, không phải đường dẫn ổ đĩa. `/shared` và owner group là synthetic với id/version = 0/0. ACL lấy grant gần nhất, kể cả `none`; `inherit` xóa grant. Direct grant cho một child không cho phép truy cập physical parent riêng tư. Search phải lọc quyền trước phân trang, bỏ nhánh bị cấm và kiểm tra lại quyền/guard ở DOWNLOAD_INIT. Sau đổi tên/xóa/revoke hoặc disconnect, selection/CWD cũ cần được làm mới.

## Ràng buộc hợp đồng cần giữ

- C11/Linux/pthreads và raw TCP socket; Python 3.10+ với Tk. Không tạo codec, DB schema, resolver hoặc controller thứ hai.
- FSP/1 magic `FSH1`, header 12 byte `!4sBBHI`; CONTROL JSON tối đa 1 MiB; DATA có subheader `!QQ` 16 byte và 1–65536 byte nội dung. Không gửi thẳng struct C qua mạng.
- Rid tăng nghiêm ngặt, tối đa 2^31−1; JSON integer tối đa 2^53−1; JSON strict UTF-8, không duplicate key, NUL, float/exponent, surrogate lỗi, extra field; depth tối đa 16.
- Shared constants ở `shared/protocol.json`; generator tạo `fsp_common.h`, `codes.c`, `commands.schema.json`. Chạy generator `--check` để phát hiện lệch. Password 8–128 byte UTF-8, không phải 8 ký tự; repo đã sửa generator ở M1 và có regression test.
- Namespace mutex và session registry mutex tách biệt, không lồng nhau. Không giữ namespace mutex khi network I/O, hash hoặc bulk copy. Audit có transaction riêng sau khi nhả namespace lock.
- Reservation dựa trên ID vật lý và quan hệ ancestor; read/read được, có write chồng lấn thì conflict kể cả cùng sid. ACL_SET bypass reservation; transfer recheck quyền mỗi chunk/commit.
- `Frame` sở hữu payload; `Request.args` mượn cJSON tree; `Reply.data` chuyển quyền sở hữu cho dispatcher; `db_sql` trả con trỏ mượn. `resource_create_root` không tự commit; `resource_publish` tự quản transaction, không tự release reservation.
- Một session/account; PBKDF2-HMAC-SHA256, salt 16 byte, 600000 vòng. Login sai 5 lần trên cùng socket thì đóng. Không ghi mật khẩu hoặc raw request vào log.
- Giới hạn: 2 GiB/file, 10 GiB và 10000 node/cây, depth 32, path 4096 byte, name 255 byte. Kiểm tra cả physical depth khi qua shared alias.
- Startup kiểm tra committed blob rồi sweep staging/orphan; thiếu blob đã commit thì fail closed. Publish không ghi đè; không tuyên bố exactly-once khi mất phản hồi.

## Kiểm thử và mức bằng chứng

**Cập nhật M4 phần Đức:** implementation được commit thành `9b52b20027ed61e71919ee5471a561c738696179` trên `feat/resources-gui` với Git identity có sẵn `Mitake Ran`. Tách API consumer sang `test_contract_duc.py`, trả `test_contracts.py` về nguyên bản. M4 dùng clean Git clone `--no-local`, không dùng snapshot working tree của M1–M3, rồi chạy nguyên `make release-check`. Kết quả cuối và số đo nằm trong [báo cáo M4 Đức](../tests/results/m4-duc.md); [hướng dẫn riêng](checkpoint2-duc-handover.md) có clone/setup, demo hai GUI và nội dung Đức cần giải thích. Người dùng đã yêu cầu push branch Đức trong lượt M4; các ghi chú cũ “chưa commit/push” mô tả các lượt trước. Tag chung giữ nguyên, CI không tự chạy khi push nhánh này, sign-off/diễn tập của nhóm vẫn cần người thật thực hiện.

Gate M4 đã đạt: contract 17 + framing 9 (đã bao gồm trong full suite), full 119 test/120.982 s gồm 8 GUI, deadline 1 test/120.647 s, demo riêng CHECKPOINT 2 DEMO PASS với hai client/104857600 byte/5 folder items. Exit 0, clone sạch cuối lượt. Các commit sau `9b52b20` chỉ đóng gói báo cáo/log, không đổi source đã kiểm thử. Local release evidence không đồng nghĩa remote CI hoặc sign-off nhóm.

**Cập nhật M3 phần Đức:** chỉ sửa mới production `db.c` và `resource.c`: mở blob/staging với O_NONBLOCK để kiểm tra regular file mà không treo khi gặp FIFO, vẫn NOFOLLOW và kiểm tra size. Thêm 7 test trong `test_m3_duc.py` và fixture `duc_m3_storage.c`: restart với blob không hợp lệ, download/COPY FIFO, staging FIFO, COPY bị revoke nguồn/đích hoặc đổi version khi bulk I/O, tranh chấp MKDIR cùng tên. Tái hiện 4 timeout trước sửa; sau sửa full snapshot WSL chạy `xvfb-run -a make test` đạt 119/119, 0 skip, 103.873 giây, gồm 8 test GUI. Đã build lại server tại repo. Code Dương, fault shim, shared contracts và test baseline giữ nguyên qua `git diff --exit-code`. Xem [báo cáo M3 Đức](../tests/results/m3-duc.md) cùng log trước/sau và kết quả deadline riêng; snapshot là working tree chưa commit, không phải clean clone M4.

Deadline production M3 đã chạy đạt riêng: 1 test/121.086 giây, idle 120.124 s, upload no-progress 29.989 s, partial header 30.149 s, trickle absolute 60.007 s; heartbeat sống và login sau timeout được. Tổng M3 là 119 regression + 1 deadline, không skip. Chưa chạy lại sanitizer hoặc M4 release-check/demo release riêng.

**Cập nhật M2 phần Đức:** sửa riêng `mutation.c` và `client/app.py`, `browser.py`, `search.py`, `operations.py`. Tách address/CWD, xóa kết quả search cũ khi query lỗi, refresh selection lỗi ở mutation/download, từ chối file mutation destination có slash cuối. Thêm 9 test trong `test_ops.py`, `test_search.py`, `test_gui_duc.py` và fixture `duc_support.py`. Đã cài Xvfb; snapshot nguồn hiện tại tại `/tmp` không có dấu cách chạy `xvfb-run -a make test`: 112/112 PASS, 0 skip, 95.845 giây, gồm 8 GUI test và 100 MiB thật. Xem [báo cáo M2 Đức](../tests/results/m2-duc.md) và log đi kèm. Modules Dương không đổi; riêng GUI app mở rộng TransferView bằng subclass để thêm callback refresh, không sửa transfer_view.py. Kết quả này thay thế trạng thái “chưa chạy GUI” của các lượt trước; chưa chạy toàn bộ `release-check` hoặc slow deadlines trong lượt M2.

**Cập nhật M1 phần Đức:** chỉ sửa production `db.c` (mở SQLite qua đường dẫn thật của directory fd, vẫn NOFOLLOW) và `path.c` (output resolve_parent chỉ được gán khi thành công). Thêm `tests/test_m1_duc.py` cùng fixture C thật. M1/connection/controller 31 test đạt, M0 26 đạt, M2 22 đạt; hardening 21 đạt trên snapshot Linux không có dấu cách. Xem [báo cáo M1 Đức](../tests/results/m1-duc.md). Các module Dương và Bảo giữ nguyên. Hardening không chạy đúng tại đường dẫn repo có dấu cách do LD_PRELOAD; không nhầm lỗi test harness này với lỗi nghiệp vụ.

**Cập nhật sau khi hoàn thiện M0 phần Đức:** đã cài `libssl-dev` trong WSL, thêm consumer kiểm tra 25 chữ ký API Đức và chạy `make contract-test server`: 26/26 test đạt, 0 skip, server build đạt. Chi tiết ở [báo cáo M0 Đức](../tests/results/m0-duc.md). Lỗi thiếu `-lcrypto` ghi trong bảng lần đọc ban đầu bên dưới đã được xử lý; full release/GUI vẫn chưa chạy lại. Public headers và migration của Đức giữ nguyên so với tag freeze.

Test thực tế được gom theo milestone, không khớp toàn bộ tên file đề xuất trong Volume II. Không kết luận thiếu test chỉ vì không có `test_ops.py`/`test_search.py`.

- `test_contracts.py`, `test_framing.py`: headers, constants, schema/fixture, SQL, C/Python golden frames và mock PING.
- `test_integration.py`: M1 thật, session/account, đường dẫn, shared anchor, guard, pagination, parser, startup và worker lifecycle.
- `test_m2.py`: transfer/100 MiB, tree operations, ACL/search/dedup, no-overwrite, folder retry, audit, restart và depth.
- `test_hardening.py`: same-name race, reservation, stale search, readonly ACL, fault injection write/fsync/link/commit, crash/restart và giới hạn cây.
- `test_gui_smoke.py`: hai cửa sổ Tk, account/search/download/sharing/rename, cancel/disconnect/close, tên local không biểu diễn được. `test_controller.py` kiểm tra thread/callback bằng event loop giả, không thay thế test GUI thật.
- `tests/slow/test_deadlines.py`: deadline production. Fault shim `tests/faults/io_faults.c` chỉ nạp cho server test qua LD_PRELOAD.

Báo cáo lịch sử `tests/results/checkpoint2.md` ghi clean release: 96 test không fail/skip, thêm 1 test deadline, demo 100 MiB qua hai client và hash đúng. Đây là bằng chứng có sẵn của baseline, không phải kết quả đã chạy lại trên máy Đức trong lần đọc này. Test sparse 10 GiB kiểm tra giới hạn metadata, không chứng minh truyền 10 GiB; fault injection không đồng nghĩa thử mất điện phần cứng.

Kiểm tra trực tiếp ngày 30/11/2026 ở checkout này:

| Kiểm tra | Kết quả quan sát |
| --- | --- |
| `python scripts/generate_contract.py --check` | PASS, generated contract hiện đồng bộ |
| Python Windows 3.11.15, `test_connection.py` | 3 PASS, 1 ERROR tại fake peer với ConnectionAbortedError/WinError 10053 trong ca slow trickle |
| WSL Ubuntu, cùng `test_connection.py` | 4/4 PASS, 0.221 giây; fake peer Windows không bắt ConnectionAbortedError, trong khi bộ test Linux chạy đạt |
| WSL `make contract-test server` | Dừng tại link contract_peer: `cannot find -lcrypto`; chưa chạy C contract tests và chưa build server ở lượt này |
| Full integration, GUI, release-check | Chưa chạy lại tại máy Đức trong lượt này; cần bổ sung dependency Linux rồi kiểm tra |

Makefile dùng `-Wall -Wextra -Werror`, link SQLite/OpenSSL/cJSON/pthreads. Gói cần cho môi trường đầy đủ được liệt kê trong README: build-essential, libsqlite3-dev, libssl-dev, libcjson-dev, python3, python3-tk, python3-jsonschema, xvfb. Config example chỉ mô tả defaults; server hiện dùng CLI flags, không tự load file conf. CI workflow nhận push ở `main`/`feat/net-transfer`, pull_request và workflow_dispatch; push riêng `feat/resources-gui` không nằm trong bộ lọc push hiện tại.

## Liên hệ các file lý thuyết

| Nguồn PDF đã đọc trước đó | Nội dung cần vận dụng |
| --- | --- |
| `Lec00.CourseIntroduction_20261.pdf` | Mục tiêu môn, quy trình project và server C/Linux |
| `Lec01.ReviewCProgramming.pdf` | Pointer/struct, ownership, cấp phát/free, buffer và file I/O; áp dụng Frame/Request/Reply/Db |
| `Lec02.ReviewComputerNetwork.pdf` | TCP/IP, address/port, transport, client-server; phân biệt reliability TCP với thành công nghiệp vụ |
| `Lec03.SocketAPIs.pdf` | socket/bind/listen/accept/connect/send/recv/close, sockaddr và byte order |
| `Lec04.TCP.pdf` | Byte stream, partial read/write, EOF và framing; là cơ sở read_exact/send_all/FSP |
| `Lec04.UDP.pdf` | Datagram boundaries, recvfrom/sendto, mất/gộp không giống TCP; kiến thức đối chiếu, baseline không dùng UDP |
| `Lec05.ConcurentServer_forking.pdf` | Concurrent clients, fork, đóng fd, SIGCHLD/waitpid/EINTR; baseline chọn pthread thay vì fork |
| `Lecture-presentation-Threads.pdf` | Race, mutex, thread lifecycle, dữ liệu riêng/chung; liên hệ registry, namespace và worker/Tk |
| `Application-protocol-Network_Programming_IT4062E.pdf` | Thiết kế message/state machine, command/reply, validation và lỗi; ví dụ giao thức ứng dụng là nền tảng để giải thích FSP |

## Tiếp tục phần Đức

M0 là freeze headers/schema/fixtures và contract tests; M1 là login/navigation thật; M2 là feature completion; M3 là S01–S22 cùng hardening S23–S26; M4 là clean build/demo/handover. Repo hiện có code và bằng chứng lịch sử cho các mốc này, nhưng khả năng chạy trên máy Đức và khả năng từng thành viên trình bày vẫn phải kiểm chứng riêng.

Khi người dùng yêu cầu triển khai hoặc sửa tiếp: đọc HEAD/diff mới, tập trung chuỗi `db/resource/path → ops/mutation/search → app/browser/operations/search`, dùng reservation/controller/ACL hiện có. Các scenario Đức cần giải thích trực tiếp là S08, S09, S12, S18, S19, S23, S26 và GUI S20. Giữ rõ phân công trách nhiệm theo đặc tả với attribution Git của baseline Dương bàn giao.
