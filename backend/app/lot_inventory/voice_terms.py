"""Local warehouse terminology. Only public model hotwords leave the station."""
import operator
import re
import unicodedata

from app.lot_inventory.codes import normalize_batch

# First spelling is the chip label. Other English spellings must match a whole
# catalog family after removing the grade, not arbitrary substrings of a model.
GRADES = {
    "Super Double Drawn": "b1|b一|比一|高级|原始辫子发|virgin hair",
    "Standard Double Drawn": "b3|b三|比三|标准款|标准|顺发|regular density|remy hair",
    "Ultra Double Drawn": "50%幅度|50幅度|五十幅度|百分之五十幅度|好幅度|极致",
}
FAMILIES = {
    "Genius Weft": "天才|天才发帘",
    "Curly Genius Weft": "卷曲天才",
    "Double Genius Weft": "双层天才|双层天才发帘",
    "Silk Genius Weft": "加纱天才|单线加纱天才|加纱天才发帘",
    "Deep Wave Genius Weft": "deep天才发帘|deep天才|deep",
    "Double Genius Holes Weft|Butterfly Weft|Holes Weft": "打孔|打孔帘|打孔发帘|打孔天才",
    "Machine Weft": "单层机织发帘",
    "Volume Weft": "三合片发帘|三合片|三层机织发帘",
    "Flex Weft": "两层叠加发帘|两层叠加",
    "Hand-Tied Weft": "手编发帘",
    "PU Weft": "pu发帘",
    "Nano Tip Hair": "铁丝|纳米|纳米接发",
    "I Tip Hair": "棒棒",
    "Mini I Tip Hair": "迷你棒棒|哑光棒棒",
    "Keratin Tip Hair|Flat Tip|Flat Tip Hair|K-Tip": "平型|平行|平型接发|平行接发|角蛋白接发",
    "Mini Keratin Tip Hair": "迷你平型|迷你平行|迷你平型接发|迷你平行接发",
    "Feather Hair Extension|Beads Feather Hair": "羽毛|羽毛接发",
    "Micro Link Feather Tip": "双头羽毛|双头羽毛拉环接发",
    "U-Tip|Nail Tip": "热熔胶接发",
    "Tape Hair": "贴发|普通贴发",
    "Invisible Tape Weft": "机织贴发",
    "Injection Tape|Injection Tape Hair": "注塑贴发",
    "Invisible Tape Hair|Invisible Tape": "无痕贴发",
    "Classic Clip-in|Classic Clip In Hair": "扣子发|经典扣子发",
    "Invisible Clip In Hair|Invisible half PU clip ins|Seamless Clip-in|Invisible Clip-ins": "pu扣子发|无缝扣子发",
    "Halo Hair": "鱼线接发",
    "Ponytail": "马尾接发",
    "Fringe|Bangs": "刘海片",
    "Topper": "补发片",
}
ALIASES = {"机织发帘": ("ambiguous", "机织发帘")}
SPELLINGS = {}
for field, table in (("grade", GRADES), ("family", FAMILIES)):
    for names, spoken in table.items():
        key = names.split("|")[0]
        SPELLINGS[key] = {name.lower() for name in names.split("|")}
        for alias in spoken.split("|") + names.lower().split("|"):
            ALIASES[alias] = (field, key)


def _pattern(alias):
    pattern = re.escape(alias).replace(r"\ ", r"\s+")
    if alias[0].isascii():
        pattern = r"(?<![a-z0-9#&/零〇一二三四五六七八九幺两])" + pattern
    if alias[-1].isascii():
        pattern += r"(?![a-z0-9])"
    return pattern


TERM = re.compile("|".join(_pattern(alias) for alias in sorted(ALIASES, key=len, reverse=True)))
DIGIT = "0-9零〇一二三四五六七八九十百千幺两洞"
BATCH = re.compile(rf"(?:生产)?(?:批次号?|批号)\s*(?:是|为|等于|:|=)?\s*"
                   rf"([a-z{DIGIT}]+(?:\s*(?:横杠|短横线|杠|[-—–])\s*[a-z{DIGIT}]+)*)")
OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt, "=": operator.eq}
COMPARISONS = {"高于": ">", "不大于": "<=", "不到": "<", "至少": ">=", "不少于": ">=", "不低于": ">=", "大于等于": ">=", "最多": "<=",
               "不超过": "<=", "小于等于": "<=", "超过": ">", "大于": ">", "多于": ">",
               "低于": "<", "少于": "<", "小于": "<", "等于": "=", "是": "=", "为": "=", "有": "="}
COMPARE = "|".join([*COMPARISONS, *OPS])
METRIC = r"可用库存量?|可用数量|可用量|库存量?|在库数量|在库量|在库"
BOUND = re.compile(rf"({METRIC})\s*({COMPARE})?\s*([{DIGIT}]+)(?![{DIGIT}号寸英.])\s*(件|个|包|支|克|g)?(?![a-z])(以上|以下|以内)?")
STATE = re.compile(rf"(没有|没|无|还有|有|零)?({METRIC}|货)(充足|为零|为正|不为零|没有|还有|有)?")
JOIN = re.compile(r"或者是|或者|或是|或|以及|还有|和|跟|、|\bor\b|\|")


def matching_models(models, grades, families):
    if not grades and not families:
        return None
    accepted = set()
    for model in models:
        grade = next((g for g in GRADES if model.startswith(g.lower() + " ")), None)
        family = model[len(grade):].strip() if grade else model
        if (not grades or grade in grades) and (not families or any(family in SPELLINGS[f] for f in families)):
            accepted.add(model)
    return sorted(accepted)


def extract(text, number, models):
    """Protect structured terms from numeral conversion and filler removal."""
    text = unicodedata.normalize("NFKC", text.replace("″", '"')).lower().strip()
    text = re.sub(r"[\ue000-\uf8ff]", " ", text)
    tokens = {}

    def mark(field, value):
        key = chr(0xe000 + len(tokens))
        tokens[key] = (field, value)
        return f" {key} "

    def batch(m):
        if m.string[m.end():m.end()+1] in {"-", "_", ".", "/", "杠", "—", "–"}:
            raise ValueError("请核对完整批次号")
        raw = re.sub(r"\s*(?:横杠|短横线|杠|[—–-])\s*", "-", m[1])
        code = re.sub(f"[{DIGIT}]+", number, raw)
        return mark("batch", normalize_batch(code))

    def bound(m):
        metric, op, digits, measure, suffix = m.groups()
        # In "有库存 20g", weight describes the SKU. A stock weight
        # needs an explicit comparison such as "库存大于20克".
        if not op and not suffix and (measure in ("克", "g") or m.string[:m.start()].endswith(("有", "无", "没"))):
            return m[0]
        unit = ("克" if measure in ("克", "g") else "件") if measure else ""
        if not op and not measure and not suffix and m.string[m.end():].strip():
            return m[0]
        op = COMPARISONS.get(op, op)
        if suffix:
            direction = ">=" if suffix == "以上" else "<="
            if op and op not in ("=", direction, direction[0]):
                raise ValueError("请只说一个库存范围，例如库存至少十件")
            op = direction
        op = op or "="
        value = int(re.sub(f"[{DIGIT}]+", number, digits))
        return mark("stock", ("可用库存" if metric.startswith("可用") else "库存", op, value, unit))

    def state(m):
        prefix, metric, suffix = m.groups()
        if metric == "货" and not prefix:
            return m[0]
        label = "可用库存" if metric.startswith("可用") else "库存"
        if prefix in ("没有", "没", "无", "零") or suffix in ("没有", "为零"):
            return mark("stock", (label, "=", 0, ""))
        return mark("stock", (label, ">" if prefix or suffix else ">=", 0, ""))

    text = re.sub(rf"((?:批次号?|批号)\s*(?:是|为|:|=)?\s*(?:[a-z]+\s*(?:横杠|杠|-)?\s*)?)"
                  rf"((?:[{DIGIT}]\s+)+[{DIGIT}]+)(?![{DIGIT}寸号克g])",
                  lambda m: m[1] + re.sub(r"\s+", "", m[2]), text)
    text = re.sub(r"((?:批次号?|批号)\s*(?:是|为|:|=)?\s*[a-z0-9-]*\d)([零一二三四五六七八九十]+[a-z]?号)", r"\1 \2", text)
    text = BATCH.sub(batch, text)
    if re.search("批次|批号", text):
        raise ValueError("请说出完整批次号，例如批次号 A-01")
    text = re.sub(r"thick\s+genius\s+weft\s*60\s*(?:g|克)\b", "高级 天才 20g ", text)
    text = re.sub(r"(?<![a-z0-9#/零〇一二三四五六七八九幺两])b\s+([13一三])", r"b\1", text)
    text = re.sub(r"(b[13一三])(?=deep|pu|genius|nano|silk|tape|keratin)", r"\1 ", text)
    text = re.sub(r"(deep|pu|50%?)\s+(?=天才|扣子发|发帘|幅度)", r"\1", text)
    # Keep exact local Chinese names even if a family nickname is embedded.
    for name in sorted(models, key=len, reverse=True):
        if name not in ALIASES and not name.isascii() and name in text:
            text = text.replace(name, mark("local", name))
    text = TERM.sub(lambda m: mark(*ALIASES[" ".join(m[0].split())]), text)
    text = re.sub(r"有多少(?=可用库存|库存)", "", text)
    text = re.sub(r"有没有(?=可用库存|库存|货)", "有", text)
    text = re.sub(r"(颜色|色号|等级|型号)\s*(?:为|是)", r"\1", text)
    text = re.sub(r"可\s*用\s*库\s*存", "可用库存", text)
    text = re.sub(r"库\s+存", "库存", text)
    text = re.sub(r"(没有|没|无|有)\s+(?=库存|可用库存)", r"\1", text)
    text = re.sub(r"(?<=有)可用(?!库存|量|数量)", "可用库存", text)
    text = re.sub(rf"(库存|可用量|在库)(?:还剩|剩余|还有)(?=\s*[{DIGIT}])", r"\1", text)
    text = BOUND.sub(bound, text)
    text = STATE.sub(state, text)
    text = re.sub(r"颜色\s*(?=[0-9零一二三四五六七八九])", "色号", text)
    text = re.sub(r"等级|级别|级|查货|找货|色号\s*(?=#)|(?<=号)颜色", " ", text)
    text = re.sub(r"(?<=[0-9a-z零〇一二三四五六七八九十])颜色", "号", text)
    text = re.sub(r"(?<=[0-9a-z零〇一二三四五六七八九十])色(?!号)", "号", text)
    text = JOIN.sub(" | ", text)
    return text, tokens


def fits(bounds, on_hand, available, unit):
    measure = "克" if unit == "gram" else "件"
    return all((not requested or requested == measure)
               and OPS[op](available if metric == "可用库存" else on_hand, value)
               for metric, op, value, requested in bounds)
