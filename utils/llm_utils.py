import json
import re

import httpx

from config import settings


class LLMError(RuntimeError):
    """Raised when the configured chat completion service fails or returns invalid JSON."""


def parse_json(content):
    """Extract a JSON object from model text, tolerating ```json fences and surrounding prose."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("大模型返回的内容不是合法 JSON")
        try:
            value = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError("大模型返回的内容不是合法 JSON") from exc
    if not isinstance(value, dict):
        raise LLMError("大模型返回的 JSON 不是对象")
    return value


def chat_json(messages, timeout=None):
    """Call an OpenAI-compatible /chat/completions endpoint and return the parsed JSON object.

    messages: list[dict] with role/content. Returns dict. Raises LLMError on any failure.
    """
    if not settings.OPENAI_API_KEY:
        raise LLMError("未配置大模型 API Key，请检查 .env 或环境变量")
    url = settings.OPENAI_API_BASE.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}",
               "Content-Type": "application/json"}
    payload = {"model": settings.LLM_DEFAULT_MODEL, "messages": messages,
               "temperature": settings.LLM_DEFAULT_TEMPERATURE,
               "max_tokens": settings.LLM_MAX_TOKENS}

    def send(body):
        with httpx.Client(timeout=timeout or settings.LLM_TIMEOUT, trust_env=False) as client:
            return client.post(url, headers=headers, json=body)

    try:
        response = send({**payload, "response_format": {"type": "json_object"}})
        if response.status_code == 400:
            response = send(payload)
    except httpx.HTTPError as exc:
        raise LLMError(f"无法连接大模型服务：{type(exc).__name__}") from exc
    if response.status_code != 200:
        detail = ""
        try:
            body = response.json()
            detail = body.get("error", {}).get("message") or body.get("message") or ""
        except ValueError:
            detail = response.text[:200]
        raise LLMError(f"大模型接口返回 {response.status_code}：{str(detail)[:200]}")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError("大模型响应格式异常") from exc
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return parse_json(content)
