"""Aggiornamento confermato dei dati descrittivi già presenti nel modulo fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_archivio_fascicolo_confermato import _AMBITO as AMBITO_FASCICOLO, _revisione
from .http_depositi_portale import _scheda

_AMBITO = "aggiornamento_dati_fascicolo"
_CAMPI = {
    "titolo": "Titolo", "oggetto": "Oggetto della pratica", "giudice": "Giudice",
    "sezione": "Sezione", "ruolo_sezione": "Ruolo della sezione",
    "avvocato_referente": "Avvocato referente", "avvocato_dominus": "Avvocato dominus",
    "cancelliere": "Cancelliere", "ctu": "CTU", "ctp": "CTP",
    "riferimento_cartaceo": "Riferimento cartaceo", "note": "Note operative",
    "testo_personalizzabile_1": "Testo personalizzabile 1", "testo_personalizzabile_2": "Testo personalizzabile 2",
}
_RICHIESTA = re.compile(
    r"(?:modifica|aggiorna) (?:i )?dati del fascicolo id ([a-z0-9_-]{1,100})(?:\s+(\{[\s\S]*\})|\s*;\s*([\s\S]+))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma aggiornamento dati fascicolo ([a-f0-9]{24})[.!?]?", re.I)


_CAMPI_TESTO = {
    **{campo.replace("_", " "): campo for campo in _CAMPI},
    **{etichetta.casefold(): campo for campo, etichetta in _CAMPI.items()},
    "aggiungi nota": "aggiungi_note",
}
_CAMPO_TESTO = re.compile(
    r"(?P<campo>[^;]+?)\s*(?:=|:)\s*(?P<valore>[^;]*)",
)


def _leggi_campi_testo(testo: str) -> dict[str, str]:
    campi = {}
    for segmento in testo.split(";"):
        voce = _CAMPO_TESTO.fullmatch(segmento.strip())
        campo = _CAMPI_TESTO.get(" ".join(voce["campo"].casefold().split())) if voce else None
        if not campo or campo in campi:
            raise ValueError("Indica ciascun campo una sola volta nel formato «Campo = valore».")
        campi[campo] = voce["valore"]
    return campi


def modifica_dati_fascicolo_http_payload(question: str) -> dict | None:
    proposta = _RICHIESTA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso
    from web.services.react_fascicoli_cache import clear_react_fascicoli_list_cache

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicoli IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not all(utente_ha_permesso(permesso) for permesso in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare i dati dei fascicoli.")
    contesto = [str(g.utente_corrente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            fid = dati["id"]
            with FileLock(str(percorso_conferma(AMBITO_FASCICOLO, f"fascicolo-{fid}"))):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                gestore = get_fascicoli()
                pratiche = fascicoli_per_riferimento(gestore, f"id {fid}")
                if len(pratiche) != 1 or _revisione(pratiche[0]) != dati["revisione"]:
                    return risposta("Il fascicolo è cambiato o non è più visibile. Riapri la proposta.")
                aggiornato = gestore.aggiorna(fid, **dati["campi"])
                percorso.unlink(missing_ok=True)
                clear_react_fascicoli_list_cache()
                current_app.extensions["core_runtime"]["audit"](
                    "fascicoli.modifica", "fascicolo", fid,
                    dettagli="Campi aggiornati in Lex: " + ", ".join(sorted(dati["campi"])),
                )
            return risposta("Dati del fascicolo aggiornati.", [
                _scheda(aggiornato.titolo, [(_CAMPI[campo], getattr(aggiornato, campo) or "Vuoto") for campo in dati["campi"]]),
            ], [{"label": "Apri fascicolo", "href": f"/fascicoli/{quote(str(aggiornato.id), safe='')}"}])

        riferimento, testo, campi_testo = proposta.groups()
        pratiche = fascicoli_per_riferimento(get_fascicoli(), f"id {riferimento}")
        if len(pratiche) != 1:
            return risposta("Il fascicolo indicato non è accessibile nello studio attivo.")
        fascicolo = pratiche[0]
        if not (testo or campi_testo):
            return risposta("Dopo l’ID aggiungi i campi, per esempio «; Giudice = Maria Rossi; Sezione = Civile».", [
                _scheda("Campi modificabili", [(label, campo) for campo, label in _CAMPI.items()]),
            ])
        try:
            bozza = json.loads(testo) if testo else _leggi_campi_testo(campi_testo)
        except ValueError as exc:
            return risposta("I dati non formano un oggetto JSON valido." if testo else str(exc))
        campi_ammessi = {*_CAMPI, "aggiungi_note"}
        if not isinstance(bozza, dict) or not bozza or set(bozza) - campi_ammessi:
            return risposta("Indica almeno un campo modificabile della scheda fascicolo.")
        if "note" in bozza and "aggiungi_note" in bozza:
            return risposta("Scegli una sola operazione: aggiungere alle note oppure sostituirle.")
        if any(not isinstance(valore, str) or len(valore) > 5000 for valore in bozza.values()):
            return risposta("Usa valori di testo fino a 5000 caratteri.")
        campi = {campo: valore.strip() for campo, valore in bozza.items()}
        aggiunta = campi.pop("aggiungi_note", None)
        if aggiunta is not None:
            if not aggiunta or len(aggiunta) > 500:
                return risposta("Indica una nota da aggiungere tra 1 e 500 caratteri.")
            nota_esistente = fascicolo.note or ""
            separatore = "\n" if nota_esistente and not nota_esistente.endswith("\n") else ""
            campi["note"] = nota_esistente + separatore + aggiunta
        if "titolo" in campi and not campi["titolo"]:
            return risposta("Il titolo del fascicolo è obbligatorio.")
        campi = {campo: valore for campo, valore in campi.items() if valore != (getattr(fascicolo, campo) or "")}
        if not campi:
            return risposta("Il fascicolo contiene già i valori indicati.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "id": str(fascicolo.id),
            "revisione": _revisione(fascicolo), "campi": campi,
        })
        return risposta("Verifica i dati prima di confermare l’aggiornamento del fascicolo.", [
            _scheda(fascicolo.titolo, [
                ("Nota da aggiungere", aggiunta) if campo == "note" and aggiunta is not None
                else (_CAMPI[campo], valore or "Campo da svuotare") for campo, valore in campi.items()
            ]),
        ], [{"label": "Conferma aggiornamento dati", "prompt": f"Conferma aggiornamento dati fascicolo {nonce}"}])
    except Exception:
        current_app.logger.exception("Modifica Lex dei dati del fascicolo non riuscita")
        return risposta("Operazione interrotta. Verifica la scheda prima di riprovare.")
