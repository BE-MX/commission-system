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
from zipfile import ZipFile

from jsonschema import Draft202012Validator
from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, to_excel
from openpyxl.worksheet.hyperlink import Hyperlink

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
        for changes in [dict(C4=None, P8="批准"), dict(C4="其他"), dict(G4=None),
                        dict(J4=None), dict(G4="2026-12-19"), dict(J4="2026-12-17"),
                        dict(G4=None, J4=None, C4=None)]:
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
        self.edit(K8="1600000000002", L8=url, K10=None, L10=None, M10="没有上架", N10=None)
        self.call()
        self.assertIsNone(self.doc()["items"][2]["alibaba_card"])

    def test_single_approved_item(self):
        self.edit(C4="按单行决定", P8="批准")
        self.assertEqual(self.call().strip(), "2026-12-18.1 ACTIVE 可用商品数 1")
        self.call("verify")
        self.assertEqual([item["sku"] for item in self.doc()["items"]], ["EX-1"])
        self.assertEqual(r.decode(self.query("EX-1"))["status"], "OK")
        self.assertEqual(r.decode(self.query("EX-2"))["status"], "NOT_FOUND")
        result = lookup.lookup(self.file, cli.latest(self.out)["catalog_sha256"], "search", keyword="EX-1", at=NOW)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["data"]["items"][0]["sku"], "EX-1")

    def test_decisions_and_privacy(self):
        self.edit(C4="按单行决定")
        self.assertIn("没有已批准的商品", self.call(ok=False))
        self.edit(C4="按单行决定", P8="批准", P9="批准", P10="不批准")
        self.assertIn("可用商品数 2", self.call())
        self.assertEqual(len(self.doc()["items"]), 2)
        self.edit(P8="不批准")
        self.assertIn("可用商品数 3", self.call())
        self.call("withdraw", "--sku", "EX-2")
        self.assertEqual(self.query("EX-1"), self.query("EX-2"))
        self.assertEqual(self.query("EX-2"), self.query("absent"))
        self.assertEqual(self.query("EX-5"), self.query("EX-6"))
        self.assertIn(b"LINK_NOT_AVAILABLE", self.query("EX-5"))

    def test_clock_and_expiry(self):
        self.now = datetime.fromisoformat("2026-12-18T07:59:59-08:00")
        self.edit(J4="2026-12-18")
        self.assertIn("可用商品数 4", self.call())
        self.assertEqual(self.doc()["valid_until"], "2026-12-18T16:00:00Z")
        self.assertEqual(self.doc()["items"][0]["alibaba_card"]["valid_until"], self.doc()["valid_until"])
        self.now += timedelta(seconds=1)
        self.assertIn(b"EXPIRED", self.query("EX-1"))
        self.assertIn("批准已到期", self.call("build", "--reuse", ok=False))
        self.edit(C4="按单行决定", P11="批准")
        self.assertIn("已满 7 天", self.call())
        self.assertEqual(self.doc()["catalog_version"], "2026-12-19.1")
        self.assertIsNone(self.doc()["items"][0]["alibaba_card"])

    def test_reuse_and_withdraw(self):
        self.edit(P8="不批准")
        self.call()
        first = cli.latest(self.out)
        self.assertEqual(len(first["sheet_skus"]), 6)
        for change in [dict(C9="Standard Butterfly Wefts"), dict(H9=21), dict(K9="1600000000092"),
                       dict(L9="https://alibaba.com/x_1600000000002.html"), dict(B14="NEW"),
                       dict(B9="EX-1"), dict(G5="2026-12-16 22:54")]:
            with self.subTest(change=change):
                self.edit(**change)
                self.call("build", "--reuse", ok=False)
        self.edit(B9=None)
        self.assertIn("withdraw", self.call("build", "--reuse", ok=False))
        self.edit(C4=None, G4=None, J4=None, M9="否", N10="2026-12-17")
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
        for field, value in [("sheet_skus", ["EX-1"]), ("previous_version", None),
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
        self.edit(C4=None, G4=None, J4=None, N8="2026-12-26")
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

    def test_internal_boundaries(self):
        for text in ("Standard B1发帘", "Standard_B12", "发帘Ｂ１", "Ｂ1", "B１２", "ＳＤＤ"):
            with self.subTest(text=text):
                self.edit(C8=text)
                self.call(ok=False)
                doc = r.decode((FIX / "catalog.json").read_bytes())
                doc["items"][0]["name_en"] = text
                with self.assertRaises(ValueError):
                    r.validate(doc)
        self.edit(C8="AB12 B12A", G8="#1B", G9="#2B")
        self.call()

    def test_listing_checks_when_off(self):
        for changes in [dict(M8="没有上架"), dict(M8="否", N8="2027-01-01"),
                        dict(M8="否", L8="https://example.org/1600000000001"),
                        dict(M8="否", K8="123456"), dict(M8="否", L8=None, K8="bad"),
                        dict(M8="否", K8=None, L8="bad")]:
            with self.subTest(changes=changes):
                self.edit(**changes)
                self.call(ok=False)

    def test_never_approved_link(self):
        self.edit(M8="否")
        self.call()
        self.edit()
        self.assertIn("重签", self.call("build", "--reuse", ok=False))
        self.assertIsNone(self.doc()["items"][0]["alibaba_card"])

    def test_link_approval_persists(self):
        self.edit(N8="2026-12-11")
        self.call()
        self.assertIsNone(self.doc()["items"][0]["alibaba_card"])
        self.edit(M8="否")
        self.call("build", "--reuse")
        self.call("withdraw", "--sku", "EX-2")
        self.edit()
        self.call("build", "--reuse")
        self.assertIsNotNone(self.doc()["items"][0]["alibaba_card"])
        rec = cli.latest(self.out)
        self.assertTrue(rec["items"]["EX-1"]["link_approved"])
        self.assertFalse(rec["items"]["EX-5"]["link_approved"])
        rec["items"]["EX-5"]["link_approved"] = True
        self.log.write_bytes(self.log.read_bytes().rsplit(b"\n", 2)[0] + b"\n" + r.encode(rec))
        self.call("verify", ok=False)

    def test_template_layout(self):
        s = load_workbook(self.sheet).active
        self.assertIn("C4:D4", map(str, s.merged_cells.ranges))
        self.assertIn("\n", s["B7"].value)
        self.assertTrue(s.column_dimensions["R"].hidden)
        self.assertEqual([s[k].data_type for k in ("M5", "O8", "R8")], ["f"]*3)
        self.call()

    def test_visibility(self):
        for change, location in [
                (lambda s: s.merge_cells("P8:P9"), "P8:P9"),
                (lambda s: s.merge_cells("S7:T7"), "S7:T7"),
                (lambda s: setattr(s.row_dimensions[7], "hidden", True), "7"),
                (lambda s: setattr(s.row_dimensions[9], "hidden", True), "9"),
                (lambda s: s.column_dimensions.group("K", "N", hidden=True), "K"),
                (lambda s: setattr(s.column_dimensions["P"], "hidden", True), "P"),
                (lambda s: setattr(s.column_dimensions["H"], "hidden", True), "H"),
                (lambda s: setattr(s, "sheet_state", "veryHidden"), "商品审批"),
                (lambda s: setattr(s["A6"], "value", "整批决定"), "A6"),
                (lambda s: setattr(s["T7"], "value", "决定"), "T7"),
                (lambda s: setattr(s["P8"], "comment", Comment("不批准", "Example")), "P8"),
                (lambda s: setattr(s["L8"], "hyperlink", "https://evil.example/"), "L8"),
                (lambda s: setattr(s["G4"], "comment", Comment("未签", "Example")), "G4")]:
            with self.subTest(location=location):
                book = load_workbook(FIX / "fictional.xlsx")
                book.active["P8"] = "不批准"
                change(book.active)
                book.save(self.sheet)
                self.assertIn(location, self.call(ok=False))

    def rewrite_xml(self, name, old, new):
        with ZipFile(self.sheet) as z:
            parts = {key: z.read(key) for key in z.namelist()}
        self.assertIn(old, parts[name])
        parts[name] = parts[name].replace(old, new)
        with ZipFile(self.sheet, "w") as z:
            for key, value in parts.items():
                z.writestr(key, value)

    def test_ambiguous_sheet(self):
        self.rewrite_xml("xl/workbook.xml", "材质说法".encode(), "商品审批".encode())
        self.call(ok=False)

    def test_formula_and_decision(self):
        for cell, value in [("P8", " 不批准 "), ("P8", '="不批准"'), ("C4", '="全部批准"'),
                            ("K8", "=1+2"), ("C8", '="Standard"'), ("P8", "批准 ")]:
            self.edit(**{cell:value})
            self.call(ok=False)
        self.edit()
        self.call()
        self.edit(P8="不批准")
        self.call("build", "--reuse", ok=False)

    def test_write_barrier(self):
        self.call()
        marker = self.out / ".writing"
        marker.touch()
        for command in [("verify",), ("build", "--new"), ("withdraw", "--all")]:
            with self.subTest(command=command):
                self.assertIn("写入", self.call(*command, ok=False))
        marker.unlink()
        with patch.object(Path, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.call("withdraw", "--all")
        self.assertTrue(marker.exists())
        self.call("verify", ok=False)

    def test_sync_failure(self):
        self.call()
        marker = self.out / ".writing"
        with patch("os.fsync", side_effect=OSError("stage")):
            self.call(ok=False)
        self.assertFalse(marker.exists())
        with patch("os.fsync", side_effect=[None, None, OSError("log")]):
            self.call(ok=False)
        self.assertTrue(marker.exists())
        self.call("verify", ok=False)

    def test_withdrawn_bad_clock(self):
        self.call()
        self.call("withdraw", "--all")
        self.now -= timedelta(seconds=1)
        self.assertIn(b"CLOCK_INVALID", self.query("EX-1"))

    def test_query_edges(self):
        self.edit(G8="#1B-2B", G9="Dark Brown")
        self.call()
        sha = r.digest(self.file.read_bytes())
        for key, sku in [("  EX-1  ", "EX-1"), ("#1B-2B", "EX-1"), ("18in dark brown", "EX-2")]:
            with self.subTest(key=key):
                result = lookup.lookup(self.file, sha, "search", at=NOW, keyword=key)
                self.assertEqual(result["status"], "OK")
                self.assertEqual(result["data"]["items"][0]["sku"], sku)
        with patch.object(Path, "read_bytes", side_effect=AssertionError), self.assertRaises(ValueError):
            lookup.lookup(self.file, sha, "unknown", sku="EX-1")

    def test_future_source(self):
        self.edit(G5="2026-12-18 15:00:01")
        self.call("check", ok=False)
        self.call(ok=False)
        doc = r.decode((FIX / "catalog.json").read_bytes())
        for obj in [doc, *doc["items"]]:
            obj["source_updated_at"] = "2026-12-18T07:00:01Z"
        with self.assertRaises(ValueError):
            r.validate(doc)

    def test_integer_normalization(self):
        self.call()
        self.rewrite_xml("xl/worksheets/sheet1.xml", b"<v>18</v>", b"<v>18.0</v>")
        self.rewrite_xml("xl/worksheets/sheet1.xml", b"<v>20</v>", b"<v>20.0</v>")
        self.call("build", "--reuse")
        self.call()
        attrs = self.doc()["items"][0]["public_attributes"]
        self.assertIs(type(attrs["length_inch"]), int)
        self.assertIs(type(attrs["weight_g"]), int)
        for key in ("F8", "H8"):
            self.edit(**{key:"18"})
            self.call(ok=False)

    def test_extra_approval_value(self):
        book = load_workbook(FIX / "fictional.xlsx")
        book.active.unmerge_cells("A4:B4")
        book.active["B4"] = "按单行决定"
        book.save(self.sheet)
        self.assertIn("B4", self.call(ok=False))

    def test_office_formats(self):
        for fmt in (r"yyyy\-mm\-dd;@", "yyyy/m/d;@", 'yyyy"年"m"月"d"日";@'):
            with self.subTest(fmt=fmt):
                book = load_workbook(FIX / "fictional.xlsx")
                for key in ("G4", "J4", "N8", "N13"):
                    book.active[key].number_format = fmt
                self.assertIsNone(book.active["N13"].value)
                book.active["F8"].number_format = "0_ "
                book.active["H8"] = 2.555
                book.active["H8"].number_format = "0.00_ "
                book.save(self.sheet)
                self.call("check")
                self.call()
                self.call("verify")
                self.assertEqual(self.doc()["items"][0]["public_attributes"]["weight_g"], 2.555)

    def test_serial_dates(self):
        for epoch in (WINDOWS_EPOCH, MAC_EPOCH):
            with self.subTest(epoch=epoch):
                book = load_workbook(FIX / "fictional.xlsx")
                book.epoch = epoch
                today = to_excel(datetime(2026, 12, 18), epoch)
                for key, delta in (("G4", 0), ("J4", 1), ("N8", -6), ("N9", -7)):
                    book.active[key] = today + delta
                    book.active[key].number_format = "General"
                book.save(self.sheet)
                self.assertIn("已满 7 天", self.call())
                self.call("verify")
                self.assertEqual(cli.latest(self.out)["approved_on"], "2026-12-18")
                self.assertEqual(self.doc()["valid_until"], "2026-12-19T16:00:00Z")
                self.assertEqual(self.doc()["items"][0]["alibaba_card"]["verified_at"], "2026-12-11T16:00:00Z")
                self.assertIsNone(self.doc()["items"][1]["alibaba_card"])
                for key, value in (("G4", today+1), ("J4", today-1), ("N8", today+1),
                                   ("G4", True), ("N8", False), ("N8", -20), ("G4", 0), ("J4", 10000000)):
                    old = book.active[key].value
                    book.active[key] = value
                    book.save(self.sheet)
                    self.call(ok=False)
                    book.active[key] = old
                for status in ("否", "没有上架"):
                    book.active["M13"] = status
                    book.active["N13"] = -10
                    book.active["N13"].number_format = "General"
                    book.save(self.sheet)
                    self.assertIn("第13行", self.call(ok=False))

    def test_anchor_links(self):
        book = load_workbook(self.sheet)
        cell = book.active["L8"]
        base = cell.value
        cell.value = base + "#detail"
        for target, location, ok in [(base, "detail", True), (cell.value, None, True),
                                     (base, "other", False), (None, "商品审批!A1", False),
                                     ("https://evil.example/", "detail", False)]:
            with self.subTest(target=target, location=location):
                cell.hyperlink = Hyperlink(ref="L8", target=target, location=location)
                book.save(self.sheet)
                if ok:
                    self.call("check")
                    self.call()
                    self.call("build", "--reuse")
                    self.call("verify")
                    self.assertEqual(r.decode(self.query("EX-1"))["data"]["canonical_url"], cell.value)
                else:
                    self.assertIn("L8", self.call(ok=False))

    def test_second_replace_interrupted(self):
        self.call()
        original_replace = Path.replace
        def fail_hash(path, target):
            if target.name == cli.HASH:
                raise OSError("hash")
            return original_replace(path, target)

        with patch.object(Path, "replace", fail_hash):
            self.call("withdraw", "--all", ok=False)
        self.assertTrue((self.out / ".writing").exists())
        self.assertIn("写入", self.call("verify", ok=False))

    def test_hidden_filter_and_empty_row(self):
        book = load_workbook(self.sheet)
        book.active.auto_filter.ref = "A7:Q13"
        book.active.row_dimensions[14].hidden = True
        book.save(self.sheet)
        self.call()
        book.active.row_dimensions[8].hidden = True
        book.save(self.sheet)
        self.assertIn("第8行", self.call(ok=False))
