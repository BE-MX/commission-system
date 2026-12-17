"""Offline iClear HS examples, including the 6704200000 UAT response shape."""
from unittest.mock import Mock

import pytest

from app.invoice_shipping import fedex_hs as hs


CODE = "6704200000"
ROW = dict(
    skuCode=CODE, skuName="人发制假发,须,眉及类似品(包括整头假发)", restrictedC=0,
    unitLegalFirstCode="035", unitLegalFirst="千克", unitLegalSecondCode="", unitLegalSecond="",
    element1="品名", flag1=1,
    element2="品牌类型", flag2=1, selectFlag2=1,
    select2="(无品牌、境内自主品牌、境内收购品牌、境外品牌(贴牌生产)、境外品牌(其它))",
    element3="出口享惠情况", flag3=1, selectFlag3=1, select3="(0、1、2、3)",
    element4="制作材料", flag4=1, element5="长度（英寸）", flag5=1,
    element6="GTIN", flag6=0, element7="CAS", flag7=0,
    element8="其他(非必报要素，请根据实际情况填报)", flag8=0, element9="", flag9=None,
)


def response(*rows):
    return {"success": True, "code": "0", "hsCodeResultList": list(rows)}


@pytest.fixture
def post(monkeypatch):
    mock = Mock(return_value=response(ROW))
    monkeypatch.setattr(hs.fedex_declaration, "_post", mock)
    return mock


@pytest.fixture
def line():
    return dict(hs_code=CODE, quantity=2, weight_kg="0.4", extra=dict(
        model="4|2|人发|18|||", unitLegalFirst="035", qtyLegalFirst="0.400", knockdownUnit="011",
    ))


def test_exact_rules(post, line):
    rule, = hs.lookup(None, code=CODE)
    post.assert_called_once_with(None, "hscodeRequest", {"hscode": CODE})
    elements = rule["elements"]
    assert [e["key"] for e in elements] == [f"element{i}" for i in range(2, 9)]
    assert [e["required"] for e in elements] == [True] * 4 + [False] * 3
    assert [o["value"] for o in elements[0]["options"]] == list("0124")
    assert [o["value"] for o in elements[1]["options"]] == list("012")
    assert hs.validate_line(line, rule) == ""


def test_fuzzy_is_not_authoritative(post, line):
    post.return_value = response(dict(skuCode=CODE, skuName="人发制假发"),
                                 dict(skuCode="67042000", skuName="人发制假发"))
    candidate, = hs.lookup(None, name="假发", code="6704")
    post.assert_called_once_with(None, "fuzzyQuery", {"skuCode": "6704", "skuName": "假发"})
    assert candidate["elements"] == []
    assert hs.validate_line(line, candidate)


@pytest.mark.parametrize("code,name", [("", ""), ("123", ""), ("12ab", ""), ("", "发")])
def test_no_unfiltered_request(post, code, name):
    with pytest.raises(hs.LookupFailure):
        hs.lookup(None, code=code, name=name)
    assert hs.lookup_many(None, []) == {}
    post.assert_not_called()


def test_exact_batch_ignores_unrequested_and_inactive_codes(post):
    codes = [f"{n:010d}" for n in range(101)]
    post.side_effect = [response(ROW, dict(ROW, skuCode=codes[0]),
                                 dict(ROW, skuCode=codes[1], validate=False)), response()]
    assert list(hs.lookup_many(None, codes + codes)) == [codes[0]]
    assert [c.args[2]["hscode"] for c in post.call_args_list] == [",".join(codes[:100]), codes[-1]]
    assert hs.validate_line({}, None)


@pytest.mark.parametrize("model,reason", [
    ("3|0|人发|18|||", "品牌类型"), ("1|3|人发|18|||", "出口享惠"),
    ("0|0| |18|||", "制作材料"), ("0|0|人发||||", "长度"),
    ("0|0|人发|18", "空项"), ("0|0|人|发|18|||", "空项"),
])
def test_model(post, line, model, reason):
    line["extra"]["model"] = model
    assert reason in hs.validate_line(line, hs.lookup_many(None, [CODE])[CODE])


def test_select_and_restricted(post, line):
    post.return_value = response(dict(ROW, selectFlag4=1, select4="(化纤、人发)"))
    rule, = hs.lookup(None, code=CODE)
    assert hs.validate_line(line, rule) == ""
    line["extra"]["model"] = "0|0|羊毛|20|||"
    assert "制作材料" in hs.validate_line(line, rule)
    post.return_value = response(dict(skuCode=CODE, skuName="人发制假发", restrictedC="1"))
    assert "限制出口" in hs.validate_line(line, hs.lookup(None, code=CODE)[0])


@pytest.mark.parametrize("fields,reason", [
    (dict(unitLegalFirst="011"), "第一法定单位"),
    (dict(qtyLegalFirst="0.5"), "净重"), (dict(qtyLegalFirst="NaN"), "大于零"),
    (dict(qtyLegalFirst="0"), "大于零"), (dict(qtyLegalFirst="0.400001"), "小数"),
    (dict(knockdownUnit="035"), "成交单位"),
    (dict(unitLegalSecond="011", qtyLegalSecond="2"), "无需填写"),
])
def test_quantities(post, line, fields, reason):
    line["extra"].update(fields)
    assert reason in hs.validate_line(line, hs.lookup(None, code=CODE)[0])


def test_second_unit(post, line):
    post.return_value = response(dict(ROW, unitLegalSecondCode="011", unitLegalSecond="件"))
    rule, = hs.lookup(None, code=CODE)
    assert "第二法定单位" in hs.validate_line(line, rule)
    line["extra"].update(unitLegalSecond="011", qtyLegalSecond="3")
    assert "成交单位" in hs.validate_line(line, rule)
    line["extra"]["qtyLegalSecond"] = "2"
    assert hs.validate_line(line, rule) == ""


def test_lookup_failures_are_safe(post):
    for data in ({"success": False, "msg": "sensitive"}, response("sensitive"),
                 response(dict(ROW, restrictedC=None)), response(dict(ROW, element3=""))):
        post.return_value = data
        with pytest.raises(hs.LookupFailure) as error:
            hs.lookup(None, code=CODE)
        assert "sensitive" not in str(error.value)
    post.side_effect = ValueError("sensitive")
    with pytest.raises(hs.LookupFailure) as error:
        hs.lookup(None, code=CODE)
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("first", [0, 1])
def test_conflicting_exact_matches_never_authorize(post, first):
    post.return_value = response(dict(ROW, restrictedC=first), dict(ROW, restrictedC=1-first))
    with pytest.raises(hs.LookupFailure, match="不一致"):
        hs.lookup_many(None, [CODE])
