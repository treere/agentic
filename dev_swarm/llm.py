"""Model construction: stock pydantic-ai strings + custom OpenAI-compatible endpoints.

A model starting with `custom:` (alias `openai-compat:`) is built on an
OpenAI-compatible endpoint configured via environment:

    DEV_SWARM_API_BASE   base URL, e.g. http://host:port/v1  (required)
    DEV_SWARM_API_KEY    api key (optional; "not-needed" if empty)

    OPENCODE_GO_API_BASE / OPENCODE_GO_API_KEY are accepted as fallbacks
    (same meaning; DEV_SWARM_* wins when both are set).
    DEV_SWARM_API_WIRE   "chat" (default) or "responses": the OpenAI wire
                         protocol. Auto-detected to "responses" when the base
                         URL ends with /responses. Use "responses" for
                         endpoints that only serve the Responses API
                         (e.g. https://opencode.ai/inference/openai/v1/responses).
    DEV_SWARM_API_SESSION  optional stable session id sent as
                         `x-opencode-session` (OpenCode Go requires it for
                         routing/caching). When unset, callers pass the run id.

Anything else is passed straight to pydantic-ai (e.g. "openai:gpt-4o-mini",
"openai-codex:gpt-5.6-luna").
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from .dotenv import env_get
from .observability import log

CUSTOM_PREFIXES = ("custom:", "openai-compat:")


# Custom models whose gateway rejected native tool calls (compat-class
# failures only): later calls go straight to the text path. Per-process.
TOOLS_UNSUPPORTED: set[str] = set()
# Models whose gateway rejected the structured-output stage but may still
# accept PromptedOutput with tools: later calls start at the prompted stage.
STRUCTURED_UNSUPPORTED: set[str] = set()


def _is_compat_failure(exc: BaseException) -> bool:
    """True when a tool-enabled call failed because the gateway lacks tool support."""
    from pydantic_ai import ModelFeatureUnsupportedError, ModelHTTPError

    if isinstance(exc, ModelFeatureUnsupportedError):
        return True
    return isinstance(exc, ModelHTTPError) and 400 <= exc.status_code < 500


class ModelConfigError(ValueError):
    """Explicit model misconfiguration: always loud, never silent fallback."""


def is_custom(model) -> bool:
    return isinstance(model, str) and model.startswith(CUSTOM_PREFIXES)


def strip_prefix(model: str) -> str:
    for prefix in CUSTOM_PREFIXES:
        if model.startswith(prefix):
            return model[len(prefix):]
    return model


# Known custom-gateway quirks by stripped model-name prefix (ModelProfile kwargs).
# The muse-ember gateway rejects named/forced tool_choice (structured output)
# but accepts auto tool calls with prompted output — verified live. Absence of
# a match means "unknown gateway": the empirical probe ladder decides.
_CUSTOM_PROFILES: dict[str, dict] = {
    "muse-ember": {"supports_forced_tool_choice": False,
                   "default_structured_output_mode": "prompted"},
}


def profile_for_custom(model):
    """ModelProfile for a known custom gateway model, or None if unlisted."""
    if not is_custom(model):
        return None
    name = strip_prefix(model)
    for prefix, kwargs in _CUSTOM_PROFILES.items():
        if name.startswith(prefix):
            from pydantic_ai.profiles import ModelProfile

            return ModelProfile(**kwargs)
    return None


def _base_url() -> str:
    return ((env_get("DEV_SWARM_API_BASE") or "").strip()
            or (env_get("OPENCODE_GO_API_BASE") or "").strip())


def _api_key() -> str:
    return ((env_get("DEV_SWARM_API_KEY") or "").strip()
            or (env_get("OPENCODE_GO_API_KEY") or "").strip()
            or "not-needed")


def _wire() -> str:
    """chat or responses (explicit env wins, else auto-detect from base URL)."""
    forced = (env_get("DEV_SWARM_API_WIRE") or "").strip().lower()
    if forced in ("chat", "responses"):
        return forced
    if _base_url().rstrip("/").endswith("/responses"):
        return "responses"
    return "chat"


def harvest(result, history_sink=None, usage_sink=None) -> None:
    """Copy a finished result's messages/usage into the caller's sinks.

    Single implementation shared by the sync, text and MCP-async paths.
    """
    if history_sink is not None and hasattr(result, "all_messages"):
        history_sink[:] = result.all_messages()
    if usage_sink is not None:
        u = usage_tuple(result)
        if u is not None:
            usage_sink.append(u)


def usage_tuple(result) -> tuple[int, int] | None:
    """(input, output) tokens from a pydantic-ai result, or None when unreported."""
    usage = getattr(result, "usage", None)
    if usage is None:
        return None
    try:
        return (int(getattr(usage, "input_tokens", 0) or 0),
                int(getattr(usage, "output_tokens", 0) or 0))
    except Exception:
        return None


@contextmanager
def cancellation_bridge(cancel_event: threading.Event | None) -> Iterator[object | None]:
    """Yield a pydantic-ai CancellationToken bridged from a threading.Event.

    A daemon watcher thread polls the event and cancels the token; it stops
    when the call finishes (done event), so successful calls leak nothing.
    Yields None when no cancel event is supplied.
    """
    if cancel_event is None:
        yield None
        return
    from pydantic_ai import CancellationToken

    token = CancellationToken()
    done = threading.Event()

    def _watch() -> None:
        while not done.is_set():
            if cancel_event.wait(timeout=0.1):
                token.cancel()
                return

    watcher = threading.Thread(target=_watch, daemon=True, name="cancel-bridge")
    watcher.start()
    try:
        yield token
    finally:
        done.set()


def run_custom_text(output_type: type, system: str, prompt: str, model: str,
                    session_id: str | None = None, usage_sink: list | None = None,
                    message_history: list | None = None, history_sink: list | None = None,
                    cancellation_token=None, usage_limits=None, fallback_model=None, reasoning_effort=None):
    """Run a custom-endpoint model with PromptedOutput (JSON text validated by
    the framework, with its own retries). Returns the validated object, or
    None when unparsable. Agents that still return raw text (legacy fakes)
    fall through to the regex+TypeAdapter parse."""
    from pydantic_ai import PromptedOutput

    try:
        from .capability import DevSwarmCapability

        caps = DevSwarmCapability(run_id=session_id).caps(fallback_model)
    except Exception:
        caps = None
    agent = build_agent(PromptedOutput(output_type), system, model,
                        session_id=session_id, fallback_model=fallback_model,
                        capabilities=caps, reasoning_effort=reasoning_effort)
    result = agent.run_sync(prompt, message_history=message_history or None,
                            cancellation_token=cancellation_token,
                            usage_limits=usage_limits)
    harvest(result, history_sink, usage_sink)
    out = result.output
    if isinstance(out, str):
        import re

        from pydantic import TypeAdapter

        text = out.strip()
        match = re.search(r"\{.*\}", text, re.S)
        candidate = match.group(0) if match else text
        try:
            return TypeAdapter(output_type).validate_json(candidate)
        except Exception:
            return None
    return out


def _llm_timeout() -> float:
    try:
        return float((env_get("DEV_SWARM_LLM_TIMEOUT") or "300").strip())
    except ValueError:
        return 300.0


def _resilience_capabilities(fallback_model: str | None) -> list:
    """Retry transient model errors; optionally fall back to another model."""
    try:
        from pydantic_ai.capabilities import ModelFallback, RetryOnModelErrors
    except Exception:
        return []  # capabilities unavailable (partial installs/test fakes)
    caps: list = [RetryOnModelErrors()]
    if fallback_model:
        caps.append(ModelFallback(fallback_model))
    return caps


def build_agent(output_type: type, system: str, model: str, toolsets: list | None = None,
                session_id: str | None = None, deps_type: type | None = None,
                fallback_model: str | None = None, event_handler=None, capabilities=None,
                reasoning_effort: str | None = None):
    """Build a pydantic-ai agent for *model* (custom endpoint or stock string).

    *capabilities* (e.g. DevSwarmCapability.caps(...)) replaces the legacy
    resilience/event-stream assembly from fallback_model/event_handler.
    """
    if capabilities is not None:
        caps = list(capabilities)
    else:
        caps = _resilience_capabilities(fallback_model)
        if event_handler is not None:
            try:
                from pydantic_ai.capabilities import ProcessEventStream

                caps.append(ProcessEventStream(event_handler))
            except Exception:
                pass
    if not is_custom(model):
        from pydantic_ai import Agent  # type: ignore

        # Bound stock calls too: without a timeout, a stalled endpoint pins
        # the run (and its workspace lock) and ignores operator cancel.
        extra = {"deps_type": deps_type} if deps_type is not None else {}
        return Agent(model, output_type=output_type, system_prompt=system,  # type: ignore[arg-type]
                     toolsets=toolsets or [],
                     model_settings={"timeout": _llm_timeout(),
                                     **({"reasoning_effort": reasoning_effort} if reasoning_effort else {})},
                     capabilities=caps, **extra)
    base_url = _base_url()
    if not base_url:
        raise ModelConfigError(
            f"model {model!r} needs DEV_SWARM_API_BASE (or OPENCODE_GO_API_BASE) set "
            "(custom OpenAI-compatible endpoint)"
        )
    name = strip_prefix(model)
    if not name:
        raise ModelConfigError(f"model {model!r} has an empty name after the prefix")
    api_key = _api_key()
    headers = {"User-Agent": "dev-swarm/0.1"}
    session = session_id or (env_get("DEV_SWARM_API_SESSION") or "").strip()
    if session:
        headers["x-opencode-session"] = session
    from openai import AsyncOpenAI  # type: ignore

    from pydantic_ai.providers.openai import OpenAIProvider  # type: ignore

    # Unknown third-party servers often restrict tool_choice (this one only
    # accepts "auto"): let the model decide, structured-output tool included.
    # Stock pydantic-ai strings keep default behavior.
    settings = {"tool_choice": "auto"}
    if reasoning_effort:
        settings["reasoning_effort"] = reasoning_effort
    # Explicit bounds: the SDK defaults (600s read x retries) can pin a
    # workspace lock for half an hour on a hung endpoint.
    client = AsyncOpenAI(base_url=base_url, api_key=api_key, default_headers=headers,
                         timeout=_llm_timeout(), max_retries=1)
    provider = OpenAIProvider(openai_client=client)
    profile = profile_for_custom(model)
    model_extra = {"profile": profile} if profile is not None else {}
    if _wire() == "responses":
        from pydantic_ai.models.openai import OpenAIResponsesModel  # type: ignore

        instance = OpenAIResponsesModel(name, provider=provider, **model_extra)
    else:
        from pydantic_ai.models.openai import OpenAIChatModel  # type: ignore

        instance = OpenAIChatModel(name, provider=provider, **model_extra)
    from pydantic_ai import Agent  # type: ignore

    extra = {"deps_type": deps_type} if deps_type is not None else {}
    return Agent(instance, output_type=output_type, system_prompt=system,  # type: ignore[arg-type]
                 toolsets=toolsets or [], model_settings=settings,
                 capabilities=caps, **extra)
