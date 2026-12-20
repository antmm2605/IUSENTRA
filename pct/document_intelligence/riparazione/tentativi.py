"""Tentativi di riparazione: pochi, con attesa crescente, ricordati per studio.

Un documento che non si ripara non si riprova all'infinito: al più ``TENTATIVI_MASSIMI`` riletture, a distanza
di 1, 2 e 4 giorni; poi resta in errore con il motivo e l'azione per la persona. La chiave comprende l'impronta:
se il file cambia (originale ricaricato) il conteggio riparte. Il registro è un piccolo file JSON dello studio
(``intelligence/riparazione_documenti.json``), scritto in modo atomico; non contiene dati dei documenti.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
ROME = ZoneInfo("Europe/Rome")
NOME_REGISTRO = "riparazione_documenti.json"
TENTATIVI_MASSIMI = 3
VOCI_MASSIME = 2000
# Copie dei file danneggiati sostituiti dall'originale ricostruito: servono a verificare la ricostruzione, non
# sono documenti dello studio. Si eliminano con il documento e comunque dopo 90 giorni.
GIORNI_CONSERVAZIONE_DANNEGGIATI = 90
_MARCA_DANNEGGIATO = re.compile(r"\.(\d{14})")


def adesso() -> datetime:
    return datetime.now(ROME)


def chiave(fascicolo_id: str, oggetto_id: str, impronta: str) -> str:
    return f"{fascicolo_id}/{oggetto_id}/{impronta}"


def attesa(tentativi: int) -> timedelta:
    """Attesa prima del tentativo successivo: 1, 2, 4 giorni (meno due ore, per non slittare di una notte)."""
    return timedelta(days=2 ** max(0, int(tentativi) - 1)) - timedelta(hours=2)


class RegistroTentativi:
    def __init__(self, radice_studio: str | Path) -> None:
        self.percorso = Path(radice_studio) / "intelligence" / NOME_REGISTRO
        self.dati: dict[str, Any] = {"ultimo_giro": "", "ultimo_errore": "", "voci": {}}
        try:
            if self.percorso.is_file():
                letto = json.loads(self.percorso.read_text(encoding="utf-8"))
                if isinstance(letto, dict) and isinstance(letto.get("voci"), dict):
                    self.dati = {"ultimo_giro": str(letto.get("ultimo_giro") or ""),
                                 "ultimo_errore": str(letto.get("ultimo_errore") or ""), "voci": letto["voci"]}
        except (OSError, ValueError):
            logger.warning("Registro delle riparazioni non leggibile: riparte vuoto (%s)", self.percorso)

    def voce(self, chiave_voce: str) -> dict[str, Any]:
        return self.dati["voci"].setdefault(chiave_voce, {"tentativi": 0, "richiesto_il": "", "stato": "", "codice": ""})

    def voci(self) -> dict[str, dict[str, Any]]:
        return self.dati["voci"]

    def puo_tentare(self, voce: dict[str, Any], ora: datetime | None = None) -> bool:
        if voce.get("stato") in {"non_riparabile", "riparato"} or int(voce.get("tentativi") or 0) >= TENTATIVI_MASSIMI:
            return False
        ultimo = _data(voce.get("richiesto_il"))
        return ultimo is None or (ora or adesso()) >= ultimo + attesa(int(voce.get("tentativi") or 0))

    def salva(self) -> None:
        from pct.scrittura_sicura import crea_cartella, scrivi_atomico

        voci = self.dati["voci"]
        if len(voci) > VOCI_MASSIME:  # si tengono le più recenti: le vecchie riguardano file ormai sistemati o sostituiti
            recenti = sorted(voci.items(), key=lambda coppia: str(coppia[1].get("aggiornato_il") or ""))[-VOCI_MASSIME:]
            self.dati["voci"] = dict(recenti)
        crea_cartella(self.percorso.parent)
        scrivi_atomico(self.percorso, json.dumps(self.dati, ensure_ascii=False, indent=1).encode("utf-8"))


def _data(valore: Any) -> datetime | None:
    try:
        momento = datetime.fromisoformat(str(valore or ""))
    except ValueError:
        return None
    return momento.replace(tzinfo=ROME) if momento.tzinfo is None else momento.astimezone(ROME)


def cartella_danneggiati(radice_studio: str | Path) -> Path:
    return Path(radice_studio) / "riparazioni" / "danneggiati"


def _relativo(percorso: str | Path, radice_studio: str | Path) -> Path:
    try:
        return Path(percorso).resolve().relative_to(Path(radice_studio).resolve())
    except ValueError:
        return Path(Path(percorso).name)


def copia_del_danneggiato(radice_studio: str | Path, percorso: str | Path, momento: datetime) -> Path:
    """Dove si conserva il file danneggiato prima di rimettere al suo posto l'originale ricostruito."""
    relativo = _relativo(percorso, radice_studio)
    return cartella_danneggiati(radice_studio) / relativo.parent / f"{relativo.name}.{momento:%Y%m%d%H%M%S}"


def copie_del_danneggiato(radice_studio: str | Path, percorso: str | Path) -> list[Path]:
    """Le copie conservate del file danneggiato di ``percorso`` (solo file regolari, mai collegamenti)."""
    relativo = _relativo(percorso, radice_studio)
    cartella = cartella_danneggiati(radice_studio) / relativo.parent
    if cartella.is_symlink() or not cartella.is_dir():
        return []
    copie = []
    for voce in cartella.iterdir():
        resto = voce.name[len(relativo.name):] if voce.name.startswith(relativo.name) else ""
        if _MARCA_DANNEGGIATO.fullmatch(resto) and not voce.is_symlink() and voce.is_file():
            copie.append(voce)
    return sorted(copie)


def elimina_copie_del_danneggiato(radice_studio: str | Path, percorso: str | Path) -> int:
    """Con l'eliminazione definitiva del documento se ne vanno anche le copie del file danneggiato."""
    eliminate = 0
    for copia in copie_del_danneggiato(radice_studio, percorso):
        try:
            copia.unlink()
            eliminate += 1
        except OSError as exc:
            logger.warning("Copia del file danneggiato non eliminata (%s): %s", copia, exc)
    return eliminate


def scadi_copie_del_danneggiato(radice_studio: str | Path, *, ora: datetime | None = None,
                                giorni: int = GIORNI_CONSERVAZIONE_DANNEGGIATI) -> int:
    """Elimina le copie dei danneggiati più vecchie di ``giorni`` (data nel nome della copia)."""
    cartella = cartella_danneggiati(radice_studio)
    if cartella.is_symlink() or not cartella.is_dir():
        return 0
    limite = (ora or adesso()) - timedelta(days=giorni)
    eliminate = 0
    for base, cartelle, file in os.walk(cartella, topdown=False, followlinks=False):
        for nome in file:
            trovata = re.search(r"\.(\d{14})$", nome)
            voce = Path(base) / nome
            if trovata is None or voce.is_symlink():
                continue
            try:
                creata = datetime.strptime(trovata.group(1), "%Y%m%d%H%M%S").replace(tzinfo=ROME)
            except ValueError:
                continue
            if creata < limite:
                try:
                    voce.unlink()
                    eliminate += 1
                except OSError as exc:
                    logger.warning("Copia scaduta del file danneggiato non eliminata (%s): %s", voce, exc)
        if Path(base) != cartella:
            try:
                os.rmdir(base)  # solo se vuota
            except OSError:
                pass
    return eliminate


def data_italiana(valore: Any) -> str:
    momento = _data(valore)
    return momento.strftime("%d/%m/%Y") if momento else ""
