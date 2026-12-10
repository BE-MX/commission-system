import ast
from copy import deepcopy
import unittest

from scripts.check_shared_locks import SourceCheck, validate_debt, validate_runtime_debt


class SharedLockSourceTests(unittest.TestCase):
    def scan(self, source):
        return SourceCheck("backend/app/probe.py", ast.parse(source)).run()

    def test_new_function_without_a_test_cannot_hide_lock_and_http(self):
        findings = self.scan("""
import httpx as wire
from app.portal.authority import lock_authority
def danger(db):
    lock_authority(db, force=True)
    wire.get("https://fixture.invalid")
""")
        self.assertEqual(len(findings), 1)
        self.assertIn(":danger:remote:", findings[0][0])

    def test_new_native_lock_and_aliased_pillow(self):
        self.assertEqual(len(self.scan("""
import threading
from PIL.Image import new as bitmap
begin = threading.Lock()
def danger():
    with begin:
        bitmap("RGB", (16,16))
""")), 1)
        self.assertEqual(len(self.scan("""
from sqlalchemy import text
import httpx
def danger(db):
    db.execute(text("select code from items for update"))
    httpx.get("https://fixture.invalid")
""")), 1)

    def test_indexed_lock_from_list_comprehension(self):
        findings = self.scan("""
from threading import Lock as make_lock
from PIL.Image import new as bitmap
locks = [make_lock() for _ in range(16)]
def context(index):
    with locks[index]:
        bitmap("RGB", (16, 16))
    bitmap("RGB", (16, 16))
def explicit(index):
    locks[index].acquire()
    bitmap("RGB", (32, 32))
    locks[index].release()
    bitmap("RGB", (32, 32))
""")
        self.assertEqual([key.split(":")[1:3] for key, _ in findings],
                         [["context", "image"], ["explicit", "image"]])

    def test_http_outside_transaction_is_allowed(self):
        self.assertEqual(self.scan("""
from sqlalchemy import text
import httpx
def safe(db):
    httpx.get("https://fixture.invalid")
    db.execute(text("UPDATE items SET v = 4"))
    db.commit()
    httpx.get("https://fixture.invalid")
"""), [])

    def test_debt_does_not_grow_and_can_be_narrowed(self):
        rule = {"runtime": ["foo:send"], "reason": "持锁发送"}
        original = {"entry": {**rule, "kinds": ["remote", "image"], "static": {"call": 2}}}
        narrow = {"entry": {**rule, "kinds": ["remote"], "static": {"call": 1}}}
        widened = {"entry": {**rule, "kinds": ["remote"], "static": {"call": 3}}}
        self.assertFalse(validate_debt({}, original))
        self.assertFalse(validate_debt(narrow, original))
        self.assertTrue(validate_debt(widened, original))
        self.assertTrue(validate_debt({**original, "new": narrow["entry"]}, original))

    def test_duration_debt_ceiling_can_only_decrease(self):
        rule = {"runtime": ["foo:seed"], "kinds": ["duration"], "static": {"call": 1}, "reason": "持锁初始化权限"}
        original = {"entry": {**rule, "max_simulated_ms": 1000}}
        self.assertFalse(validate_debt({"entry": {**rule, "max_simulated_ms": 900}}, original))
        self.assertTrue(validate_debt({"entry": {**rule, "max_simulated_ms": 1100}}, original))
        self.assertTrue(validate_debt({"entry": rule}, original))

    def test_debt_reason_requires_readable_utf8_chinese(self):
        self.assertFalse(validate_debt({"entry": {"reason": "持锁调用 HTTP 接口"}}, None))
        for reason in ("????????? HTTP", "持锁???发送", "持锁\ufffd发送", ""):
            with self.subTest(reason=reason):
                errors = validate_debt({"entry": {"reason": reason}}, None)
                self.assertEqual(len(errors), 1)
                self.assertIn("shared_lock_debt.json: entry.reason", errors[0])


class RuntimeDebtTests(unittest.TestCase):
    def test_enforces_specific_baseline_and_limits(self):
        nodeid = "tests/test_fixture.py::test_existing"
        duration = "duration|ark_example|exclusive|example:lock+2"
        image = "image|ark_example|exclusive|example:lock+2|example:render+3|PIL.Image.open"
        previous = {nodeid: {"scope": "test_fixture", "reason": "现有夹具持锁",
                             "calls": {duration: {"hits": 2, "max_ms": 8000}, image: {"hits": 1}}}}
        narrower = deepcopy(previous)
        narrower[nodeid]["calls"].pop(image)
        narrower[nodeid]["calls"][duration] = {"hits": 1, "max_ms": 7000}
        self.assertEqual(validate_runtime_debt(narrower, previous), [])
        self.assertEqual(validate_runtime_debt({}, previous), [])

        for field in ("hits", "max_ms"):
            widened = deepcopy(previous)
            widened[nodeid]["calls"][duration][field] += 1
            self.assertTrue(validate_runtime_debt(widened, previous))
        for old_call, new_call in ((duration, duration.replace("+2", "+3")),
                                   (image, image.replace("PIL.Image.open", "PIL.Image.save"))):
            widened = deepcopy(previous)
            widened[nodeid]["calls"][new_call] = widened[nodeid]["calls"][old_call]
            self.assertIn("only shrink", validate_runtime_debt(widened, previous)[0])
        wildcard = deepcopy(previous)
        wildcard[nodeid]["calls"][image.replace("example:render+3", "*")] = {"hits": 1}
        self.assertIn("invalid call", validate_runtime_debt(wildcard, previous)[0])
        self.assertTrue(validate_runtime_debt({nodeid + "_new": previous[nodeid]}, previous))
