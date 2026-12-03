"""Lettura delle correzioni registrate in Regole dello studio e del relativo diario."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload


def regole_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    elenco = re.fullmatch(
        r"(?:mostra|elenca|consulta) (?:le )?regole (?:dello )?studio(?: (attive|disattivate))?"
        r"(?: pagina ([1-9][0-9]{0,3}))?", testo, re.I,
    )
    diario = re.fullmatch(
        r"(?:mostra|leggi|consulta) (?:il )?diario della regola (?:dello )?studio id ([a-z0-9_-]+)"
        r"(?: pagina ([1-9][0-9]{0,3}))?", testo, re.I,
    )
    if not (elenco or diario):
        return None

    from flask import current_app, g
    from pct.passaggi.repository import RegoleStudioError
    from web.services.passaggi_runtime import diario_regola, elenco_regole

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="regole_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Regole dello studio IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le regole dello studio.")
    selezione = diario or elenco
    pagina = int(selezione[2] or 1)
    per_pagina = 8
    inizio = (pagina - 1) * per_pagina
    azioni = [{"label": "Apri Regole dello studio", "href": "/impostazioni?tab=regole_studio"}]
    try:
        if diario:
            dati = diario_regola(diario[1])
            regola = {**dati["regola"], "applicazioni": len(dati["applicazioni"])}
            righe = list(reversed(dati["eventi"]))
            blocchi = [_scheda_regola(regola)]
            for evento in righe[inizio:inizio + per_pagina]:
                valori = evento.get("dati") or {}
                valori = valori.get("dopo", valori)
                blocchi.append({
                    "type": "client_card", "title": evento["evento"],
                    "fields": [{"label": "Data", "value": evento["creato_il"]}] + [
                        {"label": campo.capitalize(), "value": str(valori[campo])}
                        for campo in ("valore", "motivo", "attiva") if campo in valori and valori[campo] is not None
                    ],
                })
            comando = f"Mostra il diario della regola studio ID {regola['id']}"
            descrizione = f"{len(righe)} eventi nel diario. Applicazioni registrate: {regola['applicazioni']}"
        else:
            filtro = (elenco[1] or "").casefold()
            righe = [regola for regola in elenco_regole() if not filtro or bool(regola["attiva"]) == (filtro == "attive")]
            blocchi = [_scheda_regola(regola, con_diario=True) for regola in righe[inizio:inizio + per_pagina]]
            comando = "Mostra le regole dello studio" + (f" {filtro}" if filtro else "")
            descrizione = f"{len(righe)} regole corrispondenti"
    except RegoleStudioError:
        return risposta("Regola dello studio non trovata.")
    except Exception:
        current_app.logger.exception("Lettura delle regole dello studio tramite Lex")
        return risposta("Le regole dello studio non sono disponibili in questo momento.")
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(righe) > inizio + per_pagina:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "items": azioni})
    return risposta(f"{descrizione}. Pagina {pagina}.", blocchi)


def _scheda_regola(regola: dict, *, con_diario: bool = False) -> dict:
    campi = [{"label": "Stato", "value": "Attiva" if regola["attiva"] else "Disattivata"}]
    campi.extend(
        {"label": etichetta, "value": str(regola[chiave])} for chiave, etichetta in (
            ("id", "ID"), ("azioneEtichetta", "Azione"), ("ambitoEtichetta", "Ambito"),
            ("ufficio", "Ufficio"), ("campo", "Campo"), ("valore", "Valore"), ("motivo", "Motivo"),
            ("autoreNome", "Autore"), ("applicazioni", "Applicazioni"),
        ) if regola.get(chiave) not in (None, "")
    )
    scheda = {"type": "client_card", "title": regola["descrizione"], "fields": campi}
    if con_diario:
        scheda["actions"] = [{
            "label": "Mostra il diario della regola",
            "prompt": f"Mostra il diario della regola studio ID {regola['id']}",
        }]
    return scheda


def modifica_regole_studio_http_payload(question: str) -> dict | None:
    testo = question.strip()
    stato = re.fullmatch(r"(disattiva|riattiva) (?:la )?regola (?:dello )?studio id ([a-z0-9_-]+)", testo, re.I)
    modifica = re.fullmatch(
        r"modifica (?:la )?regola (?:dello )?studio id ([a-z0-9_-]+)[;\n]\s*(valore|motivo)\s*=\s*(.*)",
        testo, re.I | re.S,
    )
    conferma = re.fullmatch(r"conferma aggiornamento regola studio ([a-f0-9]{24})", testo, re.I)
    if not (stato or modifica or conferma):
        return None

    import json
    import secrets
    import time

    from flask import g, session
    from pct.passaggi.repository import RegoleStudioError
    from web.blueprints.api_v1_passaggi import salva_regola_studio
    from web.services.passaggi_runtime import repository_corrente

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    ambito = "aggiorna_regola_studio"

    def risposta(testo, blocco=None):
        payload = direct_answer_payload(question, testo, query_type=ambito)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Regole dello studio IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare le regole dello studio.")
    identita = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if dati["identita"] != identita or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida.")
        esito = salva_regola_studio(dati["id"], dati["campi"], revisione_attesa=dati["revisione"])
        risposta_nativa = esito[0].get_json() if isinstance(esito, tuple) else esito.get_json()
        if not risposta_nativa["ok"]:
            return risposta(risposta_nativa["errore"])
        return risposta("Regola dello studio aggiornata.", _scheda_regola(risposta_nativa["regola"], con_diario=True))

    try:
        regola = repository_corrente().leggi(modifica[1] if modifica else stato[2])
    except RegoleStudioError as exc:
        return risposta(str(exc))
    if modifica:
        campo, valore = modifica[2].casefold(), modifica[3].strip()
        if campo == "valore" and (regola.azione != "modifica_valore" or not valore):
            return risposta("Il nuovo valore è richiesto solo per le regole che correggono un valore.")
        if campo == "motivo" and len(valore) > 600:
            return risposta("Il motivo può contenere al massimo 600 caratteri.")
        etichetta = campo.capitalize()
    else:
        campo, valore = "attiva", stato[1].casefold() == "riattiva"
        etichetta = "Stato"
    attuale = getattr(regola, campo)
    if valore == attuale:
        return risposta("La regola contiene già il valore richiesto.")
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "identita": identita, "creato": time.time(), "id": regola.id,
        "revisione": regola.aggiornata_il, "campi": {campo: valore},
    })
    scheda = _scheda_regola(regola.come_dizionario())
    scheda["fields"].append({
        "label": f"{etichetta} proposto",
        "value": ("Attiva" if valore else "Disattivata") if isinstance(valore, bool) else valore or "Da svuotare",
    })
    scheda["actions"] = [{
        "label": "Conferma aggiornamento regola", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma aggiornamento regola studio {nonce}",
    }]
    return risposta("Controlla la modifica proposta prima di aggiornare la regola dello studio.", scheda)


def passaggi_fascicolo_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = re.fullmatch(
        r"(?:mostra|leggi|elenca|consulta) (?:i )?passaggi(?: del software)? del fascicolo"
        r"(?: (?!pagina [0-9])(.+?))?(?: pagina ([1-9][0-9]{0,3}))?",
        question.strip().rstrip(".?!"), re.I,
    )
    if not match:
        return None

    from urllib.parse import quote

    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.passaggi_runtime import payload_passaggi

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="passaggi_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Passaggi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i passaggi del fascicolo.")
    riferimento = (match[1] or "").strip(' “„”«»"')
    corrispondenti = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(corrispondenti) != 1:
        return risposta("Indica un solo fascicolo visibile per titolo o ID.")
    fascicolo = corrispondenti[0]
    try:
        payload = payload_passaggi(fascicolo.id)
    except Exception:
        current_app.logger.exception("Lettura dei passaggi tramite Lex")
        payload = None
    if payload is None:
        return risposta("I passaggi del fascicolo non sono disponibili in questo momento.")

    pagina = int(match[2] or 1)
    per_pagina = 6
    inizio = (pagina - 1) * per_pagina
    righe = payload["passaggi"]
    blocchi = []
    for passaggio in righe[inizio:inizio + per_pagina]:
        campi = [
            {"label": "Stato", "value": passaggio["statoEtichetta"]},
            {"label": "Chiave passaggio", "value": passaggio["chiave"]},
            {"label": "Regola del software", "value": passaggio["regola"]["descrizione"] or passaggio["regola"]["id"]},
        ]
        for nome, campo in passaggio["campi"].items():
            etichetta = campo.get("etichetta") or nome
            campi.append({"label": etichetta, "value": str(campo["valore"])})
            if campo.get("valoreSoftware"):
                campi.append({"label": f"{etichetta} prima della correzione", "value": campo["valoreSoftware"]})
            if campo.get("motivoVincolo"):
                campi.append({"label": f"Vincolo · {etichetta}", "value": campo["motivoVincolo"]})
        for dato in passaggio.get("dati", []):
            etichetta = dato["etichetta"]
            if dato.get("fonte"):
                etichetta += f" · {dato['fonte']}"
            campi.append({"label": etichetta, "value": str(dato["valore"])})
        scheda = {"type": "client_card", "title": passaggio["titolo"], "fields": campi}
        note = [str(nota) for nota in passaggio.get("vincoli", [])]
        for prova in passaggio.get("prove", []):
            if prova.get("estratto"):
                note.append(" · ".join(filter(None, (prova.get("fonte"), prova["estratto"]))))
        azioni_passaggio = []
        norme = list(passaggio.get("norme", []))
        for voce in passaggio.get("regoleStudioApplicate", []):
            azioni_passaggio.append({
                "label": voce["etichetta"],
                "prompt": f"Mostra il diario della regola studio ID {voce['id']}",
            })
        for voce in passaggio.get("regoleStudioRifiutate", []):
            rifiuto = voce.get("rifiuto") or {}
            campi.append({
                "label": "Regola non applicata",
                "value": " · ".join(filter(None, (voce.get("etichetta"), rifiuto.get("motivo")))),
            })
            norme.extend(rifiuto.get("norme") or [])
            azioni_passaggio.append({
                "label": "Mostra il diario della regola non applicata",
                "prompt": f"Mostra il diario della regola studio ID {voce['id']}",
            })
        fonti = {
            norma["url"]: norma.get("norma") or norma.get("titolo")
            for norma in norme if str(norma.get("url") or "").startswith("https://")
        }
        azioni_passaggio.extend({"label": etichetta, "href": href} for href, etichetta in fonti.items() if etichetta)
        if note:
            scheda["items"] = note
        if azioni_passaggio:
            scheda["actions"] = azioni_passaggio
        blocchi.append(scheda)
    azioni = [{"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}"}]
    comando = f"Mostra i passaggi del fascicolo ID {fascicolo.id}"
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(righe) > inizio + per_pagina:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "items": azioni})
    stato = " La lettura documentale è in preparazione." if payload.get("lettura_in_preparazione") else ""
    return risposta(f"{len(righe)} passaggi per «{fascicolo.titolo}». Pagina {pagina}.{stato}", blocchi)


def correggi_passaggio_http_payload(question: str) -> dict | None:
    testo = question.strip()
    proposta = re.fullmatch(
        r"correggi (?:il )?passaggio (?:id |chiave )?([^;\s]+) del fascicolo id ([a-z0-9_-]+)"
        r"[;\n]\s*ambito\s+([^;\n]+)[;\n]\s*azione\s+([^;\n]+)(?:[;\n](.*))?",
        testo, re.I | re.S,
    )
    conferma = re.fullmatch(r"conferma correzione passaggio ([a-f0-9]{24})", testo, re.I)
    if not (proposta or conferma):
        return None

    import json
    import secrets
    import time

    from flask import g, session
    from pct.passaggi.regole_studio import AMBITI, AZIONI
    from pct.template_atti_lex_service import normalize_text
    from web.blueprints.api_v1_passaggi import salva_correzione_passaggio
    from web.services.passaggi_runtime import dati_del_fascicolo, passaggi_software, revisione_passaggio

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .fascicolo_accesso import fascicolo_accessibile

    ambito = "correzione_passaggio"

    def risposta(testo, blocco=None):
        payload = direct_answer_payload(question, testo, query_type=ambito)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Passaggi IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di correggere i passaggi.")
    identita = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if dati["identita"] != identita or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida.")
        if not fascicolo_accessibile(dati["fascicolo"]):
            return risposta("Il fascicolo richiesto non è accessibile.")
        esito = salva_correzione_passaggio(dati["fascicolo"], dati["campi"], revisione_attesa=dati["revisione"])
        result = esito[0].get_json() if isinstance(esito, tuple) else esito.get_json()
        if not result["ok"]:
            return risposta(result["errore"])
        return risposta("Regola dello studio registrata.", _scheda_regola(result["regola"], con_diario=True))

    chiave, id_fascicolo = proposta[1], proposta[2]
    if not fascicolo_accessibile(id_fascicolo):
        return risposta("Il fascicolo richiesto non è accessibile.")
    dati = dati_del_fascicolo(id_fascicolo)
    passaggio = next((p for p in passaggi_software(dati) if p.chiave == chiave), None) if dati else None
    if passaggio is None:
        return risposta("Il passaggio indicato non è più disponibile per il fascicolo.")
    campi = {"chiave": chiave}
    anteprima = []
    for chiave_opzione, testo_opzione, opzioni in (("ambito", proposta[3], AMBITI), ("azione", proposta[4], AZIONI)):
        valore = normalize_text(testo_opzione)
        codice = next((k for k, label in opzioni.items() if valore in {normalize_text(k), normalize_text(label)}), "")
        if not codice:
            return risposta(f"Indica un {chiave_opzione} disponibile: {', '.join(opzioni)}.")
        campi[chiave_opzione] = codice
        anteprima.append({"label": chiave_opzione.capitalize(), "value": opzioni[codice]})
    for riga in re.split(r"[;\n]+", (proposta[5] or "").strip()):
        if not riga:
            continue
        opzione = re.fullmatch(r"\s*(campo|valore|motivo|materia)\s*=\s*(.*?)\s*", riga, re.I)
        if not opzione or opzione[1].casefold() in campi:
            return risposta("Indica ciascun campo una sola volta nel formato «campo = valore».")
        campo, valore = opzione[1].casefold(), opzione[2]
        if len(valore) > 600:
            return risposta(f"Per {campo} indica al massimo 600 caratteri.")
        campi[campo] = valore
        if valore:
            anteprima.append({"label": campo.capitalize(), "value": valore})
    if campi["azione"] == "modifica_valore" and (campi.get("campo") not in passaggio.campi or not campi.get("valore")):
        return risposta(f"Indica un campo del passaggio e il nuovo valore. Campi disponibili: {', '.join(passaggio.campi)}.")
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "identita": identita, "creato": time.time(), "fascicolo": id_fascicolo,
        "campi": campi, "revisione": revisione_passaggio(passaggio),
    })
    return risposta("Controlla la correzione proposta. IUSENTRA applicherà i vincoli del passaggio alla conferma.", {
        "type": "client_card", "title": passaggio.titolo, "fields": anteprima,
        "actions": [{
            "label": "Conferma correzione passaggio", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma correzione passaggio {nonce}",
        }],
    })


def bozze_passaggi_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = re.fullmatch(
        r"(?:elenca|mostra|consulta) (?:le )?bozze (?:dei|per i) prossimi passi"
        r"(?: (pronte|modificate|con dati cambiati|superate))? del fascicolo"
        r"(?: (?!pagina [0-9])(.+?))?(?: pagina ([1-9][0-9]{0,3}))?",
        question.strip().rstrip(".?!"), re.I,
    )
    lettura = re.fullmatch(
        r"(?:leggi|mostra) (?:il )?testo della bozza dei prossimi passi id ([a-z0-9_-]+)"
        r" del fascicolo id ([a-z0-9_-]+)(?: parte ([1-9][0-9]{0,3}))?",
        question.strip().rstrip(".?!"), re.I,
    )
    if not (match or lettura):
        return None

    from urllib.parse import quote

    from flask import current_app, g
    from web.helpers import get_fascicoli
    from web.services.bozze_passi_runtime import payload_bozze

    from .fascicolo_accesso import fascicoli_per_riferimento

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="bozze_passaggi_fascicolo")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Bozze dei prossimi passi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le bozze del fascicolo.")
    riferimento = f"ID {lettura[2]}" if lettura else (match[2] or "").strip(' “„”«»"')
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile per titolo o ID.")
    fascicolo = fascicoli[0]
    try:
        dati = payload_bozze(fascicolo.id)
    except Exception:
        current_app.logger.exception("Lettura delle bozze dei prossimi passi tramite Lex")
        return risposta("Le bozze dei prossimi passi non sono disponibili in questo momento.")
    if lettura:
        bozza = next((voce for voce in dati["bozze"] if voce["documentoId"].casefold() == lettura[1].casefold()), None)
        if not bozza:
            return risposta("Bozza non trovata nel fascicolo.")
        return _leggi_testo_bozza_passi(fascicolo.id, bozza, int(lettura[3] or 1), risposta)
    filtri = {"pronte": "pronta", "modificate": "modificata", "con dati cambiati": "dati_cambiati", "superate": "superata"}
    filtro = (match[1] or "").casefold()
    righe = [voce for voce in dati["bozze"] if not filtro or voce["stato"] == filtri[filtro]]
    pagina = int(match[3] or 1)
    per_pagina = 6
    inizio = (pagina - 1) * per_pagina
    blocchi = []
    for voce in righe[inizio:inizio + per_pagina]:
        campi = [{"label": etichetta, "value": voce[chiave]} for chiave, etichetta in (
            ("statoEtichetta", "Stato"), ("modelloTitolo", "Modello"), ("norma", "Norma registrata"),
            ("preparataIl", "Preparata il"), ("aggiornataIl", "Aggiornata il"), ("datiCambiatiIl", "Dati cambiati il"),
        ) if voce.get(chiave)]
        for passo in voce.get("passi", []):
            if passo.get("azione"):
                campi.append({"label": "Passaggio collegato", "value": " · ".join(filter(None, (passo["azione"], passo.get("entro"))))})
        azioni = [{
            "label": "Leggi il testo della bozza",
            "prompt": f"Leggi il testo della bozza dei prossimi passi ID {voce['documentoId']} del fascicolo ID {fascicolo.id}",
        }]
        if voce.get("pdf"):
            azioni.append({"label": "Apri il PDF della bozza", "href": voce["pdf"]})
        if voce.get("apri") and utente.ha_permesso("fascicoli.scrivi"):
            azioni.append({"label": "Apri la bozza nell’editor", "href": voce["apri"]})
        blocchi.append({
            "type": "client_card", "title": voce["titolo"], "fields": campi,
            "items": [f"Da completare: {campo}" for campo in voce.get("daCompletare", [])],
            "actions": azioni,
        })
    comando = f"Mostra le bozze dei prossimi passi{' ' + filtro if filtro else ''} del fascicolo ID {fascicolo.id}"
    azioni = [{"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}"}]
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(righe) > inizio + per_pagina:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "items": azioni})
    return risposta(f"Bozze trovate per «{fascicolo.titolo}»: {len(righe)}. Pagina {pagina}.", blocchi)



def _leggi_testo_bozza_passi(fascicolo_id: str, bozza: dict, parte: int, risposta) -> dict:
    from html import unescape
    from textwrap import wrap

    from flask import current_app, g
    from pct.bozze_passi.pdf import blocchi_da_html
    from web.blueprints.api_v1_passaggi import fascicolo_bozza_passo_testo

    originale = fascicolo_bozza_passo_testo(fascicolo_id, bozza["documentoId"])
    dati = current_app.make_response(originale).get_json()
    if not dati or not dati.get("ok"):
        return risposta((dati or {}).get("errore") or "Testo della bozza non disponibile.")
    righe = []
    for _, markup, elenco in blocchi_da_html(dati["html"]):
        testo = unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", markup, flags=re.I))).strip()
        if testo:
            righe.append(("• " if elenco else "") + testo)
    if not righe:
        return risposta("Il testo modificabile della bozza è vuoto.")
    parti = wrap("\n\n".join(righe), width=4500, replace_whitespace=False, break_on_hyphens=False)
    if parte > len(parti):
        return risposta(f"Il testo della bozza occupa {len(parti)} parti.")
    azioni = []
    if bozza.get("pdf"):
        azioni.append({"label": "Apri il PDF della bozza", "href": bozza["pdf"]})
    if bozza.get("apri") and g.utente_corrente.ha_permesso("fascicoli.scrivi"):
        azioni.append({"label": "Apri la bozza nell’editor", "href": bozza["apri"]})
    comando = f"Leggi il testo della bozza dei prossimi passi ID {bozza['documentoId']} del fascicolo ID {fascicolo_id}"
    if parte > 1:
        azioni.append({"label": "Parte precedente", "prompt": f"{comando} parte {parte - 1}"})
    if parte < len(parti):
        azioni.append({"label": "Parte successiva", "prompt": f"{comando} parte {parte + 1}"})
    return risposta(f"Testo modificabile della bozza. Parte {parte} di {len(parti)}.", [{
        "type": "document_text", "title": bozza["titolo"], "text": parti[parte - 1],
        "items": [f"Da completare: {campo}" for campo in bozza.get("daCompletare", [])],
    }, {"type": "actions", "items": azioni}])


def modifica_testo_bozza_passi_http_payload(question: str) -> dict | None:
    proposta = re.fullmatch(
        r"sostituisci nella bozza dei prossimi passi id ([a-z0-9_-]+) del fascicolo id ([a-z0-9_-]+)"
        r" il testo «([^»]{1,1200})» con «([^»]{0,1200})»", question.strip(), re.I,
    )
    conferma = re.fullmatch(r"conferma sostituzione testo bozza ([a-f0-9]{24})", question.strip(), re.I)
    if not (proposta or conferma):
        return None

    import json
    import secrets
    import time
    from hashlib import sha256
    from html import escape, unescape

    from flask import current_app, g, session
    from pct.bozze_passi.sanifica import sanifica_testo_bozza
    from web.blueprints.api_v1_passaggi import _bozza_accessibile, salva_testo_bozza_passo

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    ambito = "sostituzione_testo_bozza"

    def risposta(testo, blocco=None):
        payload = direct_answer_payload(question, testo, query_type=ambito)
        if blocco:
            payload["lex_unified_chat"] = {"engine": "Bozze dei prossimi passi IUSENTRA", "renderer_blocks": [blocco]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di modificare il testo della bozza.")
    identita = [str(utente.id), session.get("tenant_slug")]
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].casefold())
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            if dati["identita"] != identita or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è più valida.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida.")
        esito = salva_testo_bozza_passo(
            dati["fascicolo"], dati["documento"], {"html": dati["html"]}, revisione_attesa=dati["revisione"],
        )
        risultato = current_app.make_response(esito).get_json()
        if not risultato["ok"]:
            return risposta(risultato["errore"])
        return risposta("Testo della bozza aggiornato e PDF rigenerato.", {
            "type": "actions", "items": [{
                "label": "Leggi il testo aggiornato",
                "prompt": f"Leggi il testo della bozza dei prossimi passi ID {dati['documento']} del fascicolo ID {dati['fascicolo']}",
            }],
        })

    documento_id, fascicolo_id, prima, dopo = proposta.groups()
    voce = _bozza_accessibile(fascicolo_id, documento_id, scrittura=True)
    if voce is None:
        return risposta("Bozza non trovata o non accessibile in scrittura.")
    if prima == dopo:
        return risposta("Il nuovo testo coincide con quello da sostituire.")
    segmenti = re.split(r"(<[^>]+>)", sanifica_testo_bozza(voce.testo_html))
    occorrenze = sum(unescape(testo).count(prima) for testo in segmenti[::2])
    if occorrenze != 1:
        return risposta("Indica un passaggio di testo continuo che compaia una sola volta nella bozza.")
    for indice in range(0, len(segmenti), 2):
        testo = unescape(segmenti[indice])
        if prima in testo:
            segmenti[indice] = escape(testo.replace(prima, dopo, 1))
            break
    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "identita": identita, "creato": time.time(), "fascicolo": fascicolo_id, "documento": documento_id,
        "revisione": sha256(voce.testo_html.encode()).hexdigest(), "html": "".join(segmenti),
    })
    return risposta("Controlla la sostituzione prima di salvare la bozza.", {
        "type": "client_card", "title": voce.titolo,
        "fields": [{"label": "Testo attuale", "value": prima}, {"label": "Testo proposto", "value": dopo or "Da rimuovere"}],
        "actions": [{
            "label": "Conferma sostituzione nella bozza", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma sostituzione testo bozza {nonce}",
        }],
    })
