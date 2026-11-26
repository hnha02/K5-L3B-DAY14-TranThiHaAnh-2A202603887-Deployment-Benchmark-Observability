# Deployment Information

## Public URL

https://agent-production-be675708.up.railway.app

## Platform

**Railway**: project `k5-day14-agent`, environment `production`. Gồm hai service:

| Service | Nguồn | Vai trò |
|---------|-------|---------|
| `agent` | `06-lab-complete/` build bằng `Dockerfile` (theo `railway.toml`: `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`) | FastAPI agent, uvicorn 2 worker, lắng nghe theo `PORT` do Railway cấp |
| `Redis` | Railway Redis database | State dùng chung cho rate limit và cost guard |

Agent kết nối Redis qua mạng nội bộ của Railway (`redis.railway.internal`), nên Redis không mở ra Internet.

Cách deploy (chạy trong `06-lab-complete/`):

```bash
railway login
railway init --name k5-day14-agent
railway add --database redis
railway add --service agent \
  -v "AGENT_API_KEY=<key ngẫu nhiên>" \
  -v 'REDIS_URL=${{Redis.REDIS_URL}}' \
  -v "ENVIRONMENT=production" -v "RATE_LIMIT_PER_MINUTE=10" \
  -v "DAILY_BUDGET_USD=1.0" -v "MONTHLY_BUDGET_USD=10.0"
railway up --service agent --ci
railway domain --service agent
```

## Test Commands

Đặt biến trước khi test. `AGENT_API_KEY` lấy trong Railway → service `agent` → Variables, không ghi trong repo. **Lab Coach:** key được gửi riêng kèm bài nộp trên LMS.

```bash
BASE=https://agent-production-be675708.up.railway.app
AGENT_API_KEY=<key trên Railway>
```

### Self-check CP6 (4 lệnh, chỉ in mã HTTP)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả chạy ngày 2026-11-26:

```text
200
200
401
200
```

### Health check

```bash
curl https://agent-production-be675708.up.railway.app/health
# {"status":"ok","version":"1.0.0","environment":"production","uptime_seconds":30.8}

curl https://agent-production-be675708.up.railway.app/ready
# {"ready":true}
```

### API test (with authentication)

```bash
curl -X POST https://agent-production-be675708.up.railway.app/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "What is deployment?"}'
# {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.",
#  "usage":{"input_tokens":4,"output_tokens":19,"cost_usd":1.2e-05,"requests_remaining":8}}
```

### Rate limit trên cloud (10 request / 60 giây cho mỗi key)

```text
200 200 200 200 200 200 200 200 429 429      # 2 request trước đó đã dùng quota
HTTP/1.1 429 Too Many Requests
retry-after: 44
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":44}}
```

### Script chấm

```text
$ python check_production_ready.py --static-only --public-url https://agent-production-be675708.up.railway.app
✅ 12. Public URL ready (Railway / Render config)
     ✅ Public URL: GET https://agent-production-be675708.up.railway.app/health → 200
```

## Environment Variables Set

Đặt trên Railway (service `agent` → Variables), **không** ghi trong code hay trong repo:

| Biến | Giá trị | Ghi chú |
|------|---------|---------|
| `AGENT_API_KEY` | *(secret, 32 byte ngẫu nhiên từ `secrets.token_urlsafe`)* | Header `X-API-Key` phải trùng |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` | Tham chiếu biến của service Redis, Railway tự điền URL nội bộ có mật khẩu |
| `ENVIRONMENT` | `production` | Bật fail-fast khi thiếu `AGENT_API_KEY`, ẩn `/docs` |
| `RATE_LIMIT_PER_MINUTE` | `10` | |
| `DAILY_BUDGET_USD` | `1.0` | Vượt → 402 |
| `MONTHLY_BUDGET_USD` | `10.0` | Vượt → 402 |
| `PORT` | *(Railway tự cấp)* | `CMD` của Dockerfile dùng `${PORT:-8000}` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
