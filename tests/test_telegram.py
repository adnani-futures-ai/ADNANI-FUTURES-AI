from unittest.mock import AsyncMock

import pytest

from adnani.services.telegram import TelegramControlPlane


@pytest.mark.asyncio
async def test_admin_start_displays_management_keyboard():
    bot = TelegramControlPlane(token="test-token", admin_ids={123})
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 123},
            "chat": {"id": 456},
            "text": "/start",
        }
    })
    bot.send_message.assert_awaited_once()
    args = bot.send_message.await_args.args
    assert args[0] == 456
    assert "KuCoin" in args[1]
    assert args[2]["inline_keyboard"]


@pytest.mark.asyncio
async def test_non_admin_is_denied():
    bot = TelegramControlPlane(token="test-token", admin_ids={123})
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 999},
            "chat": {"id": 456},
            "text": "/start",
        }
    })
    bot.send_message.assert_awaited_once()
    assert "غیرمجاز" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_scan_command_does_not_claim_scan_started():
    bot = TelegramControlPlane(token="test-token", admin_ids={123})
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 123},
            "chat": {"id": 456},
            "text": "/scan",
        }
    })
    assert "هنوز" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_callback_is_answered_and_dispatched():
    bot = TelegramControlPlane(token="test-token", admin_ids={123})
    bot.answer_callback = AsyncMock()
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "callback_query": {
            "id": "cb-1",
            "from": {"id": 123},
            "message": {"chat": {"id": 456}},
            "data": "status",
        }
    })
    bot.answer_callback.assert_awaited_once_with("cb-1")
    assert "وضعیت سامانه" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_non_admin_callback_is_denied():
    bot = TelegramControlPlane(token="test-token", admin_ids={123})
    bot.answer_callback = AsyncMock()
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "callback_query": {
            "id": "cb-1",
            "from": {"id": 999},
            "message": {"chat": {"id": 456}},
            "data": "status",
        }
    })
    bot.answer_callback.assert_awaited_once()
    assert "غیرمجاز" in bot.send_message.await_args.args[1]
