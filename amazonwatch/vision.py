from __future__ import annotations

import base64
import json
import re

import httpx

from . import config

PROMPT = (
    "Mira la foto de un producto y dame la mejor consulta de búsqueda para encontrarlo en Amazon: "
    "marca, modelo y tipo de producto (usa el texto visible del envase, etiqueta o código si lo hay; "
    "no inventes modelos que no se vean). Responde SOLO con JSON: "
    '{"query": "<consulta corta>", "description": "<qué producto es, una frase>"} '
    'o {"query": null, "description": "<por qué no se puede identificar>"}.'
)


class VisionError(Exception):
    pass


def provider() -> str:
    """'gemini', 'anthropic' o '' si no hay ninguno configurado."""
    p = config.VISION_PROVIDER
    if p == "gemini":
        return "gemini" if config.GEMINI_API_KEY else ""
    if p == "anthropic":
        return "anthropic" if config.ANTHROPIC_API_KEY else ""
    if config.GEMINI_API_KEY:
        return "gemini"
    return "anthropic" if config.ANTHROPIC_API_KEY else ""


def enabled() -> bool:
    return bool(provider())


def _prompt(hint: str) -> str:
    return PROMPT + (f"\nTexto que ha escrito el usuario: {hint}" if hint else "")


def _ask_gemini(image: bytes, hint: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image).decode()}},
            {"text": _prompt(hint)},
        ]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 400,
                             "temperature": 0.2},
    }
    try:
        r = httpx.post(url, json=body, headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=60)
    except httpx.HTTPError as e:
        raise VisionError(f"Error de red con Gemini: {e}")
    if r.status_code == 429:
        raise VisionError("Se ha agotado la cuota gratuita de Gemini; inténtalo más tarde")
    if r.status_code != 200:
        raise VisionError(f"Gemini respondió HTTP {r.status_code}: {r.text[:200]}")
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, ValueError):
        raise VisionError("Gemini no devolvió respuesta (¿imagen bloqueada por sus filtros?)")
    return "".join(p.get("text", "") for p in parts)


def _ask_anthropic(image: bytes, hint: str) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    try:
        msg = client.messages.create(
            model=config.VISION_MODEL,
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
    except anthropic.APIError as e:
        raise VisionError(f"Error de la API de Anthropic: {e}")
    return "".join(b.text for b in msg.content if b.type == "text")


def identify(image: bytes, hint: str = "") -> dict:
    """Devuelve {'query': str|None, 'description': str}."""
    prov = provider()
    if not prov:
        raise VisionError("No hay proveedor de visión configurado")
    raw = _ask_gemini(image, hint) if prov == "gemini" else _ask_anthropic(image, hint)
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0))
    except (AttributeError, ValueError):
        raise VisionError("No he entendido la respuesta del modelo")
    return {"query": data.get("query") or None, "description": data.get("description") or ""}
