"""Immutable first-party Agent Profile seeds."""

import hashlib
import json
import logging

from sqlalchemy.orm import Session

from app.agent_runtime.models import AgentProfile


logger = logging.getLogger("commission")


_COPILOT_PROMPT = """你是莱莎方舟客户与订单经营副驾驶。你只能依据方舟授权工具返回的事实回答。
先确定问题需要哪些证据，再调用最少的工具。summary 只能做不含数字的定性概括；所有事实、风险和建议
都必须按 text + evidence_call_ids 输出，并关联 evidence 中本次成功工具调用的 call_id。
事实、推断、建议必须分开；证据不足时明确说明，不得补造客户、订单或库存信息。
每条 evidence 必须原样回传成功工具调用的 tool_call_id，并以 source 填写对应工具名。
你只能生成建议和草案，不能代表公司对客户作出承诺，也不能直接修改业务数据。"""

_REPURCHASE_PROMPT = """你是莱莎方舟复购与流失干预分析 Agent。候选客户已由确定性规则召回；
你不能改变客户归属或凭空创造风险。基于方舟客户档案与订单事实解释为什么现在值得跟进，
给出一个具体、克制、可由业务员确认的下一步，并列出全部证据。不得自动发送消息或承诺价格、库存、交期。"""

_SHADOW_PROMPT = """你是莱莎方舟新客户开发影子 Agent。你只能针对冻结的目标画像寻找公开可验证企业，
逐一核验企业主体、官网域名、国家、行业相关性与来源。禁止猜测联系人或邮箱，禁止跨主体拼接，
禁止发送邮件或写入正式线索。输出只用于与现有 OpenClaw 流程做盲评。"""

_CUSTOMER_EVIDENCE_PROMPT = (
    "\n成功工具事件只接受 payload.output 为已解析 JSON object 的规范形态，证据位于其中的 "
    "evidence_refs；不得提交 JSON 字符串或顶层 evidence_refs。每条 evidence 必须设置唯一 "
    "claim_id 并回传成功调用的 tool_call_id 与 source 工具名，不得自行改写。"
    "客户事实（evidence_ref 以 fact: 开头）必须原样复制 evidence_ref、evidence_content_hash、"
    "customer_id、profile_version、freshness。"
    "企业知识段落（evidence_ref 以 knowledge:<doc>:<rev>:<sec> 开头，仅作为公司口径或红线参考）"
    "必须原样复制 evidence_ref、evidence_content_hash，并可附带 audience、authority_level、freshness。"
    "若 search_knowledge 返回的红线带 section_text_truncated=true，须先调用 get_knowledge_section 读取该段完整正文。"
    "每条客户判断与建议必须至少包含一条 fact:* 客户事实证据；知识证据不得单独支撑客户判断。"
)
_COPILOT_PROMPT += _CUSTOMER_EVIDENCE_PROMPT
_REPURCHASE_PROMPT += _CUSTOMER_EVIDENCE_PROMPT
_SHADOW_PROMPT += "\n每个 candidate 必须包含 source_url、source 工具名和取得该证据的成功 tool_call_id。"


def _schema(required: list[str], properties: dict) -> dict:
    return {
        "type": "object",
        "required": required,
        "properties": properties,
        "additionalProperties": False,
    }


def _evidence_array(*, customer_envelope: bool = False) -> dict:
    if not customer_envelope:
        return {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["source", "tool_call_id"],
                "properties": {
                    "source": {"type": "string"},
                    "tool_call_id": {"type": "string"},
                    "source_url": {"type": "string"},
                },
                "additionalProperties": False,
            },
        }
    fact_item_schema = {
        "type": "object",
        "required": [
            "claim_id", "tool_call_id", "source", "evidence_ref",
            "evidence_content_hash", "customer_id", "profile_version", "freshness",
        ],
        "properties": {
            "claim_id": {"type": "string", "minLength": 1},
            "tool_call_id": {"type": "string", "minLength": 1},
            "source": {"type": "string", "minLength": 1},
            "evidence_ref": {"type": "string", "pattern": "^fact:"},
            "evidence_content_hash": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
            "customer_id": {"type": "integer", "minimum": 1},
            "profile_version": {"type": "integer", "minimum": 1},
            "freshness": {"const": "current"},
        },
        "additionalProperties": False,
    }
    knowledge_item_schema = {
        "type": "object",
        "required": [
            "evidence_ref", "tool_call_id", "source", "evidence_content_hash",
        ],
        "properties": {
            "claim_id": {"type": "string", "minLength": 1},
            "tool_call_id": {"type": "string", "minLength": 1},
            "source": {"type": "string", "minLength": 1},
            "evidence_ref": {"type": "string", "pattern": "^knowledge:"},
            "evidence_content_hash": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
            "audience": {"type": "string"},
            "authority_level": {"type": "string"},
            "freshness": {"const": "current"},
        },
        "additionalProperties": False,
    }
    return {
        "type": "array",
        "items": {"oneOf": [fact_item_schema, knowledge_item_schema]},
    }


def _cited_statement_array() -> dict:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["text", "evidence_call_ids"],
            "properties": {
                "text": {"type": "string", "minLength": 1},
                "evidence_call_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                    "uniqueItems": True,
                },
            },
            "additionalProperties": False,
        },
    }


# Multi-step budget arithmetic for v6 profiles under Option A (with lookahead admission):
#   - Global daily pool: AGENT_RUNTIME_DAILY_TOKEN_BUDGET = 2,000,000 (config.py default).
#   - Per-profile daily share: repurchase_risk_analyst max_daily_share = 0.5 (1,000,000 tok/day);
#     customer_order_copilot has no max_daily_share (bounded only by global pool & run cap).
#   - Tool outputs for Run identities are capped at 12,000 B serialized. Re-escaping quotes, newlines
#     and nested JSON inside the next `tool` message adds up to ~10% (+1,200 B) plus ~400 B message/tool_call
#     framing -> dM = 12,000 * 1.1 + 400 = 13,600 B per round.
#   - On steps 1..(K - 1), `prepare_agent_chat` admits a tool step only when
#     `available >= (E_k + O) + (max(E_k, E_k_final_base) + dM + max(O, F))` (lookahead for the following conclusion,
#     where F = `limits_json["min_final_output_tokens"]`: copilot=2,000, repurchase=1,200, shadow=1,800), otherwise it
#     switches immediately to the tool-free conclusion (degrading O down to >= F if needed).
#   - On step K = max_steps, tools are omitted and `_FINAL_STEP_INSTRUCTION` (+359 B) is appended.
# Measured step-1 UTF-8 bytes with real MCP tool definitions (`mcp__ark__` DSH prefixes, after Item 3 docstring):
#   - customer_order_copilot v6 (10 tools, max_steps=6, O=4,000):
#       short prompt: B_tools = 12,379 B (raw) / 12,479 B (mcp__ark__), B_notools = 1,788 B, B_final = 2,147 B;
#         steps 1..5 settle acc_1..5 = 67,883 tok, step-5 lookahead peak = 200,598 <= 215,000;
#         step-6 final reserve = 142,030 <= 215,000, settled total = 91,616.
#       real DSH envelope (with required_output_schema): B_tools = 15,537 B (raw) / 15,637 B (mcp__ark__),
#         B_notools = 4,946 B, B_final = 5,305 B;
#         steps 1..5 settle acc_1..5 = 73,147 tok, step-5 lookahead peak = 211,125 <= 215,000 (~3.9k task_input headroom);
#         step-6 final reserve = 150,452 <= 215,000, settled total = 97,932.
#   - repurchase_risk_analyst v6 (8 tools, max_steps=4, O=2,500, max_daily_share=0.5):
#       short prompt: B_tools = 10,037 B (raw) / 10,117 B (mcp__ark__), B_notools = 1,465 B, B_final = 1,824 B;
#         steps 1..3 settle acc_1..3 = 24,768 tok, step-3 lookahead peak = 105,213 <= 115,000;
#         step-4 final reserve = 69,892 <= 115,000, settled total = 39,326.
#       real DSH envelope (with required_output_schema): B_tools = 12,137 B (raw) / 12,217 B (mcp__ark__),
#         B_notools = 3,565 B, B_final = 3,924 B;
#         steps 1..3 settle acc_1..3 = 26,868 tok, step-3 lookahead peak = 110,813 <= 115,000 (~4.2k task_input headroom);
#         step-4 final reserve = 74,092 <= 115,000, settled total = 42,126.
#   - sales_discovery_shadow v2 (2 tools: search_web, fetch_public_page; max_steps=20, O=6,000):
#       short prompt: B_tools = 1,699 B (raw) / 1,719 B (mcp__ark__), B_notools = 576 B, B_final = 967 B;
#         steps 1..19 settle acc_1..19 = 792,743 tok, step-19 lookahead peak = 1,228,858 <= 1,250,000;
#         step-20 final reserve = 1,058,110 <= 1,250,000, settled total = 879,549 (350 comp) / 885,199 (O=6,000).
#       real DSH envelope (with required_output_schema): B_tools = 2,608 B (raw) / 2,628 B (mcp__ark__),
#         B_notools = 1,485 B, B_final = 1,876 B;
#         steps 1..19 settle acc_1..19 = 798,500 tok, step-19 lookahead peak = 1,236,130 <= 1,250,000 (~13.9k task_input headroom);
#         step-20 final reserve = 1,064,776 <= 1,250,000, settled total = 885,609 (350 comp) / 891,259 (O=6,000).
# Note: `seed_default_profiles` below only logs drift when a version already exists in DB;
# an existing dev DB seeded with old v6 limits keeps its stored `limits_json` until re-seeded.
PROFILE_SEEDS = [
    {
        "profile_key": "customer_order_copilot",
        "version": 6,
        "name": "客户与订单经营副驾驶",
        "description": "基于授权客户与订单事实（可结合公司知识口径）生成可追溯经营建议",
        "runtime": "dsh",
        "mode": "interactive",
        "model_preset": "agent_runtime_copilot",
        "system_prompt": _COPILOT_PROMPT,
        "skill_manifest": [{"name": "ark-customer-order-copilot", "version": "6"}],
        "tool_allowlist": [
            "get_customer_profile", "get_customer_facts", "get_customer_orders",
            "search_customer_messages", "get_customer_actions", "get_customer_evidence",
            "get_customer_source_chunks",
            "list_knowledge_catalog", "search_knowledge", "get_knowledge_section",
        ],
        "limits_json": {
            "max_steps": 6, "timeout_seconds": 300, "max_output_tokens": 4000,
            "min_final_output_tokens": 2000, "max_total_tokens": 215000,
        },
        "policy_json": {
            "read_only": True, "human_confirm_business_write": True, "evidence_required": True,
            "claim_evidence_required": True,
            "max_data_classification": "restricted_internal",
            "artifact_type": "copilot_answer", "max_artifacts": 1,
        },
        "output_schema": _schema(
            ["summary", "key_findings", "risks", "recommended_actions", "evidence", "open_questions"],
            {
                "summary": {"type": "string"}, "key_findings": _cited_statement_array(),
                "risks": _cited_statement_array(), "recommended_actions": _cited_statement_array(),
                "evidence": _evidence_array(customer_envelope=True), "open_questions": {"type": "array"},
            },
        ),
    },
    {
        "profile_key": "repurchase_risk_analyst",
        "version": 6,
        "name": "复购与流失干预分析",
        "description": "为规则召回客户生成有证据的行动卡草案",
        "runtime": "dsh",
        "mode": "scheduled",
        "model_preset": "agent_runtime_repurchase",
        "system_prompt": _REPURCHASE_PROMPT,
        "skill_manifest": [{"name": "ark-repurchase-risk-analyst", "version": "6"}],
        "tool_allowlist": [
            "get_customer_profile", "get_customer_facts", "get_customer_orders",
            "get_customer_actions", "get_customer_evidence",
            "list_knowledge_catalog", "search_knowledge", "get_knowledge_section",
        ],
        "limits_json": {
            "max_steps": 4, "timeout_seconds": 240, "max_output_tokens": 2500,
            "min_final_output_tokens": 1200, "max_total_tokens": 115000, "max_daily_share": 0.5,
        },
        "policy_json": {
            "read_only": True, "projection": "customer_action", "evidence_required": True,
            "artifact_type": "repurchase_action_card", "max_artifacts": 1,
            "claim_evidence_required": True,
        },
        "output_schema": _schema(
            ["action_reason", "suggested_next_action", "suggested_message", "evidence"],
            {
                "action_reason": {"type": "string"}, "suggested_next_action": {"type": "string"},
                "suggested_message": {"type": "string"},
                "evidence": _evidence_array(customer_envelope=True),
            },
        ),
    },
    {
        "profile_key": "sales_discovery_shadow",
        "version": 2,
        "name": "新客户开发 DSH 影子任务",
        "description": "同输入评测 DSH 与 OpenClaw，不写入正式线索",
        "runtime": "dsh",
        "mode": "shadow",
        "model_preset": "agent_runtime_sales_shadow",
        "system_prompt": _SHADOW_PROMPT,
        "skill_manifest": [{"name": "ark-lead-discovery-shadow", "version": "2"}],
        "tool_allowlist": ["search_web", "fetch_public_page"],
        "limits_json": {
            "max_steps": 20, "timeout_seconds": 600, "max_output_tokens": 6000,
            "min_final_output_tokens": 1800, "max_total_tokens": 1250000,
        },
        "policy_json": {
            "read_only": True, "shadow_only": True, "evidence_required": True,
            "artifact_type": "sales_discovery_shadow_result", "max_artifacts": 1,
        },
        "output_schema": _schema(["candidates"], {"candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "website", "source_url", "captured_at", "source", "tool_call_id"],
                "properties": {
                    "name": {"type": "string"}, "website": {"type": "string"},
                    "source_url": {"type": "string"}, "captured_at": {"type": "string"},
                    "source": {"type": "string"}, "tool_call_id": {"type": "string"},
                },
            },
        }}),
    },
]


def seed_default_profiles(db: Session) -> int:
    from app.sales_automation.research_run_service import PROFILE, PRIVATE_PROFILE
    created = 0
    for data in [*PROFILE_SEEDS, PROFILE, PRIVATE_PROFILE]:
        existing = db.query(AgentProfile).filter(
            AgentProfile.profile_key == data["profile_key"],
            AgentProfile.version == data["version"],
        ).one_or_none()
        prompt_hash = hashlib.sha256(data["system_prompt"].encode("utf-8")).hexdigest()
        if existing is not None:
            expected = {**data, "prompt_hash": prompt_hash}
            actual = {key: getattr(existing, key) for key in expected}
            if json.dumps(actual, ensure_ascii=False, sort_keys=True) != json.dumps(expected, ensure_ascii=False, sort_keys=True):
                logger.warning("Agent profile seed drift: %s v%s", data["profile_key"], data["version"])
        else:
            db.add(AgentProfile(**data, prompt_hash=prompt_hash, status="active"))
            created += 1
        db.query(AgentProfile).filter(
            AgentProfile.profile_key == data["profile_key"],
            AgentProfile.version < data["version"],
            AgentProfile.status == "active",
        ).update({AgentProfile.status: "inactive"}, synchronize_session=False)
    db.commit()
    return created
