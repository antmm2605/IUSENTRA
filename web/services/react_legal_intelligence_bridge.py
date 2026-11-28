"""Dati consultabili per le pagine di ricerca legale."""

from __future__ import annotations

import copy
import os
import re
import threading
import time
from functools import lru_cache
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from pct.legal_relevance import is_catalog_only_legal_summary, is_low_value_public_legal_record
from pct.legal_update_batch_runner import LegalUpdateJobConfig
from pct.legal_update_autofetch import (
    LEGAL_SOURCE_QUALITY_QUESTIONS,
    LEGAL_UPDATE_PROGRESSIVE_ITEM_TIMEOUT_SECONDS,
    LEGAL_UPDATE_PROGRESSIVE_PUBLISH_MAX_ITEMS,
    LEGAL_UPDATE_PROGRESSIVE_SOURCE_BUDGET,
    LegalAutoFetchConfig,
    build_legal_update_operational_monitor,
)
from pct.template_atti_legal_sources import (
    LAST_VERIFIED_AT as TEMPLATE_ATTI_SOURCES_VERIFIED_AT,
    REGISTRY_VERSION as TEMPLATE_ATTI_SOURCES_REGISTRY_VERSION,
    TEMPLATE_ATTI_LEGAL_SOURCES,
    template_atti_source_registry_summary,
)
from pct.guida_pratica.web_enrichment import (
    SOURCE_LIBRARY as GUIDA_PRATICA_WEB_SOURCE_LIBRARY,
    VERIFIED_ON as GUIDA_PRATICA_WEB_VERIFIED_ON,
)
from pct.legal_practice_research_matrix import (
    LEGAL_PRACTICE_RESEARCH_MATRIX,
    LEGAL_NOMINAL_REFERENCE_LIBRARY,
    legal_practice_research_summary,
)
from web.services.lex_studio_knowledge_status import (
    LEGAL_AGENT_FOCUS,
    build_advanced_ai_section,
    build_lex_agent_metric,
    build_lex_operational_section,
)

try:
    from lex.research.privacy_safe_query_rewriter import rewrite_query_for_legal_research as _rewrite_query_for_legal_research
    from lex.research.public_legal_research_gateway import run_public_legal_research as _run_public_legal_research
except Exception:  # pragma: no cover - la UI deve degradare senza bloccare la shell
    _rewrite_query_for_legal_research = None
    _run_public_legal_research = None

try:
    from lex.retrieval.official_sources_retriever import (
        official_archive_snapshot as _official_archive_snapshot,
        search_gazzetta as _search_gazzetta,
        search_normattiva as _search_normattiva,
    )
except Exception:  # pragma: no cover - gli archivi ufficiali sono opzionali in test/local
    _official_archive_snapshot = None
    _search_gazzetta = None
    _search_normattiva = None

try:
    from web.services.legal_official_context import build_official_context as _build_official_context
except Exception:  # pragma: no cover - la pagina resta consultabile anche senza lettura web
    _build_official_context = None

try:
    from scripts.audit_legal_source_delivery import build_audit as _build_legal_source_delivery_audit
except Exception:  # pragma: no cover - il catalogo fonti resta opzionale se lo script non è importabile
    _build_legal_source_delivery_audit = None


_PST_MEDIAZIONE_RECOVERY_URL = (
    "https://pst.giustizia.it/PST/page/it/"
    "ripristinati_registro_organismi_di_mediazione_elenco_enti_per_la_mediazione_"
    "e_elenco_formatori_per_la_mediazione?contentId=NWS4865&modelId=4"
)
_PST_MEDIAZIONE_RECOVERY_TITLE = (
    "Ripristinati Registro Organismi di Mediazione, Elenco Enti per la Mediazione "
    "e Elenco Formatori per la Mediazione"
)
_MEDIAZIONE_OFFICIAL_REGISTRY_RECORDS: tuple[dict[str, str], ...] = (
    {
        "id": "mediazione-registro-organismi",
        "title": "Registro Organismi di Mediazione",
        "subtitle": "Consultazione ministeriale degli organismi abilitati alla mediazione civile e commerciale.",
        "sourceHref": "https://mediazione.giustizia.it/ROM/ALBOORGANISMIMEDIAZIONE.ASPX",
        "branch": "Organismi di mediazione",
    },
    {
        "id": "mediazione-elenco-enti",
        "title": "Elenco Enti per la Mediazione",
        "subtitle": "Consultazione ministeriale degli enti accreditati per la formazione in materia di mediazione.",
        "sourceHref": "https://mediazione.giustizia.it/ROM/AlboEntiFormazione.aspx",
        "branch": "Enti per la mediazione",
    },
    {
        "id": "mediazione-elenco-formatori",
        "title": "Elenco Formatori per la Mediazione",
        "subtitle": "Consultazione ministeriale dei formatori collegati agli enti accreditati per la mediazione.",
        "sourceHref": "https://mediazione.giustizia.it/ROM/AlboFormatori.aspx",
        "branch": "Formatori per la mediazione",
    },
)
_NEWS_DATE_RE = re.compile(r"(?=\b\d{2}/\d{2}/\d{4}\b)")
_GENERIC_NEWS_CONTENT = (
    "introduce un nuovo atto o un nuovo riferimento normativo",
    "aggiorna un atto esistente e richiede controllo",
)
_GAZZETTA_LISTING_MARKERS = (
    "leggi la notizia",
    "shownewsdetail",
)
_OFFICIAL_CONTEXT_NOISE_MARKERS = (
    "home atto completo",
    "guida all'uso",
    "f.a.q",
    "inserzioni abbonamenti",
    "vendita domenica",
    "la gazzetta ufficiale guida",
)
_OFFICIAL_SOURCE_CODES = {
    "gazzetta",
    "gazzetta_ufficiale",
    "normattiva",
    "pst",
    "ministero_giustizia",
    "corte_costituzionale",
    "cassazione",
}
_LEGAL_REFERENCE_RE = re.compile(
    r"\b(?:d\.?\s*lgs\.?|d\.?\s*l\.?|d\.?\s*m\.?|d\.?\s*p\.?\s*r\.?|decreto\s+ministeriale|legge|l\.(?=\s|\d)|sentenza|ordinanza|delibera|messaggio|circolare)"
    r"(?:\b|(?<=\.)).{0,120}\b(?:n\.?\s*)?\d{1,6}(?:/\d{2,4})?\b",
    re.IGNORECASE,
)
_OFFICIAL_CONTEXT_TIMEOUT = (1.0, 2.0)
_OFFICIAL_CONTEXT_MAX_BYTES = 350_000
_OFFICIAL_CONTEXT_FETCH_LIMIT = 2
_OFFICIAL_CONTEXT_TOTAL_BUDGET_SECONDS = 6.0


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


# Etichette italiane delle colonne delle tabelle normative (pct/normative_tables.py):
# la scheda non deve mostrare le chiavi tecniche del database (verifica visiva LEX-06).
_ETICHETTE_CAMPIONE = {
    "year": "anno", "month": "mese", "base": "base", "index": "indice", "variation_yoy": "variazione annua",
    "category": "categoria", "label": "voce", "amount": "importo", "monthly_amount": "importo mensile",
    "rate": "tasso", "reference_rate": "tasso di riferimento", "max_value": "fino a", "from_value": "da",
    "to_value": "a", "threshold_eur": "soglia", "value": "valore", "unit": "unità", "start": "dal",
    "end": "al", "effective_from": "in vigore dal", "spese_avvio": "spese di avvio",
    "spese_primo_incontro": "spese del primo incontro", "tabella_a_minimo": "minimo tabella A",
    "aliquota": "aliquota", "minimo_eur": "minimo", "minimo_ridotto_eur": "minimo ridotto",
    "maggiorazione": "maggiorazione", "tegm": "TEGM", "soglia": "soglia", "quarter": "trimestre",
    "tipo": "tipo", "decreto": "decreto",
}
_CHIAVI_CAMPIONE_TECNICHE = {"id", "source_code", "source_codes", "watch_source_ids", "rule_code", "strategy",
                             "data_hash", "created_at", "updated", "sync_status", "kind", "table_id", "note", "notes",
                             "description", "title", "published_at", "status", "warning", "defaults"}


def _campione_leggibile(valore: Any) -> str:
    """Una riga di tabella normativa come «nome valore», con etichette italiane, date e decimali italiani (V25, LEX-06)."""
    if isinstance(valore, dict):
        parti = []
        for chiave, dato in valore.items():
            nome = str(chiave)
            if nome in _CHIAVI_CAMPIONE_TECNICHE or nome.endswith("_id") or dato in (None, "", [], {}):
                continue
            if isinstance(dato, (dict, list)):
                continue
            testo = str(dato)
            if isinstance(dato, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dato):
                testo = f"{dato[8:10]}/{dato[5:7]}/{dato[:4]}"
            elif isinstance(dato, float):
                testo = f"{dato:g}".replace(".", ",")
            elif isinstance(dato, str) and re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", dato):
                testo = dato.replace("_", " ")
            parti.append(f"{_ETICHETTE_CAMPIONE.get(nome, nome.replace('_', ' '))} {testo}")
            if len(parti) >= 4:
                break
        return ", ".join(parti)
    return _text(valore)


def _avviso_fonte_leggibile(avviso: Any) -> str:
    """Avviso di sincronizzazione senza codici HTTP grezzi (LEX-06)."""
    testo = _text(avviso)
    testo = re.sub(r":?\s*HTTP\s*\d{3}\b", ": la fonte ufficiale non ha risposto all'ultimo controllo", testo)
    return testo


def _short(value: Any, limit: int = 220) -> str:
    text = _text(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def _flag_enabled(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "si", "sì"}


def _positive_int(value: Any, default: int) -> int:
    try:
        parsed = int(str(value or "").strip())
        return parsed if parsed > 0 else default
    except (TypeError, ValueError):
        return default


def _restore_italian_accents(value: Any) -> str:
    text = _text(value)
    replacements = {
        "ATTIVITA'": "ATTIVITÀ",
        "AUTORITA'": "AUTORITÀ",
        "LIQUIDITA'": "LIQUIDITÀ",
        "QUALITA'": "QUALITÀ",
        "RESPONSABILITA'": "RESPONSABILITÀ",
        "SOCIETA'": "SOCIETÀ",
        "VERITA'": "VERITÀ",
        "attivita'": "attività",
        "autorita'": "autorità",
        "liquidita'": "liquidità",
        "qualita'": "qualità",
        "responsabilita'": "responsabilità",
        "societa'": "società",
        "verita'": "verità",
    }
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text


def _readable_legal_summary(value: Any) -> str:
    text = _restore_italian_accents(value)
    text = re.sub(r"\s+Leggi la notizia\s*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\s+([,)])", r"\1", text)
    text = re.sub(r"([(])\s+", r"\1", text)
    letters = [char for char in text if char.isalpha()]
    if letters and sum(1 for char in letters if char.isupper()) / max(len(letters), 1) > 0.72:
        text = text.lower()
        fixes = {
            r"\bd\.lgs\.": "D.Lgs.",
            r"\bd\.p\.r\.": "D.P.R.",
            r"\bd\.p\.c\.m\.": "D.P.C.M.",
            r"\bd\.l\.": "D.L.",
            r"\bl\.": "L.",
            r"\bue\b": "UE",
            r"\biva\b": "IVA",
            r"\bimu\b": "IMU",
        }
        for pattern, replacement in fixes.items():
            text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
        match = re.match(r"^(\d{2}/\d{2}/\d{4})(\s+)(.*)$", text)
        if match:
            tail = match.group(3)
            text = f"{match.group(1)}{match.group(2)}{tail[:1].upper()}{tail[1:]}"
        elif text:
            text = text[:1].upper() + text[1:]
    return text.strip(" -")


def _legal_reference_markers(*values: Any) -> list[str]:
    markers: list[str] = []
    for value in values:
        text = _text(value)
        if not text:
            continue
        for match in re.finditer(
            r"\b(?:d\.?\s*lgs\.?|d\.?\s*l\.?|d\.?\s*p\.?\s*r\.?|d\.?\s*p\.?\s*c\.?\s*m\.?|legge|l\.|sentenza|ordinanza|decreto)"
            r"\b.{0,80}\b(?:n\.?\s*)?\d{1,6}(?:/\d{2,4})?\b",
            text,
            flags=re.IGNORECASE,
        ):
            marker = _text(match.group(0)).lower()
            if marker and marker not in markers:
                markers.append(marker)
        number = _legal_reference_number(text)
        if number:
            number_marker = f"n. {number}"
            if number_marker not in markers:
                markers.append(number_marker)
    return markers


def _looks_like_cumulative_gazzetta_listing(value: Any) -> bool:
    text = _text(value)
    lower = text.lower()
    if not text:
        return False
    if sum(lower.count(marker) for marker in _GAZZETTA_LISTING_MARKERS) >= 2:
        return True
    return len(_NEWS_DATE_RE.findall(text)) >= 3 and "gazzetta" not in lower


def _extract_reference_specific_excerpt(title: Any, *values: Any, query: Any = "") -> str:
    title_text = _text(title)
    title_lower = title_text.lower()
    markers = _legal_reference_markers(title_text, query)
    for value in values:
        text = _text(value)
        if not text:
            continue
        if _looks_like_cumulative_gazzetta_listing(text):
            segments = [segment.strip(" -") for segment in _NEWS_DATE_RE.split(text) if segment.strip()]
            for segment in segments:
                lower = segment.lower()
                if (title_lower and title_lower in lower) or any(marker in lower for marker in markers):
                    cleaned = _readable_legal_summary(segment)
                    cleaned = re.sub(r"\s+Leggi la notizia\b.*$", "", cleaned, flags=re.IGNORECASE).strip(" -")
                    if cleaned:
                        return _short(cleaned, 560)
        cleaned = _readable_legal_summary(text)
        if cleaned:
            return _short(cleaned, 560)
    return _short(title_text, 560)


def _is_generic_news_content(value: Any) -> bool:
    text = _text(value).lower()
    return any(marker in text for marker in _GENERIC_NEWS_CONTENT)


def _extract_news_excerpt(row: Mapping[str, Any], *, limit: int = 360) -> str:
    title = _text(row.get("title") or row.get("headline"))
    raw_summary = _text(row.get("short_summary") or row.get("summary_short") or row.get("lead") or row.get("description"))
    content = _text(row.get("content") or row.get("body") or row.get("text"))
    candidates: list[str] = []
    if raw_summary:
        segments = [segment.strip() for segment in _NEWS_DATE_RE.split(raw_summary) if segment.strip()]
        if title:
            title_lower = title.lower()
            candidates.extend(segment for segment in segments if title_lower in segment.lower())
        candidates.extend(segments[:1] if segments else [raw_summary])
    if content and not _is_generic_news_content(content):
        candidates.append(content)
    for candidate in candidates:
        cleaned = _readable_legal_summary(candidate)
        if cleaned and title.lower() != "leggi la notizia":
            return _short(cleaned, limit)
        if cleaned and title.lower() in cleaned.lower():
            return _short(cleaned, limit)
    return _short(_readable_legal_summary(content if content and not _is_generic_news_content(content) else title), limit)


def _news_source_kind(row: Mapping[str, Any], source_href: str) -> str:
    source_code = _text(row.get("source_code")).lower()
    if bool(row.get("is_official")) or _is_official_href(source_href) or source_code in _OFFICIAL_SOURCE_CODES:
        return "fonte ufficiale"
    return "contenuto interno"


def _news_area_branch(row: Mapping[str, Any], excerpt: str) -> tuple[str, str]:
    original_area = _text(row.get("matter_name") or row.get("matter_slug"))
    original_branch = _text(row.get("submatter_name") or row.get("submatter_slug"))
    haystack = f"{row.get('title', '')} {excerpt}".lower()
    tributary_tokens = ("tribut", "iva", "imposta", "fisc", "accisa", "tassa")
    likely_default_tax = (
        "tribut" in original_area.lower()
        or original_branch.lower() == "iva"
    ) and not any(token in haystack for token in tributary_tokens)
    if "minori" in haystack or "affidamento" in haystack:
        return "Famiglia e minori", "Tutela dei minori"
    if "direttiva" in haystack and ("ue" in haystack or "unione europea" in haystack):
        if "vigilanza" in haystack or "liquidità" in haystack or "liquidita" in haystack:
            return "Unione europea", "Mercati finanziari e vigilanza"
        return "Unione europea", "Recepimento direttive"
    if likely_default_tax:
        if _text(row.get("news_type")).lower() == "normativa" or "gazzetta" in _text(row.get("source_code")).lower():
            return "Normativa", "Aggiornamento normativo"
    return original_area, original_branch


def _value(value: Any, key: str, fallback: Any = "") -> Any:
    if isinstance(value, Mapping):
        return value.get(key, fallback)
    return getattr(value, key, fallback)


def _list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, (tuple, set)):
        return list(value)
    return []


def _dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _safe_href(value: Any, fallback: str = "") -> str:
    href = _text(value)
    if href.startswith("/") and href != "#":
        return href
    if href.startswith("https://") or href.startswith("http://"):
        return href
    return fallback


def _source_label_from_url(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    if "pst.giustizia.it" in host:
        return "Portale Servizi Telematici"
    if "giustizia.it" in host:
        return "Ministero della Giustizia"
    if "normattiva.it" in host:
        return "Normattiva"
    if "gazzettaufficiale.it" in host:
        return "Gazzetta Ufficiale"
    if "cortedicassazione.it" in host:
        return "Corte di Cassazione"
    if "cortecostituzionale.it" in host:
        return "Corte costituzionale"
    if "agenziaentrate.gov.it" in host:
        return "Agenzia delle Entrate"
    return host or "Fonte"


def _is_official_href(url: str) -> bool:
    host = urlparse(url or "").netloc.lower()
    if "@" in host:
        host = host.rsplit("@", 1)[-1]
    host = host.split(":", 1)[0].strip(".")
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in (
            "giustizia.it",
            "normattiva.it",
            "gazzettaufficiale.it",
            "cortedicassazione.it",
            "cortecostituzionale.it",
            "giustizia-amministrativa.it",
            "agenziaentrate.gov.it",
            "eur-lex.europa.eu",
            "consiglionazionaleforense.it",
            "codicedeontologico-cnf.it",
            "bancaditalia.it",
            "dt.mef.gov.it",
            "mef.gov.it",
            "inps.it",
            "inail.it",
            "anticorruzione.it",
            "garanteprivacy.it",
            "ivass.it",
            "consob.it",
            "agcom.it",
            "mimit.gov.it",
            "giustiziatributaria.gov.it",
            "curia.europa.eu",
            "echr.coe.int",
            "coe.int",
            "e-justice.europa.eu",
            "europa.eu",
        )
    )


def _metric(mid: str, label: str, value: Any, note: str, tone: str = "neutral") -> dict[str, Any]:
    return {"id": mid, "label": label, "value": value, "note": note, "tone": tone}


def _item(iid: str, label: str, value: Any, note: str = "", tone: str = "neutral") -> dict[str, Any]:
    return {"id": iid, "label": label, "value": value, "note": note, "tone": tone}


def _section(sid: str, title: str, kind: str, items: list[dict[str, Any]], empty: str) -> dict[str, Any]:
    return {"id": sid, "title": title, "kind": kind, "items": items, "emptyMessage": empty}


def _action(aid: str, label: str, href: str, tone: str = "neutral") -> dict[str, Any]:
    return {"id": aid, "label": label, "href": href, "method": "GET", "tone": tone}


def _warning(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def _search_query(query: Mapping[str, Any] | None) -> str:
    query = query or {}
    for key in ("q", "query", "search", "cerca", "testo"):
        value = query.get(key)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        text = _text(value)
        if text:
            return _short(text, 240)
    return ""


def _matches_query(record: Mapping[str, Any], search_query: str) -> bool:
    query_text = _text(search_query).lower()
    if not query_text:
        return True
    haystack = " ".join(
        _text(record.get(key)).lower()
        for key in (
            "title",
            "subtitle",
            "sourceLabel",
            "sourceKind",
            "area",
            "branch",
            "territory",
            "registryNumber",
            "registrySection",
            "taxCode",
            "vatNumber",
            "email",
            "website",
            "stateLabel",
            "sourceExcerpt",
            "date",
        )
    )
    tokens = [token for token in query_text.replace("/", " ").replace("-", " ").split() if len(token) >= 3]
    if not tokens:
        return query_text in haystack
    return all(token in haystack for token in tokens[:8]) or any(token in haystack for token in tokens[:3])


def _record_excerpt(record: Mapping[str, Any]) -> str:
    return _text(
        record.get("sourceExcerpt")
        or record.get("subtitle")
        or record.get("summary")
        or record.get("title")
    )


def _record_context_sufficiency_length(record: Mapping[str, Any]) -> int:
    return max(
        len(_record_excerpt(record)),
        len(_text(record.get("officialContext"))),
        len(_text(record.get("contextSummary"))),
    )


def _record_search_haystack(record: Mapping[str, Any]) -> str:
    return " ".join(
        [
            *(
                _text(record.get(key)).lower()
                for key in (
                    "title",
                    "subtitle",
                    "sourceLabel",
                    "sourceKind",
                    "area",
                    "branch",
                    "territory",
                    "registryNumber",
                    "registrySection",
                    "sourceExcerpt",
                    "officialContext",
                    "contextSummary",
                    "date",
                )
            ),
            " ".join(_text(item).lower() for item in _list(record.get("keyPoints"))),
            " ".join(_text(item).lower() for item in _list(record.get("operationalChecks"))),
        ]
    )


def _record_covers_query(record: Mapping[str, Any], search_query: str) -> bool:
    tokens = _context_tokens(search_query)
    if not tokens:
        return True
    haystack = _record_search_haystack(record)
    matched = [token for token in tokens if token in haystack]
    if len(tokens) <= 3:
        return len(matched) == len(tokens)
    required = len(tokens) if len(tokens) <= 4 else max(4, int(round(len(tokens) * 0.75)))
    return len(matched) >= required


def _practice_record_matches_query_domain(record: Mapping[str, Any], search_query: str) -> bool:
    record_id = _text(record.get("id"))
    if not record_id.startswith(("practice-research:", "practice-reference:")):
        return True
    query = _text(search_query).lower()
    if not query:
        return True
    haystack = _record_search_haystack(record)
    rules = (
        (
            ("pei", "sostegno", "glo", "mim", "scuola", "scolastic", "docente", "alunno"),
            ("pei", "sostegno", "glo", "mim", "scuola", "scolastic", "docente", "alunno", "disabil"),
        ),
        (
            ("deontolog", "cnf", "equo compenso", "25-bis", "mandato", "preventivo"),
            ("deontolog", "cnf", "equo compenso", "25-bis", "forense", "mandato", "preventivo", "compenso"),
        ),
        (
            ("tribut", "ptt", "sigit", "546", "220/2023", "contenzioso tributario"),
            ("tribut", "ptt", "sigit", "agenzia entrate", "546", "220/2023", "fisc"),
        ),
        (
            ("penale", "pdp", "ppt", "processo penale", "c.p.p", "cpp"),
            ("penale", "pdp", "ppt", "processo penale", "c.p.p", "cpp", "217/2023", "206/2025"),
        ),
        (
            ("tar", "consiglio di stato", "openga", "appalt", "accesso civico", "processo amministrativo"),
            ("tar", "consiglio di stato", "openga", "appalt", "accesso civico", "amministrativ", "cpa"),
        ),
        (
            ("cartabia", "correttivo", "riforma civile", "rito civile", "decorrenze", "adr"),
            ("cartabia", "correttivo", "riforma civile", "rito civile", "famiglia", "esecuzione", "adr", "149/2022", "164/2024"),
        ),
        (
            ("via", "aia", "rifiuti", "ambiente", "ambiental", "mase", "152"),
            ("via", "aia", "rifiuti", "ambiente", "ambiental", "mase", "152/2006", "152"),
        ),
        (
            ("immigrazione", "cittadinanza", "protezione internazionale", "permesso soggiorno", "ministero interno"),
            ("immigrazione", "cittadinanza", "protezione internazionale", "permesso", "soggiorno", "286/1998", "25/2008", "interno"),
        ),
    )
    triggered = [
        required
        for triggers, required in rules
        if any(trigger in query for trigger in triggers)
    ]
    if not triggered:
        return True
    return any(any(token in haystack for token in required) for required in triggered)


def _governed_records_cover_query(records: Iterable[Mapping[str, Any]], search_query: str) -> bool:
    governed = [
        record
        for record in records
        if _is_governed_sufficient_context(record, search_query)
    ]
    if not governed:
        return False
    if any(_record_covers_query(record, search_query) for record in governed):
        return True
    tokens = _context_tokens(search_query)
    if not tokens:
        return True
    combined_haystack = " ".join(_record_search_haystack(record) for record in governed)
    matched = [token for token in tokens if token in combined_haystack]
    if len(tokens) <= 3:
        return len(matched) == len(tokens)
    required = len(tokens) if len(tokens) <= 4 else max(4, int(round(len(tokens) * 0.75)))
    return len(matched) >= required


def _looks_like_exact_legal_reference(value: Any) -> bool:
    return bool(_LEGAL_REFERENCE_RE.search(_text(value)))


def _legal_reference_number(value: Any) -> str:
    text = _text(value)
    match = re.search(r"\bn\.?\s*(\d{1,6})(?:/\d{2,4})?\b", text, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    named_number = re.search(
        r"\b(?:delibera|messaggio|circolare|provvedimento)\b.{0,60}?(?:numero|n\.?)?\s*(\d{1,6})(?:/\d{2,4})?\b",
        text,
        flags=re.IGNORECASE,
    )
    if named_number:
        return named_number.group(1)
    shorthand = re.search(
        r"\b(?:d\.?\s*lgs\.?|d\.?\s*l\.?|d\.?\s*m\.?|d\.?\s*p\.?\s*r\.?|legge|l\.)\s*(\d{1,6})(?:\s*/\s*|\s+)(?:19|20)\d{2}\b"
        r"|\b(?:d\.?\s*lgs\.?|d\.?\s*l\.?|d\.?\s*m\.?|d\.?\s*p\.?\s*r\.?)\s*(\d{1,6})(?:/\d{2,4})?\b",
        text,
        flags=re.IGNORECASE,
    )
    return (shorthand.group(1) or shorthand.group(2)) if shorthand else ""


def _requested_reference_source(value: Any) -> str:
    text = _text(value).lower()
    if not _looks_like_exact_legal_reference(text):
        return ""
    if "corte costituzionale" in text or "cortecostituzionale.it" in text:
        return "corte_costituzionale"
    if "cassazione" in text or "corte suprema" in text or "cortedicassazione.it" in text:
        return "cassazione"
    if "consiglio di stato" in text or "giustizia-amministrativa.it" in text:
        return "giustizia_amministrativa"
    if re.search(r"\btar\b", text) and any(
        marker in text
        for marker in ("sentenza", "ordinanza", "decreto", "provvedimento", "decisione")
    ):
        return "giustizia_amministrativa"
    return ""


def _record_reference_source(record: Mapping[str, Any]) -> str:
    source_haystack = " ".join(
        _text(record.get(key))
        for key in (
            "sourceLabel",
            "sourceKind",
            "sourceHref",
            "branch",
        )
    ).lower()
    if "cortecostituzionale.it" in source_haystack or "corte costituzionale" in source_haystack:
        return "corte_costituzionale"
    if "cortedicassazione.it" in source_haystack or "cassazione" in source_haystack or "corte suprema" in source_haystack:
        return "cassazione"
    if (
        "giustizia-amministrativa.it" in source_haystack
        or "consiglio di stato" in source_haystack
        or re.search(r"\btar\b", source_haystack)
    ):
        return "giustizia_amministrativa"

    content_haystack = " ".join(
        _text(record.get(key))
        for key in (
            "title",
            "subtitle",
            "sourceExcerpt",
            "area",
        )
    ).lower()
    if "cortecostituzionale.it" in content_haystack or "corte costituzionale" in content_haystack:
        return "corte_costituzionale"
    if "cortedicassazione.it" in content_haystack or "cassazione" in content_haystack or "corte suprema" in content_haystack:
        return "cassazione"
    if (
        "giustizia-amministrativa.it" in content_haystack
        or "consiglio di stato" in content_haystack
        or re.search(r"\btar\b", content_haystack)
    ):
        return "giustizia_amministrativa"
    return ""


def _record_relevant_for_exact_reference(record: Mapping[str, Any], search_query: str) -> bool:
    if not _practice_record_matches_query_domain(record, search_query):
        return False
    reference_number = _legal_reference_number(search_query)
    if not reference_number:
        return True
    record_id = _text(record.get("id"))
    requested_source = _requested_reference_source(search_query)
    if requested_source:
        record_source = _record_reference_source(record)
        if record_id.startswith("guida-pratica-source:"):
            record_source = requested_source
        if record_source and record_source != requested_source:
            return False
    if record_id.startswith(("practice-research:", "practice-reference:")):
        haystack = _record_search_haystack(record)
        if bool(re.search(rf"(?<!\d){re.escape(reference_number)}(?!\d)", haystack)):
            return True
        if requested_source:
            return False
        semantic_tokens = [
            token
            for token in _context_tokens(search_query)
            if not token.isdigit()
            and not re.fullmatch(r"\d{4}", token)
            and token
            not in {
                "decreto",
                "legislativo",
                "legge",
                "sentenza",
                "ordinanza",
                "marzo",
                "lgs",
            }
        ]
        if semantic_tokens:
            matched = [token for token in semantic_tokens if token in haystack]
            if any(token in {"anac", "cnf", "inpa", "mase", "mim", "pdp", "pst"} for token in matched):
                return True
            return len(matched) >= min(2, len(semantic_tokens))
        return False
    haystack = " ".join(
        [
            *(
                _text(record.get(key))
                for key in (
                    "title",
                    "sourceLabel",
                    "sourceKind",
                    "sourceExcerpt",
                    "subtitle",
                    "registryNumber",
                    "officialContext",
                    "contextSummary",
                )
            ),
            " ".join(_text(item) for item in _list(record.get("keyPoints"))),
            " ".join(_text(item) for item in _list(record.get("operationalChecks"))),
        ]
    ).lower()
    return bool(re.search(rf"(?<!\d){re.escape(reference_number)}(?!\d)", haystack))


def _direct_code_article_reference(search_query: str) -> tuple[str, str]:
    from lex.retrieval.official_sources_retriever import (
        ARTICLE_QUERY_RE, CODE_TARGETS, _detect_code_target,
        _extract_article_reference, _normalize_search_text,
    )

    code = _detect_code_target(search_query)
    article = _extract_article_reference(search_query)
    remainder = _normalize_search_text(ARTICLE_QUERY_RE.sub(" ", search_query, count=1))
    if code:
        for alias in sorted(CODE_TARGETS[code]["aliases"], key=len, reverse=True):
            normalized_alias = _normalize_search_text(alias)
            remainder = re.sub(rf"(?<!\w){re.escape(normalized_alias)}(?!\w)", " ", remainder)
    direct_reference = not (set(remainder.split()) - {
        "testo", "integrale", "vigente", "mostra", "leggi", "cerca",
        "del", "dello", "della", "il", "lo", "l", "di",
    })
    return (code, article) if code and article and direct_reference else ("", "")


_ATTUAZIONE_RE = re.compile(r"\bdisp(?:osizioni)?\.?\s*(?:di\s+|per\s+l['’]\s*)?att(?:uazione|\.)|\battuazione\b|\btransitori[ae]\b|disp\.\s*trans", re.IGNORECASE)


def _filter_records_for_exact_reference(records: list[dict[str, Any]], search_query: str) -> list[dict[str, Any]]:
    from lex.retrieval.official_sources_retriever import _detect_code_target

    code, article = _direct_code_article_reference(search_query)
    if code and article:
        # A numbered code article is not satisfied by a generic card mentioning
        # "codice" or by the same number in another code. Use source identity.
        def normalized(value):
            return " ".join(str(value or "").lower().replace("-", " ").split())
        # «art. 155 c.p.c.» è l'articolo del codice: le disposizioni di attuazione o transitorie hanno
        # una numerazione propria e si chiedono espressamente («art. 155 disp. att. c.p.c.»), collaudo 21/11/2026.
        attuazione_chiesta = bool(_ATTUAZIONE_RE.search(search_query))
        return [record for record in records
                if normalized(record.get("registryNumber")) == normalized(article)
                and _detect_code_target(" ".join(_text(record.get(key)) for key in ("title", "sourceLabel"))) == code
                and (attuazione_chiesta or not _ATTUAZIONE_RE.search(" ".join(_text(record.get(key)) for key in ("title", "sourceLabel"))))]
    records = [
        record
        for record in records
        if _practice_record_matches_query_domain(record, search_query)
    ]
    if not _looks_like_exact_legal_reference(search_query):
        return records
    filtered = [
        record
        for record in records
        if _record_relevant_for_exact_reference(record, search_query)
    ]
    if _requested_reference_source(search_query):
        return filtered
    return filtered if filtered else records


def _record_dedupe_key(record: Mapping[str, Any]) -> str:
    record_id = _text(record.get("id"))
    if record.get("nativeArticleTextVerified") is True:
        # La URL identifica l'atto, non l'articolo o la sua edizione.
        # Non fondere il testo di articoli diversi sotto il primo titolo.
        import hashlib
        identity = _text(record.get("nativeArticleIdentity"))
        if not identity:
            identity = ":".join((_text(record.get("sourceHref")), record_id, _text(record.get("registryNumber")),
                                 hashlib.sha256(_text(record.get("officialContext")).encode()).hexdigest()))
        return "native-article:" + identity
    if record_id.startswith("template-atti-source:"):
        return record_id
    if record_id.startswith(("source-delivery:", "practice-research:", "practice-reference:")):
        return record_id
    if record_id.startswith("normative-table:") or record_id.startswith("normative-reference:"):
        return record_id
    if record_id.startswith("registro-mediazione-"):
        return f"mediazione:{record_id}"
    source_href = _text(record.get("sourceHref")).rstrip("/").lower()
    if source_href:
        return source_href
    return f"{_text(record.get('kind'))}:{record_id}"


def _record_richness(record: Mapping[str, Any]) -> int:
    excerpt = _record_excerpt(record)
    score = len(excerpt)
    source_kind = _text(record.get("sourceKind")).lower()
    evidence = _text(record.get("evidenceType")).lower()
    if "ufficiale" in source_kind or _is_official_href(_text(record.get("sourceHref"))):
        score += 120
    if "estratto" in evidence:
        score += 60
    if bool(record.get("contextCompleted")):
        score += 80
    if _is_generic_news_content(excerpt) or "leggi la notizia" in excerpt.lower():
        score -= 180
    return score


def _merge_richer_record(current: dict[str, Any], incoming: Mapping[str, Any]) -> dict[str, Any]:
    current_score = _record_richness(current)
    incoming_score = _record_richness(incoming)
    if incoming_score <= current_score:
        return current

    merged = dict(current)
    incoming_excerpt = _record_excerpt(incoming)
    current_excerpt = _record_excerpt(current)
    if incoming_excerpt and len(incoming_excerpt) > len(current_excerpt) + 30:
        merged["subtitle"] = incoming_excerpt
        merged["sourceExcerpt"] = incoming_excerpt
        if bool(incoming.get("contextCompleted")):
            merged["contextCompleted"] = True
        merged["contextSummary"] = _text(incoming.get("contextSummary")) or _short(incoming_excerpt, 520)

    incoming_href = _safe_href(incoming.get("sourceHref"))
    if incoming_href and (not _text(merged.get("sourceHref")) or _is_official_href(incoming_href)):
        merged["sourceHref"] = incoming_href

    incoming_kind = _text(incoming.get("sourceKind")).lower()
    if "ufficiale" in incoming_kind or _is_official_href(incoming_href):
        merged["sourceKind"] = "fonte ufficiale"
        merged["approvalLabel"] = _text(incoming.get("approvalLabel")) or "verificata"
        merged["approvalTone"] = _text(incoming.get("approvalTone")) or "success"
        if bool(incoming.get("contextCompleted")) or _text(incoming.get("officialContext")):
            merged["contextCompleted"] = True
    elif not _text(merged.get("sourceKind")) and _text(incoming.get("sourceKind")):
        merged["sourceKind"] = _text(incoming.get("sourceKind"))

    for key in ("sourceLabel", "evidenceType", "date", "registryNumber"):
        incoming_value = _text(incoming.get(key))
        current_value = _text(merged.get(key))
        if incoming_value and (
            not current_value
            or current_value.lower() in {"fonte interna", "contenuto interno", "riferimento fonte"}
            or key == "evidenceType" and "estratto" in incoming_value.lower()
        ):
            merged[key] = incoming_value

    for key in ("officialContext", "contextSummary", "contextStatus", "contextSource"):
        incoming_value = _text(incoming.get(key))
        if incoming_value and (not _text(merged.get(key)) or _record_richness(incoming) > current_score):
            merged[key] = incoming_value

    for key in ("keyPoints", "operationalChecks"):
        incoming_list = [item for item in _list(incoming.get(key)) if _text(item)]
        current_list = [item for item in _list(merged.get(key)) if _text(item)]
        if incoming_list and len(incoming_list) >= len(current_list):
            merged[key] = incoming_list

    for key in ("area", "branch"):
        incoming_value = _text(incoming.get(key))
        current_value = _text(merged.get(key))
        if incoming_value and (not current_value or current_value.lower() in {"informazione", "ricerca legale"}):
            merged[key] = incoming_value

    return merged


# Anteprima della pagina iniziale: 6 schede per famiglia, 48 in tutto (era 18/130: 1,5 MB a ogni apertura).
_INITIAL_OVERVIEW_PER_GROUP = 6
_INITIAL_OVERVIEW_MAX = 48


def _initial_records_overview(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Vista iniziale senza ricerca: campione bilanciato, non l'intero inventario.

    L'inventario completo è cresciuto oltre le 950 schede (~7 MB di JSON) e il
    rendering integrale faceva cadere la pagina con "errore di interfaccia".
    La ricerca resta live sull'intero archivio; qui si mostra un'anteprima per
    famiglia con il conteggio complessivo nelle metriche.
    """

    overview: list[dict[str, Any]] = []
    for group in groups:
        overview.extend(list(group or [])[:_INITIAL_OVERVIEW_PER_GROUP])
    return _dedupe_records(overview, limit=_INITIAL_OVERVIEW_MAX)


def _dedupe_records(records: list[dict[str, Any]], *, limit: int | None = None) -> list[dict[str, Any]]:
    positions: dict[str, int] = {}
    deduped: list[dict[str, Any]] = []
    for record in records:
        key = _record_dedupe_key(record)
        if key in positions:
            position = positions[key]
            deduped[position] = _merge_richer_record(deduped[position], record)
            continue
        if limit is not None and len(deduped) >= limit:
            continue
        positions[key] = len(deduped)
        deduped.append(record)
    return deduped


def _record_query_rank(record: Mapping[str, Any], search_query: str) -> tuple[int, str]:
    if not search_query:
        return (0, _text(record.get("date")))
    if not _practice_record_matches_query_domain(record, search_query):
        return (-10000, _text(record.get("date")))
    title = _text(record.get("title")).lower()
    excerpt = _record_excerpt(record).lower()
    query = _text(search_query).lower()
    record_kind = _text(record.get("kind")).lower()
    rank = 0
    reference_number = _legal_reference_number(search_query)
    if reference_number and re.search(rf"(?<!\d){re.escape(reference_number)}(?!\d)", title):
        rank += 120
    if query and query in title:
        rank += 80
    markers = _legal_reference_markers(search_query)
    rank += sum(20 for marker in markers if marker in title)
    tokens = _context_tokens(search_query)
    rank += sum(3 for token in tokens if token in title)
    rank += sum(1 for token in tokens if token in excerpt)
    if bool(record.get("contextCompleted")):
        rank += 20
    if "ufficiale" in _text(record.get("sourceKind")).lower():
        rank += 10
    if _text(record.get("evidenceType")).lower() == "pdf ufficiale letto" and any(token in query for token in ("pdf", "allegato", "ocr")):
        rank += 90
    if "normativa" in record_kind or re.search(r"\b(?:decreto|legge|d\.?\s*lgs\.?|d\.?\s*m\.?|d\.?\s*p\.?\s*r\.?)\b", title):
        rank += 8
    if "prassi" in record_kind or title.startswith(("circolare", "messaggio")):
        rank -= 2
    identity = " ".join(
        _text(record.get(key)).lower()
        for key in ("id", "title", "sourceLabel", "sourceKind", "registryNumber", "area")
    )
    boosts = (
        (("cartabia", "correttivo", "riforma civile", "rito", "decorrenze", "adr"), ("dlgs_164_2024_correttivo_civile", "dlgs_149_2022_riforma_civile", "dlgs_216_2024_correttivo_adr", "164/2024", "149/2022")),
        (("pei", "sostegno", "mim", "glo"), ("web_mim_di_182_2020_pei_linee_guida", "web_mim_dm_153_2023_pei_modelli", "dlgs_66_2017_inclusione_scolastica")),
        (("deontologico", "equo", "compenso", "cnf"), ("web_gu_cnf_modifiche_cdf_2025_titolo_iv", "web_gu_cnf_art25bis_2026_equo_compenso", "cnf_codice_deontologico_2026")),
        (("tributario", "ptt", "sigit"), ("web_dlgs_220_2023_riforma_contenzioso_tributario", "web_mef_regole_tecniche_ptt_2017", "dlgs_546_1992")),
        (("penale", "pdp", "ppt"), ("web_dm_206_2025_modifiche_dm217_ppt", "web_gu_2026_process_penale_telematico_transitorio", "pdp_penale_pst")),
        (("tar", "openga", "consiglio di stato", "appalti"), ("web_openga_calendario_udienze_categoria", "web_openga_cds_sentenze_dataset", "openga_calendario_udienze")),
    )
    for query_terms, reference_ids in boosts:
        if any(term in query for term in query_terms) and any(ref_id in identity for ref_id in reference_ids):
            rank += 90
    if _is_weak_source_context(record, search_query):
        rank -= 30
    return (rank, _text(record.get("date")))


def _sort_records_for_query(records: list[dict[str, Any]], search_query: str) -> list[dict[str, Any]]:
    if not search_query:
        return records
    return sorted(records, key=lambda record: _record_query_rank(record, search_query), reverse=True)


def _tone(value: Any) -> str:
    text = _text(value).lower().replace("_", " ")
    if not text:
        return "neutral"
    if text in {"published", "pubblicata", "approved", "approvata", "sincronizzata", "aggiornata", "ok", "controllata", "controllo automatico completato"}:
        return "success"
    if text in {"pending", "pending review", "in revisione", "verifica richiesta", "da verificare", "controllo automatico da completare", "acquisizione da completare"}:
        return "warning"
    if text in {"error", "errore", "fallita", "non aggiornata"}:
        return "danger"
    return "info"


def _safe_call(loader: Callable[[], Any], warnings: list[dict[str, str]], code: str, label: str) -> list[Any]:
    try:
        value = loader()
        return list(value or [])
    except Exception as exc:
        warnings.append(_warning(code, f"{label} non disponibili: {type(exc).__name__}."))
        return []


def _dashboard_snapshot(
    manager: Any,
    warnings: list[dict[str, str]],
    *,
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_agenda: Callable[[], Any],
    get_scadenziario: Callable[[], Any],
) -> dict[str, Any]:
    try:
        return manager.build_dashboard_snapshot(
            fascicoli=_safe_call(lambda: get_fascicoli().tutti(archiviati=True), warnings, "fascicoli_non_disponibili", "Fascicoli"),
            clienti=_safe_call(lambda: get_clienti().tutti(), warnings, "clienti_non_disponibili", "Clienti"),
            appuntamenti=_safe_call(lambda: get_agenda().tutti(), warnings, "agenda_non_disponibile", "Agenda"),
            scadenze=_safe_call(lambda: get_scadenziario().tutte(), warnings, "scadenze_non_disponibili", "Scadenze"),
            portali=[],
        )
    except Exception:
        warnings.append(_warning("snapshot_non_disponibile", "Riepilogo ricerca legale non disponibile."))
        return {}


def _pipeline_snapshot(pipeline: Any, warnings: list[dict[str, str]]) -> dict[str, Any]:
    try:
        return _dict(pipeline.dashboard_snapshot())
    except Exception:
        warnings.append(_warning("pipeline_non_disponibile", "Archivio aggiornamenti non disponibile."))
        return {}


def _news_rows(pipeline: Any, warnings: list[dict[str, str]], query: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    query = query or {}
    try:
        rows = pipeline.repository.list_news(
            matter_slug=_text(query.get("materia")),
            news_type=_text(query.get("tipo")),
            limit=80,
        )
        return [
            row for row in rows if not is_catalog_only_legal_summary(
                title=row.get("title"), summary=row.get("short_summary"), context=row.get("content"),
            )
        ]
    except Exception as exc:
        warnings.append(_warning("news_non_disponibili", f"News giuridiche non disponibili: {type(exc).__name__}."))
        return []


def _matters(pipeline: Any, warnings: list[dict[str, str]]) -> list[dict[str, Any]]:
    try:
        return list(pipeline.repository.list_matters())
    except Exception as exc:
        warnings.append(_warning("materie_non_disponibili", f"Materie non disponibili: {type(exc).__name__}."))
        return []


def _mediazione_snapshot(manager: Any, warnings: list[dict[str, str]], query: Mapping[str, Any] | None) -> dict[str, Any]:
    query = query or {}
    try:
        snapshot = _dict(
            manager.mediazione_registry_snapshot(
                q=_text(query.get("q")),
                city=_text(query.get("city")),
                registry_number=_text(query.get("registry_number")),
                organismo_type=_text(query.get("organismo_type")),
                status=_text(query.get("status")),
                tax_code=_text(query.get("tax_code")),
                vat_number=_text(query.get("vat_number")),
                has_email=_text(query.get("has_email")),
                has_website=_text(query.get("has_website")),
            )
        )
        return snapshot
    except Exception as exc:
        warnings.append(_warning("mediazione_non_disponibile", f"Registro mediazione non disponibile: {type(exc).__name__}."))
        return {}


# Stati delle pubblicazioni registrati in inglese dalla pipeline degli aggiornamenti (riverifica 03/11/2026).
_STATI_NEWS = {"published": "pubblicata", "draft": "bozza", "pending_review": "da approvare", "approved": "approvata",
               "rejected": "respinta", "archived": "archiviata"}


def _safe_news_record(row: Mapping[str, Any], index: int) -> dict[str, Any]:
    news_id = _text(row.get("id") or row.get("slug")) or f"news_{index}"
    slug = _text(row.get("slug"))
    status = _text(row.get("publication_status") or row.get("review_status") or row.get("status"))
    source_href = _safe_href(row.get("source_url") or row.get("official_url"))
    source_label = _text(row.get("source_name") or row.get("source_code") or row.get("authority")) or _source_label_from_url(source_href) or "Fonte interna"
    source_kind = _news_source_kind(row, source_href)
    excerpt = _extract_news_excerpt(row)
    area, branch = _news_area_branch(row, excerpt)
    return {
        "id": news_id,
        "kind": "news",
        "title": _text(row.get("title") or row.get("headline")) or "News",
        "subtitle": _short(excerpt, 220),
        "sourceExcerpt": excerpt,
        "sourceLabel": source_label,
        "sourceKind": source_kind,
        "sourceHref": source_href,
        "date": _text(row.get("published_at") or row.get("created_at") or row.get("updated_at")),
        "area": area,
        "branch": branch,
        "approvalLabel": _STATI_NEWS.get(status.lower(), status) or "pubblicata",
        "approvalTone": _tone(status or "published"),
        "legacyHref": f"/ricerca-legale/news?scheda={slug}" if slug else "/ricerca-legale/news",
        "detailHref": f"/ricerca-legale/news/{slug}" if slug else "",
        "evidenceType": "fonte ufficiale" if source_kind == "fonte ufficiale" else "fonte",
    }


def _safe_mediazione_record(row: Mapping[str, Any], index: int) -> dict[str, Any]:
    registration = _text(row.get("registration_number") or row.get("numero_iscrizione"))
    registry_kind = _text(row.get("registry_kind") or "organismo")
    registry_section = _text(row.get("registry_section") or "Registro mediazione")
    city = _text(row.get("city") or row.get("comune"))
    province = _text(row.get("province") or row.get("provincia"))
    email = _text(row.get("email") or row.get("pec"))
    website = _text(row.get("website"))
    status = _text(row.get("status") or row.get("state") or "presente")
    tax_code = _text(row.get("tax_code"))
    vat_number = _text(row.get("vat_number"))
    source_excerpt = _short(
        " - ".join(
            part
            for part in (
                f"N. registro {registration}" if registration else "",
                registry_section,
                _text(row.get("type") or row.get("tipologia")),
                " / ".join(part for part in (city, province) if part),
                f"Stato {status}" if status else "",
                f"CF {tax_code}" if tax_code else "",
                f"P. IVA {vat_number}" if vat_number else "",
                email,
                website,
            )
            if part
        ),
        360,
    )
    return {
        "id": f"registro-mediazione-{registry_kind}-{registration or tax_code or index}",
        "kind": "mediazione",
        "title": _text(row.get("name") or row.get("denominazione")) or "Organismo di mediazione",
        "subtitle": _short(row.get("type") or row.get("tipologia") or row.get("address") or registry_section, 180),
        "sourceLabel": registry_section,
        "sourceKind": "fonte ufficiale" if row.get("official") or row.get("source") == "ministero" else "contenuto interno",
        "sourceHref": _safe_href(row.get("official_registry_url") or _MEDIAZIONE_OFFICIAL_REGISTRY_RECORDS[0]["sourceHref"]),
        "sourceExcerpt": source_excerpt,
        "date": _text(row.get("registration_date") or row.get("updated_at")),
        "area": city,
        "branch": province or registry_section,
        "territory": " - ".join(part for part in (city, province) if part),
        "stateLabel": status,
        "stateTone": _tone(status or "ok"),
        "registryNumber": registration,
        "legacyHref": f"/ricerca-legale/mediazione?organismo={registration}" if registration else "/ricerca-legale/mediazione",
        "evidenceType": "fonte",
        "taxCode": tax_code,
        "vatNumber": vat_number,
        "email": email,
        "website": website,
        "organismoType": _text(row.get("type") or row.get("tipologia")),
        "registryKind": registry_kind,
        "registrySection": registry_section,
        "statusDate": _text(row.get("status_date")),
        "isActive": bool(row.get("is_active")),
    }


def _pst_mediazione_recovery_news_record() -> dict[str, Any]:
    return {
        "id": "pst-nws4865-ripristino-mediazione",
        "kind": "news",
        "title": _PST_MEDIAZIONE_RECOVERY_TITLE,
        "subtitle": (
            "Il Portale dei Servizi Telematici comunica che dal 22/04/2026 "
            "sono stati ripristinati Registro Organismi di Mediazione, Elenco "
            "Enti per la Mediazione ed Elenco Formatori per la Mediazione."
        ),
        "sourceLabel": "Portale Servizi Telematici",
        "sourceKind": "fonte ufficiale",
        "sourceHref": _PST_MEDIAZIONE_RECOVERY_URL,
        "date": "2026-05-11",
        "area": "Mediazione",
        "branch": "Ministero della Giustizia",
        "approvalLabel": "pubblicata",
        "approvalTone": "success",
        "registryNumber": "NWS4865",
        "legacyHref": "/ricerca-legale/news?scheda=pst-nws4865-ripristino-mediazione",
        "evidenceType": "fonte ufficiale",
    }


def _mediazione_official_registry_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for item in _MEDIAZIONE_OFFICIAL_REGISTRY_RECORDS:
        records.append(
            {
                "id": item["id"],
                "kind": "mediazione",
                "title": item["title"],
                "subtitle": item["subtitle"],
                "sourceLabel": "Ministero della Giustizia",
                "sourceKind": "fonte ufficiale",
                "sourceHref": item["sourceHref"],
                "date": "22/04/2026",
                "area": "Mediazione civile e commerciale",
                "branch": item["branch"],
                "approvalLabel": "ripristinato",
                "approvalTone": "success",
                "stateLabel": "consultabile",
                "stateTone": "success",
                "territory": "Italia",
                "registryNumber": "",
                "legacyHref": f"/ricerca-legale/mediazione?scheda={item['id']}",
                "evidenceType": "accesso ufficiale",
            }
        )
    return records


def _with_pst_recovery_news(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pst_record = _pst_mediazione_recovery_news_record()
    for record in records:
        if _text(record.get("sourceHref")) == _PST_MEDIAZIONE_RECOVERY_URL:
            return records
        if _text(record.get("id")) == pst_record["id"]:
            return records
    return [pst_record, *records]


def _search_type_label(value: Any) -> str:
    text = _text(value).lower().replace("_", " ")
    if text in {"normativa", "normative"}:
        return "normativa"
    if text in {"giurisprudenza", "jurisprudence"}:
        return "giurisprudenza"
    if text in {"prassi", "practice"}:
        return "prassi"
    if text in {"news", "notizia", "aggiornamento"}:
        return "news"
    if text in {"web ufficiale", "web_ufficiale", "official web"}:
        return "fonte ufficiale"
    return text or "fonte"


def _record_follow_up_query(record: Mapping[str, Any]) -> str:
    parts = [
        _text(record.get("title")),
        _text(record.get("area")),
        _text(record.get("branch")),
        _text(record.get("sourceLabel")),
    ]
    # Le chiavi tecniche delle fonti (es. gazzetta_ufficiale) non entrano nella ricerca proposta (LEX-22).
    parts = [part for part in parts if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+(?:,\s*[a-z0-9]+(?:_[a-z0-9]+)+)*", part)]
    return _short(" ".join(part for part in parts if part), 180)


def _record_practical_use(record: Mapping[str, Any]) -> str:
    kind = _text(record.get("kind")).lower()
    title = _text(record.get("title")).lower()
    area = _text(record.get("area") or record.get("branch"))
    if "mediazione" in kind or "mediazione" in title:
        return "Usa questa scheda per verificare soggetti e requisiti collegati alla mediazione prima di scegliere organismo, ente o formatore."
    if "news" in kind:
        return "Usa l'aggiornamento per capire se il fascicolo richiede una verifica normativa, giurisprudenziale o organizzativa; apri la fonte ufficiale prima di citarlo."
    if "giurisprudenza" in kind:
        return "Usa l'estratto per individuare autorità, data e materia prima del confronto con l'archivio giurisprudenza."
    if "normativa" in kind:
        return "Usa la fonte per controllare testo vigente, data di pubblicazione e collegamenti normativi prima dell'atto o del parere."
    if "prassi" in kind:
        return "Usa il riferimento per valutare l'indirizzo amministrativo e confrontarlo con il caso concreto."
    if area:
        return f"Usa la scheda per valutare pertinenza, fonte e data rispetto all'area {area}."
    return "Usa la scheda per valutare pertinenza, fonte e data prima di inserirla nel lavoro di studio."


def _record_reliability_note(record: Mapping[str, Any]) -> str:
    source_kind = _text(record.get("sourceKind")).lower()
    source_href = _text(record.get("sourceHref"))
    if "ufficiale" in source_kind or _is_official_href(source_href):
        if bool(record.get("contextCompleted")):
            return "Scheda interna associata a una fonte ufficiale. Verifica il testo originale, la data e la pertinenza prima dell’uso professionale."
        return "Fonte ufficiale o istituzionale: se il contesto non è completo in pagina, apri il testo originale per il controllo finale prima di atti, pareri o depositi."
    if "verificare" in source_kind:
        return "Fonte da controllare: usa il contesto come orientamento e verifica il testo originale prima dell'uso professionale."
    if source_kind:
        return "Fonte censita nello studio: conserva il contesto utile e richiede controllo professionale prima dell'uso."
    return "Informazione disponibile nello studio: verifica la fonte prima di usarla in un atto o in un parere."


def _context_tokens(*values: Any) -> list[str]:
    stopwords = {
        "della",
        "degli",
        "delle",
        "dello",
        "alla",
        "agli",
        "alle",
        "sulla",
        "sulle",
        "decreto",
        "legislativo",
        "legge",
        "sentenza",
        "ordinanza",
        "gazzetta",
        "ufficiale",
        "normattiva",
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    }
    tokens: list[str] = []
    seen: set[str] = set()
    for value in values:
        for token in re.findall(r"[^\W_]{4,}", _text(value).lower(), flags=re.UNICODE):
            if token in stopwords or token in seen:
                continue
            seen.add(token)
            tokens.append(token)
    return tokens[:12]


def _context_sentences(value: Any) -> list[str]:
    text = _restore_italian_accents(value)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    prepared = re.sub(r"\bn\.\s*", "n__DOT__ ", text, flags=re.IGNORECASE)
    prepared = re.sub(r"\bD\.\s*Lgs\.", "D Lgs", prepared, flags=re.IGNORECASE)
    prepared = re.sub(r"\bD\.\s*L\.", "D L", prepared, flags=re.IGNORECASE)
    prepared = re.sub(r"\bD\.\s*P\.\s*R\.", "D P R", prepared, flags=re.IGNORECASE)
    sentences = [
        sentence.replace("n__DOT__", "n.").strip(" -")
        for sentence in re.split(r"(?<=[.!?;:])\s+|\s{2,}", prepared)
        if 40 <= len(sentence.strip()) <= 520
    ]
    cleaned: list[str] = []
    seen: set[str] = set()
    noisy_markers = ("cookie", "privacy", "javascript", "menu", "accedi", "registrati")
    for sentence in sentences:
        lower = sentence.lower()
        if any(marker in lower for marker in noisy_markers):
            continue
        key = lower[:120]
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(sentence)
    return cleaned


def _select_context_text(official_text: Any, record: Mapping[str, Any], search_query: str, *, limit: int = 1400) -> str:
    sentences = _context_sentences(official_text)
    if not sentences:
        return _short(official_text, limit)
    tokens = _context_tokens(search_query, record.get("title"), record.get("area"), record.get("branch"))
    scored: list[tuple[int, int, str]] = []
    for index, sentence in enumerate(sentences):
        lower = sentence.lower()
        score = sum(1 for token in tokens if token in lower)
        if any(marker in lower for marker in ("oggetto", "recepimento", "direttiva", "vigilanza", "liquidità", "liquidita", "accordi")):
            score += 2
        if score:
            scored.append((score, -index, sentence))
    selected = [row[2] for row in sorted(scored, reverse=True)[:4]] or sentences[:4]
    context = " ".join(selected)
    return _short(context, limit)


def _build_context_summary(context_text: str, record: Mapping[str, Any]) -> str:
    sentences = _context_sentences(context_text)
    if sentences:
        summary = " ".join(sentences[:2])
    else:
        summary = context_text
    if summary:
        return _short(summary, 520)
    return _short(record.get("sourceExcerpt") or record.get("subtitle") or record.get("title"), 520)


def _build_key_points(record: Mapping[str, Any], context_text: str, summary: str) -> list[str]:
    points: list[str] = []
    title = _text(record.get("title"))
    if title:
        points.append(f"Estremi: {title}")
    scope = " / ".join(part for part in (_text(record.get("area")), _text(record.get("branch"))) if part)
    if scope:
        points.append(f"Materia: {scope}")
    if summary:
        points.append(f"Oggetto: {_short(summary, 260)}")
    for sentence in _context_sentences(context_text):
        if len(points) >= 5:
            break
        cleaned = _short(sentence, 260)
        if cleaned and not any(cleaned.lower() in point.lower() or point.lower() in cleaned.lower() for point in points):
            points.append(cleaned)
    return points[:5]


def _build_operational_checks(record: Mapping[str, Any], context_text: str) -> list[str]:
    haystack = f"{record.get('title', '')} {record.get('area', '')} {record.get('branch', '')} {context_text}".lower()
    checks = [
        "Controlla decorrenza, testo vigente e norme transitorie prima di citare il riferimento.",
        "Verifica se il fascicolo richiede aggiornamento di atto, parere, scadenza o informativa al cliente.",
    ]
    if "direttiva" in haystack or "unione europea" in haystack or " ue " in f" {haystack} ":
        checks.append("Valuta il collegamento con la direttiva europea recepita e con eventuali obblighi di adeguamento.")
    if "vigilanza" in haystack or "liquidità" in haystack or "liquidita" in haystack:
        checks.append("Per pratiche societarie o finanziarie, controlla deleghe, gestione del rischio di liquidità e presidi di vigilanza.")
    if "minori" in haystack or "affidamento" in haystack:
        checks.append("Per fascicoli di famiglia, verifica impatto su affidamento, tutela del minore e provvedimenti pendenti.")
    return checks[:5]


def _clean_official_context_text(value: Any) -> str:
    text = _restore_italian_accents(value)
    if not text:
        return ""
    text = re.sub(r"^.*?\b(DECRETO LEGISLATIVO|LEGGE|DECRETO-LEGGE|DECRETO DEL PRESIDENTE|SENTENZA|ORDINANZA)\b", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"\binserzioni abbonamenti vendita\b.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\bHome la gazzetta ufficiale guida all'uso f\.a\.q\.\s*\}?", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" -")
    return text


def _context_has_navigation_noise(value: Any) -> bool:
    lower = _text(value).lower()
    return any(marker in lower for marker in _OFFICIAL_CONTEXT_NOISE_MARKERS)


def _needs_live_official_context(record: Mapping[str, Any], search_query: str) -> bool:
    if record.get("nativeArticleTextVerified") is True:
        # Short articles can be complete: length alone must not reread them.
        return False
    source_href = _text(record.get("sourceHref"))
    exact_reference = _looks_like_exact_legal_reference(search_query) or _looks_like_exact_legal_reference(record.get("title"))
    if _is_governed_sufficient_context(record, search_query):
        return False
    if exact_reference and not _record_relevant_for_exact_reference(record, search_query):
        return False
    if bool(record.get("contextCompleted")) and len(_record_excerpt(record)) >= 360:
        return False
    return bool(
        search_query
        and source_href
        and _build_official_context is not None
        and _is_official_href(source_href)
        and (
            _is_weak_source_context(record, search_query)
            or (exact_reference and not _text(record.get("officialContext")))
        )
    )


def _complete_record_context_from_official_source(
    record: Mapping[str, Any],
    search_query: str,
    *,
    context_budget: dict[str, int] | None = None,
) -> dict[str, Any]:
    enriched = dict(record)
    if context_budget is not None and context_budget.get("remaining", 0) <= 0:
        return enriched
    if not _needs_live_official_context(enriched, search_query):
        return enriched
    if context_budget is not None:
        context_budget["remaining"] = max(0, int(context_budget.get("remaining", 0)) - 1)
    try:
        payload = _build_official_context(
            _text(enriched.get("sourceHref")),
            f"{search_query} {_text(enriched.get('title'))}".strip(),
            timeout=_OFFICIAL_CONTEXT_TIMEOUT,
            max_bytes=_OFFICIAL_CONTEXT_MAX_BYTES,
            context_limit=1400,
        )
    except Exception:
        return enriched
    context_text = _clean_official_context_text(payload.get("officialContext"))
    if len(context_text) < 120:
        return enriched
    payload_summary = _text(payload.get("contextSummary"))
    summary = payload_summary if payload_summary and not _context_has_navigation_noise(payload_summary) else ""
    summary = summary or _build_context_summary(context_text, enriched)
    payload_points = [item for item in _list(payload.get("keyPoints")) if _text(item)]
    if payload_points and any(_context_has_navigation_noise(item) for item in payload_points):
        payload_points = []
    key_points = payload_points or _build_key_points(
        enriched,
        context_text,
        summary,
    )
    operational_checks = [
        item for item in _list(payload.get("operationalChecks")) if _text(item)
    ] or _build_operational_checks(enriched, context_text)
    enriched["officialContext"] = context_text
    enriched["contextSummary"] = summary
    enriched["keyPoints"] = key_points
    enriched["operationalChecks"] = operational_checks
    enriched["contextStatus"] = "contesto completo in pagina" if payload.get("contextCompleted") else "contesto ufficiale letto in anteprima"
    enriched["contextSource"] = "testo ufficiale letto da IUSENTRA"
    enriched["contextCompleted"] = bool(payload.get("contextCompleted")) or len(context_text) >= 180
    warnings = [item for item in _list(payload.get("warnings")) if _text(item)]
    if warnings:
        enriched["contextWarnings"] = warnings[:3]
    current_excerpt = _record_excerpt(enriched)
    if summary and (
        len(current_excerpt) < 260
        or _is_generic_news_content(current_excerpt)
        or _text(enriched.get("title")).lower() == current_excerpt.lower()
        or len(summary) > len(current_excerpt)
    ):
        enriched["subtitle"] = summary
        enriched["sourceExcerpt"] = summary
    return enriched


def _complete_records_context_from_official_sources(
    records: list[dict[str, Any]],
    search_query: str,
    *,
    max_reads: int = _OFFICIAL_CONTEXT_FETCH_LIMIT,
) -> tuple[list[dict[str, Any]], bool]:
    if not search_query or _build_official_context is None:
        return records, False
    completed: list[dict[str, Any]] = []
    context_budget = {"remaining": max_reads}
    attempted = False
    started = time.monotonic()
    for record in records:
        if time.monotonic() - started > _OFFICIAL_CONTEXT_TOTAL_BUDGET_SECONDS:
            # Oltre il tempo concesso le schede restano con l'estratto già verificato: nessuna attesa in più.
            context_budget["remaining"] = 0
        before = context_budget["remaining"]
        completed_record = _complete_record_context_from_official_source(
            record,
            search_query,
            context_budget=context_budget,
        )
        attempted = attempted or context_budget["remaining"] < before
        completed.append(completed_record)
    return completed, attempted


def _record_context_items(record: Mapping[str, Any], excerpt: str) -> list[str]:
    items: list[str] = []
    context_summary = _text(record.get("contextSummary"))
    if context_summary:
        items.append(f"Contesto operativo: {context_summary}")
    if excerpt and not _same_context_text(context_summary, excerpt):
        items.append(f"Contenuto: {excerpt}")
    scope = " / ".join(
        part
        for part in (
            _text(record.get("area")),
            _text(record.get("branch")),
            _text(record.get("territory")),
        )
        if part
    )
    if scope:
        items.append(f"Ambito: {scope}")
    if _text(record.get("date")):
        data = _text(record.get("date"))
        iso = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:$|[T ])", data)
        items.append(f"Aggiornamento: {iso.group(3)}/{iso.group(2)}/{iso.group(1)}" if iso else f"Aggiornamento: {data}")
    registro = _text(record.get("registryNumber"))
    # Gli identificativi interni dell'indice (impronta e porzione: «normattiva:<sha256>:annesso1:chunk2») non sono
    # un numero di registro e, senza spazi, allargavano il riquadro di dettaglio oltre il bordo (03/11/2026).
    # Il numero di registro esiste solo per gli organismi di mediazione; per le norme è un codice interno.
    if registro and _text(record.get("kind")) == "mediazione" and not re.search(r"[0-9a-f]{24,}|chunk\d", registro, re.IGNORECASE):
        items.append(f"Numero di iscrizione: {registro}")
    if bool(record.get("contextCompleted")):
        items.append("Il testo della fonte è riportato in questa scheda.")
    source_label = _text(record.get("sourceLabel"))
    source_href = _text(record.get("sourceHref"))
    if source_label and ("ufficiale" in _text(record.get("sourceKind")).lower() or _is_official_href(source_href)):
        items.append(f"Fonte ufficiale: {source_label}")
        if source_href:
            if _text(record.get("officialContext")) or bool(record.get("contextCompleted")):
                items.append("Testo letto: anteprima in scheda e testo esteso disponibile nel riquadro dedicato.")
            else:
                items.append("Anteprima: testo integrale disponibile dalla fonte originale collegata.")
    elif source_label:
        items.append(f"Provenienza: {source_label}")
    return items[:6]


def _enrich_record_context(record: Mapping[str, Any]) -> dict[str, Any]:
    enriched = dict(record)
    excerpt = _short(
        enriched.get("sourceExcerpt")
        or enriched.get("subtitle")
        or enriched.get("summary")
        or enriched.get("title"),
        560,
    )
    enriched["sourceExcerpt"] = excerpt
    enriched.setdefault("officialContext", "")
    enriched.setdefault("contextSummary", "")
    enriched.setdefault("keyPoints", [])
    enriched.setdefault("operationalChecks", [])
    enriched.setdefault("contextCompleted", False)
    enriched["sourceContext"] = _record_context_items(enriched, excerpt)
    enriched["practicalUse"] = _record_practical_use(enriched)
    enriched["reliabilityNote"] = _record_reliability_note(enriched)
    enriched["followUpQuery"] = _record_follow_up_query(enriched)
    return enriched


def _same_context_text(left: Any, right: Any) -> bool:
    left_text = re.sub(r"\W+", " ", _text(left).lower()).strip()
    right_text = re.sub(r"\W+", " ", _text(right).lower()).strip()
    if not left_text or not right_text:
        return False
    if left_text == right_text:
        return True
    if min(len(left_text), len(right_text)) < 80:
        return False
    return left_text.startswith(right_text) or right_text.startswith(left_text)


def _is_low_value_search_row(row: Mapping[str, Any]) -> bool:
    return is_low_value_public_legal_record(
        source_code=row.get("source_code"),
        source_name=row.get("authority") or row.get("source_name"),
        title=row.get("title") or row.get("headline") or row.get("name"),
        body_text=" ".join(
            _text(value)
            for value in (
                row.get("excerpt"),
                row.get("content"),
                row.get("summary"),
                row.get("short_summary"),
                row.get("category"),
            )
            if _text(value)
        ),
        url=row.get("official_url") or row.get("source_url") or row.get("url"),
        category=row.get("category") or row.get("type") or row.get("entity_type"),
    )


def _int_or_zero(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _search_row_question_labels(row: Mapping[str, Any]) -> list[str]:
    labels: list[str] = []
    for item in _list(row.get("contextual_questions") or row.get("question_matrix")):
        if isinstance(item, Mapping):
            question = _text(item.get("question"))
        else:
            question = _text(item)
        if question and question not in labels:
            labels.append(question)
    return labels[:4]


def _search_row_reference_labels(row: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    norm_refs = [_text(item) for item in _list(row.get("norm_references")) if _text(item)]
    rg_refs = [_text(item) for item in _list(row.get("rg_references")) if _text(item)]
    if not norm_refs:
        for item in _list(row.get("legal_references")):
            if isinstance(item, Mapping) and _text(item.get("type")) in {"article", "act", "eu_act"}:
                label = _text(item.get("normalized_text") or item.get("text"))
                if label and label not in norm_refs:
                    norm_refs.append(label)
    return norm_refs[:8], rg_refs[:8]


def _search_row_evidence_type(row: Mapping[str, Any], excerpt: str) -> str:
    attachment_url = _text(row.get("attachment_url") or row.get("attachmentUrl"))
    attachment_type = _text(row.get("attachment_type") or row.get("attachmentType")).lower()
    context_chars = _int_or_zero(row.get("context_chars") or row.get("contextChars"))
    if attachment_url and context_chars > 0:
        if attachment_type == "pdf" or attachment_url.lower().split("?", 1)[0].endswith(".pdf"):
            return "PDF ufficiale letto"
        return "Allegato ufficiale letto"
    if attachment_url:
        return "Allegato ufficiale da completare"
    return "estratto fonte" if excerpt else "riferimento fonte"


def _search_row_key_points(row: Mapping[str, Any], excerpt: str) -> list[str]:
    points = [item for item in _list(row.get("key_points") or row.get("keyPoints")) if _text(item)]
    norm_refs, rg_refs = _search_row_reference_labels(row)
    attachment_url = _text(row.get("attachment_url") or row.get("attachmentUrl"))
    context_chars = _int_or_zero(row.get("context_chars") or row.get("contextChars"))
    destination = _text(row.get("publication_destination_label") or row.get("publicationDestinationLabel"))
    if destination:
        points.append(f"Destinazione: {destination}.")
    if norm_refs:
        points.append(f"Riferimenti normativi: {', '.join(norm_refs[:5])}.")
    if rg_refs:
        points.append(f"Riferimenti R.G.: {', '.join(rg_refs[:4])}.")
    if attachment_url and context_chars > 0:
        points.append("Allegato ufficiale letto: testo acquisito per Ricerca Legale e Lex.")
    elif attachment_url:
        points.append("Allegato ufficiale presente: lettura o OCR da completare.")
    if not points and excerpt:
        points.append(f"Contesto ricavato: {_short(excerpt, 300)}")
    seen: set[str] = set()
    deduped: list[str] = []
    for item in points:
        text = _text(item)
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        deduped.append(text)
    return deduped[:6]


def _search_row_operational_checks(row: Mapping[str, Any]) -> list[str]:
    checks = [item for item in _list(row.get("operational_checks") or row.get("operationalChecks")) if _text(item)]
    for question in _search_row_question_labels(row):
        checks.append(f"Domanda per Lex: {question}")
    seen: set[str] = set()
    deduped: list[str] = []
    for item in checks:
        text = _text(item)
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        deduped.append(text)
    return deduped[:6]


def _safe_search_record(row: Mapping[str, Any], index: int, *, search_query: str = "") -> dict[str, Any]:
    source_href = _safe_href(row.get("official_url") or row.get("source_url") or row.get("url"))
    source_label = _text(row.get("authority") or row.get("source_name") or row.get("source_code")) or _source_label_from_url(source_href)
    verified = bool(row.get("verified_reference") or row.get("is_official") or _is_official_href(source_href))
    kind = _search_type_label(row.get("type") or row.get("entity_type") or row.get("category"))
    title = _text(row.get("title") or row.get("headline") or row.get("name")) or "Fonte ricerca legale"
    raw_content = _text(row.get("content"))
    raw_excerpt = _text(row.get("excerpt") or row.get("summary") or row.get("short_summary") or raw_content)
    excerpt = _extract_reference_specific_excerpt(
        title,
        raw_excerpt,
        row.get("content"),
        row.get("summary"),
        row.get("short_summary"),
        query=search_query,
    )
    area, branch = _news_area_branch(
        {
            "matter_name": row.get("matter_name") or row.get("matter_slug") or row.get("category"),
            "submatter_name": row.get("submatter_name") or row.get("submatter_slug"),
            "news_type": row.get("type") or row.get("entity_type") or row.get("category"),
            "source_code": row.get("source_code"),
            "title": title,
        },
        excerpt,
    )
    official_context = _text(row.get("official_context") or row.get("officialContext"))
    if not official_context and verified and raw_content and len(raw_content) > max(len(excerpt), 900):
        official_context = _short(raw_content, 3600)
    context_summary = _text(row.get("context_summary") or row.get("contextSummary")) or _short(official_context or excerpt, 520)
    weak_listing = _looks_like_cumulative_gazzetta_listing(raw_excerpt)
    context_completed = bool(
        row.get("context_completed")
        or row.get("contextCompleted")
        or official_context
        or (verified and _is_official_href(source_href) and len(raw_excerpt) >= 360 and not weak_listing)
    )
    if context_completed and not official_context and verified and _is_official_href(source_href) and len(raw_excerpt) >= 360 and not weak_listing:
        official_context = _short(raw_excerpt, 2400)
    key_points = _search_row_key_points(row, excerpt)
    operational_checks = _search_row_operational_checks(row)
    return {
        "id": _text(row.get("id")) or f"ricerca_{index}",
        "kind": kind,
        "title": title,
        "subtitle": excerpt,
        "sourceExcerpt": excerpt,
        "officialContext": official_context,
        "contextSummary": context_summary,
        "keyPoints": key_points,
        "operationalChecks": operational_checks,
        "contextCompleted": context_completed,
        "sourceLabel": source_label,
        "sourceKind": "fonte ufficiale" if verified else "fonte da verificare",
        "sourceHref": source_href,
        "date": _text(row.get("published_at") or row.get("publication_date") or row.get("date") or row.get("created_at")),
        "area": area,
        "branch": branch or kind,
        "approvalLabel": "verificata" if verified else "da verificare",
        "approvalTone": "success" if verified else "warning",
        "legacyHref": "/ricerca-legale",
        "evidenceType": _search_row_evidence_type(row, excerpt),
    }


def _safe_public_source_record(source: Any, index: int) -> dict[str, Any]:
    source_href = _safe_href(_value(source, "url"))
    source_name = _text(_value(source, "source_name")) or _source_label_from_url(source_href)
    official = bool(_value(source, "official") or _is_official_href(source_href))
    excerpt = _short(_value(source, "excerpt"), 1400)
    kind = _search_type_label(_value(source, "source_type"))
    return {
        "id": _text(_value(source, "id")) or f"fonte_ufficiale_{index}",
        "kind": kind,
        "title": _text(_value(source, "title")) or "Fonte ufficiale",
        "subtitle": excerpt,
        "sourceExcerpt": excerpt,
        "sourceLabel": source_name,
        "sourceKind": "fonte ufficiale" if official else "fonte pubblica",
        "sourceHref": source_href,
        "date": _text(_value(source, "date")),
        "area": "Ricerca legale",
        "branch": source_name,
        "approvalLabel": "verificata" if official else "da verificare",
        "approvalTone": "success" if official else "warning",
        "legacyHref": "/ricerca-legale",
        "evidenceType": "estratto fonte" if excerpt else "riferimento fonte",
        "contextCompleted": False,
        "contextSummary": _short(excerpt, 520),
        "keyPoints": [f"Contesto ricavato: {_short(excerpt, 300)}"] if excerpt else [],
        "operationalChecks": [
            "Controlla pertinenza, decorrenza e testo ufficiale prima di usare il riferimento nel fascicolo.",
        ] if excerpt else [],
    }


def _safe_official_archive_record(row: Mapping[str, Any], index: int, *, archive: str) -> dict[str, Any]:
    source_label = _text(row.get("fonte")) or ("Normattiva" if archive == "normattiva" else "Gazzetta Ufficiale")
    title = _text(row.get("titolo")) or source_label
    excerpt = _short(row.get("testo") or row.get("excerpt") or row.get("contenuto"), 640)
    source_identity = _text(row.get("url_origine") or row.get("url"))
    source_href = _safe_href(source_identity)
    if archive == "normattiva" and re.fullmatch(
        r"urn:nir:stato:[a-z.]+:\d{4}-\d{2}-\d{2};\d+(?:[!@][A-Za-z0-9.:;-]+)?", source_identity, re.IGNORECASE
    ):
        from urllib.parse import quote
        # The index carries the authoritative NIR identity, not an HTTP URL.
        # Link the existing identity; never manufacture one from the title/query.
        source_href = "https://www.normattiva.it/uri-res/N2Ls?" + quote(source_identity, safe=":;.!@-")
    chunk_label = _text(row.get("articolo_o_chunk") or row.get("chunk") or row.get("chunk_id"))
    import hashlib
    full_text = str(row.get("normative_full_text") or "")
    native_article = row.get("normative_scope") == "articolo"
    native_verified = bool(native_article and full_text.strip() and
                           hashlib.sha256(full_text.encode()).hexdigest() == row.get("normative_full_text_sha256"))
    if native_verified and chunk_label:
        title = f"{title} — Art. {chunk_label}"
    return {
        "id": _text(row.get("chunk_id") or row.get("document_id") or row.get("id")) or f"{archive}_{index}",
        "officialContext": full_text if native_verified else "",
        "nativeArticleTextVerified": native_verified,
        "nativeArticleIdentity": repr((source_identity, row.get("hash_sha256"), row.get("normative_article_id"),
                                        chunk_label, row.get("normative_full_text_sha256"))) if native_verified else "",
        "kind": "normativa" if archive == "normattiva" else "news",
        "title": title,
        "subtitle": excerpt,
        "sourceExcerpt": excerpt,
        "sourceLabel": source_label,
        "sourceKind": "fonte ufficiale",
        "sourceHref": source_href,
        # Per una norma la data utile è quella del testo vigente acquisito (verifica), non quella dell'atto:
        # «16/03/1942» sull'art. 2043 c.c. faceva credere a un testo del 1942 (collaudo 21/11/2026).
        "date": (_text(row.get("data_acquisizione")) or _text(row.get("data")))[:10] if archive == "normattiva"
        else _text(row.get("data") or row.get("published_at") or row.get("data_acquisizione")),
        # I «topics» dell'archivio Normattiva sono parole chiave assegnate all'importazione (la L. 107/2015 risultava
        # «crisi_impresa_societario»): non sono una materia affidabile da mostrare all'avvocato.
        "area": "Normativa" if archive == "normattiva" else (_text(row.get("materia")) or "Gazzetta Ufficiale"),
        "branch": "Archivio Normattiva" if archive == "normattiva" else "Archivio Gazzetta Ufficiale",
        "approvalLabel": "testo ufficiale in archivio",
        "approvalTone": "success",
        "registryNumber": chunk_label,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "estratto fonte ufficiale" if excerpt else "riferimento fonte ufficiale",
        "contextCompleted": bool(excerpt),
        "contextSummary": excerpt,
        "keyPoints": [f"Estratto ufficiale: {excerpt}"] if excerpt else [],
        "operationalChecks": [
            "Verifica testo vigente, decorrenza e collegamenti prima dell'uso professionale.",
        ] if excerpt else [],
    }


def _template_source_role_label(source: Mapping[str, Any]) -> str:
    role = _text(source.get("coverage_role")).lower()
    source_type = _text(source.get("source_type")).lower()
    if role == "base_comune":
        return "fonte generale"
    if role == "specifica":
        return "fonte specifica"
    if role == "secondaria_collegata":
        return "fonte secondaria collegata"
    if role == "telematica":
        return "fonte telematica"
    if role == "autorita":
        return "autorità competente"
    if role == "deontologia":
        return "presidio deontologico"
    if role == "ordinamento_professionale":
        return "ordinamento professionale"
    if source_type:
        return source_type
    return "fonte modello"


def _template_source_tone(source: Mapping[str, Any]) -> str:
    if bool(source.get("deprecated")):
        return "warning"
    role = _text(source.get("coverage_role")).lower()
    if role in {"specifica", "telematica", "autorita", "deontologia", "ordinamento_professionale", "secondaria_collegata"}:
        return "success"
    if role == "base_comune":
        return "info"
    return "neutral"


def _template_atti_source_record(source: Mapping[str, Any], index: int) -> dict[str, Any]:
    source_id = _text(source.get("id")) or f"fonte_modello_{index}"
    title = _text(source.get("title")) or _text(source.get("source_title")) or "Fonte modello"
    source_title = _text(source.get("source_title")) or title
    article = _text(source.get("article"))
    reason = _short(source.get("reason_for_application"), 900)
    role_label = _template_source_role_label(source)
    source_type = _text(source.get("source_type")) or "normativa"
    scope = _text(source.get("scope")) or "specifica"
    prefixes = [_text(item) for item in _list(source.get("applies_to_prefixes")) if _text(item)]
    terms = [_text(item) for item in _list(source.get("match_terms")) if _text(item)]
    source_href = _safe_href(source.get("official_url"))
    deprecated = bool(source.get("deprecated"))
    key_points = [
        f"Fonte: {source_title}",
        f"Ruolo nel modello: {role_label}",
        f"Ambito: {scope}",
    ]
    if article:
        key_points.append(f"Riferimento: {article}")
    if prefixes:
        key_points.append(f"Modelli collegati per prefisso: {', '.join(prefixes[:12])}")
    if terms:
        key_points.append(f"Termini di attivazione: {', '.join(terms[:8])}")
    operational_checks = [
        "Verificare nel modello specifico rito, competenza, termini, deposito e documenti richiesti.",
        "Controllare decorrenza, regime transitorio e fonte collegata prima dell'uso in atto.",
        "La fonte generale non chiude l'audit se manca una fonte specifica o collegata.",
    ]
    if role_label in {"presidio deontologico", "ordinamento professionale"}:
        operational_checks.append("Verificare informazione al cliente, mandato, compenso, conflitto e riservatezza.")
    if role_label in {"fonte telematica", "fonte secondaria collegata"}:
        operational_checks.append("Verificare specifiche tecniche, formato deposito, ricevute e canale telematico.")
    return {
        "id": f"template-atti-source:{source_id}",
        "kind": "fonte modello",
        "title": title,
        "subtitle": reason,
        "sourceExcerpt": reason,
        "officialContext": reason,
        "contextSummary": reason,
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": operational_checks,
        "contextCompleted": True,
        "contextStatus": "Fonte censita e collegata ai modelli Template Atti",
        "contextSource": "Registro fonti ufficiali Template Atti",
        "sourceLabel": source_title,
        "sourceKind": role_label,
        "sourceHref": source_href,
        "date": _text(source.get("last_verified_at")) or TEMPLATE_ATTI_SOURCES_VERIFIED_AT,
        "area": source_type,
        "branch": article or scope,
        "approvalLabel": "audit modello" if not deprecated else "fonte transitoria",
        "approvalTone": _template_source_tone(source),
        "stateLabel": _text(source.get("verification_status")) or "fonte verificata",
        "stateTone": "warning" if deprecated else "success",
        "registryNumber": ", ".join(prefixes[:10]),
        "legacyHref": "/ricerca-legale",
        "evidenceType": "fonte ufficiale modello",
        "registryKind": TEMPLATE_ATTI_SOURCES_REGISTRY_VERSION,
        "registrySection": scope,
    }


def _template_atti_source_records(warnings: list[dict[str, str]]) -> list[dict[str, Any]]:
    try:
        return [
            _template_atti_source_record(source, index)
            for index, source in enumerate(TEMPLATE_ATTI_LEGAL_SOURCES, start=1)
            if isinstance(source, Mapping)
        ]
    except Exception:
        warnings.append(_warning("fonti_template_atti_non_disponibili", "Fonti ufficiali dei modelli non disponibili in Ricerca Legale."))
        return []


def _template_atti_source_items(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    total = len(records)
    role_counts: dict[str, int] = {}
    for record in records:
        role = _text(record.get("sourceKind")) or "fonte"
        role_counts[role] = role_counts.get(role, 0) + 1
    linked_count = sum(
        1
        for record in records
        if _text(record.get("sourceKind")).lower() not in {"fonte generale", ""}
    )
    items = [
        _item("template_fonti_totali", "Fonti modello censite", total, f"Registro {TEMPLATE_ATTI_SOURCES_REGISTRY_VERSION}", "primary"),
        _item("template_fonti_collegate", "Fonti specifiche o collegate", linked_count, "Richieste dall'audit dei modelli", "success" if linked_count else "warning"),
        _item("template_fonti_verifica", "Ultima verifica", TEMPLATE_ATTI_SOURCES_VERIFIED_AT, "Fonti web ufficiali riportate in Ricerca Legale", "info"),
    ]
    for index, (role, count) in enumerate(sorted(role_counts.items()), start=1):
        items.append(_item(f"template_ruolo_{index}", role, count, "Ruolo fonte nel registro modelli", "success" if role != "fonte generale" else "info"))
    return items


def _normative_table_rows(manager: Any, table_id: str, *, limit: int = 3) -> list[dict[str, Any]]:
    normative_tables = getattr(manager, "normative_tables", None)
    rows_fn = getattr(normative_tables, "rows", None)
    if not table_id or rows_fn is None:
        return []
    try:
        rows = rows_fn(table_id)
    except Exception:
        return []
    return [dict(row) for row in list(rows or [])[:limit] if isinstance(row, Mapping)]


def _normative_all_references(
    manager: Any,
    normative_snapshot: Mapping[str, Any],
    warnings: list[dict[str, str]],
) -> list[dict[str, Any]]:
    normative_tables = getattr(manager, "normative_tables", None)
    catalog_fn = getattr(normative_tables, "catalogo_riferimenti_normativi", None)
    if catalog_fn is not None:
        try:
            rows = catalog_fn()
            return [dict(row) for row in rows or [] if isinstance(row, Mapping)]
        except Exception:
            warnings.append(
                _warning(
                    "db_normativa_riferimenti_parziali",
                    "Catalogo completo dei riferimenti normativi non disponibile: uso l'anteprima del tenant corrente.",
                )
            )
    return [dict(row) for row in _list(normative_snapshot.get("riferimenti_normativi")) if isinstance(row, Mapping)]


def _normative_sources(row: Mapping[str, Any]) -> tuple[list[str], list[str], list[str]]:
    sources = [source for source in _list(row.get("sources")) if isinstance(source, Mapping)]
    source_titles: list[str] = []
    source_urls: list[str] = []
    source_codes: list[str] = []
    for source in sources:
        title = _text(source.get("title"))
        url = _safe_href(source.get("url"))
        code = _text(source.get("code"))
        if title and title not in source_titles:
            source_titles.append(title)
        if url and url not in source_urls:
            source_urls.append(url)
        if code and code not in source_codes:
            source_codes.append(code)
    for code in _list(row.get("source_codes")):
        text = _text(code)
        if text and text not in source_codes:
            source_codes.append(text)
    return source_titles, source_urls, source_codes


def _normative_table_use_label(row: Mapping[str, Any]) -> str:
    table_id = _text(row.get("id")).lower()
    category = _text(row.get("category")).lower()
    title = _text(row.get("title")).lower()
    haystack = f"{table_id} {category} {title}"
    if "contributo_unificato" in haystack:
        return "calcolo contributo unificato, anticipazioni, valore causa ed esenzioni"
    if "tariffario" in haystack or "compensi" in haystack:
        return "preventivo, compenso, parametri forensi, fasi e controllo equo compenso"
    if "interesse_legale" in haystack or "mora" in haystack or "tasso" in haystack:
        return "conteggi interessi, mora, usura, rivalutazioni e domanda economica"
    if "pignoramento" in haystack or "assegno_sociale" in haystack:
        return "esecuzione presso terzi, quota pignorabile, minimo vitale e strategia recupero credito"
    if "mediazione" in haystack:
        return "condizione di procedibilità, organismo, costi, istanza e verbale di mediazione"
    if "appalti" in haystack or "anac" in haystack:
        return "contratti pubblici, soglie, rito, autorità competente e documenti di gara"
    if "istat" in haystack or "foi" in haystack or "nic" in haystack:
        return "rivalutazione monetaria, canoni, assegni e poste economiche indicizzate"
    if "riferimenti_normativi" in haystack:
        return "collegamento tra redattori, modelli, motori di calcolo e fonte normativa"
    return "controllo operativo della pratica, del modello, dei costi o della fonte applicabile"


def _normative_table_checks(row: Mapping[str, Any], sample_rows: list[dict[str, Any]]) -> list[str]:
    use_label = _normative_table_use_label(row)
    checks = [
        f"Usare la tabella per {use_label}, non come parere automatico.",
        "Il sistema deve collegare data, valore, rito, materia e fonte vigente prima di proporre il dato in un atto.",
        "Se la tabella richiede controllo, il motore deve completare fonte primaria, autorità competente e audit prima dell'uso operativo.",
    ]
    haystack = f"{row.get('id', '')} {row.get('category', '')} {row.get('title', '')}".lower()
    if "contributo_unificato" in haystack:
        checks.append("Controllare valore della causa, esenzioni, rito speciale, pagamento e prova del contributo.")
    if "tariffario" in haystack or "compensi" in haystack:
        checks.append("Verificare mandato, informativa al cliente, preventivo, fasi effettive e presidio deontologico.")
    if "interesse" in haystack or "mora" in haystack or "tasso" in haystack or "istat" in haystack:
        checks.append("Agganciare periodo esatto, capitale, decorrenza, prova del credito e domanda giudiziale.")
    if "pignoramento" in haystack or "assegno_sociale" in haystack:
        checks.append("Verificare natura del credito, limiti ex art. 545 c.p.c., accredito conto e provvedimento del giudice.")
    if "mediazione" in haystack:
        checks.append("Verificare materia obbligatoria, invito, organismo competente, adesione, verbale ed effetti sui termini.")
    if sample_rows:
        campioni = [_short(_campione_leggibile(row), 90) for row in sample_rows[:2]]
        if any(campioni):
            checks.append("Righe lette dalla tabella dello studio: " + "; ".join(c for c in campioni if c))
    return checks[:6]


@lru_cache(maxsize=1)
def _descrizioni_tabelle_seed() -> dict[str, str]:
    try:
        from pct.normative_tables import canonical_table_definitions

        return {key: _text(value.get("description")) for key, value in canonical_table_definitions().items()}
    except Exception:
        return {}


_CODICI_FONTE_LEGGIBILI = {
    "normattiva": "Normattiva",
    "gazzetta_ufficiale": "Gazzetta Ufficiale",
    "cassa_forense": "Cassa Forense",
    "istat": "ISTAT",
    "registro_mediazione": "Registro degli organismi di mediazione",
    "bancaditalia": "Banca d'Italia",
}


def _codice_leggibile(value: Any) -> str:
    """Codici di fonte o categoria delle tabelle normative in forma leggibile (niente chiavi a video)."""
    code = _text(value)
    return _CODICI_FONTE_LEGGIBILI.get(code, code.replace("_", " "))


def _normative_table_record(
    manager: Any,
    row: Mapping[str, Any],
    index: int,
) -> dict[str, Any]:
    table_id = _text(row.get("id")) or f"tabella_normativa_{index}"
    title = _text(row.get("title")) or table_id
    # Le descrizioni sono testi del software, non dati normativi: vale quella del seed corrente anche se
    # l'archivio salvato non è stato ancora riallineato (LEX-26, «pignorabilita», «Importi annuali»).
    description = _short(_descrizioni_tabelle_seed().get(table_id) or row.get("description"), 520)
    category = _text(row.get("category")) or "normativa"
    status = _text(row.get("sync_status")) or "da verificare"
    status_label = {
        "sincronizzata": "controllo automatico completato",
        "aggiornata": "controllo automatico completato",
        "verifica_richiesta": "controllo automatico da completare",
        "da_verificare": "controllo automatico da completare",
        "da verificare": "controllo automatico da completare",
        # Il controllo online della fonte non è riuscito, ma i valori restano quelli delle tabelle del software,
        # ciascuna con norma e Gazzetta: la scheda li mostra invece di dire solo «fonte non raggiungibile».
        "fonte_non_raggiungibile": "valori dalle tabelle del software",
    }.get(status.lower(), status.replace("_", " "))
    warning = _short(row.get("last_warning"), 360)
    if status.lower() == "fonte_non_raggiungibile":
        warning = ("L'ultimo controllo online della fonte ufficiale non è riuscito: i valori sono quelli delle "
                   "tabelle del software, con la norma e la Gazzetta indicate per ciascuna voce.")
    source_titles, source_urls, _source_codes = _normative_sources(row)
    samples = _normative_table_rows(manager, table_id, limit=3)
    sample_count = len(samples)
    try:
        normative_tables = getattr(manager, "normative_tables", None)
        rows_fn = getattr(normative_tables, "rows", None)
        total_rows = len(list(rows_fn(table_id))) if rows_fn is not None else sample_count
    except Exception:
        total_rows = sample_count
    source_href = source_urls[0] if source_urls else ""
    source_label = ", ".join(source_titles[:2]) or "DB normativa IUSENTRA"
    vigente = _valore_vigente(manager, table_id)
    source_excerpt_parts = [
        description,
        vigente,
        f"Uso studio: {_normative_table_use_label(row)}.",
        f"Stato: {status_label}.",
    ]
    if total_rows:
        source_excerpt_parts.append(f"Voci della tabella: {total_rows}.")
    campioni = [_short(_campione_leggibile(sample), 120) for sample in samples[:3]]
    campioni = [campione for campione in campioni if campione]
    if campioni:
        source_excerpt_parts.append("Esempi di righe: " + "; ".join(campioni) + ".")
    if source_titles:
        source_excerpt_parts.append("Fonti: " + "; ".join(source_titles[:4]) + ".")
    if warning:
        source_excerpt_parts.append("Avviso: " + _avviso_fonte_leggibile(warning))
    excerpt = _short(" ".join(part for part in source_excerpt_parts if part), 900)
    key_points = [
        f"Tabella: {title}",
        f"Categoria: {category}",
        f"Uso operativo: {_normative_table_use_label(row)}",
        f"Stato: {status_label}",
    ]
    if vigente:
        key_points.insert(0, vigente)
    if total_rows:
        key_points.append(f"Voci della tabella: {total_rows}")
    if source_titles:
        key_points.append(f"Fonti presidiate: {', '.join(source_titles[:4])}")
    return {
        "id": f"normative-table:{table_id}",
        "kind": "db normativa",
        "title": title,
        "subtitle": excerpt,
        "sourceExcerpt": excerpt,
        "officialContext": excerpt,
        "contextSummary": _short(excerpt, 520),
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": _normative_table_checks(row, samples),
        "contextCompleted": True,
        "contextStatus": "Tabella delle norme del software",
        "contextSource": "Tabelle normative di IUSENTRA",
        "sourceLabel": source_label,
        "sourceKind": "tabella normativa operativa",
        "sourceHref": source_href,
        "date": _text(row.get("last_synced_at")),
        "area": _codice_leggibile(category),
        "branch": ", ".join(_codice_leggibile(item) for item in _list(row.get("watch_source_ids")) if _text(item)) or "fonti operative",
        "approvalLabel": status_label,
        "approvalTone": "info" if status.lower() == "fonte_non_raggiungibile" else _tone(status),
        "stateLabel": status_label,
        "stateTone": "info" if status.lower() == "fonte_non_raggiungibile" else _tone(status),
        "registryNumber": f"{total_rows} righe" if total_rows else _text(row.get("versions_count")),
        "legacyHref": "/ricerca-legale",
        "evidenceType": "tabella normativa strutturata",
        "registryKind": "db_normativa",
        "registrySection": category,
    }


def _valore_vigente(manager: Any, table_id: str) -> str:
    """La voce in vigore oggi per le tabelle a periodi (interesse legale, tassi): data italiana, norma e Gazzetta."""
    try:
        righe = list(getattr(getattr(manager, "normative_tables", None), "rows")(table_id))
    except Exception:
        return ""
    oggi = datetime.now(timezone.utc).date().isoformat()
    for riga in righe:
        inizio, fine, tasso = _text(riga.get("start")), _text(riga.get("end")), riga.get("rate")
        if tasso is None or not inizio or not (inizio <= oggi <= (fine or "9999-12-31")):
            continue
        dal = "/".join(reversed(inizio.split("-")))
        valore = f"{float(tasso):.2f}".replace(".", ",")
        estremi = "; ".join(_text(riga.get(k)) for k in ("decreto", "gazzetta") if _text(riga.get(k)))
        return f"In vigore dal {dal}: {valore}%" + (f" ({estremi})" if estremi else "") + "."
    return ""


def _normative_reference_record(row: Mapping[str, Any], index: int) -> dict[str, Any]:
    reference_code = _text(row.get("reference_code")) or f"riferimento_normativo_{index}"
    title = _text(row.get("title")) or reference_code
    article = _text(row.get("article"))
    description = _short(row.get("description"), 520)
    source_href = _safe_href(row.get("url"))
    source_label = _source_label_from_url(source_href) if source_href else "DB normativa IUSENTRA"
    areas = [_text(item) for item in _list(row.get("areas")) if _text(item)]
    tipologie = [_text(item) for item in _list(row.get("tipologie_labels")) if _text(item)]
    motori = [_text(item) for item in _list(row.get("motori")) if _text(item)]
    redattori = [_text(item) for item in _list(row.get("redattori")) if _text(item)]
    watch_ids = [_text(item) for item in _list(row.get("watch_source_ids")) if _text(item)]
    excerpt = _short(
        " ".join(
            part
            for part in (
                article,
                description,
                "Aree: " + ", ".join(areas[:4]) if areas else "",
                "Tipologie: " + ", ".join(tipologie[:4]) if tipologie else "",
                "Motori: " + ", ".join(motori[:3]) if motori else "",
                "Redattori: " + ", ".join(redattori[:3]) if redattori else "",
            )
            if part
        ),
        900,
    )
    key_points = [
        f"Riferimento: {article or title}",
        f"Titolo operativo: {title}",
    ]
    if areas:
        key_points.append(f"Aree pratica: {', '.join(areas[:5])}")
    if tipologie:
        key_points.append(f"Tipologie collegate: {', '.join(tipologie[:5])}")
    if motori:
        key_points.append(f"Motori software: {', '.join(motori[:4])}")
    if redattori:
        key_points.append(f"Redattori/modelli: {', '.join(redattori[:4])}")
    checks = [
        "Usare il riferimento per collegare strategia, modello, calcolo e fonte normativa del caso concreto.",
        "Verificare testo vigente, ambito applicativo, rito, competenza e prove prima della citazione in atto.",
        "Se il riferimento apre termini o costi, aggiornare scadenziario, agenda, modello e domanda Lex collegata.",
    ]
    if watch_ids:
        checks.append(f"Fonti monitorate: {', '.join(watch_ids[:5])}.")
    return {
        "id": f"normative-reference:{reference_code}",
        "kind": "db normativa",
        "title": title,
        "subtitle": excerpt,
        "sourceExcerpt": excerpt,
        "officialContext": excerpt,
        "contextSummary": _short(excerpt, 520),
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": checks[:6],
        "contextCompleted": True,
        "contextStatus": "Riferimento normativo strutturato nel DB normativa",
        "contextSource": "DB normativa tenant-aware",
        "sourceLabel": source_label,
        "sourceKind": "riferimento normativo strutturato",
        "sourceHref": source_href,
        "date": _text(row.get("last_synced_at") or row.get("updated_at")),
        "area": ", ".join(areas[:3]) or "normativa",
        "branch": article or ", ".join(tipologie[:3]) or "riferimenti",
        "approvalLabel": "strutturato",
        "approvalTone": "success" if source_href else "warning",
        "stateLabel": "collegato a motori e redattori" if motori or redattori else "riferimento",
        "stateTone": "success",
        "registryNumber": reference_code,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "riferimento normativo strutturato",
        "registryKind": "db_normativa",
        "registrySection": "riferimenti_normativi",
    }


def _normative_db_records(
    manager: Any,
    snapshot: Mapping[str, Any],
    warnings: list[dict[str, str]],
) -> list[dict[str, Any]]:
    normative_snapshot = _dict(snapshot.get("normative_tables"))
    records: list[dict[str, Any]] = []
    for index, row in enumerate(_list(normative_snapshot.get("tabelle")), start=1):
        if isinstance(row, Mapping):
            records.append(_normative_table_record(manager, row, index))
    references = _normative_all_references(manager, normative_snapshot, warnings)
    for index, row in enumerate(references, start=1):
        if isinstance(row, Mapping):
            records.append(_normative_reference_record(row, index))
    return records


def _normative_db_items(records: list[dict[str, Any]], snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    normative_snapshot = _dict(snapshot.get("normative_tables"))
    table_records = [record for record in records if _text(record.get("id")).startswith("normative-table:")]
    reference_records = [record for record in records if _text(record.get("id")).startswith("normative-reference:")]
    return [
        _item(
            "db_normativa_tabelle",
            "Tabelle operative",
            int(normative_snapshot.get("totali") or len(table_records)),
            "Tassi, soglie, contributi, tariffari, mediazione e registri utili allo studio.",
            "success" if table_records else "warning",
        ),
        _item(
            "db_normativa_sincronizzate",
            "Sincronizzate",
            int(normative_snapshot.get("sincronizzate") or 0),
            "Tabelle con fonte o seed operativo allineato.",
            "success" if int(normative_snapshot.get("sincronizzate") or 0) else "neutral",
        ),
        _item(
            "db_normativa_verifica",
            "Controllo fonte",
            int(normative_snapshot.get("verifica_richiesta") or 0),
            "Tabelle non coperte finché fonte, data e valore vigente non sono riallineati.",
            "warning" if int(normative_snapshot.get("verifica_richiesta") or 0) else "success",
        ),
        _item(
            "db_normativa_riferimenti",
            "Riferimenti collegati",
            int(normative_snapshot.get("riferimenti_normativi_totali") or len(reference_records)),
            "Collegamenti tra norme, motori, redattori e modelli.",
            "success" if reference_records else "neutral",
        ),
    ]


_GUIDA_PRATICA_GIURISPRUDENZA_KEYS = {
    "ministero_sentenze_provvedimenti",
    "cassazione_sentenzeweb",
    "cassazione_italgiure",
    "corte_costituzionale_pronunce",
    "giustizia_amministrativa_provvedimenti",
    "giustizia_tributaria_banca_dati",
    "ejustice_ecli",
    "curia_giurisprudenza_ue",
    "hudoc_cedu",
}
_GUIDA_PRATICA_UDIENZA_KEYS = {
    "pst_udienze_da_remoto_2023",
    "ministero_giustizia_127ter_2023",
}
_GUIDA_PRATICA_AUTORITA_HINTS = (
    "ANAC",
    "AGCM",
    "ENAC",
    "INPS",
    "INAIL",
    "IVASS",
    "CONSAP",
    "CONSOB",
    "Banca d'Italia",
    "UIBM",
    "MEF",
)


def _guida_pratica_source_kind(source_id: str, source: Mapping[str, Any]) -> str:
    if source_id in _GUIDA_PRATICA_GIURISPRUDENZA_KEYS:
        return "fonte giurisprudenziale"
    if source_id in _GUIDA_PRATICA_UDIENZA_KEYS:
        return "fonte udienza e provvedimento"
    ente = _text(source.get("ente"))
    if ente == "Normattiva":
        return "fonte normativa"
    if "Ministero" in ente or "Portale Servizi Telematici" in ente:
        return "fonte ministeriale"
    if any(hint in ente for hint in _GUIDA_PRATICA_AUTORITA_HINTS):
        return "autorità competente"
    return "fonte ufficiale Guida Pratica"


def _guida_pratica_source_record(source_id: str, source: Mapping[str, Any]) -> dict[str, Any]:
    title = _text(source.get("titolo")) or source_id
    ente = _text(source.get("ente")) or "Fonte"
    ambito = _short(source.get("ambito"), 900)
    role_label = _guida_pratica_source_kind(source_id, source)
    checks = [
        "Verificare testo vigente, decorrenza, rito e competenza prima di usare la fonte nell'atto.",
        "Collegare la fonte a fascicolo, template e scadenziario solo dopo aver confermato fatti, documenti e termini.",
        "Lex deve dichiarare se la fonte è normativa, tecnica, autorità competente, udienza/provvedimento o giurisprudenza.",
    ]
    if role_label == "fonte giurisprudenziale":
        checks.append("Prima di citare una sentenza, verificare numero, data, organo, massima/estratto e coerenza con l'esito della pratica.")
    if role_label == "fonte udienza e provvedimento":
        checks.append("Controllare provvedimento di fissazione, modalità d'udienza, termine per note e prova del deposito.")
    if role_label == "autorità competente":
        checks.append("Verificare modulistica, reclamo/segnalazione, presupposti amministrativi e stato della pratica presso l'autorità.")
    return {
        "id": f"guida-pratica-source:{source_id}",
        "kind": "fonte Guida Pratica",
        "title": title,
        "subtitle": ambito,
        "sourceExcerpt": ambito,
        "officialContext": ambito,
        "contextSummary": ambito,
        "sourceContext": [
            f"Ente: {ente}",
            f"Ruolo nel RAG: {role_label}",
            f"Ambito: {ambito}",
        ],
        "keyPoints": [
            f"Fonte: {title}",
            f"Ente: {ente}",
            f"Ambito operativo: {ambito}",
        ],
        "operationalChecks": checks,
        "contextCompleted": True,
        "contextStatus": "Fonte censita per Guida Pratica, scadenziario e RAG Lex",
        "contextSource": "Registro fonti web Guida Pratica",
        "sourceLabel": ente,
        "sourceKind": role_label,
        "sourceHref": _safe_href(source.get("url")),
        "date": GUIDA_PRATICA_WEB_VERIFIED_ON,
        "area": "Guida Pratica e RAG Legal",
        "branch": role_label,
        "approvalLabel": "fonte web verificata",
        "approvalTone": "success",
        "stateLabel": "consultabile nella ricerca",
        "stateTone": "success",
        "registryNumber": source_id,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "fonte web Guida Pratica",
        "registryKind": "guida_pratica_web_enrichment",
        "registrySection": role_label,
    }


def _guida_pratica_source_records(warnings: list[dict[str, str]]) -> list[dict[str, Any]]:
    try:
        return [
            _guida_pratica_source_record(source_id, source)
            for source_id, source in sorted(GUIDA_PRATICA_WEB_SOURCE_LIBRARY.items())
            if isinstance(source, Mapping)
        ]
    except Exception:
        warnings.append(_warning("fonti_guida_pratica_non_disponibili", "Fonti Guida Pratica non disponibili in Ricerca Legale."))
        return []


def _guida_pratica_source_items(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    role_counts: dict[str, int] = {}
    for record in records:
        role = _text(record.get("sourceKind")) or "fonte"
        role_counts[role] = role_counts.get(role, 0) + 1
    items = [
        _item("guida_fonti_totali", "Fonti Guida/RAG", len(records), f"Verificate il {GUIDA_PRATICA_WEB_VERIFIED_ON}", "primary"),
        _item(
            "guida_fonti_giurisprudenza",
            "Sentenze e giurisprudenza",
            role_counts.get("fonte giurisprudenziale", 0),
            "Cassazione, Corte costituzionale, TAR/Consiglio di Stato, tributaria, UE e CEDU",
            "success" if role_counts.get("fonte giurisprudenziale", 0) else "warning",
        ),
        _item(
            "guida_fonti_udienze",
            "Udienze e decreti",
            role_counts.get("fonte udienza e provvedimento", 0),
            "PST/DGSIA e Ministero per udienze da remoto, note scritte e provvedimenti",
            "success" if role_counts.get("fonte udienza e provvedimento", 0) else "warning",
        ),
    ]
    for index, (role, count) in enumerate(sorted(role_counts.items()), start=1):
        items.append(_item(f"guida_ruolo_{index}", role, count, "Ruolo fonte nel RAG Guida Pratica", "success"))
    return items


def _practice_research_record(entry: Mapping[str, Any], index: int) -> dict[str, Any]:
    entry_id = _text(entry.get("id")) or f"materia_{index}"
    title = _text(entry.get("title")) or entry_id
    area = _text(entry.get("area")) or "Materia"
    scope = _text(entry.get("scope"))
    sources = [source for source in _list(entry.get("official_sources")) if isinstance(source, Mapping)]
    source_labels = [
        " - ".join(
            part
            for part in (
                _text(source.get("label")),
                _text(source.get("authority")),
            )
            if part
        )
        for source in sources
    ]
    source_urls = [_safe_href(source.get("url")) for source in sources if _safe_href(source.get("url"))]
    articles = [_text(item) for item in _list(entry.get("articles_and_codes")) if _text(item)]
    decrees = [_text(item) for item in _list(entry.get("decrees_and_rules")) if _text(item)]
    case_law = [_text(item) for item in _list(entry.get("case_law_and_hearings")) if _text(item)]
    acts = [_text(item) for item in _list(entry.get("acts_to_prepare")) if _text(item)]
    deadlines = [_text(item) for item in _list(entry.get("deadlines_tasks")) if _text(item)]
    lex_questions = [_text(item) for item in _list(entry.get("lex_questions")) if _text(item)]
    research_queries = [_text(item) for item in _list(entry.get("research_queries")) if _text(item)]
    key_points = [
        f"Materia: {area}",
        f"Perimetro reale: {scope}",
    ]
    if source_labels:
        key_points.append(f"Fonti ufficiali collegate: {'; '.join(source_labels[:5])}")
    if articles:
        key_points.append(f"Norme e articoli specifici: {'; '.join(articles[:4])}")
    if decrees:
        key_points.append(f"Decreti e regole tecniche specifiche: {'; '.join(decrees[:4])}")
    if case_law:
        key_points.append(f"Udienze, sentenze e provvedimenti da monitorare: {'; '.join(case_law[:4])}")
    operational_checks = [
        "Ricerca web svolta e trasformata in matrice pratica IUSENTRA, non in promemoria generico.",
        *[f"Atto da produrre: {item}" for item in acts],
        *[f"Scadenza o task da alimentare: {item}" for item in deadlines],
        *[f"Domanda Lex di audit: {item}" for item in lex_questions],
        *[f"Query fonte ufficiale tracciata: {item}" for item in research_queries],
    ]
    return {
        "id": f"practice-research:{entry_id}",
        "kind": "matrice pratica legale",
        "title": title,
        "subtitle": scope,
        "sourceExcerpt": scope,
        "officialContext": " | ".join(key_points),
        "contextSummary": f"{area}: {scope}",
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": operational_checks,
        "legalMaterials": [scope, *source_labels],
        "articlesAndCodes": articles,
        "decreesAndRules": decrees,
        "caseLawAndHearings": case_law,
        "researchSteps": research_queries,
        "contextCompleted": True,
        "contextStatus": "Matrice pratica pubblicata in Ricerca Legale e destinata a Lex/RAG",
        "contextSource": "Matrice ricerche legali per materia",
        "sourceLabel": source_labels[0] if source_labels else "Fonti ufficiali materia",
        "sourceKind": "matrice pratica con fonti ufficiali",
        "sourceHref": source_urls[0] if source_urls else "/ricerca-legale",
        "date": "2026-06-06",
        "area": area,
        "branch": "copertura pratica",
        "approvalLabel": "copertura pratica pubblicata",
        "approvalTone": "success",
        "stateLabel": "sincronizzata e pubblicata",
        "stateTone": "success",
        "registryNumber": entry_id,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "ricerca web per materia",
        "registryKind": "matrice_pratiche_legali",
        "registrySection": area,
    }


def _practice_research_records() -> list[dict[str, Any]]:
    return [
        _practice_research_record(entry, index)
        for index, entry in enumerate(LEGAL_PRACTICE_RESEARCH_MATRIX, start=1)
        if isinstance(entry, Mapping)
    ]


def _practice_reference_parent_titles() -> dict[str, str]:
    return {
        _text(entry.get("id")): _text(entry.get("title")) or _text(entry.get("id"))
        for entry in LEGAL_PRACTICE_RESEARCH_MATRIX
        if isinstance(entry, Mapping) and _text(entry.get("id"))
    }


def _practice_nominal_reference_record(entry: Mapping[str, Any], index: int) -> dict[str, Any]:
    reference_id = _text(entry.get("id")) or f"riferimento_{index}"
    label = _text(entry.get("label")) or reference_id
    kind = _text(entry.get("kind")) or "riferimento ufficiale"
    authority = _text(entry.get("authority")) or "Fonte ufficiale"
    url = _safe_href(entry.get("url"))
    articles = _text(entry.get("articles"))
    practical_use = _text(entry.get("use"))
    verified_on = _text(entry.get("verified_on"))
    web_search_query = _text(entry.get("web_search_query"))
    practice_steps = [_text(item) for item in _list(entry.get("practice_steps")) if _text(item)]
    lex_questions = [_text(item) for item in _list(entry.get("lex_questions")) if _text(item)]
    parent_titles = _practice_reference_parent_titles()
    practice_ids = [_text(item) for item in _list(entry.get("practice_ids")) if _text(item)]
    linked_practices = [parent_titles.get(item, item) for item in practice_ids if parent_titles.get(item, item)]
    key_points = [
        f"Riferimento nominale: {label}",
        f"Autorità/fonte ufficiale: {authority}",
        f"Tipo: {kind}",
    ]
    if articles:
        key_points.append(f"Articoli, atti o contenuto specifico: {articles}")
    if linked_practices:
        key_points.append(f"Materie/pratiche collegate: {'; '.join(linked_practices[:8])}")
    if practical_use:
        key_points.append(f"Uso operativo: {practical_use}")
    if verified_on:
        key_points.append(f"Ricerca web verificata il {verified_on}")
    if web_search_query:
        key_points.append(f"Query di controllo: {web_search_query}")
    for step in practice_steps[:4]:
        key_points.append(f"Passaggio operativo: {step}")
    for question in lex_questions[:3]:
        key_points.append(f"Domanda Lex da superare: {question}")
    operational_checks = [
        f"Fonte ufficiale nominale tracciata: {label}.",
        f"Autorità competente: {authority}.",
    ]
    if articles:
        operational_checks.append(f"Riferimento specifico da usare nella pratica: {articles}.")
    if practical_use:
        operational_checks.append(f"Output operativo: {practical_use}.")
    if verified_on:
        operational_checks.append(f"Ricerca web verificata il {verified_on}.")
    for step in practice_steps:
        operational_checks.append(f"Passaggio da presidiare: {step}.")
    for question in lex_questions:
        operational_checks.append(f"Test Lex: {question}.")
    for practice in linked_practices:
        operational_checks.append(f"Collegata alla pratica: {practice}.")
    return {
        "id": f"practice-reference:{reference_id}",
        "kind": kind,
        "title": label,
        "subtitle": practical_use,
        "sourceExcerpt": practical_use or articles,
        "officialContext": " | ".join(key_points),
        "contextSummary": practical_use or articles or label,
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": operational_checks,
        "legalMaterials": [label, authority, practical_use],
        "articlesAndCodes": [articles] if articles else [],
        "decreesAndRules": [label] if any(token in kind.lower() for token in ("decreto", "regola", "testo unico")) else [],
        "caseLawAndHearings": [label] if any(token in kind.lower() for token in ("sentenz", "udienz", "provvediment", "ricorsi")) else [],
        "researchSteps": [
            f"Controllare fonte ufficiale {authority}: {label}",
            f"Usare il riferimento nel contesto: {'; '.join(linked_practices[:4])}" if linked_practices else "",
        ] + practice_steps + ([f"Query web verificata: {web_search_query}"] if web_search_query else []),
        "lexQuestions": lex_questions,
        "contextCompleted": True,
        "contextStatus": "Ricerca web verificata e pubblicata" if verified_on else "Riferimento nominale ufficiale pubblicato",
        "contextSource": "Ricerche web verificate per materie" if verified_on else "Libreria riferimenti nominali per materie",
        "sourceLabel": authority,
        "sourceKind": f"fonte ufficiale - {kind}",
        "sourceHref": url,
        "date": verified_on or "2026-06-06",
        "area": "; ".join(linked_practices[:3]) or "Ricerca Legale",
        "branch": kind,
        "approvalLabel": "ricerca web verificata" if verified_on else "riferimento ufficiale pubblicato",
        "approvalTone": "success",
        "stateLabel": "sincronizzata e pubblicata",
        "stateTone": "success",
        "registryNumber": reference_id,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "fonte ufficiale nominale",
        "registryKind": "riferimenti_nominali_pratiche",
        "registrySection": kind,
    }


def _practice_nominal_reference_records() -> list[dict[str, Any]]:
    return [
        _practice_nominal_reference_record(entry, index)
        for index, entry in enumerate(LEGAL_NOMINAL_REFERENCE_LIBRARY, start=1)
        if isinstance(entry, Mapping)
    ]


def _practice_research_items(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary = legal_practice_research_summary()
    area_counts: dict[str, int] = {}
    for record in records:
        area = _text(record.get("area")) or "Materia"
        area_counts[area] = area_counts.get(area, 0) + 1
    items = [
        _item(
            "matrice_pratiche_totale",
            "Materie presidiate",
            int(summary.get("practice_areas") or 0),
            "Civile, lavoro, famiglia, penale, amministrativo, tributario, bancario, privacy, crisi, telematico e fonti UE/CEDU.",
            "primary",
        ),
        _item(
            "matrice_schede",
            "Schede operative",
            len(records),
            "Ogni scheda espone norme, decreti, udienze/sentenze, atti, scadenze e domande Lex.",
            "success" if records else "warning",
        ),
        _item(
            "matrice_fonti_collegate",
            "Fonti collegate",
            int(summary.get("linked_source_codes") or 0),
            "Codici sorgente riusati senza duplicare i registri ufficiali.",
            "success",
        ),
        _item(
            "matrice_riferimenti_nominali",
            "Riferimenti nominali",
            int(summary.get("nominal_references") or 0),
            "Leggi, decreti, regole tecniche, portali, registri, udienze, sentenze e provvedimenti nominati.",
            "success",
        ),
    ]
    for index, (area, count) in enumerate(sorted(area_counts.items()), start=1):
        items.append(_item(f"matrice_area_{index}", area, count, "Copertura pratica pubblicata", "success"))
    return items


def _source_delivery_audit(warnings: list[dict[str, str]]) -> dict[str, Any]:
    if _build_legal_source_delivery_audit is None:
        warnings.append(
            _warning(
                "centro_fonti_audit_non_disponibile",
                "Audit Centro Fonti Ufficiali Lex non disponibile in questo momento.",
            )
        )
        return {}
    try:
        audit = _build_legal_source_delivery_audit()
    except Exception:
        warnings.append(
            _warning(
                "centro_fonti_audit_non_completato",
                "Audit Centro Fonti Ufficiali Lex non completato: controllare configurazione e registri fonti.",
            )
        )
        return {}
    return audit if isinstance(audit, dict) else {}


def _source_delivery_status_label(status: Any) -> str:
    value = _text(status)
    labels = {
        "operativa_controllabile": "pronta, sincronizzata e pubblicata",
        "da_attivare_controllabile": "acquisizione governata dal sistema",
        "gap": "fonte ufficiale da completare",
        "contesto_non_ufficiale": "contesto professionale non ufficiale",
    }
    return labels.get(value, value.replace("_", " ") or "controllo sistema")


def _source_delivery_tone(status: Any) -> str:
    value = _text(status)
    if value == "operativa_controllabile":
        return "success"
    if value == "da_attivare_controllabile":
        return "warning"
    if value == "gap":
        return "danger"
    if value == "contesto_non_ufficiale":
        return "neutral"
    return "info"


def _source_delivery_kind(row: Mapping[str, Any]) -> str:
    status = _text(row.get("delivery_status"))
    if status == "gap":
        return "fonte ufficiale da completare" if row.get("official") else "fonte di contesto da completare"
    if status == "da_attivare_controllabile":
        return "fonte ufficiale in acquisizione governata"
    if row.get("official"):
        return "fonte ufficiale governata"
    return "know-how professionale non ufficiale"


def _source_delivery_record(row: Mapping[str, Any], index: int) -> dict[str, Any]:
    source_id = _text(row.get("source_id")) or f"fonte_{index}"
    registry = _text(row.get("registry")) or "registro_fonti"
    title = _text(row.get("title")) or source_id
    status = _text(row.get("delivery_status")) or "controllo_sistema"
    status_label = _source_delivery_status_label(status)
    gap_reason = _text(row.get("gap_reason"))
    destinations = [_text(item) for item in _list(row.get("destinations")) if _text(item)]
    topics = [_text(item) for item in _list(row.get("topics")) if _text(item)]
    notes = [_text(item) for item in _list(row.get("notes")) if _text(item)]
    lawyer_use = _text(row.get("lawyer_use")) or "collegare la fonte a una decisione, un atto, una prova o un termine"
    practice_phase = _text(row.get("practice_phase"))
    expected_output = _text(row.get("expected_output"))
    professional_context = _text(row.get("professional_context"))
    activation_action = _text(row.get("activation_action"))
    lex_test_question = _text(row.get("lex_test_question"))
    source_href = _safe_href(row.get("url"))
    legal_materials = [_text(item) for item in _list(row.get("legal_materials")) if _text(item)]
    articles_and_codes = [_text(item) for item in _list(row.get("articles_and_codes")) if _text(item)]
    decrees_and_rules = [_text(item) for item in _list(row.get("decrees_and_rules")) if _text(item)]
    case_law_and_hearings = [_text(item) for item in _list(row.get("case_law_and_hearings")) if _text(item)]
    research_steps = [_text(item) for item in _list(row.get("research_steps")) if _text(item)]
    material_summary_parts = []
    if legal_materials:
        material_summary_parts.append(f"Materiali giuridici: {'; '.join(legal_materials[:3])}")
    if articles_and_codes:
        material_summary_parts.append(f"Articoli/codici: {'; '.join(articles_and_codes[:2])}")
    if decrees_and_rules:
        material_summary_parts.append(f"Decreti e regole: {'; '.join(decrees_and_rules[:2])}")
    if case_law_and_hearings:
        material_summary_parts.append(f"Sentenze, udienze e provvedimenti: {'; '.join(case_law_and_hearings[:2])}")
    material_summary = " | ".join(material_summary_parts)
    key_points = [
        f"Registro: {registry}",
        f"Stato consegna: {status_label}",
        f"Uso per l'avvocato: {lawyer_use}",
    ]
    if practice_phase:
        key_points.append(f"Fase pratica: {practice_phase}")
    if expected_output:
        key_points.append(f"Output atteso: {expected_output}")
    if destinations:
        key_points.append(f"Arriva a: {', '.join(destinations[:8])}")
    if topics:
        key_points.append(f"Ambito: {', '.join(topics[:6])}")
    if legal_materials:
        key_points.append(f"Materiali giuridici: {'; '.join(legal_materials[:4])}")
    if articles_and_codes:
        key_points.append(f"Articoli e codici: {'; '.join(articles_and_codes[:3])}")
    if decrees_and_rules:
        key_points.append(f"Decreti e regole tecniche: {'; '.join(decrees_and_rules[:3])}")
    if case_law_and_hearings:
        key_points.append(f"Sentenze, udienze e provvedimenti: {'; '.join(case_law_and_hearings[:3])}")
    if gap_reason:
        key_points.append(f"Fonte da completare: {gap_reason}")
    operational_checks = [
        "Ricerca Legale espone URL, autorità, ambito, materiali giuridici e destinazioni di prodotto.",
        "Lex/RAG collega la fonte a modello, guida, scadenza, fascicolo o domanda operativa quando la pratica la richiede.",
        "Il motore aggiornamenti acquisisce per lotti progressivi, deduplica, indicizza e conserva la domanda Lex di prova.",
    ]
    if research_steps:
        operational_checks.extend(research_steps[:5])
    if activation_action:
        operational_checks.insert(0, activation_action)
    if lex_test_question:
        operational_checks.append(f"Domanda Lex di prova: {lex_test_question}")
    if gap_reason:
        operational_checks.insert(0, f"Completare nel software la fonte ufficiale nominale: {gap_reason}.")
    if not row.get("official"):
        operational_checks.append("Non usare questa fonte come copertura normativa autonoma: richiede fonte ufficiale collegata.")
    return {
        "id": f"source-delivery:{registry}:{source_id}",
        "kind": "centro fonti",
        "title": f"Centro Fonti: {title}",
        "subtitle": material_summary or professional_context or gap_reason or lawyer_use,
        "sourceExcerpt": material_summary or professional_context or gap_reason or lawyer_use,
        "officialContext": " | ".join(item for item in (professional_context, material_summary or lawyer_use) if item),
        "contextSummary": " | ".join(item for item in (professional_context, material_summary or gap_reason or lawyer_use) if item),
        "sourceContext": key_points,
        "keyPoints": key_points,
        "operationalChecks": operational_checks,
        "legalMaterials": legal_materials,
        "articlesAndCodes": articles_and_codes,
        "decreesAndRules": decrees_and_rules,
        "caseLawAndHearings": case_law_and_hearings,
        "researchSteps": research_steps,
        "contextCompleted": status != "gap",
        "contextStatus": status_label,
        "contextSource": "Audit Centro Fonti Ufficiali Lex",
        "sourceLabel": _text(row.get("authority")) or title,
        "sourceKind": _source_delivery_kind(row),
        "sourceHref": source_href,
        "date": "2026-06-06",
        "area": _text(row.get("category")) or "fonti ufficiali",
        "branch": status_label,
        "approvalLabel": status_label,
        "approvalTone": _source_delivery_tone(status),
        "stateLabel": status_label,
        "stateTone": _source_delivery_tone(status),
        "registryNumber": source_id,
        "legacyHref": "/ricerca-legale",
        "evidenceType": "audit fonte legale",
        "registryKind": "centro_fonti_ufficiali_lex",
        "registrySection": status,
        "territory": registry,
    }


def _source_delivery_records(audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        _source_delivery_record(row, index)
        for index, row in enumerate(_list(audit.get("sources")), start=1)
        if isinstance(row, Mapping)
    ]


def _source_delivery_items(audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    summary = _dict(audit.get("summary"))
    if not summary:
        return []
    return [
        _item(
            "centro_fonti_totali",
            "Fonti attraversate",
            int(summary.get("total_sources") or 0),
            "Registri, configurazioni, adapter, DB normativa, Guida Pratica e Template Atti.",
            "primary",
        ),
        _item(
            "centro_fonti_operative",
            "Operative",
            int(summary.get("operational_sources") or 0),
            "Fonti che arrivano a Ricerca Legale, Lex/RAG, editor, guida, scadenziario o DB normativa.",
            "success",
        ),
        _item(
            "centro_fonti_da_completare",
            "Fonti da completare",
            int(summary.get("activation_pending_sources") or 0),
            "Fonti controllabili ma non ancora acquisite automaticamente dal motore.",
            "warning" if int(summary.get("activation_pending_sources") or 0) else "success",
        ),
        _item(
            "centro_fonti_da_completare_reali",
            "Da completare",
            int(summary.get("gaps") or 0),
            "Fonti senza catena completa o con motore non ancora operativo.",
            "danger" if int(summary.get("gaps") or 0) else "success",
        ),
        _item(
            "centro_fonti_ufficiali_da_completare",
            "Fonti ufficiali da completare",
            int(summary.get("official_gaps") or 0),
            "Fonti ufficiali da completare prima di parlare di copertura completa.",
            "danger" if int(summary.get("official_gaps") or 0) else "success",
        ),
    ]


def _search_repository_records(pipeline: Any, warnings: list[dict[str, str]], search_query: str) -> list[dict[str, Any]]:
    if not search_query:
        return []
    try:
        rows = list(pipeline.repository.search_lex_sources(search_query, limit=12))
    except Exception:
        warnings.append(_warning("ricerca_archivio_non_disponibile", "Archivio giuridico non disponibile per questa ricerca."))
        return []
    return [
        _safe_search_record(row, index, search_query=search_query)
        for index, row in enumerate(rows, start=1)
        if isinstance(row, Mapping) and not _is_low_value_search_row(row)
    ]


def _official_archive_records(warnings: list[dict[str, str]], search_query: str) -> list[dict[str, Any]]:
    from lex.retrieval.normativa_catalog import NormativaIndexUnavailable, diagnostic_messages

    if not search_query:
        return []
    records: list[dict[str, Any]] = []
    if _search_normattiva is not None:
        try:
            diagnostics = []
            records.extend(
                _safe_official_archive_record(row, index, archive="normattiva")
                for index, row in enumerate(_search_normattiva(search_query, limit=8, diagnostics=diagnostics), start=1)
                if isinstance(row, Mapping)
            )
            warnings.extend(_warning("normativa_catalogo", message) for message in diagnostic_messages(diagnostics))
        except NormativaIndexUnavailable:
            warnings.append(_warning("normativa_indice_non_disponibile", diagnostic_messages(["normativa_index_unavailable"])[0]))
        except Exception:
            warnings.append(_warning("normattiva_non_disponibile", "Archivio Normattiva non disponibile per questa ricerca."))
    if _search_gazzetta is not None:
        try:
            records.extend(
                _safe_official_archive_record(row, index, archive="gazzetta")
                for index, row in enumerate(_search_gazzetta(search_query, limit=6), start=1)
                if isinstance(row, Mapping)
            )
        except Exception:
            warnings.append(_warning("gazzetta_non_disponibile", "Archivio Gazzetta Ufficiale non disponibile per questa ricerca."))
    try:
        records.extend(_cassazione_entro_il_tempo(search_query, len(records)))
    except _CassazioneScaduta:
        warnings.append(_warning(
            "cassazione_lenta",
            f"L'archivio della Cassazione non ha risposto entro {_CASSAZIONE_SECONDI:.0f} secondi: "
            "mostrati gli altri risultati. Per le sentenze apri l'Archivio sentenze per corte.",
        ))
    except (OSError, ValueError, sqlite3.Error):
        warnings.append(_warning("cassazione_condivisa_non_disponibile", "Corpus condiviso Cassazione non disponibile; conservati gli altri risultati."))
    _altre_corti(records, warnings, search_query)
    return records


# La ricerca nel testo integrale di SentenzeWeb (8,6 GB) richiede 17-25 s con il disco carico (misura del
# 21/11/2026): dentro la richiesta dell'avvocato ha un tempo massimo e lavora in un esecutore separato,
# così il thread del server non resta fermo. Oltre il tempo si mostrano gli altri risultati con l'avviso.
_CASSAZIONE_SECONDI = float(os.getenv("IUSENTRA_RICERCA_CASSAZIONE_SECONDI") or 8)
_ESECUTORE_CASSAZIONE = None
_ESECUTORE_LOCK = threading.Lock()


def _esecutore_cassazione():
    global _ESECUTORE_CASSAZIONE
    with _ESECUTORE_LOCK:
        if _ESECUTORE_CASSAZIONE is None:
            from lex.tempo_ricerca import EsecutoreLimitato

            # Due posti in tutto, uno per utente: una ricerca scaduta si interrompe nel worker e libera il posto.
            _ESECUTORE_CASSAZIONE = EsecutoreLimitato("ricerca-cassazione", posti=2, per_utente=1)
        return _ESECUTORE_CASSAZIONE


class _CassazioneScaduta(Exception):
    pass


def _cassazione_righe(search_query: str, primo_indice: int) -> list[dict[str, Any]]:
    from pct.sentenzeweb_corpus import configured_corpus

    shared = configured_corpus()
    if shared is None:
        return []
    righe: list[dict[str, Any]] = []
    from web.services.ricerca_legale_sentenza_citata import estremi_sentenza

    citata = estremi_sentenza(search_query)
    # Una citazione si cerca per soli estremi: niente scansione del testo integrale (8,6 GB).
    domanda = f"{citata['numero']}/{citata['anno']}" if citata else search_query
    with shared._connect() as connection:
        for row in shared.cerca_sentenze(q=domanda, limit=8, semantica=False):
            body = connection.execute("SELECT substr(testo_integrale,1,6000) FROM sentenze WHERE id=?", (int(row["id"]),)).fetchone()
            if not body or not body[0]:
                continue
            record = _safe_search_record({"id": f"sentenzeweb:{row['id']}", "title": row["titolo"], "content": body[0], "official_url": row["url_pagina_ufficiale"], "authority": "Corte di Cassazione — SentenzeWeb", "type": "giurisprudenza", "published_at": row["data_deposito"], "is_official": True}, primo_indice + len(righe) + 1, search_query=search_query)
            record.update(approvalLabel="testo archiviato", approvalTone="info", registryNumber=f"{row['numero_sentenza']}/{row['anno_sentenza']}", legacyHref="/giurisprudenza",
                          courtSection=_text(row.get("sezione")))
            righe.append(record)
    return righe


def _utente_corrente() -> str:
    try:
        from flask import g, has_request_context

        if has_request_context():
            utente = g.get("utente_corrente")
            tenant = getattr(getattr(g, "tenant", None), "slug", "")
            return f"{tenant}:{getattr(utente, 'id', '') or getattr(utente, 'username', '')}"
    except Exception:
        pass
    return ""


def _cassazione_entro_il_tempo(search_query: str, primo_indice: int) -> list[dict[str, Any]]:
    from lex.tempo_ricerca import PostoNonDisponibile, RicercaTroppoLunga, scadenza_attiva

    attesa = _CASSAZIONE_SECONDI
    fine = scadenza_attiva()
    if fine is not None:
        attesa = max(0.5, min(attesa, fine - time.monotonic() - 2))
    try:
        return _esecutore_cassazione().esegui(_cassazione_righe, search_query, primo_indice,
                                               secondi=attesa, utente=_utente_corrente())
    except (PostoNonDisponibile, RicercaTroppoLunga) as exc:
        raise _CassazioneScaduta() from exc


def _altre_corti(records: list[dict[str, Any]], warnings: list[dict[str, str]], search_query: str) -> None:
    """Corte costituzionale (archivio dello studio) e giustizia amministrativa (OpenGA, solo estremi ed esito)."""
    from web.services.ricerca_legale_altre_corti import decisioni_giustizia_amministrativa, pronunce_corte_costituzionale

    fonti = (
        (pronunce_corte_costituzionale, "consulta_non_disponibile",
         "Pronunce della Corte costituzionale non disponibili per questa ricerca; conservati gli altri risultati.", "testo archiviato"),
        (decisioni_giustizia_amministrativa, "openga_non_disponibile",
         "Decisioni della giustizia amministrativa non disponibili per questa ricerca; conservati gli altri risultati.", "estremi ed esito"),
    )
    for cerca, codice, messaggio, etichetta in fonti:
        try:
            righe = cerca(search_query)
        except Exception:
            warnings.append(_warning(codice, messaggio))
            continue
        for riga in righe:
            record = _safe_search_record(riga, len(records) + 1, search_query=search_query)
            record.update(id=riga["id"], approvalLabel=etichetta, approvalTone="info", registryNumber=riga.get("registro", ""),
                          legacyHref="/giurisprudenza")
            if riga.get("reader_href"):
                # «Apri» porta al testo integrale (letto subito dal sito ufficiale se l'archivio non lo ha ancora).
                record.update(sourceHref=riga["reader_href"], approvalLabel="testo integrale su richiesta")
            records.append(record)


def _official_archive_counts(warnings: list[dict[str, str]]) -> dict[str, Any]:
    if _official_archive_snapshot is None:
        return {}
    try:
        return _dict(_official_archive_snapshot())
    except Exception:
        warnings.append(_warning("archivi_ufficiali_non_disponibili", "Archivi ufficiali locali non disponibili."))
        return {}


def _is_governed_registry_record(record: Mapping[str, Any]) -> bool:
    record_id = _text(record.get("id"))
    return record_id.startswith(
        (
            "template-atti-source:",
            "guida-pratica-source:",
            "normative-table:",
            "normative-reference:",
            "source-delivery:",
            "practice-research:",
            "practice-reference:",
        )
    )


def _source_delivery_record_can_satisfy_query(record: Mapping[str, Any], search_query: str) -> bool:
    """Le schede Centro Fonti chiudono la ricerca solo se la domanda nomina davvero quella fonte."""
    if not _text(record.get("id")).startswith("source-delivery:"):
        return True
    query_tokens = set(_context_tokens(search_query))
    if not query_tokens:
        return False
    identity_tokens = set(
        _context_tokens(
            record.get("title"),
            record.get("sourceLabel"),
            record.get("registryNumber"),
            record.get("sourceHref"),
        )
    )
    weak_identity = {
        "centro",
        "fonti",
        "fonte",
        "ufficiale",
        "ufficiali",
        "lex",
        "config",
        "legal",
        "update",
        "sources",
    }
    identity_tokens = {token for token in identity_tokens if token not in weak_identity}
    if not (query_tokens & identity_tokens):
        return False
    haystack = _record_search_haystack(record)
    matched = [token for token in query_tokens if token in haystack]
    return len(matched) >= min(2, len(query_tokens))


def _is_governed_sufficient_context(record: Mapping[str, Any], search_query: str) -> bool:
    if not _is_governed_registry_record(record):
        return False
    excerpt = _record_excerpt(record)
    if not bool(record.get("contextCompleted")) or _record_context_sufficiency_length(record) < 60:
        return False
    if not _source_delivery_record_can_satisfy_query(record, search_query):
        return False
    if _looks_like_exact_legal_reference(search_query) and not _record_relevant_for_exact_reference(record, search_query):
        return False
    return bool(_list(record.get("keyPoints")) or _list(record.get("operationalChecks")) or _text(record.get("officialContext")))


def _is_weak_source_context(record: Mapping[str, Any], search_query: str) -> bool:
    if not search_query:
        return False
    if _is_governed_sufficient_context(record, search_query):
        return False
    excerpt = _record_excerpt(record)
    title = _text(record.get("title"))
    lower_excerpt = excerpt.lower()
    exact_reference = _looks_like_exact_legal_reference(search_query) or _looks_like_exact_legal_reference(title)
    source_kind = _text(record.get("sourceKind")).lower()
    source_href = _text(record.get("sourceHref"))
    official = "ufficiale" in source_kind or _is_official_href(source_href)

    if "leggi la notizia" in lower_excerpt or _is_generic_news_content(excerpt):
        return True
    if exact_reference and not official:
        return True
    if (
        exact_reference
        and official
        and bool(record.get("contextCompleted"))
        and (_list(record.get("keyPoints")) or _list(record.get("operationalChecks")))
    ):
        return False
    if exact_reference and len(excerpt) < 260:
        return True
    if exact_reference and title and excerpt.strip().lower() == title.strip().lower():
        return True
    if official and "contenuto interno" in source_kind:
        return True
    return False


def _needs_public_fallback(records: list[dict[str, Any]], search_query: str) -> bool:
    if not search_query:
        return False
    # A direct request for an already verified native article is fulfilled
    # locally. General research and incomplete/mismatching sources still use
    # the public fallback; this is not a legal-validation shortcut.
    code, article = _direct_code_article_reference(search_query)
    if (
        code and article
        and not re.search(r"\b(?:vigente|aggiornato|attuale)\b", search_query, re.IGNORECASE)
        and any(
            record.get("nativeArticleTextVerified") is True
            and bool(_text(record.get("officialContext")))
            for record in _filter_records_for_exact_reference(records, search_query)
        )
    ):
        return False
    if _query_requires_current_official_content(search_query) and not _has_current_official_content(records, search_query):
        return True
    relevant_records = [
        record
        for record in records
        if not _looks_like_exact_legal_reference(search_query)
        or _record_relevant_for_exact_reference(record, search_query)
    ]
    if _governed_records_cover_query(relevant_records, search_query):
        return False
    if any(_is_weak_source_context(record, search_query) for record in relevant_records):
        return True
    exact_reference = _looks_like_exact_legal_reference(search_query)
    official_context = [
        record
        for record in relevant_records
        if (
            "ufficiale" in _text(record.get("sourceKind")).lower()
            or _is_official_href(record.get("sourceHref"))
        )
        and _record_context_sufficiency_length(record) >= (120 if exact_reference else 80)
    ]
    if official_context and not any(_record_covers_query(record, search_query) for record in official_context):
        return True
    required_sources = 1 if exact_reference else 2
    return len(official_context) < required_sources


def _query_requires_current_official_content(search_query: str) -> bool:
    query = _text(search_query).lower()
    return "usura" in query and ("tasso" in query or "soglia" in query)


def _has_current_official_content(records: Iterable[Mapping[str, Any]], search_query: str) -> bool:
    weak_registry_prefixes = (
        "practice-research:",
        "practice-reference:",
        "source-delivery:",
        "guida-pratica-source:",
        "template-atti-source:",
    )
    for record in records:
        record_id = _text(record.get("id"))
        if record_id.startswith("normative-table:") and _record_covers_query(record, search_query):
            return True
        if record_id.startswith(weak_registry_prefixes):
            continue
        if (
            ("ufficiale" in _text(record.get("sourceKind")).lower() or _is_official_href(record.get("sourceHref")))
            and _record_context_sufficiency_length(record) >= 80
            and _record_covers_query(record, search_query)
        ):
            return True
    return False


def _public_search_records(search_query: str, warnings: list[dict[str, str]]) -> tuple[list[dict[str, Any]], bool]:
    if not search_query or _rewrite_query_for_legal_research is None or _run_public_legal_research is None:
        if search_query:
            warnings.append(_warning("ricerca_ufficiale_non_disponibile", "Ricerca su fonti ufficiali non disponibile in questo momento."))
        return [], False
    try:
        rewritten = _rewrite_query_for_legal_research(search_query)
        rewritten.can_use_ldr = False
        rewritten.local_deep_research_query = ""
        result = _run_public_legal_research(rewritten, source_mode="balanced", max_results=8)
    except Exception:
        warnings.append(_warning("ricerca_ufficiale_non_completata", "Ricerca su fonti ufficiali non completata. Riprova tra poco o apri la fonte indicata."))
        return [], True

    for message in list(getattr(result, "warnings", []) or [])[:2]:
        cleaned = _short(str(message).split(":")[0], 160)
        if cleaned:
            warnings.append(_warning("ricerca_ufficiale_avviso", cleaned))

    records = [
        _safe_public_source_record(source, index)
        for index, source in enumerate(list(getattr(result, "sources", []) or []), start=1)
    ]
    return records, True


def _filter_resolved_search_warnings(
    warnings: Iterable[Mapping[str, Any]],
    records: Iterable[Mapping[str, Any]],
) -> list[dict[str, str]]:
    has_verified_context = any(
        bool(record.get("contextCompleted"))
        and (
            "ufficiale" in _text(record.get("sourceKind")).lower()
            or _is_official_href(record.get("sourceHref"))
        )
        and (_text(record.get("officialContext")) or _text(record.get("contextSummary")))
        for record in records
    )
    if not has_verified_context:
        return [dict(warning) for warning in warnings if isinstance(warning, Mapping)]

    filtered: list[dict[str, str]] = []
    for warning in warnings:
        if not isinstance(warning, Mapping):
            continue
        code = _text(warning.get("code"))
        message = _text(warning.get("message"))
        if code == "ricerca_ufficiale_avviso" and "nessuna evidenza pubblica" in message.lower():
            continue
        filtered.append(dict(warning))
    return filtered


def _source_items(snapshot: Mapping[str, Any], update_snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for index, row in enumerate(_list(snapshot.get("source_rows")), start=1):
        if not isinstance(row, dict):
            continue
        label = _text(row.get("title") or row.get("name") or row.get("source_id") or row.get("id"))
        state = _text(row.get("freshness") or row.get("sync_status") or row.get("status"))
        items.append(_item(f"fonte_{index}", label or "Fonte", state or "censita", _text(row.get("last_checked_at") or row.get("last_synced_at")), _tone(state)))
    for index, row in enumerate(_list(update_snapshot.get("sources")), start=1):
        if not isinstance(row, dict):
            continue
        label = _text(row.get("name") or row.get("code"))
        state = "ufficiale" if row.get("is_official") else _text(row.get("trust_class") or "interna")
        items.append(_item(f"update_source_{index}", label or "Fonte aggiornamenti", state, _text(row.get("category")), "success" if row.get("is_official") else "neutral"))
    return items


def _legal_autofetch_config(config: Mapping[str, Any] | None) -> LegalAutoFetchConfig:
    cfg_source = dict(config or {})
    item_timeout_default = _positive_int(
        os.getenv("LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS")
        or os.getenv("IUSENTRA_LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS"),
        LEGAL_UPDATE_PROGRESSIVE_ITEM_TIMEOUT_SECONDS,
    )
    source_budget_default = _positive_int(
        os.getenv("LEGAL_AUTOFETCH_SOURCE_BUDGET")
        or os.getenv("IUSENTRA_LEGAL_AUTOFETCH_SOURCE_BUDGET"),
        LEGAL_UPDATE_PROGRESSIVE_SOURCE_BUDGET,
    )
    publish_default = _positive_int(
        os.getenv("LEGAL_UPDATES_PUBLISH_MAX_ITEMS")
        or os.getenv("IUSENTRA_LEGAL_UPDATES_PUBLISH_MAX_ITEMS"),
        LEGAL_UPDATE_PROGRESSIVE_PUBLISH_MAX_ITEMS,
    )
    job_config = LegalUpdateJobConfig(
        intelligence_db=str(
            cfg_source.get("LEGAL_INTELLIGENCE_DB")
            or os.getenv("LEGAL_INTELLIGENCE_DB")
            or os.getenv("IUSENTRA_LEGAL_INTELLIGENCE_DB")
            or "./intelligence/motori.json"
        ),
        giurisprudenza_db=str(
            cfg_source.get("GIURISPRUDENZA_DB")
            or os.getenv("GIURISPRUDENZA_DB")
            or os.getenv("IUSENTRA_GIURISPRUDENZA_DB")
            or ""
        ),
        ai_base_url=str(
            cfg_source.get("LOCAL_AI_BASE_URL")
            or cfg_source.get("PCT_LOCAL_AI_BASE_URL")
            or ""
        ).strip(),
        ai_model=str(
            cfg_source.get("LOCAL_AI_CHAT_MODEL")
            or cfg_source.get("OLLAMA_MODEL")
            or "mistral"
        ).strip(),
        export_json_enabled=_flag_enabled(cfg_source.get("LEGAL_UPDATES_EXPORT_JSON_ENABLED")),
        mirror_giurisprudenza_json_enabled=_flag_enabled(
            cfg_source.get("LEGAL_UPDATES_MIRROR_GIURISPRUDENZA_JSON_ENABLED")
        ),
    )
    return LegalAutoFetchConfig.from_job_config(
        job_config,
        source_budget=_positive_int(
            cfg_source.get("LEGAL_AUTOFETCH_SOURCE_BUDGET")
            or cfg_source.get("IUSENTRA_LEGAL_AUTOFETCH_SOURCE_BUDGET"),
            source_budget_default,
        ),
        item_timeout_seconds=_positive_int(
            cfg_source.get("LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS")
            or cfg_source.get("IUSENTRA_LEGAL_UPDATES_ITEM_TIMEOUT_SECONDS"),
            item_timeout_default,
        ),
        publish_max_items=_positive_int(
            cfg_source.get("LEGAL_UPDATES_PUBLISH_MAX_ITEMS")
            or cfg_source.get("IUSENTRA_LEGAL_UPDATES_PUBLISH_MAX_ITEMS"),
            publish_default,
        ),
        max_attempts=_positive_int(
            cfg_source.get("LEGAL_AUTOFETCH_MAX_ATTEMPTS")
            or os.getenv("IUSENTRA_LEGAL_AUTOFETCH_MAX_ATTEMPTS"),
            3,
        ),
        execute_due_sources=False,
    )


def _autofetch_monitor(
    pipeline: Any,
    config: Mapping[str, Any] | None,
    warnings: list[dict[str, str]],
) -> dict[str, Any]:
    cfg_source = dict(config or {})
    if not (
        cfg_source.get("LEGAL_INTELLIGENCE_DB")
        or os.getenv("LEGAL_INTELLIGENCE_DB")
        or os.getenv("IUSENTRA_LEGAL_INTELLIGENCE_DB")
    ):
        return {}
    try:
        monitor = build_legal_update_operational_monitor(
            _legal_autofetch_config(cfg_source),
            pipeline=pipeline,
        )
    except Exception:
        return {}
    return _monitor_biblioteca_locale(monitor, cfg_source) if isinstance(monitor, dict) else {}


def _monitor_biblioteca_locale(monitor: dict, config: Mapping[str, Any] | None) -> dict:
    """Affianca il catalogo già consultato dalla UI; non attesta aggiornamenti."""
    from lex.retrieval.normativa_catalog import library_catalog_snapshot

    result = dict(monitor)
    try:
        configured = (config or {}).get("NORMATTIVA_DB")
        snapshot = library_catalog_snapshot(Path(configured) if configured else None)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        result["local_library"] = {"status": "non_disponibile", "acts": 0, "articles": 0,
                                   "error": type(exc).__name__}
        return result
    rows = snapshot.pop("catalogue")
    result["local_library"] = snapshot
    by_key = {row["key"]: row for row in rows}
    sources = []
    for item in monitor.get("sources", []):
        source = dict(item)
        key = source.get("source_code")
        matched = by_key.get(key)
        if matched:
            source["local_articles"] = int(matched.get("articles") or 0)
            source["reason"] = (f"Biblioteca locale: {source['local_articles']} articoli catalogati, "
                                "consultabili in Codici e leggi. "
                                "Stato del repository aggiornamenti: " + str(source.get("reason") or "non disponibile"))
        elif key in {"normattiva", "dati_normattiva"} and rows:
            source["reason"] = (f"Biblioteca locale: {len(rows)} atti catalogati in Codici e leggi; "
                                "non attesta la copertura dell'archivio generale. "
                                "Stato del repository aggiornamenti: " + str(source.get("reason") or "non disponibile"))
        sources.append(source)
    result["sources"] = sources
    return result


def _source_delivery_index(audit: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    def key(value: Any) -> str:
        return "_".join(_text(value).lower().replace("-", "_").split())

    rows = [row for row in _list(audit.get("sources")) if isinstance(row, Mapping)]

    def score(row: Mapping[str, Any]) -> int:
        value = 0
        if row.get("official"):
            value += 20
        if _text(row.get("delivery_status")) == "operativa_controllabile":
            value += 15
        if _text(row.get("registry")) == "legal_update_sources":
            value += 10
        if row.get("legal_materials"):
            value += 3
        if row.get("case_law_and_hearings"):
            value += 3
        return value

    index: dict[str, Mapping[str, Any]] = {}
    scores: dict[str, int] = {}
    for row in rows:
        keys = {
            key(row.get("source_id")),
            key(row.get("title")),
            key(row.get("authority")),
        }
        for item in keys:
            if not item:
                continue
            row_score = score(row)
            if item not in index or row_score > scores.get(item, -1):
                index[item] = row
                scores[item] = row_score
    return index


def _enrich_autofetch_monitor_for_lawyer(
    monitor: Mapping[str, Any],
    audit: Mapping[str, Any],
) -> dict[str, Any]:
    if not monitor:
        return {}
    index = _source_delivery_index(audit)

    def key(value: Any) -> str:
        return "_".join(_text(value).lower().replace("-", "_").split())

    enriched_sources: list[dict[str, Any]] = []
    operational_sources = 0
    action_required_sources = 0
    lex_testable_sources = 0
    sources_with_case_law = 0
    sources_with_decrees = 0
    for row in _list(monitor.get("sources")):
        if not isinstance(row, Mapping):
            continue
        source = dict(row)
        delivery = (
            index.get(key(source.get("source_code")))
            or index.get(key(source.get("source_name")))
            or {}
        )
        status = _text(delivery.get("delivery_status"))
        status_label = _source_delivery_status_label(status) if status else ""
        legal_materials = [_text(item) for item in _list(delivery.get("legal_materials")) if _text(item)]
        articles_and_codes = [_text(item) for item in _list(delivery.get("articles_and_codes")) if _text(item)]
        decrees_and_rules = [_text(item) for item in _list(delivery.get("decrees_and_rules")) if _text(item)]
        case_law_and_hearings = [_text(item) for item in _list(delivery.get("case_law_and_hearings")) if _text(item)]
        research_steps = [_text(item) for item in _list(delivery.get("research_steps")) if _text(item)]
        destinations = [_text(item) for item in _list(delivery.get("destinations")) if _text(item)]
        lawyer_use = _text(delivery.get("lawyer_use"))
        activation_action = _text(delivery.get("activation_action"))
        lex_test_question = _text(delivery.get("lex_test_question"))
        has_documents = any(
            _positive_int(source.get(document_key), 0) > 0
            for document_key in ("raw_documents", "normalized_documents", "review_published")
        )
        monitor_status = _text(source.get("status"))
        if not has_documents:
            status_label = ("Biblioteca locale disponibile; aggiornamenti da verificare"
                            if source.get("local_articles") else
                            "Fonte disattivata" if not source.get("enabled", True) else
                            "Acquisizione aggiornamenti non confermata")
            activation_action = _text(source.get("reason"))
        if delivery:
            operational_sources += 1
            if status == "gap" or (monitor_status != "pronta" and not has_documents):
                action_required_sources += 1
            if lex_test_question:
                lex_testable_sources += 1
            if case_law_and_hearings:
                sources_with_case_law += 1
            if decrees_and_rules:
                sources_with_decrees += 1
        source.update(
            {
                "delivery_status": status,
                "delivery_status_label": status_label,
                "delivery_tone": _source_delivery_tone(status) if status else _autofetch_tone(source.get("status")),
                "delivery_registry": _text(delivery.get("registry")),
                "authority": _text(delivery.get("authority")),
                "source_href": _safe_href(delivery.get("url")),
                "lawyer_use": lawyer_use,
                "practice_phase": _text(delivery.get("practice_phase")),
                "expected_output": _text(delivery.get("expected_output")),
                "professional_context": _text(delivery.get("professional_context")),
                "activation_action": activation_action,
                "lex_test_question": lex_test_question,
                "destinations": destinations,
                "legal_materials": legal_materials,
                "articles_and_codes": articles_and_codes,
                "decrees_and_rules": decrees_and_rules,
                "case_law_and_hearings": case_law_and_hearings,
                "research_steps": research_steps,
                "system_action": activation_action
                or (
                    "Fonte acquisita: è consultabile nella ricerca legale e Lex la usa quando la pratica la richiama."
                    if has_documents or status == "operativa_controllabile"
                    else "Fonte non ancora completa: servono l'acquisizione ufficiale, il testo e il collegamento con Lex prima della pubblicazione."
                ),
                "publication_status_label": (
                    "pubblicata" if _positive_int(source.get("review_published"), 0)
                    else "consultabile" if _positive_int(source.get("normalized_documents"), 0)
                    else "acquisita" if _positive_int(source.get("raw_documents"), 0)
                    else "non pubblicata"
                ),
                "lawyer_action": activation_action
                or (
                    "Fonte pronta nel sistema: usare la scheda per pratica, fascicolo, modello o domanda Lex."
                    if has_documents or status == "operativa_controllabile"
                    else "Da non considerare completa finché acquisizione, testo e collegamento con Lex non sono terminati."
                ),
            }
        )
        enriched_sources.append(source)

    enriched = dict(monitor)
    enriched["sources"] = enriched_sources
    enriched["lawyer_readiness"] = {
        "operational_sources": operational_sources,
        "action_required_sources": action_required_sources,
        "lex_testable_sources": lex_testable_sources,
        "sources_with_case_law": sources_with_case_law,
        "sources_with_decrees": sources_with_decrees,
        "status": "pronto" if action_required_sources == 0 and operational_sources else "completamento_fonti_ufficiali",
    }
    return enriched


def _autofetch_tone(status: Any) -> str:
    value = _text(status).lower()
    if value == "pronta" or value == "pronto":
        return "success"
    if value in {"da_verificare", "da verificare", "non_pronta", "non pronta", "completamento_fonti_ufficiali", "completamento fonti ufficiali"}:
        return "warning"
    if value in {"errore", "failed", "timeout", "bloccata"}:
        return "danger"
    if value in {"non_monitorata", "non monitorata"}:
        return "neutral"
    return "info" if value else "neutral"


def _autofetch_source_items(monitor: Mapping[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for index, row in enumerate(_list(monitor.get("sources")), start=1):
        if not isinstance(row, dict):
            continue
        label = _text(row.get("source_name") or row.get("source_code")) or "Fonte"
        status = _text(row.get("status") or "controllo_sistema")
        raw_documents = _positive_int(row.get("raw_documents"), 0)
        normalized = _positive_int(row.get("normalized_documents"), 0)
        published = _positive_int(row.get("review_published"), 0)
        pending = _positive_int(row.get("review_pending"), 0)
        count_note = (
            f"letti {raw_documents}, testo {normalized}, pubblicati {published}, in revisione sistema {pending}"
            if raw_documents or normalized or published or pending
            else _text(row.get("reason"))
        )
        lawyer_use = _text(row.get("lawyer_use"))
        lex_question = _text(row.get("lex_test_question"))
        if lawyer_use:
            count_note = f"{count_note}. Serve per: {lawyer_use}"
        if lex_question:
            count_note = f"{count_note}. Domanda Lex: {lex_question}"
        items.append(
            _item(
                f"autofetch_{index}_{_text(row.get('source_code')) or 'fonte'}",
                label,
                status.replace("_", " "),
                count_note or "Fonte non coperta: completare acquisizione ufficiale, testo e collegamento Lex/RAG.",
                _autofetch_tone(status),
            )
        )
    return items


def _autofetch_quality_items(monitor: Mapping[str, Any]) -> list[dict[str, Any]]:
    questions = _list(monitor.get("quality_questions")) or list(LEGAL_SOURCE_QUALITY_QUESTIONS)
    return [
        _item(f"qualita_{index}", _text(question), "controllo", "Domanda obbligatoria nel ciclo DB -> fonte -> allegati -> OCR -> RAG -> Lex.", "neutral")
        for index, question in enumerate(questions[:10], start=1)
        if _text(question)
    ]


def _conteggi_come_codici_e_leggi(conteggi: dict[str, Any], config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Gli stessi numeri di «Codici e leggi» (testi vigenti): prima la pagina diceva 641 atti e
    43.414 articoli (indice di ricerca) e «Codici e leggi» 9.058 atti (collaudo 21/11/2026)."""
    data_dir = (config or {}).get("DATA_DIR")
    if not data_dir:
        return conteggi
    try:
        from lex.normativa.cerdef_biblioteca import VIGENTE_BASE
        from lex.normativa.cerdef_catalogo_salvato import catalogo_cerdef_salvato

        atti = catalogo_cerdef_salvato(data_dir, (VIGENTE_BASE,))
    except Exception:
        return conteggi
    if not atti:
        return conteggi
    return {**conteggi, "available": True, "documents": len(atti),
            "articles": sum(int(atto.get("articles") or 0) for atto in atti)}


def _official_archive_items(normattiva_counts: Mapping[str, Any], gazzetta_counts: Mapping[str, Any]) -> list[dict[str, Any]]:
    normattiva_available = bool(normattiva_counts.get("available"))
    gazzetta_available = bool(gazzetta_counts.get("available"))
    return [
        _item(
            "normattiva_locale",
            "Normattiva",
            int(normattiva_counts.get("documents") or 0),
            f"{int(normattiva_counts.get('articles') or 0):,} articoli vigenti consultabili".replace(",", ".") if normattiva_available else "Archivio ufficiale non importato nel volume locale",
            "success" if normattiva_available else "warning",
        ),
        _item(
            "gazzetta_locale",
            "Gazzetta Ufficiale",
            int(gazzetta_counts.get("documents") or 0),
            f"{int(gazzetta_counts.get('chunks') or 0)} estratti indicizzati" if gazzetta_available else "Archivio ufficiale non importato nel volume locale",
            "success" if gazzetta_available else "warning",
        ),
    ]


def _mediazione_section(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    registry = _dict(snapshot.get("mediazione_registry"))
    table = _dict(registry.get("table"))
    return _section(
        "mediazione",
        "Registro mediazione",
        "fonti",
        [
            _item("totale", "Organismi", registry.get("total_rows", 0), _text(registry.get("data_origin_label") or "archivio interno"), "primary"),
            _item("filtrati", "Risultati filtrati", registry.get("filtered_rows", 0), _text(table.get("sync_status") or registry.get("data_origin")), _tone(table.get("sync_status"))),
            _item("aggiornamento", "Ultimo aggiornamento", _text(table.get("last_synced_at") or registry.get("last_successful_sync_at") or "n/d"), _text(registry.get("technical_notice")), "neutral"),
        ],
        "Registro mediazione non disponibile.",
    )


# Parte della pagina che non dipende dalla domanda (riepilogo dello studio, archivio aggiornamenti, tabelle
# normative, catalogo delle fonti, monitor e conteggi degli archivi): costava 8-10 s a ogni ricerca
# (profilazione LEX-01 del 03/11/2026). Il chiamante la riusa per breve tempo solo con una chiave che porta
# studio, utente autorizzato e revisioni delle fonti; senza chiave si ricalcola sempre.
_BASE_CACHE_TTL_SECONDS = float(os.getenv("IUSENTRA_LEGAL_SEARCH_BASE_TTL_SECONDS") or 120)
_BASE_CACHE_MAX_ENTRIES = 16
_BASE_CACHE: dict[tuple, tuple[float, dict[str, Any]]] = {}
_BASE_CACHE_LOCK = threading.Lock()


def _base_cache_get(scope: tuple | None) -> dict[str, Any] | None:
    if scope is None or _BASE_CACHE_TTL_SECONDS <= 0:
        return None
    with _BASE_CACHE_LOCK:
        entry = _BASE_CACHE.get(scope)
        if entry is None or time.monotonic() - entry[0] > _BASE_CACHE_TTL_SECONDS:
            _BASE_CACHE.pop(scope, None)
            return None
        # Copia: i record vengono arricchiti e fusi più avanti, la cache resta intatta.
        return copy.deepcopy(entry[1])


def _base_cache_set(scope: tuple | None, base: dict[str, Any]) -> None:
    if scope is None or _BASE_CACHE_TTL_SECONDS <= 0:
        return
    with _BASE_CACHE_LOCK:
        _BASE_CACHE[scope] = (time.monotonic(), copy.deepcopy(base))
        while len(_BASE_CACHE) > _BASE_CACHE_MAX_ENTRIES:
            _BASE_CACHE.pop(next(iter(_BASE_CACHE)))


def _empty_payload(source: str, message: str, legacy_contract: str) -> dict[str, Any]:
    return {
        "source": source,
        "generated_at": _iso_now(),
        "contracts": {
            "mock_fallback": False,
            "writes": "none",
            "route_owner": "react_shell",
            "external_fetch": False,
            "ai_generation": False,
            "canonical_source": "backend_storico",
            "legacy_contract": legacy_contract,
        },
        "metrics": [],
        "sections": [],
        "records": [],
        "actions": [
            _action("dashboard", "Cerca norme, sentenze e prassi", "/ricerca-legale", "primary"),
            _action("news", "News legali", "/ricerca-legale/news", "neutral"),
            _action("mediazione", "Registro mediazione", "/ricerca-legale/mediazione", "neutral"),
        ],
        "forms": [],
        "warnings": [_warning("legal_intelligence_non_disponibile", message)],
    }


def build_react_legal_intelligence_payload(
    *,
    get_legal_intelligence: Callable[[], Any],
    get_legal_update_pipeline: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_agenda: Callable[[], Any],
    get_scadenziario: Callable[[], Any],
    page: str = "dashboard",
    query: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
    base_cache_scope: tuple | None = None,
) -> dict[str, Any]:
    warnings: list[dict[str, str]] = []
    manager = get_legal_intelligence()
    if page == "mediazione":
        # The register is a read-only directory, not the global source dashboard.
        # Do not build case monitors, AI audits or news pipelines to display it.
        registry = _mediazione_snapshot(manager, warnings, query)
        rows = [row for row in _list(registry.get("rows")) if isinstance(row, dict)]
        records = [_safe_mediazione_record(row, index) for index, row in enumerate(rows, 1)]
        from web.services.mediazione_directory_surface import enrich_locations
        records = enrich_locations(records, config or {})
        return {
            "source": "repository_reali",
            "generated_at": _iso_now(),
            "contracts": {
                "mock_fallback": False, "writes": "none", "route_owner": "react_shell",
                "external_fetch": False, "ai_generation": False,
                "canonical_source": "backend_storico",
                "legacy_contract": "artifacts/react-migration/legacy-contracts/legal-intelligence__mediazione.json",
            },
            "records": [_enrich_record_context(row) for row in _mediazione_official_registry_records()] + records,
            "metrics": [_metric("mediazione", "Organismi mediazione",
                sum(row.get("registry_kind", "organismo") == "organismo" for row in rows),
                "Registro consultabile", "info")],
            "sections": [_mediazione_section({"mediazione_registry": registry})],
            "actions": [], "forms": [], "warnings": warnings, "filters": dict(query or {}),
        }
    pipeline = get_legal_update_pipeline()
    base = _base_cache_get(base_cache_scope)
    if base is None:
        base_warnings: list[dict[str, str]] = []
        base_snapshot = _dashboard_snapshot(
            manager,
            base_warnings,
            get_fascicoli=get_fascicoli,
            get_clienti=get_clienti,
            get_agenda=get_agenda,
            get_scadenziario=get_scadenziario,
        )
        base_delivery_audit = _source_delivery_audit(base_warnings)
        base = {
            "snapshot": base_snapshot,
            "update_snapshot": _pipeline_snapshot(pipeline, base_warnings),
            "normative_db_records": _normative_db_records(manager, base_snapshot, base_warnings),
            "source_delivery_audit": base_delivery_audit,
            "autofetch_monitor": _enrich_autofetch_monitor_for_lawyer(
                _autofetch_monitor(pipeline, config, base_warnings), base_delivery_audit
            ),
            "official_counts": _official_archive_counts(base_warnings),
            "warnings": base_warnings,
        }
        _base_cache_set(base_cache_scope, base)
    warnings.extend(base["warnings"])
    snapshot = base["snapshot"]
    update_snapshot = base["update_snapshot"]
    headline = _dict(snapshot.get("headline"))
    update_headline = _dict(update_snapshot.get("headline"))
    mediazione = _mediazione_snapshot(manager, warnings, query)
    news_rows = _news_rows(pipeline, warnings, query)
    news_records = _with_pst_recovery_news(
        [_safe_news_record(row, index) for index, row in enumerate(news_rows, start=1) if isinstance(row, dict)]
    )
    mediazione_records = [
        _safe_mediazione_record(row, index)
        for index, row in enumerate(_list(mediazione.get("rows")), start=1)
        if isinstance(row, dict)
    ]
    mediazione_official_records = _mediazione_official_registry_records()
    matters = _matters(pipeline, warnings)
    source_items = _source_items(snapshot, update_snapshot)
    template_source_records = _template_atti_source_records(warnings)
    guida_pratica_source_records = _guida_pratica_source_records(warnings)
    practice_research_records = _practice_research_records()
    practice_nominal_reference_records = _practice_nominal_reference_records()
    normative_db_records = base["normative_db_records"]
    source_delivery_audit = base["source_delivery_audit"]
    source_delivery_records = _source_delivery_records(source_delivery_audit)
    template_source_registry = template_atti_source_registry_summary()
    autofetch_monitor = base["autofetch_monitor"]
    autofetch_source_items = _autofetch_source_items(autofetch_monitor)
    official_counts = base["official_counts"]
    normattiva_counts = _conteggi_come_codici_e_leggi(_dict(official_counts.get("normattiva")), config)
    gazzetta_counts = _dict(official_counts.get("gazzetta"))
    normattiva_available = bool(normattiva_counts.get("available"))
    gazzetta_available = bool(gazzetta_counts.get("available"))
    search_query = _search_query(query)
    search_records: list[dict[str, Any]] = []
    official_archive_records: list[dict[str, Any]] = []
    official_search_attempted = False
    official_context_attempted = False

    if page == "news":
        records = news_records
        legacy_contract = "artifacts/react-migration/legacy-contracts/legal-intelligence__news.json"
    elif page == "mediazione":
        records = _dedupe_records(mediazione_official_records + mediazione_records)
        legacy_contract = "artifacts/react-migration/legacy-contracts/legal-intelligence__mediazione.json"
    elif page == "ricerca-legale":
        normative_matches = [
            record
            for record in normative_db_records
            if _matches_query(record, search_query)
        ]
        normative_matches = sorted(
            normative_matches,
            key=lambda record: _record_query_rank(record, search_query),
            reverse=True,
        )
        guida_pratica_matches = [
            record
            for record in guida_pratica_source_records
            if _matches_query(record, search_query)
        ]
        guida_pratica_matches = sorted(
            guida_pratica_matches,
            key=lambda record: _record_query_rank(record, search_query),
            reverse=True,
        )
        local_matches = [
            record
            for record in news_records + mediazione_official_records + mediazione_records
            if _matches_query(record, search_query)
        ]
        template_matches = [
            record
            for record in template_source_records
            if _matches_query(record, search_query)
        ]
        source_delivery_matches = [
            record
            for record in source_delivery_records
            if _matches_query(record, search_query)
        ]
        practice_research_matches = [
            record
            for record in practice_research_records + practice_nominal_reference_records
            if _matches_query(record, search_query)
        ]
        exact_template_matches = (
            _filter_records_for_exact_reference(template_matches, search_query)
            if _looks_like_exact_legal_reference(search_query)
            else []
        )
        exact_reference_number = _legal_reference_number(search_query)
        template_source_complete = bool(
            exact_reference_number
            and
            exact_template_matches
            and not _needs_public_fallback(exact_template_matches, search_query)
        )
        search_records = [] if template_source_complete else _search_repository_records(pipeline, warnings, search_query)
        pre_archive_records = _dedupe_records(search_records + normative_matches + practice_research_matches + guida_pratica_matches + template_matches + source_delivery_matches + local_matches)
        if (
            _looks_like_exact_legal_reference(search_query)
            and pre_archive_records
            and not _needs_public_fallback(pre_archive_records, search_query)
        ):
            official_archive_records = []
        else:
            official_archive_records = _official_archive_records(warnings, search_query)
        combined_search = _dedupe_records(search_records + normative_matches + practice_research_matches + guida_pratica_matches + template_matches + source_delivery_matches + official_archive_records + local_matches)
        combined_search = _filter_records_for_exact_reference(combined_search, search_query)
        combined_search = _sort_records_for_query(combined_search, search_query)
        if _needs_public_fallback(combined_search, search_query):
            public_records, official_search_attempted = _public_search_records(search_query, warnings)
            combined_search = _dedupe_records(combined_search + public_records)
            combined_search = _filter_records_for_exact_reference(combined_search, search_query)
            combined_search = _sort_records_for_query(combined_search, search_query)
        if search_query:
            combined_search, official_context_attempted = _complete_records_context_from_official_sources(
                combined_search,
                search_query,
            )
            combined_search = _filter_records_for_exact_reference(combined_search, search_query)
            combined_search = _sort_records_for_query(combined_search, search_query)
        if search_query:
            from web.services.ricerca_legale_norma_citata import in_cima as _norma_citata_in_cima

            # Lettura diretta per estremi (indice numero/anno), anche quando gli archivi estesi non si scansionano.
            # La norma citata dall'avvocato (estremi nel testo o nei campi della ricerca per estremi) è il primo risultato.
            combined_search = _norma_citata_in_cima(combined_search, search_query, query)
            if combined_search and combined_search[0].get("normaCitata") and not combined_search[0].get("normaAssente"):
                # La norma citata è stata letta: l'avviso tecnico «riferimento non reperito» confonderebbe l'avvocato.
                from lex.retrieval.normativa_catalog import DIAGNOSTICS as _DIAGNOSTICA_NORMATIVA

                warnings[:] = [w for w in warnings if w.get("message") != _DIAGNOSTICA_NORMATIVA["normativa_library_supplement"]]
        if search_query:
            from web.services.ricerca_legale_sentenza_citata import avviso_assente, filtra as _filtra_sentenza_citata

            combined_search, sentenza_citata = _filtra_sentenza_citata(combined_search, search_query)
            if sentenza_citata and not combined_search:
                warnings.append(_warning("sentenza_citata_assente", avviso_assente(sentenza_citata)))
        records = (
            combined_search
            if search_query
            else _initial_records_overview(
                normative_db_records,
                practice_research_records,
                practice_nominal_reference_records,
                source_delivery_records,
                template_source_records,
                guida_pratica_source_records,
                news_records,
                mediazione_official_records,
                mediazione_records,
            )
        )
        if search_query and not records and not any(w.get("code") == "sentenza_citata_assente" for w in warnings):
            warnings.append(
                _warning(
                    "nessun_risultato_ricerca",
                    "Nessuna fonte trovata con questa ricerca. Prova con parole più specifiche o apri gli archivi collegati.",
                )
            )
        legacy_contract = "artifacts/react-migration/legacy-contracts/ricerca-legale.json"
    else:
        records = news_records[:8] + mediazione_official_records[:3] + mediazione_records[:5]
        legacy_contract = "artifacts/react-migration/legacy-contracts/legal-intelligence.json"

    records = [_enrich_record_context(record) for record in records]
    from lex.normativa.etichette_atti import senza_codice_redazionale

    for record in records:
        for campo in ("title", "subtitle"):
            if isinstance(record.get(campo), str):
                record[campo] = senza_codice_redazionale(record[campo])
    warnings = _filter_resolved_search_warnings(warnings, records)

    search_section = _section(
        "ricerca",
        "Ricerca fonti",
        "informazioni",
        [
            _item("query", "Termini cercati", search_query or "nessun termine", "Archivio e fonti collegate", "primary" if search_query else "neutral"),
            _item("risultati", "Risultati", len(records), "Schede disponibili", "success" if records else "neutral"),
            _item("archivio", "Archivio studio", len(search_records), "Aggiornamenti giuridici indicizzati", "info" if search_records else "neutral"),
            _item(
                "centro_fonti",
                "Centro Fonti",
                len([record for record in records if _text(record.get("registryKind")) == "centro_fonti_ufficiali_lex"]),
                "Fonti configurate, operative o da completare con riferimento nominale",
                "info" if any(_text(record.get("registryKind")) == "centro_fonti_ufficiali_lex" for record in records) else "neutral",
            ),
            _item(
                "matrice_pratiche",
                "Matrice pratiche",
                len([record for record in records if _text(record.get("registryKind")) in {"matrice_pratiche_legali", "riferimenti_nominali_pratiche"}]),
                "Materie e riferimenti nominali ufficiali cercabili",
                "success" if any(_text(record.get("registryKind")) in {"matrice_pratiche_legali", "riferimenti_nominali_pratiche"} for record in records) else "neutral",
            ),
            _item(
                "db_normativa",
                "DB normativa",
                len([record for record in records if _text(record.get("registryKind")) == "db_normativa"]),
                "Tabelle, riferimenti e parametri operativi dello studio",
                "success" if any(_text(record.get("registryKind")) == "db_normativa" for record in records) else "neutral",
            ),
            _item("normattiva", "Normattiva", len([record for record in official_archive_records if record.get("sourceLabel") == "Normattiva"]), "Estratti dall'archivio locale ufficiale", "success" if official_archive_records else "neutral"),
            _item("fonti_ufficiali", "Fonti ufficiali", len([record for record in records if "ufficiale" in _text(record.get("sourceKind")).lower()]), "Con estratto o riferimento consultabile", "success"),
        ],
        "Inserisci una ricerca per consultare archivio e fonti ufficiali.",
    )
    lex_presidio_section = build_lex_operational_section(config=config, focus_agent_ids=LEGAL_AGENT_FOCUS)
    advanced_ai_section = build_advanced_ai_section()
    lex_agent_metric = build_lex_agent_metric(config=config, focus_agent_ids=LEGAL_AGENT_FOCUS)
    source_lawyer_readiness = _dict(autofetch_monitor.get("lawyer_readiness"))

    return {
        "source": "repository_reali",
        "generated_at": _iso_now(),
        "contracts": {
            "mock_fallback": False,
            "writes": "none",
            "route_owner": "react_shell",
            "external_fetch": official_search_attempted or official_context_attempted,
            "ai_generation": False,
            "canonical_source": "backend_storico",
            "legacy_contract": legacy_contract,
        },
        "metrics": [
            _metric("fonti_monitorate", "Fonti monitorate", int(headline.get("fonti_monitorate") or update_headline.get("sources") or 0), "Archivio e monitor governato", "primary"),
            _metric(
                "fonti_modelli",
                "Fonti modelli",
                int(template_source_registry.get("total_sources") or len(template_source_records)),
                "Fonti ufficiali, secondarie, tecniche e deontologiche collegate ai Template Atti",
                "success" if template_source_records else "warning",
            ),
            _metric(
                "fonti_guida_pratica",
                "Fonti Guida/RAG",
                len(guida_pratica_source_records),
                "Norme, decreti, autorità, udienze e giurisprudenza esposte in Ricerca Legale",
                "success" if guida_pratica_source_records else "warning",
            ),
            _metric(
                "centro_fonti_ufficiali",
                "Centro Fonti",
                int(_dict(source_delivery_audit.get("summary")).get("total_sources") or len(source_delivery_records)),
                "Fonti attraversate da configurazione, motore aggiornamenti, RAG, DB normativa, Guida e modelli",
                "success" if source_delivery_records else "warning",
            ),
            _metric(
                "matrice_pratiche_legali",
                "Matrice pratiche",
                len(practice_research_records),
                "Schede per materia con norme, decreti, udienze, sentenze, atti, scadenze e domande Lex",
                "success" if practice_research_records else "warning",
            ),
            _metric(
                "riferimenti_nominali_pratiche",
                "Riferimenti nominali",
                len(practice_nominal_reference_records),
                "Leggi, decreti, articoli, portali ufficiali, registri, udienze, sentenze e provvedimenti nominati",
                "success" if practice_nominal_reference_records else "warning",
            ),
            _metric(
                "fonti_da_attivare",
                "Acquisizioni sistema",
                int(_dict(source_delivery_audit.get("summary")).get("activation_pending_sources") or 0),
                "Fonti ufficiali in acquisizione governata dal motore",
                "warning" if int(_dict(source_delivery_audit.get("summary")).get("activation_pending_sources") or 0) else "success",
            ),
            _metric(
                "fonti_ufficiali_da_completare",
                "Fonti da completare",
                int(_dict(source_delivery_audit.get("summary")).get("official_gaps") or 0),
                "Fonti ufficiali con catena non ancora completa",
                "danger" if int(_dict(source_delivery_audit.get("summary")).get("official_gaps") or 0) else "success",
            ),
            _metric(
                "db_normativa",
                "DB normativa",
                int(_dict(snapshot.get("normative_tables")).get("totali") or len([record for record in normative_db_records if _text(record.get("id")).startswith("normative-table:")])),
                "Tabelle operative per strategia, calcoli, costi, soglie, scadenze e modelli",
                "success" if normative_db_records else "warning",
            ),
            _metric(
                "riferimenti_db_normativa",
                "Riferimenti normativa",
                int(_dict(snapshot.get("normative_tables")).get("riferimenti_normativi_totali") or len([record for record in normative_db_records if _text(record.get("id")).startswith("normative-reference:")])),
                "Norme collegate a motori, redattori, modelli e controlli Lex",
                "success" if normative_db_records else "warning",
            ),
            _metric(
                "fonti_pronte",
                "Fonti pronte",
                int(autofetch_monitor.get("sources_ready") or 0),
                "Documenti acquisiti o pubblicati",
                "success" if int(autofetch_monitor.get("sources_ready") or 0) else "neutral",
            ),
            _metric(
                "fonti_non_pronte",
                "Fonti da completare",
                int(autofetch_monitor.get("sources_not_ready") or 0),
                "Motivo tecnico visibile nel monitor fonti",
                "warning" if int(autofetch_monitor.get("sources_not_ready") or 0) else "success",
            ),
            _metric(
                "fonti_con_domanda_lex",
                "Domande Lex fonte",
                int(source_lawyer_readiness.get("lex_testable_sources") or 0),
                "Fonti con domanda di prova per verificare che Lex sappia usarle nella pratica",
                "success" if int(source_lawyer_readiness.get("lex_testable_sources") or 0) else "warning",
            ),
            _metric(
                "coda_fonti",
                "Coda fonti",
                int(_dict(autofetch_monitor.get("queue")).get("queued") or 0)
                + int(_dict(autofetch_monitor.get("queue")).get("running") or 0),
                "Controlli in attesa o in corso",
                "info",
            ),
            _metric("news_pubblicate", "News pubblicate", int(update_headline.get("published_news") or len(news_records)), "Disponibili nello studio", "info"),
            _metric("review", "In revisione", int(update_headline.get("review_pending") or headline.get("tabelle_da_validare") or 0), "Da approvare prima dell'uso", "warning"),
            _metric(
                "normattiva",
                "Normattiva",
                int(normattiva_counts.get("documents") or 0),
                f"{int(normattiva_counts.get('articles') or 0):,} articoli vigenti, gli stessi di «Codici e leggi»".replace(",", ".") if normattiva_available else "Archivio ufficiale non importato nel volume locale",
                "success" if normattiva_available else "warning",
            ),
            _metric(
                "gazzetta",
                "Gazzetta",
                int(gazzetta_counts.get("documents") or 0),
                f"{int(gazzetta_counts.get('chunks') or 0)} estratti indicizzati" if gazzetta_available else "Archivio ufficiale non importato nel volume locale",
                "success" if gazzetta_available else "warning",
            ),
            _metric("mediazione", "Organismi mediazione", int(mediazione.get("total_rows") or 0), "Registro consultabile", "success" if mediazione.get("total_rows") else "neutral"),
            lex_agent_metric,
            _metric("fascicoli", "Fascicoli nel monitor", int(headline.get("fascicoli") or 0), "Informazioni studio", "neutral"),
        ],
        "sections": [
            *([search_section] if page == "ricerca-legale" else []),
            _section(
                "archivi_ufficiali",
                "Archivi ufficiali locali",
                "fonti",
                _official_archive_items(normattiva_counts, gazzetta_counts),
                "Archivi ufficiali non disponibili.",
            ),
            _section(
                "centro_fonti_ufficiali_lex",
                "Centro Fonti Ufficiali Lex",
                "fonti",
                _source_delivery_items(source_delivery_audit),
                "Audit Centro Fonti non disponibile.",
            ),
            _section(
                "db_normativa",
                "DB normativa operativo",
                "fonti",
                _normative_db_items(normative_db_records, snapshot),
                "DB normativa non disponibile.",
            ),
            _section(
                "matrice_pratiche_legali",
                "Matrice pratiche e riferimenti nominali",
                "fonti",
                _practice_research_items(practice_research_records),
                "Matrice pratiche non disponibile.",
            ),
            _section(
                "ricerche_web_modelli",
                "Ricerche web e fonti modello",
                "fonti",
                _template_atti_source_items(template_source_records),
                "Fonti modello non disponibili.",
            ),
            _section(
                "ricerche_web_guida_pratica",
                "Ricerche web Guida Pratica e RAG",
                "fonti",
                _guida_pratica_source_items(guida_pratica_source_records),
                "Fonti Guida Pratica non disponibili.",
            ),
            lex_presidio_section,
            advanced_ai_section,
            _section(
                "acquisizione_fonti",
                "Acquisizione fonti",
                "monitor",
                [
                    _item(
                        "pronte",
                        "Fonti pronte",
                        int(autofetch_monitor.get("sources_ready") or 0),
                        "Fonti con documenti letti, testo normalizzato o schede pubblicate.",
                        "success" if int(autofetch_monitor.get("sources_ready") or 0) else "neutral",
                    ),
                    _item(
                        "da_verificare",
                        "Fonti da completare",
                        int(autofetch_monitor.get("sources_not_ready") or 0),
                        "Fonti censite ma senza documenti, con OCR/testo mancante o controllo automatico non completato.",
                        "warning" if int(autofetch_monitor.get("sources_not_ready") or 0) else "success",
                    ),
                    _item(
                        "coda",
                        "Controlli in coda",
                        int(_dict(autofetch_monitor.get("queue")).get("total") or 0),
                        "Acquisizioni governate con deduplica, ripresa e limite di tempo.",
                        "info",
                    ),
                    _item(
                        "stato",
                        "Stato complessivo",
                        _dict(autofetch_monitor.get("readiness")).get("status") or "controllo sistema",
                        "Pronto solo quando non ci sono fonti bloccate o controlli falliti.",
                        _autofetch_tone(_dict(autofetch_monitor.get("readiness")).get("status")),
                    ),
                ],
                "Monitor acquisizione non disponibile.",
            ),
            _section("fonti", "Stato fonti", "fonti", autofetch_source_items or source_items, "Nessuna fonte disponibile."),
            _section("domande_qualita_fonti", "Controlli qualità fonti", "checklist", _autofetch_quality_items(autofetch_monitor), "Nessun controllo qualità disponibile."),
            _section(
                "news",
                "News legali",
                "informazioni",
                [
                    _item(record["id"], record["title"], record["date"], record["sourceLabel"], record["approvalTone"])
                    for record in news_records[:8]
                ],
                "Nessuna news pubblicata.",
            ),
            _mediazione_section({"mediazione_registry": mediazione}),
            _section(
                "materie",
                "Materie",
                "informazioni",
                [
                    _item(_text(row.get("slug") or row.get("name")), _text(row.get("name")), _text(row.get("level") or ""), _text(row.get("parent_slug")), "neutral")
                    for row in matters
                    if isinstance(row, dict)
                ],
                "Nessuna materia disponibile.",
            ),
            _section(
                "distinzione",
                "Fonte, scheda e valutazione",
                "controllo",
                [
                    _item("fonte", "Fonte", "ufficiale o interna", "Etichetta visibile su ogni riga", "success"),
                    _item("scheda", "Scheda", "data, area, stato", "Informazioni disponibili", "info"),
                    _item("revisione", "Revisione", "se presente", "Controllo umano consigliato", "warning"),
                ],
                "Nessuna distinzione disponibile.",
            ),
        ],
        "records": records,
        "actions": [
            _action("dashboard", "Cerca norme, sentenze e prassi", "/ricerca-legale", "primary"),
            _action("news", "News legali", "/ricerca-legale/news", "primary"),
            _action("mediazione", "Registro mediazione", "/ricerca-legale/mediazione", "neutral"),
            _action("giurisprudenza", "Archivio giurisprudenza", "/giurisprudenza", "neutral"),
        ],
        "forms": [],
        "warnings": warnings,
        "filters": dict(query or {}),
        "autofetchMonitor": autofetch_monitor,
    }


def build_react_legal_intelligence_error_payload(
    message: str = "Ricerca legale non disponibile.",
    *,
    legacy_contract: str = "artifacts/react-migration/legacy-contracts/legal-intelligence.json",
) -> dict[str, Any]:
    return _empty_payload("errore_controllato", message, legacy_contract)
