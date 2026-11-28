from __future__ import annotations

import base64
import json
import logging
import re
import time
from logging.handlers import RotatingFileHandler

import httpx

from . import config

PROMPT = (
    "Mira la foto de un producto y dame la mejor consulta de búsqueda para encontrarlo en Amazon: "
    "marca, modelo y tipo de producto (usa el texto visible del envase, etiqueta o código si lo hay; "
    "no inventes modelos que no se vean). Responde SOLO con JSON: "
    '{"query": "<consulta corta>", "description": "<qué producto es, una frase>"} '
    'o {"query": null, "description": "<por qué no se puede identificar>"}.'
)
SKIP = ("embed", "tts", "image", "imagen", "live", "audio", "aqa", "robotics", "computer", "veo")
PROVIDERS = ("gemini", "anthropic")
LABELS = {"gemini": "Gemini", "anthropic": "Claude", "auto": "Auto"}


ailog = logging.getLogger("amazonwatch.ai")


def setup_log() -> None:
    """Escribe los errores de la IA en config.AI_LOG_FILE (rotativo: 3 ficheros de 1 MB)."""
    if not config.AI_LOG_FILE or ailog.handlers:
        return
    try:
        h = RotatingFileHandler(config.AI_LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError as e:
        logging.getLogger("amazonwatch").warning("No puedo abrir el log de IA %s: %s", config.AI_LOG_FILE, e)
        return
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    ailog.addHandler(h)
    ailog.setLevel(logging.INFO)


def _net_error(prov: str, e: Exception) -> "VisionError":
    kind = "tiempo de espera agotado" if isinstance(e, httpx.TimeoutException) else f"{type(e).__name__}: {e}"
    return VisionError(f"Error de red con {prov} ({kind})")


class VisionError(Exception):
    pass


class ModelError(VisionError):
    """El modelo configurado no existe o ya no está disponible."""


# Ajustes elegidos desde el bot (se guardan en la base de datos); lo vacío cae a la configuración (.env)
_rt = {"mode": "", "gemini_key": "", "anthropic_key": "", "gemini_model": "", "anthropic_model": ""}
KEYS = tuple(_rt)


def configure(key: str, value: str) -> None:
    if key not in _rt:
        raise KeyError(key)
    _rt[key] = value.strip()


def load(get) -> None:
    for k in KEYS:
        configure(k, get(k) or "")


def api_key(prov: str) -> str:
    return _rt[f"{prov}_key"] or (config.GEMINI_API_KEY if prov == "gemini" else config.ANTHROPIC_API_KEY)


def mode() -> str:
    m = _rt["mode"] or config.VISION_PROVIDER
    return m if m in ("auto", *PROVIDERS) else "auto"


def provider() -> str:
    """Proveedor efectivo ('gemini', 'anthropic') o '' si no hay clave para el elegido."""
    m = mode()
    if m != "auto":
        return m if api_key(m) else ""
    for p in PROVIDERS:
        if api_key(p):
            return p
    return ""


def enabled() -> bool:
    return bool(provider())


def get_model(prov: str = "") -> str:
    prov = prov or provider() or "gemini"
    return _rt[f"{prov}_model"] or (config.GEMINI_MODEL if prov == "gemini" else config.VISION_MODEL)


def list_models(prov: str = "") -> list:
    """Modelos disponibles para la clave de ese proveedor."""
    prov = prov or provider()
    if not api_key(prov or "gemini"):
        raise VisionError("Falta la clave de ese proveedor")
    if prov == "anthropic":
        import anthropic

        try:
            ms = anthropic.Anthropic(api_key=api_key("anthropic")).models.list(limit=100)
            return [m.id for m in ms.data]
        except anthropic.APIError as e:
            raise VisionError(f"Error de la API de Anthropic: {e}")
    try:
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models",
                      params={"pageSize": 200}, headers={"x-goog-api-key": api_key("gemini")}, timeout=30)
    except httpx.HTTPError as e:
        raise _net_error("Gemini", e)
    if r.status_code != 200:
        raise VisionError(f"Gemini respondió HTTP {r.status_code}: {r.text[:200]}")
    names = []
    for m in r.json().get("models", []):
        n = m.get("name", "").removeprefix("models/")
        if (n.startswith("gemini") and "generateContent" in m.get("supportedGenerationMethods", [])
                and not any(k in n for k in SKIP)):
            names.append(n)
    return sorted(names, key=lambda n: ("flash" not in n, "lite" in n, n))


def check_key(prov: str) -> bool:
    """True si la clave guardada permite listar modelos."""
    try:
        list_models(prov)
        return True
    except VisionError:
        return False


def _prompt(hint: str) -> str:
    return PROMPT + (f"\nTexto que ha escrito el usuario: {hint}" if hint else "")


def _ask_gemini(image: bytes, hint: str) -> str:
    model = get_model("gemini")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image).decode()}},
            {"text": _prompt(hint)},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 400,
                             "temperature": 0.2},
    }
    r = None
    for attempt in (1, 2):  # un reintento ante timeouts / errores 5xx transitorios
        try:
            r = httpx.post(url, json=body, headers={"x-goog-api-key": api_key("gemini")}, timeout=60)
        except httpx.HTTPError as e:
            ailog.warning("gemini %s intento %d: %s %r", model, attempt, type(e).__name__, e)
            if attempt == 2:
                raise _net_error("Gemini", e)
            time.sleep(2)
            continue
        if r.status_code in (500, 502, 503, 504) and attempt == 1:
            ailog.warning("gemini %s intento 1: HTTP %d", model, r.status_code)
            time.sleep(2)
            continue
        break
    if r.status_code == 429:
        raise VisionError("Se ha agotado la cuota gratuita de Gemini; inténtalo más tarde")
    if r.status_code == 404:
        raise ModelError(f"El modelo de Gemini «{model}» no está disponible.")
    if r.status_code != 200:
        raise VisionError(f"Gemini respondió HTTP {r.status_code}: {r.text[:200]}")
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, ValueError):
        raise VisionError("Gemini no devolvió respuesta (¿imagen bloqueada por sus filtros?)")
    return "".join(p.get("text", "") for p in parts)


def _ask_anthropic(image: bytes, hint: str) -> str:
    import anthropic

    model = get_model("anthropic")
    client = anthropic.Anthropic(api_key=api_key("anthropic"))
    try:
        msg = client.messages.create(
            model=model,
            max_tokens=300,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {
                        "type": "base64", "media_type": "image/jpeg",
                        "data": base64.b64encode(image).decode()}},
                    {"type": "text", "text": _prompt(hint)},
                ],
            }],
        )
    except anthropic.NotFoundError:
        raise ModelError(f"El modelo de Claude «{model}» no está disponible.")
    except anthropic.APIError as e:
        raise VisionError(f"Error de la API de Anthropic: {e}")
    return "".join(b.text for b in msg.content if b.type == "text")


def identify(image: bytes, hint: str = "") -> dict:
    """Devuelve {'query': str|None, 'description': str}."""
    prov = provider()
    if not prov:
        raise VisionError("No hay proveedor de visión configurado")
    raw = ""
    try:
        raw = _ask_gemini(image, hint) if prov == "gemini" else _ask_anthropic(image, hint)
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            data = json.loads(m.group(0))
        except (AttributeError, ValueError):
            raise VisionError("No he entendido la respuesta del modelo")
    except VisionError as e:
        ailog.error("%s modelo=%s: %s%s", prov, get_model(prov), e, f" | respuesta: {raw[:300]!r}" if raw else "")
        raise
    except Exception:
        ailog.exception("%s modelo=%s: error inesperado", prov, get_model(prov))
        raise VisionError("Error inesperado al consultar la IA (ver log)")
    return {"query": data.get("query") or None, "description": data.get("description") or ""}
