"""One way to call a model: `structured()` → a validated Pydantic object, or LLMError.

Resilience sits under that one call, cheapest first:

1. The Bedrock model id is a cross-region inference profile, so Bedrock itself already spreads
   requests across a geography.
2. botocore retries throttles and 5xx in adaptive mode (client-side rate limiting, not only backoff).
3. `BEDROCK_FAILOVER_REGION` retries the whole turn in a second region, but only when the primary
   failed in a region-shaped way (throttle, 5xx, timeout) — a bad request would fail there too.
4. A backup provider (`SURAKSHA_FALLBACK_PROVIDER`, OpenAI by default) runs the same Strands agent,
   tools and typed output when Bedrock cannot answer at all.

There is deliberately no fallback *text*. Which provider answered is logged, a failover emits
`LLMDegraded`, `/health/deep` reports the chain, and if everything fails the API says so.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel
from strands import Agent
from strands.models import BedrockModel
from strands.types.exceptions import StructuredOutputException

from config import (
    AWS_REGION,
    BEDROCK_FAILOVER_REGION,
    BEDROCK_MAX_TOKENS,
    BEDROCK_MODEL_ID,
    FALLBACK_MODEL_ID,
    FALLBACK_PROVIDER,
    LLM_PROVIDER,
    OPENAI_MODEL_ID,
)
from core.errors import LLMError
from core.log import log, metric
from core.secrets import secret

T = TypeVar("T", bound=BaseModel)

_BOTO_CONFIG = Config(retries={"mode": "adaptive", "max_attempts": 3}, read_timeout=25, connect_timeout=5)

# Errors that mean "this region cannot serve us right now", as opposed to "this request is bad".
_REGIONAL_FAILURES = frozenset(
    {
        "ThrottlingException",
        "TooManyRequestsException",
        "ServiceQuotaExceededException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelNotReadyException",
        "ModelTimeoutException",
        "RequestTimeout",
    }
)


@dataclass(frozen=True)
class Provider:
    """One link in the chain. `regional_only` links are tried only after a regional failure."""

    name: str
    build: Callable[[float], Any]
    regional_only: bool = False


def is_regional_failure(exc: BaseException) -> bool:
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "")
        status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0)
        return code in _REGIONAL_FAILURES or status == 429 or status >= 500
    # Connection resets and read timeouts are worth a second region too.
    return isinstance(exc, BotoCoreError)


def model_id_for(provider: str) -> str:
    name = (provider or "").lower()
    if name == FALLBACK_PROVIDER.lower() and FALLBACK_MODEL_ID:
        return FALLBACK_MODEL_ID
    if name == "openai":
        return OPENAI_MODEL_ID
    return BEDROCK_MODEL_ID


def _bedrock(temperature: float, region: str = AWS_REGION) -> BedrockModel:
    return BedrockModel(
        model_id=model_id_for("bedrock"),
        region_name=region,
        temperature=temperature,
        max_tokens=BEDROCK_MAX_TOKENS,
        boto_client_config=_BOTO_CONFIG,
    )


def _openai(temperature: float) -> Any:
    from strands.models.openai import OpenAIModel

    key = secret("OPENAI_API_KEY")
    if not key:
        raise LLMError("OpenAI is not configured.", detail="OPENAI_API_KEY missing")
    return OpenAIModel(
        client_args={"api_key": key, "timeout": 20.0, "max_retries": 1},
        model_id=model_id_for("openai"),
        params={"temperature": temperature, "max_tokens": BEDROCK_MAX_TOKENS},
    )


_BUILDERS: dict[str, Callable[[float], Any]] = {
    "bedrock": _bedrock,
    "openai": _openai,
}

_SECRET_FOR = {
    "openai": "OPENAI_API_KEY",
}


def _configured(name: str) -> bool:
    secret_name = _SECRET_FOR.get(name)
    if secret_name:
        return bool(secret(secret_name))
    return name == "bedrock"


def fallback_available() -> bool:
    fallback = FALLBACK_PROVIDER.lower()
    return fallback in _BUILDERS and fallback != LLM_PROVIDER.lower() and _configured(fallback)


def providers() -> list[Provider]:
    """Primary first, then Bedrock's second region, then a configured, different backup."""
    primary = LLM_PROVIDER.lower()
    if primary not in _BUILDERS:
        primary = "bedrock"
    chain = [Provider(primary, _BUILDERS[primary])]
    if primary == "bedrock" and BEDROCK_FAILOVER_REGION and BEDROCK_FAILOVER_REGION != AWS_REGION:
        region = BEDROCK_FAILOVER_REGION
        chain.append(Provider(f"bedrock@{region}", lambda temperature: _bedrock(temperature, region), regional_only=True))
    fallback = FALLBACK_PROVIDER.lower()
    if fallback in _BUILDERS and fallback != primary and _configured(fallback):
        chain.append(Provider(fallback, _BUILDERS[fallback]))
    return chain


def finish_instruction(model: type[BaseModel]) -> str:
    return f"\n\nWhen you are done, finish by calling the {model.__name__} tool exactly once."


async def structured(
    task: str,
    system: str,
    prompt: str,
    output: type[T],
    *,
    tools: Sequence[Any] = (),
    hooks: Sequence[Any] = (),
    invocation_state: dict[str, Any] | None = None,
    max_turns: int = 4,
    temperature: float = 0.2,
) -> T:
    """Run a fresh agent per call (agents are not safe to share across concurrent requests)."""
    last: BaseException | None = None
    for index, provider in enumerate(providers()):
        if provider.regional_only and not (last is not None and is_regional_failure(last)):
            continue
        if index > 0 and last is not None:
            log("llm_failover", task=task, to=provider.name, error=str(last))
        started = time.perf_counter()
        try:
            agent = Agent(
                model=provider.build(temperature),
                system_prompt=system + finish_instruction(output),
                tools=list(tools),
                hooks=list(hooks),
                callback_handler=None,
            )
            result = await agent.invoke_async(
                prompt,
                structured_output_model=output,
                invocation_state=dict(invocation_state or {}),
                limits={"turns": max_turns},
            )
        except (StructuredOutputException, ClientError, BotoCoreError, LLMError) as exc:
            last = exc
            _record(task, provider.name, started, ok=False, error=exc)
            continue
        except Exception as exc:  # provider-specific failures surface here too
            last = exc
            _record(task, provider.name, started, ok=False, error=repr(exc))
            continue
        parsed = result.structured_output
        if parsed is not None and isinstance(parsed, output):
            _record(task, provider.name, started, ok=True, usage=_usage(result), degraded=index > 0)
            return parsed
        last = StructuredOutputException(f"no structured output (stop_reason={result.stop_reason})")
        _record(task, provider.name, started, ok=False, error=last)

    raise LLMError("Suraksha is having trouble thinking right now.", detail=f"{task}: {last}")


def _usage(result: Any) -> dict[str, Any]:
    try:
        return dict(result.metrics.accumulated_usage)
    except Exception:
        return {}


def _record(
    task: str,
    provider: str,
    started: float,
    *,
    ok: bool,
    error: Any = None,
    usage: dict[str, Any] | None = None,
    degraded: bool = False,
) -> None:
    ms = round((time.perf_counter() - started) * 1000)
    metric("LLMLatency", ms, "Milliseconds", Task=task, Provider=provider)
    if not ok:
        metric("LLMError", 1, "Count", Task=task, Provider=provider)
        log("llm_error", task=task, provider=provider, ms=ms, error=str(error))
        return
    if degraded:
        # Visible on purpose: the primary provider is down and Suraksha is running on a backup.
        metric("LLMDegraded", 1, "Count", Task=task, Provider=provider)
    log("llm_ok", task=task, provider=provider, degraded=degraded, ms=ms, usage=usage or {})
