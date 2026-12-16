from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from deploy import office_lan_reminder as reminder


def certificate(expiry, serial):
    cert = Mock(not_valid_after_utc=expiry)
    cert.fingerprint.return_value = bytes([serial]) * 32
    return cert


def test_live_expiry_one_week_before_new_certificate_and_dedup(tmp_path):
    expiry = datetime(2027, 3, 14, 23, 49, 30, tzinfo=timezone.utc)
    cert = certificate(expiry, 1)
    due = datetime(2027, 3, 8, 7, 49, 30, tzinfo=reminder.BEIJING)
    send = Mock(return_value=("accepted", "receipt"))

    def run(when, check=False):
        return reminder.evaluate(tmp_path, cert, when, "only-user", send, check)

    assert run(due - timedelta(seconds=1))["status"] == "not_due"
    assert run(due, True)["status"] == "due"
    send.assert_not_called()
    assert not list(tmp_path.iterdir())
    assert run(due.replace(hour=9))["status"] == "accepted"
    assert run(due + timedelta(days=2))["status"] == "accepted"
    send.assert_called_once()
    assert send.call_args.args[0] == "only-user"
    assert "2027-03-15 07:49:30" in send.call_args.args[2]
    cert = certificate(expiry + timedelta(days=80), 2)
    assert run(due + timedelta(days=3))["status"] == "not_due"
    assert run(due + timedelta(days=80))["status"] == "accepted"
    assert send.call_count == 2


@pytest.mark.parametrize("status,count", [("rejected", 2), ("unknown", 1), ("unconfigured", 2)])
def test_retry_only_definite_rejection(tmp_path, status, count):
    now = datetime(2027, 3, 7, 16, 0, tzinfo=timezone.utc)
    cert = certificate(now + timedelta(days=7), 1)
    send = Mock(return_value=(status, None))
    for day in [0, 1]:
        result = reminder.evaluate(tmp_path, cert, now + timedelta(days=day), "one", send)
        assert result["due_at"] == "2027-03-08T00:00:00+08:00"
    assert send.call_count == count


def test_missed_window_catches_up_without_duplicate_after_interrupt(tmp_path):
    now = datetime(2027, 3, 15, 12, tzinfo=reminder.BEIJING)
    cert = certificate(now - timedelta(minutes=1), 1)
    send = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        reminder.evaluate(tmp_path, cert, now, "one", send)
    assert "已于" in send.call_args.args[2]
    assert reminder.evaluate(tmp_path, cert, now, "one", send)["status"] == "pending"
    send.assert_called_once()
