"""Completamento nativo delle sole scadenze di notifica con prove SQL correnti."""
from __future__ import annotations

from copy import copy, deepcopy
from datetime import datetime, timezone
import hashlib
import json
from types import SimpleNamespace

from pct.scadenziario import StatoTermine
from pct.scadenziario_sql_writer import encode_model, write_changes
from web.services.obblighi_notifica_prove_sql import identita_prova, prova_completamento


class ProvaNotificaSuperata(RuntimeError):
    """La prova o la sua fonte è cambiata: nessuna chiusura della scadenza."""


class RevisioneManualeNecessaria(ProvaNotificaSuperata):
    """Una modifica professionale non può essere sovrascritta automaticamente."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _fingerprint_completamento(scadenza):
    value = scadenza.to_dict()
    # La priorità varia automaticamente con la distanza dalla scadenza.
    value.pop("priorita", None)
    return _hash(_json(value))


def _trace(scadenza):
    value = json.loads(scadenza.trace_json or "[]")
    return value if isinstance(value, list) else [value]


def _spedizioni_correnti(fascicolo):
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate
    return spedizioni_fascicolo_salvate(fascicolo)


def _fascicolo_corrente(conn, fascicolo, *, postgres):
    suffix = " FOR UPDATE" if postgres else ""
    row = conn.execute("SELECT documenti_json FROM fascicoli WHERE id=?" + suffix,
                       (str(fascicolo.id),)).fetchone()
    if row is None:
        raise ProvaNotificaSuperata("Fascicolo non presente nell'archivio proprietario.")
    documents = json.loads(row[0] or "[]")
    if not isinstance(documents, list) or any(not isinstance(item, dict) for item in documents):
        raise ProvaNotificaSuperata("Inventario documentale non valido.")
    current = copy(fascicolo)
    current.documenti = [SimpleNamespace(**item) for item in documents]
    return current


def _riga_prova(conn, proof, *, postgres):
    suffix = " FOR UPDATE" if postgres else ""
    row = conn.execute(
        "SELECT dettagli_json FROM notification_historic_checks "
        "WHERE tenant_id=? AND fascicolo_id=? AND ambito='spedizione' AND riferimento=?" + suffix,
        (proof["tenant"], proof["fascicolo_id"], proof["riferimento"])).fetchone()
    return str(row[0]) if row else None


def _convalida(conn, fascicolo, proof, *, postgres):
    if str(fascicolo.id) != proof["fascicolo_id"]:
        raise ProvaNotificaSuperata("La prova appartiene a un altro fascicolo.")
    current = _fascicolo_corrente(conn, fascicolo, postgres=postgres)
    raw = _riga_prova(conn, proof, postgres=postgres)
    if raw is None or _hash(raw) != proof["revisione_sql"]:
        raise ProvaNotificaSuperata("La prova SQL è stata aggiornata o rimossa.")
    saved = json.loads(raw)
    if saved.get("provata") is not True or saved.get("_impronta_fonti") != proof["impronta_fonti"]:
        raise ProvaNotificaSuperata("La spedizione non dispone più di una prova completa.")
    match = next((item for item in _spedizioni_correnti(current)
                  if item.get("tenant") == proof["tenant"]
                  and item.get("fascicolo_id") == proof["fascicolo_id"]
                  and item.get("riferimento") == proof["riferimento"]), None)
    if (match is None or match.get("corrente") is not True or match.get("provata") is not True
            or match.get("revisione_sql") != proof["revisione_sql"]
            or match.get("impronta_fonti") != proof["impronta_fonti"]):
        raise ProvaNotificaSuperata("Una dipendenza della prova è cambiata: riesame necessario.")


def _istante_consegna(proof):
    instants = []
    for row in proof["consegne"]:
        raw = str(row.get("data") or "")
        try:
            instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProvaNotificaSuperata("Data certificata della consegna mancante.") from exc
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ProvaNotificaSuperata("La data certificata della consegna non indica il fuso.")
        instants.append(instant.astimezone(timezone.utc))
    if not instants:
        raise ProvaNotificaSuperata("Mancano le consegne certificate.")
    return max(instants).isoformat()


def _audit(conn, *, scadenza, action, record):
    identifier = _hash(_json([scadenza.id, action, record]))
    conn.execute(
        "INSERT INTO audit_log (id,timestamp,id_utente,username,azione,risorsa_tipo,risorsa_id,dettagli,esito) "
        "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
        (identifier, record["registrato_il"], "sistema", "controllore-letture",
         action, "scadenza", scadenza.id, _json(record), "OK"))


def completa_da_prova(fascicolo, obbligo, gestore, scadenza):
    """Conferma prova, destinatario SQL e audit nella stessa transazione nativa.

    Le dipendenze di casella possono risiedere in un altro database: vengono
    ricontrollate prima del commit; i successivi eventi riaprono il riesame.
    Non viene dichiarata una transazione distribuita.
    """
    proof = prova_completamento(obbligo)
    if proof is None:
        return False
    if scadenza.stato in {StatoTermine.COMPLETATO, StatoTermine.ANNULLATO}:
        return False
    if (str(scadenza.id_fascicolo) != str(fascicolo.id)
            or scadenza.titolo != f"Notificare {obbligo['atti']}"[:120]):
        raise ProvaNotificaSuperata("La scadenza è stata riassegnata o descrive un altro adempimento.")
    database = getattr(gestore, "_studio_db", None)
    if database is None or not getattr(gestore, "_sql_only", False):
        raise ProvaNotificaSuperata("Il proprietario SQL dello scadenziario deve essere preparato.")
    postgres = getattr(database, "backend_kind", "") == "postgresql"
    original = gestore._sql_rows.get(scadenza.id)
    original_model = gestore._sql_models.get(scadenza.id)
    if original is None or original_model is None:
        raise ProvaNotificaSuperata("Manca lo snapshot SQL della scadenza.")
    updated = deepcopy(scadenza)
    updated.stato = StatoTermine.COMPLETATO
    updated.completata_il = _istante_consegna(proof)
    updated.aggiorna_priorita()
    updated.note = (updated.note.rstrip() + "\nNotifica eseguita: consegne certificate associate "
                    f"all'atto {proof['atto_documento_id']} e al Message-ID {proof['message_id']}.").strip()
    previous_trace = _trace(scadenza)
    updated.trace_json = _json(previous_trace)
    record = {
        "tipo": "notifica_pec_eseguita", "registrato_il": datetime.now(timezone.utc).isoformat(),
        "chiave_obbligo": obbligo["chiave"], "prova_id": identita_prova(proof),
        "prova": proof, "stato_precedente": scadenza.stato.value,
        "completata_il": updated.completata_il,
        "scadenza_originale": scadenza.data_scadenza,
        "completamento_fingerprint": _fingerprint_completamento(updated),
        "nota": "La chiusura riguarda la notifica. Il deposito della prova resta un adempimento distinto.",
    }
    updated.trace_json = _json([*previous_trace, record])

    def write(conn, _):
        _convalida(conn, fascicolo, proof, postgres=postgres)
        write_changes(conn, original_rows={scadenza.id: original},
                      original_models={scadenza.id: original_model}, current={scadenza.id: updated})
        _audit(conn, scadenza=updated, action="notifica.scadenza_completata_da_prova", record=record)

    def before_commit(conn):
        _convalida(conn, fascicolo, proof, postgres=postgres)

    database.salva_tabella("scadenze", [None], write, delete_all=False, before_commit=before_commit)
    # Non riutilizzare lo snapshot precedente per una scrittura successiva.
    _aggiorna_snapshot(gestore, updated.id)
    return True


def riesamina_completamento(fascicolo, gestore, scadenza):
    """Una prova revocata riapre solo la chiusura automatica ancora invariata."""
    if scadenza.stato != StatoTermine.COMPLETATO or str(scadenza.id_fascicolo) != str(fascicolo.id):
        return False
    trace = _trace(scadenza)
    record = trace[-1] if trace else None
    if not isinstance(record, dict) or record.get("tipo") != "notifica_pec_eseguita":
        return False
    before_trace = deepcopy(scadenza)
    before_trace.trace_json = _json(trace[:-1])
    if _fingerprint_completamento(before_trace) != record.get("completamento_fingerprint"):
        raise RevisioneManualeNecessaria("Il completamento è stato modificato dall'utente: riesame manuale.")
    proof = record["prova"]
    database = getattr(gestore, "_studio_db", None)
    if database is None or not getattr(gestore, "_sql_only", False):
        raise ProvaNotificaSuperata("Il proprietario SQL dello scadenziario deve essere preparato.")
    postgres = getattr(database, "backend_kind", "") == "postgresql"
    outcome = {"changed": False}

    def write(conn, _):
        current = _fascicolo_corrente(conn, fascicolo, postgres=postgres)
        _riga_prova(conn, proof, postgres=postgres)
        match = next((item for item in _spedizioni_correnti(current)
                      if item.get("tenant") == proof["tenant"]
                      and item.get("fascicolo_id") == proof["fascicolo_id"]
                      and item.get("riferimento") == proof["riferimento"]), None)
        # Un aggiornamento innocuo della riga non revoca una prova ancora valida.
        if match is not None and match.get("corrente") is True and match.get("provata") is True:
            return
        updated = deepcopy(scadenza)
        updated.stato, updated.completata_il = StatoTermine.BOZZA, ""
        updated.aggiorna_priorita()
        updated.note = (updated.note.rstrip() + "\nProva della notifica aggiornata o non più completa: "
                        "verificare i riscontri prima di qualsiasi nuovo invio.").strip()
        revision = {"tipo": "notifica_prova_da_riesaminare",
                    "registrato_il": datetime.now(timezone.utc).isoformat(),
                    "prova_id_precedente": record["prova_id"],
                    "completamento_precedente": record["completata_il"]}
        updated.trace_json = _json([*trace, revision])
        write_changes(conn, original_rows={scadenza.id: gestore._sql_rows[scadenza.id]},
                      original_models={scadenza.id: gestore._sql_models[scadenza.id]}, current={scadenza.id: updated})
        _audit(conn, scadenza=updated, action="notifica.scadenza_da_riesaminare", record=revision)
        outcome.update(changed=True, updated=updated)
    database.salva_tabella("scadenze", [None], write, delete_all=False)
    if outcome["changed"]:
        _aggiorna_snapshot(gestore, scadenza.id)
    return outcome["changed"]


def _aggiorna_snapshot(gestore, identifier):
    from pct.calendar_sql_records import deadline_from_row
    rows = gestore._studio_db.fetchall_readonly("SELECT * FROM scadenze WHERE id=?", (identifier,))
    if not rows:
        for values in (gestore._scadenze, gestore._sql_rows, gestore._sql_models):
            values.pop(identifier, None)
        return
    row = dict(rows[0])
    current = deadline_from_row(row)
    gestore._scadenze[identifier] = current
    gestore._sql_rows[identifier] = row
    gestore._sql_models[identifier] = encode_model(current)
