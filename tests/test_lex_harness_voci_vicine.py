"""Dal modello di decisione alla risposta: subito, «se ho capito bene…», oppure «intende questo o quello?» (26/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import decisione, giudice, rispondi, vicini, voci_vicine
from lex.harness.decisione import Decisione
from lex.harness.fattispecie.materia_base import NOMI
from lex.harness.significato import strumento_indicato

ROBA = "La signora del terzo piano ha riempito tutto di roba, mi spetta qualcosa?"


@pytest.fixture(autouse=True)
def _pulito():
    vicini.azzera()
    decisione._ultime.clear()
    giudice.registra(None)
    yield
    decisione._ultime.clear()


def _decide(monkeypatch, *quote, fuori=0.0):
    """Il modello di decisione risponde con queste percentuali."""
    esito = Decisione(quote[0][0], quote[0][1], tuple(quote[1:]), fuori, False) if quote else None
    monkeypatch.setattr(decisione, "decidi", lambda domanda: esito)


def test_nel_dubbio_propone_senza_rispondere(monkeypatch):
    _decide(monkeypatch, ("vw_pianerottolo", 0.30), ("vz_infiltrazioni_parti_comuni", 0.12), ("vb_mora_creditore", 0.01))
    r = rispondi(ROBA)
    assert r is not None and r.regola == "chiarimento_strumento"
    assert NOMI["vw_pianerottolo"] in r.registro["nomi_scelte"] and NOMI["vb_mora_creditore"] not in r.registro["nomi_scelte"]
    assert not r.norme_verificate


def test_la_scelta_apre_la_voce_proposta(monkeypatch):
    _decide(monkeypatch, ("vw_pianerottolo", 0.30))
    scelta = rispondi(ROBA).registro["scelte"][0]
    assert strumento_indicato(scelta) == "vw_pianerottolo"
    r = rispondi(scelta)
    assert r.regola == "vw_pianerottolo" and "cc:1102" in r.norme_verificate


def test_niente_proposte_se_la_domanda_parla_d_altro(monkeypatch):
    _decide(monkeypatch, ("_vita", 0.2), ("vb_mora_creditore", 0.3), fuori=0.2)
    assert voci_vicine.risposta("Che tempo fa domani?") is None


def test_niente_proposte_per_un_caso_con_date_e_importi(monkeypatch):
    _decide(monkeypatch, ("vw_pianerottolo", 0.95))
    assert voci_vicine.risposta("Il 10/11/2026 mi hanno notificato un atto, che faccio?") is None


def test_servizio_spento_tutto_come_prima(monkeypatch):
    def spento(*_a, **_k):
        raise OSError("servizio spento")

    monkeypatch.setattr(vicini, "embed", spento)
    assert voci_vicine.vicine("Posso mettere le piante sul pianerottolo?") == []


@pytest.mark.parametrize("regola", ["ist_ist-cc-patto-di-famiglia", "vz_asta", "lav_tfr"])
def test_ogni_regola_ha_un_nome_leggibile(regola):
    nome = voci_vicine.nome_della_regola(regola)
    assert nome and "_" not in nome and not nome.startswith("ist ")


# ------------------------------------------------------------------ instradamento: una questione raccontata a modo suo
@pytest.mark.parametrize("frase", [
    "La signora del terzo piano ha riempito tutto di roba",
    "Hanno aperto una discoteca sotto casa mia",
    "Il mio ex mi manda messaggi a tutte le ore della notte",
])
def test_una_questione_raccontata_va_alla_legge(monkeypatch, frase):
    _decide(monkeypatch, ("vw_pianerottolo", 0.4))
    assert voci_vicine.questione_di_legge(frase)


@pytest.mark.parametrize("frase", [
    "Quanto tempo ho libero oggi?", "Quando si deposita il ricorso di questa pratica?", "Mi trovi la pratica del divorzio?",
    "Come sta andando la causa di separazione?", "Mi leggi il contratto di affitto?", "Segnami una scadenza per domani mattina",
    "Prepara una lettera per l'inquilino che non paga", "Da dove partiamo?", "Sì, Avvocato, mi dica.", "Vuole che gliela apra?",
    "Domani devo andare al lavaggio, vado a piedi o in macchina?", "Mi leggi la PEC del tribunale?",
])
def test_lavoro_dello_studio_e_battute_restano_al_colloquio(monkeypatch, frase):
    """La percentuale da sola non basta: «Quanto tempo ho libero oggi?» somiglia ai termini del decreto ingiuntivo."""
    _decide(monkeypatch, ("ese_opposizione_decreto", 0.9))
    assert not voci_vicine.questione_di_legge(frase)


@pytest.mark.parametrize("certezza, fuori", [(0.03, 0.0), (0.5, 0.4)])
def test_senza_certezza_o_fuori_dal_diritto_non_va_alla_legge(monkeypatch, certezza, fuori):
    _decide(monkeypatch, ("vb_mora_creditore", certezza), fuori=fuori)
    assert not voci_vicine.questione_di_legge("La signora del terzo piano ha riempito tutto di roba")


@pytest.mark.parametrize("frase, legge", [
    ("Sono stato fermato dalla polizia e vogliono mandarmi in carcere domani.", True),
    ("Il dirigente non risponde alle mie email riguardo alla classe di mia figlia", True),
    ("Che cosa rischia il cliente se domani non si presenta?", False),           # chiede un dato: decide il colloquio
    ("Mi hanno rinviato la causa RG 12/2026 a domani mattina", False),
])
def test_se_il_modello_e_certo_un_giorno_o_una_email_non_portano_allo_studio(monkeypatch, frase, legge):
    _decide(monkeypatch, ("vw_arresto", 0.6))
    assert voci_vicine.questione_di_legge(frase) is legge
    _decide(monkeypatch, ("vw_arresto", 0.35), ("_studio", 0.3), fuori=0.3)
    assert not voci_vicine.certo_di_diritto(frase)


def test_nei_casi_dubbi_decide_il_giudice(monkeypatch):
    """«Mi si è rotto il tacco della scarpa»: vita di tutti i giorni o danno? Lo dice la seconda lettura, se c'è."""
    frase = "La signora del terzo piano ha riempito tutto di roba"
    _decide(monkeypatch, ("vw_pianerottolo", 0.3), fuori=0.15)
    assert not voci_vicine.questione_di_legge(frase)
    monkeypatch.setattr(giudice, "problema_da_avvocato", lambda domanda: True)
    assert voci_vicine.questione_di_legge(frase)


# ------------------------------------------------------------------ certezza sufficiente: risposta pronta
SECCHIO = "Mi hanno messo le ganasce alla macchina per una cartella"


def test_certezza_alta_risponde_e_basta(monkeypatch):
    _decide(monkeypatch, ("trib_fermo_auto", 0.93), ("vu_silenzio", 0.01))
    r = voci_vicine.pronta(SECCHIO)
    assert r.regola == "trib_fermo_auto" and "dpr602:86" in r.norme_verificate and not r.affermazioni_tolte
    assert "Ho preparato la risposta per" not in r.testo and "scelta" not in r.registro
    assert r.registro["riconoscimento"] == {"fonte": "modello di decisione", "certezza": 0.93}


def test_certezza_buona_risponde_dicendo_che_cosa_ha_capito(monkeypatch):
    _decide(monkeypatch, ("trib_fermo_auto", 0.55), ("vu_silenzio", 0.01))
    r = voci_vicine.pronta(SECCHIO)
    assert r.regola == "trib_fermo_auto" and "dpr602:86" in r.norme_verificate
    assert r.testo.startswith("**Ho preparato la risposta per: fermo amministrativo dell'auto**")
    assert "Se intendevi altro" in r.testo and "Se invece il caso è" not in r.testo
    assert r.registro["scelta"] == "proposta" and r.registro["alternative"] == [] and r.affidabilita <= 0.7


def test_le_altre_voci_somiglianti_restano_a_un_clic(monkeypatch):
    _decide(monkeypatch, ("trib_fermo_auto", 0.60), ("cds_multa_contestare", 0.20), ("vu_silenzio", 0.01))
    r = voci_vicine.pronta(SECCHIO)
    assert [x["regola"] for x in r.registro["alternative"]] == ["cds_multa_contestare"]
    assert "Se invece il caso è «come si contesta una multa»" in r.testo


@pytest.mark.parametrize("trovate", [
    (("vq_ganasce_ingiuste", 0.31), ("cds_multa_contestare", 0.28)),   # due voci quasi pari: si chiede
    (("cds_multa_contestare", 0.25),),                              # certezza bassa: si chiede
    (),
])
def test_senza_certezza_non_risponde(monkeypatch, trovate):
    _decide(monkeypatch, *trovate)
    assert voci_vicine.pronta(SECCHIO) is None


def test_un_caso_con_date_non_si_risponde_per_percentuale(monkeypatch):
    _decide(monkeypatch, ("trib_fermo_auto", 0.93), ("vu_silenzio", 0.01))
    assert voci_vicine.pronta("Il 10/11/2026 mi hanno messo le ganasce alla macchina") is None


def test_a_voce_dice_che_cosa_ha_capito_e_poi_risponde(monkeypatch):
    from web.services.lex_voce_naturale import lex_parlato

    _decide(monkeypatch, ("trib_fermo_auto", 0.55), ("vu_silenzio", 0.01))
    detto = lex_parlato(voci_vicine.pronta(SECCHIO).testo, domanda=SECCHIO, resto=[])
    assert detto.startswith("Se ho capito bene, parliamo di fermo amministrativo dell'auto. Prima di mettere il fermo")
    assert "clicca" not in detto and "verifica che sia il tuo caso" not in detto


def test_nella_chat_nessun_blocco_di_pulsanti_vuoto(monkeypatch):
    from lex.harness.http import payload_harness

    _decide(monkeypatch, ("trib_fermo_auto", 0.55), ("vu_silenzio", 0.01))
    payload = payload_harness("La macchina ha le ganasce, che posso fare?", risposta_certa=lambda _d: "")
    if payload["lex_harness"].get("scelta") == "proposta":
        blocchi = (payload.get("lex_unified_chat") or {}).get("renderer_blocks") or []
        assert all(b["items"] for b in blocchi)
        assert "0 alternativa" not in payload["confidence_reason"]


def test_un_racconto_con_parole_di_casa_non_e_vita_quotidiana_se_il_modello_e_certo(monkeypatch):
    """«Uno fa la pizza e il fumo entra in camera mia» si chiudeva con «di questo non posso occuparmi» (27/12/2026)."""
    from lex.ambito_domande import estranea_allo_studio

    frase = "Uno fa la pizza sotto casa e il fumo entra in camera mia"
    _decide(monkeypatch, ("wa_fumi_odori", 0.9))
    assert not estranea_allo_studio(frase)
    _decide(monkeypatch, ("_vita", 0.9), fuori=0.9)
    assert estranea_allo_studio("Stasera faccio la pizza a casa")


def test_l_istituto_con_uno_strumento_gemello_apre_lo_strumento():
    aperta = voci_vicine._scelta("Non voglio l'eredità di mio zio", "ist_ist-rinuncia-eredita")
    assert aperta["regola"] == "suc_rinuncia_eredita"


@pytest.mark.parametrize("nome, inizio", [
    ("fermo amministrativo dell'auto", "Se ho capito bene, parliamo di fermo amministrativo dell'auto. "),
    ("è arrivato un precetto", "Se ho capito bene, la questione è questa: è arrivato un precetto. "),
    ("come si scrive l'appello per non farlo respingere subito", "Se ho capito bene, la questione è questa: come si scrive"),
])
def test_quello_che_lex_ha_capito_si_dice_in_buon_italiano(nome, inizio):
    from web.services.lex_voce_naturale import _ipotesi_detta

    assert _ipotesi_detta(f"**Ho preparato la risposta per: {nome}**\n- testo").startswith(inizio)
