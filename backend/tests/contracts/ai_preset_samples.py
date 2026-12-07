"""Sanitized bindings for presets provisioned in AI management, plus wire samples."""

from base64 import b64encode


FOLLOWUP_PRESETS = frozenset({
    "domestic_followup_parse", "domestic_followup_insights",
    "domestic_followup_strategy", "domestic_followup_audio_organize",
})
PRIVATE_DESK_PRESETS = frozenset({"client_desk_daily", "client_desk_unlinked"})
STRUCTURED_TEXT_MODELS = {
    "stepfun": ("step-5", {"reasoning_effort": "low"}),
    "deepseek": ("deepseek-flash", {"thinking": {"type": "disabled"}}),
}

# Preset names are public configuration keys. These providers have no credentials.
# Where an operator-owned binding is unknown, the suite uses a protocol sample.
IMAGE_BINDINGS = {
    "design_image_generation": ("team-images", "gpt-image-2", {}),
    "design_image_generation_GPT_image_25": ("openlux", "gpt-image-2.6-sunburst-c", {}),
    "design_image_generation_grok_image_2": ("openlux", "grok-imagine-image-2.0", {"size_parameter": "aspect_ratio"}),
    "design_image_generation_nano_banana_pro": ("team-images", "gemini-3-pro-image", {"api_style": "chat"}),
    "design_image_generation_nano_banana_2": ("team-images", "gemini-3.1-flash-image", {"api_style": "chat"}),
    "jiemng": ("seedream", "doubao-seedream-5-5-261028", {"studio": {"enabled": True}}),
    "contract_studio_custom": ("default", "fixture-next-model", {"studio": {"enabled": True}}),
    "swatch_image_generation": ("team-images", "gpt-image-2", {"test_mode": "image"}),
    "customer_image_generation": ("team-images", "gpt-image-2", {"test_mode": "image"}),
    "expo_wig_composite": ("team-images", "gpt-image-2", {"test_mode": "image"}),
    "expo_scene_generation": ("team-images", "gpt-image-2", {"test_mode": "image"}),
    "expo_beautify": ("team-images", "gpt-image-2", {"test_mode": "image"}),
}
STUDIO_PRESETS = frozenset({
    "design_image_generation", "design_image_generation_GPT_image_25",
    "design_image_generation_grok_image_2", "design_image_generation_nano_banana_pro",
    "design_image_generation_nano_banana_2", "jiemng", "contract_studio_custom",
})

MODEL_PROVIDERS = {
    "default": ("Contract OpenAI", "openai", "https://vendor.example/v1"),
    "anthropic": ("TeamRouter-Chat", "anthropic", "https://messages.example/v1"),
    "stepfun": ("StepFun", "openai", "https://api.stepfun.com/v1"),
    "deepseek": ("DeepSeek", "openai", "https://api.deepseek.com"),
    "team-images": ("TeamRouter Images", "openai", "https://api.teamorouter.cn/v1"),
    "openlux": ("Openlux", "openai", "https://api.openlux.ai/v1"),
    "seedream": ("Seedream", "openai", "https://ark.cn-beijing.volces.com/api/v3/images/generations"),
}

JSON_ANSWER = '{"summary":"fixture answer"}'
SHORT_ANSWER = '{"summary":'
PNG_BYTES = bytes.fromhex("89504e470d0a1a0a") + b"contract image"
IMAGE_BASE64 = b64encode(PNG_BYTES).decode("ascii")
IMAGE_DATA_URL = f"data:image/png;base64,{IMAGE_BASE64}"


def text_response(api_type, content, *, truncated=False, reasoning=False):
    if api_type == "anthropic":
        return {
            "content": [{"type": "text", "text": content}],
            "stop_reason": "max_tokens" if truncated else "end_turn",
            "usage": {"input_tokens": 5, "output_tokens": 7},
        }
    message = {"content": content}
    if reasoning:
        message["reasoning_content"] = "provider reasoning is separate from the answer"
    return {
        "choices": [{"message": message, "finish_reason": "length" if truncated else "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
    }
