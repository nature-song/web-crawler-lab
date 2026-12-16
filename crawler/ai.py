"""AI 客户端与摘要提示词。

只支持两种最常见、中转站也通用的协议，避免引入额外 SDK 依赖：
  - openai：POST {base_url}/chat/completions，Bearer 鉴权
    （DeepSeek、Moonshot、通义、硅基流动、OpenRouter、one-api/new-api 中转站都兼容）
  - anthropic：POST {base_url}/messages，x-api-key 鉴权（Claude 及兼容中转）

所有网络/解析异常统一转成 AiError，由调用方决定怎么提示用户。
"""

import json

import requests

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}
PROTOCOLS = ("openai", "anthropic")
CATEGORIES = ("通知公告", "新闻动态", "学术科研", "招生就业", "活动竞赛", "其他")


class AiError(Exception):
    """AI 调用失败：给界面展示的中文原因。"""


def build_endpoint(base_url: str, protocol: str) -> str:
    """把用户填的 Base URL 拼成完整接口地址；已经填到具体端点也兼容。"""
    base = (base_url or DEFAULT_BASE_URLS.get(protocol, "")).strip().rstrip("/")
    if not base:
        raise AiError("缺少 Base URL")
    if not base.startswith(("http://", "https://")):
        raise AiError("Base URL 需要以 http:// 或 https:// 开头")
    suffix = "/chat/completions" if protocol == "openai" else "/messages"
    if base.endswith(suffix):
        return base
    return base + suffix


def chat(ai_config: dict, system: str, user: str, *, timeout: float = 30.0, session=None) -> str:
    """调用一次对话接口，返回模型文本；任何失败都抛 AiError。"""
    protocol = (ai_config.get("protocol") or "openai").lower()
    if protocol not in PROTOCOLS:
        raise AiError(f"不支持的协议：{protocol}")
    api_key = (ai_config.get("api_key") or "").strip()
    model = (ai_config.get("model") or "").strip()
    if not api_key:
        raise AiError("缺少 API Key")
    if not model:
        raise AiError("缺少模型名称")

    url = build_endpoint(ai_config.get("base_url", ""), protocol)
    if protocol == "openai":
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": 0.2,
        }
    else:
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "max_tokens": 600,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }

    send = session.post if session is not None else requests.post
    try:
        resp = send(url, headers=headers, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise AiError(f"请求失败：{type(exc).__name__}: {exc}") from exc

    if resp.status_code >= 400:
        detail = resp.text[:200]
        try:
            body = resp.json()
            err = body.get("error")
            detail = err.get("message", detail) if isinstance(err, dict) else str(err or detail)
        except ValueError:
            pass
        raise AiError(f"接口返回 HTTP {resp.status_code}：{detail}")

    try:
        data = resp.json()
        if protocol == "openai":
            return str(data["choices"][0]["message"]["content"]).strip()
        blocks = data.get("content") or []
        texts = [block.get("text", "") for block in blocks if isinstance(block, dict)]
        return "\n".join(texts).strip()
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AiError(f"接口返回格式无法解析：{exc}") from exc


def _parse_summary(reply: str) -> tuple[str, str]:
    """尽量按 JSON 解析；模型不听话时退化为纯文本摘要，不让整轮失败。"""
    text = reply.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            summary = str(data.get("summary") or "").strip()
            category = str(data.get("category") or "").strip()
            if summary:
                return summary[:300], category if category in CATEGORIES else "其他"
    except ValueError:
        pass
    return reply.strip()[:300], "其他"


SYSTEM_PROMPT = (
    "你是站点更新监测助手。请用中文、客观地总结这个页面，不要编造页面里没有的信息。"
    f"分类只能从这些里选一个：{'、'.join(CATEGORIES)}。"
    '只输出 JSON，格式：{"summary": "不超过80字的摘要", "category": "分类"}'
)


def build_user_prompt(page: dict) -> str:
    parts = [f"标题：{page.get('title') or '（无标题）'}", f"链接：{page.get('url') or ''}"]
    if page.get("publish_date"):
        parts.append(f"发布时间：{page['publish_date']}")
    if page.get("keywords"):
        parts.append(f"关键词：{page['keywords']}")
    if page.get("change_count"):
        parts.append(f"内容已变更 {page['change_count']} 次，当前第 {page.get('version', 1)} 版")
    body = page.get("excerpt") or page.get("abstract") or ""
    if body:
        parts.append(f"正文摘录：{body[:800]}")
    return "\n".join(parts)


def summarize_page(ai_config: dict, page: dict, *, chat_fn=None) -> tuple[str, str]:
    """让模型给单个页面出摘要和分类，返回 (summary, category)。"""
    caller = chat_fn or chat
    reply = caller(ai_config, SYSTEM_PROMPT, build_user_prompt(page))
    return _parse_summary(reply)
