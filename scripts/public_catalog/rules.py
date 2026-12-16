"""Offline catalog contract and sheet validation. Only read_sheet needs openpyxl."""
import hashlib
import json
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

BJ = timezone(timedelta(hours=8))
WEEK = timedelta(days=7)
SCHEMA = json.loads(Path(__file__).with_name("schema.json").read_text("utf-8"))
ITEM = SCHEMA["properties"]["items"]["items"]
FIELDS = ITEM["properties"]
ATTR = FIELDS["public_attributes"]["properties"]
CARD = FIELDS["alibaba_card"]["anyOf"][1]
CATEGORIES = {v.replace("_", " ").title(): v for v in FIELDS["category"]["enum"]}
GRADES = {v.title(): v for v in ATTR["grade"]["enum"]}
UNITS = {"piece（片）": "piece", "strand（根）": "strand"}
INTERNAL = re.compile(r"(?<![A-Za-z0-9])[Bb]\d+(?![A-Za-z0-9])|[Ss][Dd][Dd]|幅度|%")
BAD_TEXT = re.compile(r"[<>\x00-\x1f\x7f-\x9f]|_x00[01][0-9a-f]_", re.I)
URL = re.compile(r"://|www\.|(?:[\w-]+\.)+[a-z]{2,}\b", re.I)
HEADERS = ("序号 SKU（方舟产品编号） 英文名称 产品族 工艺档 长度（英寸） 色号 单件克重（克） "
           "销售单位 帘宽或贴片尺寸 国际站商品编号 国际站商品链接 是否在架 核对日期 自动检查 决定 备注 链接域名（自动计算）").split()
META = {"整批决定": 2, "审批日期": 2, "批准有效至": 1, "最少可用商品数": 2, "规格查询时间": 2}


def clock():
    return datetime.fromtimestamp(int(time.time()), BJ)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def midnight(day):
    return datetime.combine(day, datetime.min.time(), BJ)


def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 字段重复")
    return obj


def decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def schema_errors(value, spec=SCHEMA, path=""):
    """The subset used by schema.json, so the reference reader needs no packages."""
    if "anyOf" in spec:
        if value is not None:
            yield from schema_errors(value, spec["anyOf"][1], path)
        return
    if "enum" in spec:
        if value not in spec["enum"]:
            yield path
        return
    if "const" in spec:
        if value != spec["const"]:
            yield path
        return
    kind = spec["type"]
    if isinstance(kind, list):
        if value is None:
            return
        kind = "string"
    if kind == "object" and isinstance(value, dict):
        if set(value) != set(spec["required"]):
            yield path + " 字段缺失或多余"
        for key in value.keys() & spec["properties"].keys():
            yield from schema_errors(value[key], spec["properties"][key], path + "." + key)
    elif kind == "array" and isinstance(value, list):
        if len(value) > spec["maxItems"]:
            yield path
        elif "items" in spec:
            for i, item in enumerate(value):
                yield from schema_errors(item, spec["items"], f"{path}[{i}]")
    elif kind == "string" and isinstance(value, str):
        if len(value) > spec.get("maxLength", math.inf) or not re.fullmatch(spec["pattern"], value):
            yield path
        if BAD_TEXT.search(value) or (not path.endswith(".canonical_url") and URL.search(value)):
            yield path + " 包含非法文本"
        if not path.endswith((".canonical_url", ".alibaba_product_id")) and re.search(r"\d{11}", value):
            yield path + " 含长编号"
        if path.endswith((".name_en", ".weft_width", ".tape_size")) and INTERNAL.search(unicodedata.normalize("NFKC", value)):
            yield path + " 含内部等级"
    elif kind == "number" and type(value) in (int, float):
        if not spec["exclusiveMinimum"] < value <= spec["maximum"] or re.search(r"\d{11}", str(value)):
            yield path
    elif kind != "null" or value is not None:
        yield path


def link_errors(pid, url, seen):
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)*alibaba\.com", parts.netloc)
                or "\\" in url):
            yield "国际站域名或协议错误"
    except ValueError:
        yield "网址错误"
    if not pid:
        return
    if not re.search(r"(?<!\d)" + re.escape(pid) + r"(?!\d)", url):
        yield "编号和链接不一致"
    for key, value in ((("id", pid), url), (("url", url), pid)):
        if seen.setdefault(key, value) != value:
            yield "编号与链接对应关系冲突"


def validate(doc):
    errors = list(schema_errors(doc))
    if errors:
        raise ValueError(", ".join(errors))
    generated, end = parse(doc["generated_at"]), parse(doc["valid_until"])
    day = generated.astimezone(BJ).date().isoformat()
    items = doc["items"]
    ids = [i["sku"] for i in items]
    source = parse(doc["source_updated_at"])
    if (not doc["catalog_version"].startswith(day + ".") or end > generated + WEEK or source > generated
            or bool(items) != (doc["catalog_status"] == "ACTIVE")
            or ids != sorted(ids) or len(set(s.lower() for s in ids)) != len(ids)):
        raise ValueError("版本、有效期、目录状态或 SKU 错误")
    seen = {}
    for item in items:
        a = item["public_attributes"]
        if (parse(item["source_updated_at"]) != source or parse(item["valid_until"]) != end
                or (a["weft_width"] and not item["category"].endswith("_WEFT"))
                or (a["tape_size"] and item["category"] != "TAPE_HAIR")):
            raise ValueError("商品时间或尺寸错误")
        card = item["alibaba_card"]
        if card:
            checked = parse(card["verified_at"])
            if (checked > generated or checked != midnight(checked.astimezone(BJ).date())
                    or parse(card["valid_until"]) != min(end, checked + WEEK)
                    or list(link_errors(card["alibaba_product_id"], card["canonical_url"], seen))):
                raise ValueError("国际站链接或时间错误")


@dataclass
class Report:
    errors: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    items: dict = field(default_factory=dict)
    approved: dict = field(default_factory=dict)
    link_approved: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    source: str = ""
    end: str = ""


def day_value(value, label, errors):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        errors.append(label + " 缺失或日期错误")
        return None


def cell_value(cell, field):
    value = cell.value
    if field in ("审批日期", "批准有效至", "核对日期"):
        from openpyxl.utils.datetime import from_excel

        epoch = cell.parent.parent.epoch
        if type(value) in (int, float):
            # Reserve the following midnight for the approval deadline.
            if 1 <= value < (date.max - epoch.date()).days:
                value = from_excel(value, epoch)
        if isinstance(value, datetime) and not epoch.date() < value.date() < date.max:
            # An invalid date is still a filled cell, even for an unlisted product.
            return "日期超出范围"
    return int(value) if isinstance(value, float) and value.is_integer() else value


def check_cell(cell, errors):
    if cell.data_type in ("f", "e"):
        errors.append(f"{cell.coordinate} 请用实际值替换公式或错误值")
    if cell.comment:
        errors.append(f"{cell.coordinate} 请将批注意见落实到表格后移除批注")
    link = cell.hyperlink
    if link:
        target = (link.target or "") + ("#" + link.location if link.location else "")
        if not link.target or target != cell.value or link.display not in (None, cell.value):
            errors.append(f"{cell.coordinate} 请移除表内跳转或与单元格文字不同的超链接")


def sheet_rows(sheet, errors):
    from openpyxl.utils import get_column_letter

    if sheet.sheet_state != "visible":
        errors.append("请取消隐藏「商品审批」工作表")
    labels, rows, cols = {}, [], []
    hidden = {i for dim in sheet.column_dimensions.values() if dim.hidden
              for i in range(dim.min, dim.max + 1)}
    for n, row in enumerate(sheet.iter_rows(), 1):
        if not cols:
            names = [re.sub(r"\s", "", str(c.value)) for c in row]
            if "英文名称" not in names and "SKU（方舟产品编号）" not in names:
                for j, name in enumerate(names):
                    for label, offset in META.items():
                        if name != label and not (label == "最少可用商品数" and name.startswith(label + "（")):
                            continue
                        if label in labels:
                            errors.append(f"{row[j].coordinate} 请删除重复的{label}标签")
                            continue
                        if j+offset >= len(row):
                            raise ValueError(f"{row[j].coordinate} 请恢复{label}的模板布局")
                        for gap in row[j+1:j+offset]:
                            if gap.value is not None or gap.comment:
                                errors.append(f"{gap.coordinate} 请移除多余内容，恢复{label}的模板合并布局")
                        value = row[j+offset]
                        for cell in (row[j], value):
                            check_cell(cell, errors)
                            if cell.column in hidden or sheet.row_dimensions[n].hidden:
                                errors.append(f"{cell.coordinate} 请取消隐藏{label}所在行列")
                        labels[label] = (n, cell_value(value, label))
                continue
            for name in HEADERS:
                found = [c for c, text in zip(row, names) if text == name]
                if not found:
                    errors.append(f"第{n}行 请补齐表头「{name}」")
                elif len(found) > 1:
                    errors.append(f"{found[-1].coordinate} 请删除重复表头「{name}」")
                else:
                    cols.append(found[0].column-1)
            if len(cols) != len(HEADERS):
                raise ValueError("\n".join(errors))
            for area in sheet.merged_cells.ranges:
                if area.max_row >= n:
                    errors.append(f"{area} 请取消合并并逐行填写")
            for j in cols:
                check_cell(row[j], errors)
                if j+1 in hidden and j != cols[-1]:
                    errors.append(f"请取消隐藏{get_column_letter(j+1)}列（{names[j]}）")
        else:
            cells = [row[j] for j in cols]
            if not any(c.value is not None or c.comment for c in (*cells[:14], *cells[15:17])):
                continue
            for cell in (*cells[:14], *cells[15:17]):
                check_cell(cell, errors)
            rows.append((n, [cell_value(c, name) for c, name in zip(cells, HEADERS)]))
        if sheet.row_dimensions[n].hidden or sheet.sheet_format.zeroHeight:
            errors.append(f"第{n}行 请清除筛选并取消隐藏行")
    if not cols:
        raise ValueError("缺少商品审批表头")
    return labels, rows


def read_sheet(raw, errors):
    from openpyxl import load_workbook

    # openpyxl automatically renames duplicate tabs, obscuring which one was signed.
    with ZipFile(BytesIO(raw)) as archive:
        root = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        titles = [s.get("name") for s in root.findall("{*}sheets/{*}sheet")]
        if titles.count("商品审批") != 1:
            raise ValueError("请保留且只保留一个「商品审批」工作表")
    book = load_workbook(BytesIO(raw), keep_links=False)
    try:
        return sheet_rows(book["商品审批"], errors)
    finally:
        book.close()


def approval(labels, report, now, prior):
    def cell(name):
        return labels.get(name, ("?", None))

    try:
        source = cell("规格查询时间")[1]
        if isinstance(source, str):
            source = source.removesuffix("（北京时间）")
            if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?", source):
                raise ValueError
            source = datetime.fromisoformat(source)
        if not isinstance(source, datetime):
            raise ValueError
        report.source = stamp(source.replace(tzinfo=BJ))
        if parse(report.source) > now:
            report.errors.append(f"第{cell('规格查询时间')[0]}行 规格查询时间晚于当前时间，请重新核实")
    except ValueError:
        report.errors.append(f"第{cell('规格查询时间')[0]}行 规格查询时间缺失或错误")
    decision = None
    if prior:
        report.meta = {k: prior[k] for k in ("approved_on", "approval_valid_until", "minimum_usable", "sheet_skus")}
        expires = date.fromisoformat(prior["approval_valid_until"])
        if not prior["items"]:
            report.pending.append("整份已停用，请重签整表")
    else:
        decision = cell("整批决定")[1]
        if decision not in ("全部批准", "按单行决定"):
            report.pending.append(f"第{cell('整批决定')[0]}行 未选整批决定或决定无效")
        minimum = cell("最少可用商品数")[1]
        if type(minimum) is not int or minimum < 1:
            report.pending.append(f"第{cell('最少可用商品数')[0]}行 最少可用商品数须为正整数")
        dates = [day_value(cell(k)[1], f"第{cell(k)[0]}行 {k}", report.pending)
                 for k in ("审批日期", "批准有效至")]
        signed, expires = dates
        if signed and signed > now.date():
            report.pending.append(f"第{cell('审批日期')[0]}行 审批日期晚于今天")
        report.meta.update(approved_on=str(signed), approval_valid_until=str(expires), minimum_usable=minimum)
    if expires and expires < now.date():
        report.pending.append(f"第{cell('批准有效至')[0]}行 批准已到期，请重签整表")
    report.end = stamp(min(now + WEEK, midnight(expires) + timedelta(days=1)) if expires else now + WEEK)
    return decision


def card_for(row, now, report, seen, errors, prefix):
    pid, url, status, checked = row[10:14]
    if status == "没有上架":
        if any(v is not None for v in (pid, url, checked)):
            errors.append("没有上架时请清空国际站商品编号、链接和核对日期")
        return None
    if not any(v is not None for v in row[10:14]):
        return None
    if status != "否" and (status != "是" or not pid or not url or not checked):
        errors.append("国际站信息有缺项或在架状态错误")
    pid = str(pid) if pid is not None else ""
    url = str(url) if url is not None else ""
    for field, value in (("alibaba_product_id", pid), ("canonical_url", url)):
        if value:
            errors.extend(schema_errors(value, CARD["properties"][field], "." + field))
    if pid and url:
        errors.extend(link_errors(pid, url, seen))
    elif url:
        errors.extend(link_errors("", url, {}))
    day = day_value(checked, "核对日期", errors) if checked is not None else None
    if day and day > now.date():
        errors.append("核对日期晚于今天")
    if status != "是" or not day:
        return None
    verified = midnight(day)
    card = dict(alibaba_product_id=pid, canonical_url=url, listing_status="ACTIVE",
                verified_at=stamp(verified), valid_until=min(report.end, stamp(verified + WEEK)))
    if verified + WEEK <= now:
        report.notes.append(prefix + "核对已满 7 天，请运营复核")
        return None
    return card


def inspect(raw, now, prior=None):
    report = Report()
    labels, rows = read_sheet(raw, report.errors)
    decision = approval(labels, report, now, prior)
    seen, ids = {}, {}
    for n, row in rows:
        if not any(row[j] is not None for j in (*range(14), 15, 16)):
            continue
        prefix = f"第{n}行 "
        sku = str(row[1]) if row[1] is not None else ""
        if sku.lower() in ids:
            report.errors.append(prefix + "SKU 重复")
        ids[sku.lower()] = sku
        if prior and sku not in prior["items"]:
            if sku not in prior["sheet_skus"]:
                report.errors.append(prefix + sku + " 新增 SKU，请重签整表")
            else:
                report.notes.append(prefix + sku + " 未批准或已撤下，已忽略")
            continue
        errors = []
        name, family, grade, length, color, weight, unit, size = row[2:10]
        category = CATEGORIES.get(family, "")
        width = tape = None
        if size is not None:
            if category.endswith("_WEFT"):
                width = size
            elif category == "TAPE_HAIR" and isinstance(size, str) and " × " in size:
                tape = size.replace(" × ", " x ")
            elif not (category.endswith("_TIP") and size == "不适用"):
                errors.append("帘宽或贴片尺寸不符合产品族")
        if not isinstance(name, str) or not name.strip() or name.startswith("="):
            errors.append("英文名称须填写非空文本，不接受公式")
        if isinstance(row[16], str) and (BAD_TEXT.search(row[16]) or URL.search(row[16])):
            errors.append("备注包含非法文本")
        if row[15] not in (None, "批准", "不批准"):
            errors.append("单行决定请选批准、不批准或留空，去掉首尾空格")
        if prior and row[15] == "不批准":
            errors.append(sku + " 已标为不批准，请用 withdraw 撤下")
        link_approved = prior["items"][sku]["link_approved"] if prior else row[12] == "是"
        if row[12] == "是" and not link_approved:
            errors.append(sku + " 链接未获批准，请重签整表")
        attrs = dict(grade=GRADES.get(grade), length_inch=length, color_code=color, weight_g=weight,
                     pack_unit=UNITS.get(unit), weft_width=width, tape_size=tape, texture=None, hair_material=None)
        item = dict(sku=sku, name_en=name, category=category, public_attributes=attrs,
                    customization_options=[], certifications=[], claims_approved=[], sale_status=None,
                    alibaba_card=card_for(row, now, report, seen, errors, prefix),
                    source_updated_at=report.source, valid_until=report.end)
        errors.extend(e for e in schema_errors(item, ITEM) if report.source or e != ".source_updated_at")
        approved = digest(encode([str(x) if isinstance(x, date) else x for x in row[1:12]] + [report.source]))
        if prior and approved != prior["items"][sku]["approved"]:
            errors.append(sku + " 原文已变，请重签整表")
        report.errors.extend(prefix + e for e in errors)
        if prior or (decision == "全部批准" and row[15] != "不批准") or (
                decision == "按单行决定" and row[15] == "批准"):
            report.items[sku] = item
            report.approved[sku] = approved
            report.link_approved[sku] = link_approved
    if prior:
        for sku in prior["items"].keys() - report.items.keys():
            report.errors.append(sku + " 缺行，请用 withdraw 撤下")
    else:
        report.meta["sheet_skus"] = sorted(ids.values())
    limit = SCHEMA["properties"]["items"]["maxItems"]
    if len(report.items) > limit:
        report.errors.append(f"批准商品超过 {limit} 件")
    if not report.items:
        report.pending.append("没有已批准的商品")
    return report
