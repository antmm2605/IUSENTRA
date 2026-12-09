"""Collaudo 10/11/2026 (G-3, G-5, G-8): la prova di notifica è dell'atto, l'obbligo è della causa.

Dati fittizi. Norme: art. 3-bis L. 53/1994; artt. 324, 325, 326, 415, 434 c.p.c.; art. 3 L. 742/1969;
art. 14 D.L. 669/1996.
"""

from __future__ import annotations

from datetime import date

import pytest

from pct.atto_della_causa import provvedimento_della_causa, ruoli_in_intestazione
from pct.decreto_fissazione_lavoro import ETICHETTA, e_decreto_fissazione_lavoro, udienza_fissata
from pct.notifica_atto_l53 import e_notificazione_l53, notifiche_pec, prove_per_atto
from pct.obblighi_notifica import STATO_DA_NOTIFICARE, STATO_NOTIFICATO, DocumentoCatalogato, Parte, obblighi_del_fascicolo
from pct.sentenza_notificata import condanna_al_pagamento, termini_dalla_notifica

MESSAGGIO_SENTENZA = """Oggetto: Notificazione ai sensi della legge n. 53/1994 e succ. mod. [AB1] [Notifica_ID:Zeta1234]
Mittente: "Avv. Mario Rossi" <rossi@pec.it>
Message-ID: <sentenza-20260420@studio.invalid>
To: ente@pec.invalid
Data: 20/04/2026 10:16 (Europe/Rome)

Corpo email:
RELATA DI NOTIFICA EX ART. 3-BIS L. 53/1994
HO NOTIFICATO A
1) - MINISTERO DELL'ISTRUZIONE E DEL MERITO  C.F: 80185250588 in persona del Ministro mediante inoltro all'indirizzo PEC ente@pec.invalid
I seguenti atti:
A) - Sentenza (File: Sentenza.PDF)
Natura del documento: Copia estratta dal fascicolo informatico
B) - Relata di notifica.
DICHIARO
"""
CONSEGNA_SENTENZA = """Oggetto: CONSEGNA: Notificazione ai sensi della legge n. 53/1994 e succ. mod. [AB1] [Notifica_ID:Zeta1234]
Message-ID: <ricevuta-20260420@gestore.invalid>
X-Riferimento-Message-ID: <sentenza-20260420@studio.invalid>
To: rossi@pec.it
Data: 20/04/2026 10:17
Ricevuta di avvenuta consegna Il giorno 20/04/2026 alle ore 10:17:24 il messaggio è stato consegnato.
ed indirizzato a "ente@pec.invalid"
"""
CONSEGNA_DIFFIDA = """Oggetto: CONSEGNA: Richiesta pagamento annualità carta del docente
Data: Tue, 17 Mar 2026 10:05:10 +0100
Ricevuta di avvenuta consegna Il giorno 17/03/2026 il messaggio è stato consegnato.
"""
DECRETO = """TRIBUNALE ORDINARIO di VICENZA DECRETO FISSAZIONE Il Giudice del Lavoro, letto il ricorso che precede,
visto l'art. 415, commi 2 e 3, c.p.c. FISSA la comparizione delle parti per l'udienza del 09/02/2027;
ORDINA che il ricorso con il pedissequo decreto sia notificato a cura dell'istante. Vicenza, 09/10/2026"""


def _spedizioni():
    testi = {"M1": MESSAGGIO_SENTENZA, "R1": CONSEGNA_SENTENZA, "D1": CONSEGNA_DIFFIDA}
    return notifiche_pec(testi, {"M1": "Notificazione...", "R1": "CONSEGNA", "D1": "CONSEGNA diffida"})


def test_ricevuta_di_una_diffida_non_e_notifica():
    assert not e_notificazione_l53(CONSEGNA_DIFFIDA)
    assert e_notificazione_l53(CONSEGNA_SENTENZA)
    spedizioni = _spedizioni()
    assert [s.spedizione for s in spedizioni] == ["Zeta1234"]
    assert spedizioni[0].perfezionata and spedizioni[0].data == "2026-04-20"


def test_la_prova_e_dell_atto_elencato_nella_relata_non_del_ricorso():
    documenti = {"S1": "Sentenza.PDF", "S2": "Sentenza (originale notificato).pdf", "RIC": "Ricorso.PDF"}
    prove = prove_per_atto(_spedizioni(), documenti)
    assert {p["atto_documento_id"] for p in prove} == {"S1", "S2"}
    assert all(p["verificata"] and p["data"] == "2026-04-20" for p in prove)
    assert prove[0]["destinatari"] == ["MINISTERO DELL'ISTRUZIONE E DEL MERITO"]


def test_la_notifica_non_precede_l_atto():
    prove = prove_per_atto(_spedizioni(), {"S1": "Sentenza.PDF"}, {"S1": "2026-05-01"})
    assert prove == []


def test_sentenza_notificata_termine_breve_giudicato_e_120_giorni_contro_la_pa():
    sentenza = DocumentoCatalogato(id="S1", nome="Sentenza.PDF", etichetta="Sentenza", nostro=True)
    parti = [Parte(nome="MINISTERO DELL’ISTRUZIONE E DEL MERITO", ruolo="controparte", documenti=("S1",))]
    prove = prove_per_atto(_spedizioni(), {"S1": "Sentenza.PDF"})
    contesto = {"prove_notifica": prove, "rito_lavoro": True, "condanne_al_pagamento": {"S1": True}}
    obbligo = obblighi_del_fascicolo([sentenza], parti, ufficio="Tribunale di Reggio Calabria", contesto=contesto,
                                     oggi=date(2026, 11, 10))[0]
    assert obbligo.stato == STATO_NOTIFICATO  # l'apostrofo tipografico non impedisce il riscontro dei destinatari
    # La correlazione testuale dimostra il collegamento ma non qualifica da sola
    # la decorrenza legale: il trasporto resta distinto dalla scelta professionale.
    assert obbligo.calcoli == []
    from tests.test_decorrenze_notifica41 import fonte
    from pct.decorrenze_notifica import decorrenze_da_prove
    fact, shipment = fonte(day="2026-04-20", pec="ente@pec.invalid",
                           msgid="sentenza-20260420@studio.invalid")
    fact.prove[0]["atto_documento_id"] = "S1"
    shipment["atti"][0]["documento_id"] = "S1"
    from pct.registro_notifiche_storiche import impronta_fonti
    dependencies = {("S1" if key == "ATTO" else key): value for key, value in shipment["fonti"].items()}
    fingerprint = impronta_fonti(dependencies, "studio@example.test")
    shipment.update(fonti=dependencies, impronta_fonti=fingerprint)
    fact.prove[0].update(fonti=dependencies, impronta_fonti=fingerprint)
    qualified, = decorrenze_da_prove([fact], [shipment], fascicolo_id="F1", tenant="studio")
    assert qualified.qualificata
    # DTO interno: la scelta è salvata dal professionista, non proviene dal body HTTP.
    contesto["prove_notifica"] = [{**p, "idonea_calcolo_termini": qualified.qualificata,
        "data_consegna": qualified.data, "data_consegna_univoca": True,
        "fonte_decorrenza": qualified.to_dict()} for p in prove]
    obbligo = obblighi_del_fascicolo([sentenza], parti, ufficio="Tribunale di Reggio Calabria", contesto=contesto,
                                     oggi=date(2026, 11, 10))[0]
    assert obbligo.stato == STATO_NOTIFICATO
    calcoli = {c["codice"]: c["deadline"] for c in obbligo.calcoli}
    assert calcoli == {"termine_breve_impugnazione": "2026-05-20", "passaggio_in_giudicato": "2026-05-21",
                       "esecuzione_pa_120_giorni": "2026-08-18"}
    assert "20/04/2026" in obbligo.motivo and "19/08/2026" in obbligo.motivo

    contesto["termini_sentenza_nei_riscontri"] = True
    obbligo = obblighi_del_fascicolo([sentenza], parti, ufficio="Tribunale di Reggio Calabria", contesto=contesto,
                                     oggi=date(2026, 11, 10))[0]
    assert obbligo.stato == STATO_NOTIFICATO
    assert obbligo.calcoli == []
    assert "20/04/2026" in obbligo.motivo and "Riscontri del fascicolo" in obbligo.motivo
    assert "19/08/2026" not in obbligo.motivo


def test_termine_breve_fuori_dal_lavoro_con_sospensione_feriale():
    calcoli = termini_dalla_notifica("2026-07-20", lavoro=False, contro_pa=False, condanna=True)
    assert calcoli[0]["deadline"] == "2026-09-21"  # 30 giorni + 31 di agosto, primo giorno non festivo
    assert [c["codice"] for c in calcoli] == ["termine_breve_impugnazione", "passaggio_in_giudicato"]


def test_condanna_al_pagamento_dal_dispositivo():
    assert condanna_al_pagamento("motivi... P.Q.M. condanna il Ministero al pagamento delle spese legali")
    assert not condanna_al_pagamento("P.Q.M. rigetta il ricorso e compensa le spese")


def test_decreto_di_fissazione_del_lavoro_crea_l_obbligo_ricorso_e_decreto():
    assert e_decreto_fissazione_lavoro(DECRETO) and udienza_fissata(DECRETO) == "2027-02-09"
    assert not e_decreto_fissazione_lavoro("Ricorso ex art. 414 c.p.c. ... voglia l'Ill.mo Giudice FISSARE l'udienza del 01/02/2027")
    decreto = DocumentoCatalogato(id="DEC", nome="4194926s.pdf", etichetta=ETICHETTA, data="2026-10-09", nostro=True,
                                  udienze=("2027-02-09",))
    parti = [Parte(nome="MINISTERO DELL'ISTRUZIONE E DEL MERITO", ruolo="controparte")]
    obbligo = obblighi_del_fascicolo([decreto], parti, ufficio="Tribunale di Vicenza",
                                     contesto={"decreti_collegati": {"DEC": "2026-10-09"}}, oggi=date(2026, 11, 10))[0]
    assert obbligo.regola.id == "lavoro_415" and obbligo.stato == STATO_DA_NOTIFICARE
    # Il termine ordinatorio di 10 giorni (19/10/2026) è decorso: resta quello a difesa, 30 giorni prima dell'udienza
    # (10/01/2027 è domenica: a ritroso si anticipa al venerdì).
    assert obbligo.scadenza == "2027-01-08" and not obbligo.dati_mancanti
    assert "19/10/2026" in obbligo.motivo


def test_sentenza_di_altro_procedimento_non_e_della_causa():
    assert ruoli_in_intestazione("n. XXX/2022 R.G. REPUBBLICA ITALIANA") == [("XXX", "2022")]
    assert provvedimento_della_causa(ruoli=[("XXX", "2022")], date_atto=[], numero_rg="1571", anno_rg="2026")[0] is False
    assert provvedimento_della_causa(ruoli=[("161", "2026")], date_atto=[], numero_rg="161", anno_rg="2026")[0] is True
    assert provvedimento_della_causa(ruoli=[], date_atto=["2023-04-20"], numero_rg="1571", anno_rg="2026")[0] is False
    assert provvedimento_della_causa(ruoli=[], date_atto=["2026-04-20"], numero_rg="1571", anno_rg="2026")[0] is None


def _invio_pec(message_id="tentativo-a@studio.invalid", *, destinatari=("ente-a@pec.invalid",),
               notifica_id="Sintetica1234", giorno="20/04/2026"):
    destinatari_relata = "\n".join(
        f"{index}) - Ente sintetico {index} mediante inoltro all'indirizzo PEC {pec}"
        for index, pec in enumerate(destinatari, 1)
    )
    return (
        f"Oggetto: Notificazione ai sensi della legge n. 53/1994 [Notifica_ID:{notifica_id}]\n"
        f"Message-ID: <{message_id}>\nTo: {', '.join(destinatari)}\nData: {giorno} 10:16\n\n"
        f"HO NOTIFICATO A\n{destinatari_relata}\nI seguenti atti:\n"
        "A) - Atto sintetico (File: Atto.PDF)\nDICHIARO\n"
    )


def _ricevuta_pec(message_id="tentativo-a@studio.invalid", *, pec="ente-a@pec.invalid",
                  tipo="CONSEGNA", ricevuta_id="", notifica_id="Sintetica1234",
                  giorno="20/04/2026", to="mittente@studio.invalid"):
    ricevuta_id = ricevuta_id or f"{tipo.replace(' ', '-').lower()}-{message_id.split('@')[0]}-{pec.split('@')[0]}@gestore.invalid"
    return (
        f"Oggetto: {tipo}: Notificazione ai sensi della legge n. 53/1994 [Notifica_ID:{notifica_id}]\n"
        f"Message-ID: <{ricevuta_id}>\nX-Riferimento-Message-ID: <{message_id}>\n"
        f"To: {to}\nData: {giorno} 10:17\n\n"
        f'Il giorno {giorno} alle ore 10:17 il messaggio\ned indirizzato a "{pec}"\n'
    )


@pytest.mark.parametrize("tipo", [
    "MANCATA CONSEGNA", "NON ACCETTAZIONE", "AVVISO DI MANCATA CONSEGNA",
    "ANOMALIA MESSAGGIO", "ERRORE CONSEGNA",
], ids=["mancata_consegna", "non_accettazione", "avviso_mancata_consegna", "anomalia", "errore_consegna"])
def test_ricevute_negative_non_diventano_esiti_positivi(tipo):
    spedizioni = notifiche_pec({"M": _invio_pec(), "R": _ricevuta_pec(tipo=tipo)})
    assert not any(s.perfezionata for s in spedizioni)
    assert all(not s.consegne and not s.accettazioni for s in spedizioni)
    prova = prove_per_atto(spedizioni, {"ATTO": "Atto.PDF"})[0]
    assert prova["verificata"] is False
    assert prova["esiti_negativi"][0]["pec"] == "ente-a@pec.invalid"
    assert prova["stato_prova"] == "esito_negativo"


def test_un_destinatario_consegnato_non_chiude_gli_altri():
    spedizioni = notifiche_pec({
        "M": _invio_pec(destinatari=("ENTE-A@PEC.INVALID", "ente-b@pec.invalid")),
        "RA": _ricevuta_pec(pec="ENTE-A@PEC.INVALID"),
    })
    assert not any(s.perfezionata for s in spedizioni)
    prova = prove_per_atto(spedizioni, {"ATTO": "Atto.PDF"})[0]
    assert prova["verificata"] is False
    assert prova["stato_prova"] == "consegna_parziale"
    assert {e["pec"]: e["stato"] for e in prova["esiti_destinatari"]} == {
        "ente-a@pec.invalid": "consegnato", "ente-b@pec.invalid": "ricevuta_mancante",
    }


def test_riferimento_al_message_id_originale_e_distinto_dall_id_della_ricevuta():
    tentativi = notifiche_pec({
        "MA": _invio_pec("a@studio.invalid"),
        "MB": _invio_pec("b@studio.invalid"),
        "RA": _ricevuta_pec("a@studio.invalid", ricevuta_id="esterna@gestore.invalid"),
    })
    per_id = {s.message_id: s for s in tentativi}
    assert set(per_id) == {"a@studio.invalid", "b@studio.invalid"}
    assert per_id["a@studio.invalid"].perfezionata
    assert not per_id["b@studio.invalid"].perfezionata
    assert per_id["a@studio.invalid"].consegne[0]["ricevuta_id"] == "esterna@gestore.invalid"
    assert len({s.tentativo_id for s in tentativi}) == 2
    assert {s.spedizione for s in tentativi} == {"Sintetica1234"}


def test_tentativi_stessi_atti_e_destinatari_non_ereditano_esiti_altrui():
    tentativi = notifiche_pec({
        "MA": _invio_pec("a@studio.invalid"),
        "NA": _ricevuta_pec("a@studio.invalid", tipo="MANCATA CONSEGNA"),
        "MB": _invio_pec("b@studio.invalid", giorno="21/04/2026"),
        "RB": _ricevuta_pec("b@studio.invalid", giorno="21/04/2026"),
    })
    prove = {p["message_id"]: p for p in prove_per_atto(tentativi, {"ATTO": "Atto.PDF"})}
    assert prove["a@studio.invalid"]["verificata"] is False
    assert prove["a@studio.invalid"]["stato_prova"] == "esito_negativo"
    assert prove["b@studio.invalid"]["verificata"] is True
    assert prove["b@studio.invalid"]["data_consegna"] == "2026-04-21"
    assert prove["b@studio.invalid"]["esiti_negativi"] == []


def test_negativa_concorrente_non_viene_cancellata_dalla_consegna():
    tentativo = notifiche_pec({
        "M": _invio_pec(), "R": _ricevuta_pec(),
        "N": _ricevuta_pec(tipo="MANCATA CONSEGNA"),
    })[0]
    assert not tentativo.perfezionata
    assert tentativo.esiti_destinatari[0]["stato"] == "discordante"
    assert tentativo.stato_prova == "da_verificare"
    assert "esiti_discordanti" in {m["codice"] for m in tentativo.motivi_ambiguita}


def test_copie_della_stessa_ricevuta_sono_idempotenti_e_ordine_non_influisce():
    from dataclasses import asdict

    testi = {"M": _invio_pec(), "R": _ricevuta_pec(), "R-copia": _ricevuta_pec()}
    prima = notifiche_pec(testi)[0]
    dopo = notifiche_pec(dict(reversed(list(testi.items()))))[0]
    assert prima.perfezionata
    assert len(prima.consegne) == 1
    assert set(prima.documenti) == {"M", "R", "R-copia"}
    assert asdict(prima) == asdict(dopo)


def test_un_identificativo_di_ricevuta_non_puo_provare_due_destinatari():
    tentativo = notifiche_pec({
        "M": _invio_pec(destinatari=("ente-a@pec.invalid", "ente-b@pec.invalid")),
        "RA": _ricevuta_pec(ricevuta_id="stessa@gestore.invalid"),
        "RB": _ricevuta_pec(pec="ente-b@pec.invalid", ricevuta_id="stessa@gestore.invalid"),
    })[0]
    assert not tentativo.perfezionata
    assert "ricevuta_id_discordante" in {m["codice"] for m in tentativo.motivi_ambiguita}


@pytest.mark.parametrize("problema", ["riferimento_assente", "riferimenti_discordanti"])
def test_header_ricevuta_non_sostituisce_riferimento_originale_mancante_o_ambiguo(problema):
    ricevuta = _ricevuta_pec()
    campo = "X-Riferimento-Message-ID: <tentativo-a@studio.invalid>\n"
    if problema == "riferimento_assente":
        ricevuta = ricevuta.replace(campo, "")
    else:
        ricevuta = ricevuta.replace(campo, campo + "X-Riferimento-Message-ID: <altro@studio.invalid>\n")
    tentativi = notifiche_pec({"M": _invio_pec(), "R": ricevuta})
    assert not any(s.perfezionata for s in tentativi)
    motivi = {m["codice"] for s in tentativi for m in s.motivi_ambiguita}
    assert ("message_id_originale_assente" if problema == "riferimento_assente" else
            "message_id_originale_ambiguo") in motivi


@pytest.mark.parametrize("destinatario", ["", "ente-estraneo@pec.invalid"])
def test_to_della_ricevuta_non_dimostra_la_consegna_al_destinatario(destinatario):
    tentativo = notifiche_pec({
        "M": _invio_pec(), "R": _ricevuta_pec(pec=destinatario, to="ente-a@pec.invalid"),
    })[0]
    assert not tentativo.perfezionata
    assert tentativo.esiti_destinatari[0]["stato"] == "ricevuta_mancante"
    assert tentativo.stato_prova == "da_verificare"


def test_negativa_non_correlabile_resta_da_verificare_senza_scegliere_un_tentativo():
    negativa = _ricevuta_pec(tipo="MANCATA CONSEGNA").replace(
        "X-Riferimento-Message-ID: <tentativo-a@studio.invalid>\n", "")
    tentativi = notifiche_pec({"M": _invio_pec(), "R": _ricevuta_pec(), "N": negativa})
    correlata = next(s for s in tentativi if s.message_id)
    assert not correlata.perfezionata
    assert "negativa_senza_tentativo" in {m["codice"] for m in correlata.motivi_ambiguita}


def test_accettazione_non_equivale_a_consegna_o_deposito_della_prova():
    tentativo = notifiche_pec({
        "M": _invio_pec(), "A": _ricevuta_pec(tipo="ACCETTAZIONE"),
    })[0]
    assert tentativo.accettazioni == ["A"]
    assert not tentativo.consegne and not tentativo.perfezionata
    assert tentativo.data == "2026-04-20" and tentativo.data_consegna == ""
    assert tentativo.stato_prova == "ricevute_mancanti"


def test_consegne_in_giorni_diversi_conservano_le_date_per_destinatario():
    tentativo = notifiche_pec({
        "M": _invio_pec(destinatari=("ente-a@pec.invalid", "ente-b@pec.invalid")),
        "RA": _ricevuta_pec(),
        "RB": _ricevuta_pec(pec="ente-b@pec.invalid", giorno="21/04/2026"),
    })[0]
    assert tentativo.perfezionata
    prova = prove_per_atto([tentativo], {"ATTO": "Atto.PDF"})[0]
    assert prova["data_consegna"] == "" and prova["data_consegna_univoca"] is False
    assert {e["pec"]: e["date"] for e in prova["esiti_destinatari"]} == {
        "ente-a@pec.invalid": ["2026-04-20"], "ente-b@pec.invalid": ["2026-04-21"],
    }
    assert prova["tipo_verifica"] == "correlazione_testuale"
    assert prova["verifica_crittografica"] is False


def test_testi_storici_senza_identita_restano_consultabili_ma_non_verificati():
    messaggio = _invio_pec().replace("Message-ID: <tentativo-a@studio.invalid>\n", "")
    ricevuta = _ricevuta_pec().replace("X-Riferimento-Message-ID: <tentativo-a@studio.invalid>\n", "")
    testi = {"M": messaggio, "R": ricevuta}
    tentativo = notifiche_pec(testi)[0]
    assert not tentativo.perfezionata
    assert tentativo.spedizione == "Sintetica1234"
    assert tentativo.atti == [{"titolo": "Atto sintetico", "file": "Atto.PDF"}]
    assert set(tentativo.documenti) == {"M", "R"}
    assert tentativo.stato_prova == "da_verificare"
    assert "message_id_originale_assente" in {m["codice"] for m in tentativo.motivi_ambiguita}
    assert testi == {"M": messaggio, "R": ricevuta}


def test_identificativo_notifica_discordante_non_viene_ignorato():
    tentativo = notifiche_pec({
        "M": _invio_pec(), "R": _ricevuta_pec(notifica_id="Diversa5678"),
    })[0]
    assert not tentativo.perfezionata
    assert "notifica_id_discordanti" in {m["codice"] for m in tentativo.motivi_ambiguita}


def test_due_invii_discordanti_con_stesso_message_id_restano_ambigui():
    tentativo = notifiche_pec({
        "M1": _invio_pec(), "M2": _invio_pec(giorno="21/04/2026"),
        "R": _ricevuta_pec(giorno="21/04/2026"),
    })[0]
    assert not tentativo.perfezionata
    assert "invii_discordanti" in {m["codice"] for m in tentativo.motivi_ambiguita}


def test_esito_negativo_senza_pec_non_assegna_un_fallimento_a_tutti():
    tentativo = notifiche_pec({
        "M": _invio_pec(destinatari=("ente-a@pec.invalid", "ente-b@pec.invalid")),
        "N": _ricevuta_pec(tipo="MANCATA CONSEGNA", pec=""),
    })[0]
    assert not tentativo.perfezionata
    assert {e["stato"] for e in tentativo.esiti_destinatari} == {"da_verificare"}
    assert tentativo.stato_prova == "da_verificare"


def test_oggetto_negativo_prevale_su_header_di_consegna_incoerente():
    ricevuta = _ricevuta_pec(tipo="MANCATA CONSEGNA").replace(
        "To: ", "X-Ricevuta: avvenuta-consegna\nTo: ", 1)
    tentativo = notifiche_pec({"M": _invio_pec(), "R": ricevuta})[0]
    assert not tentativo.perfezionata and not tentativo.consegne
    assert tentativo.esiti_negativi


def test_negativa_storica_senza_id_non_contamina_un_invio_successivo_documentato():
    negativa = _ricevuta_pec("vecchio@studio.invalid", tipo="MANCATA CONSEGNA").replace(
        "X-Riferimento-Message-ID: <vecchio@studio.invalid>\n", "")
    tentativi = notifiche_pec({
        "M": _invio_pec("nuovo@studio.invalid", giorno="21/04/2026"),
        "R": _ricevuta_pec("nuovo@studio.invalid", giorno="21/04/2026"), "N": negativa,
    })
    nuovo = next(s for s in tentativi if s.message_id == "nuovo@studio.invalid")
    assert nuovo.perfezionata and nuovo.data_consegna == "2026-04-21"
    assert nuovo.esiti_negativi == []
    storico = next(s for s in tentativi if not s.message_id)
    assert not storico.perfezionata and storico.esiti_negativi
