import asyncio

from adnani.config import settings
from adnani.database import Database
from adnani.services.paper_monitor import PaperTradeMonitor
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


def _watchlist_changes(previous_watch: dict[str, str], result: dict) -> list[tuple]:
    if result.get("status") != "COMPLETED":
        return []
    previous_watch = previous_watch or {}
    current_watch = _watch_map(result)
    symbols = sorted(set(previous_watch) | set(current_watch))
    return [
        (symbol, previous_watch.get(symbol), current_watch.get(symbol))
        for symbol in symbols
        if previous_watch.get(symbol) != current_watch.get(symbol)
        and (previous_watch.get(symbol) is not None or current_watch.get(symbol) is not None)
    ]


async def run_scanner_worker() -> None:
    database = Database()
    database.initialize()
    scanner = MarketScanner()
    paper_monitor = PaperTradeMonitor(database=database, provider=scanner.provider)
    bot = TelegramControlPlane(database=database, scanner=scanner)
    print("ADNANI scheduled scanner started.")

    while True:
        scan_limit = database.get_runtime_setting(
            "scan_max_symbols", settings.scan_max_symbols
        )
        scan_interval = database.get_runtime_setting(
            "scan_interval_seconds", settings.scan_interval_seconds
        )
        try:
            result = await scanner.scan(scan_limit)
        except Exception as exc:
            result = {
                "status": "ERROR",
                "scanned": 0,
                "watchlist": [],
                "unavailable": [{"reason": type(exc).__name__}],
            }

        scan_id = database.save_scan_run(result)
        try:
            paper_result = await paper_monitor.run_once(limit=100)
            print(
                f"Paper monitor: entry_touches={paper_result['paper_entry_touches']} | "
                f"resolved={paper_result['paper_take_or_stop_outcomes']} | "
                f"ambiguous={paper_result['ambiguous_outcomes']} | "
                f"unavailable={len(paper_result['unavailable'])} | orders=0"
            )
        except Exception as exc:
            # Monitoring is isolated from scanning and Telegram notifications.
            print(f"Paper monitor cycle failed: {type(exc).__name__}")
        notified_watch = database.get_scanner_notification_state()
        current_watch = _watch_map(result)
        changes = _watchlist_changes(notified_watch, result)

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
            delivered = True
            for admin_id in settings.admin_ids:
                try:
                    await bot.send_message(admin_id, message, bot.admin_keyboard())
                except Exception as exc:
                    delivered = False
                    print(f"Telegram notification failed: {type(exc).__name__}")
            if delivered:
                database.set_scanner_notification_state(current_watch)

        print(
            f"Scan #{scan_id}: {result.get('status')} | "
            f"scanned={result.get('scanned', 0)} | "
            f"watch_changes={len(changes)}"
        )
        await asyncio.sleep(scan_interval)


if __name__ == "__main__":
    asyncio.run(run_scanner_worker())
