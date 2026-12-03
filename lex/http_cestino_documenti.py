"""Lettura e operazioni del cestino del fascicolo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda
from .http_documento_cliente import _titoli

_QUOTATO = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_AZIONE = re.compile(
    rf'(?P<azione>ripristina|sposta nel cestino|cestina|elimina definitivamente|cancella definitivamente) (?:il )?documento (?P<nome>{_QUOTATO}|id [a-z0-9_-]+)'
    r'(?: (?:dal|nel) cestino)?(?: (?:del|nel|dal) fascicolo (?P<fascicolo>.+?))?', re.I,
)
_LISTA = re.compile(
    r'(?:mostra(?:mi)? |elenca )?(?:il )?cestino (?:dei documenti|del fascicolo)'
    r'(?: (?:del fascicolo )?(?!pagina [1-9][0-9]{0,4}$)(?P<fascicolo>.+?))?(?: pagina (?P<pagina>[1-9][0-9]{0,4}))?', re.I,
)
_CONFERMA = re.compile(r"conferma operazione cestino ([a-f0-9]{24})", re.I)
_AMBITO = "cestino_documenti"
_AZIONI = {
    "ripristina": ("ripristina_documento", "Ripristina documento"),
    "cestina": ("elimina_documento", "Sposta nel cestino"),
    "sposta nel cestino": ("elimina_documento", "Sposta nel cestino"),
    "elimina definitivamente": ("elimina_documento_definitivamente", "Elimina definitivamente"),
    "cancella definitivamente": ("elimina_documento_definitivamente", "Elimina definitivamente"),
}


def cestino_documenti_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _AZIONE.fullmatch(testo)
    lista = _LISTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or lista or conferma):
        return None

    from pct.fascicoli import revisione_cestino_documento
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import _date_label_optional

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare il cestino del fascicolo.")
    if not lista and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di modificare il cestino dei documenti.")

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            comando = proposta.get("azione") or ("ripristina" if proposta.get("ripristina") else "cestina")
            endpoint, _ = _AZIONI[comando]
            esito = current_app.make_response(current_app.view_functions[endpoint](
                proposta["fascicolo"], proposta["documento"], proposta=proposta,
            )).get_json() or {}
            return risposta(esito.get("messaggio") or "Il gestionale non ha completato l’operazione.")

        riferimento = (lista or richiesta)["fascicolo"] or ""
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento.strip(' “”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        cestino = fascicolo.documenti_cestino
        if lista:
            link = f"/documenti?scope=cestino&fascicolo={quote(str(fascicolo.id), safe='')}"
            fonte = {"type": "actions", "title": "Cestino del fascicolo", "items": [
                {"label": "Apri il cestino in IUSENTRA", "href": link},
            ]}
            if not cestino:
                return risposta(f"Il cestino del fascicolo «{fascicolo.titolo}» è vuoto.", [fonte])
            pagina = int(lista["pagina"] or 1)
            pagine = (len(cestino) + 19) // 20
            if pagina > pagine:
                return risposta(f"Il cestino ha {pagine} pagine.", [fonte])
            ordinati = sorted(cestino, key=lambda doc: (doc.eliminato_il, doc.id), reverse=True)
            schede = [_scheda(doc.nome, [
                ("ID documento", doc.id), ("Eliminato il", _date_label_optional(doc.eliminato_il)),
                ("Eliminato da", doc.eliminato_da), ("Note", doc.note),
            ]) for doc in ordinati[(pagina - 1) * 20:pagina * 20]]
            conteggio = "1 documento" if len(cestino) == 1 else f"{len(cestino)} documenti"
            return risposta(f"Nel cestino di «{fascicolo.titolo}» trovi {conteggio}. Pagina {pagina} di {pagine}.",
                            [*schede, fonte])

        comando = richiesta["azione"].casefold()
        endpoint, azione = _AZIONI[comando]
        nome = richiesta["nome"]
        per_id = nome.lower().startswith("id ")
        valore = (nome[3:] if per_id else nome[1:-1]).strip().casefold()
        candidati = [doc for doc in (fascicolo.documenti if endpoint == "elimina_documento" else cestino)
                     if valore in ({doc.id.casefold()} if per_id else {titolo.casefold() for titolo in _titoli(doc)})]
        if len(candidati) != 1:
            return risposta("Indica un solo documento nella sezione richiesta. Se il nome è ambiguo, usa l’ID.")
        doc = candidati[0]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                       "fascicolo": str(fascicolo.id), "documento": str(doc.id), "azione": comando,
                       "revisione": revisione_cestino_documento(doc)})
        scheda = _scheda(azione, [("Fascicolo", fascicolo.titolo), ("Documento", doc.nome), ("ID documento", doc.id)])
        scheda["actions"] = [{"label": f"Conferma {azione.lower()}", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma operazione cestino {nonce}"}]
        messaggio = "Verifica il documento e conferma l’operazione."
        if endpoint == "elimina_documento_definitivamente":
            messaggio = "L’eliminazione è definitiva. Verifica documento e fascicolo prima di confermare."
        return risposta(messaggio, [scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Operazione sul cestino da Lex non riuscita")
        return risposta("Il gestionale non ha completato l’operazione sul cestino.")
