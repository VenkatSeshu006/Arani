from pathlib import Path
import json
import logging
import os
import re
import subprocess
import threading
from contextlib import contextmanager, nullcontext
import time
from typing import Callable
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

import yaml
from openai import OpenAI, APIConnectionError, APITimeoutError

from core.observability import configure_langsmith, trace_run


@contextmanager
def _local_generation_slot():
    """Serialize Arani model switches and inference across a Windows login session."""
    if os.name != "nt":
        with AraniLLM._generation_lock:
            yield
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, r"Local\AraniFoundryGeneration")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        wait = kernel.WaitForSingleObject(handle, 120_000)
        if wait == 258:
            raise TimeoutError("Timed out waiting for the local model")
        if wait not in (0, 128):  # acquired or previous owner exited
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


class AraniLLM:
    _restart_lock = threading.Lock()
    _generation_lock = threading.RLock()
    LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
    LOCAL_BACKENDS: tuple[tuple[str, str], ...] = (
        ("foundry", "http://127.0.0.1:64733/v1"),
        ("lmstudio", "http://127.0.0.1:1234/v1"),
        ("ollama", "http://127.0.0.1:11434/v1"),
        ("llamacpp", "http://127.0.0.1:8080/v1"),
        ("vllm", "http://127.0.0.1:8000/v1"),
    )
    CLOUD_PROVIDERS: dict[str, tuple[str, str, str]] = {
        "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b"),
        "huggingface": ("https://router.huggingface.co/v1", "HF_TOKEN", "Qwen/Qwen2.5-72B-Instruct"),
        "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "qwen/qwen-2.5-72b-instruct"),
        "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"),
        "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY", "gemini-2.5-flash"),
        "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat"),
        "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-small-latest"),
        "xai": ("https://api.x.ai/v1", "XAI_API_KEY", "grok-2-latest"),
        "together": ("https://api.together.xyz/v1", "TOGETHER_API_KEY", "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
    }
    _endpoint_cache: tuple[float, str, str] | None = None
    _model_tools: dict[tuple[str, str], bool] = {}
    _model_contexts: dict[tuple[str, str], int] = {}
    _models_cache: tuple[float, str, list[str]] | None = None
    _cloud_rate_limit_until: dict[str, float] = {}
    _CACHE_TTL_SECONDS = 300.0
    _announced: set[str] = set()
    _active_local_model: str | None = None
    _cloud_model_fallback: dict[str, str] = {}

    @classmethod
    def clear_cache(cls) -> None:
        cls._endpoint_cache = None
        cls._models_cache = None
        cls._model_contexts.clear()
        cls._model_tools.clear()
        cls._cloud_rate_limit_until.clear()

    def __init__(
        self,
        role: str | None = None,
        model_override: str | None = None,
        *,
        force_local: bool = False,
        backend: str | None = None,
        local_base_url: str | None = None,
    ):
        arani_root = Path(__file__).resolve().parent.parent
        configure_langsmith(arani_root)
        config_path = arani_root / "config.yaml"

        if not config_path.exists():
            raise FileNotFoundError(
                f"Arani configuration not found: {config_path}"
            )

        with config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}

        model_config = config.get("model", {})
        self.role = role
        self.backend = (
            backend
            or str(model_config.get("backend") or model_config.get("model_backend") or "openai")
        ).strip().lower()
        self.temperature = model_config.get("temperature", 0.2)
        self.max_tokens = model_config.get("max_tokens", 4096)
        self.available_models: list[str] = []

        cloud_cfg = model_config.get("cloud") or {}
        chat_model_cfg = str(model_config.get("chat_model") or "").strip()
        is_chat_tier = (role or "").strip().lower() in {"router", "chat"} or (
            bool(model_override) and model_override == chat_model_cfg and (role or "").strip().lower() in {"", "router", "chat"}
        )
        enabled_val = cloud_cfg.get("enabled") if isinstance(cloud_cfg, dict) else False
        session_cloud = os.environ.get("ARANI_CLOUD_SESSION", "").strip()
        if session_cloud == "1":
            enabled_val = True
        elif session_cloud == "0":
            enabled_val = False
        if local_base_url:
            force_local = True
        use_cloud = bool(
            not force_local
            and isinstance(cloud_cfg, dict)
            and (enabled_val is True or str(enabled_val).strip().lower() == "auto")
            and not (bool(cloud_cfg.get("task_only", False)) and is_chat_tier)
        )
        if use_cloud:
            if not (config.get("security") or {}).get("allow_network", False):
                if enabled_val is True:
                    raise PermissionError("Cloud models require `security.allow_network: true` in config.yaml.")
                use_cloud = False
        if use_cloud:
            from core.env_setup import load_local_env
            load_local_env(arani_root)
            req_provider = str(cloud_cfg.get("provider") or "auto").strip().lower()
            if req_provider != "auto" and req_provider not in self.CLOUD_PROVIDERS:
                raise ValueError(f"Unsupported cloud provider {req_provider!r}; supported: {sorted(self.CLOUD_PROVIDERS)}")
            detected = self._detect_cloud_provider(None if req_provider == "auto" else req_provider)
            if detected is None:
                if enabled_val is True:
                    if req_provider == "auto":
                        raise ConnectionError(
                            "No cloud API key found in .env or environment (supported: "
                            + ", ".join(self.CLOUD_PROVIDERS[p][1] for p in self._CLOUD_PRIORITY)
                            + ")."
                        )
                    env_key = self.CLOUD_PROVIDERS[req_provider][1]
                    raise ConnectionError(f"Missing {env_key} for cloud provider '{req_provider}'. Run `/connect {req_provider}` first.")
                use_cloud = False
        if use_cloud:
            provider, default_url, env_key, default_model = detected
            cloud_url = self._validate_cloud_endpoint(str(cloud_cfg.get("base_url") or default_url))
            if AraniLLM.is_cloud_rate_limited(cloud_url):
                alt = self._detect_cloud_provider(exclude_urls={cloud_url}, skip_rate_limited=True)
                if alt is not None:
                    provider, default_url, env_key, default_model = alt
                    cloud_url = self._validate_cloud_endpoint(default_url)
            if not AraniLLM.is_cloud_rate_limited(cloud_url):
                api_key = os.environ.get(env_key, "").strip()
                self._api_key = api_key
                self._cloud_provider = provider
                self._allow_cloud_fallback = req_provider == "auto" or req_provider == "gemini"
                self.base_url = cloud_url
                self.default_model_pattern = default_model
                local_names = {
                    str(model_config.get("chat_model") or "").strip(),
                    str(model_config.get("task_model") or "").strip(),
                    str(model_config.get("name") or "").strip(),
                    *(str(v or "").strip() for v in (model_config.get("roles") or {}).values()),
                } - {""}
                effective_override = "" if (model_override or "").strip() in local_names else (model_override or "").strip()
                self.model_pattern = effective_override or str(cloud_cfg.get("model") or "").strip() or default_model
                self.client = OpenAI(base_url=self.base_url, api_key=api_key, timeout=120.0)
                self.model_id = AraniLLM._cloud_model_fallback.get(self.base_url, self.model_pattern)
                if self.base_url not in AraniLLM._cloud_model_fallback:
                    try:
                        avail = self.list_available_models()
                        if avail and self.model_id not in avail and f"models/{self.model_id}" not in avail:
                            picked = self._pick_cloud_fallback_model(self.model_id)
                            if picked:
                                self.model_id = picked.removeprefix("models/")
                                AraniLLM._cloud_model_fallback[self.base_url] = self.model_id
                    except Exception:
                        pass
                if self.model_id not in AraniLLM._announced:
                    AraniLLM._announced.add(self.model_id)
                    print(f"[Arani] Cloud model configured ({provider}): {self.model_id}")
                return

        configured_url = model_config.get(
            "base_url", "http://127.0.0.1:64733/v1"
        )
        if local_base_url:
            self.base_url = self._validate_local_endpoint(local_base_url)
        else:
            self.base_url = self._discover_foundry_endpoint(configured_url)
        roles = model_config.get("roles") or {}
        role_model = (
            roles.get(role, "").strip()
            if isinstance(roles, dict) and role
            else ""
        )
        self.default_model_pattern = model_config.get(
            "name", "qwen2.5-coder-3b"
        )
        self.model_pattern = (
            (model_override or "").strip()
            or role_model
            or self.default_model_pattern
        )

        self._api_key = "arani-local"
        self.client = OpenAI(
            base_url=self.base_url,
            api_key=self._api_key,
            timeout=120.0,
            max_retries=0,
        )

        try:
            self.model_id = self._discover_model()
        except ConnectionError:
            self._reconnect_local()
            self.model_id = self._discover_model()

    @classmethod
    def ensure_foundry_ready(cls) -> str:
        """Rediscover a changed loopback port. Start a stopped service at most once."""
        with _local_generation_slot(), cls._restart_lock:
            started = False
            for attempt, delay in enumerate((0, 1, 2, 4, 5, 8, 10, 10)):
                if delay:
                    time.sleep(delay)
                try:
                    result = subprocess.run(
                        ["foundry", "server", "status", "--output", "json"],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=8, check=True)
                    status = json.loads(result.stdout)
                except (subprocess.SubprocessError, json.JSONDecodeError):
                    if attempt >= 3:
                        raise
                    continue
                if status.get("running") and status.get("state") == "ready":
                    for url in status.get("webUrls", []):
                        try:
                            return cls._validate_local_endpoint(url)
                        except ValueError:
                            continue
                    raise ConnectionError("Foundry reported no usable loopback URL")
                if (not started and status.get("running") is False
                        and (status.get("state") != "initializing" or attempt >= 3)):
                    started = True
                    # A concurrently restarting daemon can race the CLI. Confirm via status.
                    subprocess.run(["foundry", "server", "start"], capture_output=True,
                                   timeout=90, check=False)
        raise ConnectionError("Foundry did not become ready")

    def _reconnect_local(self):
        if not self.is_local_endpoint():
            raise ConnectionError("Local reconnect requires a loopback endpoint")
        try:
            endpoint = self.ensure_foundry_ready()
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise ConnectionError(f"Could not reconnect to Foundry Local ({type(exc).__name__})") from exc
        AraniLLM._endpoint_cache = AraniLLM._models_cache = None
        AraniLLM._active_local_model = None
        AraniLLM._loaded_models_attempted.clear()
        self.base_url = endpoint
        self.client = OpenAI(base_url=endpoint, api_key="arani-local", timeout=120.0, max_retries=0)

    _CLOUD_PRIORITY = ("gemini", "groq", "openrouter", "huggingface", "openai", "deepseek", "mistral", "xai", "together")

    @classmethod
    def _detect_cloud_provider(
        cls,
        preferred: str | None = None,
        *,
        exclude_urls: set[str] | None = None,
        skip_rate_limited: bool = False,
    ) -> tuple[str, str, str, str] | None:
        excluded = {u.rstrip("/") for u in (exclude_urls or ())}
        order = (preferred,) if preferred else cls._CLOUD_PRIORITY
        first_available: tuple[str, str, str, str] | None = None
        for name in order:
            if name not in cls.CLOUD_PROVIDERS:
                continue
            url, env_key, default_model = cls.CLOUD_PROVIDERS[name]
            norm_url = url.rstrip("/")
            if norm_url in excluded:
                continue
            if not os.environ.get(env_key, "").strip():
                continue
            candidate = (name, url, env_key, default_model)
            if first_available is None:
                first_available = candidate
            if not cls.is_cloud_rate_limited(norm_url):
                return candidate
        return None if skip_rate_limited else first_available

    @classmethod
    def _validate_cloud_endpoint(cls, url: str) -> str:
        """Validate an opt-in HTTPS cloud OpenAI-compatible endpoint."""
        if not isinstance(url, str) or not url.strip():
            raise ValueError("Cloud model endpoint must be a non-empty URL.")
        parsed = urlsplit(url.strip())
        if parsed.scheme != "https":
            raise ValueError("Cloud model endpoint must use HTTPS.")
        if parsed.hostname in cls.LOCAL_HOSTS or parsed.username or parsed.password:
            raise ValueError("Cloud model endpoint cannot target localhost or embed credentials.")
        return url.strip().rstrip("/")

    @classmethod
    def _validate_local_endpoint(cls, url: str) -> str:
        """Validate and normalize a strictly local Foundry endpoint."""
        if not isinstance(url, str) or not url.strip():
            raise ValueError("Local model endpoint must be a non-empty URL.")

        parsed = urlsplit(url.strip())

        if parsed.scheme != "http":
            raise ValueError("Local model endpoint must use HTTP.")

        if parsed.hostname not in cls.LOCAL_HOSTS:
            raise ValueError("Remote model endpoints are forbidden.")

        if parsed.username or parsed.password:
            raise ValueError("Endpoint credentials are forbidden.")

        if parsed.query or parsed.fragment:
            raise ValueError("Endpoint query strings and fragments are forbidden.")

        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Endpoint port is invalid.") from exc

        if port is None or not 1 <= port <= 65535:
            raise ValueError("Endpoint must specify a valid local port.")

        path = parsed.path.rstrip("/")
        if path not in ("", "/v1"):
            raise ValueError("Unexpected local model endpoint path.")

        return f"http://{parsed.hostname}:{port}/v1"

    @classmethod
    def _probe_openai_endpoint(cls, url: str, timeout: float = 0.5) -> bool:
        """Fast loopback HTTP probe checking whether an OpenAI-compatible `/models` route responds."""
        import urllib.request

        try:
            normalized = cls._validate_local_endpoint(url)
            req = urllib.request.Request(f"{normalized}/models", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if getattr(resp, "status", 0) != 200:
                    return False
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return isinstance(data, dict) and ("data" in data or "models" in data)
        except Exception:
            return False

    @classmethod
    def discover_local_backends(cls, *, timeout: float = 0.5) -> list[dict[str, object]]:
        """Probe well-known local OpenAI-compatible backends (Foundry, LM Studio, Ollama, llama.cpp, vLLM)."""
        return [
            {
                "backend": name,
                "base_url": url,
                "online": cls._probe_openai_endpoint(url, timeout=timeout),
            }
            for name, url in cls.LOCAL_BACKENDS
        ]

    @classmethod
    def _discover_foundry_endpoint(cls, configured_url: str) -> str:
        """Discover a live local OpenAI-compatible endpoint (Foundry CLI, configured URL, or LM Studio/Ollama/llama.cpp/vLLM)."""
        now = time.monotonic()
        cached = cls._endpoint_cache
        if cached and cached[1] == configured_url and (now - cached[0]) < cls._CACHE_TTL_SECONDS:
            return cached[2]

        try:
            result = subprocess.run(
                ["foundry", "server", "status", "--output", "json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
                check=True,
            )
            status = json.loads(result.stdout)
            urls = status.get("webUrls", [])

            if status.get("running") and status.get("state") == "ready":
                for url in urls:
                    try:
                        endpoint = cls._validate_local_endpoint(url)
                        cls._endpoint_cache = (now, configured_url, endpoint)
                        if endpoint not in cls._announced:
                            cls._announced.add(endpoint)
                            print(f"[Arani] Foundry endpoint discovered: {endpoint}")
                        return endpoint
                    except ValueError:
                        continue

        except Exception as exc:
            print(f"[Arani] Endpoint discovery unavailable: {exc}")

        configured = cls._validate_local_endpoint(configured_url)
        if cls._probe_openai_endpoint(configured):
            cls._endpoint_cache = (now, configured_url, configured)
            return configured

        for name, candidate in cls.LOCAL_BACKENDS:
            if candidate == configured:
                continue
            if cls._probe_openai_endpoint(candidate):
                cls._endpoint_cache = (now, configured_url, candidate)
                if candidate not in cls._announced:
                    cls._announced.add(candidate)
                    print(f"[Arani] Local {name} endpoint discovered: {candidate}")
                return candidate

        cls._endpoint_cache = (now, configured_url, configured)
        print(f"[Arani] Using validated local endpoint fallback: {configured}")
        return configured

    @property
    def context_capacity(self):
        return self._model_contexts.get((getattr(self, "base_url", ""), getattr(self, "model_id", "")))

    def list_available_models(self) -> list[str]:
        now = time.monotonic()
        cached = AraniLLM._models_cache
        base = getattr(self, "base_url", "")
        if cached and cached[1] == base and (now - cached[0]) < self._CACHE_TTL_SECONDS:
            self.available_models = list(cached[2])
            return list(self.available_models)
        
        try:
            models = self.client.models.list()
            ids = [model.id for model in models.data]
            for model in models.data:
                key = (base, model.id)
                self._model_contexts.pop(key, None)
                self._model_tools.pop(key, None)
                capabilities = getattr(model, "capabilities", None)
                if isinstance(capabilities, dict):
                    supported = capabilities.get("tools", capabilities.get("function_calling"))
                    if isinstance(supported, bool):
                        self._model_tools[key] = supported
                for attr in ("context_length", "max_context_length", "context_window", "max_input_tokens"):
                    size = getattr(model, attr, None)
                    if type(size) is int and size > 0:
                        self._model_contexts[key] = size
                        break
            self.available_models = ids
            if base:
                AraniLLM._models_cache = (now, base, list(ids))
            return list(ids)
        except Exception as e:
            # Foundry Local not available
            AraniLLM.clear_cache()
            raise ConnectionError(
                f"Cannot connect to Foundry Local at {self.base_url}\n"
                f"Error: {str(e)[:100]}\n\n"
                f"To start Foundry Local, run:\n"
                f"  foundry server start --port 64733 --idle-timeout 30\n\n"
                f"To load the model, run:\n"
                f"  foundry model load qwen2.5-coder-3b-instruct-generic-gpu:2\n"
            ) from e

    _loaded_models_attempted: set[str] = set()

    def _match_model(self, pattern: str, available_models: list[str]) -> str | None:
        for model_id in available_models:
            if model_id == pattern:
                return model_id
        matches = [m for m in available_models if pattern.lower() in m.lower()]
        if not matches:
            return None

        def _rank(mid: str) -> tuple[int, str]:
            low = mid.lower()
            if "generic-gpu" in low:
                return (0, low)
            if "generic-cpu" in low:
                return (1, low)
            if "openvino" in low:
                return (2, low)
            if "trtrtx" in low:
                return (3, low)
            return (4, low)

        matches.sort(key=_rank)
        return matches[0]

    @staticmethod
    def _ensure_model_loaded(model_id: str) -> bool:
        """Retry once per request. A previous load does not survive eviction or restart."""
        try:
            import subprocess
            proc = subprocess.run(
                ["foundry", "model", "load", model_id],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
            )
            if proc.returncode == 0:
                AraniLLM._loaded_models_attempted.add(model_id)
            return proc.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _unload_model(model_id: str) -> bool:
        """Unload an idle local model via Foundry CLI to free VRAM."""
        if not model_id:
            return False
        try:
            proc = subprocess.run(
                ["foundry", "model", "unload", model_id],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
            if proc.returncode == 0:
                AraniLLM._loaded_models_attempted.discard(model_id)
            return proc.returncode == 0
        except Exception:
            return False

    def is_local_endpoint(self) -> bool:
        return (urlsplit(getattr(self, "base_url", "") or "").hostname or "").lower() in self.LOCAL_HOSTS

    def _pick_cloud_fallback_model(self, failed_id: str) -> str | None:
        try:
            avail = self.list_available_models()
        except Exception:
            return None
        skip = ("whisper", "orpheus", "guard", "tts", "embed")
        candidates = [m for m in avail if m != failed_id and not any(s in m.lower() for s in skip)]
        if not candidates:
            return None
        for pref in ("llama-3.3", "llama-3.1", "llama", "gpt-oss", "qwen", "120b", "72b", "70b", "27b", "32b", "20b", "flash", "mini"):
            for m in candidates:
                if pref in m.lower():
                    return m
        return candidates[0]

    @staticmethod
    def _parse_rate_limit_delay(headers: dict | None, default_seconds: float = 60.0) -> float:
        """Parse Retry-After or x-ratelimit-reset-tokens header into seconds."""
        if not headers:
            return default_seconds
        low_headers = {str(k).lower(): str(v).strip() for k, v in dict(headers).items()}
        for key in ("retry-after", "x-ratelimit-reset-tokens"):
            val = low_headers.get(key, "")
            if not val:
                continue
            try:
                return max(1.0, float(val))
            except ValueError:
                pass
            total = 0.0
            for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", val.lower()):
                n = float(num)
                if unit == "ms":
                    total += n / 1000.0
                elif unit == "s":
                    total += n
                elif unit == "m":
                    total += n * 60.0
                elif unit == "h":
                    total += n * 3600.0
            if total > 0:
                return max(1.0, total)
        return default_seconds

    @classmethod
    def is_cloud_rate_limited(cls, base_url: str | None = None) -> bool:
        now = time.time()
        if base_url:
            return now < cls._cloud_rate_limit_until.get(base_url, 0.0)
        return any(now < until for until in cls._cloud_rate_limit_until.values())

    def _reload_gpu_completion(self, model_id, kwargs):
        # A finished WebGPU encoder cannot be repaired by resending the same request.
        if not self._unload_model(model_id) or not self._ensure_model_loaded(model_id):
            raise ConnectionError("Foundry could not reload the failed GPU model")
        return self.client.chat.completions.create(**kwargs)

    def _retry_local_completion(self, model_id, kwargs):
        try:
            return self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            if "webgpu validation failed" not in str(exc).lower():
                raise
            return self._reload_gpu_completion(model_id, kwargs)

    def _create_completion_with_autoload(self, kwargs: dict):
        # A cold-model response is recoverable. Count only exhausted requests as failures.
        try:
            return self._complete_with_recovery(kwargs)
        except Exception as exc:
            current_id = str(kwargs.get("model", self.model_id))
            base_url = getattr(self, "base_url", "")
            try:
                from Telemetry import record_event as _tel_record
                _tel_record(
                    "llm",
                    current_id,
                    status="failed",
                    error=str(exc),
                    detail={"endpoint": base_url, "local": self.is_local_endpoint()},
                )
            except Exception:
                pass
            raise

    def _fallback_from_cloud(self, kwargs: dict, *, exclude_urls: set[str], reason: str):
        """Try the next unthrottled cloud provider (e.g. Gemini -> Groq), else local Foundry."""
        alt = None
        if getattr(self, "_allow_cloud_fallback", True):
            alt = self._detect_cloud_provider(exclude_urls=exclude_urls, skip_rate_limited=True)
        if alt is not None:
            provider, url, env_key, default_model = alt
            fb_url = self._validate_cloud_endpoint(url)
            api_key = os.environ.get(env_key, "").strip()
            fb_client = OpenAI(base_url=fb_url, api_key=api_key, timeout=120.0)
            fb_model = AraniLLM._cloud_model_fallback.get(fb_url, default_model)
            print(f"[CLOUD] {reason}; switching to {provider} ({fb_model}).")
            logger.info("[LLM] Cloud fallback provider=%s model=%s", provider, fb_model)
            try:
                resp = fb_client.chat.completions.create(**dict(kwargs, model=fb_model))
                self.last_model_used = fb_model
                return resp
            except Exception as fb_exc:
                fb_msg = str(fb_exc).lower()
                if "404" in fb_msg or "does not exist" in fb_msg:
                    try:
                        avail = [m.id for m in fb_client.models.list().data]
                        skip = ("whisper", "orpheus", "guard", "tts", "embed")
                        cands = [m for m in avail if m != fb_model and not any(s in m.lower() for s in skip)]
                        picked = next(
                            (m for pref in ("gpt-oss-120b", "qwen", "llama", "120b", "70b", "27b", "20b") for m in cands if pref in m.lower()),
                            cands[0] if cands else None,
                        )
                        if picked:
                            AraniLLM._cloud_model_fallback[fb_url] = picked
                            resp = fb_client.chat.completions.create(**dict(kwargs, model=picked))
                            self.last_model_used = picked
                            return resp
                    except Exception:
                        pass
                if any(tok in fb_msg for tok in ("429", "402", "rate limit", "quota", "resource_exhausted")):
                    resp_obj = getattr(fb_exc, "response", None)
                    delay = self._parse_rate_limit_delay(getattr(resp_obj, "headers", None), default_seconds=60.0)
                    AraniLLM._cloud_rate_limit_until[fb_url] = time.time() + delay
                return self._fallback_from_cloud(kwargs, exclude_urls=exclude_urls | {fb_url}, reason=f"{provider} unavailable")
        local_llm = AraniLLM(role=self.role, force_local=True)
        self.last_model_used = local_llm.model_id
        print(f"[LOCAL] model={local_llm.model_id}")
        logger.info("[LLM] Fallback local model=%s", local_llm.model_id)
        with _local_generation_slot():
            return local_llm._create_completion_with_autoload(dict(kwargs, model=local_llm.model_id))

    def _complete_with_recovery(self, kwargs: dict):
        current_id = str(kwargs.get("model", self.model_id))
        base_url = getattr(self, "base_url", "")
        if not self.is_local_endpoint() and time.time() < AraniLLM._cloud_rate_limit_until.get(base_url, 0.0):
            return self._fallback_from_cloud(kwargs, exclude_urls={base_url}, reason="Cloud cooldown active")
        if self.is_local_endpoint():
            prev = AraniLLM._active_local_model
            if prev and prev != current_id:
                # Keep the small classifier/chat pair warm. Free GPU space for large tasks.
                small = ("qwen2.5-0.5b-", "qwen2.5-1.5b-")
                if not (prev.startswith(small) and current_id.startswith(small)):
                    self._unload_model(prev)
                    if not current_id.startswith(small):
                        for other in list(AraniLLM._loaded_models_attempted):
                            if other != prev and other.startswith(small):
                                self._unload_model(other)
            AraniLLM._active_local_model = current_id
        self.last_model_used = current_id
        logger.info("[LLM] model=%s endpoint=%s", current_id, base_url)
        try:
            if not self.is_local_endpoint() and hasattr(self.client.chat.completions, "with_raw_response"):
                raw_resp = self.client.chat.completions.with_raw_response.create(**kwargs)
                rem = raw_resp.headers.get("x-ratelimit-remaining-tokens")
                if rem is not None:
                    try:
                        if int(rem) < 500:
                            delay = self._parse_rate_limit_delay(raw_resp.headers, default_seconds=30.0)
                            AraniLLM._cloud_rate_limit_until[base_url] = time.time() + delay
                            print(f"[CLOUD] Low token quota ({rem} remaining); using local for {delay:.0f}s.")
                    except ValueError:
                        pass
                return raw_resp.parse()
            return self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            msg = str(exc).lower()
            if (self.is_local_endpoint() and isinstance(exc, (ConnectionError, APIConnectionError))
                    and not isinstance(exc, APITimeoutError)):
                self._reconnect_local()
                if not self._ensure_model_loaded(current_id):
                    raise
                return self._retry_local_completion(current_id, kwargs)
            if self.is_local_endpoint() and "webgpu validation failed" in msg:
                return self._reload_gpu_completion(current_id, kwargs)
            is_cloud_limit = (
                "429" in msg or "402" in msg or "rate limit" in msg
                or "quota" in msg or "resource_exhausted" in msg
                or "413" in msg or "request too large" in msg
                or "tokens per minute" in msg or "too many tokens" in msg
                or "context length" in msg
            )
            if not self.is_local_endpoint() and is_cloud_limit:
                resp_obj = getattr(exc, "response", None)
                headers = getattr(resp_obj, "headers", None)
                delay = self._parse_rate_limit_delay(headers, default_seconds=60.0)
                if any(tok in msg for tok in ("429", "402", "rate limit", "quota", "resource_exhausted")):
                    AraniLLM._cloud_rate_limit_until[base_url] = time.time() + delay
                    reason = f"Rate/quota limit hit ({delay:.0f}s cooldown)"
                else:
                    reason = f"Request too large for {current_id}"
                return self._fallback_from_cloud(kwargs, exclude_urls={base_url}, reason=reason)
            if not self.is_local_endpoint() and ("404" in msg or "does not exist" in msg or "notfounderror" in type(exc).__name__.lower()):
                fallback = self._pick_cloud_fallback_model(current_id)
                if fallback:
                    self.model_id = fallback
                    AraniLLM._cloud_model_fallback[self.base_url] = fallback
                    return self.client.chat.completions.create(**dict(kwargs, model=fallback))
            if ("500" in msg or "internalservererror" in type(exc).__name__.lower()) and self.is_local_endpoint():
                # Free VRAM from any other loaded model before retrying once.
                for other in list(AraniLLM._loaded_models_attempted):
                    if other != current_id:
                        self._unload_model(other)
                time.sleep(0.6)
                return self.client.chat.completions.create(**kwargs)
            if not self.is_local_endpoint() or ("must be loaded" not in msg and "not loaded" not in msg):
                raise
            current_id = str(kwargs.get("model", self.model_id))
            if self._ensure_model_loaded(current_id):
                return self._retry_local_completion(current_id, kwargs)
            available = self.available_models or self.list_available_models()
            fallback = self._match_model(self.default_model_pattern, available)
            if fallback and fallback != current_id:
                self.model_id = fallback
                retry_kwargs = dict(kwargs, model=fallback)
                return self.client.chat.completions.create(**retry_kwargs)
            raise

    def _discover_model(self) -> str:
        """Discover the configured model from the local provider."""
        try:
            available_models = self.list_available_models()
        except ConnectionError as e:
            # Foundry Local not running - provide helpful startup instructions
            raise ConnectionError(str(e)) from e
        except Exception as e:
            # Other connection error
            raise ConnectionError(
                f"Failed to connect to Foundry Local at {self.base_url}\n"
                f"Error: {str(e)[:100]}\n\n"
                f"Ensure Foundry Local is running:\n"
                f"  foundry server start --port 64733 --idle-timeout 30\n"
            ) from e
        
        matched = self._match_model(self.model_pattern, available_models)
        if matched:
            if matched not in AraniLLM._announced:
                AraniLLM._announced.add(matched)
                print(f"[Arani] Model detected: {matched}")
            return matched

        if self.model_pattern != self.default_model_pattern:
            fallback = self._match_model(self.default_model_pattern, available_models)
            if fallback:
                print(f"[Arani] Role model '{self.model_pattern}' missing; falling back to {fallback}")
                return fallback

        raise RuntimeError(
            f"Configured model '{self.model_pattern}' was not found. "
            f"Available models: {available_models}"
        )

    @staticmethod
    def _openai_tool_schemas(tools: list[dict] | None) -> list[dict] | None:
        if not tools:
            return None
        schemas = []
        for tool in tools:
            name = tool.get("name")
            if not name:
                continue
            if len(schemas) >= 128:
                break
            schemas.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": str(tool.get("description", ""))[:200],
                    "parameters": tool.get("parameters") or {
                        "type": "object",
                        "additionalProperties": True,
                    },
                },
            })
        return schemas or None

    @trace_run("AraniLLM.chat", run_type="llm")
    def chat(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "You are Arani, a local AI coding agent.",
        tools: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream_callback: Callable[[str], None] | None = None,
    ) -> str:
        """Send multi-turn structured messages with optional tool schemas or streaming."""
        t0 = time.perf_counter()
        try:
            # A concurrent model switch must not evict a model mid-stream.
            with _local_generation_slot() if self.is_local_endpoint() else nullcontext():
                out = self._chat_impl(
                    messages=messages,
                    system_prompt=system_prompt,
                    tools=tools,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream_callback=stream_callback,
                )
            try:
                from core.telemetry import record_telemetry
                sys_tok_in = len(system_prompt) // 4
                msg_tok_in = sum(len(str(m.get("content", ""))) for m in messages) // 4
                tok_out = len(str(out or "")) // 4
                record_telemetry(
                    "llm_call",
                    provider="local" if self.is_local_endpoint() else "cloud",
                    model=self.model_id,
                    tokens_in=sys_tok_in + msg_tok_in,
                    system_tokens_in=sys_tok_in,
                    messages_tokens_in=msg_tok_in,
                    tool_count=len(tools) if tools else 0,
                    tokens_out=tok_out,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    status="ok",
                )
            except Exception:
                pass
            return out
        except Exception as exc:
            try:
                from core.telemetry import record_telemetry
                record_telemetry(
                    "llm_call",
                    provider="local" if self.is_local_endpoint() else "cloud",
                    model=self.model_id,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    status="error",
                    error_type=type(exc).__name__,
                )
            except Exception:
                pass
            raise
        finally:
            if os.environ.get("ARANI_LLM_TIMING"):
                chars = len(system_prompt) + sum(len(str(m.get("content", ""))) for m in messages)
                print(f"[llm-timing] {self.model_id} ~{chars // 4} tok in, {time.perf_counter() - t0:.1f}s")

    def _run_adk(self, messages: list[dict[str, str]], system_prompt: str) -> str:
        """Execute a chat/generate request via Google ADK (LlmAgent + InMemoryRunner), or direct OpenAI for non-Gemini cloud."""
        is_native_gemini = (
            not self.is_local_endpoint()
            and "generativelanguage.googleapis.com" in str(getattr(self, "base_url", ""))
        )
        if not self.is_local_endpoint() and not is_native_gemini:
            return self._chat_impl_openai(messages, system_prompt)
        if is_native_gemini and AraniLLM.is_cloud_rate_limited(self.base_url):
            return self._chat_impl_openai(messages, system_prompt)
        import asyncio
        from concurrent.futures import ThreadPoolExecutor
        import uuid

        try:
            from google.adk.agents import LlmAgent
            from google.adk.runners import InMemoryRunner
            from google.genai import types
        except ImportError as exc:
            raise ImportError(
                "Google ADK backend requires `google-adk` (and `litellm` for non-Gemini endpoints): "
                "pip install google-adk litellm"
            ) from exc

        if is_native_gemini:
            if getattr(self, "_api_key", "") and not os.environ.get("GOOGLE_API_KEY"):
                os.environ["GOOGLE_API_KEY"] = self._api_key
            adk_model: object = self.model_id.removeprefix("models/")
        else:
            try:
                from google.adk.models.lite_llm import LiteLlm
            except ImportError as exc:
                raise ImportError(
                    "Non-Gemini ADK endpoints require `litellm`: pip install litellm"
                ) from exc
            url_low = str(getattr(self, "base_url", "") or "").lower()
            if "api.groq.com" in url_low:
                litellm_model = f"groq/{self.model_id}"
            elif "openrouter.ai" in url_low:
                litellm_model = f"openrouter/{self.model_id}"
            else:
                litellm_model = f"openai/{self.model_id}"
            adk_model = LiteLlm(
                model=litellm_model,
                api_base=self.base_url,
                api_key=getattr(self, "_api_key", "arani-local"),
            )

        agent = LlmAgent(
            name="arani_adk_agent",
            model=adk_model,
            instruction=system_prompt,
        )
        runner = InMemoryRunner(agent=agent, app_name="arani")

        if len(messages) > 1:
            prior = "\n".join(
                f"{str(m.get('role', 'user')).upper()}: {m.get('content', '')}"
                for m in messages[:-1]
            )
            user_text = f"Previous conversation:\n{prior}\n\nUSER: {messages[-1].get('content', '')}"
        else:
            user_text = str(messages[-1].get("content", "")) if messages else ""

        async def _execute() -> str:
            sid = f"adk_{uuid.uuid4().hex[:8]}"
            await runner.session_service.create_session(
                app_name="arani", user_id="arani", session_id=sid
            )
            content = types.Content(role="user", parts=[types.Part(text=user_text)])
            final_text = ""
            async for event in runner.run_async(
                user_id="arani", session_id=sid, new_message=content
            ):
                if event.is_final_response() and event.content and event.content.parts:
                    parts_txt = [getattr(p, "text", "") for p in event.content.parts if getattr(p, "text", None)]
                    if parts_txt:
                        final_text = "\n".join(parts_txt).strip()
            return final_text

        self.last_model_used = self.model_id
        logger.info("[ADK] model=%s endpoint=%s", self.model_id, self.base_url)
        adk_log = logging.getLogger("google_adk")
        prev_level = adk_log.level
        adk_log.setLevel(logging.CRITICAL)
        try:
            try:
                asyncio.get_running_loop()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    return pool.submit(lambda: asyncio.run(_execute())).result()
            except RuntimeError:
                return asyncio.run(_execute())
        except Exception as exc:
            msg = str(exc).lower()
            if is_native_gemini and any(tok in msg for tok in ("429", "402", "rate limit", "quota", "resource_exhausted")):
                AraniLLM._cloud_rate_limit_until[self.base_url] = time.time() + 60.0
                logger.info("[ADK] Cloud limit hit (%s); switching fallback.", self.model_id)
            else:
                logger.warning("[ADK] Execution failed (%s); falling back to OpenAI/local path.", exc)
            return self._chat_impl_openai(messages, system_prompt)
        finally:
            adk_log.setLevel(prev_level)

    def _chat_impl(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "You are Arani, a local AI coding agent.",
        tools: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream_callback: Callable[[str], None] | None = None,
    ) -> str:
        """Internal implementation for multi-turn structured chat."""
        # ADK's runner does not forward per-request sampling or output limits.
        bounded_local = max_tokens is not None and self.is_local_endpoint()
        if getattr(self, "backend", "openai") == "adk" and not tools and stream_callback is None and not bounded_local:
            return self._run_adk(messages, system_prompt)
        return self._chat_impl_openai(
            messages=messages,
            system_prompt=system_prompt,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            stream_callback=stream_callback,
        )

    def _chat_impl_openai(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "You are Arani, a local AI coding agent.",
        tools: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream_callback: Callable[[str], None] | None = None,
    ) -> str:
        """OpenAI-compatible implementation for multi-turn structured chat."""
        payload_messages = [
            {"role": "system", "content": system_prompt},
            *[
                {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
                for m in messages
            ],
        ]
        temp = self.temperature if temperature is None else temperature
        toks = self.max_tokens if max_tokens is None else max_tokens

        kwargs: dict = {
            "model": self.model_id,
            "messages": payload_messages,
            "temperature": temp,
            "max_tokens": toks,
        }
        key = (getattr(self, "base_url", ""), self.model_id)
        tool_schemas = self._openai_tool_schemas(tools) if self._model_tools.get(key, True) else None
        if tool_schemas:
            kwargs["tools"] = tool_schemas
            kwargs["tool_choice"] = "auto"

        base_url = getattr(self, "base_url", "")
        if not self.is_local_endpoint() and not AraniLLM.is_cloud_rate_limited(base_url):
            print(f"[CLOUD] model={self.model_id}")

        if stream_callback is not None:
            kwargs["stream"] = True
            try:
                stream = self._create_completion_with_autoload(kwargs)
            except Exception as exc:
                err_low = str(exc).lower()
                schema_rejected = any(tok in err_low for tok in ("does not support tool", "unknown field", "unrecognized", "invalid schema", "tool_choice"))
                if "tools" in kwargs and schema_rejected and "tool choice is none" not in err_low:
                    kwargs.pop("tools", None)
                    kwargs.pop("tool_choice", None)
                    kwargs["messages"] = [
                        *kwargs["messages"],
                        {"role": "user", "content": 'Note: native tool calling is unavailable; respond with plain text or JSON {"action": "...", "arguments": {...}}.'},
                    ]
                    stream = self._create_completion_with_autoload(kwargs)
                else:
                    raise
            chunks: list[str] = []
            tc_name = ""
            tc_args: list[str] = []
            for chunk in stream:
                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue
                delta_obj = getattr(choices[0], "delta", None)
                if delta_obj is None:
                    continue
                tcs = getattr(delta_obj, "tool_calls", None)
                if tcs:
                    fn = getattr(tcs[0], "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None) and not tc_name:
                            tc_name = str(fn.name)
                        if getattr(fn, "arguments", None):
                            tc_args.append(str(fn.arguments))
                delta = getattr(delta_obj, "content", None)
                if delta:
                    chunks.append(delta)
                    try:
                        stream_callback(delta)
                    except Exception:
                        pass
            if tc_name:
                try:
                    parsed_args = json.loads("".join(tc_args) or "{}")
                    if not isinstance(parsed_args, dict):
                        parsed_args = {}
                except json.JSONDecodeError:
                    parsed_args = {}
                return json.dumps({"action": tc_name, "arguments": parsed_args})
            return "".join(chunks).strip()

        try:
            response = self._create_completion_with_autoload(kwargs)
        except Exception as exc:
            err_low = str(exc).lower()
            schema_rejected = any(tok in err_low for tok in ("does not support tool", "unknown field", "unrecognized", "invalid schema", "tool_choice"))
            if "tools" in kwargs and schema_rejected and "tool choice is none" not in err_low:
                # Some local OpenAI-compatible servers reject dynamic tool schemas; fall back cleanly.
                kwargs.pop("tools", None)
                kwargs.pop("tool_choice", None)
                kwargs["messages"] = [
                    *kwargs["messages"],
                    {"role": "user", "content": 'Note: native tool calling is unavailable; respond with plain text or JSON {"action": "...", "arguments": {...}}.'},
                ]
                response = self._create_completion_with_autoload(kwargs)
            else:
                raise

        message = response.choices[0].message
        tool_calls = getattr(message, "tool_calls", None)
        if tool_calls:
            first_call = tool_calls[0]
            fn = getattr(first_call, "function", None)
            if fn and getattr(fn, "name", None):
                try:
                    parsed_args = json.loads(fn.arguments or "{}")
                    if not isinstance(parsed_args, dict):
                        parsed_args = {}
                except json.JSONDecodeError:
                    parsed_args = {}
                return json.dumps({
                    "action": fn.name,
                    "arguments": parsed_args,
                })

        content = message.content
        return content.strip() if content else ""

    def generate(
        self,
        prompt: str,
        system_prompt: str = "You are Arani, a local AI coding agent.",
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream_callback: Callable[[str], None] | None = None,
    ) -> str:
        """Send a single-turn prompt to the configured local model."""
        return self.chat(
            messages=[{"role": "user", "content": prompt}],
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            stream_callback=stream_callback,
        )
