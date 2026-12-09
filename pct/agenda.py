"""
Agenda digitale per studi legali.

Gestione appuntamenti, udienze, scadenze processuali e reminder.
"""

import uuid
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, List
from dataclasses import dataclass, asdict, field
from enum import Enum
from zoneinfo import ZoneInfo

from pct.ical_import import EventoImportato


_ROME_TZ = ZoneInfo("Europe/Rome")


def _dt_utc(value: datetime | str, *, validate_local: bool = False) -> datetime:
    """Istante UTC; le date legacy senza offset sono ore civili italiane.

    Per l'ora ripetuta si conserva fold (default legacy: prima occorrenza).
    Un offset esplicito distingue entrambe le occorrenze senza ambiguità.
    """
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_ROME_TZ)
        instant = parsed.astimezone(timezone.utc)
        if validate_local and instant.astimezone(_ROME_TZ).replace(tzinfo=None) != parsed.replace(tzinfo=None):
            raise ValueError("Ora locale inesistente per il cambio all’ora legale: scegli un orario valido.")
        return instant
    return parsed.astimezone(timezone.utc)


def _dt_locale(value: datetime | str) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    # Gli orari storici locali restano consultabili senza riscriverne la fonte.
    return parsed if parsed.tzinfo is None else parsed.astimezone(_ROME_TZ).replace(tzinfo=None)


class TipoAppuntamento(str, Enum):
    UDIENZA = "UDIENZA"
    CONSULTAZIONE = "CONSULTAZIONE"
    DEPOSITO = "DEPOSITO"
    SCADENZA = "SCADENZA"
    RIUNIONE = "RIUNIONE"
    ALTRO = "ALTRO"


class StatoAppuntamento(str, Enum):
    PROGRAMMATO = "PROGRAMMATO"
    CONFERMATO = "CONFERMATO"
    COMPLETATO = "COMPLETATO"
    ANNULLATO = "ANNULLATO"
    RINVIATO = "RINVIATO"


@dataclass
class Appuntamento:
    """Rappresenta un appuntamento nell'agenda dello studio."""

    id: str
    titolo: str
    tipo: TipoAppuntamento
    data_ora: str                        # ISO 8601: "2024-03-15T10:00:00"
    durata_minuti: int
    luogo: str
    stato: StatoAppuntamento = StatoAppuntamento.PROGRAMMATO
    note: str = ""
    cliente: str = ""
    cf_cliente: str = ""
    id_cliente: str = ""                 # FK → Cliente.id
    procedimento: str = ""               # es. RG 1234/2024
    tribunale: str = ""
    avvocato: str = ""
    reminder_minuti: int = 60            # reminder N minuti prima
    external_uid: str = ""               # UID RFC 5545 per sync esterne
    external_provider: str = ""          # google/outlook/apple/webcal/...
    external_source_url: str = ""        # URL ICS/WebCal sorgente
    external_profile_id: str = ""        # profilo sync interno
    external_organizer: str = ""         # organizzatore originario
    external_rrule: str = ""             # ricorrenza sorgente
    external_hash: str = ""              # impronta semplificata ultimo contenuto
    external_last_sync: str = ""         # ultimo sync riuscito
    hearing_mode: str = ""
    hearing_time: str = ""
    remote_hearing_detected: bool = False
    remote_hearing_mode: str = ""
    remote_hearing_url: str = ""
    remote_hearing_source: str = ""
    remote_hearing_verified: bool = False
    remote_hearing_platform: str = ""
    remote_hearing_meeting_id: str = ""
    remote_hearing_passcode: str = ""
    remote_hearing_access_info: str = ""
    remote_hearing_pdf_required: bool = False
    creato_il: str = field(default_factory=lambda: datetime.now().isoformat())
    modificato_il: str = field(default_factory=lambda: datetime.now().isoformat())
    id_fascicolo: str = ""               # Collegamento esplicito conservato nel payload SQL

    @property
    def data_ora_dt(self) -> datetime:
        return _dt_locale(self.data_ora)

    @property
    def data_ora_utc(self) -> datetime:
        return _dt_utc(self.data_ora)

    @property
    def fine_utc(self) -> datetime:
        return self.data_ora_utc + timedelta(minutes=self.durata_minuti)

    @property
    def fine_dt(self) -> datetime:
        return self.fine_utc.astimezone(_ROME_TZ).replace(tzinfo=None)

    @property
    def reminder_dt(self) -> datetime:
        return self.reminder_utc.astimezone(_ROME_TZ).replace(tzinfo=None)

    @property
    def reminder_utc(self) -> datetime:
        return _dt_utc(self.data_ora) - timedelta(minutes=self.reminder_minuti)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["tipo"] = self.tipo.value
        d["stato"] = self.stato.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Appuntamento":
        d = dict(d)
        d["tipo"] = TipoAppuntamento(d["tipo"])
        d["stato"] = StatoAppuntamento(d["stato"])
        # rimuovi campi calcolati se presenti
        for k in ("data_ora_dt", "fine_dt", "reminder_dt"):
            d.pop(k, None)
        return cls(**{key: value for key, value in d.items() if key in cls.__dataclass_fields__})


class Agenda:
    """
    Agenda digitale dello studio legale.

    Usa il repository SQL proprietario dopo l'adozione esplicita dello storico.
    Supporta ricerca per data, cliente, tipo e stato.
    """

    def __init__(self, db_path: str = "./agenda/appuntamenti.json", studio_db=None):
        from pct.scadenziario_sql_owner import resolve_owner
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._studio_db, self._sql_only = resolve_owner(self.db_path, studio_db, domain='agenda')
        self._appuntamenti: dict[str, Appuntamento] = {}
        self._sql_rows = {}
        self._sql_models = {}
        self._carica()

    # ------------------------------------------------------------------ I/O

    def _carica_json_file(self) -> dict[str, Appuntamento]:
        from pct import cache as _cache

        try:
            raw = _cache.load(self.db_path)
        except Exception:
            raw = {}
        if isinstance(raw, list):
            iterable = [(str(item.get("id", "") or ""), item) for item in raw if isinstance(item, dict)]
        elif isinstance(raw, dict):
            iterable = [(str(key), value) for key, value in raw.items()]
        else:
            iterable = []
        appuntamenti: dict[str, Appuntamento] = {}
        for item_id, value in iterable:
            if not isinstance(value, dict):
                continue
            payload = dict(value)
            if item_id and not str(payload.get("id", "") or "").strip():
                payload["id"] = item_id
            try:
                appuntamento = Appuntamento.from_dict(payload)
                appuntamenti[appuntamento.id] = appuntamento
            except Exception:
                continue
        return appuntamenti

    def _salva_json_file(self) -> None:
        from pct import cache as _cache
        from pct.prima_nota_transition import prima_nota_source_lock
        from pct.scadenziario_sql_owner import read_owner
        with prima_nota_source_lock(self.db_path):
            if read_owner(self.db_path) is not None:
                raise RuntimeError('Agenda adottata in SQL: scrittura JSON storica bloccata.')
            _cache.save(self.db_path, {k: v.to_dict() for k, v in self._appuntamenti.items()})

    def _carica(self) -> None:
        if self._studio_db is not None:
            json_appuntamenti = {} if self._sql_only else self._carica_json_file()
            self._carica_sql()
            if self._sql_only:
                return
            merged = False
            for item_id, appuntamento in json_appuntamenti.items():
                if item_id not in self._appuntamenti:
                    self._appuntamenti[item_id] = appuntamento
                    merged = True
            if merged:
                self._salva()
            elif not self.db_path.exists():
                self._salva_json_file()
            return
        self._appuntamenti = self._carica_json_file()
        if not self.db_path.exists():
            self._salva_json_file()

    def _carica_sql(self) -> None:
        from pct.agenda_sql_writer import encode_model
        from pct.calendar_sql_records import appointment_from_row

        confirmed, original_rows = {}, {}
        for row in self._studio_db.fetchall_readonly("SELECT * FROM appuntamenti"):
            payload = dict(row)
            value = appointment_from_row(payload)
            confirmed[value.id], original_rows[value.id] = value, payload
        self._appuntamenti, self._sql_rows = confirmed, original_rows
        self._sql_models = {key: encode_model(value) for key, value in confirmed.items()}

    def _salva(self) -> None:
        if self._studio_db is not None:
            import json
            from pct.agenda_sql_writer import save_changes
            from pct.scadenziario_sql_owner import resolve_owner
            self._studio_db, self._sql_only = resolve_owner(self.db_path, self._studio_db, domain='agenda')

            try:
                save_changes(self._studio_db, original_rows=self._sql_rows,
                             original_models=self._sql_models, current=self._appuntamenti)
            except Exception:
                self._appuntamenti = {key: Appuntamento.from_dict(json.loads(value))
                                      for key, value in self._sql_models.items()}
                raise
            self._carica_sql()
            if not self._sql_only:
                self._salva_json_file()
            return
        self._salva_json_file()

    def revision_token(self, id_app: str) -> str:
        """Impronta della versione letta: comprende anche le colonne SQL."""
        import hashlib
        import json
        app = self._get_o_errore(id_app)
        source = self._sql_rows.get(id_app) if self._studio_db is not None else app.to_dict()
        return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ CRUD

    def aggiungi(
        self,
        titolo: str,
        tipo: TipoAppuntamento,
        data_ora: str,
        durata_minuti: int = 60,
        luogo: str = "",
        allow_overlap: bool = False,
        **kwargs,
    ) -> Appuntamento:
        """
        Aggiunge un nuovo appuntamento.

        Args:
            titolo: Titolo dell'appuntamento
            tipo: Tipo (UDIENZA, CONSULTAZIONE, ...)
            data_ora: Data e ora ISO 8601 (es. "2024-03-15T10:00:00")
            durata_minuti: Durata prevista in minuti
            luogo: Luogo dell'appuntamento
            **kwargs: Campi opzionali (cliente, procedimento, note, ...)

        Returns:
            Appuntamento creato
        """
        _dt_utc(data_ora, validate_local=True)  # Valida anche quando il controllo sovrapposizioni è disabilitato.
        # Controlla sovrapposizioni
        if not allow_overlap:
            sovrapposizioni = self._controlla_sovrapposizioni(data_ora, durata_minuti)
            if sovrapposizioni:
                titoli = ", ".join(a.titolo for a in sovrapposizioni)
                raise ValueError(
                    f"Sovrapposizione con appuntamento/i esistente/i: {titoli}"
                )

        identifier = str(kwargs.pop("id", "") or uuid.uuid4().hex[:8].upper())
        if identifier in self._appuntamenti:
            raise ValueError("Identificativo appuntamento già presente.")
        app = Appuntamento(
            id=identifier,
            titolo=titolo,
            tipo=tipo,
            data_ora=data_ora,
            durata_minuti=durata_minuti,
            luogo=luogo,
            **kwargs,
        )
        self._appuntamenti[app.id] = app
        self._salva()
        return app

    def modifica(self, id_app: str, *, expected_version: str | None = None, **campi) -> Appuntamento:
        """Modifica i campi di un appuntamento esistente."""
        app = self._get_o_errore(id_app)
        if expected_version is not None and expected_version != self.revision_token(id_app):
            from pct.agenda_sql_writer import AgendaConflict
            raise AgendaConflict("L’appuntamento è stato aggiornato. La tua bozza è conservata: confronta i dati aggiornati prima di salvare.")
        if "data_ora" in campi:
            _dt_utc(campi["data_ora"], validate_local=True)
        effettivi = {key: value for key, value in campi.items() if hasattr(app, key)}
        if getattr(self, "_studio_db", None) is not None and all(getattr(app, key) == value for key, value in effettivi.items()):
            from pct.agenda_sql_writer import AgendaConflict, encode_model

            # Il modello può essere stato modificato direttamente dal chiamante.
            # Un vero no-op verifica anche lo snapshot SQL, senza riscriverlo.
            if encode_model(app) == self._sql_models.get(app.id):
                rows = self._studio_db.fetchall_readonly("SELECT * FROM appuntamenti WHERE id=?", (app.id,))
                if not rows or dict(rows[0]) != self._sql_rows.get(app.id):
                    raise AgendaConflict("Appuntamento aggiornato da un altro processo: modifiche non registrate.")
                return app
        for key, value in effettivi.items():
            setattr(app, key, value)
        app.modificato_il = datetime.now().isoformat()
        self._salva()
        return app

    def elimina(self, id_app: str) -> None:
        """Elimina un appuntamento."""
        self._get_o_errore(id_app)
        del self._appuntamenti[id_app]
        self._salva()

    def cambia_stato(self, id_app: str, stato: StatoAppuntamento, *, expected_version: str | None = None) -> Appuntamento:
        """Aggiorna lo stato di un appuntamento."""
        return self.modifica(id_app, expected_version=expected_version, stato=stato)

    # ------------------------------------------------------------------ Query

    def get(self, id_app: str) -> Optional[Appuntamento]:
        return self._appuntamenti.get(id_app)

    def trova_per_uid_esterno(
        self,
        uid: str,
        *,
        provider: str = "",
        profile_id: str = "",
    ) -> Optional[Appuntamento]:
        uid = (uid or "").strip()
        if not uid:
            return None
        candidati = [
            app for app in self._appuntamenti.values()
            if (app.external_uid or "").strip() == uid
        ]
        if profile_id:
            match = next(
                (app for app in candidati if (app.external_profile_id or "") == profile_id),
                None,
            )
            if match:
                return match
        if provider:
            match = next(
                (app for app in candidati if (app.external_provider or "") == provider),
                None,
            )
            if match:
                return match
        return candidati[0] if candidati else None

    def tutti(self) -> List[Appuntamento]:
        return sorted(self._appuntamenti.values(), key=lambda a: _dt_utc(a.data_ora))

    def per_giorno(self, giorno: date) -> List[Appuntamento]:
        """Appuntamenti di un giorno specifico."""
        return [
            a for a in self.tutti()
            if a.data_ora_dt.date() == giorno
        ]

    def per_settimana(self, inizio: date) -> List[Appuntamento]:
        """Appuntamenti della settimana che inizia da 'inizio'."""
        fine = inizio + timedelta(days=7)
        return [
            a for a in self.tutti()
            if inizio <= a.data_ora_dt.date() < fine
        ]

    def per_mese(self, anno: int, mese: int) -> List[Appuntamento]:
        return [
            a for a in self.tutti()
            if a.data_ora_dt.year == anno and a.data_ora_dt.month == mese
        ]

    def per_cliente(self, id_cliente: str) -> List[Appuntamento]:
        """Appuntamenti di un cliente per ID (ordinati per data desc)."""
        return sorted(
            [a for a in self._appuntamenti.values() if a.id_cliente == id_cliente],
            key=lambda a: _dt_utc(a.data_ora),
            reverse=True,
        )

    def cerca(
        self,
        testo: Optional[str] = None,
        tipo: Optional[TipoAppuntamento] = None,
        stato: Optional[StatoAppuntamento] = None,
        cliente: Optional[str] = None,
        id_cliente: Optional[str] = None,
        da: Optional[date] = None,
        a: Optional[date] = None,
    ) -> List[Appuntamento]:
        """Ricerca appuntamenti con filtri multipli."""
        risultati = self.tutti()

        if testo:
            t = testo.lower()
            risultati = [
                a for a in risultati
                if t in a.titolo.lower()
                or t in a.note.lower()
                or t in a.cliente.lower()
                or t in a.procedimento.lower()
            ]
        if tipo:
            risultati = [a for a in risultati if a.tipo == tipo]
        if stato:
            risultati = [a for a in risultati if a.stato == stato]
        if cliente:
            risultati = [
                a for a in risultati
                if cliente.lower() in a.cliente.lower()
            ]
        if id_cliente:
            risultati = [a for a in risultati if a.id_cliente == id_cliente]
        if da:
            risultati = [a for a in risultati if a.data_ora_dt.date() >= da]
        if a:
            risultati = [app for app in risultati if app.data_ora_dt.date() <= a]

        return risultati

    def prossimi_reminder(self, entro_minuti: int = 60) -> List[Appuntamento]:
        """
        Restituisce gli appuntamenti il cui reminder scade entro N minuti.
        Utile per sistemi di notifica.
        """
        adesso = datetime.now(timezone.utc)
        soglia = adesso + timedelta(minutes=entro_minuti)
        return [
            a for a in self.tutti()
            if a.stato == StatoAppuntamento.PROGRAMMATO
            and adesso <= a.reminder_utc <= soglia
        ]

    def scadenze_oggi(self) -> List[Appuntamento]:
        """Appuntamenti di oggi non ancora completati."""
        oggi = datetime.now(_ROME_TZ).date()
        return [
            a for a in self.per_giorno(oggi)
            if a.stato not in (StatoAppuntamento.COMPLETATO, StatoAppuntamento.ANNULLATO)
        ]

    # ------------------------------------------------------------------ Utils

    def _get_o_errore(self, id_app: str) -> Appuntamento:
        app = self._appuntamenti.get(id_app)
        if not app:
            raise KeyError(f"Appuntamento '{id_app}' non trovato.")
        return app

    def _controlla_sovrapposizioni(
        self, data_ora: str, durata_minuti: int, exclude_id: str = ""
    ) -> List[Appuntamento]:
        """Restituisce appuntamenti che si sovrappongono con la finestra data."""
        nuovo_inizio = _dt_utc(data_ora, validate_local=True)
        nuovo_fine = nuovo_inizio + timedelta(minutes=durata_minuti)

        sovrapposti = []
        for a in self._appuntamenti.values():
            if exclude_id and a.id == exclude_id:
                continue
            if a.stato in (StatoAppuntamento.ANNULLATO, StatoAppuntamento.COMPLETATO):
                continue
            inizio = _dt_utc(a.data_ora)
            fine = inizio + timedelta(minutes=a.durata_minuti)
            if inizio < nuovo_fine and fine > nuovo_inizio:
                sovrapposti.append(a)
        return sovrapposti

    def _normalizza_tipo_importato(self, tipo: TipoAppuntamento | str | None) -> TipoAppuntamento:
        if isinstance(tipo, TipoAppuntamento):
            return tipo
        try:
            return TipoAppuntamento(str(tipo or TipoAppuntamento.ALTRO.value))
        except ValueError:
            return TipoAppuntamento.ALTRO

    def _note_da_evento_importato(
        self,
        evento: EventoImportato,
        *,
        provider: str = "",
        source_url: str = "",
    ) -> str:
        parts: List[str] = []
        if evento.descrizione:
            parts.append(evento.descrizione.strip())
        if evento.organizzatore:
            parts.append(f"Organizzatore: {evento.organizzatore.strip()}")
        if evento.rrule:
            parts.append("Evento ricorrente: il gestionale sincronizza l'occorrenza presente nel feed.")
        provider_label = (provider or "Calendario esterno").replace("_", " ").replace("-", " ").strip().title()
        parts.append(f"Sincronizzato da: {provider_label}")
        if source_url:
            parts.append(f"Sorgente: {source_url}")
        if evento.uid:
            parts.append(f"UID esterno: {evento.uid}")
        return "\n".join(part for part in parts if part)

    def _payload_da_evento_importato(
        self,
        evento: EventoImportato,
        *,
        provider: str = "",
        source_url: str = "",
        profile_id: str = "",
        default_tipo: TipoAppuntamento | str | None = None,
        reminder_minuti: int = 60,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        current_time = now or datetime.now()
        event_uid = (evento.uid or "").strip()
        if evento.tutto_giorno:
            data_ora = f"{evento.data_ora}T09:00:00"
            durata = min(max(int(evento.durata_minuti or 1440), 60), 1440)
        else:
            data_ora = evento.data_ora
            durata = max(int(evento.durata_minuti or 60), 1)
        if not event_uid:
            event_uid = "|".join(
                [
                    (provider or "").strip(),
                    (profile_id or "").strip(),
                    (evento.titolo or "").strip(),
                    data_ora,
                    (evento.luogo or "").strip(),
                ]
            )

        stato = StatoAppuntamento.ANNULLATO if evento.stato_ical == "CANCELLED" else StatoAppuntamento.PROGRAMMATO
        external_hash = "|".join(
            [
                evento.titolo or "",
                data_ora,
                str(durata),
                evento.luogo or "",
                evento.descrizione or "",
                evento.stato_ical or "",
                evento.organizzatore or "",
                evento.rrule or "",
            ]
        )
        return {
            "titolo": (evento.titolo or "Evento calendario").strip(),
            "tipo": self._normalizza_tipo_importato(default_tipo),
            "data_ora": data_ora,
            "durata_minuti": durata,
            "luogo": (evento.luogo or "").strip(),
            "stato": stato,
            "note": self._note_da_evento_importato(evento, provider=provider, source_url=source_url),
            "reminder_minuti": max(int(reminder_minuti or 60), 0),
            "external_uid": event_uid,
            "external_provider": (provider or "").strip(),
            "external_source_url": (source_url or "").strip(),
            "external_profile_id": (profile_id or "").strip(),
            "external_organizer": (evento.organizzatore or "").strip(),
            "external_rrule": (evento.rrule or "").strip(),
            "external_hash": external_hash,
            "external_last_sync": current_time.isoformat(),
        }

    def upsert_da_evento_importato(
        self,
        evento: EventoImportato,
        *,
        provider: str = "",
        source_url: str = "",
        profile_id: str = "",
        default_tipo: TipoAppuntamento | str | None = None,
        reminder_minuti: int = 60,
        allow_overlap: bool = False,
        now: Optional[datetime] = None,
        id_fascicolo: str = "",
    ) -> Dict[str, Any]:
        payload = self._payload_da_evento_importato(
            evento,
            provider=provider,
            source_url=source_url,
            profile_id=profile_id,
            default_tipo=default_tipo,
            reminder_minuti=reminder_minuti,
            now=now,
        )
        esistente = self.trova_per_uid_esterno(
            evento.uid,
            provider=provider,
            profile_id=profile_id,
        )

        if id_fascicolo:
            # Conserva un legame già registrato; la correlazione è decisa dal chiamante.
            payload["id_fascicolo"] = getattr(esistente, "id_fascicolo", "") or str(id_fascicolo)
        if esistente:
            if not allow_overlap:
                conflitti = self._controlla_sovrapposizioni(
                    payload["data_ora"],
                    int(payload["durata_minuti"]),
                    exclude_id=esistente.id,
                )
                if conflitti:
                    return {
                        "outcome": "conflict",
                        "appuntamento": esistente,
                        "message": ", ".join(a.titolo for a in conflitti),
                    }
            campi_verifica = (
                "titolo",
                "tipo",
                "data_ora",
                "durata_minuti",
                "luogo",
                "stato",
                "note",
                "reminder_minuti",
                "external_source_url",
                "external_profile_id",
                "external_organizer",
                "external_rrule",
                "external_hash",
            )
            if "id_fascicolo" in payload:
                campi_verifica += ("id_fascicolo",)
            if all(getattr(esistente, key) == payload[key] for key in campi_verifica):
                return {
                    "outcome": "skipped",
                    "appuntamento": esistente,
                    "message": "Evento gia allineato.",
                }
            aggiornato = self.modifica(esistente.id, **payload)
            return {
                "outcome": "updated",
                "appuntamento": aggiornato,
                "message": "Evento esterno aggiornato.",
            }

        if not allow_overlap:
            conflitti = self._controlla_sovrapposizioni(
                payload["data_ora"],
                int(payload["durata_minuti"]),
            )
            if conflitti:
                return {
                    "outcome": "conflict",
                    "appuntamento": None,
                    "message": ", ".join(a.titolo for a in conflitti),
                }

        creato = self.aggiungi(
            titolo=payload.pop("titolo"),
            tipo=payload.pop("tipo"),
            data_ora=payload.pop("data_ora"),
            durata_minuti=payload.pop("durata_minuti"),
            luogo=payload.pop("luogo"),
            allow_overlap=allow_overlap,
            **payload,
        )
        return {
            "outcome": "created",
            "appuntamento": creato,
            "message": "Evento esterno creato.",
        }

    def statistiche(self) -> dict:
        """Riepilogo statistiche agenda."""
        tutti = self.tutti()
        oggi = datetime.now(_ROME_TZ).date()
        return {
            "totale": len(tutti),
            "oggi": len(self.per_giorno(oggi)),
            "questa_settimana": len(self.per_settimana(oggi)),
            "questo_mese": len(self.per_mese(oggi.year, oggi.month)),
            "per_tipo": {
                t.value: sum(1 for a in tutti if a.tipo == t)
                for t in TipoAppuntamento
            },
            "per_stato": {
                s.value: sum(1 for a in tutti if a.stato == s)
                for s in StatoAppuntamento
            },
        }
