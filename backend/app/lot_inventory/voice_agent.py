"""Read-only catalog grounding for short warehouse utterances. No inventory commands."""
import hashlib
import re
import unicodedata
from functools import lru_cache

from sqlalchemy import select

from app.catalog.models import CatalogProduct, CatalogSku
from app.lot_inventory import service, voice_terms
from app.lot_inventory.stock import warehouse_for

# Reviewed local vocabulary. Candidate aliases must resolve to active catalog words.
ALIASES = {
    "吉尼斯": "genius", "杰尼斯": "genius", "吉尼丝": "genius", "天才发帘": "genius weft",
    "发帘": "weft", "标准款": "standard", "标准": "standard", "超级": "super",
    "纳米": "nano", "迷你": "mini", "羽毛": "feather",
    "胶片": "tape", "胶带": "tape", "深波": "deep wave", "平型接发": "flat tip",
    "平型": "flat tip", "微珠": "micro beads", "尼龙": "nylon", "棉线": "cotton",
    "饼干奶油": "cookies cream", "玫瑰金": "rose golden",
}
NUMBERS = "零一二三四五六七八九"
DIGITS = str.maketrans(NUMBERS + "〇幺两洞", "01234567890120")
PUNCT = re.compile(r"[，,。！？、;；:：?!]+")
NUMBER = r"\d+(?:\.\d+)?"
CODE = r"[a-z]{0,2}\d+[a-z0-9]*(?:[/&]#?[a-z0-9]+)*"
FILLER = re.compile(r"帮我|麻烦|给我|我要|我想|找一下|找找|找|查一下|搜索|搜|查询|查|一下|给我来|来一个|请|有没有|要看|看看|这个|那个|产品|规格|型号|尺寸|颜色|克重|的|是|库存|还有|多少|入库|出库|冻结|盘点|打印|标签")


def _number(match):
    s = match[0].translate(DIGITS)
    if not any(k in s for k in "十百千"):
        return s
    result, buf = 0, ""
    for ch in s:
        if ch.isdigit():
            buf += ch
        else:
            result += int(buf or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            buf = ""
    return str(result + int(buf or 0))


def _catalog(db):
    # Keep catalog keys only. A changed or retired product creates a new cache key
    # immediately. Stock, batch quantities and permissions are never cached.
    rows = db.execute(select(CatalogProduct.model, CatalogSku.size, CatalogSku.color, CatalogSku.weight_grams)
                      .join(CatalogSku, CatalogSku.product_id == CatalogProduct.id)
                      .where(CatalogProduct.active.is_(True), CatalogSku.active.is_(True))
                      .order_by(CatalogSku.id))
    return vocabulary(tuple(tuple(r) for r in rows))


@lru_cache(maxsize=4)
def vocabulary(rows):
    models = {str(m).strip().lower() for m, _, _, _ in rows if m}
    colors = {c.strip().lower(): c.strip() for _, _, c, _ in rows if c and c.strip()}
    sizes = {str(s).strip().lower().rstrip('"″寸') for _, s, _, _ in rows if s}
    weights = {f"{float(w):g}" for _, _, _, w in rows if w}
    words = set(re.findall(r"[a-z][a-z0-9-]*|[\u4e00-\u9fff]+", " ".join(sorted(models))))
    aliases = {a: v for a, v in ALIASES.items() if v in colors or set(v.split()) <= words}
    # Exact local model words outrank phonetic aliases inside them.
    aliases.update({w: w for w in words if not w.isascii()})
    version = hashlib.sha256(repr((rows, aliases, voice_terms.ALIASES)).encode()).hexdigest()[:12]
    return colors, sizes, weights, words, aliases, version, models


def hotwords(db):
    _, _, _, words, _, _, _ = _catalog(db)
    # Only approved model terminology may be sent to the provider.
    approved = ("genius", "weft", "keratin", "tape", "nano", "tip", "standard", "super", "ultra",
                "feather", "mini", "beads", "silk", "holes", "curly", "wave", "volume", "invisible")
    return [word for word in approved if word in words]


def normalize(text, aliases):
    text = unicodedata.normalize("NFKC", text.replace("″", '"')).lower().strip()
    text = PUNCT.sub(" ", text).replace("一下", " ")
    text = re.sub(r"(?<=\d)\s*点\s*(?=\d)", ".", text)
    text = re.sub(r"[零〇一二三四五六七八九十百千幺两洞]+", _number, text)
    text = re.sub(r"(?<=\d)\s*点\s*(?=\d)", ".", text)
    text = re.sub(r"\b(?:one|won)\s+(?:bee|b)\b", "1b", text)
    text = re.sub(r"(?<=\d)\s*(?:比|碧|必|币|毕)", "b?", text)
    text = re.sub(r"斜杠|斜线|杠", "/", text).replace("井号", "#")
    text = re.sub(r"\s*([/&])\s*", r"\1", text)
    text = re.sub(r"(\d+)\s*(?:件|包|袋|张|盒|个|套|支|单|箱)", " ", text)
    if aliases:
        pattern = "|".join(map(re.escape, sorted(aliases, key=lambda key: (-len(key), key))))
        text = re.sub(pattern, lambda m: f" {aliases[m[0]]} ", text)
    text = FILLER.sub(" ", text)
    text = re.sub(r"(不对|改成|更正|换成)", r" \1 ", text)
    text = re.sub(r"(?<=号)[和或]", " ", text)
    text = re.sub(r"(?<=[\da-z])[和或](?=[#\da-z])", " ", text)
    text = re.sub(r"(?<!\d)(?:\d\s+)+\d(?=\s*号)", lambda m: re.sub(r"\s", "", m[0]), text)
    text = re.sub(r"(?<=\d)\s*(?=毫米|英寸|寸|克|号|吋|\"|mm\b|inches\b|inch\b|grams?\b|g\b)", "", text)
    text = re.sub(r"(?<=\d)\s+(?=[a-z](?:\s|号|/|$))", "", text)
    text = re.sub(r"(?<=[a-z])(?=\d+(?:寸|英寸|克|毫米))", " ", text)
    text = re.sub(r"(?<=[0-9a-z])\s*([tT]\s*[pP])\s*(?=\d)", "tp", text)
    text = re.sub(r"(?<![&/])(?=#)", " ", text)
    text = re.sub(r"#\s+", "#", text)
    text = re.sub(r"(?<=\?)号", "号 ", text)
    text = re.sub(r"(?<=\d)(英寸|寸|克|毫米|号|吋)(?=[a-z0-9#])", r"\1 ", text)
    text = re.sub(r"色号\s*(?=[a-z0-9])", " #", text)
    text = re.sub(r"(?<=\d)\s+(?=(?:英寸|毫米|寸|克|吋|号))", "", text)
    text = re.sub(r"(?<=\d)\s*(?:grams?|公克|克重|克)", "g ", text)
    text = re.sub(r"(?<=\d)\s*(?:inches|inch|in\b|英寸|英吋|吋|寸|\")", '" ', text)
    text = re.sub(r"(?<=\d)\s*毫米", "mm ", text)
    text = re.sub(r"(?<=[a-z0-9])\s*号(?:色)?", "号 ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse(text, vocab, *, typed=False):
    colors, sizes, weights, words, aliases, version, models = vocab
    text, protected = voice_terms.extract(text, _number, models)
    text = normalize(text, aliases)
    # ASR often joins the model to a number, e.g. "Genius1B号".
    text = re.sub(r"\b([a-z][a-z-]{2,})(?=\d)", lambda m: m[1] + " " if m[1] in words else m[1], text)
    # Rejoin spelled letters only when the complete code exists in the catalog.
    for k in sorted(colors, key=lambda a: (-len(a), a)):
        if not k.startswith("#") or len(k) < 3 or k[1:].isdigit() or len(k) > 32:
            continue
        spaced = r"\s*".join(re.escape(c) for c in k[1:])
        text = re.sub(r"(?<![\w#&/])(#?)" + spaced + r"(?=号|\s|$)", lambda m: m[1] + k[1:], text)
    # Separate named colors before splitting English model words.
    named = {}
    for name, original in sorted(colors.items(), key=lambda pair: -len(pair[0])):
        if name.startswith("#") or name.isnumeric():
            continue
        if name in text:
            key = f"@{len(named)}"
            text, count = re.subn(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", f" {key} ", text)
            if count:
                named[key] = original
    model, slots, pending, bounds = [], {}, [], []
    correcting = joining = False
    previous = None
    conflicts = {}

    def add(field, value):
        nonlocal correcting, joining, previous
        if correcting:
            slots[field] = [value]
            conflicts.pop(field, None)
        elif field in conflicts:
            if value not in conflicts[field]:
                conflicts[field].append(value)
        elif field not in slots:
            slots[field] = [value]
        elif value not in slots[field]:
            if joining and previous == field and field != "batch":
                slots[field].append(value)
            else:
                conflicts[field] = [*slots.pop(field), value]
        previous, correcting, joining = field, False, False

    def uncertain_color(raw, choices):
        item = {"heard": raw, "choices": choices}
        if (joining and previous == "color") or tokens[index+1:index+2] == ["|"]:
            item["join_color"] = True
        pending.append(item)

    def color(raw):
        value = raw.rstrip("号")
        bare = value.removeprefix("#")
        if value.startswith("#") and value in colors:
            add("color", colors[value])
            return
        # Speech can omit the hash on either side of a slash. Match the entire
        # spelling, preserving every separator, and never rank collisions.
        matches = [original for key, original in sorted(colors.items())
                   if key.replace("#", "") == bare.replace("#", "")]
        if len(matches) > 1:
            uncertain_color(raw, matches)
        else:
            add("color", matches[0] if matches else "#" + bare.upper())

    if len(text.split()) > 24:
        raise ValueError("请简短说出型号、尺寸、色号或克重")
    tokens = text.split()
    for index, token in enumerate(tokens):
        if token == "|":
            joining = True
            continue
        if token in protected:
            field, value = protected[token]
            if field == "local":
                model.append(value)
            elif field == "ambiguous":
                pending.append({"heard": value, "choices": ["Machine Weft", "Volume Weft"]})
            elif field == "stock":
                if correcting:
                    bounds = [old for old in bounds if old[0] != value[0]]
                    correcting = False
                bounds.append(value)
            else:
                add(field, value)
            continue
        if token in ("不对", "改成", "更正", "换成"):
            correcting = True
            continue
        if token.startswith("=") and token[1:] in colors:
            add("color", colors[token[1:]])
        elif token in named:
            add("color", named[token])
        elif token.endswith("b?") or token.endswith("b?号"):
            n = token.split("b?")[0].lstrip("#")
            uncertain_color(token, [colors[k] for k in ("#" + n, "#" + n + "b") if k in colors])
        elif token.startswith("#") or re.fullmatch(CODE + "号", token):
            color(token)
        elif re.fullmatch(NUMBER + r'("|mm)', token):
            add("size", token)
        elif re.fullmatch(NUMBER + "g", token):
            add("weight", token)
        elif token.isdigit() and ((joining and previous == "color") or
                (tokens[index+1:index+2] == ["|"] and index+2 < len(tokens) and
                 (tokens[index+2].endswith("号") or tokens[index+2].startswith("#")))):
            color(token)
        elif typed and token.isdigit() and token in sizes:
            add("size", token + '"')
        elif token.isdigit():
            options = ([token + '"'] if token in sizes else []) + ([token + "g"] if token in weights else [])
            options += [colors[k] for k in ("#" + token, token) if k in colors]
            if len(options) == 1:
                value = options[0]
                add("size" if value.endswith('"') else "weight" if value.endswith("g") else "color", value)
            else:
                pending.append({"heard": token, "choices": options})
        elif re.fullmatch(CODE, token) and ("#" + token in colors or token in colors or "/" in token):
            color(token)
        elif "/" in token and all(word in words for word in token.split("/")):
            model.extend(token.split("/"))
        elif token in words or re.fullmatch(r"[a-z][a-z-]+", token):
            model.append(token)
        elif typed:
            # A typed product name or SKU outside the model vocabulary is
            # still a required substring in the ordinary station search.
            model.append(token)
        else:
            pending.append({"heard": token, "choices": []})
    for field, values in conflicts.items():
        choices = ["批次号 " + v for v in values] if field == "batch" else values
        pending.append({"heard": " / ".join(values), "choices": choices[:4]})
    parts = list(dict.fromkeys(model))
    replay = parts.copy()
    for key in ("grade", "family", "size", "color", "weight", "batch"):
        if key not in slots:
            continue
        values = slots[key]
        label = ("批次号 " if key == "batch" else "") + " 或 ".join(values)
        if key == "color":
            for item in pending:
                if item.pop("join_color", False):
                    item["union_term"] = len(parts)
        parts.append(label)
        replay.append(" 或 ".join("=" + v if v.isdigit() else v for v in values) if key == "color" else label)
    for metric, op, value, unit in dict.fromkeys(bounds):
        label = metric if (op, value, unit) == (">=", 0, "") else f"{metric}{op}{value}{unit}"
        parts.append(label)
        replay.append(label)
    selected = slots.get("color", [])
    return {"terms": parts, "replay_terms": replay, "pending": pending,
            "color": selected[0] if len(selected) == 1 else None, "colors": selected,
            "vocabulary_version": version, "filters": {
                "models": voice_terms.matching_models(models, slots.get("grade"), slots.get("family")),
                "specs": [slots[k] for k in ("size", "weight") if k in slots],
                "batch": slots.get("batch", [None])[0], "bounds": bounds,
                "keyword": " ".join(dict.fromkeys(model)),
            }}


def query(db, warehouse_id, text, *, typed=False):
    warehouse_for(db, warehouse_id, tracked=False, lock=False)
    parsed = parse(text, _catalog(db), typed=typed)
    filters = parsed.pop("filters")
    if len(parsed["terms"]) > 12:
        raise ValueError("请减少搜索条件")
    rows = service.search(db, warehouse_id, colors=parsed["colors"], **filters) if parsed["terms"] else []
    return {**parsed, "products": rows}
