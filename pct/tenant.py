"""
Gestione multi-tenant IUSENTRA — Studi Legali.

Ogni tenant (studio legale) ha:
  - Dati isolati in  ./data/tenants/{slug}/
  - Propri utenti
  - Moduli autorizzati in base al piano o configurazione manuale
  - Branding personalizzato (logo, colori)
  - Stato (ATTIVO, TRIAL, SOSPESO, SCADUTO)

Registry globale: ./data/tenants.json  (gestito dal SUPERADMIN)
"""

from __future__ import annotations

import json
import sqlite3
import uuid
import re
import secrets
import shutil
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional


TENANT_FILE_SEED_PATHS: tuple[str, ...] = (
    "agenda/appuntamenti.json",
    "agenda/calendar_sync.json",
    "agenda/calendar_sync_engine.json",
    "agenda/calendar_conflicts.json",
    "auth/utenti.json",
    "auth/audit.json",
    "backup/config.json",
    "backup/registro.json",
    "clienti/anagrafica.json",
    "clienti/condivisioni.json",
    "clienti/note_faldone.json",
    "config/studio.json",
    "email/casella.json",
    "email/ordinaria.json",
    "fascicoli/fascicoli.json",
    "fascicoli/practice_engine/practice_engine.json",
    "fatturazione/parcelle.json",
    "intelligence/assistente_redazionale.json",
    "intelligence/giurisprudenza.json",
    "intelligence/legal_skills/profile.json",
    "intelligence/legal_skills/runs.json",
    "intelligence/legal_skills/scheduled.json",
    "intelligence/legal_updates.db",
    "intelligence/legal_updates_repository.json",
    "intelligence/local_ai.db",
    "intelligence/motori.json",
    "intelligence/tabelle_normative.json",
    "intelligence/validation_runs.json",
    "intelligence/workspace_intelligence.json",
    "messaggi/storico.json",
    "notifiche/log.json",
    "notifications/notifications.db",
    "penale/pdp_penale.db",
    "portale/portali.json",
    "preventivi/conferimenti.json",
    "preventivi/preventivi.json",
    "privacy/registro.json",
    "scadenziario/scadenze.json",
    "search/index.db",
    "soggetti/anagrafica.json",
    "soggetti/parti.json",
    "studio.db",
    "template_atti/editor_layout.json",
    "template_atti/templates.json",
    "telematico/workflow.db",
    "timesheet/entries.json",
    "timesheet/time_tracking.json",
    "wizard_pro/sessioni.json",
)

TENANT_DIRECTORY_MERGE_PATHS: tuple[str, ...] = (
    "backup",
    "fascicoli/archivio",
    "fascicoli/documenti",
    "fascicoli/documenti_ai",
    "fascicoli/importazioni",
    "fascicoli/practice_engine/receipts",
    "fascicoli/practice_engine/evidence_packs",
    "intelligence/downloads",
    "intelligence/lex_dataset",
    "intelligence/models",
    "portale/uploads",
)

TENANT_JSON_EMPTY_DEFAULTS: dict[str, Any] = {
    "agenda/appuntamenti.json": {},
    "agenda/calendar_sync.json": {"profiles": []},
    "agenda/calendar_sync_engine.json": {"accounts": [], "calendars": [], "bindings": [], "jobs": []},
    "agenda/calendar_conflicts.json": {"conflicts": []},
    "auth/utenti.json": {},
    "auth/audit.json": [],
    "backup/config.json": {"max_backup": 1},
    "backup/registro.json": [],
    "clienti/anagrafica.json": {},
    "clienti/condivisioni.json": {"cartelle": {}, "fascicoli": {}, "link": {}},
    "clienti/note_faldone.json": {},
    "config/studio.json": {},
    "email/casella.json": {},
    "email/ordinaria.json": {},
    "fascicoli/fascicoli.json": {},
    "fascicoli/practice_engine/practice_engine.json": {},
    "fatturazione/parcelle.json": {},
    "intelligence/assistente_redazionale.json": [],
    "intelligence/giurisprudenza.json": {},
    "intelligence/legal_skills/profile.json": {},
    "intelligence/legal_skills/runs.json": [],
    "intelligence/legal_skills/scheduled.json": [],
    "intelligence/legal_updates_repository.json": {},
    "intelligence/motori.json": {},
    "intelligence/tabelle_normative.json": {},
    "intelligence/validation_runs.json": {"runs": []},
    "intelligence/workspace_intelligence.json": {},
    "messaggi/storico.json": {},
    "notifiche/log.json": [],
    "portale/portali.json": {},
    "preventivi/conferimenti.json": {},
    "preventivi/preventivi.json": {},
    "privacy/registro.json": {},
    "scadenziario/scadenze.json": {},
    "soggetti/anagrafica.json": [],
    "soggetti/parti.json": {},
    "template_atti/editor_layout.json": {},
    "template_atti/templates.json": {},
    "timesheet/entries.json": {},
    "timesheet/time_tracking.json": {},
    "wizard_pro/sessioni.json": [],
}

TENANT_RUNTIME_BASELINE_CHECKED: set[str] = set()
TENANT_RUNTIME_BASELINE_IN_PROGRESS: set[str] = set()


# ============================================================== Moduli disponibili

MODULI_DISPONIBILI: Dict[str, Dict[str, str]] = {
    "fascicoli":     {"nome": "Fascicoli",        "icona": "bi-folder2-open",     "desc": "Gestione pratiche e documenti"},
    "clienti":       {"nome": "Clienti",           "icona": "bi-people-fill",      "desc": "Anagrafica clienti e CRM"},
    "agenda":        {"nome": "Agenda",             "icona": "bi-calendar3",        "desc": "Appuntamenti e calendario"},
    "scadenziario":  {"nome": "Scadenziario",       "icona": "bi-alarm-fill",       "desc": "Termini e scadenze processuali"},
    "fatturazione":  {"nome": "Parcelle e Fatture", "icona": "bi-receipt-cutoff",   "desc": "Parcelle e fatture professionali"},
    "pagamenti":     {"nome": "Incassi e Pagamenti", "icona": "bi-credit-card-fill", "desc": "Link pagamento e provider digitali"},
    "pec":           {"nome": "PEC",                "icona": "bi-envelope-check",   "desc": "Posta Elettronica Certificata"},
    "firma":         {"nome": "Firma Digitale",     "icona": "bi-pen-fill",         "desc": "Firma CAdES/PAdES documenti"},
    "deposito":      {"nome": "Deposito PCT",       "icona": "bi-cloud-upload-fill","desc": "Invio telematico atti processuali"},
    "notifiche":     {"nome": "Notifiche",          "icona": "bi-bell-fill",        "desc": "WhatsApp / email automatici"},
    "template_atti": {"nome": "Redazione Atti",     "icona": "bi-file-earmark-text","desc": "Modelli atti e redazione guidata"},
    "portale":       {"nome": "Portale Cliente",    "icona": "bi-person-circle",    "desc": "Accesso self-service per i clienti"},
    "reports":       {"nome": "Report PDF",         "icona": "bi-file-pdf-fill",    "desc": "Stampa fascicoli e scadenziari"},
    "statistiche":   {"nome": "Statistiche",        "icona": "bi-bar-chart-fill",   "desc": "Analisi e dashboard avanzata"},
    "export_csv":    {"nome": "Export CSV",         "icona": "bi-download",         "desc": "Esportazione dati in CSV"},
    "messaggi":      {"nome": "Messaggistica",      "icona": "bi-chat-dots-fill",   "desc": "Messaggi interni e comunicazioni"},
    "backup":        {"nome": "Backup",             "icona": "bi-safe-fill",        "desc": "Backup automatico e manuale"},
    "privacy":       {"nome": "Privacy / GDPR",     "icona": "bi-shield-check",     "desc": "Registro trattamenti e consensi"},
    "condivisione":  {"nome": "Condivisione",       "icona": "bi-share-fill",       "desc": "Condivisione fascicoli tra colleghi"},
    "reginde":       {"nome": "ReGINde",            "icona": "bi-search",           "desc": "Ricerca indirizzi PEC su registro"},
}


# ============================================================== Piani

class PianoTenant(str):
    TRIAL        = "TRIAL"
    STARTER      = "STARTER"
    PROFESSIONAL = "PROFESSIONAL"
    ENTERPRISE   = "ENTERPRISE"

PIANI: Dict[str, Dict[str, Any]] = {
    PianoTenant.TRIAL: {
        "nome":        "Trial (30 gg)",
        "durata_gg":   30,
        "max_utenti":  2,
        "max_storage_mb": 500,
        "moduli": ["fascicoli", "clienti", "agenda", "scadenziario"],
        "colore": "secondary",
    },
    PianoTenant.STARTER: {
        "nome":        "Starter",
        "durata_gg":   365,
        "max_utenti":  3,
        "max_storage_mb": 2_000,
        "moduli": [
            "fascicoli", "clienti", "agenda", "scadenziario",
            "export_csv", "backup", "privacy",
        ],
        "colore": "info",
    },
    PianoTenant.PROFESSIONAL: {
        "nome":        "Professional",
        "durata_gg":   365,
        "max_utenti":  10,
        "max_storage_mb": 20_000,
        "moduli": [
            "fascicoli", "clienti", "agenda", "scadenziario",
            "fatturazione", "pagamenti", "notifiche",
            "template_atti", "portale", "reports", "statistiche",
            "export_csv", "backup", "privacy", "messaggi", "condivisione",
        ],
        "colore": "primary",
    },
    PianoTenant.ENTERPRISE: {
        "nome":        "Enterprise",
        "durata_gg":   365,
        "max_utenti":  0,           # 0 = illimitati
        "max_storage_mb": 0,        # 0 = illimitato
        "moduli": list(MODULI_DISPONIBILI.keys()),
        "colore": "danger",
    },
}


# ============================================================== Modalità database

class DbMode(str):
    JSON       = "JSON"        # JSON su filesystem (default, zero dipendenze)
    SQLITE     = "SQLITE"      # SQLite per studio (studio.db)
    POSTGRESQL = "POSTGRESQL"  # PostgreSQL via SQLAlchemy
    MYSQL      = "MYSQL"       # Compatibilità legacy
    LOCAL      = JSON          # Alias legacy


def normalize_db_mode(value: Any) -> str:
    raw = str(value or "").strip().upper()
    aliases = {
        "": DbMode.SQLITE,
        "LOCAL": DbMode.JSON,
        "FILESYSTEM": DbMode.JSON,
        "JSON": DbMode.JSON,
        "SQLITE": DbMode.SQLITE,
        "SQLITE3": DbMode.SQLITE,
        "POSTGRES": DbMode.POSTGRESQL,
        "POSTGRESQL": DbMode.POSTGRESQL,
        "MYSQL": DbMode.MYSQL,
        "MARIADB": DbMode.MYSQL,
    }
    return aliases.get(raw, DbMode.SQLITE)


SELECTABLE_DB_MODES: tuple[str, ...] = (
    DbMode.JSON,
    DbMode.SQLITE,
    DbMode.POSTGRESQL,
)


DB_MODE_INFO: Dict[str, Dict[str, Any]] = {
    DbMode.LOCAL: {
        "nome":    "Locale (JSON)",
        "icona":   "bi-hdd-fill",
        "colore":  "secondary",
        "porta":   None,
        "desc":    "Dati salvati su filesystem. Nessuna configurazione richiesta. "
                   "Ideale per studi con volumi ridotti o ambienti senza DB server.",
        "badge":   "Incluso in tutti i piani",
        "piano_min": None,  # disponibile sempre
    },
    DbMode.MYSQL: {
        "nome":    "MySQL / MariaDB",
        "icona":   "bi-database-fill",
        "colore":  "warning",
        "porta":   3306,
        "desc":    "Database relazionale MySQL/MariaDB. Prestazioni superiori per studi "
                   "con molti fascicoli. Richiede server MySQL accessibile.",
        "badge":   "Professional / Enterprise",
        "piano_min": "PROFESSIONAL",
    },
    DbMode.POSTGRESQL: {
        "nome":    "PostgreSQL",
        "icona":   "bi-database-fill-gear",
        "colore":  "primary",
        "porta":   5432,
        "desc":    "PostgreSQL — massima affidabilità, ACID compliant, supporto JSON nativo. "
                   "Consigliato per studi enterprise e deployment su cloud.",
        "badge":   "Enterprise (raccomandato)",
        "piano_min": "ENTERPRISE",
    },
}

DB_MODE_INFO = {
    DbMode.JSON: {
        "nome": "JSON locale",
        "icona": "bi-hdd-fill",
        "colore": "secondary",
        "porta": None,
        "desc": "Dati core su filesystem JSON. Ideale per studi piccoli, cache locali e ambienti senza database dedicato.",
        "badge": "Incluso in tutti i piani",
        "piano_min": None,
        "selectable": True,
        "runtime": "json",
    },
    DbMode.SQLITE: {
        "nome": "SQLite per studio",
        "icona": "bi-database-fill",
        "colore": "info",
        "porta": None,
        "desc": "Backend transazionale locale per tenant in studio.db. Consigliato per installazioni single-tenant robuste.",
        "badge": "Consigliato in locale",
        "piano_min": None,
        "selectable": True,
        "runtime": "sqlite",
    },
    DbMode.POSTGRESQL: {
        "nome": "PostgreSQL",
        "icona": "bi-database-fill-gear",
        "colore": "primary",
        "porta": 5432,
        "desc": "PostgreSQL per distribuzione cloud e multi-tenant seria. Scelta raccomandata per ambienti professionali centralizzati.",
        "badge": "Cloud / distribuzione",
        "piano_min": "ENTERPRISE",
        "selectable": True,
        "runtime": "postgresql",
    },
    DbMode.MYSQL: {
        "nome": "MySQL / MariaDB (legacy)",
        "icona": "bi-database-fill",
        "colore": "warning",
        "porta": 3306,
        "desc": "Compatibilità per installazioni pregresse. Non è il backend consigliato per i nuovi studi.",
        "badge": "Compatibilità legacy",
        "piano_min": "PROFESSIONAL",
        "selectable": False,
        "runtime": "mysql",
    },
}


@dataclass
class DatabaseConfig:
    """
    Configurazione del database per un tenant.
    Per modalità LOCAL tutti i campi sono vuoti (non usati).
    """
    mode: str = DbMode.SQLITE

    # Connessione (MySQL / PostgreSQL)
    host: str = "localhost"
    porta: int = 0  # 0 = porta default del driver
    db_name: str = ""
    utente: str = ""
    password: str = ""  # NB: cifrata con AES in produzione
    ssl: bool = False
    pool_size: int = 5
    pool_timeout: int = 30

    # Stato ultima verifica connessione
    connessione_ok: bool = False
    ultimo_test: str = ""  # ISO timestamp
    errore_connessione: str = ""

    # Cutover backend core (tenant-aware)
    core_runtime_enabled: bool = False
    last_migration_report: str = ""
    last_migration_at: str = ""

    @property
    def porta_effettiva(self) -> int:
        if self.porta:
            return self.porta
        defaults = {
            DbMode.MYSQL: 3306,
            DbMode.POSTGRESQL: 5432,
        }
        return defaults.get(self.normalized_mode, 0)

    @property
    def normalized_mode(self) -> str:
        return normalize_db_mode(self.mode)

    @property
    def is_json(self) -> bool:
        return self.normalized_mode == DbMode.JSON

    @property
    def is_sqlite(self) -> bool:
        return self.normalized_mode == DbMode.SQLITE

    @property
    def is_external_sql(self) -> bool:
        return self.normalized_mode in (DbMode.POSTGRESQL, DbMode.MYSQL)

    @property
    def runtime_kind(self) -> str:
        return str(DB_MODE_INFO.get(self.normalized_mode, {}).get("runtime", "json"))

    @property
    def effective_runtime_kind(self) -> str:
        """Backend realmente attivo oggi per i moduli core compatibili."""
        if self.is_sqlite:
            return "sqlite"
        if self.normalized_mode == DbMode.POSTGRESQL and self.connessione_ok and self.core_runtime_enabled:
            return "postgresql"
        return "json"

    @property
    def connection_url(self) -> str:
        if self.is_json or self.is_sqlite:
            return ""

        if self.normalized_mode == DbMode.MYSQL:
            driver = "mysql+pymysql"
            ssl_suffix = "?ssl=true" if self.ssl else ""
            return (
                f"{driver}://{self.utente}:{self.password}"
                f"@{self.host}:{self.porta_effettiva}/{self.db_name}{ssl_suffix}"
            )

        if self.normalized_mode == DbMode.POSTGRESQL:
            driver = "postgresql+psycopg2"
            ssl_suffix = "?sslmode=require" if self.ssl else ""
            return (
                f"{driver}://{self.utente}:{self.password}"
                f"@{self.host}:{self.porta_effettiva}/{self.db_name}{ssl_suffix}"
            )

        return ""

    @property
    def connection_url_safe(self) -> str:
        """URL senza password (per display)."""
        if self.is_json:
            return "filesystem://json"
        if self.is_sqlite:
            return "sqlite:///studio.db"

        driver = (
            "mysql+pymysql"
            if self.normalized_mode == DbMode.MYSQL
            else "postgresql+psycopg2"
        )
        return f"{driver}://{self.utente}:***@{self.host}:{self.porta_effettiva}/{self.db_name}"

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["mode"] = self.normalized_mode
        return payload

    @staticmethod
    def from_dict(d: dict | str | None) -> "DatabaseConfig":
        if isinstance(d, DatabaseConfig):
            return d
        if d is None:
            d = {}
        elif isinstance(d, str):
            d = {"mode": normalize_db_mode(d)}
        elif not isinstance(d, dict):
            d = {}
        else:
            d = dict(d)
            if not d.get("mode"):
                for legacy_key in ("db_mode", "database_mode", "tipo", "engine"):
                    legacy_mode = d.get(legacy_key)
                    if isinstance(legacy_mode, str):
                        d["mode"] = normalize_db_mode(legacy_mode)
                        break

        d["mode"] = normalize_db_mode(d.get("mode"))
        d.setdefault("host", "localhost")
        d.setdefault("porta", 0)
        d.setdefault("db_name", "")
        d.setdefault("utente", "")
        d.setdefault("password", "")
        d.setdefault("ssl", False)
        d.setdefault("pool_size", 5)
        d.setdefault("pool_timeout", 30)
        d.setdefault("connessione_ok", False)
        d.setdefault("ultimo_test", "")
        d.setdefault("errore_connessione", "")
        d.setdefault("core_runtime_enabled", False)
        d.setdefault("last_migration_report", "")
        d.setdefault("last_migration_at", "")

        return DatabaseConfig(
            **{k: v for k, v in d.items() if k in DatabaseConfig.__dataclass_fields__}
        )


# ============================================================== Stato tenant

class StatoTenant(str):
    ATTIVO  = "ATTIVO"
    TRIAL   = "TRIAL"
    SOSPESO = "SOSPESO"
    SCADUTO = "SCADUTO"


# ============================================================== Dataclasses

@dataclass
class BrandingStudio:
    """Configurazione estetica dello studio."""
    logo_url:          str = ""   # URL logo (es. /static/tenants/{slug}/logo.png)
    colore_primario:   str = "#1a3a5c"
    colore_secondario: str = "#2563eb"
    colore_accent:     str = "#3b82f6"
    nome_sistema:      str = "IUSENTRA"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "BrandingStudio":
        return BrandingStudio(**{k: v for k, v in d.items() if k in BrandingStudio.__dataclass_fields__})


@dataclass
class StudioLegale:
    """
    Tenant rappresentante uno studio legale sulla piattaforma IUSENTRA.
    """
    id:               str  = field(default_factory=lambda: str(uuid.uuid4()))
    storage_key:      str  = ""
    slug:             str  = ""           # URL-safe, unico (es. "studio-rossi")
    nome:             str  = ""           # Nome visualizzato
    piva:             str  = ""
    cf:               str  = ""
    indirizzo:        str  = ""
    telefono:         str  = ""
    email:            str  = ""
    pec:              str  = ""
    avvocato_ref:     str  = ""           # Nome avvocato titolare / referente

    # Piano e stato
    piano:            str  = PianoTenant.TRIAL
    stato:            str  = StatoTenant.TRIAL
    data_creazione:   str  = field(default_factory=lambda: datetime.now().isoformat())
    data_attivazione: str  = ""
    data_scadenza:    str  = ""
    note_admin:       str  = ""
    # Studio di prova (dati finti, caselle non reali): escluso dai giri automatici della posta.
    studio_di_prova:  bool = False

    # Moduli autorizzati (se vuota → usa quelli del piano)
    moduli_override:  List[str] = field(default_factory=list)

    # Limiti (0 = usa quelli del piano)
    max_utenti:    int = 0
    max_storage_mb: int = 0

    # Branding
    branding: Dict[str, str] = field(default_factory=dict)

    # Configurazione database (LOCAL | MYSQL | POSTGRESQL)
    db_config: Dict[str, Any] = field(default_factory=dict)

    # API key dello studio (per REST API interna)
    api_key: str = field(default_factory=lambda: secrets.token_urlsafe(32))

    # ---- computed properties

    @property
    def moduli_attivi(self) -> List[str]:
        """Moduli effettivi: override se presente, altrimenti quelli del piano."""
        if self.moduli_override:
            return self.moduli_override
        return PIANI.get(self.piano, {}).get("moduli", [])

    @property
    def limite_utenti(self) -> int:
        if self.max_utenti:
            return self.max_utenti
        return PIANI.get(self.piano, {}).get("max_utenti", 2)

    @property
    def limite_storage_mb(self) -> int:
        if self.max_storage_mb:
            return self.max_storage_mb
        return PIANI.get(self.piano, {}).get("max_storage_mb", 500)

    @property
    def is_scaduto(self) -> bool:
        if not self.data_scadenza:
            return False
        try:
            return datetime.fromisoformat(self.data_scadenza) < datetime.now()
        except ValueError:
            return False

    @property
    def giorni_alla_scadenza(self) -> Optional[int]:
        if not self.data_scadenza:
            return None
        try:
            delta = datetime.fromisoformat(self.data_scadenza) - datetime.now()
            return delta.days
        except ValueError:
            return None

    @property
    def colore_piano(self) -> str:
        return PIANI.get(self.piano, {}).get("colore", "secondary")

    def modulo_attivo(self, modulo: str) -> bool:
        return modulo in self.moduli_attivi

    @property
    def database(self) -> DatabaseConfig:
        """Restituisce la configurazione DB tipizzata."""
        try:
            return DatabaseConfig.from_dict(self.db_config) if self.db_config else DatabaseConfig()
        except Exception:
            return DatabaseConfig()

    @property
    def db_mode(self) -> str:
        return self.database.mode

    # ---- serializzazione

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @staticmethod
    def from_dict(d: dict) -> "StudioLegale":
        d = dict(d)
        legacy_db = d.get("db_config", d.get("database", {}))
        if isinstance(legacy_db, str):
            d["db_config"] = {"mode": normalize_db_mode(legacy_db)}
        elif isinstance(legacy_db, dict):
            d["db_config"] = legacy_db
        else:
            d["db_config"] = {}

        branding = d.get("branding", {})
        d["branding"] = branding if isinstance(branding, dict) else {}

        override = d.get("moduli_override", [])
        if isinstance(override, list):
            d["moduli_override"] = [str(v).strip() for v in override if str(v).strip()]
        elif isinstance(override, str):
            d["moduli_override"] = [v.strip() for v in override.split(",") if v.strip()]
        else:
            d["moduli_override"] = []

        d.setdefault("moduli_override", [])
        d.setdefault("api_key", secrets.token_urlsafe(32))
        d.setdefault("note_admin", "")
        d.setdefault("avvocato_ref", "")
        d.setdefault("max_utenti", 0)
        d.setdefault("max_storage_mb", 0)
        d.setdefault("data_attivazione", "")
        if not str(d.get("storage_key", "") or "").strip():
            legacy_directory = ""
            try:
                legacy_directory = str((d.get("db_config") or {}).get("directory_dati", "") or "")
            except Exception:
                legacy_directory = ""
            if legacy_directory:
                d["storage_key"] = Path(legacy_directory).name
            else:
                d["storage_key"] = str(d.get("slug", "") or "")
        studio = StudioLegale(**{k: v for k, v in d.items() if k in StudioLegale.__dataclass_fields__})
        # Il risolutore stretto delle letture deve vedere anche un valore che
        # il modello storico ha normalizzato. Non è un campo serializzato:
        # se la configurazione viene corretta, il marcatore non la sostituisce.
        studio._registro_db_config_grezzo = (studio.db_config, dict(studio.db_config), legacy_db)
        return studio


# Slug riservato allo studio di prova creato dall'installazione locale. Decisione dell'avvocato del 19/11/2026:
# «il 18/11 sera sono rimasti fermi 90 minuti dietro le caselle dello studio di prova: non devono essere inclusi».
SLUG_STUDI_DI_PROVA = frozenset({"studio-prova"})
MOTIVO_ESCLUSO_POSTA = "studio di prova: escluso dalla posta automatica"


def escluso_dalla_posta_automatica(studio: Any) -> bool:
    """Vero per uno studio di prova (flag ``studio_di_prova`` o slug riservato): niente giri automatici della posta."""
    if bool(getattr(studio, "studio_di_prova", False)):
        return True
    return str(getattr(studio, "slug", "") or "").strip().lower() in SLUG_STUDI_DI_PROVA


# ============================================================== GestioneTenant

class GestioneTenant:
    """
    Repository per la gestione degli studi legali (tenant).

    File:  <registry_path>  (default: ./data/tenants.json)
    Dati tenant: ./data/tenants/{slug}/
    """

    def __init__(self, registry_path: str = "./data/tenants.json"):
        self.registry_path = Path(registry_path)
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache: Optional[Dict[str, StudioLegale]] = None

    # ---- I/O

    def _carica(self) -> Dict[str, StudioLegale]:
        if self._cache is not None:
            return self._cache
        if not self.registry_path.exists():
            recovered = self._recover_registry_from_storage_dirs()
            if recovered:
                self._salva(recovered)
                self._cache = recovered
                return self._cache
            self._cache = {}
            return self._cache
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            self._cache = {slug: StudioLegale.from_dict(v) for slug, v in raw.items()}
        except Exception:
            recovered = self._recover_registry_from_storage_dirs()
            if recovered:
                self._salva(recovered)
                self._cache = recovered
                return self._cache
            self._cache = {}
        return self._cache

    @staticmethod
    def _read_json_file(path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _recover_registry_from_storage_dirs(self) -> Dict[str, StudioLegale]:
        """Ricostruisce un registry minimale da tenant già presenti su disco.

        Il worker scheduler usa il registry per trovare i target dei presidi.
        Se `tenants.json` manca ma esistono directory tenant con `storage.json`
        e `studio.db`, non bisogna ripiegare sul root `/data`: quello è il modo
        in cui PEC, Agenda, Scadenziario e notifiche sembrano funzionare ma
        lavorano su archivi vuoti. Il recupero resta stretto e tenant-aware.
        """

        tenants_dir = self.registry_path.parent / "tenants"
        if not tenants_dir.exists() or not tenants_dir.is_dir():
            return {}
        recovered: Dict[str, StudioLegale] = {}
        for tenant_root in sorted(path for path in tenants_dir.iterdir() if path.is_dir()):
            storage_path = tenant_root / "config" / "storage.json"
            studio_db_path = tenant_root / "studio.db"
            if not storage_path.exists() or not studio_db_path.exists():
                continue
            storage = self._read_json_file(storage_path)
            slug = self._normalizza_slug(str(storage.get("slug") or tenant_root.name))
            if not slug:
                continue
            studio_config = self._read_json_file(tenant_root / "config" / "studio.json")
            studio = studio_config.get("studio") if isinstance(studio_config.get("studio"), dict) else {}
            pec = studio_config.get("pec") if isinstance(studio_config.get("pec"), dict) else {}
            nome = str(studio.get("nome") or slug).strip()
            mode = normalize_db_mode(storage.get("selected_mode") or storage.get("runtime_kind") or DbMode.SQLITE)
            recovered[slug] = StudioLegale(
                id=str(storage.get("tenant_id") or storage.get("id") or f"tenant-local-{slug}").strip(),
                storage_key=tenant_root.name,
                slug=slug,
                nome=nome,
                piva=str(studio.get("piva") or "").strip(),
                cf=str(studio.get("cf") or studio.get("codice_fiscale_avvocato") or "").strip(),
                indirizzo=" ".join(
                    part
                    for part in (
                        str(studio.get("indirizzo") or "").strip(),
                        str(studio.get("cap") or "").strip(),
                        str(studio.get("city") or "").strip(),
                        str(studio.get("province") or "").strip(),
                    )
                    if part
                ),
                telefono=str(studio.get("telefono") or "").strip(),
                email=str(studio.get("email") or "").strip(),
                pec=str(pec.get("indirizzo") or "").strip(),
                avvocato_ref=str(studio.get("avvocato") or "").strip(),
                piano=PianoTenant.ENTERPRISE,
                stato=StatoTenant.ATTIVO,
                data_attivazione=datetime.now().isoformat(),
                moduli_override=list(MODULI_DISPONIBILI.keys()),
                db_config=DatabaseConfig(
                    mode=mode,
                    connessione_ok=bool(storage.get("connessione_ok", True)),
                    core_runtime_enabled=bool(storage.get("core_runtime_enabled", mode == DbMode.SQLITE)),
                    ultimo_test=str(storage.get("ultimo_test") or ""),
                    errore_connessione=str(storage.get("errore_connessione") or ""),
                    last_migration_report=str(storage.get("last_migration_report") or ""),
                    last_migration_at=str(storage.get("last_migration_at") or ""),
                ).to_dict(),
            )
        return recovered

    def _salva(self, studi: Dict[str, StudioLegale]) -> None:
        self._cache = studi
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({slug: s.to_dict() for slug, s in studi.items()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.registry_path)

    def _invalida_cache(self) -> None:
        self._cache = None

    def _tenant_user_directory_path(self) -> Path:
        return self.registry_path.parent / "tenant_user_directory.json"

    # ---- CRUD

    def lista(self) -> List[StudioLegale]:
        return sorted(self._carica().values(), key=lambda s: s.nome.lower())

    def get(self, slug: str) -> Optional[StudioLegale]:
        slug_norm = self._normalizza_slug(slug or "")
        studi = self._carica()
        studio = studi.get(slug_norm) or studi.get(slug)
        if studio:
            return studio
        for candidato in studi.values():
            if self._normalizza_slug(candidato.slug or "") == slug_norm:
                return candidato
        return None

    def get_by_id(self, id_studio: str) -> Optional[StudioLegale]:
        for s in self._carica().values():
            if s.id == id_studio:
                return s
        return None

    def _resolve_registry_key(self, slug_or_id: str) -> str:
        slug_norm = self._normalizza_slug(slug_or_id or "")
        studi = self._carica()
        if slug_or_id in studi:
            return str(slug_or_id)
        if slug_norm in studi:
            return slug_norm
        for key, studio in studi.items():
            if str(getattr(studio, "id", "") or "").strip() == str(slug_or_id or "").strip():
                return key
            if self._normalizza_slug(str(getattr(studio, "slug", "") or "")) == slug_norm:
                return key
        return ""

    def crea(
        self,
        nome: str,
        slug: str,
        piano: str = PianoTenant.TRIAL,
        **kwargs,
    ) -> StudioLegale:
        """Crea un nuovo studio e inizializza la sua directory dati."""
        slug = self._normalizza_slug(slug)
        studi = self._carica()
        if slug in studi:
            raise ValueError(f"Slug '{slug}' già in uso")
        if not self._slug_valido(slug):
            raise ValueError(f"Slug '{slug}' non valido (solo lettere, cifre, trattini)")

        studio = StudioLegale(nome=nome, slug=slug, piano=piano, **kwargs)
        if not studio.storage_key:
            studio.storage_key = slug

        # Calcola data scadenza in base al piano
        durata = PIANI.get(piano, {}).get("durata_gg", 30)
        studio.data_scadenza = (datetime.now() + timedelta(days=durata)).isoformat()
        if piano != PianoTenant.TRIAL:
            studio.stato = StatoTenant.ATTIVO
            studio.data_attivazione = datetime.now().isoformat()
        else:
            studio.stato = StatoTenant.TRIAL

        # Crea directory dati isolata
        self._inizializza_directory(slug)
        if studio.database.normalized_mode == DbMode.SQLITE:
            from pct.storage import StudioDB
            from pct.scadenziario_sql_adoption import adopt
            from web.services.email_storage_runtime import prepare_empty_sql_mailboxes

            base = self._data_dir(slug)
            backend = StudioDB.get(str(base / 'studio.db'))
            prepare_empty_sql_mailboxes(backend, slug,
                {'EMAIL_CASELLA_DB': self._data_dir(slug) / 'email' / 'casella.json',
                 'EMAIL_ORDINARIA_DB': self._data_dir(slug) / 'email' / 'ordinaria.json'}, 'sqlite')
            # Lo studio non è ancora nel registro: nessun produttore può
            # raggiungerlo. Preparare qui la proprietà, mai nella prima GET.
            for domain, filename in (('agenda', 'appuntamenti.json'), ('scadenziario', 'scadenze.json')):
                adopt(backend, base / domain / filename, tenant=slug,
                      registry=str(self.registry_path.resolve()),
                      destination=base / 'backup' / 'calendario-sql' / domain,
                      data_root=base, writers_drained=True, domain=domain)

        from pct.template_atti_preparation import prepare_catalog

        prepare_catalog(self._data_dir(slug) / 'template_atti' / 'templates.json',
                        backup_dir=self._data_dir(slug) / 'backup' / 'template-catalog',
                        postgres_dsn='', writers_drained=True)
        studi[slug] = studio
        self._salva(studi)
        self._scrivi_storage_manifest(slug, studio)
        return studio

    def aggiorna(self, slug: str, **kwargs) -> Optional[StudioLegale]:
        studi = self._carica()
        registry_key = self._resolve_registry_key(slug)
        if not registry_key:
            return None
        studio = studi.get(registry_key)
        if not studio:
            return None
        for k, v in kwargs.items():
            if hasattr(studio, k):
                setattr(studio, k, v)
        studi[registry_key] = studio
        self._salva(studi)
        return studio

    def elimina(self, slug: str, elimina_dati: bool = False) -> bool:
        """
        Rimuove il tenant dal registry.
        Se elimina_dati=True cancella anche la directory dati (IRREVERSIBILE).
        """
        studi = self._carica()
        registry_key = self._resolve_registry_key(slug)
        if not registry_key:
            return False
        del studi[registry_key]
        self._salva(studi)
        if elimina_dati:
            import shutil
            data_dir = self._data_dir(slug)
            if data_dir.exists():
                shutil.rmtree(data_dir)
        return True

    def sospendi(self, slug: str) -> bool:
        return bool(self.aggiorna(slug, stato=StatoTenant.SOSPESO))

    def riattiva(self, slug: str) -> bool:
        return bool(self.aggiorna(slug, stato=StatoTenant.ATTIVO))

    def aggiorna_piano(self, slug: str, piano: str, moduli_override: Optional[List[str]] = None) -> Optional[StudioLegale]:
        durata = PIANI.get(piano, {}).get("durata_gg", 365)
        nuova_scadenza = (datetime.now() + timedelta(days=durata)).isoformat()
        return self.aggiorna(
            slug,
            piano=piano,
            data_scadenza=nuova_scadenza,
            moduli_override=moduli_override or [],
            stato=StatoTenant.ATTIVO,
        )

    def aggiorna_moduli(self, slug: str, moduli: List[str]) -> Optional[StudioLegale]:
        return self.aggiorna(slug, moduli_override=moduli)

    def rigenera_api_key(self, slug: str) -> Optional[str]:
        nuova = secrets.token_urlsafe(32)
        studio = self.aggiorna(slug, api_key=nuova)
        return nuova if studio else None

    def aggiorna_db_config(self, slug: str, config: DatabaseConfig) -> Optional[StudioLegale]:
        """Salva la configurazione database del tenant."""
        studio = self.aggiorna(slug, db_config=config.to_dict())
        if studio:
            self._scrivi_storage_manifest(slug, studio)
        return studio

    def testa_connessione(self, slug: str) -> Dict[str, Any]:
        """
        Testa la connessione al database del tenant.
        Ritorna { ok: bool, messaggio: str, latenza_ms: int }.
        Aggiorna anche db_config.connessione_ok e ultimo_test.
        """
        import time as _t
        studi = self._carica()
        registry_key = self._resolve_registry_key(slug)
        if not registry_key:
            return {"ok": False, "messaggio": "Studio non trovato", "latenza_ms": 0}
        studio = studi.get(registry_key)
        if not studio:
            return {"ok": False, "messaggio": "Studio non trovato", "latenza_ms": 0}

        db = studio.database

        if db.is_json:
            data_dir = self._data_dir(slug)
            ok = data_dir.exists()
            msg = "Directory locale accessibile." if ok else f"Directory non trovata: {data_dir}"
            db.connessione_ok = ok
            db.ultimo_test = datetime.now().isoformat()
            db.errore_connessione = "" if ok else msg
            studio.db_config = db.to_dict()
            studi[registry_key] = studio
            self._salva(studi)
            return {"ok": ok, "messaggio": msg, "latenza_ms": 0}

        if db.is_sqlite:
            studio_db_path = Path(self.percorsi_dati(slug)["STUDIO_DB"])
            ok = studio_db_path.exists()
            msg = "Database SQLite pronto." if ok else f"Database SQLite non trovato: {studio_db_path}"
            db.connessione_ok = ok
            db.ultimo_test = datetime.now().isoformat()
            db.errore_connessione = "" if ok else msg
            studio.db_config = db.to_dict()
            studi[registry_key] = studio
            self._salva(studi)
            return {"ok": ok, "messaggio": msg, "latenza_ms": 0}

        # MySQL / PostgreSQL
        url = db.connection_url
        if not url:
            return {"ok": False, "messaggio": "Configurazione DB incompleta.", "latenza_ms": 0}

        t0 = _t.monotonic()
        try:
            import sqlalchemy  # noqa: F401
            from sqlalchemy import create_engine, text
            engine = create_engine(url, pool_timeout=5, connect_args={"connect_timeout": 5})
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            latenza = int((_t.monotonic() - t0) * 1000)
            db.connessione_ok = True
            db.ultimo_test = datetime.now().isoformat()
            db.errore_connessione = ""
            studio.db_config = db.to_dict()
            studi[registry_key] = studio
            self._salva(studi)
            return {"ok": True, "messaggio": f"Connessione riuscita in {latenza} ms.", "latenza_ms": latenza}
        except ImportError:
            msg = "SQLAlchemy non installato. Esegui: pip install sqlalchemy pymysql psycopg2-binary"
        except Exception as exc:
            msg = str(exc)
        latenza = int((_t.monotonic() - t0) * 1000)
        db.connessione_ok = False
        db.ultimo_test = datetime.now().isoformat()
        db.errore_connessione = msg
        studio.db_config = db.to_dict()
        studi[registry_key] = studio
        self._salva(studi)
        return {"ok": False, "messaggio": msg, "latenza_ms": latenza}

    # ---- Statistiche globali

    def statistiche(self) -> Dict[str, Any]:
        tutti = self.lista()
        return {
            "totale":      len(tutti),
            "attivi":      sum(1 for s in tutti if s.stato == StatoTenant.ATTIVO),
            "trial":       sum(1 for s in tutti if s.stato == StatoTenant.TRIAL),
            "sospesi":     sum(1 for s in tutti if s.stato == StatoTenant.SOSPESO),
            "scaduti":     sum(1 for s in tutti if s.is_scaduto),
            "per_piano":   {p: sum(1 for s in tutti if s.piano == p) for p in PIANI},
        }

    def verifica_scadenze(self) -> List[StudioLegale]:
        """Aggiorna a SCADUTO gli studi la cui data_scadenza è passata."""
        studi = self._carica()
        aggiornati = []
        for slug, studio in studi.items():
            if studio.stato not in (StatoTenant.SOSPESO,) and studio.is_scaduto:
                studio.stato = StatoTenant.SCADUTO
                aggiornati.append(studio)
        if aggiornati:
            self._salva(studi)
        return aggiornati

    # ---- Directory dati

    def _data_dir(self, slug: str) -> Path:
        studio = self.get(slug)
        if studio:
            storage_key = str(getattr(studio, "storage_key", "") or "").strip()
            if storage_key:
                candidate = Path(storage_key)
                if candidate.is_absolute():
                    return candidate
                return self.registry_path.parent / "tenants" / storage_key

            try:
                legacy_directory = str((studio.db_config or {}).get("directory_dati", "") or "").strip()
            except Exception:
                legacy_directory = ""
            if legacy_directory:
                return Path(legacy_directory)
        return self.registry_path.parent / "tenants" / slug

    def _legacy_alias_data_dirs(self, slug: str) -> list[Path]:
        studio = self.get(slug)
        if not studio:
            return []
        candidates: list[Path] = []
        canonical = self._data_dir(slug)
        slug_dir = self.registry_path.parent / "tenants" / str(studio.slug or slug)
        for candidate in (slug_dir,):
            if candidate != canonical and candidate.exists():
                candidates.append(candidate)
        return candidates

    def reconcile_storage_aliases(self, slug: str) -> Dict[str, Any]:
        """
        Consolida eventuali directory legacy del tenant nel percorso canonico.

        In alcuni ambienti storici il registry punta ancora a `storage_key` opachi
        mentre una parte dei dati applicativi e' stata bootstrapata nel percorso
        basato su `slug`. Questa routine copia solo i file mancanti e unisce le
        directory documentali, senza sovrascrivere dati gia' presenti.

        La riconciliazione e' bidirezionale:
        - alias -> canonico, per non perdere dati storici scritti sullo slug
        - canonico -> alias, per evitare che superfici legacy leggano cartelle
          vuote e mostrino l'effetto falso di "dati spariti"
        """
        canonical = self._data_dir(slug)
        aliases = self._legacy_alias_data_dirs(slug)
        if not aliases:
            return {
                "ok": True,
                "copied_files": {},
                "merged_dirs": {},
                "backfilled_alias_files": {},
                "backfilled_alias_dirs": {},
                "canonical": str(canonical),
            }

        canonical.mkdir(parents=True, exist_ok=True)
        copied_files: Dict[str, str] = {}
        merged_dirs: Dict[str, str] = {}
        backfilled_alias_files: Dict[str, str] = {}
        backfilled_alias_dirs: Dict[str, str] = {}
        for alias in aliases:
            for relative in TENANT_FILE_SEED_PATHS:
                source = alias / relative
                destination = canonical / relative
                if self._path_needs_seed(source, destination):
                    copied_files[f"{alias.name}:{relative}"] = self._copy_seed_path(source, destination)
            for relative in TENANT_DIRECTORY_MERGE_PATHS:
                source_dir = alias / relative
                destination_dir = canonical / relative
                if not source_dir.exists() or not source_dir.is_dir():
                    continue
                if not any(source_dir.iterdir()):
                    continue
                copied = self._merge_directory_tree(source_dir, destination_dir)
                if copied:
                    merged_dirs[f"{alias.name}:{relative}"] = str(destination_dir)

            # Mantiene anche l'alias legacy minimamente allineato quando il
            # dato autorevole e' ormai nel percorso canonico.
            for relative in TENANT_FILE_SEED_PATHS:
                source = canonical / relative
                destination = alias / relative
                if self._path_needs_seed(source, destination):
                    backfilled_alias_files[f"{alias.name}:{relative}"] = self._copy_seed_path(source, destination)
            for relative in TENANT_DIRECTORY_MERGE_PATHS:
                source_dir = canonical / relative
                destination_dir = alias / relative
                if not source_dir.exists() or not source_dir.is_dir():
                    continue
                if not any(source_dir.iterdir()):
                    continue
                copied = self._merge_directory_tree(source_dir, destination_dir)
                if copied:
                    backfilled_alias_dirs[f"{alias.name}:{relative}"] = str(destination_dir)

        return {
            "ok": True,
            "canonical": str(canonical),
            "copied_files": copied_files,
            "merged_dirs": merged_dirs,
            "backfilled_alias_files": backfilled_alias_files,
            "backfilled_alias_dirs": backfilled_alias_dirs,
        }

    def data_dir(self, slug: str) -> Path:
        self.reconcile_storage_aliases(slug)
        return self._data_dir(slug)

    @staticmethod
    def _json_has_records(path: Path) -> bool:
        if not path.exists() or not path.is_file():
            return False
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return path.stat().st_size > 2
        if isinstance(payload, dict):
            return len(payload) > 0
        if isinstance(payload, list):
            return len(payload) > 0
        return bool(payload)

    @classmethod
    def _path_has_data(cls, path: Path) -> bool:
        if not path.exists():
            return False
        if path.is_dir():
            return any(path.iterdir())
        if path.suffix.lower() == ".json":
            return cls._json_has_records(path)
        return path.stat().st_size > 0

    @classmethod
    def _path_needs_seed(cls, source: Path, destination: Path) -> bool:
        if not cls._path_has_data(source):
            return False
        if source.resolve() == destination.resolve():
            return False
        return not cls._path_has_data(destination)

    @classmethod
    def _copy_seed_path(cls, source: Path, destination: Path) -> str:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            cls._merge_directory_tree(source, destination)
        else:
            cls._copy_file_with_metadata_fallback(source, destination)
        return str(destination)

    @staticmethod
    def _copy_file_with_metadata_fallback(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(source, destination)
        except PermissionError:
            # Alcuni volume Docker/Windows non consentono copystat/utime:
            # il dato applicativo conta piu' dei metadati filesystem.
            shutil.copyfile(source, destination)

    @classmethod
    def _merge_directory_tree(cls, source_dir: Path, destination_dir: Path) -> int:
        destination_dir.mkdir(parents=True, exist_ok=True)
        copied = 0
        for source in source_dir.rglob("*"):
            if not source.is_file():
                continue
            destination = destination_dir / source.relative_to(source_dir)
            if not cls._path_needs_seed(source, destination):
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            cls._copy_file_with_metadata_fallback(source, destination)
            copied += 1
        return copied

    @staticmethod
    def _sqlite_table_has_records(db_path: Path, table_name: str) -> bool:
        import sqlite3

        if not db_path.exists():
            return False
        try:
            with sqlite3.connect(db_path) as conn:
                row = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        except sqlite3.Error:
            return False
        return bool(row and int(row[0] or 0) > 0)

    def _legacy_directory_referenced_slugs(self) -> set[str]:
        directory_path = self.registry_path.parent / "tenant_user_directory.json"
        if not directory_path.exists():
            return set()
        try:
            payload = json.loads(directory_path.read_text(encoding="utf-8"))
        except Exception:
            return set()

        studios = self.lista()
        by_slug = {str(studio.slug or "").strip().lower(): studio for studio in studios}
        by_id = {str(studio.id or "").strip(): studio for studio in studios}
        by_storage_key = {
            str(getattr(studio, "storage_key", "") or "").strip(): studio
            for studio in studios
            if str(getattr(studio, "storage_key", "") or "").strip()
        }

        resolved: set[str] = set()
        for section in ("users", "emails"):
            block = payload.get(section, {})
            if not isinstance(block, dict):
                continue
            for entry in block.values():
                if not isinstance(entry, dict):
                    continue

                slug = str(entry.get("tenant_slug", "") or "").strip().lower()
                if slug and slug in by_slug:
                    resolved.add(slug)
                    continue

                tenant_id = str(entry.get("tenant_id", "") or "").strip()
                if tenant_id and tenant_id in by_id:
                    resolved.add(str(by_id[tenant_id].slug or "").strip().lower())
                    continue

                storage_key = str(entry.get("tenant_storage_key", "") or "").strip()
                if storage_key and storage_key in by_storage_key:
                    resolved.add(str(by_storage_key[storage_key].slug or "").strip().lower())
        return {slug for slug in resolved if slug}

    def resolve_legacy_bootstrap_target_slug(self, legacy_paths: Dict[str, str]) -> str:
        """
        Individua il tenant che deve ereditare i dati root legacy.

        Ordine di priorita':
        1. mapping esplicito in tenant_user_directory.json
        2. fallback single-tenant legacy (un solo studio attivo)
        """
        probe_keys = (
            "CLIENTI_DB",
            "FASCICOLI_DB",
            "AGENDA_DB",
            "SCADENZIARIO_DB",
            "CONFIG_STUDIO_DB",
            "PREVENTIVI_DB",
            "SOGGETTI_DB",
        )
        if not any(
            self._path_has_data(Path(str(legacy_paths.get(key, "") or "").strip()))
            for key in probe_keys
            if str(legacy_paths.get(key, "") or "").strip()
        ):
            return ""

        referenced_slugs = self._legacy_directory_referenced_slugs()
        if len(referenced_slugs) == 1:
            return next(iter(referenced_slugs))

        active_states = {"ATTIVO", "TRIAL"}
        active_slugs = [
            str(studio.slug or "").strip().lower()
            for studio in self.lista()
            if str(getattr(studio, "stato", "") or "").upper() in active_states
        ]
        if len(active_slugs) == 1:
            return active_slugs[0]
        return ""

    def _inizializza_directory(self, slug: str) -> None:
        base = self._data_dir(slug)
        for subdir in [
            "auth", "clienti", "fascicoli", "fascicoli/documenti", "fascicoli/archivio",
            "fascicoli/practice_engine", "fascicoli/practice_engine/receipts",
            "fascicoli/practice_engine/evidence_packs",
            "agenda", "scadenziario", "timesheet", "fatturazione", "messaggi", "backup",
            "notifiche", "notifications", "pagamenti", "portale", "portale/uploads",
            "penale", "telematico",
            "privacy", "condivisioni", "template_atti", "wizard_pro",
            "intelligence", "search", "config",
            # directory aggiuntive per moduli preventivi, email e soggetti
            "preventivi", "email", "soggetti",
            # struttura governata Studio Local Pack
            "studio_data", "studio_data/db", "studio_data/vectors",
            "studio_data/memory", "studio_data/memory/facts", "studio_data/memory/timeline",
            "studio_data/memory/profiles", "studio_data/memory/economic",
            "studio_data/documents", "studio_data/attachments", "studio_data/cache",
            "studio_data/jobs", "studio_data/backups", "studio_data/audit",
            "studio_data/keys",
        ]:
            (base / subdir).mkdir(parents=True, exist_ok=True)
        self._ensure_runtime_baseline(slug)
        # La creazione/provisione prepara i cataloghi SQL; le pagine li consultano.
        from pct.fascicoli_clienti_index import prepare_sqlite_client_index

        prepare_sqlite_client_index(base / 'studio.db', base / 'backup' / 'fascicoli-clienti-index')
        from pct.storage import StudioDB
        from pct.document_intelligence.preparation import prepare_document_ai_schema

        prepare_document_ai_schema(StudioDB.get(str(base / 'studio.db')),
                                  base / 'fascicoli' / 'fascicoli.json',
                                  backup_dir=base / 'backup' / 'document-ai-schema')
        from pct.calendar_query_preparation import prepare_calendar_query_catalog

        prepare_calendar_query_catalog(StudioDB.get(str(base / 'studio.db')), tenant=slug,
                                       backup_dir=base / 'backup' / 'calendar-query-index')
        from pct.fascicoli_list_migration import prepare_empty_catalog

        prepare_empty_catalog(StudioDB.get(str(base / 'studio.db')), tenant=slug,
                              registry_path=base / 'intelligence' / 'registro_letture.db',
                              backup_dir=base / 'backup' / 'fascicoli-list-query')
        from pct.registro_letture import RegistroLetture
        from web.services.receipt_archive_runtime import prepare_archive_receipts

        receipts_registry = RegistroLetture(base / 'intelligence' / 'registro_letture.db', read_only=True)
        try:
            prepare_archive_receipts(receipts_registry, slug, base / 'backup' / 'receipt-query-index' / 'letture')
        finally:
            receipts_registry.close()
        from pct.pec_deposit_query_migration import prepare_empty_catalog as prepare_empty_receipts

        prepare_empty_receipts(base / 'email' / 'pec_audit.sqlite', tenant=slug,
                               backup_dir=base / 'backup' / 'receipt-query-index' / 'pec')

    def _ensure_runtime_baseline(self, slug: str, *, force: bool = False) -> Dict[str, Any]:
        base = self._data_dir(slug)
        key = str(base.resolve())
        if not force and key in TENANT_RUNTIME_BASELINE_CHECKED:
            return {"ok": True, "slug": slug, "skipped": True, "errors": [], "created_files": []}
        if key in TENANT_RUNTIME_BASELINE_IN_PROGRESS:
            return {"ok": True, "slug": slug, "in_progress": True, "errors": [], "created_files": []}

        TENANT_RUNTIME_BASELINE_IN_PROGRESS.add(key)
        report: Dict[str, Any] = {
            "ok": True,
            "slug": slug,
            "data_dir": str(base),
            "created_files": [],
            "errors": [],
            "sqlite_ready": False,
            "notifications_ready": False,
            "json_sqlite_mirror": {},
        }

        def _record_error(message: str) -> None:
            report["ok"] = False
            report.setdefault("errors", []).append(message)

        try:
            base.mkdir(parents=True, exist_ok=True)
            for relative in TENANT_FILE_SEED_PATHS:
                target = base / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.suffix.lower() == ".json" and not target.exists():
                    payload = TENANT_JSON_EMPTY_DEFAULTS.get(relative, {})
                    target.write_text(
                        json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    report["created_files"].append(relative)

            studio_db = None
            try:
                from pct.storage import StudioDB

                studio_db = StudioDB.get(str(base / "studio.db"))
                studio_db.ensure_schema()
                report["sqlite_ready"] = True
            except Exception as exc:  # noqa: BLE001 - bootstrap deve riportare il motivo
                _record_error(f"Schema SQLite tenant non inizializzato: {exc}")

            try:
                from pct.notifications.repository import NotificationRepository

                NotificationRepository(base / "notifications" / "notifications.db")
                report["notifications_ready"] = True
            except Exception as exc:  # noqa: BLE001 - bootstrap deve riportare il motivo
                _record_error(f"Archivio notifiche tenant non inizializzato: {exc}")

            if studio_db is not None:
                try:
                    from pct.agenda import Agenda
                    from pct.scadenziario import GestioneScadenziario

                    Agenda(db_path=str(base / "agenda" / "appuntamenti.json"), studio_db=studio_db)
                    GestioneScadenziario(db_path=str(base / "scadenziario" / "scadenze.json"), studio_db=studio_db)
                except Exception as exc:  # noqa: BLE001 - sync mirror non deve sparire silenziosamente
                    _record_error(f"Agenda/scadenziario tenant non allineati: {exc}")

                try:
                    from pct.database import GestioneDatabase
                    from pct.storage_migration import _build_json_to_sqlite_sources

                    paths = self.percorsi_dati(slug, reconcile_aliases=False)
                    paths_for_mirror = dict(paths)
                    paths_for_mirror["STUDIO_CONFIG"] = paths.get("CONFIG_STUDIO_DB", "")
                    mirror = GestioneDatabase(
                        _build_json_to_sqlite_sources(paths_for_mirror)
                    ).sincronizza_moduli_json_sqlite(
                        paths["STUDIO_DB"],
                        include_structured=True,
                    )
                    report["json_sqlite_mirror"] = mirror
                    if not mirror.get("ok", False):
                        _record_error(
                            "Mirror SQL dei JSON tenant incompleto: "
                            + "; ".join(str(item) for item in mirror.get("errors", []))
                        )
                except Exception as exc:  # noqa: BLE001 - report operativo, non fallback muto
                    _record_error(f"Mirror SQL dei JSON tenant non completato: {exc}")
        finally:
            TENANT_RUNTIME_BASELINE_IN_PROGRESS.discard(key)

        if report["ok"]:
            TENANT_RUNTIME_BASELINE_CHECKED.add(key)
        return report

    def ensure_runtime_baseline(self, slug: str, *, force: bool = False) -> Dict[str, Any]:
        """Garantisce la struttura dati completa di uno studio."""
        return self._ensure_runtime_baseline(slug, force=force)

    def ensure_active_runtime_baseline(self, *, force: bool = False) -> Dict[str, Any]:
        """Garantisce la struttura dati completa di tutti gli studi operativi."""
        results: Dict[str, Any] = {}
        for studio in self.lista():
            if str(studio.stato or "").strip().upper() not in {"ATTIVO", "TRIAL"}:
                continue
            slug = str(studio.slug or "").strip().lower()
            if not slug:
                continue
            results[slug] = self._ensure_runtime_baseline(slug, force=force)
        return {
            "ok": all(bool(item.get("ok")) for item in results.values()) if results else True,
            "studios": results,
        }

    def bootstrap_legacy_runtime_data(
        self,
        slug: str,
        legacy_paths: Dict[str, str],
    ) -> Dict[str, Any]:
        """
        Importa dati legacy single-tenant nella root del tenant.

        Viene usato come ponte di compatibilità per installazioni storiche dove:
        - auth multi-tenant è già attivo
        - i dati di lavoro reali stanno ancora nella root ./data/
        - esiste un solo studio attivo e deve "ereditare" i dati legacy
        """
        studio = self.get(slug)
        if not studio:
            return {"ok": False, "copied": {}, "sqlite_migrated": False}

        self._inizializza_directory(slug)
        tenant_paths = self.percorsi_dati(slug, reconcile_aliases=False)
        copied: Dict[str, str] = {}
        sqlite_migrated = False
        sqlite_records: Dict[str, int] = {}

        copy_keys = (
            "CLIENTI_DB",
            "CONDIVISIONI_DB",
            "NOTE_FALDONE_DB",
            "FASCICOLI_DB",
            "FASCICOLI_DOCS",
            "FASCICOLI_ARCH",
            "PRACTICE_ENGINE_DB",
            "AGENDA_DB",
            "SCADENZIARIO_DB",
            "TIMESHEET_DB",
            "TIME_TRACKING_DB",
            "MESSAGGI_DB",
            "PRIVACY_DB",
            "PORTALE_DB",
            "FATTURAZIONE_DB",
            "PREVENTIVI_DB",
            "SOGGETTI_DB",
            "SOGGETTI_PARTI_DB",
            "NOTIFICATIONS_DB",
            "TEMPLATE_ATTI_DB",
            "TEMPLATE_ATTI_PREFS_DB",
            "WIZARD_PRO_DB",
            "CONFIG_STUDIO_DB",
            "LEGAL_INTELLIGENCE_DB",
            "LEGAL_UPDATES_DB",
            "LEGAL_UPDATES_JSON",
            "NORMATIVE_TABLES_DB",
            "GIURISPRUDENZA_DB",
            "WORKSPACE_INTELLIGENCE_DB",
            "VALIDATION_RUNS_DB",
            "REDACTION_ASSISTANT_DB",
        )

        for key in copy_keys:
            source_raw = str(legacy_paths.get(key, "") or "").strip()
            destination_raw = str(tenant_paths.get(key, "") or "").strip()
            if not source_raw or not destination_raw:
                continue
            source = Path(source_raw)
            destination = Path(destination_raw)
            if self._path_needs_seed(source, destination):
                copied[key] = self._copy_seed_path(source, destination)

        if studio.database.is_sqlite:
            studio_db_path = Path(tenant_paths["STUDIO_DB"])
            core_tables = ("clienti", "fascicoli", "appuntamenti", "scadenze", "messaggi")
            legacy_migrate_sources = {
                "clienti": legacy_paths.get("CLIENTI_DB", ""),
                "fascicoli": legacy_paths.get("FASCICOLI_DB", ""),
                "appuntamenti": legacy_paths.get("AGENDA_DB", ""),
                "scadenze": legacy_paths.get("SCADENZIARIO_DB", ""),
                "timesheet": legacy_paths.get("TIMESHEET_DB", ""),
                "time_tracking": legacy_paths.get("TIME_TRACKING_DB", ""),
                "messaggi": legacy_paths.get("MESSAGGI_DB", ""),
                "privacy": legacy_paths.get("PRIVACY_DB", ""),
                "search_index": legacy_paths.get("SEARCH_INDEX", ""),
            }
            migrate_sources = {
                "clienti": legacy_paths.get("CLIENTI_DB") or tenant_paths.get("CLIENTI_DB", ""),
                "fascicoli": legacy_paths.get("FASCICOLI_DB") or tenant_paths.get("FASCICOLI_DB", ""),
                "appuntamenti": legacy_paths.get("AGENDA_DB") or tenant_paths.get("AGENDA_DB", ""),
                "scadenze": legacy_paths.get("SCADENZIARIO_DB") or tenant_paths.get("SCADENZIARIO_DB", ""),
                "timesheet": legacy_paths.get("TIMESHEET_DB") or tenant_paths.get("TIMESHEET_DB", ""),
                "time_tracking": legacy_paths.get("TIME_TRACKING_DB") or tenant_paths.get("TIME_TRACKING_DB", ""),
                "messaggi": legacy_paths.get("MESSAGGI_DB") or tenant_paths.get("MESSAGGI_DB", ""),
                "privacy": legacy_paths.get("PRIVACY_DB") or tenant_paths.get("PRIVACY_DB", ""),
                "search_index": legacy_paths.get("SEARCH_INDEX") or tenant_paths.get("SEARCH_INDEX", ""),
            }
            if any(
                self._path_has_data(Path(str(path)))
                for path in legacy_migrate_sources.values()
                if str(path).strip()
            ):
                from pct.database import GestioneDatabase

                migratore = GestioneDatabase(migrate_sources)
                risultato = migratore.riconcilia_verso_sqlite(str(studio_db_path))
                sqlite_records = dict(risultato.record_migrati)
                sqlite_migrated = bool(
                    risultato.riuscita
                    and (
                        any(int(v or 0) > 0 for v in sqlite_records.values())
                        or any(self._sqlite_table_has_records(studio_db_path, table) for table in core_tables)
                    )
                )

        if copied or sqlite_migrated:
            self._scrivi_storage_manifest(slug, studio)

        return {
            "ok": True,
            "copied": copied,
            "sqlite_migrated": sqlite_migrated,
            "sqlite_records": sqlite_records,
        }

    def percorsi_dati(
        self,
        slug: str,
        *,
        reconcile_aliases: bool = True,
        ensure_baseline: bool | None = None,
    ) -> Dict[str, str]:
        """Restituisce il dizionario di configurazione data paths per questo tenant.

        I percorsi sono necessari anche in flussi caldi come login, sessione e
        health check. In quei casi il chiamante passa ``reconcile_aliases=False``
        e la preparazione completa del baseline runtime resta fuori dal percorso
        immediato.
        """
        if reconcile_aliases:
            self.reconcile_storage_aliases(slug)
        if ensure_baseline is None:
            ensure_baseline = reconcile_aliases
        baseline_key = str(self._data_dir(slug).resolve())
        if ensure_baseline and baseline_key not in TENANT_RUNTIME_BASELINE_IN_PROGRESS:
            self._ensure_runtime_baseline(slug)
        base = str(self._data_dir(slug))
        return {
            "AGENDA_DB":         f"{base}/agenda/appuntamenti.json",
            "CALENDAR_SYNC_DB":  f"{base}/agenda/calendar_sync.json",
            "CALENDAR_SYNC_ENGINE_DB": f"{base}/agenda/calendar_sync_engine.json",
            "CALENDAR_CONFLICTS_DB": f"{base}/agenda/calendar_conflicts.json",
            "CALENDAR_TOKEN_DB": f"{base}/agenda/cal_token.json",
            "CLIENTI_DB":        f"{base}/clienti/anagrafica.json",
            "CONDIVISIONI_DB":   f"{base}/clienti/condivisioni.json",
            "FASCICOLI_DB":      f"{base}/fascicoli/fascicoli.json",
            "FASCICOLI_DOCS":    f"{base}/fascicoli/documenti",
            "FASCICOLI_ARCH":    f"{base}/fascicoli/archivio",
            "DOCUMENTI_AI_DIR":   f"{base}/fascicoli/documenti_ai",
            "DOCUMENTI_AI_DB":    f"{base}/fascicoli/documenti_ai/documenti_ai.json",
            "EDITOR_AI_DB":      f"{base}/fascicoli/editor_ai/editor_ai.json",
            "FASCICOLI_IMPORTAZIONI_DIR": f"{base}/fascicoli/importazioni",
            "PEC_CANCELLERIA_STATE_DB": f"{base}/fascicoli/pec_cancelleria_state.json",
            "PRACTICE_ENGINE_DB": f"{base}/fascicoli/practice_engine/practice_engine.json",
            "MESSAGGI_DB":       f"{base}/messaggi/storico.json",
            "BACKUP_DIR":        f"{base}/backup",
            "AUTH_DB":           f"{base}/auth/utenti.json",
            "AUDIT_DB":          f"{base}/auth/audit.json",
            "SCADENZIARIO_DB":   f"{base}/scadenziario/scadenze.json",
            "TIMESHEET_DB":      f"{base}/timesheet/entries.json",
            "TIME_TRACKING_DB":   f"{base}/timesheet/time_tracking.json",
            "CRM_DB":            f"{base}/crm/leads.json",
            "ANTIRICICLAGGIO_DB": f"{base}/antiriciclaggio/verifiche.json",
            "CTU_DB":            f"{base}/ctu/incarichi.json",
            "PRIMA_NOTA_DB":     f"{base}/contabilita/prima_nota.json",
            "SEARCH_INDEX":      f"{base}/search/index.db",
            "REGISTRO_LETTURE_DB": f"{base}/intelligence/registro_letture.db",
            "PRIVACY_DB":        f"{base}/privacy/registro.json",
            "PORTALE_DB":        f"{base}/portale/portali.json",
            "PORTALE_UPLOADS":   f"{base}/portale/uploads",
            "FATTURAZIONE_DB":   f"{base}/fatturazione/parcelle.json",
            "SENTENZA_ECONOMIC_DB": f"{base}/economico/sentenza_economic.db",
            "NOTIFICHE_LOG":     f"{base}/notifiche/log.json",
            "NOTIFICATIONS_DB":   f"{base}/notifications/notifications.db",
            "PAGAMENTI_DIR":     f"{base}/pagamenti",
            "TEMPLATE_ATTI_DB":  f"{base}/template_atti/templates.json",
            "TEMPLATE_ATTI_PREFS_DB": f"{base}/template_atti/editor_layout.json",
            "STUDIO_TIMBRO_DB": f"{base}/config/studio_timbro.db",
            "WIZARD_PRO_DB":     f"{base}/wizard_pro/sessioni.json",
            "LEGAL_INTELLIGENCE_DB": f"{base}/intelligence/motori.json",
            "LEGAL_UPDATES_DB": f"{base}/intelligence/legal_updates.db",
            "LEGAL_UPDATES_JSON": f"{base}/intelligence/legal_updates_repository.json",
            "GIURISPRUDENZA_REPOSITORY_DB": f"{base}/intelligence/giurisprudenza_repository.json",
            "GIURISPRUDENZA_SOURCES_REPOSITORY_DB": f"{base}/intelligence/giurisprudenza_sources_repository.json",
            "GIURISPRUDENZA_SYNC_REGISTRY_DB": f"{base}/intelligence/giurisprudenza_sync_registry.json",
            "GIURISPRUDENZA_TAXONOMY_REPOSITORY_DB": f"{base}/intelligence/giurisprudenza_taxonomy_repository.json",
            "GIURISPRUDENZA_USAGE_POLICY_DB": f"{base}/intelligence/giurisprudenza_usage_policy.json",
            "LEGAL_ENGINE_SOURCE_EDGES_DB": f"{base}/intelligence/legal_engine_source_edges.json",
            "LEGAL_ENGINES_REPOSITORY_DB": f"{base}/intelligence/legal_engines_repository.json",
            "LEGAL_INTELLIGENCE_REPOSITORY_DB": f"{base}/intelligence/legal_intelligence_repository.json",
            "LEGAL_KEYWORD_TO_ENGINE_DB": f"{base}/intelligence/legal_keyword_to_engine.json",
            "LEGAL_KEYWORD_TO_SOURCE_DB": f"{base}/intelligence/legal_keyword_to_source.json",
            "LEGAL_OPERATIONAL_REPOSITORY_DB": f"{base}/intelligence/legal_operational_repository.json",
            "LEGAL_SOURCES_REPOSITORY_DB": f"{base}/intelligence/legal_sources_repository.json",
            "LEX_DATASET_DIR": f"{base}/intelligence/lex_dataset",
            "TELEMATICO_ACTIONS_REPOSITORY_DB": f"{base}/intelligence/telematico_actions_repository.json",
            "TELEMATICO_CAPABILITIES_REPOSITORY_DB": f"{base}/intelligence/telematico_capabilities_repository.json",
            "TELEMATICO_CATALOG_SNAPSHOT_DB": f"{base}/intelligence/telematico_catalog_snapshot.json",
            "TELEMATICO_CATALOG_SOURCES_REPOSITORY_DB": f"{base}/intelligence/telematico_catalog_sources_repository.json",
            "TELEMATICO_METHODS_REPOSITORY_DB": f"{base}/intelligence/telematico_methods_repository.json",
            "TELEMATICO_MONITORING_REPOSITORY_DB": f"{base}/intelligence/telematico_monitoring_repository.json",
            "TELEMATICO_REPOSITORY_JSON": f"{base}/intelligence/telematico_repository.json",
            "TELEMATICO_RULES_REPOSITORY_DB": f"{base}/intelligence/telematico_rules_repository.json",
            "TELEMATICO_SOURCES_REPOSITORY_DB": f"{base}/intelligence/telematico_sources_repository.json",
            "TELEMATICO_WIZARD_SECTIONS_REPOSITORY_DB": f"{base}/intelligence/telematico_wizard_sections_repository.json",
            "TELEMATICO_WSDL_MODULES_REPOSITORY_DB": f"{base}/intelligence/telematico_wsdl_modules_repository.json",
            "TELEMATICO_XSD_CHANNELS_REPOSITORY_DB": f"{base}/intelligence/telematico_xsd_channels_repository.json",
            "NORMATIVE_TABLES_DB": f"{base}/intelligence/tabelle_normative.json",
            "GIURISPRUDENZA_DB": f"{base}/intelligence/giurisprudenza.json",
            "LEGAL_SKILLS_DIR": f"{base}/intelligence/legal_skills",
            "LEGAL_SKILLS_PATHWAYS_DB": f"{base}/intelligence/legal_skills/pathway_progress.json",
            "LEGAL_SKILLS_PROFILE_DB": f"{base}/intelligence/legal_skills/profile.json",
            "LEGAL_SKILLS_RUNS_DB": f"{base}/intelligence/legal_skills/runs.json",
            "LEGAL_SKILLS_SCHEDULED_DB": f"{base}/intelligence/legal_skills/scheduled.json",
            "WORKFLOW_AGENTS_RUNS_DB": f"{base}/intelligence/workflow_agents/runs.json",
            "WORKFLOW_AGENTS_METRICS_DB": f"{base}/intelligence/workflow_agents/metrics.json",
            "WORKFLOW_AGENTS_ACTIONS_DB": f"{base}/intelligence/workflow_agents/actions.json",
            "WORKSPACE_INTELLIGENCE_DB": f"{base}/intelligence/workspace_intelligence.json",
            "PDP_PENALE_DB": f"{base}/penale/pdp_penale.db",
            "TELEMATICO_DB": f"{base}/telematico/workflow.db",
            "LOCAL_AI_DB": f"{base}/intelligence/local_ai.db",
            "LOCAL_AI_MODELS_DIR": f"{base}/intelligence/models",
            "VALIDATION_RUNS_DB": f"{base}/intelligence/validation_runs.json",
            "REDACTION_ASSISTANT_DB": f"{base}/intelligence/assistente_redazionale.json",
            "CONFIG_STUDIO_DB": f"{base}/config/studio.json",
            "STUDIO_CONFIG": f"{base}/config/studio.json",
            "STORAGE_CONFIG": f"{base}/config/storage.json",
            "STUDIO_LOCAL_PACK_DB": f"{base}/config/studio_local_pack.json",
            "STUDIO_DB": f"{base}/studio.db",
            # Percorsi aggiuntivi necessari per isolamento tenant completo
            "NOTE_FALDONE_DB":   f"{base}/clienti/note_faldone.json",
            "EMAIL_CASELLA_DB":  f"{base}/email/casella.json",
            "EMAIL_ORDINARIA_DB": f"{base}/email/ordinaria.json",
            "PREVENTIVI_DB":     f"{base}/preventivi/preventivi.json",
            "PREVENTIVI_REPOSITORY_DB": f"{base}/preventivi/preventivi_repository.json",
            "PREVENTIVI_WORKFLOW_STATES_DB": f"{base}/preventivi/preventivi_workflow_states.json",
            "PREVENTIVI_FIELD_MAP_DB": f"{base}/preventivi/preventivi_field_map.json",
            "PREVENTIVI_RULES_DB": f"{base}/preventivi/preventivi_rules.json",
            "TERMINI_PROCESSUALI_DB": f"{base}/scadenziario/termini_processuali.json",
            "SOGGETTI_DB":       f"{base}/soggetti/anagrafica.json",
            "SOGGETTI_PARTI_DB": f"{base}/soggetti/parti.json",
            "TEMPLATE_REPOSITORY_DB": f"{base}/template_atti/template_repository.json",
        }

    def build_user_directory(
        self,
        *,
        secret_key: str = "",
        reconcile_storage: bool = True,
    ) -> Dict[str, Any]:
        from pct.auth import GestioneUtenti
        import sqlite3

        from pct.core_storage_backend import build_core_storage_backend

        users: Dict[str, Dict[str, Any]] = {}
        emails: Dict[str, Dict[str, Any]] = {}
        conflicts: list[dict[str, str]] = []

        for studio in self.lista():
            slug = str(studio.slug or "").strip().lower()
            if not slug:
                continue
            if reconcile_storage:
                self.reconcile_storage_aliases(slug)
            paths = self.percorsi_dati(slug, reconcile_aliases=reconcile_storage)
            studio_db = None
            try:
                studio_db = build_core_storage_backend(studio.database, studio_db_path=paths["STUDIO_DB"])
            except (OSError, sqlite3.Error):
                studio_db = None
            try:
                manager = GestioneUtenti(
                    db_path=paths["AUTH_DB"],
                    audit_path=paths["AUDIT_DB"],
                    secret_key=secret_key,
                    crea_admin_se_vuoto=False,
                    studio_db=studio_db,
                    tenant_slug_context=slug,
                )
            except (OSError, sqlite3.Error):
                manager = GestioneUtenti(
                    db_path=paths["AUTH_DB"],
                    audit_path=paths["AUDIT_DB"],
                    secret_key=secret_key,
                    crea_admin_se_vuoto=False,
                    studio_db=None,
                    tenant_slug_context=slug,
                )
            for user in manager.lista():
                if str(getattr(user.ruolo, "value", user.ruolo) or "").strip().upper() == "SUPERADMIN":
                    conflicts.append(
                        {
                            "kind": "invalid-superadmin-in-tenant",
                            "key": str(user.username or "").strip().lower(),
                            "tenant_slug": slug,
                            "existing_tenant_slug": "",
                        }
                    )
                    continue
                tenant_slug = str(user.tenant_slug or slug).strip().lower()
                entry = {
                    "user_id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "tenant_id": studio.id,
                    "tenant_slug": tenant_slug,
                    "tenant_storage_key": str(getattr(studio, "storage_key", "") or "").strip(),
                    "studio_nome": studio.nome,
                    "auth_db": paths["AUTH_DB"],
                    "audit_db": paths["AUDIT_DB"],
                    "ruolo": str(getattr(user.ruolo, "value", user.ruolo)),
                    "attivo": bool(user.attivo),
                }
                username_key = str(user.username or "").strip().lower()
                if username_key:
                    previous = users.get(username_key)
                    if previous and previous.get("tenant_slug") != tenant_slug:
                        conflicts.append(
                            {
                                "kind": "username",
                                "key": username_key,
                                "tenant_slug": tenant_slug,
                                "existing_tenant_slug": str(previous.get("tenant_slug", "")),
                            }
                        )
                    else:
                        users[username_key] = entry

                email_key = str(user.email or "").strip().lower()
                if email_key:
                    previous = emails.get(email_key)
                    if previous and previous.get("tenant_slug") != tenant_slug:
                        conflicts.append(
                            {
                                "kind": "email",
                                "key": email_key,
                                "tenant_slug": tenant_slug,
                                "existing_tenant_slug": str(previous.get("tenant_slug", "")),
                            }
                        )
                    else:
                        emails[email_key] = entry

        return {
            "generated_at": datetime.now().isoformat(),
            "users": users,
            "emails": emails,
            "conflicts": conflicts,
        }

    def sync_user_directory(
        self,
        *,
        secret_key: str = "",
        reconcile_storage: bool = True,
    ) -> Dict[str, Any]:
        payload = self.build_user_directory(
            secret_key=secret_key,
            reconcile_storage=reconcile_storage,
        )
        path = self._tenant_user_directory_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return payload

    def repair_studio_runtime(
        self,
        slug: str,
        *,
        secret_key: str = "",
        reconcile_storage: bool = True,
    ) -> Dict[str, Any]:
        slug_norm = str(slug or "").strip().lower()
        studio = self.get(slug_norm)
        if not studio:
            return {
                "ok": False,
                "slug": slug_norm,
                "errors": ["Studio non trovato."],
                "warnings": [],
                "repairs": [],
            }

        report: Dict[str, Any] = {
            "ok": True,
            "slug": slug_norm,
            "studio": studio.nome,
            "errors": [],
            "warnings": [],
            "repairs": [],
            "users_checked": 0,
            "users_repaired": 0,
            "directory_entries": 0,
            "directory_mismatches": 0,
            "sqlite_quick_check": "",
            "storage_manifest": {},
        }

        def _append_error(message: str) -> None:
            report["ok"] = False
            report.setdefault("errors", []).append(message)

        def _auth_json_mismatches(path: Path) -> int:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return 0
            rows = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else []
            mismatches = 0
            for row in rows:
                if not isinstance(row, dict):
                    continue
                ruolo = str(row.get("ruolo") or "").strip().upper()
                if ruolo == "SUPERADMIN":
                    continue
                if str(row.get("tenant_slug") or "").strip().lower() != slug_norm:
                    mismatches += 1
            return mismatches

        try:
            if reconcile_storage:
                self.reconcile_storage_aliases(slug_norm)
                report["repairs"].append("Alias e cartelle dati dello studio riallineati.")
        except Exception as exc:  # noqa: BLE001 - azione superadmin best effort con report
            _append_error(f"Riallineamento cartelle non completato: {exc}")

        try:
            baseline = self._ensure_runtime_baseline(slug_norm, force=True)
            report["runtime_baseline"] = baseline
            if baseline.get("ok"):
                report["repairs"].append("Struttura dati dello studio verificata e riallineata.")
            else:
                _append_error("Struttura dati dello studio non completa.")
        except Exception as exc:  # noqa: BLE001 - risposta controllata per superadmin
            _append_error(f"Verifica struttura dati non completata: {exc}")

        paths = self.percorsi_dati(slug_norm, reconcile_aliases=False)
        auth_path = Path(str(paths.get("AUTH_DB") or ""))
        before_mismatches = _auth_json_mismatches(auth_path)

        studio_db = None
        try:
            from pct.core_storage_backend import build_core_storage_backend

            studio_db = build_core_storage_backend(
                studio.database,
                studio_db_path=paths["STUDIO_DB"],
            )
        except (OSError, sqlite3.Error) as exc:
            report["warnings"].append(f"Archivio SQL non disponibile durante la riparazione utenti: {exc}")

        try:
            from pct.auth import GestioneUtenti

            manager = GestioneUtenti(
                db_path=paths["AUTH_DB"],
                audit_path=paths["AUDIT_DB"],
                secret_key=secret_key,
                crea_admin_se_vuoto=False,
                studio_db=studio_db,
                tenant_slug_context=slug_norm,
            )
            users = manager.lista()
            report["users_checked"] = len(users)
            after_mismatches = _auth_json_mismatches(auth_path)
            report["users_repaired"] = max(before_mismatches - after_mismatches, 0)
            if after_mismatches:
                _append_error("Restano utenti dello studio con appartenenza non coerente.")
            elif before_mismatches:
                report["repairs"].append("Appartenenza utenti dello studio corretta.")
        except Exception as exc:  # noqa: BLE001 - risposta controllata per superadmin
            _append_error(f"Riparazione utenti non completata: {exc}")

        try:
            directory = self.sync_user_directory(
                secret_key=secret_key,
                reconcile_storage=False,
            )
            entries = []
            for section in ("users", "emails"):
                block = directory.get(section, {})
                if isinstance(block, dict):
                    entries.extend(
                        entry
                        for entry in block.values()
                        if isinstance(entry, dict)
                        and (
                            str(entry.get("tenant_slug") or "").strip().lower() == slug_norm
                            or str(entry.get("tenant_id") or "").strip() == str(studio.id or "").strip()
                            or str(entry.get("tenant_storage_key") or "").strip() == str(studio.storage_key or "").strip()
                        )
                    )
            report["directory_entries"] = len(entries)
            report["directory_mismatches"] = sum(
                1 for entry in entries
                if str(entry.get("tenant_slug") or "").strip().lower() != slug_norm
            )
            if report["directory_mismatches"]:
                _append_error("Indice utenti dello studio non coerente dopo la rigenerazione.")
            else:
                report["repairs"].append("Indice utenti dello studio rigenerato.")
        except Exception as exc:  # noqa: BLE001 - risposta controllata per superadmin
            _append_error(f"Rigenerazione indice utenti non completata: {exc}")

        try:
            db_path = Path(str(paths.get("STUDIO_DB") or ""))
            if db_path.exists():
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    row = conn.execute("PRAGMA quick_check").fetchone()
                    report["sqlite_quick_check"] = str(row[0] if row else "")
                finally:
                    conn.close()
                if report["sqlite_quick_check"].lower() != "ok":
                    _append_error("Controllo SQLite dello studio non riuscito.")
            elif studio.database.is_sqlite:
                _append_error("studio.db dello studio non trovato.")
        except sqlite3.Error as exc:
            _append_error(f"Controllo SQLite non completato: {exc}")

        try:
            report["storage_manifest"] = self.storage_manifest(slug_norm, reconcile_aliases=False)
        except Exception as exc:  # noqa: BLE001 - report informativo
            report["warnings"].append(f"Manifest storage non disponibile: {exc}")

        return report

    def storage_manifest(self, slug: str, *, reconcile_aliases: bool = True) -> Dict[str, Any]:
        studio = self.get(slug)
        if not studio:
            return {}
        db = studio.database
        paths = self.percorsi_dati(slug, reconcile_aliases=reconcile_aliases)
        info = DB_MODE_INFO.get(db.normalized_mode, {})
        activation_state = "active"
        sqlite_ready = False
        if db.is_sqlite:
            sqlite_path = Path(paths["STUDIO_DB"])
            if sqlite_path.exists() and sqlite_path.is_file():
                try:
                    conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
                    try:
                        quick_check = conn.execute("PRAGMA quick_check").fetchone()
                        tables = {
                            str(row[0])
                            for row in conn.execute(
                                "SELECT name FROM sqlite_master WHERE type='table'"
                            ).fetchall()
                        }
                        sqlite_ready = bool(
                            quick_check
                            and str(quick_check[0]).lower() == "ok"
                            and {"clienti", "fascicoli"}.issubset(tables)
                        )
                    finally:
                        conn.close()
                except sqlite3.Error:
                    sqlite_ready = False
            activation_state = "active" if sqlite_ready else "local-pending"
        if db.normalized_mode == DbMode.POSTGRESQL:
            if db.effective_runtime_kind == "postgresql":
                activation_state = "active"
            elif db.connessione_ok:
                activation_state = "external-ready"
            else:
                activation_state = "external-pending"
        elif db.normalized_mode == DbMode.MYSQL:
            activation_state = "external-tested" if db.connessione_ok else "external-pending"

        return {
            "slug": slug,
            "selected_mode": db.normalized_mode,
            "runtime_kind": db.runtime_kind,
            "effective_runtime_kind": db.effective_runtime_kind,
            "external_sql_configured": db.is_external_sql,
            "activation_state": activation_state,
            "nome": info.get("nome", db.normalized_mode),
            "data_dir": str(self._data_dir(slug)),
            "json_root": str(self._data_dir(slug)),
            "studio_db_path": paths["STUDIO_DB"],
            "connection_url_safe": db.connection_url_safe,
            "connessione_ok": bool(sqlite_ready) if db.is_sqlite else bool(db.connessione_ok),
            "core_runtime_enabled": bool(sqlite_ready) if db.is_sqlite else bool(db.core_runtime_enabled),
            "ultimo_test": db.ultimo_test,
            "errore_connessione": "" if db.is_sqlite and sqlite_ready else db.errore_connessione,
            "last_migration_report": db.last_migration_report,
            "last_migration_at": db.last_migration_at,
        }

    def _scrivi_storage_manifest(self, slug: str, studio: Optional[StudioLegale] = None) -> None:
        studio = studio or self.get(slug)
        if not studio:
            return
        manifest_path = Path(self.percorsi_dati(slug, reconcile_aliases=False)["STORAGE_CONFIG"])
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps(self.storage_manifest(slug, reconcile_aliases=False), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def provision_storage_backend(
        self,
        slug: str,
        *,
        migrate_existing: bool = False,
        activate_external: bool = False,
        secret_key: str = "",
    ) -> Dict[str, Any]:
        studio = self.get(slug)
        if not studio:
            raise ValueError("Studio non trovato")

        self._inizializza_directory(slug)
        paths = self.percorsi_dati(slug)
        db = studio.database
        payload: Dict[str, Any] = {
            "ok": True,
            "mode": db.normalized_mode,
            "migrated": False,
            "studio_db_path": paths["STUDIO_DB"],
            "effective_runtime_kind": db.effective_runtime_kind,
        }

        if db.is_sqlite:
            if migrate_existing:
                from pct.storage_migration_full import migrate_full_storage_to_sqlite

                report = migrate_full_storage_to_sqlite(
                    paths=paths,
                    tenant_slug=slug,
                    database_config=db,
                )
                core = dict(report.get("core") or {})
                payload["migrated"] = bool(report.get("success"))
                payload["migration_report"] = report
                payload["migration_report_path"] = report.get("report_path", "")
                payload["migration_errors"] = list(core.get("errori") or [])
                payload["migration_warnings"] = list(core.get("avvisi") or [])
                payload["migration_records"] = dict(core.get("record_migrati") or {})
                if not report.get("success"):
                    payload["ok"] = False
                    payload["error"] = (
                        "Migrazione SQLite bloccata: correggere i domini non allineati "
                        "prima di attivare il backend dello studio."
                    )

            from pct.storage import StudioDB

            studio_db = StudioDB.get(paths["STUDIO_DB"])
            from pct.fascicoli_clienti_index import prepare_sqlite_client_index

            payload['client_case_catalog_changed'] = prepare_sqlite_client_index(
                paths['STUDIO_DB'], self._data_dir(slug) / 'backup' / 'fascicoli-clienti-index')
            from pct.document_intelligence.preparation import prepare_document_ai_schema

            payload['document_ai_schema_changed'] = prepare_document_ai_schema(
                studio_db, paths['FASCICOLI_DB'],
                backup_dir=self._data_dir(slug) / 'backup' / 'document-ai-schema')
            from pct.calendar_query_preparation import prepare_calendar_query_catalog

            payload['calendar_query_catalog_changed'] = prepare_calendar_query_catalog(
                studio_db, tenant=slug, backup_dir=self._data_dir(slug) / 'backup' / 'calendar-query-index')
            from web.services.email_storage_runtime import prepare_empty_sql_mailboxes

            payload['mailbox_preparation'] = prepare_empty_sql_mailboxes(studio_db, slug, paths, 'sqlite')
            payload["sqlite_ready"] = bool(studio_db.db_path.exists()) and (
                not migrate_existing or bool(payload.get("migrated"))
            )
            self._scrivi_storage_manifest(slug, studio)
            return payload

        if db.normalized_mode == DbMode.POSTGRESQL:
            if not db.connessione_ok:
                test_result = self.testa_connessione(slug)
                studio = self.get(slug)
                db = studio.database if studio else db
                payload["connection_test"] = test_result
                if not test_result.get("ok"):
                    payload["ok"] = False
                    payload["error"] = test_result.get("messaggio") or "Connessione PostgreSQL non disponibile"
                    self._scrivi_storage_manifest(slug, studio)
                    return payload

            from pct.storage_migration_full import migrate_full_storage_to_postgres
            from pct.storage import StudioDB

            # Chiude eventuali handle SQLite del thread corrente prima del
            # cutover verso PostgreSQL, cosi' il secondo stadio non trova
            # studio.db bloccato da una migrazione precedente.
            try:
                StudioDB.get(paths["STUDIO_DB"]).chiudi()
            except Exception:
                pass

            if migrate_existing:
                report = migrate_full_storage_to_postgres(
                    paths=paths,
                    database_config=db,
                    secret_key=secret_key,
                    tenant_slug=slug,
                )
                payload["migrated"] = bool(report.get("success"))
                payload["migration_report"] = report
                payload["migration_report_path"] = report.get("report_path", "")
                payload["consistency"] = (report.get("core") or {}).get("consistency", {})
                if not report.get("success"):
                    payload["ok"] = False

            if payload.get('ok', True):
                from pct.fascicoli_clienti_index import install_client_index
                from pct.postgres_runtime_support import database_config_to_dsn
                from pct.storage_postgres import PostgresStudioDB

                # Riusa l'inizializzazione core nativa nel comando amministrativo,
                # prima di attivare l'archivio; non inizializza dalle GET.
                postgres_store = PostgresStudioDB.get(database_config_to_dsn(db))
                try:
                    with postgres_store.raw_conn:
                        payload['client_case_catalog_changed'] = install_client_index(
                            postgres_store.conn, postgres=True)
                    from pct.document_intelligence.preparation import prepare_document_ai_schema
                    payload['document_ai_schema_changed'] = prepare_document_ai_schema(
                        postgres_store, paths['FASCICOLI_DB'])
                    from pct.calendar_query_preparation import prepare_calendar_query_catalog

                    payload['calendar_query_catalog_changed'] = prepare_calendar_query_catalog(
                        postgres_store, tenant=slug, backup_dir=self._data_dir(slug) / 'backup' / 'calendar-query-index')
                    from web.services.email_storage_runtime import prepare_empty_sql_mailboxes

                    payload['mailbox_preparation'] = prepare_empty_sql_mailboxes(postgres_store, slug, paths, 'postgresql')
                    from pct.template_atti_preparation import prepare_catalog

                    payload['template_catalog_preparation'] = prepare_catalog(
                        paths['TEMPLATE_ATTI_DB'], postgres_dsn=database_config_to_dsn(db),
                        backup_dir=self._data_dir(slug) / 'backup' / 'template-catalog-postgres',
                        writers_drained=True)
                finally:
                    postgres_store.chiudi()

            if activate_external and payload.get("ok", True):
                db.core_runtime_enabled = True
                db.last_migration_at = datetime.now().isoformat()
                if payload.get("migration_report_path"):
                    db.last_migration_report = payload["migration_report_path"]
                studio = self.aggiorna_db_config(slug, db) or studio
                payload["effective_runtime_kind"] = "postgresql"
                payload["activated"] = True
            else:
                payload["activated"] = False

            self._scrivi_storage_manifest(slug, studio)
            return payload

        self._scrivi_storage_manifest(slug, studio)
        return payload

    # ---- Helper

    @staticmethod
    def _normalizza_slug(slug: str) -> str:
        return slug.lower().strip().replace(" ", "-")

    @staticmethod
    def _slug_valido(slug: str) -> bool:
        return bool(re.match(r'^[a-z0-9][a-z0-9\-]{1,48}[a-z0-9]$', slug))
