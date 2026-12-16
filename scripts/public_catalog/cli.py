"""Run from the repository root with python -m scripts.public_catalog.cli."""
import argparse
import os
import re
import sys
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from jsonschema import Draft202012Validator

from . import rules as r

FILE = "public_catalog.json"
HASH = FILE + ".sha256"
LOG = "approval_records.jsonl"
MARKER = ".writing"
BUSY = "目录正在写入或上次写入中断，请暂停交付，确认写入结束并核对三份文件后再清理 .writing"
META = ("approved_on", "approval_valid_until", "minimum_usable", "sheet_skus")
KEYS = {*META, "action", "catalog_version", "catalog_sha256", "approval_version", "previous_version",
        "approval_sheet_sha256", "approver", "pilot_ready", "items", "built_by", "built_at"}
VALIDATOR = Draft202012Validator(r.SCHEMA)


def output_digest(item):
    def strip(obj):
        if isinstance(obj, dict):
            return {k: strip(v) for k, v in obj.items() if k not in ("verified_at", "source_updated_at", "valid_until")}
        return obj
    return r.digest(r.encode(strip(item)))


def version_key(value):
    day, serial = value.split(".")
    if not re.fullmatch(r"[1-9][0-9]*", serial):
        raise ValueError
    return date.fromisoformat(day), int(serial)


def is_hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def check_record(rec, last):
    if set(rec) != KEYS:
        raise ValueError
    version = rec["catalog_version"]
    day, _ = version_key(version)
    ids, items = rec["sheet_skus"], rec["items"]
    action = rec["action"]
    prev = last and last["catalog_version"]
    if (rec["previous_version"] != prev or prev and version_key(version) <= version_key(prev)
            or not re.fullmatch(r.SCHEMA["properties"]["catalog_version"]["pattern"], version)
            or not re.fullmatch(r.SCHEMA["properties"]["generated_at"]["pattern"], rec["built_at"])
            or prev and rec["built_at"] < last["built_at"]
            or action not in ("APPROVE", "REUSE", "WITHDRAW")
            or not is_hash(rec["catalog_sha256"]) or not is_hash(rec["approval_sheet_sha256"])
            or rec["approver"] != "亮哥" or not isinstance(rec["built_by"], str) or not rec["built_by"].strip()
            or type(rec["pilot_ready"]) is not bool or not isinstance(items, dict)
            or type(rec["minimum_usable"]) is not int or rec["minimum_usable"] < 1
            or not isinstance(ids, list) or not ids or len(ids) != len(set(ids))
            or any(not re.fullmatch(r.FIELDS["sku"]["pattern"], s) for s in ids)
            or not items.keys() <= set(ids) or (not items and action != "WITHDRAW")
            or r.parse(rec["built_at"]).astimezone(r.BJ).date() != day
            or date.fromisoformat(rec["approved_on"]) > day
            or action != "WITHDRAW" and date.fromisoformat(rec["approval_valid_until"]) < day):
        raise ValueError
    for pair in items.values():
        if (set(pair) != {"approved", "output", "link_approved"}
                or type(pair["link_approved"]) is not bool
                or not is_hash(pair["approved"]) or not is_hash(pair["output"])):
            raise ValueError
    if action == "APPROVE":
        if rec["approval_version"] != version:
            raise ValueError
    elif (not last or not last["items"] or any(rec[k] != last[k] for k in (*META, "approval_version"))
          or any(pair[key] != last["items"][sku][key] for sku, pair in items.items()
                 for key in ("approved", "link_approved"))
          or action == "REUSE" and items.keys() != last["items"].keys()
          or action == "WITHDRAW" and (not items.keys() < last["items"].keys()
                                        or any(pair != last["items"][sku] for sku, pair in items.items()))):
        raise ValueError


def latest(folder):
    log = folder / LOG
    if not log.exists():
        if any((folder / f).exists() for f in (FILE, HASH)):
            raise ValueError("缺少批准记录")
        return None
    raw = log.read_bytes()
    if not raw.endswith(b"\n"):
        raise ValueError("批准记录不完整")
    last = None
    for n, line in enumerate(raw.splitlines(), 1):
        try:
            rec = r.decode(line)
            check_record(rec, last)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise ValueError(f"批准记录第{n}行无效") from exc
        last = rec
    return last


def verify(folder, rec, *, writing=False):
    if not writing and (folder / MARKER).exists():
        raise ValueError(BUSY)
    if not rec:
        raise ValueError("没有批准记录")
    raw = (folder / FILE).read_bytes()
    if (r.digest(raw) != rec["catalog_sha256"] or
            (folder / HASH).read_text("ascii").strip() != rec["catalog_sha256"]):
        raise ValueError("校验值与最新批准记录不一致")
    doc = r.decode(raw)
    r.validate(doc)
    if not VALIDATOR.is_valid(doc):
        raise ValueError("格式校验失败")
    deadline = r.midnight(date.fromisoformat(rec["approval_valid_until"])) + timedelta(days=1)
    if (doc["catalog_version"] != rec["catalog_version"] or doc["generated_at"] != rec["built_at"]
            or r.parse(doc["valid_until"]) > deadline
            or {i["sku"]: output_digest(i) for i in doc["items"]} !=
               {s: p["output"] for s, p in rec["items"].items()}):
        raise ValueError("版本或商品摘要与批准记录不符")
    if any(i["alibaba_card"] and not rec["items"][i["sku"]]["link_approved"] for i in doc["items"]):
        raise ValueError("含未获批准的链接")
    return doc


def write_synced(path, data, mode="wb"):
    with path.open(mode) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def publish(folder, now, last, action, report, sheet_hash, operator, cleanup):
    prev = last and last["catalog_version"]
    day = now.date().isoformat()
    serial = version_key(prev)[1] + 1 if prev and prev.startswith(day + ".") else 1
    version = f"{day}.{serial}"
    items = [report.items[s] for s in sorted(report.items)]
    doc = dict(schema_version="1.0", catalog_version=version, catalog_status="ACTIVE" if items else "WITHDRAWN",
               generated_at=r.stamp(now), source_updated_at=report.source, valid_until=report.end, items=items)
    raw = r.encode(doc)
    usable = sum(bool(i["alibaba_card"] and i["alibaba_card"]["valid_until"] > doc["generated_at"]) for i in items)
    rec = dict(report.meta, action=action, catalog_version=version, catalog_sha256=r.digest(raw),
               approval_version=version if action == "APPROVE" else last["approval_version"],
               previous_version=prev, approval_sheet_sha256=sheet_hash, approver="亮哥",
               pilot_ready=usable >= report.meta["minimum_usable"], built_by=operator, built_at=doc["generated_at"],
               items={sku: dict(approved=report.approved[sku], output=output_digest(item),
                                link_approved=report.link_approved[sku]) for sku, item in report.items.items()})
    try:
        check_record(rec, last)
    except ValueError as exc:
        raise ValueError("批准记录无效，请检查交付人、系统时间和版本") from exc
    with TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        write_synced(stage / FILE, raw)
        write_synced(stage / HASH, (rec["catalog_sha256"] + "\n").encode())
        if verify(stage, rec) != doc:
            raise ValueError("回读文件与审批内容不一致")
        # From the first replacement onwards, any interruption requires manual recovery.
        cleanup.pop_all()
        for name in (FILE, HASH):
            (stage / name).replace(folder / name)
        write_synced(folder / LOG, r.encode(rec), "ab")
    print(version, doc["catalog_status"], f"可用商品数 {usable}", "可开始试点" if rec["pilot_ready"] else "不可开始试点")


def show(report):
    for message in report.notes:
        print(message)
    print("填表问题", "通过" if not report.errors else "\n" + "\n".join(report.errors))
    print("审批状态", "审批信息齐全" if not report.pending else "尚未审批，不能生成\n" + "\n".join(report.pending))
    count = sum(bool(i["alibaba_card"]) for i in report.items.values())
    print("审批可用数", 0 if report.pending else count)


def run(args, now):
    if args.command == "check":
        report = r.inspect(args.sheet.read_bytes(), now)
        show(report)
        return int(bool(report.errors))
    folder = args.dir
    lock = folder / MARKER
    if args.command == "verify":
        if lock.exists():
            raise ValueError(BUSY)
        doc = verify(folder, latest(folder))
        if lock.exists():
            raise ValueError(BUSY)
        print("核验通过", doc["catalog_version"], doc["catalog_status"], "有效截止", doc["valid_until"])
        return 0
    folder.mkdir(parents=True, exist_ok=True)
    with ExitStack() as cleanup:
        try:
            lock.touch(exist_ok=False)
        except FileExistsError as exc:
            raise ValueError(BUSY) from exc
        cleanup.callback(lock.unlink)
        last = latest(folder)
        if args.command == "withdraw":
            doc = verify(folder, last, writing=True)
            if not doc["items"] or not args.all and args.sku not in last["items"]:
                raise ValueError("目录已停用或没有该 SKU")
            report = r.Report(source=doc["source_updated_at"], end=doc["valid_until"],
                              meta={k: last[k] for k in META})
            for item in doc["items"]:
                sku = item["sku"]
                if not args.all and args.sku != sku:
                    report.items[sku] = item
                    report.approved[sku] = last["items"][sku]["approved"]
                    report.link_approved[sku] = last["items"][sku]["link_approved"]
            action, sheet_hash = "WITHDRAW", last["approval_sheet_sha256"]
        else:
            if args.reuse and not last:
                raise ValueError("尚无原批准，请重签整表")
            raw = args.sheet.read_bytes()
            report = r.inspect(raw, now, last if args.reuse else None)
            show(report)
            if report.errors or report.pending:
                return 1
            action, sheet_hash = ("REUSE" if args.reuse else "APPROVE"), r.digest(raw)
        publish(folder, now, last, action, report, sheet_hash, args.by, cleanup)
        lock.unlink()
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "build", "verify", "withdraw"):
        cmd = commands.add_parser(name)
        if name in ("check", "build"):
            cmd.add_argument("sheet", type=Path)
        if name != "check":
            cmd.add_argument("--dir", required=True, type=Path)
        if name in ("build", "withdraw"):
            cmd.add_argument("--by", required=True)
            group = cmd.add_mutually_exclusive_group(required=True)
            if name == "build":
                group.add_argument("--new", action="store_true")
                group.add_argument("--reuse", action="store_true")
            else:
                group.add_argument("--sku")
                group.add_argument("--all", action="store_true")
    try:
        return run(parser.parse_args(argv), r.clock().astimezone(r.BJ))
    except (ValueError, OSError, BadZipFile, KeyError, OverflowError) as exc:
        print("停止", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
