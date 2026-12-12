from unittest.mock import AsyncMock

import pytest

from adnani.database import Database
from adnani.services.scanner import MarketScanner
from adnani.services.telegram import TelegramControlPlane


@pytest.mark.asyncio
async def test_admin_start_displays_management_keyboard(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 456}, "text": "/start"}
    })
    assert bot.send_message.await_count == 1
    assert bot.send_message.await_args.args[2]["inline_keyboard"]


@pytest.mark.asyncio
async def test_unknown_user_is_registered_but_denied(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 999, "username": "new_user"},
            "chat": {"id": 456},
            "text": "/start",
        }
    })
    assert "فعال نیست" in bot.send_message.await_args.args[1]
    assert db.get_user(999)["username"] == "new_user"


@pytest.mark.asyncio
async def test_active_subscriber_can_open_user_menu(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 999}, "chat": {"id": 456}, "text": "/start"}
    })
    assert "KuCoin" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_can_activate_and_subscribe_user(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/adduser 777"}
    })
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/subscribe 777"}
    })
    assert db.is_active_subscriber(777)


@pytest.mark.asyncio
async def test_non_admin_cannot_access_user_management(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "/users"}
    })
    assert "مخصوص مدیر" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_subscriber_cannot_trigger_admin_callback(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.answer_callback = AsyncMock()
    bot.send_message = AsyncMock()
    bot.scanner = MarketScanner()
    await bot.handle_update({
        "callback_query": {
            "id": "cb-admin",
            "from": {"id": 999},
            "message": {"chat": {"id": 999}},
            "data": "scan",
        }
    })
    bot.answer_callback.assert_awaited_once()
    assert "مخصوص مدیر" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_subscriber_can_check_own_subscription_expiry(tmp_path):
    db = Database(tmp_path / "users.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True, subscription_days=30)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "/mysub"}
    })
    assert "اشتراک شما فعال است" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_scan_command_persists_result(tmp_path):
    class FakeScanner:
        async def scan(self, limit):
            return {
                "status": "COMPLETED",
                "scanned": 1,
                "watchlist": [{"symbol": "XBTUSDTM", "status": "WATCH_LONG"}],
                "unavailable": [],
            }

    db = Database(tmp_path / "scan.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(
        token="test-token",
        admin_ids={123},
        database=db,
        scanner=FakeScanner(),
    )
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/scan"}
    })
    latest = db.get_latest_scan()
    assert latest["payload"]["watchlist"][0]["symbol"] == "XBTUSDTM"
    assert "شناسه اجرا" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_can_view_scan_history(tmp_path):
    db = Database(tmp_path / "scan-history.sqlite3")
    db.initialize()
    db.save_scan_run({
        "status": "COMPLETED",
        "scanned": 2,
        "watchlist": [{"symbol": "XBTUSDTM", "status": "WATCH_LONG"}],
        "unavailable": [],
    })
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/history"}
    })
    assert "#1" in bot.send_message.await_args.args[1]
    assert "مراقبت: 1" in bot.send_message.await_args.args[1]
