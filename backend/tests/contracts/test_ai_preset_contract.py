"""Offline contract through the preset, request and provider-response entry points."""

import json
import socket
import unittest
from contextlib import ExitStack
from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.mysql import LONGTEXT, MEDIUMTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.ai import call_service, image_service, stream_service
from app.ai.feature_catalog import CUSTOMER_CHAT_PRESET, PRESET_FEATURES, default_feature_for_preset, is_valid_feature_key
from app.ai.models import AiCallLog, AiPreset, AiProvider
from app.ai.preset_config import is_image_preset, validate_parameters
from app.ai.schemas import PresetCreate
from app.ai.service import chat, chat_stream, create_preset, edit_image, generate_image, update_preset
from app.ai.stream_service import parse_provider_stream
from app.ai.text_snapshot import prepare_text_chat
from app.ai_chat import workspace_service
from app.bootstrap import seed_ai, seed_fx_settlement, seed_whatsapp_reply
from app.client_desk import validator
from app.client_desk.unlinked import core as unlinked_desk
from app.core.config import Settings
from app.design_image import model_catalog
from app.design_image.schemas import TurnCreate
from app.domestic_followup import collaboration_models  # noqa: F401 - registers the insight task foreign key
from app.domestic_followup import insight_generation
from app.domestic_followup.attachment_service import request_json
from app.domestic_followup.insight_models import DomesticFollowupInsight, DomesticFollowupInsightSnapshot
from app.pm.bootstrap import _seed_diff_preset

from ai_preset_references import preset_references
from ai_preset_samples import (
    FOLLOWUP_PRESETS, IMAGE_BASE64, IMAGE_BINDINGS, IMAGE_DATA_URL, JSON_ANSWER,
    MODEL_PROVIDERS, PNG_BYTES, PRIVATE_DESK_PRESETS, REASONING_ONLY, SHORT_ANSWER, STRUCTURED_TEXT_MODELS,
    STUDIO_PRESETS, text_response,
)


@compiles(BigInteger, "sqlite")
def _sqlite_integer(type_, compiler, **kwargs):
    return "INTEGER"


@compiles(LONGTEXT, "sqlite")
@compiles(MEDIUMTEXT, "sqlite")
def _sqlite_text(type_, compiler, **kwargs):
    return "TEXT"


def _deny_network(*args, **kwargs):
    raise AssertionError("AI preset contract attempted a real network call. Use a local response sample.")


APP_DIR = Path(__file__).resolve().parents[2] / "app"


def _unregistered_preset_references(app: Path = APP_DIR):
    for path in sorted(app.rglob("*.py")):
        source = path.read_text(encoding="utf-8-sig")
        searchable = source.lower()
        if not any(name in searchable for name in ("preset", "chat", "delegate", "_invoke_ai", "generate_image", "edit_image")):
            continue
        relative = path.relative_to(app.parent).with_suffix("")
        module = ".".join(relative.parts)
        for line, name in preset_references(source, module):
            if not default_feature_for_preset(name):
                yield f"{path.relative_to(app)}:{line} ({name})"


class PresetReferencesTest(unittest.TestCase):
    def test_settings_reject_unregistered_preset_defaults(self):
        relative = Path("core/config.py")
        source = (APP_DIR / relative).read_text(encoding="utf-8-sig").rstrip()
        with TemporaryDirectory() as directory:
            app = Path(directory) / "app"
            config = app / relative
            config.parent.mkdir(parents=True)
            config.write_text(source, encoding="utf-8")
            self.assertEqual(list(_unregistered_preset_references(app)), [])

            config.write_text(source + '''

class ReviewSettings:
    NEW_LEAK_PRESET_NAME: str = "unregistered_in_settings"
    ANOTHER_LEAK_PRESET = "unregistered_short_suffix"
''', encoding="utf-8")
            line = len(source.splitlines())
            self.assertEqual(list(_unregistered_preset_references(app)), [
                f"{relative}:{line + 3} (unregistered_in_settings)",
                f"{relative}:{line + 4} (unregistered_short_suffix)",
            ])

    def test_detects_literals_in_ai_calls_and_configuration(self):
        source = '''
from app.ai import service as ai_service
from app.ai.service import chat as ask
from app.ai.models import AiPreset as Preset
from app.insight.ai_helpers import _try_invoke_ai
from app.domestic_followup import attachment_service
from app.training.draft_service import _chat_json
from sqlalchemy import Column
PRESET = "constant"
ai_service.chat(db, PRESET, messages)
ask(db, preset_name="when_true" if flag else "when_false")
ai_service.delegate(db, "delegate", task)
_try_invoke_ai(db, "insight", prompt)
_chat_json(db, "wrapped", messages)
attachment_service.request_json(ask, preset_name="retry")
db.query(Preset).filter(Preset.preset_name == "queried")
db.query(Preset).filter(Preset.preset_name.in_(["first", "second"]))
DEFAULT = {"ai_preset": "configured"}
class Model:
    ai_preset = Column(String(64), default="column_default")
'''
        self.assertCountEqual([name for _, name in preset_references(source, "app.sample")], [
            "constant", "when_true", "when_false", "delegate", "insight", "wrapped",
            "retry", "queried", "first", "second", "configured", "column_default",
        ])

    def test_excludes_unrelated_names_and_accepts_studio_enrollment(self):
        source = '''
from app.ai.service import generate_image
from some_local_module import chat
DATE_PRESET = "last_30_days"
chat(room, "general", preset_name="room_layout")
def unrelated(generate_image):
    generate_image(canvas, "color_palette")
STUDIO_PRESET = "design_image_generation_custom"
generate_image(db, STUDIO_PRESET, prompt)
'''
        names = [name for _, name in preset_references(source, "app.sample")]
        self.assertEqual(names, ["design_image_generation_custom"])
        self.assertEqual(default_feature_for_preset(names[0]), "design_image")


class AiPresetContractTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name in ("connect", "connect_ex"):
            stack.enter_context(patch.object(socket.socket, name, _deny_network))
        stack.enter_context(patch.object(socket, "getaddrinfo", _deny_network))
        engine = create_engine("sqlite://")
        stack.callback(engine.dispose)
        for model in (AiProvider, AiPreset, AiCallLog, DomesticFollowupInsightSnapshot, DomesticFollowupInsight):
            model.__table__.create(engine)
        self.db = stack.enter_context(Session(engine))
        stack.enter_context(patch.object(call_service, "settle_call_log_cost"))
        stack.enter_context(patch.object(image_service, "settle_call_log_cost"))
        stack.enter_context(patch.object(image_service, "get_settings", return_value=Settings(_env_file=None)))
        self.providers = {}
        for key, (name, api_type, api_base) in MODEL_PROVIDERS.items():
            provider = AiProvider(name=name, provider_type="direct", api_type=api_type,
                                  api_base=api_base, extra_headers={"Authorization": "fixture"},
                                  is_enabled=True, timeout_sec=30)
            self.db.add(provider)
            self.providers[key] = provider
        self.db.commit()

    def _load_presets(self):
        with patch.object(seed_ai, "_auto_create_preset", wraps=seed_ai._auto_create_preset) as seed:
            self._run_bootstrap()
        seeded = {preset.preset_name: preset for preset in self.db.query(AiPreset)}
        attempted = {call.kwargs["preset_name"] for call in seed.call_args_list}
        self.assertFalse(attempted - seeded.keys(), "A built-in preset failed to seed with the fixture providers.")
        self.assertFalse(seeded.keys() - PRESET_FEATURES.keys(),
                         "Register new seeded presets in app.ai.feature_catalog.")
        return self._complete_profile_bindings(seeded)

    def _run_bootstrap(self):
        with ExitStack() as stack:
            for module in (seed_ai, seed_fx_settlement, seed_whatsapp_reply):
                stack.enter_context(patch.object(module, "SessionLocal", self._session_factory))
            stack.enter_context(patch("app.core.config.get_settings", return_value=Settings(
                _env_file=None, FACTORY_INBOUND_ENABLED=True,
            )))
            seed_ai.auto_init_ai_presets()
            _seed_diff_preset()

    def _complete_profile_bindings(self, seeded):
        names = set(PRESET_FEATURES) | IMAGE_BINDINGS.keys()
        # This catalog entry is a local OCR capability and has no provider response.
        names.remove("domestic_followup_ocr")
        for name in sorted(names):
            row = seeded.get(name)
            binding = IMAGE_BINDINGS.get(name)
            if name == CUSTOMER_CHAT_PRESET:
                binding = ("anthropic", "claude-fable-5-2", {})
            if name == "contract_studio_custom":
                key, model, parameters = binding
                initial_model = "fixture-before-switch"
                row = create_preset(self.db, {
                    "preset_name": name, "model": initial_model, "feature_key": "design_image",
                    "provider_id": self.providers[key].id, "parameters": deepcopy(parameters),
                })
                update_preset(self.db, row.id, {"model": model})
                self.assertIsNone(model_catalog.configured_model_row(self.db, initial_model))
                continue
            if name == "swatch_image_generation":
                binding = ("team-images", "gpt-image-2", {"test_mode": "text"})
            if row is None:
                row = AiPreset(preset_name=name, model="gpt-4o", parameters={"max_tokens": 1024},
                               provider_id=self.providers["default"].id)
                self.db.add(row)
            if binding is not None:
                key, model, parameters = binding
                row.model = model
                row.provider_id = self.providers[key].id
                row.parameters = {**(row.parameters or {}), **deepcopy(parameters)}
            # Seed intentionally disables WhatsApp reply until configuration is approved.
            # Exercise the interface it uses when enabled, solely in this fixture.
            row.is_enabled = True
        self.db.commit()
        return self.db.query(AiPreset).order_by(AiPreset.preset_name).all()

    def _session_factory(self):
        return Session(self.db.get_bind())

    def test_registered_presets_accept_their_model_and_parse_provider_samples(self):
        for preset in self._load_presets():
            if preset.preset_name in FOLLOWUP_PRESETS | PRIVATE_DESK_PRESETS:
                for provider, (model, expected_options) in STRUCTURED_TEXT_MODELS.items():
                    with self.subTest(preset=preset.preset_name, model=model):
                        preset.model = model
                        preset.provider_id = self.providers[provider].id
                        self.db.flush()
                        self._check_request(preset)
                        self._check_text(preset, expected_options)
                continue
            with self.subTest(preset=preset.preset_name, model=preset.model):
                self._check_request(preset)
                if preset.preset_name in IMAGE_BINDINGS or is_image_preset(preset):
                    self.assertIn(preset.preset_name, IMAGE_BINDINGS, "Add an offline response sample for this image preset.")
                    self.assertTrue(is_image_preset(preset), "Register this preset as an image preset in AI management.")
                    self._check_image(preset)
                else:
                    self._check_text(preset)
        self.assertEqual(list(_unregistered_preset_references()), [],
                         "Register each business preset in app.ai.feature_catalog.PRESET_FEATURES.")

    def _check_request(self, preset):
        data = PresetCreate.model_validate({
            "preset_name": preset.preset_name, "model": preset.model, "provider_id": preset.provider_id,
            "parameters": preset.parameters,
            "feature_key": default_feature_for_preset(preset.preset_name) or "design_image",
        })
        self.assertEqual(data.model, preset.model)
        self.assertTrue(is_valid_feature_key(data.feature_key), "Use a feature defined in the AI catalog.")
        validate_parameters(data.parameters)
        if preset.preset_name not in STUDIO_PRESETS:
            return
        choices = {option["id"]: option for option in model_catalog.public_model_options(self.db)}
        self.assertTrue(choices.get(preset.preset_name, {}).get("available"),
                        "Studio must publish the configured preset. Remove any fixed provider/model list.")
        for selector in (preset.preset_name, preset.model):
            request = TurnCreate(request_id="offline", prompt="Offline image", model=selector)
            row = model_catalog.configured_model_row(self.db, request.model)
            self.assertIsNotNone(row, "Studio request must resolve the published preset and its existing model alias.")
            self.assertEqual(row[1].model, preset.model)

    def _check_text(self, preset, expected_options=None):
        provider = self.db.get(AiProvider, preset.provider_id)
        name = preset.preset_name
        messages = [{"role": "user", "content": "Return the offline fixture."}]
        is_private_desk = name in PRIVATE_DESK_PRESETS
        is_followup = name in FOLLOWUP_PRESETS
        snapshot = prepare_text_chat(self.db, name, 4000, structured_json=True) if is_private_desk else None
        answer = self._desk_answer(name) if is_private_desk else json.loads(JSON_ANSWER)
        provider_answer = answer if preset.model == "step-5" else json.dumps(answer)
        normal = text_response(provider.api_type, provider_answer,
                               reasoning="Independent reasoning" if is_private_desk else None)
        cut = text_response(provider.api_type, SHORT_ANSWER, truncated=True)
        expected_finish = "max_tokens" if provider.api_type == "anthropic" else "length"

        def post(url, *, body, **kwargs):
            self.assertEqual(body["model"], preset.model, "The provider request must use the configured model identifier.")
            suffix = "/messages" if provider.api_type == "anthropic" else "/chat/completions"
            self.assertTrue(url.endswith(suffix), "Send this preset using its configured provider protocol.")
            if expected_options:
                self.assertEqual(body.get("response_format"), {"type": "json_object"},
                                 f"{preset.model} needs JSON mode. Register this provider/model pair in preset_config.")
                for key, value in expected_options.items():
                    self.assertEqual(body.get(key), value, f"Set {key} for {preset.model} to leave room for complete JSON.")
            return next(responses)

        kwargs = dict(db=self.db, preset_name=name, caller_module="ai_preset_test",
                      trusted_text_snapshot=snapshot)
        if name == insight_generation.INSIGHT_PRESET:
            with patch.object(call_service, "post_json", post):
                responses = self._followup_insight_responses(provider, preset.model)
                self._run_followup_insights()
                self.assertIsNone(next(responses, None), "Both insight paths must retry a truncated response.")
            return
        if name == "swatch_image_generation":
            responses = iter((text_response(provider.api_type, IMAGE_DATA_URL), cut))
            with patch.object(call_service, "post_json", post):
                self.assertEqual(chat(messages=messages, **kwargs)["content"], IMAGE_DATA_URL)
                self.assertEqual(chat(messages=messages, **kwargs)["finish_reason"], expected_finish)
            return
        responses = iter((normal, cut))
        with patch.object(call_service, "post_json", post):
            result = chat(messages=messages, prefer_json_output=is_followup, **kwargs)
            self.assertEqual(json.loads(result["content"]), answer, "Read the complete provider answer without its reasoning.")
            if is_private_desk:
                self._check_desk_answer(name, result)
            result = chat(messages=messages, prefer_json_output=is_followup, **kwargs)
        self.assertEqual(result["finish_reason"], expected_finish, "Preserve the provider's output-limit marker.")
        self.assertEqual(result["content"], SHORT_ANSWER)

        if is_private_desk:
            with self.assertRaisesRegex(validator.InvalidResult, "truncated"):
                validator.validate(result["content"], None, None, finish_reason=result["finish_reason"])
            responses = iter((self._reasoning_truncation(provider, preset.model),))
            with patch.object(call_service, "post_json", post):
                reasoning_only = chat(messages=messages, **kwargs)
            self.assertTrue(reasoning_only["reasoning_emitted"])
            with self.assertRaisesRegex(validator.InvalidResult, "truncated"):
                validator.validate(reasoning_only["content"], None, None, finish_reason=reasoning_only["finish_reason"])
        if is_followup:
            valid_but_truncated = text_response(provider.api_type, JSON_ANSWER, truncated=True)
            responses = iter((valid_but_truncated, normal))
            with patch.object(call_service, "post_json", post):
                parsed, _ = request_json(chat, messages=messages, timeout_sec=30, retry_instruction="", **kwargs)
            self.assertEqual(parsed, {"summary": "fixture answer"}, "Retry the truncated provider answer before returning JSON.")
            self.assertIsNone(next(responses, None), "Retry output marked truncated even when the partial JSON parses.")
        if name == CUSTOMER_CHAT_PRESET:
            self._check_chat_stream(preset, provider)

    def _reasoning_truncation(self, provider, model):
        return text_response(provider.api_type, "" if model == "step-5" else None,
                             truncated=True, reasoning=REASONING_ONLY)

    def _desk_answer(self, name):
        if name == "client_desk_unlinked":
            return {"is_business_lead": True, "intent_stage": "quoting", "urgency": "low",
                    "one_line_summary": "Buyer requested information", "cites": ["M-1"]}
        return {"brief_md": "Buyer requested information", "grade_hint": None, "recheck": None, "suggestion": {
            "priority": "medium", "reason": "Waiting for a reply", "strategy": "Check evidence",
            "check_before_reply": [], "talking_points": [], "draft_message": "May I check?", "cites": ["M-1"],
        }}

    def _check_desk_answer(self, name, result):
        refs = {"M-1": {"text": "Can you confirm?", "source": "whatsapp", "event_key": "fixture-event"}}
        if name == "client_desk_unlinked":
            parsed = unlinked_desk.validate_daily(result["content"], refs)
            self.assertEqual(parsed["intent_stage"], "quoting")
        else:
            pack = SimpleNamespace(refs=refs, tags={}, messages=[])
            parsed = validator.validate(result["content"], pack, date(2026, 12, 1),
                                        finish_reason=result["finish_reason"])
            self.assertEqual(parsed["suggestion"]["cites"][0]["event_key"], "fixture-event")

    def _followup_insight_responses(self, provider, model):
        internal = {"items": [{"category": "common", "theme_key": "obstacle:pricing",
                               "title": "Internal", "body": "Check evidence", "evidence_followup_ids": [1]}]}
        public = {"items": [{"theme_key": "obstacle:pricing", "title": "Public",
                             "body": "Observe {customer_count}", "suggested_action": "Review"}]}
        return iter((self._reasoning_truncation(provider, model), text_response(provider.api_type, json.dumps(internal)),
                     self._reasoning_truncation(provider, model), text_response(provider.api_type, json.dumps(public))))

    def _run_followup_insights(self):
        day = date(2026, 12, 1)
        snapshot = DomesticFollowupInsightSnapshot(
            scope="company", status="queued", trigger="weekly", period_start=day, period_end=day,
        )
        self.db.add(snapshot)
        self.db.commit()
        context = [{"id": number, "customer_id": number, "version": 1,
                    "obstacles": ["pricing"], "state_changes": [], "items": []} for number in range(1, 4)]
        with (
            patch.object(insight_generation, "_record_context", return_value=([], context)),
            patch.object(insight_generation.insight_evidence, "won_customer_ids", return_value=set()),
            patch.object(insight_generation.config_service, "get_config", return_value={"insight_generation_enabled": True}),
            patch.object(insight_generation.dict_service, "load_values", return_value={
                insight_generation.DICT_OBSTACLE: ["pricing"], insight_generation.DICT_CATEGORY: [],
                insight_generation.DICT_STATE_CHANGE: [], insight_generation.DICT_CHANNEL: [],
                insight_generation.DICT_RESULT: [],
            }),
        ):
            self.assertTrue(insight_generation.generate_snapshot(self.db, snapshot.id),
                            "Insights must use the configured JSON request and retry output-limit responses.")
        row = self.db.query(DomesticFollowupInsight).filter_by(snapshot_id=snapshot.id).one()
        self.assertEqual(row.title, "Internal")
        self.assertEqual(row.public_summary["body"], "Observe 3")

    def _check_chat_stream(self, preset, provider):
        self.assertTrue(workspace_service._available(preset, provider, set()), "Publish the configured customer chat preset.")
        data = [
            {"type": "message_start", "message": {"model": preset.model, "usage": {"input_tokens": 5}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Answer"}},
        ]
        for stop_reason in ("end_turn", "max_tokens"):
            events = [*data, {"type": "message_delta", "delta": {"stop_reason": stop_reason}}, {"type": "message_stop"}]
            parsed = list(parse_provider_stream(provider.api_type, ("data: " + json.dumps(event) for event in events)))
            self.assertIn({"type": "delta", "text": "Answer"}, parsed)
            self.assertEqual(parsed[-1]["finish_reason"], stop_reason)
        interrupted = list(parse_provider_stream(provider.api_type, ("data: " + json.dumps(event) for event in data)))
        self.assertEqual(interrupted[-1]["code"], "stream_incomplete")

    def test_database_custom_chat_after_model_switch_uses_openai_stream(self):
        preset = create_preset(self.db, {
            "preset_name": "operator_chat_example", "feature_key": "ai_chat", "model": "old-messages-model",
            "provider_id": self.providers["anthropic"].id, "parameters": {"chat": {"enabled": True}},
        })
        preset = update_preset(self.db, preset.id, {"model": "new-openai-model", "provider_id": self.providers["default"].id})
        self.assertTrue(workspace_service._available(preset, self.providers["default"], set()))
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "Thinking"}}]},
            {"choices": [{"delta": {"content": "Answer"}}]},
            {"choices": [{"delta": {}, "finish_reason": "length"}]},
        ]
        lines = ["data: " + json.dumps(chunk) for chunk in chunks]

        for completed in (True, False):
            def request(factory, parser, api_type, url, headers, body):
                self.assertEqual(api_type, "openai")
                self.assertTrue(url.endswith("/chat/completions"))
                self.assertEqual(body["model"], "new-openai-model")
                self.assertIs(body["stream"], True)
                return parser(api_type, [*lines, "data: [DONE]"] if completed else lines)

            with (patch.object(stream_service, "network_events", request),
                  patch.object(stream_service, "compute_cost_fields", return_value={})):
                events = list(chat_stream(self.db, preset.preset_name, [{"role": "user", "content": "Hello"}],
                                          "ai_preset_test"))
            self.assertIn({"type": "reasoning", "text": "Thinking"}, events)
            self.assertIn({"type": "delta", "text": "Answer"}, events)
            if completed:
                self.assertEqual(events[-1]["finish_reason"], "length")
            else:
                self.assertEqual(events[-1]["code"], "stream_incomplete")

    def _check_image(self, preset):
        key, model, parameters = IMAGE_BINDINGS[preset.preset_name]
        chat_style = parameters.get("api_style") == "chat"
        sample = ({"choices": [{"message": {"images": [{"image_url": {"url": IMAGE_DATA_URL}}]}, "finish_reason": "stop"}]}
                  if chat_style else {"data": [{"b64_json": IMAGE_BASE64}]})
        cut = ({"choices": [{"message": {"content": "image output cut"}, "finish_reason": "length"}]}
               if chat_style else {"data": [{}]})
        client_class = httpx.Client
        requests = []

        def respond(request):
            requests.append(request)
            if "multipart/form-data" in request.headers["content-type"]:
                self.assertIn(model.encode(), request.content)
                self.assertIn(PNG_BYTES, request.content)
            else:
                self.assertEqual(json.loads(request.content)["model"], model)
            return httpx.Response(200, json=next(responses))

        kwargs = dict(db=self.db, preset_name=preset.preset_name, prompt="Offline image", caller_module="ai_preset_test")
        references = [{"filename": "reference.png", "content": PNG_BYTES, "content_type": "image/png"}]
        responses = iter((sample, sample, cut, cut))
        with patch.object(image_service.httpx, "Client", side_effect=lambda **options: client_class(
            transport=httpx.MockTransport(respond), **options,
        )):
            self.assertEqual(generate_image(**kwargs)["content"], IMAGE_DATA_URL)
            self.assertEqual(edit_image(images=references, **kwargs)["content"], IMAGE_DATA_URL)
            with self.assertRaisesRegex(ValueError, "未找到"):
                generate_image(**kwargs)
            with self.assertRaisesRegex(ValueError, "未找到"):
                edit_image(images=references, **kwargs)

        generation_path = "/chat/completions" if chat_style else "/images/generations"
        edit_path = generation_path if chat_style or key == "seedream" else "/images/edits"
        self.assertTrue(requests[0].url.path.endswith(generation_path))
        self.assertTrue(requests[1].url.path.endswith(edit_path))
