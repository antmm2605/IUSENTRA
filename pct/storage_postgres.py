"""Backend PostgreSQL compatibile con i repository core tenant-aware.

Questo modulo chiude il percorso R/W reale per i domini core che oggi
parlano con l'astrazione ``studio_db``:

- utenti
- audit
- clienti
- fascicoli
- agenda
- scadenziario
- timesheet

L'obiettivo non e' introdurre un ORM nuovo, ma fornire un backend piccolo e
governabile che esponga le stesse primitive usate dai repository legacy:

- ``conn.execute(...)``
- ``carica_tabella(table)``
- ``salva_tabella(table, rows, inserter)``
- ``ha_dati(table)``
"""

from __future__ import annotations


import json
import re
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import psycopg2
import psycopg2.extras

from pct.email_mailbox_repository import DDL as _EMAIL_MAILBOX_DDL
from pct.tracking_passivo_sql import SCHEMA as _TRACKING_PROPOSALS_SCHEMA


CORE_POSTGRES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS _meta (
    chiave TEXT PRIMARY KEY,
    valore TEXT
);

CREATE TABLE IF NOT EXISTS clienti (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL DEFAULT 'PERSONA_FISICA',
    stato TEXT NOT NULL DEFAULT 'ATTIVO',
    cognome TEXT,
    nome TEXT,
    ragione_sociale TEXT,
    codice_fiscale TEXT,
    partita_iva TEXT,
    email TEXT,
    telefono TEXT,
    note TEXT,
    creato_il TEXT,
    modificato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS fascicoli (
    id TEXT PRIMARY KEY,
    numero TEXT UNIQUE,
    titolo TEXT,
    tipo TEXT NOT NULL DEFAULT 'CIVILE',
    stato TEXT NOT NULL DEFAULT 'APERTO',
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    nome_cliente TEXT,
    tribunale TEXT,
    sezione TEXT,
    giudice TEXT,
    numero_rg TEXT,
    anno_rg TEXT,
    controparte TEXT,
    avvocato_referente TEXT,
    avvocato_dominus TEXT,
    data_apertura TEXT,
    data_chiusura TEXT,
    oggetto TEXT,
    note TEXT,
    creato_il TEXT,
    modificato_il TEXT,
    attivita_json TEXT DEFAULT '[]',
    documenti_json TEXT DEFAULT '[]',
    scadenze_json TEXT DEFAULT '[]',
    profilo_deposito_json TEXT DEFAULT '{}',
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS soggetti (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL DEFAULT 'PERSONA_FISICA',
    nome TEXT,
    cognome TEXT,
    ragione_sociale TEXT,
    codice_fiscale TEXT,
    partita_iva TEXT,
    qualifica TEXT,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    email TEXT,
    telefono TEXT,
    creato_il TEXT,
    modificato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS soggetti_parti (
    id TEXT PRIMARY KEY,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE CASCADE,
    id_soggetto TEXT REFERENCES soggetti(id) ON DELETE CASCADE,
    ruolo TEXT NOT NULL DEFAULT 'ALTRO',
    note TEXT,
    data_aggiunta TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS appuntamenti (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL DEFAULT 'CONSULTAZIONE',
    stato TEXT NOT NULL DEFAULT 'PROGRAMMATO',
    titolo TEXT NOT NULL,
    data_ora TEXT NOT NULL,
    durata_minuti INTEGER DEFAULT 60,
    luogo TEXT,
    descrizione TEXT,
    cliente TEXT,
    cf_cliente TEXT,
    procedimento TEXT,
    tribunale TEXT,
    note TEXT,
    creato_il TEXT,
    modificato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS scadenze (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    stato TEXT NOT NULL DEFAULT 'APERTO',
    titolo TEXT NOT NULL,
    data_scadenza TEXT NOT NULL,
    priorita TEXT DEFAULT 'MEDIA',
    perentorio INTEGER DEFAULT 0,
    note TEXT,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE CASCADE,
    id_appuntamento TEXT REFERENCES appuntamenti(id) ON DELETE SET NULL,
    id_utente TEXT,
    giorni_preavviso TEXT DEFAULT '[]',
    avvisi_inviati TEXT DEFAULT '[]',
    completata_il TEXT,
    creato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS utenti (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    email TEXT,
    nome_completo TEXT,
    ruolo TEXT NOT NULL DEFAULT 'SEGRETERIA',
    password_hash TEXT NOT NULL,
    attivo INTEGER DEFAULT 1,
    must_change_password INTEGER DEFAULT 0,
    permessi_extra TEXT DEFAULT '[]',
    permessi_negati TEXT DEFAULT '[]',
    creato_il TEXT,
    ultimo_accesso TEXT,
    tenant_slug TEXT DEFAULT '',
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    id_utente TEXT,
    username TEXT,
    azione TEXT NOT NULL,
    risorsa_tipo TEXT,
    risorsa_id TEXT,
    dettagli TEXT,
    ip TEXT,
    esito TEXT DEFAULT 'OK',
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS timesheet_entries (
    id TEXT PRIMARY KEY,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    id_utente TEXT,
    username TEXT,
    data_attivita TEXT NOT NULL,
    descrizione TEXT NOT NULL,
    minuti INTEGER NOT NULL DEFAULT 0,
    valore_unitario REAL NOT NULL DEFAULT 0,
    fatturabile INTEGER DEFAULT 1,
    stato TEXT NOT NULL DEFAULT 'APERTO',
    origine TEXT DEFAULT '',
    creato_il TEXT,
    modificato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS time_tracking_timers (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    username TEXT,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    activity_type TEXT NOT NULL DEFAULT 'other',
    description TEXT,
    started_at TEXT NOT NULL,
    paused_at TEXT,
    ended_at TEXT,
    elapsed_seconds INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    timesheet_entry_id TEXT REFERENCES timesheet_entries(id) ON DELETE SET NULL,
    created_at TEXT,
    updated_at TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS preventivi_records (
    preventivo_id TEXT PRIMARY KEY,
    numero TEXT NOT NULL,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    data_emissione TEXT NOT NULL,
    data_scadenza TEXT,
    oggetto TEXT NOT NULL DEFAULT '',
    stato TEXT NOT NULL DEFAULT 'BOZZA',
    workflow_channel TEXT NOT NULL DEFAULT 'STUDIO',
    tipo_compenso TEXT NOT NULL DEFAULT '',
    tipo_procedimento TEXT NOT NULL DEFAULT '',
    area_pratica TEXT NOT NULL DEFAULT '',
    id_pratica TEXT NOT NULL DEFAULT '',
    procedura_operativa_codice TEXT NOT NULL DEFAULT '',
    procedura_operativa_nome TEXT NOT NULL DEFAULT '',
    canale_operativo TEXT NOT NULL DEFAULT '',
    registro_operativo TEXT NOT NULL DEFAULT '',
    classificazioni_tassonomiche_json TEXT NOT NULL DEFAULT '[]',
    criterio_arrotondamento_orario TEXT NOT NULL DEFAULT '',
    minuti_stimati INTEGER NOT NULL DEFAULT 0,
    ore_fatturabili_calcolate DOUBLE PRECISION NOT NULL DEFAULT 0,
    compenso_orario_base DOUBLE PRECISION NOT NULL DEFAULT 0,
    massimale_ore DOUBLE PRECISION NOT NULL DEFAULT 0,
    soglia_preapprovazione_ore DOUBLE PRECISION NOT NULL DEFAULT 0,
    warning_compenso_orario_json TEXT NOT NULL DEFAULT '[]',
    totale DOUBLE PRECISION NOT NULL DEFAULT 0,
    accettato_il TEXT,
    id_preventivo_precedente TEXT NOT NULL DEFAULT '',
    token_portale TEXT NOT NULL DEFAULT '',
    creato_il TEXT,
    profilo_deposito_json TEXT NOT NULL DEFAULT '{}',
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS conferimenti_records (
    conferimento_id TEXT PRIMARY KEY,
    numero TEXT NOT NULL,
    id_preventivo TEXT NOT NULL DEFAULT '',
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    data_incarico TEXT NOT NULL,
    oggetto TEXT NOT NULL DEFAULT '',
    stato TEXT NOT NULL DEFAULT 'ATTIVO',
    workflow_channel TEXT NOT NULL DEFAULT 'STUDIO',
    tipo_compenso TEXT NOT NULL DEFAULT '',
    tipo_procedimento TEXT NOT NULL DEFAULT '',
    area_pratica TEXT NOT NULL DEFAULT '',
    id_pratica TEXT NOT NULL DEFAULT '',
    procedura_operativa_codice TEXT NOT NULL DEFAULT '',
    procedura_operativa_nome TEXT NOT NULL DEFAULT '',
    canale_operativo TEXT NOT NULL DEFAULT '',
    registro_operativo TEXT NOT NULL DEFAULT '',
    classificazioni_tassonomiche_json TEXT NOT NULL DEFAULT '[]',
    criterio_arrotondamento_orario TEXT NOT NULL DEFAULT '',
    massimale_ore DOUBLE PRECISION NOT NULL DEFAULT 0,
    soglia_preapprovazione_ore DOUBLE PRECISION NOT NULL DEFAULT 0,
    warning_compenso_orario_json TEXT NOT NULL DEFAULT '[]',
    compenso_pattuito DOUBLE PRECISION NOT NULL DEFAULT 0,
    firma_cliente_eseguita INTEGER NOT NULL DEFAULT 0,
    fascicolo_aperto_il TEXT,
    profilo_deposito_json TEXT NOT NULL DEFAULT '{}',
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS parcelle (
    id TEXT PRIMARY KEY,
    numero TEXT NOT NULL,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    data_emissione TEXT NOT NULL,
    data_scadenza TEXT,
    stato TEXT NOT NULL DEFAULT 'BOZZA',
    totale DOUBLE PRECISION NOT NULL DEFAULT 0,
    imponibile DOUBLE PRECISION NOT NULL DEFAULT 0,
    origine TEXT NOT NULL DEFAULT '',
    id_preventivo TEXT NOT NULL DEFAULT '',
    id_pratica TEXT NOT NULL DEFAULT '',
    area_pratica TEXT NOT NULL DEFAULT '',
    procedura_operativa_codice TEXT NOT NULL DEFAULT '',
    procedura_operativa_nome TEXT NOT NULL DEFAULT '',
    canale_operativo TEXT NOT NULL DEFAULT '',
    registro_operativo TEXT NOT NULL DEFAULT '',
    tipo_compenso TEXT NOT NULL DEFAULT '',
    tipo_procedimento TEXT NOT NULL DEFAULT '',
    valore_controversia DOUBLE PRECISION NOT NULL DEFAULT 0,
    complessita TEXT NOT NULL DEFAULT '',
    data_pagamento TEXT,
    metodo_pagamento TEXT,
    creato_da TEXT NOT NULL DEFAULT '',
    creato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS payment_links (
    id TEXT PRIMARY KEY,
    token TEXT NOT NULL UNIQUE,
    id_parcella TEXT NOT NULL DEFAULT '',
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    importo DOUBLE PRECISION NOT NULL DEFAULT 0,
    valuta TEXT NOT NULL DEFAULT 'EUR',
    stato TEXT NOT NULL DEFAULT 'ATTESO',
    provider_usato TEXT NOT NULL DEFAULT '',
    provider_tx_id TEXT NOT NULL DEFAULT '',
    creato_il TEXT,
    scade_il TEXT,
    pagato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS payment_config (
    config_id TEXT PRIMARY KEY,
    provider_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS settings_config (
    section TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'config_studio',
    secret_fields_json TEXT NOT NULL DEFAULT '[]',
    dati_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS messaggi (
    id TEXT PRIMARY KEY,
    canale TEXT NOT NULL DEFAULT 'EMAIL',
    stato TEXT NOT NULL DEFAULT 'BOZZA',
    oggetto TEXT,
    corpo TEXT,
    email_destinatario TEXT,
    telefono_destinatario TEXT,
    id_cliente TEXT REFERENCES clienti(id) ON DELETE SET NULL,
    id_fascicolo TEXT REFERENCES fascicoli(id) ON DELETE SET NULL,
    tipo_automazione TEXT,
    inviato_il TEXT,
    errore_invio TEXT,
    creato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS moduli_dati (
    nome TEXT PRIMARY KEY,
    percorso TEXT NOT NULL,
    storage_kind TEXT NOT NULL DEFAULT 'json',
    inizializzato_il TEXT,
    payload_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS moduli_json_records (
    modulo TEXT NOT NULL,
    record_key TEXT NOT NULL,
    record_index INTEGER NOT NULL DEFAULT 0,
    record_kind TEXT NOT NULL DEFAULT 'dict',
    payload_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (modulo, record_key),
    FOREIGN KEY (modulo) REFERENCES moduli_dati(nome) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS privacy_trattamenti (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    finalita TEXT,
    categoria_dati TEXT,
    base_giuridica TEXT,
    soggetti_interessati TEXT,
    destinatari TEXT,
    trasferimento_extra_ue INTEGER DEFAULT 0,
    paese_destinazione TEXT,
    termine_conservazione TEXT,
    misure_sicurezza TEXT,
    responsabile TEXT,
    attivo INTEGER DEFAULT 1,
    note TEXT,
    creato_il TEXT,
    modificato_il TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS notifiche_log (
    id BIGSERIAL PRIMARY KEY,
    timestamp TEXT,
    tipo TEXT,
    cliente TEXT,
    numero TEXT,
    utente TEXT,
    esito_json TEXT DEFAULT '{}',
    payload_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS backup_config (
    chiave TEXT PRIMARY KEY,
    valore TEXT,
    payload_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS backup_records (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    tipo TEXT NOT NULL,
    stato TEXT NOT NULL,
    percorso_file TEXT,
    hash_file TEXT,
    dimensione_bytes INTEGER DEFAULT 0,
    num_file INTEGER DEFAULT 0,
    componenti_json TEXT DEFAULT '[]',
    cifrato INTEGER DEFAULT 0,
    nota TEXT,
    errore TEXT,
    backup_base_id TEXT,
    dati_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS transactional_outbox (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    aggregate_version INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    actor_id TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    causation_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    processed_at TEXT,
    last_error TEXT
);

CREATE INDEX IF NOT EXISTS idx_clienti_cf ON clienti(codice_fiscale);
CREATE INDEX IF NOT EXISTS idx_fascicoli_cliente ON fascicoli(id_cliente);
CREATE INDEX IF NOT EXISTS idx_fascicoli_stato ON fascicoli(stato);
CREATE INDEX IF NOT EXISTS idx_soggetti_cliente ON soggetti(id_cliente);
CREATE INDEX IF NOT EXISTS idx_soggetti_cf ON soggetti(codice_fiscale);
CREATE INDEX IF NOT EXISTS idx_soggetti_parti_fascicolo ON soggetti_parti(id_fascicolo);
CREATE INDEX IF NOT EXISTS idx_soggetti_parti_soggetto ON soggetti_parti(id_soggetto);
CREATE INDEX IF NOT EXISTS idx_appuntamenti_data ON appuntamenti(data_ora);
CREATE INDEX IF NOT EXISTS idx_scadenze_data ON scadenze(data_scadenza);
CREATE INDEX IF NOT EXISTS idx_scadenze_fascicolo ON scadenze(id_fascicolo);
CREATE INDEX IF NOT EXISTS idx_utenti_ruolo ON utenti(ruolo);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_timesheet_fascicolo ON timesheet_entries(id_fascicolo);
CREATE INDEX IF NOT EXISTS idx_timesheet_utente ON timesheet_entries(id_utente);
CREATE INDEX IF NOT EXISTS idx_timesheet_data ON timesheet_entries(data_attivita);
CREATE INDEX IF NOT EXISTS idx_time_tracking_user_status ON time_tracking_timers(user_id, status);
CREATE INDEX IF NOT EXISTS idx_time_tracking_fascicolo ON time_tracking_timers(id_fascicolo);
CREATE INDEX IF NOT EXISTS idx_time_tracking_cliente ON time_tracking_timers(id_cliente);
CREATE INDEX IF NOT EXISTS idx_time_tracking_started ON time_tracking_timers(started_at);
CREATE INDEX IF NOT EXISTS idx_preventivi_records_cliente ON preventivi_records(id_cliente);
CREATE INDEX IF NOT EXISTS idx_preventivi_records_stato ON preventivi_records(stato, data_emissione);
CREATE INDEX IF NOT EXISTS idx_conferimenti_records_cliente ON conferimenti_records(id_cliente);
CREATE INDEX IF NOT EXISTS idx_conferimenti_records_stato ON conferimenti_records(stato, data_incarico);
CREATE INDEX IF NOT EXISTS idx_parcelle_cliente ON parcelle(id_cliente);
CREATE INDEX IF NOT EXISTS idx_parcelle_fascicolo ON parcelle(id_fascicolo);
CREATE INDEX IF NOT EXISTS idx_parcelle_stato ON parcelle(stato, data_emissione);
CREATE INDEX IF NOT EXISTS idx_payment_links_cliente ON payment_links(id_cliente);
CREATE INDEX IF NOT EXISTS idx_payment_links_parcella ON payment_links(id_parcella);
CREATE INDEX IF NOT EXISTS idx_payment_links_stato ON payment_links(stato, creato_il);
CREATE INDEX IF NOT EXISTS idx_settings_config_updated ON settings_config(updated_at);
CREATE INDEX IF NOT EXISTS idx_msg_stato ON messaggi(stato);
CREATE INDEX IF NOT EXISTS idx_msg_canale ON messaggi(canale);
CREATE INDEX IF NOT EXISTS idx_msg_cliente ON messaggi(id_cliente);
CREATE INDEX IF NOT EXISTS idx_moduli_json_records_modulo ON moduli_json_records(modulo);
CREATE INDEX IF NOT EXISTS idx_privacy_attivo ON privacy_trattamenti(attivo);
CREATE INDEX IF NOT EXISTS idx_privacy_nome ON privacy_trattamenti(nome);
CREATE INDEX IF NOT EXISTS idx_notifiche_ts ON notifiche_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_notifiche_tipo ON notifiche_log(tipo);
CREATE INDEX IF NOT EXISTS idx_backup_timestamp ON backup_records(timestamp);
CREATE INDEX IF NOT EXISTS idx_backup_stato ON backup_records(stato);
CREATE INDEX IF NOT EXISTS idx_backup_tipo ON backup_records(tipo);
CREATE INDEX IF NOT EXISTS idx_transactional_outbox_pending ON transactional_outbox(status, available_at);
CREATE INDEX IF NOT EXISTS idx_transactional_outbox_tenant_aggregate ON transactional_outbox(tenant_id, aggregate_type, aggregate_id);
"""

CORE_POSTGRES_SCHEMA_SQL += '\n' + ';\n'.join(_EMAIL_MAILBOX_DDL) + ';\n'
CORE_POSTGRES_SCHEMA_SQL += '\n' + _TRACKING_PROPOSALS_SCHEMA


CORE_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "transactional_outbox": (
        "id",
        "tenant_id",
        "aggregate_type",
        "aggregate_id",
        "aggregate_version",
        "event_type",
        "idempotency_key",
        "actor_id",
        "correlation_id",
        "causation_id",
        "payload_json",
        "status",
        "attempts",
        "available_at",
        "created_at",
        "processed_at",
        "last_error",
    ),
    "clienti": (
        "id",
        "tipo",
        "stato",
        "cognome",
        "nome",
        "ragione_sociale",
        "codice_fiscale",
        "partita_iva",
        "email",
        "telefono",
        "note",
        "creato_il",
        "modificato_il",
        "dati_json",
    ),
    "fascicoli": (
        "id",
        "numero",
        "titolo",
        "tipo",
        "stato",
        "id_cliente",
        "nome_cliente",
        "tribunale",
        "sezione",
        "giudice",
        "numero_rg",
        "anno_rg",
        "controparte",
        "avvocato_referente",
        "avvocato_dominus",
        "data_apertura",
        "data_chiusura",
        "oggetto",
        "note",
        "creato_il",
        "modificato_il",
        "attivita_json",
        "documenti_json",
        "scadenze_json",
        "profilo_deposito_json",
        "dati_json",
    ),
    "soggetti": (
        "id",
        "tipo",
        "nome",
        "cognome",
        "ragione_sociale",
        "codice_fiscale",
        "partita_iva",
        "qualifica",
        "id_cliente",
        "email",
        "telefono",
        "creato_il",
        "modificato_il",
        "dati_json",
    ),
    "soggetti_parti": (
        "id",
        "id_fascicolo",
        "id_soggetto",
        "ruolo",
        "note",
        "data_aggiunta",
        "dati_json",
    ),
    "appuntamenti": (
        "id",
        "tipo",
        "stato",
        "titolo",
        "data_ora",
        "durata_minuti",
        "luogo",
        "descrizione",
        "cliente",
        "cf_cliente",
        "procedimento",
        "tribunale",
        "note",
        "creato_il",
        "modificato_il",
        "dati_json",
    ),
    "scadenze": (
        "id",
        "tipo",
        "stato",
        "titolo",
        "data_scadenza",
        "priorita",
        "perentorio",
        "note",
        "id_fascicolo",
        "id_appuntamento",
        "id_utente",
        "giorni_preavviso",
        "avvisi_inviati",
        "completata_il",
        "creato_il",
        "dati_json",
    ),
    "utenti": (
        "id",
        "username",
        "email",
        "nome_completo",
        "ruolo",
        "password_hash",
        "attivo",
        "must_change_password",
        "permessi_extra",
        "permessi_negati",
        "creato_il",
        "ultimo_accesso",
        "dati_json",
    ),
    "audit_log": (
        "id",
        "timestamp",
        "id_utente",
        "username",
        "azione",
        "risorsa_tipo",
        "risorsa_id",
        "dettagli",
        "ip",
        "esito",
        "dati_json",
    ),
    "timesheet_entries": (
        "id",
        "id_fascicolo",
        "id_cliente",
        "id_utente",
        "username",
        "data_attivita",
        "descrizione",
        "minuti",
        "valore_unitario",
        "fatturabile",
        "stato",
        "origine",
        "creato_il",
        "modificato_il",
        "dati_json",
    ),
    "time_tracking_timers": (
        "id",
        "user_id",
        "username",
        "id_fascicolo",
        "id_cliente",
        "activity_type",
        "description",
        "started_at",
        "paused_at",
        "ended_at",
        "elapsed_seconds",
        "status",
        "timesheet_entry_id",
        "created_at",
        "updated_at",
        "dati_json",
    ),
    "preventivi_records": (
        "preventivo_id",
        "numero",
        "id_cliente",
        "id_fascicolo",
        "data_emissione",
        "data_scadenza",
        "oggetto",
        "stato",
        "workflow_channel",
        "tipo_compenso",
        "tipo_procedimento",
        "area_pratica",
        "id_pratica",
        "procedura_operativa_codice",
        "procedura_operativa_nome",
        "canale_operativo",
        "registro_operativo",
        "classificazioni_tassonomiche_json",
        "criterio_arrotondamento_orario",
        "minuti_stimati",
        "ore_fatturabili_calcolate",
        "compenso_orario_base",
        "massimale_ore",
        "soglia_preapprovazione_ore",
        "warning_compenso_orario_json",
        "totale",
        "accettato_il",
        "id_preventivo_precedente",
        "token_portale",
        "creato_il",
        "profilo_deposito_json",
        "dati_json",
    ),
    "conferimenti_records": (
        "conferimento_id",
        "numero",
        "id_preventivo",
        "id_cliente",
        "id_fascicolo",
        "data_incarico",
        "oggetto",
        "stato",
        "workflow_channel",
        "tipo_compenso",
        "tipo_procedimento",
        "area_pratica",
        "id_pratica",
        "procedura_operativa_codice",
        "procedura_operativa_nome",
        "canale_operativo",
        "registro_operativo",
        "classificazioni_tassonomiche_json",
        "criterio_arrotondamento_orario",
        "massimale_ore",
        "soglia_preapprovazione_ore",
        "warning_compenso_orario_json",
        "compenso_pattuito",
        "firma_cliente_eseguita",
        "fascicolo_aperto_il",
        "profilo_deposito_json",
        "dati_json",
    ),
    "parcelle": (
        "id",
        "numero",
        "id_cliente",
        "id_fascicolo",
        "data_emissione",
        "data_scadenza",
        "stato",
        "totale",
        "imponibile",
        "origine",
        "id_preventivo",
        "id_pratica",
        "area_pratica",
        "procedura_operativa_codice",
        "procedura_operativa_nome",
        "canale_operativo",
        "registro_operativo",
        "tipo_compenso",
        "tipo_procedimento",
        "valore_controversia",
        "complessita",
        "data_pagamento",
        "metodo_pagamento",
        "creato_da",
        "creato_il",
        "dati_json",
    ),
    "payment_links": (
        "id",
        "token",
        "id_parcella",
        "id_cliente",
        "importo",
        "valuta",
        "stato",
        "provider_usato",
        "provider_tx_id",
        "creato_il",
        "scade_il",
        "pagato_il",
        "dati_json",
    ),
    "payment_config": (
        "config_id",
        "provider_count",
        "updated_at",
        "dati_json",
    ),
    "settings_config": (
        "section",
        "updated_at",
        "source",
        "secret_fields_json",
        "dati_json",
    ),
    "messaggi": (
        "id",
        "canale",
        "stato",
        "oggetto",
        "corpo",
        "email_destinatario",
        "telefono_destinatario",
        "id_cliente",
        "id_fascicolo",
        "tipo_automazione",
        "inviato_il",
        "errore_invio",
        "creato_il",
        "dati_json",
    ),
    "moduli_dati": (
        "nome",
        "percorso",
        "storage_kind",
        "inizializzato_il",
        "payload_json",
    ),
    "moduli_json_records": (
        "modulo",
        "record_key",
        "record_index",
        "record_kind",
        "payload_json",
    ),
    "privacy_trattamenti": (
        "id",
        "nome",
        "finalita",
        "categoria_dati",
        "base_giuridica",
        "soggetti_interessati",
        "destinatari",
        "trasferimento_extra_ue",
        "paese_destinazione",
        "termine_conservazione",
        "misure_sicurezza",
        "responsabile",
        "attivo",
        "note",
        "creato_il",
        "modificato_il",
        "dati_json",
    ),
    "notifiche_log": (
        "id",
        "timestamp",
        "tipo",
        "cliente",
        "numero",
        "utente",
        "esito_json",
        "payload_json",
    ),
    "backup_config": (
        "chiave",
        "valore",
        "payload_json",
    ),
    "backup_records": (
        "id",
        "timestamp",
        "tipo",
        "stato",
        "percorso_file",
        "hash_file",
        "dimensione_bytes",
        "num_file",
        "componenti_json",
        "cifrato",
        "nota",
        "errore",
        "backup_base_id",
        "dati_json",
    ),
    # Caselle PEC/email su SQL (pct/email_mailbox_repository.DDL): stesse
    # colonne su SQLite e PostgreSQL.
    "email_mailbox_records": (
        "tenant_key",
        "mailbox_kind",
        "message_key",
        "folder",
        "read_state",
        "message_date",
        "payload_json",
        "updated_at",
    ),
    "email_mailbox_bootstrap": (
        "tenant_key",
        "mailbox_kind",
        "source_of_truth",
        "initialized_at",
    ),
    "email_mailbox_audit": (
        "audit_key",
        "tenant_key",
        "mailbox_kind",
        "message_key",
        "action",
        "actor_key",
        "changed_fields_json",
        "created_at",
    ),
}


def build_postgres_dsn(
    *,
    host: str,
    port: int,
    db_name: str,
    user: str,
    password: str,
    ssl: bool = False,
) -> str:
    ssl_suffix = "?sslmode=require" if ssl else ""
    return (
        f"postgresql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{quote_plus(db_name)}{ssl_suffix}"
    )


class CompatRow(dict):
    """Row mapping che resta accessibile sia per chiave sia per indice."""

    def __getitem__(self, key):  # type: ignore[override]
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class CompatResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self._rows = [CompatRow(row) for row in (rows or [])]

    def __iter__(self):
        return iter(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


def _translate_sql(sql: str) -> str:
    statement = sql.replace("?", "%s")
    return statement


class PostgresCompatConnection:
    """Compat layer minima per i repository che usano ``studio_db.conn``."""

    def __init__(self, backend: "PostgresStudioDB") -> None:
        self._backend = backend

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None):
        statement = str(sql or "").strip()
        upper = statement.upper()
        if upper.startswith("PRAGMA "):
            return self._handle_pragma(statement)
        if upper in {"BEGIN", "BEGIN;"}:
            return CompatResult()
        if upper in {"COMMIT", "COMMIT;"}:
            self._backend.raw_conn.commit()
            return CompatResult()
        if upper in {"ROLLBACK", "ROLLBACK;"}:
            self._backend.raw_conn.rollback()
            return CompatResult()

        with self._backend.raw_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(_translate_sql(statement), tuple(params or ()))
            rows = cur.fetchall() if cur.description else []
        return CompatResult(rows)

    def _handle_pragma(self, statement: str) -> CompatResult:
        match = re.match(r"PRAGMA\s{1,8}table_info\((?P<table>[^()]{1,200})\)", statement, re.I)
        if match:
            table = str(match.group("table") or "").strip().strip("'\"")
            rows = []
            for idx, column in enumerate(self._backend.table_columns(table)):
                rows.append(
                    {
                        "cid": idx,
                        "name": column,
                        "type": "TEXT",
                        "notnull": 0,
                        "dflt_value": None,
                        "pk": 1 if idx == 0 else 0,
                    }
                )
            return CompatResult(rows)
        return CompatResult()


_instances: dict[str, "PostgresStudioDB"] = {}
_instances_lock = threading.Lock()


class PostgresStudioDB:
    """Backend PostgreSQL con API compatibile con ``StudioDB`` per i moduli core."""

    backend_kind = "postgresql"

    def __init__(self, dsn: str, *, initialize_schema: bool = True, readonly: bool = False) -> None:
        if readonly and initialize_schema:
            raise ValueError("Una consultazione non può inizializzare lo schema SQL.")
        self.dsn = dsn
        self.db_path = Path("postgresql")
        self._local = threading.local()
        self._readonly_only = bool(readonly)
        if initialize_schema:
            self._ensure_schema()
            from pct.operational_live import ensure_live_schema
            ensure_live_schema(self.conn, postgres=True)
            from pct.email_mailbox_query_events import install_query_events
            install_query_events(self.conn, postgres=True)
            self.raw_conn.commit()

    @classmethod
    def get(cls, dsn: str) -> "PostgresStudioDB":
        key = str(dsn or "").strip()
        if key not in _instances:
            with _instances_lock:
                if key not in _instances:
                    _instances[key] = cls(key)
        return _instances[key]

    @property
    def raw_conn(self):
        if not hasattr(self._local, "_conn") or self._local._conn is None:
            connection = psycopg2.connect(self.dsn)
            try:
                if getattr(self, '_readonly_only', False):
                    connection.set_session(readonly=True)
            except Exception:
                connection.close()
                raise
            self._local._conn = connection
        return self._local._conn

    @property
    def conn(self) -> PostgresCompatConnection:
        return PostgresCompatConnection(self)

    def fetchall_readonly(self, sql: str, parameters: tuple[Any, ...] = ()) -> list[Any]:
        """Mantiene il contratto di lettura usato dai repository core."""

        return list(self.conn.execute(sql, parameters).fetchall())

    def _ensure_schema(self) -> None:
        with psycopg2.connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(CORE_POSTGRES_SCHEMA_SQL)
                cur.execute(
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS classificazioni_tassonomiche_json TEXT NOT NULL DEFAULT '[]'"
                )
                cur.execute(
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS classificazioni_tassonomiche_json TEXT NOT NULL DEFAULT '[]'"
                )
                for ddl in (
                    "ALTER TABLE fascicoli ADD COLUMN IF NOT EXISTS profilo_deposito_json TEXT DEFAULT '{}'",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS profilo_deposito_json TEXT NOT NULL DEFAULT '{}'",
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS profilo_deposito_json TEXT NOT NULL DEFAULT '{}'",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS criterio_arrotondamento_orario TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS minuti_stimati INTEGER NOT NULL DEFAULT 0",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS ore_fatturabili_calcolate DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS compenso_orario_base DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS massimale_ore DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS soglia_preapprovazione_ore DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE preventivi_records ADD COLUMN IF NOT EXISTS warning_compenso_orario_json TEXT NOT NULL DEFAULT '[]'",
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS criterio_arrotondamento_orario TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS massimale_ore DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS soglia_preapprovazione_ore DOUBLE PRECISION NOT NULL DEFAULT 0",
                    "ALTER TABLE conferimenti_records ADD COLUMN IF NOT EXISTS warning_compenso_orario_json TEXT NOT NULL DEFAULT '[]'",
                    "ALTER TABLE transactional_outbox ADD COLUMN IF NOT EXISTS actor_id TEXT NOT NULL DEFAULT 'sistema'",
                    "ALTER TABLE utenti ADD COLUMN IF NOT EXISTS tenant_slug TEXT DEFAULT ''",
                    "ALTER TABLE utenti ADD COLUMN IF NOT EXISTS dati_json TEXT DEFAULT '{}'",
                ):
                    cur.execute(ddl)
                self._backfill_deposit_profiles(conn)
                cur.execute(
                    """
                    INSERT INTO _meta (chiave, valore)
                    VALUES (%s, %s)
                    ON CONFLICT (chiave) DO NOTHING
                    """,
                    ("backend", "postgresql"),
                )
            conn.commit()

    def _backfill_deposit_profiles(self, conn, *, verify_certificates: bool = False) -> None:
        try:
            from pct.deposito_profile_backfill import (
                CORE_DEPOSIT_PROFILE_TABLES,
                build_deposit_profile_for_record,
                deposit_profile_needs_update,
                merge_profile_into_payload,
            )
        except Exception:
            return

        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            for table, key_column in CORE_DEPOSIT_PROFILE_TABLES:
                cur.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = %s
                    """,
                    (table,),
                )
                columns = {str(row["column_name"]) for row in (cur.fetchall() or [])}
                if key_column not in columns or "profilo_deposito_json" not in columns:
                    continue
                cur.execute(f"SELECT * FROM {table}")
                for row in cur.fetchall() or []:
                    row_dict = dict(row)
                    record_key = str(row_dict.get(key_column) or "").strip()
                    if not record_key:
                        continue
                    try:
                        current = json.loads(row_dict.get("profilo_deposito_json") or "{}")
                        if not isinstance(current, dict):
                            current = {}
                    except Exception:
                        current = {}
                    try:
                        profile, payload = build_deposit_profile_for_record(
                            table,
                            row_dict,
                            verify_certificates=verify_certificates,
                        )
                    except Exception:
                        continue
                    if not deposit_profile_needs_update(current, profile):
                        continue
                    profile_json = json.dumps(profile, ensure_ascii=False)
                    if "dati_json" in columns:
                        payload_json = json.dumps(
                            merge_profile_into_payload(payload, profile),
                            ensure_ascii=False,
                        )
                        cur.execute(
                            f"""
                            UPDATE {table}
                            SET profilo_deposito_json = %s, dati_json = %s
                            WHERE {key_column} = %s
                            """,
                            (profile_json, payload_json, record_key),
                        )
                    else:
                        cur.execute(
                            f"UPDATE {table} SET profilo_deposito_json = %s WHERE {key_column} = %s",
                            (profile_json, record_key),
                        )

    def repair_deposit_profiles(self, *, verify_certificates: bool = False) -> None:
        with psycopg2.connect(self.dsn) as conn:
            self._backfill_deposit_profiles(conn, verify_certificates=verify_certificates)
            conn.commit()

    def table_columns(self, table: str) -> list[str]:
        with self.raw_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = %s
                ORDER BY ordinal_position
                """,
                (table,),
            )
            rows = cur.fetchall() or []
        return [str(row["column_name"]) for row in rows]

    def carica_tabella(self, table: str) -> list[Any]:
        try:
            rows = self.conn.execute(f"SELECT dati_json FROM {table}").fetchall()
        except Exception:
            return []
        result = []
        for row in rows:
            try:
                result.append(json.loads(row["dati_json"]))
            except Exception:
                result.append(dict(row))
        return result

    def ha_dati(self, table: str) -> bool:
        try:
            row = self.conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
        except Exception:
            return False
        return bool(row and int(row.get("n", 0) or 0) > 0)

    def salva_tabella(self, table: str, rows: list[Any], inserter, delete_all: bool = True, *, before_commit=None) -> None:
        """Salvataggio nativo con eventuale registro SQL prima dello stesso commit."""
        compat_conn = self.conn
        raw_conn = self.raw_conn
        try:
            with raw_conn.cursor() as cur:
                if delete_all:
                    cur.execute(f"DELETE FROM {table}")
            for row in rows:
                inserter(compat_conn, row)
            if before_commit is not None:
                before_commit(compat_conn)
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise

    def chiudi(self) -> None:
        if hasattr(self._local, "_conn") and self._local._conn is not None:
            self._local._conn.close()
            self._local._conn = None
