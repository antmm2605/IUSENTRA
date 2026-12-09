-- Registro delle letture - schema SQLite (tenant-aware).
-- Che cosa il gestionale ha già letto, per quale lettore, con quale impronta:
-- un documento o una PEC invariati non si rileggono; cambiano hash, si rilegge
-- solo quell'oggetto. Le anomalie sono i dati letti che un controllo
-- deterministico giudica dubbi (date in primis) e che l'avvocato conferma o corregge.
-- Base normativa della cura documentale: art. 3 D.M. 44/2011 (conservazione e
-- integrità dei documenti informatici) e art. 20 CAD D.Lgs. 82/2005 (impronta).

CREATE TABLE IF NOT EXISTS letture_oggetti (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('documento', 'pec', 'allegato_pec')),
    oggetto_id TEXT NOT NULL,
    nome TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    sha256_archivio TEXT NOT NULL DEFAULT '',
    dimensione INTEGER NOT NULL DEFAULT 0,
    cliente TEXT NOT NULL DEFAULT '',
    numero_rg TEXT NOT NULL DEFAULT '',
    anno_rg TEXT NOT NULL DEFAULT '',
    origine TEXT NOT NULL DEFAULT '',
    data_oggetto TEXT NOT NULL DEFAULT '',
    presente INTEGER NOT NULL DEFAULT 1 CHECK (presente IN (0, 1)),
    censito_il TEXT NOT NULL,
    aggiornato_il TEXT NOT NULL,
    rimosso_il TEXT NOT NULL DEFAULT '',
    UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id)
);

CREATE INDEX IF NOT EXISTS idx_letture_oggetti_fascicolo
    ON letture_oggetti (tenant_id, fascicolo_id, presente);
CREATE INDEX IF NOT EXISTS idx_letture_oggetti_impronta
    ON letture_oggetti (tenant_id, tipo, sha256_archivio);
CREATE INDEX IF NOT EXISTS idx_letture_oggetti_ruolo
    ON letture_oggetti (tenant_id, numero_rg, anno_rg);

CREATE TABLE IF NOT EXISTS letture (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('documento', 'pec', 'allegato_pec')),
    oggetto_id TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    lettore TEXT NOT NULL,
    versione_lettore TEXT NOT NULL DEFAULT '',
    stato TEXT NOT NULL CHECK (stato IN ('letto', 'in_corso', 'errore', 'non_leggibile')),
    esito_json TEXT NOT NULL DEFAULT '{}',
    durata_ms INTEGER NOT NULL DEFAULT 0,
    letto_il TEXT NOT NULL,
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, lettore)
);

CREATE INDEX IF NOT EXISTS idx_letture_fascicolo_lettore
    ON letture (tenant_id, fascicolo_id, lettore, stato);

CREATE TABLE IF NOT EXISTS letture_fascicoli (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    lettore TEXT NOT NULL,
    versione_lettore TEXT NOT NULL DEFAULT '',
    impronta TEXT NOT NULL DEFAULT '',
    oggetti_totali INTEGER NOT NULL DEFAULT 0,
    oggetti_letti INTEGER NOT NULL DEFAULT 0,
    stato TEXT NOT NULL DEFAULT 'completa' CHECK (stato IN ('completa', 'parziale', 'errore')),
    esito_json TEXT NOT NULL DEFAULT '{}',
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id, lettore)
);

CREATE TABLE IF NOT EXISTS letture_viste (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    utente_id TEXT NOT NULL,
    impronta TEXT NOT NULL DEFAULT '',
    inventario_json TEXT NOT NULL DEFAULT '[]',
    visto_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id, utente_id)
);

CREATE TABLE IF NOT EXISTS letture_anomalie (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('documento', 'pec', 'allegato_pec')),
    oggetto_id TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    lettore TEXT NOT NULL,
    campo TEXT NOT NULL,
    valore_letto TEXT NOT NULL DEFAULT '',
    valore_proposto TEXT NOT NULL DEFAULT '',
    valore_confermato TEXT NOT NULL DEFAULT '',
    contesto TEXT NOT NULL DEFAULT '',
    motivo TEXT NOT NULL,
    codice TEXT NOT NULL,
    gravita TEXT NOT NULL CHECK (gravita IN ('alta', 'media', 'bassa')),
    stato TEXT NOT NULL CHECK (stato IN ('aperta', 'confermata', 'corretta', 'ignorata')),
    creata_il TEXT NOT NULL,
    risolta_il TEXT NOT NULL DEFAULT '',
    risolta_da TEXT NOT NULL DEFAULT '',
    UNIQUE (tenant_id, tipo, oggetto_id, sha256, lettore, campo, valore_letto)
);

CREATE INDEX IF NOT EXISTS idx_letture_anomalie_fascicolo_stato
    ON letture_anomalie (tenant_id, fascicolo_id, stato, gravita);

-- Archivio di alimentazione (2.317.0): i fatti letti dai due motori — motore
-- documenti e motore PEC — con la prova del collaudo automatico. I presìdi
-- (documentale, notifiche, economico, lettura del fascicolo) leggono da qui e
-- non rileggono i documenti. `verifica`: verificata (il software ha riscontrato
-- il dato con almeno una prova indipendente), plausibile (ben formato e
-- ancorato ma senza riscontro), respinta (non supera i controlli: non si
-- mostra), corretta/ignorata (decisione dell'avvocato).
CREATE TABLE IF NOT EXISTS letture_fatti (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('documento', 'pec', 'allegato_pec')),
    oggetto_id TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    motore TEXT NOT NULL CHECK (motore IN ('documenti', 'pec')),
    versione_motore TEXT NOT NULL DEFAULT '',
    categoria TEXT NOT NULL CHECK (categoria IN ('data', 'ruolo', 'prova_notifica', 'importo', 'evento', 'parte', 'metadato_fascicolo')),
    campo TEXT NOT NULL,
    valore_letto TEXT NOT NULL DEFAULT '',
    valore TEXT NOT NULL DEFAULT '',
    etichetta TEXT NOT NULL DEFAULT '',
    contesto TEXT NOT NULL DEFAULT '',
    posizione INTEGER NOT NULL DEFAULT 0,
    origine TEXT NOT NULL DEFAULT '',
    confidenza REAL NOT NULL DEFAULT 0,
    verifica TEXT NOT NULL CHECK (verifica IN ('verificata', 'plausibile', 'respinta', 'corretta', 'ignorata')),
    prove_json TEXT NOT NULL DEFAULT '[]',
    chiave TEXT NOT NULL,
    letto_il TEXT NOT NULL,
    aggiornato_il TEXT NOT NULL,
    risolta_da TEXT NOT NULL DEFAULT '',
    risolta_il TEXT NOT NULL DEFAULT '',
    UNIQUE (tenant_id, fascicolo_id, tipo, oggetto_id, sha256, motore, chiave)
);

CREATE INDEX IF NOT EXISTS idx_letture_fatti_fascicolo
    ON letture_fatti (tenant_id, fascicolo_id, categoria, verifica);

-- Consegne ai presìdi (2.319.0): l'archivio non si limita a conservare i fatti,
-- li consegna ai presìdi che li usano e tiene il conto di che cosa ha già dato.
-- È la seconda gamba del ciclo: il motore legge e scrive nell'archivio,
-- l'archivio consegna al presidio, il presidio scrive nel proprio registro
-- (scadenziario, agenda, pagamenti, notifiche) e conferma; da quel momento
-- l'archivio non ripropone più quel fatto a quel presidio, e tutto si ferma.
-- `stato`: da_consegnare (mai offerto o offerto e non ancora scritto),
-- consegnato (il presidio ha scritto e confermato, con il riferimento della
-- riga creata), non_pertinente (il presidio lo ha valutato e non lo usa),
-- rifiutato (il presidio non ha potuto scriverlo: il motivo resta).
CREATE TABLE IF NOT EXISTS letture_consegne (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    fatto_id TEXT NOT NULL,
    presidio TEXT NOT NULL,
    stato TEXT NOT NULL CHECK (stato IN ('da_consegnare', 'consegnato', 'non_pertinente', 'rifiutato')),
    riferimento TEXT NOT NULL DEFAULT '',
    motivo TEXT NOT NULL DEFAULT '',
    versione_presidio TEXT NOT NULL DEFAULT '',
    consegnato_il TEXT NOT NULL DEFAULT '',
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fatto_id, presidio)
);

CREATE INDEX IF NOT EXISTS idx_letture_consegne_fascicolo
    ON letture_consegne (tenant_id, fascicolo_id, presidio, stato);

-- Cache persistente della lettura del fascicolo (2.320.20): il payload React
-- già calcolato resta nel registro SQL tenant-aware e viene invalidato dagli
-- eventi reali di documento, PEC o dati fascicolo. L'apertura del fascicolo
-- non deve ricalcolare letture salvate.
CREATE TABLE IF NOT EXISTS letture_payload_cache (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    cache_key TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    expires_at TEXT NOT NULL,
    creato_il TEXT NOT NULL,
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id, cache_key)
);

CREATE INDEX IF NOT EXISTS idx_letture_payload_cache_fascicolo
    ON letture_payload_cache (tenant_id, fascicolo_id, expires_at);



-- Coda persistente per letture puntuali da evento. La generazione aumenta per
-- ogni evento: se un nuovo evento arriva durante una lettura, resta pendente e
-- viene reclamato nel giro successivo senza scandire gli altri fascicoli.
CREATE TABLE IF NOT EXISTS letture_eventi (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    generation INTEGER NOT NULL DEFAULT 1,
    claimed_generation INTEGER NOT NULL DEFAULT 0,
    stato TEXT NOT NULL DEFAULT 'pending' CHECK (stato IN ('pending', 'running', 'idle')),
    pending_force INTEGER NOT NULL DEFAULT 0,
    claimed_force INTEGER NOT NULL DEFAULT 0,
    pending_presidi INTEGER NOT NULL DEFAULT 0,
    claimed_presidi INTEGER NOT NULL DEFAULT 0,
    -- 1 = documento caricato o modificato dall'avvocato, PEC appena collegata: si serve prima del resto
    -- (collaudo dei motori del 03/11/2026), torna 0 quando il lavoratore prenota l'evento.
    priorita INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    last_error_code TEXT NOT NULL DEFAULT '',
    worker_id TEXT NOT NULL DEFAULT '',
    lease_until TEXT NOT NULL DEFAULT '',
    creato_il TEXT NOT NULL,
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id)
);

CREATE INDEX IF NOT EXISTS idx_letture_eventi_stato
    ON letture_eventi (tenant_id, stato, lease_until);


CREATE TABLE IF NOT EXISTS letture_eventi_esiti (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    generation BIGINT NOT NULL,
    attempt INTEGER NOT NULL,
    worker_id TEXT NOT NULL,
    stato TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    errore TEXT NOT NULL DEFAULT '',
    iniziato_il TEXT NOT NULL,
    concluso_il TEXT NOT NULL DEFAULT '',
    UNIQUE(tenant_id,fascicolo_id,generation,attempt));
CREATE INDEX IF NOT EXISTS idx_letture_eventi_esiti_worker ON letture_eventi_esiti(tenant_id,fascicolo_id,worker_id,generation);

-- Riga di sintesi per fascicolo (01/11/2026): identità del fascicolo e stato di ogni lettore in un solo posto.
-- La scrive il registro dopo ogni giro di lettura; elenco, panoramica e pannelli la leggono senza riaprire nulla.
CREATE TABLE IF NOT EXISTS letture_sintesi_fascicolo (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    fascicolo_id TEXT NOT NULL,
    id_cliente TEXT NOT NULL DEFAULT '',
    cliente TEXT NOT NULL DEFAULT '',
    tipo_pratica TEXT NOT NULL DEFAULT '',
    ufficio TEXT NOT NULL DEFAULT '',
    numero_rg TEXT NOT NULL DEFAULT '',
    anno_rg TEXT NOT NULL DEFAULT '',
    stato TEXT NOT NULL DEFAULT '',
    data_apertura TEXT NOT NULL DEFAULT '',
    data_definizione TEXT NOT NULL DEFAULT '',
    data_archiviazione TEXT NOT NULL DEFAULT '',
    prossima_udienza TEXT NOT NULL DEFAULT '',
    documenti_presenti INTEGER NOT NULL DEFAULT 0,
    pec_collegate INTEGER NOT NULL DEFAULT 0,
    allegati_pec INTEGER NOT NULL DEFAULT 0,
    impronta_inventario TEXT NOT NULL DEFAULT '',
    da_leggere INTEGER NOT NULL DEFAULT 0,
    lettori_json TEXT NOT NULL DEFAULT '{}',
    aggiornato_il TEXT NOT NULL,
    UNIQUE (tenant_id, fascicolo_id)
);
CREATE INDEX IF NOT EXISTS idx_letture_sintesi_da_leggere ON letture_sintesi_fascicolo (tenant_id, da_leggere);
