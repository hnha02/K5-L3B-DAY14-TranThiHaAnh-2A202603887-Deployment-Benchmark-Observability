# Day 14 Lab - Mission Answers

> Học viên: Trần Thị Hà Anh · MSSV 2A202603887 · Lớp K5-L3B

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found

Trong `01-localhost-vs-production/develop/app.py`:

1. **Hardcode secret trong code** (dòng 17–18): `OPENAI_API_KEY = "sk-hardcoded-..."` và `DATABASE_URL` có cả mật khẩu `password123`. Push lên GitHub là lộ key ngay, và đổi key thì phải sửa code rồi deploy lại.
2. **Log ra secret** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Ai đọc được log (log aggregator, người trực ca) cũng đọc được key.
3. **Dùng `print()` thay cho logging có cấu trúc** (dòng 33, 38): không có level, không có timestamp, không parse được bằng máy, và log luôn toàn bộ câu hỏi/câu trả lời của user (dữ liệu cá nhân).
4. **Bật debug cứng** (dòng 21 `DEBUG = True`, dòng 53 `reload=True`): reload theo dõi file, tốn tài nguyên và không nên bật trên production. Không có cách tắt mà không sửa code.
5. **Bind `host="localhost"`** (dòng 51): chỉ nhận kết nối từ chính máy đó. Chạy trong container thì bên ngoài không gọi vào được.
6. **Port cứng 8000** (dòng 52): Railway/Render cấp port qua biến `PORT`, app không đọc nên platform không route được.
7. **Không có health check** (`GET /health` trả 404): platform không biết agent còn sống hay đã treo, nên không tự restart được.
8. **Không xử lý shutdown**: không có lifespan, không bắt SIGTERM. Khi platform tắt container, request đang chạy bị cắt ngang.
9. **Không có config management** (dòng 21–22): `MAX_TOKENS`, `DEBUG` là hằng số trong code, mỗi môi trường muốn khác nhau phải sửa code.

**Phát hiện thêm khi chạy trên Windows:** gọi `POST /ask?question=Hello` lần đầu trả **500 Internal Server Error**. Lý do: `print()` ở dòng 38 in câu trả lời tiếng Việt, console Windows dùng code page `cp1252` nên ném `UnicodeEncodeError: 'charmap' codec can't encode character 'đ'`. Cùng code đó chạy được trên Linux/macOS (UTF-8). Đây đúng là lỗi "it works on my machine": app phụ thuộc vào môi trường máy chạy. Chạy lại với `PYTHONIOENCODING=utf-8` thì hết lỗi. Docker giải quyết loại lỗi này vì môi trường được đóng gói cố định.

### Exercise 1.2: Chạy bản develop

Bản develop nhận `question` qua query string (gửi JSON body thì bị 422):

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}

$ curl -X POST localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}   # 422

$ curl localhost:8000/health
{"detail":"Not Found"}   # 404 — không có health check
```

Log server in thẳng secret ra console:

```text
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Đây là câu trả lời từ AI agent (mock). ...
```

**Nhận xét:** app chạy được, nhưng chưa sẵn sàng cho production: lộ secret trong log, không có health check, không deploy được lên cloud vì bind `localhost` và port cứng.

### Exercise 1.3: Comparison table

Bản production (`production/app.py` + `config.py`), chạy với `.env` copy từ `.env.example`:

```text
GET  /         → 200 {"app":"AI Agent","version":"1.0.0","environment":"development","status":"running"}
GET  /health   → 200 {"status":"ok","uptime_seconds":1.0,"version":"1.0.0",...}
GET  /ready    → 200 {"ready":true}
GET  /metrics  → 200 {"uptime_seconds":1.6,...}
POST /ask {"question":"Hello"} → 200 {"question":"Hello","answer":"...","model":"gpt-4o-mini"}
POST /ask {}                   → 422 {"detail":"question field is required"}
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---------|---------|------------|---------------------|
| Config | Hardcode trong code (`OPENAI_API_KEY`, `DEBUG`, `MAX_TOKENS`) | Đọc từ env var qua `config.py` (`Settings`), có `.env.example`, `validate()` báo lỗi ngay khi thiếu `AGENT_API_KEY` ở production | Cùng một image chạy được ở dev/staging/prod chỉ bằng cách đổi biến môi trường. Secret không nằm trong Git |
| Secrets | Key và mật khẩu DB nằm trong code, còn bị in ra log | Lấy từ env, không bao giờ log key (log chỉ có `question_length`) | Lộ key → mất tiền, bị lạm dụng API. Đã commit thì phải revoke key, xoá file là chưa đủ |
| Health check | Không có (`/health` → 404) | `/health` (liveness) và `/ready` (readiness, 503 khi chưa sẵn sàng) | Platform/LB dựa vào đây để restart container chết và không gửi traffic vào instance chưa sẵn sàng |
| Logging | `print()` không level, in cả secret và nội dung câu hỏi | `logging` với format JSON, có level, chỉ log metadata | Log aggregator (Loki, Datadog) parse và lọc được. Không lộ secret và dữ liệu user |
| Shutdown | Đột ngột, không có hook nào | `lifespan` (startup/shutdown) và handler `SIGTERM`; uvicorn chờ request đang chạy xong | Khi deploy hoặc scale, request đang xử lý không bị cắt ngang (user không nhận lỗi 502) |
| Host / Port | `localhost`, `8000` cứng | `HOST=0.0.0.0`, `PORT` từ env | Container cần bind `0.0.0.0` để nhận traffic từ ngoài. Cloud inject `PORT` |
| Debug / reload | `reload=True` luôn bật | Reload chỉ khi `DEBUG=true` | Reload trên production tốn tài nguyên và có thể restart app bất ngờ |
| Validate input | Không (thiếu field → 422 mặc định của FastAPI) | Trả 422 với thông điệp rõ ràng | Client biết mình gửi sai gì |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được từ trình duyệt |

**Một điểm chưa đúng ở bản production:** log thực tế khi chạy ra dạng `WARNING:root:OPENAI_API_KEY not set — using mock LLM`, không phải JSON. Lý do: `config.py` gọi `logging.warning()` lúc import (trước `logging.basicConfig` ở `app.py` dòng 28), nên root logger đã được cấu hình mặc định và `basicConfig` sau đó không còn tác dụng. Các dòng `logger.info(json.dumps(...))` ở mức INFO vì vậy cũng không được in ra. Sửa bằng cách cấu hình logging trước khi import `config`, hoặc dùng `basicConfig(..., force=True)`.

### Checkpoint 1

- **Vì sao hardcode secret nguy hiểm:** code được push lên Git, copy vào image, chia sẻ cho nhiều người. Secret nằm trong code thì ai có code cũng có secret, kể cả sau khi xoá vì còn trong lịch sử commit. Đổi key cũng phải build và deploy lại.
- **Environment variables:** đọc bằng `os.getenv("NAME", default)`, gom vào một chỗ (`config.py`). Local dùng file `.env` (đã nằm trong `.gitignore`), cloud đặt trong dashboard của platform.
- **Health check:** liveness (`/health`) cho biết process còn sống, nếu fail thì platform restart. Readiness (`/ready`) cho biết đã sẵn sàng nhận traffic chưa, nếu fail thì LB tạm ngừng gửi request nhưng không restart.
- **Graceful shutdown:** khi nhận SIGTERM, app ngừng nhận request mới, xử lý xong request đang chạy, đóng kết nối (DB, Redis) rồi mới thoát.

## Part 2: Docker

### Exercise 2.1: Dockerfile questions

Đọc `02-docker/develop/Dockerfile`:

1. **Base image:** `python:3.11`, bản Python đầy đủ dựa trên Debian (có sẵn gcc, header, nhiều tool), nên rất nặng (~1 GB).
2. **Working directory:** `/app` (`WORKDIR /app`). Mọi lệnh `COPY`, `RUN`, `CMD` sau đó chạy tương đối với thư mục này, và Docker tự tạo thư mục nếu chưa có.
3. **Tại sao COPY `requirements.txt` trước:** Docker cache theo từng layer, và một layer chỉ phải build lại khi input của nó hoặc của layer phía trước thay đổi. `requirements.txt` ít khi đổi, còn `app.py` đổi liên tục. Copy requirements rồi `pip install` trước, sau đó mới `COPY app.py`, thì khi chỉ sửa code, Docker dùng lại layer `pip install` từ cache, build mất vài giây thay vì vài phút. Nếu `COPY . .` trước, mỗi lần sửa code đều làm mất cache và phải cài lại toàn bộ thư viện.
4. **CMD vs ENTRYPOINT:**
   - `CMD ["python", "app.py"]` là lệnh **mặc định**, bị thay thế hoàn toàn nếu truyền lệnh khi chạy (`docker run my-agent:develop bash` chạy `bash` thay cho `python app.py`).
   - `ENTRYPOINT` là **chương trình cố định** của container. Tham số truyền vào `docker run` được nối thêm vào sau ENTRYPOINT, và chỉ đổi được bằng `--entrypoint`.
   - Hay dùng kết hợp: `ENTRYPOINT ["uvicorn"]` + `CMD ["main:app", "--port", "8000"]`. CMD lúc đó là tham số mặc định, người chạy có thể đổi.
   - Cả hai nên viết dạng exec (mảng JSON) để process là PID 1 và nhận được SIGTERM. Dạng shell (`CMD python app.py`) bọc qua `/bin/sh -c`, nên signal không tới được app và không tắt an toàn được.

### Exercise 2.2: Build và run

Build từ gốc repo:

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
$ docker run -d --name p2-develop -p 8000:8000 my-agent:develop

$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
```

Bản develop nhận `question` qua query string (gửi JSON body thì bị 422). Trong container, `print()` câu trả lời tiếng Việt chạy bình thường vì image dùng Linux với locale UTF-8. Cùng code đó chạy trực tiếp trên Windows thì trả 500 (xem Part 1). Docker đóng gói luôn môi trường nên loại lỗi này biến mất.

### Exercise 2.3: Multi-stage build và kích thước image

Đọc `02-docker/production/Dockerfile`:

- **Stage 1 (`builder`, từ `python:3.11-slim`):** cài công cụ build (`gcc`, `libpq-dev`), rồi `pip install --user -r requirements.txt` vào `/root/.local`. Stage này chỉ dùng để build, không được deploy.
- **Stage 2 (`runtime`, từ `python:3.11-slim` mới):**
  - chỉ `COPY --from=builder /root/.local` (các package đã cài) cùng `main.py` và `utils/mock_llm.py`;
  - tạo user `appuser` không phải root và chạy bằng user đó;
  - khai báo `HEALTHCHECK` và chạy `uvicorn` với 2 worker.
- **Tại sao nhỏ hơn:**
  1. Base `python:3.11-slim` thay cho `python:3.11` full, vì bản full có cả bộ build tool và thư viện dev của Debian.
  2. Công cụ build (`gcc`, header, cache `apt`) chỉ nằm ở stage 1 và bị bỏ lại. Image cuối chỉ có các layer của stage 2.
  3. `pip --no-cache-dir` không giữ cache tải package.

  Layer lớn nhất của image production là `COPY /root/.local` với 40.8 MB (các package Python). Code chỉ vài KB.

Kích thước đo bằng `docker images` trên máy mình:

```text
$ docker images my-agent
REPOSITORY   TAG        IMAGE ID       CREATED         SIZE
my-agent     advanced   96a3f468a981   6 seconds ago   240MB
my-agent     develop    ba63250edbe4   8 minutes ago   1.67GB
```

- Develop: **1.67 GB** (1670 MB)
- Production: **240 MB**
- Chênh lệch: (1670 − 240) / 1670 ≈ **85.6% nhỏ hơn**, tức nhỏ hơn khoảng 7 lần.
- Đo theo dung lượng nén của image (`docker image inspect --format '{{.Size}}'`): 426.3 MB → 57.4 MB, nhỏ hơn 86.5%.

Image production còn chạy bằng user không phải root (`.Config.User = appuser`), an toàn hơn develop (chạy bằng root).

### Exercise 2.4: Docker Compose stack

Chạy `touch .env.local`, rồi `docker compose -p k5-day14-docker up -d --build` trong `02-docker/production/`. Bốn service được start:

```text
agent   k5-day14-docker-agent   Up (healthy)   8000/tcp
nginx   nginx:alpine            Up             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant  qdrant/qdrant:v1.9.0    Up (healthy)   6333-6334/tcp
redis   redis:7-alpine          Up (healthy)   6379/tcp
```

Sơ đồ kiến trúc:

```text
                  Client (curl / browser)
                          │  :80
                          ▼
   ┌──────────────────────────────────────────────────────────┐
   │ nginx (nginx:alpine) — cổng duy nhất publish ra host     │
   │ reverse proxy + load balancer (upstream agent_backend)   │
   │ rate limit 10 r/s/IP (burst 20 → 429), security headers  │
   └──────────────────────────┬───────────────────────────────┘
                              │ http://agent:8000  (DNS nội bộ của Docker)
   ── network "internal" (bridge) ───────────────────────────────
                              ▼
   ┌──────────────────────────────────────────────────────────┐
   │ agent (FastAPI, image multi-stage, user appuser)         │
   │ healthcheck /health, không publish port ra ngoài         │
   └──────────────┬─────────────────────────────┬─────────────┘
                  │ redis://redis:6379/0        │ http://qdrant:6333
                  ▼                             ▼
   ┌──────────────────────────┐    ┌──────────────────────────┐
   │ redis:7-alpine           │    │ qdrant:v1.9.0            │
   │ session cache, rate limit│    │ vector DB cho RAG        │
   │ volume redis_data        │    │ volume qdrant_data       │
   └──────────────────────────┘    └──────────────────────────┘
```

**Các service giao tiếp thế nào:**

- Cả 4 service cùng nằm trong network bridge `internal` và gọi nhau bằng **tên service** (`agent`, `redis`, `qdrant`) nhờ DNS nội bộ của Docker. Địa chỉ truyền cho agent qua biến môi trường (`REDIS_URL`, `QDRANT_URL`).
- Chỉ Nginx publish port ra host (80/443). Agent, Redis và Qdrant không mở ra ngoài: gọi thẳng `curl http://localhost:8000/health` thì không kết nối được (`000`). Muốn vào agent bắt buộc phải đi qua Nginx, nơi có rate limit và security header.
- `depends_on` với `condition: service_healthy`: agent chỉ start khi Redis và Qdrant đã healthy. Nginx start sau agent.
- Dữ liệu Redis và Qdrant nằm trên named volume nên không mất khi container bị tạo lại.

Test qua Nginx:

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":4.1,"version":"2.0.0","timestamp":"2026-11-26T08:01:42.664466"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

Header `Server: nginx` (không phải `uvicorn`) và các security header cho thấy request đi qua Nginx. Log của agent (`docker compose -p k5-day14-docker logs agent`) ghi nhận request đến từ IP nội bộ của Nginx (`172.19.0.5`).

### Checkpoint 2

- **Debug container:** `docker logs <container>` (hoặc `docker compose -p <project> logs agent`) để xem log; `docker exec -it <container> sh` để vào trong container kiểm tra file, biến môi trường, gọi thử `localhost:8000/health`; `docker ps` để xem trạng thái health; `docker history <image>` để xem layer nào chiếm dung lượng.

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment (agent Part 6)

- **URL:** https://agent-production-be675708.up.railway.app
- **Nền tảng:** Railway, project `k5-day14-agent`, gồm service `agent` (build từ `06-lab-complete/Dockerfile`) và service `Redis`. Chi tiết trong [DEPLOYMENT.md](DEPLOYMENT.md).
- **Biến môi trường** đặt trên Railway: `AGENT_API_KEY` (secret), `REDIS_URL=${{Redis.REDIS_URL}}`, `ENVIRONMENT=production`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`. Railway tự cấp `PORT`.
- **Screenshot:** [dashboard](screenshots/dashboard.png), [running](screenshots/running.png), [test](screenshots/test.png)

Bốn lệnh tự kiểm của CP6:

```text
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     → 200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      → 200
$ curl ... -X POST "$BASE/ask" (không key)                     → 401
$ curl ... -X POST "$BASE/ask" -H "X-API-Key: $AGENT_API_KEY"  → 200
```

Log trên Railway cho thấy agent kết nối được Redis lúc khởi động (`event="startup" env="production" redis_ok=true`). Railway tự đọc log JSON thành các trường có cấu trúc.

### Exercise 3.2: So sánh `railway.toml` với `render.yaml`

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Định dạng, phạm vi | TOML, cấu hình **một service** (build + deploy). Project, database và biến môi trường tạo bằng CLI hoặc dashboard | YAML Blueprint, mô tả **toàn bộ hạ tầng**: nhiều service, database/Redis, biến môi trường, region, plan |
| Build | `[build] builder = "DOCKERFILE"` (bản mẫu `03-cloud-deployment` dùng `NIXPACKS`, tự nhận diện Python) | `runtime: docker` (bản của mình) hoặc `runtime: python` + `buildCommand` (bản mẫu) |
| Start command | `startCommand` (bản mẫu) hoặc `CMD` trong Dockerfile | `startCommand` hoặc `CMD` trong Dockerfile |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout` | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries` | Render tự restart, không khai báo trong file |
| Redis | Không khai báo trong file. Thêm bằng `railway add --database redis`, nối bằng biến tham chiếu `${{Redis.REDIS_URL}}` | Khai báo ngay trong file (`type: keyvalue`, bản mẫu ghi `type: redis`) và nối bằng `fromService ... property: connectionString` |
| Secret | Đặt bằng `railway variables` hoặc dashboard, file không chứa secret | `generateValue: true` (Render tự sinh, dùng cho `AGENT_API_KEY`) hoặc `sync: false` (điền tay trên dashboard), không ghi giá trị thật |
| Thư mục con | Chạy `railway up` ngay trong `06-lab-complete/` | Phải khai báo `rootDir: 06-lab-complete`, vì Render đọc Blueprint từ repo GitHub |
| Deploy | Đẩy code từ máy bằng CLI (`railway up`), hoặc nối GitHub | Gắn với GitHub: push là tự deploy (`autoDeploy`) |

**Vì sao khác nhau:** Railway coi project là một "canvas" gồm nhiều service tạo qua CLI hoặc UI, nên `railway.toml` chỉ cần mô tả cách build và chạy một service. Render theo hướng Infrastructure as Code: một file Blueprint trong repo tái tạo được toàn bộ stack, nên phải khai báo cả Redis, cách nối biến và cách xử lý secret. Khi chạy `railway`, CLI cũng cảnh báo `railway.toml` (Config as Code) sẽ bị thay bằng `.railway/railway.ts` (Infrastructure as Code), tức Railway đang đi theo hướng giống Render.

### Exercise 3.3: Cloud Run CI/CD (`cloudbuild.yaml` + `service.yaml`)

Push lên `main` thì Cloud Build chạy 4 bước nối tiếp nhau (`waitFor`):

1. **test**: `pytest` trong `python:3.11-slim`. Fail là dừng, không build.
2. **build**: Docker image gắn 2 tag `$COMMIT_SHA` và `latest`, dùng `--cache-from latest` để tận dụng layer cache.
3. **push**: đẩy image lên Container Registry.
4. **deploy**: `gcloud run deploy` image đúng `$COMMIT_SHA` lên Cloud Run (region `asia-southeast1`, 1–10 instance, 512 Mi, 1 CPU), lấy `OPENAI_API_KEY` từ Secret Manager.

`service.yaml` mô tả cùng service đó dạng khai báo (Knative):
- `minScale: 1` để tránh cold start, `maxScale: 10`, `containerConcurrency: 80`;
- `livenessProbe` gọi `/health`, `startupProbe` gọi `/ready`;
- secret lấy qua `secretKeyRef` thay vì ghi thẳng giá trị.

Deploy theo tag `$COMMIT_SHA` nên rollback chỉ cần deploy lại SHA cũ.

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop/app.py`)

- **Key được check ở đâu:** trong dependency `verify_api_key()` (dòng 39–54). Hàm này đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36) và được gắn vào `/ask` bằng `Depends(verify_api_key)` (dòng 70). `/` và `/health` không gắn nên vẫn public.
- **Sai key thì sao:** thiếu header trả **401** `Missing API key`; có header nhưng sai trả **403** `Invalid API key.`. Request bị chặn trước khi gọi LLM, nên không tốn tiền.
- **Rotate key:** key đọc từ env `AGENT_API_KEY` (dòng 35), nên chỉ cần đặt giá trị mới trên platform rồi restart hoặc redeploy, không sửa code. Muốn rotate không downtime thì cho phép **hai key cùng lúc** trong một thời gian chuyển tiếp (ví dụ `AGENT_API_KEYS=old,new`), báo client đổi sang key mới, rồi bỏ key cũ.
- **Lưu ý:** bản develop có giá trị mặc định `"demo-key-change-in-production"` và `print(f"API Key: {API_KEY}")` khi khởi động (dòng 91). Cả hai không nên có trên production: quên đặt env thì app vẫn chạy với key ai cũng biết, và key bị in ra log.

Chạy `AGENT_API_KEY=secret-key-123 python app.py`:

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
content-type: application/json

{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden

{"detail":"Invalid API key."}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
content-type: application/json

{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

### Exercise 4.2: JWT authentication (`04-api-gateway/production/`)

**JWT flow** (`auth.py`):

1. Client gửi `POST /auth/token` với username/password. `authenticate_user()` kiểm tra với `DEMO_USERS`; sai thì trả 401.
2. `create_token()` ký một payload `{sub, role, iat, exp}` bằng HMAC-SHA256 (`HS256`) với `JWT_SECRET` lấy từ env. Token hết hạn sau 60 phút.
3. Client gửi token trong header `Authorization: Bearer <token>`.
4. `verify_token()` kiểm tra chữ ký và hạn dùng bằng `jwt.decode`, rồi lấy `username` và `role` từ payload mà **không cần tra DB**. Đây là ưu điểm "stateless" của JWT: instance nào cũng verify được, miễn dùng chung secret.
5. Không có token trả 401; token hết hạn trả 401 `Token expired`; token giả hoặc sửa payload thì chữ ký sai và trả 403 `Invalid token.`.

```text
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY
x-xss-protection: 1; mode=block
referrer-policy: strict-origin-when-cross-origin

{"access_token":"eyJ***(đã che)***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***(đã che)***"}

$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"wrong"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer invalid.token.here" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}
```

### Exercise 4.3: Rate limiting (`rate_limiter.py`)

- **Thuật toán:** **sliding window log**. Mỗi user có một `deque` lưu timestamp các request. Mỗi lần check, bỏ các timestamp cũ hơn 60 giây, rồi đếm số còn lại. Không phải token bucket. Docstring ghi "Sliding Window Counter", nhưng thực tế code lưu từng timestamp, tức là dạng "log".
- **Giới hạn:** user thường (`role=user`, ví dụ `student`) **10 request/60 giây**; admin (`role=admin`, ví dụ `teacher`) **100 request/60 giây** (dòng 86–87).
- **Bypass cho admin:** `app.py` dòng 141 chọn `rate_limiter_admin if role == "admin" else rate_limiter_user`. Admin không bị bỏ qua hoàn toàn mà được giới hạn cao hơn. Muốn bypass hẳn thì bỏ qua `limiter.check()` khi `role == "admin"`. Role lấy từ JWT đã ký, nên client không tự sửa thành admin được.
- **Hạn chế:** state nằm trong RAM của process. Chạy nhiều instance thì mỗi instance đếm riêng (limit thực tế nhân theo số instance), và restart là mất hết. Part 6 phải chuyển sang Redis.

Vòng lặp 20 request với token `student`: request 1–10 trả 200, **request 11 trở đi trả 429** kèm header `Retry-After`:

```text
Request  1: HTTP/1.1 200 OK {"question":"Test 1","answer":"...","usage":{"requests_remaining":9,"budget_remaining_usd":1.9e-05}}
Request  2: HTTP/1.1 200 OK {"question":"Test 2","answer":"...","usage":{"requests_remaining":8,"budget_remaining_usd":3.7e-05}}
...
Request 10: HTTP/1.1 200 OK {"question":"Test 10","answer":"...","usage":{"requests_remaining":0,"budget_remaining_usd":0.000193}}
Request 11: HTTP/1.1 429 Too Many Requests x-ratelimit-limit: 10 x-ratelimit-remaining: 0 x-ratelimit-reset: 1795679046 retry-after: 56 {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":56}}
Request 12: HTTP/1.1 429 Too Many Requests ... retry-after: 56
...
Request 20: HTTP/1.1 429 Too Many Requests x-ratelimit-limit: 10 x-ratelimit-remaining: 0 x-ratelimit-reset: 1795679049 retry-after: 53 {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":53}}
```

### Exercise 4.4: Cost guard

**Cách bản mẫu làm** (`cost_guard.py`):

1. Trước khi gọi LLM, `check_budget(user)`:
   - tổng chi toàn hệ thống trong ngày ≥ $10 thì trả **503**;
   - chi của user trong ngày ≥ $1 thì trả **402 Payment Required**;
   - đạt ≥ 80% budget thì ghi log cảnh báo.
2. Sau khi gọi LLM, `record_usage()` cộng số token input/output, đổi ra USD theo giá GPT-4o-mini ($0.15/1M input, $0.60/1M output), rồi cộng vào tổng của user và tổng toàn hệ thống.
3. Reset theo ngày: mỗi record có trường `day`; sang ngày mới thì `_get_record()` tạo record mới.

Sau 10 request, `GET /me/usage` trả `{"requests":10,"input_tokens":40,"output_tokens":312,"cost_usd":0.000193,"budget_usd":1.0,"budget_remaining_usd":0.999807}`. Mock LLM rất rẻ nên không chạm được tới 402 trong vòng lặp này. Kiểm tra 402 làm ở Part 6 (script chấm đặt budget `0.000001`).

**Lỗi nhỏ phát hiện được:** response của `/ask` có field `budget_remaining_usd` nhưng code gán `usage.total_cost_usd` (`app.py` dòng 160), tức số tiền **đã dùng**. Output trên cho thấy giá trị này tăng dần (1.9e-05 → 0.000193) thay vì giảm.

**Cách mình làm cho Part 6** ([`06-lab-complete/app/cost_guard.py`](06-lab-complete/app/cost_guard.py), lưu trong Redis, budget lấy từ env `DAILY_BUDGET_USD` (mặc định $1) và `MONTHLY_BUDGET_USD` (mặc định $10)):

```python
def _keys():                                   # mỗi kỳ một key → tự "reset" khi sang ngày/tháng mới
    now = datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"

def check_budget():                            # gọi TRƯỚC khi gọi LLM
    for period, key, budget in (("daily", daily_key, settings.daily_budget_usd),
                                ("monthly", monthly_key, settings.monthly_budget_usd)):
        spent = float(r.get(key) or 0)
        if budget > 0 and spent >= budget:
            raise HTTPException(402, {"error": f"{period} budget exceeded", ...})
        # ≥ 80% budget → log cảnh báo "budget_warning"

def record_cost(input_tokens, output_tokens):  # gọi SAU khi LLM trả lời, theo token thật
    cost = input_tokens / 1000 * 0.00015 + output_tokens / 1000 * 0.0006
    pipe = r.pipeline()
    pipe.incrbyfloat(daily_key, cost);   pipe.expire(daily_key, 2 * 24 * 3600)
    pipe.incrbyfloat(monthly_key, cost); pipe.expire(monthly_key, 32 * 24 * 3600)
    pipe.execute()
```

- Lưu trong Redis để mọi worker và instance thấy chung một số tiền đã chi, và restart không làm mất. Key cũ tự hết hạn.
- Tách **kiểm tra trước** và **ghi sau** vì chỉ sau khi LLM trả lời mới biết chính xác số token. `INCRBYFLOAT` là nguyên tử nên không mất lần cộng nào khi nhiều request ghi cùng lúc.
- Đánh đổi: nếu nhiều request cùng lọt qua `check_budget` ngay sát ngưỡng thì tổng chi có thể vượt budget một chút (bằng chi phí của các request đang chạy dở). Với budget theo ngày/tháng thì chấp nhận được. Muốn chặt tuyệt đối thì phải "giữ chỗ" chi phí ước tính bằng Lua script trước khi gọi LLM, rồi điều chỉnh lại sau.
- Budget hiện tính chung cho cả service (bảo vệ hóa đơn tổng). Muốn giới hạn riêng từng user thì thêm `user_id` (hoặc hash API key) vào tên key, giống rate limiter.
- **Vì sao cần cả rate limit lẫn cost guard:** rate limit bảo vệ **tốc độ** (chống spam, chống DoS, chia đều tài nguyên). Cost guard bảo vệ **tiền**. Một user gửi đúng 10 request/phút nhưng mỗi câu dài 100k token vẫn đốt hết budget mà không vi phạm rate limit. Ngược lại, budget còn nhiều nhưng một user gửi 1000 request/giây vẫn làm sập service.

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

Bản develop đã có hai endpoint:

- **`GET /health` (liveness)** (dòng 104–144) luôn trả 200 khi process còn chạy, kèm uptime, version và mức dùng RAM (`psutil`). Không kiểm tra dependency bên ngoài: nếu Redis chết mà `/health` trả lỗi thì platform sẽ restart agent liên tục, dù restart không sửa được Redis.
- **`GET /ready` (readiness)** (dòng 147–168) trả 503 khi `_is_ready = False` (đang khởi động hoặc đang shutdown). Bản production kiểm tra thêm `redis.ping()`, và trả 503 khi mất Redis.

Chạy trong container `python:3.11-slim`:

```text
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":1.2,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T08:03:53.589342+00:00","checks":{"memory":{"status":"ok","used_percent":11.6}}}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}
```

(`in_flight_requests` là 1 vì middleware đếm luôn chính request `/ready`.)

**Liveness khác readiness:**

| | Liveness `/health` | Readiness `/ready` |
|---|---|---|
| Câu hỏi | Process còn sống không? | Có nên gửi traffic vào không? |
| Khi fail | Platform **restart** container | LB **tạm ngừng** gửi request, không restart |
| Kiểm tra gì | Chỉ bản thân process | Dependency (Redis, DB), trạng thái startup/shutdown |
| Redis chết | Vẫn 200 (restart không giúp gì) | 503 (instance này tạm thời không phục vụ được) |

### Exercise 5.2: Graceful shutdown

Cơ chế trong `develop/app.py`:

1. Uvicorn bắt SIGTERM, ngừng nhận kết nối mới (`INFO: Shutting down`).
2. Chờ request đang chạy xong. Cấu hình `timeout_graceful_shutdown=30` ở dòng 198.
3. Gọi phần shutdown của `lifespan`: đặt `_is_ready = False` để `/ready` trả 503, chờ `_in_flight_requests` về 0 (tối đa 30 giây), đóng kết nối.
4. Thoát với exit code 0.

Test trong container Linux. Trên Windows không gửi được SIGTERM, nên dùng `docker kill --signal=SIGTERM` để giống hệt cách platform tắt container. Mock LLM mất khoảng 3 giây mỗi câu. Mình gửi request, rồi 0.5 giây sau gửi SIGTERM:

```text
SIGTERM sent at +0.5s
request result: {"answer":"Đây là câu trả lời từ AI agent (mock). ..."} [HTTP 200, 3.020454s]
container exit code: 0

INFO:     Shutting down
INFO:     172.17.0.1:42782 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 08:03:56,977 INFO 🔄 Graceful shutdown initiated...
2026-11-26 08:03:56,977 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [1]
2026-11-26 08:03:56,978 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

**Kết quả:** request đang chạy **hoàn thành với 200** dù SIGTERM tới giữa chừng, rồi process mới thoát (exit 0, không bị SIGKILL).

**Quan sát:** dòng `Received signal 15` của `handle_sigterm` in ra **sau cùng**. Lý do: `uvicorn.run()` cài handler riêng cho SIGTERM, thay handler của app, rồi chỉ gọi lại handler cũ sau khi shutdown xong. Vì vậy không nên tự viết handler SIGTERM gọi `sys.exit()`. Nếu nó chạy trước uvicorn, request đang chạy sẽ bị cắt ngang. Nên để uvicorn xử lý và đặt logic dọn dẹp trong `lifespan`.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

Bản production đã stateless:

- Toàn bộ session và conversation history nằm trong Redis: key `session:{id}`, `SETEX` với TTL 1 giờ (dòng 59–90). Process không giữ gì giữa các request, nên request nào đến instance nào cũng được.
- Lý do: mỗi instance có RAM riêng. Nếu lưu `conversation_history = {}` trong memory, request 1 của user vào instance A, request 2 vào instance B thì B không có history. Instance restart hoặc redeploy cũng làm mất hết dữ liệu.
- Code vẫn **fallback về dict trong RAM** nếu không kết nối được Redis lúc khởi động (dòng 42–45). Như vậy chạy nhiều instance sẽ âm thầm sai. Ở Part 6, `/ready` phải trả 503 khi không có Redis thay vì lặng lẽ dùng RAM.
- `append_to_history` đọc, sửa rồi ghi lại cả session (không nguyên tử). Hai request song song cùng session có thể ghi đè nhau. Dùng `RPUSH` + `LTRIM` trên một Redis list sẽ an toàn hơn.

### Exercise 5.4: Load balancing

`docker compose -p k5-day14-scaling up -d --build --scale agent=3` trong `05-scaling-reliability/production/` (cổng 8080, endpoint `POST /chat`):

```text
k5-day14-scaling-agent-1   Up (healthy)   8000/tcp
k5-day14-scaling-agent-2   Up (healthy)   8000/tcp
k5-day14-scaling-agent-3   Up (healthy)   8000/tcp
k5-day14-scaling-nginx-1   Up             0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up (healthy)   6379/tcp
```

10 request qua Nginx: header `X-Served-By` là IP của upstream, `served_by` là ID của instance:

```text
Request  1: HTTP/1.1 200 OK  upstream=172.19.0.3:8000  "served_by":"instance-95f202"
Request  2: HTTP/1.1 200 OK  upstream=172.19.0.4:8000  "served_by":"instance-3b3364"
Request  3: HTTP/1.1 200 OK  upstream=172.19.0.5:8000  "served_by":"instance-69f3d3"
Request  4: HTTP/1.1 200 OK  upstream=172.19.0.3:8000  "served_by":"instance-95f202"
Request  5: HTTP/1.1 200 OK  upstream=172.19.0.4:8000  "served_by":"instance-3b3364"
Request  6: HTTP/1.1 200 OK  upstream=172.19.0.5:8000  "served_by":"instance-69f3d3"
Request  7: HTTP/1.1 200 OK  upstream=172.19.0.3:8000  "served_by":"instance-95f202"
Request  8: HTTP/1.1 200 OK  upstream=172.19.0.4:8000  "served_by":"instance-3b3364"
Request  9: HTTP/1.1 200 OK  upstream=172.19.0.5:8000  "served_by":"instance-69f3d3"
Request 10: HTTP/1.1 200 OK  upstream=172.19.0.3:8000  "served_by":"instance-95f202"
```

Nginx chia **round-robin** đều cho 3 instance. Tên service `agent` được DNS của Docker phân giải thành IP của cả 3 container.

**Khi 1 instance chết:** `docker stop k5-day14-scaling-agent-2`, rồi gửi tiếp 6 request trong cùng một session:

```text
Request 1: HTTP 200 "served_by":"instance-c44e6c" "turn":3
Request 2: HTTP 200 "served_by":"instance-cdde61" "turn":4
Request 3: HTTP 200 "served_by":"instance-c44e6c" "turn":5
Request 4: HTTP 200 "served_by":"instance-cdde61" "turn":6
Request 5: HTTP 200 "served_by":"instance-c44e6c" "turn":7
Request 6: HTTP 200 "served_by":"instance-cdde61" "turn":8
history count: 14
```

Không request nào lỗi: `proxy_next_upstream error timeout http_503` cho Nginx chuyển sang instance khác khi một upstream không kết nối được. Session vẫn liền mạch vì state nằm trong Redis.

**Quan sát thêm:**

- Trong vài giây đầu sau `up`, khi các agent còn `health: starting`, 8 request đầu nhận **502**. Log Nginx ghi `connect() failed (111: Connection refused)`. Nginx thử tất cả upstream nhưng chưa agent nào listen. Vì `depends_on` của Nginx không chờ agent healthy, khi deploy nên chờ `/ready` trước khi đưa instance vào LB.
- Số `turn` lệch 1 so với thực tế: `turn` đếm các câu user **sau khi** đã thêm câu hiện tại rồi lại `+ 1`.

### Exercise 5.5: Test stateless

`python test_stateless.py`: script gửi 5 câu trong cùng một session rồi đọc history (không tự tắt instance):

```text
Session ID: 89e97eba-6e8c-4b58-98ba-ef6a2d9873d5

Request 1: [instance-95f202]   Q: What is Docker?
Request 2: [instance-3b3364]   Q: Why do we need containers?
Request 3: [instance-69f3d3]   Q: What is Kubernetes?
Request 4: [instance-95f202]   Q: How does load balancing work?
Request 5: [instance-3b3364]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-69f3d3', 'instance-95f202', 'instance-3b3364'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  ...
  [user]: What is Redis used for?...
  [assistant]: Đây là câu trả lời từ AI agent (mock). Trong production, đây...

✅ Session history preserved across all instances via Redis!
```

**Giải thích:**

- 5 request của cùng một session đi qua **cả 3 instance**, theo vòng instance-95f202 → 3b3364 → 69f3d3.
- History vẫn đủ 10 message (5 câu hỏi và 5 câu trả lời), đúng thứ tự. Mỗi instance đọc và ghi cùng key `session:{id}` trên Redis, không giữ gì trong RAM.
- Nếu lưu history trong RAM, mỗi instance chỉ thấy 1–2 câu của "phần mình" và history sẽ bị đứt đoạn.
- Phần tắt instance ở trên chứng minh thêm: mất một instance thì không mất session.

Xong thì `docker compose -p k5-day14-scaling down`.

## Part 6: Final Project — output `check_production_ready.py`

Code trong `06-lab-complete/`:
- `app/config.py`, `auth.py`, `redis_client.py`;
- `rate_limiter.py`: sliding window trên Redis sorted set, chạy nguyên tử bằng Lua script, header `Retry-After`;
- `cost_guard.py`: budget ngày và tháng trên Redis, trả 402;
- `main.py`: log JSON, `/health`, `/ready`, lifespan, xử lý lỗi không lộ stack trace;
- `Dockerfile` multi-stage (63 MB theo script chấm, tức dung lượng nén `docker image inspect .Size`; `docker images` hiển thị 286 MB đã giải nén, vẫn dưới 500 MB), `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`.

**Về môi trường chạy script:** máy làm bài là Windows và không có distro Ubuntu trong WSL2, nên mình chạy script chấm hai lần:
1. **Bản đầy đủ trên Windows có Docker:** 11/12 tiêu chí, **42/42 mục kiểm tra con đạt**. Mục 11 báo ⚠️ chỉ ở bước "SIGTERM lúc đang có request", vì Windows không gửi được SIGTERM (README lưu ý số 2). Phần Docker của mục 11 (`docker stop` → exit 0 trong 0.9 s) đạt ✅.
2. **Trong container Linux** (`python:3.11-slim`, `os.name = posix`, `--skip-docker` vì phần Docker đã chạy ở lần 1): bước SIGTERM của mục 11 **✅ đạt**: request vẫn 200, process thoát với exit code 0.

Ghép hai lần chạy thì không còn mục kiểm tra con nào ❌ hay ⚠️. Chạy lại trên Linux/macOS có Docker sẽ ra `PASS 12/12`.

**Lần 1: `python check_production_ready.py` (Windows + Docker 28.4, 2026-11-26):**

```text
✅ 1. Dockerfile (multi-stage, < 500 MB)
     ✅ Dockerfile tồn tại
     ✅ requirements.txt tồn tại
     ✅ Multi-stage build (≥ 2 lệnh FROM)
     ✅ Base image gọn (slim / alpine / distroless) — stage cuối dùng python:3.11-slim
     ✅ Chạy bằng user non-root
     ✅ Có HEALTHCHECK
     ✅ Docker: build image thành công — 1s
     ✅ Docker: image < 500 MB — 63 MB
     ✅ Docker: container chạy được, GET /health → 200
✅ 2. docker-compose.yml (agent + redis)
     ✅ docker-compose.yml tồn tại
     ✅ Có service agent (build từ Dockerfile) + redis — services: agent, redis — đọc bằng docker compose config
     ✅ Service agent kết nối redis (REDIS_URL + depends_on)
✅ 3. .dockerignore
     ✅ .dockerignore tồn tại và có nội dung
     ✅ .dockerignore loại trừ .env (secrets)
     ✅ .dockerignore loại trừ __pycache__, venv
✅ 4. Health check endpoint (GET /health)
     ✅ Code có route /health
     ✅ Khi chạy: GET /health → 200 — uvicorn --workers 2
✅ 5. Readiness endpoint (GET /ready)
     ✅ Code có route /ready
     ✅ Khi chạy: GET /ready → 200
     ✅ Khi chạy: Redis mất kết nối → /ready 503 (còn /health vẫn 200)
✅ 6. API Key authentication
     ✅ Code đọc header X-API-Key
     ✅ Khi chạy: thiếu / sai API key → 401
     ✅ Khi chạy: API key đúng → 200
✅ 7. Rate limiting
     ✅ Code trả HTTP 429 khi vượt giới hạn
     ✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
     ✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429
✅ 8. Cost guard
     ✅ Code trả HTTP 402 khi hết budget
     ✅ Khi chạy: hết budget → 402 — 402 ở request thứ 1
✅ 9. Config từ environment variables
     ✅ app/config.py đọc biến môi trường
     ✅ .env.example liệt kê đủ biến cấu hình
     ✅ .env nằm trong .gitignore
     ✅ Không hard-code secret trong code
     ✅ Khi chạy: agent dùng AGENT_API_KEY và RATE_LIMIT_PER_MINUTE từ env
✅ 10. Structured logging
     ✅ Code ghi log dạng JSON
     ✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 15 dòng JSON
⚠️  11. Graceful shutdown
     ✅ Code xử lý SIGTERM / lifespan shutdown
     ⚠️  Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — chưa kiểm tra được — Windows không gửi được SIGTERM (phần Docker sẽ kiểm tra)
     ✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 0.9s
✅ 12. Public URL ready (Railway / Render config)
     ✅ Có railway.toml hoặc render.yaml (không chỉ toàn comment)
     ✅ railway.toml: builder + healthcheckPath = "/health"
     ✅ render.yaml: web service + healthCheckPath /health
     ✅ render.yaml: secret không ghi thẳng giá trị (generateValue / sync: false)
     ✅ App lắng nghe theo biến PORT do platform cấp
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ⚠️  Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 11/12 tiêu chí đạt · 42/42 checks passed
```

**Lần 2: trong container Linux, bước SIGTERM của mục 11:**

```text
$ docker run --rm --network p6-check -v "<repo>:/src:ro" python:3.11-slim sh -c "... python check_production_ready.py --skip-docker --redis-url redis://p6-redis:6379/0"
os.name = posix Linux
...
⚠️  11. Graceful shutdown
     ✅ Code xử lý SIGTERM / lifespan shutdown
     ✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
     ⚠️  Docker: `docker stop` tắt êm (exit code 0, < 10s) — chưa chạy (--skip-docker)
```

(Mục 11 ở lần 2 vẫn hiện ⚠️ chỉ vì phần Docker bị bỏ qua bằng `--skip-docker`; phần đó đã ✅ ở lần 1. Các tiêu chí 2–10 và 12 ở lần 2 cũng đều ✅.)

**Kiểm tra thủ công thêm** (stack `docker compose -p k5-day14-final up`):
- Input sai trả lỗi rõ ràng, không lộ stack trace:
  - `question` rỗng hoặc thiếu field → 422 `{"error":"Invalid request","details":[{"field":"question","msg":"..."}]}`;
  - JSON hỏng → 422 `{"field":"body","msg":"JSON decode error"}`;
  - chỉ có dấu cách → 422.
- Tắt Redis:
  - `/ready` → 503 `{"ready":false,"reason":"redis unavailable"}`;
  - `/health` vẫn 200;
  - `/ask` → 503 `{"error":"Service temporarily unavailable"}` kèm `Retry-After`.

## AI log

| Phần | Công cụ | Dùng để làm gì |
|------|---------|----------------|
| Part 1 | Claude Code | Chạy bản develop/production, đọc code, soạn nháp câu trả lời. Đã tự kiểm tra lại kết quả chạy và dòng code dẫn chứng |
| Part 2 | Claude Code | Soạn nháp câu trả lời về Dockerfile, build image và đo kích thước, chạy stack Compose, vẽ sơ đồ kiến trúc. Số MB là số đo trên máy mình |
| Part 3 | Claude Code | Cài Railway CLI, tạo project + Redis + service, đặt biến môi trường, deploy, chạy 4 lệnh tự kiểm; soạn nháp so sánh railway.toml/render.yaml và pipeline Cloud Run. Ảnh Railway do mình tự chụp |
| Part 4 | Claude Code | Chạy các lệnh curl 401/403/200/429, che token trong output, soạn nháp giải thích JWT, rate limiter, cost guard |
| Part 5 | Claude Code | Chạy health/ready, test SIGTERM trong container, chạy stack 3 instance, test tắt một instance, soạn nháp giải thích |
| Part 6 | Claude Code | Viết code các TODO trong `06-lab-complete/` (config, auth, rate limit Redis + Lua, cost guard, log JSON, lifespan, Dockerfile, compose, railway.toml, render.yaml), chạy `check_production_ready.py` trên Windows và trong container Linux. Mình đã đọc lại và chạy thử từng phần |
| Part 7 | Claude Code | Chạy load test, eval, sửa knowledge base, viết job CI; bật stack Prometheus/Grafana/Jaeger, sửa lỗi `PYTHONUSERBASE` trong Dockerfile mẫu, chạy thí nghiệm A–E và đo thời gian tới lúc alert firing bằng script hỏi Prometheus API, tìm trace qua Jaeger API, chạy Locust scale 1/3 (phát hiện cần `--no-deps`), soạn nháp `BENCHMARK_REPORT.md`. Ảnh Grafana/Jaeger/Prometheus do mình tự chụp. Mọi số liệu lấy từ file JSON/CSV và API, không ước lượng (đã đối chiếu tự động 68 giá trị) |
