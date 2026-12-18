"""Impronta delle fonti SQL di un fascicolo, comprese le prove PEC correnti."""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

from flask import g, has_request_context

from pct.ora_italiana import oggi_roma
from web.services.notifiche_pec_storiche_fonti import connessione_prove_storiche
from web.services.registro_letture_runtime import connessione_registro, registro_corrente, tenant_corrente

VERSIONE = "obblighi-notifica-fonti:v8"
logger = logging.getLogger(__name__)


def _apri(percorso):
    return sqlite3.connect(Path(percorso).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)


def _values(row):
    return tuple(row.values()) if isinstance(row, Mapping) else tuple(row)


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, default=str,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _tenant_prove():
    from web.services.notification_presidia_runtime import _tenant_id
    return _tenant_id()


def _tabella(conn, nome, *, postgres):
    if postgres:
        row = conn.execute("SELECT to_regclass(?)", (nome,)).fetchone()
    else:
        row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone()
    return bool(row and row[0])


def _revisioni(conn, fascicolo_id, *, postgres):
    if not _tabella(conn, "pannelli_revisioni_schema", postgres=postgres):
        return None
    row = conn.execute("SELECT firma_fonti FROM pannelli_revisioni_schema WHERE singleton=1").fetchone()
    if not row or not row[0]:
        return None
    revision = conn.execute("SELECT revisione FROM pannelli_revisioni WHERE fascicolo_id=?",
                            (fascicolo_id,)).fetchone()
    return str(row[0]), int(revision[0]) if revision else 0


def _prove(conn, fascicolo_id, tenant):
    # Non usare COUNT/MAX: una correzione in-place della prova deve invalidare il
    # risultato, anche quando righe, data e Message-ID restano uguali.
    return [_values(row) for row in conn.execute(
        "SELECT riferimento, dettagli_json FROM notification_historic_checks "
        "WHERE tenant_id=? AND fascicolo_id=? AND ambito='spedizione' ORDER BY riferimento",
        (tenant, fascicolo_id)).fetchall()]


def riferimento_corrente(fascicolo_id):
    """Contatori per pratica e revisione delle sue prove; nessun originale aperto."""
    if not has_request_context() or not fascicolo_id:
        return None
    try:
        with connessione_prove_storiche() as (core, postgres):
            revision_core = _revisioni(core, fascicolo_id, postgres=postgres)
            proofs = _hash(_prove(core, fascicolo_id, _tenant_prove()))
        registry = registro_corrente(sola_lettura=True)
        with connessione_registro(registry) as conn:
            revision_registry = _revisioni(conn, fascicolo_id,
                                           postgres=getattr(registry, "backend_kind", "") == "postgres")
        if revision_core is None or revision_registry is None:
            # Anche gli owner privi dei contatori usano la sola proiezione SQL
            # corrente, senza inventare una revisione o riaprire i documenti.
            full = impronta(fascicolo_id)
            return json.dumps([VERSIONE, "fonti-sql", full]) if full else None
        return json.dumps([VERSIONE, oggi_roma().isoformat(), revision_core,
                           revision_registry, proofs], separators=(",", ":"))
    except Exception as exc:
        logger.warning("Revisione degli obblighi non disponibile: %s", type(exc).__name__)
        return None


def impronta(fascicolo_id):
    """Fonti native SQLite/PostgreSQL; una fonte non disponibile invalida la cache."""
    if not has_request_context() or not fascicolo_id:
        return None
    tenant, params = tenant_corrente(), (tenant_corrente(), fascicolo_id)
    try:
        with connessione_prove_storiche() as (db, _postgres):
            row = db.execute(
                "SELECT tipo, stato, numero_rg, anno_rg, tribunale, controparte, dati_json, documenti_json "
                "FROM fascicoli WHERE id=?", (fascicolo_id,)).fetchone()
            if row is None:
                return None
            raw = list(_values(row))
            data = json.loads(raw[-2] or "{}")
            fascicolo = [*raw[:6], data.get("ufficio_giudiziario"),
                         data.get("avvocato_controparte"), raw[-1]]
            catalogo = [_values(r) for r in db.execute(
                "SELECT document_id, document_label, status, updated_at "
                "FROM document_catalog_assignments WHERE tenant_id=? AND fascicolo_id=? "
                "AND status NOT IN ('superseded','rejected') ORDER BY updated_at DESC, document_label, document_id",
                params).fetchall()]
            testi = [_values(r) for r in db.execute(
                "SELECT d.id,d.sha256,d.original_filename,d.updated_at,d.current_version_id,t.text "
                "FROM fascicolo_documenti_ai d LEFT JOIN fascicolo_documenti_ai_testi t ON "
                "(t.tenant_id,t.fascicolo_id,t.document_id,t.version_id)="
                "(d.tenant_id,d.fascicolo_id,d.id,d.current_version_id) "
                "WHERE d.tenant_id=? AND d.fascicolo_id=? AND d.status='ready' ORDER BY d.updated_at DESC,d.id",
                params).fetchall()]
            verifiche = [_values(r) for r in db.execute(
                "SELECT documento_id,dati_json,revisione FROM notifiche_verifiche "
                "WHERE tenant_id=? AND fascicolo_id=? ORDER BY documento_id", params).fetchall()]
            prove = _prove(db, fascicolo_id, _tenant_prove())
        registry = registro_corrente(sola_lettura=True)
        with connessione_registro(registry) as db:
            fatti = [_values(r) for r in db.execute(
                "SELECT f.tipo,f.oggetto_id,f.sha256,f.categoria,f.campo,f.valore,f.contesto,"
                "f.posizione,f.verifica,f.prove_json,f.valore_letto,f.etichetta,f.origine,f.confidenza,"
                "f.motore,f.versione_motore FROM letture_fatti f JOIN letture_oggetti o ON "
                "(o.tenant_id,o.fascicolo_id,o.tipo,o.oggetto_id)="
                "(f.tenant_id,f.fascicolo_id,f.tipo,f.oggetto_id) "
                "WHERE f.tenant_id=? AND f.fascicolo_id=? AND o.presente=1 "
                "AND f.sha256=CASE WHEN o.sha256<>'' THEN o.sha256 ELSE 'archivio:'||o.sha256_archivio END "
                "AND f.verifica IN ('verificata','plausibile','corretta') "
                "AND (f.categoria IN ('data','ruolo','parte','prova_notifica') "
                "OR f.campo IN ('impronta_testo_atto','natura_documentale','riscontro_notifica_pec_storica')) "
                "ORDER BY f.posizione,f.id", (tenant, fascicolo_id)).fetchall()]
            oggetti = [_values(r) for r in db.execute(
                "SELECT tipo,oggetto_id,sha256,sha256_archivio,presente FROM letture_oggetti "
                "WHERE tenant_id=? AND fascicolo_id=? ORDER BY tipo,oggetto_id",
                (tenant, fascicolo_id)).fetchall()]
        paths = g.get("data_paths") or {}
        cache = _cache_ocr(paths.get("SEARCH_INDEX"), fascicolo[-1])
        return _hash([VERSIONE,oggi_roma().isoformat(),fascicolo,catalogo,testi,verifiche,fatti,oggetti,cache,prove])
    except Exception as exc:
        logger.warning("Fonti degli obblighi non disponibili: %s", type(exc).__name__)
        return None


def _cache_ocr(percorso, documenti_json):
    if not percorso or not Path(percorso).is_file():
        return []
    hashes = sorted({d["hash_sha256"] for d in json.loads(documenti_json or "[]") if d.get("hash_sha256")})
    if not hashes:
        return []
    with closing(_apri(percorso)) as db:
        return db.execute(
            "SELECT hash_sha256,testo FROM ocr_cache "
            "WHERE hash_sha256 IN (SELECT value FROM json_each(?)) ORDER BY hash_sha256",
            (json.dumps(hashes),)).fetchall()
