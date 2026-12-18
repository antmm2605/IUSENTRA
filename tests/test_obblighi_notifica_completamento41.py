"""Notifica eseguita: SQL nativo, audit atomico, fonti correnti e attività distinte."""
from __future__ import annotations

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from tests.test_registro_letture_controller41 import registry  # noqa: F401
from pct.scadenziario import GestioneScadenziario, StatoTermine, TipoTermine
from pct.scadenziario_sql_adoption import adopt
from pct.scadenziario_sql_writer import ScadenziarioConflict
from pct.registro_notifiche_storiche import assicura_schema, impronta_fonti, spedizioni_salvate
from web.services.obblighi_notifica_prove_sql import prove_salvate_per_atto
from web.services import obblighi_notifica_completamento as completion

TENANT, CASE = "studio-sintetico", "fascicolo-sintetico"
SENDER, RECIPIENT = "studio@pec.example", "ente@pec.example"


@pytest.fixture
def archive(registry, tmp_path, monkeypatch):
    register, _ = registry
    if register.backend_kind == "postgres":
        from pct.storage_postgres import PostgresStudioDB
        database = PostgresStudioDB(register.postgres_dsn)
    else:
        from pct.storage import StudioDB
        database = StudioDB(str(tmp_path / "studio.db"))
    documents = [{"id": "atto", "nome": "ricorso.pdf", "hash_sha256": "a" * 64},
                 {"id": "rdac", "nome": "rdac.eml", "hash_sha256": "b" * 64}]
    case = SimpleNamespace(id=CASE, documenti=[SimpleNamespace(**doc) for doc in documents])
    for identifier in (CASE, "altro-fascicolo"):
        database.conn.execute("INSERT INTO fascicoli(id,documenti_json) VALUES (?,?)",
                              (identifier, json.dumps(documents)))
    database.conn.execute("COMMIT")
    source = tmp_path / "scadenze" / "scadenze.json"
    legacy = GestioneScadenziario(str(source))
    notified = legacy.nuova("Notificare ricorso", TipoTermine.ADEMPIMENTO, "2026-12-08",
                           id="notification", id_fascicolo=CASE, stato=StatoTermine.BOZZA,
                           note="OBBLIGO_NOTIFICA:lavoro_415:atto")
    legacy.nuova("Depositare prova della notifica", TipoTermine.DEPOSITO_ATTO, "2026-12-12",
                 id="deposit", id_fascicolo=CASE, note="DEPOSITO_PROVA_NOTIFICA:atto")
    legacy.nuova("Notificare ricorso", TipoTermine.ADEMPIMENTO, "2026-12-08",
                 id="other", id_fascicolo="altro-fascicolo", note=notified.note)
    source_bytes = source.read_bytes()
    # Adozione reale, con backup verificato anche sul database PostgreSQL sintetico.
    adopt(database, source, tenant=TENANT, destination=tmp_path / "backup",
          data_root=tmp_path, writers_drained=True)
    assicura_schema(database.conn)
    fonts = {item["id"]: item["hash_sha256"] for item in documents}
    details = {
        "msgid": "<invio@pec.example>", "provata": True, "identificativo": "trasporto-1",
        "invio": {"riferimento": "invio"},
        "accettazione": {"riferimento": "rac", "data": "2026-12-07T23:58:00+01:00"},
        "consegne": [{"riferimento": "rdac", "data": "2026-12-08T00:01:00+01:00",
                      "destinatario": RECIPIENT, "prova_completa": True}],
        "relata": {"documento_id": "relata", "destinatari": ["Ente Prova"]},
        "atti": [{"documento_id": "atto", "sha256": "a" * 64, "file": "ricorso.pdf"}],
        "destinatari": [RECIPIENT], "data_consegna": "2026-12-08",
        "_fonti": fonts, "_casella": SENDER, "_impronta_fonti": impronta_fonti(fonts, SENDER),
    }
    raw = json.dumps(details, ensure_ascii=False, sort_keys=True)
    database.conn.execute(
        "INSERT INTO notification_historic_checks "
        "(tenant_id,fascicolo_id,ambito,riferimento,impronta,esito,codice,motivo,dettagli_json,versione,verificato_il) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (TENANT, CASE, "spedizione", details["msgid"], "trasporto-1", "provata", "", "", raw, "test", "2026-12-08"))
    database.conn.execute("COMMIT")

    def saved(fascicolo):
        return spedizioni_salvate(database.conn, tenant=TENANT, fascicolo_id=fascicolo.id,
            impronte_correnti={doc.id: doc.hash_sha256 for doc in fascicolo.documenti}, casella=SENDER)
    monkeypatch.setattr(completion, "_spedizioni_correnti", saved)
    monkeypatch.setattr("web.helpers.get_scadenziario",
                        lambda: GestioneScadenziario(str(source), studio_db=database))
    shipment, = saved(case)
    proof, = prove_salvate_per_atto([shipment], {doc.id: doc for doc in case.documenti})
    obligation = {"stato": "notificato", "chiave": "lavoro_415:atto", "documentoId": "atto",
                  "atti": "ricorso", "prova_esecuzione": proof, "fonti_documentali": [],
                  "scadenza": "2026-12-08", "dati_mancanti": []}
    def manager():
        return GestioneScadenziario(str(source), studio_db=database)
    try:
        yield SimpleNamespace(database=database, manager=manager, case=case, obligation=obligation,
                              source=source, source_bytes=source_bytes, raw=raw, proof=proof)
    finally:
        database.chiudi()


@pytest.mark.parametrize("state", [StatoTermine.BOZZA, StatoTermine.APERTO, StatoTermine.SCADUTO])
def test_consegna_completa_chiude_solo_notifica_e_non_ripete_audit(archive, state):
    a = archive
    a.manager().aggiorna("notification", stato=state)
    from web.services.obblighi_notifica_runtime import allinea_scadenze
    before_other = {key: a.manager().get(key).to_dict() for key in ("deposit", "other")}
    assert allinea_scadenze(a.case, [a.obligation])["completati"] == 1
    current = a.manager().get("notification")
    assert current.stato == StatoTermine.COMPLETATO
    assert current.completata_il == "2026-12-07T23:01:00+00:00"
    trace = json.loads(current.trace_json)[-1]
    assert trace["prova"]["accettazione"]["data"] == "2026-12-07T23:58:00+01:00"
    assert trace["prova"]["consegne"][0]["data"] == "2026-12-08T00:01:00+01:00"
    assert trace["scadenza_originale"] == "2026-12-08"
    assert trace["prova"]["atto_sha256"] == "a" * 64
    assert allinea_scadenze(a.case, [a.obligation])["completati"] == 0
    assert a.manager().get("notification").to_dict() == current.to_dict()
    assert {key: a.manager().get(key).to_dict() for key in before_other} == before_other
    assert a.database.conn.execute(
        "SELECT count(*) FROM audit_log WHERE azione='notifica.scadenza_completata_da_prova'").fetchone()[0] == 1
    assert a.source.read_bytes() == a.source_bytes


@pytest.mark.parametrize("change", ["partial", "uncertain", "wrong_document", "missing_revision"])
def test_prova_incompleta_o_non_riferita_non_chiude(archive, change):
    a = archive
    obligation = deepcopy(a.obligation)
    proof = obligation["prova_esecuzione"]
    if change == "partial":
        proof["consegne"][0]["prova_completa"] = False
    elif change == "uncertain":
        proof["corrente"] = False
    elif change == "wrong_document":
        proof["atto_documento_id"] = "altro"
    else:
        proof["revisione_sql"] = ""
    m = a.manager()
    assert completion.completa_da_prova(a.case, obligation, m, m.get("notification")) is False
    assert a.manager().get("notification").stato == StatoTermine.BOZZA


@pytest.mark.parametrize("change", ["document", "proof"])
def test_cas_rifiuta_fonti_o_prova_modificate_dopo_il_calcolo(archive, change):
    a = archive
    if change == "document":
        a.database.conn.execute("UPDATE fascicoli SET documenti_json=? WHERE id=?",
            (json.dumps([{"id": "atto", "hash_sha256": "c" * 64}, {"id": "rdac", "hash_sha256": "b" * 64}]), CASE))
    else:
        altered = json.loads(a.raw); altered["provata"] = False
        a.database.conn.execute("UPDATE notification_historic_checks SET dettagli_json=?",
                                (json.dumps(altered),))
    a.database.conn.execute("COMMIT")
    m = a.manager()
    with pytest.raises(completion.ProvaNotificaSuperata):
        completion.completa_da_prova(a.case, a.obligation, m, m.get("notification"))
    assert a.manager().get("notification").stato == StatoTermine.BOZZA
    assert a.database.conn.execute(
        "SELECT count(*) FROM audit_log WHERE azione='notifica.scadenza_completata_da_prova'").fetchone()[0] == 0


def test_modifica_concorrente_scadenza_non_viene_sovrascritta(archive):
    a = archive
    stale = a.manager()
    a.manager().aggiorna("notification", note="Nota aggiornata dall'avvocato\nOBBLIGO_NOTIFICA:lavoro_415:atto")
    with pytest.raises(ScadenziarioConflict):
        completion.completa_da_prova(a.case, a.obligation, stale, stale.get("notification"))
    assert a.manager().get("notification").note.startswith("Nota aggiornata")
    assert a.manager().get("notification").stato == StatoTermine.BOZZA


def test_fallimento_verifica_finale_annulla_stato_e_audit_nello_stesso_commit(archive, monkeypatch):
    a = archive
    calls = 0
    native = completion._convalida
    def interrupted(*args, **kwargs):
        nonlocal calls
        calls += 1
        native(*args, **kwargs)
        if calls == 2:
            raise completion.ProvaNotificaSuperata("dipendenza modificata prima del commit")
    monkeypatch.setattr(completion, "_convalida", interrupted)
    m = a.manager()
    with pytest.raises(completion.ProvaNotificaSuperata):
        completion.completa_da_prova(a.case, a.obligation, m, m.get("notification"))
    assert a.manager().get("notification").stato == StatoTermine.BOZZA
    assert a.database.conn.execute(
        "SELECT count(*) FROM audit_log WHERE azione='notifica.scadenza_completata_da_prova'").fetchone()[0] == 0


def test_prova_revocata_riapre_solo_chiusura_automatica_e_conserva_storico(archive):
    a = archive
    from web.services.obblighi_notifica_runtime import allinea_scadenze
    assert allinea_scadenze(a.case, [a.obligation])["completati"] == 1
    old = a.manager().get("notification").completata_il
    altered = json.loads(a.raw); altered["provata"] = False
    a.database.conn.execute("UPDATE notification_historic_checks SET dettagli_json=?", (json.dumps(altered),))
    a.database.conn.execute("COMMIT")
    assert allinea_scadenze(a.case, [])["riaperti"] == 1
    current = a.manager().get("notification")
    assert current.stato == StatoTermine.BOZZA and current.completata_il == ""
    assert json.loads(current.trace_json)[-1]["completamento_precedente"] == old
    assert allinea_scadenze(a.case, [])["riaperti"] == 0
    assert a.manager().get("deposit").stato == StatoTermine.APERTO
    assert a.source.read_bytes() == a.source_bytes


def test_riesame_preserva_modifica_manuale_dopo_completamento(archive):
    a = archive
    from web.services.obblighi_notifica_runtime import allinea_scadenze
    allinea_scadenze(a.case, [a.obligation])
    a.manager().aggiorna("notification", note="Verificata personalmente dall'avvocato\nOBBLIGO_NOTIFICA:lavoro_415:atto")
    m = a.manager()
    with pytest.raises(completion.RevisioneManualeNecessaria):
        completion.riesamina_completamento(a.case, m, m.get("notification"))
    assert a.manager().get("notification").stato == StatoTermine.COMPLETATO


def test_prova_non_puo_completare_altro_fascicolo_o_deposito(archive):
    a = archive
    for identifier in ("other", "deposit"):
        m = a.manager()
        with pytest.raises(completion.ProvaNotificaSuperata):
            completion.completa_da_prova(a.case, a.obligation, m, m.get(identifier))
        assert a.manager().get(identifier).stato == StatoTermine.APERTO


def test_due_destinatari_con_date_diverse_non_inventano_decorrenza_unica():
    from web.services.obblighi_notifica_prove_sql import data_calcolo
    proof = {"tipo_verifica": "ricevute_gestore", "idonea_calcolo_termini": False,
             "data": "2026-12-07", "data_consegna": "", "data_consegna_univoca": False}
    assert data_calcolo(proof) == ""


def test_tentativi_con_message_id_diverso_per_maiuscole_non_si_fondono():
    from web.services.obblighi_notifica_prove_sql import combina_prove
    first={"message_id":"<Attempt@pec.test>","atto_documento_id":"atto","origine":"testuale"}
    second={"message_id":"<attempt@pec.test>","atto_documento_id":"atto","origine":"sql"}
    assert combina_prove([first],[second]) == [second,first]
