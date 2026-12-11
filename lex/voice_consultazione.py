"""Small, read-only part of the governed Lex pipeline for an internal voice pilot.

Not a Flask route. Call only from the authenticated IUSENTRA request context.
IDs are resolved by the server's own selected-case/presidio UI, not from voice or
JSON. No dispatch to the general (action-capable) Lex chat and no model calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

_NOT_AVAILABLE = "Non trovo un fascicolo consultabile con questo riferimento."
_NOT_VERIFIED = "Non ho elementi per confermare la consegna. Controlla le ricevute nel presidio di notifica."
_PILOT_ONLY = "La consultazione vocale non è disponibile con questo profilo."
# Only discard these conversational openers. In particular, never strip a bare
# "no" from the actual question or match an authorized phrase inside a command.
_VOICE_OPENERS = re.compile(
    r"^(?:no (?:aspetti?|un attimo)|aspetti?|senti|senta|scusa|scusi|e invece|invece|mi dici(?: se)?|mi dice(?: se)?|mi può dire(?: se)?) "
)
_VOICE_INCOMPLETE = re.compile(r"(?:e )?(?:la pec|per la pec|l[’']udienza|è stata consegnata)")
# The offline Italian engine sometimes spells this acronym as the homophone
# "piaccia". Accept it only in a complete delivery question on the selected
# notice, never as a topic/identifier or as part of a write command.
_PEC_VOCALE = r"(?:pec|p e c|piaccia|pecca|pieci|posta elettronica certificata)"
_VOICE_PEC = re.compile(
    rf"(?:la )?{_PEC_VOCALE} (?:è stata |risulta )?(?:consegnata|consennata)"
    rf"|(?:è stata |risulta )?(?:consegnata|consennata) la {_PEC_VOCALE}"
    rf"|(?:per|quanto a) la {_PEC_VOCALE} (?:è stata |risulta )?(?:consegnata|consennata)"
)
_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
_ORA = re.compile(r"(?:[01]?\d|2[0-3]):[0-5]\d")
_MESI = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()


@dataclass(frozen=True)
class VoiceAnswer:
    text: str
    source_path: str | None = None
    status: str = "ok"


def _scope() -> tuple[Any, str]:
    from flask import current_app, g, has_request_context
    from .operational_knowledge.permission_guard import resolve_query_context

    if not has_request_context() or not current_app.config.get("LEX_VOICE_READONLY_PILOT"):
        return None, ""
    tenants = current_app.config.get("LEX_VOICE_SYNTHETIC_TENANTS")
    if not isinstance(tenants, (set, frozenset, tuple, list)) or not tenants:
        return None, ""
    user = g.get("utente_corrente")
    scope = resolve_query_context(user=user, studio=g.get("studio_corrente"))
    if (user is None or not scope.user_id or not scope.tenant_context_available
            or not scope.tenant_id or scope.tenant_id not in tenants):
        return None, ""
    if not all(user.ha_permesso(p) for p in ("ai.usa", "fascicoli.leggi")):
        return None, ""
    return user, scope.tenant_id


def consulta_voce(*, intent: str, selected_case: str, selected_presidio: str = "") -> VoiceAnswer:
    """Read exactly one authorized case under the server's authenticated tenant."""
    try:
        user, tenant = _scope()
        if user is None:
            return VoiceAnswer(_PILOT_ONLY, status="disabled")
        if intent == "voice_incomplete":
            return VoiceAnswer("Vuoi sapere quando c’è la prossima udienza o se la PEC è stata consegnata?", status="clarify")
        if intent not in {"prossima_udienza", "consegna_pec"}:
            return VoiceAnswer("Per ora posso consultare l’udienza o le ricevute PEC del fascicolo aperto.", status="unsupported")
        permission = "agenda.leggi" if intent == "prossima_udienza" else "messaggi.leggi"
        if not user.ha_permesso(permission):
            return VoiceAnswer(_PILOT_ONLY, status="denied")
        if not isinstance(selected_case, str) or not _ID.fullmatch(selected_case):
            return VoiceAnswer(_NOT_AVAILABLE, status="unavailable")
        from web.helpers import get_fascicoli
        from .fascicolo_accesso import fascicolo_accessibile

        cases = get_fascicoli()
        fid = fascicolo_accessibile(selected_case, carica=cases.get)
        if not fid or (case := cases.get(fid)) is None:
            return VoiceAnswer(_NOT_AVAILABLE, status="unavailable")
        if intent == "prossima_udienza":
            return _udienza(case, user, fid)
        if not isinstance(selected_presidio, str) or not _ID.fullmatch(selected_presidio):
            return VoiceAnswer("Per verificare la consegna, seleziona il presidio di notifica del fascicolo.", status="clarify")
        return _pec(tenant, fid, selected_presidio)
    except Exception:
        return VoiceAnswer("La consultazione non è disponibile in questo momento. Riprova tra poco.", status="unavailable")


def consulta_trascrizione_voce(
    transcript: str, *, selected_case: str, selected_presidio: str = "",
) -> VoiceAnswer:
    """Map two read-only requests without accepting a case/notification from audio."""
    if not isinstance(transcript, str) or not 1 <= len(transcript) <= 480:
        return VoiceAnswer("Non ho capito bene. Puoi ripetere?", status="clarify")
    return consulta_voce(intent=classify_voice_intent(transcript), selected_case=selected_case,
                         selected_presidio=selected_presidio)


def classify_voice_intent(transcript: str) -> str:
    """Recognize only the pilot intents; this does not read any record."""
    if not isinstance(transcript, str) or not 1 <= len(transcript) <= 480:
        return "voice_incomplete"
    question = re.sub(r"[.!?,;:…]+", " ", transcript.casefold()).strip()
    question = " ".join(question.split())
    for _ in range(3):
        question = _VOICE_OPENERS.sub("", question, count=1)
    question = re.sub(r"\s+(?:(?:nel|del) fascicolo aperto|per favore)$", "", question)
    # Observed after a natural pause: only normalize the complete hearing
    # question; never replace the word "là" elsewhere in a transcript.
    if question == "quando là prossima udienza":
        question = "quando la prossima udienza"
    if re.fullmatch(r"(?:quando (?:ho|c[’']è|è|sarà) l[’']udienza|quando (?:ho|c[’']è|è|sarà) la prossima udienza|quando la prossima udienza|qual è la prossima udienza|prossima udienza)", question):
        intent = "prossima_udienza"
    elif _VOICE_PEC.fullmatch(question):
        intent = "consegna_pec"
    elif _VOICE_INCOMPLETE.fullmatch(question):
        intent = "voice_incomplete"
    else:
        intent = "voice_unsupported"
    return intent


def _now_rome() -> datetime:
    return datetime.now(ZoneInfo("Europe/Rome"))


def _udienza(case, user, fid: str) -> VoiceAnswer:
    from web.services.react_fascicoli_bridge import _appointments
    from .fascicolo_accesso import agenda_visibile_del_fascicolo
    from .http_udienze_scadenze import _giorno, _voci_agenda_fascicolo

    apps = agenda_visibile_del_fascicolo(case, user)
    path = f"/fascicoli/{quote(fid, safe='')}#udienze"
    if apps is None:
        return VoiceAnswer("Non riesco a consultare l’Agenda in questa richiesta.", status="unavailable")
    now = _now_rome()
    oggi = now.date().isoformat()
    candidati = []
    for categoria, row in _voci_agenda_fascicolo([], _appointments(apps), oggi):
        giorno = _giorno(row)
        if categoria == "Udienza" and giorno and giorno >= oggi:
            ora = str(row.get("time") or "").strip()
            ora = ora.zfill(5) if _ORA.fullmatch(ora) else ""
            if giorno == oggi and ora and ora < now.strftime("%H:%M"):
                continue
            candidati.append((date.fromisoformat(giorno), ora))
    if not candidati:
        return VoiceAnswer("Non risulta una prossima udienza nelle voci consultabili dell’Agenda.", path, "unverified")
    giorno = min(item[0] for item in candidati)
    times = {time for day, time in candidati if day == giorno}
    answer = f"La prossima udienza in Agenda è il {giorno.day} {_MESI[giorno.month-1]} {giorno.year}"
    if "" not in times:
        answer += f" alle {min(times)}"
    else:
        answer += ". Non posso indicare un orario univoco"
    return VoiceAnswer(answer + ".", path)


def _pec(tenant: str, fid: str, presidio: str) -> VoiceAnswer:
    from web.services.notification_presidia_runtime import build_notification_presidio_repository
    from web.services.notification_presidia_payloads import _detail_rows

    repo = build_notification_presidio_repository(read_only=True)
    if getattr(repo, "tenant_id", None) != tenant:
        return VoiceAnswer(_NOT_VERIFIED, status="unverified")
    row = repo.get_presidio(presidio)
    if (not row or str(row.get("fascicolo_id") or "") != fid
            or str(row.get("channel") or "").casefold() != "pec"):
        return VoiceAnswer(_NOT_VERIFIED, status="unverified")
    _, _, recipients = _detail_rows(repo, presidio)
    path = f"/notifiche-legali?section=presidi&presidio={quote(presidio, safe='')}"
    return _receipt_answer(recipients, path)


def _receipt_answer(rows, path: str) -> VoiceAnswer:
    required = [row for row in rows if row.get("required")]
    if not required or any(str(row.get("failure_reason") or "").startswith("ricevute_discordanti:") for row in required):
        return VoiceAnswer(_NOT_VERIFIED, path, "unverified")
    confirmed = [row for row in required if row.get("delivery_status") == "delivered"
                 and row.get("rdac_message_id") and row.get("sent_message_id")]
    if confirmed:
        sends = {str(row["sent_message_id"]) for row in confirmed}
        if len(confirmed) == len(required) and len(sends) == 1:
            return VoiceAnswer("Nel presidio è collegata la ricevuta di consegna per tutti i destinatari richiesti dello stesso invio.", path)
        if len(confirmed) == len(required):
            return VoiceAnswer("Ci sono ricevute di consegna per tutti i destinatari richiesti, ma si riferiscono a invii diversi. Controlla il presidio.", path, "partial")
        return VoiceAnswer(f"Risulta una ricevuta di consegna per {len(confirmed)} di {len(required)} destinatari richiesti. Non posso confermare la consegna per tutti.", path, "partial")
    if any(row.get("rac_status") == "received" and row.get("rac_message_id") and row.get("sent_message_id") for row in required):
        return VoiceAnswer("Vedo la ricevuta di accettazione, ma non una ricevuta di consegna. Non posso confermare che la PEC sia stata consegnata.", path, "unverified")
    return VoiceAnswer(_NOT_VERIFIED, path, "unverified")
