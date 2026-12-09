"""Contratto delle decorrenze: identità comune alle 20 materie, nessuna nuova formula normativa."""
from copy import deepcopy
from datetime import date
import hashlib

import pytest

from lex.normativa.materie import MATERIE
from pct.decorrenze_notifica import CAMPO, ORIGINE, decorrenze_da_prove, seleziona_notifica
from pct.registro_letture import Fatto
from pct.registro_notifiche_storiche import impronta_fonti
from pct.schede_compilazione import risolvi_scheda


def fonte(*, day="2026-12-01", pec="parte@example.test", msgid="Invio@example.test", fid="F1", decision=True):
    receipt_id = "RDAC-" + pec
    receipt_sha = hashlib.sha256((pec + day).encode()).hexdigest()
    dependencies = {"ATTO": "a" * 64, "INV": "b" * 64, "RAC": "c" * 64, receipt_id: receipt_sha}
    fingerprint = impronta_fonti(dependencies, "studio@example.test")
    proof = {
        "codice": "notifica_pec_prova_completa", "message_id": msgid,
        "atto_documento_id": "ATTO", "atto_sha256": "a" * 64,
        "destinatario_pec": pec, "destinatario_codice_fiscale": "SINTETICO01",
        "riferimento": receipt_id, "sha256_ricevuta": receipt_sha,
        "istante_osservato": day + "T10:30:00+01:00", "giorno_efficace": day,
        "fonti": dependencies, "impronta_fonti": fingerprint,
        "prova_completa": True, "verifica_crittografica": True,
    }
    fact = Fatto(categoria="data", campo=CAMPO, valore=day, valore_letto=proof["istante_osservato"],
                 origine=ORIGINE, verifica="verificata", fascicolo_id=fid, id="fatto:" + pec + ":" + msgid,
                 tipo="documento", oggetto_id=receipt_id, sha256=receipt_sha, prove=[proof])
    if decision:
        fact.prove.append({"codice": "decisione_avvocato", "esito": "verificata",
                           "dettaglio": "deciso da avvocato-sintetico"})
    shipment = {
        "tenant": "studio", "fascicolo_id": fid, "msgid": msgid, "corrente": True,
        "tipo_verifica": "ricevute_gestore", "verifica_crittografica": True,
        "revisione_sql": "e" * 64, "fonti": dependencies, "impronta_fonti": fingerprint,
        "atti": [{"documento_id": "ATTO", "sha256": "a" * 64}],
        "consegne": [{"destinatario": pec, "codice_fiscale": "SINTETICO01",
                      "riferimento": receipt_id, "sha256": receipt_sha,
                      "data": proof["istante_osservato"], "data_perfezionamento": day, "prova_completa": True}],
    }
    return fact, shipment


def eventi(facts, shipments, fid="F1"):
    return decorrenze_da_prove(facts, shipments, fascicolo_id=fid, tenant="studio")


def evento_qualificato(day="2026-12-01"):
    fact, shipment = fonte(day=day)
    return eventi([fact], [shipment])[0]


def scheda():
    return {"id": "SINTETICA", "titolo": "Proposta controllata", "campi": [{
        "campo": "termine", "etichetta": "Scadenza controllata", "obbligatorio": True,
        "fonte": {"tipo": "calcolo", "regola": "Parametro sintetico di dieci giorni.",
                  "termine": {"base": "notifica", "giorni": 10, "direzione": "avanti", "feriale": False}},
    }], "scrive_lex": [], "astensione": [], "base_normativa": []}


def contesto(*, eventi_notifica=(), formula="da_notifica:10", fid="F1"):
    from pct.ragionamento.eventi import Comunicazione
    from pct.ragionamento.modello import Atto, Fonte, Rito, TermineAssegnato
    from pct.ragionamento.regole.contesto import Contesto
    atto = Atto("ATTO", "provvedimento.pdf", "provvedimento", "Ordinanza",
                autore="giudice", data="2026-11-20")
    termine = TermineAssegnato("", "Depositare documenti", "parte_attiva", False,
                               Fonte("ATTO", atto.nome), formula=formula)
    return Contesto(fid, "", "", Rito("cognizione", "Civile", "fixture", sospensione_feriale=False),
                    "attiva", [atto], [], [termine], [], [], [],
                    [Comunicazione("2026-11-25", "COM", ["provvedimento.pdf"], "")],
                    date(2026, 11, 1), decorrenze_notifica=[
                        e.to_dict() if hasattr(e, "to_dict") else e for e in eventi_notifica])


@pytest.mark.parametrize("materia", MATERIE)
def test_identita_e_isolamento_comuni_in_ogni_materia(materia):
    fid = "fascicolo-" + materia
    fact, shipment = fonte(fid=fid)
    current = eventi([fact], [shipment], fid)
    selected = seleziona_notifica(current, fascicolo_id=fid, atto_documento_id="ATTO")
    assert selected.data == date(2026, 12, 1)
    assert selected.fonti[0]["fatto_id"] == fact.id
    other = {**shipment, "tenant": "altro-studio"}
    assert seleziona_notifica(eventi([fact], [other], fid)).data is None
    assert eventi([fact], [shipment], "fascicolo-estraneo") == []
    assert seleziona_notifica(current, atto_documento_id="altro-atto").data is None


@pytest.mark.parametrize("mutation", [
    "negative", "stale", "act", "receipt", "message_case", "recipient", "fiscal_code",
    "fingerprint", "legacy_dependencies", "decision_missing", "decision_ignored",
])
def test_prova_non_pertinente_negativa_o_non_qualificata_non_decora(mutation):
    fact, shipment = fonte()
    if mutation == "negative":
        shipment["consegne"][0]["prova_completa"] = False
    elif mutation == "stale":
        shipment["corrente"] = False
    elif mutation == "act":
        shipment["atti"][0]["documento_id"] = "altro-atto"
    elif mutation == "receipt":
        shipment["consegne"][0]["sha256"] = "f" * 64
    elif mutation == "message_case":
        shipment["msgid"] = shipment["msgid"].lower()
    elif mutation == "recipient":
        shipment["consegne"][0]["destinatario"] = "altra@example.test"
    elif mutation == "fiscal_code":
        shipment["consegne"][0]["codice_fiscale"] = "ALTRASINTETICA"
    elif mutation == "fingerprint":
        shipment["impronta_fonti"] = "f" * 64
    elif mutation == "legacy_dependencies":
        shipment["fonti"] = {}
    elif mutation == "decision_missing":
        fact.prove.pop()
    else:
        fact.verifica = "ignorata"
    outcome = seleziona_notifica(eventi([fact], [shipment]))
    assert outcome.data is None and outcome.motivi


def test_destinatari_e_tentativi_distinti_richiedono_scelta_esplicita():
    one, proof = fonte()
    two, another = fonte(day="2026-12-02", pec="altra@example.test")
    # Lo stesso invio contiene entrambe le consegne; nessuna data globale.
    proof["consegne"].extend(another["consegne"])
    dependencies = {**proof["fonti"], **another["fonti"]}
    fingerprint = impronta_fonti(dependencies, "studio@example.test")
    proof.update(fonti=dependencies, impronta_fonti=fingerprint)
    for item in (one, two):
        item.prove[0].update(fonti=dependencies, impronta_fonti=fingerprint)
    current = eventi([one, two], [proof])
    assert len(current) == 2 and all(e.qualificata for e in current)
    unknown = seleziona_notifica(current)
    assert unknown.data is None and "destinatario_da_selezionare" in unknown.motivi
    assert seleziona_notifica(current, destinatario_pec=" PARTE@EXAMPLE.TEST ").data == date(2026, 12, 1)
    assert seleziona_notifica(current, fatto_id=two.id).data == date(2026, 12, 2)
    next_fact, next_proof = fonte(msgid="invio@example.test")
    attempts = eventi([one, next_fact], [proof, next_proof])
    assert seleziona_notifica(attempts).data is None
    assert "tentativo_da_selezionare" in seleziona_notifica(attempts).motivi


def test_duplicati_idempotenti_non_generano_fonti_aggiuntive():
    fact, shipment = fonte()
    outcome = seleziona_notifica(eventi([fact, deepcopy(fact)], [shipment]))
    assert outcome.data == date(2026, 12, 1) and len(outcome.fonti) == 1


def test_soli_dati_osservati_o_flag_nel_body_non_calcolano_un_atto():
    fact, shipment = fonte(decision=False)
    unqualified = eventi([fact], [shipment])
    forged = {"decorrenze_notifica": [evento_qualificato().to_dict()],
              "decorrenza_notifica": {"qualificata": True, "data": "1999-01-01", "atto_documento_id": "ATTO"}}
    row = risolvi_scheda(scheda(), forged, fatti=[fact], decorrenze_notifica=unqualified)["campi"][0]
    assert "valore" not in row and row["verifica_avvocato"]
    assert row["basi_da_confermare"][0]["istante_osservato"]
    assert "qualificazione_professionale_mancante" in row["motivi_decorrenza"]


def test_proposta_usa_soltanto_data_qualificata_e_riporta_fonte():
    fact, shipment = fonte()
    row = risolvi_scheda(scheda(), {}, fatti=[fact], decorrenze_notifica=eventi([fact], [shipment]),
                        oggi=date(2026, 11, 1))["campi"][0]
    assert row["valore"] == "11/12/2026" and row["data_base"] == "2026-12-01"
    assert row["fonti_decorrenza"][0]["fatto_id"] == fact.id
    assert row["fonti_decorrenza"][0]["revisione_sql"] == shipment["revisione_sql"]


def test_regola_notifica_e_comunicazione_usano_fonti_diverse():
    from pct.ragionamento.regole.termini_assegnati import _scadenza
    event = evento_qualificato()
    for formula, expected in (("da_notifica:10", date(2026, 12, 11)),
                              ("da_comunicazione:10", date(2026, 12, 7))):
        ctx = contesto(eventi_notifica=[event], formula=formula)
        deadline, computed, doubts = _scadenza(ctx, ctx.termini[0], "deposito_ordinato")
        assert deadline == expected and not doubts
        assert computed["termine"].decorrenza == ("2026-12-01" if "notifica" in formula else "2026-11-25")
    ctx = contesto(formula="da_notifica:10")
    deadline, computed, doubts = _scadenza(ctx, ctx.termini[0], "deposito_ordinato")
    assert deadline is None and not computed and doubts[0].codice == "decorrenza_notifica_da_qualificare"


def test_motore_completo_consegna_fonte_qualificata_alla_proposta():
    from pct.ragionamento import FontiCausa, ragiona
    event = evento_qualificato()
    # Formula riconosciuta dal parser esistente, durata assegnata nel provvedimento sintetico.
    text = ("TRIBUNALE DI ROMA. Il Giudice assegna alla parte ricorrente il termine di dieci giorni "
            "dalla notifica per depositare documenti.")
    sources = FontiCausa(
        fascicolo={"id": "F1", "tipo": "CIVILE", "cliente": "Cliente sintetico"},
        documenti=[{"id": "ATTO", "nome": "provvedimento.pdf", "natura": "provvedimento",
                    "etichetta": "Ordinanza", "data_documento": "2026-11-20", "testo": text}],
        decorrenze_notifica=[event.to_dict()], oggi=date(2026, 11, 1))
    cause = ragiona(sources)
    candidates = [c for c in cause.conclusioni if c.termine and c.termine.evento_decorrenza.startswith("notifica")]
    assert len(candidates) == 1
    assert candidates[0].termine.scadenza == "2026-12-11"
    assert candidates[0].termine.fonti_decorrenza[0]["fatto_id"] == event.fatto_id
    assert "notifica" in cause.termini[0].conseguenza
