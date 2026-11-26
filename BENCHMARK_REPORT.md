# Benchmark & Observability Report — Day 14

**Họ tên:** Trần Thị Hà Anh (2A202603887, K5-L3B)
**Ngày chạy:** 2026-11-26
**Môi trường:**
- Laptop Intel Core i7-1165G7 (4 nhân / 8 luồng), 16 GB RAM, Windows 11.
- Docker Desktop 28.4 (WSL2 backend, 8 CPU / 7.7 GB).
- Bước 1 (develop): agent và load generator chạy trực tiếp bằng Python 3.13 trên cùng máy.

Số liệu mục 2–3 lấy từ `reports/*.json`, mục 5 lấy từ `benchmark-results/*.csv`.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < **500 ms** | Mock LLM mất khoảng 120–180 ms, retrieval khoảng 20 ms, nên p50 khoảng 200 ms. 500 ms cho dư 2.5 lần p50 để chịu jitter và tải vừa phải, mà người dùng vẫn thấy phản hồi gần như tức thì. Đặt theo p95 chứ không theo avg vì avg che mất tail (xem 2.2). |
| Error rate `/ask` | < **2 %** | Upstream LLM giả lập lỗi khoảng 1% (`MOCK_ERROR_RATE=0.01`). 2% tức error budget gấp đôi mức lỗi nền, đủ để không báo động vì vài lỗi lẻ nhưng vẫn bắt được sự cố thật (alert ở mức 5% trong 1 phút). |
| Accuracy trên golden dataset | ≥ **85 %** (CI), mục tiêu 100% | Dưới 85%, khoảng 3/23 câu sai, đã là chất lượng tệ rõ rệt. Gate trong CI đặt 85% để không fail vì một câu, kết hợp điều kiện **không regression** so với baseline. Bản v2 sau khi sửa KB đạt 100%. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

`python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json` (`MOCK_SLOW_RATE` mặc định 0.03)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.19 | 205.1 | 235.7 | 1702.4 | 0.33% | ✅ PASS |
| 10 | 38.56 | 206.4 | 452.2 | 1701.6 | 1.33% | ✅ PASS |
| 50 | 85.14 | 217.6 | 656.5 | 1924.4 | 0.33% | ❌ FAIL (p95) |
| 100 | 47.18 | 775.5 | 5327.7 | 5701.4 | 1.33% | ❌ FAIL (p95) |

**Nhận xét:** RPS chỉ tăng gần tuyến tính ở mức thấp, sau đó bão hòa rồi **giảm**:

- **c=1 → c=10:** RPS tăng 9.2 lần (4.19 → 38.56), p50 gần như không đổi (~206 ms). Theo định luật Little, throughput ≈ concurrency / latency = 10 / 0.25 s ≈ 40 req/s, khớp với số đo. Agent còn dư năng lực, mỗi request vẫn được phục vụ ngay.
- **c=50:** RPS chỉ tăng thêm 2.2 lần (85.14, nếu tuyến tính phải khoảng 200), p95 vọt lên 656.5 ms. Request bắt đầu phải **xếp hàng**. Agent chạy **1 process uvicorn với 1 event loop**: phần chờ LLM là `asyncio.sleep` (không tốn CPU), nhưng parse JSON, Pydantic, middleware đo metrics và ghi log đều chạy tuần tự trên một core. Load generator (`httpx`) cũng chạy trên cùng laptop và tranh CPU.
- **c=100:** RPS **giảm** còn 47.18, p50 nhảy lên 775.5 ms, p95 lên 5.3 giây. Hệ thống quá tải: hàng đợi dài, chi phí context switch và quản lý 100 kết nối đồng thời (trên Windows) ăn mất thời gian xử lý. Little cũng khớp: 47.18 req/s × 1.84 s avg ≈ 87 request đang chờ.
- **Kết luận:** một instance chịu tốt khoảng 10–20 request đồng thời. Từ khoảng 50 trở lên phải scale ngang (thêm worker/instance sau load balancer), không thể chỉ tăng concurrency.

### 2.2 Tail latency

Agent v2 khởi động lại với từng giá trị `MOCK_SLOW_RATE`, mỗi lần chạy `--requests 300 --concurrency 20` (`reports/load_v2_slow_*.json`):

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 219.9 | 471.6 | 484.5 |
| 0.03 (mặc định) | 242.6 | 474.8 | 1713.0 |
| 0.1 | 380.2 | 1703.6 | 1726.9 |

**Nhận xét:**

- **p99 nhạy nhất.** Với 3% request chậm (mỗi request cộng thêm khoảng 1500 ms), p99 tăng từ 484.5 lên 1713.0 ms (gấp 3.5 lần), trong khi avg chỉ tăng 10% (219.9 → 242.6) và p95 gần như không đổi (471.6 → 474.8). Lý do: 3% request chậm nằm giữa top 1% và top 5%, nên chỉ p99 "nhìn thấy" chúng.
- Khi tỉ lệ chậm lên **10%**, vượt quá 5%, **p95** cũng nhảy lên 1703.6 ms và SLO p95 ≤ 500 ms bị vi phạm. avg lúc này mới tăng 73%, vẫn ở mức 380 ms, nhìn qua tưởng chấp nhận được.
- **Vì sao SLO không đặt theo average:**
  - avg trộn 97% request nhanh với 3% request rất chậm thành một con số "trông ổn", che mất trải nghiệm của nhóm người dùng tệ nhất.
  - Với 300 request, 3% tương đương 9 người phải chờ gần 2 giây mà avg không phản ánh.
  - Mỗi lượt dùng của người dùng gọi nhiều request, nên xác suất gặp ít nhất một request chậm cao hơn nhiều so với 1–3%.
  - SLO theo p95/p99 nói thẳng: "95%/99% request nhanh hơn X ms".
- Throughput cũng giảm khi tail tăng (88.24 → 74.87 → 44.7 req/s): request chậm giữ chỗ trong 20 slot concurrency lâu hơn.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 57.8 | 109.1 | 116.3 |
| Tổng cost (USD) | 0.000414 | 0.000762 | 0.000814 |
| Cost / câu đúng (USD) | 0.00041415 | 0.00003627 | 0.00003537 |
| Latency p50 / p95 (ms) | 157.3 / 202.9 | 217.5 / 1699.0 | 202.2 / 233.6 |
| Quality gate | FAIL (ngưỡng 80%) | PASS (ngưỡng 80%, 0 regression so với v1) | PASS (ngưỡng 100%, 0 regression so với v2) |

Lệnh:

```bash
python eval/run_eval.py --url http://localhost:8001 --out reports/eval_v1.json
python eval/run_eval.py --url http://localhost:8002 --out reports/eval_v2.json --baseline reports/eval_v1.json
# sửa KNOWLEDGE_BASE, tắt rồi bật lại v2
python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json
# → Quality gate (accuracy ≥ 100%, không regression): ✅ PASS · Câu được cải thiện: 2 · Câu bị regression: 0
```

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| security-02 ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | Retrieval không tìm được tài liệu nào (KB chưa có về JWT), nên agent trả lời chung chung. Thêm tài liệu keyword `["jwt", "api key"]`: "API key là chuỗi bí mật cố định, không tự hết hạn... JWT là **token** có **chữ ký** số, chứa user, role và thời điểm **hết hạn** (exp)..." |
| scaling-03 ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | KB chưa có về HPA. Thêm tài liệu keyword `["hpa", "kubernetes", "autoscal"]`: "Kubernetes HPA... tự tăng giảm số pod dựa trên **CPU**, **memory** hoặc **custom metrics** như RPS hay độ dài hàng đợi." |

Sửa trong `develop/utils/mock_llm.py` rồi chép sang `production/utils/mock_llm.py` để stack Docker ở mục 4 cũng đạt 100%.

Để tránh regression, keyword của tài liệu mới (`jwt`, `api key`, `hpa`, `kubernetes`, `autoscal`) **không xuất hiện trong 21 câu hỏi còn lại**. Vì vậy retrieval (chọn tài liệu có nhiều keyword trùng nhất) không thể chọn nhầm tài liệu mới cho câu khác. Eval cuối xác nhận 0 regression.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 (RAG) tăng accuracy từ 4.3% lên 91.3%. v1 chỉ "biết" vài câu chung chung.
- **Chi phí:** v2 tốn token gần gấp đôi (57.8 → 109.1 token/câu, vì tài liệu retrieve được nhét vào prompt), nên tổng cost tăng 1.84 lần. Nhưng **cost / câu đúng giảm 11.4 lần** ($0.00041415 → $0.00003627). v1 rẻ mỗi câu nhưng gần như toàn trả lời sai, tức là trả tiền cho câu trả lời vô dụng. Vì vậy so hai phiên bản phải dùng "cost / câu đúng", không phải "cost / câu".
- **Latency:** v2 chậm hơn khoảng 60 ms ở p50 (157.3 → 217.5 ms) do thêm bước retrieval (~20 ms) và prompt dài hơn (~0.2 ms/token). p95 1699.0 ms của `eval_v2.json` **không** phản ánh v2 chậm. Đó là 1 request rơi vào tail giả lập (`MOCK_SLOW_RATE`): với 23 mẫu, chỉ cần 2 request chậm là p95 nhảy vọt. Lần chạy sau (`eval_v2_fixed`), p95 chỉ còn 233.6 ms. Đúng như README cảnh báo, eval 23 câu không đủ để kết luận về latency; latency phải đo bằng load test (mục 2).
- **Kết luận:** v2 đáng đổi. Chi phí và latency tăng vừa phải, chất lượng tăng vượt trội.

### Exercise 7.1: Metrics

- **Counter** (chỉ tăng): `http_requests_total{method="POST",route="/ask",status="200"} 1.0`, `llm_tokens_total{model="mock-llm-small",type="input"} 91.0`, `llm_cost_usd_total{model="mock-llm-small"} 4.665e-05`.
- **Gauge** (lên xuống): `agent_in_flight_requests 0.0`, `agent_info{model="mock-llm-small",version="v2"} 1.0`.
- **Histogram** (bucket, sum, count): `http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 1.0`, `..._sum`, `..._count`; tương tự `llm_request_duration_seconds_*`.
- **Nếu label `route` dùng URL thật (`request.url.path`):** mỗi URL lạ mà bot quét (`/wp-admin`, `/.env`, `/a1b2c3`...) tạo thêm một tổ hợp label mới. Với `http_request_duration_seconds` có 12 bucket, mỗi URL lạ đẻ ra khoảng 14 time series (12 bucket + sum + count), cộng thêm series trong `http_requests_total` theo từng status. Hàng nghìn URL lạ thành hàng chục nghìn series:
  - **cardinality bùng nổ**: Prometheus tốn RAM và CPU, scrape chậm, có thể OOM;
  - dashboard và query `sum by (route)` chậm, chi phí lưu trữ tăng;
  - kẻ tấn công còn có thể cố tình đánh sập hệ thống giám sát bằng cách gửi URL ngẫu nhiên.

  Dùng route **template** (`/ask`, `/chat/{session_id}/history`) và gom URL không khớp vào `unmatched` sẽ giữ số series cố định.
- **Metric đã thêm:** `agent_question_length_chars` (Histogram, bucket 20/50/100/200/500/1000/2000 ký tự), observe trong `/ask` trước khi gọi LLM. Dùng Histogram chứ không dùng label `length=...` để tránh cardinality cao. Kiểm tra: câu hỏi 40 ký tự thì `agent_question_length_chars_bucket{le="50.0"} 1.0`, `_sum 40.0`.

### Exercise 7.3: Quality gate trong CI

Job CI: [`.github/workflows/eval.yml`](.github/workflows/eval.yml).

- Chạy trên mỗi PR đụng tới `06-lab-complete/benchmark-observability/**`.
- Các bước: cài dependencies, bật agent v2 (`MOCK_ERROR_RATE=0` để eval ổn định), chờ `/health`, chạy `python eval/run_eval.py --min-accuracy 0.85`, upload report.
- **Cách chặn merge:** `run_eval.py` trả **exit code 1** khi accuracy dưới ngưỡng hoặc có regression so với `--baseline`. Step đó fail thì job fail và check `quality-gate / eval` của PR chuyển đỏ. Bật branch protection "Require status checks to pass" cho nhánh `main` thì PR không merge được.
- Đã thử local: `run_eval.py --url http://localhost:8001 --min-accuracy 0.85` trên agent v1 in `Quality gate (accuracy ≥ 85%, không regression): ❌ FAIL` với `exit=1`; trên v2 đã sửa trả `exit=0`.

---

## 4. Observability stack (production)

_(CP8: làm sau giờ lab)_

### 4.1 Screenshot

- [ ] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals)
- [ ] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian)
- [ ] Một trace lỗi trong Jaeger (có event `exception`)
- [ ] Trang Alerts của Prometheus với ít nhất 1 alert đang **firing**

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | | | |
| B | `MOCK_SLOW_RATE=0.3` | | | |
| C | `LLM_MODEL=mock-llm-large` | | | |
| D | `docker pause` 1 instance | | | |
| E | `AGENT_VERSION=v1` | | | |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

...

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: ...
- Tổng thời gian: ... ms
- Span chiếm nhiều thời gian nhất: ... (... ms, ...%)
- Dòng log tương ứng (grep theo `trace_id`):

```json

```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | | | | | |
| 3 | | | | | |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

...

---

## 6. Kết luận

_(điền sau CP8)_
