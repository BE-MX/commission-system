"""Isolated protocol tests. No network, credentials, printer or Ark database required."""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import relay


PDF = base64.b64encode(b"%PDF-1.6\nrelay-test").decode("ascii")


class Source:
    origin = "https://source.test"

    def verify_station(self):
        return None

    def __init__(self):
        self.calls = []
        self.channels = [{"code": "QR1", "paused": False, "builtin": False}]
        self.ticket = {"job": {"id": 17, "receipt": "a" * 64, "pdf": PDF}}
        self.error = None

    def post(self, action, payload):
        self.calls.append((action, payload))
        if action == "channels":
            return {"channels": self.channels}
        if action == "heartbeat":
            return {}
        if action == "claim":
            return self.ticket
        if action == "finish":
            if self.error:
                raise self.error
            return {}
        raise AssertionError(action)


class Target:
    origin = "https://center.test"

    def __init__(self):
        self.calls = []
        self.ready = {"channel": "TEST", "paused": False, "ready": True}
        self.result = {"id": 211, "channel": "TEST", "status": "pending"}
        self.error = None

    def post(self, action, payload):
        self.calls.append((action, payload))
        if action == "source":
            return self.ready
        if action in ("submit", "result"):
            if self.error:
                raise self.error
            return {"reference": payload["reference"], **self.result}
        raise AssertionError(action)


class Workflow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "pending.json"
        self.source = Source()
        self.target = Target()

    def worker(self, instance="mac-test"):
        return relay.Relay(self.source, self.target, self.path, instance, "QR1", "TEST")

    def test_preflight_only_reads_two_channels(self):
        self.worker().preflight()
        self.assertEqual(self.source.calls, [("channels", {})])
        self.assertEqual(self.target.calls, [("source", {})])
        self.assertFalse(self.path.exists())

    def test_rejects_mismatched_key_paused_or_offline_before_claim(self):
        for change in ({"channel": "OTHER"}, {"ready": False}, {"paused": True}, {"ready": 1}):
            self.target = Target()
            self.target.ready.update(change)
            with self.assertRaises(relay.Problem):
                self.worker().tick()
        for rows in [[], self.source.channels * 2, [{"code": "OTHER", "paused": False, "builtin": False}],
                     [{"code": "QR1", "paused": True, "builtin": False}]]:
            self.source.channels = rows
            with self.assertRaises(relay.Problem):
                self.worker().tick()
        self.assertEqual({a for a, _ in self.source.calls}, {"channels"})

    def test_empty_queue(self):
        self.source.ticket = {"job": None}
        self.assertEqual(self.worker().tick(), "idle")
        self.assertFalse(self.path.exists())
        self.assertEqual([a for a, _ in self.target.calls], ["source"])

    def test_restarts_poll_original_reference_and_only_sent_is_success(self):
        self.assertEqual(self.worker().tick(), "pending")
        ref = self.target.calls[-1][1]["reference"]
        self.assertRegex(ref, "^[a-f0-9]{32}$")
        self.assertEqual(self.target.calls[-1], ("submit", {"reference": ref, "pdf": PDF}))
        self.assertNotIn(PDF, self.path.read_text())
        self.target.result["status"] = "printing"
        self.assertEqual(self.worker().tick(), "printing")
        self.assertEqual([a for a, _ in self.source.calls], ["channels", "heartbeat", "claim"])
        self.target.result["status"] = "sent"
        self.assertEqual(self.worker().tick(), "sent")
        digest = hashlib.sha256(base64.b64decode(PDF)).hexdigest()
        self.assertEqual(self.target.calls[2:], [("result", {"reference": ref, "sha256": digest})] * 2)
        claim = self.source.calls[2][1]
        self.assertEqual(claim["role"], "QR1")
        self.assertRegex(claim["device_id"], "^[a-f0-9]{32}$")
        self.assertEqual(self.source.calls[-1], ("finish", dict(claim, id=17, receipt="a"*64, sent=True, message="")))
        audit = json.loads((self.path.parent / "history.jsonl").read_text())
        self.assertEqual((audit["center_id"], audit["source_id"], audit["reference"]), (211, 17, ref))
        self.assertNotIn("receipt", audit)
        self.assertNotIn("pdf", audit)
        self.assertFalse(self.path.exists())

    def test_reference_stable_across_new_receipt_and_different_for_other_instance(self):
        self.target.result["status"] = "sent"
        refs = []
        for name, receipt in (("x", "a"), ("x", "b"), ("y", "b")):
            self.source.ticket["job"]["receipt"] = receipt * 64
            self.worker(name).tick()
            refs.append(self.target.calls[-1][1]["reference"])
        self.assertEqual(refs[0], refs[1])
        self.assertNotEqual(refs[0], refs[2])

    def test_failed_and_cancelled_are_negative_receipts(self):
        for status in ("failed", "cancelled"):
            self.target.result["status"] = status
            self.assertEqual(self.worker().tick(), "failed")
            self.assertIs(self.source.calls[-1][1]["sent"], False)

    def test_lost_submit_and_finish_never_resend_pdf(self):
        self.target.error = relay.Problem("timeout")
        with self.assertRaises(relay.Problem):
            self.worker().tick()
        self.target.error = None
        self.target.result["status"] = "sent"
        self.source.error = relay.ApiError("finish", 503)
        with self.assertRaises(relay.ApiError):
            self.worker().tick()
        self.source.error = None
        self.assertEqual(self.worker().tick(), "sent")
        self.assertEqual([a for a, _ in self.target.calls], ["source", "submit", "result"])
        self.assertEqual(self.source.calls[-1], self.source.calls[-2])

    def test_definite_submission_rejection_never_looks_up_an_old_pdf(self):
        for code in (401, 403, 409, 413, 422, 429):
            self.target = Target()
            self.target.error = relay.ApiError("submit", code)
            with self.assertRaisesRegex(relay.Problem, "拒收"):
                self.worker().tick()
            self.assertIs(self.source.calls[-1][1]["sent"], False)
            self.assertEqual([a for a, _ in self.target.calls], ["source", "submit"])
            self.path.unlink()

    def test_digest_mismatch_after_timeout_is_not_a_success(self):
        self.target.error = relay.Problem("timeout")
        with self.assertRaises(relay.Problem):
            self.worker().tick()
        self.target.error = relay.ApiError("result", 409)
        with self.assertRaisesRegex(relay.Problem, "文件不一致"):
            self.worker().tick()
        self.assertIs(self.source.calls[-1][1]["sent"], False)
        self.assertEqual(self.target.calls[-1][1]["sha256"], hashlib.sha256(base64.b64decode(PDF)).hexdigest())
        self.assertIn("review", json.loads(self.path.read_text()))

    def test_inconsistent_result_never_acknowledged(self):
        self.worker().tick()
        for change in ({"channel": "NEXT"}, {"id": 212}, {"reference": "b"*32}, {"status": "ok"}):
            self.target.result = {"id": 211, "channel": "TEST", "status": "sent", **change}
            with self.assertRaises(relay.Problem):
                self.worker().tick()
        self.assertNotIn("finish", [a for a, _ in self.source.calls])
        self.assertTrue(self.path.exists())
        with self.assertRaises(relay.Problem):
            self.worker("another").tick()

    def test_no_submission_after_slow_claim(self):
        with patch.object(relay.time, "time", side_effect=[1000, 1030]):
            with self.assertRaisesRegex(relay.Problem, "耗时过长"):
                self.worker().tick()
        self.assertEqual(self.target.calls, [("source", {})])
        self.assertIs(self.source.calls[-1][1]["sent"], False)

    def test_unknown_timeout_and_conflicted_finish_preserve_evidence(self):
        with patch.object(relay.time, "time", return_value=1000):
            self.worker().tick()
        self.source.error = relay.ApiError("finish", 409)
        with patch.object(relay.time, "time", return_value=1570):
            with self.assertRaisesRegex(relay.Problem, "冲突"):
                self.worker().tick()
        self.assertIs(self.source.calls[-1][1]["sent"], False)
        self.assertEqual(json.loads(self.path.read_text())["center_id"], 211)
        with self.assertRaisesRegex(relay.Problem, "人工核对"):
            self.worker().tick()
        self.assertEqual([a for a, _ in self.target.calls], ["source", "submit", "result"])

    def test_last_poll_at_deadline_can_still_confirm_success(self):
        with patch.object(relay.time, "time", return_value=1000):
            self.worker().tick()
        self.target.result["status"] = "sent"
        with patch.object(relay.time, "time", return_value=1570):
            self.assertEqual(self.worker().tick(), "sent")
        self.assertIs(self.source.calls[-1][1]["sent"], True)

    def test_unreachable_center_at_deadline_stops_with_evidence(self):
        with patch.object(relay.time, "time", return_value=1000):
            self.worker().tick()
        self.target.error = relay.Problem("timeout")
        with patch.object(relay.time, "time", return_value=1570):
            with self.assertRaisesRegex(relay.Problem, "未确认"):
                self.worker().tick()
        self.assertIs(self.source.calls[-1][1]["sent"], False)
        self.assertIn("review", json.loads(self.path.read_text()))

    def test_invalid_source_contract_halts_without_claim_loop(self):
        for response in ({}, {"job": {"id": 1}}, {"job": {"id": 1, "receipt": "c"*64, "pdf": "not base64"}}):
            self.source = Source()
            self.source.ticket = response
            for _ in range(2):
                with self.assertRaises(relay.Problem):
                    self.worker().tick()
            self.assertEqual([a for a, _ in self.source.calls].count("claim"), 1)
            self.path.unlink()
        self.assertEqual({a for a, _ in self.target.calls}, {"source"})

    def test_lost_claim_stops_before_another_claim(self):
        with patch.object(self.source, "post", side_effect=[
            {"channels": self.source.channels}, {}, relay.Problem("transport")
        ]) as post:
            with self.assertRaisesRegex(relay.Problem, "领取结果未知"):
                self.worker().tick()
            with self.assertRaisesRegex(relay.Problem, "人工核对"):
                self.worker().tick()
            self.assertEqual(post.call_count, 3)
        self.assertEqual(self.target.calls, [("source", {})])


class Wire(unittest.TestCase):
    @patch("relay.http.client.HTTPSConnection")
    def test_health_requires_expected_test_station_without_sending_secrets(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        source = relay.Endpoint("https://source.test", "example")
        response.status = 200
        response.read.return_value = b'{"environment":"production"}'
        with self.assertRaises(relay.Problem):
            source.verify_station()
        connection.return_value.request.assert_called_once_with("GET", "/test-health")
        response.read.return_value = b'{"environment":"warehouse-test"}'
        source.verify_station()

    @patch("relay.Endpoint")
    def test_example_configuration_requires_separate_submit_credential(self, endpoint):
        endpoint.side_effect = [Source(), Target()]
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            path = directory / "config.json"
            path.write_bytes(Path(__file__).with_name("config.example.json").read_bytes())
            source_key = directory / "QR1.key"
            target_key = directory / "center-submit.key"
            source_key.write_text("a" * 64)
            target_key.write_text("b" * 64)
            for item in (path, source_key, target_key):
                item.chmod(0o600)
            with self.assertRaisesRegex(relay.Problem, "提交密钥"):
                relay.configure(path)
            endpoint.assert_not_called()
            target_key.write_text("src_" + "b" * 64)
            source_key.write_text("src_" + "c" * 64)
            with self.assertRaisesRegex(relay.Problem, "提交密钥"):
                relay.configure(path)
            source_key.write_text("Xy_-" * 10)
            relay.configure(path)
            self.assertEqual(endpoint.call_args_list[0].args[2], directory / "Ark-Test-CA.cer")
            self.assertEqual(endpoint.call_args_list[1].args[0], "https://lan.leshine.cloud")
            self.assertFalse((directory / "pending.json").exists())

    def test_only_https_origin(self):
        for url in ("http://localhost", "https://name:pass@test", "https://test/api",
                    "https://test:0", "https://test?k=1", "https://test#oops"):
            with self.assertRaises(relay.Problem):
                relay.origin_url(url)
        self.assertEqual(relay.origin_url("https://example.test:18443/"), "https://example.test:18443")

    @patch("relay.ssl.create_default_context")
    @patch("relay.http.client.HTTPSConnection")
    def test_no_redirect_or_error_body_in_log(self, connect, _context):
        response = connect.return_value.getresponse.return_value.__enter__.return_value
        response.status = 307
        endpoint = relay.Endpoint("https://center.test", "test-only")
        with self.assertRaises(relay.ApiError) as caught:
            endpoint.post("source", {})
        self.assertNotIn("test-only", str(caught.exception))
        response.read.assert_not_called()
        connect.assert_called_once()
        connect.return_value.request.assert_called_once_with(
            "POST", "/api/print-assistant/source", b"{}",
            {"Authorization": "Bearer test-only", "Content-Type": "application/json"})

    @patch("relay.ssl.create_default_context")
    @patch("relay.ssl.SSLContext")
    def test_custom_ca_only_on_source(self, context, default):
        with tempfile.TemporaryDirectory() as folder:
            ca = Path(folder) / "source.cer"
            ca.write_bytes(b"fake-der")
            source = relay.Endpoint("https://source.test", "test-only", ca)
            target = relay.Endpoint("https://center.test", "other-test")
            source.context.load_verify_locations.assert_called_once_with(cadata=b"fake-der")
            self.assertIs(target.context, default.return_value)
            default.return_value.load_verify_locations.assert_not_called()
            context.assert_called_once_with(relay.ssl.PROTOCOL_TLS_CLIENT)


if __name__ == "__main__":
    unittest.main()
