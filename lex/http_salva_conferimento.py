"""Proposta e salvataggio in Lex di un conferimento collegato al preventivo."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from datetime import date

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_LOG = logging.getLogger(__name__)
_AMBITO = "salvataggio_conferimento"
_RICHIESTA = re.compile(
    r"salva (?:il )?conferimento dal preventivo id (?P<id>[a-z0-9_-]{1,100})"
    r"\s+del (?P<data>\d{4}-\d{2}-\d{2})\s+con avvocato referente (?P<referente>[^\r\n]{1,160})",
    re.I | re.ASCII,
)
_CONFERMA = re.compile(r"conferma salvataggio conferimento ([a-f0-9]{24})[.!?]?", re.I)


def salva_conferimento_http_payload(question: str) -> dict | None:
    conferma = _CONFERMA.fullmatch(question.strip())
    richiesta = _RICHIESTA.fullmatch(question.strip())
    if not (conferma or richiesta):
        return None

    from flask import g, request, session
    from pct.formatting import format_date_it, format_euro_it
    from pct.sync import FileLock
    from web.helpers import get_clienti, get_fascicoli, get_preventivi, get_preventivi_readonly, get_utenti
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.react_preventivi_bridge import STATI_PREVENTIVO_COLLEGABILE, create_react_conferimento

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="salvataggio_conferimento")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Conferimenti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def esito_conferimento(testo, id_conferimento, *, firmato=False):
        items = [{"label": "Apri il conferimento", "href": f"/preventivi/conferimento/{id_conferimento}"}]
        if not firmato:
            items.append({
                "label": "Registra una firma già apposta",
                "prompt": f"Registra in chat la firma già apposta sul conferimento id {id_conferimento}",
            })
        return risposta(testo, [{"type": "actions", "title": "Conferimento", "items": items}])

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fatturazione.leggi", "fatturazione.scrivi")):
        return risposta("Il profilo attivo non consente di salvare conferimenti.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile. Verifica lo storico dei conferimenti.")
            if proposta["contesto"] != contesto or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Verifica lo storico dei conferimenti.")
            id_preventivo = proposta["dati"]["id_preventivo"]
        else:
            id_preventivo = richiesta["id"]

        def carica():
            gestore = get_preventivi_readonly()
            voce = gestore.get_preventivo(id_preventivo)
            if not voce or not voce.id_cliente or not cliente_visibile(voce.id_cliente):
                return None, None, None
            if voce.id_fascicolo and (
                not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(voce.id_fascicolo)
            ):
                return None, None, None
            return gestore, voce, get_clienti().get(voce.id_cliente)

        if conferma:
            # Una conferma ripetuta o due proposte Lex per lo stesso preventivo
            # devono rileggere il collegamento prima di invocare il comando nativo.
            seriale = percorso.with_name(f"preventivo-{id_preventivo}")
            with FileLock(str(seriale)):
                gestore, voce, cliente = carica()
                if not cliente:
                    return risposta("Il preventivo non è accessibile.")
                incarico = gestore.get_conferimento_principale_preventivo(id_preventivo)
                if incarico:
                    if incarico.id_cliente != voce.id_cliente or incarico.id_fascicolo != voce.id_fascicolo:
                        return risposta("Il collegamento esistente richiede verifica nel gestionale.")
                    return esito_conferimento(
                        "Risulta già un conferimento per il preventivo selezionato.", incarico.id,
                        firmato=incarico.firma_cliente_eseguita,
                    )
                if (voce.revisione != proposta["revisione"] or cliente.nome_completo != proposta["cliente"]
                        or voce.stato.value not in STATI_PREVENTIVO_COLLEGABILE):
                    return risposta("I dati sono cambiati. Riapri la proposta.")
                esito, stato = create_react_conferimento(
                    get_preventivi=get_preventivi, get_clienti=get_clienti, get_fascicoli=get_fascicoli,
                    get_utenti=get_utenti, current_user=utente, payload=proposta["dati"],
                    ip_address=request.remote_addr or "",
                )
                if stato >= 400 or not esito.get("ok"):
                    errori = " ".join(esito.get("errors", {}).values())
                    return risposta(" ".join(filter(None, (esito.get("message"), errori))))
                return esito_conferimento("Conferimento salvato.", esito["item"]["id"])

        gestore, voce, cliente = carica()
        if not cliente:
            return risposta("Il preventivo non è accessibile.")
        if gestore.get_conferimento_principale_preventivo(id_preventivo):
            return risposta("Il preventivo ha già un conferimento collegato. Consulta il dettaglio del preventivo.")
        if voce.stato.value not in STATI_PREVENTIVO_COLLEGABILE:
            return risposta("Lo stato del preventivo non consente di collegare un nuovo conferimento.")
        try:
            giorno = date.fromisoformat(richiesta["data"])
        except ValueError:
            return risposta("Indica una data valida nel formato AAAA-MM-GG.")
        dati = {
            "id_preventivo": voce.id, "id_cliente": voce.id_cliente, "id_fascicolo": voce.id_fascicolo or "",
            "oggetto": voce.oggetto, "avvocato_referente": richiesta["referente"].strip(),
            "data_incarico": giorno.isoformat(), "compenso_pattuito": voce.totale,
            "informativa_art13_resa": False, "clausola_adr_resa": False,
        }
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "contesto": contesto, "dati": dati,
            "revisione": voce.revisione, "cliente": cliente.nome_completo,
        })
        return risposta("Verifica i dati e conferma il salvataggio del conferimento.", [{
            "type": "client_card", "title": f"Conferimento dal preventivo {voce.numero or voce.id}",
            "fields": [{"label": k, "value": v} for k, v in (
                ("Cliente", cliente.nome_completo), ("Oggetto", voce.oggetto), ("Data", format_date_it(giorno)),
                ("Avvocato referente", dati["avvocato_referente"]), ("Compenso", format_euro_it(voce.totale)),
                ("Firma cliente", "Da registrare"),
                ("Informativa art. 13 e clausola ADR", "Da verificare"),
            )],
        }, {
            "type": "actions", "items": [{
                "label": "Conferma salvataggio conferimento", "prompt": f"Conferma salvataggio conferimento {nonce}",
            }],
        }])
    except Exception:
        _LOG.exception("Salvataggio conferimento non confermato")
        return risposta("Esito da verificare nello storico del preventivo." if conferma else "Proposta di conferimento non disponibile.")
