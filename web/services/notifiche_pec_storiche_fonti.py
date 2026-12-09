"""Consulta prove PEC e revisioni correnti senza aprire EML o inizializzare archivi."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path

from pct.registro_notifiche_storiche import ricevute_salvate, spedizioni_salvate


class RegistroNotificheStoricheNonPreparato(RuntimeError):
    """La proiezione storica non è pronta; non equivale a un fascicolo senza prove."""


def impronte_oggetti(oggetti):
    """Chiavi stabili: ID documento nativo; tipo:ID per le altre fonti censite."""
    return {(o.oggetto_id if o.tipo == "documento" else f"{o.tipo}:{o.oggetto_id}"): o.impronta
            for o in oggetti if o.presente}


def oggetto_pec_corrispondente(oggetti, voce):
    """Solo metadati: identità esatta, altrimenti hash univoco nel medesimo inventario."""
    sha, identita = str(voce.get("eml_sha256") or "").lower(), str(voce.get("id") or "")
    candidati = [o for o in oggetti if o.tipo == "pec" and o.presente and o.sha256 and o.sha256.lower() == sha]
    esatti = [o for o in candidati if o.oggetto_id == identita]
    return esatti[0] if len(esatti) == 1 else candidati[0] if len(candidati) == 1 else None


def riferimenti_pec_censiti(indice, oggetti):
    """Indice inverso in memoria, costruito una volta per revisione della casella."""
    per_hash = getattr(indice, "_messaggi_per_impronta", None)
    if per_hash is None:
        per_hash = {}
        for gruppi in (indice.inviati, indice.ricevute):
            for msgid, voci in gruppi.items():
                for voce in voci:
                    per_hash.setdefault(str(voce.get("eml_sha256") or "").lower(), []).append((msgid, voce))
        indice._messaggi_per_impronta = per_hash
    return {msgid for oggetto in oggetti if oggetto.tipo == "pec" and oggetto.sha256
            for msgid, voce in per_hash.get(oggetto.sha256.lower(), [])
            if oggetto_pec_corrispondente(oggetti, voce) is not None}


def impronte_documenti_fascicolo(fascicolo, oggetti):
    """Confronta il registro con i metadati attuali del fascicolo, senza accesso ai file."""
    from pct.registro_letture.inventario import oggetto_da_documento

    documenti = {o.oggetto_id: o for d in fascicolo.documenti
                 if (o := oggetto_da_documento(d, fascicolo, cifratura_attiva=True)) is not None}
    fonti = impronte_oggetti(oggetti)
    for oggetto in oggetti:
        if oggetto.tipo != "documento":
            continue
        attuale = documenti.get(oggetto.oggetto_id)
        if (attuale is None or not (attuale.sha256_archivio or attuale.sha256)
                or (attuale.sha256_archivio and attuale.sha256_archivio != (oggetto.sha256_archivio or oggetto.sha256))
                or (attuale.sha256 and attuale.sha256 != oggetto.sha256)):
            fonti[oggetto.oggetto_id] = ""
    for documento_id in documenti:
        fonti.setdefault(documento_id, "")
    return fonti


def impronte_correnti_fascicolo(fascicolo, *, registro, tenant, conn, percorso_casella=None, tenant_letture=None):
    """Inventario completo: SHA in chiaro, oppure archivio:SHA per revisioni non ancora decifrate.

    Il tenant del registro e quello del core sono risolti separatamente dal
    contesto nativo. Una fonte non censita/non più elencata ha impronta vuota e
    non può far dichiarare corrente una prova.
    """
    from web.services.notifiche_pec_storiche_runtime import _id, _PREFISSO_RICEVUTA
    from pct.notifica_atto_l53 import e_notificazione_l53
    fid = str(fascicolo.id)
    oggetti = [o for o in registro.oggetti(tenant_letture or tenant, fid) if o.presente]
    fonti = impronte_documenti_fascicolo(fascicolo, oggetti)
    salvati = ricevute_salvate(conn, tenant=tenant, fascicolo_id=fid)
    msgid = {_id(v.get("msgid")) for k, v in salvati.items()
             if ((k in fonti and v.get("impronta") == fonti[k])
                 or (k.startswith("casella:") and any(o.tipo == "pec" and o.sha256 == v.get("impronta") for o in oggetti)))
             and v.get("msgid")}
    if not percorso_casella:
        return fonti
    percorso = Path(percorso_casella)
    payload = json.loads(percorso.read_text(encoding="utf-8"))
    if not isinstance(payload, (list, dict)):
        raise ValueError("Indice della casella PEC non valido.")
    intestazioni = ricevute_salvate(conn, tenant=tenant, fascicolo_id="")
    prefisso = hashlib.sha256(str(percorso.resolve()).encode()).hexdigest()
    for voce in (payload.values() if isinstance(payload, dict) else payload):
        if not isinstance(voce, dict) or not voce.get("eml_file") or not e_notificazione_l53(str(voce.get("oggetto") or "")):
            continue
        rif = f"casella:{voce.get('id')}"
        sha = str(voce.get("eml_sha256") or "").lower()
        if str(voce.get("cartella") or "").upper() == "INVIATI" and not _PREFISSO_RICEVUTA.match(str(voce["oggetto"])):
            originale = _id(voce.get("message_id"))
        else:
            nota = intestazioni.get(f"indice:{prefisso}:{voce.get('id')}", {})
            if not sha or nota.get("impronta") != sha:
                if msgid:
                    fonti[f"casella_non_indicizzata:{voce.get('id')}"] = ""
                continue
            originale = _id(nota.get("msgid"))
        if originale in msgid:
            fonti[rif] = sha
    return fonti


class _Select:
    """Usa il contratto readonly del core PostgreSQL già risolto nella richiesta."""
    def __init__(self, core):
        self.core, self.righe = core, []

    def execute(self, sql, parametri=()):
        if not sql.lstrip().upper().startswith("SELECT"):
            raise ValueError("La consultazione ammette soltanto SELECT.")
        self.righe = [tuple(r.values()) if isinstance(r, Mapping) else r
                      for r in self.core.fetchall_readonly(sql, parametri)]
        return self

    def fetchall(self):
        return self.righe

    def fetchone(self):
        return self.righe[0] if self.righe else None


@contextmanager
def connessione_prove_storiche():
    from flask import g
    from web.services.document_intelligence_runtime import fascicoli_db_path
    from web.services.storage_runtime import get_request_storage_runtime, runtime_backend_cache_key

    profilo = get_request_storage_runtime(fascicoli_db_path())
    if profilo.uses_sqlite:
        conn = sqlite3.connect(f"file:{Path(profilo.studio_db_path).resolve().as_posix()}?mode=ro", uri=True)
        try:
            yield conn, False
        finally:
            conn.close()
    elif str(profilo.effective_mode).upper() == "POSTGRESQL":
        core = getattr(g, "_runtime_studio_db", None)
        if (core is None or getattr(g, "_runtime_studio_db_key", None) != runtime_backend_cache_key(profilo)
                or not callable(getattr(core, "fetchall_readonly", None))):
            raise RuntimeError("Backend core PostgreSQL della richiesta non disponibile per la consultazione.")
        yield _Select(core), True
    else:
        raise RuntimeError("Archivio SQL dello studio non disponibile per le prove PEC.")


def spedizioni_fascicolo_salvate(fascicolo):
    """Facade nativa consultiva: nessun bootstrap SQL/JSON e nessuna estrazione."""
    from web.helpers import _cfg
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.notifiche_pec_storiche_runtime import _casella_studio
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    tenant = _tenant_id()
    with connessione_prove_storiche() as (conn, postgres):
        presente = conn.execute("SELECT to_regclass('notification_historic_checks')" if postgres else
                                "SELECT name FROM sqlite_master WHERE type='table' AND name='notification_historic_checks'").fetchone()
        if not presente or not presente[0]:
            raise RegistroNotificheStoricheNonPreparato("Registro delle prove PEC storiche non preparato.")
        fonti = impronte_correnti_fascicolo(
            fascicolo, registro=registro_corrente(sola_lettura=True), tenant=tenant, conn=conn,
            percorso_casella=_cfg("EMAIL_CASELLA_DB"), tenant_letture=tenant_corrente())
        return spedizioni_salvate(conn, tenant=tenant, fascicolo_id=str(fascicolo.id),
                                   impronte_correnti=fonti, casella=_casella_studio())
