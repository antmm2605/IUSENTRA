"""Notifiche PEC storiche: dalle ricevute verificate del gestore al registro delle notifiche e al ragionamento."""

import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from pct.notifiche_pec_storiche_prova import Invio, LetturaRelata, prova_spedizioni
from pct.registro_notifiche_storiche import registra_spedizioni
from pct.ricevute_pec_gestore import verifica_ricevuta_gestore
from tests.pec_ricevute_ca_di_prova import STUDIO, daticert, messaggio_inviato, pki, ricevuta

A, B = "ads.rc@pec.test", "ministero@pec.test"
MSGID = "<invio-1@studio.test>"
CF = "MNTGPP94L01G791A"
SENTENZA = b"%PDF-1.7 sentenza firmata"
RELATA = b"%PDF-1.7 relata firmata"
TESTO_RELATA = f"""RELATA DI NOTIFICA EX ART. 3-BIS L. 53/1994
Io sottoscritto Avv. GIUSEPPE MONTAGNESE C.F: {CF}, con studio in Taurianova
HO NOTIFICATO A
1) - AVVOCATURA DISTRETTUALE DELLO STATO C.F: 92006980806 mediante inoltro all'indirizzo pec: {A} estratto dal pubblico elenco: RegInde;
2) - MINISTERO C.F: 80185250588 mediante inoltro all'indirizzo pec: {B} estratto dal pubblico elenco: IPA;
I seguenti atti:
A) - Sentenza (File: Sentenza.PDF)
Natura del documento: Copia estratta dal fascicolo informatico
Attesto che il presente documento, da me firmato digitalmente, e' conforme alla copia digitale presente nel fascicolo informatico;
B) - Relata di notifica.
DICHIARO
Che la presente notifica e' stata inviata dal mio indirizzo PEC: studio@pec.example.test
"""


def _sha(dati):
    return hashlib.sha256(dati).hexdigest()


def _lettore(testo=TESTO_RELATA, integra=True, cf=CF):
    return lambda _dati, _nome: LetturaRelata(testo, integra, cf)


@pytest.fixture(scope="module")
def spedizione():
    p = pki()
    invio = messaggio_inviato([A, B], {"Sentenza.PDF": SENTENZA, "Relata di notifica.pdf": RELATA}, message_id=MSGID)
    rac = ricevuta(p, "accettazione", daticert("accettazione", destinatari=[A, B], msgid=MSGID))
    rdac = {d: ricevuta(p, "avvenuta-consegna", daticert("avvenuta-consegna", destinatari=[A, B], msgid=MSGID, consegna=d,
                                                         ora="10:17:24"), originale=invio) for d in (A, B)}
    ricevute = {"RAC": rac, "RDA": rdac[A], "RDB": rdac[B]}
    esiti = [verifica_ricevuta_gestore(raw, riferimento=rif, casella_studio=STUDIO, fiducia=p.fiducia, revoche=p.revoche())
             for rif, raw in ricevute.items()]
    assert all(e.verificata for e in esiti)
    return SimpleNamespace(p=p, invio=invio, esiti=esiti, ricevute=ricevute, documenti={"SEN": _sha(SENTENZA), "ALTRO": "0" * 64})


def _prova(s, *, invii=None, esiti=None, lettore=None, documenti=None):
    return prova_spedizioni(esiti if esiti is not None else s.esiti,
                            invii if invii is not None else [Invio("INV", s.invio)], casella_studio=STUDIO,
                            documenti=documenti or s.documenti, leggi_relata_file=lettore or _lettore())


def test_spedizione_provata_lega_l_atto_della_relata_con_la_stessa_impronta(spedizione):
    [esito] = _prova(spedizione)
    assert esito.provata, esito.motivo
    assert esito.data_consegna == "2026-04-20"
    assert [a["documento_id"] for a in esito.atti] == ["SEN"] and esito.atti[0]["copia_attestata"]
    assert {c["destinatario"] for c in esito.consegne} == {A, B}
    assert esito.relata["codice_fiscale"] == CF


@pytest.mark.parametrize("variante, motivo", [
    ("senza_invio", "Manca il messaggio inviato"),
    ("riferimento_diverso", "Manca il messaggio inviato"),
    ("senza_consegna_b", f"Manca la ricevuta di avvenuta consegna verificata per {B}"),
    ("relata_altro_indirizzo", "indirizzi dei destinatari nella relata"),
    ("relata_non_firmata", "non è firmata digitalmente"),
    ("relata_firmata_da_altri", "codice fiscale diverso"),
    ("atto_non_nel_fascicolo", "Nessun atto elencato nella relata"),
])
def test_dubbio_con_motivo_preciso(spedizione, variante, motivo):
    s = spedizione
    argomenti = {}
    if variante == "senza_invio":
        argomenti["invii"] = []
    elif variante == "riferimento_diverso":
        argomenti["invii"] = [Invio("INV", messaggio_inviato([A, B], {"Sentenza.PDF": SENTENZA, "Relata di notifica.pdf": RELATA},
                                                              message_id="<altro@studio.test>"))]
    elif variante == "senza_consegna_b":
        argomenti["esiti"] = [e for e in s.esiti if e.riferimento != "RDB"]
    elif variante == "relata_altro_indirizzo":
        argomenti["lettore"] = _lettore(TESTO_RELATA.replace(B, "estraneo@pec.test"))
    elif variante == "relata_non_firmata":
        argomenti["lettore"] = _lettore(integra=False)
    elif variante == "relata_firmata_da_altri":
        argomenti["lettore"] = _lettore(cf="RSSMRA80A01H501U")
    elif variante == "atto_non_nel_fascicolo":
        argomenti["documenti"] = {"ALTRO": "0" * 64}
    [esito] = _prova(s, **argomenti)
    assert not esito.provata and motivo in esito.motivo


def test_ricevuta_di_un_altro_messaggio_non_prova_la_consegna(spedizione):
    s = spedizione
    altra = ricevuta(s.p, "avvenuta-consegna", daticert("avvenuta-consegna", destinatari=[A, B], msgid="<altro@studio.test>",
                                                        consegna=B, ora="10:17:24"), originale=s.invio)
    esito_altra = verifica_ricevuta_gestore(altra, riferimento="RDB", casella_studio=STUDIO, fiducia=s.p.fiducia, revoche=s.p.revoche())
    esiti = [e for e in s.esiti if e.riferimento != "RDB"] + [esito_altra]
    esito = next(e for e in _prova(s, esiti=esiti) if e.msgid == "invio-1@studio.test")
    assert not esito.provata and B in esito.motivo


def _registro_in_memoria(monkeypatch, conn):
    from web import helpers
    from web.services import notification_presidia_runtime

    monkeypatch.setattr(helpers, "_studio_db", lambda _: SimpleNamespace(
        conn=conn, fetchall_readonly=lambda sql, params: conn.execute(sql, params).fetchall()))
    monkeypatch.setattr(notification_presidia_runtime, "_tenant_id", lambda: "studio")


def test_registro_e_consegne_verificate_con_titolo_notificato(spedizione, monkeypatch):
    from web.services.ragionamento_raccolta import _consegne_verificate

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _registro_in_memoria(monkeypatch, conn)
    spedizioni = _prova(spedizione)
    assert registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=spedizioni)["creati"] == 1
    [(bundle,)] = conn.execute("SELECT bundle_id FROM notification_proof_bundles").fetchall()
    deliveries = _consegne_verificate("F1")
    assert set(deliveries) == {"SEN"}
    recipients = deliveries["SEN"]["destinatari"]
    assert [{k: v for k, v in r.items() if k != "voce"} for r in recipients] == [
        {"indirizzo": A, "ruolo": "avvocatura_stato"}, {"indirizzo": B, "ruolo": "amministrazione"}]
    for recipient, fiscal in zip(recipients, ("92006980806", "80185250588"), strict=True):
        assert set(recipient) == {"indirizzo", "ruolo", "voce"}
        assert fiscal in recipient["voce"] and recipient["indirizzo"] in recipient["voce"]
    assert {k: v for k, v in deliveries["SEN"].items() if k != "destinatari"} == {
        "data": "2026-04-20", "riferimento": bundle, "titolo_esecutivo": "verificato"}
    # Rieseguito con le stesse prove: nulla cambia.
    assert registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=_prova(spedizione))["invariati"] == 1
    # La ricevuta di consegna a B sparisce: il caso torna da rivedere e la prova non vale più.
    senza_b = _prova(spedizione, esiti=[e for e in spedizione.esiti if e.riferimento != "RDB"])
    assert registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=senza_b)["da_rivedere"] == 1
    assert _consegne_verificate("F1") == {}


def test_copia_senza_attestazione_non_e_titolo(spedizione, monkeypatch):
    from web.services.ragionamento_raccolta import _consegne_verificate

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _registro_in_memoria(monkeypatch, conn)
    testo = TESTO_RELATA.replace("Attesto che il presente documento, da me firmato digitalmente, e' conforme alla copia digitale presente nel fascicolo informatico;", "")
    registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=_prova(spedizione, lettore=_lettore(testo)))
    assert "titolo_esecutivo" not in _consegne_verificate("F1")["SEN"]


def test_lavoro_in_sfondo_non_riverifica_cio_che_e_invariato(spedizione, monkeypatch, tmp_path):
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import notifiche_pec_storiche_runtime as runtime

    s = spedizione
    monkeypatch.setattr(runtime, "_ricalcola", lambda _f: None)
    contenuti = {"INV": s.invio, "SEN": SENTENZA, **s.ricevute}
    documenti = [SimpleNamespace(id=k, percorso=f"F1/{k}.{'pdf' if k == 'SEN' else 'eml'}", nome=k, hash_sha256=_sha(v))
                 for k, v in contenuti.items()]
    fascicolo = SimpleNamespace(id="F1", documenti=documenti)
    registro = RegistroLetture(tmp_path / "letture.sqlite")
    registro.registra_inventario("studio", "F1", [Oggetto("documento", k, sha256=_sha(v)) for k, v in contenuti.items()])
    chiamate = []

    def verifica(raw, **kw):
        chiamate.append(kw["riferimento"])
        return verifica_ricevuta_gestore(raw, fiducia=s.p.fiducia, revoche=s.p.revoche(), **kw)

    conn = sqlite3.connect(":memory:")
    argomenti = dict(conn=conn, tenant="studio", casella=STUDIO, registro=registro, indice=runtime.IndiceCasella(),
                     leggi_bytes=lambda _f, d: contenuti[d.id], verifica=verifica, lettore_relata=_lettore())
    primo = runtime.esamina_fascicolo(fascicolo, **argomenti)
    assert primo["provate"] == 1 and primo["creati"] == 1 and sorted(chiamate) == ["RAC", "RDA", "RDB"]
    assert runtime.esamina_fascicolo(fascicolo, **argomenti) == {"esaminato": False, "invariato": True}
    # Un documento nuovo riapre il fascicolo, ma le ricevute con la stessa impronta non si riverificano.
    fascicolo.documenti.append(SimpleNamespace(id="NUOVO", percorso="F1/NUOVO.pdf", nome="sintetico", hash_sha256="1" * 64))
    registro.registra_inventario("studio", "F1", [*registro.oggetti("studio", "F1"), Oggetto("documento", "NUOVO", sha256="1" * 64)])
    secondo = runtime.esamina_fascicolo(fascicolo, **argomenti)
    assert secondo["invariati"] == 1 and sorted(chiamate) == ["RAC", "RDA", "RDB"]
    motivi = conn.execute("SELECT esito FROM notification_historic_checks WHERE ambito='spedizione'").fetchall()
    assert [m[0] for m in motivi] == ["provata"]


def test_consegna_dopo_le_21_si_perfeziona_alle_7_del_giorno_dopo(spedizione):
    s = spedizione
    sera = {d: ricevuta(s.p, "avvenuta-consegna", daticert("avvenuta-consegna", destinatari=[A, B], msgid=MSGID, consegna=d,
                                                           ora="21:05:00"), originale=s.invio) for d in (A, B)}
    esiti = [s.esiti[0]] + [verifica_ricevuta_gestore(raw, riferimento=f"S{d}", casella_studio=STUDIO, fiducia=s.p.fiducia,
                                                      revoche=s.p.revoche()) for d, raw in sera.items()]
    [esito] = _prova(s, esiti=esiti)
    assert esito.provata and esito.data_consegna == "2026-04-21"  # art. 147, terzo comma, c.p.c.


def test_indirizzo_ordinario_in_piu_non_e_destinatario_della_notifica(spedizione):
    s = spedizione
    ordinario = "segreteria@example.test"
    invio = messaggio_inviato([A, B, ordinario], {"Sentenza.PDF": SENTENZA, "Relata di notifica.pdf": RELATA}, message_id=MSGID)
    [esito] = _prova(s, invii=[Invio("INV", invio)])
    assert esito.provata and esito.invio["destinatari_non_certificati"] == [ordinario]
    # Se la relata elenca anche l'indirizzo non certificato, la notifica a quel destinatario non è provata e si
    # dichiara; quella alle caselle consegnate resta provata (art. 3-bis, comma 3, destinatario per destinatario).
    testo = TESTO_RELATA.replace("I seguenti atti:", f"3) - TERZO mediante inoltro all'indirizzo pec: {ordinario};\nI seguenti atti:")
    [esito] = _prova(s, invii=[Invio("INV", invio)], lettore=_lettore(testo))
    assert not esito.provata and esito.relata["destinatari_non_consegnati"] == [ordinario]
    assert all(c["prova_completa"] for c in esito.consegne)
    assert next(v for v in esito.esiti_destinatari if v["pec"] == ordinario)["stato"] == "non_certificato"
    assert {c["destinatario"] for c in esito.consegne} == {A, B}


def test_senza_inviati_vale_l_originale_nella_ricevuta_completa_firmata(spedizione, monkeypatch):
    from pct.ricevute_pec_gestore import originale_certificato
    from web.services.ragionamento_raccolta import _consegne_verificate

    s = spedizione
    originale = originale_certificato(s.ricevute["RDA"])
    assert originale and b"Sentenza.PDF" in originale
    [esito] = prova_spedizioni(s.esiti, [], casella_studio=STUDIO, documenti=s.documenti, leggi_relata_file=_lettore(),
                               originali={"invio-1@studio.test": Invio("RDA#postacert.eml", originale, "ricevuta_completa")})
    assert esito.provata and esito.invio["fonte"] == "ricevuta_completa" and esito.data_consegna == "2026-04-20"
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _registro_in_memoria(monkeypatch, conn)
    registra_spedizioni(conn, tenant="studio", fascicolo_id="F1", casella=STUDIO, spedizioni=[esito])
    assert _consegne_verificate("F1")["SEN"]["data"] == "2026-04-20"
    # Senza la consegna a B l'originale certificato non basta: serve una ricevuta completa per ogni destinatario.
    [parziale] = prova_spedizioni([e for e in s.esiti if e.riferimento != "RDB"], [], casella_studio=STUDIO, documenti=s.documenti,
                                  leggi_relata_file=_lettore(),
                                  originali={"invio-1@studio.test": Invio("RDA#postacert.eml", originale, "ricevuta_completa")})
    assert not parziale.provata and B in parziale.motivo


def test_lavoro_in_sfondo_usa_l_originale_certificato_se_manca_l_invio(spedizione, monkeypatch, tmp_path):
    from pct.registro_letture import Oggetto, RegistroLetture
    from web.services import notifiche_pec_storiche_runtime as runtime

    s = spedizione
    monkeypatch.setattr(runtime, "_ricalcola", lambda _f: None)
    contenuti = {"SEN": SENTENZA, **s.ricevute}
    documenti = [SimpleNamespace(id=k, percorso=f"F1/{k}.{'pdf' if k == 'SEN' else 'eml'}", nome=k, hash_sha256=_sha(v))
                 for k, v in contenuti.items()]
    registro = RegistroLetture(tmp_path / "letture.sqlite")
    registro.registra_inventario("studio", "F1", [Oggetto("documento", k, sha256=_sha(v)) for k, v in contenuti.items()])
    esito = runtime.esamina_fascicolo(
        SimpleNamespace(id="F1", documenti=documenti), conn=sqlite3.connect(":memory:"), tenant="studio", casella=STUDIO,
        registro=registro, indice=runtime.IndiceCasella(), leggi_bytes=lambda _f, d: contenuti[d.id],
        verifica=lambda raw, **kw: verifica_ricevuta_gestore(raw, fiducia=s.p.fiducia, revoche=s.p.revoche(), **kw),
        lettore_relata=_lettore())
    assert esito["provate"] == 1 and esito["creati"] == 1


def _negativa(s, *, destinatario=B, msgid=MSGID, tipo="errore-consegna", ora="10:17:26"):
    xml = daticert(tipo, destinatari=[A, B], msgid=msgid, ora=ora).replace(b'errore="nessuno"', b'errore="altro"')
    if tipo != "non-accettazione":
        xml = xml.replace(b"</dati>", f"<consegna>{destinatario}</consegna></dati>".encode())
    raw = ricevuta(s.p, tipo, xml, msgid=msgid)
    return verifica_ricevuta_gestore(raw, riferimento="NEG", casella_studio=STUDIO,
                                     fiducia=s.p.fiducia, revoche=s.p.revoche())


def test_prova_parziale_forte_conserva_solo_destinatario_con_ancore_complete(spedizione):
    esiti = [e for e in spedizione.esiti if e.riferimento != "RDB"]
    [prova] = _prova(spedizione, esiti=esiti)
    assert not prova.provata
    assert len(prova.consegne) == 1
    assert prova.consegne[0]["destinatario"] == A and prova.consegne[0]["prova_completa"]
    assert {v["pec"]: v["stato"] for v in prova.esiti_destinatari} == {A: "consegnato", B: "mancante"}
    assert prova.consegne[0]["codice_fiscale"] == "92006980806"
    [senza_firma] = _prova(spedizione, esiti=esiti, lettore=_lettore(integra=False))
    assert not senza_firma.provata and not senza_firma.consegne
    assert not any(v["prova_completa"] for v in senza_firma.esiti_destinatari)


@pytest.mark.parametrize("con_rdac", [False, True])
def test_negativa_verificata_riguarda_solo_il_suo_destinatario(spedizione, con_rdac):
    negativa = _negativa(spedizione)
    assert negativa.verificata
    esiti = [e for e in spedizione.esiti if con_rdac or e.riferimento != "RDB"] + [negativa]
    [prova] = _prova(spedizione, esiti=esiti)
    assert not prova.provata
    assert [c["destinatario"] for c in prova.consegne if c["prova_completa"]] == [A]
    stati = {v["pec"]: v for v in prova.esiti_destinatari}
    assert stati[B]["stato"] == ("discordante" if con_rdac else "negativo")
    assert stati[B]["ancore_verificate"] and not stati[B]["prova_completa"]
    assert prova.esiti_negativi[0]["message_id"] == "invio-1@studio.test"


@pytest.mark.parametrize("ora", ["10:17:12", "22:17:12"])
def test_preavviso_non_cancella_una_consegna_verificata(spedizione, ora):
    preavviso = _negativa(spedizione, tipo="preavviso-errore-consegna", ora=ora)
    assert preavviso.verificata
    [prova] = _prova(spedizione, esiti=[*spedizione.esiti, preavviso])
    assert prova.provata and all(c["prova_completa"] for c in prova.consegne)


def test_non_accettazione_concorrente_rende_ambigue_le_ancore_comuni(spedizione):
    negativa = _negativa(spedizione, tipo="non-accettazione")
    assert negativa.verificata
    [prova] = _prova(spedizione, esiti=[*spedizione.esiti, negativa])
    assert not prova.provata and not prova.consegne
    assert "non accettazione" in prova.motivo


def test_negativa_altro_tentativo_non_contamina_stessi_atti(spedizione):
    negativa = _negativa(spedizione, msgid="<altro-tentativo@studio.test>")
    assert negativa.verificata
    prove = _prova(spedizione, esiti=[*spedizione.esiti, negativa])
    assert next(s for s in prove if s.msgid == "invio-1@studio.test").provata
    assert not next(s for s in prove if s.msgid == "altro-tentativo@studio.test").provata


def test_duplicati_della_stessa_certificazione_non_sono_due_consegne(spedizione):
    from dataclasses import replace

    duplicato = replace(next(e for e in spedizione.esiti if e.riferimento == "RDA"), riferimento="COPIA-RDA")
    [prima] = _prova(spedizione, esiti=[*spedizione.esiti, duplicato])
    [dopo] = _prova(spedizione, esiti=[duplicato, *reversed(spedizione.esiti)])
    assert prima.provata and dopo.provata
    assert prima.come_dizionario() == dopo.come_dizionario()
    assert len(prima.consegne) == 2


def test_pec_condivisa_non_attribuisce_un_cf_arbitrario(spedizione):
    testo = TESTO_RELATA.replace("I seguenti atti:", f"3) - ALTRO ENTE C.F: 00000000018 mediante inoltro all'indirizzo pec: {B};\nI seguenti atti:")
    [prova] = _prova(spedizione, lettore=_lettore(testo))
    assert not prova.provata
    stati = {v["pec"]: v for v in prova.esiti_destinatari}
    assert stati[A]["prova_completa"]
    assert stati[B]["stato"] == "discordante" and not stati[B]["prova_completa"]
    assert stati[B]["codice_fiscale"] == "" and not stati[B]["identita_univoca"]


def test_message_id_con_case_distinto_sono_tentativi_indipendenti(spedizione):
    maiuscolo = "<Invio-1@studio.test>"
    invio = messaggio_inviato([A, B], {"Sentenza.PDF": SENTENZA, "Relata di notifica.pdf": RELATA},
                              message_id=maiuscolo)
    raw = [
        ("RAC-UP", ricevuta(spedizione.p, "accettazione",
            daticert("accettazione", destinatari=[A, B], msgid=maiuscolo), msgid=maiuscolo)),
        ("RDA-UP", ricevuta(spedizione.p, "avvenuta-consegna",
            daticert("avvenuta-consegna", destinatari=[A, B], msgid=maiuscolo, consegna=A, ora="10:17:24"),
            originale=invio, msgid=maiuscolo)),
    ]
    esiti = [verifica_ricevuta_gestore(contenuto, riferimento=rif, casella_studio=STUDIO,
              fiducia=spedizione.p.fiducia, revoche=spedizione.p.revoche()) for rif, contenuto in raw]
    prove = _prova(spedizione, invii=[Invio("INV", spedizione.invio), Invio("INV-UP", invio)],
                    esiti=[*spedizione.esiti, *esiti])
    assert len(prove) == 2
    assert {p.msgid: p.provata for p in prove} == {MSGID.strip("<>"): True, maiuscolo.strip("<>"): False}
    incompleta = next(p for p in prove if p.msgid == maiuscolo.strip("<>"))
    assert [c["destinatario"] for c in incompleta.consegne if c["prova_completa"]] == [A]
