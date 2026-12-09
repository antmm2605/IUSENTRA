"""Proprietà legacy irrisolta: nessuna adozione o rilettura automatica."""
from dataclasses import replace
import hashlib
import json

import pytest

from pct.registro_letture import Oggetto, RegistroLetture
from pct.registro_letture.controller_modello import (
    ProprietaFonteLegacyNonRisolta, StatoPrenotazione,
)
from pct.registro_letture.proprieta_legacy import diagnosi_proprieta_legacy
from tests.test_registro_letture_controller41 import CASE, TENANT, READER, doc, registry
from tests.test_document_ai_controller41 import indexed, run, source, trace_reads

LEGACY = "single-studio"


def seed(registry, item, *, owner=LEGACY, case=CASE, state="letto", reader=READER):
    registry.registra_inventario(owner, case, [item])
    registry.segna_letto(owner, case, item, reader, versione="storica", stato=state)


def snapshot(registry, tenant=LEGACY):
    return [item.to_dict() for item in registry.letture(tenant, CASE)]


@pytest.mark.parametrize("state", ["letto", "errore", "non_leggibile"])
def test_legacy_corrente_sospende_claim_senza_adottare_o_riaprire(registry, state):
    r, reopen = registry
    item = doc()
    seed(r, item, state=state)
    original = snapshot(r)
    r.registra_inventario(TENANT, CASE, [item])
    for instance in (r, reopen()):
        with pytest.raises(ProprietaFonteLegacyNonRisolta):
            instance.prenota_lettura(TENANT, CASE, item, READER)
    assert snapshot(r) == original
    assert r.letture(TENANT, CASE) == []
    with r.connection() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM letture_lavori").fetchone()["n"] == 0
    assert r.fatti(TENANT, CASE) == []


def test_positivo_canonico_esistente_resta_riusabile(registry):
    r, _ = registry
    item = doc()
    seed(r, item, owner=TENANT)
    before = snapshot(r, TENANT)
    seed(r, item)
    assert r.prenota_lettura(TENANT, CASE, item, READER).stato == StatoPrenotazione.GIA_LETTO
    assert snapshot(r, TENANT) == before


def test_altri_tenant_espliciti_non_sono_alias_ne_blocchi(registry):
    r, _ = registry
    item = doc()
    seed(r, item, owner="altro-studio-esplicito")
    r.registra_inventario(TENANT, CASE, [item])
    acquired = r.prenota_lettura(TENANT, CASE, item, READER)
    assert acquired.stato == StatoPrenotazione.ACQUISITA
    assert r.letture(TENANT, CASE) == []
    with r.connection() as conn:
        assert diagnosi_proprieta_legacy(conn, TENANT, postgres=r.backend_kind == "postgres")[
            "senza_positivo_canonico"] == 0


@pytest.mark.parametrize("difference", ["case", "object", "type", "revision"])
def test_copia_non_identica_non_impedisce_la_lettura_autorizzata(registry, difference):
    r, _ = registry
    item = doc()
    seed(r, item, case="altro-fascicolo" if difference == "case" else CASE)
    current = item
    if difference == "object":
        current = replace(item, oggetto_id="altro-documento")
    elif difference == "type":
        current = replace(item, tipo="allegato_pec")
    elif difference == "revision":
        current = doc(content=b"Una revisione diversa, autorizzata.")
    r.registra_inventario(TENANT, CASE, [current])
    assert r.prenota_lettura(TENANT, CASE, current, READER).stato == StatoPrenotazione.ACQUISITA


def test_ricevuta_storica_non_corrente_non_blocca_la_revisione_nuova(registry):
    r, _ = registry
    old, current = doc(), doc(content=b"Revisione corrente")
    seed(r, old)
    r.registra_inventario(LEGACY, CASE, [current])
    r.registra_inventario(TENANT, CASE, [current])
    assert r.prenota_lettura(TENANT, CASE, current, READER).stato == StatoPrenotazione.ACQUISITA


def test_hash_chiaro_appreso_non_nasconde_la_corrispondenza_del_cifrato(registry):
    r, _ = registry
    archived = hashlib.sha256(b"CIFRATO:sorgente sintetica").hexdigest()
    clear = hashlib.sha256(b"sorgente sintetica").hexdigest()
    legacy = Oggetto(tipo="documento", oggetto_id="cifrato", sha256=clear, sha256_archivio=archived)
    seed(r, legacy)
    current = replace(legacy, sha256="")
    r.registra_inventario(TENANT, CASE, [current])
    with pytest.raises(ProprietaFonteLegacyNonRisolta):
        r.prenota_lettura(TENANT, CASE, current, READER)
    assert r.oggetto(TENANT, CASE, "documento", "cifrato").sha256 == ""
    assert r.letture(TENANT, CASE) == []


def test_nome_e_dimensione_non_sono_prova_di_proprieta(registry):
    from pct.registro_letture.proprieta_legacy import verifica_proprieta_legacy
    r, _ = registry
    item = doc()
    seed(r, item)
    unknown = replace(item, sha256="", sha256_archivio="")
    with r.connection() as conn:
        verifica_proprieta_legacy(conn, TENANT, CASE, unknown)
        outcome = diagnosi_proprieta_legacy(conn, TENANT, postgres=r.backend_kind == "postgres")
    assert outcome["senza_positivo_canonico"] == 0
    assert outcome["copertura"] == "inventario_censito"
    # Non si autorizza I/O con questa chiamata: il gate del motore richiede SHA.


def test_legacy_irrisolto_non_scompare_con_recupero_esplicito(registry):
    r, _ = registry
    item = doc()
    seed(r, item)
    seed(r, item, owner=TENANT, state="errore")
    r.prepara_recupero(TENANT, CASE, 1)
    before = snapshot(r, TENANT)
    with pytest.raises(ProprietaFonteLegacyNonRisolta):
        r.prenota_lettura(TENANT, CASE, item, READER)
    assert snapshot(r, TENANT) == before
    with r.connection() as conn:
        assert not conn.execute(
            "SELECT 1 FROM letture_lavori WHERE tenant_id=? AND stato='running'",
            (TENANT,)).fetchone()


def test_diagnosi_sola_lettura_aggregata_distingue_i_positivi_canonici(registry):
    r, _ = registry
    first, second = doc("identita-riservata-1"), doc("identita-riservata-2", b"altro")
    r.registra_inventario(LEGACY, CASE, [first, second])
    for item in (first, second):
        r.segna_letto(LEGACY, CASE, item, READER)
    r.registra_inventario(TENANT, CASE, [first, second])
    r.segna_letto(TENANT, CASE, first, READER)
    before = snapshot(r)
    readonly = RegistroLetture(r.db_path, postgres_dsn=r.postgres_dsn, read_only=True)
    try:
        with readonly.connection() as conn:
            result = diagnosi_proprieta_legacy(conn, TENANT, postgres=r.backend_kind == "postgres")
    finally:
        readonly.close()
    assert result == {
        "copertura": "inventario_censito", "con_positivo_canonico": 1,
        "senza_positivo_canonico": 1, "adozione_eseguita": False,
        "proprietario_legacy_esplicito": False,
    }
    encoded = json.dumps(result)
    assert TENANT not in encoded and CASE not in encoded and "identita-riservata" not in encoded
    assert snapshot(r) == before


@pytest.mark.parametrize("encrypted", [False, True])
def test_documentai_reale_non_apre_byte_ne_scrive_esiti_su_owner_ambiguo(indexed, tmp_path, monkeypatch, encrypted):
    r, _, repo, service = indexed
    item, native = source(tmp_path, encrypted=encrypted)
    legacy = (replace(item, sha256=hashlib.sha256(
        b"Contenuto sintetico del documento.").hexdigest()) if encrypted else item)
    seed(r, legacy, reader="indice_documentale")
    before = snapshot(r)
    r.registra_inventario(TENANT, CASE, [item])
    calls = trace_reads(monkeypatch, [native.content_path])
    with pytest.raises(ProprietaFonteLegacyNonRisolta):
        run(service, [native])
    assert calls == []
    assert repo.list_documents(TENANT, CASE) == []
    assert r.letture(TENANT, CASE) == [] and snapshot(r) == before
    with r.connection() as conn:
        assert not conn.execute(
            "SELECT 1 FROM letture_lavori WHERE tenant_id=?", (TENANT,)).fetchone()
    assert not list(repo.storage_root.glob("**/*.txt"))


def test_revisione_modificata_apre_solo_quella_fonte(indexed, tmp_path, monkeypatch):
    r, _, _, service = indexed
    first, native_first = source(tmp_path, "gia-canonico")
    changed, native_changed = source(tmp_path, "da-modificare", b"Versione precedente")
    r.registra_inventario(TENANT, CASE, [first])
    assert run(service, [native_first]).summary.ready == 1
    seed(r, changed, reader="indice_documentale")
    first, native_first = source(tmp_path, "gia-canonico")
    changed, native_changed = source(tmp_path, "da-modificare", b"Revisione davvero modificata")
    r.registra_inventario(TENANT, CASE, [first, changed])
    calls = trace_reads(monkeypatch, [native_first.content_path, native_changed.content_path])
    assert run(service, [native_first, native_changed]).summary.ready == 2
    assert calls == ["da-modificare.txt"]
    calls.clear()
    first, native_first = source(tmp_path, "gia-canonico")
    changed, native_changed = source(tmp_path, "da-modificare", b"Revisione davvero modificata")
    assert run(service, [native_first, native_changed]).summary.ready == 2 and calls == []


def configured_registry(registry, tmp_path, monkeypatch):
    from tests.test_registro_letture_context41 import config_for
    from web.services.registro_letture_runtime import registro_per_percorsi
    database = config_for(registry, monkeypatch)
    path = tmp_path / "tenants.json"
    owner_root = tmp_path / "owner-esplicito"
    declaration = {
        "id": "tenant-dichiarato", "slug": LEGACY, "nome": "Studio sintetico",
        "storage_key": str(owner_root), "db_config": database.to_dict(),
        "api_key": "synthetic-only",
    }
    path.write_text(json.dumps({LEGACY: declaration}), encoding="utf-8")
    target = registro_per_percorsi({
        "REGISTRO_LETTURE_DB": str(owner_root / "intelligence" / "registro_letture.db"),
        "_TENANT_DATABASE_CONFIG": database, "_TENANTS_REGISTRY": str(path),
    })
    return target, path, declaration


def test_tenant_esplicito_chiamato_single_studio_resta_indipendente(registry, tmp_path, monkeypatch):
    r, _ = registry
    target, path, declaration = configured_registry(r, tmp_path, monkeypatch)
    try:
        item = doc()
        seed(target, item)
        target.registra_inventario(TENANT, CASE, [item])
        acquired = target.prenota_lettura(TENANT, CASE, item, READER)
        assert acquired.stato == StatoPrenotazione.ACQUISITA
        assert target.letture(TENANT, CASE) == []
        with target.connection() as conn:
            report = diagnosi_proprieta_legacy(
                conn, TENANT, postgres=target.backend_kind == "postgres",
                proprietario_esplicito=target._proprietario_legacy_esplicito)
        assert report["proprietario_legacy_esplicito"] is True
        assert report["senza_positivo_canonico"] == report["con_positivo_canonico"] == 0
    finally:
        target.close()


def test_nome_dichiarato_su_backend_diverso_non_risolve_proprieta(registry, tmp_path, monkeypatch):
    r, _ = registry
    target, path, declaration = configured_registry(r, tmp_path, monkeypatch)
    if target.backend_kind == "postgres":
        declaration["db_config"]["db_name"] += "_altro_backend"
    else:
        declaration["storage_key"] = str(tmp_path / "altro-owner")
    path.write_text(json.dumps({LEGACY: declaration}), encoding="utf-8")
    try:
        item = doc()
        seed(target, item)
        target.registra_inventario(TENANT, CASE, [item])
        with pytest.raises(ProprietaFonteLegacyNonRisolta):
            target.prenota_lettura(TENANT, CASE, item, READER)
        assert target.letture(TENANT, CASE) == []
    finally:
        target.close()


@pytest.mark.parametrize("invalid", ["missing", "json", "backend", "identity"])
def test_configurazione_non_disponibile_non_autorizza_nuovi_byte(registry, tmp_path, monkeypatch, invalid):
    r, _ = registry
    target, path, declaration = configured_registry(r, tmp_path, monkeypatch)
    try:
        item = doc()
        seed(target, item)
        target.registra_inventario(TENANT, CASE, [item])
        if invalid == "missing":
            path.unlink()
        elif invalid == "json":
            path.write_text("{invalid", encoding="utf-8")
        elif invalid == "identity":
            declaration.pop("id")
            path.write_text(json.dumps({LEGACY: declaration}), encoding="utf-8")
        else:
            declaration["db_config"]["mode"] = "backend-ignoto"
            path.write_text(json.dumps({LEGACY: declaration}), encoding="utf-8")
        with pytest.raises((OSError, ValueError)):
            target.prenota_lettura(TENANT, CASE, item, READER)
        assert target.letture(TENANT, CASE) == []
        assert not path.exists() if invalid == "missing" else True
    finally:
        target.close()
