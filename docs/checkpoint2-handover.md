# Bàn giao kỹ thuật Checkpoint 2 — Group 14

Mốc này gồm M3 (kiểm thử độ bền và sửa lỗi) và M4 (build sạch, hai GUI,
demo thật, tài liệu và tag bàn giao). Ma trận kết quả, commit được kiểm thử và
log gốc nằm trong [báo cáo nghiệm thu](../tests/results/checkpoint2.md).

## Chạy lại từ đầu

```sh
sudo apt-get install build-essential libsqlite3-dev libssl-dev libcjson-dev python3 python3-tk python3-jsonschema xvfb
git clone --branch checkpoint2-demo https://github.com/dhduong710/File_Sharing_Application.git
cd File_Sharing_Application
make release-check
```

Lệnh clone theo tag dùng được sau khi bạn push tag lên GitHub. Trong checkout
hiện tại, có thể chạy ngay `make release-check`. Lệnh này build contract, chạy
bộ đầy đủ dưới Xvfb, kiểm tra timeout production rồi chạy demo 100 MiB với hai
client và server tạm. Riêng phép đo timeout cần khoảng hai phút. Dữ liệu test
được tạo trong thư mục tạm; fault shim chỉ được nạp bởi fixture M3.

Để demo trực tiếp, dùng một thư mục dữ liệu riêng và mở hai cửa sổ GUI:

```sh
make server
./build/fsp_server --host 127.0.0.1 --port 9090 --data-dir /tmp/checkpoint2-live
# Hai terminal khác, mỗi terminal chạy:
python3 -m client.app --host 127.0.0.1 --port 9090
# Kịch bản tự động bổ sung:
python3 -m scripts.demo_checkpoint2 --host 127.0.0.1 --port 9090
```

Kịch bản tự động chạy framing phân mảnh/gộp, hai tài khoản, từ chối login
trùng, truyền và đối chiếu SHA-256, mất kết nối upload rồi retry từ 0, đối
soát STAT, thư mục rỗng/lồng nhau, quản lý tài nguyên, chia sẻ/tìm kiếm/log.
Kết quả cuối phải là `CHECKPOINT 2 DEMO PASS`. Mật khẩu demo được tạo ngẫu
nhiên trong bộ nhớ, không in ra hoặc lưu vào repository.

## Dương — mạng, giao thức và truyền dữ liệu

Các file cần trình bày: `server/src/net.c`, `frame.c`, `dispatch.c`, `main.c`,
`reservation.c`, `transfer.c`; phía client là `protocol.py`, `connection.py`,
`controller.py`, `transfer.py`, `folder.py`, `local.py`, `transfer_view.py`.

1. Header FSP/1 dài 12 byte, DATA chứa ID/offset uint64 big-endian và tối đa
   65.536 byte dữ liệu. TCP không có ranh giới bản tin: đọc đủ header, kiểm
   tra độ dài trước cấp phát, rồi đọc đủ payload. Không gửi trực tiếp struct C.
2. Một worker C sở hữu một socket/Db/Session. Client có một worker network,
   một kết nối, không pipeline request. GUI chỉ submit job; callback về Tk
   qua `after`, progress tối đa 10 lần/giây. Cancel dùng Event và shutdown
   socket; worker dọn tài nguyên. Không gửi JSON từ thread GUI.
3. Upload: resolve parent → ACL write → reserve WRITE(parent) → staging →
   READY → DATA đúng ID/offset, hash và kiểm tra ACL theo chunk → COMMIT kiểm
   tra size/hash/quyền → fsync/blob/SQL commit → phản hồi. File rỗng không gửi
   DATA. Metadata chưa commit thì không có file hoàn chỉnh trong LIST.
4. Download: resolve/guard/read ACL → READ(file) pin → mở blob bất biến →
   READY/DATA/DONE. Client kiểm tra thứ tự, tổng byte, SHA-256 và DONE cùng rid,
   fsync file tạm rồi publish không ghi đè. Lỗi giữa chừng xóa file tạm.
5. Reservation dựa trên ID vật lý và quan hệ tổ tiên. Read/read cùng tồn tại;
   có write và vùng chồng nhau thì TRANSFER_CONFLICT. Upload giữ parent nên
   có thể chặn cả tên sibling. ACL_SET không bị reservation chặn. Không giữ
   namespace mutex khi gửi/nhận, hash hoặc copy nhiều byte.
6. Sai ID/offset hoặc CONTROL sai khi đang nhận DATA: đóng kết nối. COMMIT
   hợp lệ nhưng size/hash/quyền sai: ERROR rồi về IDLE. Nếu đã publish nhưng
   không tạo/gửi được phản hồi, đóng để client nhận UncertainUploadError và
   đối soát STAT; không báo một ERROR giả rằng tài nguyên chưa được tạo.
7. Folder là chuỗi thao tác, không phải một transaction toàn cây. Manifest
   ghi từng mục, root là `.`, lưu trạng thái sau mỗi mục. Retry xác minh hash
   trước khi skip, không tự replay COMMIT, không hỗ trợ byte-range resume.
   Tên local không hợp lệ được giữ dưới dạng JSON escape trong mục failed;
   trước mọi retry/I/O vẫn kiểm tra đường dẫn, symlink và giới hạn.

Minh chứng nên mở: các ca S01–S04/S06–S10/S14–S17/S20–S22 trong
`tests/test_hardening.py`, `test_m2.py`, `test_framing.py`,
`test_gui_smoke.py` và `tests/slow/test_deadlines.py`.

## Bảo — tài khoản, session, ACL và log

Các file: `auth.c`, `session.c`, `acl.c`, `audit.c` và các panel account,
sharing, activity. Trình bày PBKDF2-HMAC-SHA256 với salt 16 byte, 600.000
vòng; password 8–128 **byte UTF-8**, so sánh constant-time, lỗi đăng nhập
chung và không lưu plaintext. Claim session nguyên tử sau khi kiểm tra
mật khẩu; EOF/timeout chỉ gỡ đúng sid. Năm lần AUTH_FAILED trên cùng một
socket thì trả lỗi lần thứ năm rồi đóng; đây không phải giới hạn brute-force
toàn mạng.

Owner có toàn quyền. Người khác theo ACL gần nhất, bao gồm explicit `none`;
`inherit` xóa dòng ACL. Shared alias cần positive grant tại anchor, kiểm tra
read/traverse trên từng thư mục từ anchor đến đích. Direct grant cho child
không cho phép leo lên physical parent riêng tư. ACL_SET chỉ owner, bump
version; stream kiểm tra lại quyền theo chunk/commit. ACL_GET của nonowner
không trả toàn bộ grants. GUI không hiển thị kết quả ACL của lựa chọn cũ.

Audit chạy sau khi nhả namespace lock, transaction ngắn riêng. Không ghi
password/raw JSON. LOG_LIST chỉ trả log của uid hiện tại, cursor theo offset;
lỗi ghi log hiển thị stderr đã lọc và không đảo ngược thao tác đã commit.

## Đức — namespace, SQLite, thao tác cây và GUI

Các file: `db.c`, `resource.c`, `path.c`, `ops.c`, `mutation.c`, `search.c`;
`app.py`, `browser.py`, `operations.py`, `search.py`. SQLite dùng WAL, foreign
keys, transaction và unique(parent_id,name). Tên người dùng là đường dẫn
logic; blob có tên random opaque, openat/no-follow. Khởi động sweep staging,
blob mồ côi và từ chối mở database nếu thiếu blob đã commit.

COPY kiểm tra toàn cây, kể cả descendant người gọi không nhìn thấy. Snapshot
và reservation trước, nhả lock khi copy/hash/stage, khóa lại kiểm tra route,
ACL/version rồi insert toàn bộ metadata trong một transaction. Destination
owner sở hữu bản sao, không copy explicit grants. MOVE/RENAME giữ ID, tăng
version; root/alias anchor được bảo vệ; cycle và overwrite bị từ chối.
Tạo Entry JSON của mutation trước COMMIT để lỗi cấp phát có thể rollback.

SEARCH duyệt route được phép, bỏ thư mục bị cấm, filename substring không
phân biệt hoa/thường ASCII, dedup real ID bằng canonical path nhỏ nhất rồi
paginate. DOWNLOAD_INIT luôn kiểm tra lại kết quả search và guard. Client
refresh CWD/selection/quyền sau thay đổi hoặc disconnect.

## Thứ tự diễn tập cho ba thành viên

Dương mở framing test và giải thích read_exact; Bảo đăng nhập hai tài khoản
và thử trùng login; Đức thao tác cây; Dương truyền 100 MiB/thư mục và demo
mất kết nối; Bảo/Đức trình bày grant read → read_write → revoke, search và
log. Cuối cùng từng người giải thích API mình cung cấp, API mình gọi, ai
sở hữu bộ nhớ/fd và lock nào đang được giữ.

Bộ test và tài liệu là bằng chứng kỹ thuật. Khả năng trình bày và việc từng
thành viên tự chạy trên máy riêng cần được nhóm diễn tập; không được ghi
thành kết quả quan sát của trợ lý khi chưa thực hiện.

## Đẩy bản bàn giao lên GitHub

Theo yêu cầu mới nhất, bạn tự push. Khi remote sẵn sàng xác thực:

```sh
git push -u origin feat/net-transfer
git push origin fsp-contract-v1 checkpoint2-demo
```

GitHub Actions chạy `make release-check` khi nhánh được push. Trạng thái CI
trên GitHub chỉ có sau lần push đó; kết quả chạy local nằm trong report.

Các giới hạn thiết kế vẫn giữ nguyên: TCP không mã hóa (demo localhost/LAN
tin cậy), một session mỗi account, không overwrite, không resume theo offset,
folder không atomic, không bảo đảm exactly-once khi mất phản hồi. Các phép
thử 10 GiB dùng sparse file/metadata để kiểm tra giới hạn, không tuyên bố đã
truyền 10 GiB qua mạng. 100 MiB được truyền và hash thật.
