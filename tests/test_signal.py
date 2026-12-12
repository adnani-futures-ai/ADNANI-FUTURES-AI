from adnani.engine.signal import build_signal

def test_insufficient_history_fails_closed():
    result = build_signal("BTCUSDT", "1h", [])
    assert result["status"] == "REJECTED"
    assert result["reason"] == "insufficient_history"
