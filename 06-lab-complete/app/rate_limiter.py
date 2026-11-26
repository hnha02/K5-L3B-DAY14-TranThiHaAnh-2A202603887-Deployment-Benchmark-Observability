"""
Rate limiting (tiêu chí 7) — sliding window trên Redis sorted set.

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây
  • Vượt giới hạn → HTTP 429 kèm header Retry-After
  • State nằm trong Redis → mọi worker / instance dùng chung, restart không mất
"""
import hashlib
import math
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# Chạy nguyên tử trong Redis: dọn request cũ → đếm → chỉ ghi nhận khi còn quota.
# Gộp vào một script để hai worker gọi cùng lúc không cùng lọt qua giới hạn.
_SLIDING_WINDOW = r.register_script("""
local key    = KEYS[1]
local now    = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit  = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, count, tostring(oldest[2])}
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('EXPIRE', key, window + 1)
return {1, count + 1, '0'}
""")


def _bucket_key(api_key: str) -> str:
    # Không lưu API key thô trong Redis — chỉ lưu hash.
    digest = hashlib.sha256(api_key.encode()).hexdigest()[:16]
    return f"ratelimit:{digest}"


def check_rate_limit(key: str) -> dict:
    """Raise 429 nếu vượt giới hạn; trả thông tin quota còn lại nếu hợp lệ."""
    limit = settings.rate_limit_per_minute
    now = time.time()
    allowed, count, oldest = _SLIDING_WINDOW(
        keys=[_bucket_key(key)],
        args=[now, WINDOW_SECONDS, limit, f"{now}-{uuid.uuid4().hex}"],
    )
    if not int(allowed):
        retry_after = max(1, math.ceil(float(oldest) + WINDOW_SECONDS - now))
        raise HTTPException(
            status_code=429,
            detail={
                "error": "Rate limit exceeded",
                "limit": limit,
                "window_seconds": WINDOW_SECONDS,
                "retry_after_seconds": retry_after,
            },
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
    return {"limit": limit, "remaining": max(0, limit - int(count))}
