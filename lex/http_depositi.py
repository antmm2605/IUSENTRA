"""Lettura di depositi e ricevute già registrati nel fascicolo."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from textwrap import wrap
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|leggi|quali sono|qual [èe])\s+"
    r"(?:(?:lo\s+)?stato\s+(?:dei|del)\s+|(?:i|gli|il|le)\s+)?"
    r"(?:(ricevute)(?:\s+(?:dei|del)\s+deposit[io])?|deposit[io])"
    r"(?:\s+(pct|telematic[io]))?"
    r"(?:\s+(?:con\s+)?id\s+([^\s]+))?\s+del fascicolo"
    r"(?:\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_ESITO_MANUALE = re.compile(
    r"\s*(?:registra|annota|prepara)\s+(?:(?:un|l['’])\s*)?esito(?: manuale)?\s+(?:di|del) deposito"
    r"(?: pct| telematico)?\s+(?:per |dell['’])?atto\s+(.+?)\s+(?:con )?stato\s+(.+?)"
    r'(?:\s+con (?:nota|messaggio)\s+("[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_RETTIFICA_ESITO = re.compile(
    r"\s*(?:correggi|rettifica|aggiorna)\s+(?:lo )?stato del deposito(?: pct| telematico)?"
    r"\s+(?:con )?id ([a-z0-9_-]+)\s+(?:a|in|su)\s+(.+?)"
    r'(?:\s+con (?:nota|messaggio)\s+("[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»))?'
    r"\s+(?:nel|del) fascicolo\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_RICEVUTA = re.compile(
    r"\s*(leggi|mostra(?:mi)?|apri|scarica)\s+"
    r'(?:(?:l[’\']|un )?allegato\s+("[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)\s+della\s+|(?:la )?)'
    r"ricevuta\s+"
    r"(?:di )?(accettazione pec|(?:avvenuta )?consegna|controlli(?: automatici)?|cancelleria|conferma deposito)"
    r"\s+del deposito(?: pct| telematico)?\s+(?:(?:con )?id |busta )([^\s]+)"
    r"\s+del fascicolo(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[?!]?\s*$",
    re.I,
)
_FASI_RICEVUTA = {
    "accettazione pec": ("accettazione", "ricevuta_accettazione"),
    "avvenuta consegna": ("consegna", "ricevuta_consegna"),
    "consegna": ("consegna", "ricevuta_consegna"),
    "controlli automatici": ("controlli", "ricevuta_controlli_automatici"),
    "controlli": ("controlli", "ricevuta_controlli_automatici"),
    "cancelleria": ("cancelleria", "ricevuta_cancelleria"),
    "conferma deposito": ("cancelleria", "ricevuta_cancelleria"),
}
_PER_PAGINA = 6

_AMBITO_ESITO = "esito_manuale_deposito"
_CONFERMA_ESITO = re.compile(r"conferma esito manuale deposito ([a-f0-9]{24})", re.I)


def _conferma_esito_deposito(nonce: str, utente, gestore, risposta) -> dict:
    from flask import current_app, session
    from pct.condivisione import RuoloCondivisione
    from pct.fascicoli_sql_writer import FascicoloConcurrentUpdate
    from web.services.correlazioni_ricevute_archivio import depositi_da_archivio
    from web.services.deposito_route_helpers import deposito_modificabile_manualmente, manual_deposito_payload

    from .http_completa_scadenza import _identita_fascicolo

    percorso = percorso_conferma(_AMBITO_ESITO, nonce)
    non_valida = "La conferma non è più valida. Riapri la proposta."
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return risposta(non_valida)
    if proposta["contesto"] != [str(utente.id), session.get("tenant_slug")] or time.time() - proposta["creato"] > TTL:
        return risposta(non_valida)
    fid = proposta["fascicolo"]
    fascicoli = fascicoli_per_riferimento(gestore, "", fid)
    if len(fascicoli) != 1 or _identita_fascicolo(fascicoli[0]) != proposta["identita"]:
        return risposta("Il fascicolo è cambiato o non è più accessibile. Riapri la proposta.")
    fascicolo = fascicoli[0]
    runtime = current_app.extensions["core_runtime"]
    if fascicolo.id_cliente and not runtime["cliente_accessibile"](fascicolo.id_cliente, RuoloCondivisione.SCRITTURA):
        return risposta("Il profilo attivo non consente di scrivere nella cartella del cliente.")

    dati = proposta["dati"]
    id_deposito = dati.get("deposito")
    if id_deposito:
        originale = next((voce for voce in fascicolo.depositi_pct if voce.id == id_deposito), None)
        proiezione = next((voce for voce in depositi_da_archivio(fascicolo) if voce.id == id_deposito), None)
        if not deposito_modificabile_manualmente(originale, proiezione) or originale.revisione != dati["revision"]:
            return risposta("Il deposito è cambiato o ha fonti ufficiali collegate. Riapri la proposta.")
        campi = manual_deposito_payload(originale.to_dict(), utente.username, actor_key="modificato_da")
        campi.update(stato=dati["stato"], note=dati["note"])
    else:
        campi = manual_deposito_payload(dati, utente.username, actor_key="registrato_da")

    try:
        percorso.unlink()
    except FileNotFoundError:
        return risposta(non_valida)
    try:
        if id_deposito:
            deposito = gestore.modifica_esito_deposito(id_fasc=fid, id_dep=id_deposito, **campi)
        else:
            deposito = gestore.aggiungi_esito_deposito(id_fasc=fid, **campi)
    except FascicoloConcurrentUpdate:
        return risposta("Il fascicolo è cambiato. Riapri la proposta.")
    except (ValueError, KeyError):
        return risposta("Esito deposito non registrato. Verifica i dati e riprova.")
    runtime["audit"]("fascicoli.deposito.modifica" if id_deposito else "fascicoli.deposito.aggiungi", "fascicolo", fid)
    runtime["sync_pubblica"]("modifica", "fascicoli", fid, utente=utente.username)
    messaggio = "Esito manuale aggiornato nel fascicolo." if id_deposito else "Esito manuale registrato nel fascicolo."
    return risposta(f"{messaggio} ID deposito {deposito.id}.", [{
        "type": "actions", "title": "Registrazione manuale",
        "items": [{"label": "Apri i depositi nel fascicolo", "href": f"/fascicoli/{quote(str(fid), safe='')}#sezione-deposito"}],
    }])


def depositi_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    ricevuta = _RICEVUTA.fullmatch(question)
    rettifica = _RETTIFICA_ESITO.fullmatch(question)
    esito_manuale = rettifica or _ESITO_MANUALE.fullmatch(question)
    conferma_esito = _CONFERMA_ESITO.fullmatch(question.strip().rstrip(".!?"))
    if not (match or ricevuta or esito_manuale or conferma_esito):
        return None

    from flask import current_app, g, session
    from pct.condivisione import RuoloCondivisione
    from web.helpers import get_fascicoli
    from web.services.react_fascicoli_bridge import _deposits

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="deposito_esito_manuale" if (esito_manuale or conferma_esito) else "ricevuta_deposito" if ricevuta else "depositi_registrati")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Depositi IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i depositi del fascicolo.")
    if (esito_manuale or conferma_esito) and not utente.ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di registrare esiti di deposito.")
    if conferma_esito:
        return _conferma_esito_deposito(conferma_esito[1].casefold(), utente, get_fascicoli(), risposta)
    if esito_manuale:
        riferimento = esito_manuale[4]
    elif ricevuta:
        verbo, allegato, fase, id_deposito, riferimento, pagina_raw = ricevuta.groups()
        if not utente.ha_permesso("messaggi.leggi"):
            return risposta("Il profilo attivo non consente di leggere le ricevute PEC.")
    else:
        ricevute, canale, id_deposito, riferimento, pagina_raw = match.groups()
    riferimento = (riferimento or "").strip(' “„”«»"')
    if not riferimento and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not fascicoli:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(fascicoli) > 1:
        return risposta("Più fascicoli corrispondono. Indica il numero interno o l’ID del fascicolo.")
    fascicolo = fascicoli[0]
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri i depositi nel fascicolo",
        "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}#sezione-deposito",
    }]}
    if esito_manuale:
        from pct.fascicoli import TIPO_ATTO_LABEL, normalizza_stato_deposito_pct
        from pct.template_atti_lex_service import normalize_text
        from web.services.correlazioni_ricevute_archivio import depositi_da_archivio
        from web.services.deposito_route_helpers import deposito_modificabile_manualmente
        from .http_completa_scadenza import _identita_fascicolo

        def aggiungi_conferma(dati: dict) -> None:
            runtime = current_app.extensions["core_runtime"]
            if fascicolo.id_cliente and not runtime["cliente_accessibile"](fascicolo.id_cliente, RuoloCondivisione.SCRITTURA):
                return
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_ESITO, nonce, {
                "contesto": [str(utente.id), session.get("tenant_slug")], "creato": time.time(),
                "fascicolo": fascicolo.id, "identita": _identita_fascicolo(fascicolo), "dati": dati,
            })
            fonte["items"].append({
                "label": "Conferma esito manuale", "kind": "mutation", "requires_confirmation": True,
                "prompt": f"Conferma esito manuale deposito {nonce}",
            })

        nota = (esito_manuale[3] or "").strip(' “„”«»"')
        if len(nota) > 500:
            return risposta("La nota può contenere al massimo 500 caratteri.", [fonte])
        try:
            stato = normalizza_stato_deposito_pct(normalize_text(esito_manuale[2]).replace(" ", "_"))
        except ValueError:
            return risposta("Lo stato indicato non è disponibile nel registro depositi.", [fonte])
        if rettifica:
            did = rettifica[1].casefold()
            originale = next((d for d in fascicolo.depositi_pct if d.id.casefold() == did), None)
            proiezione = next((d for d in depositi_da_archivio(fascicolo) if d.id.casefold() == did), None)
            if not deposito_modificabile_manualmente(originale, proiezione):
                return risposta("Indica l’ID di un esito manuale del fascicolo privo di fonti ufficiali collegate.", [fonte])
            parametri = {
                "esito_deposito": "1", "deposito": originale.id, "revision": originale.revisione,
                "tipo_atto": originale.tipo_atto, "stato": stato,
                "note": nota if rettifica[3] else originale.note, "stato_precedente": originale.stato,
            }
            href = fonte["items"][0]["href"] + "?" + urlencode(parametri)
            fonte["items"].insert(0, {"label": "Verifica la rettifica del deposito", "href": href})
            aggiungi_conferma(parametri)
            return risposta(f"Rettifica predisposta per il deposito {originale.id} del fascicolo «{fascicolo.titolo}». "
                            f"Stato registrato {originale.stato}. Nuovo stato {stato}.", [fonte])
        atti = {normalize_text(nome): codice for codice, label in TIPO_ATTO_LABEL.items() for nome in (codice, label)}
        codice_atto = atti.get(normalize_text(esito_manuale[1]))
        if not codice_atto:
            return risposta("Indica un tipo di atto del registro, per esempio Memoria o Ricorso.", [fonte])
        parametri = {"esito_deposito": "1", "tipo_atto": codice_atto, "stato": stato, "note": nota}
        href = fonte["items"][0]["href"] + "?" + urlencode(parametri)
        fonte["items"].insert(0, {"label": "Verifica l’esito di deposito", "href": href})
        aggiungi_conferma(parametri)
        return risposta(f"Esito manuale predisposto per «{fascicolo.titolo}». "
                        f"Atto {TIPO_ATTO_LABEL[codice_atto]}. Stato {stato}. Controlla i dati prima di registrarlo.", [fonte])
    if ricevuta:
        return _ricevuta_deposito(fascicolo, id_deposito, fase, verbo, int(pagina_raw or 1), risposta, fonte, allegato=allegato or "")
    risultati = _deposits(fascicolo)
    if (canale or "").lower() == "pct":
        risultati = [voce for voce in risultati if not any(
            canale_escluso in voce["source"].upper() for canale_escluso in ("PDP", "PAT", "PTT", "SIGIT", "SIGA")
        )]
    if id_deposito:
        chiave = id_deposito.strip(' “„”«»"').casefold()
        risultati = [voce for voce in risultati if chiave in (voce["id"].casefold(), voce["externalId"].casefold())]
    if not risultati:
        return risposta("Non risultano depositi registrati nel fascicolo per questa richiesta.", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"I depositi sono disponibili in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for voce in risultati[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("status", "Stato registrato"), ("sentAt", "Invio"), ("timestamp", "Data"),
            ("acceptedAt", "Accettazione cancelleria"), ("roleNumber", "RG"), ("externalId", "ID busta o deposito"),
            ("source", "Canale o fonte"), ("checks", "Esito controlli"), ("mainFile", "Atto principale"),
            ("message", "Dettagli"),
        ) if voce.get(key)]
        if voce["simulated"]:
            campi.insert(0, {"label": "Ambiente", "value": "Simulazione registrata"})
        passi = voce["receiptSteps"]
        campi.extend({"label": passo["label"], "value": "Presente" if passo["done"] else "Non presente"}
                     for passo in passi if ricevute or (canale or "").lower() == "pct" or any(p["done"] for p in passi))
        blocchi.append({
            "type": "client_card", "title": voce["actType"] or "Deposito", "subtitle": f"ID {voce['id']}", "fields": campi,
        })
        if utente.ha_permesso("messaggi.leggi"):
            collegamenti = [{"label": passo["label"], "href": passo["sourceHref"]} for passo in passi if passo.get("sourceHref")]
            if collegamenti:
                blocchi.append({"type": "actions", "title": f"Fonti PEC del deposito {voce['id']}", "items": collegamenti})
    testo = f"Risultano {len(risultati)} depositi registrati nel fascicolo «{fascicolo.titolo}». Pagina {pagina} di {totale}."
    comando = "Mostra le ricevute dei depositi" if ricevute else "Mostra i depositi"
    if canale:
        comando += f" {canale}"
    if id_deposito:
        comando += f" ID {id_deposito}"
    comando += f" del fascicolo ID {fascicolo.id}"
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale:
            fonte["items"].append({"label": etichetta, "prompt": f"{comando} pagina {numero}"})
    return risposta(testo, [*blocchi, fonte])


def _ricevuta_deposito(fascicolo, id_deposito: str, fase: str, verbo: str, pagina: int, risposta, fonte: dict, *, allegato: str = "") -> dict:
    from pct.deposito_simulazione import is_simulated_deposit
    from web.blueprints.pec_pipeline_api import _repo
    from web.services.correlazioni_ricevute_archivio import depositi_da_archivio
    from web.services.tenant_paths import TenantDataPathError

    chiave = id_deposito.strip(' “„”«»"').casefold()
    depositi = [dep for dep in depositi_da_archivio(fascicolo)
                if chiave in (str(dep.id).casefold(), str(dep.id_deposito_esterno or "").casefold())]
    if len(depositi) != 1:
        return risposta("Indica un solo deposito del fascicolo con l’ID interno o il numero di busta.", [fonte])
    deposito = depositi[0]
    nome_fase = " ".join(fase.casefold().split())
    codice, campo = _FASI_RICEVUTA[nome_fase]
    testo = str(getattr(deposito, campo, "") or "").strip()
    simulato = is_simulated_deposit(deposito)
    messaggio_id = (getattr(deposito, "fonti_ricevute", {}) or {}).get(codice, "")
    if not simulato and re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", messaggio_id):
        try:
            repo = _repo(read_only=True)
            with repo.connect() as conn:
                record = repo.get_message_row(conn, messaggio_id)
                raw = bytes(record["original_mime"] or b"")
                if hashlib.sha256(raw).hexdigest() != record["mime_sha256"]:
                    raw = b""
        except (KeyError, OSError, sqlite3.Error, TenantDataPathError):
            raw = b""
        if raw:
            href = f"/api/pec/messages/{quote(messaggio_id, safe='')}/mime"
            if allegato:
                return _risposta_allegato_ricevuta(
                    raw, allegato, verbo, pagina, href, record["mime_sha256"], risposta, fonte,
                )
            if verbo.casefold() == "scarica":
                fonte["items"].insert(0, {"label": "Scarica la ricevuta originale EML", "href": href})
                return risposta("Originale PEC correlato al deposito disponibile per il download.", [fonte])
            from .http_eml_archiviato import _risposta_originale
            return _risposta_originale(
                lambda risposta_testo, blocchi=None: risposta(risposta_testo, [*(blocchi or []), fonte]),
                raw, f"{messaggio_id}.eml", f"Ricevuta {nome_fase} · Deposito {deposito.id}", href, pagina,
                impronta_mime=record["mime_sha256"],
            )
    if allegato or verbo.casefold() == "scarica":
        return risposta("Non è disponibile un originale PEC verificato per questa ricevuta.", [fonte])
    if not testo:
        return risposta("Questa ricevuta non risulta registrata per il deposito indicato.", [fonte])
    pagine = wrap(testo, width=9000, expand_tabs=False, replace_whitespace=False, drop_whitespace=False)
    if pagina > len(pagine):
        return risposta(f"Il testo della ricevuta è disponibile in {len(pagine)} pagine.", [fonte])
    messaggio = "Ricevuta di simulazione registrata." if simulato else "Testo della ricevuta registrato. L’originale PEC verificato non è disponibile."
    return risposta(f"{messaggio} Pagina {pagina} di {len(pagine)}.", [
        {"type": "document_text", "title": f"Ricevuta {nome_fase}", "subtitle": f"Deposito {deposito.id}", "text": pagine[pagina - 1]},
        fonte,
    ])


def _risposta_allegato_ricevuta(raw, nome: str, verbo: str, pagina: int, href: str, impronta: str, risposta, fonte: dict) -> dict:
    from pct.email_client import GestioneEmailRicevute

    cercato = nome.strip(' “„”«»"').casefold()
    corrispondenze = [
        (indice, allegato) for indice, allegato in enumerate(GestioneEmailRicevute._iter_allegati_da_eml(raw))
        if allegato["nome"].casefold() == cercato
    ]
    if len(corrispondenze) != 1:
        return risposta("Non ho trovato un solo allegato con quel nome nella ricevuta verificata.", [fonte])
    indice, allegato = corrispondenze[0]
    download = href.removesuffix("/mime") + f"/attachments/{indice}?impronta={impronta}"
    fonte["items"].insert(0, {"label": f"Scarica {allegato['nome']}", "href": download})
    fonte["items"].insert(1, {"label": "Apri la ricevuta originale EML", "href": href})
    if verbo.casefold() == "scarica":
        return risposta("Allegato della ricevuta verificata disponibile per il download.", [fonte])
    tipo = allegato["mime"]
    if not (tipo.startswith("text/") or tipo.endswith(("xml", "json")) or cercato.endswith((".xml", ".txt", ".csv", ".json"))):
        return risposta("Puoi scaricare l’allegato originale della ricevuta verificata.", [fonte])
    dati = allegato["data"]
    if dati.startswith((b"\xff\xfe", b"\xfe\xff")):
        testo = dati.decode("utf-16", errors="replace")
    else:
        testo = GestioneEmailRicevute._decode_bytes_testo(dati)
    pagine = wrap(testo, width=9000, expand_tabs=False, replace_whitespace=False, drop_whitespace=False)
    if pagina > len(pagine):
        return risposta(f"Il testo dell’allegato è disponibile in {len(pagine)} pagine.", [fonte])
    return risposta(f"Allegato della ricevuta verificata. Pagina {pagina} di {len(pagine)}.", [
        {"type": "document_text", "title": allegato["nome"], "text": pagine[pagina - 1]},
        fonte,
    ])


def buste_polisweb_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = re.fullmatch(
        r"(?:mostra|elenca|consulta) (?:le |i )?(?:buste|documenti della busta id ([^\s]+)) "
        r"(?:polisweb|pst) del fascicolo(?: (.+?))?(?: pagina ([1-9][0-9]{0,3}))?",
        question.strip().rstrip(".?!"), re.I,
    )
    ricerca = re.fullmatch(
        r"(?:cerca|mostra|consulta) (?:il )?documento polisweb id (ministeriale|catalogo) ([^\s]+)"
        r" del fascicolo (.+)", question.strip().rstrip(".?!"), re.I,
    )
    if not (match or ricerca):
        return None

    from flask import g
    from web.helpers import get_fascicoli

    def risposta(testo, blocchi=None):
        payload = direct_answer_payload(question, testo, query_type="buste_polisweb")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Buste PolisWeb IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le buste PolisWeb.")
    id_busta, riferimento, pagina = match.groups() if match else ("", ricerca[3], 1)
    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, riferimento or "", fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile per titolo o ID.")
    fascicolo = fascicoli[0]
    pagina = int(pagina or 1)
    depositi = [
        deposito for deposito in fascicolo.depositi_pct
        if any(fonte in deposito.fonte_portale.upper() for fonte in ("PST", "POLISWEB"))
    ]
    riferimento_esatto = f"del fascicolo ID {fascicolo.id}"
    href_fascicolo = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    comando = f"Mostra le buste PolisWeb {riferimento_esatto}"
    blocchi = []
    azioni = [{"label": "Apri i depositi nel fascicolo", "href": href_fascicolo + "#sezione-deposito"}]
    inizio = (pagina - 1) * _PER_PAGINA
    corrispondenti = []
    if ricerca:
        campo = "id_documento" if ricerca[1].casefold() == "ministeriale" else "id_cat"
        corrispondenti = [
            (deposito, riga) for deposito in depositi for riga in (deposito.documenti_portale or [])
            if str(riga.get(campo) or "").casefold() == ricerca[2].casefold()
        ]
        if not corrispondenti:
            return risposta("Nessun documento PolisWeb nel fascicolo corrisponde all’identificativo indicato.")
        if len(corrispondenti) > 1:
            opzioni = [{
                "label": deposito.id_deposito_esterno or deposito.id,
                "prompt": f"Mostra i documenti della busta ID {deposito.id} PolisWeb {riferimento_esatto}",
            } for deposito in {deposito.id: deposito for deposito, _ in corrispondenti}.values()]
            return risposta("L’identificativo corrisponde a più voci. Apri la busta per distinguerle.", [
                {"type": "actions", "items": opzioni},
            ])
        id_busta = corrispondenti[0][0].id
    if id_busta:
        selezionate = [deposito for deposito in depositi if id_busta.casefold() in
                       {deposito.id.casefold(), deposito.id_deposito_esterno.casefold()}]
        if len(selezionate) != 1:
            return risposta("Indica l’ID di una singola busta PolisWeb registrata nel fascicolo.")
        deposito = selezionate[0]
        righe = [corrispondenti[0][1]] if ricerca else (deposito.documenti_portale or [])
        comando = f"Mostra i documenti della busta ID {deposito.id} PolisWeb {riferimento_esatto}"
        azioni.append({"label": "Torna alle buste PolisWeb", "prompt": f"Mostra le buste PolisWeb {riferimento_esatto}"})
        documenti = {
            documento.id: documento for documento in fascicolo.documenti
            if not documento.eliminato_il and (documento.id_deposito_pct == deposito.id
                                               or documento.id in (deposito.documenti_ids or []))
        }
        acquisizioni = {}
        if utente.ha_permesso("fascicoli.scrivi"):
            from web.services.react_fascicoli_bridge import _documents

            for voce in _documents(fascicolo, gestore_fascicoli=gestore, solo_inventario=True):
                if voce.get("catalogStatus") == "waiting_for_acquisition" and voce.get("portalDocumentId"):
                    chiave = (voce["portalDepositId"], voce["portalDocumentId"])
                    acquisizioni.setdefault(chiave, []).append(voce["actions"]["acquire"])
        for riga in righe[inizio:inizio + _PER_PAGINA]:
            campi = [{"label": etichetta, "value": str(riga[chiave])} for chiave, etichetta in (
                ("id_documento", "ID ministeriale"), ("id_cat", "ID catalogo"),
                ("tipo", "Tipo"), ("data_deposito", "Data deposito"),
                ("codice_ufficio_portale", "Codice ufficio"), ("mittente", "Mittente"),
            ) if riga.get(chiave)]
            acquisiti = []
            conflitto = False
            for documento in documenti.values():
                confronti = [
                    atteso == locale for atteso, locale in (
                        (riga.get("id_documento"), documento.id_documento_portale),
                        (riga.get("id_cat"), documento.id_cat_portale),
                    ) if atteso and locale
                ]
                if confronti and all(confronti):
                    acquisiti.append(documento)
                elif any(confronti):
                    conflitto = True
            scheda = {"type": "client_card", "title": riga.get("nome") or "Documento PolisWeb", "fields": campi}
            if conflitto or len(acquisiti) > 1:
                campi.append({"label": "File originale", "value": "Corrispondenza da verificare"})
            elif len(acquisiti) == 1:
                campi.append({"label": "File originale", "value": "Acquisito"})
                href = f"{href_fascicolo}/documenti/{quote(acquisiti[0].id, safe='')}/visualizza"
                scheda["actions"] = [{"label": "Apri il documento acquisito", "href": href}]
                if (riga.get("id_documento") and riga["id_documento"] == acquisiti[0].id_documento_portale
                        and (verifica := _verifica_originale_busta_pst(gestore, fascicolo, acquisiti[0]))):
                    scheda["actions"].append({"label": "Verifica con PolisWeb", "href": verifica})
            elif len(acquisiti) == 0:
                campi.append({"label": "File originale", "value": "Da acquisire"})
                chiave = (riga.get("id_deposito") or deposito.id_deposito_esterno, riga.get("id_documento"))
                link = acquisizioni.get(chiave, [])
                if len(link) == 1 and link[0].startswith("/portali/pst/acquisizione?"):
                    from pct.pec_case_identity import _case_role
                    from .http_sentenza_cliente import link_acquisizione_documento_pst

                    numero, anno = map(int, _case_role(fascicolo) or (0, 0))
                    scheda["actions"] = [{
                        "label": "Apri l’acquisizione del documento",
                        "href": link_acquisizione_documento_pst(link[0], fascicolo, numero, anno),
                    }]
            blocchi.append(scheda)
        descrizione = f"{len(righe)} documenti registrati nella busta {deposito.id_deposito_esterno or deposito.id}"
    else:
        righe = depositi
        for deposito in righe[inizio:inizio + _PER_PAGINA]:
            comando_busta = f"Mostra i documenti della busta ID {deposito.id} PolisWeb {riferimento_esatto}"
            blocchi.append({
                "type": "client_card", "title": deposito.id_deposito_esterno or deposito.id,
                "fields": [{"label": "Tipo atto", "value": deposito.tipo_atto},
                           {"label": "Documenti censiti", "value": str(len(deposito.documenti_portale or []))}],
                "actions": [{"label": "Mostra i documenti della busta", "prompt": comando_busta}],
            })
        descrizione = f"{len(righe)} buste PolisWeb registrate nel fascicolo «{fascicolo.titolo}»"
    if pagina > 1:
        azioni.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if len(righe) > inizio + _PER_PAGINA:
        azioni.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    blocchi.append({"type": "actions", "items": azioni})
    return risposta(f"{descrizione}." if ricerca else f"{descrizione}. Pagina {pagina}.", blocchi)


def _verifica_originale_busta_pst(gestore, fascicolo, documento) -> str:
    from pct.document_crypto import decrypt_doc
    from pct.pec_case_identity import _case_role
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

    from .http_registro_cancelleria import _url_verifica_assistita

    if not _case_role(fascicolo) or not (fascicolo.tribunale or fascicolo.codice_ufficio_portale):
        return ""
    try:
        percorso = percorso_documento_lettura(gestore, fascicolo.id, documento.id)
        if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
            return ""
        originale = decrypt_doc(percorso.read_bytes())
    except (OSError, KeyError, ValueError):
        return ""
    if not originale.startswith(b"%PDF-"):
        return ""
    return _url_verifica_assistita(
        fascicolo, documento.id_documento_portale, documento.id, hashlib.sha256(originale).hexdigest(),
    )
