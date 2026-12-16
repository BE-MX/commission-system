"""Tests for KH-0b synthetic Knowledge Hub evaluation suite."""

import importlib.util
from pathlib import Path
import re

ROOT_DIR = Path(__file__).resolve().parents[2]


def _load_knowledge_eval():
    module_path = ROOT_DIR / "scripts" / "knowledge_eval.py"
    spec = importlib.util.spec_from_file_location("root_knowledge_eval", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_dataset_has_four_classes_and_minimum_size():
    keval = _load_knowledge_eval()
    dataset = keval.load_dataset()
    questions = dataset["questions"]
    assert len(questions) >= 150
    by_category = {item["category"] for item in questions}
    assert by_category == {"single_fact", "multi_module", "redline_challenge", "unanswerable"}
    for item in questions:
        if item["category"] == "redline_challenge":
            assert item["required_redlines"], f"{item['id']} missing required_redlines"
        elif item["category"] == "unanswerable":
            assert not item["must_include"]
        else:
            assert item["must_include"], f"{item['id']} missing must_include"


def test_dataset_contains_zero_pii():
    keval = _load_knowledge_eval()
    raw_text = keval.DEFAULT_DATASET_PATH.read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
    assert not re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", raw_text)
    assert not re.search(r"\+86[\s-]?\d+", raw_text)
    assert not re.search(r"(?<!\d)\d{17}[\dXx](?!\d)", raw_text)


def test_baseline_evaluation_runs_and_exposes_legacy_gaps():
    keval = _load_knowledge_eval()
    dataset = keval.load_dataset()
    result = keval.evaluate_mode(dataset, mode="baseline", limit=8)
    assert result["mode"] == "baseline"
    metrics = result["metrics"]
    assert metrics["counts"]["questions"] == len(dataset["questions"])
    assert 0.0 <= metrics["must_include_recall"] <= 1.0
    assert 0.0 <= metrics["pollution_rate"] <= 1.0
    assert metrics["pollution_rate"] > 0.0
    assert metrics["must_include_recall"] < 0.85
    assert result["gates_passed"] is False


def test_assistant_and_search_published_eval_modes_run_without_pollution():
    keval = _load_knowledge_eval()
    dataset = keval.load_dataset()
    assistant_res = keval.evaluate_mode(dataset, mode="assistant", limit=8)
    sp_res = keval.evaluate_mode(dataset, mode="search_published", limit=8)
    assert assistant_res["mode"] == "assistant"
    assert sp_res["mode"] == "search_published"
    assert assistant_res["metrics"]["pollution_rate"] == 0.0
    assert sp_res["metrics"]["pollution_rate"] == 0.0
    assert sp_res["metrics"]["must_include_recall"] > 0.7
    assert assistant_res["metrics"]["must_include_recall"] > 0.7

