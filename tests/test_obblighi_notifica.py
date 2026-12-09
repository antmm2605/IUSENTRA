"""Il presidio notifiche che legge i documenti: obblighi, destinatari e termini (dati sintetici)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from pct.obblighi_notifica import (
    STATO_DA_NOTIFICARE,
    STATO_DA_VERIFICARE,
    STATO_FACOLTATIVO,
    STATO_NOTIFICATO,
    DocumentoCatalogato,
    Parte,
    Termine,
    avvocatura_distrettuale,
    obblighi_del_fascicolo,
    scadenza,
)
from pct.registro_letture.fatti_repository import Fatto

OGGI = date(2026, 9, 26)


def test_termini_liberi_e_mesi():
    assert scadenza(Termine("udienza", giorni=120, prima=True, liberi=True), date(2027, 3, 1)) == date(2026, 10, 31)
    assert scadenza(Termine("pronuncia", giorni=60), date(2026, 9, 1)) == date(2026, 10, 31)
    assert scadenza(Termine("pubblicazione", mesi=6), date(2026, 8, 31)) == date(2027, 2, 28)


def test_decreto_ingiuntivo_nostro_si_notifica_entro_60_giorni():
    di = DocumentoCatalogato("d1", "decreto.pdf", "Decreto ingiuntivo", data="2026-09-10", nostro=True)
    obblighi = obblighi_del_fascicolo([di], [Parte("Alfa S.r.l.", "controparte")], contesto={"notifica_estero": False, "sospensione_feriale": False}, oggi=OGGI)
    assert len(obblighi) == 1
    obbligo = obblighi[0]
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert obbligo.scadenza == "2026-11-09"
    assert obbligo.natura == "perentorio"
    assert obbligo.destinatari[0]["nome"] == "Alfa S.r.l."
    assert "3-bis L. 53/1994" in obbligo.destinatari[0]["fonte"]
    assert "art. 644 c.p.c." in obbligo.regola.fonti


def test_decreto_ingiuntivo_della_controparte_non_si_notifica():
    di = DocumentoCatalogato("d1", "decreto.pdf", "Decreto ingiuntivo", data="2026-09-10", nostro=False)
    assert obblighi_del_fascicolo([di], [Parte("Alfa S.r.l.", "controparte")], oggi=OGGI) == []


def test_lato_non_letto_resta_da_verificare():
    citazione = DocumentoCatalogato("c1", "citazione.pdf", "Atto di citazione", udienze=("2027-03-01",), nostro=None)
    obbligo = obblighi_del_fascicolo([citazione], [Parte("Blu Franco", "controparte")], contesto={"notifica_estero": False, "sospensione_feriale": False}, oggi=OGGI)[0]
    assert obbligo.stato == STATO_DA_VERIFICARE
    assert obbligo.scadenza == "2026-10-30"  # termine a ritroso: arretramento del sabato


def test_lavoro_contro_ministero_usa_il_distretto_del_giudice():
    ricorso = DocumentoCatalogato("r1", "ricorso.pdf", "Ricorso in materia di lavoro (art. 414 c.p.c.)", nostro=True, udienze=("2026-12-15",))
    parti = [
        Parte("Ministero dell'Istruzione e del Merito", "controparte", difensore="Avvocatura Distrettuale dello Stato di Venezia"),
    ]
    obbligo = obblighi_del_fascicolo([ricorso], parti, ufficio="Tribunale di Napoli Nord",
                                     contesto={"notifica_estero": False, "decreti_collegati": {"r1": "2026-11-10"}}, oggi=OGGI)[0]
    assert obbligo.scadenza == "2026-11-13"  # 30 giorni prima, con arretramento del festivo
    assert {c["evento_base"] for c in obbligo.calcoli} == {"udienza", "pronuncia_decreto"}
    destinatario = obbligo.destinatari[0]
    assert destinatario["presso"] == "presso Avvocatura distrettuale dello Stato di Napoli"
    assert "415, settimo comma" in destinatario["fonte"]


def test_avvocatura_dal_distretto_dell_ufficio():
    assert avvocatura_distrettuale("Tribunale di Palmi").startswith("Avvocatura distrettuale dello Stato di Reggio")
    assert "competente" in avvocatura_distrettuale("")


def test_ricorso_tar_amministrazione_e_controinteressati_con_deposito_successivo():
    ricorso = DocumentoCatalogato("t1", "ricorso_tar.pdf", "Ricorso al TAR", nostro=True)
    parti = [Parte("Comune di Alfa", "controparte"), Parte("Beta Gamma", "controinteressato")]
    obbligo = obblighi_del_fascicolo([ricorso], parti, contesto={"conoscenze_verificate": {"t1": "2026-09-01"}, "sospensione_feriale": False}, oggi=OGGI)[0]
    assert obbligo.scadenza == "2026-11-02"  # proroga del sabato/festivo
    assert {d["nome"] for d in obbligo.destinatari} == {"Comune di Alfa", "Beta Gamma"}
    assert "art. 144" in obbligo.destinatari[0]["fonte"]
    assert "art. 45 c.p.a." in obbligo.regola.dopo


def test_prova_di_notifica_successiva_chiude_l_obbligo():
    di = DocumentoCatalogato("d1", "decreto.pdf", "Decreto ingiuntivo", data="2026-09-10", nostro=True)
    obbligo = obblighi_del_fascicolo([di], [Parte("Alfa S.r.l.", "controparte")],
                                     contesto={"prove_notifica": [{"documento_id": "r9", "data": "2026-09-20", "atto_documento_id": "d1", "verificata": True, "destinatari_completi": True}]}, oggi=OGGI)[0]
    assert obbligo.stato == STATO_NOTIFICATO


def test_sentenza_notifica_facoltativa_presso_difensore():
    sentenza = DocumentoCatalogato("s1", "sentenza.pdf", "Sentenza", data="2026-09-01")
    obbligo = obblighi_del_fascicolo([sentenza], [Parte("Blu Franco", "controparte", difensore="Rosa Neri")], oggi=OGGI)[0]
    assert obbligo.stato == STATO_FACOLTATIVO
    assert obbligo.destinatari[0]["presso"] == "presso il difensore costituito Rosa Neri"


def test_raccolta_dal_catalogo_e_dall_archivio_esclude_i_precedenti():
    from web.services.obblighi_notifica_runtime import raccogli

    fascicolo = SimpleNamespace(id="F1", controparte="", avvocato_controparte="", documenti=[
        SimpleNamespace(id="ric", nome="ricorso_di.pdf"), SimpleNamespace(id="di", nome="decreto.pdf"), SimpleNamespace(id="prec", nome="precedente.pdf"),
    ])

    def fatto(oggetto: str, categoria: str, campo: str, valore: str, prove=None) -> Fatto:
        return Fatto(categoria=categoria, campo=campo, valore=valore, valore_letto=valore, oggetto_id=oggetto, prove=prove or [], verifica="verificata")

    fatti = [
        fatto("ric", "parte", "assistito", "Verdi Giulia", [{"codice": "lato", "esito": "ok", "dettaglio": "agisce"}]),
        fatto("ric", "parte", "controparte", "Alfa S.r.l.", [{"codice": "lato", "esito": "ok", "dettaglio": "resiste"}]),
        fatto("di", "data", "provvedimento", "2026-09-10"),
        fatto("di", "parte", "assistito", "Verdi Giulia", [{"codice": "lato", "esito": "ok", "dettaglio": "agisce"}]),
        fatto("prec", "evento", "natura_documentale", "precedente_giurisprudenziale"),
    ]
    etichette = {"ric": "Ricorso per decreto ingiuntivo", "di": "Decreto ingiuntivo", "prec": "Sentenza"}
    documenti, parti, contesto = raccogli(fascicolo, fatti, etichette)
    per_id = {d.id: d for d in documenti}
    assert "prec" not in per_id
    assert per_id["di"].nostro is True and per_id["di"].data == "2026-09-10"
    contesto.update(notifica_estero=False, sospensione_feriale=False)
    obblighi = obblighi_del_fascicolo(documenti, parti, contesto=contesto, oggi=OGGI)
    assert [(o.regola.id, o.scadenza) for o in obblighi] == [("decreto_ingiuntivo_644", "2026-11-09")]


def test_dati_generici_non_confermano_scadenza_o_notifica():
    di = DocumentoCatalogato("d1", "decreto.pdf", "Decreto ingiuntivo", data="2026-09-10", nostro=True)
    obbligo = obblighi_del_fascicolo([di], [Parte("Alfa S.r.l.", "controparte")],
        contesto={"prove_notifica": [{"documento_id": "r9", "data": "2026-09-20"}]}, oggi=OGGI)[0]
    assert obbligo.scadenza == ""
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert {v["campo"] for v in obbligo.dati_mancanti} == {"notifica_estero", "sospensione_feriale"}


def test_udienza_di_altro_atto_non_genera_termine():
    ricorso = DocumentoCatalogato("r1", "ricorso.pdf", "Ricorso in materia di lavoro (art. 414 c.p.c.)", nostro=True)
    obbligo = obblighi_del_fascicolo([ricorso], [Parte("Alfa S.r.l.", "controparte")],
        contesto={"udienze_future": ["2026-12-15"], "notifica_estero": False}, oggi=OGGI)[0]
    assert obbligo.scadenza == ""
    assert {v["campo"] for v in obbligo.dati_mancanti} == {"udienza", "pronuncia_decreto"}


def _fatto(oggetto: str, categoria: str, campo: str, valore: str, *, verifica: str = "verificata", prove=None) -> Fatto:
    return Fatto(categoria=categoria, campo=campo, valore=valore, valore_letto=valore, oggetto_id=oggetto, prove=prove or [], verifica=verifica)


def _fascicolo_con_copia_notificata(*fatti_copia: Fatto):
    from web.services.obblighi_notifica_runtime import raccogli

    fascicolo = SimpleNamespace(id="F1", controparte="", avvocato_controparte="", documenti=[SimpleNamespace(id="di", nome="decreto_notificato.pdf")])
    lato = [{"codice": "lato", "esito": "ok", "dettaglio": "agisce"}]
    fatti = [
        _fatto("di", "data", "provvedimento", "2026-09-10"),
        _fatto("di", "parte", "assistito", "Verdi Giulia", prove=lato),
        _fatto("di", "parte", "controparte", "Alfa S.r.l.", prove=[{"codice": "lato", "esito": "ok", "dettaglio": "resiste"}]),
        *fatti_copia,
    ]
    documenti, parti, contesto = raccogli(fascicolo, fatti, {"di": "Decreto ingiuntivo"})
    contesto.update(notifica_estero=False, sospensione_feriale=False)
    return obblighi_del_fascicolo(documenti, parti, contesto=contesto, oggi=OGGI)[0]


def test_relata_e_consegna_nella_copia_notificata_chiudono_l_obbligo():
    # Prima della 2.457.7 la raccolta non produceva mai il collegamento all'atto: l'obbligo restava aperto per sempre.
    obbligo = _fascicolo_con_copia_notificata(
        _fatto("di", "prova_notifica", "relata", "relata"),
        _fatto("di", "prova_notifica", "rdac", "rdac"),
    )
    assert obbligo.stato == STATO_NOTIFICATO
    assert obbligo.dati_mancanti == []


def test_consegna_plausibile_non_chiude_l_obbligo():
    obbligo = _fascicolo_con_copia_notificata(
        _fatto("di", "prova_notifica", "relata", "relata"),
        _fatto("di", "prova_notifica", "rdac", "rdac", verifica="plausibile"),
    )
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert "entrambe verificate" in obbligo.motivo


def test_relata_senza_ricevuta_di_consegna_lascia_aperto_l_obbligo():
    obbligo = _fascicolo_con_copia_notificata(_fatto("di", "prova_notifica", "relata", "relata"))
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert "ricevuta di avvenuta consegna" in obbligo.motivo


def test_relata_non_confermata_lascia_aperto_l_obbligo():
    obbligo = _fascicolo_con_copia_notificata(
        _fatto("di", "prova_notifica", "relata", "relata", verifica="plausibile"),
        _fatto("di", "prova_notifica", "rdac", "rdac"),
    )
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert "entrambe verificate" in obbligo.motivo


def test_relata_respinta_non_vale_come_prova():
    obbligo = _fascicolo_con_copia_notificata(
        _fatto("di", "prova_notifica", "relata", "relata", verifica="respinta"),
        _fatto("di", "prova_notifica", "rdac", "rdac"),
    )
    assert obbligo.stato == STATO_DA_NOTIFICARE


def test_relata_in_file_separato_non_si_collega_per_somiglianza():
    from web.services.obblighi_notifica_runtime import prova_notifica

    relata = [_fatto("rel", "prova_notifica", "relata", "relata"), _fatto("rel", "prova_notifica", "rdac", "rdac")]
    prova = prova_notifica("rel", relata, {"rel": "Relata di notifica", "di": "Decreto ingiuntivo"})
    assert prova["atto_documento_id"] == ""


def test_relata_catalogata_senza_letture_resta_una_relata_non_verificata():
    # NOT-01: il catalogo dice «Relata di notifica» ma il motore non ha (ancora) letto la relata nel testo:
    # la prova non va scartata, ma non è verificata e non si collega a nessun atto.
    from web.services.obblighi_notifica_runtime import prova_notifica

    prova = prova_notifica("rel", [], {"rel": "Relata di notifica"})
    assert prova["relata"] is True
    assert prova["verificata"] is False and prova["consegna"] is False
    assert prova["atto_documento_id"] == ""


def test_destinatario_non_nominato_nella_prova_lascia_aperto_l_obbligo():
    di = DocumentoCatalogato("d1", "decreto.pdf", "Decreto ingiuntivo", data="2026-09-10", nostro=True)
    prova = {"documento_id": "d1", "atto_documento_id": "d1", "verificata": True, "consegna": True, "destinatari": ["Alfa S.r.l."]}
    obbligo = obblighi_del_fascicolo([di], [Parte("Alfa S.r.l.", "controparte"), Parte("Beta Mario", "controparte")],
                                     contesto={"prove_notifica": [prova], "notifica_estero": False, "sospensione_feriale": False}, oggi=OGGI)[0]
    assert obbligo.stato == STATO_DA_NOTIFICARE
    assert "non nomina tutti i destinatari" in obbligo.motivo


def test_appello_termine_breve_dalla_notifica_della_sentenza():
    # Art. 325 c.p.c.: notificata la sentenza, l'appello va notificato entro 30 giorni (prima dei 6 mesi dell'art. 327).
    appello = DocumentoCatalogato("a1", "appello.pdf", "Atto di appello", nostro=True)
    contesto = {"pubblicazioni_verificate": {"a1": "2026-06-15"}, "notifica_sentenza": "2026-09-01",
                "notifica_estero": False, "sospensione_feriale": True}
    obbligo = obblighi_del_fascicolo([appello], [Parte("Alfa S.r.l.", "controparte", difensore="Rosa Neri")], contesto=contesto, oggi=OGGI)[0]
    assert obbligo.scadenza == "2026-10-01"
    assert "art. 325" in obbligo.formula


def test_appello_senza_notifica_della_sentenza_resta_il_termine_lungo():
    appello = DocumentoCatalogato("a1", "appello.pdf", "Atto di appello", nostro=True)
    contesto = {"pubblicazioni_verificate": {"a1": "2026-06-15"}, "notifica_estero": False, "sospensione_feriale": True}
    obbligo = obblighi_del_fascicolo([appello], [Parte("Alfa S.r.l.", "controparte", difensore="Rosa Neri")], contesto=contesto, oggi=OGGI)[0]
    assert obbligo.scadenza == "2027-01-15"  # 6 mesi + 31 giorni di agosto
    assert obbligo.dati_mancanti == []


def test_raccolta_legge_la_notifica_della_sentenza_dalla_copia_notificata():
    from web.services.obblighi_notifica_runtime import raccogli

    fascicolo = SimpleNamespace(id="F1", controparte="", avvocato_controparte="", documenti=[SimpleNamespace(id="sent", nome="sentenza_notificata.pdf")])
    fatti = [
        _fatto("sent", "prova_notifica", "relata", "relata"),
        _fatto("sent", "prova_notifica", "rdac", "rdac"),
        _fatto("sent", "data", "notifica", "2026-09-01"),
        _fatto("sent", "parte", "controparte", "Alfa S.r.l."),
    ]
    _, _, contesto = raccogli(fascicolo, fatti, {"sent": "Sentenza"})
    assert contesto["notifica_sentenza"] == "2026-09-01"


def test_istituto_scolastico_statale_presso_avvocatura_distrettuale():
    """NOT-09: art. 1 c. 2 D.Lgs. 165/2001, art. 11 R.D. 1611/1933, art. 415 c.p.c. (Normattiva, 03/11/2026)."""
    ricorso = DocumentoCatalogato("r1", "ricorso.pdf", "Ricorso in materia di lavoro (art. 414 c.p.c.)", nostro=True, udienze=("2026-12-15",))
    parti = [Parte("Istituto Comprensivo Statale G. Pascoli", "controparte"),
             Parte("Ufficio Scolastico Regionale per la Calabria", "controparte"),
             Parte("Liceo Scientifico L. Siciliani", "controparte")]
    obbligo = obblighi_del_fascicolo([ricorso], parti, contesto={"notifica_estero": False, "decreti_collegati": {"r1": "2026-11-10"}}, oggi=OGGI, ufficio="Tribunale di Palmi")[0]
    for destinatario in obbligo.destinatari:
        assert destinatario["presso"].startswith("presso Avvocatura distrettuale dello Stato di Reggio")
        assert "art. 11 R.D. 1611/1933" in destinatario["fonte"] and "D.Lgs. 165/2001" in destinatario["fonte"]
        assert "417-bis" in destinatario["fonte"] and "prassi dello studio" in destinatario["nota"]
        assert "sede" not in destinatario["presso"]


def test_istituto_non_scolastico_resta_pa_presso_la_sede():
    ricorso = DocumentoCatalogato("r1", "ricorso.pdf", "Ricorso in materia di lavoro (art. 414 c.p.c.)", nostro=True, udienze=("2026-12-15",))
    obbligo = obblighi_del_fascicolo([ricorso], [Parte("Istituto Nazionale Previdenza Sociale INPS", "controparte")], contesto={"notifica_estero": False}, oggi=OGGI)[0]
    assert obbligo.destinatari[0]["presso"].startswith("presso la sede")


def test_sentenza_contro_lo_stato_contumace_solo_parti_della_sentenza_presso_avvocatura():
    # Fascicolo reale Alessi (RG 2539/2025, Tribunale di Velletri): MIM contumace; l'Istituto comprensivo è nominato nel
    # ricorso ma non è parte della sentenza.
    sentenza = DocumentoCatalogato("s1", "20708622s.pdf", "Sentenza", data="2026-10-07")
    parti = [Parte("MINISTERO DELL'ISTRUZIONE E DEL MERITO", "controparte", difensore="Avvocatura Distrettuale di Stato di Roma",
                   documenti=("ricorso", "s1"), contumace=True),
             Parte("Istituto Comprensivo «Anzio III» di Anzio", "controparte", documenti=("ricorso",))]
    obbligo = obblighi_del_fascicolo([sentenza], parti, ufficio="Tribunale di Velletri", oggi=OGGI)[0]
    assert [d["nome"] for d in obbligo.destinatari] == ["MINISTERO DELL'ISTRUZIONE E DEL MERITO"]
    destinatario = obbligo.destinatari[0]
    assert destinatario["presso"].startswith("presso Avvocatura distrettuale dello Stato")
    assert "art. 292 c.p.c." in destinatario["fonte"] and "contumace" in destinatario["nota"]
    assert "art. 14 D.L. 669/1996" in obbligo.regola.fonti and "120 giorni" in obbligo.regola.avvertenze


def test_sentenza_privato_contumace_alla_parte_personalmente():
    sentenza = DocumentoCatalogato("s1", "sentenza.pdf", "Sentenza", data="2026-09-01")
    obbligo = obblighi_del_fascicolo([sentenza], [Parte("Blu Franco", "controparte", difensore="Rosa Neri", documenti=("s1",),
                                                        contumace=True)], oggi=OGGI)[0]
    assert obbligo.destinatari[0]["presso"].startswith("alla parte personalmente")
    assert obbligo.destinatari[0]["fonte"].startswith("art. 292 c.p.c.")


def test_rettifica_aggiorna_la_stessa_bozza_ma_rispetta_la_conferma(tmp_path, monkeypatch):
    from pct.scadenziario import GestioneScadenziario, StatoTermine
    from web.services import obblighi_notifica_runtime as runtime

    db = str(tmp_path / "scadenze.json")
    monkeypatch.setattr("web.helpers.get_scadenziario", lambda: GestioneScadenziario(db))
    monkeypatch.setattr(runtime, "oggi_roma", lambda: date(2026, 11, 11))
    fascicolo = SimpleNamespace(id="F1")
    obbligo = {
        "stato": STATO_DA_NOTIFICARE, "scadenza": "2026-12-01", "chiave": "prova:atto",
        "atti": "ricorso", "documento": "Ricorso", "destinatari": [],
        "fonti": ["art. 415 c.p.c."], "formula": "Termine di prova", "natura": "perentorio", "avvertenze": "",
    }
    assert runtime.allinea_scadenze(fascicolo, [obbligo])["creati"] == 1
    iniziale, = GestioneScadenziario(db).bozze()
    obbligo["scadenza"] = "2026-12-10"
    assert runtime.allinea_scadenze(fascicolo, [obbligo])["aggiornati"] == 1
    manager = GestioneScadenziario(db)
    aggiornata, = manager.bozze()
    assert aggiornata.id == iniziale.id and aggiornata.data_scadenza == "2026-12-10"
    manager.aggiorna(aggiornata.id, stato=StatoTermine.APERTO)
    obbligo["scadenza"] = "2026-12-15"
    assert runtime.allinea_scadenze(fascicolo, [obbligo])["da_verificare"] == 1
    conservata, = GestioneScadenziario(db).tutte(solo_aperte=False)
    assert conservata.data_scadenza == "2026-12-10"


def test_le_ricevute_di_una_sentenza_non_si_trasferiscono_a_un_altra():
    from pct.archivio_letture.copie_atti import riunisci_obblighi
    from pct.obblighi_notifica_atto import una_voce_per_atto

    obblighi = [{"documentoId": oid, "documento": oid, "chiave": oid, "regola": "sentenza_notifica_breve",
                 "stato": stato, "facoltativa": True}
                for oid, stato in (("titolo-civile", "notificato"), ("sentenza-tar", "facoltativa"),
                                   ("copia-tar", "facoltativa"))]
    identita = {"titolo-civile": "testo-civile", "sentenza-tar": "testo-tar", "copia-tar": "testo-tar"}
    esiti = una_voce_per_atto(riunisci_obblighi(obblighi, identita), {})
    assert {v["documentoId"]: v["stato"] for v in esiti} == {"titolo-civile": "notificato", "sentenza-tar": "facoltativa"}
    tar = next(v for v in esiti if v["documentoId"] == "sentenza-tar")
    assert {f["documentoId"] for f in tar["fonti_documentali"]} == {"sentenza-tar", "copia-tar"}


def test_la_sentenza_del_tar_espone_il_cpa_anche_in_presidi_con_titoli_civili():
    civile = DocumentoCatalogato("CIV", "Titolo civile", "Sentenza")
    tar = DocumentoCatalogato("TAR", "Sentenza TAR", "Sentenza", giurisdizione="amministrativo")
    contesto = {"prove_notifica": [{"atto_documento_id": "TAR", "verificata": True, "data": "2025-12-15",
                                   "destinatari_completi": True}]}
    esiti = {o.documento.id: o for o in obblighi_del_fascicolo([civile, tar], [], contesto=contesto, oggi=OGGI)}
    assert "art. 325 c.p.c." in esiti["CIV"].regola.fonti
    amministrativa = esiti["TAR"]
    assert amministrativa.regola.fonti == ("art. 92 c.p.a.", "art. 3-bis L. 53/1994")
    assert amministrativa.to_dict()["etichetta"] == "Sentenza amministrativa"
    assert amministrativa.stato == STATO_NOTIFICATO and not amministrativa.calcoli


def test_riscontro_storico_non_attesta_il_termine_breve():
    from types import SimpleNamespace
    from pct.obblighi_notifica_atto import una_voce_per_atto
    from web.services.obblighi_notifica_runtime import _qualifica_prove_storiche

    def doc(identifier, impronta):
        return SimpleNamespace(id=identifier, hash_sha256=impronta)

    documenti = [doc("invio", "a"), doc("rac", "b"), doc("rdac", "c"), doc("sentenza", "d")]
    fatto = SimpleNamespace(
        campo="riscontro_notifica_pec_storica", verifica="plausibile", oggetto_id="invio",
        prove=[{"impronte_eml": {"invio": "a", "rac": "b", "rdac": "c"},
                "impronte_allegati": ["d"], "accettazione_data": "2026-04-20T10:00:00+02:00",
                "consegne": [{"documento_id": "rdac", "data": "2026-04-20T10:01:00+02:00"}]}],
    )
    prova = {"atto_documento_id": "sentenza", "documento_id": "invio",
             "verificata": True, "relata": True, "consegna": True, "data": "2026-04-20"}
    estranea = {**prova, "documento_id": "altra-pec", "data": "2026-05-01"}
    _qualifica_prove_storiche([prova, estranea], [fatto], documenti)
    assert prova["verificata"] is False
    assert estranea["verificata"] is True
    voce = {"documentoId": "sentenza", "regola": "sentenza_notifica_breve",
            "stato": "facoltativa", "facoltativa": True}
    esito, = una_voce_per_atto([voce], {"prove_notifica": [prova]})
    assert esito["stato"] == "da_verificare"
    assert esito["calcoli"] == []
    assert "pubblici elenchi" in esito["motivo"]

    copia = doc("copia", "e")
    fatti = [fatto, *(
        SimpleNamespace(oggetto_id=oid, campo="impronta_testo_atto", valore="testo_identico",
                        verifica="verificata", sha256=impronta)
        for oid, impronta in (("sentenza", "d"), ("copia", "e"))
    )]
    prova_copia = {**estranea, "atto_documento_id": "copia", "data": "2026-04-20"}
    _qualifica_prove_storiche([prova_copia], fatti, [*documenti, copia])
    assert prova_copia["verificata"] is False

    documenti[1].hash_sha256 = "modificata"
    seconda = {**estranea, "documento_id": "invio", "data": "2026-04-20"}
    _qualifica_prove_storiche([seconda], [fatto], documenti)
    assert seconda["verificata"] is True



def test_due_decreti_con_stessa_data_sono_obblighi_distinti_senza_identita():
    from pct.obblighi_notifica_atto import una_voce_per_atto
    rows = [{"documentoId": key, "documento": key, "chiave": "decreto:" + key,
             "regola": "decreto_ingiuntivo_644", "stato": "da_notificare", "dataAtto": "2026-12-01"}
            for key in ("primo", "secondo")]
    result = una_voce_per_atto(rows, {})
    assert {row["documentoId"] for row in result} == {"primo", "secondo"}


def test_fase_superata_non_attesta_una_notifica_con_ricevuta_non_correlata():
    from pct.obblighi_notifica_atto import una_voce_per_atto
    row = {"documentoId": "ricorso", "documento": "Ricorso", "chiave": "lavoro:ricorso",
           "regola": "lavoro_415", "stato": "da_notificare"}
    context = {"sentenze": ["sentenza"], "prove_notifica": [
        {"documento_id": "relata-separata", "relata": True, "verificata": False, "consegna": False}]}
    result, = una_voce_per_atto([row], context)
    assert result["stato"] == "da_verificare"


def test_prova_trasporto_non_usa_accettazione_come_decorrenza_della_sentenza():
    sentenza = DocumentoCatalogato("sentenza", "sentenza.pdf", "Sentenza", data="2026-09-01")
    proof = {"atto_documento_id": "sentenza", "verificata": True, "destinatari_completi": True,
             "tipo_verifica": "ricevute_gestore", "idonea_calcolo_termini": False,
             "data": "2026-09-01", "data_consegna": "2026-09-02", "data_consegna_univoca": True}
    result, = obblighi_del_fascicolo([sentenza], [], contesto={"prove_notifica": [proof]}, oggi=OGGI)
    assert result.stato == STATO_NOTIFICATO
    assert result.calcoli == []
