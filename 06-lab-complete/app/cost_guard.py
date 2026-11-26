"""
Cost guard (tiêu chí 8).

  • Cộng dồn chi phí LLM (tính theo token) vào Redis, theo ngày và theo tháng (UTC)
  • Tổng chi phí đạt DAILY_BUDGET_USD hoặc MONTHLY_BUDGET_USD → HTTP 402
  • Mỗi kỳ một key riêng (cost:daily:2026-11-26, cost:monthly:2026-11) → tự "reset"
    khi sang ngày / tháng mới, key cũ tự hết hạn.
"""
import logging
from datetime import datetime, timezone

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

logger = logging.getLogger(__name__)

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

DAY_TTL_SECONDS = 2 * 24 * 3600
MONTH_TTL_SECONDS = 32 * 24 * 3600
WARN_AT_PCT = 0.8


def _keys() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"


def _spent(key: str) -> float:
    return float(r.get(key) or 0.0)


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    daily_key, monthly_key = _keys()
    limits = (
        ("daily", daily_key, settings.daily_budget_usd),
        ("monthly", monthly_key, settings.monthly_budget_usd),
    )
    for period, key, budget in limits:
        if budget <= 0:
            continue
        spent = _spent(key)
        if spent >= budget:
            logger.warning("budget_exceeded", extra={"period": period, "spent_usd": round(spent, 6),
                                                     "budget_usd": budget})
            raise HTTPException(
                status_code=402,
                detail={
                    "error": f"{period.capitalize()} budget exceeded",
                    "spent_usd": round(spent, 6),
                    "budget_usd": budget,
                },
            )
        if spent >= budget * WARN_AT_PCT:
            logger.warning("budget_warning", extra={"period": period, "spent_usd": round(spent, 6),
                                                    "budget_usd": budget})


def estimate_tokens(text: str) -> int:
    # Mock LLM không trả usage → ước lượng ~4 ký tự / token, tối thiểu 1.
    return max(1, len(text) // 4)


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    cost = (input_tokens / 1000) * PRICE_INPUT_PER_1K + (output_tokens / 1000) * PRICE_OUTPUT_PER_1K
    daily_key, monthly_key = _keys()
    pipe = r.pipeline()
    pipe.incrbyfloat(daily_key, cost)
    pipe.expire(daily_key, DAY_TTL_SECONDS)
    pipe.incrbyfloat(monthly_key, cost)
    pipe.expire(monthly_key, MONTH_TTL_SECONDS)
    pipe.execute()
    return cost
