import asyncio

from adnani.config import settings
from adnani.database import Database
from adnani.services.scanner import MarketScanner
from adnani.services.telegram import TelegramControlPlane


def _watch_map(payload: dict | None) -> dict[str, str]:
    if not isinstance(payload, dict):
        return {}
    watchlist = payload.get("watchlist", [])
    if not isinstance(watchlist, list):
        return {}
    return {
        item["symbol"]: item["status"]
        for item in watchlist
        if isinstance(item, dict)
        and isinstance(item.get("symbol"), str)
        and str(item.get("status", "")).startswith("WATCH_")
    }


async def run_scanner_worker() -> None:
    database = Database()
    database.initialize()
    scanner = MarketScanner()
    bot = TelegramControlPlane(database=database, scanner=scanner)
    print(
        "ADNANI scheduled scanner started: "
        f"every {settings.scan_interval_seconds} seconds, "
        f"up to {settings.scan_max_symbols} contracts."
    )

    while True:
        previous = database.get_latest_scan()
        try:
            result = await scanner.scan(settings.scan_max_symbols)
        except Exception as exc:
            result = {
                "status": "ERROR",
                "scanned": 0,
                "watchlist": [],
                "unavailable": [{"reason": type(exc).__name__}],
            }

        scan_id = database.save_scan_run(result)
        previous_watch = _watch_map(previous["payload"] if previous else None)
        current_watch = _watch_map(result)
        changed_symbols = sorted(set(previous_watch) | set(current_watch))
        changes = []
        if result.get("status") == "COMPLETED":
            changes = [
                (symbol, previous_watch.get(symbol), current_watch.get(symbol))
                for symbol in changed_symbols
                if previous_watch.get(symbol) != current_watch.get(symbol)
            ]
            changes = [
                item for item in changes
                if item[1] is not None or item[2] is not None
            ]

        if changes and settings.admin_ids:
            lines = [
                f"🔔 تغییر فهرست مراقبت ADNANI | اسکن #{scan_id}",
                "این موارد هشدار ساختاری هستند، نه سیگنال ورود.",
            ]
            for symbol, old_status, new_status in changes[:15]:
                lines.append(
                    f"{symbol}: {old_status or 'جدید'} → "
                    f"{new_status or 'خروج از فهرست مراقبت'}"
                )
            message = "\n".join(lines)
            for admin_id in settings.admin_ids:
                try:
                    await bot.send_message(admin_id, message, bot.admin_keyboard())
                except Exception as exc:
                    print(f"Telegram notification failed: {type(exc).__name__}")

        print(
            f"Scan #{scan_id}: {result.get('status')} | "
            f"scanned={result.get('scanned', 0)} | "
            f"watch_changes={len(changes)}"
        )
        await asyncio.sleep(settings.scan_interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_scanner_worker())
