"""Depositi PDP di un fascicolo: preparazione, controlli, scheda per il portale, ricevute, stati.

L'invio resta un gesto dell'avvocato nel PDP (provvedimento DGSIA
11/07/2023 art. 4 e 7): IUSENTRA compone il deposito, lo controlla prima,
prepara la scheda con i dati da inserire nel portale nello stesso ordine
delle sue maschere, poi registra ricevuta di deposito ed esito. Il deposito
è eseguito al rilascio della ricevuta di accettazione ed è tempestivo entro
le ore 24 del giorno di scadenza (art. 87 co. 6-bis D.Lgs. 150/2022).
"""

from __future__ import annotations

from typing import Any

from flask import current_app, g

from pct.fascicoli import TipoDocumento
from pct.penale_pdp import calendario, catalogo, stati
from pct.penale_pdp.controlli import Richiesta, avviso_indagini_nei_titoli, controlla
from pct.penale_pdp.controlli_file import FileDeposito
from pct.penale_pdp.regole_atti import etichetta_menu
from pct.penale_pdp.sede import sede_pdp
from pct.penale_pdp.ricevute import confronta_ricevuta, leggi_ricevuta, testo_pdf
from web.services import penale_pdp_contesto as contesto

RUOLI_FILE = ("principale", "contestuale", "abilitante", "allegato")


def _attore() -> str:
    utente = g.get("utente_corrente")
    return str(getattr(utente, "username", "") or getattr(utente, "nome", "") or "")


def _leggi(fid: str, documento_id: str) -> tuple[str, bytes]:
    from web.services.fascicolo_documento_ocr import leggi_documento

    return leggi_documento(current_app.extensions["core_runtime"]["get_fascicoli"](), fid, documento_id)


def _registro_label(registri: list[dict[str, Any]], ufficio: str) -> str:
    registro = next((r for r in registri if r["office_code"] == ufficio), None)
    if not registro:
        return ""
    return f"{ufficio.split('-')[0]}: {registro['register_type']}{registro['register_year']}/{registro['register_number']}"


TIPO_LEGALE = {"P02": "Fiducia"}  # maschera di nomina del PDP: «Tipo Legale» (FIDUCIA)


def _sede(nome: str, ufficio_codice: str) -> dict[str, str]:
    try:
        from pct.uffici_giudiziari import get_gestore

        return sede_pdp(nome, get_gestore().carica(), ufficio_codice)
    except Exception:
        current_app.logger.warning("Distretto PDP non ricavato per %s", nome, exc_info=True)
        return {"distretto": "", "circondario": "", "sede": "", "codiceSede": ""}


def _registro_scheda(deposito: dict[str, Any], registri: list[dict[str, Any]]) -> dict[str, Any] | None:
    from pct.penale_pdp.export_pdp import leggi_protocolli

    candidati = [r for r in registri if r["office_code"] == deposito["office_code"]]
    protocollo = deposito["register_label"]
    if protocollo:
        chiavi = {(p["numero"], p["anno"], p["registro"]) for p in leggi_protocolli(protocollo)
                  if not p["ufficio"] or p["ufficio"] == deposito["office_code"]}
        candidati = [r for r in candidati if (str(r["register_number"]).lstrip("0"), str(r["register_year"]),
                                               r["register_type"] or "N") in chiavi]
    return candidati[0] if len(candidati) == 1 else None


def scheda_portale(fid: str, deposito: dict[str, Any], *, caso: dict[str, Any] | None = None) -> dict[str, Any]:
    """I dati da inserire nel PDP, nell'ordine delle sue maschere (verificate sul portale 6.11.10)."""
    fascicolo = contesto.fascicolo_penale(fid)
    caso = caso if caso is not None else contesto.caso(fid)
    registri = contesto.archivio().registri(caso["id"])
    registro = _registro_scheda(deposito, registri)
    voce = catalogo.voce(deposito["act_name"])
    principale = bool(deposito["is_main_act"])
    percorso = (f"Depositi → {etichetta_menu(deposito['act_name']) or (voce.nome if voce else '')}" if principale
                else "Consultazioni → Procedimenti Autorizzati → seleziona il procedimento → «Deposita Atto Successivo»")
    sede_nome = (registro or {}).get("office_name") or fascicolo.tribunale or ""
    sede = _sede(sede_nome, deposito["office_code"])
    sezioni = [
        {"titolo": "Dove", "voci": [{"etichetta": "Percorso nel PDP", "valore": percorso}]},
        {"titolo": "Ufficio destinazione", "voci": [
            {"etichetta": "Tipo ufficio", "valore": catalogo.etichetta_ufficio(deposito["office_code"])},
            {"etichetta": "Distretto", "valore": sede["distretto"] or "da scegliere sul PDP"},
            {"etichetta": "Circondario/Circolo", "valore": sede["circondario"] or "da scegliere sul PDP"},
            {"etichetta": "Sede/Ufficio", "valore": sede["sede"] or sede_nome},
        ]},
    ]
    if principale and registro:
        sezioni.append({"titolo": "Identificazione procedimento", "voci": [
            {"etichetta": "Ufficio registro", "valore": catalogo.etichetta_ufficio(registro["office_code"])},
            {"etichetta": "Numero", "valore": registro["register_number"]},
            {"etichetta": "Anno", "valore": registro["register_year"]},
            {"etichetta": "Registro", "valore": {"N": "Noti", "I": "Ignoti"}.get(registro["register_type"], registro["register_type"])},
            {"etichetta": "Sede ufficio", "valore": registro.get("office_name") or sede_nome},
            {"etichetta": "Magistrato", "valore": registro["magistrate"] or "facoltativo"},
        ]})
    elif principale and deposito["register_label"]:
        sezioni.append({"titolo": "Identificazione procedimento", "voci": [
            {"etichetta": "Registro riportato nel deposito", "valore": deposito["register_label"],
             "nota": "Verifica gli estremi: il registro archiviato del deposito non coincide con una voce univoca."},
        ]})
    sezioni.append({"titolo": "Atto", "voci": [
        {"etichetta": "Tipo atto", "valore": voce.nome if voce else deposito["act_name"]},
        *[{"etichetta": str(k).replace("_", " ").capitalize(), "valore": str(v)} for k, v in (deposito["data_json"] or {}).items() if v not in ("", None)],
    ]})
    tipo_legale = [{"etichetta": "Tipo legale", "valore": TIPO_LEGALE[deposito["act_name"]]}] if deposito["act_name"] in TIPO_LEGALE else []
    sezioni.append({"titolo": "Soggetti rappresentati", "voci": [
        *[{"etichetta": f"Ruolo: {s.get('ruoloEtichetta') or s.get('ruolo', '')}", "valore": s.get("nome", "")} for s in deposito["subjects_json"] or []],
        *tipo_legale,
    ]})
    sezioni.append({"titolo": "Documenti da caricare", "voci": [
        {"etichetta": f"{f['ruolo'].capitalize()}" + (f" · {f['oggetto']}" if f.get("oggetto") else ""),
         "valore": f["nome"], "nota": f"SHA-256 {f['sha256'][:16]}…"} for f in deposito["files_json"] or []
    ]})
    return {"sezioni": sezioni, "canale": calendario.canale(deposito["office_code"], atto=deposito["act_name"])}


def revisione_preparazione(fid: str, fascicolo: Any, ufficio: str, atto: str, documento_id: str) -> str:
    from pct.deposito_documenti import revisione_deposito

    documento = next((d for d in fascicolo.documenti if d.id == documento_id and not d.eliminato_il), None)
    if documento is None:
        raise LookupError("Documento principale non presente nel fascicolo.")
    return revisione_deposito(fid, {
        "ufficio": ufficio, "tribunale": fascicolo.tribunale, "atto": atto, "documento": documento_id,
        "nome": documento.nome, "sha256": documento.hash_sha256, "dimensione": documento.dimensione_bytes,
    })


def prepara(
    fid: str, dati: dict[str, Any], deposito_id: str = "", *, impronte_attese: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compone e controlla il deposito; lo salva come bozza o «pronto per il PDP»."""
    fascicolo = contesto.fascicolo_penale(fid)
    revisione = dati.get("revisionePreparazione")
    caso = contesto.caso(fid, crea=revisione is None)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    arch = contesto.archivio()
    codice = str(dati.get("atto") or "").upper()
    voce = catalogo.voce(codice)
    if voce is None:
        raise ValueError("Scegli l'atto dal catalogo del PDP.")
    ufficio = str(dati.get("ufficio") or contesto.ufficio_corrente(caso, arch.registri(caso["id"]))).upper()
    impronta_attesa = ""
    if revisione is not None:
        from pct.deposito_documenti import ClassificazioneDepositoAggiornata

        principali = [str(d.get("documentoId") or "") for d in dati.get("file") or [] if d.get("ruolo") == "principale"]
        ufficio_corrente = contesto.ufficio_corrente(caso, arch.registri(caso["id"]))
        if (deposito_id or len(principali) != 1 or ufficio != ufficio_corrente
                or revisione_preparazione(fid, fascicolo, ufficio, codice, principali[0]) != revisione):
            raise ClassificazioneDepositoAggiornata("Il documento, l’atto o l’ufficio è cambiato. Riapri la proposta.")
        impronta_attesa = next(d.hash_sha256 for d in fascicolo.documenti if d.id == principali[0])
    per_id = {s["id"]: s for s in arch.soggetti(caso["id"])}
    soggetti = [contesto.soggetto_json(per_id[i]) for i in dati.get("soggetti") or [] if i in per_id]
    file: list[FileDeposito] = []
    for voce_file in dati.get("file") or []:
        ruolo = str(voce_file.get("ruolo") or "")
        if ruolo not in RUOLI_FILE or not voce_file.get("documentoId"):
            continue
        documento_id = str(voce_file["documentoId"])
        nome, contenuto = _leggi(fid, documento_id)
        attesa = (impronte_attese or {}).get(documento_id) or (impronta_attesa if ruolo == "principale" else "")
        if attesa:
            from web.services.deposito_route_helpers import PacchettoDepositoAggiornato, verifica_file_pacchetto

            try:
                verifica_file_pacchetto(contenuto, {"sha256": attesa})
            except PacchettoDepositoAggiornato as exc:
                raise ClassificazioneDepositoAggiornata("Un documento del deposito è cambiato. Riapri la proposta.") from exc
        file.append(FileDeposito(ruolo=ruolo, nome=nome, dati=contenuto, oggetto=str(voce_file.get("oggetto") or ""),
                                 documento_id=str(voce_file["documentoId"]), tipo_atto=str(voce_file.get("tipoAtto") or "").upper()))
    avviso = dati["avvisoIndagini"] if "avvisoIndagini" in dati else avviso_indagini_nei_titoli(d.nome for d in fascicolo.documenti)
    esito = controlla(Richiesta(
        atto=codice, ufficio=ufficio, soggetti=[{"nome": s["nome"], "ruolo": s["ruolo"]} for s in soggetti], file=file,
        dati=dict(dati.get("dati") or {}), procedimento_autorizzato=bool(caso.get("authorized")),
        avocato_pg=bool(caso.get("avocato_pg")), avviso_indagini_presente=bool(avviso),
        procura_speciale_dichiarata=bool(dati.get("procuraSpeciale")), cf_avvocato=caso.get("defense_counsel_cf") or contesto.cf_avvocato(),
        uffici_registro=tuple(r["office_code"] for r in arch.registri(caso["id"])),
    ))
    campi = {
        "act_name": codice, "is_main_act": int(voce.principale), "office_code": ufficio,
        "office_name": catalogo.etichetta_ufficio(ufficio), "register_label": _registro_label(arch.registri(caso["id"]), ufficio),
        "subjects_json": soggetti, "files_json": esito["file"], "data_json": dict(dati.get("dati") or {}),
        "checks_json": {k: esito[k] for k in ("pronto", "errori", "avvisi", "esiti")} | {"procuraSpeciale": bool(dati.get("procuraSpeciale"))},
        "status": "PRONTO" if esito["pronto"] else "BOZZA",
    }
    if deposito_id:
        attuale = arch.deposito(caso["id"], deposito_id)
        if attuale["status"] not in {"BOZZA", "PRONTO"}:
            raise ValueError("Il deposito è già stato inviato: non si modifica, se ne prepara uno nuovo.")
        deposito = arch.aggiorna_deposito(caso["id"], deposito_id, **campi)
    else:
        deposito = arch.crea_deposito(caso["id"], creato_da=_attore(), **campi)
    return {"deposito": contesto.deposito_json(deposito), "scheda": scheda_portale(fid, deposito)}


def dettaglio(fid: str, deposito_id: str, *, crea_caso: bool = True) -> dict[str, Any]:
    caso = contesto.caso(fid, crea=crea_caso)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    deposito = contesto.archivio().deposito(caso["id"], deposito_id)
    return {"deposito": contesto.deposito_json(deposito), "scheda": scheda_portale(fid, deposito, caso=caso)}


def _salva_nel_fascicolo(fid: str, nome: str, contenuto: bytes, nota: str) -> str:
    gestore = current_app.extensions["core_runtime"]["get_fascicoli"]()
    documento = gestore.aggiungi_documento(fid, nome, TipoDocumento.DEPOSITO_PCT, contenuto, note=nota,
                                           caricato_da=_attore(), fonte_documento="PORTALE_TELEMATICO", nome_originale=nome)
    try:
        from web.services.registro_letture_runtime import documento_aggiornato

        documento_aggiornato(fid, documento)
    except Exception:
        current_app.logger.warning("Registro letture non aggiornato per la ricevuta PDP", exc_info=True)
    return documento.id


def _verifica(caso: dict[str, Any], deposito: dict[str, Any], letti: dict[str, Any]) -> dict[str, Any]:
    voce = catalogo.voce(deposito["act_name"])
    return confronta_ricevuta(
        letti, identificativo=deposito["sending_id"] or "", cf_avvocato=caso.get("defense_counsel_cf") or contesto.cf_avvocato(),
        ufficio_codice=deposito["office_code"] or "", registri=contesto.archivio().registri(caso["id"]),
        nome_atto=voce.nome if voce else "", soggetti=deposito["subjects_json"] or [], file_preparati=deposito["files_json"] or [],
    )


def registra_ricevuta_archiviata(
    fid: str, deposito_id: str, *, documento_id: str, impronta: str, revisione: str, tipo: str,
) -> dict[str, Any]:
    import hashlib

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata

    fascicolo = contesto.fascicolo_penale(fid)
    doc = next((d for d in fascicolo.documenti if d.id == documento_id and not d.eliminato_il), None)
    if doc is None or not impronta or str(doc.hash_sha256).casefold() != impronta.casefold():
        raise ClassificazioneDepositoAggiornata("Il documento della ricevuta è cambiato. Riapri la proposta.")
    nome, contenuto = _leggi(fid, documento_id)
    if len(contenuto) > 20 * 1024 * 1024:
        raise ValueError("Il PDF della ricevuta supera il limite di 20 MB.")
    if hashlib.sha256(contenuto).hexdigest() != impronta.casefold():
        raise ClassificazioneDepositoAggiornata("Il documento della ricevuta è cambiato. Riapri la proposta.")
    return registra_ricevuta_da_proposta(
        fid, deposito_id, contenuto=contenuto, nome=nome, revisione=revisione, tipo=tipo,
        documento_archiviato=documento_id,
    )


def registra_ricevuta_da_proposta(fid: str, deposito_id: str, *, contenuto: bytes, nome: str,
                                  revisione: str, tipo: str, documento_archiviato: str = "") -> dict[str, Any]:
    from pathlib import Path

    from pct.deposito_documenti import ClassificazioneDepositoAggiornata
    from pct.sync import FileLock
    from web.services.tenant_paths import tenant_data_path

    if not contenuto.startswith(b"%PDF-"):
        raise ValueError("Carica la ricevuta PDF scaricata dal PDP.")
    percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
    with FileLock(str(percorso.parent / f".pdp-ricevuta-{fid}")):
        caso = contesto.caso(fid, crea=False)
        if caso is None:
            raise LookupError("Procedimento PDP non presente.")
        deposito = contesto.archivio().deposito(caso["id"], deposito_id)
        attesi = _stato_atteso(deposito)
        if not revisione or revisione_stato_pdp(fid, deposito_id, attesi) != revisione:
            raise ClassificazioneDepositoAggiornata("Il deposito PDP è cambiato. Riapri la proposta.")
        return registra_ricevuta(
            fid, deposito_id, contenuto=contenuto, nome=nome, tipo_atteso=tipo, attesi=attesi,
            documento_archiviato=documento_archiviato,
        )


def _verifica_ricevuta_guidata(caso: dict[str, Any], deposito: dict[str, Any], letti: dict[str, Any],
                              tipo_atteso: str) -> None:
    if tipo_atteso not in {"deposito", "esito"} or letti.get("tipo") != tipo_atteso:
        raise ValueError("Il PDF non corrisponde al tipo di ricevuta richiesto.")
    if not letti.get("identificativo"):
        raise ValueError("Identificativo di invio non leggibile nel PDF.")
    if tipo_atteso == "esito" and deposito["sending_id"] != letti["identificativo"]:
        raise ValueError("L’esito richiede lo stesso identificativo della ricevuta di invio registrata.")
    if deposito["receipt_document_id" if tipo_atteso == "deposito" else "outcome_document_id"]:
        raise ValueError("È già presente un documento per questa ricevuta.")
    ufficio = deposito["office_code"] or ""
    registri = contesto.archivio().registri(caso["id"])
    sedi = {_sede(r["office_name"], ufficio)["circondario"] for r in registri if r["office_code"] == ufficio}
    sedi.discard("")
    if not sedi:
        sedi = {_sede(caso["office_name"], ufficio)["circondario"]}
    sede_letta = _sede(letti.get("ufficio") or "", ufficio)["circondario"]
    if not sede_letta or sede_letta not in sedi or len(sedi) != 1:
        raise ValueError("L’ufficio giudiziario della ricevuta non coincide con una sede univoca del deposito.")
    verifica = _verifica(caso, deposito, letti)
    if any(v["campo"] in {"ufficio", "registro"} and not v["ok"] for v in verifica["voci"]):
        raise ValueError("L’ufficio o il numero di registro della ricevuta non corrisponde al deposito.")


def registra_ricevuta(fid: str, deposito_id: str, *, contenuto: bytes = b"", nome: str = "", manuale: dict[str, Any] | None = None,
                     tipo_atteso: str | None = None, attesi: dict[str, Any] | None = None,
                     documento_archiviato: str = "") -> dict[str, Any]:
    """Ricevuta di deposito o di esito: legge i dati, li confronta con il deposito preparato, aggiorna lo stato."""
    caso = contesto.caso(fid)
    arch = contesto.archivio()
    deposito = arch.deposito(caso["id"], deposito_id)
    letti = leggi_ricevuta(testo_pdf(contenuto)) if contenuto else {"tipo": "deposito", "mancanti": []}
    if tipo_atteso is not None:
        _verifica_ricevuta_guidata(caso, deposito, letti, tipo_atteso)
    manuale = manuale or {}
    letto = str(letti.get("identificativo") or "")
    scritto = str(manuale.get("identificativo") or "").strip()
    correzione = bool(scritto) and scritto != deposito["sending_id"]
    if letto and deposito["sending_id"] and letto != deposito["sending_id"] and not correzione:
        raise ValueError(f"Questa ricevuta riguarda il deposito {letto}, non il {deposito['sending_id']}: caricala sul deposito giusto.")
    identificativo = str(letto or scritto or deposito["sending_id"] or "").strip()
    stato = stati.normalizza(manuale.get("stato") or "") or letti.get("stato") or ("INVIATO" if identificativo else deposito["status"])
    if not identificativo:
        raise ValueError("Non trovo l'identificativo AAAA/NNNNNNN: scrivilo come lo vedi sulla ricevuta.")
    doppione = arch.per_identificativo(caso["id"], identificativo)
    if doppione and doppione["id"] != deposito_id:
        raise ValueError(f"L'identificativo {identificativo} è già registrato su un altro deposito.")
    campi: dict[str, Any] = {"sending_id": identificativo, "status": stato,
                             "sent_at": str(manuale.get("dataInvio") or letti.get("dataInvio") or deposito["sent_at"] or "")}
    if letti.get("motivazione") or manuale.get("motivazione"):
        campi["rejection_reason"] = str(manuale.get("motivazione") or letti["motivazione"])
    if contenuto:
        e_esito = letti.get("tipo") == "esito"
        documento_id = documento_archiviato or _salva_nel_fascicolo(fid, nome or f"{'esito' if e_esito else 'ricevuta'}-pdp-{identificativo.replace('/', '-')}.pdf",
                                            contenuto, f"{'Esito' if e_esito else 'Ricevuta'} PDP {identificativo}")
        campi["outcome_document_id" if e_esito else "receipt_document_id"] = documento_id
        if not e_esito:
            campi["receipt_check_json"] = _verifica(caso, {**deposito, "sending_id": identificativo}, letti)
    aggiornato = arch.aggiorna_deposito(caso["id"], deposito_id, attesi=attesi, **campi)
    dopo_cambio_stato(fid, aggiornato)
    return {"deposito": contesto.deposito_json(aggiornato), "letti": letti}


ATTI_CHE_AUTORIZZANO = frozenset({"P02", "P49", "P10", "P26", "P30", "P27", "PBT"})


def dopo_cambio_stato(fid: str, deposito: dict[str, Any]) -> None:
    """Nomina o costituzione accolta: il PDP rende autorizzato il procedimento (manuale, «Procedimenti autorizzati»)."""
    if deposito["status"] == "ACCOLTO" and deposito["act_name"] in ATTI_CHE_AUTORIZZANO:
        contesto.aggiorna_procedimento(fid, {"autorizzato": True, "fonte": f"Deposito {deposito['sending_id'] or ''} accolto".strip()})


def _stato_atteso(d: dict[str, Any]) -> dict[str, Any]:
    return {k: d[k] for k in ("status", "office_code", "office_name", "sending_id", "sent_at", "arrived_at",
                              "receipt_document_id", "outcome_document_id", "rejection_reason", "updated_at")}


def revisione_stato_pdp(fid: str, deposito_id: str, stato: dict[str, Any]) -> str:
    from pct.deposito_documenti import revisione_deposito

    return revisione_deposito(fid, {"id": deposito_id, **stato})


def revisione_stato_corrente(fid: str, deposito: dict[str, Any]) -> str:
    caso = contesto.caso(fid, crea=False)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    deposito_id = deposito["id"]
    corrente = contesto.archivio().deposito(caso["id"], deposito_id)
    if contesto.deposito_json(corrente) != deposito:
        raise LookupError("Il deposito PDP è cambiato.")
    return revisione_stato_pdp(fid, deposito_id, _stato_atteso(corrente))


def aggiorna_stato(fid: str, deposito_id: str, dati: dict[str, Any]) -> dict[str, Any]:
    guidato = "revisione" in dati
    caso = contesto.caso(fid, crea=not guidato)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    arch = contesto.archivio()
    attesi = None
    if guidato:
        from pct.deposito_documenti import ClassificazioneDepositoAggiornata

        corrente = arch.deposito(caso["id"], deposito_id)
        attesi = _stato_atteso(corrente)
        if (corrente["status"] in {"BOZZA", "PRONTO"}
                or revisione_stato_pdp(fid, deposito_id, attesi) != dati["revisione"]):
            raise ClassificazioneDepositoAggiornata("Il deposito PDP è cambiato. Riapri la proposta.")
    stato = stati.normalizza(str(dati.get("stato") or ""))
    if stato not in {c for c, _, _ in stati.STATI_UFFICIALI}:
        raise ValueError("Stato non previsto dal PDP.")
    campi: dict[str, Any] = {"status": stato}
    if dati.get("motivazione"):
        campi["rejection_reason"] = str(dati["motivazione"])[:1000]
    if dati.get("dataArrivo"):
        campi["arrived_at"] = str(dati["dataArrivo"])
    aggiornato = arch.aggiorna_deposito(caso["id"], deposito_id, attesi=attesi, **campi)
    dopo_cambio_stato(fid, aggiornato)
    return {"deposito": contesto.deposito_json(aggiornato)}


def elimina(fid: str, deposito_id: str) -> None:
    caso = contesto.caso(fid)
    contesto.archivio().elimina_deposito(caso["id"], deposito_id)


__all__ = ["aggiorna_stato", "dettaglio", "dopo_cambio_stato", "elimina", "prepara", "registra_ricevuta", "scheda_portale"]
