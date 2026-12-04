"""Consultazione del registro attività dello studio con i filtri nativi."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload
from .periodo_consultazione import estrai_periodo_con_limiti

_RICHIESTA = re.compile(r"\s*(?P<comando>mostra(?:mi)?|elenca(?:mi)?|leggi|esporta)\s+(?:(?:il|lo)\s+|l['’])?"
                        r"(?:registro (?:delle )?attivit[àa]|audit) (?:dello studio|di studio|degli utenti)\b", re.I)
_DETTAGLIO = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi|apri)\s+(?:il\s+)?evento (?:audit|del registro attività) id ([a-z0-9_-]{1,100})[.!?]?\s*",
    re.I,
)
_FILTRO = re.compile(r'\s*(?:per\s+)?(utente|operatore|azione)\s+(?:"([^"]+)"|“([^”]+)”|«([^»]+)»|([^\s]+))', re.I)
_PAGINA = re.compile(r"\s+pagina ([1-9]\d{0,4})$", re.I)
_PER_PAGINA = 8


def registro_attivita_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.match(question)
    dettaglio = _DETTAGLIO.fullmatch(question)
    if not (match or dettaglio):
        return None

    from flask import current_app, g
    from pct.ora_italiana import oggi_roma
    from web.helpers import get_utenti
    from web.services.react_audit_bridge import build_react_audit_detail_payload, build_react_audit_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="registro_attivita_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Registro attività IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("audit.leggi"):
        return risposta("Il profilo attivo non consente di consultare il Registro attività dello studio.")
    if dettaglio:
        try:
            esito, status = build_react_audit_detail_payload(get_utenti=get_utenti, id_evento=dettaglio[1])
        except Exception:
            current_app.logger.exception("Lettura del dettaglio audit tramite Lex non riuscita")
            return risposta("Il dettaglio del registro attività non è disponibile.")
        if status != 200:
            return risposta(esito["message"])
        evento = esito["item"]
        return risposta("Dettaglio dell’evento del registro attività.", [_scheda_evento(evento)])

    esporta = match["comando"].casefold() == "esporta"
    resto = question[match.end():].strip(" .?!")
    if esporta:
        resto = re.sub(r"(?:^|\s+)in csv$", "", resto, flags=re.I)
    pagina_raw = _PAGINA.search(" " + resto)
    pagina = int(pagina_raw[1]) if pagina_raw else 1
    if pagina_raw and esporta:
        return risposta("L’esportazione usa i filtri del registro. Ometti il numero di pagina.")
    if pagina_raw:
        resto = (" " + resto)[:pagina_raw.start()].strip()
    filtri = {}
    try:
        periodo = estrai_periodo_con_limiti(resto, oggi_roma())
    except ValueError:
        return risposta("Indica una data valida per consultare il Registro attività.")
    if periodo:
        posizione, inizio, fine = periodo
        if inizio and fine and inizio > fine:
            return risposta("La data iniziale deve precedere o coincidere con quella finale.")
        if inizio:
            filtri["da"] = inizio.isoformat()
        if fine:
            filtri["a"] = fine.isoformat()
        resto = resto[:posizione].strip()
    riferimenti = {}
    while resto:
        campo = _FILTRO.match(resto)
        if not campo:
            return risposta("Indica operatore, azione o periodo. Per esempio «Mostrami il registro attività dello studio operatore “rossi” azione clienti.crea oggi».")
        chiave = "azione" if campo[1].casefold() == "azione" else "operatore"
        valore = next(v.strip() for v in campo.groups()[1:] if v is not None)
        if chiave in riferimenti or not valore or len(valore) > 160:
            return risposta("Indica al massimo un operatore e un’azione.")
        riferimenti[chiave] = valore
        resto = resto[campo.end():].strip()

    try:
        gestore = get_utenti()
        if operatore := riferimenti.get("operatore"):
            chiave = operatore.casefold()
            candidati = [
                voce for voce in gestore.tutti()
                if chiave in {str(voce.id).casefold(), str(voce.username).casefold(),
                              str(getattr(voce, "nome_completo", "") or "").casefold()}
            ]
            if len(candidati) != 1:
                return risposta("Indica lo username o l’ID di un solo operatore dello studio.")
            filtri["id_utente"] = candidati[0].id
        if azione := riferimenti.get("azione"):
            filtri["azione"] = azione
        if esporta:
            filtri_csv = dict(filtri)
            if "a" in filtri_csv:
                filtri_csv["a"] += "T23:59:59.999999"
            href = "/audit/esporta.csv" + ("?" + urlencode(filtri_csv) if filtri_csv else "")
            return risposta("Esportazione del Registro attività pronta.", [{
                "type": "actions", "title": "Registro attività", "items": [{"label": "Scarica il CSV", "href": href}],
            }])
        dati = build_react_audit_payload(get_utenti=lambda: gestore, query=filtri, route="/registro-attivita")
    except Exception:
        current_app.logger.exception("Lettura del Registro attività tramite Lex non riuscita")
        return risposta("Il Registro attività dello studio non è disponibile in questa richiesta.")

    link = "/registro-attivita" + ("?" + urlencode(filtri) if filtri else "")
    fonte = {"type": "actions", "title": "Fonte", "items": [{"label": "Apri Registro attività", "href": link}]}
    eventi = dati["events"]
    if not eventi:
        return risposta("Il Registro attività non contiene eventi per questi filtri.", [fonte])
    totale = (len(eventi) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Gli eventi sono disponibili in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for evento in eventi[primo:primo + _PER_PAGINA]:
        blocchi.append(_scheda_evento(evento, con_azione=True))
    testo = f"Eventi restituiti {len(eventi)}. Pagina {pagina} di {totale}."
    if len(eventi) == 200:
        testo += " La vista mostra gli ultimi 200 eventi compatibili con i filtri."
    if pagina < totale:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, [*blocchi, fonte])


def _scheda_evento(evento: dict, *, con_azione: bool = False) -> dict:
    campi = [{"label": label, "value": evento[key]} for key, label in (
        ("id", "ID evento"), ("timestamp", "Data"), ("username", "Operatore"), ("actionCode", "Codice azione"),
        ("result", "Esito"), ("resourceType", "Tipo risorsa"), ("resourceLabel", "Risorsa"), ("details", "Dettagli"),
    ) if evento.get(key)]
    scheda = {"type": "client_card", "title": evento["action"], "fields": campi}
    if con_azione and evento.get("id"):
        scheda["actions"] = [{"label": "Leggi il dettaglio", "prompt": f"Mostra evento audit id {evento['id']}"}]
    return scheda
