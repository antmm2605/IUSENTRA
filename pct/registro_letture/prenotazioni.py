"""Prenotazioni per fonte/impronta/lettore nello stesso registro SQL."""
import uuid
from dataclasses import replace

from .controller_modello import EsitoPrenotazione, Prenotazione, StatoPrenotazione
from .controller_schema import require_prepared
from .proprieta_legacy import verifica_proprieta_legacy
from .event_retry import LEASE_SECONDS, deadline
from .pubblicazione import (
    evento_corrente, pubblicazione_lettura, transazione, verifica_evento, verifica_fonte,
)

FILTRO = "tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=?"


def prenota(registro, tenant, fascicolo, oggetto, lettore):
    from .repository import _lettore
    reader = _lettore(lettore)
    evento = evento_corrente(registro)
    claim = Prenotazione(str(tenant), str(fascicolo), oggetto.tipo, oggetto.oggetto_id,
                         oggetto.impronta, reader, uuid.uuid4().hex, evento)
    now = registro._adesso()
    with transazione(registro) as conn:
        require_prepared(conn, postgres=registro.backend_kind == "postgres")
        if evento and (evento.tenant, evento.fascicolo) != (claim.tenant, claim.fascicolo):
            raise ValueError("La fonte non appartiene all'evento")
        verifica_evento(registro, conn, evento)
        verifica_fonte(registro, conn, claim)
        receipt = conn.execute("SELECT stato FROM letture WHERE " + FILTRO, claim.chiave).fetchone()
        if receipt and receipt["stato"] == "letto":
            return EsitoPrenotazione(StatoPrenotazione.GIA_LETTO)
        verifica_proprieta_legacy(
            conn, tenant, fascicolo, oggetto,
            proprietario_esplicito=getattr(registro, "_proprietario_legacy_esplicito", None))
        conn.execute("INSERT INTO letture_lavori "
                     "(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,aggiornato_il) "
                     "VALUES(?,?,?,?,?,?,'pending',?) ON CONFLICT DO NOTHING", (*claim.chiave, now))
        suffix = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
        row = conn.execute("SELECT * FROM letture_lavori WHERE " + FILTRO + suffix, claim.chiave).fetchone()
        if row["stato"] == "running" and row["lease_until"] > now:
            return EsitoPrenotazione(StatoPrenotazione.OCCUPATA)
        if row["stato"] == "failed" or (row["disponibile_dal"] and row["disponibile_dal"] > now):
            return EsitoPrenotazione(StatoPrenotazione.NON_RICHIESTA)
        if receipt and receipt["stato"] in {"errore", "non_leggibile"} and not row["recovery_generation"]:
            return EsitoPrenotazione(StatoPrenotazione.NON_RICHIESTA)
        conn.execute("UPDATE letture_lavori SET stato='running',token=?,lease_until=?,"
                     "tentativi=tentativi+1,aggiornato_il=? WHERE " + FILTRO,
                     (claim.token, deadline(now, LEASE_SECONDS), now, *claim.chiave))
    return EsitoPrenotazione(StatoPrenotazione.ACQUISITA, replace(
        claim, recupero_generazione=int(row["recovery_generation"]), tentativi=int(row["tentativi"] or 0) + 1))


def rinnova(registro, claim):
    with pubblicazione_lettura(registro, claim) as conn:
        conn.execute("UPDATE letture_lavori SET lease_until=?,aggiornato_il=? WHERE " + FILTRO + " AND token=?",
                     (deadline(registro._adesso(), LEASE_SECONDS), registro._adesso(), *claim.chiave, claim.token))
    return True


def concludi(conn, registro, claim, stato, esito):
    """Dentro la pubblicazione: ricevuta e avanzamento si confermano insieme."""
    target = "completed" if stato == "letto" else ("pending" if stato == "in_corso" else "failed")
    motivo = str((esito or {}).get("causa") or (esito or {}).get("motivo") or "")[:500]
    conn.execute("UPDATE letture_lavori SET stato=?,token='',lease_until='',"
                 "ultimo_errore=?,aggiornato_il=? WHERE " + FILTRO + " AND token=?",
                 (target, motivo, registro._adesso(), *claim.chiave, claim.token))


def richiesti(registro, tenant, fascicolo, lettore):
    """Bersagli espliciti: non rende nuovamente eleggibili tutti gli errori."""
    now = registro._adesso()
    with registro.connection() as conn:
        require_prepared(conn, postgres=registro.backend_kind == "postgres")
        rows = conn.execute("SELECT tipo,oggetto_id,sha256,aggiornato_il FROM letture_lavori "
                            "WHERE tenant_id=? AND fascicolo_id=? AND lettore=? AND recovery_generation>0 "
                            "AND (stato='pending' OR (stato='running' AND lease_until<=?)) "
                            "AND (disponibile_dal='' OR disponibile_dal<=?) ORDER BY aggiornato_il,tipo,oggetto_id",
                            (str(tenant),str(fascicolo),str(lettore),now,now)).fetchall()
    return {(row["tipo"],row["oggetto_id"],row["sha256"]): row["aggiornato_il"] for row in rows}


def chiudi_interrotto(registro, claim, *, incolpevole=True):
    """Rilascia solo il proprio token, senza ricevuta negativa: nessuna prenotazione resta appesa.

    ``incolpevole`` (guasto del sistema, non del documento): il tentativo non si conta. Se la fonte o
    l'evento non sono più quelli prenotati la pubblicazione è rifiutata, ma il token è nostro e univoco:
    la riga del lavoro si libera comunque, senza toccare ricevute né fatti.
    """
    from .controller_modello import PrenotazionePersa
    if claim is None:
        return
    sql = ("UPDATE letture_lavori SET stato='pending',token='',lease_until='',"
           + ("tentativi=CASE WHEN tentativi>0 THEN tentativi-1 ELSE 0 END," if incolpevole else "")
           + "aggiornato_il=? WHERE " + FILTRO + " AND token=?")
    parametri = (registro._adesso(), *claim.chiave, claim.token)
    try:
        with pubblicazione_lettura(registro, claim) as conn:
            conn.execute(sql, parametri)
    except PrenotazionePersa:
        with transazione(registro) as conn:
            conn.execute(sql, parametri)
