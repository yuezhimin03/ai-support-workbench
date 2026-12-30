"""AI reply generation: DeepSeek (OpenAI-compatible) with offline mock.

The API key is read *only* from the ``DEEPSEEK_API_KEY`` environment
variable at runtime. It is never written to code, logs, or responses.
Without a key (or if the network call fails) a deterministic mock reply is
produced from the retrieved knowledge-base citations, so the whole app —
including tests and demos — runs fully offline.
"""

import json
import os
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"

SYSTEM_PROMPT = (
    "你是一名客服助手。只根据提供的知识库引用回答，引用处标注 [1][2] 等编号；"
    "知识库没有的信息不要编造，应说明无法确认并建议转人工。回答简洁、礼貌，使用中文。"
)


def _citation_block(citations) -> str:
    lines = []
    for i, cite in enumerate(citations, start=1):
        lines.append(f"[{i}] 《{cite['title']}》{cite.get('snippet', '')}")
    return "\n".join(lines)


class MockAIClient:
    """Deterministic offline generator built from retrieved citations."""

    provider = "mock"
    model = "offline-mock"

    def generate_reply(self, question: str, citations=None, history=None) -> dict:
        citations = citations or []
        if citations:
            top = citations[0]
            refs = "、".join(f"[{i}]" for i in range(1, len(citations) + 1))
            text = (
                f"您好，关于您的问题，根据知识库《{top['title']}》{refs}："
                f"{top.get('snippet', '')} "
                "如果还没有解决您的问题，可以点击「转人工」由客服同事继续跟进。"
            )
        else:
            text = (
                "您好，知识库中暂时没有找到与您问题直接相关的内容，"
                "我无法确认准确答复。建议点击「转人工」，由客服同事为您核实处理。"
            )
        return {"text": text, "provider": self.provider, "model": self.model}


class DeepSeekClient:
    """DeepSeek chat completions via the standard library only."""

    provider = "deepseek"

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL,
                 base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0,
                 opener=None, fallback=None):
        if not api_key:
            raise ValueError("api_key is required for DeepSeekClient")
        self._api_key = api_key
        self.model = model or DEFAULT_MODEL
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self._fallback = fallback or MockAIClient()

    def generate_reply(self, question: str, citations=None, history=None) -> dict:
        citations = citations or []
        user_content = f"客户问题：{question}\n\n知识库引用：\n{_citation_block(citations) or '（无）'}"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.3,
            "stream": False,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"].strip()
            if not text:
                raise ValueError("empty completion")
            return {"text": text, "provider": self.provider, "model": self.model}
        except Exception:
            # Never surface key material or raw provider errors to callers;
            # degrade to the offline mock so support flow keeps working.
            result = self._fallback.generate_reply(question, citations, history)
            result["provider"] = "mock-fallback"
            return result


def ai_client_from_env(env=None):
    """Build a client from environment variables (mock when no key is set)."""
    env = os.environ if env is None else env
    api_key = (env.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key:
        return MockAIClient()
    return DeepSeekClient(
        api_key=api_key,
        model=(env.get("DEEPSEEK_MODEL") or DEFAULT_MODEL).strip(),
        base_url=(env.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL).strip(),
    )
