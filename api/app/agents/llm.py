"""统一 LLM Service：支持 OpenAI 兼容 / Anthropic / Google Gemini 三种协议。

配置来源：
1. 用户自定义（user_llm_configs 表，设置页可配置）—— 优先
2. 全局 .env（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL / LLM_PROTOCOL）—— 兜底
"""
import json
import logging
import re
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.core.crypto import decrypt_secret

logger = logging.getLogger(__name__)

_LOCAL_BASE_URL_MARKERS = ("localhost", "127.0.0.1", "0.0.0.0")

# 常见支持图片输入（视觉）的模型关键词。命中任一即认为可在 resume 图片解析中使用视觉能力。
VISION_MODEL_KEYWORDS = (
    "gpt-4o",
    "gpt-4.1",
    "gpt-4-vision",
    "gpt-4-turbo",
    "o3",
    "o4",
    "vision",
    "claude",
    "gemini",
    "qwen-vl",
    "qwen2-vl",
    "qwen3-vl",
    "glm-4v",
    "glm-4.5v",
    "glm-4.6",
    "internvl",
    "minicpm-v",
    "llama-3.2",
    "doubao-1.5-vision",
    "step-1v",
    "kimi-latest",
)


def _content_type(content) -> str:
    """返回 'text'（纯字符串）或 'parts'（OpenAI 风格多模态列表）。"""
    return "parts" if isinstance(content, list) else "text"


def _is_vision_model(model: str | None) -> bool:
    model = (model or "").lower()
    return any(keyword in model for keyword in VISION_MODEL_KEYWORDS)


def _provider_error_message(response: httpx.Response) -> str:
    """提取服务商错误信息，避免把整段 JSON/HTML 原样展示给用户。"""
    try:
        payload = response.json()
    except ValueError:
        payload = None

    candidates = []
    if isinstance(payload, dict):
        candidates.extend((payload.get("message"), payload.get("detail")))
        error = payload.get("error")
        if isinstance(error, dict):
            candidates.extend((error.get("message"), error.get("detail"), error.get("code")))
        else:
            candidates.append(error)

    candidates.append(response.text)
    for value in candidates:
        if not isinstance(value, str) or not value.strip():
            continue
        message = re.sub(r"\s+", " ", value).strip()
        # HTML 错误页可读性差，也可能包含网关内部信息，不直接透传。
        if message.startswith("<"):
            continue
        return message[:240]
    return ""


def get_user_llm_config(user_id: int | None) -> dict | None:
    """从数据库读取用户自定义模型配置。"""
    if user_id is None:
        return None
    from app.core.database import SessionLocal
    from app.models.system_config import UserLLMConfig

    db = SessionLocal()
    try:
        row = (
            db.query(UserLLMConfig)
            .filter(UserLLMConfig.user_id == user_id, UserLLMConfig.enabled.is_(True))
            .order_by(UserLLMConfig.is_active.desc(), UserLLMConfig.id.asc())
            .first()
        )
        if row and row.base_url:
            base_url = (row.base_url or "").strip()
            local = any(marker in base_url for marker in _LOCAL_BASE_URL_MARKERS)
            if row.api_key or local:
                return {
                    "api_key": decrypt_secret(row.api_key),
                    "base_url": base_url.rstrip("/"),
                    "model": row.model or "qwen-plus",
                    "asr_model": row.asr_model or "whisper-1",
                    "protocol": (row.protocol or "openai-compatible").lower(),
                }
    finally:
        db.close()
    return None


class LLMService:
    """LLM 统一访问层。未配置时 available=False，上层走规则引擎 fallback。"""

    def __init__(self) -> None:
        self.global_api_key = (settings.LLM_API_KEY or "").strip()
        self.global_base_url = (settings.LLM_BASE_URL or "").strip().rstrip("/")
        self.global_model = (settings.LLM_MODEL or "").strip() or "qwen-plus"
        self.global_protocol = (settings.LLM_PROTOCOL or "openai-compatible").strip().lower()

    @property
    def available(self) -> bool:
        return self._global_configured()

    def _global_configured(self) -> bool:
        if not self.global_base_url:
            return False
        local = any(marker in self.global_base_url for marker in _LOCAL_BASE_URL_MARKERS)
        return bool(self.global_api_key or local)

    def is_available(self, user_id: int | None = None) -> bool:
        return self._resolve(user_id) is not None

    def supports_vision(self, user_id: int | None = None) -> bool:
        """当前配置的模型是否支持图片输入。"""
        cfg = self._resolve(user_id)
        if not cfg:
            return False
        return _is_vision_model(cfg.get("model"))

    def active_model(self, user_id: int | None = None) -> str | None:
        """当前生效的模型名，未配置返回 None（供上层记录 Agent 溯源）。"""
        cfg = self._resolve(user_id)
        return cfg.get("model") if cfg else None

    def _resolve(self, user_id: int | None = None) -> dict | None:
        cfg = get_user_llm_config(user_id)
        if cfg:
            return cfg
        if self._global_configured():
            return {
                "api_key": self.global_api_key,
                "base_url": self.global_base_url,
                "model": self.global_model,
                "protocol": self.global_protocol,
            }
        return None

    def _endpoint(self, base_url: str, protocol: str, model: str) -> str:
        base_url = (base_url or "").strip().rstrip("/")
        protocol = (protocol or "openai-compatible").lower()

        if protocol == "anthropic":
            if base_url.endswith("/messages"):
                return base_url
            if base_url.endswith("/v1"):
                return f"{base_url}/messages"
            return f"{base_url}/v1/messages"

        if protocol == "gemini":
            if base_url.endswith(f"/models/{model}:generateContent"):
                return base_url
            if re.search(r"/v\d+(beta)?$", base_url):
                return f"{base_url}/models/{model}:generateContent"
            return f"{base_url}/v1beta/models/{model}:generateContent"

        # 默认 OpenAI 兼容协议
        if base_url.endswith(("/chat/completions", "/completions", "/v1/messages")):
            return base_url
        return f"{base_url}/chat/completions"

    def _parse_json(self, text: str) -> dict | None:
        text = (text or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        try:
            return json.loads(text)
        except (json.JSONDecodeError, ValueError):
            for start_ch, end_ch in (("{", "}"), ("[", "]")):
                start = text.find(start_ch)
                end = text.rfind(end_ch)
                if start != -1 and end > start:
                    try:
                        return json.loads(text[start:end + 1])
                    except (json.JSONDecodeError, ValueError):
                        continue
        return None

    def _chat_openai(
        self,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict],
        temperature: float,
        json_mode: bool,
    ) -> str | None:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=90) as client:
            resp = client.post(
                self._endpoint(base_url, "openai-compatible", model),
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    def _chat_anthropic(
        self,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict],
        temperature: float,
        json_mode: bool,
    ) -> str | None:
        system_parts = [
            m.get("content", "")
            if isinstance(m.get("content", ""), str)
            else "\n".join(
                p.get("text", "") for p in m.get("content", []) if p.get("type") == "text"
            )
            for m in messages
            if m.get("role") == "system"
        ]
        system = "\n".join(system_parts) if system_parts else None
        if json_mode:
            instruction = "You are a JSON API. Return only valid JSON, no markdown code fences."
            system = f"{instruction}\n{system}" if system else instruction
        conversation = [
            {
                "role": m["role"],
                "content": self._anthropic_content(m.get("content", "")),
            }
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]
        payload = {
            "model": model,
            "max_tokens": 4096,
            "temperature": temperature,
            "messages": conversation,
        }
        if system:
            payload["system"] = system
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=90) as client:
            resp = client.post(
                self._endpoint(base_url, "anthropic", model),
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["content"][0]["text"]

    def _chat_gemini(
        self,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict],
        temperature: float,
        json_mode: bool,
    ) -> str | None:
        system_text = "\n".join(
            m["content"]
            if isinstance(m.get("content", ""), str)
            else "\n".join(p.get("text", "") for p in m["content"] if p.get("type") == "text")
            for m in messages
            if m.get("role") == "system"
        )
        contents = [
            {"role": "user", "parts": self._gemini_parts(m.get("content", ""))}
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]
        generation_config = {"temperature": temperature}
        if json_mode:
            generation_config["responseMimeType"] = "application/json"
        payload = {"contents": contents, "generationConfig": generation_config}
        if system_text:
            payload["systemInstruction"] = {"parts": [{"text": system_text}]}
        params = {"key": api_key} if api_key else {}
        headers = {"Content-Type": "application/json"}
        with httpx.Client(timeout=90) as client:
            resp = client.post(
                self._endpoint(base_url, "gemini", model),
                headers=headers,
                params=params,
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"]

    @staticmethod
    def _anthropic_content(content):
        """把 OpenAI 风格 content（字符串或多模态列表）转成 Anthropic content blocks。"""
        if isinstance(content, str):
            return [{"type": "text", "text": content}]
        blocks = []
        for part in content:
            ptype = part.get("type")
            if ptype == "text":
                blocks.append({"type": "text", "text": part.get("text", "")})
            elif ptype == "image_url":
                url = part.get("image_url", {}).get("url", "")
                if url.startswith("data:"):
                    header, _, data = url.partition(",")
                    mime = header[5:].split(";")[0] or "image/png"
                    blocks.append(
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": mime, "data": data},
                        }
                    )
                else:
                    blocks.append({"type": "text", "text": url})
        return blocks

    @staticmethod
    def _gemini_parts(content):
        """把 OpenAI 风格 content 转成 Gemini parts（text / inline_data）。"""
        if isinstance(content, str):
            return [{"text": content}]
        parts = []
        for part in content:
            ptype = part.get("type")
            if ptype == "text":
                parts.append({"text": part.get("text", "")})
            elif ptype == "image_url":
                url = part.get("image_url", {}).get("url", "")
                if url.startswith("data:"):
                    header, _, data = url.partition(",")
                    mime = header[5:].split(";")[0] or "image/png"
                    parts.append({"inline_data": {"mime_type": mime, "data": data}})
                else:
                    parts.append({"text": url})
        return parts

    def _chat_text(
        self,
        cfg: dict,
        messages: list[dict],
        temperature: float,
        json_mode: bool = False,
    ) -> str | None:
        protocol = (cfg.get("protocol") or "openai-compatible").lower()
        if protocol == "anthropic":
            return self._chat_anthropic(
                cfg["base_url"], cfg.get("api_key", ""), cfg["model"], messages, temperature, json_mode
            )
        if protocol == "gemini":
            return self._chat_gemini(
                cfg["base_url"], cfg.get("api_key", ""), cfg["model"], messages, temperature, json_mode
            )
        return self._chat_openai(
            cfg["base_url"], cfg.get("api_key", ""), cfg["model"], messages, temperature, json_mode
        )

    def diagnose_config(self, cfg: dict) -> dict:
        """按配置、地址、鉴权、模型、响应五个阶段检测模型服务。

        该方法刻意不复用 ``chat_text``：后者为了业务降级会吞掉异常，设置页需要
        保留 HTTP 状态码和网络异常类型，才能告诉用户具体卡在哪一步。
        """
        import time

        started = time.time()
        protocol = (cfg.get("protocol") or "openai-compatible").strip().lower()
        base_url = (cfg.get("base_url") or "").strip().rstrip("/")
        model = (cfg.get("model") or "").strip()
        api_key = (cfg.get("api_key") or "").strip()
        local = any(marker in base_url.lower() for marker in _LOCAL_BASE_URL_MARKERS)
        steps = []

        def step(key, label, status, message, **extra):
            item = {"key": key, "label": label, "status": status, "message": message}
            item.update(extra)
            steps.append(item)

        if protocol not in {"openai-compatible", "anthropic", "gemini"}:
            step("config", "配置校验", "failed", f"不支持的协议：{protocol or '未填写'}")
            return {"ok": False, "phase": "config", "error_code": "UNSUPPORTED_PROTOCOL", "error": "请选择支持的协议", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        if not base_url:
            step("config", "配置校验", "failed", "请填写 Base URL")
            return {"ok": False, "phase": "config", "error_code": "MISSING_BASE_URL", "error": "请填写 Base URL", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            step("config", "配置校验", "failed", "Base URL 必须是完整的 http(s) 地址")
            return {"ok": False, "phase": "config", "error_code": "INVALID_BASE_URL", "error": "Base URL 格式不正确", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        if not model:
            step("config", "配置校验", "failed", "请填写模型名称")
            return {"ok": False, "phase": "config", "error_code": "MISSING_MODEL", "error": "请填写模型名称", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        if not api_key and not local:
            step("config", "配置校验", "failed", "非本机服务必须填写 API Key")
            return {"ok": False, "phase": "config", "error_code": "MISSING_API_KEY", "error": "请填写 API Key", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        step("config", "配置校验", "success", "协议、地址、模型和密钥格式正常")

        try:
            endpoint = self._endpoint(base_url, protocol, model)
            endpoint_parsed = urlparse(endpoint)
            if endpoint_parsed.scheme not in {"http", "https"} or not endpoint_parsed.netloc:
                raise ValueError("生成的请求地址无效")
            step("endpoint", "接口地址", "success", endpoint, endpoint=endpoint)
        except Exception as exc:  # noqa: BLE001
            step("endpoint", "接口地址", "failed", str(exc))
            return {"ok": False, "phase": "endpoint", "error_code": "INVALID_ENDPOINT", "error": "接口地址生成失败，请检查 Base URL", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}

        headers = {"Content-Type": "application/json"}
        params = None
        if protocol == "anthropic":
            headers.update({"x-api-key": api_key, "anthropic-version": "2023-06-01"})
            payload = {"model": model, "max_tokens": 64, "temperature": 0, "messages": [{"role": "user", "content": [{"type": "text", "text": "请仅回复：连接成功"}]}]}
        elif protocol == "gemini":
            params = {"key": api_key} if api_key else None
            payload = {"contents": [{"role": "user", "parts": [{"text": "请仅回复：连接成功"}]}], "generationConfig": {"temperature": 0}}
        else:
            headers["Authorization"] = f"Bearer {api_key}"
            payload = {"model": model, "messages": [{"role": "user", "content": "请仅回复：连接成功"}], "temperature": 0}

        try:
            with httpx.Client(timeout=30) as client:
                response = client.post(endpoint, headers=headers, params=params, json=payload)
        except httpx.TimeoutException:
            step("network", "网络连接", "failed", "请求超时，请检查服务是否可访问")
            return {"ok": False, "phase": "network", "error_code": "TIMEOUT", "error": "请求超时，请检查网络或服务地址", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        except httpx.RequestError as exc:
            step("network", "网络连接", "failed", f"无法连接到服务：{exc.__class__.__name__}")
            return {"ok": False, "phase": "network", "error_code": "NETWORK_ERROR", "error": "无法连接到模型服务，请检查地址、端口和网络", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        except Exception as exc:  # noqa: BLE001
            step("network", "网络连接", "failed", str(exc))
            return {"ok": False, "phase": "network", "error_code": "REQUEST_ERROR", "error": "发起模型请求失败", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}

        if response.status_code in {401, 403}:
            step("auth", "身份认证", "failed", f"服务返回 HTTP {response.status_code}，API Key 无效或权限不足", status_code=response.status_code)
            return {"ok": False, "phase": "auth", "error_code": f"HTTP_{response.status_code}", "error": "API Key 无效、已过期或没有调用权限", "steps": steps, "status_code": response.status_code, "latency_ms": int((time.time() - started) * 1000)}
        if response.status_code >= 400:
            provider_message = _provider_error_message(response)
            looks_model = response.status_code in {400, 404} and any(word in provider_message.lower() for word in ("model", "deployment", "不存在", "not found"))
            phase = "model" if looks_model else "http"
            label = "模型名称" if looks_model else "服务响应"
            user_error = "模型名称不存在或服务拒绝了请求" if looks_model else f"模型服务返回 HTTP {response.status_code}"
            guidance = ""

            if response.status_code == 429:
                label = "调用额度"
                user_error = "请求过于频繁或账户额度不足（HTTP 429）"
                guidance = "请稍后重试，并检查服务商账户余额、配额和限流规则"
            elif response.status_code in {408, 504}:
                label = "服务超时"
                user_error = f"模型服务响应超时（HTTP {response.status_code}）"
                guidance = "请稍后重试，并检查服务商状态或网关超时设置"
            elif response.status_code == 503:
                label = "服务可用性"
                user_error = "模型服务暂时不可用（HTTP 503）"
                guidance = "请稍后重试，并检查服务商状态及当前模型是否有可用实例"
            elif response.status_code in {500, 502}:
                label = "服务可用性"
                user_error = f"模型服务或其上游网关异常（HTTP {response.status_code}）"
                guidance = "请稍后重试；若持续失败，请检查 Base URL 和服务商控制台"

            detail_parts = [f"HTTP {response.status_code}"]
            if guidance:
                detail_parts.append(guidance)
            if provider_message:
                detail_parts.append(f"服务商信息：{provider_message}")
            step(phase, label, "failed", "；".join(detail_parts), status_code=response.status_code)
            return {
                "ok": False,
                "phase": phase,
                "error_code": "MODEL_NOT_FOUND" if looks_model else f"HTTP_{response.status_code}",
                "error": f"{user_error}。{guidance}" if guidance else user_error,
                "steps": steps,
                "status_code": response.status_code,
                "latency_ms": int((time.time() - started) * 1000),
            }
        step("auth", "身份认证", "success", "服务已接受请求")

        try:
            data = response.json()
            if protocol == "anthropic":
                reply = ((data.get("content") or [{}])[0].get("text") or "").strip()
            elif protocol == "gemini":
                reply = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text", "").strip()
            else:
                reply = ((((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
        except (ValueError, KeyError, IndexError, TypeError):
            step("response", "响应解析", "failed", "服务返回的内容不是可识别的模型响应")
            return {"ok": False, "phase": "response", "error_code": "INVALID_RESPONSE", "error": "服务已响应，但返回格式不符合当前协议", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        if not reply:
            step("response", "响应解析", "failed", "模型返回了空内容")
            return {"ok": False, "phase": "response", "error_code": "EMPTY_RESPONSE", "error": "服务已响应，但模型没有返回内容", "steps": steps, "latency_ms": int((time.time() - started) * 1000)}
        step("model", "模型调用", "success", f"模型 {model} 可用")
        step("response", "响应解析", "success", "已收到有效回复")
        return {"ok": True, "phase": "success", "error_code": "", "error": "", "steps": steps, "latency_ms": int((time.time() - started) * 1000), "reply": reply[:120]}

    def chat_json(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        user_id: int | None = None,
    ) -> dict | None:
        """调用 LLM 并要求返回 JSON。解析失败返回 None。"""
        cfg = self._resolve(user_id)
        if not cfg:
            return None
        try:
            text = self._chat_text(cfg, messages, temperature, json_mode=True)
            if not text:
                return None
            return self._parse_json(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM JSON 调用失败(user_id=%s)，降级规则引擎: %s", user_id, exc)
            return None

    def chat_text(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        user_id: int | None = None,
    ) -> str | None:
        cfg = self._resolve(user_id)
        if not cfg:
            return None
        try:
            return self._chat_text(cfg, messages, temperature)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM 调用失败(user_id=%s): %s", user_id, exc)
            return None

    def transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        mime: str,
        user_id: int | None = None,
    ) -> str | None:
        """调用 OpenAI 兼容协议的音频转录端点，返回识别文本。"""
        cfg = self._resolve(user_id)
        if not cfg:
            return None
        protocol = (cfg.get("protocol") or "openai-compatible").lower()
        if protocol != "openai-compatible":
            logger.warning("当前协议 %s 暂不支持语音转录", protocol)
            return None
        asr_model = (cfg.get("asr_model") or "whisper-1").strip() or "whisper-1"
        endpoint = f"{cfg['base_url'].rstrip('/')}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {cfg.get('api_key', '')}"}
        files = {"file": (filename, audio_bytes, mime)}
        data = {"model": asr_model}
        try:
            with httpx.Client(timeout=120) as client:
                resp = client.post(endpoint, headers=headers, files=files, data=data)
                resp.raise_for_status()
                text = (resp.json().get("text") or "").strip()
                return text or None
        except Exception as exc:  # noqa: BLE001
            logger.warning("语音转录失败(user_id=%s): %s", user_id, exc)
            return None


llm_service = LLMService()
