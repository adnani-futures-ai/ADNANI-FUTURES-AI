import asyncio
import re
from urllib.parse import urlsplit

import httpx

from adnani.config import settings


async def main() -> None:
    token = settings.telegram_bot_token
    secret = settings.telegram_webhook_secret
    base_url = settings.public_base_url.rstrip("/")
    parsed = urlsplit(base_url)

    if not token or not secret:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET first.")
    if parsed.scheme != "https" or not parsed.netloc:
        raise SystemExit("PUBLIC_BASE_URL must be a public HTTPS URL.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        raise SystemExit("TELEGRAM_WEBHOOK_SECRET must be 1-256 allowed characters.")

    webhook_url = f"{base_url}/api/v1/telegram/webhook"
    api = f"https://api.telegram.org/bot{token}"
    timeout = httpx.Timeout(15.0, connect=5.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{api}/setWebhook",
            json={
                "url": webhook_url,
                "secret_token": secret,
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": False,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise SystemExit("Telegram rejected setWebhook; check bot configuration.")

        info_response = await client.get(f"{api}/getWebhookInfo")
        info_response.raise_for_status()
        info_payload = info_response.json()
        if not isinstance(info_payload, dict) or info_payload.get("ok") is not True:
            raise SystemExit("Telegram webhook registration could not be verified.")
        info = info_payload.get("result", {})
        if info.get("url") != webhook_url:
            raise SystemExit("Telegram returned a different webhook URL.")
        print("Webhook registered and verified.")
        print(f"URL: {webhook_url}")
        print(f"Pending updates: {info.get('pending_update_count', 'unknown')}")
        if info.get("last_error_message"):
            print(f"Telegram last error: {info['last_error_message']}")


if __name__ == "__main__":
    asyncio.run(main())
