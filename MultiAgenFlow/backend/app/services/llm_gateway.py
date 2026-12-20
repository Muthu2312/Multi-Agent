"""Pluggable LLM Provider adapters, connection probing, retries, and circuit breakers."""

from __future__ import annotations

import asyncio
import ipaddress
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.exceptions import AppError
from app.models.agents import LLMProvider, ModelConfiguration
from app.security.secrets import decrypt_secret

DEFAULT_PROVIDER_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "google_gemini": "https://generativelanguage.googleapis.com",
    "ollama": "http://localhost:11434",
    "vllm": "http://localhost:8001/v1",
}

BLOCKED_METADATA_IPS = {"169.254.169.254", "169.254.170.2", "100.100.100.200"}


def validate_provider_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AppError(
            code="INVALID_PROVIDER_URL",
            message="Provider base_url must be a valid http or https URL.",
            status_code=400,
        )
    host = parsed.hostname.lower()
    if host in BLOCKED_METADATA_IPS:
        raise AppError(
            code="SSRF_BLOCKED",
            message="Cloud metadata endpoints are blocked by SSRF policy.",
            status_code=400,
        )
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local:
            raise AppError(
                code="SSRF_BLOCKED",
                message="Link-local IP addresses are blocked by SSRF policy.",
                status_code=400,
            )
    except ValueError:
        pass
    return url.strip().rstrip("/")


@dataclass
class CircuitState:
    failures: int = 0
    open_until: float = 0.0


_circuit_breakers: dict[str, CircuitState] = {}


def _check_circuit(circuit_key: str) -> None:
    state = _circuit_breakers.get(circuit_key)
    if state:
        if state.open_until > time.time():
            raise AppError(
                code="PROVIDER_CIRCUIT_OPEN",
                message="Provider circuit breaker is temporarily open due to repeated failures.",
                status_code=503,
            )
        if state.open_until > 0.0:
            # Cooldown expired: allow probe cleanly without immediately re-tripping on 1st call
            state.open_until = 0.0
            state.failures = 0


def _record_success(circuit_key: str) -> None:
    _circuit_breakers.pop(circuit_key, None)


def _record_failure(circuit_key: str) -> None:
    state = _circuit_breakers.setdefault(circuit_key, CircuitState())
    state.failures += 1
    if state.failures >= 5:
        state.open_until = time.time() + 15.0


@dataclass
class LLMCallResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    provider_name: str
    model_name: str


def _gemini_root_and_interactions_url(base: str) -> tuple[str, str, bool]:
    """Normalize Gemini base URLs whether root or /v1beta/interactions was provided."""
    cleaned = base.rstrip("/")
    use_interactions = cleaned.endswith("/interactions")
    root = cleaned
    for suffix in ("/v1beta/interactions", "/v1/interactions", "/interactions", "/v1beta", "/v1"):
        if root.endswith(suffix):
            root = root[: -len(suffix)]
            break
    interactions_url = (
        cleaned if use_interactions else f"{root}/v1beta/interactions"
    )
    return root, interactions_url, use_interactions


def _extract_gemini_interactions_text(body: dict) -> str:
    texts: list[str] = []
    for step in body.get("steps", []):
        if step.get("type") == "model_output":
            for part in step.get("content", []):
                if isinstance(part, dict) and part.get("text"):
                    texts.append(str(part["text"]))
    if not texts and isinstance(body.get("outputs"), list):
        for out in body["outputs"]:
            if isinstance(out, dict) and out.get("text"):
                texts.append(str(out["text"]))
    return "".join(texts)


async def test_provider_connection(provider: LLMProvider) -> tuple[bool, str, list[str]]:
    """Test real HTTP connectivity against the configured LLM provider endpoint."""
    base = validate_provider_url(provider.base_url) or DEFAULT_PROVIDER_BASE_URLS.get(
        provider.provider_type, ""
    )
    if not base:
        return False, "base_url is required for this provider type.", []

    api_key = decrypt_secret(provider.encrypted_api_key)
    ptype = provider.provider_type

    if ptype in {"openai", "azure_openai", "anthropic", "google_gemini"} and not api_key:
        return False, "API key is not configured for this cloud provider.", []

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if ptype == "ollama":
                resp = await client.get(f"{base}/api/tags")
                resp.raise_for_status()
                models = [m["name"] for m in resp.json().get("models", []) if "name" in m]
                return True, "Connected to Ollama", models[:25]

            if ptype == "anthropic":
                resp = await client.get(
                    f"{base}/v1/models",
                    headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                )
                resp.raise_for_status()
                models = [m["id"] for m in resp.json().get("data", []) if "id" in m]
                return True, "Connected to Anthropic", models[:25]

            if ptype == "google_gemini":
                root, _interactions_url, _ = _gemini_root_and_interactions_url(base)
                resp = await client.get(
                    f"{root}/v1beta/models",
                    headers={"x-goog-api-key": api_key},
                )
                resp.raise_for_status()
                models = [m["name"].replace("models/", "") for m in resp.json().get("models", [])]
                return True, f"Connected to Google Gemini ({len(models)} models available)", models[:100]

            if ptype == "azure_openai":
                api_ver = provider.settings_json.get("api_version", "2024-06-01")
                resp = await client.get(
                    f"{base}/openai/models",
                    params={"api-version": api_ver},
                    headers={"api-key": api_key},
                )
                resp.raise_for_status()
                models = [m["id"] for m in resp.json().get("data", []) if "id" in m]
                return True, "Connected to Azure OpenAI", models[:25]

            # openai, vllm, openai_compatible
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            resp = await client.get(f"{base}/models", headers=headers)
            resp.raise_for_status()
            models = [m["id"] for m in resp.json().get("data", []) if "id" in m]
            return True, f"Connected to {ptype} ({len(models)} models available)", models[:100]

    except httpx.HTTPStatusError as exc:
        return False, f"Upstream HTTP {exc.response.status_code}: {exc.response.text[:200]}", []
    except Exception as exc:
        return False, f"Connection error: {exc}", []


async def _call_single_model(
    *,
    provider: LLMProvider,
    model_cfg: ModelConfiguration,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    timeout_seconds: int,
) -> LLMCallResult:
    cb_key = f"{provider.id}:{model_cfg.model_name}"
    _check_circuit(cb_key)
    base = validate_provider_url(provider.base_url) or DEFAULT_PROVIDER_BASE_URLS.get(
        provider.provider_type, ""
    )
    if not base:
        raise AppError("PROVIDER_MISCONFIGURED", "Missing provider base URL.", 400)

    api_key = decrypt_secret(provider.encrypted_api_key)
    ptype = provider.provider_type

    if ptype in {"openai", "azure_openai", "anthropic", "google_gemini"} and not api_key:
        raise AppError(
            "PROVIDER_MISSING_CREDENTIALS",
            f"Provider '{provider.name}' ({ptype}) does not have an API key configured.",
            400,
        )

    try:
        async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
            if ptype == "anthropic":
                sys_msgs = [m["content"] for m in messages if m["role"] == "system"]
                non_sys = [m for m in messages if m["role"] != "system"]
                resp = await client.post(
                    f"{base}/v1/messages",
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": model_cfg.model_name,
                        "system": "\n\n".join(sys_msgs),
                        "messages": non_sys,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                text = "".join(b.get("text", "") for b in body.get("content", []))
                usage = body.get("usage", {})
                p_tok = int(usage.get("input_tokens", 0))
                c_tok = int(usage.get("output_tokens", 0))

            elif ptype == "google_gemini":
                root, interactions_url, use_interactions = _gemini_root_and_interactions_url(base)
                sys_msgs = [m["content"] for m in messages if m["role"] == "system"]
                sys_text = "\n\n".join(sys_msgs)
                user_text = "\n\n".join(m["content"] for m in messages if m["role"] != "system")

                if use_interactions or provider.settings_json.get("api_mode") == "interactions":
                    payload: dict = {
                        "model": model_cfg.model_name,
                        "input": user_text,
                        "generation_config": {
                            "temperature": temperature,
                            "max_output_tokens": max_tokens,
                        },
                    }
                    if sys_text:
                        payload["system_instruction"] = sys_text
                    resp = await client.post(
                        interactions_url,
                        headers={
                            "x-goog-api-key": api_key,
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                    resp.raise_for_status()
                    body = resp.json()
                    text = _extract_gemini_interactions_text(body)
                    usage = body.get("usage", {})
                    p_tok = int(usage.get("total_input_tokens", 0))
                    c_tok = int(usage.get("total_output_tokens", 0))
                else:
                    gen_payload: dict = {
                        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
                        "generationConfig": {
                            "temperature": temperature,
                            "maxOutputTokens": max_tokens,
                        },
                    }
                    if sys_text:
                        gen_payload["systemInstruction"] = {"parts": [{"text": sys_text}]}
                    resp = await client.post(
                        f"{root}/v1beta/models/{model_cfg.model_name}:generateContent",
                        headers={
                            "x-goog-api-key": api_key,
                            "Content-Type": "application/json",
                        },
                        json=gen_payload,
                    )
                    resp.raise_for_status()
                    body = resp.json()
                    cands = body.get("candidates", [])
                    text = (
                        "".join(
                            p.get("text", "")
                            for p in cands[0].get("content", {}).get("parts", [])
                        )
                        if cands
                        else ""
                    )
                    umeta = body.get("usageMetadata", {})
                    p_tok = int(umeta.get("promptTokenCount", 0))
                    c_tok = int(umeta.get("candidatesTokenCount", 0))

            elif ptype == "ollama":
                resp = await client.post(
                    f"{base}/api/chat",
                    json={
                        "model": model_cfg.model_name,
                        "messages": messages,
                        "stream": False,
                        "options": {"temperature": temperature, "num_predict": max_tokens},
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                text = body.get("message", {}).get("content", "")
                p_tok = int(body.get("prompt_eval_count", 0))
                c_tok = int(body.get("eval_count", 0))

            else:
                # openai, vllm, openai_compatible, azure_openai
                if ptype == "azure_openai":
                    api_ver = provider.settings_json.get("api_version", "2024-06-01")
                    url = f"{base}/openai/deployments/{model_cfg.model_name}/chat/completions?api-version={api_ver}"
                    headers = {"api-key": api_key, "Content-Type": "application/json"}
                else:
                    url = f"{base}/chat/completions"
                    headers = {"Content-Type": "application/json"}
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"

                resp = await client.post(
                    url,
                    headers=headers,
                    json={
                        "model": model_cfg.model_name,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                text = body["choices"][0]["message"]["content"]
                usage = body.get("usage", {})
                p_tok = int(usage.get("prompt_tokens", 0))
                c_tok = int(usage.get("completion_tokens", 0))

        _record_success(cb_key)
        cost = (p_tok / 1000.0) * model_cfg.input_cost_per_1k + (
            c_tok / 1000.0
        ) * model_cfg.output_cost_per_1k
        return LLMCallResult(
            content=text,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=p_tok + c_tok,
            estimated_cost_usd=round(cost, 6),
            provider_name=provider.name,
            model_name=model_cfg.model_name,
        )
    except AppError as exc:
        if exc.code != "PROVIDER_CIRCUIT_OPEN":
            _record_failure(cb_key)
        raise
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status >= 500 or status == 429:
            _record_failure(cb_key)
        detail = exc.response.text[:300]
        raise AppError(
            code="LLM_UPSTREAM_ERROR",
            message=f"Model '{model_cfg.model_name}' HTTP {status}: {detail}",
            status_code=502,
        ) from exc
    except Exception as exc:
        _record_failure(cb_key)
        raise AppError(
            code="LLM_UPSTREAM_ERROR",
            message=f"Model '{model_cfg.model_name}' call failed: {exc}",
            status_code=502,
        ) from exc


async def invoke_with_fallback(
    *,
    primary: tuple[LLMProvider, ModelConfiguration],
    fallback: tuple[LLMProvider, ModelConfiguration] | None,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    timeout_seconds: int,
    max_retries: int = 1,
) -> LLMCallResult:
    """Invoke primary model with retries, falling back to fallback model on error."""
    last_err: Exception | None = None
    p_prov, p_cfg = primary
    attempts = max(1, max_retries + 1)
    for attempt in range(attempts):
        try:
            return await _call_single_model(
                provider=p_prov,
                model_cfg=p_cfg,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_seconds=timeout_seconds,
            )
        except Exception as exc:
            last_err = exc
            if isinstance(exc, AppError) and exc.code == "PROVIDER_CIRCUIT_OPEN":
                break
            if attempt + 1 < attempts:
                await asyncio.sleep(0.8 * (attempt + 1))

    if fallback is not None:
        f_prov, f_cfg = fallback
        return await _call_single_model(
            provider=f_prov,
            model_cfg=f_cfg,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
        )

    assert last_err is not None
    raise last_err
