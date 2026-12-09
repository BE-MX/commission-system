"""Routing preparation and failure safety; no production data or services."""

import importlib.util
from pathlib import Path
import os
import re
from unittest.mock import Mock

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("voucher_remote", DEPLOY / "voucher_routing_remote.py")
routing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routing)


def snippet(region):
    return (DEPLOY / "nginx" / f"domestic-voucher-{region}.conf").read_text()


def config(region):
    _, port, count = routing.SPECS[region]
    return ("server {\n    location /api/ {\n        proxy_pass http://127.0.0.1:"
            + port + ";\n    }\n}\n") * count


@pytest.mark.parametrize('region', ['office', 'cloud'])
def test_whatsapp_routes_only_connector_domain_to_office(region):
    source = (DEPLOY / 'nginx' / f'whatsapp-{region}.conf').read_text()
    candidate = routing.render(config(region), source, region, 'whatsapp')
    assert routing.render(candidate, source, region, 'whatsapp') == candidate
    pattern = re.search(r'location ~ (.+) \{', source).group(1)
    for path in ['/api/whatsapp', '/api/whatsapp/bind-sessions', '/api/whatsapp/ai-assistant/runs']:
        assert re.match(pattern, path)
    for path in ['/api/whatsapp-translation/pairing', '/api/colorwork/', '/api/whatsapp-other']:
        assert not re.match(pattern, path)
    assert 'proxy_next_upstream off;' in source
    assert 'proxy_buffering off;' in source
    assert 'proxy_set_header Authorization $http_authorization;' in source
    assert 'proxy_cache off;' in source
    assert 'access_log off;' in source
    if region == 'cloud':
        assert 'proxy_pass http://127.0.0.1:8002;' in source
        assert 'proxy_ssl_' not in source
    else:
        assert 'proxy_pass http://127.0.0.1:8002;' in source
    with pytest.raises(ValueError, match='Conflicting'):
        routing.render(config(region) + '\nlocation /api/whatsapp/ {}', source, region, 'whatsapp')


@pytest.mark.parametrize('pattern', ['^/api/whatsapp(/|$)', '^/api/whatsapp$', '^/api/whatsapp(?:/|$)'])
def test_whatsapp_rejects_unowned_regex_routes(pattern):
    source = (DEPLOY / 'nginx/whatsapp-cloud.conf').read_text()
    with pytest.raises(ValueError, match='Conflicting'):
        routing.render(config('cloud') + f'\nlocation ~ {pattern} {{}}', source, 'cloud', 'whatsapp')


@pytest.mark.parametrize("region", ["cloud", "office"])
def test_factory_inbound_routes_whole_private_prefix_to_office(region):
    source = (DEPLOY / "nginx" / f"factory-inbound-{region}.conf").read_text()
    candidate = routing.render(config(region), source, region, "factory-inbound")
    assert routing.render(candidate, source, region, "factory-inbound") == candidate
    pattern = re.search(r"location ~ (.+) \{", source).group(1)
    assert all(re.match(pattern, path) for path in (
        "/api/factory-inbound", "/api/factory-inbound/notes", "/api/factory-inbound/notes/17/image",
    ))
    assert not re.match(pattern, "/api/factory-inbound-other")
    assert "client_max_body_size 7m;" in source
    assert "proxy_pass http://127.0.0.1:8002;" in source
    assert "proxy_set_header Authorization $http_authorization;" in source
    assert "proxy_next_upstream off;" in source
    assert "private, no-store" in source
    with pytest.raises(ValueError, match="Conflicting"):
        routing.render(config(region) + "\nlocation /api/factory-inbound/ {}", source, region, "factory-inbound")


@pytest.mark.parametrize("region", ["cloud", "office"])
def test_followup_recording_route_is_exact_and_idempotent(region):
    source = (DEPLOY / "nginx" / f"followup-recording-{region}.conf").read_text()
    candidate = routing.render(config(region), source, region, "followup-recording")
    assert routing.render(candidate, source, region, "followup-recording") == candidate
    pattern = re.search(r"location ~ (.+) \{", source).group(1)
    assert re.match(pattern, "/api/domestic-followup/recordings")
    for path in ("/api/domestic-followup/recordings/5", "/api/domestic-followup/recordings/5/transcript.txt",
                 "/api/domestic-followup/attachments", "/api/domestic-followup/recordings-x"):
        assert not re.match(pattern, path)
    with pytest.raises(ValueError, match="Conflicting"):
        routing.render(config(region) + "\nlocation /api/domestic-followup/recordings {}", source, region,
                       "followup-recording")


def test_followup_recording_cloud_streams_200mb_to_beijing_backend():
    source = (DEPLOY / "nginx/followup-recording-cloud.conf").read_text()
    assert "client_max_body_size 201m;" in source
    assert "proxy_pass http://127.0.0.1:8001;" in source
    for directive in ("proxy_request_buffering off;", "proxy_next_upstream off;",
                      "proxy_set_header Authorization $http_authorization;", "private, no-store"):
        assert directive in source


def test_followup_recording_frp_entry_refuses_before_tunnel():
    source = (DEPLOY / "nginx/followup-recording-office.conf").read_text()
    assert "return 413" in source
    assert "proxy_pass" not in source
    assert "client_max_body_size 1k;" in source


def test_whatsapp_preserves_independent_translation_route():
    source = (DEPLOY / 'nginx/whatsapp-cloud.conf').read_text()
    original = config('cloud') + '\nlocation /api/whatsapp-translation/ { proxy_pass http://127.0.0.1:8001; }'
    assert '/api/whatsapp-translation/' in routing.render(original, source, 'cloud', 'whatsapp')


@pytest.fixture
def backend_context_fixture(tmp_path, monkeypatch):
    backend = tmp_path / "backend"
    for name in [".env", "app/core/config.py", "app/core/storage/cos.py",
                 "app/core/storage/files.py", "app/domestic/file_service.py", "app/domestic/router.py"]:
        source = backend / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("fixture")
        os.utime(source, (101, 101))
    proc = tmp_path / "proc"
    (proc / "123").mkdir(parents=True)
    (proc / "stat").write_text("btime 100\n")
    # Include spaces in comm so an incorrect /proc stat split fails this test.
    (proc / "123/stat").write_text("123 (uvicorn worker) " + "0 " * 19 + "200 0\n")
    (proc / "123/environ").write_bytes(b"PATH=/service/bin\0TEST_SECRET=fixture-only\0")
    original_path = Path
    monkeypatch.setattr(routing, "Path", lambda value: (
        proc if value == "/proc" else proc / "stat" if value == "/proc/stat" else original_path(value)))
    monkeypatch.setattr(routing.os, "sysconf", lambda _: 100, raising=False)
    props = {"MainPID": "123", "User": "ubuntu", "WorkingDirectory": str(backend),
             "ExecStart": str(backend / ".venv/bin/uvicorn") + " app.main:app --port 8001"}
    monkeypatch.setattr(routing.subprocess, "run", lambda *args, **kwargs: Mock(
        stdout="\n".join(f"{key}={value}" for key, value in props.items())))
    return backend, props


def test_backend_context_uses_live_service_environment(backend_context_fixture):
    backend, _ = backend_context_fixture
    pid, environment = routing.backend_context(backend)
    assert pid == 123
    assert environment == {"PATH": "/service/bin", "TEST_SECRET": "fixture-only"}


@pytest.mark.parametrize("field,value", [("MainPID", "0"), ("User", "root"),
                                        ("WorkingDirectory", "/other/backend"), ("ExecStart", "/other/uvicorn --port 8001")])
def test_backend_context_rejects_unexpected_service(backend_context_fixture, field, value):
    backend, props = backend_context_fixture
    props[field] = value
    with pytest.raises(RuntimeError, match="Unexpected Beijing backend identity"):
        routing.backend_context(backend)


@pytest.mark.parametrize("source", [".env", "app/domestic/file_service.py"])
def test_backend_context_rejects_config_newer_than_live_service(backend_context_fixture, source):
    backend, _ = backend_context_fixture
    os.utime(backend / source, (103, 103))
    with pytest.raises(RuntimeError, match="changed after service start"):
        routing.backend_context(backend)


@pytest.mark.parametrize("region", ["office", "cloud"])
def test_receipts_route_only_receipt_api_to_office(region):
    source = (DEPLOY / "nginx" / f"receipt-{region}.conf").read_text()
    candidate = routing.render(config(region), source, region, "receipt")
    assert routing.render(candidate, source, region, "receipt") == candidate
    pattern = re.search(r"location ~ (.+) \{", source).group(1)
    for path in ["/api/receipts", "/api/receipts/attachments", "/api/receipts/attachments/abc", "/api/receipts/types"]:
        assert re.match(pattern, path)
    for path in ["/api/receipts-other", "/api/invoice", "/api/domestic/customers"]:
        assert not re.match(pattern, path)
    assert "client_max_body_size 11m;" in source
    assert "proxy_request_buffering off;" in source
    assert "proxy_send_timeout 300s;" in source
    assert "proxy_next_upstream off;" in source
    assert "proxy_set_header Authorization $http_authorization;" in source
    if region == "cloud":
        assert "proxy_pass http://127.0.0.1:8002;" in source and "proxy_ssl_" not in source
    with pytest.raises(ValueError):
        routing.render(config(region) + "\nlocation /api/receipts {}", source, region, "receipt")


@pytest.mark.parametrize("region", ["office", "cloud"])
def test_routing_changes_only_voucher_paths_and_is_repeatable(region):
    original = config(region)
    candidate = routing.render(original, snippet(region), region)
    assert routing.render(candidate, snippet(region), region) == candidate
    pattern = re.search(r"location ~ (.+) \{", snippet(region)).group(1)
    for path in ["/api/domestic/customers/12/recharges", "/api/domestic/customer-requests/34/voucher"]:
        assert re.fullmatch(pattern, path)
    for path in ["/api/domestic/customer-requests", "/api/domestic/customer-requests/34/approve",
                 "/api/domestic/customer-requests/34/reject", "/api/domestic/customers/12/adjust",
                 "/api/domestic/orders", "/api/domestic/images/aa/test.png",
                 "/api/domestic/customer-requests/34/voucher/other"]:
        assert not re.fullmatch(pattern, path)
    assert candidate.count("proxy_pass http://127.0.0.1:" + routing.SPECS[region][1]) >= routing.SPECS[region][2]
    assert "proxy_next_upstream off;" in candidate
    assert "proxy_set_header Authorization $http_authorization;" in candidate
    assert "proxy_cache off;" in candidate
    assert "proxy_request_buffering off;" in candidate
    assert "proxy_buffering off;" in candidate


@pytest.mark.parametrize("region", ["office", "cloud"])
def test_voucher_preupload_coexists_with_existing_storage_upload_routes(region, monkeypatch):
    monkeypatch.syspath_prepend(str(DEPLOY))
    import storage_routing_remote as storage
    from storage_upload_routes import snippet as uploads

    original = config(region)
    storage_snippet = uploads(region)
    with_storage = storage.render(original, storage_snippet, region)
    voucher_snippet = snippet(region)
    candidate = routing.render(with_storage, voucher_snippet, region)
    pattern = re.search(r"location ~ (.+) \{", voucher_snippet).group(1)
    assert re.fullmatch(pattern, "/api/domestic/customers/12/adjustment-vouchers")
    assert routing.render(candidate, voucher_snippet, region) == candidate
    refreshed = storage.render(candidate, storage_snippet, region)
    assert refreshed.count(routing.BEGIN) == routing.SPECS[region][2]
    assert storage.render(refreshed, storage_snippet, region) == refreshed
    assert "/api/domestic/customers/" not in storage_snippet
    assert "181m" not in candidate


def test_voucher_cloud_uses_beijing_cos_backend_without_office_hop():
    source = snippet("cloud")
    assert "proxy_pass http://127.0.0.1:8001;" in source
    assert "119.28.107.92" not in source
    assert "leshine.work" not in source
    assert "proxy_set_header Host $host;" in source
    assert "proxy_request_buffering off;" in source
    assert "client_body_timeout 300s;" in source
    assert "proxy_read_timeout 300s;" in source
    assert "client_max_body_size 21m;" in source


def test_voucher_update_preserves_other_attachment_owners():
    other = "# BEGIN ARK RECEIPT ROUTING\n" + (DEPLOY / "nginx/receipt-cloud.conf").read_text() + "# END ARK RECEIPT ROUTING\n"
    other += "# BEGIN ARK SHIPPING VIDEO ROUTING\n" + (DEPLOY / "nginx/shipping-video-cloud.conf").read_text() + "# END ARK SHIPPING VIDEO ROUTING\n"
    legacy = snippet("cloud").replace("http://127.0.0.1:8001", "https://119.28.107.92")
    old = routing.render(config("cloud"), legacy, "cloud") + other
    candidate = routing.render(old, snippet("cloud"), "cloud")
    assert candidate.endswith(other)
    assert candidate.count("proxy_pass http://127.0.0.1:8001;") == 4 + other.count("proxy_pass http://127.0.0.1:8001;")
    assert candidate.count(routing.BEGIN) == 2
    assert routing.render(candidate, snippet("cloud"), "cloud") == candidate


@pytest.mark.parametrize("bad", ["", "location ^~ /api/ { proxy_pass http://127.0.0.1:8001; }",
                                    "# /api/domestic/ already managed elsewhere"])
def test_unknown_or_conflicting_layout_is_rejected(bad):
    with pytest.raises(ValueError):
        routing.render(bad, snippet("cloud"), "cloud")


@pytest.fixture
def site(tmp_path, monkeypatch):
    path = tmp_path / "site.conf"
    path.write_text(config("cloud"))
    monkeypatch.setitem(routing.SPECS, "cloud", (str(path), "8001", 2))
    monkeypatch.setattr(routing, "STATE", tmp_path / "backups")
    # Only the production allowlist check is replaced, not rendering/writes/rollback.
    original = Path.is_relative_to
    monkeypatch.setattr(Path, "is_relative_to", lambda self, other: (
        True if str(other) == "/etc/nginx" and self == path else original(self, other)))
    command = Mock()
    monkeypatch.setattr(routing, "run", command)
    monkeypatch.setattr(routing, "check_voucher_cos", Mock(return_value={"status": "ready"}))
    request = {"region": "cloud", "snippet": snippet("cloud"), "action": "prepare"}
    return path, command, request


@pytest.mark.parametrize("action", ["prepare", "activate"])
def test_unavailable_beijing_cos_blocks_voucher_routing(site, monkeypatch, action):
    path, command, request = site
    original = path.read_bytes()
    prepared = routing.execute(request)
    command.reset_mock()
    monkeypatch.setattr(routing, "check_voucher_cos", Mock(side_effect=RuntimeError("COS not ready")))
    with pytest.raises(RuntimeError, match="COS not ready"):
        routing.execute({**request, **prepared, "action": action})
    assert path.read_bytes() == original
    command.assert_not_called()


def test_other_features_do_not_require_domestic_cos(site, monkeypatch):
    path, command, request = site
    check = Mock(side_effect=AssertionError("Domestic guard must not affect receipts"))
    monkeypatch.setattr(routing, "check_voucher_cos", check)
    request.update(feature="receipt", snippet=(DEPLOY / "nginx/receipt-cloud.conf").read_text())
    assert routing.execute(request)["status"] == "prepared"
    check.assert_not_called()


def test_configuration_drift_during_cos_check_blocks_activation(site, monkeypatch):
    path, command, request = site
    prepared = routing.execute(request)
    changed = path.read_text() + "\n# Concurrent operator change\n"
    def readiness():
        path.write_text(changed)
        return {"status": "ready"}
    monkeypatch.setattr(routing, "check_voucher_cos", readiness)
    command.reset_mock()
    with pytest.raises(RuntimeError, match="changed during readiness"):
        routing.execute({**request, **prepared, "action": "activate"})
    assert path.read_text() == changed
    command.assert_not_called()


def test_prepare_never_changes_live_config_or_reloads(site):
    path, command, request = site
    original = path.read_bytes()
    result = routing.execute(request)
    assert result["status"] == "prepared"
    assert path.read_bytes() == original
    assert command.call_count == 1
    assert command.call_args.args[0][:3] == ["nginx", "-t", "-c"]


@pytest.mark.parametrize("region", ["office", "cloud"])
def test_prepare_isolates_all_nginx_runtime_paths(site, region, monkeypatch):
    path, command, request = site
    # Both sites use the same scratch generator; exercise each region's paths.
    monkeypatch.setitem(routing.SPECS, region, (str(path), "8001", 2))
    request = {**request, "region": region, "snippet": snippet(region)}
    routing.execute(request)
    assert command.call_args.args[0][4:] == ["-e", "stderr"]
    config_path = Path(command.call_args.args[0][3])
    syntax = config_path.read_text()
    for directive in ("client_body_temp_path", "proxy_temp_path", "fastcgi_temp_path",
                      "uwsgi_temp_path", "scgi_temp_path", "pid"):
        match = re.search(r"(?m)^" + directive + r' "([^";]+)";', syntax)
        assert match, f"Missing isolated {directive}: nginx would use live defaults"
        target = Path(match.group(1))
        assert target.is_absolute()
        assert target.is_relative_to(routing.STATE)
    assert "error_log stderr;" in syntax
    assert "access_log off;" in syntax
    assert "/var/lib/nginx" not in syntax


def test_configuration_drift_blocks_activation(site):
    path, command, request = site
    prepared = routing.execute(request)
    changed = path.read_text() + "\n# Another operator's change\n"
    path.write_text(changed)
    command.reset_mock()
    with pytest.raises(RuntimeError, match="changed since preparation"):
        routing.execute({**request, **prepared, "action": "activate"})
    assert path.read_text() == changed
    command.assert_not_called()


@pytest.mark.parametrize("failure_index", [0, 1])
def test_validation_or_reload_failure_restores_exact_original(site, failure_index):
    path, command, request = site
    original = path.read_bytes()
    prepared = routing.execute(request)
    command.reset_mock()
    outcomes = [None, None, None, None]
    outcomes[failure_index] = RuntimeError("nginx failure")
    command.side_effect = outcomes
    with pytest.raises(RuntimeError, match="nginx failure"):
        routing.execute({**request, **prepared, "action": "activate"})
    assert path.read_bytes() == original
    assert list(routing.STATE.glob("cloud-*.conf"))


def test_reload_failure_does_not_overwrite_concurrent_operator_change(site):
    path, command, request = site
    prepared = routing.execute(request)
    command.reset_mock()
    changed = path.read_text() + "\n# Concurrent external edit\n"
    def command_result(args):
        if args == ["systemctl", "reload", "nginx"]:
            path.write_text(changed)
            raise RuntimeError("reload failed")
    command.side_effect = command_result
    with pytest.raises(RuntimeError, match="rollback blocked"):
        routing.execute({**request, **prepared, "action": "activate"})
    assert path.read_text() == changed
    assert command.call_count == 2
    assert list(routing.STATE.glob("cloud-*.conf"))


def test_success_and_repeat_activation(site):
    path, command, request = site
    prepared = routing.execute(request)
    assert routing.execute({**request, **prepared, "action": "activate"})["status"] == "activated"
    prepared = routing.execute(request)
    command.reset_mock()
    assert routing.execute({**request, **prepared, "action": "activate"})["status"] == "unchanged"
    command.assert_not_called()


@pytest.mark.parametrize('region', ['office', 'cloud'])
def test_shipping_video_routing_coexists_with_vouchers_using_office_storage(region):
    video = (DEPLOY / 'nginx' / f'shipping-video-{region}.conf').read_text()
    original = config(region)
    vouchers = routing.render(original, snippet(region), region)
    candidate = routing.render(vouchers, video, region, 'shipping-video')
    assert routing.render(candidate, video, region, 'shipping-video') == candidate
    refreshed = routing.render(candidate, snippet(region), region)
    # Each renderer inserts its own block next to /api; ordering between the two
    # non-overlapping routes can change, but neither block may be removed/duplicated.
    assert snippet(region).strip() in refreshed and video.strip() in refreshed
    assert refreshed.count('# BEGIN ARK SHIPPING VIDEO ROUTING') == routing.SPECS[region][2]
    assert routing.render(refreshed, snippet(region), region) == refreshed
    assert 'location = /api/mini/shipping-inspection/videos {' in candidate
    assert 'client_max_body_size 101m;' in candidate
    assert 'proxy_next_upstream off;' in video
    assert 'proxy_set_header Authorization $http_authorization;' in video
    assert ('proxy_pass http://127.0.0.1:8002;') in video
    assert 'proxy_read_timeout 300s;' in video
    assert 'proxy_request_buffering off;' in video


@pytest.mark.parametrize('region', ['office', 'cloud'])
def test_station_upload_limits_precede_shared_office_module_route(region):
    content = (DEPLOY / 'nginx' / f'shipping-video-{region}.conf').read_text()
    patterns = re.findall(r'location ~ (\S+) \{', content)
    assert len(patterns) == (4 if region == 'cloud' else 3)
    upload_patterns = patterns[:2]
    for suffix in ['photos', 'videos']:
        path = '/api/shipping-inspection/station/sessions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/' + suffix
        assert sum(bool(re.fullmatch(pattern, path)) for pattern in upload_patterns) == 1
    for path in ['/api/shipping-inspection/station/scan', '/api/shipping-inspection/station/sessions/abc/submit', '/api/assets/upload']:
        assert not any(re.fullmatch(pattern, path) for pattern in upload_patterns)
    assert 'client_max_body_size 21m;' in content
    assert content.count('proxy_pass http://127.0.0.1:8002;') == 4
    with pytest.raises(ValueError):
        routing.render(config(region) + '\n# /api/shipping-inspection/station/ already managed', content, region, 'shipping-video')


def test_shipping_video_prepare_and_failed_activation_preserve_live_config(site):
    path, command, request = site
    request.update(feature='shipping-video', snippet=(DEPLOY / 'nginx/shipping-video-cloud.conf').read_text())
    original = path.read_bytes()
    prepared = routing.execute(request)
    assert path.read_bytes() == original
    command.reset_mock()
    command.side_effect = [None, RuntimeError('reload failed'), None, None]
    with pytest.raises(RuntimeError, match='reload failed'):
        routing.execute({**request, **prepared, 'action': 'activate'})
    assert path.read_bytes() == original
    assert list((routing.STATE.parent / 'shipping-video').glob('cloud-*.conf'))


@pytest.mark.parametrize('region', ['office', 'cloud'])
def test_entire_shipping_module_uses_one_store_without_public_media_or_retries(region):
    content = (DEPLOY / 'nginx' / f'shipping-video-{region}.conf').read_text()
    pattern = re.findall(r'location ~ (\S+) \{', content)[-1]
    for path in ['/api/shipping-inspection/images/aa/photo.jpg', '/api/shipping-inspection/videos/aa/video.mp4',
                 '/api/shipping-inspection/records/23', '/api/shipping-inspection/station/scan',
                 '/api/mini/shipping-inspection/photos', '/api/mini/shipping-inspection/images/aa/photo.jpg']:
        assert re.match(pattern, path)
    for path in ['/api/assets/upload', '/api/shipping-inspection-other', '/api/mini/shipping-inspection-other', '/uploads/a.jpg']:
        assert not re.match(pattern, path)
    expected_routes = 6 if region == 'cloud' else 4
    assert content.count('proxy_cache off;') == expected_routes
    assert content.count('proxy_next_upstream off;') == expected_routes
    assert content.count('proxy_set_header Authorization $http_authorization;') == expected_routes
    if region == 'cloud':
        assert content.count('proxy_pass http://127.0.0.1:8002;') == 4
        assert 'proxy_ssl_' not in content


@pytest.mark.parametrize('region', ['office', 'cloud'])
def test_only_cloud_outbound_document_reads_bypass_office_without_moving_media_or_writes(region):
    from urllib.parse import urlsplit

    content = (DEPLOY / 'nginx' / f'shipping-video-{region}.conf').read_text()
    locations = re.findall(r'location\s+(=|~)\s+(\S+)\s*\{([^{}]*)\}', content, re.S)

    def resolve(uri):
        # Nginx selects exact paths before ordered regexes, excluding query args.
        path = urlsplit(uri).path
        for modifier, pattern, body in locations:
            if modifier == '=' and pattern == path:
                return body
        return next(body for modifier, pattern, body in locations
                    if modifier == '~' and re.match(pattern, path))

    local = 'proxy_pass http://127.0.0.1:8001;'
    office = 'proxy_pass http://127.0.0.1:8002;'
    listing = resolve('/api/shipping-inspection/outbound-records?page=1&page_size=20&keyword=%E7%BF%9F+%23261023')
    assert (local if region == 'cloud' else office) in listing
    assert 'proxy_set_header Authorization $http_authorization;' in listing
    assert 'proxy_cache off;' in listing and 'private, no-store' in listing
    assert 'proxy_next_upstream off;' in listing
    assert 'proxy_pass http://127.0.0.1:8001/;' not in listing  # Preserve original URI and args.
    for suffix in ['print-data', 'word']:
        body = resolve('/api/shipping-inspection/outbound-records/123/' + suffix + '?download=1')
        assert (local if region == 'cloud' else office) in body
        assert 'proxy_set_header Authorization $http_authorization;' in body
        assert 'proxy_cache off;' in body and 'private, no-store' in body
        assert 'proxy_next_upstream off;' in body
        assert 'proxy_pass http://127.0.0.1:8001/;' not in body
    for path in [
        '/api/shipping-inspection/outbound-records/123',
        '/api/shipping-inspection/outbound-records/123/print-data-extra',
        '/api/shipping-inspection/outbound-records/123/word/extra',
        '/api/shipping-inspection/outbound-records/123/allow-print-before-recheck',
        '/api/shipping-inspection/outbound-records/123/invoice-sync/preview',
        '/api/shipping-inspection/outbound-records/123/invoice-sync',
        '/api/shipping-inspection/outbound-records/123/delete-recovery',
        '/api/shipping-inspection/images/aa/photo.jpg',
        '/api/shipping-inspection/videos/aa/video.mp4',
        '/api/shipping-inspection/station/sessions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/photos',
        '/api/shipping-inspection/station/scan',
        '/api/mini/shipping-inspection/videos',
        '/api/mini/shipping-inspection/photos',
    ]:
        body = resolve(path)
        assert office in body, path
        assert local not in body, path


@pytest.mark.parametrize('path', ['/outbound-records', '/outbound-records/{record_id}/print-data',
                                  '/outbound-records/{record_id}/word'])
def test_local_outbound_document_paths_have_only_read_handlers(path):
    import ast

    source = (DEPLOY.parent / 'backend/app/shipping_inspection/router.py').read_text(encoding='utf-8')
    methods = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                    and decorator.args and isinstance(decorator.args[0], ast.Constant)
                    and decorator.args[0].value == path):
                methods.add(decorator.func.attr)
    # The exact Nginx location does not override application method handling.
    # Adding a write handler here requires reviewing the storage-owner boundary.
    assert methods == {'get'}


@pytest.mark.parametrize('rule', [
    'location /api/shipping-inspection/images/ { proxy_pass http://other; }',
    'location ~ ^/api/(mini/)?shipping-inspection(/|$) { proxy_pass http://other; }',
])
def test_unmanaged_shipping_storage_routes_block_replacement(rule):
    content = (DEPLOY / 'nginx/shipping-video-cloud.conf').read_text()
    with pytest.raises(ValueError):
        routing.render(config('cloud') + rule, content, 'cloud', 'shipping-video')


def test_inspected_office_photo_limit_is_preserved_but_drift_is_rejected():
    content = (DEPLOY / 'nginx/shipping-video-office.conf').read_text()
    existing = routing.OFFICE_PHOTO_RULE
    result = routing.render(config('office') + existing, content, 'office', 'shipping-video')
    assert result.endswith(existing)
    assert routing.render(result, content, 'office', 'shipping-video') == result
    for changed in [existing.replace('8002', '8001'), existing.replace('21m', '101m'), existing + existing]:
        with pytest.raises(ValueError):
            routing.render(config('office') + changed, content, 'office', 'shipping-video')
