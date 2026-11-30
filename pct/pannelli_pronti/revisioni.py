"""Contatori di revisione delle fonti dei pannelli, aggiornati da trigger SQL.

Ogni tabella con una colonna del fascicolo (``fascicolo_id``, ``id_fascicolo``; per ``fascicoli`` la chiave ``id``)
incrementa il contatore del fascicolo toccato nella stessa transazione della scrittura: non serve fidarsi di
``modificato_il`` o ``updated_at``, che non tutti i percorsi aggiornano. Le tabelle senza fascicolo lette dai
pannelli incrementano un contatore per tabella. L'impronta legge i contatori con una query per chiave primaria.

I trigger si installano solo con la preparazione governata (``scripts/pannelli_pronti_prepara.py``), mai in una
richiesta web: senza trigger installati l'impronta non esiste e i pannelli si calcolano come prima.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from typing import Iterable

from pct.registro_letture.lettori import LETTORE_PERCORSO_CONCLUSO

VERSIONE_SCHEMA = 1
TABELLA_FASCICOLI = "pannelli_revisioni"
TABELLA_TABELLE = "pannelli_revisioni_tabelle"
TABELLA_SCHEMA = "pannelli_revisioni_schema"
PREFISSO_TRIGGER = "pannelli_rev_"
COLONNE_FASCICOLO = ("fascicolo_id", "id_fascicolo")
_COLONNE_TECNICHE_PEC = frozenset({"original_mime", "tentativi", "updated_at"})

# Tabelle derivate o di servizio: proiezioni ricalcolabili, code di consegna, indici di ricerca, cache. Una loro
# scrittura non cambia i dati che un pannello mostra (le loro fonti hanno già i propri trigger).
_DERIVATE_LETTURE = frozenset({"letture_eventi", "letture_eventi_esiti", "letture_sintesi_fascicolo"})
_ESCLUSE_ESATTE = frozenset({
    "transactional_outbox", "operational_live_revisions", "operational_live_tenant_revisions",
    "operational_live_tenant_meta", "sqlite_sequence", "_meta",
    # registro delle letture: la vista dell'utente si ricompone a ogni apertura del pannello «Letture»;
    # la cache della Lettura e la coda degli eventi sono derivate dalle tabelle dei fatti e degli oggetti.
    "letture_viste", "letture_payload_cache",
}) | _DERIVATE_LETTURE
_ESCLUSE_PREFISSI = (
    "fascicoli_list_", "pannelli_", "search_", "sqlite_", "calendar_query_", "email_mailbox_query_",
    "receipt_archive_query_", "controllo_",
)


def _nome_sicuro(valore: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(valore or "")):
        raise ValueError(f"Nome SQL non ammesso: {valore!r}")
    return str(valore)


def _colonne(conn, tabella: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info('{_nome_sicuro(tabella)}')")}


def esclusa(tabella: str) -> bool:
    nome = str(tabella or "").lower()
    return nome in _ESCLUSE_ESATTE or nome.startswith(_ESCLUSE_PREFISSI)


def colonna_fascicolo(conn, tabella: str) -> str:
    """La colonna che identifica il fascicolo nella tabella, o stringa vuota."""
    if tabella == "fascicoli":
        return "id"
    colonne = _colonne(conn, tabella)
    return next((c for c in COLONNE_FASCICOLO if c in colonne), "")


def tabelle_del_fascicolo(conn) -> list[tuple[str, str]]:
    """Le tabelle del database con una colonna del fascicolo, escluse le derivate."""
    righe = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    risultato = []
    for (nome,) in righe:
        nome = str(nome)
        if esclusa(nome) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", nome):
            continue
        colonna = colonna_fascicolo(conn, nome)
        if colonna:
            risultato.append((nome, colonna))
    return risultato


def tabelle_del_caso_di_notifica(conn) -> list[str]:
    """Tabelle delle notifiche legate al fascicolo solo attraverso il caso (``notification_case_id``).

    Per esempio ``notification_dati_atto_receipt_refs``: il fascicolo è quello del caso in ``notification_cases``.
    """
    if not {"id", "fascicolo_id"} <= _colonne(conn, "notification_cases"):
        return []
    righe = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    return [str(nome) for (nome,) in righe
            if not esclusa(str(nome)) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(nome))
            and not colonna_fascicolo(conn, str(nome)) and "notification_case_id" in _colonne(conn, str(nome))]


def _incrementa_fascicolo(espressione: str) -> str:
    return (f"INSERT INTO {TABELLA_FASCICOLI}(fascicolo_id,revisione) VALUES (CAST({espressione} AS TEXT),1) "
            f"ON CONFLICT(fascicolo_id) DO UPDATE SET revisione=revisione+1;")


def _incrementa_tabella(tabella: str) -> str:
    return (f"INSERT INTO {TABELLA_TABELLE}(tabella,revisione) VALUES ('{tabella}',1) "
            f"ON CONFLICT(tabella) DO UPDATE SET revisione=revisione+1;")


def _piano_per_fascicolo(tabella: str, nuovo: str, vecchio: str, *, variazione: str = "") -> dict[str, str]:
    base = f"{PREFISSO_TRIGGER}{tabella}"
    condizione_update = f" AND ({variazione})" if variazione else ""
    return {
        f"{base}_i": f"CREATE TRIGGER {base}_i AFTER INSERT ON {tabella} WHEN {nuovo} IS NOT NULL "
                     f"BEGIN {_incrementa_fascicolo(nuovo)} END",
        f"{base}_un": f"CREATE TRIGGER {base}_un AFTER UPDATE ON {tabella} WHEN {nuovo} IS NOT NULL{condizione_update} "
                      f"BEGIN {_incrementa_fascicolo(nuovo)} END",
        f"{base}_uo": f"CREATE TRIGGER {base}_uo AFTER UPDATE ON {tabella} WHEN {vecchio} IS NOT NULL "
                      f"AND NOT COALESCE({vecchio} = {nuovo}, 0) BEGIN {_incrementa_fascicolo(vecchio)} END",
        f"{base}_d": f"CREATE TRIGGER {base}_d AFTER DELETE ON {tabella} WHEN {vecchio} IS NOT NULL "
                     f"BEGIN {_incrementa_fascicolo(vecchio)} END",
    }


def _piano_agenda_storica_pre_ambiti() -> dict[str, str]:
    """Il legame di Agenda è nel dato SQL dati_json sugli studi già attivi."""
    def fascicolo(riga: str) -> str:
        dato = f"{riga}.dati_json"
        return (f"(CASE WHEN json_valid({dato}) THEN "
                f"NULLIF(TRIM(CAST(json_extract({dato}, '$.id_fascicolo') AS TEXT)), '') END)")

    nuovo, vecchio = fascicolo("NEW"), fascicolo("OLD")
    tabella = _incrementa_tabella("appuntamenti")
    # Le voci senza fascicolo possono essere ritrovate per RG: cambiandole va
    # rivista la proiezione anche quando l'associazione non è ancora registrata.
    return {
        **_piano_per_fascicolo("appuntamenti", nuovo, vecchio),
        "pannelli_rev_appuntamenti_ti":
            f"CREATE TRIGGER pannelli_rev_appuntamenti_ti AFTER INSERT ON appuntamenti WHEN {nuovo} IS NULL BEGIN {tabella} END",
        "pannelli_rev_appuntamenti_tu":
            f"CREATE TRIGGER pannelli_rev_appuntamenti_tu AFTER UPDATE ON appuntamenti "
            f"WHEN {nuovo} IS NULL OR {vecchio} IS NULL BEGIN {tabella} END",
        "pannelli_rev_appuntamenti_td":
            f"CREATE TRIGGER pannelli_rev_appuntamenti_td AFTER DELETE ON appuntamenti WHEN {vecchio} IS NULL BEGIN {tabella} END",
    }


def _fascicolo_della_pec(conn, tabella: str, colonne: set[str], riga: str) -> str:
    """Identifica il fascicolo solo da un collegamento registrato nel presidio."""
    if tabella == "pec_messages" and "linked_fascicolo_id" in colonne:
        valore = f"{riga}.linked_fascicolo_id"
    elif tabella in {"pec_fascicolo_documenti", "pec_fascicolo_documenti_messaggi"} and "fascicolo_id" in colonne:
        valore = f"{riga}.fascicolo_id"
    elif {"id", "linked_fascicolo_id"} <= _colonne(conn, "pec_messages"):
        if "message_id" in colonne:
            messaggio = f"{riga}.message_id"
        elif "legal_event_id" in colonne and {"id", "message_id"} <= _colonne(conn, "pec_legal_events"):
            messaggio = f"(SELECT message_id FROM pec_legal_events WHERE id={riga}.legal_event_id)"
        else:
            return ""
        valore = f"(SELECT linked_fascicolo_id FROM pec_messages WHERE id={messaggio})"
        if tabella == "pec_fascicolo_links" and "fascicolo_id" in colonne:
            # Una proposta per un altro fascicolo può cambiare le corrispondenze di studio.
            valore = f"(CASE WHEN {valore}={riga}.fascicolo_id THEN {valore} END)"
    else:
        return ""
    return f"NULLIF(TRIM({valore}), '')"


def _piano_pec_pre_ambiti(conn, tabella: str) -> dict[str, str]:
    colonne = _colonne(conn, tabella)
    monitorate = sorted(_nome_sicuro(c) for c in colonne - _COLONNE_TECNICHE_PEC)
    variazione = " OR ".join(f"NEW.{campo} IS NOT OLD.{campo}" for campo in monitorate)
    nuovo = _fascicolo_della_pec(conn, tabella, colonne, "NEW")
    vecchio = _fascicolo_della_pec(conn, tabella, colonne, "OLD")
    if nuovo:
        piano = _piano_per_fascicolo(tabella, nuovo, vecchio, variazione=variazione)
        globale = {
            "ti": f"{nuovo} IS NULL",
            "tu": f"({nuovo} IS NULL OR {vecchio} IS NULL) AND ({variazione})",
            "td": f"{vecchio} IS NULL",
        }
    else:
        piano = {}
        globale = {"tu": variazione}
    for sigla, azione in (("ti", "INSERT"), ("tu", "UPDATE"), ("td", "DELETE")):
        nome = f"{PREFISSO_TRIGGER}{tabella}_{sigla}"
        condizione = f" WHEN {globale[sigla]}" if globale.get(sigla) else ""
        piano[nome] = f"CREATE TRIGGER {nome} AFTER {azione} ON {tabella}{condizione} BEGIN {_incrementa_tabella(tabella)} END"
    return piano



def _piano_agenda_storica() -> dict[str, str]:
    piano = _piano_agenda_storica_pre_ambiti()
    guardia = "NOT EXISTS(SELECT 1 FROM pannelli_revisioni_scritture WHERE dominio='agenda')"
    def dati(riga):
        return (f"CASE WHEN json_valid({riga}.dati_json) THEN "
                f"json_remove({riga}.dati_json,'$.modificato_il','$.external_last_sync') ELSE {riga}.dati_json END")
    variazione = f"({dati('NEW')}) IS NOT ({dati('OLD')})"
    for nome, sql in tuple(piano.items()):
        if nome.endswith(("_ti", "_tu", "_td")):
            condizione = f"({guardia})"
            if nome.endswith("_tu"):
                condizione += f" AND ({variazione})"
            prima, resto = sql.split(" WHEN ", 1)
            precedente, corpo = resto.split(" BEGIN ", 1)
            piano[nome] = f"{prima} WHEN ({precedente}) AND {condizione} BEGIN {corpo}"
        elif nome.endswith("_un"):
            piano[nome] = sql.replace(" BEGIN ", f" AND ({variazione}) BEGIN ")
    return piano


def _piano_pec(conn, tabella: str) -> dict[str, str]:
    from .pec_fonti import piano_pec
    return piano_pec(conn, tabella)


def _piano_casella_pre_ambiti(conn):
    """Solo confronto con il piano storico della casella condivisa (nessuna installazione)."""
    tabella = "email_mailbox_records"
    colonne = [_nome_sicuro(str(row[1])) for row in conn.execute("PRAGMA table_info('email_mailbox_records')")]
    if not colonne:
        return {}
    variazione = " OR ".join(f"NEW.{campo} IS NOT OLD.{campo}" for campo in colonne)
    piano = {}
    for sigla, azione in (("ti", "INSERT"), ("tu", "UPDATE"), ("td", "DELETE")):
        nome = f"{PREFISSO_TRIGGER}{tabella}_{sigla}"
        condizione = f" WHEN {variazione}" if azione == "UPDATE" and variazione else ""
        piano[nome] = f"CREATE TRIGGER {nome} AFTER {azione} ON {tabella}{condizione} BEGIN {_incrementa_tabella(tabella)} END"
    return piano


def _solo_ambiti_nativi(conn, piano, installati, tabelle, sole_condivise):
    """Riconosce soltanto la transizione esatta dai trigger precedenti.

    Restringere la consegna delle stesse fonti ai fascicoli coinvolti conserva
    l'identità dei pannelli già validi. Tabelle o regole nuove la cambiano.
    """
    esistenti = {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    precedenti = dict(piano)
    for tabella in set(tabelle):
        if tabella not in esistenti:
            continue
        vecchi = None
        if sole_condivise and tabella.startswith("pec_"):
            vecchi = _piano_pec_pre_ambiti(conn, tabella)
        elif tabella == "appuntamenti" and "dati_json" in _colonne(conn, tabella) and not colonna_fascicolo(conn, tabella):
            vecchi = _piano_agenda_storica_pre_ambiti()
        if vecchi is None:
            continue
        correnti = _piano_pec(conn, tabella) if sole_condivise else _piano_agenda_storica()
        if any(piano.get(nome) != sql for nome, sql in correnti.items()):
            return False  # una regola ulteriore non è questa sola restrizione di ambito
        for nome in set(correnti) | set(vecchi):
            precedenti.pop(nome, None)
        precedenti.update(vecchi)
    if (not sole_condivise and "email_mailbox_records" in esistenti
            and "email_mailbox_records" not in tabelle and not colonna_fascicolo(conn, "email_mailbox_records")):
        precedenti.update(_piano_casella_pre_ambiti(conn))
    normalizza = lambda sql: sql.strip().rstrip(";")
    return set(installati) == set(precedenti) and all(
        normalizza(installati[nome][1]) == normalizza(sql) for nome, sql in precedenti.items())


def piano_trigger(
    conn, tabelle_senza_fascicolo: Iterable[str] = (), *, sole_tabelle_condivise: bool = False,
) -> dict[str, str]:
    """Nome → istruzione CREATE TRIGGER per tutte le fonti del database."""
    piano: dict[str, str] = {}
    for tabella, colonna in (() if sole_tabelle_condivise else tabelle_del_fascicolo(conn)):
        t, c = _nome_sicuro(tabella), _nome_sicuro(colonna)
        nuovo, vecchio = f"NEW.{c}", f"OLD.{c}"
        if t == "practice_audit_events":
            # Solo gli eventi che incidono sulla pratica (per esempio un override economico)
            # entrano nell'impronta. Il Registro consulta direttamente gli eventi.
            consultazione = "'DOC_VIEWED', 'DOC_DOWNLOADED', 'DOC_EIDAS_CHECKED'"
            nuovo = f"(CASE WHEN NEW.event_type NOT IN ({consultazione}) THEN {nuovo} END)"
            vecchio = f"(CASE WHEN OLD.event_type NOT IN ({consultazione}) THEN {vecchio} END)"
        if t == "letture_fascicoli":
            # L'esperienza del fascicolo chiuso è ricavata dalla Lettura stessa.
            # Salvarla non cambia le fonti della Lettura appena preparata.
            nuovo = f"(CASE WHEN NEW.lettore <> '{LETTORE_PERCORSO_CONCLUSO}' THEN {nuovo} END)"
            vecchio = f"(CASE WHEN OLD.lettore <> '{LETTORE_PERCORSO_CONCLUSO}' THEN {vecchio} END)"
        piano.update(_piano_per_fascicolo(t, nuovo, vecchio))
    for tabella in (() if sole_tabelle_condivise else tabelle_del_caso_di_notifica(conn)):
        t = _nome_sicuro(tabella)

        def del_caso(riga: str) -> str:
            return (f"(SELECT NULLIF(TRIM(CAST(fascicolo_id AS TEXT)), '') FROM notification_cases "
                    f"WHERE id={riga}.notification_case_id)")

        piano.update(_piano_per_fascicolo(t, del_caso("NEW"), del_caso("OLD")))
    esistenti = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for tabella in sorted(set(tabelle_senza_fascicolo)):
        if tabella not in esistenti or (not sole_tabelle_condivise and colonna_fascicolo(conn, tabella)):
            continue
        if sole_tabelle_condivise and tabella.startswith("pec_"):
            piano.update(_piano_pec(conn, tabella))
            continue
        if tabella == "appuntamenti" and any(
            row[1] == "dati_json" for row in conn.execute("PRAGMA table_info('appuntamenti')")
        ):
            piano.update(_piano_agenda_storica())
            continue
        t = _nome_sicuro(tabella)
        # Una tabella condivisa cambia l'impronta di tutti i fascicoli: un UPDATE che riscrive gli stessi valori
        # (salvataggi ripetuti della configurazione, sincronizzazioni della casella) non è una variazione.
        colonne = [_nome_sicuro(str(r[1])) for r in conn.execute(f"PRAGMA table_info('{t}')").fetchall()]
        variazione = " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in colonne)
        for sigla, azione in (("ti", "INSERT"), ("tu", "UPDATE"), ("td", "DELETE")):
            nome = f"{PREFISSO_TRIGGER}{t}_{sigla}"
            condizione = ""
            if sole_tabelle_condivise and azione == "UPDATE":
                # Archivio PEC: le colonne tecniche (tentativi, mime, aggiornamento) non sono variazioni.
                colonne_pec = sorted(_colonne(conn, t) - _COLONNE_TECNICHE_PEC)
                variazione_pec = " OR ".join(f"NEW.{_nome_sicuro(c)} IS NOT OLD.{c}" for c in colonne_pec)
                condizione = f" WHEN {variazione_pec}" if variazione_pec else ""
            elif azione == "UPDATE" and variazione:
                condizione = f" WHEN {variazione}"
            piano[nome] = f"CREATE TRIGGER {nome} AFTER {azione} ON {t}{condizione} BEGIN {_incrementa_tabella(t)} END"
    return piano


def firma_piano(piano: dict[str, str]) -> str:
    digest = hashlib.sha256(f"v{VERSIONE_SCHEMA}".encode())
    for nome in sorted(piano):
        digest.update(nome.encode() + b"\0" + piano[nome].encode() + b"\n")
    return digest.hexdigest()


def installa_schema(conn) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABELLA_FASCICOLI} ("
                 "fascicolo_id TEXT PRIMARY KEY, revisione INTEGER NOT NULL DEFAULT 0)")
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABELLA_TABELLE} ("
                 "tabella TEXT PRIMARY KEY, revisione INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS pannelli_revisioni_scritture (dominio TEXT PRIMARY KEY)")
    conn.execute(f"CREATE TABLE IF NOT EXISTS {TABELLA_SCHEMA} ("
                 "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), firma TEXT NOT NULL, installato_il TEXT NOT NULL, "
                 "firma_fonti TEXT NOT NULL DEFAULT '')")
    if "firma_fonti" not in _colonne(conn, TABELLA_SCHEMA):
        conn.execute(f"ALTER TABLE {TABELLA_SCHEMA} ADD COLUMN firma_fonti TEXT NOT NULL DEFAULT ''")


def installa(
    conn, tabelle_senza_fascicolo: Iterable[str] = (), *, sole_tabelle_condivise: bool = False,
) -> dict[str, int | str | bool]:
    """Installa (o riallinea) i trigger. Idempotente; il chiamante gestisce la transazione e il backup."""
    from datetime import UTC, datetime

    tabelle_senza_fascicolo = tuple(tabelle_senza_fascicolo)
    installa_schema(conn)
    piano = piano_trigger(conn, tabelle_senza_fascicolo, sole_tabelle_condivise=sole_tabelle_condivise)
    firma = firma_piano(piano)
    attuale = conn.execute(f"SELECT firma FROM {TABELLA_SCHEMA} WHERE singleton=1").fetchone()
    presenti = {str(r[0]) for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE ?", (PREFISSO_TRIGGER + "%",)).fetchall()}
    if attuale is not None and str(attuale[0]) == firma and presenti == set(piano):
        return {"cambiato": False, "trigger": len(piano), "firma": firma}
    firma_precedente = stato(conn)
    installati = {str(nome): (str(tabella), str(sql or "")) for nome, tabella, sql in conn.execute(
        "SELECT name,tbl_name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE ?",
        (PREFISSO_TRIGGER + "%",)).fetchall()}
    rimossi = set(installati) - set(piano)
    # Togliere solo trigger di code/cache derivate non cambia una fonte giuridica.
    # Conserva l'identità delle fonti: il deploy non rende superati i pannelli validi.
    sole_derivate = bool(firma_precedente and rimossi) and all(
        installati[nome][0] in _DERIVATE_LETTURE for nome in rimossi) and all(
        nome in installati and installati[nome][1].strip().rstrip(";") == sql.strip().rstrip(";")
        for nome, sql in piano.items())
    ambiti_nativi = bool(firma_precedente) and _solo_ambiti_nativi(
        conn, piano, installati, tabelle_senza_fascicolo, sole_tabelle_condivise)
    firma_fonti = firma_precedente if sole_derivate or ambiti_nativi else firma
    for nome in sorted(presenti):
        conn.execute(f"DROP TRIGGER IF EXISTS {_nome_sicuro(nome)}")
    for nome in sorted(piano):
        conn.execute(piano[nome])
    adesso = datetime.now(UTC).isoformat()
    conn.execute(f"INSERT INTO {TABELLA_SCHEMA}(singleton,firma,installato_il,firma_fonti) VALUES (1,?,?,?) "
                 "ON CONFLICT(singleton) DO UPDATE SET firma=excluded.firma, installato_il=excluded.installato_il, "
                 "firma_fonti=excluded.firma_fonti", (firma, adesso, firma_fonti))
    # Le fonti nuove cambiano identità; la sola rimozione di trigger derivati conserva i pannelli validi.
    return {"cambiato": True, "trigger": len(piano), "firma": firma}


def stato_piano(conn) -> str:
    """Firma del piano installato, distinta dall'identità delle fonti dei pannelli."""
    try:
        riga = conn.execute(f"SELECT firma FROM {TABELLA_SCHEMA} WHERE singleton=1").fetchone()
    except Exception:
        return ""
    return str(riga[0]) if riga else ""


def leggi(conn, fascicolo_id: str) -> tuple[str, int, tuple[tuple[str, int], ...]]:
    """(firma dei trigger, revisione del fascicolo, revisioni delle tabelle senza fascicolo)."""
    firma = stato(conn)
    if not firma:
        return "", 0, ()
    riga = conn.execute(f"SELECT revisione FROM {TABELLA_FASCICOLI} WHERE fascicolo_id=?",
                        (str(fascicolo_id),)).fetchone()
    tabelle = tuple((str(r[0]), int(r[1])) for r in conn.execute(
        f"SELECT tabella, revisione FROM {TABELLA_TABELLE} ORDER BY tabella").fetchall())
    return firma, int(riga[0]) if riga else 0, tabelle


def stato(conn) -> str:
    """Identità delle fonti; compatibile anche con archivi precedenti alla separazione del piano."""
    try:
        cursor = conn.execute(f"SELECT * FROM {TABELLA_SCHEMA} WHERE singleton=1")
        row = cursor.fetchone()
        values = dict(zip((column[0] for column in cursor.description), row, strict=True)) if row else {}
    except sqlite3.Error:
        return ""
    return str(values.get("firma_fonti") or values.get("firma") or "")
