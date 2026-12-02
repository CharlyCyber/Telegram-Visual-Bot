"""Detección básica de idioma y traducción automática al español."""
import logging
import os
import re
from time import monotonic
from urllib.parse import quote

import httpx

from .cache import TTLCache
from .network import shared_client

logger = logging.getLogger(__name__)
# Visible en /diagnostico para confirmar qué versión está desplegada.
TRANSLATOR_VERSION = "2026-12-02.2"
WIKI_USER_AGENT = "TelegramVisualBot/1.0 (https://github.com/CharlyCyber/Telegram-Visual-Bot)"

# Géneros habituales en inglés (TMDb, OMDb, TVmaze) -> español.
GENRE_TRANSLATIONS = {
    "action": "Acción",
    "action & adventure": "Acción y Aventura",
    "adventure": "Aventura",
    "animation": "Animación",
    "anime": "Anime",
    "biography": "Biografía",
    "children": "Infantil",
    "comedy": "Comedia",
    "crime": "Crimen",
    "diy": "Bricolaje",
    "documentary": "Documental",
    "drama": "Drama",
    "espionage": "Espionaje",
    "family": "Familia",
    "fantasy": "Fantasía",
    "film-noir": "Cine negro",
    "food": "Gastronomía",
    "game-show": "Concurso",
    "history": "Historia",
    "horror": "Terror",
    "kids": "Infantil",
    "legal": "Legal",
    "medical": "Médico",
    "music": "Música",
    "musical": "Musical",
    "mystery": "Misterio",
    "nature": "Naturaleza",
    "news": "Noticias",
    "reality": "Reality",
    "reality-tv": "Reality",
    "romance": "Romance",
    "sci-fi": "Ciencia ficción",
    "sci-fi & fantasy": "Ciencia ficción y Fantasía",
    "science fiction": "Ciencia ficción",
    "science-fiction": "Ciencia ficción",
    "short": "Cortometraje",
    "soap": "Telenovela",
    "sport": "Deportes",
    "sports": "Deportes",
    "supernatural": "Sobrenatural",
    "talk": "Programa de entrevistas",
    "talk-show": "Programa de entrevistas",
    "thriller": "Suspense",
    "travel": "Viajes",
    "tv movie": "Película de TV",
    "war": "Bélica",
    "war & politics": "Guerra y Política",
    "western": "Western",
}

# Palabras claramente españolas que no coinciden con inglés/portugués habituales.
_ES_STRICT_WORDS = frozenset({
    "el", "los", "las", "un", "una", "unos", "unas", "del", "al",
    "en", "con", "sin", "hacia", "hasta", "desde", "pero", "sino",
    "sus", "les", "lo", "es", "fue", "fueron", "están", "tiene", "tienen",
    "también", "después", "mientras", "cuando", "donde", "quien", "quienes",
    "cual", "todos", "todas", "nuevo", "nueva", "nuevos", "nuevas",
    "historia", "familia", "temporada", "sinopsis", "película", "pelicula",
    "ficha", "edición", "edicion", "más", "mujer", "hombre", "años",
    "serie", "misterio", "asesino", "venganza", "parejas", "prueba",
    "novela", "telenovela", "programa", "descubre", "programador",
    "simulación", "secreto", "hermanos", "ambiciosa", "llega", "viven",
    "ocultado", "durante", "policía", "policia", "cía", "cia", "y",
})

# Palabras españolas generales (incluyendo cognados románicos ausentes del inglés).
_ES_WORDS = _ES_STRICT_WORDS | frozenset({
    "la", "de", "que", "por", "porque", "sobre", "entre", "amor",
    "aventura", "mundo", "vida", "joven", "mas", "está", "o",
})

# Palabras funcionales inequívocamente inglesas (sin solapamientos ni préstamos habituales en español).
_EN_WORDS = frozenset({
    "the", "and", "of", "to", "in", "is", "that", "it", "for", "with", "as",
    "was", "were", "are", "be", "been", "being", "this", "these", "those",
    "from", "by", "at", "an", "or", "but", "not", "have", "had", "will",
    "would", "could", "should", "must", "their", "they", "them", "there",
    "where", "when", "who", "which", "what", "whose", "while", "after",
    "before", "during", "through", "about", "into", "over", "under",
    "between", "against", "his", "her", "hers", "its", "our", "your", "she",
    "him", "young", "life", "story", "world", "family", "friends", "man",
    "woman", "women", "men", "girl", "boy", "school", "town", "city",
    "house", "home", "team", "group", "finds", "discovers", "learns",
    "follows", "becomes", "begins", "tries", "lives", "years", "love",
    "death", "war", "secret", "mystery", "two", "three", "four", "five",
    "old", "first", "last", "only", "another", "each", "other", "more",
    "most", "some", "all", "many", "such", "than", "then", "now", "out",
    "away", "off", "just", "very", "also", "because", "however", "although",
    "until", "since", "murder", "police", "season", "movie", "based", "true",
    "takes", "struggles", "forced", "save", "he", "we", "you", "can", "set",
    "crime", "investigates", "uncovers", "returns", "escapes", "attempts",
    "confronts", "recounts", "explores", "chronicles", "journey", "survival",
    "relationship", "daughter", "son", "mother", "father", "husband", "wife",
    "brother", "sister", "couple", "village", "island", "country", "battle",
    "power", "evil", "dark",
})

# Palabras inequívocamente portuguesas (distintas del español).
_PT_WORDS = frozenset({
    "não", "nao", "uma", "um", "uns", "umas", "pelo", "pela", "pelos",
    "pelas", "das", "num", "numa", "são", "sao", "estão", "estao", "você",
    "voce", "vocês", "voces", "eles", "elas", "seu", "sua", "seus", "suas",
    "isso", "isto", "aquilo", "muito", "muita", "muitos", "muitas", "mais",
    "também", "tambem", "ainda", "depois", "onde", "quem", "história",
    "família", "série", "filme", "jovem", "após", "apos", "através",
    "atraves", "até", "ate", "sem", "mesmo", "outro", "outra", "é", "ao",
    "aos", "às", "com", "em", "brasileira", "brasileiro", "irmãos", "irmaos",
    "apaixona", "sobrevivência", "casal",
})

# Palabras inequívocamente francesas / italianas / alemanas frecuentes en sinopsis.
_OTHER_ROMANCE_WORDS = frozenset({
    "dans", "avec", "pour", "qui", "sont", "cette", "elle", "ils", "leur",
    "après", "histoire", "jeune", "femme", "homme", "monde", "vie", "nous",
    "vous", "mais", "comme", "être", "avoir", "faire", "tout", "tous",
    "della", "dello", "degli", "delle", "nella", "nel", "alla", "gli",
    "che", "storia", "dopo", "anche", "perché", "più", "donna", "uomo",
    "der", "die", "und", "ein", "eine", "einer", "mit", "für", "von",
    "auf", "ist", "sind", "wird", "sich", "nach", "über", "leben",
})

_NON_LATIN_RE = re.compile(
    r"[\u0400-\u04FF\u0600-\u06FF\u0590-\u05FF\u0370-\u03FF"
    r"\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF\u0E00-\u0E7F\u0900-\u097F]"
)
_FOREIGN_DIACRITIC_WORD_RE = re.compile(r"\w*[ãõçêâôàèìòùäöüßğşıİœæ]\w*", re.IGNORECASE)
_EN_CONTRACTION_RE = re.compile(r"\b\w+(?:'s|'t|'re|'ve|'ll|'d|'m)\b", re.IGNORECASE)


def translate_genre(name: str) -> str:
    if not isinstance(name, str):
        return str(name or "")
    cleaned = name.strip()
    if not cleaned:
        return ""
    return GENRE_TRANSLATIONS.get(cleaned.casefold(), cleaned)


def translate_genres(genres) -> list[str]:
    if not genres:
        return []
    result = []
    for genre in genres:
        translated = translate_genre(genre)
        if translated and translated not in result:
            result.append(translated)
    return result


def normalize_season_name(name: str) -> str:
    if not isinstance(name, str):
        return ""
    cleaned = " ".join(name.split())
    if not cleaned:
        return ""
    match = re.fullmatch(r"(?:Season|Series)\s+(\d+)", cleaned, re.I)
    if match:
        return f"Temporada {match.group(1)}"
    match = re.fullmatch(r"Part\s+(\d+)", cleaned, re.I)
    if match:
        return f"Parte {match.group(1)}"
    low = cleaned.casefold()
    if low == "specials":
        return "Especiales"
    if low in ("miniseries", "limited series", "mini-series"):
        return "Miniserie"
    return cleaned


def _lang_scores(text: str) -> dict[str, int]:
    words = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑãõçêâôàèìòùäöüßğşıİœæ]+", text.lower())
    es = sum(1 for w in words if w in _ES_WORDS)
    es_strict = sum(1 for w in words if w in _ES_STRICT_WORDS)
    en = sum(1 for w in words if w in _EN_WORDS) + len(_EN_CONTRACTION_RE.findall(text))
    pt = sum(1 for w in words if w in _PT_WORDS)
    other = sum(1 for w in words if w in _OTHER_ROMANCE_WORDS)
    # Puntuar levemente diacriticos exclusivos del español (ñ, ¡, ¿, áéíóúü) si no hay señales portuguesas.
    if any(ch in text for ch in "ñÑ¡¿"):
        es += 2
        es_strict += 2
    elif any(ch in text for ch in "áéíóúüÁÉÍÓÚÜ") and pt == 0 and not _FOREIGN_DIACRITIC_WORD_RE.search(text):
        es += 1
        es_strict += 1
    foreign_diacritics = len(_FOREIGN_DIACRITIC_WORD_RE.findall(text))
    return {
        "total": len(words),
        "es": es,
        "es_strict": es_strict,
        "en": en,
        "pt": pt,
        "other": other,
        "foreign_diacritics": foreign_diacritics,
        "non_latin": len(_NON_LATIN_RE.findall(text)),
    }


def needs_translation(text: str, *, source_lang: str | None = None) -> bool:
    """Indica si el texto necesita traducirse al español."""
    if not isinstance(text, str):
        return False
    cleaned = text.strip()
    if not cleaned or cleaned.casefold() in ("n/a", "n/d", "none"):
        return False

    scores = _lang_scores(cleaned)
    if scores["non_latin"] >= 3:
        return True

    lang = source_lang.split("-")[0].lower() if isinstance(source_lang, str) and source_lang else None

    if lang == "es":
        # Detectar textos en inglés o portugués mal etiquetados en campos es-ES/es-MX.
        if scores["en"] >= 2 and (scores["en"] > scores["es"] * 2 or scores["es"] <= 1):
            return True
        if scores["pt"] >= 2 and (scores["pt"] > scores["es_strict"] * 2 or scores["es_strict"] <= 1):
            return True
        if scores["foreign_diacritics"] >= 3 and scores["es_strict"] <= 1:
            return True
        return False

    if lang == "en":
        # Si ya viene claramente en español (ej. mocks en español), no traducir.
        if scores["es"] >= 1 and scores["en"] == 0 and scores["pt"] == 0 and scores["foreign_diacritics"] == 0:
            return False
        return scores["total"] >= 1

    if lang is not None:
        # Otro idioma declarado explícitamente (pt, fr, tr, de, ja, ko, etc.).
        if scores["es_strict"] >= 2 and scores["en"] == 0 and scores["pt"] == 0 and scores["foreign_diacritics"] == 0:
            return False
        return scores["total"] >= 1 or scores["foreign_diacritics"] >= 1

    # Idioma desconocido: exigir señales positivas de otro idioma y evitar falsos positivos con nombres propios.
    if scores["en"] >= 2 and scores["en"] > scores["es"]:
        return True
    if scores["pt"] >= 2 and scores["pt"] > scores["es_strict"]:
        return True
    if scores["other"] >= 2 and scores["other"] > scores["es_strict"]:
        return True
    if scores["foreign_diacritics"] >= 2 and scores["foreign_diacritics"] > scores["es_strict"]:
        return True
    if scores["es"] == 0 and scores["total"] >= 3 and (
        scores["en"] >= 1 or scores["pt"] >= 1 or scores["other"] >= 1 or scores["foreign_diacritics"] >= 1
    ):
        return True
    return False


def _split_chunks(text: str, max_len: int = 900) -> list[str]:
    text = " ".join(text.split())
    if len(text) <= max_len:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_len:
            if current:
                chunks.append(current)
                current = ""
            words = sentence.split(" ")
            part = ""
            for word in words:
                candidate = f"{part} {word}".strip() if part else word
                if len(candidate) <= max_len:
                    part = candidate
                else:
                    if part:
                        chunks.append(part)
                    part = word[:max_len]
            if part:
                chunks.append(part)
            continue
        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) <= max_len:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks or [text[:max_len]]


# Escrituras no latinas -> código de idioma, para que el respaldo de MyMemory
# reciba el par correcto (p. ej. chino|es) en vez de asumir inglés.
_SCRIPT_SOURCE_LANGS = (
    (re.compile(r"[\u3040-\u30FF]"), "ja"),  # kana: japonés (antes que hanzi: mezcla ambos)
    (re.compile(r"[\u4E00-\u9FFF]"), "zh"),  # hanzi: chino
    (re.compile(r"[\uAC00-\uD7AF]"), "ko"),  # hangul: coreano
    (re.compile(r"[\u0400-\u04FF]"), "ru"),  # cirílico
    (re.compile(r"[\u0600-\u06FF]"), "ar"),  # árabe
    (re.compile(r"[\u0590-\u05FF]"), "he"),  # hebreo
    (re.compile(r"[\u0E00-\u0E7F]"), "th"),  # tailandés
    (re.compile(r"[\u0900-\u097F]"), "hi"),  # devanagari
    (re.compile(r"[\u0370-\u03FF]"), "el"),  # griego
)


def _guess_mymemory_source(text: str, source_lang: str | None) -> str:
    # La escritura manda sobre la etiqueta: un texto en hanzi etiquetado como
    # "en" no se puede traducir con el par en|es.
    for pattern, code in _SCRIPT_SOURCE_LANGS:
        if pattern.search(text):
            return "zh-CN" if code == "zh" else code
    if source_lang and source_lang != "auto":
        code = source_lang.split("-")[0].lower()
        if code and code != "es":
            return _BACKEND_SOURCE_CODES.get(code, code)
    scores = _lang_scores(text)
    if scores["pt"] > scores["en"] and scores["pt"] > 0:
        return "pt"
    return "en"


# Los endpoints gratuitos de Google rechazan con frecuencia el User-Agent por
# defecto de httpx desde IPs de centros de datos (Render, Hugging Face...).
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.5",
}
_REQUEST_TIMEOUT = 6
_TOTAL_BUDGET_SECONDS = 25.0
_COOLDOWN_SECONDS = 90.0


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _parse_google_single(data) -> str | None:
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        return None
    translated = "".join(
        segment[0]
        for segment in data[0]
        if isinstance(segment, list) and segment and isinstance(segment[0], str)
    ).strip()
    return translated or None


async def _google_single(client, host: str, text: str, src: str) -> str | None:
    parts: list[str] = []
    for chunk in _split_chunks(text, max_len=900):
        resp = await client.get(
            f"https://{host}/translate_a/single",
            params={"client": "gtx", "sl": src, "tl": "es", "dt": "t", "q": chunk},
            headers=_BROWSER_HEADERS,
            timeout=_REQUEST_TIMEOUT,
        )
        translated = _parse_google_single(resp.json())
        if not translated:
            return None
        parts.append(translated)
    return " ".join(parts).strip() or None


async def _google_translate(client, text: str, src: str) -> str | None:
    return await _google_single(client, "translate.googleapis.com", text, src)


async def _google_web_translate(client, text: str, src: str) -> str | None:
    # Mismo servicio en otro host: suele tener un límite de uso independiente.
    return await _google_single(client, "translate.google.com", text, src)


async def _google_dict_translate(client, text: str, src: str) -> str | None:
    # Endpoint de la extensión de Chrome; responde ["texto", ...] o [["texto", "zh-CN"]].
    parts: list[str] = []
    for chunk in _split_chunks(text, max_len=900):
        resp = await client.get(
            "https://clients5.google.com/translate_a/t",
            params={"client": "dict-chrome-ex", "sl": src, "tl": "es", "q": chunk},
            headers=_BROWSER_HEADERS,
            timeout=_REQUEST_TIMEOUT,
        )
        data = resp.json()
        first = data[0] if isinstance(data, list) and data else None
        if isinstance(first, list) and first:
            first = first[0]
        if not isinstance(first, str) or not first.strip():
            first = _parse_google_single(data)
        if not first:
            return None
        parts.append(first.strip())
    return " ".join(parts).strip() or None


async def _deepl_translate(client, text: str, src: str) -> str | None:
    key = _env("DEEPL_API_KEY")
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    resp = await client.post(
        f"https://{host}/v2/translate",
        headers={"Authorization": f"DeepL-Auth-Key {key}"},
        data={"text": text, "target_lang": "ES"},
        timeout=10,
    )
    items = (resp.json() or {}).get("translations") or []
    translated = items[0].get("text") if items and isinstance(items[0], dict) else None
    return translated.strip() if isinstance(translated, str) and translated.strip() else None


async def _google_cloud_translate(client, text: str, src: str) -> str | None:
    params = {"key": _env("GOOGLE_TRANSLATE_API_KEY")}
    payload = {"q": text, "target": "es", "format": "text"}
    if src and src != "auto":
        payload["source"] = src
    resp = await client.post(
        "https://translation.googleapis.com/language/translate/v2",
        params=params, data=payload, timeout=10,
    )
    items = ((resp.json() or {}).get("data") or {}).get("translations") or []
    translated = items[0].get("translatedText") if items and isinstance(items[0], dict) else None
    return translated.strip() if isinstance(translated, str) and translated.strip() else None


async def _libretranslate(client, text: str, src: str) -> str | None:
    payload = {"q": text, "source": "auto", "target": "es", "format": "text"}
    if _env("LIBRETRANSLATE_API_KEY"):
        payload["api_key"] = _env("LIBRETRANSLATE_API_KEY")
    resp = await client.post(
        _env("LIBRETRANSLATE_URL").rstrip("/") + "/translate",
        json=payload, timeout=10,
    )
    translated = (resp.json() or {}).get("translatedText")
    return translated.strip() if isinstance(translated, str) and translated.strip() else None


async def _mymemory_translate(client, text: str, src: str) -> str | None:
    pair_src = _guess_mymemory_source(text, src)
    parts: list[str] = []
    for chunk in _split_chunks(text, max_len=450):
        params = {"q": chunk, "langpair": f"{pair_src}|es"}
        # Con un correo, MyMemory sube el cupo gratuito de 5.000 a 50.000 caracteres/día.
        if _env("MYMEMORY_EMAIL"):
            params["de"] = _env("MYMEMORY_EMAIL")
        resp = await client.get(
            "https://api.mymemory.translated.net/get",
            params=params,
            timeout=_REQUEST_TIMEOUT,
        )
        data = resp.json()
        if not isinstance(data, dict) or str(data.get("responseStatus")) != "200":
            return None
        translated = (data.get("responseData") or {}).get("translatedText")
        if not isinstance(translated, str) or not translated.strip():
            return None
        upper = translated.upper()
        if "MYMEMORY WARNING" in upper or "QUERY LENGTH LIMIT" in upper:
            return None
        parts.append(translated.strip())
    return " ".join(parts).strip() or None


async def _lingva_translate(client, text: str, src: str) -> str | None:
    # Interfaz libre de Google Translate; varias instancias públicas.
    lingva_src = "auto" if src in ("", "auto") else src.split("-")[0]
    lingva_src = "zh" if lingva_src.startswith("zh") else lingva_src
    last_error = None
    for host in ("lingva.ml", "lingva.lunar.icu"):
        parts: list[str] = []
        try:
            for chunk in _split_chunks(text, max_len=700):
                resp = await client.get(
                    f"https://{host}/api/v1/{lingva_src}/es/{quote(chunk, safe='')}",
                    headers=_BROWSER_HEADERS,
                    timeout=_REQUEST_TIMEOUT,
                )
                data = resp.json()
                translated = data.get("translation") if isinstance(data, dict) else None
                if not isinstance(translated, str) or not translated.strip():
                    raise ValueError("respuesta vacía")
                parts.append(translated.strip())
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
            continue
        if parts:
            return " ".join(parts).strip()
    if last_error is not None:
        raise last_error
    return None


# Códigos que los servicios gratuitos no siempre aceptan sin región.
_BACKEND_SOURCE_CODES = {"zh": "zh-CN", "iw": "he", "jw": "jv"}


def _backend_source(src: str) -> str:
    code = (src or "auto").strip() or "auto"
    return _BACKEND_SOURCE_CODES.get(code.lower(), code)


def _source_attempts(src: str) -> list[str]:
    """Idioma declarado primero y luego autodetección.

    TMDb a veces etiqueta mal el idioma de una traducción o usa un código que
    el servicio rechaza (p. ej. ``zh``); la autodetección cubre ambos casos.
    """
    first = _backend_source(src)
    return [first, "auto"] if first != "auto" else ["auto"]


def _backends():
    """Servicios en orden de fiabilidad. Los de pago/clave solo si están configurados."""
    backends = []
    if _env("DEEPL_API_KEY"):
        backends.append(("deepl", _deepl_translate))
    if _env("GOOGLE_TRANSLATE_API_KEY"):
        backends.append(("google_cloud", _google_cloud_translate))
    if _env("LIBRETRANSLATE_URL"):
        backends.append(("libretranslate", _libretranslate))
    backends += [
        ("google", _google_translate),
        ("google_web", _google_web_translate),
        ("google_dict", _google_dict_translate),
        ("mymemory", _mymemory_translate),
        ("lingva", _lingva_translate),
    ]
    return backends


# Servicio -> instante (monotonic) hasta el que se omite por bloqueo/límite.
_cooldown_until: dict[str, float] = {}


def _is_rate_limited(exc: Exception) -> bool:
    """Bloqueos persistentes: conviene pausar el servicio en vez de insistir."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (403, 429)
    if isinstance(exc, httpx.TimeoutException):
        return True
    # Google devuelve una página HTML de "tráfico inusual" en lugar de JSON.
    return isinstance(exc, ValueError)


def _describe_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, ValueError):
        return "respuesta no válida (posible bloqueo)"
    return type(exc).__name__


async def _call_backend(client, name, backend, text, src):
    """Devuelve (traducción | None, error | None)."""
    try:
        return await backend(client, text, src), None
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        if _is_rate_limited(exc):
            _cooldown_until[name] = monotonic() + _COOLDOWN_SECONDS
        return None, _describe_error(exc)


@TTLCache(ttl_seconds=3600, maxsize=512, cache_if=bool)
async def _translate_remote(text: str, src: str) -> str | None:
    original = " ".join(text.split()).casefold()
    fallback = None
    deadline = monotonic() + _TOTAL_BUDGET_SECONDS
    backends = _backends()
    now = monotonic()
    active = [b for b in backends if _cooldown_until.get(b[0], 0) <= now]
    if not active:
        # Todos en pausa: probar solo el que antes sale de ella, para no
        # bloquear cada ficha recorriendo servicios que acaban de fallar.
        active = [min(backends, key=lambda b: _cooldown_until.get(b[0], 0))]
    errors = []
    async with shared_client() as client:
        for name, backend in active:
            for attempt_src in _source_attempts(src):
                if monotonic() > deadline:
                    break
                translated, error = await _call_backend(client, name, backend, text, attempt_src)
                if error:
                    errors.append(f"{name}: {error}")
                    if name in _cooldown_until and _cooldown_until[name] > monotonic():
                        break  # bloqueado: no insistir con otra variante
                    continue
                if translated:
                    # Aceptar directamente solo resultados que ya parezcan
                    # español: algunos servicios devuelven el texto original
                    # cuando no reconocen el idioma de origen.
                    if not needs_translation(translated, source_lang="es"):
                        _cooldown_until.pop(name, None)
                        return translated
                    if fallback is None and " ".join(translated.split()).casefold() != original:
                        fallback = translated
    if errors:
        logger.warning("Traducción fallida en todos los servicios: %s", "; ".join(errors))
    # Una traducción real (distinta del original) aunque la heurística dude,
    # p. ej. por nombres propios en hangul o kanji, es mejor que el original.
    return fallback


async def ensure_spanish(text: str, *, source_lang: str | None = None, strict: bool = False) -> str:
    """Devuelve el texto en español, traduciéndolo solo si no está ya en español.

    Con ``strict=True`` devuelve ``""`` si no logra un resultado en español, en
    lugar del texto original en otro idioma.
    """
    if not isinstance(text, str):
        return ""
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    if not needs_translation(cleaned, source_lang=source_lang):
        return cleaned
    src = source_lang.split("-")[0].lower() if isinstance(source_lang, str) and source_lang else "auto"
    if src == "es":
        # Estaba etiquetado como español pero su contenido no lo es: autodetectar idioma real.
        src = "auto"
    translated = await _translate_remote(cleaned, src)
    if translated and (not strict or not needs_translation(translated, source_lang="es")):
        return translated
    if strict:
        logger.warning("No se pudo traducir al español; se descarta: %r", cleaned[:80])
        return ""
    logger.warning("No se pudo traducir al español; se mostrará el texto original: %r", cleaned[:80])
    return cleaned


DIAGNOSTIC_SAMPLES = (
    ("en", "A false accusation threatens a deputy manager's job."),
    ("zh", "一名男子多年來暗戀一名女子，卻始終隱瞞兩人的關聯。"),
)


async def translation_diagnostics() -> list[dict]:
    """Prueba cada servicio en vivo (sin caché) para el comando /diagnostico."""
    report = []
    async with shared_client() as client:
        for name, backend in _backends():
            for lang, sample in DIAGNOSTIC_SAMPLES:
                started = monotonic()
                translated, error = await _call_backend(client, name, backend, sample, _backend_source(lang))
                ok = bool(translated) and not needs_translation(translated, source_lang="es")
                report.append({
                    "backend": name,
                    "lang": lang,
                    "ok": ok,
                    "detail": error or (translated or "sin respuesta")[:60],
                    "ms": int((monotonic() - started) * 1000),
                })
    return report


def clear_translation_cache():
    _translate_remote.cache_clear()
    _cooldown_until.clear()
