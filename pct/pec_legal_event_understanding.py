"""Comprensione professionale V2 degli eventi legali letti da PEC.

Il modulo resta deterministico-first: aggrega parser PEC, OCR/allegati, report
di validazione, udienze da remoto, proponente termini e workflow legale. Lex/LLM
puo' usare questo JSON come memoria strutturata, ma non diventa fonte unica per
azioni dispositive o termini processuali conclusivi.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from pct.legal_notification_rulepack import detect_notification_candidates
from pct.fascicolo_sentenza_economica import richiesta_autocertificazione_esenzione
from pct.pec_economia import classifica_contributo_unificato_pec, integra_contributo_unificato
from pct.pec_legal_deadline_proposer import propose_legal_deadline
from pct.pec_legal_workflow import classifica_pec_legale, estrai_registri
from pct.provvedimenti.testo import date_vere
from pct.spese_liquidate_lettura import MONEY_AMOUNT_PATTERN, parse_importo

SCHEMA = "iusentra.pec.legal_event_understanding.v2"
RULEPACK_VERSION = "legal_pec_rules_v2026_08"
DEFAULT_RULEPACK_PATH = Path(__file__).with_name("data") / f"{RULEPACK_VERSION}.json"
_EVENT_DIGEST_ITERATIONS = 20_000

_RULEPACK_CACHE: dict[str, dict[str, Any]] = {}
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
_TEAMS_RE = re.compile(r"https?://(?:teams\.microsoft\.com|[^/\s<>\"']+\.teams\.microsoft\.com)/[^\s<>\"']+", re.I)
_MEETING_ID_RE = re.compile(r"(?i)(?:ID\s*(?:riunione|meeting)|Meeting\s*ID)\s*[:\-]?\s*([0-9\s]{6,})")
_PASSCODE_RE = re.compile(
    r"(?i)\b(?:passcode|password|codice\s+(?:di\s+)?accesso)\b\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9._-]{2,})"
)
_AULA_RE = re.compile(r"(?i)\baula\s+([A-Za-z0-9][A-Za-z0-9./_-]{0,20})")
_PIANO_RE = re.compile(r"(?i)\b(?:piano|livello)\s+([A-Za-z0-9][A-Za-z0-9./_-]{0,20})")
# Importi: si riusa il pattern unico di `pct.spese_liquidate_lettura`
# (1.234,56 / 1.234 / 1 234,00 OCR / € o "euro" prima o dopo). Il vecchio
# pattern locale leggeva "€ 1.686" come 1,00.
_AMT = r"(?P<amount>" + MONEY_AMOUNT_PATTERN + r")"
_AMT_PREFIX = r"(?:€|euro|eur\b)\s*" + _AMT
_AMT_SUFFIX = r"(?<![\w.,])" + _AMT + r"\s*(?:€|euro\b|eur\b)"
_EURO_RE = re.compile(r"(?i)" + _AMT_PREFIX)
_CU_RE = re.compile(
    r"(?i)(?<!\w)(?:contributo\s+unificato|c\.?\s*u\.?|contributi\s+unificati)(?!\w)[^€\n\r]{0,80}?"
    r"(?:" + _AMT_PREFIX + r"|" + _AMT_SUFFIX.replace("amount", "amount_s") + r")"
)
_ESBORSI_RE = re.compile(
    r"(?i)(?:di\s+cui\s+)?(?:€|euro|eur\b)\s*" + _AMT + r"\s+"
    r"(?:per\s+)?(?:esborsi|spese\s+vive|spese(?!\s+generali))"
)
_LIQUIDA_RE = re.compile(
    r"(?i)(?:liquid[ao](?:ndo)?|liquidata|liquidate)[^€\n\r]{0,120}?(?:complessiva\s+somma\s+di\s+)?"
    r"(?:" + _AMT_PREFIX + r"|" + _AMT_SUFFIX.replace("amount", "amount_s") + r")"
)
# Patrocinio a spese dello Stato (artt. 74 ss. e 82 D.P.R. 115/2002): la sola
# citazione del D.P.R. 115/2002 non basta, perche' lo stesso testo unico regola
# anche il contributo unificato (art. 248: invito al pagamento).
_GRATUITO_PATROCINIO_RE = re.compile(
    r"(?i)\b(?:patrocinio\s+a\s+spese\s+dello\s+stato|gratuito\s+patrocinio|"
    r"ammess[oaie]\s+al\s+(?:gratuito\s+)?patrocinio|ammissione\s+al\s+(?:gratuito\s+)?patrocinio|"
    r"siamm|lsg|decreto\s+di\s+pagamento)\b"
)
_SPESE_COMPENSATE_RE = re.compile(
    r"(?i)\b(?:compens[ao]\s+(?:(?:integralmente|interamente|totalmente|parzialmente|per\s+met[aà]|"
    r"per\s+intero)\s+)?(?:tra\s+le\s+parti\s+)?le\s+spese|"
    r"dichiara\s+(?:(?:integralmente|interamente|totalmente)\s+)?compensate\s+(?:tra\s+le\s+parti\s+)?le\s+spese|"
    r"spese(?:\s+(?:di\s+lite|del\s+giudizio|processuali|legali))?\s+(?:integralmente\s+|interamente\s+)?compensate)\b"
)
# Compensazione parziale (art. 92 c.p.c.): la quota residua liquidata resta un
# credito e non deve essere azzerata come "spese compensate".
_SPESE_COMPENSATE_PARZIALE_RE = re.compile(
    r"(?i)\b(?:compens[ao]\s+(?:parzialmente|per\s+met[aà]|per\s+(?:un|due)\s+terz[oi]|in\s+parte)|"
    r"parzialmente\s+compensate|compensate\s+(?:per\s+met[aà]|in\s+parte|parzialmente)|restante\s+met[aà])\b"
)
_DECISIVE_JUDGMENT_EVENT = "sentenza_a_verbale"
_HEARING_PRIMARY_EVENTS = {
    "udienza_online",
    "udienza_in_presenza",
    "udienza_fissata",
    "rinvio_udienza",
    "conferma_udienza",
    "udienza_sostituita_da_note_scritte",
}
_TECHNICAL_URL_HOSTS = (
    "schemi.processotelematico.giustizia.it",
    "www.w3.org",
    "w3.org",
    "uri.etsi.org",
    "ca1.agid.gov.it",
    "ocsp.intesigroup.com",
    "ocsp2.infocert.it",
    "cacert.actalis.it",
    "ivaservizi.agenziaentrate.gov.it",
)
_TECHNICAL_URL_MARKERS = (
    ".dtd",
    ".xsd",
    "xmldsig",
    "signedproperties",
    "/ocsp",
    "ocsp0",
    "/crl",
    "fattura",
)


def load_rulepack(path: str | Path | None = None) -> dict[str, Any]:
    resolved = str(path or DEFAULT_RULEPACK_PATH)
    cached = _RULEPACK_CACHE.get(resolved)
    if cached is None:
        cached = json.loads(Path(resolved).read_text(encoding="utf-8"))
        _RULEPACK_CACHE[resolved] = cached
    return cached


def _clean(value: Any, limit: int = 0) -> str:
    text = re.sub(r"\s+", " ", str(value or "").replace("\x00", " ")).strip()
    return text[:limit].rstrip() if limit and len(text) > limit else text


def _norm(value: Any) -> str:
    return _clean(value).lower()


def _is_technical_process_url(url: str) -> bool:
    parts = urlsplit(str(url or ""))
    host = (parts.hostname or "").lower().rstrip(".")
    path = f"{parts.path}?{parts.query}".lower()
    return any(_host_matches(host, item) for item in _TECHNICAL_URL_HOSTS) or any(
        marker in path for marker in _TECHNICAL_URL_MARKERS
    )


def _is_decisive_judgment_text(value: Any) -> bool:
    lower = _norm(value)
    if not lower:
        return False
    explicit_decision = any(
        marker in lower
        for marker in (
            "sentenza a verbale",
            "decide la causa con sentenza",
            "sentenza resa ex art. 429",
            "sentenza resa ex art 429",
        )
    )
    if explicit_decision:
        return True
    has_judgment_noun = bool(re.search(r"\bsentenza\b", lower))
    has_decisive_outcome = bool(
        "definitivamente decidendo" in lower
        or re.search(
            r"\b(?:condanna|accerta|rigetta|accoglie|dichiara|liquida|ordina)\b",
            lower,
        )
    )
    has_judicial_context = any(
        marker in lower
        for marker in ("tribunale", "il giudice", "la corte", "p.q.m.", "pqm", "dispositivo")
    )
    # Art. 429, P.Q.M. e il solo dispositivo possono comparire anche in una
    # ordinanza interlocutoria o nel richiamo ad atti storici. La sentenza si
    # riconosce soltanto quando i segnali decisori convivono nella stessa fonte.
    return has_judgment_noun and has_decisive_outcome and has_judicial_context


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _sha256_json(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", data, b"iusentra-pec-legal-event-v2", _EVENT_DIGEST_ITERATIONS).hex()


def _redact_for_event_digest(value: Any) -> Any:
    if isinstance(value, dict):
        sensitive_keys = {"passcode", "password", "codice_accesso"}
        return {
            str(key): ("[redacted]" if str(key).lower() in sensitive_keys else _redact_for_event_digest(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_for_event_digest(item) for item in value]
    return value


def _message_date(value: Any) -> str:
    text = _clean(value, 80)
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return text[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text) else text


def _field_value(parsed: dict[str, Any], *names: str) -> Any:
    fields = _dict(parsed.get("fields"))
    for name in names:
        value = _dict(fields.get(name)).get("value")
        if value not in (None, ""):
            return value
    return ""


def _body_text(parsed: dict[str, Any], report: dict[str, Any] | None = None) -> str:
    body = _dict(parsed.get("body"))
    headers = _dict(parsed.get("headers"))
    pieces: list[str] = [
        headers.get("subject") or "",
        body.get("text") or "",
        body.get("html_text") or "",
        " ".join(str(item) for item in _list(body.get("href_urls"))),
        body.get("ics_text") or "",
    ]
    profile = _dict(parsed.get("procedural_profile"))
    for key in ("messaggio_operativo", "descrizione_evento", "oggetto_evento", "udienza_data_ora", "modalita_udienza"):
        pieces.append(str(profile.get(key) or ""))
    report = _dict(report)
    if isinstance(report.get("procedural_profile"), dict):
        pieces.append(json.dumps(report.get("procedural_profile"), ensure_ascii=False))
    return "\n".join(part for part in pieces if str(part or "").strip())


def _attachment_sources(parsed: dict[str, Any], attachments: Iterable[dict[str, Any]] | None) -> tuple[list[str], list[str], float | None]:
    names: list[str] = []
    sources: list[str] = []
    coverages: list[float] = []
    for item in [*_list(parsed.get("attachments")), *(list(attachments or []))]:
        if not isinstance(item, dict):
            continue
        name = _clean(item.get("filename") or item.get("nome") or item.get("nome_file"), 240)
        if name and name not in names:
            names.append(name)
        if item.get("ocr_text"):
            sources.append(f"ocr:{name or item.get('sha256') or 'allegato'}")
        try:
            if item.get("ocr_coverage") is not None:
                coverages.append(float(item.get("ocr_coverage") or 0.0))
        except (TypeError, ValueError):
            pass
    parsed_sources = []
    if _dict(parsed.get("body")).get("text"):
        parsed_sources.append("body:text")
    if _dict(parsed.get("body")).get("html_text"):
        parsed_sources.append("body:html")
    if _dict(parsed.get("body")).get("href_urls"):
        parsed_sources.append("body:html_href")
    if _dict(parsed.get("body")).get("ics_text"):
        parsed_sources.append("body:ics")
    return names, [*parsed_sources, *sources], (sum(coverages) / len(coverages) if coverages else None)


_CURRENT_SOURCE_ROLES = {
    "current",
    "current_event",
    "operative",
    "operative_source",
    "primary",
    "primary_source",
}
_HISTORICAL_SOURCE_ROLES = {
    "historical",
    "historical_reference",
    "reference",
    "archived_reference",
    "previous_act",
}


def _attachment_name(item: dict[str, Any]) -> str:
    return _clean(item.get("filename") or item.get("name") or item.get("nome") or item.get("nome_file"), 260)


def _attachment_text(item: dict[str, Any]) -> str:
    return _clean(
        item.get("ocr_text")
        or item.get("extracted_text")
        or item.get("text")
        or item.get("content_text"),
        50000,
    )


def _attachment_role(item: dict[str, Any]) -> str:
    metadata = _dict(item.get("metadata"))
    return _norm(
        item.get("source_role")
        or item.get("event_source_role")
        or item.get("document_role")
        or metadata.get("source_role")
        or metadata.get("event_source_role")
    ).replace("-", "_").replace(" ", "_")


def _attachment_key(item: dict[str, Any], index: int) -> str:
    filename = _attachment_name(item).casefold()
    if filename:
        return f"file:{filename}"
    digest = _clean(item.get("sha256") or item.get("content_sha256"), 80).casefold()
    return f"sha256:{digest}" if digest else f"row:{index}"


def _contains_written_proceeding(value: Any) -> bool:
    lower = _norm(value)
    return any(
        marker in lower
        for marker in (
            "127-ter",
            "127_ter",
            "127 ter",
            "127ter",
            "trattazione scritta",
            "trattazione_scritta",
            "note scritte",
            "note_scritte",
        )
    )


# «FISSA per la discussione l'udienza del …»: verbo e udienza separati da altre parole
# (art. 415, comma 2, c.p.c.); non vale «in sostituzione dell'udienza» né «della udienza».
_FISSA_UDIENZA_RE = re.compile(
    r"\bfissa\b.{0,100}?(?:(?<![a-z])l'\s*|(?<!\bdella)(?<!\balla)(?<!\bnella)\s)(?:la\s+|nuova\s+)?udienza\b"
)


def _contains_current_hearing_order(value: Any) -> bool:
    # L'apostrofo tipografico dei provvedimenti (’) vale come quello semplice.
    lower = _norm(value).replace("_", " ").replace("-", " ").replace("\u2019", "'").replace("\u2018", "'")
    if _FISSA_UDIENZA_RE.search(lower):
        return True
    return any(
        marker in lower
        for marker in (
            "rinvio udienza",
            "rinvio dell'udienza",
            "rinvio dell udienza",
            "ordinanza di rinvio",
            "udienza rinviata",
            "rinvia la causa",
            "rinvia l'udienza",
            "rinvia l udienza",
            "rinvia all'udienza",
            "rinvia all udienza",
            "fissazione udienza",
            "fissazione dell'udienza",
            "fissazione dell udienza",
            "udienza fissata",
            "fissa l'udienza",
            "fissa l udienza",
            "fissa nuova udienza",
            "differisce l'udienza",
            "differisce l udienza",
        )
    )


def _select_operative_attachments(
    parsed: dict[str, Any],
    body_text: str,
    attachments: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Seleziona le fonti dell'evento corrente senza fondere allegati autonomi.

    Il binding esplicito o il nome fonte del parser prevalgono. In assenza di
    metadati, i segnali del corpo PEC/workflow possono legare l'allegato; se due
    allegati sostengono eventi incompatibili e manca un legame, il motore resta
    conservativo e non promuove nessuno dei due a fonte operativa.
    """

    rows = [item for item in attachments if isinstance(item, dict)]
    merged: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(rows):
        key = _attachment_key(item, index)
        unit = merged.setdefault(
            key,
            {"key": key, "names": set(), "texts": [], "roles": set(), "rows": []},
        )
        name = _attachment_name(item)
        text = _attachment_text(item)
        role = _attachment_role(item)
        if name:
            unit["names"].add(name.casefold())
        if text and text not in unit["texts"]:
            unit["texts"].append(text)
        if role:
            unit["roles"].add(role)
        unit["rows"].append(item)

    excluded = {
        key
        for key, unit in merged.items()
        if unit["roles"].intersection(_HISTORICAL_SOURCE_ROLES)
    }
    available = {key for key, unit in merged.items() if key not in excluded and unit["texts"]}
    selected = {
        key
        for key, unit in merged.items()
        if key in available and unit["roles"].intersection(_CURRENT_SOURCE_ROLES)
    }
    binding_reason = "ruolo fonte esplicito" if selected else ""

    if not selected:
        referenced_names = {
            _clean(item.get("source"), 260).casefold()
            for item in _list(parsed.get("procedural_dates"))
            if isinstance(item, dict) and _clean(item.get("source"), 260)
        }
        selected = {
            key
            for key, unit in merged.items()
            if key in available and unit["names"].intersection(referenced_names)
        }
        if selected:
            binding_reason = "fonte nominata dal parser procedurale"

    workflow_event = _norm(_dict(parsed.get("legal_workflow")).get("event_type"))
    workflow_written = _contains_written_proceeding(workflow_event)
    workflow_hearing_order = _contains_current_hearing_order(workflow_event)
    workflow_judgment = "sentenza" in workflow_event or "judgment" in workflow_event
    body_written = _contains_written_proceeding(body_text)
    body_hearing_order = _contains_current_hearing_order(body_text)
    body_judgment = _is_judgment_decision_text(body_text)
    written_sources = {
        key
        for key, unit in merged.items()
        if key in available and any(_contains_written_proceeding(text) for text in unit["texts"])
    }
    judgment_sources = {
        key
        for key, unit in merged.items()
        if key in available and any(_is_judgment_decision_text(text) for text in unit["texts"])
    }
    hearing_order_sources = {
        key
        for key, unit in merged.items()
        if key in available and any(_contains_current_hearing_order(text) for text in unit["texts"])
    }

    if not selected and (body_written or workflow_written) and written_sources:
        non_decisive_written_sources = written_sources.difference(judgment_sources)
        selected = non_decisive_written_sources or written_sources
        binding_reason = "coerenza con trattazione scritta nel corpo PEC/workflow"
    if not selected and (body_hearing_order or workflow_hearing_order) and hearing_order_sources:
        non_decisive_hearing_sources = hearing_order_sources.difference(judgment_sources)
        if non_decisive_hearing_sources:
            selected = non_decisive_hearing_sources
            binding_reason = "coerenza con ordinanza corrente di rinvio o fissazione udienza"
    if not selected and (body_judgment or workflow_judgment) and judgment_sources:
        selected = judgment_sources
        binding_reason = "coerenza con sentenza nel corpo PEC/workflow"
    procedural_sources = written_sources.union(hearing_order_sources)
    ambiguous_conflict = bool(
        not selected
        and judgment_sources
        and (
            (procedural_sources and procedural_sources.isdisjoint(judgment_sources))
            or (
                (body_hearing_order or workflow_hearing_order)
                and not body_judgment
                and not workflow_judgment
            )
        )
    )
    if not selected and not ambiguous_conflict:
        selected = available
        binding_reason = "fonti non confliggenti" if len(available) > 1 else "unica fonte professionale"

    selected_rows = [
        row
        for key in selected
        for row in merged[key]["rows"]
    ]
    selected_names = sorted(
        name
        for key in selected
        for name in merged[key]["names"]
    )
    excluded_names = sorted(
        name
        for key in set(merged).difference(selected)
        for name in merged[key]["names"]
    )
    return selected_rows, {
        "status": "ambiguous" if ambiguous_conflict else "bound",
        "reason": binding_reason or "fonti incompatibili senza legame con l'evento corrente",
        "selected_sources": selected_names,
        "excluded_sources": excluded_names,
    }


_NON_PROVVEDIMENTO_RE = re.compile(r"(?i)notificat|relata|ricevut|\.eml\b|daticert|postacert")


def _notification_orders_outside_operative_sources(
    parsed: dict[str, Any],
    report: dict[str, Any],
    all_rows: list[dict[str, Any]],
    operative_rows: list[dict[str, Any]],
    *,
    already_found: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Ordine di notifica letto negli allegati professionali non scelti come fonte dell'evento.

    La selezione delle fonti serve a non fondere eventi diversi (udienza, sentenza); l'ordine al
    difensore di notificare ricorso e decreto (artt. 415, commi 4-5, 435 e 281-undecies c.p.c.)
    vale pero' in qualunque provvedimento allegato alla stessa PEC. Da qui si prende solo quel
    caso, mai sentenze o altri eventi, e mai dagli allegati marcati come atti storici.
    """

    operative_ids = {id(row) for row in operative_rows}
    extra = [
        row
        for row in all_rows
        if id(row) not in operative_ids
        and _attachment_text(row)
        and _attachment_role(row) not in _HISTORICAL_SOURCE_ROLES
        # Atto gia' notificato, relata o ricevuta allegati al deposito: non sono ordini del giudice.
        and not _NON_PROVVEDIMENTO_RE.search(_attachment_name(row))
    ]
    if not extra:
        return []
    # Stesso nome fonte che il rulepack assegna all'allegato (detect_notification_candidates).
    extra_names = {
        _clean(row.get("filename") or row.get("name") or row.get("nome_file") or f"allegato-{index + 1}", 260)
        for index, row in enumerate(extra)
    }
    seen = {(str(item.get("rule_id")), str(item.get("source_file"))) for item in already_found}
    found: list[dict[str, Any]] = []
    for item in detect_notification_candidates(parsed, report, attachments=extra):
        key = (str(item.get("rule_id")), str(item.get("source_file")))
        if item.get("notification_case") != "explicit_order" or item.get("source_file") not in extra_names or key in seen:
            continue
        seen.add(key)
        found.append(item)
    return found


def _notification_recipient_policies(parsed, report, attachments, notifications, reference_date):
    """Qualifica gli obblighi con le regole native, sul testo acquisito della stessa fonte."""
    from pct.legal_notification_rulepack import _text_sources
    from pct.notifiche_obblighi.catalogo import OBBLIGHI
    from pct.provvedimenti import esamina_provvedimento

    orders = [item for item in notifications if item.get("creates_notification_candidate")
              and item.get("notification_case") == "explicit_order"]
    if not orders:
        return
    try:
        reference = datetime.fromisoformat(_message_date(reference_date)).date()
    except ValueError:
        return
    sources: dict[tuple[str, str], set[str]] = {}
    for source in _text_sources(parsed, report, attachments):
        sources.setdefault((source["source_file"], source["source_type"]), set()).add(source["text"])
    resolved: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for candidate in orders:
        key = (str(candidate.get("source_file") or ""), str(candidate.get("source_locator") or ""))
        if key not in resolved:
            resolved[key] = []
            texts = sources.get(key, set())
            if len(texts) != 1:
                continue  # Omonimia della fonte: nessuna policy presa da un altro allegato.
            outcome = esamina_provvedimento(next(iter(texts)), oggi=reference, comunicata_il=reference)
            if outcome:
                resolved[key] = [
                    {"code": item.codice, "rule_id": item.regola_id,
                     "source_file": key[0], "source_locator": key[1]}
                    for item in outcome.voci if item.codice in OBBLIGHI
                ]
        candidate["recipient_policies"] = resolved[key]


def _evidence(source: str, text: str, *, confidence: float = 0.75) -> dict[str, Any]:
    return {"source": _clean(source, 160), "text": _clean(text, 260), "confidence": confidence}


def _amount(match: re.Match[str] | None) -> float | None:
    if not match:
        return None
    groups = match.groupdict()
    raw = groups.get("amount") or groups.get("amount_s")
    if raw is None and match.re.groups:
        raw = match.group(1)
    return parse_importo(raw)


def _extract_links(text: str, remote_report: dict[str, Any]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    links: list[dict[str, Any]] = []
    for item in _list(remote_report.get("links")):
        if not isinstance(item, dict):
            continue
        url = _clean(item.get("url"), 1200)
        if _is_technical_schema_url(url):
            continue
        if url and url not in seen:
            seen.add(url)
            links.append(
                {
                    "url": url,
                    "source": _clean(item.get("source") or "remote_hearing_profile", 180),
                    "verified": bool(item.get("exact_match") or item.get("exact") or remote_report.get("verified")),
                    "platform": _platform_from_url(url),
                }
            )
    for pattern, source in ((_TEAMS_RE, "testo/href Teams"), (_URL_RE, "testo/href")):
        for match in pattern.finditer(text or ""):
            url = match.group(0).rstrip(").,;")
            if _is_technical_schema_url(url):
                continue
            if url and url not in seen:
                seen.add(url)
                links.append({"url": url, "source": source, "verified": _is_trusted_hearing_url(url), "platform": _platform_from_url(url)})
    return links


def _platform_from_url(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if _host_matches(host, "teams.microsoft.com"):
        return "Microsoft Teams"
    if _host_matches(host, "zoom.us"):
        return "Zoom"
    if _host_matches(host, "meet.google.com"):
        return "Google Meet"
    return "altra" if host else ""


def _host_matches(host: str, domain: str) -> bool:
    host = host.rstrip(".").lower()
    domain = domain.rstrip(".").lower()
    return host == domain or host.endswith(f".{domain}")


def _is_technical_schema_url(url: str) -> bool:
    parsed = urlsplit(str(url or ""))
    host = (parsed.hostname or "").lower()
    path = f"{parsed.path or ''}?{parsed.query or ''}".lower()
    return bool(
        path.endswith((".dtd", ".xsd"))
        or "/schemi/" in path
        or any(_host_matches(host, item) for item in _TECHNICAL_URL_HOSTS)
        or any(marker in path for marker in _TECHNICAL_URL_MARKERS)
        or (host.endswith(".processotelematico.giustizia.it") and path.endswith((".dtd", ".xsd")))
    )


def _is_trusted_hearing_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return _host_matches(host, "teams.microsoft.com") or _host_matches(host, "zoom.us") or _host_matches(host, "meet.google.com")


def _is_judgment_decision_text(text: str) -> bool:
    return _is_decisive_judgment_text(text)


def _hearing_mode(text: str, remote_report: dict[str, Any], links: list[dict[str, Any]]) -> str:
    lower = _norm(text)
    explicit = _clean(remote_report.get("mode_unified") or remote_report.get("mode"))
    if explicit in {"presenza", "remoto", "mista", "note_scritte", "incerta"}:
        return explicit
    if any(token in lower for token in ("127-ter", "127 ter", "trattazione scritta", "note scritte")):
        # Le premesse che richiamano l'art. 127-ter non dispongono le note (pct/provvedimenti/termine_scritto).
        from pct.provvedimenti.termine_scritto import dispone_note_scritte

        if dispone_note_scritte(text):
            return "note_scritte"
    if any(token in lower for token in ("udienza mista", "aula mvc", "parte in presenza e parte da remoto")):
        return "mista"
    if links or any(token in lower for token in ("da remoto", "collegamento audiovisivo", "videoconferenza", "teams", "id riunione", "meeting id")):
        return "remoto"
    if any(token in lower for token in ("in presenza", "aula", "piano", "presso il tribunale", "comparizione personale")):
        return "presenza"
    return "incerta" if "udienza" in lower else ""


def _extract_time(text: str, remote_report: dict[str, Any], profile: dict[str, Any]) -> str | None:
    for value in _list(remote_report.get("times")):
        match = re.search(r"\b([01]?\d|2[0-3])[:.][0-5]\d\b", str(value or ""))
        if match:
            return match.group(0).replace(".", ":")
    for value in (profile.get("udienza_data_ora"), text):
        match = re.search(r"\b(?:ore\s*)?([01]?\d|2[0-3])[:.][0-5]\d\b", str(value or ""), re.I)
        if match:
            return match.group(0).lower().replace("ore", "").strip().replace(".", ":")
    return None


def _extract_hearing_date(parsed: dict[str, Any], profile: dict[str, Any]) -> str | None:
    raw = _clean(profile.get("udienza_data_ora"), 120)
    iso = _message_date(raw)
    if re.match(r"\d{4}-\d{2}-\d{2}", iso):
        return iso[:10]
    for item in _list(parsed.get("procedural_dates")):
        if not isinstance(item, dict):
            continue
        kind = _norm(item.get("deadline_kind") or item.get("kind") or item.get("label"))
        if "udienza" in kind:
            value = _message_date(item.get("date"))
            if re.match(r"\d{4}-\d{2}-\d{2}", value):
                return value[:10]
    return None


#: eventi della pipeline PEC che sono solo ricevute (della PEC o del deposito telematico)
_RECEIPT_EVENT_TYPES = frozenset({
    "pct_deposito", "ricevuta_pec", "ricevuta_accettazione", "ricevuta_consegna", "esito_controlli",
    "accettazione_deposito",
})
#: tipi di ricevuta del daticert.xml (art. 6 D.P.R. 68/2005; D.M. 2/11/2005, regole tecniche PEC)
_RECEIPT_DATICERT_TYPES = frozenset({
    "accettazione", "avvenuta_consegna", "mancata_consegna", "non_accettazione", "presa_in_carico",
    "errore_consegna", "preavviso_errore_consegna", "rilevazione_virus",
})
_RECEIPT_SUBJECT = re.compile(
    r"^\s*(?:posta\s+certificata\s*:\s*)?(?:accettazione|avvenuta\s+consegna|consegna|mancata\s+consegna|"
    r"non\s+accettazione|presa\s+in\s+carico|ricevuta\b|esito\s+controlli|errore\s+di\s+consegna)",
    re.I,
)


def _is_receipt_message(parsed: dict[str, Any], report: dict[str, Any]) -> bool:
    """La PEC è una ricevuta: tipo di evento, tipo del daticert.xml o oggetto standard della ricevuta."""
    if _clean(report.get("event_type"), 80) in _RECEIPT_EVENT_TYPES:
        return True
    if ricevuta_pec_strutturata(_dict(parsed.get("pec_receipt"))):
        return True
    return bool(_RECEIPT_SUBJECT.search(_clean(_dict(parsed.get("headers")).get("subject"), 300)))


def ricevuta_pec_strutturata(pec_receipt: dict[str, Any]) -> bool:
    """La natura della ricevuta risulta dai metadati daticert già letti."""
    return _clean(pec_receipt.get("type"), 80).lower().replace("-", "_") in _RECEIPT_DATICERT_TYPES


def _build_hearings(
    parsed: dict[str, Any],
    report: dict[str, Any],
    text: str,
    *,
    judgment_decision: bool | None = None,
) -> list[dict[str, Any]]:
    if judgment_decision if judgment_decision is not None else _is_judgment_decision_text(text):
        return []
    if _is_receipt_message(parsed, report):
        # Ricevute di accettazione/consegna PEC e del deposito telematico (art. 6 D.P.R. 68/2005; artt. 13-14
        # D.M. 44/2011): attestano la trasmissione, non fissano udienze. Le parole dell'oggetto (es. «Note in
        # sostituzione udienza 23.11.2026.pdf») sono il nome dell'atto depositato, non un provvedimento.
        return []
    remote = _dict(report.get("remote_hearing")) or _dict(_dict(report.get("procedural_profile")).get("remote_hearing"))
    if not remote and isinstance(_dict(report.get("deadline_proposal")).get("remote_hearing"), dict):
        remote = _dict(_dict(report.get("deadline_proposal")).get("remote_hearing"))
    profile = _dict(parsed.get("procedural_profile")) or _dict(report.get("procedural_profile"))
    all_links = _extract_links(text, remote)
    candidates: list[dict[str, Any]] = []

    def _candidate_links(context: str, candidate: dict[str, Any]) -> list[dict[str, Any]]:
        links = _extract_links(context, {})
        if len(links) <= 1:
            return links
        probes = [str(candidate.get("raw_date") or "").strip()]
        date_value = str(candidate.get("date") or "")[:10]
        match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", date_value)
        if match:
            year, month, day = match.groups()
            probes.extend((f"{day}/{month}/{year}", f"{day}.{month}.{year}", f"{day}-{month}-{year}"))
        pivot_positions = [
            context.casefold().find(probe.casefold())
            for probe in probes
            if probe and context.casefold().find(probe.casefold()) >= 0
        ]
        target_time = str(candidate.get("time") or "").replace(".", ":")
        timed_positions = [
            position
            for position in pivot_positions
            if target_time and target_time in context[position : position + 140].replace(".", ":")
        ]
        pivot = min(timed_positions or pivot_positions) if pivot_positions else 0
        ranked: list[tuple[tuple[int, int], dict[str, Any]]] = []
        for link in links:
            position = context.find(str(link.get("url") or ""))
            ranked.append(((0 if position >= pivot else 1, abs(position - pivot)), link))
        ranked.sort(key=lambda item: item[0])
        return [ranked[0][1]]

    def _candidate_rank(candidate: dict[str, Any]) -> tuple[int, int]:
        source = _norm(candidate.get("source"))
        source_rank = 0 if not source else 1 if source in {"corpo pec", "pec", "body"} else 2
        return source_rank, len(str(candidate.get("context") or ""))

    for item in _list(parsed.get("procedural_dates")):
        if not isinstance(item, dict):
            continue
        kind = _norm(item.get("deadline_kind") or item.get("kind") or item.get("label"))
        if not any(token in kind for token in ("udienza", "comparizione", "rinvio", "discussione", "camera di consiglio")):
            continue
        date_value = _message_date(item.get("date"))[:10]
        if not re.match(r"\d{4}-\d{2}-\d{2}", date_value):
            continue
        context = _clean(item.get("context"), 1200)
        time_value = _clean(item.get("time"), 10).replace(".", ":") or _extract_time(context, {}, {})
        source = _clean(item.get("source"), 180)
        candidate = {
            "date": date_value,
            "raw_date": _clean(item.get("raw_date"), 40),
            "time": time_value,
            "context": context,
            "source": source,
        }
        candidate_urls = {str(link.get("url") or "") for link in _candidate_links(context, candidate) if link.get("url")}
        duplicate_index: int | None = None
        for index, existing in enumerate(candidates):
            if existing.get("date") != date_value or (existing.get("time") or "") != (time_value or ""):
                continue
            existing_urls = {
                str(link.get("url") or "")
                for link in _candidate_links(str(existing.get("context") or ""), existing)
                if link.get("url")
            }
            if not existing_urls or not candidate_urls or existing_urls.intersection(candidate_urls):
                duplicate_index = index
                break
        if duplicate_index is None:
            candidates.append(candidate)
            continue
        existing = candidates[duplicate_index]
        preferred, secondary = (
            (candidate, existing)
            if _candidate_rank(candidate) > _candidate_rank(existing)
            else (existing, candidate)
        )
        merged_context = "\n".join(
            value
            for value in dict.fromkeys(
                (str(preferred.get("context") or "").strip(), str(secondary.get("context") or "").strip())
            )
            if value
        )
        candidates[duplicate_index] = {**preferred, "context": merged_context}
    if not candidates:
        candidates.append(
            {
                "date": _extract_hearing_date(parsed, profile),
                "time": _extract_time(text, remote, profile),
                "context": text,
                "source": "",
            }
        )
    candidates.sort(key=lambda item: (str(item.get("date") or ""), str(item.get("time") or ""), str(item.get("source") or "")))
    source_counts: dict[str, int] = {}
    for candidate in candidates:
        source_key = str(candidate.get("source") or "").casefold()
        source_counts[source_key] = source_counts.get(source_key, 0) + 1

    hearings: list[dict[str, Any]] = []
    for candidate in candidates:
        context = str(candidate.get("context") or "")
        source = str(candidate.get("source") or "")
        local_links = _candidate_links(context, candidate)
        source_links = [item for item in all_links if source and _norm(item.get("source")) == _norm(source)]
        if local_links:
            links = []
            for local_link in local_links:
                local_url = str(local_link.get("url") or "")
                authoritative_matches = [
                    item
                    for item in all_links
                    if str(item.get("url") or "") == local_url
                    or (
                        len(local_url) >= 32
                        and str(item.get("url") or "").startswith(local_url)
                    )
                ]
                authoritative = authoritative_matches[0] if len(authoritative_matches) == 1 else {}
                links.append({**local_link, **authoritative})
        elif source_links and source_counts.get(source.casefold(), 0) == 1:
            links = source_links
        elif len(candidates) == 1:
            links = all_links
        else:
            links = []
        mode = _hearing_mode(context or text, remote, links)
        if not mode:
            continue
        first_link = links[0] if links else {}
        local_text = context or text
        meeting_match = _MEETING_ID_RE.search(local_text)
        passcode_match = _PASSCODE_RE.search(local_text)
        aula_match = _AULA_RE.search(local_text)
        piano_match = _PIANO_RE.search(local_text)
        review = mode in {"remoto", "mista"} and not links
        date_value = candidate.get("date")
        hearings.append(
            {
                "date": date_value,
                "time": candidate.get("time") or (_extract_time(local_text, {}, {}) if len(candidates) > 1 else _extract_time(text, remote, profile)),
                "source": source or None,
                "mode": mode,
                "platform": first_link.get("platform") or ("Microsoft Teams" if "teams" in _norm(local_text) else None),
                "link": first_link.get("url") or None,
                "link_verified": bool(first_link.get("verified")),
                "meeting_id": _clean(meeting_match.group(1)) if meeting_match else None,
                "passcode": _clean(passcode_match.group(1)) if passcode_match else None,
                "aula": _clean(aula_match.group(1)).strip(".,;:") if aula_match else None,
                "piano": _clean(piano_match.group(1)).strip(".,;:") if piano_match else None,
                "indirizzo": _clean(profile.get("indirizzo") or profile.get("ufficio"), 180) or None,
                "judge": _clean(profile.get("giudice"), 120) or None,
                "agenda_action": "create" if date_value else "verify",
                "web_push_safe_title": "P0 - Udienza da remoto senza link trovato" if review else "Udienza da presidiare",
                "human_review_required": review or not date_value,
                "evidence": [
                    _evidence(
                        first_link.get("source") or source or "PEC",
                        first_link.get("url") or mode,
                        confidence=0.85 if links else 0.65,
                    )
                ],
            }
        )
    return hearings


def _deadline_from_legal_proposal(proposal: dict[str, Any]) -> dict[str, Any] | None:
    if not proposal:
        return None
    ok = bool(proposal.get("ok"))
    return {
        "deadline_type": _clean(proposal.get("azione") or proposal.get("template_code") or "termine_da_verificare", 180),
        "norma": _clean(proposal.get("norma"), 120),
        "duration_value": proposal.get("durata"),
        "duration_unit": "giorni" if str(proposal.get("unita") or "").startswith("day") else _clean(proposal.get("unita"), 30) or "giorni",
        "dies_a_quo_type": _clean(proposal.get("dies_a_quo_type"), 40) or "incerto",
        "dies_a_quo_date": proposal.get("dies_a_quo_date"),
        "direction": "backward" if proposal.get("direzione") == "backward" else "forward",
        "peremptory": True if proposal.get("tipo") == "perentorio" else None,
        "suggested_priority": "P0" if proposal.get("tipo") == "perentorio" else "P1",
        "create_in_scadenziario": ok,
        "requires_deterministic_calculation": True,
        "human_review_required": True,
        "evidence": [_evidence("legal_deadline_proposal", proposal.get("explanation") or proposal.get("reason") or proposal.get("azione") or "", confidence=float(proposal.get("confidence") or 0.75))],
    }


def _build_deadlines(
    parsed: dict[str, Any],
    report: dict[str, Any],
    text: str,
    *,
    dies_a_quo_date: str,
    judgment_decision: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if _is_receipt_message(parsed, report):
        return [], None
    proposal_container = _dict(report.get("deadline_proposal"))
    legal = proposal_container.get("legal_deadline_proposal")
    if not isinstance(legal, dict):
        event_type = _clean(_dict(parsed.get("legal_workflow")).get("event_type"))
        legal = propose_legal_deadline(text, dies_a_quo_date=dies_a_quo_date or _field_value(parsed, "data_consegna", "data_invio"), event_type=event_type)
    deadlines: list[dict[str, Any]] = []
    judgment_decision = (
        _is_judgment_decision_text(text)
        if judgment_decision is None
        else judgment_decision
    )
    if isinstance(legal, dict):
        item = _deadline_from_legal_proposal(legal)
        template_code = _clean(legal.get("template_code") or "", 160)
        deadline_label = _norm(item.get("deadline_type") if item else "")
        is_stale_127ter = judgment_decision and (
            "127-ter" in template_code
            or "127_ter" in template_code.lower()
            or "127 ter" in template_code.lower()
            or "127-ter" in deadline_label
            or "127_ter" in deadline_label
            or "trattazione scritta" in deadline_label
            or ("opposizione" in deadline_label and "127" in deadline_label)
        )
        if item and not is_stale_127ter:
            deadlines.append(item)
    lower = _norm(text)
    if any(token in lower for token in ("127-bis", "127 bis", "collegamento audiovisivo")):
        deadlines.append(
            {
                "deadline_type": "Richiesta udienza in presenza ex art. 127-bis c.p.c.",
                "norma": "Art. 127-bis c.p.c.",
                "duration_value": 5,
                "duration_unit": "giorni",
                "dies_a_quo_type": "comunicazione",
                "dies_a_quo_date": _message_date(dies_a_quo_date) or None,
                "direction": "forward",
                "peremptory": None,
                "suggested_priority": "P1",
                "create_in_scadenziario": True,
                "requires_deterministic_calculation": True,
                "human_review_required": True,
                "evidence": [_evidence("testo PEC", "Udienza audiovisiva/127-bis rilevata", confidence=0.75)],
            }
        )
    if judgment_decision or "deposito sentenza" in lower or "pubblicazione sentenza" in lower:
        deadlines.append(
            {
                "deadline_type": "Esame sentenza e valutazione notifica senza termine breve automatico",
                "norma": "Art. 133 c.p.c. / art. 325 c.p.c.",
                "duration_value": None,
                "duration_unit": "giorni",
                "dies_a_quo_type": "notificazione",
                "dies_a_quo_date": None,
                "direction": "forward",
                "peremptory": None,
                "suggested_priority": "P1",
                "create_in_scadenziario": False,
                "requires_deterministic_calculation": True,
                "human_review_required": True,
                "evidence": [_evidence("regola art. 133 c.p.c.", "La sola comunicazione di cancelleria o deposito sentenza non fa decorrere il termine breve.", confidence=0.95)],
            }
        )
    return deadlines, legal if isinstance(legal, dict) else None


def _extract_payments(text: str) -> list[dict[str, Any]]:
    lower = _norm(text)
    payments: list[dict[str, Any]] = []
    if _GRATUITO_PATROCINIO_RE.search(lower):
        payments.append(
            {
                "payment_event_type": "gratuito_patrocinio",
                "beneficiary": "avvocato",
                "payer": "Erario",
                "lawyer_direct_credit": True,
                "amounts": {"compensi": None, "esborsi": None, "spese_generali_15": None, "cpa": None, "iva": None, "totale_testuale": _amount(_LIQUIDA_RE.search(text)), "totale_stimato": None},
                "workflow_action": "Aprire workflow liquidazione spese di giustizia LSG/SIAMM.",
                "human_review_required": True,
                "evidence": [_evidence("testo PEC/provvedimento", "Patrocinio a spese dello Stato o decreto di pagamento rilevato.", confidence=0.85)],
            }
        )
    partial_compensation = bool(_SPESE_COMPENSATE_PARZIALE_RE.search(text or ""))
    liquidation_present = bool(_LIQUIDA_RE.search(text or ""))
    if _SPESE_COMPENSATE_RE.search(text or "") and not (partial_compensation and liquidation_present):
        payments.append(
            {
                "payment_event_type": "nessuno",
                "beneficiary": "incerto",
                "payer": None,
                "lawyer_direct_credit": False,
                "amounts": {"compensi": None, "esborsi": None, "spese_generali_15": None, "cpa": None, "iva": None, "totale_testuale": None, "totale_stimato": None},
                "workflow_action": "Non aprire incasso automatico: spese compensate o ridotte.",
                "human_review_required": True,
                "evidence": [_evidence("testo sentenza", "Spese compensate rilevate.", confidence=0.85)],
            }
        )
        return payments
    has_spese = re.search(r"(?i)\b(condanna.*spese|liquid[ao].*spese|compensi|esborsi|spese\s+generali|iva|cpa|accessori)\b", text or "")
    if has_spese:
        direct = bool(re.search(r"(?i)\b(distrae|distrazione|antistatario|procuratore\s+antistatario|in\s+favore\s+dell['’]?\s*avv)\b", text or ""))
        from pct.spese_liquidate_lettura import estrai_spese_liquidate
        total, shared_liquidation_quote = estrai_spese_liquidate(text)
        esborsi = _amount(_ESBORSI_RE.search(text))
        compensi = round(total - esborsi, 2) if total is not None and esborsi is not None and total >= esborsi else total
        payments.append(
            {
                "payment_event_type": "spese_distratte_avvocato" if direct else "spese_parte",
                "beneficiary": "avvocato" if direct else "parte",
                "payer": None,
                "lawyer_direct_credit": direct,
                "amounts": {
                    "compensi": compensi,
                    "esborsi": esborsi,
                    "spese_generali_15": None,
                    "cpa": None,
                    "iva": None,
                    "totale_testuale": total,
                    "totale_stimato": total,
                },
                "workflow_action": "Aprire pratica incasso avvocato." if direct else "Registrare credito spese della parte; non assumere pagamento diretto avvocato.",
                "human_review_required": True,
                "evidence": [_evidence("testo sentenza", shared_liquidation_quote or has_spese.group(0), confidence=0.8)],
            }
        )
    cu = _amount(_CU_RE.search(text))
    if cu is not None:
        payments.append(
            {
                "payment_event_type": "contributo_unificato",
                "beneficiary": "parte",
                "payer": None,
                "lawyer_direct_credit": False,
                "amounts": {"compensi": None, "esborsi": None, "spese_generali_15": None, "cpa": None, "iva": None, "totale_testuale": cu, "totale_stimato": cu},
                "workflow_action": "Registrare contributo unificato/spesa documentata solo se confermata da documento CU o dispositivo.",
                "human_review_required": True,
                "evidence": [_evidence("testo sentenza/CU", "Contributo unificato rilevato.", confidence=0.75)],
            }
        )
    return payments


def _pct_receipts(parsed: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    receipt = _dict(parsed.get("pct_deposit_receipt"))
    lifecycle = _dict(report.get("deposit_lifecycle"))
    current = _dict(lifecycle.get("current_stage"))
    stage = _clean(current.get("id") or receipt.get("receipt_stage") or receipt.get("stage"))
    ignored_stages = {"deposito_da_ricondurre", "not_applicable", "non_applicabile"}
    meaningful_receipt = bool(receipt) and (not stage or stage not in ignored_stages)
    meaningful_lifecycle = bool(stage) and stage not in ignored_stages
    if not (meaningful_receipt or meaningful_lifecycle):
        return {
            "is_pct_receipt": False,
            "receipt_stage": None,
            "deposit_chain_status": "not_applicable",
            "can_close_deposit_workflow": False,
            "blocking_errors": [],
            "evidence": [],
        }
    blocking = []
    text = " ".join(
        str(value or "")
        for value in (
            stage,
            receipt.get("receipt_stage"),
            receipt.get("stage"),
            receipt.get("status"),
            current.get("label"),
            current.get("status"),
            current.get("outcome"),
        )
    ).lower()
    if any(token in text for token in ("rifiuto", "notifica eccezione", "errore fatale", "mancata consegna")):
        blocking.append("Esito PCT/PEC critico da verificare subito.")
    complete = stage == "accettazione_deposito" and not blocking
    return {
        "is_pct_receipt": True,
        "receipt_stage": stage or None,
        "deposit_chain_status": "complete" if complete else "error" if blocking else "incomplete" if receipt or lifecycle else "not_applicable",
        "can_close_deposit_workflow": complete,
        "blocking_errors": blocking,
        "evidence": [_evidence("pct_deposit_receipt", current.get("label") or stage or "catena PCT non applicabile", confidence=0.8)],
    }


def _evento_ministeriale(profile: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Riconosce le formule dell'evento nel tracciato XML della cancelleria."""
    ministeriale = _dict(profile.get("comunicazione_ministeriale"))
    if profile.get("fonte_certa") != "giustizia" or not ministeriale.get("numero_ruolo") or not ministeriale.get("codice_ufficio"):
        return "", "", {}
    oggetto = _norm(ministeriale.get("oggetto"))
    testo = _clean(ministeriale.get("contenuto"), 6000)
    if oggetto in {"iscrizione ruolo generale", "iscrizione a ruolo generale"}:
        return "iscrizione_a_ruolo", testo, {}
    if re.fullmatch(r"revoca udienza e fissazione termine per note in sost(?:ituzione|\.) udienza", oggetto):
        return "fissazione_note", testo, {}
    if oggetto == "fissazione udienza di discussione":
        fissazione = re.search(
            r"\bfissata udienza di discussione\s+il\s+(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\s+"
            r"(?:alle\s+ore\s+|ore\s+)?((?:[01]?\d|2[0-3])[:.][0-5]\d)\s+in presenza\b",
            testo, flags=re.IGNORECASE,
        )
        date_lette = date_vere(fissazione[1]) if fissazione else []
        if fissazione and date_lette:
            giorno = date_lette[0][0].isoformat()
            ora, minuti = fissazione[2].replace(".", ":").split(":")
            return "udienza_in_presenza", testo, {
                "date": giorno, "time": f"{int(ora):02d}:{minuti}", "mode": "presenza",
                "source": "Comunicazione.xml", "judge": _clean(profile.get("giudice"), 120),
                "agenda_action": "create", "human_review_required": False,
                "evidence": [_evidence("Comunicazione.xml", fissazione[0], confidence=1.0)],
            }
    return "", "", {}


def _classify(
    parsed: dict[str, Any],
    text: str,
    attachment_names: list[str],
    *,
    judgment_decision: bool | None = None,
) -> dict[str, Any]:
    workflow = _dict(parsed.get("legal_workflow"))
    if not workflow:
        headers = _dict(parsed.get("headers"))
        workflow = classifica_pec_legale(
            subject=str(headers.get("subject") or ""),
            body=text,
            sender=str(headers.get("from") or ""),
            attachments=[{"filename": name} for name in attachment_names],
            message_id=str(headers.get("message_id") or ""),
        )
    family = _clean(workflow.get("family"))
    event = _clean(workflow.get("event_type"))
    events = [event] if event else []
    lower = _norm(text)
    additional = [
        ("deposito_sentenza", ("deposito sentenza", "pubblicazione sentenza")),
        ("sentenza_con_distrazione_spese", ("distrae", "antistatario", "procuratore antistatario")),
        ("sentenza_con_spese_compensate", ("compensa le spese", "spese compensate", "compensate tra le parti le spese", "compensa integralmente", "compensa interamente")),
        ("udienza_sostituita_da_note_scritte", ("127-ter", "trattazione scritta", "note scritte")),
        ("decreto_171_bis", ("171-bis", "171 bis")),
        ("memorie_171_ter", ("171-ter", "171 ter")),
        ("nomina_ctu", ("nomina ctu", "consulente tecnico d'ufficio")),
        ("rifiuto_deposito", ("rifiuto deposito", "deposito rifiutato")),
    ]
    for code, keywords in additional:
        if any(keyword in lower for keyword in keywords) and code not in events:
            events.append(code)
    if "udienza_sostituita_da_note_scritte" in events and event != "udienza_sostituita_da_note_scritte":
        # Il richiamo all'art. 127-ter nelle premesse non sostituisce l'udienza (pct/provvedimenti/termine_scritto).
        from pct.provvedimenti.termine_scritto import dispone_note_scritte

        if not dispone_note_scritte(text):
            events.remove("udienza_sostituita_da_note_scritte")
    primary_event = event or (events[0] if events else "evento_ambiguo_revisione")
    judgment_decision = (
        _is_judgment_decision_text(text)
        if judgment_decision is None
        else judgment_decision
    )
    if judgment_decision:
        events = [item for item in events if item != "udienza_sostituita_da_note_scritte"]
        if "deposito_sentenza" not in events:
            events.append("deposito_sentenza")
        if (
            any(marker in lower for marker in ("art. 429", "art 429", "artt. 429", "artt 429", "429 cpc", "429 c.p.c"))
            and "sentenza_rito_lavoro_art_429" not in events
        ):
            events.append("sentenza_rito_lavoro_art_429")
        if _DECISIVE_JUDGMENT_EVENT not in events:
            events.insert(0, _DECISIVE_JUDGMENT_EVENT)
        if primary_event in _HEARING_PRIMARY_EVENTS or primary_event in {
            "comunicazione_generica",
            "comunicazione_cancelleria",
            "evento_ambiguo_revisione",
            "pec_non_riconosciuta",
            "sentenza_a_verbale",
        }:
            primary_event = _DECISIVE_JUDGMENT_EVENT
    confidence = float(workflow.get("confidence") or (0.78 if event else 0.45))
    if judgment_decision:
        confidence = max(confidence, 0.86)
    return {
        "family": family or "pec_non_riconosciuta",
        "events": events,
        "primary_event": primary_event,
        "confidence": confidence,
        "human_review_required": bool(workflow.get("human_review_required", True)),
        "reason": _clean(workflow.get("azione_proposta") or workflow.get("event_label") or "Evento da presidiare", 360),
    }


def _priority(classification: dict[str, Any], deadlines: list[dict[str, Any]], hearings: list[dict[str, Any]], payments: list[dict[str, Any]], pct: dict[str, Any]) -> str:
    if pct.get("blocking_errors"):
        return "P0"
    if any(item.get("mode") in {"remoto", "mista"} and not item.get("link") for item in hearings):
        return "P0"
    if any(item.get("suggested_priority") == "P0" for item in deadlines):
        return "P0"
    if any(item.get("peremptory") for item in deadlines):
        return "P1"
    if payments:
        return "P1"
    if hearings or deadlines:
        return "P1"
    primary = str(classification.get("primary_event") or "")
    return "P0" if primary in {"rifiuto_deposito", "mancata_consegna_pec"} else "P2"


def _actions(classification: dict[str, Any], deadlines: list[dict[str, Any]], hearings: list[dict[str, Any]], payments: list[dict[str, Any]], pct: dict[str, Any]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for hearing in hearings:
        actions.append(
            {
                "action_type": "agenda",
                "title": "Udienza da registrare in agenda" if hearing.get("agenda_action") == "create" else "Udienza da verificare",
                "description": "Riportare data, ora, modalità e link/aula nel fascicolo e in agenda.",
                "priority": "P0" if hearing.get("mode") in {"remoto", "mista"} and not hearing.get("link") else "P1",
                "due_hint": hearing.get("date"),
                "requires_lawyer_confirmation": True,
            }
        )
        if hearing.get("mode") in {"remoto", "mista"} and not hearing.get("link"):
            actions.append(
                {
                    "action_type": "notifica_web_push",
                    "title": "Udienza da remoto senza link trovato",
                    "description": "Avvisare subito senza dati sensibili nella push.",
                    "priority": "P0",
                    "due_hint": hearing.get("date"),
                    "requires_lawyer_confirmation": False,
                }
            )
    for deadline in deadlines:
        actions.append(
            {
                "action_type": "scadenziario",
                "title": deadline.get("deadline_type") or "Termine da verificare",
                "description": "Il motore deterministico deve calcolare o confermare il termine prima della registrazione conclusiva.",
                "priority": deadline.get("suggested_priority") or "P1",
                "due_hint": deadline.get("dies_a_quo_date"),
                "requires_lawyer_confirmation": True,
            }
        )
    for payment in payments:
        if payment.get("payment_event_type") != "nessuno":
            actions.append(
                {
                    "action_type": "incasso",
                    "title": _clean(payment.get("action_title"), 120) or "Pagamento/liquidazione da presidiare",
                    "description": payment.get("workflow_action") or "Verificare beneficiario, importi e documento fonte.",
                    "priority": "P1",
                    "due_hint": None,
                    "requires_lawyer_confirmation": True,
                }
            )
    if pct.get("is_pct_receipt") and not pct.get("can_close_deposit_workflow"):
        actions.append(
            {
                "action_type": "task_avvocato",
                "title": "Catena deposito PCT da completare",
                "description": "Non chiudere il deposito finché accettazione, consegna, controlli automatici e accettazione cancelleria non sono coerenti.",
                "priority": "P0" if pct.get("blocking_errors") else "P1",
                "due_hint": None,
                "requires_lawyer_confirmation": True,
            }
        )
    if str(classification.get("primary_event") or "") == _DECISIVE_JUDGMENT_EVENT:
        actions.append(
            {
                "action_type": "task_avvocato",
                "title": "Esamina sentenza e prepara presidio notifica",
                "description": "La sentenza va distinta dalla trattazione scritta: verificare destinatari, relata, RAC/RdAC e deposito prova prima di segnare la notifica come eseguita.",
                "priority": "P1",
                "due_hint": None,
                "requires_lawyer_confirmation": True,
            }
        )
    actions.append(
        {
            "action_type": "lex_ingest",
            "title": "Memoria Lex strutturata",
            "description": "Alimentare Lex con evento, evidenze e limiti di inferenza.",
            "priority": _priority(classification, deadlines, hearings, payments, pct),
            "due_hint": None,
            "requires_lawyer_confirmation": False,
        }
    )
    return actions


def _safe_title(priority: str, classification: dict[str, Any], hearings: list[dict[str, Any]], deadlines: list[dict[str, Any]], payments: list[dict[str, Any]]) -> str:
    if any(item.get("mode") in {"remoto", "mista"} and not item.get("link") for item in hearings):
        return "P0 - Udienza da remoto senza link trovato"
    if any(item.get("peremptory") for item in deadlines):
        return "Termine perentorio rilevato in PEC"
    if payments:
        return f"{priority} - Provvedimento con importi da verificare"
    primary = _clean(classification.get("primary_event") or "evento legale", 60).replace("_", " ")
    return f"{priority} - {primary.capitalize()}"


def _notifica_l53_ricevuta(headers: dict[str, Any], casella: dict[str, Any] | None) -> bool:
    from pct.notifiche_ricevute import direzione_notifica, oggetto_di_notifica_l53

    if not casella or not oggetto_di_notifica_l53(_clean(headers.get("subject"))):
        return False
    return direzione_notifica(
        casella=_clean(casella.get("account_email")), mittente=_clean(headers.get("from")),
        cartella=_clean(casella.get("folder")),
    ) == "ricevuta"


def _termini_notifica_ricevuta(text: str, consegna_iso: str, nomi_allegati: Iterable[str]) -> list[dict[str, Any]]:
    from pct.notifiche_ricevute import termini_da_notifica_ricevuta

    try:
        consegna = datetime.fromisoformat(str(consegna_iso or "").replace("Z", "+00:00"))
    except ValueError:
        return []
    return termini_da_notifica_ricevuta(text, consegna=consegna, nomi_allegati=nomi_allegati)


def _come_notifica_ricevuta(item: dict[str, Any]) -> dict[str, Any]:
    """La notifica L. 53 ricevuta non attende RAC e RdAC: è l'atto notificato al cliente."""
    if item.get("notification_case") != "l53_sent":
        return item
    return {
        **item,
        "event_type": "notification_l53_received",
        "notification_case": "l53_received",
        "creates_notification_candidate": False,
        "reason": "PEC di notificazione L. 53/1994 ricevuta da un altro difensore: è l'atto notificato al cliente.",
        "proposed_action": "Verificare la notifica e confermare il termine proposto per la difesa del cliente.",
    }


def build_legal_event_understanding(
    parsed: dict[str, Any],
    report: dict[str, Any] | None = None,
    *,
    dies_a_quo_date: str = "",
    attachments: Iterable[dict[str, Any]] | None = None,
    rulepack: dict[str, Any] | None = None,
    casella: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Produce il JSON V2 unico per PEC, Lex, audit, agenda e scadenziario.

    ``casella`` (indirizzo e cartella della casella che ha ricevuto il messaggio) distingue la notifica
    L. 53/1994 inviata dallo studio da quella ricevuta dalla controparte, che apre i termini del cliente.

    La funzione non invia PEC, non deposita atti e non calcola termini conclusivi:
    estrae fatti, proposte e rischi con evidenze e revisione umana obbligatoria nei
    casi critici.
    """

    parsed = _dict(parsed)
    report = _dict(report)
    attachments = list(attachments or [])
    rules = rulepack or load_rulepack()
    headers = _dict(parsed.get("headers"))
    attachment_names, text_sources, ocr_confidence = _attachment_sources(parsed, attachments)
    body_text = _body_text(parsed, report)
    all_attachment_rows = [
        item
        for item in [*_list(parsed.get("attachments")), *attachments]
        if isinstance(item, dict)
    ]
    operative_attachments, source_binding = _select_operative_attachments(
        parsed,
        body_text,
        all_attachment_rows,
    )
    operative_texts = [
        text_value
        for item in operative_attachments
        for text_value in [_attachment_text(item)]
        if text_value
    ]
    profile = _dict(parsed.get("procedural_profile"))
    evento_xml, contenuto_xml, udienza_xml = ("", "", {})
    if not _is_receipt_message(parsed, report):
        evento_xml, contenuto_xml, udienza_xml = _evento_ministeriale(profile)
    if evento_xml:
        # L'evento della busta è identificato dal tracciato dell'ufficio.
        # Le formule negli atti allegati non cambiano l'evento comunicato.
        body_text, operative_texts = contenuto_xml, []
    text = "\n".join(dict.fromkeys([body_text, *operative_texts])).strip()
    source_judgment_decision = not evento_xml and any(
        _is_judgment_decision_text(source_text)
        for source_text in [body_text, *operative_texts]
        if source_text
    )
    operative_attachment_names = [
        name
        for item in operative_attachments
        for name in [_attachment_name(item)]
        if name
    ]
    classification = _classify(
        parsed,
        text,
        list(dict.fromkeys(operative_attachment_names or attachment_names)),
        judgment_decision=source_judgment_decision,
    )
    richiesta = ""
    if evento_xml:
        classification.update(primary_event=evento_xml, events=[evento_xml], confidence=1.0,
                              human_review_required=False, authoritative_event_source="Comunicazione.xml",
                              reason=_clean(_dict(profile.get("comunicazione_ministeriale")).get("oggetto")))
        if richiesta := richiesta_autocertificazione_esenzione(contenuto_xml):
            classification["events"].append("richiesta_autocertificazione_contributo_unificato")
            classification["reason"] += f" · {richiesta}."
    registri = _list(_dict(parsed.get("legal_workflow")).get("registri")) or estrai_registri(text)
    first_registry = registri[0] if registri and isinstance(registri[0], dict) else {}
    if not dies_a_quo_date:
        dies_a_quo_date = str(_field_value(parsed, "data_consegna", "data_invio") or headers.get("date") or "")
    hearings = ([udienza_xml] if udienza_xml else []) if evento_xml else _build_hearings(
        parsed,
        report,
        text,
        judgment_decision=source_judgment_decision,
    )
    deadlines, legacy_deadline = _build_deadlines(
        parsed,
        report,
        text,
        dies_a_quo_date=dies_a_quo_date,
        judgment_decision=source_judgment_decision,
    )
    payments = _extract_payments(text)
    # Classificazione contributo unificato (D.P.R. 115/2002): riusa gli
    # estrattori deterministici della vista economica dei fascicoli, così
    # ricevute PagoPA, autocertificazioni di esenzione e richieste di
    # versamento producono lo stesso esito su presidio PEC e fascicolo.
    contributo_unificato = classifica_contributo_unificato_pec(
        body_text,
        # Una richiesta dell'ufficio attende la dichiarazione trasmessa in
        # risposta. Il ricorso con la clausola di esenzione resta allegato.
        attachments=() if richiesta else operative_attachments,
    )
    integra_contributo_unificato(classification, payments, contributo_unificato)
    pct = _pct_receipts(parsed, report)
    notification_parsed = dict(parsed)
    notification_parsed["attachments"] = []
    notifications = detect_notification_candidates(
        notification_parsed,
        report,
        attachments=operative_attachments,
    )
    notifications.extend(
        _notification_orders_outside_operative_sources(
            notification_parsed,
            report,
            all_attachment_rows,
            operative_attachments,
            already_found=notifications,
        )
    )
    _notification_recipient_policies(notification_parsed, report, all_attachment_rows,
                                     notifications, dies_a_quo_date)
    if not _is_receipt_message(parsed, report) and _notifica_l53_ricevuta(headers, casella or _dict(parsed.get("casella"))):
        deadlines.extend(_termini_notifica_ricevuta(text, dies_a_quo_date, attachment_names))
        notifications = [_come_notifica_ricevuta(item) for item in notifications]
    priority = _priority(classification, deadlines, hearings, payments, pct)
    notification_priorities = {str(item.get("priority") or "P3") for item in notifications}
    if "P0" in notification_priorities:
        priority = "P0"
    elif "P1" in notification_priorities and priority not in {"P0", "P1"}:
        priority = "P1"
    actions = _actions(classification, deadlines, hearings, payments, pct)
    actions.extend(
        {
            "action_type": "notifica_legale",
            "title": _clean(item.get("proposed_action"), 160) or "Notifica legale da presidiare",
            "description": _clean(item.get("reason"), 360),
            "priority": item.get("priority") or "P1",
            "due_hint": None,
            "requires_lawyer_confirmation": bool(item.get("human_review_required", True)),
            "source_rule_id": item.get("rule_id"),
        }
        for item in notifications
        if item.get("creates_notification_candidate")
    )
    human_review = bool(
        classification.get("human_review_required")
        or any(item.get("human_review_required") for item in hearings)
        or any(item.get("human_review_required") for item in deadlines)
        or any(item.get("human_review_required") for item in payments)
        or any(item.get("human_review_required") for item in notifications)
        or pct.get("blocking_errors")
        or priority in {"P0", "P1"}
    )
    source_hashes = [str(item.get("sha256") or "") for item in _list(parsed.get("attachments")) if isinstance(item, dict) and item.get("sha256")]
    result = {
        "schema": SCHEMA,
        "language": "it",
        "input_quality": {
            "ocr_confidence": ocr_confidence,
            "text_sources_used": text_sources,
            "missing_sources": [] if text_sources else ["testo_pec_non_disponibile"],
            "warnings": [
                *([] if text else ["Nessun testo utile disponibile: revisione umana obbligatoria."]),
                *(
                    ["Allegati con eventi incompatibili e senza legame alla fonte corrente: classificazione conservativa."]
                    if source_binding.get("status") == "ambiguous"
                    else []
                ),
            ],
            "source_binding": source_binding,
        },
        "message": {
            "message_id": _clean(headers.get("message_id") or parsed.get("message_id"), 160),
            "received_at": _clean(headers.get("date"), 80),
            "sender": _clean(headers.get("from"), 180),
            "subject_normalized": _clean(headers.get("subject"), 240),
            "tenant_safe": True,
        },
        "procedimento": {
            "ufficio": _clean(profile.get("ufficio"), 180) or None,
            "sezione": _clean(profile.get("sezione"), 120) or None,
            "giudice": _clean(profile.get("giudice"), 120) or None,
            "rg_numero": first_registry.get("numero") or profile.get("numero_rg") or None,
            "rg_anno": first_registry.get("anno") or profile.get("anno_rg") or None,
            "registro": first_registry.get("registro_normalizzato") or profile.get("registro") or None,
            "canale": first_registry.get("canale") or None,
            "parti": _list(profile.get("parti_processuali")) or _list(profile.get("soggetti_parti")),
            "soggetti_parti": _list(profile.get("soggetti_parti")),
        },
        "classification": classification,
        "deadlines": deadlines,
        "hearings": hearings,
        "payments": payments,
        "pct_receipts": pct,
        "notifications": notifications,
        "actions": actions,
        "lex_memory": {
            "summary_for_lex": _clean(
                f"{classification.get('primary_event')} - priorità {priority}. "
                f"Udienze: {len(hearings)}; termini: {len(deadlines)}; pagamenti: {len(payments)}; notifiche: {len(notifications)}.",
                500,
            ),
            "facts": [
                *[f"Evento rilevato: {item}" for item in _list(classification.get("events"))],
                *([f"Udienza {hearings[0].get('mode')} rilevata"] if hearings else []),
                *([f"Pagamento/liquidazione: {payments[0].get('payment_event_type')}"] if payments else []),
                *[f"Notifica: {item.get('event_type')} ({item.get('rule_id')})" for item in notifications],
            ],
            "do_not_infer": [
                "Non inviare PEC, depositare atti o chiudere workflow senza conferma umana.",
                "Non assumere decorrenza del termine breve di impugnazione dalla sola comunicazione di deposito sentenza.",
                "Non assumere pagamento diretto all'avvocato senza distrazione o titolo equivalente.",
                "Non applicare regole civili automatiche a penale, PAT, PTT o SIGIT senza ruleset dedicato.",
            ],
            "source_hashes": source_hashes,
        },
        "audit": {
            "rulepack_version": str(rules.get("version") or RULEPACK_VERSION),
            "notification_rulepack_version": notifications[0].get("rulepack_version") if notifications else None,
            "model_should_not_be_sole_source": True,
            "evidence_count": sum(len(_list(item.get("evidence"))) for item in [*deadlines, *hearings, *payments, pct, *notifications]),
            "unresolved_issues": [
                *([hearing.get("web_push_safe_title") for hearing in hearings if hearing.get("human_review_required")]),
                *([deadline.get("deadline_type") for deadline in deadlines if deadline.get("human_review_required")]),
                *([item.get("reason") for item in notifications if item.get("human_review_required")]),
            ],
        },
        "human_review_required": human_review,
        "priority": priority,
        "web_push_safe_title": _safe_title(priority, classification, hearings, deadlines, payments),
    }
    # Compatibilita' con la prima integrazione V2 gia' esposta dalle API.
    result["hearing"] = hearings[0] if hearings else None
    result["deadline"] = legacy_deadline
    result["pct_receipt"] = pct
    result["event_sha256"] = _sha256_json(_redact_for_event_digest(result))
    return result


__all__ = ["build_legal_event_understanding", "load_rulepack", "SCHEMA", "RULEPACK_VERSION"]
