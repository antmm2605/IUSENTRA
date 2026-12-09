from __future__ import annotations

import hashlib
import html as html_lib
import io
import json
import logging
import math
import mimetypes
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

import pdfplumber
import requests

from pct.firme_cades import (
    inner_signed_path as cades_inner_signed_path,
)
from pct.firme_cades import (
    inspect_signed_document_bytes,
)
from pct.firme_cades import (
    payload_mime_from_bytes as cades_payload_mime_from_bytes,
)
from pct.local_ai_runtime import OllamaRuntimeProvisioner
from pct import embeddinggemma2, local_embedding_index
from pct.runtime_resilience import get_runtime_circuit_breaker

logger = logging.getLogger("pct.local_ai")

_ENC_MAGIC = b"PCTENC\x01"
_RETRIEVAL_CACHE_TTL_SECONDS = 300
_SNAPSHOT_CACHE_TTL_SECONDS = 300
_RAG_MAX_CHUNK_CHARS = 3200
# Oltre questa quota di caratteri non decodificabili il testo non e' testo:
# e' un file binario letto come stringa. La soglia e' volutamente alta: un atto
# italiano con la codifica sbagliata perde tutte le vocali accentate e arriva
# intorno al 3-5%, mentre un PDF letto come stringa supera il 30%. Sotto questa
# soglia il documento resta indicizzabile, accenti rotti compresi.
_RAG_MAX_QUOTA_ILLEGGIBILI = 0.15
_RAG_MIN_ILLEGGIBILI = 5


class DocumentNeedsOcrError(ValueError):
    """Il PDF non contiene testo affidabile e richiede il motore OCR legale."""

    pass


def _bounded_text_parts(text: str, *, max_chars: int = _RAG_MAX_CHUNK_CHARS) -> list[str]:
    """Spezza senza scartare testo, preferendo confini leggibili."""

    value = str(text or "")
    if not value:
        return []
    if max_chars < 1:
        raise ValueError("max_chars deve essere positivo")
    parts: list[str] = []
    cursor = 0
    length = len(value)
    while cursor < length:
        end = min(cursor + max_chars, length)
        if end == length:
            parts.append(value[cursor:end])
            break
        boundary = max(
            value.rfind("\n\n", cursor + 1, end + 1),
            value.rfind("\n", cursor + 1, end + 1),
            value.rfind(". ", cursor + 1, end + 1),
            value.rfind("; ", cursor + 1, end + 1),
            value.rfind(" ", cursor + 1, end + 1),
        )
        if boundary <= cursor:
            boundary = end
        elif value[boundary:boundary + 2] in {"\n\n", ". ", "; "}:
            boundary += 2
        elif value[boundary:boundary + 1] in {"\n", " "}:
            boundary += 1
        boundary = min(boundary, end)
        parts.append(value[cursor:boundary])
        cursor = boundary
    return [part for part in parts if part]


def _embedding_validation_reason(text: Any) -> str | None:
    value = str(text or "")
    compact = value.strip()
    if not compact:
        return "Chunk vuoto: non può essere inviato al modello di embedding."
    if compact.startswith("PCTENC"):
        return "Chunk escluso: sembra contenuto cifrato PCTENC, non testo estratto."
    from pct.document_intelligence.pdf_quality import score_extracted_text_quality
    quality = score_extracted_text_quality(value)
    if quality.cid_placeholders >= 2:
        return "Chunk escluso: contiene segnaposto CID non risolti; recuperare il testo dal motore documentale."
    if len(value) > _RAG_MAX_CHUNK_CHARS:
        return f"Chunk escluso: {len(value)} caratteri oltre il limite di {_RAG_MAX_CHUNK_CHARS}."
    control_chars = sum(1 for char in value if ord(char) < 32 and char not in "\n\r\t")
    if control_chars:
        return "Chunk escluso: contiene byte di controllo incompatibili con il testo indicizzabile."
    illeggibili = compact.count("\ufffd")
    if illeggibili >= _RAG_MIN_ILLEGGIBILI and illeggibili / len(compact) > _RAG_MAX_QUOTA_ILLEGGIBILI:
        return (
            f"Chunk escluso: {illeggibili} caratteri non decodificabili su {len(compact)}, "
            "sembra contenuto binario letto come testo."
        )
    return None


_HEADING_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("intestazione", re.compile(r"^(TRIBUNALE|CORTE D'APPELLO|CORTE DI CASSAZIONE|GIUDICE DI PACE|TAR|CONSIGLIO DI STATO)\b", re.I)),
    ("parti", re.compile(r"^(RICORRENTE|RICORRENTI|ATTORE|ATTRICE|CONVENUTO|CONVENUTA|APPELLANTE|APPELLATO|OPPONENTE|OPPOSTO)\b", re.I)),
    ("fatto", re.compile(r"^(FATTO|IN FATTO|SVOLGIMENTO DEL PROCESSO|ESPOSIZIONE DEI FATTI)\b", re.I)),
    ("diritto", re.compile(r"^(DIRITTO|IN DIRITTO|MOTIVI IN DIRITTO|CONSIDERATO IN DIRITTO)\b", re.I)),
    ("motivazione", re.compile(r"^(MOTIVAZIONE|MOTIVI DELLA DECISIONE|RITENUTO IN FATTO E IN DIRITTO|OSSERVA|RILEVATO CHE|CONSIDERATO CHE)\b", re.I)),
    ("conclusioni", re.compile(r"^(CONCLUSIONI|PER QUESTI MOTIVI|P\.Q\.M\.|PQM|CHIEDE|SI CHIEDE)\b", re.I)),
    ("dispositivo", re.compile(r"^(DISPOSITIVO|P\.Q\.M\.|PQM)\b", re.I)),
    ("allegati", re.compile(r"^(ALLEGATI|DOCUMENTI ALLEGATI|ELENCO ALLEGATI)\b", re.I)),
]


def _now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _clean_spaces(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _normalize_api_base_url(value: str) -> str:
    raw = str(value or "http://127.0.0.1:11434/api/version").strip().rstrip("/")
    if raw.endswith("/api/version"):
        return raw[: -len("/version")]
    if raw.endswith("/version"):
        return raw[: -len("/version")]
    if raw.endswith("/api"):
        return raw
    return f"{raw}/api"


def _resolve_runtime_guardrail_int(
    env_name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw = os.getenv(env_name, "")
    try:
        value = int(float(str(raw).strip() or default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def strip_api_suffix(value: str) -> str:
    raw = str(value or "").strip().rstrip("/")
    if raw.endswith("/api/version"):
        return raw[: -len("/api/version")]
    if raw.endswith("/version"):
        return raw[: -len("/version")]
    return raw[:-4] if raw.endswith("/api") else raw


def get_ollama_circuit_breaker(base_url: str | None = None):
    normalized = _normalize_api_base_url(base_url or "http://127.0.0.1:11434/api/version")
    return get_runtime_circuit_breaker(
        f"ollama_runtime:{normalized}",
        component="Runtime AI locale",
        failure_threshold=_resolve_runtime_guardrail_int(
            "PCT_OLLAMA_CIRCUIT_FAILURE_THRESHOLD",
            2,
            minimum=1,
            maximum=10,
        ),
        recovery_timeout_seconds=_resolve_runtime_guardrail_int(
            "PCT_OLLAMA_CIRCUIT_TIMEOUT",
            60,
            minimum=5,
            maximum=600,
        ),
        open_message_template=(
            "Runtime AI locale temporaneamente sospeso dopo errori ripetuti. "
            "Verifica Ollama e riprova tra circa {remaining_seconds} secondi."
        ),
    )


def _truthy_env(*names: str) -> bool:
    for name in names:
        raw = str(os.getenv(name, "") or "").strip().lower()
        if raw:
            return raw in {"1", "true", "yes", "si", "on", "enabled"}
    return False


def _env_first(*names: str, default: str = "") -> str:
    for name in names:
        value = str(os.getenv(name, "") or "").strip()
        if value:
            return value
    return default


def _embedding_provider_code() -> str:
    if embeddinggemma2.configured():
        return embeddinggemma2.PROVIDER
    raw = _env_first("IUSENTRA_EMBEDDING_PROVIDER", "PCT_EMBEDDING_PROVIDER", default="local").lower()
    if raw in {"gemini", "google", "gemini_embedding_2", "gemini-embedding-2"}:
        return "gemini"
    return "ollama"


def _external_embeddings_allowed() -> bool:
    return _truthy_env("IUSENTRA_EXTERNAL_EMBEDDINGS_ALLOWED") or _truthy_env("LEX_EXTERNAL_ALLOWED")


def _gemini_embedding_model() -> str:
    return _env_first(
        "IUSENTRA_GEMINI_EMBEDDING_MODEL",
        "GEMINI_EMBEDDING_MODEL",
        default="gemini-embedding-001",
    )


def _gemini_api_key() -> str:
    return _env_first("IUSENTRA_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")


def _gemini_output_dimensions() -> int:
    raw = _env_first("IUSENTRA_GEMINI_EMBEDDING_DIMENSIONS", default="768")
    try:
        value = int(raw)
    except ValueError:
        value = 768
    return min(max(value, 128), 3072)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _compare_versions(left: str, right: str) -> int:
    def _parts(value: str) -> list[int]:
        cleaned = str(value or "").strip().lstrip("vV")
        return [int(chunk) for chunk in re.findall(r"\d+", cleaned)]

    left_parts = _parts(left)
    right_parts = _parts(right)
    max_len = max(len(left_parts), len(right_parts))
    for idx in range(max_len):
        left_value = left_parts[idx] if idx < len(left_parts) else 0
        right_value = right_parts[idx] if idx < len(right_parts) else 0
        if left_value > right_value:
            return 1
        if left_value < right_value:
            return -1
    return 0


def _estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(str(text or "")) / 4))


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _extract_text_tokens(text: str) -> list[str]:
    seen: set[str] = set()
    tokens: list[str] = []
    for token in re.findall(r"[0-9A-Za-zÀ-ÖØ-öø-ÿ]{2,}", str(text or "").lower()):
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tokens


def _unique_strings(items: Iterable[Any]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = _clean_spaces(item)
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique


def _read_json_file(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback


def _doc_key() -> bytes | None:
    raw = os.getenv("PCT_DOC_KEY", "")
    if not raw:
        return None
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _decrypt_document_bytes(data: bytes) -> bytes:
    if not data.startswith(_ENC_MAGIC):
        return data
    key = _doc_key()
    if not key:
        raise ValueError("Documento cifrato ma PCT_DOC_KEY non configurata.")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    payload = data[len(_ENC_MAGIC):]
    nonce = payload[:12]
    ciphertext = payload[12:]
    return AESGCM(key).decrypt(nonce, ciphertext, None)


def _normalize_text(text: str) -> str:
    return (
        str(text or "")
        .replace("\u00a0", " ")
        .replace("\r", "")
        .replace("\t", " ")
        .replace("\x00", " ")
    )


def _strip_html(raw: str) -> str:
    text = re.sub(r"<script\b[^>]*>[\s\S]*?</script\b[^>]*>", " ", str(raw or ""), flags=re.I)
    text = re.sub(r"<style\b[^>]*>[\s\S]*?</style\b[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return _clean_spaces(text.replace(" .", "."))


def _detect_language(text: str) -> str | None:
    sample = str(text or "").lower()[:3000]
    hits = [
        "tribunale",
        "ricorrente",
        "convenuto",
        "sentenza",
        "decreto",
        "diritto",
        "fatto",
        "conclusioni",
        "udienza",
        "procura",
    ]
    return "it" if sum(1 for token in hits if token in sample) >= 3 else None


def _extract_signed_payload(data: bytes) -> bytes | None:
    from pct.firme_cades import extract_signed_payload

    return extract_signed_payload(data)


def _payload_mime_from_bytes(data: bytes) -> str:
    return cades_payload_mime_from_bytes(data)


def _inner_signed_path(file_path: Path) -> Path:
    return cades_inner_signed_path(file_path)


def _is_supported_mime(mime_type: str) -> bool:
    return mime_type in {
        "text/plain",
        "text/markdown",
        "text/html",
        "application/xhtml+xml",
        "application/xml",
        "text/xml",
        "application/json",
        "application/pdf",
        "application/pkcs7-mime",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }


def _docx_text_from_bytes(data: bytes) -> str:
    namespaces = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    }
    chunks: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(
            [
                name
                for name in archive.namelist()
                if name == "word/document.xml"
                or name.startswith("word/header")
                or name.startswith("word/footer")
                or name.startswith("word/footnotes")
                or name.startswith("word/endnotes")
            ]
        )
        for name in names:
            try:
                root = ET.fromstring(archive.read(name))
            except Exception:
                continue
            paragraphs: list[str] = []
            for paragraph in root.findall(".//w:p", namespaces):
                texts = [node.text or "" for node in paragraph.findall(".//w:t", namespaces)]
                line = _clean_spaces("".join(texts))
                if line:
                    paragraphs.append(line)
            if paragraphs:
                chunks.append("\n\n".join(paragraphs))
    return "\n\n".join(chunks).strip()


def _paragraphs(text: str) -> list[str]:
    return [
        chunk.strip()
        for chunk in re.split(r"\n{2,}", _normalize_text(text))
        if chunk and chunk.strip()
    ]


def _looks_like_heading(text: str) -> tuple[str, str | None]:
    raw = _clean_spaces(text)
    if not raw:
        return "corpo", None
    for section_type, regex in _HEADING_PATTERNS:
        if regex.search(raw):
            return section_type, raw
    if len(raw) <= 90 and raw.upper() == raw and re.search(r"[A-ZÀ-ÖØ-Þ]", raw):
        return "sezione", raw
    return "corpo", None


@dataclass
class LocalAiSettings:
    enabled: bool = True
    base_url: str = "http://127.0.0.1:11434/api"
    auto_bootstrap: bool = True
    chat_model: str = ""
    embed_model: str = ""
    keep_alive: str = "10m"
    auto_index_documents: bool = True


def _gateway_embedding_locale() -> str:
    raw = os.getenv("PCT_LOCAL_AI_EMBED_BASE_URL", "").strip()
    if not raw:
        return ""
    url = urlsplit(raw)
    if (
        url.scheme != "http"
        or url.hostname not in {"host.docker.internal", "172.17.0.1", "127.0.0.1", "localhost"}
        or url.port != 11435
        or url.username or url.password or url.query or url.fragment
        or url.path.rstrip("/") not in {"", "/api"}
    ):
        raise ValueError("Il gateway embedding deve essere il servizio locale isolato.")
    return _normalize_api_base_url(raw)


# Il gateway embedding accetta solo questo valore (deploy/private-lex/embedding_docker_gateway.py).
EMBED_KEEP_ALIVE = "24h"


def _registra_rifiuto(response: Any, path: str) -> None:
    """Le risposte 400 di ollama si registrano con il motivo (verifica del 19/11/2026: nel log non c'era)."""
    if getattr(response, "status_code", 0) != 400:
        return
    try:
        corpo = response.json()
        motivo = str(corpo.get("motivo") or corpo.get("error") or "")
    except Exception:
        motivo = str(getattr(response, "text", "") or "")
    logger.warning("[local_ai] Richiesta %s rifiutata dal modello locale (400): %s", path, motivo[:200] or "motivo non indicato")


def ai_locale_non_disponibile(exc: BaseException) -> bool:
    """Vero se l'errore dice che il servizio locale non risponde (spento, occupato o lento), non che i dati sono sbagliati."""
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError):
        stato = getattr(getattr(exc, "response", None), "status_code", 0)
        return stato in {502, 503, 504}
    from pct.runtime_resilience import CircuitBreakerOpenError

    return isinstance(exc, CircuitBreakerOpenError)


class OllamaHttpClient:
    def __init__(self, base_url: str, timeout: float = 30.0, *, solo_locale: bool = False) -> None:
        self.base_url = _normalize_api_base_url(base_url)
        self.timeout = timeout
        self.solo_locale = solo_locale

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        timeout: float | None = None,
        use_circuit_breaker: bool = True,
    ) -> dict[str, Any]:
        def _perform_request() -> dict[str, Any]:
            if self.solo_locale:
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.request(
                        method, f"{self.base_url}{path}", json=payload,
                        timeout=min(timeout or self.timeout, 45), allow_redirects=False,
                    )
                _registra_rifiuto(response, path)
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("Il gateway locale non può reindirizzare la richiesta.")
                return response.json()
            response = requests.request(
                method=method,
                url=f"{self.base_url}{path}",
                json=payload,
                timeout=timeout or self.timeout,
            )
            _registra_rifiuto(response, path)
            response.raise_for_status()
            return response.json()

        if not use_circuit_breaker:
            return _perform_request()
        return get_ollama_circuit_breaker(self.base_url).call(_perform_request)

    def get_version(self, timeout: float = 5.0, use_circuit_breaker: bool = True) -> str | None:
        try:
            return (
                str(
                    self._request(
                        "GET",
                        "/version",
                        timeout=timeout,
                        use_circuit_breaker=use_circuit_breaker,
                    ).get("version")
                    or ""
                ).strip()
                or None
            )
        except Exception:
            return None

    def list_models(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/tags", timeout=10).get("models") or [])

    def list_running_models(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/ps", timeout=10).get("models") or [])

    def pull_model(self, model_name: str) -> dict[str, Any]:
        return self._request("POST", "/pull", payload={"model": model_name, "stream": False}, timeout=900)

    def warmup_model(self, model_name: str, keep_alive: str = "10m") -> dict[str, Any]:
        return self._request(
            "POST",
            "/generate",
            payload={"model": model_name, "prompt": "ok", "stream": False, "keep_alive": keep_alive,
                     "options": _opzioni_con_contesto(None)},
            timeout=240,
        )

    def embed_texts(self, model_name: str, inputs: list[str]) -> dict[str, Any]:
        # keep_alive lungo: il modello degli embedding resta caricato e non si alterna ai modelli di chat.
        data = self._request(
            "POST",
            "/embed",
            payload={"model": model_name, "input": inputs, "truncate": False, "keep_alive": EMBED_KEEP_ALIVE},
            timeout=240,
        )
        embeddings = data.get("embeddings") or []
        if not embeddings:
            raise ValueError(f"Embedding vuoto per modello {model_name}")
        return {
            "embeddings": embeddings,
            "total_duration": data.get("total_duration"),
            "load_duration": data.get("load_duration"),
            "prompt_eval_count": data.get("prompt_eval_count"),
            "eval_count": data.get("eval_count"),
        }

    def generate(self, model_name: str, prompt: str, keep_alive: str = "10m") -> dict[str, Any]:
        return self.generate_completion(model_name, prompt, keep_alive=keep_alive)

    def generate_completion(
        self,
        model_name: str,
        prompt: str,
        *,
        keep_alive: str = "10m",
        response_format: str | dict[str, Any] | None = None,
        timeout: float = 300,
        options: dict[str, Any] | None = None,
        think: bool | None = None,
    ) -> dict[str, Any]:
        """`response_format` e' "json" oppure uno schema JSON (risposta vincolata)."""
        payload: dict[str, Any] = {
            "model": model_name,
            "prompt": prompt,
            "stream": False,
            "keep_alive": keep_alive,
        }
        if response_format:
            payload["format"] = response_format
        payload["options"] = _opzioni_con_contesto(options)
        if think is not None:
            payload["think"] = bool(think)
        return self._request(
            "POST",
            "/generate",
            payload=payload,
            timeout=timeout,
        )

    def chat(
        self,
        model_name: str,
        *,
        messages: list[dict[str, Any]],
        keep_alive: str = "10m",
        options: dict[str, Any] | None = None,
        timeout: float = 300,
        think: bool | None = None,
    ) -> dict[str, Any]:
        """`think` e' il campo top-level dell'API /api/chat: False spegne il ragionamento."""
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "stream": False,
            "keep_alive": keep_alive,
        }
        payload["options"] = _opzioni_con_contesto(options)
        if think is not None:
            payload["think"] = bool(think)
        return self._request("POST", "/chat", payload=payload, timeout=timeout)


def _opzioni_con_contesto(options: dict[str, Any] | None) -> dict[str, Any]:
    """Le opzioni di generazione con il contesto di Lex (LEX_NUM_CTX) se il chiamante non lo indica.

    Ollama ricarica il modello quando cambia ``num_ctx``: il riscaldamento del widget senza contesto caricava il 9B a
    4096 token e la prima bozza (16384) lo ricaricava, poi la chat successiva di nuovo (misura del 09/12/2026 sull'8080).
    Un solo contesto per chat, riscaldamento e stesura: nessun ricaricamento fra una domanda e una bozza."""
    from lex.settings import lex_generation_settings

    opzioni = dict(options or {})
    opzioni.setdefault("num_ctx", lex_generation_settings().num_ctx)
    return opzioni


def _think_non_supportato(exc: Exception) -> bool:
    """Ollama risponde 400 citando «think» se il modello non supporta il campo."""

    response = getattr(exc, "response", None)
    if response is None or getattr(response, "status_code", None) != 400:
        return False
    try:
        return "think" in str(response.text or "").lower()
    except Exception:
        return False


_SEGNAPOSTO_ESTRATTI = "<<ESTRATTI_DEL_FASCICOLO>>"
_LIVELLI_SINTESI = 3


def _prompt_lettura_parte(domanda: str, parte: str, numero: int, totale: int) -> str:
    return "\n".join([
        "Sei l'assistente locale di IUSENTRA. Leggi questa parte degli estratti del fascicolo.",
        f"Parte {numero} di {totale}. Domanda dell'avvocato: {domanda.strip()}",
        "Riporta solo i fatti, le date, gli importi e i passaggi utili a rispondere, ciascuno con la sua "
        "citazione [Fonte n]. Non inventare nulla; se la parte non contiene nulla di utile scrivi «Nulla di pertinente».",
        "",
        parte,
    ])


def _prompt_entro_il_contesto(client: Any, model_name: str, prepared: dict[str, Any], *, keep_alive: str) -> tuple[str, dict[str, Any]]:
    """Il prompt finale entro il contesto del modello, leggendo a parti gli estratti che non ci stanno.

    Senza questo passaggio Ollama tagliava in silenzio gli estratti oltre il contesto.
    """
    from pct.lettura_a_parti import budget_caratteri, gruppi_entro_budget, leggi_a_parti

    prompt = str(prepared.get("prompt") or "")
    template = str(prepared.get("prompt_template") or "")
    blocchi = [str(blocco) for blocco in list(prepared.get("prompt_blocks") or []) if str(blocco)]
    budget = budget_caratteri()
    if len(prompt) <= budget or _SEGNAPOSTO_ESTRATTI not in template or not blocchi:
        return prompt, {}
    domanda = str(prepared.get("question") or "")
    spazio_finale = max(budget - len(template), 1200)
    spazio_parte = max(budget - len(_prompt_lettura_parte(domanda, "", 1, 1)) - 200, 1200)

    def leggi(parte: str, numero: int, totale: int) -> str:
        risposta = _genera_risposta_completa(client, model_name, _prompt_lettura_parte(domanda, parte, numero, totale),
                                             keep_alive=keep_alive)
        return str(risposta.get("response") or "")

    esito = leggi_a_parti(gruppi_entro_budget(blocchi, budget=spazio_parte), leggi)
    totali, mancanti = esito.totali, list(esito.mancanti)
    note = esito.risultati
    for _livello in range(_LIVELLI_SINTESI):
        if len("\n\n".join(note)) <= spazio_finale or len(note) <= 1:
            break
        sintesi = leggi_a_parti(gruppi_entro_budget(note, budget=spazio_parte), leggi)
        note = sintesi.risultati or note
    nota = esito.nota() if mancanti or totali > 1 else ""
    incluse: list[str] = []
    for voce in note:
        if len("\n\n".join([*incluse, voce])) > spazio_finale and incluse:
            # Mai un taglio silenzioso: si dichiara quali note restano fuori dalla risposta finale.
            nota = f"{nota} Note non entrate nella sintesi finale: {len(note) - len(incluse)} di {len(note)}.".strip()
            break
        incluse.append(voce)
    estratti = "\n\n".join(incluse) if incluse else "Nessun estratto letto."
    return template.replace(_SEGNAPOSTO_ESTRATTI, estratti), {"parti": totali, "mancanti": mancanti, "nota": nota}


def _genera_risposta_completa(client: Any, model_name: str, prompt: str, *, keep_alive: str) -> dict[str, Any]:
    """/api/generate con lo stesso contesto di Lex (num_ctx) e senza ragionamento (think=False).

    Senza ``num_ctx`` Ollama usa il contesto predefinito del modello (2048/4096 token) e tronca in
    silenzio il prompt lungo di «Chiedi al fascicolo» e della regia operativa; senza ``think=False``
    i modelli con ragionamento consumano tempo e token prima di rispondere. Se il modello rifiuta
    il campo ``think`` si ripete una volta senza; i client minimi senza ``generate_completion``
    (test, ponti locali) usano ``generate``.
    """

    if not hasattr(client, "generate_completion"):
        return client.generate(model_name, prompt, keep_alive=keep_alive)
    from lex.settings import lex_generation_settings

    options = {"num_ctx": lex_generation_settings().num_ctx}
    try:
        return client.generate_completion(model_name, prompt, keep_alive=keep_alive, options=options, think=False)
    except requests.HTTPError as exc:
        if not _think_non_supportato(exc):
            raise
        return client.generate_completion(model_name, prompt, keep_alive=keep_alive, options=options)


class GeminiEmbeddingHttpClient:
    """Minimal REST client for the Gemini Embedding family."""

    def __init__(
        self,
        *,
        api_key: str,
        api_base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout: float = 90.0,
        output_dimensionality: int = 768,
    ) -> None:
        self.api_key = str(api_key or "").strip()
        self.api_base_url = str(api_base_url or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
        self.timeout = timeout
        self.output_dimensionality = min(max(int(output_dimensionality or 768), 128), 3072)

    @staticmethod
    def _clean_model(model_name: str) -> str:
        raw = str(model_name or "gemini-embedding-001").strip()
        return raw[len("models/") :] if raw.startswith("models/") else raw

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise RuntimeError("Chiave Gemini Embedding 2 non configurata")
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

    @staticmethod
    def _parse_vector(item: Any) -> list[float]:
        payload = dict(item or {})
        values = payload.get("values")
        if values is None and isinstance(payload.get("embedding"), dict):
            values = payload["embedding"].get("values")
        return [float(value) for value in list(values or [])]

    def embed_texts(self, model_name: str, inputs: list[str]) -> dict[str, Any]:
        model = self._clean_model(model_name)
        texts = [str(item or "") for item in inputs]
        if not texts:
            return {"embeddings": []}
        requests_payload = []
        for text in texts:
            requests_payload.append(
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": text}]},
                    "outputDimensionality": self.output_dimensionality,
                }
            )
        started = time.monotonic()
        response = requests.post(
            f"{self.api_base_url}/models/{model}:batchEmbedContents",
            headers=self._headers(),
            json={"requests": requests_payload},
            timeout=self.timeout,
        )
        response.raise_for_status()
        data = response.json()
        embeddings = [self._parse_vector(item) for item in list(data.get("embeddings") or [])]
        if len(embeddings) != len(texts) or any(not vector for vector in embeddings):
            raise ValueError("Risposta Gemini Embedding 2 non coerente con i chunk richiesti")
        return {
            "embeddings": embeddings,
            "total_duration": int((time.monotonic() - started) * 1000),
            "load_duration": None,
            "prompt_eval_count": sum(_estimate_tokens(text) for text in texts),
            "eval_count": None,
        }


class LocalAIService:
    def __init__(
        self,
        *,
        db_path: str,
        policy_path: str,
        config_path: str,
        app_root: str,
        models_path: str,
    ) -> None:
        self.db_path = Path(db_path)
        self.policy_path = Path(policy_path)
        self.config_path = Path(config_path)
        self.app_root = Path(app_root)
        self.models_path = Path(models_path)
        self.schema_path = self.app_root / "pct" / "sql" / "20260413_local_ai.sql"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.models_path.mkdir(parents=True, exist_ok=True)
        self._cache_lock = Lock()
        self._retrieval_cache: dict[tuple[str, str, str, int, str, str], dict[str, Any]] = {}
        self._snapshot_cache: dict[str, dict[str, Any]] = {}
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError as exc:
            logger.warning(
                "SQLite WAL non disponibile per %s, fallback a DELETE: %s",
                self.db_path,
                exc,
            )
            conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _ensure_schema(self) -> None:
        sql = self.schema_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(sql)
            conn.executescript(
                """
                -- rag_chunks_fts è FTS5 normale: il comando speciale 'delete'
                -- (riservato alle tabelle external-content) qui solleva
                -- "SQL logic error" e bloccava la re-indicizzazione dei
                -- documenti modificati. I trigger vengono ricreati con la
                -- DELETE esplicita anche sui database già esistenti.
                DROP TRIGGER IF EXISTS rag_chunks_ad;
                CREATE TRIGGER rag_chunks_ad AFTER DELETE ON rag_chunks BEGIN
                    DELETE FROM rag_chunks_fts WHERE rowid = old.rowid;
                END;
                DROP TRIGGER IF EXISTS rag_chunks_au;
                CREATE TRIGGER rag_chunks_au
                AFTER UPDATE OF id, document_id, practice_id, text ON rag_chunks BEGIN
                    DELETE FROM rag_chunks_fts WHERE rowid = old.rowid;
                    INSERT INTO rag_chunks_fts(rowid, id, document_id, practice_id, text)
                    VALUES (new.rowid, new.id, new.document_id, new.practice_id, new.text);
                END;
                """
            )
            doc_columns = {row["name"] for row in conn.execute("PRAGMA table_info(rag_documents)").fetchall()}
            if "practice_id" not in doc_columns:
                conn.execute("ALTER TABLE rag_documents ADD COLUMN practice_id TEXT")
            # Impronta del file su disco per il fast-path incrementale: se size e
            # mtime non cambiano, il documento viene saltato senza rileggerlo.
            if "source_file_size" not in doc_columns:
                conn.execute("ALTER TABLE rag_documents ADD COLUMN source_file_size INTEGER")
            if "source_file_mtime_ns" not in doc_columns:
                conn.execute("ALTER TABLE rag_documents ADD COLUMN source_file_mtime_ns INTEGER")
            chunk_columns = {row["name"] for row in conn.execute("PRAGMA table_info(rag_chunks)").fetchall()}
            if "embedding_json" not in chunk_columns:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN embedding_json TEXT")
            if "embedding_dimensions" not in chunk_columns:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN embedding_dimensions INTEGER")
            if "embedding_provider" not in chunk_columns:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN embedding_provider TEXT")
            if "embedding_model" not in chunk_columns:
                conn.execute("ALTER TABLE rag_chunks ADD COLUMN embedding_model TEXT")
            conn.commit()
            local_embedding_index.ensure_schema(conn)

    def _cache_get(
        self,
        store: dict[Any, dict[str, Any]],
        key: Any,
        *,
        ttl_seconds: int,
    ) -> Any | None:
        now = time.time()
        with self._cache_lock:
            payload = store.get(key)
            if not payload:
                return None
            if now - float(payload.get("stored_at") or 0) > ttl_seconds:
                store.pop(key, None)
                return None
            return deepcopy(payload.get("value"))

    def _cache_set(self, store: dict[Any, dict[str, Any]], key: Any, value: Any) -> Any:
        cached = deepcopy(value)
        with self._cache_lock:
            store[key] = {
                "stored_at": time.time(),
                "value": cached,
            }
        return deepcopy(cached)

    def _invalidate_runtime_caches(self, *, practice_id: str | None = None) -> None:
        practice_key = str(practice_id or "").strip()
        with self._cache_lock:
            self._retrieval_cache.clear()
            if not practice_key:
                self._snapshot_cache.clear()
                return
            to_remove = [
                key
                for key in self._snapshot_cache
                if key.startswith(f"{practice_key}:")
            ]
            for key in to_remove:
                self._snapshot_cache.pop(key, None)

    def _load_policy(self) -> dict[str, Any]:
        return _read_json_file(
            self.policy_path,
            {
                "ollama": {
                    "baseUrl": "http://127.0.0.1:11434/api",
                    "minVersionForEmbeddingGemma": "0.11.10",
                    "startupTimeoutMs": 45000,
                    "healthPollIntervalMs": 1500,
                    "defaultWarmupKeepAlive": "10m",
                },
                "profiles": {
                    "weak": {
                        "minRamGb": 0,
                        "maxRamGb": 7.99,
                        "minDiskFreeGb": 12,
                        "chatModel": "qwen2.5:0.5b",
                        "embedModel": "embeddinggemma:300m",
                        "disableRagByDefault": False,
                    },
                    "medium": {
                        "minRamGb": 8,
                        "maxRamGb": 15.99,
                        "minDiskFreeGb": 20,
                        "chatModel": "gemma3:1b",
                        "embedModel": "embeddinggemma:300m",
                        "disableRagByDefault": False,
                    },
                    "strong": {
                        "minRamGb": 16,
                        "maxRamGb": 999,
                        "minDiskFreeGb": 40,
                        "chatModel": "gemma3:4b",
                        "embedModel": "embeddinggemma:300m",
                        "disableRagByDefault": False,
                    },
                },
            },
        )

    def _load_settings(self) -> LocalAiSettings:
        from pct.config_studio import GestioneConfigStudio

        settings = LocalAiSettings()
        try:
            cfg = GestioneConfigStudio(config_path=str(self.config_path)).config
            ai = getattr(cfg, "ai", None)
            if ai:
                settings = LocalAiSettings(
                    enabled=bool(getattr(ai, "enabled", True)),
                    base_url=_normalize_api_base_url(getattr(ai, "base_url", "") or "http://127.0.0.1:11434/api"),
                    auto_bootstrap=bool(getattr(ai, "auto_bootstrap", True)),
                    chat_model=str(getattr(ai, "chat_model", "") or "").strip(),
                    embed_model=str(getattr(ai, "embed_model", "") or "").strip(),
                    keep_alive=str(getattr(ai, "keep_alive", "10m") or "10m").strip(),
                    auto_index_documents=bool(getattr(ai, "auto_index_documents", True)),
                )
        except Exception:
            pass
        env_map = {
            "enabled": "PCT_LOCAL_AI_ENABLED",
            "base_url": "PCT_LOCAL_AI_BASE_URL",
            "auto_bootstrap": "PCT_LOCAL_AI_AUTO_BOOTSTRAP",
            "chat_model": "PCT_LOCAL_AI_CHAT_MODEL",
            "embed_model": "PCT_LOCAL_AI_EMBED_MODEL",
            "keep_alive": "PCT_LOCAL_AI_KEEP_ALIVE",
            "auto_index_documents": "PCT_LOCAL_AI_AUTO_INDEX_DOCUMENTS",
        }
        if env_map["enabled"] in os.environ:
            settings.enabled = os.getenv(env_map["enabled"], "1").lower() not in {"0", "false", "no"}
        if env_map["base_url"] in os.environ:
            settings.base_url = _normalize_api_base_url(os.getenv(env_map["base_url"], "") or settings.base_url)
        if env_map["auto_bootstrap"] in os.environ:
            settings.auto_bootstrap = os.getenv(env_map["auto_bootstrap"], "1").lower() not in {"0", "false", "no"}
        if env_map["chat_model"] in os.environ:
            settings.chat_model = str(os.getenv(env_map["chat_model"], "") or "").strip()
        if env_map["embed_model"] in os.environ:
            settings.embed_model = str(os.getenv(env_map["embed_model"], "") or "").strip()
        if env_map["keep_alive"] in os.environ:
            settings.keep_alive = str(os.getenv(env_map["keep_alive"], "10m") or "10m").strip()
        if env_map["auto_index_documents"] in os.environ:
            settings.auto_index_documents = os.getenv(env_map["auto_index_documents"], "1").lower() not in {
                "0",
                "false",
                "no",
            }
        return settings

    def _ollama_client(self, settings: LocalAiSettings | None = None) -> OllamaHttpClient:
        cfg = settings or self._load_settings()
        return OllamaHttpClient(cfg.base_url)

    def _embedding_provider(self) -> str:
        return _embedding_provider_code()

    def _embedding_provider_snapshot(self) -> dict[str, Any]:
        provider = self._embedding_provider()
        if provider == embeddinggemma2.PROVIDER:
            cached = self._cache_get(self._snapshot_cache, "embedding_health", ttl_seconds=15)
            if cached is None:
                try:
                    cached = {"ready": embeddinggemma2.LocalEmbeddingClient().health()}
                except Exception:
                    cached = {"ready": False}
                self._cache_set(self._snapshot_cache, "embedding_health", cached)
            return {
                "provider": provider, "model": embeddinggemma2.MODEL,
                "revision": embeddinggemma2.REVISION, "output_dimensions": 768,
                "external_allowed": False, "api_key_present": False,
                "requires_full_reembedding": True,
                "ready": cached["ready"],
            }
        if provider == "gemini":
            return {
                "provider": "gemini",
                "model": _gemini_embedding_model(),
                "output_dimensions": _gemini_output_dimensions(),
                "external_allowed": _external_embeddings_allowed(),
                "api_key_present": bool(_gemini_api_key()),
                "requires_full_reembedding": True,
            }
        return {
            "provider": "ollama",
            "model": "",
            "output_dimensions": None,
            "external_allowed": False,
            "api_key_present": False,
            "requires_full_reembedding": False,
        }

    def _embedding_model_name(self, settings: LocalAiSettings, fallback: str | None = None) -> str:
        if self._embedding_provider() == embeddinggemma2.PROVIDER:
            return embeddinggemma2.MODEL
        if self._embedding_provider() == "gemini":
            return _gemini_embedding_model()
        return str(fallback or settings.embed_model or self._active_model("embed") or "").strip()

    def _embedding_client(self, settings: LocalAiSettings | None = None):
        if self._embedding_provider() == embeddinggemma2.PROVIDER:
            return embeddinggemma2.LocalEmbeddingClient()
        if self._embedding_provider() != "gemini":
            gateway = _gateway_embedding_locale()
            return OllamaHttpClient(gateway, solo_locale=True) if gateway else self._ollama_client(settings)
        if not _external_embeddings_allowed():
            raise RuntimeError("Gemini Embedding 2 richiede autorizzazione esplicita ai provider esterni")
        api_key = _gemini_api_key()
        if not api_key:
            raise RuntimeError("Chiave Gemini Embedding 2 non configurata")
        return GeminiEmbeddingHttpClient(
            api_key=api_key,
            api_base_url=_env_first(
                "IUSENTRA_GEMINI_API_BASE_URL",
                "GEMINI_API_BASE_URL",
                default="https://generativelanguage.googleapis.com/v1beta",
            ),
            output_dimensionality=_gemini_output_dimensions(),
        )

    def _candidate_base_urls(self, settings: LocalAiSettings) -> list[str]:
        urls: list[str] = []

        def _append(value: str | None) -> None:
            raw = str(value or "").strip()
            if not raw:
                return
            normalized = _normalize_api_base_url(raw)
            if normalized not in urls:
                urls.append(normalized)

        _append(settings.base_url)
        _append(os.getenv("PCT_OLLAMA_URL", ""))
        provisioner = self._runtime_provisioner()
        if getattr(provisioner, "containerized", False):
            host_platform = str(getattr(provisioner, "host_platform_name", "") or "")
            if host_platform in {"windows", "darwin"}:
                _append("http://host.docker.internal:11434/api")
                _append("http://ollama:11434/api")
            else:
                _append("http://ollama:11434/api")
                _append("http://host.docker.internal:11434/api")
        return urls

    def _resolve_live_runtime(
        self,
        settings: LocalAiSettings,
        *,
        version_timeout: float = 5.0,
        use_circuit_breaker: bool = True,
    ) -> tuple[OllamaHttpClient, str | None, str]:
        last_client = self._ollama_client(settings)
        last_base_url = settings.base_url
        for base_url in self._candidate_base_urls(settings):
            client = OllamaHttpClient(base_url)
            version = client.get_version(
                timeout=version_timeout,
                use_circuit_breaker=use_circuit_breaker,
            )
            last_client = client
            last_base_url = base_url
            if version:
                return client, version, base_url
        return last_client, None, last_base_url

    def _missing_runtime_message(self, settings: LocalAiSettings) -> str:
        provisioner = self._runtime_provisioner()
        tried = ", ".join(self._candidate_base_urls(settings))
        strategy_code = ""
        strategy_resolver = getattr(provisioner, "strategy_code", None)
        if callable(strategy_resolver):
            strategy_code = str(strategy_resolver() or "")
        if strategy_code in {"host_bridge_windows", "host_bridge_darwin"}:
            return (
                "Runtime Ollama non raggiungibile sull'host reale della macchina che esegue IUSENTRA. "
                "Se IUSENTRA gira in Docker su Windows o macOS, la strategia corretta e' usare Ollama "
                "sull'host e collegarlo dal container tramite host.docker.internal. "
                f"URL verificati: {tried}"
            )
        if strategy_code == "docker_service":
            return (
                "Servizio Ollama non raggiungibile sulla stessa macchina di IUSENTRA. "
                "Se IUSENTRA gira in Docker, la strategia corretta e' il servizio Docker 'ollama' "
                f"oppure un runtime esposto all'URL host raggiungibile dal container. URL verificati: {tried}"
            )
        return f"Ollama non raggiungibile. URL verificati: {tried}"

    def _select_profile(self, ram_gb: float, disk_free_gb: float, policy: dict[str, Any]) -> str:
        profiles = policy.get("profiles") or {}
        for code in ("weak", "medium", "strong"):
            row = profiles.get(code) or {}
            min_ram = float(row.get("minRamGb", 0))
            max_ram = float(row.get("maxRamGb", 999))
            min_disk = float(row.get("minDiskFreeGb", 0))
            if ram_gb >= min_ram and ram_gb <= max_ram and disk_free_gb >= min_disk:
                return code
        if ram_gb >= 16 and disk_free_gb >= 40:
            return "strong"
        if ram_gb >= 8 and disk_free_gb >= 20:
            return "medium"
        return "weak"

    def _detect_ram_gb(self) -> float:
        if hasattr(os, "sysconf"):
            try:
                pagesize = int(os.sysconf("SC_PAGE_SIZE"))
                pages = int(os.sysconf("SC_PHYS_PAGES"))
                return (pagesize * pages) / (1024 ** 3)
            except Exception:
                pass
        if os.name == "nt":
            try:
                script = "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 2)"
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                    capture_output=True,
                    text=True,
                    timeout=6,
                    check=False,
                )
                return float(result.stdout.strip() or "0")
            except Exception:
                return 0.0
        return 0.0

    def _detect_windows_gpu(self) -> tuple[str, str]:
        try:
            script = (
                "$gpu = Get-CimInstance Win32_VideoController | Select-Object -First 1 Name, AdapterCompatibility;"
                "if ($null -eq $gpu) { Write-Output '{}' ; exit 0 };"
                "$gpu | ConvertTo-Json -Compress | Write-Output"
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            payload = json.loads(result.stdout.strip() or "{}")
            return str(payload.get("AdapterCompatibility") or ""), str(payload.get("Name") or "")
        except Exception:
            return "", ""

    def _detect_hardware(self) -> dict[str, Any]:
        ram_gb = round(self._detect_ram_gb(), 2)
        root = str(self.models_path.drive or self.models_path.anchor or self.models_path)
        disk_usage = shutil.disk_usage(root)
        disk_free_gb = round(disk_usage.free / (1024 ** 3), 2)
        cpu_name = platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER", "") or "Unknown CPU"
        gpu_vendor = ""
        gpu_name = ""
        if os.name == "nt":
            gpu_vendor, gpu_name = self._detect_windows_gpu()
        policy = self._load_policy()
        profile = self._select_profile(ram_gb, disk_free_gb, policy)
        return {
            "profile": profile,
            "ram_gb": ram_gb,
            "disk_free_gb": disk_free_gb,
            "cpu_name": cpu_name,
            "gpu_vendor": gpu_vendor,
            "gpu_name": gpu_name,
            "os_version": f"{platform.system()} {platform.release()}",
            "is_windows": os.name == "nt",
        }

    def _runtime_row(self, conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM local_ai_runtime WHERE id = 1").fetchone()
        return dict(row) if row else {}

    def _upsert_runtime(self, conn: sqlite3.Connection, patch: dict[str, Any]) -> dict[str, Any]:
        current = self._runtime_row(conn)
        if not current:
            now = _now_iso()
            current = {
                "id": 1,
                "status": "missing",
                "api_base_url": "http://127.0.0.1:11434/api",
                "ollama_version": None,
                "install_path": None,
                "models_path": None,
                "hardware_profile": "weak",
                "os_version": None,
                "ram_gb": None,
                "disk_free_gb": None,
                "cpu_name": None,
                "gpu_vendor": None,
                "gpu_name": None,
                "last_health_check_at": None,
                "last_error": None,
                "created_at": now,
                "updated_at": now,
            }
            conn.execute(
                """
                INSERT OR REPLACE INTO local_ai_runtime (
                    id, status, api_base_url, ollama_version, install_path, models_path,
                    hardware_profile, os_version, ram_gb, disk_free_gb, cpu_name,
                    gpu_vendor, gpu_name, last_health_check_at, last_error, created_at, updated_at
                ) VALUES (
                    :id, :status, :api_base_url, :ollama_version, :install_path, :models_path,
                    :hardware_profile, :os_version, :ram_gb, :disk_free_gb, :cpu_name,
                    :gpu_vendor, :gpu_name, :last_health_check_at, :last_error, :created_at, :updated_at
                )
                """,
                current,
            )
        next_row = dict(current)
        next_row.update(patch)
        next_row["updated_at"] = patch.get("updated_at") or _now_iso()
        conn.execute(
            """
            UPDATE local_ai_runtime
            SET
                status = :status,
                api_base_url = :api_base_url,
                ollama_version = :ollama_version,
                install_path = :install_path,
                models_path = :models_path,
                hardware_profile = :hardware_profile,
                os_version = :os_version,
                ram_gb = :ram_gb,
                disk_free_gb = :disk_free_gb,
                cpu_name = :cpu_name,
                gpu_vendor = :gpu_vendor,
                gpu_name = :gpu_name,
                last_health_check_at = :last_health_check_at,
                last_error = :last_error,
                updated_at = :updated_at
            WHERE id = 1
            """,
            next_row,
        )
        conn.commit()
        return self._runtime_row(conn)

    def _upsert_model(self, conn: sqlite3.Connection, payload: dict[str, Any]) -> None:
        conn.execute("UPDATE local_ai_models SET is_active = 0 WHERE role = ?", (payload["role"],))
        conn.execute(
            """
            INSERT INTO local_ai_models (
                id, role, model_name, install_state, size_bytes, context_window,
                is_active, last_verified_at, notes
            ) VALUES (
                :id, :role, :model_name, :install_state, :size_bytes, :context_window,
                :is_active, :last_verified_at, :notes
            )
            ON CONFLICT(id) DO UPDATE SET
                role = excluded.role,
                model_name = excluded.model_name,
                install_state = excluded.install_state,
                size_bytes = excluded.size_bytes,
                context_window = excluded.context_window,
                is_active = excluded.is_active,
                last_verified_at = excluded.last_verified_at,
                notes = excluded.notes
            """,
            {
                "id": payload["id"],
                "role": payload["role"],
                "model_name": payload["model_name"],
                "install_state": payload["install_state"],
                "size_bytes": payload.get("size_bytes"),
                "context_window": payload.get("context_window"),
                "is_active": payload.get("is_active", 1),
                "last_verified_at": payload.get("last_verified_at") or _now_iso(),
                "notes": payload.get("notes"),
            },
        )

    def _resolve_model_policy(
        self,
        hardware: dict[str, Any],
        settings: LocalAiSettings,
        policy: dict[str, Any],
    ) -> dict[str, Any]:
        profile_code = hardware["profile"]
        row = (policy.get("profiles") or {}).get(profile_code) or {}
        return {
            "profile": profile_code,
            "chat_model": settings.chat_model or row.get("chatModel") or "qwen2.5:0.5b",
            "embed_model": embeddinggemma2.MODEL if embeddinggemma2.configured() else settings.embed_model or row.get("embedModel") or "embeddinggemma:300m",
            "disable_rag_by_default": bool(row.get("disableRagByDefault", False)),
        }

    def _is_embedding_model(self, model_name: str) -> bool:
        normalized = str(model_name or "").strip().lower()
        return normalized.startswith("embedding") or "embed" in normalized

    def _fallback_profile_order(self, profile_code: str) -> list[str]:
        if profile_code == "strong":
            return ["strong", "medium", "weak"]
        if profile_code == "medium":
            return ["medium", "weak", "strong"]
        return ["weak", "medium", "strong"]

    def _policy_model_candidates(
        self,
        *,
        role: str,
        profile_code: str,
        policy: dict[str, Any],
    ) -> list[str]:
        field = "chatModel" if role == "chat" else "embedModel"
        seen: set[str] = set()
        candidates: list[str] = []
        for code in self._fallback_profile_order(profile_code):
            model_name = str((policy.get("profiles") or {}).get(code, {}).get(field) or "").strip()
            if not model_name or model_name in seen:
                continue
            seen.add(model_name)
            candidates.append(model_name)
        if role == "embed" and "embeddinggemma:300m" not in seen:
            candidates.append("embeddinggemma:300m")
        return candidates

    def _available_model_names(
        self,
        *,
        role: str,
        installed_models: Iterable[dict[str, Any]] | None = None,
        running_models: Iterable[dict[str, Any]] | None = None,
        db_models: Iterable[dict[str, Any]] | None = None,
    ) -> list[str]:
        names: list[str] = []
        for row in list(running_models or []) + list(installed_models or []) + list(db_models or []):
            model_name = str(row.get("name") or row.get("model_name") or row.get("model") or "").strip()
            if not model_name or model_name in names:
                continue
            if role == "embed" and not self._is_embedding_model(model_name):
                continue
            if role == "chat" and self._is_embedding_model(model_name):
                continue
            names.append(model_name)
        return names

    def _resolve_effective_models(
        self,
        *,
        settings: LocalAiSettings,
        hardware: dict[str, Any],
        policy: dict[str, Any],
        installed_models: Iterable[dict[str, Any]] | None = None,
        running_models: Iterable[dict[str, Any]] | None = None,
        db_models: Iterable[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        preferred = self._resolve_model_policy(hardware, settings, policy)

        def _pick(role: str, preferred_model: str) -> tuple[str, str]:
            available = self._available_model_names(
                role=role,
                installed_models=installed_models,
                running_models=running_models,
                db_models=db_models,
            )
            if preferred_model in available or not available:
                return preferred_model, "preferred"
            for candidate in self._policy_model_candidates(
                role=role,
                profile_code=str(preferred["profile"] or "weak"),
                policy=policy,
            ):
                if candidate in available:
                    return candidate, "fallback"
            return available[0], "fallback"

        chat_model, chat_source = _pick("chat", str(preferred["chat_model"] or ""))
        embed_model, embed_source = (
            (embeddinggemma2.MODEL, "local_versioned") if embeddinggemma2.configured()
            else _pick("embed", str(preferred["embed_model"] or ""))
        )
        return {
            "profile": preferred["profile"],
            "preferred_chat_model": preferred["chat_model"],
            "preferred_embed_model": preferred["embed_model"],
            "chat_model": chat_model,
            "embed_model": embed_model,
            "chat_source": chat_source,
            "embed_source": embed_source,
            "disable_rag_by_default": preferred["disable_rag_by_default"],
        }

    def _assert_embedding_runtime(self, runtime_version: str, model_name: str, policy: dict[str, Any]) -> None:
        if not str(model_name or "").startswith("embeddinggemma"):
            return
        minimum = str(policy.get("ollama", {}).get("minVersionForEmbeddingGemma", "0.11.10"))
        if _compare_versions(runtime_version, minimum) < 0:
            raise RuntimeError(f"embeddinggemma richiede Ollama >= {minimum}, trovato {runtime_version}")

    def _runtime_provisioner(self) -> OllamaRuntimeProvisioner:
        return OllamaRuntimeProvisioner(self.app_root, self.models_path)

    def _start_managed_ollama(self, settings: LocalAiSettings, policy: dict[str, Any]) -> str:
        timeout_s = float(policy.get("ollama", {}).get("startupTimeoutMs", 45000)) / 1000.0
        interval = max(float(policy.get("ollama", {}).get("healthPollIntervalMs", 1500)) / 1000.0, 0.4)
        provisioner = self._runtime_provisioner()
        candidate = provisioner.discover_executable()
        if candidate is None:
            candidate = provisioner.ensure_runtime()
        env = dict(os.environ)
        env["OLLAMA_HOST"] = "127.0.0.1:11434"
        env["OLLAMA_MODELS"] = str(self.models_path)
        popen_kwargs: dict[str, Any] = {
            "args": [str(candidate), "serve"],
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
            "cwd": str(candidate.parent),
            "env": env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(**popen_kwargs)
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            _, version, _ = self._resolve_live_runtime(settings)
            if version:
                return str(candidate)
            time.sleep(interval)
        raise TimeoutError("Timeout avvio Ollama locale")

    def _ensure_model_installed(
        self,
        conn: sqlite3.Connection,
        client: OllamaHttpClient,
        role: str,
        model_name: str,
        installed: dict[str, dict[str, Any]],
        force_pull: bool = False,
    ) -> None:
        details = installed.get(model_name) or {}
        if not details or force_pull:
            self._upsert_model(
                conn,
                {
                    "id": f"{role}:{model_name}",
                    "role": role,
                    "model_name": model_name,
                    "install_state": "pulling",
                    "notes": "Download modello in corso",
                },
            )
            conn.commit()
            client.pull_model(model_name)
            installed = {row.get("name"): row for row in client.list_models()}
            details = installed.get(model_name) or {}
        self._upsert_model(
            conn,
            {
                "id": f"{role}:{model_name}",
                "role": role,
                "model_name": model_name,
                "install_state": "ready",
                "size_bytes": details.get("size"),
                "context_window": None,
                "notes": json.dumps(details.get("details") or {}, ensure_ascii=False) if details.get("details") else None,
            },
        )

    def bootstrap_runtime(self, *, force: bool = False) -> dict[str, Any]:
        settings = self._load_settings()
        policy = self._load_policy()
        hardware = self._detect_hardware()
        model_policy = self._resolve_model_policy(hardware, settings, policy)
        with self._connect() as conn:
            self._upsert_runtime(
                conn,
                {
                    "status": "disabled" if not settings.enabled else "starting",
                    "api_base_url": settings.base_url,
                    "models_path": str(self.models_path),
                    "hardware_profile": hardware["profile"],
                    "os_version": hardware["os_version"],
                    "ram_gb": hardware["ram_gb"],
                    "disk_free_gb": hardware["disk_free_gb"],
                    "cpu_name": hardware["cpu_name"],
                    "gpu_vendor": hardware["gpu_vendor"] or None,
                    "gpu_name": hardware["gpu_name"] or None,
                    "last_error": None,
                },
            )
            if not settings.enabled:
                return {
                    "status": "disabled",
                    "hardware_profile": hardware["profile"],
                    "chat_model": model_policy["chat_model"],
                    "embed_model": model_policy["embed_model"],
                }

            client, version, resolved_base_url = self._resolve_live_runtime(settings)
            install_path = ""
            strategy = self._runtime_provisioner().strategy_code()
            if not version and strategy in {"host_managed_windows", "host_managed_linux"} and settings.auto_bootstrap:
                try:
                    install_path = self._start_managed_ollama(settings, policy)
                    client, version, resolved_base_url = self._resolve_live_runtime(settings)
                except Exception as exc:
                    self._upsert_runtime(
                        conn,
                        {
                            "status": "error",
                            "api_base_url": resolved_base_url,
                            "install_path": install_path or None,
                            "last_error": str(exc),
                            "last_health_check_at": _now_iso(),
                        },
                    )
                    return {
                        "status": "error",
                        "error": str(exc),
                        "hardware_profile": hardware["profile"],
                        "chat_model": model_policy["chat_model"],
                        "embed_model": model_policy["embed_model"],
                    }

            if not version:
                self._upsert_runtime(
                    conn,
                    {
                        "status": "missing",
                        "api_base_url": resolved_base_url,
                        "last_error": self._missing_runtime_message(settings),
                        "last_health_check_at": _now_iso(),
                    },
                )
                return {
                    "status": "missing",
                    "error": self._missing_runtime_message(settings),
                    "hardware_profile": hardware["profile"],
                    "chat_model": model_policy["chat_model"],
                    "embed_model": model_policy["embed_model"],
                }

            try:
                if not embeddinggemma2.configured():
                    self._assert_embedding_runtime(version, model_policy["embed_model"], policy)
                installed = {row.get("name"): row for row in client.list_models()}
                self._ensure_model_installed(conn, client, "chat", model_policy["chat_model"], installed, force_pull=force)
                installed = {row.get("name"): row for row in client.list_models()}
                if not embeddinggemma2.configured():
                    self._ensure_model_installed(conn, client, "embed", model_policy["embed_model"], installed, force_pull=force)
                client.warmup_model(
                    model_policy["chat_model"],
                    keep_alive=settings.keep_alive or policy.get("ollama", {}).get("defaultWarmupKeepAlive", "10m"),
                )
                embedding_client = self._embedding_client(settings) if embeddinggemma2.configured() else client
                embedding_client.embed_texts(model_policy["embed_model"], ["test"])
                if embeddinggemma2.configured():
                    self._upsert_model(conn, {
                        "id": f"embed:{embeddinggemma2.MODEL}", "role": "embed",
                        "model_name": embeddinggemma2.MODEL, "install_state": "ready",
                        "context_window": 8192, "notes": "Modello locale verificato, indicizzazione versionata",
                    })
            except Exception as exc:
                self._upsert_runtime(
                    conn,
                    {
                        "status": "error",
                        "ollama_version": version,
                        "install_path": install_path or None,
                        "last_error": str(exc),
                        "last_health_check_at": _now_iso(),
                    },
                )
                conn.commit()
                return {
                    "status": "error",
                    "error": str(exc),
                    "hardware_profile": hardware["profile"],
                    "chat_model": model_policy["chat_model"],
                    "embed_model": model_policy["embed_model"],
                }

            self._upsert_runtime(
                conn,
                {
                    "status": "ready",
                    "api_base_url": resolved_base_url,
                    "ollama_version": version,
                    "install_path": install_path or self._runtime_row(conn).get("install_path"),
                    "last_error": None,
                    "last_health_check_at": _now_iso(),
                },
            )
            conn.commit()
            return {
                "status": "ready",
                "version": version,
                "hardware_profile": hardware["profile"],
                "chat_model": model_policy["chat_model"],
                "embed_model": model_policy["embed_model"],
            }

    def _effective_embedding_counts(self, conn, counts: dict) -> dict:
        if not embeddinggemma2.configured():
            return counts
        conn.create_function("rag_text_sha256", 1, local_embedding_index.fingerprint, deterministic=True)
        row = conn.execute("""
            SELECT
                SUM(CASE WHEN g.status='embedded' AND d.parse_state='parsed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN g.status='invalid' THEN 1 ELSE 0 END)
            FROM rag_embedding_generations g JOIN rag_chunks c ON c.id=g.chunk_id
            JOIN rag_documents d ON d.id=c.document_id
            WHERE g.model=? AND g.document_sha256=d.sha256 AND g.text_sha256=rag_text_sha256(c.text)
        """, (embeddinggemma2.MODEL,)).fetchone()
        embedded, invalid = int(row[0] or 0), int(row[1] or 0)
        return {**counts, "chunks_embedded": embedded, "chunks_invalid": invalid,
                "chunks_pending": max(0, int(counts.get("chunks_total") or 0)-embedded-invalid)}

    def health_snapshot(self) -> dict[str, Any]:
        settings = self._load_settings()
        policy = self._load_policy()
        hardware = self._detect_hardware()
        with self._connect() as conn:
            runtime = self._runtime_row(conn)
            models = [dict(row) for row in conn.execute("SELECT * FROM local_ai_models ORDER BY role, model_name").fetchall()]
            counts = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM rag_documents) AS documents_total,
                    (SELECT COUNT(*) FROM rag_chunks) AS chunks_total,
                    (SELECT COUNT(*) FROM rag_chunks WHERE embedding_state = 'embedded') AS chunks_embedded,
                    (SELECT COUNT(*) FROM rag_chunks WHERE embedding_state = 'pending') AS chunks_pending
                """
            ).fetchone()
            counts = self._effective_embedding_counts(conn, dict(counts or {}))
            from pct.rag_source_provenance import provenance_snapshot
            provenance = provenance_snapshot(conn, embeddinggemma2.MODEL) if embeddinggemma2.configured() else {}
        client, version, resolved_base_url = self._resolve_live_runtime(settings)
        installed_models: list[dict[str, Any]] = []
        running_models: list[dict[str, Any]] = []
        try:
            installed_models = client.list_models() if version else []
        except Exception:
            installed_models = []
        try:
            running_models = client.list_running_models() if version else []
        except Exception:
            running_models = []
        model_policy = self._resolve_effective_models(
            settings=settings,
            hardware=hardware,
            policy=policy,
            installed_models=installed_models,
            running_models=running_models,
            db_models=models,
        )
        installer = self._runtime_provisioner().installer_snapshot(live_version=version)
        return {
            "settings": {
                "enabled": settings.enabled,
                "base_url": settings.base_url,
                "auto_bootstrap": settings.auto_bootstrap,
                "chat_model": settings.chat_model,
                "embed_model": settings.embed_model,
                "keep_alive": settings.keep_alive,
                "auto_index_documents": settings.auto_index_documents,
            },
            "runtime": runtime,
            "runtime_online": bool(version),
            "runtime_version_live": version,
            "runtime_base_url_live": resolved_base_url if version else "",
            "models": models,
            "running_models": running_models,
            "policy": policy,
            "preferred_models": {
                "chat": model_policy["preferred_chat_model"],
                "embed": model_policy["preferred_embed_model"],
            },
            "resolved_models": {
                "chat": model_policy["chat_model"],
                "embed": model_policy["embed_model"],
            },
            "embedding_provider": self._embedding_provider_snapshot(),
            "installer": installer,
            "counts": dict(counts or {}),
            "source_provenance": provenance,
            "models_path": str(self.models_path),
        }

    def monitoring_snapshot(self) -> dict[str, Any]:
        settings = self._load_settings()
        with self._connect() as conn:
            runtime = self._runtime_row(conn)
            counts = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM rag_documents) AS documents_total,
                    (SELECT COUNT(*) FROM rag_chunks) AS chunks_total,
                    (SELECT COUNT(*) FROM rag_chunks WHERE embedding_state = 'embedded') AS chunks_embedded,
                    (SELECT COUNT(*) FROM rag_chunks WHERE embedding_state = 'pending') AS chunks_pending
                """
            ).fetchone()
            counts = self._effective_embedding_counts(conn, dict(counts or {}))
            from pct.rag_source_provenance import provenance_snapshot
            provenance = provenance_snapshot(conn, embeddinggemma2.MODEL) if embeddinggemma2.configured() else {}
            active_models = {
                str(row["role"] or "").strip(): str(row["model_name"] or "").strip()
                for row in conn.execute(
                    """
                    SELECT role, model_name
                    FROM local_ai_models
                    WHERE is_active = 1
                    ORDER BY last_verified_at DESC, model_name
                    """
                ).fetchall()
                if str(row["role"] or "").strip()
            }

        stored_status = str(runtime.get("status") or "").strip()
        stored_error = str(runtime.get("last_error") or "").strip()
        live_version = ""
        live_base_url = ""
        if settings.enabled:
            try:
                _, resolved_version, resolved_base_url = self._resolve_live_runtime(
                    settings,
                    version_timeout=1.0,
                    use_circuit_breaker=False,
                )
                live_version = str(resolved_version or "").strip()
                live_base_url = str(resolved_base_url or "").strip()
            except Exception as exc:
                stored_error = stored_error or str(exc)
        effective_online = bool(live_version)
        effective_status = "ready" if effective_online else stored_status
        effective_base_url = live_base_url if effective_online else str(runtime.get("api_base_url") or settings.base_url)
        effective_error = "" if effective_online else stored_error
        breaker = get_ollama_circuit_breaker(
            effective_base_url or settings.base_url or "http://127.0.0.1:11434/api"
        ).snapshot()
        return {
            "settings": {
                "enabled": settings.enabled,
                "base_url": settings.base_url,
                "auto_bootstrap": settings.auto_bootstrap,
                "keep_alive": settings.keep_alive,
            },
            "runtime": {
                "status": effective_status,
                "api_base_url": effective_base_url,
                "stored_status": stored_status,
                "stored_api_base_url": str(runtime.get("api_base_url") or ""),
                "runtime_version_live": live_version,
                "api_base_url_live": live_base_url if effective_online else "",
                "chat_model": str(runtime.get("chat_model") or ""),
                "embed_model": str(runtime.get("embed_model") or ""),
                "last_error": effective_error,
                "updated_at": str(runtime.get("updated_at") or ""),
            },
            "runtime_online": effective_online,
            "resolved_models": {
                "chat": active_models.get("chat") or settings.chat_model,
                "embed": embeddinggemma2.MODEL if embeddinggemma2.configured() else active_models.get("embed") or settings.embed_model,
            },
            "embedding_provider": self._embedding_provider_snapshot(),
            "counts": dict(counts or {}),
            "source_provenance": provenance,
            "models_path": str(self.models_path),
            "circuit_breaker": breaker,
        }

    def _active_model(self, role: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT model_name FROM local_ai_models WHERE role = ? AND is_active = 1 ORDER BY last_verified_at DESC LIMIT 1",
                (role,),
            ).fetchone()
            if row:
                return str(row["model_name"] or "").strip() or None
        settings = self._load_settings()
        hardware = self._detect_hardware()
        policy = self._load_policy()
        client, version, _ = self._resolve_live_runtime(settings)
        installed_models: list[dict[str, Any]] = []
        running_models: list[dict[str, Any]] = []
        if version:
            try:
                installed_models = client.list_models()
            except Exception:
                installed_models = []
            try:
                running_models = client.list_running_models()
            except Exception:
                running_models = []
        resolved = self._resolve_effective_models(
            settings=settings,
            hardware=hardware,
            policy=policy,
            installed_models=installed_models,
            running_models=running_models,
        )
        return resolved["chat_model"] if role == "chat" else resolved["embed_model"]

    def _read_document_file(self, file_path: Path) -> bytes:
        data = file_path.read_bytes()
        try:
            return _decrypt_document_bytes(data)
        except Exception:
            return data

    def _detached_original_candidate_path(self, doc: Any, documents_dir: str) -> Path | None:
        docs_dir = Path(documents_dir)
        for versione in reversed(list(getattr(doc, "versioni", []) or [])):
            percorso_rel = str(getattr(versione, "percorso", "") or "").strip()
            if not percorso_rel:
                continue
            candidate = docs_dir / percorso_rel
            if not candidate.exists():
                continue
            if candidate.name.lower().endswith(".p7m"):
                continue
            return candidate
        return None

    def _resolve_document_payload(
        self,
        *,
        file_path: Path,
        mime_type: str,
        data: bytes,
        original_detached_path: Path | None = None,
    ) -> tuple[Path, str, bytes, str | None, dict[str, Any] | None]:
        if mime_type != "application/pkcs7-mime":
            return file_path, mime_type, data, None, None
        original_bytes = None
        original_name = None
        if original_detached_path and original_detached_path.exists():
            original_bytes = self._read_document_file(original_detached_path)
            original_name = original_detached_path.name
        prepared = inspect_signed_document_bytes(
            source_name=file_path.name,
            source_path=str(file_path),
            data=data,
            original_detached_bytes=original_bytes,
            original_detached_name=original_name,
        )
        if not prepared.status.payload_available or prepared.payload_bytes is None:
            raise ValueError(prepared.status.message)
        inner_path = original_detached_path if prepared.status.detached_signature and original_detached_path else _inner_signed_path(file_path)
        inner_mime = str(prepared.status.payload_mime or "").strip() or self._detect_mime(inner_path)
        if inner_mime == "application/octet-stream":
            inner_mime = _payload_mime_from_bytes(prepared.payload_bytes)
        return inner_path, inner_mime, prepared.payload_bytes, "application/pkcs7-mime", prepared.status.to_dict()

    def _extract_pdf_pages(self, data: bytes) -> list[dict[str, Any]]:
        pages: list[dict[str, Any]] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                text = _normalize_text(page.extract_text() or "")
                text = re.sub(r"[ \t]+", " ", text)
                text = re.sub(r"\n{3,}", "\n\n", text).strip()
                if text:
                    pages.append({"page_number": index, "text": text})
        if not pages:
            raise ValueError("PDF senza testo estraibile. OCR non attivo di default.")
        return pages

    def _extract_docx_pages(self, data: bytes) -> list[dict[str, Any]]:
        text = _docx_text_from_bytes(data)
        if not text.strip():
            raise ValueError("DOCX senza testo estraibile")
        return [{"page_number": 1, "text": _normalize_text(text).strip()}]

    def _extract_text_pages(self, data: bytes, mime_type: str) -> list[dict[str, Any]]:
        if mime_type in {"text/plain", "text/markdown"}:
            return [{"page_number": 1, "text": _normalize_text(data.decode("utf-8", errors="replace")).strip()}]
        if mime_type == "application/json":
            try:
                parsed = json.loads(data.decode("utf-8", errors="replace"))
                text = json.dumps(parsed, ensure_ascii=False, indent=2)
            except Exception:
                text = data.decode("utf-8", errors="replace")
            return [{"page_number": 1, "text": _normalize_text(text).strip()}]
        if mime_type in {"text/html", "application/xhtml+xml"}:
            text = _strip_html(data.decode("utf-8", errors="replace"))
            return [{"page_number": 1, "text": _normalize_text(text).strip()}]
        if mime_type in {"application/xml", "text/xml"}:
            return [{"page_number": 1, "text": _normalize_text(data.decode("utf-8", errors="replace")).strip()}]
        if mime_type == "application/pdf":
            try:
                return self._extract_pdf_pages(data)
            except Exception as exc:
                raise DocumentNeedsOcrError(
                    "PDF senza testo affidabile: richiede OCR con il motore legale prima dell'indicizzazione."
                ) from exc
        if mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
            return self._extract_docx_pages(data)
        raise ValueError(f"Formato non supportato per parsing locale: {mime_type}")

    def _detect_mime(self, file_path: Path, explicit: str | None = None) -> str:
        if explicit:
            return explicit
        mime_type, _ = mimetypes.guess_type(str(file_path))
        if mime_type == "text/markdown":
            return mime_type
        if file_path.suffix.lower() == ".md":
            return "text/markdown"
        if file_path.suffix.lower() == ".p7m":
            return "application/pkcs7-mime"
        if file_path.suffix.lower() == ".docx":
            return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return mime_type or "application/octet-stream"

    def _build_sections(self, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sections: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for page in pages:
            for paragraph in _paragraphs(page.get("text", "")):
                section_type, heading = _looks_like_heading(paragraph)
                if heading and section_type != "corpo":
                    if current and current.get("text"):
                        sections.append(current)
                    current = {
                        "section_type": section_type,
                        "heading": heading,
                        "text": "",
                        "page_from": page.get("page_number"),
                        "page_to": page.get("page_number"),
                    }
                    continue
                if current is None:
                    current = {
                        "section_type": "corpo",
                        "heading": None,
                        "text": "",
                        "page_from": page.get("page_number"),
                        "page_to": page.get("page_number"),
                    }
                current["text"] = f"{current.get('text', '').rstrip()}\n\n{paragraph}".strip()
                current["page_to"] = page.get("page_number")
        if current and current.get("text"):
            sections.append(current)
        if not sections:
            joined = "\n\n".join(page.get("text", "") for page in pages if page.get("text"))
            if joined.strip():
                sections.append(
                    {
                        "section_type": "corpo",
                        "heading": None,
                        "text": joined.strip(),
                        "page_from": pages[0].get("page_number") if pages else None,
                        "page_to": pages[-1].get("page_number") if pages else None,
                    }
                )
        return sections

    def _split_section(self, text: str, max_tokens: int = 800, overlap_tokens: int = 100) -> list[str]:
        paragraphs = _paragraphs(text)
        if not paragraphs:
            return []
        chunks: list[str] = []
        current: list[str] = []
        current_tokens = 0
        for paragraph in paragraphs:
            paragraph_tokens = _estimate_tokens(paragraph)
            if current and current_tokens + paragraph_tokens > max_tokens:
                chunks.append("\n\n".join(current).strip())
                overlap: list[str] = []
                overlap_count = 0
                for existing in reversed(current):
                    existing_tokens = _estimate_tokens(existing)
                    if overlap and overlap_count + existing_tokens > overlap_tokens:
                        break
                    overlap.insert(0, existing)
                    overlap_count += existing_tokens
                current = overlap + [paragraph]
                current_tokens = _estimate_tokens("\n\n".join(current))
            else:
                current.append(paragraph)
                current_tokens += paragraph_tokens
        if current:
            chunks.append("\n\n".join(current).strip())
        bounded: list[str] = []
        for chunk in chunks:
            bounded.extend(_bounded_text_parts(chunk))
        return [chunk for chunk in bounded if chunk.strip()]

    def _parse_document_bytes(
        self,
        *,
        data: bytes,
        file_path: Path,
        mime_type: str,
        title: str,
    ) -> dict[str, Any]:
        pages = self._extract_text_pages(data, mime_type)
        pages = [{"page_number": page["page_number"], "text": _normalize_text(page["text"]).strip()} for page in pages if page.get("text", "").strip()]
        raw_text = "\n\n".join(page["text"] for page in pages)
        sections = self._build_sections(pages)
        return {
            "title": title,
            "mime_type": mime_type,
            "file_path": str(file_path),
            "raw_text": raw_text,
            "pages": pages,
            "sections": sections,
            "language": _detect_language(raw_text),
        }

    def _build_chunk_rows(
        self,
        *,
        document_id: str,
        practice_id: str | None,
        parsed: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        ordinal = 1
        for section in parsed.get("sections") or []:
            for chunk_text in self._split_section(section.get("text", "")):
                rows.append(
                    {
                        "id": uuid.uuid4().hex,
                        "document_id": document_id,
                        "practice_id": practice_id,
                        "section_type": section.get("section_type"),
                        "ordinal": ordinal,
                        "page_from": section.get("page_from"),
                        "page_to": section.get("page_to"),
                        "token_estimate": _estimate_tokens(chunk_text),
                        "text": chunk_text,
                        "metadata_json": json.dumps(
                            {
                                "heading": section.get("heading"),
                                "section_type": section.get("section_type"),
                                "page_from": section.get("page_from"),
                                "page_to": section.get("page_to"),
                            },
                            ensure_ascii=False,
                        ),
                        "embedding_state": "pending",
                        "embedding_json": None,
                        "embedding_dimensions": None,
                        "embedding_provider": None,
                        "embedding_model": None,
                        "created_at": _now_iso(),
                        "updated_at": _now_iso(),
                    }
                )
                ordinal += 1
        return rows

    def _document_by_source(self, conn: sqlite3.Connection, source_type: str, source_id: str) -> dict[str, Any] | None:
        row = conn.execute(
            "SELECT * FROM rag_documents WHERE source_type = ? AND source_id = ? LIMIT 1",
            (source_type, source_id),
        ).fetchone()
        return dict(row) if row else None

    def _upsert_document(
        self,
        conn: sqlite3.Connection,
        *,
        document_id: str | None,
        source_type: str,
        source_id: str,
        practice_id: str | None,
        title: str,
        file_path: str,
        mime_type: str,
        sha256: str,
    ) -> str:
        now = _now_iso()
        existing = self._document_by_source(conn, source_type, source_id)
        if existing:
            conn.execute(
                """
                UPDATE rag_documents
                SET
                    practice_id = ?,
                    title = ?,
                    file_path = ?,
                    mime_type = ?,
                    sha256 = ?,
                    parse_state = 'pending',
                    chunk_count = 0,
                    last_indexed_at = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    practice_id,
                    title,
                    file_path,
                    mime_type,
                    sha256,
                    now,
                    existing["id"],
                ),
            )
            return str(existing["id"])
        doc_id = document_id or uuid.uuid4().hex
        conn.execute(
            """
            INSERT INTO rag_documents (
                id, source_type, source_id, practice_id, title, file_path, mime_type, sha256,
                language, parse_state, chunk_count, last_indexed_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                source_type,
                source_id,
                practice_id,
                title,
                file_path,
                mime_type,
                sha256,
                None,
                "pending",
                0,
                None,
                now,
                now,
            ),
        )
        return doc_id

    def _replace_document_chunks(self, conn: sqlite3.Connection, document_id: str, chunk_rows: list[dict[str, Any]]) -> None:
        conn.execute("DELETE FROM rag_chunks WHERE document_id = ?", (document_id,))
        for row in chunk_rows:
            conn.execute(
                """
                INSERT INTO rag_chunks (
                    id, document_id, practice_id, section_type, ordinal, page_from, page_to,
                    token_estimate, text, metadata_json, embedding_state, embedding_json,
                    embedding_dimensions, embedding_provider, embedding_model, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["document_id"],
                    row["practice_id"],
                    row["section_type"],
                    row["ordinal"],
                    row["page_from"],
                    row["page_to"],
                    row["token_estimate"],
                    row["text"],
                    row["metadata_json"],
                    row["embedding_state"],
                    row["embedding_json"],
                    row["embedding_dimensions"],
                    row.get("embedding_provider"),
                    row.get("embedding_model"),
                    row["created_at"],
                    row["updated_at"],
                ),
            )

    def index_file(
        self,
        *,
        source_type: str,
        source_id: str,
        practice_id: str | None,
        file_path: str,
        title: str | None = None,
        mime_type: str | None = None,
        force: bool = False,
        original_detached_path: str | None = None,
    ) -> dict[str, Any]:
        resolved = Path(file_path)
        if not resolved.exists():
            raise FileNotFoundError(f"Documento non trovato: {resolved}")
        detected_mime = self._detect_mime(resolved, mime_type)
        if not _is_supported_mime(detected_mime):
            return {
                "status": "unsupported",
                "file_path": str(resolved),
                "mime_type": detected_mime,
                "reason": "Formato non gestito dal parser locale.",
            }
        try:
            stat_info = resolved.stat()
            file_size = int(stat_info.st_size)
            file_mtime_ns = int(stat_info.st_mtime_ns)
        except OSError:
            file_size = -1
            file_mtime_ns = -1
        if not force and file_size >= 0:
            # Fast-path incrementale: se il file su disco non è cambiato (stesso
            # percorso, size e mtime) il documento già indicizzato viene saltato
            # senza essere riletto in RAM né spacchettato/hashato. Qualsiasi
            # modifica al file invalida il confronto e riporta al percorso pieno
            # con verifica SHA-256.
            with self._connect() as conn:
                unchanged = self._document_by_source(conn, source_type, source_id)
            if (
                unchanged
                and str(unchanged.get("parse_state") or "") == "parsed"
                and str(unchanged.get("file_path") or "") == str(resolved)
                and int(unchanged.get("source_file_size") or -1) == file_size
                and int(unchanged.get("source_file_mtime_ns") or -1) == file_mtime_ns
            ):
                return {
                    "status": "skipped",
                    "document_id": unchanged["id"],
                    "chunk_count": int(unchanged.get("chunk_count") or 0),
                    "mime_type": str(unchanged.get("mime_type") or detected_mime),
                    "outer_mime_type": None,
                    "signed_status": None,
                }
        raw_data = self._read_document_file(resolved)
        normalized_path = resolved
        normalized_mime = detected_mime
        data = raw_data
        outer_mime: str | None = None
        signed_status: dict[str, Any] | None = None
        detached_candidate = Path(original_detached_path) if original_detached_path else None
        try:
            normalized_path, normalized_mime, data, outer_mime, signed_status = self._resolve_document_payload(
                file_path=resolved,
                mime_type=detected_mime,
                data=raw_data,
                original_detached_path=detached_candidate,
            )
        except ValueError as exc:
            return {
                "status": "unsupported",
                "file_path": str(resolved),
                "mime_type": detected_mime,
                "reason": str(exc),
                "signed_status": signed_status,
            }
        if not _is_supported_mime(normalized_mime):
            return {
                "status": "unsupported",
                "file_path": str(resolved),
                "mime_type": normalized_mime,
                "outer_mime_type": outer_mime or detected_mime,
                "reason": "Il contenuto firmato usa un formato non ancora supportato.",
                "signed_status": signed_status,
            }
        normalized_title = str(title or normalized_path.name or resolved.name)
        if outer_mime == "application/pkcs7-mime" and normalized_title.lower().endswith(".p7m"):
            normalized_title = normalized_title[:-4]
        sha256 = _sha256_bytes(data)
        with self._connect() as conn:
            existing = self._document_by_source(conn, source_type, source_id)
            if existing and not force and existing.get("sha256") == sha256 and str(existing.get("parse_state") or "") == "parsed":
                if file_size >= 0 and (
                    int(existing.get("source_file_size") or -1) != file_size
                    or int(existing.get("source_file_mtime_ns") or -1) != file_mtime_ns
                    or str(existing.get("file_path") or "") != str(resolved)
                ):
                    # Allinea l'impronta su disco così dal prossimo giro il
                    # documento prende il fast-path senza rilettura.
                    conn.execute(
                        "UPDATE rag_documents SET file_path = ?, source_file_size = ?, source_file_mtime_ns = ?, updated_at = ? WHERE id = ?",
                        (str(resolved), file_size, file_mtime_ns, _now_iso(), existing["id"]),
                    )
                    conn.commit()
                return {
                    "status": "skipped",
                    "document_id": existing["id"],
                    "chunk_count": int(existing.get("chunk_count") or 0),
                    "mime_type": normalized_mime,
                    "outer_mime_type": outer_mime,
                    "signed_status": signed_status,
                }
            document_id = self._upsert_document(
                conn,
                document_id=existing["id"] if existing else None,
                source_type=source_type,
                source_id=source_id,
                practice_id=practice_id,
                title=normalized_title,
                file_path=str(resolved),
                mime_type=normalized_mime,
                sha256=sha256,
            )
            try:
                parsed = self._parse_document_bytes(
                    data=data,
                    file_path=normalized_path,
                    mime_type=normalized_mime,
                    title=normalized_title,
                )
                chunk_rows = self._build_chunk_rows(document_id=document_id, practice_id=practice_id, parsed=parsed)
                self._replace_document_chunks(conn, document_id, chunk_rows)
                conn.execute(
                    """
                    UPDATE rag_documents
                    SET language = ?, parse_state = 'parsed', chunk_count = ?, last_indexed_at = ?, updated_at = ?, practice_id = ?,
                        source_file_size = ?, source_file_mtime_ns = ?
                    WHERE id = ?
                    """,
                    (
                        parsed.get("language"),
                        len(chunk_rows),
                        _now_iso(),
                        _now_iso(),
                        practice_id,
                        file_size if file_size >= 0 else None,
                        file_mtime_ns if file_size >= 0 else None,
                        document_id,
                    ),
                )
                conn.commit()
                self._invalidate_runtime_caches(practice_id=practice_id)
                return {
                    "status": "indexed",
                    "document_id": document_id,
                    "chunk_count": len(chunk_rows),
                    "mime_type": normalized_mime,
                    "outer_mime_type": outer_mime,
                    "language": parsed.get("language"),
                    "signed_status": signed_status,
                }
            except DocumentNeedsOcrError as exc:
                # I chunk vecchi vanno via insieme al conteggio: lasciarli
                # mentre chunk_count dice zero fa dire all'archivio due cose
                # diverse, e i chunk rimasti tornano in coda all'embedding
                # anche se il documento e' in attesa di OCR.
                self._replace_document_chunks(conn, document_id, [])
                conn.execute(
                    "UPDATE rag_documents SET parse_state = 'needs_ocr', chunk_count = 0, updated_at = ? WHERE id = ?",
                    (_now_iso(), document_id),
                )
                conn.commit()
                return {
                    "status": "needs_ocr",
                    "document_id": document_id,
                    "chunk_count": 0,
                    "mime_type": normalized_mime,
                    "outer_mime_type": outer_mime,
                    "reason": str(exc),
                    "signed_status": signed_status,
                }
            except Exception:
                conn.execute(
                    "UPDATE rag_documents SET parse_state = 'error', updated_at = ? WHERE id = ?",
                    (_now_iso(), document_id),
                )
                conn.commit()
                raise

    def index_text_document(
        self,
        *,
        source_type: str,
        source_id: str,
        practice_id: str | None,
        title: str,
        text: str,
        metadata: dict[str, Any] | None = None,
        force: bool = False,
        pages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Indicizza testo già estratto nello stesso archivio RAG dei documenti."""

        normalized_text = _normalize_text(str(text or "")).strip()
        if not normalized_text:
            return {
                "status": "unsupported",
                "document_id": "",
                "chunk_count": 0,
                "mime_type": "text/plain",
                "reason": "Testo vuoto: nessun contenuto da indicizzare.",
            }
        normalized_title = str(title or "Documento testuale").strip() or "Documento testuale"
        clean_source_type = str(source_type or "text_document").strip() or "text_document"
        clean_source_id = str(source_id or normalized_title).strip() or normalized_title
        sha256 = _sha256_bytes(normalized_text.encode("utf-8"))
        now = _now_iso()
        with self._connect() as conn:
            existing = self._document_by_source(conn, clean_source_type, clean_source_id)
            if existing and not force and existing.get("sha256") == sha256 and str(existing.get("parse_state") or "") == "parsed":
                return {
                    "status": "skipped",
                    "document_id": existing["id"],
                    "chunk_count": int(existing.get("chunk_count") or 0),
                    "mime_type": "text/plain",
                    "language": str(existing.get("language") or _detect_language(normalized_text)),
                }
            document_id = self._upsert_document(
                conn,
                document_id=existing["id"] if existing else None,
                source_type=clean_source_type,
                source_id=clean_source_id,
                practice_id=practice_id,
                title=normalized_title,
                file_path="",
                mime_type="text/plain",
                sha256=sha256,
            )
            section = {
                "section_type": str((metadata or {}).get("section_type") or "scheda"),
                "heading": normalized_title,
                "text": normalized_text,
                "page_from": None,
                "page_to": None,
            }
            archived_pages = [dict(page) for page in (pages or []) if str(page.get("text") or "").strip()]
            sections = [dict(section, text=str(page["text"]), page_from=page.get("page_number"), page_to=page.get("page_number")) for page in archived_pages] or [section]
            parsed = {
                "title": normalized_title,
                "mime_type": "text/plain",
                "file_path": "",
                "raw_text": normalized_text,
                "pages": archived_pages or [{"page_number": None, "text": normalized_text}],
                "sections": sections,
                "language": _detect_language(normalized_text),
            }
            chunk_rows = self._build_chunk_rows(document_id=document_id, practice_id=practice_id, parsed=parsed)
            clean_metadata = dict(metadata or {})
            clean_metadata.update(
                {
                    "source_type": clean_source_type,
                    "source_id": clean_source_id,
                    "title": normalized_title,
                }
            )
            for row in chunk_rows:
                try:
                    row_metadata = json.loads(row.get("metadata_json") or "{}")
                except Exception:
                    row_metadata = {}
                row_metadata.update(clean_metadata)
                row["metadata_json"] = json.dumps(row_metadata, ensure_ascii=False)
            self._replace_document_chunks(conn, document_id, chunk_rows)
            conn.execute(
                """
                UPDATE rag_documents
                SET language = ?, parse_state = 'parsed', chunk_count = ?, last_indexed_at = ?, updated_at = ?,
                    practice_id = ?, source_file_size = NULL, source_file_mtime_ns = NULL
                WHERE id = ?
                """,
                (
                    parsed.get("language"),
                    len(chunk_rows),
                    now,
                    now,
                    practice_id,
                    document_id,
                ),
            )
            conn.commit()
            self._invalidate_runtime_caches(practice_id=practice_id)
            return {
                "status": "indexed",
                "document_id": document_id,
                "chunk_count": len(chunk_rows),
                "mime_type": "text/plain",
                "language": parsed.get("language"),
            }

    # Registro delle letture: callable che restituisce (RegistroLetture, tenant_id)
    # oppure None; lo imposta chi costruisce il servizio dentro l'applicazione.
    registro_letture: Any = None

    def _stato_registro_rag(self, fascicolo: Any) -> dict[str, Any] | None:
        """Registro, oggetti e letture RAG già registrate del fascicolo: una lettura per fascicolo, non per documento."""
        risolutore = getattr(self, "registro_letture", None)
        if not callable(risolutore):
            return None
        try:
            coppia = risolutore()
            if not coppia:
                return None
            registro, tenant = coppia
            fascicolo_id = str(getattr(fascicolo, "id", "") or "")
            return {
                "registro": registro, "tenant": tenant,
                "oggetti": {o.oggetto_id: o for o in registro.oggetti(tenant, fascicolo_id) if o.tipo == "documento"},
                "letti": {(l.oggetto_id, l.sha256) for l in registro.letture(tenant, fascicolo_id, lettore="rag_locale") if l.stato == "letto"},
            }
        except Exception as exc:
            logger.debug("Registro letture non disponibile per il RAG locale: %s", exc)
            return None

    def _registra_lettura_rag(self, fascicolo: Any, doc: Any, outcome: dict[str, Any], stato_registro: dict[str, Any] | None = None) -> None:
        risolutore = getattr(self, "registro_letture", None)
        if stato_registro is None and not callable(risolutore):
            return
        try:
            from pct.registro_letture.inventario import oggetto_da_documento

            if stato_registro is not None:
                registro, tenant = stato_registro["registro"], stato_registro["tenant"]
                oggetto = stato_registro["oggetti"].get(str(getattr(doc, "id", "") or ""))
            else:
                coppia = risolutore()
                if not coppia:
                    return
                registro, tenant = coppia
                oggetto = registro.oggetto(tenant, str(getattr(fascicolo, "id", "") or ""), "documento", str(getattr(doc, "id", "") or ""))
            if oggetto is None:
                oggetto = oggetto_da_documento(doc, fascicolo, cifratura_attiva=bool(_doc_key()))
            if oggetto is None:
                return
            stato = str(outcome.get("status") or "")
            # Documento invariato e già registrato come letto: nessuna nuova scrittura a ogni giro di manutenzione.
            if stato == "skipped" and stato_registro is not None and (oggetto.oggetto_id, oggetto.impronta) in stato_registro["letti"]:
                return
            if stato in {"indexed", "skipped"}:
                registro.segna_letto(tenant, str(getattr(fascicolo, "id", "") or ""), oggetto, "rag_locale", esito={"chunk": int(outcome.get("chunk_count") or 0)})
            elif stato == "unsupported":
                registro.segna_letto(tenant, str(getattr(fascicolo, "id", "") or ""), oggetto, "rag_locale", stato="non_leggibile", esito={"motivo": str(outcome.get("reason") or "")[:160]})
        except Exception as exc:
            logger.debug("Registro letture non aggiornato per il RAG locale: %s", exc)

    def index_fascicolo_documents(self, fascicolo: Any, documents_dir: str, *, force: bool = False, limit: int | None = None) -> dict[str, Any]:
        results = {
            "indexed": 0,
            "skipped": 0,
            "unsupported": 0,
            "needs_ocr": 0,
            "errors": [],
            "indexed_items": [],
            "unsupported_items": [],
            "needs_ocr_items": [],
        }
        docs = list(getattr(fascicolo, "documenti", []) or [])
        if limit:
            docs = docs[:limit]
        stato_registro = self._stato_registro_rag(fascicolo)
        for doc in docs:
            try:
                raw_path = getattr(doc, "percorso", "")
                path = Path(raw_path)
                full_path = path if path.is_absolute() else Path(documents_dir) / raw_path
                detached_candidate = self._detached_original_candidate_path(doc, documents_dir)
                outcome = self.index_file(
                    source_type="fascicolo_documento",
                    source_id=str(getattr(doc, "id", "")),
                    practice_id=str(getattr(fascicolo, "id", "")) or None,
                    file_path=str(full_path),
                    title=str(getattr(doc, "nome", "") or full_path.name),
                    force=force,
                    original_detached_path=str(detached_candidate) if detached_candidate else None,
                )
                results[outcome["status"]] = results.get(outcome["status"], 0) + 1
                self._registra_lettura_rag(fascicolo, doc, outcome, stato_registro)
                if outcome["status"] == "indexed":
                    results["indexed_items"].append(
                        {
                            "document_id": str(getattr(doc, "id", "")),
                            "nome": str(getattr(doc, "nome", "") or full_path.name),
                            "mime_type": str(outcome.get("mime_type") or ""),
                            "chunk_count": int(outcome.get("chunk_count") or 0),
                            "signed_status": outcome.get("signed_status"),
                        }
                    )
                if outcome["status"] == "needs_ocr":
                    results["needs_ocr_items"].append(
                        {
                            "document_id": str(getattr(doc, "id", "")),
                            "nome": str(getattr(doc, "nome", "") or full_path.name),
                            "mime_type": str(outcome.get("mime_type") or ""),
                            "reason": str(outcome.get("reason") or "PDF da acquisire con OCR."),
                            "file_path": str(outcome.get("file_path") or full_path),
                        }
                    )
                if outcome["status"] == "unsupported":
                    results["unsupported_items"].append(
                        {
                            "document_id": str(getattr(doc, "id", "")),
                            "nome": str(getattr(doc, "nome", "") or full_path.name),
                            "mime_type": str(outcome.get("mime_type") or ""),
                            "reason": str(outcome.get("reason") or "Formato non supportato."),
                            "file_path": str(outcome.get("file_path") or full_path),
                            "signed_status": outcome.get("signed_status"),
                        }
                    )
            except Exception as exc:
                results["errors"].append(
                    {
                        "document_id": str(getattr(doc, "id", "")),
                        "nome": str(getattr(doc, "nome", "")),
                        "errore": str(exc),
                    }
                )
        return results

    def _pending_chunks_count(
        self,
        conn: sqlite3.Connection,
        *,
        practice_id: str | None = None,
        document_id: str | None = None,
    ) -> int:
        if self._embedding_provider() == embeddinggemma2.PROVIDER:
            conditions = [local_embedding_index.pending_condition(conn)]
            params: list[Any] = [embeddinggemma2.MODEL]
            for name, value in (("practice_id", practice_id), ("document_id", document_id)):
                if value:
                    conditions.append(f"c.{name}=?")
                    params.append(value)
            row = conn.execute(
                f"SELECT COUNT(*) AS total FROM rag_chunks c JOIN rag_documents d ON d.id=c.document_id "
                f"WHERE {' AND '.join(conditions)}", params,
            ).fetchone()
            return int(row["total"] or 0) if row else 0
        conditions = ["embedding_state = 'pending'"]
        params: list[Any] = []
        if practice_id:
            conditions.append("practice_id = ?")
            params.append(practice_id)
        if document_id:
            conditions.append("document_id = ?")
            params.append(document_id)
        row = conn.execute(
            f"SELECT COUNT(*) AS total FROM rag_chunks WHERE {' AND '.join(conditions)}",
            params,
        ).fetchone()
        return int(row["total"] or 0) if row else 0

    def embed_pending_chunks(
        self,
        *,
        limit: int = 100,
        practice_id: str | None = None,
        document_id: str | None = None,
        _deadline: float | None = None,
    ) -> dict[str, Any]:
        provider = self._embedding_provider()
        settings = self._load_settings()
        if provider == embeddinggemma2.PROVIDER and not settings.enabled:
            return {"status": "disabled", "embedded": 0, "embedding_provider": provider}
        bootstrap: dict[str, Any] = {"status": "ready"}
        gateway = _gateway_embedding_locale() if provider == "ollama" else ""
        if gateway:
            limit = min(limit, 32)
        if provider == "ollama" and not gateway:
            bootstrap = self.bootstrap_runtime()
            if bootstrap.get("status") != "ready":
                return {"status": bootstrap.get("status"), "embedded": 0, "error": bootstrap.get("error")}
        embed_model = self._embedding_model_name(settings, str(bootstrap.get("embed_model") or ""))
        if not embed_model:
            return {"status": "error", "embedded": 0, "error": "Modello embedding non disponibile"}
        try:
            client = self._embedding_client(settings)
        except Exception as exc:
            return {"status": "error", "embedded": 0, "error": str(exc), "embedding_provider": provider}
        if provider == embeddinggemma2.PROVIDER:
            deadline = _deadline if _deadline is not None else time.monotonic() + 60
            with self._connect() as conn:
                from pct.rag_embedding_provenance import verified_for_embedding
                if time.monotonic() >= deadline:
                    return {"status": "pending", "embedded": 0, "invalid": 0,
                            "embedding_provider": provider, "embedding_model": embed_model,
                            "time_budget_reached": True,
                            "pending_remaining": self._pending_chunks_count(conn, practice_id=practice_id, document_id=document_id)}
                conditions = [local_embedding_index.pending_condition(conn)]
                params: list[Any] = [embeddinggemma2.MODEL]
                for name, value in (("practice_id", practice_id), ("document_id", document_id)):
                    if value:
                        conditions.append(f"c.{name}=?")
                        params.append(value)
                rows = [dict(row) for row in conn.execute(
                    f"SELECT c.*, d.sha256 AS document_sha256, d.parse_state FROM rag_chunks c "
                    f"JOIN rag_documents d ON d.id=c.document_id WHERE {' AND '.join(conditions)} "
                    "ORDER BY c.created_at LIMIT ?", [*params, min(limit, 128)],
                ).fetchall()]
                rows, excluded, changed = verified_for_embedding(
                    conn, rows, verifier=getattr(self, "source_verifier", None),
                )
                try:
                    result = local_embedding_index.build_chunks(
                        conn, rows, split=_bounded_text_parts, validate=_embedding_validation_reason,
                        client=client, deadline=deadline,
                    )
                except TimeoutError as exc:
                    self._invalidate_runtime_caches(practice_id=practice_id)
                    progress = getattr(exc, "embedding_progress", {})
                    return {**progress, "status": "pending", "embedded": int(progress.get("embedded", 0)),
                            "invalid": excluded + int(progress.get("invalid", 0)),
                            "embedding_provider": provider, "embedding_model": embed_model,
                            "time_budget_reached": True,
                            "pending_remaining": self._pending_chunks_count(conn, practice_id=practice_id, document_id=document_id)}
                result["invalid"] += excluded
                result["changed_source"] += changed
                result.update(status="ready", embedding_provider=provider,
                              embedding_model=embed_model, vector_dimensions=768,
                              pending_remaining=self._pending_chunks_count(conn, practice_id=practice_id, document_id=document_id))
                self._invalidate_runtime_caches(practice_id=practice_id)
                return result
        with self._connect() as conn:
            conditions = ["embedding_state = 'pending'"]
            params: list[Any] = []
            if practice_id:
                conditions.append("practice_id = ?")
                params.append(practice_id)
            if document_id:
                conditions.append("document_id = ?")
                params.append(document_id)
            params.append(limit)
            rows = [
                dict(row)
                for row in conn.execute(
                    f"""
                    SELECT id, document_id, text, metadata_json
                    FROM rag_chunks
                    WHERE {' AND '.join(conditions)}
                    ORDER BY created_at ASC
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
            ]
            if not rows:
                return {
                    "status": "ready",
                    "embedded": 0,
                    "invalid": 0,
                    "vector_dimensions": None,
                    "pending_remaining": 0,
                    "embedding_provider": provider,
                    "embedding_model": embed_model,
                }

            valid_rows: list[dict[str, Any]] = []
            invalid_reasons: list[dict[str, str]] = []
            for row in rows:
                reason = _embedding_validation_reason(row.get("text"))
                if reason is None:
                    valid_rows.append(row)
                    continue
                try:
                    metadata = json.loads(row.get("metadata_json") or "{}")
                except Exception:
                    metadata = {}
                metadata["embedding_validation"] = {
                    "status": "invalid",
                    "reason": reason,
                    "at": _now_iso(),
                }
                conn.execute(
                    """
                    UPDATE rag_chunks
                    SET embedding_state = 'invalid', embedding_json = NULL,
                        embedding_dimensions = NULL, embedding_provider = NULL,
                        embedding_model = NULL, metadata_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(metadata, ensure_ascii=False), _now_iso(), row["id"]),
                )
                invalid_reasons.append({"chunk_id": str(row["id"]), "reason": reason})

            if not valid_rows:
                conn.commit()
                return {
                    "status": "ready",
                    "embedded": 0,
                    "invalid": len(invalid_reasons),
                    "invalid_reasons": invalid_reasons,
                    "vector_dimensions": None,
                    "pending_remaining": self._pending_chunks_count(
                        conn, practice_id=practice_id, document_id=document_id
                    ),
                    "embedding_provider": provider,
                    "embedding_model": embed_model,
                }

            embed_result = client.embed_texts(str(embed_model), [str(row["text"] or "") for row in valid_rows])
            vectors = embed_result.get("embeddings") or []
            if len(vectors) != len(valid_rows):
                raise ValueError("Numero embeddings diverso dai chunk validi in pending")
            if gateway and any(len(vector) != 768 or not all(math.isfinite(x) for x in vector) for vector in vectors):
                raise ValueError("Il gateway locale ha restituito un vettore non valido.")
            touched_documents: set[str] = set()
            for idx, row in enumerate(valid_rows):
                vector = vectors[idx]
                conn.execute(
                    """
                    UPDATE rag_chunks
                    SET embedding_state = 'embedded',
                        embedding_json = ?,
                        embedding_dimensions = ?,
                        embedding_provider = ?,
                        embedding_model = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(vector), len(vector), provider, embed_model, _now_iso(), row["id"]),
                )
                if row.get("document_id"):
                    touched_documents.add(str(row["document_id"]))
            for touched_document_id in touched_documents:
                count_row = conn.execute(
                    "SELECT COUNT(*) AS total FROM rag_chunks WHERE document_id = ?",
                    (touched_document_id,),
                ).fetchone()
                conn.execute(
                    "UPDATE rag_documents SET chunk_count = ?, last_indexed_at = ?, updated_at = ? WHERE id = ?",
                    (int(count_row["total"] or 0), _now_iso(), _now_iso(), touched_document_id),
                )
            conn.commit()
            return {
                "status": "ready",
                "embedded": len(valid_rows),
                "invalid": len(invalid_reasons),
                "invalid_reasons": invalid_reasons,
                "vector_dimensions": len(vectors[0]) if vectors else None,
                "embedding_provider": provider,
                "embedding_model": embed_model,
                "pending_remaining": self._pending_chunks_count(
                    conn,
                    practice_id=practice_id,
                    document_id=document_id,
                ),
                "load_duration_ms": embed_result.get("load_duration"),
                "prompt_eval_count": embed_result.get("prompt_eval_count"),
                "eval_count": embed_result.get("eval_count"),
            }

    def embed_all_pending_chunks(
        self,
        *,
        practice_id: str | None = None,
        document_id: str | None = None,
        batch_size: int = 200,
        max_batches: int = 1000,
    ) -> dict[str, Any]:
        total_embedded = 0
        batches = 0
        vector_dimensions = None
        last_payload: dict[str, Any] = {"status": "ready", "embedded": 0}
        managed = self._embedding_provider() == embeddinggemma2.PROVIDER
        budget = {"_deadline": time.monotonic() + 60} if managed else {}
        for _ in range(max_batches):
            payload = self.embed_pending_chunks(
                limit=batch_size,
                practice_id=practice_id,
                document_id=document_id,
                **budget,
            )
            last_payload = dict(payload)
            status = str(payload.get("status") or "")
            if status != "ready":
                return {
                    **last_payload,
                    "embedded_total": total_embedded + int(payload.get("embedded") or 0),
                    "batches": batches + int(int(payload.get("embedded") or 0) > 0),
                }
            embedded = int(payload.get("embedded") or 0)
            if embedded <= 0 and not (managed and int(payload.get("invalid") or 0) > 0):
                break
            total_embedded += embedded
            batches += 1
            vector_dimensions = payload.get("vector_dimensions") or vector_dimensions
            if int(payload.get("pending_remaining") or 0) <= 0:
                break
        return {
            "status": "ready",
            "embedded": total_embedded,
            "embedded_total": total_embedded,
            "batches": batches,
            "vector_dimensions": vector_dimensions,
            "embedding_provider": last_payload.get("embedding_provider") or self._embedding_provider(),
            "embedding_model": last_payload.get("embedding_model"),
            "pending_remaining": int(last_payload.get("pending_remaining") or 0),
        }

    def reindex_fascicolo(self, fascicolo: Any, documents_dir: str, *, force: bool = False) -> dict[str, Any]:
        doc_result = self.index_fascicolo_documents(fascicolo, documents_dir, force=force)
        embed_result = self.embed_all_pending_chunks(
            practice_id=str(getattr(fascicolo, "id", "")) or None,
            batch_size=200,
            max_batches=1000,
        )
        return {
            "documents": doc_result,
            "embeddings": embed_result,
        }

    def _fts_rows(self, conn: sqlite3.Connection, query_text: str, practice_id: str | None, document_id: str | None, top_k: int) -> list[dict[str, Any]]:
        tokens = _extract_text_tokens(query_text)[:10]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{token}"' for token in tokens)
        conditions = ["rag_chunks_fts MATCH ?", "c.text NOT LIKE 'PCTENC%'"]
        params: list[Any] = [fts_query]
        generation_join = ""
        generation_fields = ""
        if embeddinggemma2.configured():
            # La ricerca testuale deve rispettare gli stessi esiti verificati
            # della semantica, senza ereditare stati del modello precedente.
            generation_join = """
                JOIN rag_documents d ON d.id=c.document_id
                JOIN rag_embedding_generations g ON g.chunk_id=c.id
            """
            generation_fields = ", g.text_sha256 AS generation_text_sha256"
            conditions.extend(["g.model = ?", "g.status = 'embedded'",
                               "d.parse_state = 'parsed'", "g.document_sha256 = d.sha256"])
            params.append(embeddinggemma2.MODEL)
        else:
            conditions.extend(["c.embedding_state != 'invalid'", f"length(c.text) <= {_RAG_MAX_CHUNK_CHARS}"])
        if practice_id:
            conditions.append("c.practice_id = ?")
            params.append(practice_id)
        if document_id:
            conditions.append("c.document_id = ?")
            params.append(document_id)
        sql = f"""
            SELECT
                c.id, c.document_id, c.practice_id, c.section_type, c.ordinal,
                c.page_from, c.page_to, c.text, c.metadata_json,
                bm25(rag_chunks_fts) AS bm25_score {generation_fields}
            FROM rag_chunks_fts
            JOIN rag_chunks AS c ON c.rowid = rag_chunks_fts.rowid
            {generation_join}
            WHERE {' AND '.join(conditions)}
            ORDER BY bm25_score ASC
            LIMIT ?
        """
        params.append(top_k * 3)
        rows = [dict(row) for row in conn.execute(sql, params).fetchall()]
        if generation_join:
            rows = [row for row in rows if row.pop("generation_text_sha256") == local_embedding_index.fingerprint(row["text"])]
        return rows

    def _vector_rows(
        self,
        conn: sqlite3.Connection,
        query_vector: list[float],
        practice_id: str | None,
        document_id: str | None,
        top_k: int,
        *,
        embedding_provider: str,
        embedding_model: str,
    ) -> list[dict[str, Any]]:
        if embedding_provider == embeddinggemma2.PROVIDER:
            if embedding_model != embeddinggemma2.MODEL or len(query_vector) != 768:
                return []
            return local_embedding_index.ranked_rows(
                conn, query_vector, practice_id=practice_id, document_id=document_id,
                limit=top_k * 3,
            )
        conditions = ["embedding_state = 'embedded'", "embedding_json IS NOT NULL", "text NOT LIKE 'PCTENC%'", f"length(text) <= {_RAG_MAX_CHUNK_CHARS}"]
        params: list[Any] = []
        if query_vector:
            conditions.append("embedding_dimensions = ?")
            params.append(len(query_vector))
        if embedding_provider in {"gemini", embeddinggemma2.PROVIDER}:
            conditions.append("embedding_provider = ?")
            params.append(embedding_provider)
            conditions.append("embedding_model = ?")
            params.append(embedding_model)
        else:
            conditions.append("(embedding_provider IS NULL OR embedding_provider = ?)")
            params.append(embedding_provider)
        if practice_id:
            conditions.append("practice_id = ?")
            params.append(practice_id)
        if document_id:
            conditions.append("document_id = ?")
            params.append(document_id)
        sql = f"""
            SELECT
                id, document_id, practice_id, section_type, ordinal,
                page_from, page_to, text, metadata_json, embedding_json
            FROM rag_chunks
            WHERE {' AND '.join(conditions)}
            ORDER BY updated_at DESC
            LIMIT ?
        """
        params.append(max(200, top_k * 40))
        rows: list[dict[str, Any]] = []
        for row in conn.execute(sql, params).fetchall():
            payload = dict(row)
            try:
                vector = json.loads(payload.pop("embedding_json") or "[]")
            except Exception:
                vector = []
            payload["vector_score"] = _cosine_similarity(query_vector, vector)
            rows.append(payload)
        rows.sort(key=lambda item: float(item.get("vector_score") or 0), reverse=True)
        return rows[: top_k * 3]

    def _document_titles(self, conn: sqlite3.Connection, document_ids: Iterable[str]) -> dict[str, str]:
        ids = [doc_id for doc_id in document_ids if doc_id]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        sql = f"SELECT id, title FROM rag_documents WHERE id IN ({placeholders})"
        return {str(row["id"]): str(row["title"] or "Documento") for row in conn.execute(sql, ids).fetchall()}

    def _citation_for_row(self, row: dict[str, Any], title: str) -> str:
        page_from = row.get("page_from")
        page_to = row.get("page_to")
        if page_from and page_to and page_from != page_to:
            page_label = f"pp. {page_from}-{page_to}"
        elif page_from or page_to:
            page_label = f"p. {page_from or page_to}"
        else:
            page_label = "pagina n.d."
        section_type = str(row.get("section_type") or "sezione").strip()
        return f"{title}, {page_label} · {section_type} · chunk {str(row.get('id', ''))[:8]}"

    def _authority_weight(self, row: dict[str, Any]) -> float:
        title = str(row.get("title") or "").lower()
        section_type = str(row.get("section_type") or "").lower()
        weight = 1.0
        if any(token in title for token in ("sentenza", "ordinanza", "decreto", "verbale", "provvedimento")):
            weight += 0.18
        if section_type in {"dispositivo", "conclusioni", "motivazione", "diritto"}:
            weight += 0.14
        if section_type == "allegati":
            weight -= 0.08
        return max(0.75, weight)

    def _keyword_overlap_score(self, query_text: str, row: dict[str, Any]) -> float:
        query_tokens = set(_extract_text_tokens(query_text)[:12])
        if not query_tokens:
            return 0.0
        haystack = " ".join(
            [
                str(row.get("title") or ""),
                str(row.get("text") or ""),
                str(row.get("metadata_json") or ""),
            ]
        )
        text_tokens = set(_extract_text_tokens(haystack))
        if not text_tokens:
            return 0.0
        return min(len(query_tokens & text_tokens) * 0.05, 0.25)

    def _rank_hybrid_rows(self, query_text: str, rows: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
        for row in rows:
            overlap_bonus = self._keyword_overlap_score(query_text, row)
            authority_multiplier = self._authority_weight(row)
            base_score = float(row.get("hybrid_score") or 0.0) + overlap_bonus
            row["hybrid_score"] = round(base_score * authority_multiplier, 6)
            row["keyword_overlap"] = round(overlap_bonus, 4)
            row["authority_weight"] = round(authority_multiplier, 4)
        return sorted(rows, key=lambda item: float(item.get("hybrid_score") or 0.0), reverse=True)[:top_k]

    def hybrid_search(
        self,
        query_text: str,
        *,
        practice_id: str | None = None,
        document_id: str | None = None,
        top_k: int = 8,
    ) -> list[dict[str, Any]]:
        normalized_query = str(query_text or "").strip()
        if not normalized_query:
            return []
        settings = self._load_settings()
        embedding_provider = self._embedding_provider()
        embed_model = self._embedding_model_name(settings)
        if embedding_provider == embeddinggemma2.PROVIDER and not settings.enabled:
            embed_model = ""
        cache_key = (
            normalized_query.lower(),
            str(practice_id or "").strip(),
            str(document_id or "").strip(),
            int(top_k or 8),
            embedding_provider,
            embed_model,
        )
        cached = self._cache_get(
            self._retrieval_cache,
            cache_key,
            ttl_seconds=_RETRIEVAL_CACHE_TTL_SECONDS,
        )
        if cached is not None:
            if embeddinggemma2.configured():
                from pct.rag_source_provenance import checked_rows
                with self._connect() as conn:
                    return checked_rows(conn, cached, verifier=getattr(self, "source_verifier", None), model=embed_model)
            return cached
        query_vector: list[float] = []
        load_duration = None
        prompt_eval_count = None
        if embed_model:
            try:
                client = self._embedding_client(settings)
                embedding_query = (
                    embeddinggemma2.query_text(normalized_query)
                    if embedding_provider == embeddinggemma2.PROVIDER else normalized_query
                )
                embed_result = client.embed_texts(embed_model, [embedding_query])
                query_vector = list(embed_result.get("embeddings") or [[]])[0]
                load_duration = embed_result.get("load_duration")
                prompt_eval_count = embed_result.get("prompt_eval_count")
            except Exception:
                query_vector = []
        with self._connect() as conn:
            text_rows = self._fts_rows(conn, normalized_query, practice_id, document_id, top_k)
            vector_rows = (
                self._vector_rows(
                    conn,
                    query_vector,
                    practice_id,
                    document_id,
                    top_k,
                    embedding_provider=embedding_provider,
                    embedding_model=str(embed_model or ""),
                )
                if query_vector
                else []
            )
            by_id: dict[str, dict[str, Any]] = {}
            for index, row in enumerate(vector_rows):
                item = by_id.setdefault(str(row["id"]), dict(row))
                item["hybrid_score"] = float(item.get("hybrid_score") or 0.0) + (1.0 / (61 + index))
                item["vector_score"] = row.get("vector_score")
            for index, row in enumerate(text_rows):
                item = by_id.setdefault(str(row["id"]), dict(row))
                item["hybrid_score"] = float(item.get("hybrid_score") or 0.0) + (1.0 / (61 + index))
                item["text_score"] = row.get("bm25_score")
            document_titles = self._document_titles(conn, [row.get("document_id") for row in by_id.values()])
            for row in by_id.values():
                row["title"] = document_titles.get(str(row.get("document_id")), "Documento")
            candidates = list(by_id.values())
            if embeddinggemma2.configured():
                from pct.rag_source_provenance import checked_rows
                candidates = checked_rows(conn, candidates, verifier=getattr(self, "source_verifier", None), model=embed_model)
            ordered = self._rank_hybrid_rows(normalized_query, candidates, top_k)
            for row in ordered:
                row["citation"] = self._citation_for_row(row, str(row.get("title") or "Documento"))
            conn.execute(
                """
                INSERT INTO rag_query_logs (
                    id, query_text, query_type, top_k, duration_ms, load_duration_ms,
                    prompt_eval_count, eval_count, retrieved_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    normalized_query,
                    "hybrid",
                    top_k,
                    None,
                    load_duration,
                    prompt_eval_count,
                    None,
                    json.dumps([row["id"] for row in ordered], ensure_ascii=False),
                    _now_iso(),
                ),
            )
            conn.commit()
            return self._cache_set(self._retrieval_cache, cache_key, ordered)

    def _fascicolo_rag_top_k(self, fascicolo: Any) -> int:
        document_count = len(list(getattr(fascicolo, "documenti", []) or []))
        return max(24, min(160, max(document_count, 1) * 4))

    def _summarize_scadenze(self, scadenze: Iterable[Any]) -> list[str]:
        rows: list[str] = []
        for item in list(scadenze or []):
            titolo = _clean_spaces(getattr(item, "titolo", "") or getattr(item, "descrizione", ""))
            data = getattr(item, "data_scadenza", "") or getattr(item, "data", "")
            stato = getattr(item, "stato", "")
            rows.append(f"- {titolo or 'Scadenza'} · {data} · {getattr(stato, 'value', stato) or 'n.d.'}")
        return rows

    def _summarize_apps(self, apps: Iterable[Any]) -> list[str]:
        rows: list[str] = []
        for item in list(apps or []):
            titolo = _clean_spaces(getattr(item, "titolo", "") or getattr(item, "descrizione", ""))
            data = getattr(item, "data_ora", "") or getattr(item, "data", "")
            luogo = _clean_spaces(getattr(item, "luogo", ""))
            label = f"- {titolo or 'Appuntamento'} · {data}"
            if luogo:
                label += f" · {luogo}"
            rows.append(label)
        return rows

    def _summarize_documenti(self, fascicolo: Any) -> list[str]:
        rows: list[str] = []
        for index, doc in enumerate(list(getattr(fascicolo, "documenti", []) or []), start=1):
            nome = _clean_spaces(getattr(doc, "nome", "") or getattr(doc, "titolo", "")) or "Documento"
            tipo = getattr(getattr(doc, "tipo", ""), "value", getattr(doc, "tipo", ""))
            data = _clean_spaces(getattr(doc, "data_documento", "") or getattr(doc, "data_caricamento", ""))
            deposito = _clean_spaces(getattr(doc, "id_deposito_pct", ""))
            bits = [f"- {index}. {nome}", f"tipo {tipo or 'n.d.'}"]
            if data:
                bits.append(f"data {data}")
            if deposito:
                bits.append(f"deposito {deposito}")
            rows.append(" · ".join(bits))
        return rows

    def _workspace_row_label(self, item: Any) -> str:
        if isinstance(item, dict):
            fields = [
                item.get("titolo"),
                item.get("title"),
                item.get("nome"),
                item.get("tipo_atto"),
                item.get("tipo"),
                item.get("descrizione"),
                item.get("note"),
                item.get("data"),
                item.get("data_ora"),
                item.get("timestamp"),
            ]
        else:
            tipo = getattr(getattr(item, "tipo", ""), "value", getattr(item, "tipo", ""))
            fields = [
                getattr(item, "titolo", ""),
                getattr(item, "nome", ""),
                getattr(item, "tipo_atto", ""),
                tipo,
                getattr(item, "descrizione", ""),
                getattr(item, "note", ""),
                getattr(item, "data", ""),
                getattr(item, "data_ora", ""),
                getattr(item, "timestamp", ""),
            ]
        return " · ".join(_unique_strings(fields))

    def _workspace_section_lines(self, label: str, rows: Iterable[Any]) -> list[str]:
        items = list(rows or [])
        if not items:
            return []
        lines = [f"{label} ({len(items)}):"]
        for index, item in enumerate(items, start=1):
            summary = self._workspace_row_label(item)
            if summary:
                lines.append(f"- {index}. {summary}")
        return lines

    def _workspace_inventory_lines(self, workspace: dict[str, Any] | None) -> list[str]:
        if not workspace:
            return []
        lines: list[str] = []
        counts = dict(workspace.get("counts") or {})
        if counts:
            lines.append(
                "Conteggi sezioni fascicolo: "
                + ", ".join(f"{key}={value}" for key, value in counts.items())
            )
        section_map = [
            ("Attivita processuali", workspace.get("attivita_processuali") or []),
            ("Udienze da attivita", workspace.get("udienze_attivita") or []),
            ("Provvedimenti/udienze da depositi", workspace.get("udienze_depositi") or []),
            ("Scadenze fascicolo", workspace.get("scadenze") or []),
            ("Appuntamenti/udienze agenda", workspace.get("appuntamenti") or []),
            ("Comunicazioni cancelleria da attivita", workspace.get("comunicazioni_attivita") or []),
            ("Comunicazioni cancelleria da depositi", workspace.get("comunicazioni_depositi") or []),
            ("Istanze da documenti", workspace.get("istanze_documenti") or []),
            ("Istanze da depositi", workspace.get("istanze_depositi") or []),
        ]
        for label, rows in section_map:
            lines.extend(self._workspace_section_lines(label, rows))
        return lines

    def _rag_coverage_lines(self, fascicolo: Any, rag_rows: list[dict[str, Any]]) -> list[str]:
        total_documents = len(list(getattr(fascicolo, "documenti", []) or []))
        if not rag_rows:
            return [
                f"Inventario completo documenti: {total_documents}.",
                "Estratti RAG selezionati: 0. Se servono fatti documentali, dichiarare il limite senza riempire i vuoti.",
            ]
        doc_labels: dict[str, int] = {}
        for row in rag_rows:
            label = _clean_spaces(row.get("title") or row.get("document_id") or "Documento")
            doc_labels[label] = doc_labels.get(label, 0) + 1
        ordered = sorted(doc_labels.items(), key=lambda item: item[1], reverse=True)
        preview = ", ".join(f"{label} ({count})" for label, count in ordered[:8])
        return [
            f"Inventario completo documenti: {total_documents}.",
            f"Estratti RAG selezionati: {len(rag_rows)} chunk da {len(doc_labels)} documenti.",
            f"Documenti piu' richiamati dagli estratti: {preview}.",
            "Regola: l'inventario dice quali documenti esistono; gli estratti RAG dicono quali passaggi puoi citare testualmente.",
        ]

    def _compact_citations(self, rag_rows: list[dict[str, Any]], *, max_items: int = 18) -> list[str]:
        citations: list[str] = []
        seen: set[tuple[str, str, str, str, str]] = set()
        for row in rag_rows:
            citation = _clean_spaces(row.get("citation"))
            if not citation:
                continue
            key = (
                _clean_spaces(row.get("document_id") or row.get("title") or citation.split(",")[0]).casefold(),
                _clean_spaces(row.get("page_from")),
                _clean_spaces(row.get("page_to")),
                _clean_spaces(row.get("section_type")).casefold(),
                _clean_spaces(row.get("citation")).split("· chunk", 1)[0].casefold(),
            )
            if key in seen:
                continue
            seen.add(key)
            citations.append(citation)
            if len(citations) >= max_items:
                break
        return citations

    def _structured_response_requirements(self) -> list[str]:
        return [
            "Schema obbligatorio per l'analisi del fascicolo:",
            "1. Quadro del fascicolo",
            "2. Fatti provati dagli atti",
            "3. Snodi processuali e documentali",
            "4. Warning operativi",
            "5. Prossimi passi",
            "6. Fonti usate",
            "Regole di qualita' della risposta:",
            "- Non aprire con frasi meta come 'Ok, ecco', 'Ecco una revisione', 'Spero che sia utile' o simili.",
            "- Non scrivere placeholder o ipotesi tra parentesi come '(Assumendo che...)', '(Se applicabile)' o '[specificare]'.",
            "- Ogni fatto processuale deve essere collegato a un documento o dichiarato come dato di inventario non testuale.",
            "- Se una circostanza non emerge dagli estratti, scrivi 'non emerge dagli estratti disponibili' invece di inventarla.",
            "- Nella sezione 'Fatti provati dagli atti' usa frasi tipo: 'Da <documento> risulta che ...'.",
            "- Nella sezione 'Fonti usate' elenca solo le fonti realmente richiamate nella risposta, senza ripetere chunk duplicati.",
            "- Nella sezione 'Warning operativi' segnala dati mancanti, verifiche residue, incoerenze e rischi processuali.",
            "- Nella sezione 'Prossimi passi' proponi azioni concrete, ordinate per priorita e collegate al fascicolo.",
        ]

    def _fascicolo_snapshot(
        self,
        *,
        fascicolo: Any,
        workspace: dict[str, Any] | None,
        intelligenza: dict[str, Any] | None,
        apps: Iterable[Any],
        scadenze: Iterable[Any],
    ) -> dict[str, Any]:
        snapshot_key = f"{str(getattr(fascicolo, 'id', '') or '')}:fascicolo"
        cached = self._cache_get(
            self._snapshot_cache,
            snapshot_key,
            ttl_seconds=_SNAPSHOT_CACHE_TTL_SECONDS,
        )
        if cached is not None:
            return cached
        documenti = list(getattr(fascicolo, "documenti", []) or [])
        scadenze_rows = list(scadenze or [])
        apps_rows = list(apps or [])
        risks: list[str] = []
        missing: list[str] = []
        if not documenti:
            missing.append("Mancano documenti indicizzati o allegati leggibili nel fascicolo.")
        if not scadenze_rows:
            missing.append("Non risultano scadenze presidiate nel fascicolo.")
        if not apps_rows:
            missing.append("Non risultano appuntamenti o udienze collegati.")
        if not list((intelligenza or {}).get("giurisprudenza") or []):
            risks.append("Manca ancora una giurisprudenza mirata da collegare alla strategia difensiva.")
        for item in scadenze_rows:
            titolo = _clean_spaces(getattr(item, "titolo", ""))
            giorni = getattr(item, "giorni_alla_scadenza", None)
            if giorni is not None and giorni <= 3:
                risks.append(f"Scadenza ravvicinata: {titolo or 'adempimento'} entro {giorni} giorni.")
        snapshot = {
            "generated_at": _now_iso(),
            "documenti_chiave": [
                _clean_spaces(getattr(doc, "nome", "") or getattr(doc, "titolo", ""))
                for doc in documenti
                if _clean_spaces(getattr(doc, "nome", "") or getattr(doc, "titolo", ""))
            ],
            "rischi_aperti": _unique_strings(risks),
            "cosa_manca": _unique_strings(missing),
            "prossime_azioni": _unique_strings(
                list((intelligenza or {}).get("next_actions") or [])
                + list((workspace or {}).get("prossime_azioni") or [])
                + list((workspace or {}).get("azioni") or [])
            ),
        }
        return self._cache_set(self._snapshot_cache, snapshot_key, snapshot)

    def _workspace_snapshot(self, overview: dict[str, Any]) -> dict[str, Any]:
        summary = dict(overview.get("summary") or {})
        actions = list(overview.get("actions") or [])
        fascicoli_hot = list(overview.get("fascicoli_hot") or [])
        snapshot_key = "workspace:overview"
        cached = self._cache_get(
            self._snapshot_cache,
            snapshot_key,
            ttl_seconds=_SNAPSHOT_CACHE_TTL_SECONDS,
        )
        if (
            cached is not None
            and cached.get("summary") == summary
            and cached.get("actions") == actions
            and cached.get("fascicoli_hot") == fascicoli_hot
        ):
            return cached
        urgent_deadlines = list(overview.get("urgent_deadlines") or [])[:4]
        upcoming_appointments = list(overview.get("upcoming_appointments") or [])[:4]
        snapshot = {
            "generated_at": _now_iso(),
            "summary": summary,
            "actions": actions,
            "fascicoli_hot": fascicoli_hot,
            "priorita_giornata": [
                str(item.get("title") or "").strip()
                for item in actions[:4]
                if str(item.get("title") or "").strip()
            ],
            "scadenze_critiche": [
                str(getattr(item, "titolo", "") or item.get("titolo") or "").strip()
                for item in urgent_deadlines
                if str(getattr(item, "titolo", "") or item.get("titolo") or "").strip()
            ],
            "appuntamenti_chiave": [
                str(getattr(item, "titolo", "") or item.get("titolo") or "").strip()
                for item in upcoming_appointments
                if str(getattr(item, "titolo", "") or item.get("titolo") or "").strip()
            ],
        }
        return self._cache_set(self._snapshot_cache, snapshot_key, snapshot)

    def _prompt_for_fascicolo(
        self,
        *,
        fascicolo: Any,
        question: str,
        workspace: dict[str, Any] | None,
        intelligenza: dict[str, Any] | None,
        apps: Iterable[Any],
        scadenze: Iterable[Any],
        rag_rows: list[dict[str, Any]],
        snapshot: dict[str, Any] | None = None,
        rag_context_override: str | None = None,
    ) -> str:
        fascicolo_lines = [
            f"ID fascicolo: {getattr(fascicolo, 'id', '')}",
            f"Titolo: {getattr(fascicolo, 'titolo', '')}",
            f"Oggetto: {getattr(fascicolo, 'oggetto', '')}",
            f"Tribunale/ufficio: {getattr(fascicolo, 'tribunale', '')}",
            f"Numero RG: {getattr(fascicolo, 'numero_rg', '')}",
            f"Anno RG: {getattr(fascicolo, 'anno_rg', '')}",
            f"Controparte: {getattr(fascicolo, 'controparte', '')}",
            f"Stato: {getattr(getattr(fascicolo, 'stato', ''), 'value', getattr(fascicolo, 'stato', ''))}",
            f"Tipo: {getattr(getattr(fascicolo, 'tipo', ''), 'value', getattr(fascicolo, 'tipo', ''))}",
        ]
        document_lines = self._summarize_documenti(fascicolo)
        if document_lines:
            fascicolo_lines.append(f"Inventario documenti fascicolo ({len(document_lines)}):")
            fascicolo_lines.extend(document_lines)
        if workspace:
            prossime = workspace.get("prossime_azioni") or workspace.get("azioni") or []
            if prossime:
                fascicolo_lines.append("Azioni operative:")
                fascicolo_lines.extend(f"- {str(item)}" for item in prossime)
            workspace_inventory = self._workspace_inventory_lines(workspace)
            if workspace_inventory:
                fascicolo_lines.append("Inventario sezioni del fascicolo:")
                fascicolo_lines.extend(workspace_inventory)
        if intelligenza:
            evidenze = intelligenza.get("evidenze") or intelligenza.get("alert") or []
            if evidenze:
                fascicolo_lines.append("Alert intelligenti:")
                fascicolo_lines.extend(f"- {str(item)}" for item in evidenze)
            giuri = intelligenza.get("giurisprudenza_suggerita") or intelligenza.get("giurisprudenza") or []
            if giuri:
                fascicolo_lines.append("Giurisprudenza suggerita:")
                for row in giuri:
                    fascicolo_lines.append(
                        f"- {row.get('autorita') or row.get('authority') or 'Giurisprudenza'} · "
                        f"{row.get('numero') or row.get('decision_number') or ''} · "
                        f"{row.get('titolo') or row.get('title') or row.get('massima') or ''}"
                    )
        app_lines = self._summarize_apps(apps)
        if app_lines:
            fascicolo_lines.append("Agenda collegata:")
            fascicolo_lines.extend(app_lines)
        scadenza_lines = self._summarize_scadenze(scadenze)
        if scadenza_lines:
            fascicolo_lines.append("Scadenziario collegato:")
            fascicolo_lines.extend(scadenza_lines)
        if snapshot:
            if snapshot.get("documenti_chiave"):
                fascicolo_lines.append("Documenti chiave snapshot:")
                fascicolo_lines.extend(f"- {item}" for item in snapshot.get("documenti_chiave") or [])
            if snapshot.get("rischi_aperti"):
                fascicolo_lines.append("Rischi aperti snapshot:")
                fascicolo_lines.extend(f"- {item}" for item in snapshot.get("rischi_aperti") or [])
            if snapshot.get("cosa_manca"):
                fascicolo_lines.append("Cosa manca snapshot:")
                fascicolo_lines.extend(f"- {item}" for item in snapshot.get("cosa_manca") or [])
            if snapshot.get("prossime_azioni"):
                fascicolo_lines.append("Prossime azioni snapshot:")
                fascicolo_lines.extend(f"- {item}" for item in snapshot.get("prossime_azioni") or [])
        context = "\n".join(line for line in fascicolo_lines if _clean_spaces(line))
        rag_coverage = "\n".join(self._rag_coverage_lines(fascicolo, rag_rows))
        blocks = [f"[Fonte {idx + 1}] {row.get('citation')}\n{row.get('text')}" for idx, row in enumerate(rag_rows)]
        rag_context = rag_context_override if rag_context_override is not None else (
            "\n\n---\n\n".join(blocks) or "Nessun documento indicizzato rilevante."
        )
        return "\n".join(
            [
                "Sei l'assistente locale operativo di IUSENTRA per studi legali italiani.",
                "Rispondi in italiano, con taglio pratico e professionale.",
                "Usa solo il contesto fornito. Se il contesto non basta, dichiaralo chiaramente.",
                "Non inventare norme, date, esiti o documenti mancanti.",
                "Se citi documenti, usa le citazioni fornite nel contesto.",
                "La risposta deve sembrare un'analisi di studio, non una bozza generica o una revisione del prompt.",
                "Non elencare categorie astratte di fonti normative se non sono presenti negli estratti.",
                "",
                "Domanda utente:",
                question.strip(),
                "",
                "Contesto fascicolo:",
                context,
                "",
                "Copertura RAG e inventario:",
                rag_coverage,
                "",
                "Contesto documentale RAG:",
                rag_context,
                "",
                *self._structured_response_requirements(),
            ]
        )

    def prepare_fascicolo_query(
        self,
        *,
        fascicolo: Any,
        documents_dir: str,
        question: str,
        apps: Iterable[Any] | None = None,
        scadenze: Iterable[Any] | None = None,
        workspace: dict[str, Any] | None = None,
        intelligenza: dict[str, Any] | None = None,
        auto_index: bool | None = None,
    ) -> dict[str, Any]:
        settings = self._load_settings()
        requested_auto_index = settings.auto_index_documents if auto_index is None else bool(auto_index)
        practice_id = str(getattr(fascicolo, "id", ""))
        # La preparazione della UI consulta esclusivamente l'indice immutabile:
        # non riapre file e non avvia backfill. L'indicizzazione incrementale
        # resta un lavoro autonomo e tracciabile.
        indexing = {
            "status": "deferred",
            "reason": "Indice RAG consultato senza riaprire i documenti.",
            "requested_auto_index": requested_auto_index,
            "next_action": "scheduled_incremental_index",
        }
        embedding = {
            "status": "deferred",
            "reason": "Nessun backfill embedding viene avviato dalla richiesta UI.",
            "next_action": "scheduled_incremental_index",
        }
        snapshot = self._fascicolo_snapshot(
            fascicolo=fascicolo,
            workspace=workspace,
            intelligenza=intelligenza,
            apps=apps or [],
            scadenze=scadenze or [],
        )
        rag_rows = self.hybrid_search(
            question,
            practice_id=practice_id,
            top_k=self._fascicolo_rag_top_k(fascicolo),
        )
        prompt_args = dict(
            fascicolo=fascicolo,
            question=question,
            workspace=workspace,
            intelligenza=intelligenza,
            apps=apps or [],
            scadenze=scadenze or [],
            rag_rows=rag_rows,
            snapshot=snapshot,
        )
        prompt = self._prompt_for_fascicolo(**prompt_args)
        return {
            "ok": True,
            "query_type": "fascicolo_ai",
            "question": question,
            "prompt": prompt,
            # Per la lettura a parti: lo stesso prompt con gli estratti al posto del segnaposto.
            "prompt_template": self._prompt_for_fascicolo(**prompt_args, rag_context_override=_SEGNAPOSTO_ESTRATTI),
            "prompt_blocks": [f"[Fonte {idx + 1}] {row.get('citation')}\n{row.get('text')}" for idx, row in enumerate(rag_rows)],
            "sources": rag_rows,
            "citations": self._compact_citations(rag_rows),
            "indexing": indexing,
            "embedding": embedding,
            "snapshot": snapshot,
        }

    def _prompt_for_workspace(
        self,
        *,
        question: str,
        overview: dict[str, Any],
        rag_rows: list[dict[str, Any]],
        snapshot: dict[str, Any] | None = None,
    ) -> str:
        focus_lines = [
            f"Scadenze urgenti: {len(overview.get('scadenze_urgenti') or [])}",
            f"Appuntamenti imminenti: {len(overview.get('appuntamenti_imminenti') or [])}",
            f"Fascicoli hot: {len(overview.get('fascicoli_urgenti') or [])}",
        ]
        patron = overview.get("patrono_studio") or {}
        if patron:
            focus_lines.append(
                f"Patrono studio: {patron.get('label') or patron.get('patron_name') or ''} · "
                f"{patron.get('status_label') or patron.get('status') or ''}"
            )
        sync_profiles = overview.get("calendar_sync") or overview.get("sincronizzazioni") or []
        if sync_profiles:
            focus_lines.append(f"Profili agenda sincronizzati: {len(sync_profiles)}")
        if snapshot:
            if snapshot.get("priorita_giornata"):
                focus_lines.append("Priorita di giornata:")
                focus_lines.extend(f"- {item}" for item in snapshot.get("priorita_giornata") or [])
            if snapshot.get("scadenze_critiche"):
                focus_lines.append("Scadenze critiche snapshot:")
                focus_lines.extend(f"- {item}" for item in snapshot.get("scadenze_critiche") or [])
            if snapshot.get("appuntamenti_chiave"):
                focus_lines.append("Appuntamenti chiave snapshot:")
                focus_lines.extend(f"- {item}" for item in snapshot.get("appuntamenti_chiave") or [])
        rag_context = "\n\n---\n\n".join(
            f"[Fonte {idx + 1}] {row.get('citation')}\n{row.get('text')}"
            for idx, row in enumerate(rag_rows)
        ) or "Nessun documento indicizzato rilevante."
        return "\n".join(
            [
                "Sei l'assistente operativo locale di IUSENTRA.",
                "Aiuti lo studio a coordinare agenda, scadenziario, fascicoli e documenti.",
                "Usa solo il contesto disponibile. Se serve altro, dillo.",
                "",
                f"Domanda: {question.strip()}",
                "",
                "Quadro operativo:",
                "\n".join(focus_lines),
                "",
                "Contesto documentale RAG:",
                rag_context,
                "",
                "Rispondi con priorità pratiche, rischi e prossimi passi.",
                "Chiudi con una sezione 'Fonti'.",
            ]
        )

    def prepare_workspace_query(
        self,
        *,
        question: str,
        overview: dict[str, Any],
    ) -> dict[str, Any]:
        rag_rows = self.hybrid_search(question, top_k=24)
        snapshot = self._workspace_snapshot(overview)
        prompt = self._prompt_for_workspace(
            question=question,
            overview=overview,
            rag_rows=rag_rows,
            snapshot=snapshot,
        )
        return {
            "ok": True,
            "query_type": "workspace_ai",
            "question": question,
            "prompt": prompt,
            "sources": rag_rows,
            "citations": [row.get("citation") for row in rag_rows if row.get("citation")],
            "snapshot": snapshot,
        }

    def _complete_prepared_query(
        self,
        *,
        prepared: dict[str, Any],
        runtime: dict[str, Any],
        keep_alive: str,
    ) -> dict[str, Any]:
        client = self._ollama_client(self._load_settings())
        chat_model = str(runtime.get("chat_model") or self._active_model("chat") or "")
        started = time.time()
        prompt, lettura = _prompt_entro_il_contesto(client, chat_model, prepared, keep_alive=keep_alive)
        response = _genera_risposta_completa(client, chat_model, prompt, keep_alive=keep_alive)
        answer = str(response.get("response") or "").strip()
        if str(prepared.get("query_type") or "") == "fascicolo_ai":
            answer = self._polish_fascicolo_answer(answer)
        if lettura.get("nota"):
            answer = f"{answer}\n\n_{lettura['nota']}_".strip()
        duration_ms = int((time.time() - started) * 1000)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO rag_query_logs (
                    id, query_text, query_type, top_k, duration_ms, load_duration_ms,
                    prompt_eval_count, eval_count, retrieved_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    str(prepared.get("question") or ""),
                    str(prepared.get("query_type") or "rag_query"),
                    len(prepared.get("sources") or []),
                    duration_ms,
                    response.get("load_duration"),
                    response.get("prompt_eval_count"),
                    response.get("eval_count"),
                    json.dumps([row.get("id") for row in prepared.get("sources") or []], ensure_ascii=False),
                    _now_iso(),
                ),
            )
            conn.commit()
        return {
            "ok": True,
            "status": "ready",
            "answer": answer,
            "sources": prepared.get("sources") or [],
            "citations": prepared.get("citations") or [],
            "runtime": runtime,
            "indexing": prepared.get("indexing"),
            "embedding": prepared.get("embedding"),
            "lettura": lettura,
        }

    def _polish_fascicolo_answer(self, answer: str) -> str:
        text = str(answer or "").strip()
        if not text:
            return text

        lines = text.splitlines()
        while lines and not _clean_spaces(lines[0]):
            lines.pop(0)
        if lines and re.match(
            r"^\s*(ok[,.;:]?\s*)?(ecco|di seguito)\b.*\b(revisione|risposta|struttura|analisi)\b.*$",
            lines[0],
            re.IGNORECASE,
        ):
            lines.pop(0)
            while lines and not _clean_spaces(lines[0]):
                lines.pop(0)

        cleaned = "\n".join(lines).strip()
        cut_patterns = [
            r"\n\s*-{3,}\s*\n\s*\*{0,2}Modifiche principali\b",
            r"\n\s*\*{0,2}Modifiche principali\b",
            r"\n\s*Spero che\b",
        ]
        cut_at: int | None = None
        for pattern in cut_patterns:
            match = re.search(pattern, cleaned, flags=re.IGNORECASE)
            if match and (cut_at is None or match.start() < cut_at):
                cut_at = match.start()
        if cut_at is not None:
            cleaned = cleaned[:cut_at].rstrip()

        filtered_lines = [
            line
            for line in cleaned.splitlines()
            if not re.match(r"^\s*Spero che\b", line, flags=re.IGNORECASE)
            and not re.match(r"^\s*Come richiesto\b", line, flags=re.IGNORECASE)
        ]
        return "\n".join(filtered_lines).strip()

    def ask_fascicolo(
        self,
        *,
        fascicolo: Any,
        documents_dir: str,
        question: str,
        apps: Iterable[Any] | None = None,
        scadenze: Iterable[Any] | None = None,
        workspace: dict[str, Any] | None = None,
        intelligenza: dict[str, Any] | None = None,
        auto_index: bool | None = None,
    ) -> dict[str, Any]:
        bootstrap = self.bootstrap_runtime()
        if bootstrap.get("status") != "ready":
            return {
                "ok": False,
                "status": bootstrap.get("status"),
                "errore": bootstrap.get("error") or "AI locale non pronta",
                "sources": [],
                "citations": [],
                "answer": "",
            }
        settings = self._load_settings()
        prepared = self.prepare_fascicolo_query(
            fascicolo=fascicolo,
            documents_dir=documents_dir,
            question=question,
            apps=apps or [],
            scadenze=scadenze or [],
            workspace=workspace,
            intelligenza=intelligenza,
            auto_index=auto_index,
        )
        return self._complete_prepared_query(prepared=prepared, runtime=bootstrap, keep_alive=settings.keep_alive)

    def ask_workspace(
        self,
        *,
        question: str,
        overview: dict[str, Any],
    ) -> dict[str, Any]:
        bootstrap = self.bootstrap_runtime()
        if bootstrap.get("status") != "ready":
            return {
                "ok": False,
                "status": bootstrap.get("status"),
                "errore": bootstrap.get("error") or "AI locale non pronta",
                "sources": [],
                "citations": [],
                "answer": "",
            }
        settings = self._load_settings()
        prepared = self.prepare_workspace_query(question=question, overview=overview)
        return self._complete_prepared_query(prepared=prepared, runtime=bootstrap, keep_alive=settings.keep_alive)

    @staticmethod
    def _maintenance_embed_budget() -> tuple[int, int]:
        """Budget embedding per tick di manutenzione (il backlog scala in più giri).

        Il tick gira ogni mezz'ora sul worker scheduler: senza budget un arretrato
        grande occupa per decine di minuti CPU, RAM e Ollama dello stesso host che
        serve l'app (il vecchio default 250 × 1000 = 250k chunk in un giro solo).
        """

        def _env_positive(name: str, default: int) -> int:
            try:
                value = int(str(os.getenv(name, "") or "").strip() or default)
            except (TypeError, ValueError):
                return default
            return value if value > 0 else default

        return (
            _env_positive("PCT_LOCAL_AI_EMBED_BATCH_SIZE", 100),
            _env_positive("PCT_LOCAL_AI_EMBED_MAX_BATCHES", 40),
        )

    def scheduled_maintenance(self, fascicoli_gestore: Any | None = None, documents_dir: str | None = None) -> dict[str, Any]:
        if self._embedding_provider() == "ollama" and _gateway_embedding_locale():
            batch_size, max_batches = self._maintenance_embed_budget()
            embeddings = self.embed_all_pending_chunks(
                batch_size=min(batch_size, 32), max_batches=min(max_batches, 4),
            )
            return {"status": embeddings.get("status"), "indexed": 0, "embeddings": embeddings}
        bootstrap = self.bootstrap_runtime()
        if bootstrap.get("status") != "ready":
            return {"status": bootstrap.get("status"), "error": bootstrap.get("error")}
        indexed_total = 0
        error_total = 0
        if fascicoli_gestore and documents_dir and self._load_settings().auto_index_documents:
            try:
                fascicoli = list(fascicoli_gestore.tutti())
                for fascicolo in fascicoli:
                    outcome = self.index_fascicolo_documents(fascicolo, documents_dir)
                    indexed_total += int(outcome.get("indexed") or 0)
                    error_total += len(outcome.get("errors") or [])
            except Exception as exc:
                return {"status": "error", "error": str(exc)}
        batch_size, max_batches = self._maintenance_embed_budget()
        embeddings = self.embed_all_pending_chunks(batch_size=batch_size, max_batches=max_batches)
        return {
            "status": "ready",
            "indexed": indexed_total,
            "index_errors": error_total,
            "embeddings": embeddings,
        }


__all__ = [
    "LocalAIService",
    "LocalAiSettings",
    "OllamaHttpClient",
    "strip_api_suffix",
]
