# M4 — nghiệm thu kỹ thuật và bàn giao phần Đức

Ngày 30/11/2026, Asia/Bangkok. Nhánh `feat/resources-gui`, remote `https://github.com/dhduong710/File_Sharing_Application.git`.

Implementation được kiểm thử: **`9b52b20027ed61e71919ee5471a561c738696179`** (`Complete Duc resource and GUI implementation for checkpoint 2`), phát triển trên baseline Dương `0149826abfb82567dfd4b4b3d6523a1803f3faab`. Các commit báo cáo sau implementation chỉ cập nhật tài liệu/log, không thay source hoặc test đã nghiệm thu.

**M4 kỹ thuật phần Đức: PASS.** `make release-check` trả exit code 0: 119 test toàn bộ, không fail/error/skip, thêm 1 test deadline production và demo release 100 MiB thật với hai client. Clone vẫn sạch sau khi chạy. Diễn tập/sign-off của nhóm được ghi riêng bên dưới.

## Những phần M4 đã chuẩn bị

- Commit toàn bộ phần Đức từ M0–M3 vào đúng nhánh, dùng tên/email Git sẵn có của người dùng. Không gộp nhánh Bảo/Dương hoặc sửa lịch sử remote.
- Tách API consumer M0 sang `tests/test_contract_duc.py`, trả `tests/test_contracts.py` về nguyên bản. Vẫn tự được discover bởi `make contract-test` và `make test`, không sửa Makefile.
- Bổ sung [hướng dẫn bàn giao Đức](../../docs/checkpoint2-duc-handover.md): setup Linux/WSL, clone đúng nhánh, acceptance, demo hai cửa sổ GUI, thao tác cây/search/selection cũ và giải thích DB/path/resource/GUI.
- Dùng nguyên `make release-check`, fault shim, script demo và test GUI/integration của Dương; chạy thêm các test provider/ops/search/GUI/hardening của Đức qua discovery.
- Cập nhật README và ghi nhớ repo để lượt tiếp theo phân biệt baseline, phần Đức và bằng chứng mới.

## Clean-clone acceptance

Tạo clone bằng `git clone --no-local --single-branch --branch feat/resources-gui` từ repository local đã commit vào `/tmp/fsp-duc-m4-clean-.../repo`. Clone không dùng hardlink/object sharing với repo gốc. Trước build: SHA đúng `9b52b20`, `git status --porcelain` rỗng, chưa có thư mục `build`. Không sao chép working tree hoặc binary cũ vào clone.

Lệnh duy nhất của gate: **`make release-check`**. [Log đầy đủ](m4-duc-clean-release.txt) ghi SHA, lệnh, compiler, từng test, hash, timeout, demo và trạng thái clone sau chạy.

| Pha | Kết quả quan sát |
| --- | --- |
| Contract/API/schema/migration | 17 test PASS, 0.534 s |
| Framing | 9 test PASS, 0.108 s |
| Full suite dưới Xvfb | **119 test PASS**, 0 fail/error/skip, **120.982 s**; gồm 8 test GUI thật và 7 test M3 Đức |
| Production deadlines | **1 test PASS**, **120.647 s**; idle **120.050 s**, upload no-progress **29.992 s**, partial header **30.031 s**, trickle absolute **60.007 s**; heartbeat sống |
| Demo release riêng 100 MiB/hai tài khoản | **CHECKPOINT 2 DEMO PASS**; **104857600 byte**, SHA-256 đúng, **5 folder items**, **2 real clients**, không nạp fault shim |
| Kết thúc gate | **Exit code 0**, `git status --porcelain` rỗng; clone tạm tự dọn sau khi lưu log |

26 test contract/framing được chạy lại trong full suite; không cộng chúng thành số test riêng mới. Full suite bao gồm các kịch bản P0/P1 trong [ma trận baseline](checkpoint2.md), cộng kiểm tra riêng của Đức; ma trận baseline là mô tả coverage, còn kết quả quan sát hiện tại lấy từ log M4 này. Xem [M3 Đức](m3-duc.md) để biết lỗi FIFO và các race được bổ sung.

Phép đo streaming 100 MiB trong full suite:

- SHA-256: `4cbf988462cc3ba2e10e3aae9f5268546aa79016359fb45be7dd199c073125c0`.
- Python tracemalloc peak: **332289 byte**.
- Server VmHWM: **8632 KiB**.

Demo release riêng cũng trả cùng SHA-256 trên, đồng thời xác nhận fragmented/coalesced frames, reject duplicate login, retry upload ngắt kết nối từ byte 0 và đối soát STAT. Đây là demo không instrument, tách khỏi các fault-injection fixture của full suite.

Môi trường: WSL Ubuntu 24.04, GCC **13.3.0**, Python **3.12.3**, SQLite **3.45.1**, Tk **8.6**, Xvfb. Repo Windows không bị di chuyển; clone acceptance nằm trên filesystem Linux không có dấu cách để `LD_PRELOAD` hoạt động. Cảnh báo WSL về `D:\Kotlin\jbr\bin` không ảnh hưởng chạy test.

## Kiểm tra phạm vi thay đổi

So với `0149826`, production chỉ thay `server/src/db.c`, `resource.c`, `path.c`, `mutation.c` và `client/app.py`, `browser.py`, `operations.py`, `search.py`. M4 không thêm sửa production mới; thay đổi test chỉ là tách API consumer đã có sang file riêng.

Network/frame/dispatch/reservation/transfer, Python connection/controller/transfer/folder/transfer_view, auth/session/ACL/audit, shared headers/schema/migrations, Makefile/workflow, test baseline và fault shim giữ nguyên. Đối chiếu bằng Git diff với baseline, không suy ra tác giả từ tên branch. Log tái hiện M3 chỉ được bỏ hai dấu cách cuối dòng khi đóng gói; nội dung lỗi không đổi.

`git diff 0149826 --check` đạt sau khi chuẩn hóa khoảng trắng log. Commit báo cáo cuối chỉ thêm/cập nhật `AGENTS.md`, `docs/repository-context.md` và `tests/results/`; production/test source giống hệt commit đã chạy clean-clone gate, nên không cần chạy lại bộ acceptance cho thay đổi tài liệu thuần túy.

## Git và giới hạn bàn giao

Yêu cầu hiện tại của Đức cho phép commit và push lên **`origin/feat/resources-gui`** sau khi acceptance đạt. Không push `main`, nhánh người khác hoặc tag chung; không force-push. Tag `checkpoint2-demo` có sẵn thuộc release trước và không bao gồm các sửa đổi mới của Đức.

Workflow `.github/workflows/checkpoint2.yml` không có nhánh Đức trong bộ lọc push. **Remote CI: NOT RUN trong lượt này**; không đồng nhất push thành công với CI PASS. Không tự mở PR hoặc merge vào nhánh tích hợp.

**Diễn tập/cross-review/sign-off ba thành viên: chưa được xác nhận.** Tài liệu cung cấp checklist cho người dùng thực hiện; trợ lý không ký thay nhóm. Các bằng chứng GUI là chạy hai GUI thật dưới Xvfb, không phải đánh giá trực quan của từng thành viên trên desktop.

Crash tests là process crash, không thử mất điện phần cứng; giới hạn 10 GiB dùng sparse files/metadata, không truyền 10 GiB. Demo 100 MiB là truyền thật. Không chạy lại sanitizer trong lượt M4. Plain TCP, một session/account, không overwrite/resume và không exactly-once vẫn là các giới hạn thiết kế đã thống nhất.
