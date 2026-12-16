"""Timing starts after the barrier SELECT and stops on root transaction end."""
import pytest
from app.portal import authority


@pytest.mark.parametrize("end", ["commit", "rollback", "close", "exception"])
def test_slow_authority_hold(db, caplog, capsys, monkeypatch, end):
    clock = [0.]
    monkeypatch.setattr(authority, 'perf_counter', lambda: clock[0])
    scalar = db.scalar
    def waited(*args, **kwargs):
        clock[0] += 6
        return scalar(*args, **kwargs)
    monkeypatch.setattr(db, 'scalar', waited)
    with authority.sync_lock_step(db, 17, "order_prepare"):
        authority.lock_authority(db, force=True)
    clock[0] += 2
    db.commit()
    clock[0] += 9
    assert 'Slow authority' not in caplog.text
    with authority.sync_lock_step(db, 18, "receipt_convert"):
        authority.lock_authority(db, force=True)
    with db.begin_nested():
        clock[0] += 2.5
    assert 'Slow authority' not in caplog.text
    assert "Slow authority" not in capsys.readouterr().out
    if end != "exception":
        getattr(db, end)()
    else:
        with pytest.raises(ValueError), db.get_transaction():
            raise ValueError("private free text")
    clock[0] += 4
    db.commit()
    assert [r.message for r in caplog.records if 'Slow authority' in r.message] == [
        'Slow authority lock invoice_id=18 step=receipt_convert duration_ms=2500.0']
    assert capsys.readouterr().out == 'Slow authority lock invoice_id=18 step=receipt_convert duration_ms=2500.0\n'
    assert 'private free text' not in caplog.text
