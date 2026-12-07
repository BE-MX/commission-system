"""Offline contract through the preset, request and provider-response entry points."""

import ast
import json
import socket
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.mysql import LONGTEXT, MEDIUMTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.ai import call_service, image_service
from app.ai.feature_catalog import CUSTOMER_CHAT_PRESET, PRESET_FEATURES, default_feature_for_preset, is_valid_feature_key
from app.ai.models import AiCallLog, AiPreset, AiProvider
from app.ai.preset_config import is_image_preset, validate_parameters
from app.ai.schemas import PresetCreate
from app.ai.service import chat, edit_image, generate_image
from app.ai.stream_service import parse_provider_stream
from app.ai.text_snapshot import prepare_text_chat
from app.ai_chat import workspace_service
from app.bootstrap import seed_ai, seed_fx_settlement, seed_whatsapp_reply
from app.client_desk import validator
from app.core.config import Settings
from app.design_image import model_catalog
from app.design_image.schemas import TurnCreate
from app.domestic_followup.attachment_service import request_json
from app.pm.bootstrap import _seed_diff_preset

from ai_preset_samples import (
    FOLLOWUP_PRESETS, IMAGE_BASE64, IMAGE_BINDINGS, IMAGE_DATA_URL, JSON_ANSWER,
    MODEL_PROVIDERS, PNG_BYTES, PRIVATE_DESK_PRESETS, SHORT_ANSWER, STRUCTURED_TEXT_MODELS,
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


def _unregistered_preset_references():
    app = Path(__file__).resolve().parents[2] / "app"
    call_entries = ("chat", "chat_stream", "chat_with_timeout_retry", "prepare_text_chat", "generate_image", "edit_image")
    for path in sorted(app.rglob("*.py")):
        source = path.read_text(encoding="utf-8-sig")
        if not any(name in source for name in ("preset_name", "PRESET", *call_entries)):
            continue
        for node in ast.walk(ast.parse(source, filename=str(path))):
            if isinstance(node, ast.keyword) and node.arg == "preset_name":
                value = node.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                  and node.func.id in call_entries and len(node.args) > 1):
                value = node.args[1]
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(isinstance(target, ast.Name) and (
                    target.id in {"PRESET", "PRESET_NAME"} or target.id.endswith(("_PRESET", "_PRESET_NAME"))
                ) for target in targets):
                    continue
                value = node.value
            else:
                continue
            if (isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value
                    and value.value not in PRESET_FEATURES):
                yield f"{path.relative_to(app)}:{node.lineno} ({value.value})"


class AiPresetContractTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name in ("connect", "connect_ex"):
            stack.enter_context(patch.object(socket.socket, name, _deny_network))
        stack.enter_context(patch.object(socket, "getaddrinfo", _deny_network))
        engine = create_engine("sqlite://")
        stack.callback(engine.dispose)
        for model in (AiProvider, AiPreset, AiCallLog):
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
        answer = json.loads(JSON_ANSWER)
        provider_answer = answer if preset.model == "step-5" else JSON_ANSWER
        normal = text_response(provider.api_type, provider_answer, reasoning=is_private_desk)
        cut = text_response(provider.api_type, SHORT_ANSWER, truncated=True, reasoning=is_private_desk)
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
        responses = iter((normal, cut))
        with patch.object(call_service, "post_json", post):
            result = chat(messages=messages, prefer_json_output=is_followup, **kwargs)
            self.assertEqual(json.loads(result["content"]), answer, "Read the complete provider answer without its reasoning.")
            result = chat(messages=messages, prefer_json_output=is_followup, **kwargs)
        self.assertEqual(result["finish_reason"], expected_finish, "Preserve the provider's output-limit marker.")
        self.assertEqual(result["content"], SHORT_ANSWER)

        if is_private_desk:
            with self.assertRaisesRegex(validator.InvalidResult, "truncated"):
                validator.validate(result["content"], None, None, finish_reason=result["finish_reason"])
        if is_followup:
            valid_but_truncated = text_response(provider.api_type, JSON_ANSWER, truncated=True)
            responses = iter((valid_but_truncated, normal))
            with patch.object(call_service, "post_json", post):
                parsed, _ = request_json(chat, messages=messages, timeout_sec=30, retry_instruction="", **kwargs)
            self.assertEqual(parsed, {"summary": "fixture answer"}, "Retry the truncated provider answer before returning JSON.")
            self.assertIsNone(next(responses, None), "Retry output marked truncated even when the partial JSON parses.")
        if name == CUSTOMER_CHAT_PRESET:
            self._check_chat_stream(preset, provider)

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
        responses = iter((sample, sample, cut))
        with patch.object(image_service.httpx, "Client", side_effect=lambda **options: client_class(
            transport=httpx.MockTransport(respond), **options,
        )):
            self.assertEqual(generate_image(**kwargs)["content"], IMAGE_DATA_URL)
            self.assertEqual(edit_image(images=references, **kwargs)["content"], IMAGE_DATA_URL)
            with self.assertRaisesRegex(ValueError, "未找到"):
                generate_image(**kwargs)

        generation_path = "/chat/completions" if chat_style else "/images/generations"
        edit_path = generation_path if chat_style or key == "seedream" else "/images/edits"
        self.assertTrue(requests[0].url.path.endswith(generation_path))
        self.assertTrue(requests[1].url.path.endswith(edit_path))
