"""PEC della cancelleria nel fascicolo React (25/12/2026).

Le PEC lette dalla casella dello studio diventano attività COMUNICAZIONE_CANCELLERIA con mittente, oggetto, testo e
UID IMAP: la cronologia le esclude perché hanno una sezione propria, che fino al 25/12/2026 non le mostrava.
Ora compaiono nel pannello «Comunicazioni», con il testo leggibile.
"""
from pathlib import Path
from types import SimpleNamespace

from pct.fascicoli import EsitoAttivita, GestioneFascicoli, TipoAttivita, TipoFascicolo
from web.services.fascicolo_pec_cancelleria import messaggi_cancelleria

RADICE = Path(__file__).resolve().parents[1]


def _attivita(**campi):
    base = dict(id="A1", tipo=TipoAttivita.COMUNICAZIONE_CANCELLERIA, data="2026-04-09", creato_il="2026-04-09T10:00:00",
                titolo="", descrizione="", id_deposito_pct="", email_mittente="", email_oggetto="", email_uid_imap="",
                email_testo="", email_html="")
    base.update(campi)
    return SimpleNamespace(**base)


def test_messaggio_con_i_dati_della_pec():
    fascicolo = SimpleNamespace(attivita=[_attivita(
        titolo="PEC: COMUNICAZIONE 808/2025", email_mittente="tribunale.palmi@civile.ptel.giustiziacert.it",
        email_oggetto="COMUNICAZIONE 808/2025", email_uid_imap="IMAP-808", email_testo="Corpo della comunicazione.",
    )])
    assert messaggi_cancelleria(fascicolo) == [{
        "id": "A1", "date": "09/04/2026", "subject": "COMUNICAZIONE 808/2025",
        "sender": "tribunale.palmi@civile.ptel.giustiziacert.it", "text": "Corpo della comunicazione.",
        "description": "", "uid": "IMAP-808",
    }]


def test_testo_ricavato_dall_html_senza_marcatori_ne_script():
    fascicolo = SimpleNamespace(attivita=[_attivita(
        email_oggetto="Avviso", email_html="<p>Udienza &egrave; rinviata</p><script>alert(1)</script><style>p{}</style><br>al 12/05/2026",
    )])
    assert messaggi_cancelleria(fascicolo)[0]["text"] == "Udienza è rinviata al 12/05/2026"


def test_ricevute_del_deposito_e_altre_attivita_restano_fuori():
    fascicolo = SimpleNamespace(attivita=[
        _attivita(id="DEP", id_deposito_pct="DEP-1", email_oggetto="ACCETTAZIONE DEPOSITO"),
        _attivita(id="UDI", tipo=TipoAttivita.UDIENZA, titolo="Udienza"),
    ])
    assert messaggi_cancelleria(fascicolo) == []


def test_senza_dati_pec_restano_titolo_e_descrizione_e_ordine_dal_piu_recente():
    fascicolo = SimpleNamespace(attivita=[
        _attivita(id="VECCHIA", data="2026-01-10", titolo="PEC: Comunicazione di cancelleria", descrizione="Dal portale PST"),
        _attivita(id="NUOVA", data="2026-03-02T09:30:00", email_oggetto="Biglietto di cancelleria"),
    ])
    righe = messaggi_cancelleria(fascicolo)
    assert [riga["id"] for riga in righe] == ["NUOVA", "VECCHIA"]
    assert righe[0]["date"] == "02/03/2026"
    assert (righe[1]["subject"], righe[1]["description"], righe[1]["text"]) == ("Comunicazione di cancelleria", "Dal portale PST", "")


def _studio(tmp_path):
    from tests.test_polisweb import _cfg_web
    from pct.auth import GestioneUtenti, RuoloUtente
    cfg = _cfg_web(tmp_path)
    GestioneUtenti(db_path=cfg["AUTH_DB"], audit_path=cfg["AUDIT_DB"], secret_key="test").crea(
        username="avvocato", password="Avv12345!", ruolo=RuoloUtente.AVVOCATO, email="avvocato@example.com")
    gestione = GestioneFascicoli(db_path=cfg["FASCICOLI_DB"], documents_dir=cfg["FASCICOLI_DOCS"], archive_dir=cfg["FASCICOLI_ARCH"])
    fascicolo = gestione.nuovo(titolo="RG 808/2025", tipo=TipoFascicolo.CIVILE, tribunale="Tribunale di Palmi",
                               numero_rg="808", anno_rg=2025)
    gestione.aggiungi_attivita(
        fascicolo.id, tipo=TipoAttivita.COMUNICAZIONE_CANCELLERIA, data="2026-04-09",
        titolo="PEC: COMUNICAZIONE 808/2025", descrizione="Da: tribunale.palmi@civile.ptel.giustiziacert.it",
        esito=EsitoAttivita.NON_APPLICABILE, email_mittente="tribunale.palmi@civile.ptel.giustiziacert.it",
        email_oggetto="COMUNICAZIONE 808/2025", email_uid_imap="IMAP-808", email_testo="Questo è il corpo completo della PEC.",
    )
    return cfg, fascicolo


def test_api_del_fascicolo_espone_le_pec_e_le_conta(tmp_path):
    from web.app import create_app
    cfg, fascicolo = _studio(tmp_path)
    app = create_app(cfg)
    with app.test_client() as client:
        client.post("/login", data={"username": "avvocato", "password": "Avv12345!"}, follow_redirects=True)
        dettaglio = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}").get_json()
        depositi = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/depositi").get_json()
        attivita = client.get(f"/api/v1/ui/fascicoli/{fascicolo.id}/attivita").get_json()
    assert dettaglio["quickCounts"]["comunicazioni"] == 1
    [pec] = depositi["cancelleriaMessages"]
    assert (pec["date"], pec["subject"], pec["sender"], pec["uid"]) == (
        "09/04/2026", "COMUNICAZIONE 808/2025", "tribunale.palmi@civile.ptel.giustiziacert.it", "IMAP-808")
    assert pec["text"] == "Questo è il corpo completo della PEC."
    # Una volta sola: la cronologia continua a escluderla.
    assert not any("COMUNICAZIONE 808/2025" in str(item) for item in attivita.get("activities", []))


def test_pagina_del_fascicolo_mostra_le_pec_nel_pannello_comunicazioni():
    pagina = (RADICE / "frontend" / "src" / "components" / "FascicoliPage.tsx").read_text(encoding="utf-8")
    dati = (RADICE / "frontend" / "src" / "fascicoliData.ts").read_text(encoding="utf-8")
    assert "data.cancelleriaMessages.map((pec) => (" in pagina
    assert "<TestoMessaggioPec corpo={pec.text}/>" in pagina
    # Il totale della sezione e della scheda «Comunicazioni e PEC» conta anche le PEC di cancelleria.
    assert "cancelleriaRows.length + data.cancelleriaMessages.length" in pagina
    assert "cancelleriaMessages: asArray(payload.cancelleriaMessages).map(normalizeCancelleriaMessage)," in dati
