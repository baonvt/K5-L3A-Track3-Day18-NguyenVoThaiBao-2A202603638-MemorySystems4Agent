# Báo cáo cá nhân — Day18 Track3

## Thông tin và cách tái hiện

- Nguyễn Võ Thái Bảo · MSSV 2A202603638.
- Commit đã chạy `a49d65e380841229d6ccc5b05dfc47b47f7ae2b1`. [Repo cá nhân](https://github.com/baonvt/K5-L3A-Track3-Day18-NguyenVoThaiBao-2A202603638-MemorySystems4Agent)
- Môi trường kiểm chứng dùng Windows build 26300, Python 3.12.10 và các phiên bản trong [requirements.txt](../../lab/config/requirements.txt).

Chạy từ thư mục gốc repo bằng PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r lab/config/requirements.txt
.\.venv\Scripts\python.exe lab/tools/check_frozen.py
.\.venv\Scripts\python.exe lab/tools/test_lab.py --smoke -q
.\.venv\Scripts\python.exe lab/tools/test_lab.py -q
.\.venv\Scripts\python.exe lab/src/benchmark.py
```

## Thiết kế CP1–CP3

- **Lịch sử gần trong RAM.** Baseline giữ toàn bộ lượt user và assistant trong phiên. Advanced giữ nguyên các tin nhắn gần nhất sau khi compact. Cả hai định danh phiên bằng cặp `(user_id, thread_id)`, nên hai người dùng có thể sử dụng cùng thread ID. API thống kê nhận riêng thread ID và cộng số liệu các phiên có chung ID đó. [BaselineAgent](../../lab/src/agent_baseline.py) · [AdvancedAgent](../../lab/src/agent_advanced.py)
- **Hồ sơ bền vững.** Advanced ghi `User.md` UTF-8 với từng fact trên một dòng Markdown dạng `- field: value`. Giá trị mới cùng field thay thế giá trị cũ. Kho hồ sơ đo kích thước trên đĩa theo byte, thay tệp nguyên tử qua tệp tạm cùng thư mục và kiểm tra đường dẫn giải quyết về đúng vị trí được gán. ID phổ biến dạng chữ thường được giữ nguyên. Các ID còn lại được mã hóa khác biệt, tránh va chạm chữ hoa và chữ thường trên Windows. [UserProfileStore](../../lab/src/memory_store.py)
- **Compact theo thread.** Khi tổng token ước lượng của summary và các tin nhắn vượt ngưỡng, manager chuyển phần lịch sử cũ vào summary và tăng `compactions` nếu có tin nhắn được chuyển. Summary kế thừa fact cũ, áp dụng đính chính theo thứ tự xuất hiện và giữ tối đa sáu trích đoạn ngắn. Recent giữ nguyên vai trò, nội dung và thứ tự. Cấu hình mặc định kích hoạt ở 600 token ước lượng với đuôi 4 tin nhắn. Một tin nhắn dài vẫn có thể vượt ngưỡng. [CompactMemoryManager](../../lab/src/memory_store.py)
- **Trích xuất và ưu tiên dữ kiện.** Bộ luật dùng các cụm khẳng định như “đang sống ở” và “làm nghề” để chọn field, xử lý mệnh đề đính chính và bỏ các mẫu câu hỏi, giả định, câu đùa hoặc đi họp. Khi hồi đáp, hồ sơ bền vững được ưu tiên hơn summary và recent để một thread cũ tránh nhắc lại fact đã được sửa ở thread khác. Chỉ những field được hỏi mới xuất hiện trong câu trả lời recall. [extract_profile_updates và offline_response](../../lab/src/memory_store.py)

## Hai bảng benchmark CP4

### Standard benchmark

| Agent    |   Agent tokens only |   Prompt tokens processed |   Cross-session recall |   Response quality |   Memory growth (bytes) |   Compactions |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline |                2422 |                     11255 |                  0.000 |              0.000 |                       0 |             0 |
| Advanced |                2569 |                     17596 |                  1.000 |              5.000 |                     258 |             0 |

### Long-Context Stress benchmark

| Agent    |   Agent tokens only |   Prompt tokens processed |   Cross-session recall |   Response quality |   Memory growth (bytes) |   Compactions |
|----------|---------------------|---------------------------|------------------------|--------------------|-------------------------|---------------|
| Baseline |                2588 |                     21542 |                  0.000 |              0.000 |                       0 |             0 |
| Advanced |                2667 |                      8532 |                  1.000 |              5.000 |                     256 |             9 |

Standard có 10 conversation, 101 lượt huấn luyện và 14 câu recall. Stress có 1 conversation, 16 lượt huấn luyện và 3 câu recall. Sau mỗi conversation, từng câu recall được hỏi ngay trong một thread riêng. Benchmark cho mỗi suite một thư mục tạm với state riêng cho từng agent và tiếp tục giữ hồ sơ qua các conversation trong cùng suite. Hai lần chạy liên tiếp cho output giống nhau từng byte. [Log benchmark](../../lab/results/benchmark.txt)

- **Recall.** Chuẩn hóa Unicode NFC và `casefold()` trước khi tìm chuỗi kỳ vọng trong câu trả lời. Điểm mỗi câu là 1 nếu khớp tất cả, 0,5 nếu chỉ khớp một phần và 0 nếu thiếu hết hoặc danh sách kỳ vọng rỗng. Cột kết quả lấy trung bình trên các câu recall.
- **Quality.** Gọi `m` là số chuỗi khớp, `n` là số chuỗi kỳ vọng. Nếu `m = 0`, điểm bằng 0. Nếu `m > 0`, điểm bằng `4 × m / n` cộng 1 khi câu trả lời có tối đa 60 từ tính theo khoảng trắng. Cột lấy trung bình theo câu recall.
- **Token.** Estimator chung dùng `ceil(len(text.strip()) / 4)` và trả 0 cho chuỗi trống. Agent tokens cộng user và assistant đúng một lần mỗi lượt. Prompt tokens cộng toàn bộ ngữ cảnh được đưa vào từng lượt. Với Baseline, đó là lịch sử trong thread và user hiện tại. Với Advanced, đó là profile, summary và recent đã chứa user hiện tại. Hai agent đều tính cả lượt huấn luyện và lượt recall.
- **Bộ nhớ và compact.** Memory growth lấy tổng kích thước hồ sơ của mọi user sau suite trừ tổng kích thước trước suite. Compactions cộng trên các thread huấn luyện lẫn recall. [Giao thức và cài đặt benchmark](../../lab/src/benchmark.py)

## Phân tích và test CP5

Ở Standard, Advanced đạt 14/14 câu recall đầy đủ. Việc đọc lại hồ sơ đã học giúp Advanced trả lời trong thread mới. Test cá nhân khởi tạo lại agent để kiểm chứng dữ kiện vẫn đọc được từ đĩa. Advanced phải xử lý thêm 6.341 token prompt ước lượng, tăng 56,3% so với Baseline. Với thread ngắn, hồ sơ được nạp thêm mỗi lượt và chưa có lần compact nào để bù phần tăng này.

Ở Stress, Advanced đạt 3/3 câu recall đầy đủ và compact 9 lần. Prompt giảm từ 21.542 xuống 8.532 token ước lượng, tương đương giảm 60,4%. Cột agent tokens tăng từ 2.588 lên 2.667 vì Advanced sinh các câu trả lời recall có dữ kiện. Prompt giảm nhờ bớt lặp lại phần lịch sử cũ dù câu trả lời dài hơn.

Profile tăng 258 byte ở Standard và 256 byte ở Stress. Các field được thay thế theo khóa và có giới hạn độ dài, nên lặp lại một fact không làm tăng file vô hạn. Tổng dung lượng vẫn tăng theo số user và theo ghi chú thêm vào hồ sơ. Summary có thể mất chi tiết khi cắt trích đoạn. Luật trích xuất cũng có thể hiểu sai câu mỉa mai, câu nói gián tiếp và những cách diễn đạt ngoài phạm vi mẫu tiếng Việt đã hỗ trợ.

Có một lỗi ở lần chạy đầu khi hồ sơ đã lưu đúng Nha Trang nhưng bộ nhận diện câu hỏi bỏ sót cách nói “nơi mình đang sống”. Mẫu nhận diện nơi ở đã được mở rộng và kiểm lại bằng test khởi động lại agent. Một lỗi khác cho phép cụm mô tả “nghề nghiệp mới” ghi đè nghề đã lưu. Luật mới yêu cầu câu khẳng định có dấu hiệu gán giá trị rõ ràng như “là” hoặc “chuyển sang làm”.

Bốn test cá nhân kiểm tra các hành vi sau.

1. CRUD hồ sơ, sửa đúng lần xuất hiện đầu tiên, độ dài UTF-8 và phân biệt ID `mai` với `Mai`.
2. Compact nhiều lần mà vẫn giữ tên cũ, phần recent đầy đủ và counter riêng theo thread.
3. Nhớ qua instance mới với ca ngoài dataset, gồm chuyển từ Montréal đến Helsinki, đổi nghề, câu giả định, câu đùa và hai user dùng chung thread ID.
4. Đối chiếu số token tích lũy từ từng lượt và kiểm chứng Advanced xử lý ít token prompt hơn trên cùng chuỗi dài.

So khớp chuỗi có thể cho điểm cao dù câu trả lời đồng thời chứa fact cũ. Test correction vì vậy kiểm tra cả sự vắng mặt của giá trị lỗi. Quality là phép đo heuristic trên các câu recall. Estimator ký tự chỉ dùng để so sánh lượng ngữ cảnh và không đo tokenizer, độ trễ hay hóa đơn của dịch vụ LLM. [Test cá nhân](../../lab/tests/student/test_agents.py) · [Log core 27/27](../../lab/results/pytest-core.txt) · [Log cá nhân 4/4](../../lab/results/pytest-student.txt)

## Tự kiểm chứng của người nộp

Các kết quả phía trên dùng làm mốc đối chiếu. Bảng dưới đây dành cho kết quả người nộp trực tiếp quan sát được.

| Việc thực hiện | Nội dung ghi lại sau khi làm | Trạng thái |
| --- | --- | --- |
| Chạy lại checker, toàn bộ test và hai lượt benchmark bằng các lệnh ở đầu báo cáo | Commit đã chạy, số test đạt, kết quả checker và hai lượt benchmark có trùng nhau hay không | Chưa có xác nhận của người nộp |
| Tự thử một ca đính chính với dữ kiện mới ngoài dataset | Chọn hai địa danh mới, dạy nơi ở cũ rồi đính chính. Mở User.md và hỏi lại bằng một Advanced instance mới, cùng thư mục state nhưng khác thread. Ghi giá trị còn trong hồ sơ và câu trả lời nhận được | Chưa có xác nhận của người nộp |
| Tự đọc và giải thích đường đi của một lượt reply và một lần compact | Chỉ ra nơi cập nhật hồ sơ, nơi cộng token user hiện tại và điều kiện tăng compactions. Giải thích vì sao hai cột token có thể thay đổi theo hai hướng khác nhau | Chưa có xác nhận của người nộp |

## Bonus và đối chiếu rubric

Bảng dưới tổng hợp bằng chứng kỹ thuật theo từng mục rubric. Điểm chính thức do người chấm xác định, gồm việc kiểm tra phần người nộp tự thực hiện và giải thích.

| Tiêu chí | Điểm tối đa | Bằng chứng |
| --- | ---: | --- |
| C1 | 5 | Estimator dùng chung và test chuỗi trống, Unicode, văn bản dài |
| C2 | 10 | CRUD, đo byte, tách hồ sơ và kiểm tra đường dẫn |
| C3 | 15 | Bảo toàn recent, kế thừa summary và giảm prompt ở Stress |
| C4 | 10 | Baseline nhớ trong thread, có hai bộ đếm và không tạo hồ sơ |
| C5 | 15 | Advanced nhớ lại qua instance mới và tính cả ba lớp ngữ cảnh |
| C6 | 10 | Đính chính, lọc nhiễu và tách user khi trùng thread ID |
| C7 | 10 | Đủ sáu chỉ số, có công thức recall và quality |
| C8 | 10 | Recall ngay sau conversation, thread riêng và state sạch |
| C9 | 5 | Bốn test cá nhân với assertion hành vi |
| C10 | 10 | Hai bảng, phân tích, log thật và commit tái hiện |

Bonus 0/10. Phạm vi thực hiện là bài bắt buộc chạy offline. B1 (confidence threshold), B2 (memory decay) và B3 (live mode) đều chưa thực hiện.

## AI và tài liệu tham khảo

Codex được sử dụng để triển khai code, viết test cá nhân, chạy kiểm chứng và soạn báo cáo từ số liệu thực. Kiểm tra toàn bộ trả về 51 test đạt, gồm 20 test hạ tầng, 27 test chấm tự động và 4 test cá nhân. Checker xác nhận 39/39 tệp khóa khớp. Tài liệu làm căn cứ là [hợp đồng benchmark](../../docs/contracts.md), [checkpoint](../../docs/CHECKPOINTS.md) và [rubric](../../docs/RUBRIC.md).
