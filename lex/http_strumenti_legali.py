"""Catalogo, campi e calcoli della suite Strumenti Forensi in Lex."""
from __future__ import annotations

import json
import re
from urllib.parse import urlencode

from .formatting.ui_payloads import direct_answer_payload

_CATALOGO = re.compile(
    r"(?:mostra|elenca|consulta|cerca) (?:i )?(?:calcolatori|strumenti forensi)(?: legali)?"
    r"(?: (categoria|cerca|per) ([^\r\n]{1,180}?))?[.!?]?", re.I,
)
_CAMPI = re.compile(r"(?:mostra|elenca) (?:i )?campi del calcolatore ([^\r\n]{1,180}?)[.!?]?", re.I)
_CALCOLO = re.compile(r"(?:usa|esegui) (?:il )?calcolatore ([a-z0-9_]+) con dati (\{.*\})", re.I | re.S)
_CALCOLO_CAMPI = re.compile(r"(?:usa|esegui) (?:il )?calcolatore (.{1,180}?) con campi (.+)", re.I | re.S)



def strumenti_legali_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip()
    catalogo = _CATALOGO.fullmatch(testo)
    campi = _CAMPI.fullmatch(testo)
    calcolo = _CALCOLO.fullmatch(testo)
    calcolo_campi = _CALCOLO_CAMPI.fullmatch(testo)
    if not (catalogo or campi or calcolo or calcolo_campi):
        return None

    from flask import current_app, g
    from pct.strumenti_legali import GestioneStrumentiLegali
    from pct.template_atti_lex_service import normalize_text
    from web.blueprints.api_v1_react import strumenti_legali_calcola_react, strumenti_legali_react

    def risposta(messaggio, blocchi=None):
        payload = direct_answer_payload(question, messaggio, query_type="strumenti_legali")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Strumenti Forensi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not g.get("utente_corrente"):
        return risposta("Accedi allo studio per utilizzare i calcolatori.")

    if catalogo:
        voci = GestioneStrumentiLegali.catalogo_moduli()
        filtro, valore = catalogo.groups()
        if valore:
            chiave = normalize_text(valore)
            if filtro.casefold() == "categoria":
                voci = [voce for voce in voci if normalize_text(voce["categoria"]) == chiave]
            else:
                termini = chiave.split()
                voci = [
                    voce for voce in voci if termini and all(termine in normalize_text(" ".join((
                        voce["id"], voce["title"], voce.get("subtitle", ""), voce["categoria"],
                    ))) for termine in termini)
                ]
        if not voci:
            return risposta("Nessuno strumento corrisponde alla ricerca nel catalogo.")
        categorie = {}
        for voce in voci:
            categorie.setdefault(voce["categoria"], []).append(voce)
        blocchi = [{
            "type": "actions", "title": categoria, "items": [
                {"label": voce["title"], "href": _href(voce["id"])} if voce.get("componente") else
                {"label": voce["title"], "prompt": f"Mostra i campi del calcolatore {voce['id']}"}
                for voce in strumenti
            ],
        } for categoria, strumenti in categorie.items()]
        return risposta(f"Strumenti trovati {len(voci)}.", blocchi)

    codice = (campi or calcolo or calcolo_campi)[1].casefold()
    strumenti = strumenti_legali_react().get_json()["strumenti"] if campi or calcolo_campi else []
    if campi or calcolo_campi:
        nome = normalize_text(codice)
        trovati = [voce for voce in strumenti if nome in {normalize_text(voce["id"]), normalize_text(voce["title"])}]
        if len(trovati) != 1 or not trovati[0]["campi"]:
            return risposta("Indica il nome o il codice di un solo calcolatore del catalogo.")
        voce = trovati[0]
        codice = voce["id"]

    if campi:
        dati_iniziali = {campo["name"]: campo["value"] for campo in voce["campi"]}
        campi_scheda = [
            {"label": campo["label"], "value": campo["name"] + (
                " · Opzioni " + ", ".join(opzione["value"] for opzione in campo["options"])
                if campo.get("options") else ""
            )} for campo in voce["campi"]
        ]
        return risposta(f"Campi del calcolatore {voce['title']}. Compila i dati e chiedi di eseguire il calcolo.", [
            {"type": "client_card", "title": voce["title"], "fields": campi_scheda},
            {"type": "actions", "items": [
                {"label": "Apri il calcolatore", "href": _href(codice)},
                {"label": "Usa i valori iniziali", "prompt": f"Usa il calcolatore {codice} con dati " +
                 json.dumps(dati_iniziali, ensure_ascii=False)},
            ]},
        ])

    if calcolo_campi:
        try:
            dati = _compila_campi(voce["campi"], calcolo_campi[2])
        except ValueError as exc:
            return risposta(str(exc))
    else:
        try:
            dati = json.loads(calcolo[2])
        except ValueError:
            return risposta("I dati del calcolatore devono essere un oggetto JSON valido.")
    esito = current_app.make_response(
        strumenti_legali_calcola_react(dati_operazione={"tool": codice, "dati": dati}),
    ).get_json()
    if not esito.get("ok"):
        return risposta(esito["errore"])
    risultato = esito["result"]
    voce = next((voce for voce in GestioneStrumentiLegali.catalogo_moduli() if voce["id"] == codice), None)
    titolo = voce["title"] if voce else codice
    campi_risultato = [
        {"label": re.sub(r"(?<=[a-z])(?=[A-Z])", " ", chiave).replace("_", " ").capitalize(),
         "value": ("Sì" if valore else "No") if isinstance(valore, bool) else str(valore)}
        for chiave, valore in risultato.items()
        if isinstance(valore, (str, int, float)) and valore != "" and chiave != "generatedAt"
    ]
    blocchi = [{"type": "client_card", "title": titolo, "fields": campi_risultato}] if campi_risultato else []
    azioni = [{"label": "Apri il calcolatore", "href": _href(codice)}]
    from web.blueprints.api_v1_react import _scadenziario_can_write
    from .fascicolo_accesso import fascicolo_accessibile

    fid = ""
    if fascicolo_id and g.utente_corrente.ha_permesso("fascicoli.leggi"):
        fid = fascicolo_accessibile(fascicolo_id)
    legame = f" nel fascicolo ID {fid}" if fid else ""
    if _scadenziario_can_write() and (not fascicolo_id or fid):
        for indice, proposta in enumerate(risultato.get("scadenze_proposte") or [], 1):
            azioni.append({
                "label": f"Prepara scadenza · {proposta.get('titolo', 'Termine')} · {proposta.get('data', '')}",
                "prompt": f"Prepara la scadenza {indice} del calcolatore {codice}{legame} con dati " +
                          json.dumps(dati, ensure_ascii=False),
            })
    blocchi.extend([
        {"type": "document_text", "title": "Risultato completo e fonti",
         "text": json.dumps(risultato, ensure_ascii=False, indent=2)},
        {"type": "actions", "items": azioni},
    ])
    return risposta(f"Calcolo completato. {titolo}.", blocchi)



def _compila_campi(campi, testo):
    from pct.template_atti_lex_service import normalize_text

    dati = {}
    for segmento in testo.split(";"):
        chiave, separatore, valore = segmento.partition("=")
        if not separatore or not valore.strip():
            raise ValueError("Indica i campi nel formato Nome campo=valore, separandoli con un punto e virgola.")
        nome = normalize_text(chiave)
        candidati = [campo for campo in campi if nome in {normalize_text(campo["name"]), normalize_text(campo["label"])}]
        if len(candidati) != 1:
            raise ValueError(f"Campo non riconosciuto o ambiguo: «{chiave.strip()}». Consulta i campi del calcolatore.")
        campo = candidati[0]
        if campo["name"] in dati:
            raise ValueError(f"Indica il campo «{campo['label']}» una sola volta.")
        valore = valore.strip()
        opzioni = campo.get("options") or []
        if opzioni:
            chiave_opzione = normalize_text(valore)
            trovate = {opzione["value"] for opzione in opzioni if chiave_opzione in {
                normalize_text(opzione["value"]), normalize_text(opzione["label"]),
            }}
            if len(trovate) != 1:
                raise ValueError(f"Scegli un’opzione prevista per «{campo['label']}».")
            valore = trovate.pop()
        dati[campo["name"]] = valore
    return dati


def _href(codice: str) -> str:
    return "/strumenti-legali/?" + urlencode({"tool": codice}) + "#funzione-operativa"


_SCADENZA = re.compile(
    r"prepara (?:la )?scadenza ([1-9][0-9]{0,2}) del calcolatore ([a-z0-9_]+)"
    r"(?: nel fascicolo id ([a-z0-9_-]+))? con dati (\{.*\})", re.I | re.S,
)
_CONFERMA_SCADENZA = re.compile(r"conferma scadenza da calcolatore ([a-f0-9]{24})", re.I)
_AMBITO_SCADENZA = "scadenza_da_calcolatore"


def scadenza_strumenti_legali_http_payload(question: str) -> dict | None:
    proposta = _SCADENZA.fullmatch(question.strip())
    conferma = _CONFERMA_SCADENZA.fullmatch(question.strip())
    if not (proposta or conferma):
        return None

    import secrets
    import time
    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.blueprints.api_v1_react import (
        _scadenziario_can_write, strumenti_legali_calcola_react, strumenti_legali_scadenza_react,
    )
    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .fascicolo_accesso import fascicolo_accessibile

    def risposta(testo, azioni=None):
        payload = direct_answer_payload(question, testo, query_type=_AMBITO_SCADENZA)
        if azioni:
            payload["lex_unified_chat"] = {"engine": "Strumenti Forensi IUSENTRA", "renderer_blocks": [
                {"type": "actions", "items": azioni},
            ]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not _scadenziario_can_write():
        return risposta("Il profilo attivo non consente di scrivere nello scadenziario.")
    contesto = [str(utente.id), session.get("tenant_slug")]

    def fascicolo_valido(fid):
        return not fid or (utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(fid))

    if conferma:
        percorso = percorso_conferma(_AMBITO_SCADENZA, conferma[1].casefold())
        with FileLock(str(percorso.with_suffix(".lock"))):
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            if not fascicolo_valido(dati["richiesta"]["id_fascicolo"]):
                return risposta("Il fascicolo indicato non è accessibile.")
            esito = current_app.make_response(strumenti_legali_scadenza_react(
                dati_operazione=dati["richiesta"], proposta_attesa=dati["proposta"],
            )).get_json()
            if not esito.get("ok"):
                return risposta(esito.get("errore") or "Scadenza non creata.")
            percorso.unlink()
        return risposta(esito["messaggio"], [{"label": "Apri la scadenza", "href": esito["href"]}])

    indice, tool, fid, raw = proposta.groups()
    if not fascicolo_valido(fid):
        return risposta("Il fascicolo indicato non è accessibile.")
    try:
        valori = json.loads(raw)
    except ValueError:
        return risposta("Indica i dati del calcolatore come oggetto JSON valido.")
    richiesta = {"tool": tool.casefold(), "dati": valori, "indice": int(indice) - 1, "id_fascicolo": fid or ""}
    calcolo = current_app.make_response(strumenti_legali_calcola_react(dati_operazione=richiesta)).get_json()
    if not calcolo.get("ok"):
        return risposta(calcolo["errore"])
    proposte = calcolo["result"].get("scadenze_proposte") or []
    if richiesta["indice"] >= len(proposte):
        return risposta("Il calcolo non propone la scadenza indicata.")
    voce = proposte[richiesta["indice"]]
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO_SCADENZA, nonce, {
        "contesto": contesto, "creato": time.time(), "richiesta": richiesta, "proposta": voce,
    })
    legame = ""
    if fid:
        from web.helpers import get_fascicoli

        fascicolo = get_fascicoli().get(fid)
        if not fascicolo:
            return risposta("Il fascicolo indicato non è accessibile.")
        legame = f" nel fascicolo «{fascicolo.titolo}» (ID {fid})"
    return risposta(f"Verifica la scadenza «{voce['titolo']}» del {voce['data']}{legame} prima di salvarla.", [{
        "label": "Conferma scadenza da calcolatore", "prompt": f"Conferma scadenza da calcolatore {nonce}",
    }])
