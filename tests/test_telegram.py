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
                "watchlist": [{
                    "symbol": "XBTUSDTM",
                    "status": "WATCH_LONG",
                    "trend": {"4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH"},
                    "smart_money": {
                        timeframe: {
                            "confluence": {
                                "direction": "BULLISH",
                                "bullish_votes": 3,
                                "bearish_votes": 0,
                            }
                        }
                        for timeframe in ("4h", "1h", "15m")
                    },
                    "smart_money_aligned_timeframes": 3,
                    "research_candidate": {
                        "status": "CANDIDATE_NOT_LIVE",
                        "side": "LONG",
                        "entry": 100.0,
                        "stop_loss": 98.0,
                        "take_profit": 103.6,
                        "take_profit_1": 102.0,
                        "take_profit_2": 104.0,
                        "take_profit_3": 106.0,
                        "risk_reward": 1.8,
                    },
                }],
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
    report = bot.send_message.await_args.args[1]
    assert "Smart Money" in report
    assert "🟢 ▲ LONG" in report
    assert "Enter: 100" in report
    assert "Stop: 98" in report
    assert "TP1 (1R): 102" in report
    assert "TP2 (2R): 104" in report
    assert "TP3 (3R): 106" in report
    assert "هدف اصلی 1.8R: 103.6" in report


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


@pytest.mark.asyncio
async def test_admin_can_run_and_store_backtest(monkeypatch, tmp_path):
    async def fake_backtest(symbol, limit, slippage_bps):
        return {
            "symbol": symbol,
            "status": "INSUFFICIENT_SAMPLE",
            "trades": 5,
            "net_return_pct": 1.2,
            "profit_factor": 1.1,
            "win_rate_pct": 60.0,
            "max_drawdown_pct": 2.3,
            "funding_data_points": 9,
            "chronological_holdout": {
                "multi_timeframe_structure": {
                    "out_of_sample": {
                        "trades": 2,
                        "profit_factor": None,
                        "win_rate_pct": None,
                        "net_return_pct": 0.0,
                    }
                }
            },
        }

    monkeypatch.setattr(
        "adnani.services.telegram.run_symbol_backtest",
        fake_backtest,
    )
    db = Database(tmp_path / "backtest.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/backtest XBTUSDTM"}
    })
    history = db.get_recent_backtests(1)
    assert history[0]["symbol"] == "XBTUSDTM"
    assert "نتیجه بک‌تست" in bot.send_message.await_args.args[1]
    assert "خارج از نمونه" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_non_admin_cannot_run_backtest(tmp_path):
    db = Database(tmp_path / "backtest-access.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "/backtest XBTUSDTM"}
    })
    assert "مخصوص مدیر" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_can_view_backtest_history(tmp_path):
    db = Database(tmp_path / "backtest-history.sqlite3")
    db.initialize()
    db.save_backtest_run({
        "symbol": "XBTUSDTM",
        "status": "INSUFFICIENT_SAMPLE",
        "trades": 5,
        "net_return_pct": 1.2,
    })
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/backtests"}
    })
    assert "#1" in bot.send_message.await_args.args[1]
    assert "XBTUSDTM" in bot.send_message.await_args.args[1]

@pytest.mark.asyncio
async def test_admin_can_verify_public_kucoin_endpoints(tmp_path):
    class VerifyProvider:
        async def active_contracts(self):
            return [{"symbol": "XBTUSDTM"}]

        async def candles(self, symbol, interval, limit):
            return [{"close": 100}] * 60

        async def mark_price(self, symbol):
            return {"mark_price": 100.5}

        async def funding_rate(self, symbol):
            return {"funding_rate": 0.0001}

        async def funding_history(self, symbol, start_ms, end_ms):
            return [{"symbol": symbol, "funding_rate": 0.0001, "timestamp": end_ms}]

        async def order_book(self, symbol, depth):
            return {"spread": 0.1, "imbalance": 0.25}

        async def recent_trades(self, symbol):
            return {"trade_count": 100, "sample_delta_contracts": 12}

    bot = TelegramControlPlane(
        token="test-token",
        admin_ids={123},
        database=Database(tmp_path / "verify.sqlite3"),
        scanner=MarketScanner(provider=VerifyProvider()),
    )
    bot.database.initialize()
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/verify XBTUSDTM"}
    })
    report = bot.send_message.await_args.args[1]
    assert "کندل 15M" in report
    assert "فاندینگ جاری: 0.0001" in report
    assert "سوابق فاندینگ 24h" in report
    assert "دفتر سفارش" in report
    assert "معاملات اخیر" in report
    assert "هیچ سفارشی ثبت نمی‌کند" in report

@pytest.mark.asyncio
async def test_admin_can_change_scan_interval_from_telegram(tmp_path):
    db = Database(tmp_path / "scan-settings.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 123},
            "chat": {"id": 123},
            "text": "/setscaninterval 600",
        }
    })
    assert db.get_runtime_setting("scan_interval_seconds", 300) == 600
    assert "تنظیم ذخیره شد" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_admin_cannot_set_scan_interval_outside_bounds(tmp_path):
    db = Database(tmp_path / "scan-settings-bounds.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 123},
            "chat": {"id": 123},
            "text": "/setscaninterval 5",
        }
    })
    assert db.get_runtime_setting("scan_interval_seconds", 300) == 300
    assert "مقدار نامعتبر" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_subscriber_cannot_change_scan_settings(tmp_path):
    db = Database(tmp_path / "scan-settings-access.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 999},
            "chat": {"id": 999},
            "text": "/setscaninterval 600",
        }
    })
    assert db.get_runtime_setting("scan_interval_seconds", 300) == 300
    assert "مخصوص مدیر" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_subscriber_can_view_research_candidates_from_latest_scan(tmp_path):
    db = Database(tmp_path / "signals.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    db.save_scan_run({
        "status": "COMPLETED",
        "scanned": 1,
        "research_candidate_count": 1,
        "watchlist": [{
            "symbol": "XBTUSDTM",
            "status": "WATCH_LONG",
            "research_candidate": {
                "status": "CANDIDATE_NOT_LIVE",
                "symbol": "XBTUSDTM",
                "timeframe": "15m",
                "side": "LONG",
                "entry": 100.0,
                "stop_loss": 95.0,
                "take_profit": 109.0,
                "risk_reward": 1.8,
                "trigger": "BULLISH_BOS",
            },
        }],
        "unavailable": [],
    })
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "/signals"}
    })
    reply = bot.send_message.await_args.args[1]
    assert "نامزدهای تحقیقاتی" in reply
    assert "XBTUSDTM" in reply
    assert "Enter: 100.0" in reply
    assert "Stop: 95.0" in reply
    assert "Take: 109.0" in reply
    assert "تأییدنشده" in reply


@pytest.mark.asyncio
async def test_subscriber_can_view_paper_performance_without_admin_access(tmp_path):
    db = Database(tmp_path / "paper-performance-telegram.sqlite3")
    db.initialize()
    db.set_user_access(123, 999, active=True, subscribed=True)
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()

    await bot.handle_update({
        "message": {
            "from": {"id": 999},
            "chat": {"id": 999},
            "text": "/performance",
        }
    })

    reply = bot.send_message.await_args.args[1]
    assert "عملکرد معاملات فرضی" in reply
    assert "هنوز داده کافی نیست" in reply
    assert "سود دلاری نیست" in reply



@pytest.mark.asyncio
async def test_admin_settings_show_smart_money_baseline(tmp_path):
    db = Database(tmp_path / "smart-money-settings.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(token="test-token", admin_ids={123}, database=db)
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {
            "from": {"id": 123},
            "chat": {"id": 123},
            "text": "/settings",
        }
    })
    report = bot.send_message.await_args.args[1]
    assert "Supertrend: ATR(10) × 3" in report
    assert "MA Cloud: 10/40" in report
    assert "RSI: 14" in report
    assert "WaveTrend: 25/50" in report
    assert "میانه ۱۰ کندل قبلی" in report



@pytest.mark.asyncio
async def test_telegram_scan_displays_confirmed_divergence_and_exit_reference(tmp_path):
    class DiagnosticScanner:
        async def scan(self, limit):
            return {
                "status": "COMPLETED",
                "scanned": 1,
                "watchlist": [{
                    "symbol": "XBTUSDTM",
                    "status": "WATCH_LONG",
                    "trend": {"4h": "BULLISH", "1h": "BULLISH", "15m": "BULLISH"},
                    "structure": {
                        "4h": {"bullish_choch": False, "bearish_choch": False},
                        "1h": {"bullish_choch": False, "bearish_choch": False},
                        "15m": {"bullish_choch": True, "bearish_choch": False},
                    },
                    "smart_money": {
                        timeframe: {
                            "confluence": {
                                "direction": "BULLISH",
                                "bullish_votes": 2,
                                "bearish_votes": 0,
                            },
                            "divergence": {
                                "bullish": timeframe == "15m",
                                "bearish": False,
                            },
                            "trailing_stop_reference": {
                                "price": 99.25,
                                "status": "DIAGNOSTIC_ONLY_NOT_AN_ACTIVE_EXIT",
                            },
                        }
                        for timeframe in ("4h", "1h", "15m")
                    },
                    "smart_money_aligned_timeframes": 3,
                    "research_candidate": None,
                }],
                "unavailable": [],
            }

    db = Database(tmp_path / "diagnostics.sqlite3")
    db.initialize()
    bot = TelegramControlPlane(
        token="test-token",
        admin_ids={123},
        database=db,
        scanner=DiagnosticScanner(),
    )
    bot.send_message = AsyncMock()
    await bot.handle_update({
        "message": {"from": {"id": 123}, "chat": {"id": 123}, "text": "/scan"}
    })
    report = bot.send_message.await_args.args[1]
    assert "bullish CHoCH" in report
    assert "واگرایی WaveTrend: صعودی" in report
    assert "مرجع حدضرر متحرک آزمایشی: 99.25" in report
