"""
Timesheet operativo per fascicoli, clienti e utenti.

Il modulo usa la stessa strategia dei repository core:
- JSON come formato legacy locale
- SQLite/PostgreSQL tramite ``studio_db`` quando il runtime core e' attivo

Obiettivo:
- tracciare il tempo speso per pratica
- supportare fatturazione, KPI di produttivita' e workflow cliente -> incasso
"""
from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Optional

from pct.ora_italiana import ROME_TZ, oggi_roma


def _adesso_roma() -> str:
    """Ora italiana (Europe/Rome) nel formato senza fuso già usato dalle voci salvate."""
    return datetime.now(ROME_TZ).replace(tzinfo=None).isoformat()


def valore_a_tempo(minuti: int, tariffa_oraria: float) -> float:
    """Compenso a tempo sui minuti effettivi, arrotondato al centesimo solo alla fine.

    Arrotondare prima le ore (20 min = 0,33 h) falsava l'importo: 20 minuti a 300 €/h valgono 100,00 €, non 99,00 €.
    """
    importo = Decimal(int(minuti or 0)) * Decimal(str(tariffa_oraria or 0)) / Decimal(60)
    return float(importo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class StatoTimesheet(str, Enum):
    APERTO = "APERTO"
    VALIDATO = "VALIDATO"
    FATTURATO = "FATTURATO"
    ANNULLATO = "ANNULLATO"


@dataclass
class VoceTimesheet:
    id: str
    id_fascicolo: str = ""
    id_cliente: str = ""
    id_utente: str = ""
    username: str = ""
    data_attivita: str = field(default_factory=lambda: oggi_roma().isoformat())
    descrizione: str = ""
    minuti: int = 0
    valore_unitario: float = 0.0
    fatturabile: bool = True
    stato: StatoTimesheet = StatoTimesheet.APERTO
    origine: str = ""
    note: str = ""
    creato_il: str = field(default_factory=lambda: _adesso_roma())
    modificato_il: str = field(default_factory=lambda: _adesso_roma())
    dati_json: Dict[str, Any] = field(default_factory=dict)

    @property
    def revisione(self) -> str:
        import hashlib
        from pct.timesheet_sql_writer import encode_model
        return hashlib.sha256(encode_model(self).encode("utf-8")).hexdigest()

    @property
    def ore(self) -> float:
        return round(self.minuti / 60.0, 2)

    @property
    def valore_totale(self) -> float:
        if not self.fatturabile:
            return 0.0
        return valore_a_tempo(self.minuti, self.valore_unitario)

    def to_dict(self) -> Dict[str, Any]:
        row = asdict(self)
        row["stato"] = self.stato.value
        return row

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VoceTimesheet":
        payload = dict(data or {})
        payload["stato"] = StatoTimesheet(payload.get("stato", StatoTimesheet.APERTO))
        payload["minuti"] = int(payload.get("minuti", 0) or 0)
        payload["valore_unitario"] = float(payload.get("valore_unitario", 0.0) or 0.0)
        payload["fatturabile"] = bool(payload.get("fatturabile", True))
        payload.setdefault("dati_json", {})
        valid_fields = set(cls.__dataclass_fields__)
        return cls(**{key: value for key, value in payload.items() if key in valid_fields})


class GestioneTimesheet:
    """Repository timesheet compatibile con JSON legacy e storage core."""

    def __init__(self, db_path: str = "./timesheet/entries.json", studio_db=None):
        self.db_path = Path(db_path)
        if studio_db is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._studio_db = studio_db
        self._sql_transaction = None
        self._external_transaction_active = False
        self._entries: Dict[str, VoceTimesheet] = {}
        self._carica()

    def _carica(self) -> None:
        if self._studio_db is not None:
            self._entries = {}
            self._sql_rows = {}
            self._sql_models = {}
            self._all_loaded = False
            return

        if not self.db_path.exists():
            self._entries = {}
            return

        with open(self.db_path, encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict):
            payloads = raw.values()
        elif isinstance(raw, list):
            payloads = raw
        else:
            payloads = []
        self._entries = {}
        for payload in payloads:
            voce = VoceTimesheet.from_dict(payload)
            self._entries[voce.id] = voce

    def _leggi_sql(self, id_entry: str | None = None) -> None:
        from pct.timesheet_sql_writer import encode_model
        sql = "SELECT * FROM timesheet_entries"
        rows = self._studio_db.fetchall_readonly(sql + " WHERE id=?", (id_entry,)) if id_entry is not None else self._studio_db.fetchall_readonly(sql)
        for row in rows:
            payload = dict(row)
            extra = json.loads(payload.get("dati_json") or "{}")
            if not isinstance(extra, dict):
                raise ValueError("Metadati Timesheet non validi: nessun dato ignorato.")
            if extra.get("id") not in (None, payload["id"]):
                raise ValueError("Identificativo Timesheet discordante dai metadati: verifica la fonte SQL.")
            extra.update({key: value for key, value in payload.items() if key != "dati_json"})
            for key in ("id_fascicolo", "id_cliente", "id_utente"):
                extra[key] = payload.get(key) or ""
            voce = VoceTimesheet.from_dict(extra)
            # Non sostituire uno snapshot già letto o modificato localmente.
            if voce.id not in self._entries:
                self._entries[voce.id] = voce
                self._sql_rows[voce.id] = payload
                self._sql_models[voce.id] = encode_model(voce)
        if id_entry is None:
            self._all_loaded = True

    @contextmanager
    def transazione_condivisa(self):
        """Include il commit del chiamante nella tutela dello snapshot locale.

        Il chiamante deve usare il medesimo repository proprietario e legare la
        connessione dentro il callback di salva_tabella, anche a ogni retry.
        Nessun commit autonomo viene eseguito dalle scritture Timesheet.
        """
        if self._studio_db is None or self._external_transaction_active:
            raise RuntimeError("Transazione Timesheet SQL non disponibile o già attiva.")
        snapshot = deepcopy((self._entries, self._sql_rows, self._sql_models, self._all_loaded))
        self._external_transaction_active = True

        def bind(database, connection):
            if database is not self._studio_db or connection is None:
                raise ValueError("La transazione deve appartenere allo stesso studio Timesheet.")
            # Il repository può ripetere il callback dopo un rollback SQLite.
            self._entries, self._sql_rows, self._sql_models, self._all_loaded = deepcopy(snapshot)
            self._sql_transaction = connection

        try:
            yield bind
        except BaseException:
            self._entries, self._sql_rows, self._sql_models, self._all_loaded = snapshot
            raise
        finally:
            self._sql_transaction = None
            self._external_transaction_active = False

    def _salva(self, voce=None, precedente=None) -> None:
        if self._studio_db is not None:
            from pct.timesheet_sql_writer import save_changes
            try:
                if self._external_transaction_active and self._sql_transaction is None:
                    raise RuntimeError("Connessione della transazione Timesheet non associata.")
                confirmed = save_changes(self._studio_db, original_rows=self._sql_rows,
                             original_models=self._sql_models, current=self._entries,
                             connection=self._sql_transaction)
            except Exception:
                self._entries = {key: VoceTimesheet.from_dict(json.loads(value)) for key, value in self._sql_models.items()}
                raise
            from pct.timesheet_sql_writer import encode_model
            for key, row in confirmed.items():
                self._sql_rows[key] = row
                self._sql_models[key] = encode_model(self._entries[key])
            return

        from pct import cache as _cache
        from pct.sync import FileLock
        from pct.timesheet_sql_writer import TimesheetConflict

        with FileLock(str(self.db_path.resolve())):
            self._carica()
            if self._entries.get(voce.id) != precedente:
                raise TimesheetConflict("Voce Timesheet aggiornata da un’altra operazione.")
            dati = {key: value.to_dict() for key, value in self._entries.items()}
            dati[voce.id] = voce.to_dict()
            _cache.save(self.db_path, dati)
            self._entries[voce.id] = voce

    def crea(
        self,
        *,
        descrizione: str,
        minuti: int,
        id_fascicolo: str = "",
        id_cliente: str = "",
        id_utente: str = "",
        username: str = "",
        data_attivita: str = "",
        valore_unitario: float = 0.0,
        fatturabile: bool = True,
        stato: StatoTimesheet = StatoTimesheet.APERTO,
        origine: str = "",
        note: str = "",
        dati_json: Optional[Dict[str, Any]] = None,
        id_voce: str = "",
    ) -> VoceTimesheet:
        if not str(descrizione or "").strip():
            raise ValueError("La descrizione del tempo lavorato e' obbligatoria.")
        if int(minuti or 0) <= 0:
            raise ValueError("I minuti devono essere maggiori di zero.")

        voce = VoceTimesheet(
            id=id_voce or uuid.uuid4().hex,
            id_fascicolo=str(id_fascicolo or "").strip(),
            id_cliente=str(id_cliente or "").strip(),
            id_utente=str(id_utente or "").strip(),
            username=str(username or "").strip(),
            data_attivita=str(data_attivita or oggi_roma().isoformat()).strip(),
            descrizione=str(descrizione).strip(),
            minuti=int(minuti or 0),
            valore_unitario=float(valore_unitario or 0.0),
            fatturabile=bool(fatturabile),
            stato=stato,
            origine=str(origine or "").strip(),
            note=str(note or "").strip(),
            dati_json=dict(dati_json or {}),
        )
        self._entries[voce.id] = voce
        self._salva(voce)
        return voce

    def get(self, id_entry: str) -> Optional[VoceTimesheet]:
        if not isinstance(id_entry, str) or not id_entry.strip():
            return None
        if self._studio_db is not None and id_entry not in self._entries and not self._all_loaded:
            self._leggi_sql(id_entry)
        return self._entries.get(id_entry)

    def tutte(self) -> List[VoceTimesheet]:
        if self._studio_db is not None and not self._all_loaded:
            self._leggi_sql()
        return sorted(
            self._entries.values(),
            key=lambda item: (item.data_attivita, item.creato_il, item.id),
            reverse=True,
        )

    def per_cliente(self, id_cliente: str) -> List[VoceTimesheet]:
        return [item for item in self.tutte() if item.id_cliente == id_cliente]

    def per_fascicolo(self, id_fascicolo: str) -> List[VoceTimesheet]:
        return [item for item in self.tutte() if item.id_fascicolo == id_fascicolo]

    def per_utente(self, username: str = "", id_utente: str = "") -> List[VoceTimesheet]:
        if id_utente:
            return [item for item in self.tutte() if item.id_utente == id_utente]
        return [item for item in self.tutte() if item.username == username]

    def aggiorna(self, id_entry: str, **kwargs) -> VoceTimesheet:
        voce = self.get(id_entry)
        if voce is None:
            raise KeyError(id_entry)
        if "id" in kwargs and kwargs["id"] != voce.id:
            raise ValueError("L’identificativo della voce Timesheet non può essere modificato.")
        precedente = deepcopy(voce) if self._studio_db is None else None
        for key, value in kwargs.items():
            if not hasattr(voce, key):
                continue
            if key == "stato":
                value = StatoTimesheet(value)
            if key == "minuti":
                value = int(value or 0)
            if key == "valore_unitario":
                value = float(value or 0.0)
            setattr(voce, key, value)
        voce.modificato_il = _adesso_roma()
        self._salva(voce, precedente)
        return voce

    def cambia_stato(self, id_entry: str, stato: StatoTimesheet) -> VoceTimesheet:
        return self.aggiorna(id_entry, stato=stato)

    def statistiche(self, entries: Optional[Iterable[VoceTimesheet]] = None) -> Dict[str, Any]:
        righe = list(entries if entries is not None else self.tutte())
        minuti_totali = sum(int(item.minuti or 0) for item in righe if item.stato != StatoTimesheet.ANNULLATO)
        fatturabili = [item for item in righe if item.fatturabile and item.stato != StatoTimesheet.ANNULLATO]
        non_fatturabili = [item for item in righe if not item.fatturabile and item.stato != StatoTimesheet.ANNULLATO]
        valore_totale = round(sum(item.valore_totale for item in fatturabili), 2)
        annullate = sum(1 for item in righe if item.stato == StatoTimesheet.ANNULLATO)
        return {
            # Stessa base di minuti e valore: le voci annullate si contano a parte.
            "totale_voci": len(righe) - annullate,
            "annullate": annullate,
            "totale_minuti": minuti_totali,
            "totale_ore": round(minuti_totali / 60.0, 2),
            "fatturabili": len(fatturabili),
            "non_fatturabili": len(non_fatturabili),
            "valore_totale": valore_totale,
            "aperte": sum(1 for item in righe if item.stato == StatoTimesheet.APERTO),
            "validate": sum(1 for item in righe if item.stato == StatoTimesheet.VALIDATO),
            "fatturate": sum(1 for item in righe if item.stato == StatoTimesheet.FATTURATO),
        }

    def riepilogo_cliente(self, id_cliente: str) -> Dict[str, Any]:
        righe = self.per_cliente(id_cliente)
        stats = self.statistiche(righe)
        ultimi = righe[:5]
        utenti: Dict[str, Dict[str, Any]] = {}
        for item in righe:
            key = item.username or item.id_utente or "Operatore"
            bucket = utenti.setdefault(
                key,
                {"username": key, "minuti": 0, "ore": 0.0, "voci": 0, "valore": 0.0},
            )
            bucket["minuti"] += int(item.minuti or 0)
            bucket["voci"] += 1
            bucket["valore"] = round(bucket["valore"] + item.valore_totale, 2)
        for bucket in utenti.values():
            bucket["ore"] = round(bucket["minuti"] / 60.0, 2)
        return {
            "stats": stats,
            "ultimi": ultimi,
            "per_utente": sorted(utenti.values(), key=lambda row: (row["minuti"], row["valore"]), reverse=True),
        }

    def riepilogo_fascicolo(self, id_fascicolo: str) -> Dict[str, Any]:
        righe = self.per_fascicolo(id_fascicolo)
        stats = self.statistiche(righe)
        ultimi = righe[:6]
        fatturabili_aperti = [
            item for item in righe if item.fatturabile and item.stato in {StatoTimesheet.APERTO, StatoTimesheet.VALIDATO}
        ]
        return {
            "stats": stats,
            "ultimi": ultimi,
            "fatturabili_aperti": fatturabili_aperti,
            "prossimo_passo": (
                "Trasforma le ore validate in parcella."
                if any(item.stato == StatoTimesheet.VALIDATO for item in righe)
                else "Registra tempo o valida le voci aperte."
            ),
        }
