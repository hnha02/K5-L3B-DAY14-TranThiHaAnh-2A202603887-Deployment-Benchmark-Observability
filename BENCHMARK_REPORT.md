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

Stack chạy bằng `docker compose -p k5-day14-observability up -d --build` trong `production/`, gồm agent ×2, Nginx, Prometheus, Grafana, Jaeger và Locust. Tải nền là Locust headless 30 user, ramp-up 5.

**Lỗi trong code mẫu đã sửa:** container agent restart liên tục với `ModuleNotFoundError: No module named 'uvicorn'`. Lý do: user `agent` có home là `/app` (`useradd -d /app`) nên Python tìm user site-packages ở `/app/.local`, trong khi package nằm ở `/home/agent/.local`. Sửa bằng cách thêm `ENV PYTHONUSERBASE=/home/agent/.local` vào `production/Dockerfile`, giống Dockerfile của Part 5. Unit test alert: `promtool test rules /p/alert_rules_test.yml` → `SUCCESS`.

### Exercise 7.4: Đọc dashboard (30 user, 09:01:43 UTC, truy vấn bằng PromQL giống các panel)

| Signal | Giá trị |
|---|---|
| Traffic `/ask` | 18.69 req/s |
| p50 / p95 / p99 | 173.1 / 295.3 / 1865 ms |
| avg | 243.6 ms |
| Error rate | 0.68% |
| Req/s theo instance | 172.19.0.4: 9.237 · 172.19.0.8: 9.455 |
| Tokens/s | input 1458 · output 771 |
| Cost ước tính | $0.83/giờ |

1. **p95 = 295 ms, avg = 244 ms, nhưng p99 = 1865 ms.**
   - p95 và avg gần nhau vì 95% request có phân bố gọn (~170–300 ms).
   - Khoảng cách lớn giữa avg và **p99** (gấp 7.6 lần) cho thấy tail latency: khoảng 3% request chậm thêm ~1.5 s (`MOCK_SLOW_RATE=0.03`). avg bị kéo lên một chút nhưng không cho thấy có người dùng phải chờ gần 2 giây.
2. **Nginx chia gần đều:** 9.24 và 9.46 req/s, lệch khoảng 2%. Gọi `curl` liên tiếp cũng thấy `X-Served-By` đổi luân phiên 172.19.0.8 ↔ 172.19.0.4 (round-robin).
3. **Input tokens/s (1458) gần gấp đôi output (771)** vì prompt gồm system prompt, **tài liệu retrieve được** (RAG, v2) và câu hỏi. Câu trả lời chỉ là một đoạn ngắn. Đây cũng là lý do v2 tốn token hơn v1 (mục 3).
4. **`curl http://localhost:8080/metrics` → `404 Not Found`** (trang lỗi của Nginx). `nginx.conf` chặn `/metrics` từ bên ngoài, vì metrics lộ thông tin nội bộ (số request, chi phí, version, route), có thể bị lợi dụng để do thám, và scrape liên tục từ bên ngoài cũng tốn tài nguyên. Prometheus vẫn scrape được vì nó gọi thẳng `agent:8000/metrics` trong mạng nội bộ `obs_net`, không đi qua Nginx.

### 4.1 Screenshot

Docker Desktop bị treo giữa chừng vì máy hết RAM, nên stack phải bật lại sau khi khởi động lại máy. Các ảnh dưới đây chụp ở lần chạy thứ hai (~09:52–10:05 UTC), cùng cấu hình mặc định và tải 30 user. Số liệu Exercise 7.4 ở trên đo ở lần chạy đầu và khớp với ảnh: ảnh Grafana cho Traffic 18.5 req/s, Error rate 1.08%, p95 295.38 ms, 2 instance up.

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png). Panel Latency cho thấy p99 khoảng 2 s tách hẳn khỏi p50/p95/avg (khoảng 200–300 ms); req/s theo status gần như toàn 200.
- [x] Một trace chậm trong Jaeger: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png). Span `chat mock-llm-small` Duration **1.7 s**, instance `eb0b0d075a30`, 72/40 token (trace `5d7b25f0…`, chi tiết ở 4.3).
- [x] Một trace lỗi trong Jaeger: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png). Trace `021dce5…` 94.2 ms, `POST /ask` **503**, các span `agent.run` và `chat mock-llm-small` có dấu lỗi ❗. Event `exception` (`LLMError: Upstream LLM error: 503`) ghi ở 4.3.
- [x] Trang Alerts của Prometheus: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png). **2 alert cùng FIRING**: `AgentHighErrorRate` (thí nghiệm A) và `AgentInstanceDown` (thí nghiệm D), chụp lúc 10:05 UTC.

### 4.2 Thí nghiệm "phá hệ thống"

Mỗi thí nghiệm: sửa `production/.env`, chạy `docker compose -p k5-day14-observability up -d agent` (D thì dùng `docker pause`), rồi đo bằng script hỏi `GET /api/v1/alerts` mỗi 5 giây, tính từ lúc chạy lệnh tới lúc alert chuyển `firing`. Tải nền là Locust 30 user. Ngưỡng và `for` lấy từ `alert_rules.yml`.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (19.1–20.7%, ngưỡng 5%) | **93 s** lần 1 (09:13:04 → 09:14:36), **89 s** lần 2 (10:02:50 → 10:04:19). Pending ở +29–33 s, cộng `for: 1m` | **Error rate** chuyển cam/đỏ (~19.3%), **Requests/s theo status** có thêm đường 503 |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (p95 1.92 s, ngưỡng 1 s) | **145 s** (10:06:18 → 10:08:42). Pending ở +24 s, cộng `for: 2m` | **Latency p50/p95/p99**: p95 1919 ms và p99 1984 ms dính sát nhau, p50 vẫn 221 ms, avg 652 ms. Traffic giảm 18.4 → 14.9 req/s vì user phải chờ lâu hơn |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (lên $15.7/giờ, ngưỡng $2/giờ) | **149 s** (10:08:53 → 10:11:21). Pending ở +28 s, cộng `for: 2m` | **LLM cost USD/giờ** tăng từ $1.7 lên $16.7 (cửa sổ `rate[5m]` vẫn đang lên, tiến tới gấp khoảng 16 lần); latency p50 221 → 411 ms, p95 → 707 ms (model large chậm hơn 2.5 lần) |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` (`up{instance="172.19.0.6:8000"} == 0`) | **41 s** (10:04:27 → 10:05:07). Pending ở +11 s (scrape fail đầu tiên), cộng `for: 30s` | **Instances up** giảm 2 → 1. Req/s theo instance: instance còn lại gánh 10.7 req/s. Locust thấy request treo tới **10 s** (max 10005 ms, Nginx timeout → 504) nhưng panel Error rate của agent **không** đếm các lỗi này |
| E | `AGENT_VERSION=v1` | **Không có** | (không firing sau 150 s) | **Bảng version** đổi v2 → v1. **Retrieval hit ratio** mất hẳn: v2 có 18.56 hit/s ≈ 100%, v1 không gọi retrieval nên metric `agent_retrieval_total` không còn series. **Tokens/s** giảm một nửa (input 1469 → 684, output 780 → 372). Latency còn **tốt hơn** (p50 174 → 151 ms, p95 198 ms) |

**Ghi chú về `LLMCostBurnRateHigh`:**
- Alert này **đã firing từ 09:56, ngay ở cấu hình mặc định**. Với 30 user, khoảng 18.4 req/s × ~$0.000035/request × 3600 ≈ **$2.0–2.4/giờ**, vượt ngưỡng $2/giờ. Đây không phải báo động giả: ngưỡng trong `alert_rules.yml` được đặt cho mức tải thấp hơn. Production nên đặt ngưỡng theo budget thật (ví dụ $/ngày chia ra) hoặc theo **cost/request**, để alert không phụ thuộc vào traffic.
- Thí nghiệm C được đo khi alert đã về inactive (traffic giảm trong lúc làm B, cost còn $1.7/giờ), nên thời gian 149 s là thời gian thật để alert phản ứng.
- Sau khi đổi về v1 (E), alert vẫn firing thêm vài phút vì cửa sổ `rate[5m]` còn dữ liệu của model large (giá trị giảm dần 16.7 → 9.3). Đó là "dư âm" của C, không phải do E.

**Vì sao D dùng `docker pause` mà vẫn có 504 không hiện trên dashboard:**
- Container bị pause vẫn còn trong Docker DNS. Prometheus vẫn thấy target nhưng scrape thất bại, nên `up == 0`. Nếu `docker stop` thì target biến mất khỏi DNS và Prometheus coi như không còn target, không có alert.
- Request Nginx gửi tới instance bị pause chỉ treo tới timeout rồi Nginx trả 504. Agent không bao giờ xử lý xong các request này nên metric của agent không đếm. Đây là lý do cần giám sát cả ở tầng load balancer (log hoặc metric của Nginx) và **synthetic check** từ bên ngoài.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đổi sang v1 làm accuracy rơi từ 100% xuống 4.3% (mục 3), nhưng mọi metric hạ tầng đều "đẹp hơn": nhanh hơn, rẻ hơn, error rate không đổi. Metrics hạ tầng chỉ trả lời câu "service có chạy không", không trả lời được "service có trả lời **đúng** không". Muốn bắt loại sự cố này phải đo chất lượng:

1. **Chặn trước khi deploy:** quality gate eval trong CI (`run_eval.py --min-accuracy 0.85 --baseline ...`, job ở [`.github/workflows/eval.yml`](.github/workflows/eval.yml)). Bản v1 sẽ fail ngay với exit code 1, nên không merge hay deploy được.
2. **Theo dõi sau deploy:**
   - Chạy eval **định kỳ trên production** (canary hoặc synthetic: gửi golden dataset tới URL thật mỗi 15–30 phút), xuất kết quả thành metric `agent_eval_accuracy` rồi đặt alert khi dưới 85%.
   - Thêm **proxy metric** cho chất lượng, ví dụ retrieval hit ratio, rồi alert khi `rate(agent_retrieval_total{result="hit"}[5m]) / rate(http_requests_total{route="/ask"}[5m]) < 0.8`. Trong E, metric này rơi về 0 ngay lập tức, nên đây là tín hiệu sớm và rẻ.
   - Alert khi **`agent_info` đổi version** ngoài lịch release, hoặc khi tokens/câu giảm đột ngột.
3. **Phản hồi từ người dùng:** nút 👍/👎, tỉ lệ hỏi lại hoặc rephrase, LLM-as-judge chấm mẫu ngẫu nhiên 1–5% traffic.

### 4.3 Debug bằng trace

Trace chậm nhất (Jaeger → `observable-agent` → `POST /ask`, Min Duration 1s, Longest First; 35 trace ≥ 1 s trong khoảng 1.5 phút đầu dưới tải 30 user). Ảnh: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png).

- `trace_id`: `5d7b25f0e3fb5ed66652730f41037a2f`
- Tổng thời gian: **1762.3 ms**
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small`** (1740.8 ms, **98.8%**)

```text
POST /ask                       1762.3 ms (100.0%)
└── agent.run                   1759.0 ms ( 99.8%)  agent.version=v2, agent.question.length=23
    ├── agent.retrieve_context    17.3 ms (  1.0%)  retrieval.documents=1
    └── chat mock-llm-small     1740.8 ms ( 98.8%)  gen_ai.request.model=mock-llm-small
                                                    gen_ai.usage.input_tokens=72, output_tokens=40
```

→ Chậm nằm ở **upstream LLM** (một request rơi vào tail giả lập `MOCK_SLOW_RATE`), không phải ở code của agent hay ở retrieval (17 ms). Cách xử lý đúng là timeout, retry hoặc fallback sang model khác, chứ không phải tối ưu code.

- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 5d7b25f0e3fb5ed66652730f41037a2f`):

```json
{"ts": "2026-11-26T09:53:09.716684+00:00", "level": "INFO", "service": "observable-agent", "instance": "eb0b0d075a30", "event": "llm_call", "trace_id": "5d7b25f0e3fb5ed66652730f41037a2f", "span_id": "b1e1d789f7f2a898", "request_id": "7221a1050933", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 72, "output_tokens": 40, "cost_usd": 3.5e-05, "llm_ms": 1690.5}
{"ts": "2026-11-26T09:53:09.717336+00:00", "level": "INFO", "service": "observable-agent", "instance": "eb0b0d075a30", "event": "http_request", "trace_id": "5d7b25f0e3fb5ed66652730f41037a2f", "span_id": "b1e1d789f7f2a898", "request_id": "7221a1050933", "method": "POST", "route": "/ask", "status": 200, "ms": 1761.1}
```

`trace_id` và `instance` (`eb0b0d075a30`) trong log khớp với trace trong Jaeger. `ms=1761.1` khớp span gốc (1762.3 ms). `llm_ms=1690.5` là thời gian mock LLM tự đo bên trong lời gọi; span `chat` dài hơn khoảng 50 ms vì bao cả phần chuẩn bị prompt và ghi metrics quanh lời gọi.

**Trace lỗi** (`021dce5f14ec453b9c71337594202101`, 94.2 ms, instance `975076e15411`). Ảnh: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png).

```text
POST /ask                         94.2 ms  status=ERROR
└── agent.run                     92.0 ms  status=ERROR  LLMError: Upstream LLM error: 503 Service Unavailable (mock)
    │   event 'exception': exception.type=utils.mock_llm.LLMError, exception.escaped=False, exception.stacktrace=...
    ├── agent.retrieve_context    21.3 ms
    └── chat mock-llm-small       70.1 ms  status=ERROR  error.type=upstream_unavailable
            event 'exception': exception.type=utils.mock_llm.LLMError,
                               exception.message="Upstream LLM error: 503 Service Unavailable (mock)"
```

```json
{"ts": "2026-11-26T09:54:06.031504+00:00", "level": "INFO", "service": "observable-agent", "instance": "975076e15411", "event": "llm_error", "trace_id": "021dce5f14ec453b9c71337594202101", "span_id": "77bb9127b09aab49", "request_id": "aa971aef9a69", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T09:54:06.032231+00:00", "level": "INFO", "service": "observable-agent", "instance": "975076e15411", "event": "http_request", "trace_id": "021dce5f14ec453b9c71337594202101", "span_id": "77bb9127b09aab49", "request_id": "aa971aef9a69", "method": "POST", "route": "/ask", "status": 503, "ms": 93.5}
```

Lỗi đến nhanh (~94 ms, nhanh hơn request thành công) và agent trả 503 cho client.

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

`benchmark-results/scale_1_stats.csv`, `benchmark-results/scale_3_stats.csv`, dòng `POST /ask`:

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 59.80 | 200 | 360 | 1700 | 62 / 7156 (0.87%), toàn bộ là 503 từ mock LLM |
| 3 | 60.05 | 190 | 250 | 1700 | 69 / 7182 (0.96%), toàn bộ là 503 từ mock LLM |

(Dòng Aggregated, gồm cả `/health`: 1 instance 65.93 RPS, p95 350 ms; 3 instance 66.23 RPS, p95 240 ms.)

**Lưu ý về cách chạy:**
- Lệnh trong `CHECKPOINTS.md` (`docker compose run --rm locust ...`) **tự khởi động lại các service phụ thuộc** (locust → nginx → agent) theo `deploy.replicas: 2` trong compose. Vì vậy dù đã `--scale agent=1` hay `=3`, lúc Locust chạy thì số agent lại về **2**.
- Lần đo đầu của mình dính lỗi này: Prometheus cho thấy cả hai lần đều chỉ có 2 instance nhận request.
- Mình đo lại với **`docker compose run --rm --no-deps locust ...`** và kiểm tra bằng PromQL `sum by (instance) (increase(http_requests_total{route="/ask"}[2m]))` sau mỗi lần chạy:
  - scale_1: **1 instance** nhận toàn bộ 7285 request;
  - scale_3: **3 instance** nhận lần lượt 2427 / 2372 / 2391 request (Nginx chia đều).

**Giải thích kết quả:**

- **RPS không đổi (59.8 → 60.05)** vì Locust là tải **closed-loop**: 100 user, mỗi user gửi 1 request, chờ trả lời, rồi nghỉ 0.5–2 s (trung bình 1.25 s). Thông lượng tối đa ≈ 100 / (1.25 + 0.24) ≈ **67 req/s** (gồm cả `/health`; thực đo 66 req/s). RPS bị giới hạn bởi **hành vi người dùng**, không bởi năng lực server. Một instance đã đủ phục vụ 60 req/s nên thêm instance không làm RPS tăng. Muốn thấy RPS tăng khi scale phải tăng số user tới mức một instance bão hòa.
- **p95 cải thiện rõ (360 → 250 ms, −31%)**, p50 hầu như không đổi. Mỗi agent bị giới hạn `cpus: 0.5` và chạy 1 worker uvicorn. Ở khoảng 60 req/s, phần CPU-bound (parse JSON, Pydantic, tạo span OpenTelemetry, ghi metrics và log) bắt đầu xếp hàng trên một event loop, nên một phần request phải chờ thêm và p95 tăng. Chia cho 3 instance thì mỗi instance chỉ còn khoảng 20 req/s, hàng đợi biến mất, p95 về gần mức "không tải" (~250 ms = LLM ~200 ms + overhead).
- **p99 không đổi (1700 ms)**. Đây là **nút thắt thật: latency của upstream LLM**. Khoảng 3% request rơi vào tail giả lập (`MOCK_SLOW_RATE=0.03`, +1.5 s). Panel LLM latency cho thấy LLM p95 khoảng 198 ms ở cả hai lần chạy, còn p99 do request chậm của LLM quyết định. Thêm instance không làm LLM nhanh hơn. Muốn cải thiện p99 phải xử lý ở tầng gọi LLM: timeout + retry/hedging (gửi request dự phòng khi quá p95), cache câu trả lời, fallback sang model khác, hoặc streaming để người dùng thấy token đầu sớm hơn.
- **Failures giữ khoảng 0.9%** ở cả hai lần, toàn là `503 Service Unavailable` do mock LLM lỗi ngẫu nhiên (`MOCK_ERROR_RATE=0.01`), không phải do quá tải. Scale không thay đổi tỉ lệ lỗi upstream.

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. **Average nói dối, percentile nói thật.**
     - Với 3% request chậm, avg chỉ tăng 10% nhưng p99 tăng gấp 3.5 lần (mục 2.2).
     - Scale từ 1 lên 3 instance cải thiện p95 31% nhưng không động tới p99 (mục 5).
     - Mỗi percentile chỉ ra một nút thắt khác nhau: p95 là hàng đợi CPU, p99 là upstream LLM.
     - SLO phải đặt theo p95/p99, và phải nhìn cả hai.
  2. **Metrics hạ tầng xanh không có nghĩa là agent đúng.**
     - Đổi sang v1 làm accuracy rơi từ 100% xuống 4.3%, nhưng dashboard trông còn "khỏe" hơn (thí nghiệm E).
     - Với AI agent, eval chất lượng (golden dataset, quality gate trong CI, eval định kỳ trên production) quan trọng ngang với 4 Golden Signals.
     - So phiên bản phải dùng **cost / câu đúng**, không phải cost / câu.
  3. **Ba trụ cột phải nối được với nhau, và cách đo phải được kiểm chứng.**
     - Dashboard báo p99 cao, Jaeger cho thấy 98.8% thời gian nằm ở span `chat`, `trace_id` dẫn tới đúng dòng log JSON. Nhờ vậy debug mất vài phút thay vì đoán mò.
     - Chính công cụ đo cũng có thể sai: `docker compose run` tự scale lại agent, alert cost firing ngay ở cấu hình mặc định, lỗi 504 ở Nginx không hiện trên metric của agent.
     - Phải kiểm tra lại số liệu (ví dụ đếm request theo instance) trước khi kết luận.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?
  - **Chất lượng:**
    - `agent_eval_accuracy` từ eval định kỳ trên production, alert khi dưới 85%;
    - retrieval hit ratio, alert khi dưới 80% trong 10 phút;
    - tỉ lệ 👎 của người dùng.
  - **Tầng biên:**
    - metric và log của Nginx/LB (504, upstream timeout), alert khi 5xx ở LB khác 5xx ở agent;
    - **synthetic check** gọi `/ask` từ bên ngoài mỗi phút (giống 4 lệnh tự kiểm CP6).
  - **SLO dạng burn rate:** alert khi error budget bị đốt nhanh (multi-window: 1 giờ và 5 phút cùng vượt 14.4 lần), thay cho ngưỡng tức thời.
  - **Chi phí:** cost theo ngày so với budget thật, và **cost/request**; alert khi model hoặc version đổi ngoài lịch release (`changes(agent_info[10m]) > 0`).
  - **Bão hòa:** `agent_in_flight_requests` theo instance, CPU throttling của container (`container_cpu_cfs_throttled_seconds_total`), độ dài hàng đợi. Dùng làm tín hiệu cho autoscaling (HPA với custom metrics) trước khi p95 vượt SLO.
  - **Upstream LLM:** p99 riêng theo model hoặc provider, tỉ lệ 429/503 từ provider, alert khi LLM p99 > 2 s, kèm circuit breaker và fallback model.
