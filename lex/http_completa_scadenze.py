"""Conferma unica di un elenco esplicito di scadenze."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento, fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload

_AMBITO = "completamento_scadenze"
_INIZIO = r"(?:completa|chiudi)\s+(?:le\s+)?scadenze\s+"
_RICHIESTA = re.compile(
    _INIZIO + r"(?:(scadute)\s+)?(?:ID\s+)?([\w,-]+(?:\s*,\s*(?:ID\s+)?[\w-]+)*)"
    r"(?:\s+(?:del fascicolo|della pratica)\s+([^;]+?))?"
    r"(?:\s*;\s*nota\s+(.+))?[.!?]?",
    re.I,
)
_CONFERMA = re.compile(r"conferma completamento scadenze ([a-f0-9]{24})", re.I)


def completa_scadenze_http_payload(question: str, fascicolo_id: str = "", *, domanda_originale: str = "") -> dict | None:
    testo = question.strip()
    conferma = _CONFERMA.fullmatch(testo.rstrip(".!?"))
    domanda = _RICHIESTA.fullmatch(testo)
    if not (conferma or domanda or re.match(_INIZIO, testo, re.I)):
        return None

    from flask import current_app, g, session
    from pct.ora_italiana import oggi_roma
    from pct.scadenze_stato import esito_udienza_da_registrare, scaduta_da_chiudere
    from pct.scadenziario import StatoTermine
    from pct.scadenziario_sql_writer import ScadenziarioConflict
    from web.helpers import get_fascicoli, get_scadenziario
    from web.services.scadenza_data_manuale import revisione_scadenza
    from .http_completa_scadenza import _identita_fascicolo

    def risposta(messaggio: str, blocchi=()) -> dict:
        payload = direct_answer_payload(domanda_originale or question, messaggio, query_type="completa_scadenze")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "scadenziario.scrivi")):
        return risposta("Il profilo attivo non consente di completare scadenze.")
    studio = session.get("tenant_slug")
    gestore = get_scadenziario()

    def seleziona(ids, pratica_id, solo_scadute=False):
        oggi = oggi_roma() if solo_scadute else None
        voci = []
        for sid in ids:
            voce = gestore.get(sid)
            if not voce or (pratica_id and voce.id_fascicolo != pratica_id):
                raise ValueError("Almeno una delle scadenze non è disponibile con questi riferimenti.")
            pratica = None
            if voce.id_fascicolo:
                if not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(voce.id_fascicolo):
                    raise ValueError("Almeno una delle scadenze non è disponibile con questi riferimenti.")
                pratica = get_fascicoli().get(voce.id_fascicolo)
                if not pratica:
                    raise ValueError("Almeno una delle scadenze non è disponibile con questi riferimenti.")
            if voce.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
                raise ValueError("Almeno una scadenza è già chiusa o attende approvazione.")
            if esito_udienza_da_registrare(voce, oggi):
                raise ValueError("La selezione comprende un’udienza passata. Registra il suo esito.")
            if solo_scadute:
                if not voce.data_scadenza or str(voce.data_scadenza)[:10] >= oggi.isoformat():
                    raise ValueError("La selezione comprende una scadenza che non è ancora scaduta.")
                if not scaduta_da_chiudere(voce, oggi):
                    raise ValueError("La selezione comprende una voce che non risulta da chiudere.")
            voci.append((voce, pratica))
        return voci

    def snapshot(voci):
        return {voce.id: [revisione_scadenza(voce), _identita_fascicolo(pratica) if pratica else []]
                for voce, pratica in voci}

    if conferma:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        scaduta = "La conferma non è più valida. Riapri la proposta."
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                    or time.time() - proposta["creato"] > TTL):
                return risposta(scaduta)
            percorso.unlink()
        except FileNotFoundError:
            return risposta(scaduta)
        ids = proposta["ids"]
        solo_scadute = proposta.get("solo_scadute", False)
        try:
            if snapshot(seleziona(ids, proposta["fascicolo"], solo_scadute)) != proposta["revisioni"]:
                return risposta("La selezione è cambiata. Riapri la proposta.")
            if solo_scadute:
                from pct.controllo_studio.completamento import completa_scadute
                from web.helpers import _cfg, _studio_db

                risultato = completa_scadute(_studio_db("SCADENZIARIO_DB"), _cfg("SCADENZIARIO_DB"), ids,
                                             attore=str(utente.username))
            else:
                gestore.completa_selezionate(ids, note=proposta["nota"])
        except (ScadenziarioConflict, ValueError, KeyError):
            return risposta("La selezione è cambiata o non è più disponibile. Riapri la proposta.")
        except RuntimeError as exc:
            return risposta(str(exc))
        runtime = current_app.extensions["core_runtime"]
        if solo_scadute:
            runtime["audit"]("scadenze.completamento_collettivo", "scadenziario", risultato["operazione_id"],
                             dettagli=json.dumps({"adempimento_confermato": True, **risultato}, ensure_ascii=False))
        for sid in ([] if solo_scadute else ids):
            runtime["audit"]("scadenziario.completa", "scadenza", sid, dettagli="bulk")
        runtime["sync_pubblica"]("modifica", "scadenze", "bulk")
        messaggio = f"{len(risultato['completate']) if solo_scadute else len(ids)} scadenze segnate come completate."
        if solo_scadute and not risultato["mirror_allineato"]:
            messaggio += " Salvataggio SQL riuscito. La copia di archivio va riallineata."
        return risposta(messaggio, [{
            "type": "actions", "title": "Scadenziario",
            "items": [{"label": "Apri lo Scadenziario", "href": "/scadenziario?vista=completate"}],
        }])

    if not domanda:
        return risposta("Indica gli ID delle scadenze separati da virgola, seguito dal fascicolo se necessario.")
    tipo, riferimenti, fascicolo, nota_raw = domanda.groups()
    solo_scadute = bool(tipo)
    ids = list(dict.fromkeys(re.sub(r"^ID\s+", "", valore.strip(), flags=re.I)
                            for valore in riferimenti.split(",")))
    limite = 10000 if solo_scadute else 50
    minimo = 1 if solo_scadute else 2
    if not minimo <= len(ids) <= limite or not all(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", sid) for sid in ids):
        return risposta(f"Indica da {minimo} a {limite} ID distinti di scadenze, separati da virgola.")
    if solo_scadute and nota_raw:
        return risposta("Il completamento collettivo delle scadute registra automaticamente una nota di adempimento.")
    pratica_id = ""
    if fascicolo or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), (fascicolo or "").strip(' “„”«»"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il RG con l’ufficio giudiziario.")
        pratica_id = candidati[0].id
    try:
        voci = seleziona(ids, pratica_id, solo_scadute)
    except ValueError as exc:
        return risposta(str(exc))
    nota = (nota_raw or "").strip()
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, {
        "utente": str(utente.id), "studio": studio, "creato": time.time(),
        "ids": ids, "fascicolo": pratica_id, "revisioni": snapshot(voci), "nota": nota, "solo_scadute": solo_scadute,
    })
    blocchi = []
    for voce, pratica in voci[:20] if solo_scadute else voci:
        campi = [("ID", voce.id), ("Data", voce.data_scadenza), ("Stato", voce.stato.value),
                 ("R.G.", pratica.rg_completo if pratica else ""), ("Ufficio giudiziario", pratica.tribunale if pratica else "")]
        blocchi.append({
            "type": "client_card", "title": voce.titolo, "url": f"/scadenziario/{quote(str(voce.id), safe='')}",
            "fields": [{"label": label, "value": valore} for label, valore in campi if valore],
        })
    blocchi.append({"type": "actions", "title": "Scadenziario", "items": [{
        "label": "Conferma che le scadenze sono state adempiute" if solo_scadute else "Conferma completamento scadenze", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma completamento scadenze {nonce}",
    }]})
    messaggio = f"Verifica le {len(ids)} scadenze prima di completarle."
    if solo_scadute and len(voci) > 20:
        messaggio += " Sono mostrate le prime 20 voci della selezione."
    if nota:
        messaggio += f" Nota da aggiungere a tutte: {nota}"
    return risposta(messaggio, blocchi)
