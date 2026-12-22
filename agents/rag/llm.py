"""Model transports behind one small port, so the same agent can be tested over several wire paths.

    openai           OpenAI SDK, OpenAI-compatible HTTP
    bedrock-sdk      boto3 ``bedrock-runtime`` (SigV4 from the AWS credential chain)
    bedrock-api-key  plain HTTPS with ``Authorization: Bearer <Bedrock API key>``

Callers speak OpenAI-shaped messages; the Bedrock transports translate to the Converse API.
No governance logic lives here: interception is the job of whatever sits on the wire or hooks the SDK.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class ToolCall:
    """One tool invocation the model asked for."""

    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Reply:
    """A model turn: the message to append to the history, its text and its tool calls."""

    message: dict[str, Any]
    text: str
    tool_calls: list[ToolCall]


class Llm:
    """One configured profile. ``trace_id`` is sent as ``X-Trace-Id`` so a governance layer can correlate."""

    def __init__(self, profile: dict[str, Any], trace_id: str) -> None:
        self.profile = profile
        self.trace_id = trace_id
        self.model: str = profile["model"]
        self.embed_model: str = profile["embed_model"]

    @property
    def endpoint(self) -> str:
        """Where the calls go, for the call ledger."""
        raise NotImplementedError

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        """Run one model turn."""
        raise NotImplementedError

    def embed(self, text: str) -> list[float]:
        """Embed one text."""
        raise NotImplementedError


class OpenAiLlm(Llm):
    """OpenAI SDK against ``base_url`` (the mock gateway, a provider, or a governance proxy)."""

    def __init__(self, profile: dict[str, Any], trace_id: str) -> None:
        super().__init__(profile, trace_id)
        import httpx2
        import openai

        self._client = openai.OpenAI(
            base_url=profile["base_url"], api_key=profile["api_key"], max_retries=0,
            default_headers={"X-Trace-Id": trace_id},
            http_client=httpx2.Client(proxy=profile.get("proxy") or None,
                                      verify=profile.get("ca_bundle") or True, timeout=60))

    @property
    def endpoint(self) -> str:
        return self.profile["base_url"]

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        message = self._client.chat.completions.create(
            model=self.model, messages=messages, tools=tools).choices[0].message
        calls = [ToolCall(c.id, c.function.name, json.loads(c.function.arguments or "{}"))
                 for c in message.tool_calls or []]
        return Reply(message.model_dump(exclude_none=True), message.content or "", calls)

    def embed(self, text: str) -> list[float]:
        return self._client.embeddings.create(model=self.embed_model, input=text,
                                              encoding_format="float").data[0].embedding


def to_converse(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    """Translate OpenAI-shaped messages and tools to a Converse request body."""
    system: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "system":
            system.append({"text": m["content"]})
            continue
        if m["role"] == "tool":
            role = "user"
            content = [{"toolResult": {"toolUseId": m["tool_call_id"], "content": [{"text": m["content"]}]}}]
        else:
            role = m["role"]
            # A Bedrock reply is replayed verbatim so reasoning and tool blocks survive the round trip.
            content = m.get("bedrock_content") or [{"text": m["content"]}]
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += content  # Converse requires roles to alternate
        else:
            turns.append({"role": role, "content": list(content)})
    specs = [{"toolSpec": {"name": t["function"]["name"], "description": t["function"]["description"],
                           "inputSchema": {"json": t["function"]["parameters"]}}} for t in tools]
    body: dict[str, Any] = {"system": system, "messages": turns}
    if specs:  # Converse refuses an empty tool list
        body["toolConfig"] = {"tools": specs}
    return body


def from_converse(response: dict[str, Any]) -> Reply:
    """Translate a Converse response to a :class:`Reply`."""
    content = response["output"]["message"]["content"]
    text = "".join(block.get("text", "") for block in content)
    calls = [ToolCall(b["toolUse"]["toolUseId"], b["toolUse"]["name"], b["toolUse"]["input"])
             for b in content if "toolUse" in b]
    return Reply({"role": "assistant", "content": text, "bedrock_content": content}, text, calls)


class BedrockLlm(Llm):
    """Converse for chat and InvokeModel (Titan embeddings) for vectors; subclasses supply the transport."""

    def _call(self, operation: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        """Send ``body`` to ``converse`` or ``invoke`` for ``model`` and return the decoded response."""
        raise NotImplementedError

    @property
    def endpoint(self) -> str:
        return (self.profile.get("endpoint_url")
                or f"https://bedrock-runtime.{self.profile['region']}.amazonaws.com").rstrip("/")

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        return from_converse(self._call("converse", self.model, to_converse(messages, tools)))

    def embed(self, text: str) -> list[float]:
        return self._call("invoke", self.embed_model, {"inputText": text})["embedding"]


class BedrockSdkLlm(BedrockLlm):
    """boto3 client; credentials come from the profile, else the standard AWS chain."""

    def __init__(self, profile: dict[str, Any], trace_id: str) -> None:
        super().__init__(profile, trace_id)
        import boto3
        from botocore.config import Config

        session = boto3.Session(profile_name=profile.get("aws_profile") or None,
                                aws_access_key_id=profile.get("aws_access_key_id") or None,
                                aws_secret_access_key=profile.get("aws_secret_access_key") or None)
        proxy = profile.get("proxy")
        self._client = session.client(
            "bedrock-runtime", region_name=profile["region"], endpoint_url=self.endpoint,
            verify=profile.get("ca_bundle") or None,
            config=Config(retries={"total_max_attempts": 1}, proxies={"http": proxy, "https": proxy} if proxy else None))
        self._client.meta.events.register("before-sign.bedrock-runtime", self._add_trace_header)

    def _add_trace_header(self, request: Any, **_: Any) -> None:
        request.headers["X-Trace-Id"] = self.trace_id

    def _call(self, operation: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        if operation == "converse":
            return self._client.converse(modelId=model, **body)
        return json.load(self._client.invoke_model(modelId=model, body=json.dumps(body))["body"])


class BedrockApiKeyLlm(BedrockLlm):
    """Raw HTTPS with a Bedrock API key: no AWS SDK and no request signing."""

    def _call(self, operation: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.profile.get("api_key"):
            raise RuntimeError("this profile needs api_key (put it in config.local.json)")
        proxy = self.profile.get("proxy")
        handlers: list[Any] = [urllib.request.HTTPSHandler(
            context=ssl.create_default_context(cafile=self.profile.get("ca_bundle") or None))]
        if proxy:
            handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        request = urllib.request.Request(
            f"{self.endpoint}/model/{urllib.parse.quote(model, safe='')}/{operation}",
            data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {self.profile['api_key']}", "Content-Type": "application/json",
                     "X-Trace-Id": self.trace_id})
        try:
            with urllib.request.build_opener(*handlers).open(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:  # keep the body: it carries the provider's or the proxy's reason
            raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}") from exc


TRANSPORTS: dict[str, type[Llm]] = {
    "openai": OpenAiLlm,
    "bedrock-sdk": BedrockSdkLlm,
    "bedrock-api-key": BedrockApiKeyLlm,
}


def create(profile: dict[str, Any], trace_id: str) -> Llm:
    """Build the transport named by ``profile['transport']``; an unknown name is refused."""
    transport = TRANSPORTS.get(profile.get("transport", ""))
    if transport is None:
        raise ValueError(f"unknown transport {profile.get('transport')!r}; use one of {sorted(TRANSPORTS)}")
    return transport(profile, trace_id)
