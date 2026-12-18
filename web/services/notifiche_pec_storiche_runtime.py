"""Lavoro in sfondo: verifica le ricevute PEC storiche e porta nel registro le notifiche provate.

Per ogni fascicolo con messaggi PEC (.eml) tra i documenti: verifica le ricevute del gestore una per una
(``pct/ricevute_pec_gestore.py``), cerca nella casella dello studio il messaggio inviato (cartella Inviati) e
le ricevute della stessa spedizione, correla tutto con la relata e l'atto (``pct/notifiche_pec_storiche_prova.py``)
e scrive i casi provati nel registro delle notifiche (``pct/registro_notifiche_storiche.py``), dove li trova
il ragionamento della causa. Le ricevute non verificate restano tali, con il motivo.

Bassa priorità e letture incrementali (registro delle letture, lettore «ricevute_pec_gestore»): un fascicolo con
inventario invariato e senza messaggi nuovi della casella per le sue spedizioni non si riesamina; una ricevuta
con la stessa impronta già verificata non si riverifica; con il carico della macchina alto il giro si ferma.
Nessun invio, nessuna scrittura nei documenti.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from pct.notifica_atto_l53 import e_notificazione_l53
from pct.notifiche_pec_storiche_prova import Invio, LetturaRelata, esamina_invio, prova_spedizioni
from pct.pec_ricevute_archivio import message_id_indizio, tipo_eml_storico
from pct.registro_notifiche_storiche import (
    assicura_schema, concludi_transazione, impronta_fonti, pubblicazione_esiti, registra_esiti,
    registra_spedizioni, ricevute_salvate, revisione_esiti,
)
from web.services.notifiche_pec_storiche_fonti import (
    impronte_documenti_fascicolo, impronte_oggetti, oggetto_pec_corrispondente, riferimenti_pec_censiti,
)
from web.services.notifiche_pec_storiche_fatti import (
    registra_date_ricevuta, registra_perfezionamenti, verifica_inventario,
)
from pct.ricevute_pec_gestore import (
    VERSIONE, EsitoRicevuta, esito_da_dizionario, originale_certificato, verifica_ricevuta_gestore,
)

logger = logging.getLogger(__name__)
LETTORE = "ricevute_pec_gestore"
_PREFISSO_RICEVUTA = re.compile(r"^\s*(ACCETTAZIONE|CONSEGNA|AVVENUTA CONSEGNA|(?:AVVISO DI )?MANCATA CONSEGNA(?: PER SUP\. TEMPO MASSIMO)?|(?:AVVISO DI )?NON ACCETTAZIONE|ANOMALIA|ERRORE)\s*:", re.IGNORECASE)
_MASSIMO_EML = 32 * 1024 * 1024
_CACHE_CASELLA: dict[str, tuple[tuple[int, int], "IndiceCasella"]] = {}


def _id(valore: Any) -> str:
    return str(valore or "").strip().strip("<>")


@dataclass
class IndiceCasella:
    """Messaggi della casella utili alle notifiche: inviati L. 53/1994 e ricevute, per identificativo del messaggio."""

    cartella: Path | None = None
    inviati: dict[str, list[dict]] = field(default_factory=dict)
    ricevute: dict[str, list[dict]] = field(default_factory=dict)

    def raw(self, voce: dict) -> bytes:
        from pct.document_crypto import decrypt_doc

        if self.cartella is None:
            return b""
        percorso = (self.cartella / str(voce.get("eml_file") or "")).resolve()
        if self.cartella.resolve() not in percorso.parents or not percorso.is_file() or percorso.stat().st_size > _MASSIMO_EML:
            return b""
        return decrypt_doc(percorso.read_bytes())


def indice_casella(percorso_casella: str | Path | None, *, conn: Any = None, tenant: str = "") -> IndiceCasella:
    """Indice della casella (``casella.json``), ricostruito solo quando il file cambia."""
    if not percorso_casella:
        return IndiceCasella()
    percorso = Path(percorso_casella)
    stato = percorso.stat()
    firma = (int(stato.st_mtime_ns), int(stato.st_size))
    chiave_cache = f"{tenant}:{percorso.resolve()}"
    salvato = _CACHE_CASELLA.get(chiave_cache)
    if salvato and salvato[0] == firma:
        return salvato[1]
    indice = IndiceCasella(cartella=percorso.parent)
    intestazioni = {}
    nuove_intestazioni = []
    prefisso = hashlib.sha256(str(percorso.resolve()).encode()).hexdigest()
    if conn is not None:
        assicura_schema(conn)
        intestazioni = ricevute_salvate(conn, tenant=tenant, fascicolo_id="")
    messaggi = json.loads(percorso.read_text(encoding="utf-8"))
    if not isinstance(messaggi, (list, dict)):
        raise ValueError("Indice della casella PEC non valido.")
    for voce in (messaggi.values() if isinstance(messaggi, dict) else messaggi or []):
        if not isinstance(voce, dict) or not voce.get("eml_file"):
            continue
        oggetto = str(voce.get("oggetto") or "")
        if not e_notificazione_l53(oggetto):
            continue
        if str(voce.get("cartella") or "").upper() == "INVIATI" and not _PREFISSO_RICEVUTA.match(oggetto):
            indice.inviati.setdefault(_id(voce.get("message_id")), []).append(voce)
        elif _PREFISSO_RICEVUTA.match(oggetto):
            chiave = f"indice:{prefisso}:{voce.get('id')}"
            noto = intestazioni.get(chiave, {})
            sha = str(voce.get("eml_sha256") or "").lower()
            if sha and noto.get("impronta") == sha:
                riferimento = str(noto.get("msgid") or "")
            else:
                raw = indice.raw(voce)
                if not sha or hashlib.sha256(raw).hexdigest() != sha:
                    raise ValueError("Fonte PEC dell'indice assente o diversa dall'impronta registrata.")
                riferimento = _id(message_id_indizio(raw))
                nuove_intestazioni.append({"riferimento": chiave, "impronta": sha, "verificata": False,
                                           "codice": "sola_intestazione", "motivo": "", "msgid": riferimento})
            if riferimento:
                indice.ricevute.setdefault(riferimento, []).append(voce)
    if conn is not None and nuove_intestazioni:
        registra_esiti(conn, tenant=tenant, fascicolo_id="", versione=VERSIONE,
                       ricevute=nuove_intestazioni, spedizioni=[])
        concludi_transazione(conn)
    _CACHE_CASELLA[chiave_cache] = (firma, indice)
    return indice


def leggi_relata_file(data: bytes, nome: str) -> LetturaRelata:
    """Testo e firma della relata: PAdES verificata da pyHanko, CAdES da OpenSSL; senza firma integra, nessuna prova."""
    from pct.firma import analizza_firma_documento

    contenuto, integra, firme = data, False, analizza_firma_documento(data, nome)
    if nome.casefold().endswith(".p7m"):
        from pct.firme_cades import inspect_signed_document_bytes

        esame = inspect_signed_document_bytes(source_name=nome, data=data)
        integra, contenuto = bool(esame.status.signature_verified and esame.payload_bytes), esame.payload_bytes or b""
    else:
        integra = bool(firme) and all(f.get("content_digest_verified") and f.get("cryptographic_signature_verified") for f in firme)
    codici = {str(f.get("codice_fiscale") or "").upper() for f in firme if f.get("codice_fiscale")}
    testo = ""
    if contenuto[:4] == b"%PDF":
        import fitz

        with fitz.open(stream=contenuto, filetype="pdf") as documento:
            testo = "".join(pagina.get_text() for pagina in documento)
    return LetturaRelata(testo, integra and len(codici) == 1, next(iter(codici)) if len(codici) == 1 else "")


def _casella_studio() -> str:
    from flask import current_app

    fabbrica = (current_app.extensions.get("core_runtime") or {}).get("get_config_studio")
    config = fabbrica().config if callable(fabbrica) else None
    return str(getattr(getattr(config, "pec", None), "indirizzo", "") or "").strip()


def _impronta_fascicolo(inventario: str, casella: str, voci_casella: list[dict]) -> str:
    righe = [inventario, casella.casefold(), *sorted(f"{v.get('id')}:{v.get('eml_sha256')}" for v in voci_casella)]
    return hashlib.sha256("|".join(righe).encode()).hexdigest()


def _derivazioni(salvati: dict[str, dict], lettore_relata):
    invii, relate = {}, {}
    for voce in salvati.values():
        for chiave in ("analisi_invio", "analisi_originale"):
            analisi = voce.get(chiave)
            if not isinstance(analisi, dict):
                continue
            invii[analisi["sha256"]] = analisi
            for relata in analisi.get("relate") or ():
                if not relata.get("errore") and relata.get("lettura"):
                    relate[(relata["sha256"], Path(relata["file"]).suffix.casefold())] = relata["lettura"]

    def leggi_relata(data, nome):
        chiave = (hashlib.sha256(data).hexdigest(), Path(nome).suffix.casefold())
        if chiave not in relate:
            lettura = lettore_relata(data, nome)
            relate[chiave] = {"testo": lettura.testo, "firma_integra": lettura.firma_integra,
                             "codice_fiscale_firmatario": lettura.codice_fiscale_firmatario}
        return LetturaRelata(**relate[chiave])

    def analizza(raw, riferimento, fonte):
        sha = hashlib.sha256(raw).hexdigest()
        if sha not in invii:
            invii[sha] = esamina_invio(Invio(riferimento, raw, fonte), leggi_relata)
        return {**invii[sha], "riferimento": riferimento, "fonte": fonte}

    return analizza, invii


def _leggi_fonte(raw, riferimento, fonte, casella, verifica, analizza):
    tipo = tipo_eml_storico(raw)
    if tipo == "invio":
        analisi = analizza(raw, riferimento, fonte)
        esito = EsitoRicevuta(riferimento, hashlib.sha256(raw).hexdigest(), "non_ricevuta",
                              firmatario={"_tipo_eml": "invio", "_msgid": analisi["message_id"]})
    elif tipo == "ricevuta":
        esito = verifica(raw, riferimento=riferimento, casella_studio=casella)
        analisi = None
    else:
        esito = EsitoRicevuta(riferimento, hashlib.sha256(raw).hexdigest(), "non_ricevuta")
        analisi = None
    voce = esito.come_dizionario()
    voce.update(tipo_eml=tipo, msgid=voce["msgid"] or esito.firmatario.get("_msgid", ""),
                ripetibile=esito.ripetibile, _casella=casella.strip().casefold())
    if esito.codice == "non_ricevuta":
        voce["motivo"] = ""
    if analisi is not None:
        voce["analisi_invio"] = analisi
    if esito.verificata and esito.ricevuta.tipo == "avvenuta-consegna":
        originale = originale_certificato(raw)
        if originale:
            voce["analisi_originale"] = analizza(originale, f"{riferimento}#postacert.eml", "ricevuta_completa")
    return voce


def esamina_fascicolo(fascicolo: Any, *, conn: Any, tenant: str, casella: str, registro: Any, indice: IndiceCasella,
                      leggi_bytes: Callable[[str, Any], bytes], verifica: Callable[..., EsitoRicevuta] = verifica_ricevuta_gestore,
                      lettore_relata=leggi_relata_file, tenant_letture: str | None = None) -> dict[str, Any]:
    """Legge le sole fonti nuove/cambiate, poi ricompone la prova dai riscontri SQL.

    Le fonti documento hanno prenotazione nel controllore. Per quelle della casella
    senza Oggetto censito, il vincolo è fonte/hash e CAS del DB studio: nessuna
    transazione distribuita né ricevuta fittizia nel registro delle letture.
    """
    from pct.registro_letture.controller_modello import FonteSuperata, StatoPrenotazione
    from pct.registro_letture.modello import impronta_inventario
    from web.services.archivio_letture_runtime import _formato_documento

    fascicolo_id = str(fascicolo.id)
    tenant_letture = tenant_letture or tenant
    oggetti = [o for o in registro.oggetti(tenant_letture, fascicolo_id) if o.presente]
    per_id = {o.oggetto_id: o for o in oggetti if o.tipo == "documento"}
    impronte = {k: str(o.sha256 or "").lower() for k, o in per_id.items()}
    per_fonte = {}
    if impronte_documenti_fascicolo(fascicolo, oggetti) != impronte_oggetti(oggetti):
        raise FonteSuperata("Metadati del fascicolo non allineati all’inventario corrente.")
    eml = [d for d in fascicolo.documenti if _formato_documento(d) == ".eml"]
    riga = registro.impronta_fascicolo(tenant_letture, fascicolo_id, LETTORE)
    if not eml and not any(o.tipo == "pec" for o in oggetti) and not riga:
        return {"esaminato": False}
    assicura_schema(conn)
    salvati = ricevute_salvate(conn, tenant=tenant, fascicolo_id=fascicolo_id)
    eml_ids = {str(d.id) for d in eml}
    noti = {_id(v.get("msgid")) for k, v in salvati.items() if k in eml_ids and v.get("msgid")}
    noti |= riferimenti_pec_censiti(indice, oggetti)
    voci_casella = [v for m in noti for v in indice.inviati.get(m, []) + indice.ricevute.get(m, [])]
    inventario = impronta_inventario(oggetti)
    impronta = _impronta_fascicolo(inventario, casella, voci_casella)
    checkpoint = json.loads(str((riga or {}).get("esito_json") or "{}"))
    precedente = checkpoint.get("impronta_completa", "")
    revisione_iniziale = revisione_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id)
    versioni = {str(v.get("_versione") or "") for v in salvati.values()} | {VERSIONE}
    legacy = {hashlib.sha256("|".join([v, inventario, casella.casefold(),
              *sorted(f"{r.get('id')}:{r.get('eml_sha256')}" for r in voci_casella)]).encode()).hexdigest() for v in versioni}
    if (riga and riga.get("stato") == "completa" and precedente in {impronta, *legacy}
            and checkpoint.get("revisione_riscontri", revisione_iniziale) == revisione_iniziale):
        return {"esaminato": False, "invariato": True}

    analizza, analisi_per_hash = _derivazioni(salvati, lettore_relata)
    invii_noti = {_id(v.get("msgid")) for k, v in salvati.items()
                  if k in eml_ids and v.get("impronta") == impronte.get(k) and v.get("tipo_eml") == "invio"}
    originali_legacy = {}
    for k, v in sorted(salvati.items()):
        if (k in eml_ids and v.get("impronta") == impronte.get(k) and v.get("verificata")
                and v.get("tipo") == "avvenuta-consegna" and not v.get("analisi_originale")):
            originali_legacy.setdefault(_id(v.get("msgid")), k)
    correnti: dict[str, dict] = {}
    bloccati: dict[str, str] = {}
    non_censite: set[str] = set()
    letture_nuove = 0
    revisione_attesa = revisione_iniziale

    def esamina(riferimento, sha, leggi, fonte, oggetto=None):
        nonlocal letture_nuove, revisione_attesa
        if oggetto is not None:
            per_fonte[riferimento] = oggetto
        elif fonte == "casella":
            non_censite.add(riferimento)
        if oggetto is not None and not sha:
            bloccati[riferimento] = "impronta_chiara_non_disponibile"
            return
        noto = salvati.get(riferimento)
        cache = bool(noto and sha and noto.get("impronta") == sha
                     and (noto.get("_casella") == casella.strip().casefold()
                          or (not noto.get("_casella") and (not noto.get("verificata")
                              or set(noto.get("mittenti") or ()) == {casella.strip().casefold()}))))
        prenotazione = None
        if oggetto is not None:
            decisione = registro.prenota_lettura(tenant_letture, fascicolo_id, oggetto, LETTORE)
            if decisione.stato == StatoPrenotazione.OCCUPATA:
                bloccati[riferimento] = "lettura_occupata"
                return
            if decisione.stato == StatoPrenotazione.ACQUISITA:
                prenotazione = decisione.prenotazione
            elif not cache:
                bloccati[riferimento] = "derivazione_non_disponibile"
                return
        recupero = bool(prenotazione and prenotazione.recupero_generazione > 0)
        if cache and noto.get("tipo_eml") == "invio" and not noto.get("analisi_invio") and sha in analisi_per_hash:
            noto = {**noto, "analisi_invio": {**analisi_per_hash[sha], "riferimento": riferimento, "fonte": fonte}}
        mancante = cache and noto.get("tipo_eml") == "invio" and not noto.get("analisi_invio")
        if cache and originali_legacy.get(_id(noto.get("msgid"))) == riferimento:
            pronti = {_id(v[k]["message_id"]) for v in correnti.values()
                       for k in ("analisi_invio", "analisi_originale") if v.get(k)}
            mancante = mancante or (_id(noto.get("msgid")) not in invii_noti | pronti)
        if cache and not recupero and not mancante:
            correnti[riferimento] = {k: v for k, v in noto.items() if k != "_versione"}
            if prenotazione is None:
                return
        elif oggetto is None and fonte == "documento":
            bloccati[riferimento] = "fonte_non_censita"
            return
        with registro.lettura_in_corso(prenotazione) if prenotazione else nullcontext():
            if mancante and not recupero:
                voce = {k: v for k, v in noto.items() if k != "_versione"}
                bloccati[riferimento] = "cache_estrazione_assente"
            elif riferimento in correnti and not recupero:
                voce = correnti[riferimento]
            else:
                raw = leggi()
                if not sha or hashlib.sha256(raw).hexdigest() != sha:
                    raise FonteSuperata("Impronta della fonte diversa da quella censita.")
                voce = _leggi_fonte(raw, riferimento, fonte, casella, verifica, analizza)
                letture_nuove += 1
            stato = "errore" if mancante and not recupero else (
                "letto" if voce["verificata"] or voce["codice"] == "non_ricevuta" else "errore")
            with registro.pubblicazione_lettura(prenotazione) if prenotazione else nullcontext():
                with pubblicazione_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id,
                                          revisione_attesa=revisione_attesa) as revisione_pubblicata:
                    registra_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id, versione=VERSIONE,
                                   ricevute=[voce], spedizioni=[])
                concludi_transazione(conn)
                revisione_attesa = revisione_pubblicata
                if prenotazione:
                    registra_date_ricevuta(registro, tenant_letture, fascicolo_id, oggetto, voce)
                    registro.segna_letto(tenant_letture, fascicolo_id, oggetto, LETTORE, versione=VERSIONE, stato=stato,
                                        esito={"codice": bloccati.get(riferimento) or voce["codice"],
                                               "verificata": voce["verificata"], "impronta": sha})
            correnti[riferimento] = voce

    # Prima fonti nuove e invii: una nuova copia utile può già risolvere un buco legacy.
    for documento in sorted(eml, key=lambda d: (
            str(d.id) in salvati, salvati.get(str(d.id), {}).get("tipo_eml") != "invio", str(d.id))):
        riferimento = str(documento.id)
        esamina(riferimento, impronte.get(riferimento, ""), lambda d=documento: leggi_bytes(fascicolo_id, d),
                "documento", per_id.get(riferimento))
    msgid = {_id(v.get("msgid")) for v in correnti.values() if v.get("msgid")} | riferimenti_pec_censiti(indice, oggetti)
    voci_casella = []
    for m in sorted(msgid):
        for voce in indice.inviati.get(m, []) + indice.ricevute.get(m, []):
            riferimento = f"casella:{voce.get('id')}"
            if riferimento in correnti:
                continue
            voci_casella.append(voce)
            esamina(riferimento, str(voce.get("eml_sha256") or "").lower(), lambda v=voce: indice.raw(v), "casella",
                    oggetto_pec_corrispondente(oggetti, voce))
    fonti = {**impronte_oggetti(oggetti), **{f"casella:{v.get('id')}": str(v.get("eml_sha256") or "").lower() for v in voci_casella}}
    if impronte_oggetti(registro.oggetti(tenant_letture, fascicolo_id)) != impronte_oggetti(oggetti):
        raise FonteSuperata("Inventario cambiato prima della pubblicazione della prova.")

    if (not letture_nuove and precedente == _impronta_fascicolo(inventario, casella, voci_casella)
            and checkpoint.get("revisione_riscontri") == revisione_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id)
            and checkpoint.get("derivazioni_mancanti", {}) == bloccati):
        return {"esaminato": False, "invariato": True}
    esiti = [esito_da_dizionario(v) for v in correnti.values()]
    preparati = [v[k] for v in correnti.values() for k in ("analisi_invio", "analisi_originale") if v.get(k)]
    spedizioni = prova_spedizioni(esiti, [], casella_studio=casella, documenti=impronte,
                                  leggi_relata_file=lettore_relata, invii_esaminati=preparati)
    conteggio = {"creati": 0, "invariati": 0, "da_rivedere": 0, "respinti": 0}
    if not bloccati:
        with registro.pubblicazione_evento() as registro_conn:
            verifica_inventario(registro, registro_conn, tenant_letture, fascicolo_id, oggetti)
            with pubblicazione_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id,
                                      revisione_attesa=revisione_attesa) as revisione_pubblicata:
                conteggio = registra_spedizioni(conn, tenant=tenant, fascicolo_id=fascicolo_id, casella=casella,
                                                spedizioni=spedizioni, ricevute=correnti)
                registra_esiti(conn, tenant=tenant, fascicolo_id=fascicolo_id, versione=VERSIONE,
                               ricevute=[], spedizioni=spedizioni, fonti=fonti, casella=casella)
                for riferimento, oggetto in per_fonte.items():
                    if riferimento in correnti:
                        registra_date_ricevuta(registro, tenant_letture, fascicolo_id, oggetto, correnti[riferimento])
                registra_perfezionamenti(registro, tenant_letture, fascicolo_id, per_fonte, spedizioni, fonti, casella)
            concludi_transazione(conn)
            revisione_attesa = revisione_pubblicata
    errori = sum(bool(e.codice and e.codice != "non_ricevuta") for e in esiti)
    dubbi = sum(not s.provata for s in spedizioni)
    completa = not (bloccati or errori or dubbi or non_censite)
    segnala = conteggio["creati"] or conteggio["da_rivedere"] or letture_nuove or precedente != _impronta_fascicolo(inventario, casella, voci_casella)
    with registro.pubblicazione_evento() as registro_conn:
        verifica_inventario(registro, registro_conn, tenant_letture, fascicolo_id, oggetti)
        registro.segna_fascicolo(
            tenant_letture, fascicolo_id, LETTORE, impronta=inventario, oggetti_totali=len({(o.tipo, o.oggetto_id) for o in per_fonte.values()}),
            oggetti_letti=len({(o.tipo, o.oggetto_id) for k, o in per_fonte.items() if k in correnti and k not in bloccati
                              and (correnti[k]["verificata"] or correnti[k]["codice"] == "non_ricevuta")}),
            stato="completa" if completa else ("errore" if errori else "parziale"), versione=VERSIONE,
            esito={"impronta_completa": _impronta_fascicolo(inventario, casella, voci_casella),
                   "impronta_fonti": impronta_fonti(fonti, casella), "derivazioni_mancanti": bloccati,
                   "revisione_riscontri": revisione_attesa, "fonti_casella_senza_prenotazione": sorted(non_censite),
                   "provate": sum(s.provata for s in spedizioni) if not bloccati else 0, "dubbi": dubbi, "errori": errori},
        )
        if segnala:
            registro.accoda_evento(tenant_letture, fascicolo_id, presidi=True)
    if segnala:
        _ricalcola(fascicolo_id)
    return {"esaminato": True, **conteggio, "letture_nuove": letture_nuove, "derivazioni_mancanti": bloccati,
            "fonti_casella_senza_prenotazione": sorted(non_censite),
            "ricevute": sum(e.codice != "non_ricevuta" for e in esiti),
            "ricevute_verificate": sum(e.verificata for e in esiti),
            "provate": sum(s.provata for s in spedizioni) if not bloccati else 0, "dubbi": dubbi, "errori": errori}


def _ricalcola(fascicolo_id: str) -> None:
    try:
        from web.services.lettura_cache import invalida_lettura
        from web.services.pannelli_pronti_runtime import segnala_scrittura_fascicolo

        invalida_lettura(fascicolo_id)
        segnala_scrittura_fascicolo(fascicolo_id)
    except Exception as exc:
        logger.info("Pannelli non segnalati dopo le notifiche storiche di %s: %s", fascicolo_id, exc)


def _carico_alto() -> bool:
    try:
        return os.getloadavg()[0] > 1.5 * (os.cpu_count() or 1)
    except OSError:
        return False


def giro(app, *, limite: int = 30, secondi: float = 240.0) -> dict[str, int]:
    """Un giro per studio, a piccoli lotti: si ferma a ``limite`` fascicoli esaminati, al tempo o col carico alto."""
    from flask import g

    from web.helpers import _studio_db, get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento
    from web.services.bozze_passi_runtime import _contesto_studio
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.pannelli_pronti_sfondo import studi
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    totale = {"fascicoli": 0, "invariati": 0, "creati": 0, "da_rivedere": 0, "provate": 0, "dubbi": 0, "errori": 0, "fermato": 0}
    inizio = time.monotonic()
    for owner, _data_paths in studi(app):
        with _contesto_studio(app, owner):
            casella = _casella_studio()
            db = _studio_db("FASCICOLI_DB")
            if not casella or db is None:
                continue
            tenant = _tenant_id()
            registro = registro_corrente()
            indice = indice_casella((getattr(g, "data_paths", {}) or {}).get("EMAIL_CASELLA_DB"), conn=db.conn, tenant=tenant)
            for fascicolo in get_fascicoli().tutti(archiviati=True):
                if totale["fascicoli"] >= limite or time.monotonic() - inizio > secondi or _carico_alto():
                    totale["fermato"] = 1
                    return totale
                try:
                    esito = esamina_fascicolo(fascicolo, conn=db.conn, tenant=tenant, casella=casella, registro=registro,
                                              indice=indice, leggi_bytes=_bytes_documento, tenant_letture=tenant_corrente())
                except Exception as exc:  # un fascicolo non ferma gli altri
                    logger.warning("Notifiche PEC storiche non verificate per %s: %s", getattr(fascicolo, "id", "?"), exc)
                    totale["errori"] += 1
                    try:
                        concludi_transazione(db.conn, annulla=True)
                    except Exception:
                        pass
                    continue
                if esito.get("invariato"):
                    totale["invariati"] += 1
                if not esito.get("esaminato"):
                    continue
                totale["fascicoli"] += 1
                for chiave in ("creati", "da_rivedere", "provate", "dubbi"):
                    totale[chiave] += int(esito.get(chiave) or 0)
    return totale


__all__ = ["IndiceCasella", "LETTORE", "esamina_fascicolo", "giro", "indice_casella", "leggi_relata_file"]
