"""Sincronizzazione on-demand di un fascicolo dai registri (Fase 0 sync Polisweb).

Verifica il doppio canale conforme: con certificato dello studio configurato
sul server (auth_mode="reale") il fascicolo viene interrogato e aggiornato con
watermark last_sync_at/sync_status; con solo smart card (auth_mode="pkcs11")
non si interroga in autonomia ma si guida verso il percorso assistito; RG
mancante blocca con messaggio operativo. Mai il ramo demo su superfici reali.
"""

from __future__ import annotations

from types import SimpleNamespace

import pct.polisWeb as polisweb_module
from web.services import polisweb_fascicolo_sync as sync_module


class _FakeFascicoliManager:
    def __init__(self, fascicolo):
        self._fascicolo = fascicolo
        self.updated = {}

    def get(self, _id):
        return self._fascicolo

    def aggiorna(self, _id, **campi):
        for key, value in campi.items():
            setattr(self._fascicolo, key, value)
        self.updated.update(campi)
        return self._fascicolo


def _fascicolo(**overrides):
    base = dict(
        id="F1",
        numero_rg="1234",
        anno_rg=2026,
        codice_ufficio_portale="",
        tribunale="MILANO",
        tipo_registro="",
        registro_portale="",
        servizio_pst="",
        ruolo_polisweb="AVV",
        last_sync_at="",
        sync_status="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_rg_mancante_blocca_con_messaggio(monkeypatch):
    fascicolo = _fascicolo(numero_rg="", tribunale="")
    manager = _FakeFascicoliManager(fascicolo)

    esito = sync_module.sincronizza_fascicolo_da_registro(
        "F1",
        get_fascicoli=lambda: manager,
        get_clienti=lambda: None,
        auth_mode="reale",
    )

    assert esito["ok"] is False
    assert esito["rg_mancante"] is True
    assert "numero di ruolo" in esito["message"]


def test_senza_certificato_server_guida_al_local_signer():
    fascicolo = _fascicolo()
    manager = _FakeFascicoliManager(fascicolo)

    esito = sync_module.sincronizza_fascicolo_da_registro(
        "F1",
        get_fascicoli=lambda: manager,
        get_clienti=lambda: None,
        auth_mode="pkcs11",
    )

    assert esito["ok"] is False
    assert esito["requires_local_signer"] is True
    assert "smart card" in esito["message"]


def test_canale_reale_interroga_e_scrive_watermark(monkeypatch):
    fascicolo = _fascicolo()
    manager = _FakeFascicoliManager(fascicolo)
    fascicolo_pw = SimpleNamespace(
        numero_rg="001234", anno_rg=2026, nome_ufficio="Milano", codice_ufficio="0151460099",
    )
    altra_sede = SimpleNamespace(
        numero_rg="1234", anno_rg=2026, nome_ufficio="Roma", codice_ufficio="0580910099",
    )

    class _FakeClient:
        def ricerca_fascicoli(self, ufficio, **kwargs):
            assert ufficio == "MILANO"
            assert kwargs["numero_rg"] == "1234"
            assert kwargs["anno_rg"] == 2026
            return [altra_sede, fascicolo_pw]

        def sincronizza_fascicolo_esistente(self, pw, locale, gestione_fascicoli, clienti, **kwargs):
            assert pw is fascicolo_pw
            # simula l'effetto reale: watermark aggiornato dal percorso polisWeb
            gestione_fascicoli.aggiorna(locale.id, last_sync_at="2026-08-12T22:40:00", sync_status="SINCRONIZZATO")
            return SimpleNamespace(
                successo=True,
                messaggio="Pratica RG 1234/2026 sincronizzata.",
                avvisi=[],
                depositi_importati=2,
                documenti_importati=5,
            )

    monkeypatch.setattr(sync_module, "crea_client", lambda demo=False: _FakeClient())

    esito = sync_module.sincronizza_fascicolo_da_registro(
        "F1",
        get_fascicoli=lambda: manager,
        get_clienti=lambda: None,
        auth_mode="reale",
    )

    assert esito["ok"] is True
    assert esito["depositi_importati"] == 2
    assert esito["last_sync_at"] == "2026-08-12T22:40:00"
    assert esito["sync_status"] == "SINCRONIZZATO"



def test_registro_ambiguo_o_ufficio_errato_non_aggiorna(monkeypatch):
    manager = _FakeFascicoliManager(_fascicolo(codice_ufficio_portale="0151460099"))
    pratica = SimpleNamespace(
        numero_rg="1234", anno_rg=2026, nome_ufficio="Milano", codice_ufficio="0151460099",
    )
    altra_sede = SimpleNamespace(
        numero_rg="1234", anno_rg=2026, nome_ufficio="Milano", codice_ufficio="0580910099",
    )
    for risultati in ([altra_sede], [pratica, pratica]):
        monkeypatch.setattr(sync_module, "crea_client", lambda **_: SimpleNamespace(
            ricerca_fascicoli=lambda *args, **kwargs: risultati,
        ))
        esito = sync_module.sincronizza_fascicolo_da_registro(
            "F1", get_fascicoli=lambda: manager, get_clienti=lambda: None, auth_mode="reale",
        )
        assert esito["ok"] is False
        assert manager.updated == {}


def test_client_demo_mai_usato_su_superfici_reali(monkeypatch):
    fascicolo = _fascicolo()
    manager = _FakeFascicoliManager(fascicolo)
    monkeypatch.setattr(sync_module, "crea_client", lambda demo=False: polisweb_module.ClientPolisWebDemo())

    esito = sync_module.sincronizza_fascicolo_da_registro(
        "F1",
        get_fascicoli=lambda: manager,
        get_clienti=lambda: None,
        auth_mode="reale",
    )

    assert esito["ok"] is False
    assert "non configurato" in esito["message"]


def test_default_base_url_non_e_piu_legacy():
    # Fase 0: senza PCT_PST_BASE_URL il client punta al proxy moderno, non a wspa.
    assert polisweb_module._WSP_BASE == polisweb_module._PST_PROXY_ROOT
    assert "wspa.giustizia.it" not in polisweb_module._WSP_BASE


def test_registro_e_identificativi_pst_distinguono_fascicoli_con_stesso_rg(monkeypatch):
    numero = "1234"
    codice = "0151460099"
    manager = _FakeFascicoliManager(_fascicolo(
        numero_rg="001234/2026", codice_ufficio_portale=codice, registro_portale="ESIM",
        sub_procedimento="2", id_dfa="DFA-MILANO", id_fascicolo_portale="PST-VERIFICATO",
    ))
    base = {
        "NUMERORUOLO": numero, "ANNORUOLO": "2026", "IDUFFICIO": codice,
        "REGISTRO": "SIECIC_ESIM", "SUBPROCEDIMENTO": "2",
        "IDDFA": "DFA-MILANO", "IDFASCICOLO": "PST-VERIFICATO",
    }
    spec = polisweb_module._polisweb_registro_spec("ESIM")
    risposte = [
        polisweb_module._map_qbuilder_fascicolo({**base, **variante}, spec=spec)
        for variante in (
            {"REGISTRO": "ESM"}, {"SUBPROCEDIMENTO": "3"}, {"IDDFA": "DFA-ALTRO"},
            {"IDFASCICOLO": "PST-ALTRO"}, {},
        )
    ]
    assert risposte[0].registro_risposta == "ESM"
    assert risposte[0].registro_portale == "ESIM"
    usati = []

    class Client:
        def ricerca_fascicoli(self, ufficio, **parametri):
            assert (ufficio, parametri["numero_rg"], parametri["anno_rg"]) == (codice, numero, 2026)
            assert (parametri["registro"], parametri["sub_procedimento"], parametri["id_dfa"]) == (
                "ESIM", "2", "DFA-MILANO",
            )
            return risposte

        def sincronizza_fascicolo_esistente(self, pratica, *args, **kwargs):
            usati.append(pratica)
            return SimpleNamespace(
                successo=True, messaggio="Corrispondenza verificata.", avvisi=[],
                depositi_importati=0, documenti_importati=0,
            )

    monkeypatch.setattr(sync_module, "crea_client", lambda **_: Client())

    def aggiorna():
        return sync_module.sincronizza_fascicolo_da_registro(
            "F1", get_fascicoli=lambda: manager, get_clienti=lambda: None, auth_mode="reale",
        )

    assert aggiorna()["ok"]
    assert usati == [risposte[-1]]
    risposte.pop()
    assert not aggiorna()["ok"]
    assert len(usati) == 1


def test_verifica_registro_legge_catalogo_esatto_senza_importare(monkeypatch):
    locale = _fascicolo(registro_portale="ESIM", id_fascicolo_portale="PST1", id_dfa="DFA1")
    pratica = SimpleNamespace(
        numero_rg="001234", anno_rg=2026, nome_ufficio="MILANO", codice_ufficio="0151460099",
        registro_portale="ESIM", id_fascicolo="PST1", id_dfa="DFA1",
    )
    documenti = [SimpleNamespace(id_documento="DOC-ALTRO")]

    class Client:
        def ricerca_fascicoli(self, *_args, **_kwargs):
            return [pratica]

        def consulta_documenti(self, ufficio, numero, anno, **kwargs):
            assert (ufficio, numero, anno) == ("0151460099", "1234", 2026)
            assert kwargs["id_fascicolo"] == "PST1"
            assert kwargs["id_dfa"] == "DFA1"
            assert kwargs["richiedi_catalogo"] is True
            return documenti

    monkeypatch.setattr(sync_module, "crea_client", lambda **_: Client())
    for attese in range(3):
        esito = sync_module.verifica_fascicolo_nel_registro(locale, auth_mode="reale", documento_portale="DOC-1")
        assert esito["ok"] and esito["occorrenze_documento"] == attese
        assert esito["consultato_il"]
        assert locale.last_sync_at == ""
        documenti.append(SimpleNamespace(id_documento="DOC-1"))
    assert sync_module.verifica_fascicolo_nel_registro(locale, auth_mode="pkcs11")["requires_local_signer"]

    def catalogo_non_disponibile(*_args, **_kwargs):
        raise ConnectionError("Errore di collaudo")

    monkeypatch.setattr(Client, "consulta_documenti", catalogo_non_disponibile)
    esito = sync_module.verifica_fascicolo_nel_registro(locale, auth_mode="reale", documento_portale="DOC-1")
    assert esito["ok"] and esito["riscontro_documento"] == "catalogo_non_disponibile"
    assert "occorrenze_documento" not in esito


def test_verifica_registro_segnala_conflitti_anche_con_identificativi_coincidenti(monkeypatch):
    locale = _fascicolo(
        tribunale="Tribunale di Milano", codice_ufficio_portale="0151460099",
        registro_portale="ESIM", id_fascicolo_portale="PST1", id_dfa="DFA1", nome_cliente="Mario Rossi",
    )
    cliente = SimpleNamespace(nome_completo="Mario Rossi", codice_fiscale="RSSMRA80A01H501U")
    parte = {"nome": "Rossi Mario", "codice_fiscale": cliente.codice_fiscale}
    pratica = SimpleNamespace(
        numero_rg="001234", anno_rg=2026, nome_ufficio=locale.tribunale,
        codice_ufficio=locale.codice_ufficio_portale, registro_portale="ESIM",
        id_fascicolo="PST1", id_dfa="DFA1", parti_dettaglio=[parte],
    )
    documento = SimpleNamespace(
        id_documento="DOC-1", numero_fascicolo="001234", anno_fascicolo="2026",
        nome="Sentenza.pdf", tipo_atto="Sentenza", data_deposito="2026-12-01",
    )
    accessi_catalogo = []

    def consulta_documenti(*_args, **_kwargs):
        accessi_catalogo.append(True)
        return [documento]

    client = SimpleNamespace(ricerca_fascicoli=lambda *_args, **_kwargs: [pratica], consulta_documenti=consulta_documenti)
    monkeypatch.setattr(sync_module, "crea_client", lambda **_: client)

    def verifica():
        return sync_module.verifica_fascicolo_nel_registro(
            locale, auth_mode="reale", documento_portale="DOC-1", cliente=cliente,
        )

    pratica.nome_ufficio = "Corte di appello di Milano"
    assert "nome dell’ufficio" in verifica()["message"]
    pratica.nome_ufficio = locale.tribunale
    parte["codice_fiscale"] = "RSSMRA80A01H501Z"
    assert "identificativo della parte" in verifica()["message"]
    assert accessi_catalogo == []

    parte["codice_fiscale"] = cliente.codice_fiscale
    esito = verifica()
    assert esito["riscontro_cliente"] == "identificativo"
    assert esito["riscontro_documento"] == "metadati"
    assert esito["metadati_documento"] == {
        "nome": "Sentenza.pdf", "tipo": "Sentenza", "deposito": "2026-12-01", "id_deposito": "",
    }
    locale.depositi_pct = [SimpleNamespace(
        fonte_portale="PolisWeb / PST", id_deposito_esterno="B-1",
        documenti_portale=[{"id_documento": "DOC-1", "data_deposito": "2026-12-01"}],
    )]
    documento.id_deposito = "B-2"
    assert verifica()["riscontro_documento"] == "deposito_discordante"
    documento.id_deposito = "B-1"
    documento.data_deposito = "2026-12-02"
    assert verifica()["riscontro_documento"] == "deposito_discordante"
    documento.data_deposito = "2026-12-01T10:00:00+01:00"
    assert verifica()["riscontro_documento"] == "metadati"
    pratica.parti_dettaglio = []
    pratica.parti = ["Rossi Mario"]
    documento.anno_fascicolo = "2025"
    esito = verifica()
    assert esito["riscontro_cliente"] == "nominativo"
    assert esito["riscontro_documento"] == "discordante"
    assert locale.last_sync_at == ""
