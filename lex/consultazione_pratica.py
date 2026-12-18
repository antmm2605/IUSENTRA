"""Domande circoscritte alla pratica corrente, senza ricerca per nominativo."""
import re
import unicodedata


_SCHEDA = re.compile(
    r" (?:nel|del|della|nella|per la|per il|sulla|sul|di|in|per) "
    r"(?:(?:questo fascicolo|questa pratica|questa causa)|"
    r"(?:fascicolo|pratica|causa) (?:che (?:sto|stiamo|abbiamo) )?"
    r"(?:consultando|guardando|esaminando|apert[oa]|qui davanti|in questa schermata))$"
)
_AREE = {
    "economia": r"(?:il |la )?(?:situazione economica|conto economico|quadro economico)",
    "telematico": r"(?:lo |il )?(?:stato telematico|allineamento telematico|telematico)",
    "attivita": r"(?:le )?(?:ultime )?attivita|(?:la )?cronologia",
    "depositi": r"(?:i )?(?:ultimi )?depositi",
    "documenti": r"(?:i documenti|gli atti|i file|documenti|atti|file|gli ultimi documenti)",
}


def area_pratica(question: str) -> tuple[str, bool]:
    """Un riferimento esplicito alla schermata prevale sul caso del turno prima."""
    plain = unicodedata.normalize("NFKD", question.casefold())
    q = " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())
    q = re.sub(r"[.,!?]+$", "", q)
    q = re.sub(r"^(?:(?:buongiorno|buonasera|ciao|salve|lex|senti|per favore)[, ]+)+", "", q)
    q = re.sub(r",? (?:per favore|grazie|per cortesia)$", "", q)
    q, screen = _SCHEDA.subn("", q)
    q = re.sub(r"^(?:e invece |e |invece )", "", q)
    q = re.sub(r"^(?:mi fai vedere|mostrami|fammi vedere|elencami|mi mostri|mi dici|"
               r"mi puoi dire|vorrei sapere|consulta|leggi) ", "", q)
    q = re.sub(r"^(?:quali sono|quali|che|qual e|com e) ", "", q)
    q = re.sub(r" (?:risultano|ci sono|abbiamo|sono presenti)$", "", q)
    for area, pattern in _AREE.items():
        if re.fullmatch(pattern, q):
            return area, bool(screen)
    return "", False


def scheda_http_payload(question: str, data: dict) -> dict | None:
    """Collega le domande sulla scheda ai soli lettori nativi, senza comandi liberi."""
    area, screen = area_pratica(question)
    if not screen:
        return None

    from flask import g
    from .fascicolo_accesso import fascicolo_accessibile
    from .formatting.ui_payloads import direct_answer_payload

    user = g.get("utente_corrente")
    if not user or not user.ha_permesso("fascicoli.leggi"):
        return direct_answer_payload(question, "Il profilo attivo non consente di consultare questa pratica.")
    context = data.get("active_context")
    context = context if isinstance(context, dict) else {}
    keys = {str(k).strip() for k in (data.get("fascicolo_id"), context.get("case_id"),
                                     context.get("linked_case_id")) if k}
    if data.get("_fascicolo_negato") or len(keys) != 1:
        return direct_answer_payload(question, "Non riesco a identificare una sola pratica. Può selezionarla di nuovo?")
    key = fascicolo_accessibile(keys.pop())
    if not key:
        return direct_answer_payload(question, "La pratica selezionata non è disponibile con il profilo attuale.")

    from .http_conto_economico import conto_economico_http_payload
    from .http_cronologia_fascicolo import cronologia_fascicolo_http_payload
    from .http_depositi import depositi_http_payload
    from .http_inventario_documenti import inventario_documenti_http_payload
    from .http_registro_cancelleria import registro_cancelleria_http_payload

    reader, prompt = {
        "economia": (conto_economico_http_payload, "Mostra il conto economico del fascicolo"),
        "telematico": (registro_cancelleria_http_payload, "Mostra lo stato del registro di cancelleria del fascicolo"),
        "attivita": (cronologia_fascicolo_http_payload, "Mostra le attività del fascicolo"),
        "depositi": (depositi_http_payload, "Mostra i depositi del fascicolo"),
        "documenti": (inventario_documenti_http_payload, "Mostra i documenti del fascicolo"),
    }[area]
    answer = reader(prompt, key)
    if answer is None:
        return direct_answer_payload(question, "Non riesco a consultare questa sezione della pratica.")
    return {**answer, "question": question}
