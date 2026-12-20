"""Controllo dell'integrità dei documenti conservati dallo studio, in sola lettura.

Risponde ogni notte a una domanda: **il software ha creato o lasciato un documento difettoso?** Per ogni
file dei fascicoli, delle copie per l'AI e degli allegati di posta verifica che:

- sia leggibile dall'utente dell'app (permessi e proprietario);
- non sia vuoto;
- se è cifrato a riposo (``PCTENC``), si decifri con la chiave dello studio;
- la sua impronta SHA-256 sia quella registrata nell'inventario del fascicolo.

Di ogni difetto registra la data del file, la data in cui è stato rilevato e la causa probabile, così il
giorno dopo si sa che cosa è successo. Il controllo non modifica mai i documenti: scrive solo il proprio
registro (``intelligence/integrita_documenti.json``). È incrementale: un file già controllato si rilegge solo
se da allora è stato modificato o sostituito.

Base normativa: art. 20 CAD e art. 3 D.M. 44/2011 (integrità e immodificabilità del documento informatico).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from zoneinfo import ZoneInfo

from pct.document_crypto import ENC_MAGIC, doc_key

logger = logging.getLogger(__name__)
ROME_TZ = ZoneInfo("Europe/Rome")
NOME_REGISTRO = "integrita_documenti.json"  # difetti aperti, ultimo giro e punto di ripresa: piccolo
CARTELLE_CONTROLLATE = ("fascicoli/documenti", "fascicoli/documenti_ai", "email/allegati", "email/eml")
DURATA_MASSIMA_S = 20 * 60
_BLOCCO = 1024 * 1024

# Codice → (descrizione per l'avvocato, causa probabile).
CAUSE: dict[str, tuple[str, str]] = {
    "non_leggibile": (
        "Il file esiste ma l'app non lo può aprire.",
        "Creato da un processo che gira con un altro utente (scheduler o OCR come amministratore) con permessi riservati.",
    ),
    "vuoto": (
        "Il file è vuoto (0 byte).",
        "Scrittura interrotta prima di salvare il contenuto, o caricamento di un file vuoto.",
    ),
    "cifrato_ricodificato": (
        "Documento cifrato riscritto come testo: non si decifra più.",
        "Un programma lo ha aperto come testo e risalvato in UTF-8 (vecchia riparazione notturna della codifica, fino al 20/11/2026).",
    ),
    "cifrato_troncato": (
        "Documento cifrato incompleto.",
        "Scrittura interrotta a metà o copia parziale.",
    ),
    "doppia_cifratura": (
        "Documento cifrato due volte.",
        "Un salvataggio ha cifrato un contenuto che era già cifrato.",
    ),
    "cifrato_non_decifrabile": (
        "Documento cifrato che non si decifra con la chiave dello studio.",
        "Cifrato con un'altra chiave (altro ambiente) oppure alterato o troncato dopo il salvataggio.",
    ),
    "chiave_mancante": (
        "Documento cifrato, ma la chiave dei documenti non è configurata.",
        "Configurazione: variabile PCT_DOC_KEY assente in questo processo.",
    ),
    "impronta_diversa": (
        "Il file non corrisponde all'impronta registrata nel fascicolo.",
        "Il file è stato cambiato senza passare dall'archivio del fascicolo (inventario non aggiornato).",
    ),
    "non_controllabile": (
        "Il file non si è potuto controllare.",
        "Errore di lettura del disco.",
    ),
}


@dataclass(frozen=True, slots=True)
class Difetto:
    percorso: str
    codice: str
    descrizione: str
    causa: str
    recuperabile: bool = False
    dimensione: int = 0
    modificato_il: str = ""
    rilevato_il: str = ""
    dettaglio: str = ""


def _ora() -> str:
    return datetime.now(ROME_TZ).isoformat(timespec="seconds")


def _data_file(secondi: float) -> str:
    return datetime.fromtimestamp(secondi, ROME_TZ).isoformat(timespec="seconds")


def _difetto(percorso: str, codice: str, stato: os.stat_result | None, *, recuperabile: bool = False,
             dettaglio: str = "") -> Difetto:
    descrizione, causa = CAUSE[codice]
    return Difetto(
        percorso=percorso, codice=codice, descrizione=descrizione, causa=causa, recuperabile=recuperabile,
        dimensione=int(stato.st_size) if stato else 0,
        modificato_il=_data_file(stato.st_mtime) if stato else "", rilevato_il=_ora(), dettaglio=dettaglio,
    )


def diagnosi_cifrato(data: bytes, *, prova_recupero: bool = True) -> tuple[str, bool]:
    """Perché un ``PCTENC`` non va: ``(codice, recuperabile)``; codice vuoto se si decifra regolarmente."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    chiave = doc_key()
    if not chiave:
        return "chiave_mancante", False
    corpo = data[len(ENC_MAGIC):]
    if len(corpo) < 12 + 16:
        return "cifrato_troncato", False
    try:
        chiaro = AESGCM(chiave).decrypt(corpo[:12], corpo[12:], None)
    except InvalidTag:
        from pct.recupero_ricodifica import recupera_cifrato_ricodificato, sembra_ricodificato_come_testo

        if sembra_ricodificato_come_testo(data):
            recuperabile = bool(prova_recupero and recupera_cifrato_ricodificato(data) is not None)
            return "cifrato_ricodificato", recuperabile
        return "cifrato_non_decifrabile", False
    if chiaro.startswith(ENC_MAGIC):
        return "doppia_cifratura", True
    return "", False


def diagnosi_file(percorso: Path, *, nome: str = "", impronta_attesa: str = "", prova_recupero: bool = True) -> Difetto | None:
    """Controlla un file senza modificarlo; ``None`` se è integro."""
    nome = nome or str(percorso)
    try:
        stato = os.stat(percorso)
    except OSError:
        return None  # sparito durante il giro: non è un difetto del file
    try:
        with open(percorso, "rb") as flusso:
            testa = flusso.read(len(ENC_MAGIC))
            if stato.st_size == 0:
                return _difetto(nome, "vuoto", stato)
            cifrato = testa == ENC_MAGIC
            if not cifrato and not impronta_attesa:
                return None  # in chiaro e fuori inventario: basta che si apra
            impronta = hashlib.sha256(testa)
            pezzi = [testa] if cifrato else None
            while blocco := flusso.read(_BLOCCO):
                impronta.update(blocco)
                if pezzi is not None:
                    pezzi.append(blocco)
    except PermissionError as exc:
        proprietario = f"proprietario {stato.st_uid}, permessi {stato.st_mode & 0o777:o}"
        return _difetto(nome, "non_leggibile", stato, dettaglio=f"{proprietario}; {exc.strerror or ''}".strip("; "))
    except OSError as exc:
        return _difetto(nome, "non_controllabile", stato, dettaglio=str(exc.strerror or exc))
    if pezzi is not None:
        codice, recuperabile = diagnosi_cifrato(b"".join(pezzi), prova_recupero=prova_recupero)
        if codice:
            return _difetto(nome, codice, stato, recuperabile=recuperabile)
    if impronta_attesa and impronta.hexdigest() != impronta_attesa.strip().lower():
        return _difetto(nome, "impronta_diversa", stato,
                        dettaglio=f"attesa {impronta_attesa[:12]}…, trovata {impronta.hexdigest()[:12]}…")
    return None


def _da_saltare(nome: str) -> bool:
    # File di servizio (blocchi, provvisori di una scrittura in corso): non sono documenti.
    return nome.startswith(".") or nome.endswith((".lock", ".tmp"))


def _file_delle_cartelle(radice: Path, cartelle: Iterable[str], cursore: tuple[str, ...] = ()) -> Iterable[tuple[str, Path]]:
    """I file in ordine fisso (nome per nome, cartelle comprese); con ``cursore`` riprende dopo quel file."""

    def visita(cartella: Path, parti: tuple[str, ...]) -> Iterable[tuple[str, Path]]:
        try:
            voci = sorted(os.scandir(cartella), key=lambda voce: voce.name)
        except OSError:
            return
        for voce in voci:
            qui = (*parti, voce.name)
            try:
                if voce.is_symlink():
                    continue
                if voce.is_dir(follow_symlinks=False):
                    if cursore and qui < cursore[: len(qui)]:
                        continue  # cartella già visitata per intero nei giri precedenti
                    yield from visita(Path(voce.path), qui)
                elif voce.is_file(follow_symlinks=False) and not _da_saltare(voce.name):
                    if cursore and qui <= cursore:
                        continue
                    yield "/".join(qui), Path(voce.path)
            except OSError:
                continue

    for cartella in sorted(cartelle):
        parti = tuple(cartella.split("/"))
        base = radice.joinpath(*parti)
        if base.is_dir() and not (cursore and parti < cursore[: len(parti)]):
            yield from visita(base, parti)


def percorso_registro(radice: str | os.PathLike[str]) -> Path:
    return Path(radice) / "intelligence" / NOME_REGISTRO


def leggi_registro(radice: str | os.PathLike[str]) -> dict[str, Any]:
    try:
        dati = json.loads(percorso_registro(radice).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dati = {}
    if not isinstance(dati, dict):
        dati = {}
    if not isinstance(dati.get("difetti"), dict):
        dati["difetti"] = {}
    return dati


def controlla_studio(
    radice: str | os.PathLike[str],
    *,
    impronte: Mapping[str, str] | None = None,
    cartelle: Iterable[str] = CARTELLE_CONTROLLATE,
    durata_massima_s: float | None = DURATA_MASSIMA_S,
    completo: bool = False,
    salva: bool = True,
    orologio: Callable[[], float] = time.monotonic,
    adesso_ns: Callable[[], int] = time.time_ns,
) -> dict[str, Any]:
    """Controlla i documenti di uno studio e aggiorna il registro dei difetti.

    ``impronte``: percorso relativo alla radice dello studio → SHA-256 registrato nell'inventario.

    Incrementale senza elenco dei file: il registro ricorda solo l'istante d'inizio dell'ultimo giro
    concluso. Si rilegge un file solo se da allora è cambiato il contenuto o lo stato (data di modifica o
    di cambio dei metadati: quest'ultima non si può retrodatare, quindi una riscrittura si vede sempre).
    Se il tempo massimo scade, il giro successivo riprende dal file raggiunto. ``completo=True`` rilegge tutto.
    Restituisce il riepilogo del giro: controllati, invariati, difetti aperti, nuovi, risolti.
    """
    radice = Path(radice)
    impronte = impronte or {}
    registro = leggi_registro(radice)
    difetti: dict[str, dict[str, Any]] = registro["difetti"]
    stato_giro = registro.get("giro") if isinstance(registro.get("giro"), dict) else {}
    soglia_ns = 0 if completo else int(stato_giro.get("concluso_da_ns") or 0)
    cursore = tuple(str(stato_giro.get("cursore") or "").split("/")) if stato_giro.get("cursore") else ()
    inizio_ns = int(stato_giro.get("inizio_ns") or 0) if cursore else adesso_ns()
    scadenza = orologio() + durata_massima_s if durata_massima_s else None
    letti = invariati = 0
    nuovi: list[dict[str, Any]] = []
    risolti: list[str] = []
    ultimo = ""

    def esamina(relativo: str, percorso: Path) -> None:
        difetto = diagnosi_file(percorso, nome=relativo, impronta_attesa=str(impronte.get(relativo) or ""))
        if difetto is None:
            if difetti.pop(relativo, None) is not None:
                risolti.append(relativo)
            return
        voce = asdict(difetto)
        precedente = difetti.get(relativo)
        if precedente and precedente.get("codice") == difetto.codice:
            voce["rilevato_il"] = precedente.get("rilevato_il") or voce["rilevato_il"]
        else:
            nuovi.append(voce)
        difetti[relativo] = voce

    # I difetti già noti si riguardano a ogni giro: sono pochi, e così si chiudono da soli quando spariscono.
    for relativo in list(difetti):
        percorso = radice / relativo
        if not percorso.is_file():
            difetti.pop(relativo, None)
            risolti.append(relativo)
            continue
        esamina(relativo, percorso)
    gia_esaminati = set(difetti)
    interrotto = False
    for relativo, percorso in _file_delle_cartelle(radice, cartelle, cursore):
        if scadenza is not None and orologio() >= scadenza:
            interrotto = True
            break
        ultimo = relativo
        if relativo in gia_esaminati:
            continue
        try:
            stato = os.stat(percorso)
        except OSError:
            continue
        if max(stato.st_mtime_ns, stato.st_ctime_ns) <= soglia_ns:
            invariati += 1
            continue
        letti += 1
        esamina(relativo, percorso)
    if interrotto:
        # Senza progresso (primo file oltre il tempo) il cursore resta quello di prima.
        registro["giro"] = {"concluso_da_ns": soglia_ns if not completo else int(stato_giro.get("concluso_da_ns") or 0),
                            "inizio_ns": inizio_ns, "cursore": ultimo or "/".join(cursore)}
    else:
        # Un minuto di margine: un file scritto mentre il giro partiva si rilegge al prossimo.
        registro["giro"] = {"concluso_da_ns": max(0, inizio_ns - 60 * 1_000_000_000), "inizio_ns": 0, "cursore": ""}
    riepilogo = {
        "eseguito_il": _ora(), "completo": not interrotto, "controllati": letti, "invariati": invariati,
        "difetti_aperti": len(difetti), "nuovi": len(nuovi), "risolti": len(risolti),
    }
    registro["ultimo_giro"] = riepilogo
    if salva:
        from pct.scrittura_sicura import crea_cartella, scrivi_atomico

        destinazione = percorso_registro(radice)
        crea_cartella(destinazione.parent)
        scrivi_atomico(destinazione, json.dumps(registro, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return {**riepilogo, "nuovi_difetti": nuovi, "difetti": list(difetti.values())}


def difetti_studio(radice: str | os.PathLike[str]) -> dict[str, Any]:
    """I difetti aperti dello studio e l'ultimo giro, dal registro (nessun documento viene aperto)."""
    registro = leggi_registro(radice)
    voci = sorted(registro["difetti"].values(), key=lambda voce: str(voce.get("rilevato_il") or ""), reverse=True)
    return {"ultimo_giro": registro.get("ultimo_giro") or {}, "difetti": voci}


def difetti_fascicolo(radice: str | os.PathLike[str], fascicolo_id: str) -> list[dict[str, Any]]:
    """I difetti aperti dei documenti di un fascicolo (cartella dei documenti e copie per l'AI)."""
    fascicolo_id = str(fascicolo_id or "").strip()
    if not fascicolo_id:
        return []
    prefissi = (f"fascicoli/documenti/{fascicolo_id}/", f"fascicoli/documenti_ai/{fascicolo_id}/")
    return [voce for voce in difetti_studio(radice)["difetti"] if str(voce.get("percorso") or "").startswith(prefissi)]


__all__ = [
    "CARTELLE_CONTROLLATE", "CAUSE", "Difetto", "controlla_studio", "diagnosi_cifrato", "diagnosi_file",
    "difetti_fascicolo", "difetti_studio", "leggi_registro", "percorso_registro",
]
