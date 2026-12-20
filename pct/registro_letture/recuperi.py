"""Bersagli persistenti di un recupero esplicito, senza rianalizzare i successi."""
from .controller_schema import require_prepared
from .modello import errore_storico_scadenze_pdf, impronta_oggetto

from .lettori import LETTORI, applicabile_lettore


# Una ricevuta negativa senza una causa del documento: la lettura non è arrivata in fondo (arresto del
# processo, turno scaduto, bersaglio mai registrato). «Lettura precedente non completata.» è il motivo che il
# vecchio registratore dell'indice scriveva quando non aveva una causa; «recupero_mirato_necessario» è quello del
# controller. File troppo grande, pagine illeggibili, file alterato hanno il loro codice e restano errori.
MOTIVI_LETTURA_INTERROTTA = frozenset({"Lettura precedente non completata.", "recupero_mirato_necessario"})
_CODICI_SENZA_CAUSA = frozenset({"", "source_processing_failed", "recupero_mirato_necessario"})


def lettura_interrotta(esito) -> bool:
    """Vero se l'esito negativo dice solo che la lettura non si è conclusa, non perché il documento non si legge."""
    if isinstance(esito, str):
        import json
        try:
            esito = json.loads(esito or "{}")
        except ValueError:
            return False
    if not isinstance(esito, dict):
        return False
    return (str(esito.get("motivo") or "").strip() in MOTIVI_LETTURA_INTERROTTA
            and str(esito.get("error_code") or "").strip() in _CODICI_SENZA_CAUSA)


def fascicoli_con_letture_interrotte(registro, tenant, lettore, *, limite, tipi=("documento",)):
    """Fascicoli con letture interrotte della revisione corrente non ancora richieste, i più vecchi per primi.

    Sola consultazione del registro: nessun file aperto. Un fascicolo le cui letture interrotte hanno già un
    bersaglio in attesa non torna nell'elenco (lo sta già leggendo la coda).
    """
    if int(limite) <= 0:
        return []
    tipi = tuple(str(tipo) for tipo in tipi)
    with registro.connection() as conn:
        require_prepared(conn, postgres=registro.backend_kind == "postgres")
        rows = conn.execute(
            "SELECT l.fascicolo_id,l.tipo,l.oggetto_id,l.sha256 AS letta,l.esito_json,l.aggiornato_il,"
            "o.sha256,o.sha256_archivio,o.dimensione,o.origine "
            "FROM letture l JOIN letture_oggetti o ON o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id "
            "AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
            "WHERE l.tenant_id=? AND l.lettore=? AND l.stato='errore' AND o.presente=1 "
            "AND l.tipo IN (" + ",".join("?" for _ in tipi) + ")",
            (str(tenant), str(lettore), *tipi)).fetchall()
        richiesti = {(row["fascicolo_id"], row["tipo"], row["oggetto_id"], row["sha256"]) for row in conn.execute(
            "SELECT fascicolo_id,tipo,oggetto_id,sha256 FROM letture_lavori WHERE tenant_id=? AND lettore=? "
            "AND recovery_generation>0 AND stato IN ('pending','running')", (str(tenant), str(lettore))).fetchall()}
    piu_vecchia: dict[str, str] = {}
    for row in rows:
        if (row["letta"] != impronta_oggetto(dict(row)) or not applicabile_lettore(lettore, row["origine"])
                or not lettura_interrotta(row["esito_json"])
                or (row["fascicolo_id"], row["tipo"], row["oggetto_id"], row["letta"]) in richiesti):
            continue
        fascicolo, quando = str(row["fascicolo_id"]), str(row["aggiornato_il"] or "")
        if fascicolo not in piu_vecchia or quando < piu_vecchia[fascicolo]:
            piu_vecchia[fascicolo] = quando
    return [fascicolo for fascicolo, _ in sorted(piu_vecchia.items(), key=lambda item: (item[1], item[0]))][:int(limite)]


def _normalizza_errore_storico(registro, conn, chiave, esito_json, adesso):
    """Solo nel recupero: corregge la ricevuta certa insieme alla richiesta, con CAS."""
    from .controller_modello import Prenotazione
    from .pubblicazione import verifica_fonte

    verifica_fonte(registro, conn, Prenotazione(*chiave, token=""))
    return conn.execute(
        "UPDATE letture SET stato='errore',aggiornato_il=? WHERE tenant_id=? AND fascicolo_id=? "
        "AND tipo=? AND oggetto_id=? AND sha256=? AND lettore=? AND stato='letto' AND esito_json=? RETURNING id",
        (adesso, *chiave, esito_json),
    ).fetchone() is not None


def prepara_conn(registro, conn, tenant, fascicolo, generazione):
    require_prepared(conn, postgres=registro.backend_kind == "postgres")
    if int(generazione) <= 0:
        raise ValueError("Generazione del recupero assente")
    now = registro._adesso()
    rows = conn.execute(
        "SELECT l.tipo,l.oggetto_id,l.sha256 AS letta,l.lettore,l.stato,l.esito_json,"
        "o.sha256,o.sha256_archivio,o.dimensione,o.origine "
        "FROM letture l JOIN letture_oggetti o ON o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id "
        "AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
        "WHERE l.tenant_id=? AND l.fascicolo_id=? AND o.presente=1 "
        "AND (l.stato IN ('errore','non_leggibile','in_corso') "
        "OR (l.lettore='scadenze_pdf' AND l.stato='letto')) AND l.lettore IN ("
        + ",".join("?" for _ in LETTORI) + ")",
        (str(tenant),str(fascicolo),*LETTORI)).fetchall()
    count = 0
    for row in rows:
        if row["letta"] != impronta_oggetto(dict(row)) or not applicabile_lettore(row["lettore"], row["origine"]):
            continue
        if row["stato"] == "letto":
            if not errore_storico_scadenze_pdf(row["lettore"], row["stato"], row["esito_json"]):
                continue
            key = (str(tenant), str(fascicolo), row["tipo"], row["oggetto_id"], row["letta"], row["lettore"])
            if not _normalizza_errore_storico(registro, conn, key, row["esito_json"], now):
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
        receipt = conn.execute("SELECT stato,esito_json FROM letture WHERE " + where, claim.chiave).fetchone()
        storico = bool(receipt and errore_storico_scadenze_pdf(reader, receipt["stato"], receipt["esito_json"]))
        if receipt and receipt["stato"] == "letto" and not storico:
            return 0
        suffix = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
        work = conn.execute("SELECT * FROM letture_lavori WHERE " + where + suffix, claim.chiave).fetchone()
        now = registro._adesso()
        if work and work["stato"] == "running" and work["lease_until"] > now:
            return 0
        if storico and not _normalizza_errore_storico(registro, conn, claim.chiave, receipt["esito_json"], now):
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


def richiedi_lettore(registro, conn, tenant, fascicolo, lettore, tipi=("documento",), *, solo_interrotte=False,
                     oggetti=None):
    """Azione esplicita («Riprova errori»): bersagli delle sole fonti in errore di un lettore.

    Fotografa le ricevute ``errore`` correnti del lettore indicato e le rende di nuovo prenotabili, senza
    toccare i successi, gli altri lettori o l'evento del fascicolo: vale anche con un evento in attesa o in
    lavoro, perché il bersaglio vive in ``letture_lavori.recovery_generation`` e non nella coda degli eventi.
    Senza doppioni: una fonte in lavorazione, o già richiesta e non ancora tentata, resta com'è.
    ``solo_interrotte`` (recupero notturno): soltanto le letture non concluse; gli errori con una causa del
    documento restano errori finché l'avvocato non li riprova.
    """
    require_prepared(conn, postgres=registro.backend_kind == "postgres")
    tipi = tuple(str(tipo) for tipo in tipi)
    if not tipi:
        raise ValueError("Tipi di fonte assenti per il recupero")
    now = registro._adesso()
    rows = conn.execute(
        "SELECT l.tipo,l.oggetto_id,l.sha256 AS letta,l.esito_json,o.sha256,o.sha256_archivio,o.dimensione,o.origine "
        "FROM letture l JOIN letture_oggetti o ON o.tenant_id=l.tenant_id AND o.fascicolo_id=l.fascicolo_id "
        "AND o.tipo=l.tipo AND o.oggetto_id=l.oggetto_id "
        "WHERE l.tenant_id=? AND l.fascicolo_id=? AND l.lettore=? AND l.stato='errore' AND o.presente=1 "
        "AND l.tipo IN (" + ",".join("?" for _ in tipi) + ") ORDER BY l.tipo,l.oggetto_id",
        (str(tenant), str(fascicolo), str(lettore), *tipi)).fetchall()
    esito = {"in_errore": 0, "richiesti": 0, "gia_richiesti": 0}
    for row in rows:
        if row["letta"] != impronta_oggetto(dict(row)) or not applicabile_lettore(lettore, row["origine"]):
            continue  # ricevuta di una revisione superata: non è l'errore della fonte corrente
        if solo_interrotte and not lettura_interrotta(row["esito_json"]):
            continue
        if oggetti is not None and row["oggetto_id"] not in oggetti:
            continue  # riparazione automatica: solo i documenti indicati, gli altri errori restano com'erano
        esito["in_errore"] += 1
        result = conn.execute(
            "INSERT INTO letture_lavori (tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore,stato,"
            "recovery_generation,aggiornato_il) VALUES(?,?,?,?,?,?,'pending',1,?) "
            "ON CONFLICT(tenant_id,fascicolo_id,tipo,oggetto_id,sha256,lettore) DO UPDATE SET "
            "stato='pending',token='',lease_until='',tentativi=0,disponibile_dal='',ultimo_errore='',"
            "recovery_generation=letture_lavori.recovery_generation+1,aggiornato_il=excluded.aggiornato_il "
            "WHERE (letture_lavori.stato<>'running' OR letture_lavori.lease_until<=?) "
            "AND NOT (letture_lavori.stato='pending' AND letture_lavori.recovery_generation>0 "
            "AND letture_lavori.tentativi=0) RETURNING oggetto_id",
            (str(tenant), str(fascicolo), row["tipo"], row["oggetto_id"], row["letta"], str(lettore), now, now)).fetchone()
        esito["richiesti" if result is not None else "gia_richiesti"] += 1
    return esito
