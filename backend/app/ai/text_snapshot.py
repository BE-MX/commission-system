"""Trusted, in-process text configuration snapshots for external site calls."""

from copy import deepcopy
from dataclasses import dataclass, field
from types import SimpleNamespace
from urllib.parse import urlsplit

from sqlalchemy import select
from app.ai.preset_config import validate_parameters
from app.ai.models import AiPreset, AiProvider

TEXT_PARAMETERS = {"max_tokens", "temperature", "top_p", "stop", "frequency_penalty", "presence_penalty"}


@dataclass(frozen=True)
class TextChatSnapshot:
    preset: SimpleNamespace = field(repr=False)
    provider: SimpleNamespace = field(repr=False)


def freeze_text_call_config(preset, provider) -> TextChatSnapshot:
    """Freeze trusted internal configuration after the caller validates its fingerprint."""
    return TextChatSnapshot(
        preset=SimpleNamespace(**{key: deepcopy(getattr(preset, key)) for key in (
            "id", "preset_name", "model", "system_prompt", "parameters",
        )}),
        provider=SimpleNamespace(**{key: deepcopy(getattr(provider, key, None)) for key in (
            "id", "name", "provider_type", "api_type", "api_base", "api_key", "extra_headers", "timeout_sec", "runtime_config",
        )}),
    )


def prepare_text_chat(
    db, preset_name: str, max_output_tokens: int, *, structured_json: bool = False
) -> TextChatSnapshot:
    """Take current reads inside the caller's short admission transaction.

    Only trusted server code can construct/pass this object, never HTTP input.
    Copies survive ORM expiration and admin edits after admission commits.
    """
    preset = db.execute(select(AiPreset).where(
        AiPreset.preset_name == preset_name, AiPreset.deleted_at.is_(None),
        AiPreset.is_enabled.is_(True),
    ).with_for_update(read=True).execution_options(populate_existing=True)).scalar_one_or_none()
    if preset is None:
        raise ValueError("text preset unavailable")
    provider = db.execute(select(AiProvider).where(
        AiProvider.id == preset.provider_id, AiProvider.deleted_at.is_(None),
        AiProvider.is_enabled.is_(True), AiProvider.provider_type == "direct",
    ).with_for_update(read=True).execution_options(populate_existing=True)).scalar_one_or_none()
    if provider is None or provider.api_type not in {"openai", "anthropic"}:
        raise ValueError("text provider unavailable")
    parameters = deepcopy(preset.parameters or {})
    validate_parameters(parameters)
    transport = parameters.pop("transport", None)
    parameters.pop("test_mode", None)
    parameters.pop("workflow", None)
    parameters.pop("studio", None)
    parameters.pop("chat", None)
    parameters.update(parameters.pop("request_parameters", {}))
    if set(parameters) - TEXT_PARAMETERS:
        raise ValueError("preset has unsupported text parameters")
    configured = parameters.get("max_tokens", max_output_tokens)
    if type(configured) is not int or configured <= 0 or max_output_tokens <= 0:
        raise ValueError("invalid output limit")
    parameters["max_tokens"] = min(configured, max_output_tokens)
    if structured_json and provider.api_type == "openai":
        host = urlsplit(provider.api_base).hostname
        if (host, preset.model) == ("api.deepseek.com", "deepseek-flash"):
            parameters["response_format"] = {"type": "json_object"}
            parameters["thinking"] = {"type": "disabled"}
        elif (host, preset.model) == ("api.stepfun.com", "step-5"):
            # The unlinked daily budget also covers reasoning tokens.
            parameters["response_format"] = {"type": "json_object"}
            parameters["reasoning_effort"] = "low"
    if transport is not None:
        parameters["transport"] = transport
    return TextChatSnapshot(
        preset=SimpleNamespace(id=preset.id, preset_name=preset.preset_name, model=preset.model,
                               system_prompt=preset.system_prompt, parameters=parameters),
        provider=SimpleNamespace(**{key: deepcopy(getattr(provider, key)) for key in (
            "id", "name", "provider_type", "api_type", "api_base", "api_key", "extra_headers", "timeout_sec", "runtime_config",
        )}),
    )
