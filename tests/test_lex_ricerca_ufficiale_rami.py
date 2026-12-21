"""Ricerca sulle fonti ufficiali: i casi di confine della rete, del passo citato e della Corte costituzionale.

La rete resta finta: nessuna richiesta esce dal PC. Si verifica che Lex
- non legga indirizzi fuori dall'elenco ufficiale, né pagine rimandate altrove, troppo grandi o con errori del sito;
- rispetti la pausa fra due richieste allo stesso sito e il tempo massimo della ricerca;
- citi il dispositivo delle pronunce della Corte costituzionale e, per i documenti lunghi, un tratto continuo del testo;
- legga le pronunce della Consulta dai dati aperti ufficiali, riusando la copia già scaricata se il sito non risponde.
"""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from lex.ricerca_ufficiale import connettori_pronunce, rete as rete_mod
from lex.ricerca_ufficiale.documento import Documento, NonTrovato
from lex.ricerca_ufficiale.passo import _comma, _finestra, _taglia, letterale, scegli
from lex.ricerca_ufficiale.rete import ClienteCortese, FonteNonRaggiungibile, TempoScaduto, secondi_massimi
from lex.ricerca_ufficiale.richiesta import Richiesta
from tests.test_lex_ricerca_ufficiale import _Risposta, _Sessione

CONSULTA = "https://dati.cortecostituzionale.it"


class _Orologio:
    def __init__(self):
        self.ora, self.dormito = 0.0, []

    def adesso(self):
        return self.ora

    def dormi(self, secondi):
        self.dormito.append(secondi)
        self.ora += secondi


def _cliente(sessione, **altro):
    return ClienteCortese(sessione=sessione, pausa=altro.pop("pausa", 0), robots=altro.pop("robots", {}), **altro)


# --- rete ----------------------------------------------------------------------------------------------------------

def test_secondi_massimi_letti_dall_ambiente(monkeypatch):
    monkeypatch.setenv("LEX_RICERCA_UFFICIALE_SECONDI", "non-numero")
    assert secondi_massimi() == rete_mod.SECONDI_PREDEFINITI
    monkeypatch.setenv("LEX_RICERCA_UFFICIALE_SECONDI", "1")
    assert secondi_massimi() == 3.0


def test_sessione_predefinita_si_presenta_con_il_nome_del_client():
    sessione = rete_mod._sessione_predefinita()
    assert sessione.headers["User-Agent"] == rete_mod.NOME_CLIENT


def test_indirizzo_non_ufficiale_non_si_legge():
    sessione = _Sessione()
    with pytest.raises(FonteNonRaggiungibile, match="fuori dall'elenco"):
        _cliente(sessione).get("https://esempio.it/pagina")
    with pytest.raises(FonteNonRaggiungibile, match="fuori dall'elenco"):
        _cliente(sessione).get("http://www.inps.it/pagina")
    assert sessione.chiamate == []


def test_robots_illeggibile_o_con_errore_blocca_la_lettura():
    class Rotta(_Sessione):
        def get(self, url, **_):
            raise OSError("rete giù")

    cliente = _cliente(Rotta())
    with pytest.raises(FonteNonRaggiungibile, match="robots.txt"):
        cliente.get("https://www.inps.it/pagina")
    assert "www.inps.it" not in cliente._robots          # l'errore passeggero non si ricorda

    errore = _Sessione({"https://www.inps.it/robots.txt": _Risposta("https://www.inps.it/robots.txt", 503)})
    with pytest.raises(FonteNonRaggiungibile, match="robots.txt"):
        _cliente(errore).get("https://www.inps.it/pagina")


def test_robots_che_vieta_la_pagina_e_rispettato():
    sessione = _Sessione({"https://www.inps.it/robots.txt": _Risposta(
        "https://www.inps.it/robots.txt", testo="User-agent: *\nDisallow: /riservato\n")})
    with pytest.raises(FonteNonRaggiungibile, match="vieta la lettura automatica"):
        _cliente(sessione).get("https://www.inps.it/riservato/atto")


def _sito(pagine):
    base = {"https://www.inps.it/robots.txt": _Risposta("https://www.inps.it/robots.txt", 404)}
    base.update(pagine)
    return _Sessione(base)


def test_rimando_fuori_dai_siti_ufficiali_codice_di_errore_e_pagina_troppo_grande():
    rimando = _sito({"https://www.inps.it/a": _Risposta("https://altro.example.com/a")})
    with pytest.raises(FonteNonRaggiungibile, match="indirizzo non ufficiale"):
        _cliente(rimando).get("https://www.inps.it/a")

    errore = _sito({"https://www.inps.it/b": _Risposta("https://www.inps.it/b", 500)})
    with pytest.raises(FonteNonRaggiungibile, match="codice 500"):
        _cliente(errore).get("https://www.inps.it/b")

    grande = _sito({"https://www.inps.it/c": _Risposta("https://www.inps.it/c", contenuto=b"x" * 50)})
    with pytest.raises(FonteNonRaggiungibile, match="dimensione massima"):
        _cliente(grande).get("https://www.inps.it/c", limite=10)

    assenza = _sito({})
    assert _cliente(assenza).get("https://www.inps.it/assente").status_code == 404


def test_sito_che_non_risponde_e_detto_con_il_tipo_di_errore():
    class Muta(_Sessione):
        def get(self, url, **dati):
            if url.endswith("/robots.txt"):
                return _Risposta(url, 404)
            raise ConnectionError("rifiutata")

        def post(self, url, **dati):
            raise TimeoutError("lenta")

    cliente = _cliente(Muta())
    with pytest.raises(FonteNonRaggiungibile, match=r"non risponde \(ConnectionError\)"):
        cliente.get("https://www.inps.it/a")
    with pytest.raises(FonteNonRaggiungibile, match=r"non risponde \(TimeoutError\)"):
        cliente.post("https://www.inps.it/a", dati={"q": "1"})


def test_errore_della_sessione_gia_classificato_non_si_riavvolge():
    class Propria(_Sessione):
        def get(self, url, **dati):
            if url.endswith("/robots.txt"):
                return _Risposta(url, 404)
            raise FonteNonRaggiungibile("già detta")

        def post(self, url, **dati):
            raise FonteNonRaggiungibile("già detta")

    cliente = _cliente(Propria())
    with pytest.raises(FonteNonRaggiungibile, match="^già detta$"):
        cliente.get("https://www.inps.it/a")
    with pytest.raises(FonteNonRaggiungibile, match="^già detta$"):
        cliente.post("https://www.inps.it/a", dati={})


def test_pausa_fra_due_richieste_allo_stesso_sito_e_tempo_massimo():
    orologio = _Orologio()
    sessione = _sito({"https://www.inps.it/": _Risposta("https://www.inps.it/x")})
    cliente = ClienteCortese(sessione=sessione, pausa=2.0, robots={}, secondi=30, adesso=orologio.adesso,
                             dormi=orologio.dormi)
    cliente.get("https://www.inps.it/x")
    cliente.get("https://www.inps.it/y")
    assert orologio.dormito and orologio.dormito[-1] == pytest.approx(2.0)

    corto = ClienteCortese(sessione=sessione, pausa=10.0, robots={}, secondi=5, adesso=orologio.adesso,
                           dormi=orologio.dormi)
    with pytest.raises(TempoScaduto):          # la pausa dopo robots.txt supererebbe il tempo rimasto
        corto.get("https://www.inps.it/y")


# --- passo ---------------------------------------------------------------------------------------------------------

def _documento(testo, **altro):
    dati = {"fonte": "inps", "ente": "INPS", "titolo": "t", "tipo": "Circolare", "numero": "1", "anno": "2026",
            "data": "", "url": "https://www.inps.it/x", "url_testo": "https://www.inps.it/x", "testo": testo}
    dati.update(altro)
    return Documento(**dati)


def test_taglio_di_un_testo_lungo_alla_fine_di_una_frase_o_di_una_parola():
    frase = "Prima frase completa. " + "parola " * 40
    tratto, troncato = _taglia(frase, limite=60)
    assert troncato and tratto == "Prima frase completa." or tratto.endswith("parola")
    senza_punti = "parola " * 40
    tratto, troncato = _taglia(senza_punti, limite=50)
    assert troncato and tratto.endswith("parola") and len(tratto) <= 50


def test_comma_inesistente_o_con_etichetta_non_valida():
    articolo = "1. Primo comma.\n2. Secondo comma."
    assert _comma(articolo, "x") == ""
    assert _comma(articolo, "7") == ""
    assert _comma(articolo, "2") == "2. Secondo comma."


def test_finestra_senza_parole_utili_e_vuota():
    assert _finestra("Testo qualunque.", ("di", "il")) == ""
    assert _finestra("Uno.\nDue.", ("esonero", "contributivo")) == ""
    testo = "Premessa.\nL'esonero contributivo spetta alle madri.\nAltro."
    assert _finestra(testo, ("esonero", "contributivo")).startswith("L'esonero contributivo")


def test_pronuncia_della_consulta_cita_il_dispositivo():
    testo = ("Ritenuto in fatto: il giudice solleva la questione.\nPer questi motivi LA CORTE COSTITUZIONALE "
             "dichiara non fondata la questione.")
    passo = scegli(_documento(testo, fonte="consulta"))
    assert passo is not None and passo.che_cosa == "dispositivo"
    assert passo.testo.startswith("Per questi motivi") and letterale(passo.testo, testo)


def test_documento_senza_articoli_cita_il_capoverso_pertinente():
    testo = "Premessa generale.\nL'esonero contributivo spetta alle lavoratrici madri.\nAltre istruzioni."
    passo = scegli(_documento(testo), parole=("esonero", "contributivo", "lavoratrici"))
    assert passo is not None and passo.che_cosa == "passo pertinente"
    assert "esonero contributivo" in passo.testo and letterale(passo.testo, testo)


# --- Corte costituzionale (dati aperti) ------------------------------------------------------------------------------

def _zip_pronunce(righe):
    interno = io.BytesIO()
    with zipfile.ZipFile(interno, "w") as zip_interno:
        zip_interno.writestr("Cc_Opendata_Pronunce_2025.json",
                             json.dumps({"elenco_pronunce": righe}, ensure_ascii=False).encode("cp1252"))
    esterno = io.BytesIO()
    with zipfile.ZipFile(esterno, "w") as zip_esterno:
        zip_esterno.writestr("Cc_Opendata_Pronunce_2025_json.zip", interno.getvalue())
    return esterno.getvalue()


PRONUNCIA = {"numero_pronuncia": "1", "anno_pronuncia": "2025", "data_decisione": "26/11/2024",
             "epigrafe": "ha pronunciato la seguente SENTENZA", "testo": "Ritenuto in fatto: il Tribunale solleva la questione.",
             "ecli": "ECLI:IT:COST:2025:1", "tipologia_pronuncia": "S", "data_deposito": "03/01/2025",
             "dispositivo": "per questi motivi LA CORTE COSTITUZIONALE dichiara non fondate le questioni."}


def _richiesta(numero="1", anno="2025"):
    return Richiesta(fonte="consulta", tipo="Sentenza", numero=numero, anno=anno)


@pytest.fixture()
def cartella(tmp_path, monkeypatch):
    monkeypatch.setenv("LEX_RICERCA_UFFICIALE_DIR", str(tmp_path / "ricerca"))
    return tmp_path / "ricerca"


def _consulta(risposta):
    return _Sessione({f"{CONSULTA}/robots.txt": _Risposta(f"{CONSULTA}/robots.txt", 404),
                      f"{CONSULTA}/opendata/": risposta})


def test_cartella_predefinita_sotto_i_dati_dello_studio(monkeypatch, tmp_path):
    monkeypatch.delenv("LEX_RICERCA_UFFICIALE_DIR", raising=False)
    monkeypatch.setenv("PCT_DATA_ROOT", str(tmp_path))
    assert connettori_pronunce._cartella() == tmp_path / "fonti" / "ricerca_ufficiale"


def test_pronuncia_letta_dai_dati_aperti_e_poi_dalla_copia_se_il_sito_non_risponde(cartella):
    contenuto = _zip_pronunce([PRONUNCIA])

    def scarica(url):
        risposta = _Risposta(url, contenuto=contenuto, tipo="application/zip")
        risposta.headers["ETag"] = '"v1"'
        return risposta

    documento = connettori_pronunce.corte_costituzionale(_richiesta(), _cliente(_consulta(scarica)))
    assert documento.fonte == "consulta" and documento.ente == "Corte costituzionale"
    assert documento.numero == "1" and documento.anno == "2025" and documento.extra["ecli"] == "ECLI:IT:COST:2025:1"
    assert "dichiara non fondate le questioni" in documento.testo
    assert (cartella / "P_json2001_oggi.zip.etag").read_text(encoding="utf-8") == '"v1"'

    class Spenta(_Sessione):
        def get(self, url, **dati):
            if url.endswith("/robots.txt"):
                return _Risposta(url, 404)
            assert dati["headers"]["If-None-Match"] == '"v1"'
            raise ConnectionError("giù")

    copia = connettori_pronunce.corte_costituzionale(_richiesta(), _cliente(Spenta()))
    assert copia.testo == documento.testo

    non_modificato = _consulta(lambda url: _Risposta(url, 304))
    assert connettori_pronunce.corte_costituzionale(_richiesta(), _cliente(non_modificato)).testo == documento.testo

    with pytest.raises(NonTrovato, match="non c'è una pronuncia"):
        connettori_pronunce.corte_costituzionale(_richiesta(numero="999"), _cliente(non_modificato))


def test_senza_copia_il_sito_muto_o_non_modificato_si_dichiara(cartella):
    class Spenta(_Sessione):
        def get(self, url, **dati):
            if url.endswith("/robots.txt"):
                return _Risposta(url, 404)
            raise ConnectionError("giù")

    with pytest.raises(FonteNonRaggiungibile, match="non risponde"):
        connettori_pronunce.corte_costituzionale(_richiesta(), _cliente(Spenta()))
    with pytest.raises(FonteNonRaggiungibile, match="non sono stati scaricati"):
        connettori_pronunce.corte_costituzionale(_richiesta(), _cliente(_consulta(lambda url: _Risposta(url, 304))))


def test_anno_anteriore_alla_corte_non_si_cerca(cartella):
    with pytest.raises(NonTrovato, match="non ha pronunce di quell'anno"):
        connettori_pronunce.corte_costituzionale(_richiesta(anno="1950"), _cliente(_Sessione()))
