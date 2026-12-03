"""Lettura e apertura delle impostazioni native di firma digitale."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_GUIDA = re.compile(
    r"(?:apri|mostra(?:mi)?|leggi|consulta) (?:la )?guida (?:alla )?firma digitale", re.I,
)
_STUDIO = r"(?:firma(?: digitale)?(?: dello studio)?|certificato di firma(?: dello studio)?)"
_PERSONALE = r"(?:mia firma(?: digitale)?|firma(?: digitale)? personale)"
_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|leggi|consulta) (?:la |le |il )?"
    r"(?:(?:configurazione|impostazioni|stato) (?:della |delle |del )?)?"
    rf"(?P<tipo>{_STUDIO}|{_PERSONALE})", re.I,
)
_APRI = re.compile(
    r"(?:apri (?:le )?impostazioni(?: della)?|configura|prova il collegamento (?:della|di)|"
    r"verifica(?: la scadenza del)?|controlla la scadenza del) (?:la |il )?"
    rf"(?P<tipo>{_STUDIO}|{_PERSONALE})", re.I,
)
_CANALE = {
    "auto": "Automatico", "pkcs11": "Dispositivo", "remota": "Firma remota",
    "p12": "Certificato P12", "pem": "Certificato PEM",
}


def configurazione_firma_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    lettura = _LEGGI.fullmatch(testo)
    apri = _APRI.fullmatch(testo)
    guida = _GUIDA.fullmatch(testo)
    richiesta = lettura or apri or guida
    if not richiesta:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="configurazione_firma")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Firma IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare le impostazioni di firma.")
    if guida:
        from web.services.react_telematico_bridge import (
            SURFACE_SPECS, _firma_checklist_groups, _local_signer_release_payload, firma_operation_cards,
        )

        spec = SURFACE_SPECS["firma"]
        versione = _local_signer_release_payload()["latestVersion"]
        scheda = _scheda(spec["title"], [("Versione disponibile di Local Signer", versione)])
        scheda["actions"] = [{"label": "Apri la guida", "href": "/guida/firma-digitale"}]
        blocchi = [scheda]
        for gruppo in _firma_checklist_groups():
            blocchi.append(_scheda(gruppo["title"], [
                (voce["label"], voce["description"]) for voce in gruppo["items"]
            ]))
        for voce in firma_operation_cards():
            passaggio = _scheda(voce["title"], [("Indicazioni", voce["body"])])
            passaggio["actions"] = [
                {"label": azione["label"], "href": azione["href"]} for azione in voce["actions"]
            ]
            blocchi.append(passaggio)
        payload = risposta(spec["subtitle"])
        payload["lex_unified_chat"] = {"engine": "Firma IUSENTRA", "renderer_blocks": blocchi}
        return payload
    personale = bool(re.search(r"\b(?:mia|personale)\b", richiesta["tipo"], re.I))
    titolo = "La mia firma" if personale else "Firma digitale dello studio"
    tab = "mia_firma" if personale else "firma"

    campi: list[tuple] = []
    testo_risposta = "Apri il modulo IUSENTRA per configurare il canale o verificare il collegamento."
    if lettura:
        try:
            if personale:
                from web.services.firma_profilo_runtime import payload_personale

                profilo = payload_personale()
                valori = profilo["valori"]
                canale = valori["canale"]
                opzione = _CANALE.get(canale, "Configurazione dello studio")
                fonte = "Profilo personale" if profilo["personale"] else "Impostazioni dello studio"
                campi = [
                    ("Utente", profilo["utente"]), ("Origine", fonte), ("Canale scelto", opzione),
                    ("Canale dello studio", profilo["studio"]["canale_etichetta"]),
                    ("Prestatore", profilo["prestatore_info"]["nome"] or profilo["studio"]["prestatore"]),
                    ("Protocollo remoto", profilo["prestatore_info"]["protocollo_effettivo"]
                     if canale == "remota" else ""),
                    ("Ultima modifica del profilo", profilo["aggiornato_il"]),
                ]
            else:
                from web.services.react_impostazioni_bridge import leggi_configurazione_firma_studio

                dati = leggi_configurazione_firma_studio()
                canale = dati["backend_preferito"]
                operativo = dati["backend_operativo"]
                campi = [
                    ("Canale configurato", _CANALE.get(canale, canale)),
                    ("Canale operativo", _CANALE.get(operativo, operativo)),
                    ("Prestatore", (dati.get("prestatore_info") or {}).get("nome")),
                    ("Firma remota configurata", "Sì" if dati.get("remota_configurata") else "No"),
                    ("Certificato P12 presente", "Sì" if dati["p12_path"] else "No"),
                    ("Certificato PEM presente", "Sì" if dati["cert_pem_path"] else "No"),
                    ("Titolare certificato", dati["certificato_soggetto"]),
                    ("Emittente certificato", dati["certificato_emittente"]),
                    ("Scadenza registrata", dati["certificato_scadenza_it"]),
                    ("Ultimo controllo registrato", dati["certificato_ultimo_controllo"]),
                    ("Preavviso (giorni)", dati["certificato_giorni_preavviso"]),
                ]
            testo_risposta = "Impostazioni di firma lette da IUSENTRA."
        except Exception:
            current_app.logger.exception("Lettura impostazioni di firma da Lex non riuscita")
            testo_risposta = "Non riesco a leggere la configurazione di firma in questa richiesta."

    scheda = _scheda(titolo, campi)
    scheda["actions"] = [{"label": f"Apri {titolo}", "href": f"/impostazioni?tab={tab}"}]
    return risposta(testo_risposta, scheda)


_MODIFICA = re.compile(
    r'(?:imposta|modifica|aggiorna) (?:il |la )?'
    r'(?P<campo>canale(?: di| della)? firma|posizione (?:della )?firma visibile|preavviso(?: di scadenza)? (?:del )?certificato)'
    r' (?:dello studio )?(?:a|in|su) (?P<valore>"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_CONFERMA = re.compile(r"conferma modifica firma studio ([a-f0-9]{24})", re.I)
_AMBITO = "modifica_configurazione_firma"
_POSIZIONI = {"laterale": "Laterale", "basso_sinistra": "In basso a sinistra", "basso_destra": "In basso a destra"}


def modifica_configurazione_firma_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _MODIFICA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not richiesta and not conferma:
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Firma IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di modificare la firma dello studio.")

    from web.services.react_impostazioni_bridge import firma_studio_per_modifica, update_react_impostazioni_section

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = update_react_impostazioni_section(
                "firma", {proposta["campo"]: proposta["valore"]}, revisione_attesa=proposta["revisione"],
            )
            if not esito["ok"]:
                errore = next(iter(esito.get("errors", {}).values()), "")
                return risposta(" ".join(filter(None, (esito["message"], errore))))
            return risposta(esito["message"], _scheda("Firma dello studio", [(proposta["etichetta"], proposta["descrizione"])]))

        quale = richiesta["campo"].casefold()
        grezzo = richiesta["valore"][1:-1].strip().casefold()
        if quale.startswith("canale"):
            campo, etichetta, opzioni = "backend_preferito", "Canale firma", _CANALE
        elif quale.startswith("posizione"):
            campo, etichetta, opzioni = "visible_signature_mode", "Posizione firma visibile", _POSIZIONI
        else:
            campo, etichetta, opzioni = "certificato_giorni_preavviso", "Preavviso certificato (giorni)", {}

        if opzioni:
            valore = next((codice for codice, nome in opzioni.items() if grezzo in {codice, nome.casefold()}), None)
            if valore is None:
                return risposta("Scegli uno dei valori disponibili. " + ", ".join(opzioni.values()) + ".")
            descrizione = opzioni[valore]
        else:
            if not re.fullmatch(r"[0-9]{1,3}", grezzo) or not 1 <= int(grezzo) <= 365:
                return risposta("Indica un preavviso intero tra 1 e 365 giorni.")
            valore = descrizione = int(grezzo)

        attuali, revisione = firma_studio_per_modifica()
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "campo": campo, "etichetta": etichetta, "valore": valore, "descrizione": descrizione, "revisione": revisione,
        })
        scheda = _scheda(etichetta, [("Valore attuale", opzioni.get(attuali[campo], attuali[campo])),
                                   ("Nuovo valore", descrizione)])
        scheda["actions"] = [
            {"label": "Conferma modifica firma studio", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica firma studio {nonce}"},
        ]
        return risposta("Verifica il nuovo valore prima di salvare la configurazione di firma dello studio.", scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Modifica impostazioni di firma da Lex non riuscita")
        return risposta("Il gestionale non ha completato la modifica della firma.")


_PERSONALE_MODIFICA = re.compile(
    r'(?:imposta|modifica|aggiorna) (?:(?:il|la) )?(?:canale (?:della |di )?)?'
    rf'{_PERSONALE} (?:a|in|su) (?P<valore>"[^"\r\n]+"|“[^”\r\n]+”)', re.I,
)
_PERSONALE_RIPRISTINO = re.compile(
    r"(?:ripristina|usa) (?:la )?firma (?:dello studio per me|dello studio come (?:mia )?firma personale)", re.I,
)
_PERSONALE_CONFERMA = re.compile(r"conferma modifica firma personale ([a-f0-9]{24})", re.I)
_AMBITO_PERSONALE = "modifica_firma_personale"
_CANALI_PERSONALI = {"studio": "Firma dello studio", "pkcs11": "Dispositivo", "remota": "Firma remota"}


def modifica_firma_personale_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _PERSONALE_MODIFICA.fullmatch(testo)
    ripristino = _PERSONALE_RIPRISTINO.fullmatch(testo)
    conferma = _PERSONALE_CONFERMA.fullmatch(testo)
    if not (richiesta or ripristino or conferma):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_PERSONALE)
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Firma IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    from web.services.firma_profilo_runtime import PERMESSI_FIRMA, firma_personale_per_modifica, salva_personale

    utente = g.get("utente_corrente")
    if not utente or not any(utente.ha_permesso(p) for p in PERMESSI_FIRMA):
        return risposta("Il profilo attivo non consente di impostare la firma personale.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_PERSONALE, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito, _ = salva_personale({"canale": proposta["canale"]}, revisione_attesa=proposta["revisione"])
            if not esito["ok"]:
                errore = next(iter(esito.get("errors", {}).values()), "")
                scheda = _scheda("La mia firma", [])
                scheda["actions"] = [{"label": "Apri La mia firma", "href": "/impostazioni?tab=mia_firma"}]
                return risposta(" ".join(filter(None, (esito["message"], errore))), scheda)
            attivo = esito["profilo"]["valori"]["canale"]
            return risposta(esito["message"], _scheda("La mia firma", [("Canale", _CANALI_PERSONALI[attivo])]))

        grezzo = richiesta["valore"][1:-1].strip().casefold() if richiesta else "studio"
        canale = next((codice for codice, nome in _CANALI_PERSONALI.items() if grezzo in {codice, nome.casefold()}), None)
        if not canale:
            return risposta("Scegli Firma dello studio, Dispositivo o Firma remota.")
        attuale, revisione = firma_personale_per_modifica()
        if attuale == canale:
            return risposta(f"Il canale personale è già impostato su {_CANALI_PERSONALI[canale]}.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PERSONALE, nonce, {
            "creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
            "canale": canale, "revisione": revisione,
        })
        scheda = _scheda("La mia firma", [
            ("Canale attuale", _CANALI_PERSONALI.get(attuale)), ("Nuovo canale", _CANALI_PERSONALI[canale]),
        ])
        scheda["actions"] = [
            {"label": "Conferma modifica firma personale", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma modifica firma personale {nonce}"},
        ]
        messaggi = {
            "studio": "Conferma per rimuovere il profilo di firma personale e usare le impostazioni dello studio.",
            "pkcs11": "Conferma per impostare il dispositivo come tuo canale di firma, partendo dalle impostazioni dello studio.",
            "remota": "Conferma per impostare la firma remota personale con i parametri del prestatore già configurati nello studio.",
        }
        return risposta(messaggi[canale], scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Modifica firma personale da Lex non riuscita")
        return risposta("Il gestionale non ha completato la modifica della firma personale.")
