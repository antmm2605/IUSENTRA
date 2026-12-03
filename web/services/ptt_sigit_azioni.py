"""Azioni del deposito tributario telematico: salvataggi, controlli dei file, pacchetto, termini, depositi.

Base normativa in ``pct/ptt_sigit``. Nessuna azione deposita: il deposito si
fa dall'area riservata del PTT con SPID, CIE o CNS.
"""

from __future__ import annotations

import csv
import io
import time
import urllib.request
import zipfile
from datetime import date
from typing import Any

from flask import current_app

from pct.deposito_documenti import ClassificazioneDepositoAggiornata

from pct.ptt_sigit import catalogo, regole
from pct.ptt_sigit.archivio import POSIZIONI
from web.services.deposito_route_helpers import PacchettoDepositoAggiornato, revisione_pacchetto, verifica_file_pacchetto
from web.services import ptt_sigit_contesto as contesto

_CAMPI_ATTO = ("tipo", "numero", "ufficio", "dataNotifica", "periodo", "tributo", "sanzioni", "indeterminabile", "materia",
               "tributo_tipo", "importo")


def _data(valore: Any) -> str:
    testo = str(valore or "").strip()[:10]
    if not testo:
        return ""
    try:
        return date.fromisoformat(testo).isoformat()
    except ValueError as exc:
        raise ValueError("Data non valida: usa il calendario (gg/mm/aaaa).") from exc


def _importo(valore: Any) -> str:
    testo = str(valore or "").strip().replace("€", "").replace(" ", "")
    if not testo:
        return ""
    normale = testo.replace(".", "").replace(",", ".") if "," in testo else testo
    try:
        return f"{float(normale):.2f}"
    except ValueError as exc:
        raise ValueError("Importo non valido.") from exc


def _atto(voce: dict[str, Any]) -> dict[str, Any]:
    atto = {k: voce.get(k) for k in _CAMPI_ATTO if k in voce}
    if atto.get("tipo") and atto["tipo"] not in catalogo.ATTI_IMPUGNATI:
        raise ValueError("Atto impugnato non presente nella Tabella B della NIR.")
    if atto.get("materia") and atto["materia"] not in catalogo.MATERIE:
        raise ValueError("Materia procedimentale non prevista dalla NIR.")
    if atto.get("tributo_tipo") and atto["tributo_tipo"] not in catalogo.TRIBUTI:
        raise ValueError("Tributo non previsto dalla NIR.")
    for chiave in ("tributo", "sanzioni", "importo"):
        if chiave in atto:
            atto[chiave] = _importo(atto[chiave])
    if "dataNotifica" in atto:
        atto["dataNotifica"] = _data(atto["dataNotifica"])
    atto["indeterminabile"] = bool(atto.get("indeterminabile"))
    for chiave in ("numero", "ufficio", "periodo"):
        atto[chiave] = str(atto.get(chiave) or "").strip()[:120]
    return atto


def salva_procedimento(fid: str, dati: dict[str, Any], *, campi_attesi: dict[str, Any] | None = None) -> dict[str, Any]:
    contesto.fascicolo_tributario(fid)
    return contesto.archivio().aggiorna_procedimento(fid, prepara_procedimento(dati), campi_attesi=campi_attesi)


def prepara_procedimento(dati: dict[str, Any]) -> dict[str, Any]:
    pulito: dict[str, Any] = {}
    if "corte" in dati:
        corte = catalogo.sede(str(dati["corte"] or "")) if dati["corte"] else None
        if dati["corte"] and corte is None:
            raise ValueError("Corte non presente nell'elenco del DGT.")
        pulito["corte"] = dati["corte"] or ""
        if corte:
            pulito["grado"] = corte["grado"]
    if "posizione" in dati:
        if dati["posizione"] not in POSIZIONI:
            raise ValueError("Posizione della parte non prevista.")
        pulito["posizione"] = dati["posizione"]
    if "atto" in dati and dati["atto"] and dati["atto"] not in catalogo.ATTI_PRINCIPALI + catalogo.ALTRI_ATTI:
        raise ValueError("Atto non previsto dalle Appendici A e C delle istruzioni PTT.")
    if "pubblicaUdienza" in dati and dati["pubblicaUdienza"] and dati["pubblicaUdienza"] not in catalogo.PUBBLICA_UDIENZA:
        raise ValueError("Modalità di trattazione non prevista.")
    for chiave in ("cutModalita", "cutEsenzione"):
        if dati.get(chiave) and dati[chiave] not in catalogo.MODALITA_CUT:
            raise ValueError("Modalità di pagamento del CUT non prevista.")
    for chiave in ("atto", "pubblicaUdienza", "cutModalita", "cutEsenzione", "cutEstremi", "rg", "note"):
        if chiave in dati:
            pulito[chiave] = str(dati[chiave] or "").strip()[:500]
    for chiave in ("notificaRicorso", "cutData"):
        if chiave in dati:
            pulito[chiave] = _data(dati[chiave])
    for chiave in ("sospensione", "prova"):
        if chiave in dati:
            pulito[chiave] = bool(dati[chiave])
    if "atti" in dati:
        pulito["atti"] = [_atto(v) for v in (dati["atti"] or [])[:20] if isinstance(v, dict)]
    if "sentenza" in dati:
        voce = dati["sentenza"] or {}
        pulito["sentenza"] = {k: str(voce.get(k) or "").strip()[:120] for k in ("corte", "numero", "sezione", "anno", "data")}
    return pulito


def ruolo_documento(fid: str, documento: str, ruolo: str, tipologia: str = "", descrizione: str = "", *,
                    revisione_attesa: str | None = None) -> None:
    fascicolo = contesto.fascicolo_tributario(fid)
    if not any(d.id == documento and not d.eliminato_il for d in fascicolo.documenti or []):
        raise LookupError("Documento non trovato nel fascicolo.")
    if ruolo == "allegato" and tipologia and tipologia not in catalogo.ALLEGATI:
        raise ValueError("Tipologia non presente nell'Appendice B delle istruzioni PTT.")
    archivio = contesto.archivio()
    scelta_attesa = None
    if revisione_attesa is not None:
        scelte = archivio.fascicolo(fid)["documenti"]
        corrente = next((doc for doc in contesto.documenti(fascicolo, scelte) if doc["id"] == documento), None)
        if not corrente or revisione_pacchetto([corrente]) != revisione_attesa:
            raise ClassificazioneDepositoAggiornata("Il documento o la classificazione è cambiato. Riapri la proposta.")
        scelta_attesa = scelte.get(documento) or {}
    archivio.imposta_documento(fid, documento, ruolo, tipologia, descrizione, scelta_attesa=scelta_attesa)


def _contenuto(fid: str, documento: str) -> bytes:
    from web.services.document_crypto import decrypt_doc

    percorso = contesto._runtime("get_fascicoli").percorso_documento_lettura(fid, documento)
    return decrypt_doc(percorso.read_bytes())


def controlla_documento(fid: str, doc: dict[str, Any]) -> dict[str, Any]:
    esiti = list(doc["esiti"])
    if regole.formato(doc["nome"]) == "pdf" and doc["firma"] != "cades":
        try:
            esiti += [e.to_dict() for e in regole.controlla_contenuto(_contenuto(fid, doc["id"]))]
        except Exception:
            current_app.logger.warning("Controllo PTT non eseguito su %s/%s", fid, doc["id"], exc_info=True)
            esiti.append({"codice": "LETTURA", "livello": "avviso", "messaggio": "File non leggibile per il controllo: verificalo nel SIGIT."})
    return {"id": doc["id"], "nome": doc["nome"], "ruolo": doc["ruolo"], "dimensione": doc["dimensione"], "esiti": esiti,
            "bloccante": any(e["livello"] == "errore" for e in esiti)}


def controlla_file(fid: str, *, ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Controlli che il SIGIT fa dopo la trasmissione (PDF/A, elementi attivi, collegamenti), eseguiti prima dell'invio."""
    if ctx is None:
        ctx = contesto.contesto(fid)
    file = [controlla_documento(fid, doc) for doc in ctx["documenti"] if doc["ruolo"] != "escludi"]
    deposito = [e.to_dict() for e in regole.controlla_deposito(file)]
    return {"file": file, "deposito": deposito, "conforme": not deposito and not any(f["bloccante"] for f in file),
            "controllatoIl": date.today().isoformat()}


def documenti_pacchetto(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in ctx["documenti"] if d["ruolo"] == "atto"] + [d for d in ctx["documenti"] if d["ruolo"] == "allegato"]


def pacchetto(fid: str, *, revisione_attesa: str | None = None) -> tuple[bytes, str]:
    """Zip con i file da caricare nel SIGIT, nell'ordine (prima l'atto) e con l'indice delle impronte."""
    ctx = contesto.contesto(fid)
    ordinati = documenti_pacchetto(ctx)
    if revisione_attesa is not None and revisione_attesa != revisione_pacchetto(ordinati):
        raise PacchettoDepositoAggiornato("La selezione dei documenti è cambiata. Riapri la preparazione del deposito.")
    if not ordinati:
        raise ValueError("Nessun file da depositare: indica l'atto principale nella scheda Documenti.")
    buffer, indice = io.BytesIO(), io.StringIO()
    righe = csv.writer(indice, delimiter=";")
    righe.writerow(["Ordine", "File", "Ruolo", "Tipologia", "Firma", "SHA-256", "Controlli"])
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archivio_zip:
        for numero, doc in enumerate(ordinati, start=1):
            nome = f"{numero:02d} {doc['nome']}"[: regole.LIMITE_NOME]
            dati = _contenuto(fid, doc["id"])
            if revisione_attesa is not None:
                verifica_file_pacchetto(dati, doc)
            archivio_zip.writestr(nome, dati)
            righe.writerow([numero, nome, doc["ruolo"], doc["tipologia"], doc["firma"], doc["sha256"],
                            "; ".join(e["messaggio"] for e in doc["esiti"]) or "ok"])
        archivio_zip.writestr("Indice deposito PTT.csv", "﻿" + indice.getvalue())
    return buffer.getvalue(), f"Deposito PTT {ctx['fascicolo']['titolo'][:60]}.zip".replace("/", "-")


class TerminePttAggiornato(ValueError):
    """I dati usati per il termine sono cambiati dopo la proposta."""


def revisione_termine_ptt(termine: dict[str, Any]) -> str:
    return revisione_pacchetto([{chiave: termine[chiave] for chiave in (
        "id", "titolo", "scadenza", "norma", "perentorio",
    )}])


def registra_termine(fid: str, termine_id: str, *, revisione_attesa: str | None = None) -> dict[str, Any]:
    """Porta nello scadenziario un termine calcolato (costituzione, controdeduzioni, ricorso), senza doppioni."""
    from pct.scadenziario import TipoTermine
    from pct.sync import FileLock

    archivio = contesto.archivio()
    archivio.percorso.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(archivio.percorso.with_suffix(".scadenze"))):
        ctx = contesto.contesto(fid)
        voce = next((t for t in ctx["termini"] if t["id"] == termine_id), None)
        if voce is None:
            if revisione_attesa is not None:
                raise TerminePttAggiornato("Il termine non è più calcolabile. Riapri la scheda PTT.")
            raise LookupError("Termine non calcolabile: indica le date nel procedimento.")
        if revisione_attesa is not None and revisione_attesa != revisione_termine_ptt(voce):
            raise TerminePttAggiornato("Il termine è cambiato. Riapri la scheda PTT.")
        scadenziario = contesto._runtime("get_scadenziario")
        titolo = f"PTT - {voce['titolo']}"
        esistente = next((s for s in scadenziario.tutte(id_fascicolo=fid, solo_aperte=False) if s.titolo == titolo), None)
        if esistente is not None:
            if revisione_attesa is not None and esistente.data_scadenza != voce["scadenza"]:
                raise TerminePttAggiornato("Lo scadenziario contiene già il termine con un’altra data. Verifica la voce registrata.")
            return {"ok": True, "gia": True, "scadenza": esistente.data_scadenza, "id": esistente.id}
        nuova = scadenziario.nuova(titolo, TipoTermine.DEPOSITO_ATTO, voce["scadenza"], id_fascicolo=fid,
                                    descrizione=voce["norma"], perentorio=bool(voce.get("perentorio")))
        return {"ok": True, "gia": False, "scadenza": voce["scadenza"], "id": nuova.id}



def aggiorna_deposito(fid: str, dati: dict[str, Any]) -> dict[str, Any]:
    contesto.fascicolo_tributario(fid)
    if not dati.get("id"):
        catalogo.deposito(str(dati.get("tipo") or ""))
    voce = {k: str(dati[k] or "").strip()[:300] for k in ("id", "tipo", "stato", "ricevuta", "rg", "note") if k in dati}
    revisione = str(dati.get("revisione") or "") if "revisione" in dati else None
    return contesto.archivio().registra_deposito(fid, voce, revisione=revisione)


def _leggi(url: str, limite: int) -> tuple[int, bytes]:
    richiesta = urllib.request.Request(url, headers={"User-Agent": "IUSENTRA-verifica-PTT"})
    with urllib.request.urlopen(richiesta, timeout=8) as risposta:  # noqa: S310 - URL fissi del SIGIT
        return risposta.status, risposta.read(limite)


_CONNESSIONE: dict[str, Any] = {}


def connessione() -> dict[str, Any]:
    """Raggiungibilità della pagina pubblica di accesso al PTT (nessuna credenziale, cache 10 minuti)."""
    if _CONNESSIONE and time.time() - _CONNESSIONE["quando"] < 600:
        return dict(_CONNESSIONE["esito"])
    inizio = time.time()
    try:
        stato, pagina = _leggi(catalogo.PORTALE, 200_000)
        raggiungibile = stato == 200 and b"Processo Tributario Telematico" in pagina
        esito = {"raggiungibile": raggiungibile, "millisecondi": int((time.time() - inizio) * 1000),
                 "messaggio": "Area riservata del PTT raggiungibile." if raggiungibile else "Il SIGIT ha risposto in modo inatteso."}
    except Exception as exc:
        esito = {"raggiungibile": False, "millisecondi": int((time.time() - inizio) * 1000),
                 "messaggio": f"SIGIT non raggiungibile: {type(exc).__name__}."}
    esito["verificatoIl"] = time.strftime("%d/%m/%Y %H:%M")
    esito["url"] = catalogo.PORTALE
    _CONNESSIONE.update({"quando": time.time(), "esito": esito})
    return dict(esito)


__all__ = ["aggiorna_deposito", "connessione", "controlla_file", "pacchetto", "registra_termine", "ruolo_documento", "salva_procedimento"]
