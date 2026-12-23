"""BYOK LLM gateway supporting OpenAI-compatible (DeepSeek) and Anthropic-compatible (MiniMax Coding Plan) endpoints."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx


class LLMGatewayError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _extract_anthropic_text(data: dict[str, Any]) -> str:
    """Extract text content from Anthropic Messages API response, safely skipping thinking blocks."""
    content = data.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        if parts:
            return "\n".join(parts)
    raise LLMGatewayError("Anthropic 兼容接口返回中未找到有效文本内容。")


def _extract_openai_text(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices or not isinstance(choices, list):
        raise LLMGatewayError("OpenAI 兼容接口返回中缺少 choices。")
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        return content
    raise LLMGatewayError("OpenAI 兼容接口返回内容为空。")


def build_request_spec(
    *,
    protocol: str,
    base_url: str,
    api_key: str,
    model_id: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1024,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Build HTTP (url, headers, payload) for OpenAI or Anthropic protocol."""
    cleaned_base = base_url.rstrip("/")
    if protocol == "anthropic":
        # Follows https://platform.minimax.cn/docs/api-reference/text-anthropic-api
        # Avoid optional parameters that MiniMax ignores (e.g. top_k, stop_sequences).
        url = cleaned_base if cleaned_base.endswith("/v1/messages") else f"{cleaned_base}/v1/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model_id,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt
        return url, headers, payload

    if protocol == "openai":
        url = cleaned_base if cleaned_base.endswith("/chat/completions") else f"{cleaned_base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        payload = {
            "model": model_id,
            "max_tokens": max_tokens,
            "temperature": 0.1,
            "messages": messages,
        }
        return url, headers, payload

    raise LLMGatewayError(f"不支持的模型协议：{protocol}")


class BYOKGateway:
    def __init__(self, timeout_seconds: float = 30.0, transport: httpx.BaseTransport | None = None):
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def complete(
        self,
        *,
        protocol: str,
        base_url: str,
        api_key: str,
        model_id: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
    ) -> dict[str, Any]:
        url, headers, payload = build_request_spec(
            protocol=protocol,
            base_url=base_url,
            api_key=api_key,
            model_id=model_id,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_seconds, transport=self.transport) as client:
                resp = client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise LLMGatewayError(f"模型接口网络请求失败：{exc}") from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if resp.status_code >= 400:
            snippet = resp.text[:240]
            raise LLMGatewayError(f"模型接口返回错误 HTTP {resp.status_code}：{snippet}", status_code=resp.status_code)

        try:
            data = resp.json()
        except ValueError as exc:
            raise LLMGatewayError("模型接口返回了非 JSON 响应。") from exc

        text = _extract_anthropic_text(data) if protocol == "anthropic" else _extract_openai_text(data)
        usage = data.get("usage") or {}
        return {
            "text": text,
            "usage": usage,
            "latencyMs": elapsed_ms,
            "protocol": protocol,
            "modelId": model_id,
        }

    def complete_with_tools(self, *, protocol: str, base_url: str, api_key: str, model_id: str,
                            system_prompt: str, messages: list[dict], tools: list[dict],
                            max_tokens: int = 1024) -> dict[str, Any]:
        """Translate normalized turns into either vendor protocol. Keep only visible tool calls."""
        url, headers, payload = build_request_spec(
            protocol=protocol, base_url=base_url, api_key=api_key, model_id=model_id,
            system_prompt=system_prompt, user_prompt="", max_tokens=max_tokens,
        )
        wire = payload["messages"][:-1]
        specs = [{"name": t["toolId"], "description": t["description"], "parameters": t["inputSchema"]}
                 for t in tools]
        if protocol == "openai":
            payload["tools"] = [{"type": "function", "function": spec} for spec in specs]
            payload["tool_choice"] = "auto"
        else:
            payload["tools"] = [{"name": t["name"], "description": t["description"],
                                 "input_schema": t["parameters"]} for t in specs]
        for msg in messages:
            calls = msg.get("toolCalls")
            if calls:
                if protocol == "openai":
                    wire.append({"role": "assistant", "content": None, "tool_calls": [
                        {"type": "function", "id": c["id"], "function": {
                            "name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)
                        }} for c in calls]})
                else:
                    wire.append({"role": "assistant", "content": [
                        {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                        for c in calls]})
            elif msg["role"] == "tool" and protocol == "anthropic":
                if wire[-1]["role"] != "user" or not isinstance(wire[-1]["content"], list):
                    wire.append({"role": "user", "content": []})
                wire[-1]["content"].append({"type": "tool_result", "tool_use_id": msg["tool_call_id"],
                                            "content": msg["content"]})
            else:
                wire.append(msg)
        payload["messages"] = wire
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_seconds, transport=self.transport) as client:
                resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            latency = round((time.perf_counter() - started) * 1000)
            body = resp.json()
            if protocol == "anthropic":
                blocks = body["content"]
                calls = [{"id": b["id"], "name": b["name"], "arguments": b["input"]}
                         for b in blocks if b["type"] == "tool_use"]
                text = "\n".join(b["text"] for b in blocks if b["type"] == "text")
            else:
                message = body["choices"][0]["message"]
                calls = [{"id": c["id"], "name": c["function"]["name"],
                          "arguments": json.loads(c["function"]["arguments"])}
                         for c in message.get("tool_calls") or []]
                text = message.get("content") or ""
            if not all(isinstance(c["arguments"], dict) and isinstance(c["name"], str)
                       and isinstance(c["id"], str) for c in calls):
                raise ValueError
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMGatewayError("模型工具接口不可用或响应格式无效。") from exc
        thinking = None
        for metrics in (body, body.get("usage"), body.get("timings")):
            if not isinstance(metrics, dict):
                continue
            value = metrics.get("thinking_ms", metrics.get("reasoning_duration_ms"))
            start, end = metrics.get("thinking_started_at_ms"), metrics.get("thinking_ended_at_ms")
            if type(start) is int and type(end) is int:
                value = end - start
            if type(value) in (int, float) and 0 <= value < 86400000:
                thinking = round(value)
                break
        return {"text": text, "toolCalls": calls, "latencyMs": latency, "thinkingMs": thinking}

    def test_connection(self, *, protocol: str, base_url: str, api_key: str, model_id: str) -> dict[str, Any]:
        result = self.complete(
            protocol=protocol,
            base_url=base_url,
            api_key=api_key,
            model_id=model_id,
            system_prompt="You are a health check responder. Reply with the single word OK.",
            user_prompt="Reply OK.",
            max_tokens=32,
        )
        return {
            "ok": True,
            "replyPreview": result["text"].strip()[:60],
            "latencyMs": result["latencyMs"],
            "protocol": protocol,
            "modelId": model_id,
        }


def parse_json_object_from_text(text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from LLM text (handles ```json fences)."""
    raw = text.strip()
    if "```" in raw:
        parts = raw.split("```")
        for chunk in parts:
            candidate = chunk.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            if candidate.startswith("{") and candidate.endswith("}"):
                return json.loads(candidate)
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        return json.loads(raw[start : end + 1])
    return json.loads(raw)
