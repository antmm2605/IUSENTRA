"""Prenotazioni persistenti delle consegne; nessuna lettura di originali."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import json
from uuid import uuid4

from .controller_modello import PrenotazionePersa
from .event_retry import deadline
from .pubblicazione import identita

_ATTIVA = ContextVar("letture_consegna_attiva", default=None)
SCHEMA = """CREATE TABLE IF NOT EXISTS letture_consegne_lavori (
    tenant_id TEXT NOT NULL, fascicolo_id TEXT NOT NULL, presidio TEXT NOT NULL,
    token TEXT NOT NULL DEFAULT '', lease_until TEXT NOT NULL DEFAULT '',
    generazione BIGINT NOT NULL DEFAULT 0, aggiornato_il TEXT NOT NULL,
    PRIMARY KEY (tenant_id,fascicolo_id,presidio))"""
VERSIONI = """CREATE TABLE IF NOT EXISTS letture_consegne_versioni (
    tenant_id TEXT NOT NULL, fascicolo_id TEXT NOT NULL, fatto_id TEXT NOT NULL,
    presidio TEXT NOT NULL, impronta_fatto TEXT NOT NULL, aggiornato_il TEXT NOT NULL,
    PRIMARY KEY (tenant_id,fascicolo_id,fatto_id,presidio))"""


@dataclass(frozen=True)
class PrenotazioneConsegna:
    tenant: str
    fascicolo: str
    presidio: str
    token: str
    generazione: int

    @property
    def chiave(self):
        return self.tenant, self.fascicolo, self.presidio


def assicura_schema_consegne(conn, *, postgres=False):
    """Solo provisioning di un archivio nuovo o preparazione dopo backup."""
    conn.execute(SCHEMA)
    conn.execute(VERSIONI)


def impronta_fatto(fatto):
    """Revisione semantica: una correzione va consegnata, il solo orario di lettura no."""
    data = fatto.to_dict()
    data.pop("letto_il", None)
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def prenota(registro, tenant, fascicolo, presidio="presidi", *, secondi=120):
    scope = tuple(str(value or "").strip() for value in (tenant, fascicolo, presidio))
    if not all(scope) or not 1 <= int(secondi) <= 600:
        raise ValueError("Ambito o durata della consegna non validi.")
    now = registro._adesso()
    until = deadline(now, int(secondi))
    token = uuid4().hex
    with registro.transazione_pubblicazione() as conn:
        registro.verifica_evento_corrente(conn, tenant_id=scope[0], fascicolo_id=scope[1])
        row = conn.execute(
            "INSERT INTO letture_consegne_lavori "
            "(tenant_id,fascicolo_id,presidio,token,lease_until,generazione,aggiornato_il) "
            "VALUES(?,?,?,?,?,1,?) ON CONFLICT(tenant_id,fascicolo_id,presidio) DO UPDATE SET "
            "token=excluded.token,lease_until=excluded.lease_until,"
            "generazione=letture_consegne_lavori.generazione+1,aggiornato_il=excluded.aggiornato_il "
            "WHERE letture_consegne_lavori.token='' OR letture_consegne_lavori.lease_until<=? "
            "RETURNING generazione", (*scope, token, until, now, now),
        ).fetchone()
        return PrenotazioneConsegna(*scope, token, int(row[0])) if row else None


def verifica(registro, conn, claim):
    registro.verifica_evento_corrente(conn, tenant_id=claim.tenant, fascicolo_id=claim.fascicolo)
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute(
        "SELECT token,lease_until,generazione FROM letture_consegne_lavori "
        "WHERE tenant_id=? AND fascicolo_id=? AND presidio=?" + lock, claim.chiave,
    ).fetchone()
    if (not row or row["token"] != claim.token or int(row["generazione"]) != claim.generazione
            or row["lease_until"] <= registro._adesso()):
        raise PrenotazionePersa("Consegna non più autorizzata: nessuna conferma del vecchio lavoratore.")


def verifica_ambito_attivo(registro, conn, tenant, fascicolo, presidio):
    active = _ATTIVA.get()
    if active is None:
        return
    identity, claim = active
    if (identity != identita(registro) or (tenant, fascicolo) != (claim.tenant, claim.fascicolo)
            or claim.presidio not in {"presidi", presidio}):
        raise PrenotazionePersa("La conferma non appartiene alla consegna in corso.")
    verifica(registro, conn, claim)


def _fatti_correnti_bloccati(registro, conn, claim):
    from pct.archivio_letture.deduplica import fatti_canonici

    # Stesso ordine dei motori: inventario prima dei fatti. Le fonti e le
    # correzioni restano ferme solo durante le scritture SQL dei destinatari.
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    conn.execute(
        "SELECT tipo,oggetto_id FROM letture_oggetti WHERE tenant_id=? AND fascicolo_id=? "
        "ORDER BY tipo,oggetto_id" + lock, (claim.tenant, claim.fascicolo),
    ).fetchall()
    conn.execute(
        "SELECT id FROM letture_fatti WHERE tenant_id=? AND fascicolo_id=? ORDER BY id" + lock,
        (claim.tenant, claim.fascicolo),
    ).fetchall()
    return fatti_canonici(registro.fatti(claim.tenant, claim.fascicolo,
                                         verifiche=("verificata", "corretta")))


@contextmanager
def pubblicazione(registro, claim, fatti=None):
    """Consegna dello snapshot corrente, con conferma nella stessa transazione.

    I destinatari non aprono documenti. Se il loro database è distinto, un
    arresto dopo la scrittura si recupera tramite la stessa identità stabile.
    I lock impediscono subentro, correzioni e cambio fonte durante il lotto.
    """
    with registro.transazione_pubblicazione() as conn:
        verifica(registro, conn, claim)
        correnti = _fatti_correnti_bloccati(registro, conn, claim)
        if fatti is not None:
            attesi = {f.id: impronta_fatto(f) for f in fatti}
            disponibili = {f.id: impronta_fatto(f) for f in correnti}
            if any(disponibili.get(key) != value for key, value in attesi.items()):
                raise PrenotazionePersa("I fatti sono cambiati prima della consegna.")
            correnti = [f for f in correnti if f.id in attesi]
        context = _ATTIVA.set((identita(registro), claim))
        try:
            yield correnti
            verifica(registro, conn, claim)
            conn.execute(
                "UPDATE letture_consegne_lavori SET token='',lease_until='',aggiornato_il=? "
                "WHERE tenant_id=? AND fascicolo_id=? AND presidio=? AND token=? AND generazione=?",
                (registro._adesso(), *claim.chiave, claim.token, claim.generazione),
            )
        finally:
            _ATTIVA.reset(context)


def rilascia(registro, claim):
    """Solo il proprietario può rilasciare un tentativo fallito."""
    with registro.transazione_pubblicazione() as conn:
        registro.verifica_evento_corrente(conn, tenant_id=claim.tenant, fascicolo_id=claim.fascicolo)
        conn.execute(
            "UPDATE letture_consegne_lavori SET token='',lease_until='',aggiornato_il=? "
            "WHERE tenant_id=? AND fascicolo_id=? AND presidio=? AND token=? AND generazione=?",
            (registro._adesso(), *claim.chiave, claim.token, claim.generazione),
        )
