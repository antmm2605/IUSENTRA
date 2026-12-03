"""Consultazione del quadro nativo del fascicolo e delle sue fonti salvate."""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta|riepiloga) (?:il )?quadro (?:del fascicolo|della pratica)"
    r"(?: (.+?))?[.!?]?", re.I,
)
_DETTAGLIO_TERMINI = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:i )?termini del quadro del fascicolo"
    r"(?:\s+(?!pagina\s+[1-9][0-9]{0,8}\s*[.!?]?$)(.+?))?"
    r"(?:\s+pagina ([1-9][0-9]{0,8}))?[.!?]?", re.I,
)
_PER_PAGINA = 12
_TERMINI = ("agenda.leggi", "scadenziario.leggi")
_PERMESSI = {
    "prossimo_passo": (*_TERMINI, "fatturazione.leggi", "messaggi.leggi"),
    "termini": _TERMINI, "economia": ("fatturazione.leggi",), "notifiche": ("messaggi.leggi",),
    "documenti": (),
}
_LIVELLI = {"ok": "Regolare", "info": "Informazione", "attenzione": "Attenzione", "urgente": "Urgente"}


def quadro_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    dettaglio = _DETTAGLIO_TERMINI.fullmatch(question.strip())
    richiesta = dettaglio or _RICHIESTA.fullmatch(question.strip())
    if not richiesta:
        return None

    from flask import current_app, g
    from pct.fascicolo_quadro import SEZIONI, riga_documenti
    from pct.ora_italiana import oggi_roma
    from web.helpers import get_fascicoli
    from web.services.fascicolo_quadro_runtime import (
        _numero_documenti, dettaglio_termini_da_lettura, documenti_da_classificare, quadro_fascicolo, termini_futuri,
    )
    from web.services.riscontri_processuali_runtime import lettura_consultiva

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type="quadro_fascicolo")
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Quadro fascicolo IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il quadro del fascicolo.")
    if dettaglio and not all(utente.ha_permesso(p) for p in _TERMINI):
        return risposta("Il profilo attivo non consente di consultare il dettaglio dei termini del Quadro.")
    riferimento = (richiesta[1] or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il fascicolo tramite ID, numero interno oppure RG, anno e ufficio giudiziario.")
    try:
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID o aggiungere l’ufficio giudiziario.")
        fascicolo = pratiche[0]
        if dettaglio:
            oggi = oggi_roma()
            termini, bozze, _, _ = dettaglio_termini_da_lettura(
                termini_futuri(fascicolo), lettura_consultiva(str(fascicolo.id)), oggi,
            )
            righe = []
            for voci, da_verificare in ((termini, False), (bozze, True)):
                for voce in voci:
                    try:
                        giorno = date.fromisoformat(voce.get("data") or "")
                    except ValueError:
                        continue
                    if giorno >= oggi:
                        righe.append((giorno, voce, da_verificare))
            righe.sort(key=lambda riga: (riga[0], str(riga[1].get("titolo") or "").casefold()))
            pagina = int(dettaglio[2] or 1)
            pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
            if not pagine:
                return risposta("Nel Quadro non risultano termini futuri. Consulta gli atti per le verifiche ancora da fare.")
            if pagina > pagine:
                return risposta(f"Il dettaglio dei termini è disponibile in {pagine} pagine.")
            base = f"Mostra i termini del quadro del fascicolo id {fascicolo.id}"
            azioni = [{"label": "Apri Quadro del fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}/quadro"}]
            azioni.extend(
                {"label": label, "prompt": f"{base} pagina {numero}"}
                for label, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1))
                if 1 <= numero <= pagine
            )
            inizio = (pagina - 1) * _PER_PAGINA
            schede = []
            for giorno, voce, da_verificare in righe[inizio:inizio + _PER_PAGINA]:
                stato_termine = (
                    "Bozza da verificare" if da_verificare else
                    "Bozza riscontrata nella Lettura" if voce.get("stato") == "BOZZA" else
                    "Registrato" if voce.get("id") or voce.get("tipo") == "udienza" else "Desunto dalla Lettura"
                )
                scheda = _scheda(voce.get("titolo") or "Termine", [
                    ("Data", giorno.strftime("%d/%m/%Y")),
                    ("Tipo", "Udienza" if voce.get("tipo") == "udienza" else "Scadenza"),
                    ("Stato", stato_termine),
                ])
                if voce.get("id") and voce.get("tipo") == "scadenza":
                    scheda["actions"] = [{
                        "label": "Apri scadenza",
                        "href": f"/scadenziario/{quote(str(voce['id']), safe='')}",
                    }]
                schede.append(scheda)
            return risposta(f"Termini futuri del Quadro di «{fascicolo.titolo}». Pagina {pagina} di {pagine}.", schede, azioni)

        dati = quadro_fascicolo(fascicolo)
        if not dati.get("ok"):
            return risposta("Il quadro del fascicolo non è disponibile in questo momento.")
        url = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
        stato = dati.get("stato") or {}
        testata = dati.get("testata") or {}
        campi = [
            ("Numero interno", fascicolo.numero), ("RG", fascicolo.rg_completo),
            ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", stato.get("etichetta")),
            ("Dettaglio", stato.get("dettaglio")), ("Controparte", testata.get("controparte")),
            ("Difensore controparte", testata.get("difensore_controparte")),
            ("Fonte delle informazioni sulla controparte", testata.get("fonte_controparte")),
        ]
        if utente.ha_permesso("fatturazione.leggi"):
            campi.extend([
                ("Valore", testata.get("valore")), ("Fonte del valore", testata.get("fonte_valore")),
                ("Norma indicata nella Lettura", testata.get("norma_valore")),
            ])
        if dati.get("lettura_precedente"):
            campi.append(("Lettura", "Ultima lettura salvata, aggiornamento in corso"))
        schede = [_scheda(fascicolo.titolo, campi)]
        for voce in dati.get("righe") or []:
            tema = voce.get("tema")
            if tema not in _PERMESSI or not all(utente.ha_permesso(p) for p in _PERMESSI[tema]):
                continue
            if tema == "documenti" and not utente.ha_permesso("messaggi.leggi"):
                try:
                    conteggio = documenti_da_classificare(fascicolo)
                except Exception:
                    conteggio = None
                voce = riga_documenti(_numero_documenti(fascicolo), conteggio, {})
            titolo, ancora = SEZIONI[tema]
            scheda = _scheda(titolo, [
                ("Esito", voce.get("testo")), ("Livello", _LIVELLI.get(voce.get("livello"))),
            ])
            scheda["actions"] = [{"label": f"Apri {titolo}", "href": f"{url}#{ancora}"}]
            if tema == "termini":
                scheda["actions"].append({
                    "label": "Mostra il dettaglio dei termini",
                    "prompt": f"Mostra i termini del quadro del fascicolo id {fascicolo.id}",
                })
            schede.append(scheda)
        dispositivo = dati.get("esito_dispositivo") or {}
        if dispositivo.get("esito"):
            documento_id = str(dispositivo.get("documento_id") or "")
            documento = next((doc for doc in fascicolo.documenti if str(doc.id) == documento_id), None)
            esito = _scheda("Esito salvato nella Lettura del fascicolo", [
                ("Esito", dispositivo.get("esito")), ("Per il cliente", dispositivo.get("per_il_cliente")),
                ("Motivo registrato", dispositivo.get("motivo_esito")), ("Data", dispositivo.get("data")),
                ("Documento", dispositivo.get("sentenza")),
                ("Brano del dispositivo", dispositivo.get("brano_dispositivo")),
                ("Stato della fonte", "Documento non presente tra i file attivi del fascicolo" if documento_id and documento is None else ""),
            ])
            if documento is not None:
                indirizzo = f"{url}/documenti/{quote(documento_id, safe='')}"
                esito["actions"] = [{"label": "Apri documento fonte", "href": f"{indirizzo}/visualizza"}]
                if getattr(getattr(documento, "tipo", None), "value", None) == "SENTENZA" and re.fullmatch(r"[a-zA-Z0-9_-]+", documento_id):
                    esito["actions"].append({
                        "label": "Sintetizza la sentenza",
                        "prompt": f"Sintetizza la sentenza id {documento_id} del fascicolo id {fascicolo.id}",
                    })
            schede.append(esito)
        return risposta("Quadro del fascicolo basato sui dati registrati nello studio.", schede, [
            {"label": "Apri Quadro del fascicolo", "href": f"{url}/quadro"},
        ])
    except Exception:
        current_app.logger.exception("Lettura Lex del quadro del fascicolo non riuscita")
        return risposta("Il quadro del fascicolo non è disponibile in questo momento.")
