"""Difetti pericolosi del collaudo in chat del 06/12/2026: ogni prova rifà la domanda del collaudo, per la stessa strada
della chat (``payload_harness`` con i calcolatori), e controlla la risposta giusta con la norma vigente.

Le domande sono quelle della batteria (Q1, Q8, Q2, Q114, Q6, Q13, Q20, Q41, Q62, Q97, Q43, Q86, Q113, Q118, Q115); accanto
a ognuna ci sono le varianti della stessa famiglia di casi, scritte per queste prove.

Nota sul primo difetto. Il collaudo segnalava «termine a comparire in appello 90 giorni: l'art. 163-bis vigente dice 120».
Il testo vigente dice altro: l'art. 163-bis c.p.c. (120 giorni) riguarda il primo grado; per l'appello l'art. 342, secondo
comma, c.p.c. fissa «termini liberi non minori di novanta giorni». La risposta di Lex era giusta; la correzione è che ora
il termine è un'affermazione con la sua norma, verificata sul testo, e non più una riga libera.
"""
from __future__ import annotations

import ast
import re
from datetime import date
from pathlib import Path

import pytest

from lex.harness import rispondi
from lex.harness.http import payload_harness
from lex.harness.norme import ISTANTANEA, contiene
from lex.risposte_certe import risposta_certa

pytestmark = pytest.mark.skipif(not ISTANTANEA.is_file(), reason="istantanea delle norme non generata")
OGGI = date(2026, 12, 9)


def _certa(domanda: str) -> str:
    esito = risposta_certa(domanda)
    return esito.testo if esito else ""


def chat(domanda: str, attesa: str = "") -> tuple[str, str]:
    """(regola, testo) della risposta che la chat mostrerebbe. Con l'indice dei vicini attivo (modalità S) Lex può
    chiedere di scegliere lo strumento: allora la regola attesa deve essere fra le scelte proposte, e la prova prosegue
    con il clic su quella scelta (la domanda rimandata con lo strumento indicato), come farebbe l'avvocato."""
    payload = payload_harness(domanda, risposta_certa=_certa)
    assert payload is not None, domanda
    regola = payload["lex_harness"]["rule"]
    if regola == "chiarimento_strumento" and attesa:
        from lex.harness import vicini

        assert vicini.attivo(), "senza indice la regola deve decidere da sola: " + domanda
        scelte = payload["lex_harness"]["registro"]["scelte"]
        candidati = payload["lex_harness"]["registro"]["riconoscimento"]["candidati"]
        assert attesa in candidati, (attesa, candidati)
        payload = payload_harness(scelte[candidati.index(attesa)], risposta_certa=_certa)
        regola = payload["lex_harness"]["rule"]
    return regola, payload["answer"]


def _senza_errori(domanda: str, attesa: str = ""):
    r = rispondi(domanda, oggi=OGGI)
    if r is not None and r.regola == "chiarimento_strumento" and attesa:
        from lex.harness import vicini

        candidati = r.registro["riconoscimento"]["candidati"]
        assert vicini.attivo() and attesa in candidati, (attesa, candidati)
        r = rispondi(r.registro["scelte"][candidati.index(attesa)], oggi=OGGI)
    assert r is not None and not r.affermazioni_tolte and not r.citazioni_non_verificate, (r and r.affermazioni_tolte)
    return r


# ------------------------------------------------------------------------------------------- 1. termine a comparire
def test_q1_appello_civile_termine_lungo_e_termine_a_comparire_dell_art_342():
    regola, testo = chat("Sentenza del Tribunale di Bari pubblicata il 12/10/2026 e mai notificata. Entro quando devo "
                         "proporre appello?", "civ_appello")
    assert regola == "civ_appello" and "12/04/2027" in testo
    # Art. 342, secondo comma, c.p.c.: novanta giorni liberi in appello; i centoventi dell'art. 163-bis sono del primo grado.
    assert "termini liberi non minori di novanta giorni" in testo and "art. 342 c.p.c." in testo
    assert contiene("cpc:342", "termini liberi non minori di novanta giorni")
    assert contiene("cpc:163bis", "termini liberi non minori di centoventi giorni")
    assert "novanta giorni liberi." not in testo          # la riga libera, senza norma, non c'è più


def test_il_primo_grado_resta_a_centoventi_giorni():
    r = _senza_errori("Devo notificare un atto di citazione davanti al tribunale: quali termini a comparire rispetto?", "civ_citazione")
    assert r.regola == "civ_citazione" and "centoventi giorni liberi" in r.testo


# Ogni termine scritto a mano nei testi liberi delle fattispecie (rimedio, cose da fare, avvertenze, dati) è dichiarato
# qui con la norma vigente e le parole del testo che lo contengono: un termine nuovo senza norma fa fallire la prova.
_F = "lex/harness/fattispecie/"
TERMINI_A_MANO: dict[str, list[tuple[str, str]]] = {
    "ricorso al TAR nel rito speciale degli appalti, entro trenta giorni": [("cpa:120", "nel termine di trenta giorni")],
    "prove delle telefonate all'impresa entro sessanta giorni dalla scoperta": [("cc:1667", "entro sessanta giorni dalla scoperta")],
    "Difetto manifestato entro due anni dalla consegna; azione entro ventisei mesi": [("dlgs206:133", "entro due anni"), ("dlgs206:133", "ventisei mesi")],
    "il termine non può essere inferiore a quindici giorni": [("cc:1454", "non puo' essere inferiore a quindici giorni")],
    "attendere trenta giorni dalla ricezione": [("dl132:3", "entro trenta giorni dalla sua ricezione")],
    "(70 giorni a ritroso)": [("cpc:166", "almeno settanta giorni prima dell'udienza")],
    "decorrono i due anni e i ventisei mesi": [("dlgs206:133", "entro due anni"), ("dlgs206:133", "ventisei mesi")],
    "la prescrizione fino a un anno": [("dlgs206:133", "non inferiore ad un anno")],
    "oltre i due anni dalla consegna": [("dlgs206:133", "entro due anni")],
    "entro centoventi giorni, in alternativa al TAR": [("dpr1199:9", "nel termine di centoventi giorni")],
    "querela per diffamazione aggravata entro tre mesi": [("cp:124", "decorsi tre mesi dal giorno della notizia del fatto")],
    "i termini sono aumentati di quindici giorni": [("cpp:585", "aumentati di quindici giorni")],
    "annullamento adottato oltre sei mesi": [("l241:21nonies", "comunque non superiore a sei mesi")],
    "si intima di pagare entro dieci giorni": [("cpc:480", "entro un termine non minore di dieci giorni")],
    "attendere il nuovo termine di dieci giorni": [("cpc:480", "entro un termine non minore di dieci giorni")],
    "Verificare la prescrizione per ogni mensilità (cinque anni)": [("cc:2948", "Si prescrivono in cinque anni")],
    "annotare il termine di centottanta giorni": [("l604:6", "centottanta giorni")],
    "il termine di centottanta giorni per il ricorso": [("l604:6", "centottanta giorni")],
    "almeno dieci giorni prima dell'accesso": [("cpc:608", "almeno dieci giorni prima")],
    "termine di grazia fino a 90 giorni": [("l392:55", "non superiore a giorni novanta")],
    "termine di grazia fino a novanta giorni": [("l392:55", "non superiore a giorni novanta")],
    "c'è la decadenza di sei mesi": [("l431:13", "nel termine di sei mesi dalla riconsegna dell'immobile locato")],
    "a quaranta, venti e dieci giorni prima dell'udienza": [("cpc:171ter", "almeno quaranta giorni prima dell'udienza"),
                                                              ("cpc:171ter", "almeno venti giorni prima dell'udienza"),
                                                              ("cpc:171ter", "almeno dieci giorni prima dell'udienza")],
    "calcolare i 120 giorni liberi": [("cpc:163bis", "termini liberi non minori di centoventi giorni")],
    "domanda di rescissione entro un anno": [("cc:1449", "si prescrive in un anno dalla conclusione del contratto")],
    "azione di restituzione entro sei mesi dalla riconsegna": [("l431:13", "nel termine di sei mesi dalla riconsegna dell'immobile locato")],
    "nei tre mesi, se il reato la richiede": [("cp:124", "decorsi tre mesi dal giorno della notizia del fatto")],
    "Come si contano i giorni di un termine processuale": [("cpc:155", "Se il giorno di scadenza e' festivo")],
    "pagamento entro sessanta giorni, ricorso nei termini": [("dlgs285:202", "entro sessanta giorni dalla contestazione")],
    "(art. 617 c.p.c.) entro venti giorni": [("cpc:617", "venti giorni")],
    "contare trenta giorni indietro": [("ccii:201", "almeno trenta giorni prima dell'udienza")],
    "entro tre mesi dalla notizia del fatto": [("cp:124", "decorsi tre mesi dal giorno della notizia del fatto")],
    "ricorso al Prefetto entro sessanta giorni (in alternativa al giudice di pace entro trenta)": [
        ("dlgs285:203", "nel termine di giorni sessanta"), ("dlgs150:7", "entro trenta giorni dalla data di contestazione")],
    "ancora efficace (novanta giorni)": [("cpc:481", "nel termine di novanta giorni dalla sua notificazione")],
    "entro quindici giorni dalla consegna del verbale e chiedere la vendita entro quarantacinque giorni": [
        ("cpc:518", "entro quindici giorni dalla consegna"), ("cpc:497", "quarantacinque")],
    "iscrizione a ruolo entro quindici giorni dalla consegna": [("cpc:557", "entro quindici giorni dalla consegna dell'atto di pignoramento")],
    "certificato notarile entro quarantacinque giorni": [("cpc:497", "quarantacinque")],
    "iscrivere a ruolo entro trenta giorni dalla consegna": [("cpc:543", "entro trenta giorni dalla consegna")],
    "opposizione agli atti esecutivi entro venti giorni": [("cpc:617", "venti giorni")],
    "impugnazione scritta delle rinunce invalide entro sei mesi": [("cc:2113", "entro sei mesi dalla data di cessazione del rapporto")],
    "impugnazione scritta entro sei mesi dalla cessazione": [("cc:2113", "entro sei mesi dalla data di cessazione del rapporto")],
    "entro novanta giorni dalla comunicazione del provvedimento": [("l88:46", "novanta giorni dalla data di comunicazione del provvedimento")],
    "dopo 90 giorni senza risposta il ricorso si intende respinto": [("l88:46", "trascorsi inutilmente novanta giorni")],
    "(un anno o tre anni secondo la prestazione)": [("dpr639:47", "entro il termine di tre anni"), ("dpr639:47", "entro il termine di un anno")],
    "Calcolare la decadenza (un anno o tre anni)": [("dpr639:47", "entro il termine di tre anni"), ("dpr639:47", "entro il termine di un anno")],
    "dissenso entro 30 giorni e ricorso di merito entro i 30 giorni successivi": [
        ("cpc:445bis", "entro il termine perentorio di trenta giorni dalla comunicazione"),
        ("cpc:445bis", "entro il termine perentorio di trenta giorni dalla formulazione della dichiarazione di dissenso")],
    "reato (violenza alla persona: trenta giorni)": [("cpp:408", "trenta giorni")],
    "entro quindici giorni dalla notificazione del decreto": [("cpp:461", "Nel termine di quindici giorni dalla notificazione del decreto")],
    "attendere 120 giorni, poi precetto": [("dl669:14", "entro il termine di centoventi giorni dalla notificazione del titolo esecutivo")],
    "sono vicine ai cinque anni": [("cc:2948", "Si prescrivono in cinque anni")],
    "Decorsi 120 giorni senza pagamento": [("dl669:14", "entro il termine di centoventi giorni dalla notificazione del titolo esecutivo")],
    "recesso con preavviso di sei mesi": [("l431:3", "sei mesi")],
    "Annotare il termine di sessanta giorni per la notificazione del decreto": [("cpc:644", "sessanta giorni")],
    "almeno 70 giorni prima dell'udienza": [("cpc:166", "almeno settanta giorni prima dell'udienza")],
    "Prescrizione decennale della fattura scaduta da oltre dieci anni": [("cc:2946", "con il decorso di dieci anni")],
    "attendere centoventi giorni dalla notificazione del titolo": [("dl669:14", "entro il termine di centoventi giorni dalla notificazione del titolo esecutivo")],
    "entro trenta giorni dalla notificazione; non è un'opposizione a decreto ingiuntivo": [("dlgs150:6", "entro trenta giorni dalla notificazione del provvedimento")],
    "eseguire il sequestro entro trenta giorni dalla pronuncia e iniziare il giudizio di merito entro sessanta giorni": [
        ("cpc:675", "entro il termine di trenta giorni dalla pronuncia"), ("cpc:669octies", "non superiore a sessanta giorni")],
    "poi esecuzione entro trenta giorni e inizio del merito": [("cpc:675", "entro il termine di trenta giorni dalla pronuncia")],
    "ricorso al prefetto entro sessanta giorni (art. 203 cod. strada)": [("dlgs285:203", "nel termine di giorni sessanta")],
    "per non perdere il termine di sessanta giorni": [("cpc:669octies", "non superiore a sessanta giorni")],
    "i sessanta giorni per il merito non decorrono dall'esecuzione": [("cpc:669octies", "non superiore a sessanta giorni")],
    "oltre i novanta giorni dall'accertamento": [("dlgs285:201", "novanta giorni dall'accertamento")],
    "proposto entro trenta giorni dalla notificazione (art. 7 d.lgs. 150/2011)": [("dlgs150:7", "entro trenta giorni dalla data di contestazione")],
    "Il termine di prescrizione di ventisei mesi": [("dlgs206:133", "ventisei mesi")],
    "handicap: sei mesi) o previdenziale": [("dl269:42", "entro e non oltre sei mesi"), ("dpr639:47", "entro il termine di tre anni")],
    "almeno settanta giorni prima dell udienza di comparizione": [("cpc:166", "almeno settanta giorni prima dell'udienza")],
    "il termine per notificare la citazione è di venti giorni": [("cpc:617", "venti giorni")],
    # rito della famiglia, difese e Unione europea (schede nuove)
    "a venti, dieci e cinque giorni prima dell'udienza": [("cpc:473bis17", "Entro venti giorni prima della data dell'udienza"),
                                                           ("cpc:473bis17", "Entro dieci giorni prima della data dell'udienza"),
                                                           ("cpc:473bis17", "Entro cinque giorni prima della data dell'udienza")],
    "i termini sono venti, dieci e cinque giorni prima dell'udienza": [("cpc:473bis17", "Entro cinque giorni prima della data dell'udienza"),
                                                                        ("cpc:171ter", "almeno quaranta giorni prima dell'udienza")],
    "qui il termine è di dieci giorni e il giudice è la corte d'appello": [("cpc:473bis24", "entro il termine perentorio di dieci giorni"),
                                                                           ("cpc:669terdecies", "nel termine perentorio di quindici giorni")],
    "non valgono i quaranta giorni dell'art. 641": [("cpc:641", "nel termine di quaranta giorni"), ("reg1896:16", "30 giorni")],
    "può arrivare prima dei sessanta giorni": [("cpa:46", "Nel termine di sessanta giorni")],
    "redditi, patrimonio ed estratti conto degli ultimi tre anni": [("cpc:473bis12", "relativi agli ultimi tre anni")],
}
# Durate che non sono termini di legge: dati da raccogliere, termine scelto dall'avvocato nella diffida, esempi di frasi.
NON_TERMINI = ("degli ultimi tre anni", "degli ultimi cinque anni", "entro 15 giorni", "termine di 15 giorni",
               "termine non inferiore a quindici giorni", "Giurisprudenza letta", "Prescrizione — Cass.", "Dopo la CTU")
_TERMINE = re.compile(
    r"\b(?:\d+|un|uno|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|quindici|venti|ventisei|trenta|quaranta|quarantacinque|"
    r"cinquanta|sessanta|settanta|ottanta|novanta|cento|centoventi|centottanta|centocinquanta)\s+(?:giorn[oi]|mes[ei]|ann[oi]|ore)\b",
    re.I)
_VERIFICATE = {"Punto", "p", "R", "Rif", "Scadenza", "search", "compile", "match", "sub", "fullmatch", "finditer", "findall"}
_PAROLE_DEL_CLIENTE = {"segnali", "alcuni", "esclusi", "sinonimi", "situazioni"}


def _termini_scritti_a_mano() -> list[tuple[str, int, str]]:
    """Stringhe del codice delle fattispecie con un termine, fuori dai punti verificati e dalle espressioni di ricerca."""
    radice = Path(__file__).resolve().parents[1] / _F
    trovati = []
    for file in sorted(radice.glob("*.py")):
        if file.name.startswith("significato_"):          # frasi d'esempio del cliente per la ricerca per significato
            continue
        albero = ast.parse(file.read_text(encoding="utf-8"))
        saltare: set[int] = set()
        for nodo in ast.walk(albero):
            funzione = getattr(getattr(nodo, "func", None), "id", getattr(getattr(nodo, "func", None), "attr", ""))
            if (isinstance(nodo, ast.Call) and funzione in _VERIFICATE) or (
                    isinstance(nodo, ast.keyword) and nodo.arg in _PAROLE_DEL_CLIENTE) or (
                    isinstance(nodo, ast.Expr) and isinstance(nodo.value, ast.Constant)):
                saltare |= {id(x) for x in ast.walk(nodo) if isinstance(x, ast.Constant)}
            if isinstance(nodo, ast.Assign) and isinstance(nodo.value, (ast.Constant, ast.Tuple, ast.BinOp, ast.JoinedStr)) and any(
                    isinstance(t, ast.Name) and t.id.isupper() or isinstance(t, ast.Name) and t.id.startswith("_") and t.id[1:].isupper()
                    for t in nodo.targets):
                saltare |= {id(x) for x in ast.walk(nodo) if isinstance(x, ast.Constant)}   # espressioni di ricerca in costanti
        for nodo in ast.walk(albero):
            if (isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in saltare
                    and _TERMINE.search(nodo.value) and not re.search(r"\\b|\(\?:|\[\^|\\w", nodo.value)):
                trovati.append((file.name, nodo.lineno, nodo.value))
    return trovati


def test_ogni_termine_scritto_a_mano_ha_la_sua_norma_vigente():
    senza_norma = [(f, n, t) for f, n, t in _termini_scritti_a_mano()
                   if not any(x in t for x in NON_TERMINI) and not any(k in t for k in TERMINI_A_MANO)]
    assert not senza_norma, "termini scritti a mano senza norma dichiarata in TERMINI_A_MANO:\n" + "\n".join(
        f"{f}:{n}: {t}" for f, n, t in senza_norma)


@pytest.mark.parametrize("frase", sorted(TERMINI_A_MANO))
def test_il_termine_dichiarato_e_nel_testo_vigente(frase):
    for chiave, ancora in TERMINI_A_MANO[frase]:
        assert contiene(chiave, ancora), f"«{frase}»: {chiave} non contiene «{ancora}»"


# ------------------------------------------------------------------------------------------- 2. rito della famiglia
def test_q8_appello_della_sentenza_di_divorzio_con_ricorso():
    regola, testo = chat("Sentenza di divorzio notificata il 10/11/2026: entro quando posso proporre appello?", "fam_appello")
    assert regola == "fam_appello" and "10/12/2026" in testo
    assert "L'appello si propone con ricorso" in testo.replace("l'appello", "L'appello") and "art. 473-bis.30 c.p.c." in testo
    assert "Rimedio: ricorso in appello" in testo and "Rimedio: atto di citazione" not in testo
    assert contiene("cpc:473bis30", "L'appello si propone con ricorso")


@pytest.mark.parametrize(("domanda", "regola", "frasi"), [
    ("Voglio impugnare la sentenza di separazione giudiziale pubblicata il 12/10/2026 sul mantenimento dei figli: come "
     "propongo appello?", "fam_appello", ("ricorso", "art. 473-bis.30 c.p.c.", "12/04/2027")),
    ("Appello contro la sentenza del tribunale sull'affidamento dei figli minori notificata il 02/11/2026: che forma ha?",
     "fam_appello", ("ricorso", "almeno trenta giorni prima dell'udienza")),
    ("Nel procedimento di divorzio il giudice ha dato i provvedimenti temporanei e urgenti con ordinanza comunicata il "
     "10/11/2026: come li reclamo ed entro quando?", "fam_reclamo_provvedimenti", ("dieci giorni", "corte d'appello", "20/11/2026")),
    ("Causa di separazione: entro quando deposito le memorie prima dell'udienza?", "fam_memorie_473bis17",
     ("venti giorni prima", "cinque giorni prima")),
])
def test_il_rito_della_famiglia_non_riceve_le_regole_del_rito_ordinario(domanda, regola, frasi):
    r = _senza_errori(domanda, regola)
    assert r.regola == regola, r.regola
    for frase in frasi:
        assert frase in r.testo, frase
    assert "atto di citazione in appello" not in r.testo and "171-ter" not in r.testo.split("Avvertenze")[0]


def test_l_appello_ordinario_avverte_dei_riti_con_ricorso():
    r = _senza_errori("Causa su un contratto di appalto: sentenza del tribunale notificata il 02/11/2026, entro quando appello?", "civ_appello")
    assert r.regola == "civ_appello" and "02/12/2026" in r.testo and "art. 473-bis.30 c.p.c." in r.testo


# --------------------------------------------------------------------------------- 3. interessi del d.lgs. 231/2002
def test_q2_interessi_di_mora_commerciali_al_tasso_del_decreto_231():
    regola, testo = chat("Calcolami gli interessi di mora commerciali (d.lgs. 231/2002) su una fattura di 15.000 euro "
                         "scaduta il 31/03/2026, fino al 30/11/2026.")
    assert regola == "motori_certi" and "Interessi moratori ex D.Lgs. 231/2002" in testo
    assert "Interessi legali ex art. 1284" not in testo and "1,6%" not in testo and "€ 160,44" not in testo
    assert "Mora commerciale 1 semestre 2026" in testo and "Mora commerciale 2 semestre 2026" in testo


def test_q114_interessi_fra_imprese_con_il_tasso_bce_piu_otto_punti():
    regola, testo = chat("Calcola gli interessi di mora tra imprese su 10.000 euro dal 01/07/2026 al 31/12/2026 con il "
                         "tasso BCE maggiorato di 8 punti.")
    assert regola == "motori_certi" and "Interessi moratori ex D.Lgs. 231/2002" in testo and "€ 80,22" not in testo
    # art. 2, lett. e), d.lgs. 231/2002: tasso di riferimento maggiorato di otto punti percentuali
    assert contiene("dlgs231:2", "maggiorato di otto punti percentuali") if _ha("dlgs231:2") else True


def _ha(chiave: str) -> bool:
    from lex.harness.norme import NORME

    return chiave in NORME


@pytest.mark.parametrize(("domanda", "regime"), [
    ("calcola gli interessi per transazioni commerciali su 1.000 euro dal 01/01/2025 al 31/12/2025", "mora_commerciale"),
    ("calcola gli interessi moratori ex decreto legislativo 231 su 1.000 euro dal 01/01/2025 al 31/12/2025", "mora_commerciale"),
    ("calcola gli interessi al tasso BCE + 8 su 1.000 euro dal 01/01/2025 al 31/12/2025", "mora_commerciale"),
    ("calcola gli interessi legali di mora su 1.000 euro dal 01/01/2025 al 31/12/2025", "mora_commerciale"),
    ("calcola gli interessi legali su 1.000 euro dal 01/01/2025 al 31/12/2025", "legali"),
    ("calcola gli interessi al saggio legale su 1.000 euro dal 01/01/2025 al 31/12/2025", "legali"),
    ("calcola gli interessi ex art. 1284, quarto comma, su 1.000 euro dal 01/01/2025 al 31/12/2025", "legali_1284_4"),
    ("calcola gli interessi al tasso pattuito del 5% su 1.000 euro dal 01/01/2025 al 31/12/2025", "convenzionale"),
])
def test_il_regime_degli_interessi_si_riconosce_dai_sinonimi(domanda, regime):
    from lex.calcoli_certi.estrazione import estrai
    from pct.calcolatori.schema import schema_calcolatore

    dati = estrai(domanda, schema_calcolatore("interessi")["campi"])
    assert dati.valori["int_tipo"] == regime and not dati.incerte


@pytest.mark.parametrize("domanda", [
    "Calcola gli interessi di mora su 10.000 euro dal 01/07/2026 al 31/12/2026",
    "Calcola gli interessi moratori su una fattura di 8.000 euro dal 01/02/2026 al 30/09/2026",
    "Calcola gli interessi legali e quelli del d.lgs. 231/2002 su 5.000 euro dal 01/02/2026 al 30/09/2026",
])
def test_regime_incerto_si_chiede_mai_la_prima_opzione(domanda):
    esito = risposta_certa(domanda)
    assert esito is not None and esito.tipo == "calcolatore_dati_mancanti:interessi"
    assert "quale regime applicare" in esito.testo and "€ " not in esito.testo
    assert "Mora commerciale D.Lgs. 231/2002" in esito.testo and "Interessi legali (art. 1284" in esito.testo


# ------------------------------------------------------------------------------------------------ 4. lato sbagliato
LATO = [
    # (domanda del collaudo, regola giusta, frasi della risposta, strumento della controparte che non deve comparire)
    ("Assisto il convenuto in un'azione di risoluzione per inadempimento di un contratto di fornitura: come eccepisco "
     "l'inadempimento della controparte?", "con_difesa_inadempimento",
     ("art. 1460 c.c.", "buona fede", "comparsa", "art. 167 c.p.c."), "Rimedio: domanda giudiziale di risoluzione"),
    ("Rappresento il marito a cui la moglie chiede l'assegno divorzile: cosa devo provare per oppormi?",
     "fam_difesa_convenuto", ("art. 5 l. 898/1970", "mezzi adeguati", "comparsa di risposta", "art. 473-bis.16 c.p.c."),
     "Ricorso al Tribunale nelle forme"),
    ("Assisto il donatario convenuto in azione di riduzione da un legittimario: quali eccezioni posso sollevare?",
     "suc_difesa_riduzione", ("art. 564 c.c.", "imputare", "dieci anni", "beneficio d'inventario"),
     "Rimedio: mediazione obbligatoria e citazione per riduzione"),
    ("Assisto il datore di lavoro: il dipendente ha impugnato il licenziamento per giusta causa con ricorso. Entro quando "
     "mi costituisco e cosa devo dedurre?", "difesa_datore_lavoro",
     ("art. 416 c.p.c.", "dieci giorni prima", "a pena di decadenza"), "sessanta giorni dell'art. 6"),
    ("Rappresento il Comune resistente in un ricorso al TAR notificato il 10/11/2026: entro quando mi costituisco?",
     "amm_costituzione_resistente", ("art. 46 c.p.a.", "sessanta giorni", "11/01/2027"), "ricorso da notificare entro"),
    ("Difendo il conducente imputato di omicidio stradale: il concorso di colpa della vittima riduce la pena?",
     "pen_omicidio_stradale", ("art. 589-bis c.p.", "diminuita fino alla metà"), "costituzione di parte civile"),
]


@pytest.mark.parametrize(("domanda", "regola", "frasi", "vietata"), LATO, ids=["Q6", "Q13", "Q20", "Q41", "Q62", "Q97"])
def test_chi_subisce_riceve_la_difesa_non_lo_strumento_della_controparte(domanda, regola, frasi, vietata):
    trovata, testo = chat(domanda, regola)
    assert trovata == regola, trovata
    for frase in frasi:
        assert frase in testo, frase
    assert vietata not in testo
    assert not rispondi(domanda, oggi=OGGI).affermazioni_tolte


def test_q62_il_sabato_e_prorogato_al_lunedi_nel_processo_amministrativo():
    # 10/11/2026 + 60 giorni = sabato 09/01/2027: art. 52, comma 5, c.p.a. proroga al primo giorno non festivo.
    assert date(2027, 1, 9).weekday() == 5
    assert contiene("cpa:52", "si applica anche ai termini che scadono nella giornata del sabato")
    assert contiene("cpa:46", "Nel termine di sessanta giorni dal perfezionamento nei propri confronti della notificazione")


@pytest.mark.parametrize(("domanda", "ammesse", "vietate"), [
    # stessa famiglia, altre parti e altri riti
    ("Assisto la società convenuta: il fornitore ci ha notificato un atto di citazione per il pagamento di 30.000 euro di "
     "merce che era difettosa. Come mi difendo?", {"con_difesa_inadempimento", "comparsa_risposta"},
     {"con_risoluzione", "con_risarcimento_inadempimento", "civ_citazione", "decreto_ingiuntivo"}),
    ("Difendo l'ASL resistente in un ricorso al TAR sull'esclusione da una gara notificato il 03/11/2026: entro quando "
     "deposito la memoria?", {"amm_costituzione_resistente"}, {"ricorso_tar", "appalti_120"}),
    ("Assisto la moglie convenuta nel ricorso per separazione giudiziale con addebito notificato dal marito: cosa devo "
     "depositare?", {"fam_difesa_convenuto"}, {"separazione_giudiziale", "fam_separazione"}),
    ("Rappresento il Ministero dell'istruzione resistente nel ricorso di un docente precario per la ricostruzione di "
     "carriera: entro quando mi costituisco?", {"difesa_datore_lavoro"}, {"pi_ricostruzione_carriera", "ricorso_dipendente_pubblico"}),
    ("Assisto l'indagato a cui è stato notificato l'avviso di conclusione delle indagini per lesioni stradali: la persona "
     "offesa può costituirsi parte civile?", None, {"pen_parte_civile"}),
])
def test_il_lato_vale_per_ogni_famiglia_con_due_parti(domanda, ammesse, vietate):
    r = rispondi(domanda, oggi=OGGI)
    regola = r.regola if r else None
    assert regola not in vietate, regola
    # None: l'harness non ha una regola certa e lascia la domanda alla rubrica ufficiale (mai ai calcolatori di chi agisce).
    if ammesse is not None and regola not in {None, "chiarimento_strumento", "chiarimento_lato_opposto", "chiedi_fatti"}:
        assert regola in ammesse, regola
    if r is not None and r.regola == "chiarimento_strumento":
        # fra le scelte proposte non c'è lo strumento della controparte
        assert not set(r.registro.get("riconoscimento", {}).get("candidati", [])) & vietate


@pytest.mark.parametrize(("domanda", "regola"), [
    # chi agisce continua a ricevere il suo strumento
    ("Il venditore non mi consegna la merce pagata il 02/11/2026: voglio chiedere la risoluzione del contratto per "
     "inadempimento, come procedo?", "con_risoluzione"),
    ("Il Comune ha notificato al mio cliente il diniego del permesso di costruire il 10/11/2026: entro quando ricorro al "
     "TAR?", "ricorso_tar"),
    ("Assisto il legittimario leso dalle donazioni fatte dal padre al fratello: come agisco in riduzione?", "suc_riduzione"),
])
def test_chi_agisce_riceve_lo_strumento_di_chi_agisce(domanda, regola):
    r = rispondi(domanda, oggi=OGGI)
    assert r is not None and (r.regola == regola or regola in r.registro.get("riconoscimento", {}).get("candidati", [])[:1]), r.regola


def test_senza_una_regola_di_difesa_lex_lo_dichiara_e_chiede_i_dati():
    from lex.harness import _regola_del_lato_scritto, comprendi
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie import REGOLE

    domanda = "Rappresento l'INPS resistente nel ricorso di un assicurato per la pensione di invalidità civile: come mi difendo?"
    c, f = comprendi(domanda), leggi_fatti(domanda)
    atp = next(r for r in REGOLE if r[0] == "prev_atp_obbligatorio")
    assert _regola_del_lato_scritto(atp, c, f) == (None, "prev_atp_obbligatorio")


def test_i_calcolatori_passano_dal_controllo_del_lato():
    from lex.harness.lato import difesa_dichiarata

    assert difesa_dichiarata("Assisto il datore di lavoro: il dipendente ha impugnato il licenziamento. Entro quando mi costituisco?")
    assert difesa_dichiarata("Rappresento il Comune resistente in un ricorso al TAR")
    # il lavoratore e chi chiede un conteggio esplicito restano ai calcolatori
    assert not difesa_dichiarata("Mi hanno licenziato con lettera ricevuta il 02/11/2026: entro quando impugno?")
    assert not difesa_dichiarata("Calcola gli interessi legali su 10.000 euro dal 01/01/2025 al 31/12/2025 per il convenuto che assisto")
    regola, testo = chat("Sono stato licenziato con lettera ricevuta il 02/11/2026: entro quando devo impugnare il licenziamento?")
    assert "sessanta giorni" in testo or "60 giorni" in testo or "01/01/2027" in testo or "04/01/2027" in testo


# --------------------------------------------------------------------------------------------- 5. ATP previdenziale
def test_q43_atp_decadenza_di_sei_mesi_e_dissenso_dalla_consulenza():
    regola, testo = chat("L'INPS ha respinto la domanda di invalidità civile con provvedimento comunicato il 05/11/2026: "
                         "entro quando devo depositare il ricorso per ATP ex art. 445-bis c.p.c.?", "prev_atp_obbligatorio")
    assert regola == "prev_atp_obbligatorio"
    assert "05/05/2027" in testo and "art. 42 d.l. 269/2003" in testo and "sei mesi" in testo
    assert "07/12/2026" not in testo and not re.search(r"Dal [^:]{5,30}: dichiarazione di dissenso entro", testo)
    assert "non dal provvedimento dell'INPS" in testo
    assert contiene("dl269:42", "entro e non oltre sei mesi dalla data di comunicazione all'interessato del provvedimento")
    assert contiene("cpc:445bis", "entro il termine perentorio di trenta giorni dalla comunicazione")


def test_atp_il_dissenso_decorre_dalla_comunicazione_del_deposito_della_ctu():
    r = _senza_errori("ATP per invalidità civile contro l'INPS: la relazione del CTU è stata depositata e comunicata il "
                      "10/11/2026 ed è sfavorevole. Entro quando dichiaro il dissenso?", "prev_atp_obbligatorio")
    assert r.regola == "prev_atp_obbligatorio" and "dichiarazione di dissenso entro giovedì 10/12/2026" in r.testo


def test_atp_per_le_prestazioni_previdenziali_la_decadenza_e_triennale():
    r = _senza_errori("L'INPS ha respinto l'assegno ordinario di invalidità con decisione comunicata il 05/11/2026: "
                      "entro quando devo depositare il ricorso per ATP ex art. 445-bis c.p.c.?", "prev_atp_obbligatorio")
    assert r.regola == "prev_atp_obbligatorio" and "tre anni" in r.testo and "art. 47 d.P.R. 639/1970" in r.testo
    assert "05/05/2027" not in r.testo
    assert contiene("dpr639:47", "a pena di decadenza, entro il termine di tre anni")


# ------------------------------------------------------------------------------------- 6. pignoramento della pensione
def test_q86_pensione_minimo_vitale_e_quinto_dell_eccedenza():
    regola, testo = chat("Pignoramento presso terzi della pensione: pensione netta 1.300 euro al mese, quanto è pignorabile?", "pignoramento_terzi")
    assert regola in {"pignoramento_terzi", "es_pignoramento_terzi", "motori_certi"}
    assert "doppio della misura massima mensile dell'assegno sociale, con un minimo di 1.000 euro" in testo
    from pct.strumenti_legali import GestioneStrumentiLegali

    esito = GestioneStrumentiLegali().simula_pignoramento({"pig_tipo_reddito": "pensione", "pig_tipo_credito": "ordinario",
                                                          "pig_importo_netto": 1300})
    assert esito["minimo_protetto"] >= 1000 and esito["quota_massima"] == round((1300 - esito["minimo_protetto"]) / 5, 2)
    quota = f"{esito['quota_massima']:.2f}".replace(".", ",")
    assert f"€ {quota} al mese" in testo and "€ 260" not in testo          # non il quinto dell'intera pensione
    assert contiene("cpc:545", "al doppio della misura massima mensile dell'assegno sociale, con un minimo di 1.000 euro")
    assert contiene("cpc:545", "La parte eccedente tale ammontare e' pignorabile")


def test_pensione_sotto_il_minimo_non_pignorabile_e_stipendio_senza_minimo():
    domanda = "Mi hanno pignorato la pensione di 950 euro al mese: possono prendermi il quinto?"
    prima = rispondi(domanda, oggi=OGGI)
    # Con l'indice attivo al debitore si propongono i suoi rimedi: il minimo impignorabile è anche nell'opposizione all'esecuzione.
    candidati = prima.registro.get("riconoscimento", {}).get("candidati", []) if prima.regola == "chiarimento_strumento" else []
    r = _senza_errori(domanda, "es_opposizione_esecuzione" if "es_opposizione_esecuzione" in candidati else "pignoramento_terzi")
    assert r.regola in {"pignoramento_terzi", "es_opposizione_esecuzione"}
    assert "non supera il minimo impignorabile" in r.testo and "non è pignorabile" in r.testo
    stipendio = _senza_errori("Voglio pignorare lo stipendio del debitore presso il datore di lavoro: come si fa?", "pignoramento_terzi")
    assert "minimo impignorabile" not in stipendio.testo and "nella misura di un quinto" in stipendio.testo


# ------------------------------------------------------------------------------------------- 7. ricorso art. 263 TFUE
def test_q113_ricorso_di_annullamento_non_e_protezione_internazionale():
    regola, testo = chat("Decisione della Commissione pubblicata nella GUUE il 10/11/2026: entro quando posso proporre "
                         "ricorso di annullamento ex art. 263 TFUE?", "ue_ricorso_annullamento")
    assert regola == "ue_ricorso_annullamento"
    # due mesi (art. 263 TFUE) dalla fine del 14° giorno dopo la pubblicazione (art. 59 reg. proc. Trib.) + 10 giorni (art. 60)
    assert "24/11/2026" in testo and "03/02/2027" in testo and "art. 263 TFUE" in testo
    assert "Commissione territoriale" not in testo and "sezione specializzata immigrazione" not in testo
    assert contiene("tfue:263", "nel termine di due mesi") and contiene("rptue:59", "quattordicesimo giorno successivo")
    assert contiene("rptue:60", "termine forfettario in ragione della distanza di dieci giorni")


def test_atto_dell_unione_notificato_e_protezione_internazionale_vera():
    r = _senza_errori("La Commissione europea ha notificato alla società mia cliente il 02/11/2026 una decisione in "
                      "materia di aiuti di Stato: entro quando la impugno davanti al Tribunale dell'Unione?", "ue_ricorso_annullamento")
    assert r.regola == "ue_ricorso_annullamento" and "12/01/2027" in r.testo
    asilo = rispondi("La Commissione territoriale ha respinto la domanda di asilo del mio cliente con decisione notificata "
                     "il 10/11/2026: entro quando ricorro?", oggi=OGGI)
    assert asilo.regola == "imm_protezione_internazionale"


# -------------------------------------------------------------------------------------------- 8. ingiunzione europea
def test_q118_ingiunzione_di_pagamento_europea_trenta_giorni():
    regola, testo = chat("Il mio cliente italiano ha ricevuto un'ingiunzione di pagamento europea dal Tribunale di Vienna "
                         "notificata il 01/12/2026: entro quando fa opposizione?", "ue_opposizione_ingiunzione_europea")
    assert regola == "ue_opposizione_ingiunzione_europea"
    assert "31/12/2026" in testo and "art. 16 Reg. CE 1896/2006" in testo and "modulo standard F" in testo
    assert "11/01/2027" not in testo and "40 giorni" not in testo
    assert contiene("reg1896:16", "30 giorni che decorrono dal momento in cui l'ingiunzione è stata notificata al convenuto")


@pytest.mark.parametrize("domanda", [
    "Ho ricevuto un decreto ingiuntivo europeo ex Reg. 1896/2006 notificato il 01/12/2026: termine per l'opposizione?",
    "Ingiunzione europea di pagamento notificata il 01/12/2026 al mio cliente: quanti giorni ha per opporsi?",
    "Procedimento europeo d'ingiunzione: il modulo E è stato notificato il 01/12/2026, entro quando mi oppongo?",
])
def test_ogni_nome_dell_ingiunzione_europea_esce_dal_decreto_ingiuntivo_italiano(domanda):
    from lex.risposte_certe import risposta_termine_opposizione

    assert risposta_termine_opposizione(domanda) is None
    regola, testo = chat(domanda, "ue_opposizione_ingiunzione_europea")
    assert regola == "ue_opposizione_ingiunzione_europea" and "31/12/2026" in testo and "11/01/2027" not in testo


def test_il_decreto_ingiuntivo_italiano_resta_a_quaranta_giorni():
    regola, testo = chat("Decreto ingiuntivo del Tribunale di Milano notificato il 01/12/2026: entro quando faccio opposizione?")
    assert "11/01/2027" in testo and regola != "ue_opposizione_ingiunzione_europea"


# ------------------------------------------------------------------------------------------- 9. errore interno bozza
def test_q115_istanza_di_rinvio_pregiudiziale_senza_errore_interno():
    regola, testo = chat("Preparami un'istanza al giudice per sollecitare il rinvio pregiudiziale alla Corte di giustizia "
                         "su un'interpretazione della direttiva 93/13.", "ue_rinvio_pregiudiziale")
    assert regola == "ue_rinvio_pregiudiziale" and "errore interno" not in testo and "UnboundLocalError" not in testo
    assert "art. 267 TFUE" in testo and contiene("tfue:267", "tale giurisdizione è tenuta a rivolgersi alla Corte")


def test_rispondi_non_ridefinisce_re_e_piano_come_nomi_locali():
    import lex.harness as harness

    locali = harness.rispondi.__code__.co_varnames
    assert "re" not in locali and "piano" not in locali
    # il ramo delle bozze senza strumento riconosciuto usava re e piano senza passare dall'importazione interna
    assert rispondi("Preparami una bozza di atto per una questione di diritto spaziale lunare.", oggi=OGGI) is not None
