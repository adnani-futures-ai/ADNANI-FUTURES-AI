import pytest

from adnani.database import Database
from scripts.telegram_polling import process_update


class FakeBot:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail
        self.calls = 0

    async def handle_update(self, update):
        self.calls += 1
        if self.should_fail:
            raise RuntimeError("temporary send failure")


@pytest.mark.asyncio
async def test_polling_processes_update_once(tmp_path):
    db = Database(tmp_path / "poller.sqlite3")
    db.initialize()
    bot = FakeBot()
    update = {"update_id": 12, "message": {}}
    assert await process_update(update, bot, db) == 13
    assert await process_update(update, bot, db) == 13
    assert bot.calls == 1


@pytest.mark.asyncio
async def test_polling_releases_failed_update_for_retry(tmp_path):
    db = Database(tmp_path / "retry.sqlite3")
    db.initialize()
    failing = FakeBot(should_fail=True)
    update = {"update_id": 20, "message": {}}
    with pytest.raises(RuntimeError):
        await process_update(update, failing, db)
    succeeding = FakeBot()
    assert await process_update(update, succeeding, db) == 21
    assert succeeding.calls == 1
