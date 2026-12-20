"""Giro notturno di riparazione dei documenti difettosi di uno studio, in piena autonomia.

Ogni documento difettoso si segna da solo con il motivo (ricevuta negativa del registro delle letture); di
notte questo giro prende le ricevute in errore dell'indice documentale e, per codice di guasto
(``pct/document_intelligence/riparazione/piano.py``):

* chiede la rilettura del solo documento: l'estrattore ripara una copia di lettura e la rilegge;
* ricostruisce l'originale cifrato rovinato dalla vecchia riparazione UTF-8, accettandolo solo se il sigillo
  AES-GCM conferma che è identico a quello scritto in origine; il file danneggiato si conserva a parte;
* per permessi, file assente e chiave mancante indica percorso, fonte o configurazione da correggere e riparte
  da solo quando la causa è rimossa.

L'esito (riparato con quale strumento, oppure non riparabile con il motivo e l'azione) resta nella ricevuta del
registro e si legge nel pannello «Letture e verifiche». Tentativi limitati con attesa crescente. L'originale
non si modifica mai (art. 20 CAD, art. 3 D.M. 44/2011). Mai nella finestra diurna.
"""
from __future__ import annotations

import json
import logging
import os
import stat
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

from pct.document_intelligence.riparazione import piano
from pct.document_intelligence.riparazione.tentativi import (
    TENTATIVI_MASSIMI,
    RegistroTentativi,
    adesso,
    chiave,
    copia_del_danneggiato,
    data_italiana,
    scadi_copie_del_danneggiato,
)
from pct.registro_letture.recuperi import lettura_interrotta

logger = logging.getLogger(__name__)
LETTORE = "indice_documentale"
DOCUMENTI_PER_GIRO = 60
ORE_TRA_DUE_GIRI = 6
# Dopo un giro non riuscito (studio non raggiungibile, registro bloccato) si riprova non prima di un'ora:
# nessuna ripetizione a ogni passaggio del pianificatore, nessun log ripetuto.
ORE_DOPO_UN_ERRORE = 1


def radice_studio(percorsi: dict[str, Any]) -> Path:
    return Path(str(percorsi["FASCICOLI_DOCS"])).resolve().parent.parent


def _ricevute_in_errore(registro: Any, tenant: str) -> list[dict[str, Any]]:
    with registro.connection() as conn:
        righe = conn.execute(
            "SELECT l.fascicolo_id,l.oggetto_id,l.sha256,l.esito_json FROM letture l JOIN letture_oggetti o "
            "ON o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
            "WHERE l.tenant_id=? AND l.lettore=? AND l.tipo='documento' AND l.stato='errore' AND o.presente=1 "
            "ORDER BY l.fascicolo_id,l.oggetto_id", (str(tenant), LETTORE)).fetchall()
    return [dict(riga) for riga in righe]


def _esito(testo: Any) -> dict[str, Any]:
    try:
        valore = json.loads(testo or "{}")
    except (TypeError, ValueError):
        return {}
    return valore if isinstance(valore, dict) else {}


def _annota(registro: Any, tenant: str, fascicolo_id: str, oggetto: Any, esito: dict[str, Any], nota: str,
            riparazione: dict[str, Any]) -> None:
    """Aggiunge alla ricevuta negativa l'esito della riparazione, lasciando intatto il motivo del guasto."""
    base = str(esito.get("motivo_guasto") or esito.get("motivo") or "")
    nuovo = {**esito, "motivo_guasto": base, "motivo": (base + " " + nota).strip(), "riparazione": riparazione}
    if _senza_data(nuovo) == _senza_data(esito):
        return  # stessa nota e stesso esito: la ricevuta definitiva non si riscrive a ogni giro
    try:
        registro.segna_letto(tenant, fascicolo_id, oggetto, LETTORE, stato="errore", esito=nuovo)
    except Exception as exc:  # fonte cambiata o in lettura proprio ora: la nota si scrive al giro successivo
        logger.info("Esito della riparazione non annotato per %s/%s: %s", fascicolo_id, oggetto.oggetto_id,
                    type(exc).__name__)


def _senza_data(esito: dict[str, Any]) -> dict[str, Any]:
    riparazione = esito.get("riparazione")
    if not isinstance(riparazione, dict):
        return esito
    return {**esito, "riparazione": {k: v for k, v in riparazione.items() if k not in {"data", "tentativi"}}}


def _fonte_di_recupero(documento: Any) -> str:
    if str(getattr(documento, "fonte_documento", "") or "") == "PORTALE_TELEMATICO":
        deposito = str(getattr(documento, "data_deposito_portale", "") or "")
        return ("il portale telematico" + (f" (deposito del {data_italiana(deposito) or deposito})" if deposito else "")
                + ": riscaricare il documento dal fascicolo telematico")
    if str(getattr(documento, "msg_id_portale", "") or "") or "pec" in str(getattr(documento, "origine", "") or "").lower():
        return "il messaggio PEC da cui è arrivato: riaprire il messaggio e salvare di nuovo l'allegato nel fascicolo"
    return "la copia dello studio: ricaricare il documento originale nel fascicolo"


def _permessi(percorso: Path) -> str:
    try:
        dati = percorso.stat()
        return f"proprietario {dati.st_uid}:{dati.st_gid}, permessi {stat.filemode(dati.st_mode)}"
    except OSError as exc:
        return f"stato non leggibile ({type(exc).__name__})"


def _configurazione(codice: str, percorso: Path | None, documento: Any) -> tuple[bool, str]:
    """(causa rimossa, nota per la persona): il software non cambia permessi né chiavi, li segnala."""
    if codice == "document_key_missing":
        from pct.document_crypto import doc_key

        return bool(doc_key()), ("La chiave dei documenti dello studio (PCT_DOC_KEY) non è configurata sul server: è un "
                                 "guasto di configurazione, da correggere a cura dell'amministratore. La lettura "
                                 "riparte da sola appena la chiave è disponibile.")
    if percorso is None or not percorso.exists():
        return False, ("Il file non è più nell'archivio dei documenti. Fonte da cui recuperarlo: "
                       + _fonte_di_recupero(documento) + ".")
    if codice == "source_unavailable":
        return True, ""
    if os.access(percorso, os.R_OK):
        return True, ""
    return False, (f"Il file {percorso} non è leggibile dall'utente dell'applicazione ({_permessi(percorso)}): è un "
                   "guasto di configurazione del server, l'amministratore deve correggere i permessi. La lettura "
                   "riparte da sola la notte successiva.")


def _stato_file(percorso: Path) -> tuple[int, int, int, int, int]:
    dati = os.stat(percorso, follow_symlinks=False)
    return dati.st_dev, dati.st_ino, dati.st_size, dati.st_mtime_ns, dati.st_mode


def _sostituisci_se_invariato(percorso: Path, contenuto: bytes, atteso: bytes, stato_atteso: tuple) -> bool:
    """Mette ``contenuto`` al posto di ``percorso`` solo se il file è ancora quello letto all'inizio.

    Il nuovo contenuto si prepara in un file provvisorio accanto (scrittura atomica); subito prima del cambio
    di nome il file in uso si rilegge e si confronta (inode, data di modifica, dimensione e byte): se nel
    frattempo qualcuno l'ha sostituito (nuovo caricamento, altra riparazione) non si scrive nulla.
    """
    import uuid

    from pct.scrittura_sicura import scrivi_atomico

    provvisorio: Path | None = percorso.with_name(f".{percorso.name[:80]}.ripristino-{uuid.uuid4().hex}.tmp")
    try:
        scrivi_atomico(provvisorio, contenuto, modo=stat.S_IMODE(stato_atteso[4]))
        if _stato_file(percorso) != stato_atteso or percorso.read_bytes() != atteso:
            return False
        os.replace(provvisorio, percorso)
        provvisorio = None
    finally:
        if provvisorio is not None:
            try:
                provvisorio.unlink()
            except OSError:
                pass
    try:  # il cambio di nome deve arrivare sul disco
        cartella = os.open(percorso.parent, os.O_RDONLY)
        try:
            os.fsync(cartella)
        finally:
            os.close(cartella)
    except OSError:
        pass
    return True


def ripristina_cifrato(percorso: Path, radice: Path, *, impronta_attesa: str = "") -> dict[str, Any] | None:
    """Ricostruisce l'originale cifrato identico (sigillo AES-GCM) e lo rimette al suo posto.

    Il file danneggiato non si perde: prima si copia in ``riparazioni/danneggiati`` (eliminata con il documento
    e comunque dopo 90 giorni). ``None`` se non è un file rovinato dalla vecchia riparazione UTF-8, se la
    ricostruzione non è certa o se il file è cambiato mentre lo si ricostruiva (in quel caso non si scrive).
    """
    import hashlib

    try:
        from pct.recupero_ricodifica import recupera_cifrato_ricodificato
    except ImportError:  # strumento non installato in questa versione: il documento resta in errore con l'azione
        return None
    from pct.scrittura_sicura import crea_cartella, scrivi_atomico

    if percorso.is_symlink() or not percorso.is_file():
        return None
    stato_iniziale = _stato_file(percorso)
    danneggiato = percorso.read_bytes()
    if _stato_file(percorso) != stato_iniziale:
        return None  # cambiato mentre lo si leggeva: lo riprende il giro successivo
    recupero = recupera_cifrato_ricodificato(danneggiato)
    if recupero is None:
        return None
    impronta = hashlib.sha256(recupero.cifrato_originale).hexdigest()
    copia = copia_del_danneggiato(radice, percorso, adesso())
    crea_cartella(copia.parent)
    scrivi_atomico(copia, danneggiato)
    if not _sostituisci_se_invariato(percorso, recupero.cifrato_originale, danneggiato, stato_iniziale):
        logger.warning("Ripristino dell'originale cifrato di %s non eseguito: il file è cambiato durante la "
                       "ricostruzione", percorso)
        try:
            copia.unlink()  # il danneggiato non è più quello in archivio: la sua copia non serve
        except OSError:
            pass
        return None
    return {"strumento": "ricostruzione dell'originale cifrato verificata dal sigillo AES-GCM",
            "sha256_ripristinato": impronta, "dimensione": len(recupero.cifrato_originale),
            "sha256_danneggiato": hashlib.sha256(danneggiato).hexdigest(),
            "coincide_con_inventario": bool(impronta_attesa) and impronta == impronta_attesa,
            "coppie_ripristinate": recupero.coppie_ripristinate, "copia_del_danneggiato": str(copia)}


def _chiudi_attese(registro: Any, tenant: str, tentativi: RegistroTentativi, in_errore: set[str], rapporto: dict[str, int]) -> None:
    """Le riletture chieste nei giri precedenti: chi non è più in errore è stato riparato.

    Dopo il ripristino dell'originale cifrato l'impronta del documento può essere cambiata (inventario
    riallineato all'originale verificato): la ricevuta da cercare è quella della nuova impronta, anche se la
    ricevuta in errore della vecchia resta nel registro come revisione superata.
    """
    for chiave_voce, voce in tentativi.voci().items():
        if voce.get("stato") != "richiesto":
            continue
        fascicolo_id, oggetto_id, impronta = chiave_voce.split("/", 2)
        impronte = {str(voce["impronta_ripristinata"])} if voce.get("impronta_ripristinata") else set()
        if voce.get("sha256_ripristinato"):
            # Il contenuto in chiaro si impara alla lettura e diventa l'impronta: vale quella corrente, purché il
            # file conservato sia ancora l'originale ripristinato (non un documento ricaricato nel frattempo).
            corrente = registro.oggetto(tenant, fascicolo_id, "documento", oggetto_id)
            if corrente is not None and corrente.sha256_archivio == voce["sha256_ripristinato"]:
                impronte.add(corrente.impronta)
        if chiave_voce not in in_errore:
            impronte.add(impronta)
        if not impronte:
            continue
        ricevuta = next((lettura for lettura in registro.letture(tenant, fascicolo_id, lettore=LETTORE)
                         if lettura.tipo == "documento" and lettura.oggetto_id == oggetto_id
                         and lettura.sha256 in impronte and lettura.stato == "letto"), None)
        if ricevuta is None:
            continue
        strumento = str((ricevuta.esito.get("riparazione") or {}).get("strumento") or voce.get("strumento") or "rilettura")
        voce.update(stato="riparato", strumento=strumento, aggiornato_il=adesso().isoformat())
        rapporto["riparati"] += 1
        logger.info("Documento %s/%s riparato da solo: %s", fascicolo_id, oggetto_id, strumento)


def ripara_documenti_difettosi(registro: Any, tenant: str, percorsi: dict[str, Any], fascicolo_di: Callable[[str], Any],
                               percorso_di: Callable[[str, str], Path], *, limite: int = DOCUMENTI_PER_GIRO,
                               forza: bool = False,
                               dopo_ripristino: Callable[[str], None] | None = None,
                               riallinea_impronta: Callable[..., bool] | None = None) -> dict[str, int]:
    """Un giro sullo studio. Non solleva per un documento: il guasto di uno non ferma gli altri.

    ``riallinea_impronta(fascicolo_id, documento_id, sha256=, sha256_danneggiato=, motivo=)``: se l'inventario
    del fascicolo era stato allineato al file danneggiato, dopo il ripristino lo riporta all'impronta
    dell'originale verificato dal sigillo AES-GCM (fonte certa).
    """
    from pct.scheduler_notturno import finestra_diurna

    rapporto = {"esaminati": 0, "riletture_richieste": 0, "ripristinati": 0, "riparati": 0, "da_configurare": 0,
                "non_riparabili": 0, "saltato": 0}
    radice = radice_studio(percorsi)
    tentativi = RegistroTentativi(radice)
    ora = adesso()
    if not forza:
        from pct.document_intelligence.riparazione.tentativi import _data

        ultimo, errore = _data(tentativi.dati.get("ultimo_giro")), _data(tentativi.dati.get("ultimo_errore"))
        if (finestra_diurna.in_finestra() or (ultimo and ora - ultimo < timedelta(hours=ORE_TRA_DUE_GIRI))
                or (errore and ora - errore < timedelta(hours=ORE_DOPO_UN_ERRORE))):
            rapporto["saltato"] = 1
            return rapporto
    try:
        scadi_copie_del_danneggiato(radice, ora=ora)
    except OSError:
        logger.warning("Copie scadute dei file danneggiati non eliminate", exc_info=True)
    try:
        righe = _ricevute_in_errore(registro, tenant)
    except Exception:
        # Registro non raggiungibile: il giro non si ripete a ogni passaggio, si riprova dopo un'ora.
        logger.exception("Riparazione automatica dei documenti non eseguita per %s: registro non disponibile",
                         tenant or "studio")
        registra_errore_del_giro(tentativi, ora)
        rapporto["errore"] = 1
        return rapporto
    _chiudi_attese(registro, tenant, tentativi, {chiave(r["fascicolo_id"], r["oggetto_id"], r["sha256"]) for r in righe}, rapporto)
    da_rileggere: dict[str, set[str]] = {}
    da_accodare: set[str] = set()
    for riga in righe:
        fascicolo_id, oggetto_id = str(riga["fascicolo_id"]), str(riga["oggetto_id"])
        esito = _esito(riga["esito_json"])
        if lettura_interrotta(esito):
            continue  # le letture non concluse le riprende da sé il recupero notturno dell'archivio
        try:
            oggetto = registro.oggetto(tenant, fascicolo_id, "documento", oggetto_id)
            if oggetto is None or oggetto.impronta != riga["sha256"]:
                continue  # ricevuta di una revisione superata
            rapporto["esaminati"] += 1
            codice = str(esito.get("error_code") or "")
            voce = tentativi.voce(chiave(fascicolo_id, oggetto_id, riga["sha256"]))
            voce.update(codice=codice, aggiornato_il=ora.isoformat())
            percorso, documento = _file(fascicolo_di, percorso_di, fascicolo_id, oggetto_id)
            modo = piano.via(codice)
            base = {"codice": codice, "tentativi": int(voce.get("tentativi") or 0), "data": ora.isoformat()}
            if modo == piano.DEFINITIVO:
                voce["stato"] = "non_riparabile"
                rapporto["non_riparabili"] += 1
                _annota(registro, tenant, fascicolo_id, oggetto, esito, "Nessuno strumento può ripararlo in automatico. "
                        + piano.azione(codice), {**base, "esito": "non_riparabile", "azione": piano.azione(codice)})
                continue
            if modo == piano.CONFIGURAZIONE:
                rimossa, nota = _configurazione(codice, percorso, documento)
                if not rimossa:
                    voce["stato"] = "da_configurare"
                    rapporto["da_configurare"] += 1
                    _annota(registro, tenant, fascicolo_id, oggetto, esito, nota, {**base, "esito": "da_configurare", "azione": nota})
                    continue
            if int(voce.get("tentativi") or 0) >= TENTATIVI_MASSIMI:
                if voce.get("stato") != "non_riparabile":
                    voce["stato"] = "non_riparabile"
                    nota = (f"Riparazione automatica tentata {TENTATIVI_MASSIMI} volte (ultima il "
                            f"{data_italiana(voce.get('richiesto_il'))}) senza esito. {piano.azione(codice)}")
                    _annota(registro, tenant, fascicolo_id, oggetto, esito, nota,
                            {**base, "esito": "non_riparabile", "azione": piano.azione(codice)})
                rapporto["non_riparabili"] += 1
                continue
            if not tentativi.puo_tentare(voce, ora) or rapporto["riletture_richieste"] >= limite:
                continue
            if modo == piano.CIFRATO and percorso is not None and percorso.is_file():
                ripristino = ripristina_cifrato(percorso, radice, impronta_attesa=oggetto.sha256_archivio)
                if ripristino is not None:
                    rapporto["ripristinati"] += 1
                    voce["strumento"] = ripristino["strumento"]
                    voce["sha256_ripristinato"] = ripristino["sha256_ripristinato"]
                    logger.warning("Originale cifrato di %s/%s ricostruito e verificato (sigillo AES-GCM); copia del "
                                   "file danneggiato in %s", fascicolo_id, oggetto_id, ripristino["copia_del_danneggiato"])
                    if not ripristino["coincide_con_inventario"] and riallinea_impronta is not None:
                        # L'inventario era stato allineato al file danneggiato: la fonte certa è il sigillo.
                        voce["impronta_riallineata"] = bool(riallinea_impronta(
                            fascicolo_id, oggetto_id, sha256=ripristino["sha256_ripristinato"],
                            sha256_danneggiato=ripristino["sha256_danneggiato"],
                            motivo="originale cifrato ricostruito e verificato dal sigillo AES-GCM: l'impronta "
                                   "registrata era quella del file danneggiato"))
                    if dopo_ripristino is not None:
                        dopo_ripristino(fascicolo_id)  # inventario riallineato all'originale ripristinato
                    corrente = registro.oggetto(tenant, fascicolo_id, "documento", oggetto_id)
                    if corrente is not None and corrente.impronta != riga["sha256"]:
                        # Nuova impronta: nessuna ricevuta, la legge il giro del fascicolo come fonte nuova.
                        voce["impronta_ripristinata"] = corrente.impronta
                        da_accodare.add(fascicolo_id)
            voce.update(tentativi=int(voce.get("tentativi") or 0) + 1, richiesto_il=ora.isoformat(), stato="richiesto")
            da_rileggere.setdefault(fascicolo_id, set()).add(oggetto_id)
            rapporto["riletture_richieste"] += 1
        except Exception:
            logger.exception("Riparazione automatica non eseguita per %s/%s", fascicolo_id, oggetto_id)
    for fascicolo_id, oggetti in da_rileggere.items():
        try:
            richiesta = registro.richiedi_recupero_lettore(tenant, fascicolo_id, LETTORE, oggetti=oggetti)
            if richiesta["richiesti"] or richiesta["gia_richiesti"] or fascicolo_id in da_accodare:
                registro.accoda_evento(tenant, fascicolo_id)
        except Exception:
            logger.exception("Rilettura di riparazione non richiesta per il fascicolo %s", fascicolo_id)
    tentativi.dati["ultimo_giro"] = ora.isoformat()
    tentativi.dati["ultimo_errore"] = ""
    tentativi.salva()
    if rapporto["esaminati"]:
        logger.info("Riparazione automatica dei documenti (%s): %s", tenant or "studio", rapporto)
    return rapporto


def _file(fascicolo_di, percorso_di, fascicolo_id: str, oggetto_id: str) -> tuple[Path | None, Any]:
    try:
        fascicolo = fascicolo_di(fascicolo_id)
        documento = next((d for d in getattr(fascicolo, "documenti", []) if str(d.id) == oggetto_id), None)
        return (Path(percorso_di(fascicolo_id, oggetto_id)) if documento is not None else None), documento
    except Exception:
        return None, None


def registra_errore_del_giro(tentativi: RegistroTentativi, ora: Any = None) -> None:
    """Annota il giro non riuscito: il successivo non parte prima di ``ORE_DOPO_UN_ERRORE``."""
    tentativi.dati["ultimo_errore"] = (ora or adesso()).isoformat()
    try:
        tentativi.salva()
    except Exception:
        logger.warning("Registro delle riparazioni non salvato dopo un giro non riuscito", exc_info=True)


def ripara_studio(app: Any, registro: Any, tenant_id: str, percorsi: dict[str, Any], *, forza: bool = False) -> dict[str, int]:
    """Il giro nel contesto dello studio, come la lettura in sfondo; non solleva mai.

    Un giro che non parte (contesto dello studio, archivio dei fascicoli) si registra e non si ripete prima di
    un'ora: prima l'eccezione si ingoiava senza segnare nulla e il giro ripartiva a ogni passaggio.
    """
    try:
        from web.services.proposte_storico_runtime import _contesto_studio

        with _contesto_studio(app, percorsi, tenant_id):
            from web.helpers import get_fascicoli
            from web.services.registro_letture_runtime import documento_aggiornato, tenant_corrente

            archivio = get_fascicoli()
            return ripara_documenti_difettosi(
                registro, tenant_corrente() or tenant_id, percorsi, archivio.get, archivio.percorso_documento,
                forza=forza, dopo_ripristino=documento_aggiornato,
                riallinea_impronta=getattr(archivio, "riallinea_impronta_ripristinata", None))
    except Exception:
        logger.exception("Riparazione automatica dei documenti non eseguita per %s", tenant_id or "studio")
        try:
            registra_errore_del_giro(RegistroTentativi(radice_studio(percorsi)))
        except Exception:
            logger.warning("Giro non riuscito non annotato per %s", tenant_id or "studio", exc_info=True)
        return {"errore": 1}


__all__ = ["registra_errore_del_giro", "ripara_documenti_difettosi", "ripara_studio", "ripristina_cifrato"]
