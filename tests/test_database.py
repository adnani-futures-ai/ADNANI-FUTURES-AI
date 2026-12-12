import sqlite3

from adnani.database import Database


def test_user_access_and_subscription_are_persistent(tmp_path):
    db = Database(tmp_path / "test.sqlite3")
    db.initialize()
    db.register_seen_user(111, "trader", "Test")
    assert not db.is_active_subscriber(111)

    db.set_user_access(900, 111, active=True)
    assert not db.is_active_subscriber(111)
    db.set_user_access(900, 111, subscribed=True)
    assert db.is_active_subscriber(111)

    reopened = Database(tmp_path / "test.sqlite3")
    assert reopened.is_active_subscriber(111)
    reopened.set_user_access(900, 111, active=False)
    assert not reopened.is_active_subscriber(111)


def test_audit_log_records_admin_changes(tmp_path):
    db = Database(tmp_path / "audit.sqlite3")
    db.initialize()
    db.set_user_access(900, 222, active=True)
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM audit_events").fetchone()
    assert row["actor_telegram_id"] == 900
    assert row["target_telegram_id"] == 222
    assert row["action"] == "user_access_updated"
