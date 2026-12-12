import hmac

from fastapi import APIRouter, Header, HTTPException, Request
import httpx

from adnani.config import settings
from adnani.services.telegram import TelegramControlPlane

router = APIRouter(tags=["telegram"])
bot = TelegramControlPlane()


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    expected = settings.telegram_webhook_secret
    if not settings.telegram_bot_token or not expected:
        raise HTTPException(status_code=503, detail="Telegram webhook is not configured")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, expected
    ):
        raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret")
    try:
        update = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON update") from exc
    try:
        await bot.handle_update(update)
    except (RuntimeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail="Telegram update could not be processed") from exc
    return {"ok": True}
