from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib

import pytest

from pct.pec_ricevute_archivio import Ricevuta, riscontra_invio_storico
from tests.test_notifiche_pec_storiche_incrementali import scenario as scenario  # noqa: F401
from tests.test_notifiche_pec_storiche_registro import spedizione as spedizione  # noqa: F401


def test_riscontro_storico_richiede_stesso_invio_e_allegato_per_ogni_destinatario():
    a, b = "primo@example.test", "secondo@example.test"
    sender = "studio@example.test"
    allegato = b"sentenza"
    digest = hashlib.sha256(allegato).hexdigest()
    invio = EmailMessage()
    invio["From"] = sender
    invio["To"] = f"{a}, {b}"
    invio["Subject"] = "Notificazione ai sensi della legge n. 53/1994"
    invio["Message-ID"] = "<originale@example.test>"
    invio.set_content("Notificazione")
    invio.add_attachment(allegato, maintype="application", subtype="pdf", filename="sentenza.pdf")
    raw = invio.as_bytes()

    rac = Ricevuta("accettazione", "gestore@example.test", "originale@example.test",
                   datetime(2026, 4, 20, 8, 17, tzinfo=timezone.utc), frozenset({sender}),
                   frozenset({a, b}), "", frozenset())
    rdac_a = replace(rac, tipo="avvenuta-consegna", consegna=a, impronte=frozenset({digest}),
                     data=rac.data + timedelta(seconds=10))
    rdac_b = replace(rdac_a, consegna=b)
    assert riscontra_invio_storico(raw, [("RAC", rac), ("A", rdac_a), ("B", rdac_b)]) == {
        "accettazione_id": "RAC",
        "accettazione_data": "2026-04-20T10:17:00+02:00",
        "consegne": [{"documento_id": "A", "data": "2026-04-20T10:17:10+02:00"},
                     {"documento_id": "B", "data": "2026-04-20T10:17:10+02:00"}],
        "impronte_allegati": [digest],
    }
    for errata in (replace(rdac_b, identificativo="estraneo@example.test"),
                   replace(rdac_b, impronte=frozenset({"0" * 64})),
                   replace(rdac_b, consegna=a)):
        assert not riscontra_invio_storico(raw, [("RAC", rac), ("A", rdac_a), ("B", errata)])


def _fonti_sql_native(monkeypatch, scenario):
    from contextlib import contextmanager
    from tests.pec_ricevute_ca_di_prova import STUDIO
    from web import helpers
    from web.services import notifiche_pec_storiche_fonti as fonti
    from web.services import notification_presidia_runtime, registro_letture_runtime
    from web.services import archivio_letture_runtime

    @contextmanager
    def connessione():
        class SolaLettura:
            def execute(self, sql, args=()):
                assert sql.lstrip().upper().startswith("SELECT")
                return scenario.conn.execute(sql, args)
        yield SolaLettura(), False

    monkeypatch.setattr(fonti, "connessione_prove_storiche", connessione)
    monkeypatch.setattr(registro_letture_runtime, "registro_corrente", lambda **kw: scenario.registro)
    monkeypatch.setattr(registro_letture_runtime, "tenant_corrente", lambda: scenario.tenant)
    monkeypatch.setattr(notification_presidia_runtime, "_tenant_id", lambda: scenario.tenant)
    monkeypatch.setattr(scenario.runtime, "_casella_studio", lambda: STUDIO)
    monkeypatch.setattr(helpers, "_cfg", lambda key, *args, **kw: None)
    monkeypatch.setattr(archivio_letture_runtime, "_bytes_documento",
                        lambda *args: pytest.fail("Il consumatore delle prove SQL ha riaperto un EML"))


def test_il_reimport_delle_stesse_ricevute_conserva_il_riscontro_sql(scenario, monkeypatch):
    from tests.test_notifiche_pec_storiche_incrementali import _azzerati
    from web.services.notifiche_storiche_archivio import registra_riscontri_notifiche

    s = scenario
    assert s.esamina()["provate"] == 1  # Produttore nativo e firme della CA di prova.
    _fonti_sql_native(monkeypatch, s)
    _azzerati(s)
    prima = s.registro.fatti(s.tenant, s.fid)
    assert registra_riscontri_notifiche(s.fascicolo, s.registro, s.tenant) == 1
    assert registra_riscontri_notifiche(s.fascicolo, s.registro, s.tenant) == 0
    assert not s.aperture and not s.verifiche and not s.relate
    assert [f for f in s.registro.fatti(s.tenant, s.fid) if f.campo != "riscontro_notifica_pec_storica"] == prima
    s.contenuti.update({f"{oid}-copia": s.contenuti[oid] for oid in ("INV", "RAC", "RDA", "RDB")})
    s.inventario()
    assert s.esamina()["provate"] == 1
    _azzerati(s)
    assert registra_riscontri_notifiche(s.fascicolo, s.registro, s.tenant) == 0
    assert not s.aperture and not s.verifiche and not s.relate
    [fatto] = s.registro.fatti(s.tenant, s.fid, campo="riscontro_notifica_pec_storica")
    assert set(fatto.prove[0]["impronte_eml"]) == {"INV", "RAC", "RDA", "RDB"}


@pytest.mark.parametrize("variante", ["assente", "obsoleta"])
def test_prova_sql_assente_o_superata_non_mantiene_un_riscontro_positivo(scenario, monkeypatch, variante):
    from tests.test_notifiche_pec_storiche_incrementali import _azzerati
    from web.services.notifiche_storiche_archivio import registra_riscontri_notifiche

    s = scenario
    assert s.esamina()["provate"] == 1
    _fonti_sql_native(monkeypatch, s)
    assert registra_riscontri_notifiche(s.fascicolo, s.registro, s.tenant) == 1
    if variante == "assente":
        s.conn.execute("DELETE FROM notification_historic_checks WHERE ambito='spedizione'")
        s.conn.commit()
    else:
        s.contenuti["RDB"] += b"\r\nrevisione diversa"
        s.inventario()
    _azzerati(s)
    assert registra_riscontri_notifiche(s.fascicolo, s.registro, s.tenant) == 1
    assert s.registro.fatti(s.tenant, s.fid, campo="riscontro_notifica_pec_storica") == []
    assert not s.aperture and not s.verifiche and not s.relate


def test_ricevute_firmate_correlano_originale_incluso_nella_consegna():
    from pct.pec_ricevute_archivio import riscontri_da_ricevute_storiche

    destinatario = "destinatario@example.test"
    digest = hashlib.sha256(b"sentenza e relata").hexdigest()
    rac = Ricevuta(
        "accettazione", "univoco@gestore.test", "atto.studio@example.test",
        datetime(2026, 10, 12, 8, 44, 34, tzinfo=timezone.utc),
        frozenset({"studio@example.test"}), frozenset({destinatario}), "", frozenset(), notifica_l53=True,
    )
    rdac = replace(
        rac, tipo="avvenuta-consegna", consegna=destinatario, impronte=frozenset({digest}),
        message_id="atto. studio@example.test", data=rac.data + timedelta(seconds=4),
    )
    risultato = riscontri_da_ricevute_storiche([("rac", rac), ("rdac", rdac)])
    assert risultato["rac"]["originale_nella_ricevuta"] is True
    assert risultato["rac"]["impronte_allegati"] == [digest]
    assert risultato["rac"]["consegne"] == [{"documento_id": "rdac", "data": "2026-10-12T10:44:38+02:00"}]
    diverse = (
        replace(rdac, identificativo="altra@gestore.test"),
        replace(rdac, message_id="atto. ufficio@example.test"),
        replace(rdac, destinatari=frozenset({"altro@example.test"})),
        replace(rdac, notifica_l53=False),
    )
    for prova in diverse:
        assert not riscontri_da_ricevute_storiche([("rac", rac), ("rdac", prova)])
