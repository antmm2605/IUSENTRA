"""Azioni del deposito amministrativo telematico: dati del procedimento, Excel parti, pacchetto, riepilogo.

Nessuna azione tocca il Portale dell'Avvocato: IUSENTRA prepara e verifica,
l'avvocato compila il Formweb, firma il riepilogo e invia (art. 136 c.p.a.;
regole tecnico-operative d.P.C.S. 2025). La prova di connessione legge solo le
pagine pubbliche del portale.
"""

from __future__ import annotations

import io
import re
import time
import urllib.request
import zipfile
from typing import Any

from flask import current_app

from pct.deposito_documenti import ClassificazioneDepositoAggiornata

from pct.fascicoli import TipoDocumento
from pct.pat_formweb import catalogo, excel_parti, regole, riepilogo
from pct.pat_formweb.archivio import POSIZIONI
from web.services.deposito_route_helpers import PacchettoDepositoAggiornato, revisione_pacchetto, verifica_file_pacchetto
from web.services import pat_formweb_contesto as contesto

_CONNESSIONE: dict[str, Any] = {}
_RUOLI_DEPOSITO = {"atto", "procura", "allegato", "notifica", "contributo"}


def conferma_dati_letti(fid: str, revisione: str) -> dict[str, Any]:
    salvato = contesto.archivio().fascicolo(fid)
    ctx = contesto.contesto(fid, salvato=salvato)
    if not revisione or contesto.revisione_letti(ctx) != revisione:
        raise ClassificazioneDepositoAggiornata("I dati rilevati sono cambiati. Riapri la proposta.")
    dati = {campo: voce["valore"] for campo, voce in ctx["letti"].items() if campo in {"sede", "nrg"}}
    attesi = {campo: salvato["procedimento"].get(campo) for campo in dati}
    return salva_procedimento(fid, dati, campi_attesi=attesi)


def salva_procedimento(fid: str, dati: dict[str, Any], *,
                       campi_attesi: dict[str, Any] | None = None) -> dict[str, Any]:
    contesto.fascicolo_amministrativo(fid)
    pulito = prepara_procedimento(fid, dati)
    salvato = contesto.archivio().aggiorna_procedimento(fid, pulito, campi_attesi=campi_attesi)
    _allinea_fascicolo(fid, pulito)
    return salvato



def prepara_procedimento(fid: str, dati: dict[str, Any]) -> dict[str, Any]:
    pulito: dict[str, Any] = {}
    if "sede" in dati:
        if dati["sede"] and dati["sede"] not in {c for c, _ in catalogo.SEDI.values()}:
            raise ValueError("Sede non presente nell'elenco del Portale dell'Avvocato.")
        pulito["sede"] = dati["sede"]
    if "tipoRicorso" in dati:
        sede = pulito.get("sede") or contesto.contesto(fid)["procedimento"].get("sede") or ""
        codici = {v["codice"] for v in catalogo.tipi_ricorso(sede)}
        if dati["tipoRicorso"] and dati["tipoRicorso"] not in codici:
            raise ValueError("Tipo di ricorso non previsto per questa sede.")
        pulito["tipoRicorso"] = dati["tipoRicorso"]
    if "nrg" in dati:
        valore = re.sub(r"\D", "", str(dati["nrg"] or ""))
        if valore and len(valore) != 9:
            raise ValueError("NRG di 9 cifre: anno e numero, es. 202600123.")
        pulito["nrg"] = valore
    if "posizione" in dati and dati["posizione"] not in POSIZIONI:
        raise ValueError("Posizione dell'assistito non prevista.")
    if "cuTipologia" in dati and dati["cuTipologia"] and dati["cuTipologia"] not in catalogo.CONTRIBUTO:
        raise ValueError("Tipologia del contributo unificato non prevista dal Formweb.")
    if "oggetto" in dati and len(str(dati["oggetto"] or "")) > regole.LIMITE_OGGETTO:
        raise ValueError("L'oggetto supera i 16.000 caratteri ammessi dal Formweb.")
    if "istanze" in dati:
        pulito["istanze"] = [i for i in dati["istanze"] or [] if i in catalogo.ISTANZE_SEGNALABILI]
    if "attoImpugnato" in dati:
        voce = dati["attoImpugnato"] or {}
        pulito["attoImpugnato"] = _atto_impugnato(voce)
    if "versamento" in dati:
        pulito["versamento"] = _versamento(dati["versamento"] or {})
    for chiave in ("posizione", "cuTipologia", "oggetto", "materia", "esenzione", "fax"):
        if chiave in dati:
            pulito[chiave] = str(dati[chiave] or "").strip()
    for chiave in ("pnrr", "anteCausam", "cassazionista"):
        if chiave in dati:
            pulito[chiave] = bool(dati[chiave])
    if "valore" in dati:
        try:
            pulito["valore"] = float(str(dati["valore"] or 0).replace(".", "").replace(",", ".")) or None
        except ValueError as exc:
            raise ValueError("Valore della controversia non valido.") from exc
    return pulito

def _atto_impugnato(voce: dict[str, Any]) -> dict[str, Any]:
    """Estremi dell'atto impugnato con i limiti del modulo (Istruzioni v9.6.2, «Atti impugnati»).

    Autorità emanante fino a 120 caratteri, tipo dalla tendina (con «ALTRO» il tipo si scrive), anno di
    4 cifre che inizia per 1 o 2, numero fino a 20 caratteri. La spunta «non indicato/non conosciuto»
    esclude gli estremi.
    """
    if voce.get("nonIndicato"):
        return {"organo": "", "tipo": "", "altroTipo": "", "numero": "", "anno": "", "nonIndicato": True}
    pulito = {k: str(voce.get(k) or "").strip() for k in ("organo", "tipo", "altroTipo", "numero", "anno")}
    tipi = set(catalogo.catalogo()["tipiAttoImpugnato"])
    if pulito["tipo"] and pulito["tipo"].upper() not in tipi:
        # Un tipo scritto a mano (dati salvati prima della tendina) diventa «ALTRO» con il testo indicato.
        pulito["altroTipo"], pulito["tipo"] = pulito["tipo"], "ALTRO"
    pulito["tipo"] = pulito["tipo"].upper()
    if pulito["tipo"] != "ALTRO":
        pulito["altroTipo"] = ""
    if len(pulito["organo"]) > 120:
        raise ValueError("Autorità emanante: al massimo 120 caratteri.")
    if len(pulito["numero"]) > 20:
        raise ValueError("Numero dell'atto impugnato: al massimo 20 caratteri.")
    if pulito["anno"] and not re.fullmatch(r"[12]\d{3}", pulito["anno"]):
        raise ValueError("Anno dell'atto impugnato: 4 cifre, la prima 1 o 2.")
    return pulito


def _versamento(voce: dict[str, Any]) -> dict[str, Any]:
    """Il versamento F24 del contributo unificato con i campi e i limiti del modulo di deposito."""
    pulito = {k: str(voce.get(k) or "").strip() for k in ("data", "estremi", "importo", "codiceTributo", "numeroRiga", "elementi")}
    if not any(pulito[k] for k in ("data", "estremi", "importo", "codiceTributo", "elementi")):
        return {}  # nessun pagamento indicato: il numero riga proposto (1) da solo non è un versamento
    if pulito["data"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pulito["data"]):
        raise ValueError("Data del versamento non valida.")
    if pulito["codiceTributo"] and pulito["codiceTributo"] not in {c["codice"] for c in catalogo.codici_tributo()}:
        raise ValueError("Codice tributo non presente nella tendina del modulo (GA01, GA02…).")
    if len(pulito["estremi"]) > 24:
        raise ValueError("Estremi del versamento: il protocollo telematico della quietanza ha al massimo 24 caratteri.")
    if pulito["numeroRiga"] and not pulito["numeroRiga"].isdigit():
        raise ValueError("Numero riga del modello F24: solo cifre.")
    if len(pulito["elementi"]) > 17:
        raise ValueError("Elementi identificativi: codice fiscale o partita IVA di chi ha versato.")
    if pulito["importo"]:
        try:
            float(pulito["importo"].replace(".", "").replace(",", "."))
        except ValueError as exc:
            raise ValueError("Importo versato non valido.") from exc
    pulito["elementi"] = pulito["elementi"].upper()
    pulito["modalita"] = catalogo.MODALITA_VERSAMENTO
    pulito["altroUfficio"] = bool(voce.get("altroUfficio"))
    return pulito


def _allinea_fascicolo(fid: str, pulito: dict[str, Any]) -> None:
    """NRG e sede confermati nel PAT diventano anche il registro e l'ufficio del fascicolo, se mancano.

    Nel processo amministrativo il NRG è il numero di ruolo del fascicolo: senza
    questo allineamento il fascicolo continuava a dire «RG letto, da confermare»
    dopo la conferma nel Procedimento. Un dato già presente nel fascicolo non si tocca.
    """
    try:
        fascicolo = contesto.fascicolo_amministrativo(fid)
        campi: dict[str, Any] = {}
        nrg = str(pulito.get("nrg") or "")
        if len(nrg) == 9 and not str(fascicolo.numero_rg or "").strip():
            campi.update(numero_rg=str(int(nrg[4:])), anno_rg=int(nrg[:4]))
        sede = str(pulito.get("sede") or "")
        ufficio = str(fascicolo.tribunale or "").strip()
        if sede and (not ufficio or not contesto.sede_da_ufficio(ufficio)):
            codice = next((c for c, (siga, _e) in catalogo.SEDI.items() if siga == sede), "")
            from pct.uffici_giudiziari import get_gestore

            nome = next((str(u.get("nome") or "") for u in get_gestore().carica() if u.get("codice") == codice), "")
            if nome and not ufficio:
                campi["tribunale"] = nome
        if campi:
            contesto._runtime("get_fascicoli").aggiorna(fid, **campi)
    except Exception:
        current_app.logger.warning("Allineamento del fascicolo %s dal PAT non riuscito", fid, exc_info=True)


def ruolo_parte(fid: str, soggetto: str, ruolo: str, *, revisione_attesa: str | None = None) -> None:
    contesto.fascicolo_amministrativo(fid)
    archivio = contesto.archivio()
    scelta_attesa = None
    if revisione_attesa is not None:
        salvato = archivio.fascicolo(fid)
        quadro = contesto.contesto(fid, salvato=salvato, includi_parti_escluse=True)
        parte = next((p for p in quadro["parti"] if p["id"] == soggetto), None)
        if not parte or revisione_pacchetto([parte]) != revisione_attesa:
            raise ClassificazioneDepositoAggiornata("La parte o il ruolo è cambiato. Riapri la proposta.")
        scelta_attesa = (salvato["ruoli"].get(soggetto), salvato["procedimento"].get("posizione"))
    archivio.imposta_ruolo(fid, soggetto, ruolo, scelta_attesa=scelta_attesa)


def ruolo_documento(fid: str, documento: str, ruolo: str, descrizione: str = "", *,
                    revisione_attesa: str | None = None) -> None:
    fascicolo = contesto.fascicolo_amministrativo(fid)
    if not any(d.id == documento and not d.eliminato_il for d in fascicolo.documenti):
        raise LookupError("Documento non presente nel fascicolo.")
    archivio = contesto.archivio()
    scelta_attesa = None
    if revisione_attesa is not None:
        scelte = archivio.fascicolo(fid)["documenti"]
        corrente = next((doc for doc in contesto.documenti(fascicolo, scelte) if doc["id"] == documento), None)
        if not corrente or revisione_pacchetto([corrente]) != revisione_attesa:
            raise ClassificazioneDepositoAggiornata("Il documento o la classificazione è cambiato. Riapri la proposta.")
        scelta_attesa = scelte.get(documento) or {}
    archivio.imposta_documento(fid, documento, ruolo, descrizione, scelta_attesa=scelta_attesa)


def parti_excel(quadro: dict[str, Any], ruolo: str) -> list[dict[str, Any]]:
    if ruolo not in {"ricorrente", "resistente", "controinteressato"}:
        raise ValueError("Ruolo non previsto dal Formweb.")
    return [p for p in quadro["parti"] if p["ruolo"] == ruolo]


def excel(fid: str, ruolo: str, *, revisione_attesa: str | None = None) -> tuple[bytes, str]:
    parti = parti_excel(contesto.contesto(fid), ruolo)
    if revisione_attesa is not None and revisione_attesa != revisione_pacchetto(parti):
        raise PacchettoDepositoAggiornato("Le parti del fascicolo sono cambiate. Riapri la preparazione del foglio Excel.")
    plurale = {"ricorrente": "ricorrenti", "resistente": "resistenti", "controinteressato": "controinteressati"}[ruolo]
    return excel_parti.genera(parti), f"Excel_Parti_{plurale}.xlsx"



def _contenuto(fid: str, documento: str) -> bytes:
    from web.services.document_crypto import decrypt_doc

    percorso = contesto._runtime("get_fascicoli").percorso_documento_lettura(fid, documento)
    return decrypt_doc(percorso.read_bytes())


def documenti_pacchetto(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in ctx["documenti"] if d["ruolo"] in _RUOLI_DEPOSITO]


def pacchetto(fid: str, *, revisione_attesa: str | None = None) -> tuple[bytes, str]:
    """Zip dei file da caricare con i nomi accettati dal Formweb e un indice con ruolo e impronta SHA-256."""
    ctx = contesto.contesto(fid)
    scelti = documenti_pacchetto(ctx)
    if revisione_attesa is not None and revisione_attesa != revisione_pacchetto(scelti):
        raise PacchettoDepositoAggiornato("La selezione dei documenti è cambiata. Riapri la preparazione del deposito.")
    if not scelti:
        raise ValueError("Nessun documento scelto per il deposito.")
    righe = ["Ruolo;Nome per il Formweb;Descrizione;SHA-256;Esito controlli"]
    uscita = io.BytesIO()
    with zipfile.ZipFile(uscita, "w", zipfile.ZIP_DEFLATED) as archivio:
        for doc in scelti:
            dati = _contenuto(fid, doc["id"])
            if revisione_attesa is not None:
                verifica_file_pacchetto(dati, doc)
            controllo = regole.controlla_file(doc["nomeProposto"], dati, doc["ruolo"])
            archivio.writestr(doc["nomeProposto"], dati)
            esiti = "; ".join(e.messaggio for e in controllo.esiti) or "conforme"
            righe.append(";".join([doc["ruolo"], doc["nomeProposto"], doc["descrizione"].replace(";", ","), controllo.sha256, esiti]))
        archivio.writestr("Indice deposito.csv", "\n".join(righe).encode("utf-8-sig"))
    return uscita.getvalue(), f"Deposito PAT {regole.nome_formweb(ctx['fascicolo']['titolo'] or fid)[:60]}.zip"


def confronta_riepilogo(ctx: dict[str, Any], nome: str, dati: bytes, *, escludi_id: str = "") -> dict[str, Any]:
    attesi = [{"nome": d["nomeProposto"], "sha256": d["sha256"], "atteso": True}
              for d in documenti_pacchetto(ctx) if d["id"] != escludi_id]
    return riepilogo.verifica(dati, nome, attesi).to_dict()


def verifica_riepilogo_archiviato(fid: str, ctx: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    if doc["dimensione"] > 30 * 1024 * 1024:
        raise ValueError("Il riepilogo supera i 30 MB ammessi dalla verifica Formweb.")
    contenuto = _contenuto(fid, doc["id"])
    verifica_file_pacchetto(contenuto, doc)
    return confronta_riepilogo(ctx, doc["nome"], contenuto, escludi_id=doc["id"])


def verifica_riepilogo(fid: str, nome: str, dati: bytes, tipo: str, salva: bool = True) -> dict[str, Any]:
    if not dati:
        raise ValueError("Carica il riepilogo generato dal Formweb.")
    catalogo.deposito(tipo)
    ctx = contesto.contesto(fid)
    esito = confronta_riepilogo(ctx, nome, dati)
    if salva and esito["leggibile"]:
        gestore = contesto._runtime("get_fascicoli")
        documento = gestore.aggiungi_documento(fid, regole.nome_formweb(nome or "Riepilogo deposito.pdf"), TipoDocumento.ALTRO,
                                               dati, note="Riepilogo deposito Formweb PAT verificato da IUSENTRA",
                                               tags=["PAT", "riepilogo Formweb"], firmato=esito["firma"] in {"pades", "cades"})
        # Il riepilogo è la prova del deposito, non un file da depositare di nuovo.
        contesto.archivio().imposta_documento(fid, documento.id, "escludi", "Riepilogo deposito Formweb")
        try:
            from web.services.registro_letture_runtime import documento_aggiornato

            documento_aggiornato(fid, documento)
        except Exception:
            current_app.logger.warning("Registro letture non aggiornato per il riepilogo PAT di %s", fid, exc_info=True)
    stato = "riepilogo verificato" if esito["conforme"] else "in preparazione"
    deposito = contesto.archivio().registra_deposito(fid, {"tipo": tipo, "stato": stato, "riepilogo": esito})
    return {"ok": True, "esito": esito, "deposito": deposito}


def aggiorna_deposito(fid: str, dati: dict[str, Any]) -> dict[str, Any]:
    contesto.fascicolo_amministrativo(fid)
    if not dati.get("id"):
        catalogo.deposito(str(dati.get("tipo") or ""))
    voce = {k: str(dati[k] or "").strip()[:300] for k in ("id", "tipo", "stato", "identificativo", "note") if k in dati}
    revisione = str(dati.get("revisione") or "") if "revisione" in dati else None
    return contesto.archivio().registra_deposito(fid, voce, revisione=revisione)


def _leggi(url: str, limite: int) -> tuple[int, bytes]:
    richiesta = urllib.request.Request(url, headers={"User-Agent": "IUSENTRA verifica raggiungibilita"})
    with urllib.request.urlopen(richiesta, timeout=6) as risposta:  # noqa: S310 - URL fisso del portale pubblico
        return risposta.status, risposta.read(limite)


def connessione() -> dict[str, Any]:
    """Il Portale dell'Avvocato risponde? Legge solo pagine pubbliche; esito in cache 10 minuti."""
    if _CONNESSIONE and time.monotonic() - _CONNESSIONE["quando"] < 600:
        return _CONNESSIONE["esito"]
    inizio = time.monotonic()
    try:
        stato, pagina = _leggi(catalogo.PORTALE + "/", 200_000)
        stato_modulistica, _ = _leggi(catalogo.PORTALE + "/assets/configs/env.js", 20_000)
        raggiungibile = stato == 200 and stato_modulistica == 200 and b"<siga-root" in pagina
        esito = {"raggiungibile": raggiungibile, "stato": stato, "millisecondi": int((time.monotonic() - inizio) * 1000),
                 "messaggio": "Portale dell'Avvocato raggiungibile: accesso con SPID, CIE o CNS." if raggiungibile
                 else f"Il portale risponde in modo inatteso (HTTP {stato})."}
    except Exception as exc:
        esito = {"raggiungibile": False, "stato": 0, "millisecondi": int((time.monotonic() - inizio) * 1000),
                 "messaggio": f"Portale non raggiungibile: {type(exc).__name__}."}
    _CONNESSIONE.update(quando=time.monotonic(), esito=esito)
    return esito


__all__ = ["aggiorna_deposito", "connessione", "excel", "pacchetto", "ruolo_documento", "ruolo_parte",
           "salva_procedimento", "verifica_riepilogo"]
