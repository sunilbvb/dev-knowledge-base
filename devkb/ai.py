"""Unified AI Engine supporting Local AI (Ollama, LM Studio / OpenAI-compatible), Cloud API Keys, and Offline Synthesis."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from devkb.store import KnowledgeBaseStore


TEMPLATES: Dict[str, Dict[str, str]] = {
    "how-to": {
        "name": "How-To Guide",
        "description": "Step-by-step developer instructions, configuration steps, and verification.",
        "outline": "Overview / Goal, Prerequisites, Step-by-Step Instructions, Configuration / Code Example, Verification, Related Notes",
    },
    "troubleshooting": {
        "name": "Troubleshooting & Runbook",
        "description": "Diagnose symptoms, root cause, immediate workaround, and permanent fix.",
        "outline": "Symptom / Error Message, Root Cause, Quick Workaround, Permanent Solution, Prevention & Monitoring",
    },
    "adr": {
        "name": "Architecture Decision (ADR)",
        "description": "Capture technical context, chosen architecture, trade-offs, and consequences.",
        "outline": "Status & Context, Decision Drivers, Considered Options, Chosen Decision, Consequences & Follow-ups",
    },
    "api-reference": {
        "name": "API / CLI Reference",
        "description": "Document endpoints, parameters, auth headers, payloads, and error codes.",
        "outline": "Overview, Authentication, Endpoints / Commands, Request & Response Examples, Error Handling",
    },
    "onboarding": {
        "name": "Project Onboarding",
        "description": "Get new developers running locally with architecture overview and conventions.",
        "outline": "Project Purpose, Architecture Overview, Local Setup, Running Tests, Common Workflows",
    },
    "prd": {
        "name": "Product Requirements (PRD)",
        "description": "Define product goals, user personas, functional scope, non-functional criteria, and milestones.",
        "outline": "Problem Statement & Goals, User Personas & Stories, Functional Requirements, Non-Functional Requirements, Success Metrics & Milestones, Open Questions",
    },
    "ard": {
        "name": "Architecture Requirements (ARD)",
        "description": "Specify system architecture, component boundaries, data flow, integrations, security, and scaling.",
        "outline": "System Context & Goals, High-Level Architecture & Diagram, Components & Data Flow, API & Integration Contracts, Security, Reliability & Scale, Risks & Trade-offs",
    },
}


class AIProviderError(RuntimeError):
    """Raised when an AI provider call fails or is misconfigured."""


def _http_json(
    url: str,
    method: str = "GET",
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 90,
) -> Dict[str, Any]:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    is_local = any(host in url for host in ("//localhost", "//127.0.0.1", "//[::1]"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if is_local else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise AIProviderError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise AIProviderError(f"Could not connect to {url}: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise AIProviderError(f"Invalid JSON response from {url}: {exc}") from exc


def discover_models(
    provider: str,
    base_url: Optional[str] = None,
    api_key: str = "",
) -> Dict[str, Any]:
    """Probe a local or cloud AI endpoint for available models and health status."""
    provider = provider.lower().strip()
    if provider == "ollama":
        root = (base_url or "http://localhost:11434").rstrip("/")
        data = _http_json(f"{root}/api/tags", timeout=5)
        models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        return {"ok": True, "provider": "ollama", "base_url": root, "models": models}

    if provider in ("local_openai", "openai", "openrouter"):
        default_urls = {
            "local_openai": "http://localhost:1234/v1",
            "openai": "https://api.openai.com/v1",
            "openrouter": "https://openrouter.ai/api/v1",
        }
        root = (base_url or default_urls[provider]).rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        data = _http_json(f"{root}/models", headers=headers, timeout=8)
        models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        return {"ok": True, "provider": provider, "base_url": root, "models": sorted(models)[:60]}

    if provider == "anthropic":
        return {
            "ok": bool(api_key),
            "provider": "anthropic",
            "base_url": (base_url or "https://api.anthropic.com").rstrip("/"),
            "models": [
                "claude-sonnet-4-20250514",
                "claude-3-7-sonnet-latest",
                "claude-3-5-haiku-latest",
            ],
        }

    if provider == "gemini":
        root = (base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        if api_key:
            data = _http_json(f"{root}/v1beta/models?key={api_key}", timeout=8)
            models = [
                m.get("name", "").replace("models/", "")
                for m in data.get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
            return {"ok": True, "provider": "gemini", "base_url": root, "models": models[:40]}
        return {
            "ok": False,
            "provider": "gemini",
            "base_url": root,
            "models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        }

    if provider == "offline":
        return {"ok": True, "provider": "offline", "base_url": "local-synthesizer", "models": ["devkb-offline-synthesizer"]}

    raise AIProviderError(f"Unsupported provider: {provider}")


def _find_lms_binary() -> Optional[str]:
    found = shutil.which("lms")
    if found:
        return found
    candidate = Path.home() / ".lmstudio" / "bin" / "lms"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def _scan_ollama_manifests() -> List[Dict[str, Any]]:
    manifests_root = Path.home() / ".ollama" / "models" / "manifests"
    if not manifests_root.is_dir():
        return []
    found: List[Dict[str, Any]] = []
    library_dir = manifests_root / "registry.ollama.ai" / "library"
    if library_dir.is_dir():
        for model_dir in sorted(library_dir.iterdir()):
            if not model_dir.is_dir():
                continue
            for tag_file in sorted(model_dir.iterdir()):
                if tag_file.is_file():
                    name = f"{model_dir.name}:{tag_file.name}"
                    found.append(
                        {
                            "id": name,
                            "display_name": name,
                            "provider": "ollama",
                            "runtime": "ollama",
                            "status": "installed",
                            "params": "",
                            "quantization": "",
                            "size_gb": None,
                            "can_auto_load": False,
                        }
                    )
    return found


def _scan_lmstudio_models() -> List[Dict[str, Any]]:
    lms_bin = _find_lms_binary()
    if lms_bin:
        try:
            proc = subprocess.run(
                [lms_bin, "ls", "--json"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                items = json.loads(proc.stdout)
                results: List[Dict[str, Any]] = []
                for item in items:
                    if item.get("type") == "embedding":
                        continue
                    model_key = item.get("selectedVariant") or item.get("modelKey") or item.get("path")
                    if not model_key:
                        continue
                    size_bytes = item.get("sizeBytes") or 0
                    quant = (item.get("quantization") or {}).get("name", "")
                    results.append(
                        {
                            "id": item.get("modelKey") or model_key,
                            "variant": model_key,
                            "display_name": item.get("displayName") or model_key,
                            "provider": "local_openai",
                            "runtime": "lmstudio",
                            "status": "installed",
                            "params": item.get("paramsString") or "",
                            "quantization": quant,
                            "size_gb": round(size_bytes / (1024 ** 3), 1) if size_bytes else None,
                            "can_auto_load": True,
                        }
                    )
                if results:
                    return results
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass

    # Fallback filesystem scan if lms CLI is absent
    results = []
    for base in (Path.home() / ".lmstudio" / "models", Path.home() / ".cache" / "lm-studio" / "models"):
        if not base.is_dir():
            continue
        for publisher_dir in sorted(base.iterdir()):
            if not publisher_dir.is_dir() or publisher_dir.name.startswith("."):
                continue
            for model_dir in sorted(publisher_dir.iterdir()):
                if not model_dir.is_dir() or model_dir.name.startswith("."):
                    continue
                if any(model_dir.glob("*.safetensors")) or any(model_dir.glob("*.gguf")):
                    model_id = f"{publisher_dir.name}/{model_dir.name}"
                    results.append(
                        {
                            "id": model_id,
                            "display_name": model_dir.name,
                            "provider": "local_openai",
                            "runtime": "lmstudio",
                            "status": "installed",
                            "params": "",
                            "quantization": "",
                            "size_gb": None,
                            "can_auto_load": bool(lms_bin),
                        }
                    )
    return results


def discover_installed_local_models(
    ollama_url: str = "http://localhost:11434",
    local_openai_url: str = "http://localhost:1234/v1",
) -> Dict[str, Any]:
    """Discover all locally installed and running models across Ollama, LM Studio, and OpenAI-compatible servers."""
    models_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    runtimes: Dict[str, Dict[str, Any]] = {
        "ollama": {"running": False, "base_url": ollama_url.rstrip("/")},
        "lmstudio": {"running": False, "base_url": local_openai_url.rstrip("/"), "cli_available": bool(_find_lms_binary())},
    }

    # 1. Disk-installed Ollama & LM Studio models
    for item in _scan_ollama_manifests():
        models_by_key[(item["provider"], item["id"])] = item
    for item in _scan_lmstudio_models():
        models_by_key[(item["provider"], item["id"])] = item

    # 2. Running Ollama server
    try:
        ol_probe = discover_models("ollama", base_url=ollama_url)
        runtimes["ollama"]["running"] = True
        for name in ol_probe.get("models", []):
            key = ("ollama", name)
            existing = models_by_key.get(key)
            if existing:
                existing["status"] = "running"
            else:
                models_by_key[key] = {
                    "id": name,
                    "display_name": name,
                    "provider": "ollama",
                    "runtime": "ollama",
                    "status": "running",
                    "params": "",
                    "quantization": "",
                    "size_gb": None,
                    "can_auto_load": False,
                }
    except AIProviderError:
        pass

    # 3. Running LM Studio / llama.cpp / vLLM OpenAI-compatible server
    try:
        lo_probe = discover_models("local_openai", base_url=local_openai_url)
        runtimes["lmstudio"]["running"] = True
        for mid in lo_probe.get("models", []):
            if "embedding" in mid.lower():
                continue
            key = ("local_openai", mid)
            existing = models_by_key.get(key)
            if existing:
                existing["status"] = "loaded"
            else:
                models_by_key[key] = {
                    "id": mid,
                    "display_name": mid,
                    "provider": "local_openai",
                    "runtime": "lmstudio",
                    "status": "loaded",
                    "params": "",
                    "quantization": "",
                    "size_gb": None,
                    "can_auto_load": False,
                }
    except AIProviderError:
        pass

    models = sorted(
        models_by_key.values(),
        key=lambda m: (0 if m["status"] in ("loaded", "running") else 1, m["runtime"], m["display_name"].lower()),
    )
    return {"models": models, "runtimes": runtimes}


def load_local_model(model_id: str, runtime: str = "lmstudio") -> Dict[str, Any]:
    """Start LM Studio local server if needed and load the selected installed model."""
    if runtime != "lmstudio":
        raise AIProviderError(f"Auto-loading is currently supported for LM Studio (got {runtime}).")
    lms_bin = _find_lms_binary()
    if not lms_bin:
        raise AIProviderError("LM Studio CLI (`lms`) was not found. Start the Local Server inside LM Studio manually.")

    srv = subprocess.run([lms_bin, "server", "start"], capture_output=True, text=True, timeout=20, check=False)
    if srv.returncode != 0 and "already running" not in (srv.stdout + srv.stderr).lower():
        raise AIProviderError(f"Could not start LM Studio server: {(srv.stderr or srv.stdout).strip()}")

    load_proc = subprocess.run([lms_bin, "load", model_id, "-y"], capture_output=True, text=True, timeout=120, check=False)
    if load_proc.returncode != 0:
        raise AIProviderError(f"Failed to load model `{model_id}`: {(load_proc.stderr or load_proc.stdout).strip()}")

    return {"ok": True, "model": model_id, "runtime": "lmstudio", "message": (load_proc.stdout or "Loaded").strip()}


def _resolve_provider_settings(
    store: KnowledgeBaseStore,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Tuple[str, str, str, str]:
    cfg = store.get_config()["ai"]
    chosen_provider = (provider or cfg.get("active_provider") or "ollama").lower().strip()
    p_cfg = cfg.get(chosen_provider, {}) if isinstance(cfg.get(chosen_provider), dict) else {}
    chosen_model = (model or p_cfg.get("model") or "").strip()
    chosen_url = (base_url or p_cfg.get("base_url") or "").strip().rstrip("/")
    resolved_key = store.resolve_api_key(chosen_provider, inline_key=api_key)
    return chosen_provider, chosen_model, chosen_url, resolved_key


def _http_stream_lines(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 120,
) -> Iterator[str]:
    req_headers = {"Accept": "text/event-stream, application/json", "Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    is_local = any(host in url for host in ("//localhost", "//127.0.0.1", "//[::1]"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if is_local else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            for raw_line in resp:
                yield raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise AIProviderError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise AIProviderError(f"Could not connect to {url}: {exc.reason}") from exc


def _attach_vision_to_messages(
    messages: List[Dict[str, Any]],
    image_data_urls: Optional[List[str]],
    provider: str,
) -> List[Dict[str, Any]]:
    if not image_data_urls:
        return messages
    cloned = [dict(m) for m in messages]
    last_user_idx = next((i for i in range(len(cloned) - 1, -1, -1) if cloned[i]["role"] == "user"), None)
    if last_user_idx is None:
        return cloned
    text_content = str(cloned[last_user_idx]["content"])

    if provider == "ollama":
        b64_images = [u.split(",", 1)[1] if "," in u else u for u in image_data_urls]
        cloned[last_user_idx]["images"] = b64_images
    elif provider in ("local_openai", "openai", "openrouter"):
        parts: List[Dict[str, Any]] = [{"type": "text", "text": text_content}]
        for url in image_data_urls:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        cloned[last_user_idx]["content"] = parts
    elif provider == "anthropic":
        parts = [{"type": "text", "text": text_content}]
        for url in image_data_urls:
            mime = "image/png"
            b64 = url
            if url.startswith("data:") and "," in url:
                header, b64 = url.split(",", 1)
                mime = header.split(";")[0].replace("data:", "") or "image/png"
            parts.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        cloned[last_user_idx]["content"] = parts
    return cloned


def call_llm(
    store: KnowledgeBaseStore,
    messages: List[Dict[str, Any]],
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: float = 0.3,
    image_data_urls: Optional[List[str]] = None,
) -> Tuple[str, str, str]:
    """Call the configured AI provider and return (text, provider_used, model_used)."""
    chosen_provider, chosen_model, chosen_url, resolved_key = _resolve_provider_settings(
        store, provider=provider, model=model, base_url=base_url, api_key=api_key
    )
    msg_list = _attach_vision_to_messages(messages, image_data_urls, chosen_provider)

    if chosen_provider == "ollama":
        url = f"{chosen_url or 'http://localhost:11434'}/api/chat"
        mdl = chosen_model or "llama3.2"
        resp = _http_json(
            url,
            method="POST",
            payload={
                "model": mdl,
                "messages": msg_list,
                "stream": False,
                "options": {"temperature": temperature},
            },
            timeout=120,
        )
        content = resp.get("message", {}).get("content", "")
        if not content:
            raise AIProviderError("Ollama returned an empty response.")
        return content, "ollama", mdl

    if chosen_provider in ("local_openai", "openai", "openrouter"):
        defaults = {
            "local_openai": ("http://localhost:1234/v1", "local-model"),
            "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
            "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
        }
        def_url, def_model = defaults[chosen_provider]
        url = f"{chosen_url or def_url}/chat/completions"
        mdl = chosen_model or def_model
        if chosen_provider in ("openai", "openrouter") and not resolved_key:
            raise AIProviderError(f"Missing API key for {chosen_provider}. Add it in AI Providers or set the environment variable.")
        headers: Dict[str, str] = {}
        if resolved_key:
            headers["Authorization"] = f"Bearer {resolved_key}"
        if chosen_provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/dev-kb/dev-knowledge-base"
            headers["X-Title"] = "DevKB"
        resp = _http_json(
            url,
            method="POST",
            payload={"model": mdl, "messages": msg_list, "temperature": temperature},
            headers=headers,
            timeout=120,
        )
        choices = resp.get("choices", [])
        content = choices[0].get("message", {}).get("content", "") if choices else ""
        if not content:
            raise AIProviderError(f"{chosen_provider} returned an empty response.")
        return content, chosen_provider, mdl

    if chosen_provider == "anthropic":
        if not resolved_key:
            raise AIProviderError("Missing Anthropic API key. Add it in AI Providers or set ANTHROPIC_API_KEY.")
        url = f"{chosen_url or 'https://api.anthropic.com'}/v1/messages"
        mdl = chosen_model or "claude-sonnet-4-20250514"
        system_parts = [str(m["content"]) for m in msg_list if m["role"] == "system"]
        chat_msgs = [m for m in msg_list if m["role"] != "system"]
        payload: Dict[str, Any] = {
            "model": mdl,
            "max_tokens": 4096,
            "temperature": temperature,
            "messages": chat_msgs,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        resp = _http_json(
            url,
            method="POST",
            payload=payload,
            headers={
                "x-api-key": resolved_key,
                "anthropic-version": "2023-06-01",
            },
            timeout=120,
        )
        blocks = resp.get("content", [])
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        if not text:
            raise AIProviderError("Anthropic returned an empty response.")
        return text, "anthropic", mdl

    if chosen_provider == "gemini":
        if not resolved_key:
            raise AIProviderError("Missing Gemini API key. Add it in AI Providers or set GEMINI_API_KEY.")
        mdl = chosen_model or "gemini-2.5-flash"
        root = chosen_url or "https://generativelanguage.googleapis.com"
        url = f"{root}/v1beta/models/{mdl}:generateContent?key={resolved_key}"
        system_parts = [str(m["content"]) for m in msg_list if m["role"] == "system"]
        contents = []
        for idx, m in enumerate(msg_list):
            if m["role"] == "system":
                continue
            parts: List[Dict[str, Any]] = [{"text": str(m["content"])}]
            if idx == len(msg_list) - 1 and image_data_urls:
                for img in image_data_urls:
                    mime = "image/png"
                    b64 = img
                    if img.startswith("data:") and "," in img:
                        hdr, b64 = img.split(",", 1)
                        mime = hdr.split(";")[0].replace("data:", "") or "image/png"
                    parts.append({"inlineData": {"mimeType": mime, "data": b64}})
            contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts})
        payload = {
            "contents": contents,
            "generationConfig": {"temperature": temperature},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        resp = _http_json(url, method="POST", payload=payload, timeout=120)
        candidates = resp.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "\n".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise AIProviderError("Gemini returned an empty response.")
        return text, "gemini", mdl

    raise AIProviderError(f"Unknown AI provider: {chosen_provider}")


def stream_llm(
    store: KnowledgeBaseStore,
    messages: List[Dict[str, Any]],
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: float = 0.3,
    image_data_urls: Optional[List[str]] = None,
) -> Iterator[Dict[str, str]]:
    """Stream text deltas from Local or Cloud LLM providers."""
    chosen_provider, chosen_model, chosen_url, resolved_key = _resolve_provider_settings(
        store, provider=provider, model=model, base_url=base_url, api_key=api_key
    )
    msg_list = _attach_vision_to_messages(messages, image_data_urls, chosen_provider)

    if chosen_provider == "ollama":
        mdl = chosen_model or "llama3.2"
        yield {"type": "meta", "provider": "ollama", "model": mdl}
        url = f"{chosen_url or 'http://localhost:11434'}/api/chat"
        for line in _http_stream_lines(
            url,
            {"model": mdl, "messages": msg_list, "stream": True, "options": {"temperature": temperature}},
        ):
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
                delta = chunk.get("message", {}).get("content", "")
                if delta:
                    yield {"type": "delta", "text": delta}
            except json.JSONDecodeError:
                continue
        return

    if chosen_provider in ("local_openai", "openai", "openrouter"):
        defaults = {
            "local_openai": ("http://localhost:1234/v1", "local-model"),
            "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
            "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
        }
        def_url, def_model = defaults[chosen_provider]
        mdl = chosen_model or def_model
        if chosen_provider in ("openai", "openrouter") and not resolved_key:
            raise AIProviderError(f"Missing API key for {chosen_provider}.")
        headers: Dict[str, str] = {}
        if resolved_key:
            headers["Authorization"] = f"Bearer {resolved_key}"
        yield {"type": "meta", "provider": chosen_provider, "model": mdl}
        url = f"{chosen_url or def_url}/chat/completions"
        for line in _http_stream_lines(
            url,
            {"model": mdl, "messages": msg_list, "temperature": temperature, "stream": True},
            headers=headers,
        ):
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                obj = json.loads(data_str)
                delta = obj.get("choices", [{}])[0].get("delta", {}).get("content", "")
                if delta:
                    yield {"type": "delta", "text": delta}
            except (json.JSONDecodeError, IndexError):
                continue
        return

    if chosen_provider == "anthropic":
        if not resolved_key:
            raise AIProviderError("Missing Anthropic API key.")
        mdl = chosen_model or "claude-sonnet-4-20250514"
        yield {"type": "meta", "provider": "anthropic", "model": mdl}
        system_parts = [str(m["content"]) for m in msg_list if m["role"] == "system"]
        chat_msgs = [m for m in msg_list if m["role"] != "system"]
        payload: Dict[str, Any] = {
            "model": mdl,
            "max_tokens": 4096,
            "temperature": temperature,
            "messages": chat_msgs,
            "stream": True,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        for line in _http_stream_lines(
            f"{chosen_url or 'https://api.anthropic.com'}/v1/messages",
            payload,
            headers={"x-api-key": resolved_key, "anthropic-version": "2023-06-01"},
        ):
            if not line.startswith("data:"):
                continue
            try:
                obj = json.loads(line[5:].strip())
                if obj.get("type") == "content_block_delta":
                    delta = obj.get("delta", {}).get("text", "")
                    if delta:
                        yield {"type": "delta", "text": delta}
            except json.JSONDecodeError:
                continue
        return

    # Gemini or fallback: emit full text cleanly
    text, used_p, used_m = call_llm(
        store,
        messages=messages,
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=temperature,
        image_data_urls=image_data_urls,
    )
    yield {"type": "meta", "provider": used_p, "model": used_m}
    yield {"type": "delta", "text": text}


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    raw = raw.strip()
    # Try direct JSON first
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Try fenced ```json ... ```
    fence_match = re.search(r"```(?:json)?\s*\n(\{.*?\})\s*\n```", raw, re.DOTALL)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    # Try outermost braces
    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(raw[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def synthesize_offline_article(
    description: str = "",
    source_markdown: str = "",
    source_name: str = "",
    template: str = "how-to",
    folder: str = "",
) -> Dict[str, Any]:
    """Deterministic offline synthesizer that turns Markdown/docs/descriptions into a structured KB entry."""
    combined = (source_markdown or "").strip()
    desc = (description or "").strip()

    # Extract title from H1 or first meaningful line
    title = ""
    if combined:
        for line in combined.splitlines():
            s = line.strip()
            if s.startswith("# "):
                title = s[2:].strip()
                break
    if not title and desc:
        first_line = desc.splitlines()[0].strip().lstrip("#*- ")
        title = first_line[:90]
    if not title and source_name:
        title = re.sub(r"[_-]+", " ", source_name.rsplit(".", 1)[0]).strip().title()
    title = title or "Developer Knowledge Base Entry"

    # Extract tags from code languages, filenames, and technical keywords
    tags: List[str] = []
    for lang in re.findall(r"```([a-zA-Z0-9_+-]+)", combined + "\n" + desc):
        low = lang.lower()
        if low not in tags and len(low) <= 16:
            tags.append(low)
    keyword_map = {
        "docker": "docker",
        "kubernetes": "kubernetes",
        "k8s": "kubernetes",
        "git": "git",
        "python": "python",
        "typescript": "typescript",
        "react": "react",
        "postgres": "postgres",
        "ollama": "ollama",
        "api": "api",
        "auth": "auth",
        "ci/cd": "ci-cd",
    }
    lower_all = (title + "\n" + combined + "\n" + desc).lower()
    for kw, tag in keyword_map.items():
        if kw in lower_all and tag not in tags:
            tags.append(tag)
    if template not in tags:
        tags.append(template)
    tags = tags[:6]

    tpl_info = TEMPLATES.get(template, TEMPLATES["how-to"])
    body_parts: List[str] = []

    if desc and combined:
        body_parts.append(f"## Overview\n\n{desc}\n")
        cleaned_md = re.sub(r"^#\s+.+\n*", "", combined, count=1).strip()
        body_parts.append(cleaned_md)
    elif combined:
        cleaned_md = re.sub(r"^#\s+.+\n*", "", combined, count=1).strip()
        if "## " in cleaned_md:
            body_parts.append(cleaned_md)
        else:
            body_parts.append(f"## Overview\n\n{cleaned_md}")
    else:
        sections = [s.strip() for s in tpl_info["outline"].split(",")]
        body_parts.append(f"## {sections[0]}\n\n{desc or 'Document the context and goal here.'}\n")
        for sec in sections[1:]:
            body_parts.append(f"## {sec}\n\n- Add details for **{sec}**.\n")

    if source_name:
        body_parts.append(f"\n> [!NOTE]\n> Synthesized from `{source_name}` using DevKB Offline Synthesizer.\n")

    return {
        "title": title,
        "folder": folder or tpl_info["name"],
        "tags": tags,
        "callout": {
            "type": "info",
            "text": f"Generated with DevKB Offline Synthesizer ({tpl_info['name']}). Review and refine steps before publishing.",
        },
        "body": "\n\n".join(p.strip() for p in body_parts if p.strip()) + "\n",
        "provider_used": "offline",
        "model_used": "devkb-offline-synthesizer",
    }


def _build_generate_prompts(
    description: str = "",
    source_markdown: str = "",
    source_name: str = "",
    template: str = "how-to",
    folder: str = "",
    has_images: bool = False,
) -> Tuple[str, str, Dict[str, str]]:
    tpl_info = TEMPLATES.get(template, TEMPLATES["how-to"])
    system_prompt = (
        "You are DevKB, an expert developer documentation architect modeled after JetBrains YouTrack Knowledge Base.\n"
        "Convert the provided markdown files, project documentation, code, screenshots, or developer description into a clear, accurate, "
        "well-structured Knowledge Base article.\n\n"
        "Return ONLY a single valid JSON object with these keys:\n"
        '{\n'
        '  "title": "Concise, actionable article title (no # prefix)",\n'
        '  "folder": "Suggested folder path like Architecture/Auth or How to",\n'
        '  "tags": ["tag1", "tag2", "tag3"],\n'
        '  "callout": {"type": "info|tip|warning", "text": "Optional 1-sentence summary or important note"} or null,\n'
        '  "body": "Full GitHub-flavored Markdown body with clear H2 sections, fenced code blocks, callouts (> [!NOTE], > [!TIP], > [!WARNING]), checklists, and verification steps. Do NOT repeat the H1 title."\n'
        '}\n'
    )
    user_parts = [f"Target Template: {tpl_info['name']} ({tpl_info['outline']})"]
    if folder:
        user_parts.append(f"Preferred Folder: {folder}")
    if source_name:
        user_parts.append(f"Source File/Project: {source_name}")
    if has_images:
        user_parts.append("Attached visual screenshot/diagram(s) are included; inspect UI elements, errors, or architecture carefully.")
    if description.strip():
        user_parts.append(f"Developer Description / Instructions:\n{description.strip()}")
    if source_markdown.strip():
        clipped = source_markdown.strip()[:18000]
        user_parts.append(f"Source Documentation / Markdown / Code:\n```\n{clipped}\n```")
    return system_prompt, "\n\n".join(user_parts), tpl_info


def _finalize_generated_article(
    raw_text: str,
    used_provider: str,
    used_model: str,
    template: str,
    folder: str,
    tpl_info: Dict[str, str],
) -> Dict[str, Any]:
    parsed = _extract_json_object(raw_text)
    if parsed and parsed.get("body"):
        tags = parsed.get("tags") if isinstance(parsed.get("tags"), list) else []
        callout = parsed.get("callout") if isinstance(parsed.get("callout"), dict) else None
        return {
            "title": str(parsed.get("title") or "Generated Knowledge Base Article").strip(),
            "folder": str(folder or parsed.get("folder") or tpl_info["name"]).strip("/"),
            "tags": [str(t).strip().lower() for t in tags if str(t).strip()][:8],
            "callout": callout,
            "body": str(parsed["body"]).strip() + "\n",
            "provider_used": used_provider,
            "model_used": used_model,
        }

    title = "Generated Knowledge Base Article"
    body = raw_text.strip()
    lines = body.splitlines()
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        body = "\n".join(lines[1:]).strip()

    return {
        "title": title,
        "folder": folder or tpl_info["name"],
        "tags": [template, "ai-generated"],
        "callout": None,
        "body": body + "\n",
        "provider_used": used_provider,
        "model_used": used_model,
    }


def generate_kb_entry(
    store: KnowledgeBaseStore,
    description: str = "",
    source_markdown: str = "",
    source_name: str = "",
    template: str = "how-to",
    folder: str = "",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    image_data_urls: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Generate a structured YouTrack-style Knowledge Base article from markdown, docs, images, or description."""
    chosen_provider = (provider or store.get_config()["ai"].get("active_provider") or "ollama").lower().strip()
    if chosen_provider == "offline":
        return synthesize_offline_article(
            description=description,
            source_markdown=source_markdown,
            source_name=source_name,
            template=template,
            folder=folder,
        )

    system_prompt, user_prompt, tpl_info = _build_generate_prompts(
        description=description,
        source_markdown=source_markdown,
        source_name=source_name,
        template=template,
        folder=folder,
        has_images=bool(image_data_urls),
    )

    raw_text, used_provider, used_model = call_llm(
        store=store,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=0.25,
        image_data_urls=image_data_urls,
    )
    return _finalize_generated_article(raw_text, used_provider, used_model, template, folder, tpl_info)


def stream_generate_kb_entry(
    store: KnowledgeBaseStore,
    description: str = "",
    source_markdown: str = "",
    source_name: str = "",
    template: str = "how-to",
    folder: str = "",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    image_data_urls: Optional[List[str]] = None,
) -> Iterator[Dict[str, Any]]:
    """Stream generation progress and yield a final structured KB entry."""
    chosen_provider = (provider or store.get_config()["ai"].get("active_provider") or "ollama").lower().strip()
    if chosen_provider == "offline":
        res = synthesize_offline_article(
            description=description,
            source_markdown=source_markdown,
            source_name=source_name,
            template=template,
            folder=folder,
        )
        yield {"type": "delta", "text": res["body"]}
        yield {"type": "result", "generated": res}
        return

    system_prompt, user_prompt, tpl_info = _build_generate_prompts(
        description=description,
        source_markdown=source_markdown,
        source_name=source_name,
        template=template,
        folder=folder,
        has_images=bool(image_data_urls),
    )
    chunks: List[str] = []
    used_provider = chosen_provider
    used_model = model or ""
    for ev in stream_llm(
        store=store,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=0.25,
        image_data_urls=image_data_urls,
    ):
        if ev["type"] == "meta":
            used_provider = ev["provider"]
            used_model = ev["model"]
            yield ev
        elif ev["type"] == "delta":
            chunks.append(ev["text"])
            yield ev

    res = _finalize_generated_article("".join(chunks), used_provider, used_model, template, folder, tpl_info)
    yield {"type": "result", "generated": res}


def generate_from_git(
    store: KnowledgeBaseStore,
    repo_dir: str | Path,
    rev_range: str = "HEAD~5..HEAD",
    template: str = "adr",
    folder: str = "Changelog & Decisions",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect recent Git commits and diffs in a repo and synthesize a Knowledge Base entry."""
    repo = Path(repo_dir).expanduser().resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo}")

    log_proc = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline", "-n", "15", rev_range],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if log_proc.returncode != 0:
        # Fallback when repo has fewer commits than rev_range
        log_proc = subprocess.run(
            ["git", "-C", str(repo), "log", "--oneline", "-n", "10"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if log_proc.returncode != 0:
            raise AIProviderError(f"Not a valid git repository or range: {(log_proc.stderr or log_proc.stdout).strip()}")
        diff_proc = subprocess.run(
            ["git", "-C", str(repo), "show", "--stat", "--patch", "-n", "3"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    else:
        diff_proc = subprocess.run(
            ["git", "-C", str(repo), "diff", "--stat", "--patch", rev_range],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    git_context = f"## Commits\n{log_proc.stdout.strip()}\n\n## Diff Summary & Changes\n{diff_proc.stdout.strip()[:14000]}"
    return generate_kb_entry(
        store=store,
        description=f"Synthesize a developer Knowledge Base entry summarizing the architecture, usage, or breaking changes from recent Git commits ({rev_range}) in `{repo.name}`.",
        source_markdown=git_context,
        source_name=f"{repo.name}:{rev_range}",
        template=template,
        folder=folder,
        provider=provider,
        model=model,
        api_key=api_key,
    )


def transform_article_with_ai(
    store: KnowledgeBaseStore,
    title: str,
    body: str,
    action: str = "polish",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Run an AI assist action (polish, summarize, troubleshooting, faq) on an existing article."""
    chosen_provider = (provider or store.get_config()["ai"].get("active_provider") or "ollama").lower().strip()
    action_prompts = {
        "polish": "Improve clarity, structure, headings, and formatting while preserving every technical detail and code snippet.",
        "troubleshooting": "Append a practical 'Troubleshooting & Common Pitfalls' section with symptom, cause, and fix items tailored to this article.",
        "faq": "Append a concise 'Frequently Asked Questions' section addressing edge cases developers hit with this topic.",
        "summarize": "Generate a crisp 1-2 sentence TL;DR callout summary at the top (> [!TIP] **TL;DR:** ...) and keep the rest intact.",
    }
    instruction = action_prompts.get(action, action_prompts["polish"])

    if chosen_provider == "offline":
        if action == "troubleshooting":
            updated = body.rstrip() + "\n\n## Troubleshooting & Common Pitfalls\n\n- **Configuration not taking effect:** Verify the file path and restart the service or IDE.\n- **Permission or auth errors:** Confirm environment variables and local config permissions.\n"
        elif action == "faq":
            updated = body.rstrip() + "\n\n## Frequently Asked Questions\n\n### When should I apply this?\nFollow this guide whenever setting up or standardizing this workflow across your team.\n"
        elif action == "summarize":
            first_para = next((l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")), title)
            updated = f"> [!TIP]\n> **TL;DR:** {first_para}\n\n" + body
        else:
            updated = body.strip() + "\n"
        return {"body": updated, "provider_used": "offline", "model_used": "devkb-offline-synthesizer"}

    raw_text, used_provider, used_model = call_llm(
        store=store,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an expert technical writer improving a developer Knowledge Base article. "
                    "Return ONLY the updated Markdown body (do not include an H1 title or wrap the whole response in a code fence)."
                ),
            },
            {
                "role": "user",
                "content": f"Article Title: {title}\nTask: {instruction}\n\nCurrent Markdown Body:\n{body}",
            },
        ],
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=0.25,
    )
    return {"body": raw_text.strip() + "\n", "provider_used": used_provider, "model_used": used_model}


def _local_hash_embedding(text: str, dims: int = 128) -> List[float]:
    """Deterministic local character-trigram + word-hash dense vector (offline semantic fallback)."""
    vec = [0.0] * dims
    low = text.lower()
    tokens = re.findall(r"[a-z0-9_+-]{2,}", low)
    for tok in tokens:
        idx = abs(hash(tok)) % dims
        vec[idx] += 2.0
        for i in range(max(0, len(tok) - 2)):
            tri = tok[i : i + 3]
            vec[abs(hash(tri)) % dims] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine_sim(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _chunk_text(text: str, max_chars: int = 3000) -> List[str]:
    """Split long Markdown articles along H2/H3 heading boundaries for chunked embeddings."""
    if len(text) <= max_chars:
        return [text]
    sections = re.split(r"(?m)(?=^#{2,3}\s+)", text)
    chunks: List[str] = []
    buf = ""
    for sec in sections:
        if len(buf) + len(sec) <= max_chars:
            buf += sec
        else:
            if buf.strip():
                chunks.append(buf.strip())
            buf = sec[:max_chars]
    if buf.strip():
        chunks.append(buf.strip())
    return chunks or [text[:max_chars]]


def _average_vectors(vecs: List[List[float]]) -> List[float]:
    if not vecs:
        return []
    dim = len(vecs[0])
    acc = [0.0] * dim
    count = 0
    for v in vecs:
        if len(v) != dim:
            continue
        for idx, val in enumerate(v):
            acc[idx] += val
        count += 1
    if not count:
        return vecs[0]
    norm = math.sqrt(sum(x * x for x in acc)) or 1.0
    return [x / norm for x in acc]


def _compute_embedding(
    store: KnowledgeBaseStore,
    text: str,
    allow_local_probe: bool = True,
    force_backend: Optional[str] = None,
) -> Tuple[List[float], str]:
    """Compute a chunk-averaged embedding via LM Studio, Ollama, OpenAI, or deterministic local vector."""
    chunks = _chunk_text(text, max_chars=3000)
    if force_backend == "local-hash-128":
        return _average_vectors([_local_hash_embedding(c) for c in chunks]), "local-hash-128"

    cfg = store.get_config()["ai"]
    local_url = cfg.get("local_openai", {}).get("base_url", "http://localhost:1234/v1").rstrip("/")
    ollama_url = cfg.get("ollama", {}).get("base_url", "http://localhost:11434").rstrip("/")

    def _embed_via_openai_compatible(base: str, model_name: str, api_key: str = "") -> List[float]:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
        vecs = []
        for ch in chunks[:6]:
            emb_resp = _http_json(
                f"{base}/embeddings",
                method="POST",
                payload={"model": model_name, "input": ch},
                headers=headers,
                timeout=12,
            )
            vec = emb_resp.get("data", [{}])[0].get("embedding")
            if isinstance(vec, list) and vec:
                vecs.append([float(x) for x in vec])
        return _average_vectors(vecs)

    if force_backend and force_backend.startswith("local_openai:"):
        emb_model = force_backend.split(":", 1)[1]
        try:
            vec = _embed_via_openai_compatible(local_url, emb_model)
            if vec:
                return vec, force_backend
        except AIProviderError:
            return _average_vectors([_local_hash_embedding(c) for c in chunks]), "local-hash-128"

    if force_backend and force_backend.startswith("ollama:"):
        emb_model = force_backend.split(":", 1)[1]
        try:
            vecs = []
            for ch in chunks[:6]:
                resp = _http_json(f"{ollama_url}/api/embeddings", method="POST", payload={"model": emb_model, "prompt": ch}, timeout=12)
                v = resp.get("embedding")
                if isinstance(v, list) and v:
                    vecs.append([float(x) for x in v])
            avg = _average_vectors(vecs)
            if avg:
                return avg, force_backend
        except AIProviderError:
            return _average_vectors([_local_hash_embedding(c) for c in chunks]), "local-hash-128"

    if force_backend and force_backend.startswith("openai:"):
        emb_model = force_backend.split(":", 1)[1]
        oai_key = store.resolve_api_key("openai")
        if oai_key:
            try:
                vec = _embed_via_openai_compatible(cfg.get("openai", {}).get("base_url", "https://api.openai.com/v1").rstrip("/"), emb_model, oai_key)
                if vec:
                    return vec, force_backend
            except AIProviderError:
                pass
        return _average_vectors([_local_hash_embedding(c) for c in chunks]), "local-hash-128"

    if allow_local_probe:
        # 1. Try LM Studio embedding models
        try:
            models_resp = _http_json(f"{local_url}/models", timeout=2)
            emb_models = [m.get("id", "") for m in models_resp.get("data", []) if "embed" in m.get("id", "").lower()]
            if emb_models:
                vec = _embed_via_openai_compatible(local_url, emb_models[0])
                if vec:
                    return vec, f"local_openai:{emb_models[0]}"
        except AIProviderError:
            pass

        # 2. Try Ollama embedding models
        try:
            tags_resp = _http_json(f"{ollama_url}/api/tags", timeout=2)
            ol_emb = [m.get("name", "") for m in tags_resp.get("models", []) if "embed" in m.get("name", "").lower()]
            if ol_emb:
                vecs = []
                for ch in chunks[:6]:
                    resp = _http_json(f"{ollama_url}/api/embeddings", method="POST", payload={"model": ol_emb[0], "prompt": ch}, timeout=12)
                    v = resp.get("embedding")
                    if isinstance(v, list) and v:
                        vecs.append([float(x) for x in v])
                avg = _average_vectors(vecs)
                if avg:
                    return avg, f"ollama:{ol_emb[0]}"
        except AIProviderError:
            pass

    return _average_vectors([_local_hash_embedding(c) for c in chunks]), "local-hash-128"


def reindex_semantic_index(store: KnowledgeBaseStore) -> Dict[str, Any]:
    """Build or refresh .devkb/embeddings.json for all articles."""
    idx_path = store.meta_dir / "embeddings.json"
    existing = store._read_json(idx_path, {"backend": "", "vectors": {}})
    vectors = existing.get("vectors", {}) if isinstance(existing.get("vectors"), dict) else {}
    articles = store.list_articles(include_body=True)
    new_vectors: Dict[str, Any] = {}
    backend_used = "local-hash-128"

    for art in articles:
        aid = art["id"]
        stamp = f"{art['updated_at']}:{len(art['body'])}"
        cached = vectors.get(aid)
        if cached and cached.get("stamp") == stamp and isinstance(cached.get("vec"), list):
            new_vectors[aid] = cached
            backend_used = cached.get("backend", backend_used)
            continue
        text = f"{art['title']}\n{art['folder']}\n{' '.join(art['tags'])}\n{art['body']}"
        vec, backend_used = _compute_embedding(store, text, allow_local_probe=True)
        new_vectors[aid] = {"stamp": stamp, "backend": backend_used, "vec": vec}

    store._write_json(idx_path, {"backend": backend_used, "vectors": new_vectors})
    return {"count": len(new_vectors), "backend": backend_used}


def hybrid_search(
    store: KnowledgeBaseStore,
    query: str,
    project_slug: Optional[str] = None,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Combine BM25-style keyword search with semantic vector cosine similarity."""
    keyword_hits = {h["id"]: h for h in store.search(query, project_slug=project_slug, limit=50)}
    idx_path = store.meta_dir / "embeddings.json"
    if not idx_path.exists():
        # Build fast offline index automatically without blocking search on external HTTP probes
        articles = store.list_articles(include_body=True)
        vectors = {
            a["id"]: {
                "stamp": f"{a['updated_at']}:{len(a['body'])}",
                "backend": "local-hash-128",
                "vec": _local_hash_embedding(f"{a['title']}\n{a['folder']}\n{' '.join(a['tags'])}\n{a['body']}"),
            }
            for a in articles
        }
        store._write_json(idx_path, {"backend": "local-hash-128", "vectors": vectors})
    idx_data = store._read_json(idx_path, {"backend": "local-hash-128", "vectors": {}})
    vectors = idx_data.get("vectors", {})
    index_backend = idx_data.get("backend") or "local-hash-128"
    q_vec, _ = _compute_embedding(store, query, allow_local_probe=False, force_backend=index_backend)

    all_articles = store.list_articles(project_slug=project_slug, include_body=True)
    combined: List[Dict[str, Any]] = []
    for art in all_articles:
        aid = art["id"]
        kw_score = float(keyword_hits.get(aid, {}).get("score", 0.0))
        entry = vectors.get(aid)
        sem_sim = _cosine_sim(q_vec, entry.get("vec", [])) if entry else 0.0
        total = round(kw_score + max(0.0, sem_sim) * 8.0, 2)
        if total <= 0.4 and kw_score == 0:
            continue
        combined.append(
            {
                "id": aid,
                "title": art["title"],
                "project": art["project"],
                "project_slug": art["project_slug"],
                "folder": art["folder"],
                "tags": art["tags"],
                "excerpt": keyword_hits.get(aid, {}).get("excerpt") or store._make_excerpt(art["body"]),
                "updated_at": art["updated_at"],
                "score": total,
                "semantic_score": round(sem_sim, 3),
                "body": art["body"],
            }
        )
    combined.sort(key=lambda r: r["score"], reverse=True)
    return combined[:limit]


def ask_knowledge_base(
    store: KnowledgeBaseStore,
    question: str,
    project_slug: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Search the Knowledge Base with hybrid retrieval and synthesize a cited answer using Local or Cloud AI."""
    hits = hybrid_search(store, question, project_slug=project_slug, limit=5)
    citations = [
        {"id": h["id"], "title": h["title"], "project": h["project"], "folder": h["folder"], "score": h["score"]}
        for h in hits
    ]
    if not hits:
        return {
            "answer": "No matching Knowledge Base articles were found for your question. Try creating an entry in AI Studio!",
            "citations": [],
            "provider_used": "offline",
            "model_used": "search",
        }

    chosen_provider = (provider or store.get_config()["ai"].get("active_provider") or "ollama").lower().strip()
    if chosen_provider == "offline":
        lines = ["Based on your Knowledge Base entries, here are the most relevant references:\n"]
        for h in hits[:3]:
            lines.append(f"- **[{h['id']}] {h['title']}**: {h['excerpt']}")
        return {
            "answer": "\n".join(lines),
            "citations": citations,
            "provider_used": "offline",
            "model_used": "devkb-hybrid-search",
        }

    context_blocks = []
    for h in hits:
        clipped_body = h.get("body", h.get("excerpt", ""))[:3500]
        context_blocks.append(f"### [{h['id']}] {h['title']} ({h['project']}/{h['folder']})\n{clipped_body}")

    answer, used_provider, used_model = call_llm(
        store=store,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are DevKB Assistant. Answer the developer's question strictly using the provided Knowledge Base articles. "
                    "Cite article IDs inline like `[ENG-A-101]`. If the answer isn't covered, state what is missing."
                ),
            },
            {
                "role": "user",
                "content": f"Question: {question}\n\nKnowledge Base Context:\n\n" + "\n\n---\n\n".join(context_blocks),
            },
        ],
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=0.2,
    )
    return {
        "answer": answer.strip(),
        "citations": citations,
        "provider_used": used_provider,
        "model_used": used_model,
    }


def stream_ask_knowledge_base(
    store: KnowledgeBaseStore,
    question: str,
    project_slug: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Iterator[Dict[str, Any]]:
    """Stream cited Knowledge Base Q&A answer deltas."""
    hits = hybrid_search(store, question, project_slug=project_slug, limit=5)
    citations = [
        {"id": h["id"], "title": h["title"], "project": h["project"], "folder": h["folder"], "score": h["score"]}
        for h in hits
    ]
    if not hits:
        msg = "No matching Knowledge Base articles were found for your question."
        yield {"type": "delta", "text": msg}
        yield {"type": "result", "answer": msg, "citations": [], "provider_used": "offline", "model_used": "search"}
        return

    chosen_provider = (provider or store.get_config()["ai"].get("active_provider") or "ollama").lower().strip()
    if chosen_provider == "offline":
        lines = ["Based on your Knowledge Base entries, here are the most relevant references:\n"]
        for h in hits[:3]:
            lines.append(f"- **[{h['id']}] {h['title']}**: {h['excerpt']}")
        ans = "\n".join(lines)
        yield {"type": "delta", "text": ans}
        yield {"type": "result", "answer": ans, "citations": citations, "provider_used": "offline", "model_used": "devkb-hybrid-search"}
        return

    context_blocks = [
        f"### [{h['id']}] {h['title']} ({h['project']}/{h['folder']})\n{h.get('body', h.get('excerpt', ''))[:3500]}"
        for h in hits
    ]
    chunks: List[str] = []
    used_provider = chosen_provider
    used_model = model or ""
    for ev in stream_llm(
        store=store,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are DevKB Assistant. Answer the developer's question strictly using the provided Knowledge Base articles. "
                    "Cite article IDs inline like `[ENG-A-101]`. If the answer isn't covered, state what is missing."
                ),
            },
            {
                "role": "user",
                "content": f"Question: {question}\n\nKnowledge Base Context:\n\n" + "\n\n---\n\n".join(context_blocks),
            },
        ],
        provider=chosen_provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        temperature=0.2,
    ):
        if ev["type"] == "meta":
            used_provider = ev["provider"]
            used_model = ev["model"]
            yield ev
        elif ev["type"] == "delta":
            chunks.append(ev["text"])
            yield ev

    yield {
        "type": "result",
        "answer": "".join(chunks).strip(),
        "citations": citations,
        "provider_used": used_provider,
        "model_used": used_model,
    }


def check_code_drift(
    store: KnowledgeBaseStore,
    workspace_dir: Optional[str | Path] = None,
    project_slug: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect KB articles for missing referenced file paths, stale verification dates, or recent git changes."""
    root = Path(workspace_dir).expanduser().resolve() if workspace_dir else store.root.parent
    if not root.is_dir():
        root = store.root

    # Collect recently modified files in git if available
    recent_git_files: set[str] = set()
    git_log = subprocess.run(
        ["git", "-C", str(root), "log", "--name-only", "--pretty=format:", "-n", "10"],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    if git_log.returncode == 0:
        recent_git_files = {ln.strip() for ln in git_log.stdout.splitlines() if ln.strip()}

    # Build AST/code symbol index when checking a real project workspace
    code_graph = store.build_code_graph(workspace_dir=root)
    known_symbols: set[str] = set()
    for cn in code_graph.get("nodes", []):
        for s in cn.get("symbols", []):
            known_symbols.add(s)

    articles = store.list_articles(project_slug=project_slug, include_body=True)
    path_re = re.compile(r"`([a-zA-Z0-9_./-]+\.[a-zA-Z0-9]{1,8})`")
    sym_re = re.compile(r"`([A-Za-z_][A-Za-z0-9_]{2,})\(\)`")
    reports: List[Dict[str, Any]] = []

    for art in articles:
        body = art.get("body", "")
        refs = sorted(set(path_re.findall(body)))
        # Filter out obvious URLs, version numbers, or common non-file tokens like app.example
        file_refs = [
            r for r in refs
            if "/" in r or r.endswith((".py", ".js", ".ts", ".md", ".json", ".yaml", ".yml", ".toml", ".sh", ".css", ".html"))
        ]
        missing_paths: List[str] = []
        changed_paths: List[str] = []
        missing_symbols: List[str] = []
        for ref in file_refs:
            clean = ref.lstrip("./")
            if clean.startswith(("http", "localhost")):
                continue
            candidate_root = root / clean
            candidate_kb = store.root / clean
            # Check if file exists anywhere under root by basename if relative path isn't exact
            exists = candidate_root.exists() or candidate_kb.exists()
            if not exists and "/" not in clean:
                exists = any(root.rglob(clean))
            if not exists and ("/" in clean or clean in ("README.md", "pyproject.toml", "package.json")):
                # Only flag relative paths that look like repo files (skip template examples like /path/to/...)
                if not clean.startswith(("path/", "usr/", "etc/", "var/", "tmp/")):
                    missing_paths.append(ref)
            if clean in recent_git_files:
                changed_paths.append(ref)

        # AST symbol drift check: only flag `func_name()` when the article references a file in this workspace
        if known_symbols and any(not p.startswith(("path/", "usr/")) and (root / p.lstrip("./")).exists() for p in file_refs):
            for sym in sorted(set(sym_re.findall(body))):
                if sym not in known_symbols and sym not in ("print", "len", "str", "int", "dict", "list", "set"):
                    missing_symbols.append(sym)

        ver_status = art.get("verification_status", "unverified")
        drift_reasons: List[str] = []
        if missing_paths:
            drift_reasons.append(f"Missing referenced file(s): {', '.join(missing_paths[:4])}")
        if missing_symbols:
            drift_reasons.append(f"Missing referenced symbol(s): {', '.join(missing_symbols[:4])}")
        if changed_paths:
            drift_reasons.append(f"Referenced file(s) changed in recent commits: {', '.join(changed_paths[:4])}")
        if ver_status == "due":
            drift_reasons.append(f"Verification overdue ({art.get('days_since_verified')}d > {art.get('review_days')}d)")

        status = "drift" if (missing_paths or missing_symbols) else ("review" if drift_reasons else "ok")
        reports.append(
            {
                "id": art["id"],
                "title": art["title"],
                "project": art["project"],
                "project_slug": art["project_slug"],
                "folder": art["folder"],
                "status": status,
                "verification_status": ver_status,
                "verified_at": art.get("verified_at", ""),
                "missing_paths": missing_paths,
                "missing_symbols": missing_symbols,
                "changed_paths": changed_paths,
                "reasons": drift_reasons,
            }
        )

    flagged = [r for r in reports if r["status"] != "ok"]
    return {
        "workspace": str(root),
        "total_articles": len(reports),
        "flagged_count": len(flagged),
        "reports": reports,
    }


def capture_error_log(
    store: KnowledgeBaseStore,
    log_text: str,
    command: str = "",
    project_name: str = "Engineering Playbook",
    folder: str = "Troubleshooting",
    save: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Search existing runbooks for a command error/stack trace and optionally draft a Troubleshooting article."""
    cleaned_log = log_text.strip()
    if not cleaned_log:
        raise ValueError("log_text is required")

    # Extract key error lines for search
    lines = [ln.strip() for ln in cleaned_log.splitlines() if ln.strip()]
    err_lines = [ln for ln in lines if any(k in ln.lower() for k in ("error", "exception", "traceback", "failed", "denied", "timeout", "errno"))]
    search_query = " ".join((err_lines[-2:] if err_lines else lines[-2:]))[:240]
    matches = hybrid_search(store, f"{command} {search_query}".strip(), limit=4)
    for m in matches:
        m.pop("body", None)

    desc = (
        f"Command: `{command}`\n\n" if command.strip() else ""
    ) + f"Create a concise Troubleshooting & Runbook entry diagnosing this terminal error/log:\n```\n{cleaned_log[:8000]}\n```"
    generated = generate_kb_entry(
        store=store,
        description=desc,
        source_markdown=cleaned_log[:12000],
        source_name="terminal-capture.log",
        template="troubleshooting",
        folder=folder,
        provider=provider,
        model=model,
        api_key=api_key,
    )

    saved_article = None
    if save:
        saved_article = store.create_article(
            {
                "title": generated["title"],
                "project": project_name,
                "folder": generated["folder"] or folder,
                "tags": sorted(set([*generated.get("tags", []), "troubleshooting", "captured"])),
                "callout": generated.get("callout"),
                "body": generated["body"],
                "source": f"capture:{generated['provider_used']}:{generated['model_used']}",
                "source_detail": f"Captured error log ({command or 'stdin'})",
            }
        )

    return {
        "existing_matches": matches,
        "generated": generated,
        "article": saved_article,
    }


def render_kroki_diagram(
    store: KnowledgeBaseStore,
    diagram_type: str,
    source: str,
    kroki_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Render D2, PlantUML, Graphviz, Mermaid, or Excalidraw via Kroki with local SVG disk caching."""
    dtype = re.sub(r"[^a-zA-Z0-9_-]", "", diagram_type.lower().strip())
    if not dtype or not source.strip():
        raise ValueError("diagram_type and source are required")
    base = (kroki_url or store.get_config().get("kroki_url") or "https://kroki.io").strip().rstrip("/")
    digest = hashlib.sha256(f"{dtype}\n{source}".encode("utf-8")).hexdigest()[:24]
    cache_dir = store.meta_dir / "diagram_cache"
    cache_file = cache_dir / f"{dtype}-{digest}.svg"
    if cache_file.is_file():
        return {"svg": cache_file.read_text(encoding="utf-8"), "cached": True, "diagram_type": dtype}

    url = f"{base}/{dtype}/svg"
    req = urllib.request.Request(
        url,
        data=source.encode("utf-8"),
        headers={"Content-Type": "text/plain; charset=utf-8", "Accept": "image/svg+xml", "User-Agent": "DevKB"},
        method="POST",
    )
    is_local = any(host in url for host in ("//localhost", "//127.0.0.1", "//[::1]"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if is_local else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=15) as resp:
            svg = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        raise AIProviderError(f"Kroki render failed ({url}): {exc}") from exc

    if "<svg" not in svg.lower():
        raise AIProviderError("Kroki returned non-SVG output.")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(svg, encoding="utf-8")
    return {"svg": svg, "cached": False, "diagram_type": dtype}
