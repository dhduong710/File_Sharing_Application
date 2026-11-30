# Checkpoint 2 — bàn giao phần Nguyễn Anh Đức

Nhánh: `feat/resources-gui`. Báo cáo chạy M4 và SHA nguồn được kiểm thử nằm ở [m4-duc.md](../tests/results/m4-duc.md). Tài liệu này bổ sung phần Đức trên baseline Dương `0149826`; hướng dẫn nhánh/tag và số test trong báo cáo lịch sử của Dương không đại diện cho bản Đức hiện tại.

## Build sạch và chạy lại acceptance

Server C và client truyền file chạy trên Linux/WSL Ubuntu. Có thể giữ repo làm việc trên Windows; riêng acceptance cần đường dẫn Linux không chứa dấu cách để fault shim `LD_PRELOAD` nạp đúng. Không cần di chuyển/xóa thư mục repo hiện có.

Chạy trong Ubuntu, chọn thư mục đích mới:

```sh
sudo apt-get install build-essential libsqlite3-dev libssl-dev libcjson-dev python3 python3-tk python3-jsonschema xvfb
git clone --single-branch --branch feat/resources-gui https://github.com/dhduong710/File_Sharing_Application.git ~/fsp-duc-checkpoint2
cd ~/fsp-duc-checkpoint2
git rev-parse HEAD
make release-check
```

`release-check` của Dương được dùng nguyên vẹn: contract/header/schema/migration/framing → full suite dưới Xvfb → timeout production khoảng 120 giây → demo 100 MiB thật với hai tài khoản. Thư mục dữ liệu của test là tạm, không dùng database demo của bạn. Dấu hiệu đạt: mọi test OK, không skip GUI, `CHECKPOINT 2 DEMO PASS` và exit code 0. Lỗi dependency hoặc skip display phải được giải quyết trước khi ghi PASS.

Test riêng của Đức, sau khi `make server build/io_faults.so build/contract_peer`:

```sh
PYTHONPATH=tests xvfb-run -a python3 -m unittest test_contract_duc test_m1_duc test_ops test_search test_gui_duc test_m3_duc -v
```

Để tái hiện đúng commit implementation thay vì đầu nhánh mới nhất, checkout SHA trong báo cáo M4 trước `make release-check`. Các commit bổ sung báo cáo sau đó chỉ chứa tài liệu/log; báo cáo phải nêu rõ sự khác nhau này.

## Demo phần Đức bằng hai cửa sổ GUI

Trong Ubuntu có desktop/WSLg, chạy server với một data directory mới:

```sh
make server
demo_data=$(mktemp -d /tmp/fsp-duc-live.XXXXXX)
./build/fsp_server --host 127.0.0.1 --port 9090 --data-dir "$demo_data"
```

Mở hai terminal khác, mỗi terminal chạy `python3 -m client.app --host 127.0.0.1 --port 9090`. Dùng hai tài khoản demo tự tạo trong tab Account; không dùng mật khẩu thật. Khi cần chạy demo tích hợp tự động trên server này: `python3 -m scripts.demo_checkpoint2 --host 127.0.0.1 --port 9090`. Script tạo tài khoản riêng, không thay tài khoản đang đăng nhập GUI.

| Bước | Thao tác | Kết quả cần trình bày |
| --- | --- | --- |
| 1. Cây thư mục | Alice tạo `/docs`, `/archive`, `/docs/empty`, upload file `Đức.txt` vào `/docs` | LIST đúng tên UTF-8, thư mục rỗng tồn tại, CWD mỗi user độc lập |
| 2. Điều hướng | Vào `/docs`, gõ `/chua-di` nhưng chưa bấm Go; mở New folder rồi hủy; thử Go tới đường dẫn không tồn tại | Đích mặc định vẫn thuộc CWD `/docs`; lỗi CD khôi phục ô địa chỉ, không đổi CWD giả |
| 3. Mutation | Rename file trong `/docs`; Copy sang `/archive`; Move bản sao; Delete bản sao | Không overwrite; rename/move giữ ID và tăng version, COPY có ID mới; xóa không ảnh hưởng nguồn |
| 4. Chu kỳ và tên trùng | Copy/Move `/docs` vào `/docs/empty/loop`; tạo lại tên đang tồn tại | INVALID_PATH/ALREADY_EXISTS, không xuất hiện cây đích dở dang |
| 5. Chia sẻ và search | Alice grant Bob read trên `/docs`; Bob Search tên file từ `/`, chọn kết quả rồi Download selected | Bob chỉ thấy route được cấp quyền, download khớp nội dung, không có kết quả trùng ID |
| 6. Selection cũ | Bob giữ kết quả search; Alice đổi ACL/version hoặc revoke; Bob thử Download selected | Báo lỗi stale/denied, không có file đích dở dang; GUI refresh/xóa selection, không tự replay |
| 7. GUI và cleanup | Thử query rỗng sau query thành công; logout/disconnect; đóng một cửa sổ lúc đang truyền | Không giữ kết quả cũ dưới query mới; cache/session được xóa; cửa sổ còn lại vẫn hoạt động |

Trong demo thủ công không cần tạo FIFO hoặc kill server chứa dữ liệu đang dùng. Mở test M3/log để giải thích các tình huống đó; fixtures tự tạo dữ liệu dùng một lần. Dừng server demo bằng Ctrl+C sau buổi chạy.

## Những phần Đức cần giải thích

| File/luồng | Nội dung chính |
| --- | --- |
| `db.c` | Mỗi worker một SQLite connection; WAL, FULL, FK, busy timeout; transaction đăng ký/root; startup kiểm tra committed blob rồi sweep |
| `resource.c` | Node/Entry, staging và publish blob opaque; openat/NOFOLLOW; O_NONBLOCK giúp từ chối FIFO trước khi có thể treo; validation regular file/size vẫn giữ |
| `path.c` | Namespace ảo khác đường dẫn hệ điều hành; shared anchor không cho leo vào parent riêng tư; `resolve_parent` chỉ publish output khi thành công; guard ID/version |
| `ops.c`, `mutation.c` | CRUD, no-overwrite/cycle; quyền toàn cây; reserve trước bulk copy, nhả mutex khi I/O, recheck ACL/version trước transaction; rollback/dọn orphan khi lỗi |
| `search.c` | Filename substring, ASCII folding, lọc ACL trước pagination; dedup real ID; DOWNLOAD_INIT kiểm tra lại selection |
| `app.py`, `browser.py`, `operations.py`, `search.py` | Panel submit qua controller sẵn có; callback Tk main thread; address đang nhập khác CWD xác nhận; stale selection refresh mà không replay; subclass transfer view đặt trong file Đức |

Quyền sở hữu: `db_sql` là pointer mượn; `Entry`/`ResourceRef` là output caller cung cấp; fd từ `resource_open_read` do caller đóng; `Reply.data` chuyển cho dispatcher; giữ reservation qua bulk I/O nhưng không giữ namespace mutex khi copy/hash/network. Không tạo resolver/codec/controller thứ hai.

## Tích hợp và phạm vi bàn giao

Các sửa production so với baseline chỉ nằm ở `db.c`, `resource.c`, `path.c`, `mutation.c` và bốn file GUI Đức nêu trên. `ops.c`/`search.c` đã đúng được tái sử dụng. Test M0 consumer được tách thành `test_contract_duc.py`; `test_contracts.py` trở về nguyên bản để giảm xung đột. Các module Dương/Bảo, Makefile, workflow, headers/schema/migration và fault shim giữ nguyên.

Nhánh `feat/resources-gui` được push theo yêu cầu hiện tại của Đức. Workflow hiện chỉ nhận push ở `main`/`feat/net-transfer`, PR và workflow_dispatch, vì vậy không suy ra CI đã chạy từ việc push nhánh Đức. Có thể mở PR về nhánh tích hợp khi nhóm yêu cầu; báo cáo local là bằng chứng của lượt này.

Tag `checkpoint2-demo` có sẵn thuộc release trước; không đổi hoặc push lại tag đó cho bản Đức. Clean build/test/demo kỹ thuật không thay thế việc ba thành viên tự trình bày, cross-review và sign-off. Phần này cần nhóm diễn tập, chưa được trợ lý xác nhận thay.
