from app.services.snapshot_precompute_service import _retain_failed_slots


def test_keep_only_same_day_missing_slots():
    day = "2026-12-18"
    old = {"date": day, "card_a": {"headline":"原稿"}}
    new = {"date": day, "card_a": {"headline":"新稿"}}
    fresh = {"date": day, "midday": new, "preclose": None, "review":None}
    _retain_failed_slots(fresh, {"date":day, "midday":old, "preclose":old,
                                 "review":{**old, "date":"2026-12-17"}})
    assert fresh["intraday_slots"] == [new,old]
    assert list(fresh["slot_errors"]) == ["preclose"]
    assert fresh["review"] is None
