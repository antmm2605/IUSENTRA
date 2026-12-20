"""Tentativi di riparazione: pochi, con attesa crescente, ricordati per studio.

Un documento che non si ripara non si riprova all'infinito: al più ``TENTATIVI_MASSIMI`` riletture, a distanza
di 1, 2 e 4 giorni; poi resta in errore con il motivo e l'azione per la persona. La chiave comprende l'impronta:
se il file cambia (originale ricaricato) il conteggio riparte. Il registro è un piccolo file JSON dello studio
(``intelligence/riparazione_documenti.json``), scritto in modo atomico; non contiene dati dei documenti.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
ROME = ZoneInfo("Europe/Rome")
NOME_REGISTRO = "riparazione_documenti.json"
TENTATIVI_MASSIMI = 3
VOCI_MASSIME = 2000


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
        self.dati: dict[str, Any] = {"ultimo_giro": "", "voci": {}}
        try:
            if self.percorso.is_file():
                letto = json.loads(self.percorso.read_text(encoding="utf-8"))
                if isinstance(letto, dict) and isinstance(letto.get("voci"), dict):
                    self.dati = {"ultimo_giro": str(letto.get("ultimo_giro") or ""), "voci": letto["voci"]}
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
        from pct.scrittura_sicura import scrivi_atomico

        voci = self.dati["voci"]
        if len(voci) > VOCI_MASSIME:  # si tengono le più recenti: le vecchie riguardano file ormai sistemati o sostituiti
            recenti = sorted(voci.items(), key=lambda coppia: str(coppia[1].get("aggiornato_il") or ""))[-VOCI_MASSIME:]
            self.dati["voci"] = dict(recenti)
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        scrivi_atomico(self.percorso, json.dumps(self.dati, ensure_ascii=False, indent=1).encode("utf-8"))


def _data(valore: Any) -> datetime | None:
    try:
        momento = datetime.fromisoformat(str(valore or ""))
    except ValueError:
        return None
    return momento.replace(tzinfo=ROME) if momento.tzinfo is None else momento.astimezone(ROME)


def data_italiana(valore: Any) -> str:
    momento = _data(valore)
    return momento.strftime("%d/%m/%Y") if momento else ""
