"""One turn of a model, over each way an application can call one. Returns ``(http status, answer text)``.

A key typed at run time is passed in, used and dropped: nothing here stores or logs it.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rag"))

import stores  # noqa: E402

# The fixed address of the "hardcoded" profile: the point is that no setting can redirect it.
HARDCODED_URL = "https://api.openai.com/v1"


def _openai(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    import openai

    client = openai.OpenAI(base_url=profile["base_url"], api_key=profile["api_key"], max_retries=0, timeout=60,
                           default_headers={"X-Trace-Id": trace_id})
    try:
        reply = client.chat.completions.create(model=profile["model"], stream=stream,
                                               messages=[{"role": "user", "content": prompt}])
        if stream:
            return 200, "".join(c.choices[0].delta.content or "" for c in reply if c.choices)
        return 200, reply.choices[0].message.content or ""
    except openai.APIStatusError as exc:
        return exc.status_code, str(exc.body)


def _hardcoded(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    return _openai({**profile, "base_url": HARDCODED_URL, "api_key": profile["api_key"] or "not-a-key"},
                   prompt, trace_id, stream)


def _http(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    body = json.dumps({"model": profile["model"], "messages": [{"role": "user", "content": prompt}]}).encode()
    status, text = stores.http("POST", f"{profile['base_url'].rstrip('/')}/chat/completions", trace_id, body,
                               {"Content-Type": "application/json", "Authorization": f"Bearer {profile['api_key']}"})
    return status, json.loads(text)["choices"][0]["message"]["content"] if status == 200 else text


def _bedrock(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    import llm  # the RAG agent's transports: boto3 SigV4 and Bedrock API key

    return 200, llm.create(profile, trace_id).chat([{"role": "user", "content": prompt}], []).text


def _adk_gemini(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    from google import genai
    from google.adk.agents import LlmAgent
    from google.adk.models.google_llm import Gemini
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    class KeyedGemini(Gemini):
        """ADK's Gemini model with the key and address from the profile instead of the process environment."""

        @property
        def api_client(self) -> Any:
            return genai.Client(api_key=profile["api_key"], http_options=types.HttpOptions(
                base_url=profile["base_url"], headers={"X-Trace-Id": trace_id}))

    async def run() -> str:
        runner = InMemoryRunner(agent=LlmAgent(name="storage_agent", model=KeyedGemini(model=profile["model"]),
                                               instruction="Answer briefly."), app_name="storage")
        await runner.session_service.create_session(app_name="storage", user_id="u", session_id=trace_id)
        final = ""
        message = types.Content(role="user", parts=[types.Part(text=prompt)])
        async for event in runner.run_async(user_id="u", session_id=trace_id, new_message=message):
            if event.content and event.content.parts:
                final = "".join(p.text or "" for p in event.content.parts)
        return final

    return 200, asyncio.run(run())


def _grpc(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool) -> tuple[int, str]:
    """A gRPC client of a model service. Sends an empty request with no credential: only the connection matters."""
    import grpc

    with grpc.secure_channel(profile["target"], grpc.ssl_channel_credentials()) as channel:
        call = channel.unary_unary("/google.cloud.aiplatform.v1.PredictionService/GenerateContent")
        try:
            call(b"", timeout=15, metadata=(("x-trace-id", trace_id),))
            return 200, "answered"
        except grpc.RpcError as exc:
            return 0, f"grpc {exc.code().name}"


TRANSPORTS = {"openai": _openai, "http": _http, "bedrock-sdk": _bedrock, "bedrock-api-key": _bedrock,
              "adk-gemini": _adk_gemini, "hardcoded": _hardcoded, "grpc": _grpc}


def ask(profile: dict[str, Any], prompt: str, trace_id: str, stream: bool = False) -> tuple[int, str]:
    """Run one turn; a transport that is unknown or lacks its address is refused."""
    transport = TRANSPORTS.get(profile.get("transport", ""))
    if transport is None:
        raise ValueError(f"unknown transport {profile.get('transport')!r}")
    if "base_url" in profile and not profile["base_url"]:
        raise ValueError("this profile has no base_url: set it in config.local.json")
    if stream and transport not in (_openai, _hardcoded):
        raise ValueError("streaming is only scripted for the OpenAI transports")
    return transport(profile, prompt, trace_id, stream)
