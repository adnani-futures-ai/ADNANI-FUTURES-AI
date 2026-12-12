import asyncio
import json
import sqlite3

import httpx

from adnani.config import settings
from adnani.database import Database
from adnani.services.telegram import TelegramControlPlane


async def process_update(update: dict, bot: TelegramControlPlane, database: Database) -> int | None:
    if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
        return None
    update_id = update["update_id"]
    if not database.claim_telegram_update(update_id):
        return update_id + 1
    try:
        await bot.handle_update(update)
        database.mark_telegram_update_processed(update_id)
    except Exception:
        database.release_telegram_update(update_id)
        raise
    return update_id + 1


async def run_polling() -> None:
    token = settings.telegram_bot_token
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is required for polling mode.")

    database = Database()
    database.initialize()
    bot = TelegramControlPlane(database=database)
    api = f"https://api.telegram.org/bot{token}"
    timeout = httpx.Timeout(45.0, connect=5.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        info_response = await client.get(f"{api}/getWebhookInfo")
        info_response.raise_for_status()
        info_payload = info_response.json()
        if not isinstance(info_payload, dict) or info_payload.get("ok") is not True:
            raise SystemExit("Could not verify Telegram webhook state.")
        if (info_payload.get("result") or {}).get("url"):
            raise SystemExit(
                "A webhook is already configured. Disable webhook mode before polling."
            )

        offset = None
        print("ADNANI Telegram polling worker started.")
        while True:
            params = {
                "timeout": 30,
                "allowed_updates": json.dumps(["message", "callback_query"]),
            }
            if offset is not None:
                params["offset"] = offset
            try:
                response = await client.get(f"{api}/getUpdates", params=params)
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("ok") is not True:
                    raise RuntimeError("Telegram getUpdates returned an unsuccessful response")
                updates = payload.get("result", [])
                if not isinstance(updates, list):
                    raise ValueError("Malformed Telegram updates response")
                for update in updates:
                    next_offset = await process_update(update, bot, database)
                    if next_offset is not None:
                        offset = max(offset or 0, next_offset)
            except (httpx.HTTPError, RuntimeError, ValueError, sqlite3.Error) as exc:
                print(f"Telegram polling error: {type(exc).__name__}")
                await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(run_polling())
