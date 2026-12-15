"""BYOK model provider presets for v1.0 (DeepSeek API + MiniMax Coding Plan Anthropic + Custom)."""

from __future__ import annotations

PROVIDER_PRESETS: list[dict] = [
    {
        "providerType": "deepseek",
        "label": "DeepSeek API",
        "protocol": "openai",
        "defaultBaseUrl": "https://api.deepseek.com/v1",
        "alternateBaseUrls": [],
        "recommendedModels": ["deepseek-chat", "deepseek-reasoner"],
        "defaultModelId": "deepseek-chat",
        "capabilities": ["text", "reasoning"],
        "docUrl": "https://api-docs.deepseek.com/",
        "notes": "OpenAI 兼容协议，填入 DeepSeek API Key 即可使用。",
    },
    {
        "providerType": "minimax_coding",
        "label": "MiniMax Coding Plan (Anthropic 协议)",
        "protocol": "anthropic",
        "defaultBaseUrl": "https://api.minimaxi.com/anthropic",
        "alternateBaseUrls": ["https://api.minimax.io/anthropic"],
        "recommendedModels": ["MiniMax-M2.5", "MiniMax-M2.1", "MiniMax-M4"],
        "defaultModelId": "MiniMax-M2.5",
        "capabilities": ["text", "reasoning"],
        "docUrl": "https://platform.minimax.cn/docs/api-reference/text-anthropic-api",
        "notes": "遵循 MiniMax 官方 Anthropic Messages API 规范；国内账号默认使用 api.minimaxi.com/anthropic，海外可切 api.minimax.io/anthropic。",
    },
    {
        "providerType": "custom",
        "label": "自定义兼容接口 (OpenAI / Anthropic)",
        "protocol": "openai",
        "defaultBaseUrl": "",
        "alternateBaseUrls": [],
        "recommendedModels": [],
        "defaultModelId": "",
        "capabilities": ["text"],
        "docUrl": "",
        "notes": "支持任意 OpenAI 或 Anthropic 兼容 API / Coding Plan / 本地 Ollama。",
    },
]

SUPPORTED_PROTOCOLS = {"openai", "anthropic"}
SUPPORTED_PROVIDER_TYPES = {item["providerType"] for item in PROVIDER_PRESETS}
