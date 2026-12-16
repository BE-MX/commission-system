import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from openpyxl import load_workbook

from scripts.public_catalog import cli, lookup, rules as r

FIX = Path(__file__).parent / "fixtures" / "public_catalog"
SAMPLES = r.decode((FIX / "samples.json").read_bytes())
NOW = r.parse("2026-12-18T07:00:00Z")
INPUTS = [
    ("search", {"keyword": "genius weft 18 #1b"}),
    ("link", {"sku": "5526"}),
    ("search", {"keyword": "genius weft 22 #2b"}),
    ("link", {"sku": "NO-SUCH-SKU"}),
    ("link", {"sku": "5602"}),
    ("price", {"sku": "5526"}),
    ("link", {"sku": "5526"}),
] + [("search", {"keyword": "5526"})] * 3


class Samples(unittest.TestCase):
    def sample(self, n):
        case = SAMPLES[f"S{n}"]
        raw = (FIX / "catalog.json").read_bytes()
        if n == 10:
            raw = r.encode(dict(r.decode(raw), catalog_status="WITHDRAWN", items=[]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / cli.FILE
            path.write_bytes(raw)
            if n <= 10:
                op, args = INPUTS[n-1]
                result = lookup.lookup(path, r.digest(raw), op, at=r.parse(case["at"]), **args)
                self.assertTrue(result["request_id"])
                result["request_id"] = "<client-generated>"
                self.assertEqual(result, case["expected"])
            elif case["status"] == "参数错误":
                with self.assertRaises(ValueError):
                    lookup.lookup(path, r.digest(raw), "search", at=NOW, **case["args"])
            else:
                result = lookup.lookup(path, r.digest(raw), "search", at=r.parse(SAMPLES["S1"]["at"]), **case["args"])
                self.assertEqual(result["status"], case["status"])
                data = result["data"] or {}
                self.assertFalse(data.keys() - {"items", "candidates"})
                self.assertEqual([i["sku"] for i in data.get("items", data.get("candidates", []))], case["ids"])
                if n == 28:
                    self.assertEqual(data["items"][0]["match_type"], "EXACT")

    def test_bad_parameters_before_read(self):
        for args in [dict(limit=0), dict(limit=True), dict(limit=1.5), dict(category=""),
                     dict(keyword="a"), dict(keyword="x"*81), dict(keyword="a?"), dict(keyword="a%"), dict(extra=1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                lookup.lookup("missing", "", "search", **{"keyword": "ok", **args})


for number in range(1, 34):
    setattr(Samples, f"test_S{number:02}", lambda self, n=number: self.sample(n))


class Catalog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sheet = self.root / "approved.xlsx"
        self.out = self.root / "controlled"
        self.file = self.out / cli.FILE
        self.log = self.out / cli.LOG
        self.edit()
        self.now = NOW

    def edit(self, **changes):
        book = load_workbook(FIX / "fictional.xlsx")
        for key, value in changes.items():
            book.active[key].value = value
        book.save(self.sheet)

    def call(self, command="build", *args, ok=True, folder=None):
        argv = [command]
        if command in ("check", "build"):
            argv.append(str(self.sheet))
        if command != "check":
            argv.extend(["--dir", str(folder or self.out)])
        if command in ("build", "withdraw"):
            argv.extend(["--by", "Example"])
        buf = io.StringIO()
        with (patch.object(r, "clock", return_value=self.now), redirect_stdout(buf), redirect_stderr(buf),
              patch.dict(os.environ, {}, clear=True), patch("socket.socket", side_effect=AssertionError("network"))):
            code = cli.main(argv + list(args or (["--new"] if command == "build" else [])))
        self.assertEqual(code, 0 if ok else 1, buf.getvalue())
        return buf.getvalue()

    def doc(self):
        return r.decode(self.file.read_bytes())

    def query(self, sku):
        result = lookup.lookup(self.file, (self.out / cli.HASH).read_text().strip(), "link", sku=sku, at=self.now)
        result.pop("request_id")
        return r.encode(result)

    def test_offline_deterministic_allowlist(self):
        self.call("check")
        self.call()
        self.call("verify")
        Draft202012Validator.check_schema(r.SCHEMA)
        Draft202012Validator(r.SCHEMA).validate(self.doc())
        self.assertEqual(self.doc()["source_updated_at"], "2026-12-16T14:53:00Z")
        self.assertEqual(self.doc()["items"][0]["public_attributes"]["weft_width"], "24 inch")
        self.assertEqual(self.doc()["items"][2]["public_attributes"]["tape_size"], "4 x 0.8 cm")
        self.assertTrue(cli.latest(self.out)["pilot_ready"])
        self.assertEqual(cli.latest(self.out)["approval_sheet_sha256"], r.digest(self.sheet.read_bytes()))
        self.edit(S7="成本", S8="private123", Q8="private123")
        book = load_workbook(self.sheet)
        book["材质说法"]["A1"] = "private123"
        book.active.move_range("C7:C13", cols=17)
        book.save(self.sheet)
        other = self.root / "repeat"
        self.call(folder=other)
        self.assertEqual(self.file.read_bytes(), (other / cli.FILE).read_bytes())
        result = lookup.lookup(self.file, r.digest(self.file.read_bytes()), "search", keyword="EX-1", at=NOW)
        self.assertEqual(result["status"], "OK")
        for value in (self.doc(), result):
            self.assertNotRegex(json.dumps(value), r'private123|"(product_id|price|cost|stock|supplier|customer)"|SDD|\bB\d+\b')
        self.assertTrue(all(i["claims_approved"] == [] for i in self.doc()["items"]))

    def test_check_separates_pending(self):
        for changes in [dict(C4=None, P8="批准"), dict(C4="其他"), dict(C5=None), dict(C5=0), dict(G4=None),
                        dict(J4=None), dict(G4="2026-12-19"), dict(J4="2026-12-17"),
                        dict(G4=None, J4=None, C4=None, C5=None)]:
            with self.subTest(changes=changes):
                self.edit(**changes)
                self.assertIn("尚未审批，不能生成", self.call("check"))
                self.assertIn("审批可用数 0", self.call(ok=False))
                self.assertFalse(self.file.exists())
        self.edit(C4=None, C8="B12", N9="2026-12-19", L10=None)
        text = self.call("check", ok=False)
        for part in ("第8行", "第9行", "第10行", "尚未审批"):
            self.assertIn(part, text)

    def test_sheet_rejections(self):
        for key, bad in dict(B8=["EX-2", None, "abc@", "12345678901"], C8=[None, "SDD", "abc B2", "幅度",
                            "100%", "30％", "<b>", "a\nb", "https://example.org", "12345678901"],
                            D8=["Wig"], E8=["B1"], F8=[17], G8=[None, "!"], H8=[0, 501], I8=["pair"],
                            J8=["SDD", "45%", "3x4", "3 × 4 cm"], J10=["4 x 1 cm"], J11=["12 cm"],
                            K8=["123456", None], M8=[None, "maybe"], N8=[None, "2026-12-19"],
                            G5=[None, "bad"], P8=["yes"], Q7=[None]).items():
            for val in bad:
                with self.subTest(key=key, value=val):
                    self.edit(**{key: val})
                    self.call(ok=False)
        self.assertFalse(self.file.exists())

    def test_link_checks(self):
        for host in ["http://www.alibaba.com", "https://notalibaba.com", "https://alibaba.com.evil.com",
                     "https://evil.com?u=.alibaba.com", "https://www.alibaba.com@evil.com",
                     "https://user@alibaba.com", "https://alibaba.com:8443"]:
            with self.subTest(host=host):
                self.edit(L8=host + "/1600000000001")
                self.call(ok=False)
        url = "https://alibaba.com/item_1600000000002.html"
        self.edit(K8="1600000000002", L8=url + "?other")
        self.assertIn("冲突", self.call(ok=False))
        both = url + "?ref=1600000000001"
        self.edit(L8=both, L9=both)
        self.assertIn("冲突", self.call(ok=False))
        self.edit(K8="1600000000002", L8=url, M10="没有上架")
        self.call()
        self.assertIsNone(self.doc()["items"][2]["alibaba_card"])

    def test_decisions_and_privacy(self):
        self.edit(C4="按单行决定")
        self.assertIn("没有已批准的商品", self.call(ok=False))
        self.edit(C4="按单行决定", P8="批准", P9="批准", P10="不批准")
        self.assertIn("审批可用数 2", self.call())
        self.assertEqual(len(self.doc()["items"]), 2)
        self.edit(P8="不批准")
        self.assertIn("审批可用数 3", self.call())
        self.assertFalse(cli.latest(self.out)["pilot_ready"])
        self.call("withdraw", "--sku", "EX-2")
        self.assertEqual(self.query("EX-1"), self.query("EX-2"))
        self.assertEqual(self.query("EX-2"), self.query("absent"))
        self.assertEqual(self.query("EX-5"), self.query("EX-6"))
        self.assertIn(b"LINK_NOT_AVAILABLE", self.query("EX-5"))

    def test_clock_and_expiry(self):
        self.now = datetime.fromisoformat("2026-12-18T07:59:59-08:00")
        self.edit(J4="2026-12-18")
        self.assertIn("审批可用数 4", self.call())
        self.assertEqual(self.doc()["valid_until"], "2026-12-18T16:00:00Z")
        self.assertEqual(self.doc()["items"][0]["alibaba_card"]["valid_until"], self.doc()["valid_until"])
        self.now += timedelta(seconds=1)
        self.assertIn(b"EXPIRED", self.query("EX-1"))
        self.assertIn("批准已到期", self.call("build", "--reuse", ok=False))
        self.edit(C4="按单行决定", P11="批准")
        self.assertIn("已满 7 天", self.call())
        self.assertEqual(self.doc()["catalog_version"], "2026-12-19.1")
        self.assertIsNone(self.doc()["items"][0]["alibaba_card"])
        self.assertFalse(cli.latest(self.out)["pilot_ready"])

    def test_reuse_and_withdraw(self):
        self.edit(P8="不批准")
        self.call()
        first = cli.latest(self.out)
        self.assertEqual(len(first["sheet_skus"]), 6)
        self.assertEqual(first["minimum_usable"], 4)
        for change in [dict(C9="Standard Butterfly Wefts"), dict(H9=21), dict(K9="1600000000092"),
                       dict(L9="https://alibaba.com/x_1600000000002.html"), dict(B14="NEW"),
                       dict(B9="EX-1"), dict(G5="2026-12-16 22:54")]:
            with self.subTest(change=change):
                self.edit(**change)
                self.call("build", "--reuse", ok=False)
        self.edit(B9=None)
        self.assertIn("withdraw", self.call("build", "--reuse", ok=False))
        self.edit(C4=None, C5=None, G4=None, J4=None, M9="否", N10="2026-12-17")
        self.now += timedelta(hours=1)
        self.assertIn("EX-1", self.call("build", "--reuse"))
        second = cli.latest(self.out)
        self.assertEqual(second["approval_version"], first["catalog_version"])
        self.assertNotEqual(second["items"]["EX-2"]["output"], first["items"]["EX-2"]["output"])
        self.assertEqual(second["items"]["EX-3"], first["items"]["EX-3"])
        before = self.doc()
        self.call("withdraw", "--sku", "EX-3")
        self.call("verify")
        self.assertEqual(self.doc()["valid_until"], before["valid_until"])
        self.assertEqual(cli.latest(self.out)["items"], {k:v for k,v in second["items"].items() if k != "EX-3"})
        self.assertIn("EX-3", self.call("build", "--reuse"))
        self.call("withdraw", "--all")
        self.call("verify")
        self.assertEqual(cli.latest(self.out)["items"], {})
        self.assertIn("重签", self.call("build", "--reuse", ok=False))
        self.edit(C4="按单行决定", P8="批准")
        self.call()
        self.call("withdraw", "--sku", "EX-1")
        self.assertEqual(self.doc()["catalog_status"], "WITHDRAWN")
        self.assertEqual(self.doc()["items"], [])
        self.assertEqual(cli.latest(self.out)["items"], {})
        self.assertEqual(self.doc()["source_updated_at"], before["source_updated_at"])

    def test_tamper_invalid_and_old(self):
        self.call()
        old = self.file.read_bytes()
        self.file.write_bytes(old.replace(b"EX-1", b"EX-Z"))
        self.call("verify", ok=False)
        self.assertIn(b"CATALOG_INVALID", self.query("EX-1"))
        invalid = r.encode(dict(self.doc(), price=9))
        self.file.write_bytes(invalid)
        result = lookup.lookup(self.file, r.digest(invalid), "link", sku="EX-1", at=NOW)
        self.assertIsNone(result["catalog_version"])
        self.assertEqual(result["reason_code"], "CATALOG_INVALID")
        self.file.write_bytes(old)
        self.call("withdraw", "--sku", "EX-1")
        current = self.file.read_bytes()
        self.file.write_bytes(old)
        (self.out / cli.HASH).write_text(r.digest(old))
        self.call("verify", ok=False)
        self.file.write_bytes(current)
        (self.out / cli.HASH).write_text(r.digest(current))
        self.call("verify")
        valid = self.log.read_bytes()
        rec = cli.latest(self.out)
        rec["items"]["EX-2"]["output"] = "a"*64
        for data in [valid + b"{", valid + b"{}\n", valid + r.encode(rec),
                     valid.splitlines(keepends=True)[0] + r.encode(rec),
                     valid + r.encode(dict(rec, previous_version=None, catalog_version="2026-12-18.3"))]:
            self.log.write_bytes(data)
            self.call("verify", ok=False)
        self.log.unlink()
        self.call("verify", ok=False)

    def test_independent_item_digest_and_chain(self):
        self.call()
        first = cli.latest(self.out)
        raw = self.log.read_bytes()
        first["items"]["EX-1"]["output"] = "0"*64
        self.log.write_bytes(r.encode(first))
        self.assertIn("摘要", self.call("verify", ok=False))
        self.log.write_bytes(raw)
        self.call("build", "--reuse")
        reuse = cli.latest(self.out)
        for field, value in [("minimum_usable", 1), ("sheet_skus", ["EX-1"]), ("previous_version", None),
                             ("catalog_version", first["catalog_version"]), ("approval_version", "bad")]:
            with self.subTest(field=field):
                self.log.write_bytes(raw + r.encode(dict(reuse, **{field: value})))
                self.assertIn("第2行无效", self.call("verify", ok=False))

    def test_reader_without_packages(self):
        code = """
from scripts.public_catalog import lookup, rules
from pathlib import Path
import sys
p = Path(sys.argv[1])
print(lookup.lookup(p, rules.digest(p.read_bytes()), 'search',
                    keyword='18in 20g', at=rules.parse('2026-12-19T00:00:00Z'))['status'])
"""
        result = subprocess.check_output([sys.executable, "-S", "-c", code, str(FIX / "catalog.json")],
                                         cwd=Path(__file__).resolve().parents[2])
        self.assertEqual(result.strip(), b"OK")

    def test_reuse_after_expiry_and_last_withdrawal(self):
        self.call("build", "--reuse", ok=False)
        self.edit(C4="按单行决定", P8="批准")
        self.call()
        before = self.doc()
        self.now += timedelta(days=8)
        self.edit(C4=None, C5=None, G4=None, J4=None, N8="2026-12-26")
        self.call("build", "--reuse")
        self.assertGreater(self.doc()["valid_until"], before["valid_until"])
        self.assertEqual(cli.latest(self.out)["approval_valid_until"], "2027-01-17")
        self.call("withdraw", "--sku", "EX-1")
        self.assertIn("没有已批准的商品", self.call("build", "--reuse", ok=False))
        self.assertEqual(cli.latest(self.out)["sheet_skus"], [f"EX-{i}" for i in range(1, 7)])

    def test_contract_alerts(self):
        self.edit(C8="=A8", Q9="https://example.org", J10="8 × 1.5 cm")
        text = self.call("check", ok=False)
        self.assertIn("第8行", text)
        self.assertIn("第9行", text)
        self.edit(J10="8 × 1.5 cm", J8="32.5 inch")
        self.call()
        self.assertEqual(self.doc()["items"][2]["public_attributes"]["tape_size"], "8 x 1.5 cm")
        self.assertEqual(self.doc()["items"][0]["public_attributes"]["weft_width"], "32.5 inch")

    def test_size_limit_and_reordered_input(self):
        book = load_workbook(self.sheet)
        sheet = book.active
        for n in range(7, 101):
            sheet.append([n, f"EX-{n}", "Nano Tip", "Nano Tip", "Ultra", 24, "#1", 1, "strand（根）"])
        book.save(self.sheet)
        self.call()
        ids = [i["sku"] for i in self.doc()["items"]]
        self.assertEqual(len(ids), 100)
        self.assertEqual(ids, sorted(ids))
        before = self.log.read_bytes()
        sheet.append([101, "EX-101", "Nano Tip", "Nano Tip", "Ultra", 24, "#1", 1, "strand（根）"])
        book.save(self.sheet)
        self.assertIn("超过 100", self.call(ok=False))
        self.assertEqual(self.log.read_bytes(), before)

    def test_exact_and_category_precedence(self):
        self.edit(B8="Tip")
        self.call()
        sha = r.digest(self.file.read_bytes())
        result = lookup.lookup(self.file, sha, "search", at=NOW, keyword="tip")
        self.assertEqual(result["data"]["items"][0]["match_type"], "EXACT")
        result = lookup.lookup(self.file, sha, "search", at=NOW, keyword="tip", category="K_TIP")
        self.assertEqual(result["data"]["items"][0]["sku"], "EX-4")
        for word in ("SDD", "B12", "standard 20"):
            result = lookup.lookup(self.file, sha, "search", at=NOW, keyword=word)
            self.assertEqual(result["status"], "NOT_FOUND")
