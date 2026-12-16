import pytest

from deploy import office_lan_publish as publish


def test_only_public_chain_can_be_exported(monkeypatch, tmp_path):
    target = tmp_path / "public.pem"
    monkeypatch.setattr(publish, "LINEAGE", tmp_path)
    monkeypatch.setattr(publish, "TARGET", target)
    target.write_bytes(b"keep")
    (tmp_path / "fullchain.pem").write_bytes(b"unexpected file format")
    with pytest.raises(ValueError):
        publish.publish()
    assert target.read_bytes() == b"keep"
