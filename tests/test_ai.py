"""AI 客户端单元测试：不联网，用假 session。"""

import pytest

from crawler.ai import AiError, build_endpoint, chat, summarize_page


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return self.response


def test_build_endpoint_openai_appends_suffix():
    assert build_endpoint("https://api.deepseek.com/v1", "openai") == \
        "https://api.deepseek.com/v1/chat/completions"
    assert build_endpoint("https://x.com/v1/chat/completions", "openai") == \
        "https://x.com/v1/chat/completions"


def test_build_endpoint_anthropic_and_default():
    assert build_endpoint("", "anthropic") == "https://api.anthropic.com/v1/messages"
    assert build_endpoint("https://relay.example.com", "anthropic") == \
        "https://relay.example.com/messages"


def test_build_endpoint_rejects_bad_scheme():
    with pytest.raises(AiError):
        build_endpoint("api.deepseek.com", "openai")


def test_chat_openai_parses_content():
    session = FakeSession(FakeResponse(payload={
        "choices": [{"message": {"content": "你好"}}]
    }))
    reply = chat({"protocol": "openai", "api_key": "sk-1", "model": "m1",
                  "base_url": "https://api.example.com/v1"}, "sys", "user", session=session)
    assert reply == "你好"
    call = session.calls[0]
    assert call["url"] == "https://api.example.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-1"
    assert call["json"]["model"] == "m1"


def test_chat_anthropic_parses_blocks():
    session = FakeSession(FakeResponse(payload={"content": [{"text": "OK"}]}))
    reply = chat({"protocol": "anthropic", "api_key": "sk-2", "model": "claude-x",
                  "base_url": "https://api.anthropic.com/v1"}, "sys", "user", session=session)
    assert reply == "OK"
    call = session.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"]["x-api-key"] == "sk-2"
    assert call["json"]["system"] == "sys"


def test_chat_missing_key_raises():
    with pytest.raises(AiError):
        chat({"protocol": "openai", "api_key": "", "model": "m"}, "s", "u")


def test_chat_http_error_includes_message():
    session = FakeSession(FakeResponse(status=401, payload={"error": {"message": "invalid key"}}))
    with pytest.raises(AiError) as info:
        chat({"protocol": "openai", "api_key": "sk-bad", "model": "m"}, "s", "u", session=session)
    assert "401" in str(info.value)
    assert "invalid key" in str(info.value)


def test_chat_unexpected_payload_raises():
    session = FakeSession(FakeResponse(payload={"unexpected": True}))
    with pytest.raises(AiError):
        chat({"protocol": "openai", "api_key": "sk", "model": "m"}, "s", "u", session=session)


def test_summarize_page_parses_json():
    page = {"url": "http://a.com/1", "title": "通知", "excerpt": "正文", "version": 2,
            "change_count": 1}
    fenced = '```json\n{"summary": "  摘要内容 ", "category": "通知公告"}\n```'
    summary, category = summarize_page({}, page, chat_fn=lambda cfg, sys, user: fenced)
    assert summary == "摘要内容"
    assert category == "通知公告"


def test_summarize_page_falls_back_on_plain_text():
    summary, category = summarize_page({}, {}, chat_fn=lambda cfg, sys, user: "一段普通文本")
    assert summary == "一段普通文本"
    assert category == "其他"


def test_summarize_page_unknown_category():
    summary, category = summarize_page(
        {}, {}, chat_fn=lambda cfg, sys, user: '{"summary": "x", "category": "乱写"}'
    )
    assert summary == "x"
    assert category == "其他"
