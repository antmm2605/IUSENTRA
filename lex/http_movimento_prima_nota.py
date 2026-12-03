"""Compila il modulo nativo per registrare un movimento manuale."""
from __future__ import annotations

import json
import re
import secrets
import time
from datetime import date, datetime
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?P<azione>registra|aggiungi|prepara(?:mi)?)\s+(?:(?:un|una)\s+)?"
    r"(?P<tipo>incasso|pagamento|movimento)\s+in\s+prima nota\b", re.I,
)
_CONFERMA = re.compile(r"conferma registrazione prima nota ([a-f0-9]{24})", re.I)
_AMBITO = "registrazione_prima_nota"
_DATI = re.compile(
    r"\s+(?:di\s+)?(?:€\s*)?([0-9]{1,10}(?:[.,][0-9]{1,2})?)\s*(?:euro|€)?"
    r"\s+(?:il|del)\s+(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})(.*)",
    re.I,
)
_CAMPO = re.compile(
    r'\s+(metodo|categoria|causale|controparte|documento)\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)',
    re.I,
)
_ESEMPIO = (
    "Indica importo e data. Puoi aggiungere metodo, categoria, causale, controparte e documento tra virgolette. "
    "Per esempio «Prepara un pagamento in Prima nota di 45,50 euro il 21/10/2026 "
    "categoria “spese di studio” metodo “banca” causale “Cancelleria”»."
)


def movimento_prima_nota_http_payload(question: str) -> dict | None:
    inizio = _RICHIESTA.match(question)
    conferma = _CONFERMA.fullmatch(question.strip().rstrip(".!?"))
    if not (inizio or conferma):
        return None

    from flask import current_app, g, session
    from web.services.react_prima_nota_bridge import opzioni_prima_nota

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="movimento_prima_nota")

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(f"fatturazione.{azione}") for azione in ("leggi", "scrivi")):
        return risposta("Il profilo attivo non consente di registrare movimenti in Prima nota.")
    if conferma:
        nonce = conferma[1].casefold()
        percorso = percorso_conferma(_AMBITO, nonce)
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la registrazione.")
            runtime = current_app.extensions["core_runtime"]
            registro = runtime["get_prima_nota"]()
            if proposta["revisione"] is not None:
                comandi = {"command_key": nonce, "expected_revision": proposta["revisione"]}
            else:
                percorso.unlink()
                comandi = {}
            movimento = registro.registra(**comandi, **proposta["campi"], creato_da=utente.username)
            if comandi:
                registro.confirm_audit(movimento.id)
                percorso.unlink(missing_ok=True)
            elif audit := runtime.get("audit"):
                audit("prima_nota.registrato", "prima_nota", movimento.id, dettagli=movimento.tipo)
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la registrazione.")
        except ValueError as exc:
            return risposta(str(exc))
        return risposta(f"Movimento registrato in Prima nota. ID {movimento.id}.")
    tipo = inizio["tipo"].upper()
    coda = question[inizio.end():].rstrip().rstrip(".!?").rstrip()
    dati = _DATI.fullmatch(coda)
    if tipo == "MOVIMENTO" or not dati:
        return risposta(_ESEMPIO)
    importo, giorno, campi = dati.groups()
    if not any(cifre in importo for cifre in "123456789"):
        return risposta("Indica un importo positivo.")
    try:
        giorno = (datetime.strptime(giorno, "%d/%m/%Y").date() if "/" in giorno else date.fromisoformat(giorno)).isoformat()
    except ValueError:
        return risposta("Indica una data valida per il movimento.")

    bozza = {"tipo": tipo, "data": giorno, "importo": importo.replace(".", ",")}
    opzioni = opzioni_prima_nota()
    scelte = {"categoria": opzioni["categorieIncasso" if tipo == "INCASSO" else "categoriePagamento"], "metodo": opzioni["metodi"]}
    while campi:
        voce = _CAMPO.match(campi)
        if not voce:
            return risposta(_ESEMPIO)
        chiave = voce[1].casefold()
        valore = (voce[2] or voce[3] or voce[4]).strip()
        if chiave in bozza or not valore or len(valore) > 250:
            return risposta("Indica ciascun campo una sola volta, con un valore da 1 a 250 caratteri.")
        if chiave in scelte:
            selezione = next((o["value"] for o in scelte[chiave] if valore.casefold() in
                              {o["value"].casefold(), o["label"].casefold()}), "")
            if not selezione:
                ammessi = ", ".join(o["label"] for o in scelte[chiave])
                return risposta(f"Valore di {chiave} assente tra le opzioni del registro. Scegli tra {ammessi}.")
            valore = selezione
        bozza[chiave] = valore
        campi = campi[voce.end():]

    azioni = [{"label": "Apri il modulo del movimento", "href": f"/prima-nota#nuovo-movimento?{urlencode(bozza)}"}]
    blocchi = []
    testo = "Ho preparato il movimento. Verifica i dati nel modulo della Prima nota e premi Registra."
    if inizio["azione"].casefold() in {"registra", "aggiungi"} and "categoria" in bozza:
        registro = current_app.extensions["core_runtime"]["get_prima_nota"]()
        campi_registro = {**bozza, "importo": float(bozza["importo"].replace(",", ".")),
                          "metodo": bozza.get("metodo", "banca")}
        campi_registro["documento_riferimento"] = campi_registro.pop("documento", "")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"utente": str(utente.id), "studio": session.get("tenant_slug"),
                                       "creato": time.time(), "campi": campi_registro,
                                       "revisione": registro.write_protocol["revision"]})
        azioni.insert(0, {"label": "Conferma la registrazione in Prima nota", "kind": "mutation",
                           "requires_confirmation": True, "prompt": f"Conferma registrazione Prima nota {nonce}"})
        blocchi.append({"type": "client_card", "title": tipo.capitalize(), "fields": [
            {"label": chiave.capitalize(), "value": valore}
            for chiave, valore in {**bozza, "metodo": campi_registro["metodo"]}.items()
        ]})
        testo = "Controlla i dati e conferma la registrazione del movimento."
    payload = risposta(testo)
    payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": [
        *blocchi, {"type": "actions", "title": "Movimento di Prima nota", "items": azioni},
    ]}
    return payload
