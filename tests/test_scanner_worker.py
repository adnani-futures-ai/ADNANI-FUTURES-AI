from scripts.scanner_worker import _watchlist_changes, _watch_map


def test_watch_map_includes_only_watch_states():
    result = {
        "watchlist": [
            {"symbol": "XBTUSDTM", "status": "WATCH_LONG"},
            {"symbol": "ETHUSDTM", "status": "NO_CONFLUENCE"},
            {"symbol": "SOLUSDTM", "status": "WATCH_SHORT"},
        ]
    }
    assert _watch_map(result) == {
        "XBTUSDTM": "WATCH_LONG",
        "SOLUSDTM": "WATCH_SHORT",
    }


def test_watchlist_changes_detects_new_reversed_and_removed_watch_states():
    previous = {
        "status": "COMPLETED",
        "watchlist": [
            {"symbol": "XBTUSDTM", "status": "WATCH_LONG"},
            {"symbol": "ETHUSDTM", "status": "WATCH_SHORT"},
        ]
    }
    current = {
        "status": "COMPLETED",
        "watchlist": [
            {"symbol": "XBTUSDTM", "status": "WATCH_SHORT"},
            {"symbol": "SOLUSDTM", "status": "WATCH_LONG"},
        ],
    }
    changes = _watchlist_changes(previous, current)
    assert changes == [
        ("ETHUSDTM", "WATCH_SHORT", None),
        ("SOLUSDTM", None, "WATCH_LONG"),
        ("XBTUSDTM", "WATCH_LONG", "WATCH_SHORT"),
    ]


def test_incomplete_scan_never_generates_watchlist_change_alerts():
    previous = {"watchlist": [{"symbol": "XBTUSDTM", "status": "WATCH_LONG"}]}
    partial = {"status": "COMPLETED_WITH_GAPS", "watchlist": []}
    assert _watchlist_changes(previous, partial) == []



def test_incomplete_previous_scan_does_not_create_false_removal_alerts():
    previous = {
        "status": "COMPLETED_WITH_GAPS",
        "watchlist": [{"symbol": "XBTUSDTM", "status": "WATCH_LONG"}],
    }
    current = {"status": "COMPLETED", "watchlist": []}
    assert _watchlist_changes(previous, current) == []
