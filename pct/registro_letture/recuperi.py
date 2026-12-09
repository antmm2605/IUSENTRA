"""Bersagli persistenti di un recupero esplicito, senza rianalizzare i successi."""
from .controller_schema import require_prepared
from .modello import impronta_oggetto

from .lettori import LETTORI, applicabile_lettore


def prepara_conn(registro, conn, tenant, fascicolo, generazione):
    require_prepared(conn, postgres=registro.backend_kind == "postgres")
    if int(generazione) <= 0:
        raise ValueError("Generazione del recupero assente")
    now = registro._adesso()
    rows = conn.execute(
        "SELECT l.tipo,l.oggetto_id,l.sha256 AS letta,l.lettore,o.sha256,o.sha256_archivio,o.dimensione,o.origine "
        "FROM letture l JOIN letture_oggetti o ON o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id "
        "AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
        "WHERE l.tenant_id=? AND l.fascicolo_id=? AND o.presente=1 "
        "AND l.stato IN ('errore','non_leggibile','in_corso') AND l.lettore IN ("
        + ",".join("?" for _ in LETTORI) + ")",
        (str(tenant),str(fascicolo),*LETTORI)).fetchall()
    count = 0
    for row in rows:
        if row["letta"] != impronta_oggetto(dict(row)) or not applicabile_lettore(row["lettore"], row["origine"]):
            continue
        result = conn.execute(
            "INSERT INTO letture_lavori (tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,"
            "recovery_generation,aggiornato_il) VALUES(?,?,?,?,?,?,'pending',?,?) "
            "ON CONFLICT(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore) DO UPDATE SET "
            "stato='pending',token='',lease_until='',tentativi=0,disponibile_dal='',ultimo_errore='',"
            "recovery_generation=excluded.recovery_generation,aggiornato_il=excluded.aggiornato_il "
            "WHERE letture_lavori.recovery_generation<excluded.recovery_generation "
            "AND (letture_lavori.stato<>'running' OR letture_lavori.lease_until<=?) RETURNING oggetto_id",
            (str(tenant),str(fascicolo),row["tipo"],row["oggetto_id"],row["letta"],row["lettore"],
             int(generazione),now,now)).fetchone()
        count += result is not None
    return count


def richiedi_fonte(registro, tenant, fascicolo, oggetto, lettore):
    """Azione esplicita sul solo negativo corrente, senza coda di fascicoli fittizi."""
    from .controller_modello import Prenotazione
    from .pubblicazione import evento_corrente, verifica_evento, verifica_fonte
    from .repository import _lettore
    reader = _lettore(lettore)
    event = evento_corrente(registro)
    claim = Prenotazione(str(tenant), str(fascicolo), oggetto.tipo, oggetto.oggetto_id,
                         oggetto.impronta, reader, "", event)
    if event and (event.tenant, event.fascicolo) != (claim.tenant, claim.fascicolo):
        raise ValueError("Il recupero della fonte non appartiene all’evento")
    with registro.transazione_pubblicazione() as conn:
        require_prepared(conn, postgres=registro.backend_kind == "postgres")
        verifica_evento(registro, conn, event)
        verifica_fonte(registro, conn, claim)
        where = "tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=?"
        receipt = conn.execute("SELECT stato FROM letture WHERE " + where, claim.chiave).fetchone()
        if receipt and receipt["stato"] == "letto":
            return 0
        suffix = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
        work = conn.execute("SELECT * FROM letture_lavori WHERE " + where + suffix, claim.chiave).fetchone()
        now = registro._adesso()
        if work and work["stato"] == "running" and work["lease_until"] > now:
            return 0
        generation = int(work["recovery_generation"] if work else 0) + 1
        conn.execute("INSERT INTO letture_lavori "
                     "(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,recovery_generation,aggiornato_il) "
                     "VALUES(?,?,?,?,?,?,'pending',?,?) ON CONFLICT "
                     "(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore) DO UPDATE SET "
                     "stato='pending',token='',lease_until='',tentativi=0,disponibile_dal='',ultimo_errore='',"
                     "recovery_generation=excluded.recovery_generation,aggiornato_il=excluded.aggiornato_il",
                     (*claim.chiave, generation, now))
    return generation
