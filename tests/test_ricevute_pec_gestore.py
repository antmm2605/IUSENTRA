"""Verifica crittografica delle ricevute PEC del gestore, con ricevute vere firmate da una CA di prova."""

from datetime import datetime, timezone

import pytest
from cryptography import x509

from tests.pec_ricevute_ca_di_prova import STUDIO, daticert, messaggio_inviato, pki, pki_rinnovata, ricevuta
from pct.ricevute_pec_gestore import esito_da_dizionario, verifica_ricevuta_gestore

DEST = ["controparte@pec.test", "avvocatura@pec.test"]
MSGID = "<invio-1@studio.test>"


@pytest.fixture(scope="module")
def p():
    return pki()


def _verifica(p, raw, revoche=None):
    return verifica_ricevuta_gestore(raw, riferimento="R1", casella_studio=STUDIO, fiducia=p.fiducia,
                                     revoche=revoche or p.revoche())


def _consegna(p, **altro):
    inv = messaggio_inviato(DEST, {"Sentenza.PDF": b"%PDF sentenza"})
    return ricevuta(p, "avvenuta-consegna", daticert("avvenuta-consegna", destinatari=DEST, msgid=MSGID,
                                                     consegna=DEST[0], ora="10:17:20", **altro), originale=inv)


def test_firma_valida_del_gestore_con_daticert_di_primo_livello(p):
    accettazione = _verifica(p, ricevuta(p, "accettazione", daticert("accettazione", destinatari=DEST, msgid=MSGID)))
    assert accettazione.verificata and accettazione.ricevuta.tipo == "accettazione"
    assert accettazione.ricevuta.message_id == "invio-1@studio.test"
    assert accettazione.firmatario["emittente"].endswith("CA dei gestori PEC di prova,C=IT") or "CA dei gestori" in accettazione.firmatario["emittente"]
    assert accettazione.revoche["firmatario"]["esito"] == "non revocato"
    consegna = _verifica(p, _consegna(p))
    assert consegna.verificata and consegna.ricevuta.consegna == DEST[0] and len(consegna.ricevuta.impronte) == 1
    assert consegna.ricevuta.data == datetime(2026, 4, 20, 8, 17, 20, tzinfo=timezone.utc)
    # L'esito salvato si ricostruisce identico: una ricevuta invariata non si riverifica.
    assert esito_da_dizionario(consegna.come_dizionario()).ricevuta == consegna.ricevuta


def test_firma_alterata_non_e_prova(p):
    raw = _consegna(p).replace(b"Ricevuta del gestore di prova.", b"Ricevuta del gestore di prova!")
    esito = _verifica(p, raw)
    assert not esito.verificata and esito.codice == "firma_non_valida"
    assert esito.motivo.startswith("Firma del gestore non verificabile")


def test_daticert_annidato_non_vale(p):
    raw = ricevuta(p, "accettazione", daticert("accettazione", destinatari=DEST, msgid=MSGID), annidato=True)
    esito = _verifica(p, raw)
    assert esito.codice == "daticert_assente" and not esito.verificata


def test_mittente_diverso_dalla_casella_dello_studio(p):
    raw = ricevuta(p, "accettazione", daticert("accettazione", destinatari=DEST, msgid=MSGID, mittente="altro@pec.test"))
    esito = _verifica(p, raw)
    assert esito.codice == "mittente_diverso" and esito.ricevuta is None


def test_firmatario_non_emesso_dalla_ca_dei_gestori(p):
    raw = ricevuta(p, "accettazione", daticert("accettazione", destinatari=DEST, msgid=MSGID), firmatario="estraneo")
    assert _verifica(p, raw).codice == "gestore_non_riconosciuto"


def test_revoche_controllate(p):
    raw = ricevuta(p, "accettazione", daticert("accettazione", destinatari=DEST, msgid=MSGID))
    prima = datetime(2026, 1, 1, tzinfo=timezone.utc)
    dopo = datetime(2026, 6, 1, tzinfo=timezone.utc)
    seriale = p.gestore.serial_number
    assert _verifica(p, raw, p.revoche(((seriale, prima, x509.ReasonFlags.superseded),))).codice == "certificato_revocato"
    assert _verifica(p, raw, p.revoche(((seriale, dopo, x509.ReasonFlags.key_compromise),))).codice == "certificato_revocato"
    # Sostituzione del certificato dopo la ricevuta: la firma anteriore resta valida.
    assert _verifica(p, raw, p.revoche(((seriale, dopo, x509.ReasonFlags.superseded),))).verificata
    senza = _verifica(p, raw, lambda _f: [p.crl("radice")])
    assert senza.codice == "revoche_non_verificabili" and senza.ripetibile


def test_consegna_breve_e_file_qualunque(p):
    breve = ricevuta(p, "avvenuta-consegna", daticert("avvenuta-consegna", destinatari=DEST, msgid=MSGID, consegna=DEST[0]))
    assert _verifica(p, breve).codice == "consegna_non_completa"
    assert _verifica(p, messaggio_inviato(DEST, {"a.pdf": b"x"})).codice == "non_ricevuta"
    assert verifica_ricevuta_gestore(_consegna(p), riferimento="R", casella_studio="", fiducia=p.fiducia,
                                     revoche=p.revoche()).codice == "casella_non_configurata"


def test_ca_dei_gestori_rinnovata_con_la_stessa_chiave():
    p, vecchia = pki_rinnovata()
    xml = daticert("accettazione", destinatari=DEST, msgid=MSGID)
    # Senza la versione della CA in vigore alla data della ricevuta la catena non regge.
    assert _verifica(p, ricevuta(p, "accettazione", xml)).codice == "catena_non_valida"
    esito = _verifica(p, ricevuta(p, "accettazione", xml, inclusi=[vecchia]))
    assert esito.verificata and [c["seriale"] for c in esito.revoche["ca"]] == ["a"]
    # Versione precedente sostituita dopo la ricevuta: resta valida per le firme anteriori.
    dopo = datetime(2026, 6, 1, tzinfo=timezone.utc)
    revocata = lambda _f: [p.crl("ca"), p.crl("radice", ((10, dopo, x509.ReasonFlags.superseded),))]  # noqa: E731
    assert _verifica(p, ricevuta(p, "accettazione", xml, inclusi=[vecchia]), revocata).verificata
    compromessa = lambda _f: [p.crl("ca"), p.crl("radice", ((10, dopo, x509.ReasonFlags.key_compromise),))]  # noqa: E731
    assert _verifica(p, ricevuta(p, "accettazione", xml, inclusi=[vecchia]), compromessa).codice == "certificato_revocato"
    # Una CA con lo stesso nome ma altra chiave non è la CA dei gestori.
    from cryptography.hazmat.primitives.asymmetric import ec
    from tests.pec_ricevute_ca_di_prova import _certificato
    falsa = _certificato("CA dei gestori PEC di prova", ec.generate_private_key(ec.SECP256R1()), p.radice.subject,
                         p.chiave_radice, ca=True, seriale=30)
    assert _verifica(p, ricevuta(p, "accettazione", xml, inclusi=[falsa])).codice == "catena_non_valida"


def _avviso(p, *, tipo="errore-consegna", destinatario=None, msgid=MSGID, ora="10:17:25",
            mittente=STUDIO, firmatario="gestore"):
    xml = daticert(tipo, destinatari=DEST, msgid=msgid, ora=ora, mittente=mittente)
    xml = xml.replace(b'errore="nessuno"', b'errore="altro"')
    if tipo != "non-accettazione":
        indirizzo = DEST[0] if destinatario is None else destinatario
        xml = xml.replace(b"</dati>", f"<consegna>{indirizzo}</consegna></dati>".encode())
    xml = xml.replace(b"</dati>", b"<errore-esteso>5.1.1 - Gestore di prova - indirizzo non valido</errore-esteso></dati>")
    return ricevuta(p, tipo, xml, firmatario=firmatario, msgid=msgid).replace(
        b"Subject: CONSEGNA:", b"Subject: AVVISO DI MANCATA CONSEGNA:")


@pytest.mark.parametrize("tipo", ["errore-consegna", "non-accettazione", "preavviso-errore-consegna"])
def test_avviso_negativo_verificato_non_diventa_consegna(p, tipo):
    esito = _verifica(p, _avviso(p, tipo=tipo))
    assert esito.verificata, esito.codice
    assert not esito.esito_positivo
    assert esito.ricevuta.tipo == tipo and esito.ricevuta.message_id == "invio-1@studio.test"
    assert esito.ricevuta.consegna == ("" if tipo == "non-accettazione" else DEST[0])
    assert esito.ricevuta.impronte == frozenset()
    assert esito_da_dizionario(esito.come_dizionario()).ricevuta == esito.ricevuta


@pytest.mark.parametrize("variante,codice", [
    ("firmatario_estraneo", "gestore_non_riconosciuto"),
    ("firma_alterata", "firma_non_valida"),
    ("mittente_diverso", "mittente_diverso"),
    ("destinatario_assente", "daticert_non_valido"),
    ("destinatario_estraneo", "daticert_non_valido"),
    ("revocato", "certificato_revocato"),
])
def test_negativi_richiedono_le_stesse_ancore_crittografiche(p, variante, codice):
    kwargs = {}
    if variante == "firmatario_estraneo":
        kwargs["firmatario"] = "estraneo"
    elif variante == "mittente_diverso":
        kwargs["mittente"] = "altro-studio@pec.test"
    elif variante == "destinatario_assente":
        kwargs["destinatario"] = ""
    elif variante == "destinatario_estraneo":
        kwargs["destinatario"] = "estraneo@pec.test"
    raw = _avviso(p, **kwargs)
    if variante == "firma_alterata":
        raw = raw.replace(b"Ricevuta del gestore di prova.", b"Ricevuta del gestore di prova!")
    revoche = p.revoche(((p.gestore.serial_number, datetime(2026, 1, 1, tzinfo=timezone.utc),
                         x509.ReasonFlags.key_compromise),)) if variante == "revocato" else None
    esito = _verifica(p, raw, revoche)
    assert not esito.verificata and esito.codice == codice
    assert esito.ricevuta is None


def test_identita_forte_deriva_dal_daticert_non_dagli_header_esterni(p):
    raw = _avviso(p).replace(b"X-Riferimento-Message-ID: <invio-1@studio.test>",
                            b"X-Riferimento-Message-ID: <header-estraneo@studio.test>")
    esito = _verifica(p, raw)
    assert esito.verificata
    assert esito.ricevuta.message_id == "invio-1@studio.test"
    assert esito.message_id_ricevuta and esito.message_id_ricevuta != MSGID
    assert esito_da_dizionario(esito.come_dizionario()).message_id_ricevuta == esito.message_id_ricevuta
