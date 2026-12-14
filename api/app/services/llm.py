import json
from typing import Any

import httpx

from app.core.config import Settings
from app.services.model_settings import get_runtime_model_settings

class LLMNotConfiguredError(RuntimeError):
    pass

class LLMResponseError(RuntimeError):
    pass


def create_json_chat_completion(
    messages: list[dict[str, str]],
    *,
    workspace_id: int | None = None,
    max_tokens: int = 1800,
    temperature: float = 0.3,
    settings: Settings | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    # 1.获取模型配置信息
    settings = settings or get_runtime_model_settings(workspace_id=workspace_id)
    # 2.校验文本模型配置信息
    if not bool(settings.llm_model and settings.llm_api_key and settings.llm_base_url):
        raise LLMNotConfiguredError("LLM provider is not configured.")
    # 3.模型调用（response_json就是LLM调用返回的原始响应）
    response_json = _post_chat_completion(
        settings=settings,
        messages=messages,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    # 4.从原始响应信息中获取回复消息
    content = _extract_message_content(response_json)
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMResponseError("LLM response was not valid JSON.") from exc

    if not isinstance(parsed, dict):
        raise LLMResponseError("LLM response must be a JSON object.")
    return parsed, response_json


def _post_chat_completion(*, settings: Settings,messages: list[dict[str, str]],max_tokens: int,temperature: float,) -> dict[str, Any]:
    # 1.base_url适配 “/chat/completions”
    url = _chat_completion_url(settings.llm_base_url or "")
    # 2.准备LLM请求的载荷信息
    payload: dict[str, Any] = {
        "model": settings.llm_model,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    # 3.如果访问的模式是deepseek，则禁用思考过程
    if (settings.llm_model or "").startswith("deepseek"):
        payload["thinking"] = {"type": "disabled"}
    # 4.发送http请求
    try:
        with httpx.Client(timeout=60) as client:
            print(f"BaseUrl:"+url)
            print(f"ApiKey:"+settings.llm_api_key)
            print(f"Model:"+settings.llm_model)
            response = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        detail = f"HTTP {exc.response.status_code}"
        raise LLMResponseError(f"LLM provider returned an error: {detail}") from exc
    except httpx.HTTPError as exc:
        raise LLMResponseError("LLM provider request failed.") from exc
    # 5.对模型调用响应的结果进行解析
    try:
        data = response.json()
    except ValueError as exc:
        raise LLMResponseError("LLM provider response was not JSON.") from exc
    if not isinstance(data, dict):
        raise LLMResponseError("LLM provider response must be a JSON object.")
    return data

def _chat_completion_url(base_url: str) -> str:
    normalized = base_url.strip().rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions"

def _extract_message_content(response_json: dict[str, Any]) -> str:
    try:
        content = response_json["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMResponseError("LLM response did not contain message content.") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMResponseError("LLM response content was empty.")
    return content