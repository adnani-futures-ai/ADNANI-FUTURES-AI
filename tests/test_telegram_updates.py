from datetime import timedelta

from adnani.database import Database, _utc_now


def test_telegram_update_is_claimed_once(tmp_path):
    db = Database(tmp_path / "updates.sqlite3")
    db.initialize()
    assert db.claim_telegram_update(123456)
    assert not db.claim_telegram_update(123456)

    db.mark_telegram_update_processed(123456)
    assert not db.claim_telegram_update(123456)


def test_failed_telegram_update_can_be_retried(tmp_path):
    db = Database(tmp_path / "retry.sqlite3")
    db.initialize()
    assert db.claim_telegram_update(789)
    db.release_telegram_update(789)
    assert db.claim_telegram_update(789)


def test_old_telegram_update_ids_are_pruned(tmp_path):
    db = Database(tmp_path / "prune.sqlite3")
    db.initialize()
    assert db.claim_telegram_update(999)
    old = (_utc_now() - timedelta(days=31)).isoformat()
    with db.session() as connection:
        connection.execute(
            "UPDATE processed_telegram_updates SET updated_at = ? WHERE update_id = ?",
            (old, 999),
        )
    assert db.claim_telegram_update(999)


def test_stale_processing_update_can_be_reclaimed(tmp_path):
    db = Database(tmp_path / "stale.sqlite3")
    db.initialize()
    assert db.claim_telegram_update(1001)
    stale = (_utc_now() - timedelta(minutes=11)).isoformat()
    with db.session() as connection:
        connection.execute(
            "UPDATE processed_telegram_updates SET updated_at = ? WHERE update_id = ?",
            (stale, 1001),
        )
    assert db.claim_telegram_update(1001)
