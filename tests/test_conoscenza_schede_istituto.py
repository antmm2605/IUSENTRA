"""Schede di istituto (lex/conoscenza): generazione dalle fonti, controllore anti-invenzione, riconvalida, revisioni,
annotazioni che sopravvivono, ricerca senza embeddings, viste index.md/log.md, API e uso in Lex."""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import replace
from urllib.parse import urlsplit

import pytest

from lex.conoscenza import annotazioni, consultazione, deposito, generatore
from lex.conoscenza.istituti import Istituto, carica, id_scheda


@pytest.fixture(autouse=True)
def _senza_archivio_vivo(monkeypatch):
    monkeypatch.setenv("LEX_HARNESS_ARCHIVIO_VIVO", "0")
    monkeypatch.setenv("LEX_HARNESS_GIURISPRUDENZA", "0")


def _istituto(ident: str) -> Istituto:
    return next(i for i in carica()[1] if i.id == ident)


def _passaggi(monkeypatch, norme: dict) -> None:
    generatore._passaggi.cache_clear()
    consultazione._norme_delle_pronunce.cache_clear()
    monkeypatch.setattr(generatore, "_passaggi", lambda: {"norme": norme})
    monkeypatch.setattr(generatore, "_altre_fonti", lambda: {})   # giustizia amministrativa e prassi: fuori dalla prova
    monkeypatch.setattr(consultazione, "pronunce_per_norma", lambda k: list(norme.get(k, [])))


def _pronuncia(numero: str, testo: str, tipo: str = "testo integrale") -> dict:
    return {"organo": "Corte di Cassazione — civile", "sezione": "L", "numero": numero, "anno": "2025", "data": "2025-03-01",
            "url": f"https://www.italgiure.giustizia.it/x{numero}", "estremi": f"Corte di Cassazione — civile, sez. L, n. {numero}/2025",
            "citazione_norma": "art. 14 d.l. 669/1996", "passaggio": testo, "tipo_testo": tipo, "versione": "v" + numero}


@pytest.fixture(autouse=True)
def _archivio_completo(monkeypatch):
    """Le prove leggono l'archivio intero (revisione interna); il rilascio graduale ha la sua prova dedicata."""
    monkeypatch.setenv("IUSENTRA_CONOSCENZA_RILASCIO", "completo")


# ------------------------------------------------------------------------------------------------ generazione
def test_scheda_esecuzione_contro_pa_dalle_regole_con_fonti_versionate(monkeypatch):
    _passaggi(monkeypatch, {})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    assert s["id"] == "ist-esecuzione-contro-pa" and s["materia"] == "esecuzione contro la PA"
    termini = s["sezioni"]["termini"]
    assert termini["stato"] == "compilata"
    voce = next(v for v in termini["voci"] if v.get("calcolo"))
    assert voce["calcolo"]["quantita"] == 120 and voce["calcolo"]["calcolatore"] == "/scadenziario/calcola-termini"
    f = voce["fonti"][0]
    assert f["chiave"] == "dl669:14" and len(f["versione"]) == 16 and urlsplit(f["url"]).hostname == "www.normattiva.it"
    # Ogni voce compilata porta fonte e tipo di verifica; ogni sezione vuota è dichiarata con il motivo.
    for nome, sez in s["sezioni"].items():
        if sez["stato"] == "compilata":
            assert all(v["provenienza"] and v["verifica"] for v in sez["voci"])
        else:
            assert sez["motivo"] and nome in dict(generatore.SEZIONI)
    assert s["dipendenze"]["norma:dl669:14"] == f["versione"]
    assert any(x["tipo"] == "calcolatore" for x in s["strumenti"])


def test_istituto_senza_regola_riporta_solo_le_norme_e_lo_dichiara(monkeypatch):
    _passaggi(monkeypatch, {})
    ist = Istituto("prova_senza_regola", "civile ordinario", "Istituto di prova", (), _istituto("citazione").norme)
    s = generatore.genera_scheda(ist)
    # Senza regole le sezioni si compilano solo con le frasi esatte delle norme di riferimento (o con la norma generale
    # della materia, dichiarata come tale): ogni voce ha la sua norma e l'ancora controllata.
    voci = [v for sez in s["sezioni"].values() for v in sez["voci"]]
    assert voci and all(v["verifica"].startswith("frase esatta del testo vigente") and v["fonti"] for v in voci)
    from lex.harness.norme import contiene

    assert all(contiene(f["chiave"], f["ancora"]) for v in voci for f in v["fonti"])
    assert s["lacune"][0].startswith("Nessuna regola di Lex")
    assert s["fonti"] and all(f["tipo"] == "norma" for f in s["fonti"])


# ------------------------------------------------------------------------------------------------ anti-invenzione
def test_citazione_falsa_bloccata():
    voce, perche = generatore._voce_testo_libero("Si applica l'art. 9999 c.c. sulla prescrizione.", "regola x")
    assert voce is None and "non presente" in perche
    voce, perche = generatore._voce_testo_libero("Va sempre fatta attenzione.", "regola x")
    assert voce is None and perche == "senza norma citata"
    voce, _ = generatore._voce_testo_libero("La sospensione feriale non vale (art. 3 l. 742/1969).", "regola x")
    assert voce and "non ancorata" in voce["verifica"]


def test_ancora_inventata_esclusa_dal_controllore(monkeypatch):
    from lex.harness.modello import Analisi, Punto, Rif

    def analizza(c, f):
        a = Analisi("finta", "lavoro")
        a.conclusione = [Punto("Affermazione vera.", [Rif("dl669:14", "centoventi giorni")]),
                         Punto("Affermazione inventata.", [Rif("dl669:14", "parole che la norma non contiene affatto")])]
        a.dubbi = ["Non affermato perché manca una fonte.", "Vigenza: verifica tecnica."]
        return a

    generatore._regole.cache_clear()
    monkeypatch.setattr(generatore, "_regole", lambda: {"finta": ("finta", lambda c, f: 9, analizza)})
    s = generatore.genera_scheda(Istituto("finto", "lavoro", "Istituto finto", ("finta",)))
    testi = [v["testo"] for v in s["sezioni"]["rimedi"]["voci"]]
    assert testi == ["Affermazione vera."]
    assert not any("Vigenza: verifica tecnica" in x or "Non affermato perché manca una fonte" in x for x in s["lacune"])
    assert any("Affermazione esclusa dal controllore" in x and "parole che la norma" in x for x in s["lacune"])
    assert s["stato_verifica"] == "lacune"


# ------------------------------------------------------------------------------------------------ pronunce
def test_solo_massima_limite_dichiarato_e_orientamenti_difformi_senza_prevalenza(monkeypatch):
    _passaggi(monkeypatch, {"dl669:14": [
        _pronuncia("100", "L'art. 14 d.l. 669/1996 non si applica agli enti pubblici economici.", "massima"),
        _pronuncia("200", "In tema di esecuzione, ai sensi dell'art. 14 d.l. 669/1996 il termine vale anche per gli enti pubblici economici."),
    ]})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    voci = s["sezioni"]["orientamenti"]["voci"]
    assert [v["fonti"][0]["citazione"].split("n. ")[1] for v in voci] == ["100/2025", "200/2025"]  # ordine dell'archivio
    assert voci[0]["verifica"].startswith("massima") and "non letti" in voci[0]["verifica"]
    assert voci[1]["verifica"].startswith("passaggio letto")
    assert all(v["orientamento"].startswith("non classificato") for v in voci)
    assert not any("prevalen" in json.dumps(v["fonti"]) for v in voci)
    assert any("solo la massima" in x for x in s["lacune"])


def test_pronuncia_senza_passaggio_non_entra(monkeypatch):
    p = _pronuncia("300", "")
    _passaggi(monkeypatch, {"dl669:14": [p]})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    assert s["sezioni"]["orientamenti"]["stato"] == "mancante"


# ------------------------------------------------------------------------------------------------ revisioni
def _percorsi(tmp_path):
    return {"archivio": tmp_path / "schede.json", "registro": tmp_path / "registro.jsonl"}


def test_fonte_modificata_scheda_da_riesaminare_e_nuova_revisione(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    deposito.aggiorna([s], ora="2026-11-23T10:00:00+01:00", **p)
    rec = deposito.leggi_archivio(p["archivio"])["schede"][s["id"]]
    assert rec["revisione"] == 1
    # Oggi il testo della norma è cambiato: la scheda è da riesaminare finché non si rigenera.
    vecchia = rec["dipendenze"]["norma:dl669:14"]
    st = consultazione.stato_attuale(rec, versioni=lambda d: "cambiata" if d == "norma:dl669:14" else rec["dipendenze"][d])
    assert st["stato"] == "da_riesaminare" and st["fonti_cambiate"] == ["norma:dl669:14"]
    assert consultazione.stato_attuale(rec)["stato"] == rec["stato_verifica"]
    # Rigenerazione con la fonte nuova: revisione 2, evento con la fonte cambiata.
    nuova = dict(s, dipendenze={**s["dipendenze"], "norma:dl669:14": "cambiata"}, impronta="x" * 64)
    deposito.aggiorna([nuova], ora="2026-11-24T10:00:00+01:00", **p)
    rec2 = deposito.leggi_archivio(p["archivio"])["schede"][s["id"]]
    assert rec2["revisione"] == 2 and rec2["storia"][-1]["motivo"].startswith("fonti cambiate: norma:dl669:14")
    ev = [e for e in deposito.leggi_registro(p["registro"]) if e["operazione"] == "aggiornamento"]
    assert ev and ev[0]["cambiate"] == ["norma:dl669:14"] and ev[0]["revisione_precedente"] == 1 and vecchia != "cambiata"


def test_stesso_passaggio_ripetuto_non_duplica_eventi(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    s = generatore.genera_scheda(_istituto("carta_docente"))
    deposito.aggiorna([s], ora="2026-11-23T10:00:00+01:00", **p)
    deposito.aggiorna([s], ora="2026-11-23T11:00:00+01:00", **p)
    eventi = deposito.leggi_registro(p["registro"])
    assert [e["operazione"] for e in eventi] == ["generazione", "controllo", "controllo"]
    rec = deposito.leggi_archivio(p["archivio"])["schede"][s["id"]]
    assert rec["revisione"] == 1 and rec["ultimo_controllo"] == "2026-11-23T11:00:00+01:00"


def test_istituto_tolto_dal_catalogo_resta_come_storico(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    s = generatore.genera_scheda(_istituto("carta_docente"))
    deposito.aggiorna([s], ora="2026-11-23T10:00:00+01:00", **p)
    deposito.aggiorna([], ora="2026-11-23T11:00:00+01:00", **p)
    rec = deposito.leggi_archivio(p["archivio"])["schede"][s["id"]]
    assert rec["stato_ciclo"] == "ritirata"
    assert consultazione.stato_attuale(rec)["stato"] == "da_riesaminare"


class _Studio:
    def __init__(self, percorso):
        self.conn = sqlite3.connect(percorso)


def test_annotazione_e_rinomina_sopravvivono_alla_rigenerazione(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    ist = _istituto("carta_docente")
    s = generatore.genera_scheda(ist)
    deposito.aggiorna([s], ora="2026-11-23T10:00:00+01:00", **p)
    db = _Studio(tmp_path / "studio.db")
    voce = next(f"{f['tipo']}:{f['chiave']}" for f in s["fonti"])
    nota = annotazioni.Annotazioni(db).aggiungi(s["id"], sezione="fonti", voce=voce, testo="Verificata in udienza.",
                                                esito="", attore="Avv. Prova", revisione_scheda=1)
    # Rinomina dell'istituto: l'ID non cambia, la revisione sì, i collegamenti e la nota restano.
    rinominato = replace(ist, nome="Carta del docente (supplenti e personale di ruolo)")
    s2 = generatore.genera_scheda(rinominato)
    assert s2["id"] == s["id"] == id_scheda("pubblico impiego", "carta_docente")
    deposito.aggiorna([s2], ora="2026-11-24T10:00:00+01:00", **p)
    rec = deposito.leggi_archivio(p["archivio"])["schede"][s["id"]]
    assert rec["revisione"] == 2 and rec["titolo"].startswith("Carta del docente (supplenti")
    assert [e["operazione"] for e in deposito.leggi_registro(p["registro"]) if e["operazione"] != "controllo"] == ["generazione", "rinomina"]
    note = annotazioni.con_stato(annotazioni.Annotazioni(db).elenco(s["id"]), rec)
    assert [n["id"] for n in note] == [nota["id"]] and note[0]["voce_presente"] and note[0]["scheda_cambiata_dopo"]
    # Una correzione sostituisce la nota, la precedente resta nello storico del database.
    annotazioni.Annotazioni(db).aggiungi(s["id"], sezione="fonti", voce=voce, testo="Corretta.", esito="", attore="Avv. Prova",
                                         revisione_scheda=2, sostituisce=nota["id"])
    assert [n["testo"] for n in annotazioni.Annotazioni(db).elenco(s["id"])] == ["Corretta."]
    assert db.conn.execute("SELECT count(*) FROM conoscenza_annotazioni").fetchone()[0] == 2
    with pytest.raises(ValueError):
        annotazioni.Annotazioni(db).aggiungi(s["id"], sezione="inventata", voce="", testo="x", esito="", attore="A", revisione_scheda=1)


# ------------------------------------------------------------------------------------------------ viste e ricerca
def test_viste_index_e_log_ricostruibili(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    s = generatore.genera_scheda(_istituto("carta_docente"))
    deposito.aggiorna([s], ora="2026-11-23T10:00:00+01:00", **p)
    esito = deposito.scrivi_viste(["pubblico impiego"], cartella=tmp_path / "viste", **p)
    assert esito == {"materie": 1, "pagine": 1}
    indice = (tmp_path / "viste" / "index.md").read_text(encoding="utf-8")
    assert f"`{s['id']}`" in indice and "pubblico-impiego/index.md" in indice
    log = (tmp_path / "viste" / "log.md").read_text(encoding="utf-8")
    assert [r for r in log.splitlines() if r.startswith("## [")][0].startswith("## [2026-11-23T10:00:00+01:00] generazione |")
    pagina = (tmp_path / "viste" / "pubblico-impiego" / f"{s['id']}.md").read_text(encoding="utf-8")
    assert "## Limiti e lacune dichiarate" in pagina and "## Fonti con versione" in pagina


def test_ricerca_testuale_senza_embeddings(tmp_path, monkeypatch):
    _passaggi(monkeypatch, {})
    p = _percorsi(tmp_path)
    nuove = [generatore.genera_scheda(_istituto(i)) for i in ("licenziamento", "carta_docente", "esecuzione_contro_pa")]
    deposito.aggiorna(nuove, ora="2026-11-23T10:00:00+01:00", **p)
    monkeypatch.setenv("LEX_EMBEDDINGS_DISABLED", "1")
    r = consultazione.cerca("impugnare il licenziamento", percorso=p["archivio"])
    assert r and r[0]["id"] == "ist-licenziamento"
    r = consultazione.cerca("centoventi giorni pubblica amministrazione", percorso=p["archivio"])
    assert [x["id"] for x in r] == ["ist-esecuzione-contro-pa"] and r[0]["frammento"]
    assert consultazione.cerca("zzqqxxyy", percorso=p["archivio"]) == []
    assert consultazione.cerca("licenzia", materia="pubblico impiego", percorso=p["archivio"]) == []


def test_passaggio_della_norma_con_ancora():
    d = consultazione.passaggio_norma("dl669:14", "centoventi giorni dalla notificazione del titolo esecutivo")
    assert d and d["inizio"] >= 0 and "centoventi" in d["testo"][d["inizio"]:d["fine"]].lower()


# ------------------------------------------------------------------------------------------------ dati pubblicati
def test_archivio_pubblicato_copre_tutte_le_materie_e_regole():
    from lex.harness.fattispecie import REGOLE

    materie, istituti = carica()
    elenco = consultazione.schede()
    assert len(elenco) == len(istituti) and {s["materia"] for s in elenco} == set(materie)
    assert materie[:5] == ["pubblico impiego", "lavoro", "previdenza", "esecuzione contro la PA", "amministrativo"]
    regole = {r for s in elenco for r in s["regole"]}
    # Le schede coprono gli strumenti completi; le voci generali hanno già la loro risposta scritta, con la norma.
    from lex.harness.fattispecie.materie import MODULI

    gia_scritte = {s.regola for m in MODULI if m.__name__.rsplit(".", 1)[-1].startswith(("materia_base", "materia_domande_")) for s in m.SCHEDE}
    assert {r[0] for r in REGOLE} - gia_scritte <= regole
    for s in elenco:
        assert s["fonti_dirette"] == len(s["fonti"]) and s["revisione"] >= 1 and s["ultimo_controllo"]
        for sez in s["sezioni"].values():
            for v in sez["voci"]:
                if not v["verifica"].startswith("dato da raccogliere"):
                    assert v["fonti"], (s["id"], v["testo"])


# ------------------------------------------------------------------------------------------------ Lex e API
def test_lex_consulta_la_scheda_prima_di_rispondere():
    from lex.harness import rispondi

    r = rispondi("Devo pignorare un'amministrazione pubblica che non paga la sentenza: quanti giorni devo aspettare dopo la "
                 "notifica del titolo prima del precetto?")
    assert r is not None
    scheda = r.registro.get("0_scheda_istituto")
    assert scheda and scheda["id"].startswith("ist-") and scheda["collegamento"].endswith(scheda["id"])
    assert "Scheda di istituto consultata" in r.testo


def test_api_conoscenza(tmp_path):
    from tests.test_revisione_2410_sicurezza import _app
    from tests.test_topbar_operational_api import _login
    from web.blueprints import react_shell
    from web.bootstrap.react_route_gate import _excluded, _is_react_route

    assert _is_react_route("/ricerca-legale/conoscenza") and not _excluded("/ricerca-legale/conoscenza")
    assert react_shell._route_component_key("/ricerca-legale/conoscenza") == "src/components/ConoscenzaPage.tsx"
    app = _app(tmp_path)
    with app.test_client() as client:
        assert client.get("/api/v1/ui/conoscenza").status_code == 401
        _login(client)
        dati = client.get("/api/v1/ui/conoscenza").get_json()
        assert dati["ok"] and dati["materie"][0]["materia"] == "pubblico impiego" and dati["totale"] >= 150
        r = client.get("/api/v1/ui/conoscenza/cerca?q=licenziamento").get_json()
        assert r["ok"] and r["risultati"] and "senza embeddings" in r["modalita"]
        ident = dati["materie"][0]["schede"][0]["id"]
        s = client.get(f"/api/v1/ui/conoscenza/schede/{ident}").get_json()
        assert s["ok"] and s["scheda"]["id"] == ident and s["stato_attuale"]["stato"]
        assert client.get("/api/v1/ui/conoscenza/schede/ist-non-esiste").status_code == 404
        n = client.get("/api/v1/ui/conoscenza/norma/dl669:14?ancora=centoventi giorni").get_json()
        assert n["ok"] and n["norma"]["inizio"] >= 0
        assert client.get("/api/v1/ui/conoscenza/norma/inesistente:1").status_code == 404
        a = client.get("/api/v1/ui/conoscenza/norma/cpc:37?versione=anteriore").get_json()
        assert a["ok"] and a["norma"]["vigente_al"] == "17/10/2022"
        assert client.get("/api/v1/ui/conoscenza/norma/cc:2697?versione=anteriore").status_code == 404
        r = client.get("/api/v1/ui/conoscenza/schede/ist-comparsa?data_instaurazione=2022-06-01").get_json()
        assert r["instaurazione"]["certa"] and r["applicabilita"]["cpc:167"]["versione"] == "anteriore"
        r = client.get("/api/v1/ui/conoscenza/schede/ist-comparsa?fascicolo=NON-ESISTE").get_json()
        assert r["instaurazione"]["certa"] is False and "applicabilita" not in r
        assert client.get("/api/v1/ui/conoscenza/registro").get_json()["eventi"]
        r = client.post(f"/api/v1/ui/conoscenza/schede/{ident}/annotazioni", json={"sezione": "generale", "testo": "Nota di prova."})
        assert r.status_code == 200 and r.get_json()["ok"], r.get_json()
        assert client.post(f"/api/v1/ui/conoscenza/schede/{ident}/annotazioni", json={"sezione": "x", "testo": "y"}).status_code == 400
        s = client.get(f"/api/v1/ui/conoscenza/schede/{ident}").get_json()
        assert [a["testo"] for a in s["annotazioni"]] == ["Nota di prova."]


def test_nessuna_norma_abrogata_come_riferimento():
    """Gli ordini di protezione stanno negli artt. 473-bis.69 ss. c.p.c.: gli artt. 342-bis e 342-ter c.c. (abrogati dal
    d.lgs. 164/2024) restano solo come storico; nessuna norma di riferimento del catalogo è abrogata."""
    _, istituti = carica()
    ordini = next(i for i in istituti if i.id == "ordini_protezione")
    assert {n.chiave for n in ordini.norme} == {"cpc:473bis69", "cpc:473bis70"}
    assert {a["chiave"] for a in ordini.norme_abrogate} == {"cc:342bis", "cc:342ter"}
    for i in istituti:
        for n in i.norme:
            f = generatore.fonte_norma(n.chiave)
            # Una norma abrogata non è norma di riferimento; quella abrogata solo in parte (art. 54 l. 392/1978, abrogato
            # per le sole locazioni abitative) resta, con la nota, nelle pagine che non riguardano l'uso abitativo.
            assert f is not None and f["stato"] != "abrogata" and n.stato_biblioteca != "abrogato", (i.id, n.chiave)
            assert f["stato"] == "vigente" or "abitazione" not in i.nome.lower(), (i.id, n.chiave)
    s = consultazione.scheda("ist-ordini-protezione")
    assert not any(f["chiave"].startswith("cc:342") for f in s["fonti"]) and s["norme_abrogate"]


def test_norma_abrogata_citata_e_dichiarata():
    f = generatore.fonte_norma("dlgs546:17bis")
    assert f["stato"] == "abrogata" and not f["vigente"] and "220" in f["nota_abrogazione"]


def test_citazione_senza_atto_completata_solo_dal_contesto_della_regola():
    fonti, irrisolte = generatore.completa_citazioni("Non vale il foro dell'azienda (art. 413, secondo comma).", {"cpc:413", "dlgs165:63"})
    assert [f["citazione"] for f in fonti] == ["art. 413 c.p.c."] and not irrisolte
    # Nessuna norma della regola con quel numero: non si indovina l'atto.
    fonti, irrisolte = generatore.completa_citazioni("Termine dell'art. 55.", {"cpc:414"})
    assert not fonti and irrisolte == ["art. 55"]
    voce, perche = generatore._voce_testo_libero("Termine dell'art. 55.", "regola x", {"cpc:414"})
    assert voce is None and "senza l'atto" in perche


def test_abrogazione_17bis_con_decorrenza_letta():
    s = consultazione.scheda("ist-reclamo-mediazione-tributaria")
    a = s["norme_abrogate"][0]
    assert a["decorrenza"].startswith("dal 04/01/2024") and "art. 2, comma 3" in a["abrogata_da"]
    assert not any("verificare il comma" in x for x in consultazione.scheda("ist-pignoramento-terzi")["lacune"])
    f548 = next(f for f in consultazione.scheda("ist-pignoramento-terzi")["fonti"] if f["chiave"] == "cpc:548")
    assert f548["comma_pertinente"] == "2" and "comma 1 abrogato" in f548["nota_commi"]
    assert not any(f["chiave"] == "l898:9" for f in consultazione.scheda("ist-modifica-condizioni")["fonti"])


# ------------------------------------------------------------------------------------------------ prove, eccezioni, questioni
def test_voci_trasversali_tutte_ancorate_al_testo_vigente():
    from lex.conoscenza import trasversali
    from lex.harness.controllo import _verifica_punto
    from lex.harness.modello import Punto

    _, istituti = carica()
    ids = {i.id for i in istituti}
    for v in trasversali.VOCI:
        p = Punto(v.testo, list(v.rif))
        _verifica_punto(p)
        assert p.verificato, (v.id, p.motivo)
        assert v.istituti <= ids, (v.id, v.istituti - ids)  # nessun istituto inesistente
        assert v.sezione in ("prove_oneri", "eccezioni", "presupposti", "termini", "documenti")


def test_norma_inventata_nelle_voci_trasversali_esclusa(monkeypatch):
    from lex.conoscenza import trasversali
    from lex.harness.modello import Punto, Rif

    finta = trasversali.Voce("inventata", "prove_oneri", "Il conduttore prova sempre tutto.",
                             (Rif("cc:2697", "il conduttore prova sempre tutto"),), frozenset({"carta_docente"}))
    falsa = trasversali.Voce("norma_falsa", "eccezioni", "Prescrizione in tre giorni.",
                             (Rif("cc:9999", "tre giorni"),), frozenset({"carta_docente"}))
    monkeypatch.setattr(generatore, "voci_per", lambda i: [(v, Punto(v.testo, list(v.rif))) for v in (finta, falsa)])
    _passaggi(monkeypatch, {})
    s = generatore.genera_scheda(_istituto("carta_docente"))
    testi = [v["testo"] for sez in s["sezioni"].values() for v in sez["voci"]]
    assert "Il conduttore prova sempre tutto." not in testi and "Prescrizione in tre giorni." not in testi
    assert sum("esclusa dal controllore" in x for x in s["lacune"]) == 2


def test_questioni_solo_dalla_motivazione_non_dalle_difese(monkeypatch):
    from lex.conoscenza.trasversali import e_motivazione

    assert e_motivazione("Secondo la giurisprudenza di questa Corte il termine è perentorio.")
    assert not e_motivazione("Il ricorrente lamenta che questa Corte avrebbe errato.")
    assert not e_motivazione("Il giudice rimettente rammenta che questa Corte ha affermato il principio.")
    _passaggi(monkeypatch, {"dl669:14": [
        _pronuncia("400", "Secondo la giurisprudenza di questa Corte il termine dell'art. 14 d.l. 669/1996 per l'esecuzione forzata contro le amministrazioni è dilatorio."),
        _pronuncia("500", "Il ricorrente deduce la violazione dell'art. 14 d.l. 669/1996."),
    ]})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    q = [v for v in s["sezioni"]["questioni"]["voci"] if v.get("etichetta")]
    o = s["sezioni"]["orientamenti"]["voci"]
    # Il principio affermato dalla Corte è un orientamento; il solo racconto dei motivi della parte resta fuori e lo si
    # dichiara fra le lacune. Fra le questioni va solo il principio su un punto controverso.
    assert [v["fonti"][0]["citazione"].split("n. ")[1] for v in o] == ["400/2025"] and q == []
    assert any("motivi delle parti" in x and "500/2025" in x for x in s["lacune"])
    assert all("nessuna prevalenza" in v["orientamento"] for v in o)


def test_giurisprudenza_solo_principi_di_diritto_legati_all_atto(monkeypatch):
    """Revisione giuridica, punto 4: frase intera con il principio, sull'articolo del SUO atto; niente fatti né frammenti."""
    from lex.conoscenza import principi
    from lex.conoscenza.citazioni import modello_citazione

    rx = modello_citazione("art. 14 d.l. 669/1996")
    testo = ("Con il primo motivo il ricorrente deduce la violazione dell'art. 14 d.l. 669/1996. Il motivo è fondato. "
             "Questa Corte ha già chiarito che il termine di centoventi giorni dell'art. 14 d.l. 669/1996 è condizione di "
             "efficacia del titolo esecutivo nei confronti delle amministrazioni. La società Alfa s.r.l. aveva notificato "
             "il precetto per euro 12.000 prima del termine dell'art. 14 d.l. 669/1996.")
    p = principi.principio(testo, rx)
    assert p.startswith("Questa Corte ha già chiarito") and p.endswith("amministrazioni.")
    # Stesso numero di articolo di un altro atto: non è la norma dell'istituto.
    assert principi.principio("Secondo il costante orientamento di questa Corte l'art. 14 del d.lgs. n. 150 del 2011 "
                              "regola le controversie sulla liquidazione degli onorari di avvocato.", rx) == ""
    # Racconto dei fatti, tesi riferita al condizionale, intestazione, frase senza formula di principio: fuori.
    for no in ("Il Tribunale ha rigettato l'opposizione ritenendo che, secondo la giurisprudenza di questa Corte, l'art. 14 d.l. 669/1996 non operasse.",
               "Secondo il rimettente l'art. 14 d.l. 669/1996 violerebbe il costante orientamento di questa Corte sul giusto processo.",
               "L'art. 14 d.l. 669/1996 è stato richiamato dalla difesa nella memoria depositata prima dell'udienza pubblica."):
        assert principi.principio(no, rx) == "", no
    # Ritaglio troncato (comincia a metà frase): non è un principio leggibile.
    assert principi.principio("orte ha già chiarito che il termine dell'art. 14 d.l. 669/1996 è condizione di efficacia del "
                              "titolo esecutivo nei confronti", rx, intero=False) == ""
    assert principi.e_controversa("Le Sezioni Unite hanno composto il contrasto sull'art. 14 d.l. 669/1996.")
    # Nella scheda: prima le Sezioni Unite e le più recenti; il campo «principio» letto nel testo intero prevale sul ritaglio.
    vecchia = _pronuncia("700", "ritaglio", ) | {"anno": "2019", "principio": "Va ribadito che il termine dell'art. 14 d.l. 669/1996 per l'esecuzione forzata contro le amministrazioni è dilatorio."}
    unite = _pronuncia("800", "ritaglio") | {"sezione": "U", "anno": "2021", "principio": "Le Sezioni Unite hanno composto il contrasto: va affermato che l'art. 14 d.l. 669/1996 si applica all'esecuzione forzata contro gli enti pubblici non economici."}
    senza = _pronuncia("900", "Il ricorrente espone i fatti e cita l'art. 14 d.l. 669/1996.") | {"principio": ""}
    _passaggi(monkeypatch, {"dl669:14": [vecchia, senza, unite]})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    o, q = s["sezioni"]["orientamenti"]["voci"], s["sezioni"]["questioni"]["voci"]
    assert [v["testo"][:11] for v in o] == ["Va ribadito"] and [v["fonti"][0]["citazione"][-8:] for v in q] == ["800/2025"]
    assert all("ritaglio" not in v["testo"] for v in o + q)
    assert any("900/2025" in x and "principio di diritto" in x for x in s["lacune"])


def test_rilascio_graduale_solo_schede_indicate_con_dicitura(monkeypatch):
    """Rilascio per controlli di qualità (decisione del 09/12/2026): all'avvocato e a Lex le schede che superano i
    controlli, tutte con la dicitura; le escluse sono elencate con il motivo."""
    monkeypatch.setenv("IUSENTRA_CONOSCENZA_RILASCIO", "graduale")
    r = consultazione.rilascio()
    elenco = r["schede"]
    visibili = consultazione.visibili()
    assert visibili and {s["id"] for s in visibili} <= set(elenco)
    assert all(s["rilascio"]["dicitura"] == "Da verificare da parte dell'avvocato" for s in visibili)
    # Ogni scheda attiva è esposta o esclusa con il motivo: nessuna sparisce in silenzio.
    attive = {s["id"] for s in consultazione.schede()}
    assert attive == set(elenco) | set(r["escluse"])
    assert all(x["motivi"] for x in r["escluse"].values())
    # Le dieci schede della prima revisione giuridica conservano voti e note.
    assert elenco["ist-licenziamento"]["voto"] == 4 and "senza" not in elenco["ist-licenziamento"].get("motivi", "")
    assert consultazione.scheda_visibile("ist-esecuzione-contro-pa")["rilascio"]["dicitura"]
    # Tutte le materie hanno schede visibili, comprese quelle che il collaudo in chat aveva trovato scoperte.
    materie = {s["materia"] for s in visibili}
    for m in ("civile ordinario", "famiglia e minori", "successioni", "diritti reali e condominio", "penale",
              "amministrativo", "tributario", "crisi d'impresa e sovraindebitamento", "consumatori", "esecuzione",
              "circolazione stradale", "immigrazione", "privacy", "diritto dell'Unione europea"):
        assert m in materie, m
    catalogo = consultazione.catalogo()
    assert catalogo["totale"] == len(visibili) and catalogo["rilascio"]["schede_in_archivio"] >= catalogo["totale"]
    assert all(x["id"] in elenco for x in consultazione.cerca("ricorso"))
    assert consultazione.scheda_per_regola("pen_abbreviato")["id"] == "ist-abbreviato"
    monkeypatch.setenv("IUSENTRA_CONOSCENZA_RILASCIO", "completo")       # revisione interna: tutte
    assert len(consultazione.visibili()) == len(consultazione.schede()) and consultazione.catalogo()["rilascio"] is None


def test_rilascio_esclude_con_motivo_le_schede_che_non_superano_i_controlli():
    from lex.conoscenza import rilascio

    base = {"id": "ist-x", "stato_ciclo": "attiva", "errori_segnalati": [],
            "fonti": [{"tipo": "norma", "citazione": "art. 1 c.c.", "stato": "vigente", "vigente": True}]}
    ok = lambda s: {"stato": "verificata", "motivi": []}  # noqa: E731
    assert rilascio.motivi_esclusione(base, segnalazioni=[], stato=ok) == []
    senza = {**base, "fonti": [{"tipo": "norma", "citazione": "art. 2 c.c.", "stato": "abrogata", "vigente": False,
                                "stato_biblioteca": "abrogata"}]}
    motivi = rilascio.motivi_esclusione(senza, segnalazioni=[], stato=ok)
    assert any("nessuna norma con testo vigente" in m for m in motivi) and any("abrogata" in m for m in motivi)
    errore = {**base, "errori_segnalati": [{"stato": "corretto_da_ricontrollare"}]}
    assert rilascio.motivi_esclusione(errore, segnalazioni=[], stato=ok)
    lint = [{"categoria": "collegamento_rotto", "descrizione": "regola sparita"}]
    assert "collegamento rotto" in rilascio.motivi_esclusione(base, segnalazioni=lint, stato=ok)[0]
    cambiata = lambda s: {"stato": "da_riesaminare", "motivi": ["fonte cambiata dopo la revisione 3: cc:1"]}  # noqa: E731
    assert rilascio.motivi_esclusione(base, segnalazioni=[], stato=cambiata) == ["fonte cambiata dopo la revisione 3: cc:1"]


def test_rilascio_dichiarato_coincide_con_i_controlli_di_oggi():
    """Il file del rilascio è aggiornato: ricalcolato oggi dà le stesse schede esposte ed escluse."""
    from lex.conoscenza import deposito, rilascio

    oggi = rilascio.calcola(precedente=deposito.rilascio_dichiarato())
    dichiarato = deposito.rilascio_dichiarato()
    assert set(oggi["schede"]) == set(dichiarato["schede"]) and set(oggi["escluse"]) == set(dichiarato["escluse"])


def test_campione_pubblico_impiego_lavoro_locazioni():
    s = consultazione.scheda
    prove = lambda i: {f["citazione"] for v in s(i)["sezioni"]["prove_oneri"]["voci"] for f in v["fonti"]}
    ecc = lambda i: {f["citazione"] for v in s(i)["sezioni"]["eccezioni"]["voci"] for f in v["fonti"]}
    assert "art. 5 l. 604/1966" in prove("ist-licenziamento") and "art. 2964 c.c." in ecc("ist-licenziamento")
    assert {"art. 2948 c.c.", "art. 2935 c.c.", "art. 2943 c.c."} <= ecc("ist-ricorso-dipendente-pubblico")
    assert "art. 2697 c.c." in prove("ist-ricorso-dipendente-pubblico")
    assert {"art. 2948 c.c.", "art. 1455 c.c.", "art. 1460 c.c."} <= ecc("ist-sfratto-morosita")
    assert "art. 665 c.p.c." in prove("ist-sfratto-morosita")
    assert "art. 2113 c.c." in ecc("ist-conciliazione-lavoro")
    # Regole del rito ordinario non entrano nel rito del lavoro né nel pubblico impiego.
    assert "art. 38 c.p.c." not in ecc("ist-ricorso-dipendente-pubblico") and "art. 167 c.p.c." not in ecc("ist-licenziamento")


def test_questione_fuori_tema_scartata_e_contata(monkeypatch):
    from lex.conoscenza.trasversali import pertinente, termini_istituto

    termini = termini_istituto("Esecuzione forzata contro la PA", ("pi_esecuzione_pa",))
    assert pertinente("Secondo la giurisprudenza di questa Corte, l'art. 14 d.l. 669/1996 vieta l'esecuzione forzata "
                      "nei confronti delle amministrazioni prima dei centoventi giorni.", "art. 14 d.l. 669/1996", termini)
    # Norma presente ma tema diverso (nessun termine dell'istituto nella finestra): scartato.
    assert not pertinente("Secondo la giurisprudenza di questa Corte, l'art. 14 d.l. 669/1996 riguarda le scritture "
                          "contabili dell'imprenditore.", "art. 14 d.l. 669/1996", termini)
    _passaggi(monkeypatch, {"dl669:14": [
        _pronuncia("600", "Secondo la giurisprudenza di questa Corte l'art. 14 d.l. 669/1996 riguarda le scritture contabili."),
    ]})
    s = generatore.genera_scheda(_istituto("esecuzione_contro_pa"))
    assert not [v for v in s["sezioni"]["questioni"]["voci"] if v.get("etichetta")]
    assert any(x.startswith("1 passaggi con la motivazione della Corte scartati") for x in s["lacune"])


def test_testo_anteriore_alla_riforma_per_le_cause_pendenti():
    a = consultazione.testo_anteriore("cpc:37")
    assert a["stato"] == "testo anteriore" and a["vigente_al"] == "17/10/2022"
    assert "in qualunque stato e grado del processo" in a["testo"] and "specifico motivo" not in a["testo"]
    assert any("28 febbraio 2023" in x for x in a["decorrenza_letta"])
    nuovo = consultazione.testo_anteriore("cpc:171ter")
    assert nuovo["stato"].startswith("assente al 17/10/2022") and not nuovo["testo"]
    f = next(f for f in consultazione.scheda("ist-comparsa")["fonti"] if f["chiave"] == "cpc:167")
    assert f["testo_anteriore"]["vigente_al"] == "17/10/2022" and f["testo_anteriore"]["url"].endswith("!vig=2022-10-17")


# ------------------------------------------------------------------ testo applicabile alla data della causa
def test_testo_applicabile_secondo_la_decorrenza_letta():
    from datetime import date

    from lex.conoscenza.applicabile import testo_applicabile

    vecchia = testo_applicabile("cpc:167", date(2022, 5, 10))
    assert vecchia["versione"] == "anteriore" and "28/02/2023" in vecchia["motivo"]
    assert testo_applicabile("cpc:167", "2023-02-28")["versione"] == "anteriore"  # pendente il 28/02/2023
    assert testo_applicabile("cpc:167", "2023-03-01")["versione"] == "vigente"
    ignota = testo_applicabile("cpc:167", None)
    assert ignota["versione"] == "entrambe" and ignota["testo_anteriore"] and ignota["testo_vigente"]
    # Decorrenze diverse nella nota (impugnazioni): mai una scelta automatica.
    assert testo_applicabile("cpc:437", date(2022, 5, 10))["versione"] == "entrambe"
    # Articolo introdotto dalla riforma: per le cause anteriori non si applica.
    nuovo = testo_applicabile("cpc:171ter", date(2022, 5, 10))
    assert nuovo["versione"] == "anteriore" and "introdotto dalla riforma" in nuovo["motivo"]
    assert testo_applicabile("cc:2697", date(2022, 5, 10))["versione"] == "vigente"


def test_data_di_instaurazione_dalle_letture():
    """Nomi reali dell'archivio delle letture (campione di 5 fascicoli dell'8080): «data_deposito_ricorso» (metadato
    del fascicolo) e «deposito» con il contesto dell'atto introduttivo; «data_notifica_citazione» nell'anagrafica."""
    from types import SimpleNamespace as F

    from lex.conoscenza.applicabile import data_instaurazione

    certa = data_instaurazione([F(campo="data_deposito_ricorso", valore="2023-06-19", verifica="verificata", contesto="")])
    assert certa["certa"] and certa["data"] == "2023-06-19" and certa["campo"] == "data_deposito_ricorso"
    # Deposito generico: conta solo se il contesto è quello dell'atto introduttivo.
    sentenza = F(campo="deposito", valore="2023-05-31", verifica="verificata",
                 contesto="RAGIONI DELLA DECISIONE 1.-Con ricorso depositato in data 31.05.2023 l'odierno ricorrente")
    assert data_instaurazione([sentenza])["data"] == "2023-05-31"
    # «Atto principale» del PolisWeb è anche la memoria della controparte: non data l'instaurazione.
    memoria = F(campo="deposito", valore="2024-03-13", verifica="verificata",
                contesto="Depositante: BIANCO ANNA; Tipologia: Atto principale; Data deposito: 13-03-2024")
    assert data_instaurazione([sentenza, memoria])["data"] == "2023-05-31"
    notificato = F(campo="deposito", valore="2025-11-18", verifica="verificata",
                   contesto="Relativi al deposito telematico inviato in data 18/11/2025: - Ricorso (originale notificato).pdf - Relata di notifica.")
    assert not data_instaurazione([notificato])["certa"]
    assert "nessuna data" in data_instaurazione([notificato])["motivo"]
    # Letta ma solo plausibile: incerta, con la data letta dichiarata.
    plausibile = F(campo="deposito", valore="2025-01-23", verifica="plausibile",
                   contesto="assegna la causa introdotta con il ricorso depositato in data 23/01/2025 e iscritta a ruolo in data 23/01/2025")
    incerta = data_instaurazione([plausibile])
    assert not incerta["certa"] and incerta["data_letta"] == "2025-01-23" and "non ancora verificata" in incerta["motivo"]
    diverse = data_instaurazione([F(campo="data_deposito_ricorso", valore="2022-11-03", verifica="verificata", contesto=""),
                                  F(campo="data_deposito_ricorso", valore="2023-04-01", verifica="corretta", contesto="")])
    assert not diverse["certa"] and "diverse" in diverse["motivo"]
    assert not data_instaurazione([F(campo="data_deposito_ricorso", valore="2022-11-03", verifica="respinta", contesto="")])["certa"]
    citazione = data_instaurazione([], F(data_notifica_citazione="2022-12-01"))
    assert citazione["certa"] and citazione["campo"] == "data_notifica_citazione"


def test_questione_giudicato_implicito_dalle_pronunce_lette():
    s = consultazione.scheda("ist-ricorso-dipendente-pubblico")
    q = [v for v in s["sezioni"]["questioni"]["voci"] if v.get("etichetta", "").startswith("Giudicato implicito")]
    assert q and all("giudicat" in v["testo"].lower() and v["fonti"][0]["citazione"].startswith("Corte di Cassazione")
                     for v in q)
    assert all("nessuna prevalenza" in v["orientamento"] for v in q)


# ------------------------------------------------------------------ controllo della wiki (lint)
def test_lint_sui_record_pubblicati_e_pulito():
    from lex.conoscenza.lint import controlla

    r = controlla(viste=deposito.VISTE)
    assert r["schede"] >= 150 and r["segnalazioni"] == [], r["segnalazioni"][:5]


def test_lint_trova_gli_errori_introdotti(tmp_path):
    import copy
    from datetime import datetime

    from lex.conoscenza.lint import controlla, registra

    dati = copy.deepcopy(deposito.leggi_archivio())
    s = dati["schede"]
    s["ist-carta-docente"]["fonti"] = [f for f in s["ist-carta-docente"]["fonti"] if f["tipo"] != "norma"]
    abrogata = generatore.fonte_norma("dlgs546:17bis")
    s["ist-ricorso-tributario"]["fonti"].append(dict(abrogata, stato_biblioteca="abrogato"))
    s["ist-licenziamento"]["strumenti"].append({"tipo": "modello_atto", "id": "NON_ESISTE", "titolo": "Modello sparito", "collegamento": ""})
    s["ist-licenziamento"]["fonti"].append({"tipo": "norma", "chiave": "cc:9999", "citazione": "art. 9999 c.c.", "versione": "x"})
    s["ist-tfr"]["dipendenze"] = {**s["ist-tfr"]["dipendenze"], "norma:cc:2948": "vecchia"}
    s["ist-tfr"]["da_riesaminare_dal"] = "2026-09-01T03:00:00+02:00"
    archivio = tmp_path / "schede.json"
    archivio.write_text(json.dumps(dati, ensure_ascii=False), encoding="utf-8")
    r = controlla(archivio=archivio, adesso=datetime.fromisoformat("2026-11-24T04:00:00+01:00"))
    per = {(x["categoria"], x["scheda"], x["oggetto"]) for x in r["segnalazioni"]}
    assert ("senza_fonti", "ist-carta-docente", "fonti") in per
    assert ("norma_abrogata", "ist-ricorso-tributario", "dlgs546:17bis") in per
    assert ("collegamento_rotto", "ist-licenziamento", "modello_atto:NON_ESISTE") in per
    assert ("collegamento_rotto", "ist-licenziamento", "norma:cc:9999") in per
    assert ("riesame_scaduto", "ist-tfr", "stato") in per
    # ID stabile: la stessa segnalazione resta la stessa al giro successivo.
    assert {x["id"] for x in controlla(archivio=archivio, adesso=datetime.fromisoformat("2026-11-25T04:00:00+01:00"))["segnalazioni"]} \
        == {x["id"] for x in r["segnalazioni"]}
    registro = tmp_path / "registro.jsonl"
    registra(r, registro=registro, ora="2026-11-24T04:00:00+01:00")
    ev = deposito.leggi_registro(registro)[-1]
    assert ev["operazione"] == "lint" and ev["senza_fonti"] == 1 and ev["segnalazioni"]
    # Nessuna correzione automatica: l'archivio non è stato toccato.
    assert json.loads(archivio.read_text(encoding="utf-8")) == dati


# ------------------------------------------------------------------ riconvalida notturna
def test_riconvalida_notturna_rigenera_solo_le_schede_con_fonti_cambiate(tmp_path, monkeypatch):
    from lex.conoscenza import notturno
    from lex.harness import norme as h

    cartella = tmp_path / "conoscenza"
    primo = notturno.riconvalida_notturna(cartella, ora="2026-11-24T04:50:00+01:00")
    assert primo["ok"] and primo["ripartita_dal_prodotto"] and primo["rigenerate"] == [] and primo["schede"] >= 150
    assert notturno.percorsi_attivi(cartella)[0] == cartella / "schede_istituto.json"
    # Il testo vigente dell'art. 14 d.l. 669/1996 cambia: solo le schede che lo citano si rigenerano.
    originale = h.testo_norma

    def cambiato(chiave):
        t = originale(chiave)
        return t if t is None or chiave != "dl669:14" else h.TestoNorma(t.chiave, t.citazione, t.testo + " Comma nuovo.",
                                                                         t.url, t.aggiornamento, t.vigente, t.origine)

    monkeypatch.setattr(h, "testo_norma", cambiato)
    secondo = notturno.riconvalida_notturna(cartella, ora="2026-11-25T04:50:00+01:00")
    usano = {s["id"] for s in deposito.leggi_archivio(cartella / "schede_istituto.json")["schede"].values()
             if "norma:dl669:14" in s["dipendenze"]}
    assert set(secondo["rigenerate"]) == usano and "ist-esecuzione-contro-pa" in usano
    rec = deposito.leggi_archivio(cartella / "schede_istituto.json")["schede"]["ist-esecuzione-contro-pa"]
    assert rec["revisione"] >= 2 and rec["storia"][-1]["motivo"].startswith("fonti cambiate: norma:dl669:14")
    eventi = deposito.leggi_registro(cartella / "registro_conoscenza.jsonl")
    assert [e["operazione"] for e in eventi[-2:]] == ["controllo", "lint"]
    assert any(e["operazione"] == "aggiornamento" and e["scheda"] == "ist-esecuzione-contro-pa" for e in eventi)
    # I record del prodotto non si toccano; la notte dopo, con la fonte invariata, non si rigenera nulla.
    prodotto = deposito.leggi_archivio()["schede"]["ist-esecuzione-contro-pa"]
    assert prodotto["impronta"] != rec["impronta"]
    assert notturno.riconvalida_notturna(cartella, ora="2026-11-26T04:50:00+01:00")["rigenerate"] == []


def test_procedure_guidate_collegate_nei_due_sensi():
    s = consultazione.scheda("ist-licenziamento")
    proc = [x for x in s["strumenti"] if x["tipo"] == "procedura_guidata"]
    assert proc == [{"tipo": "procedura_guidata", "id": "impugnazione_licenziamento",
                     "titolo": "Procedura guidata: Impugnazione del licenziamento",
                     "collegamento": "/legal-skills/percorsi?percorso=impugnazione_licenziamento"}]
    assert [x["id"] for x in consultazione.schede_per_procedura("sinistro_rc_auto")] == ["ist-negoziazione-sinistri", "ist-sinistro-stradale"] \
        or {x["id"] for x in consultazione.schede_per_procedura("sinistro_rc_auto")} == {"ist-negoziazione-sinistri", "ist-sinistro-stradale"}
    from lex.legal_skills.prompt_library.pathways import get_pathway_catalog

    collegate = {p.percorso_id for p in get_pathway_catalog().percorsi() if consultazione.schede_per_procedura(p.percorso_id)}
    assert len(collegate) == 10


def test_istituto_data_breach_con_norme_vigenti_e_procedura():
    s = consultazione.scheda("ist-data-breach")
    assert s["materia"] == "privacy" and {f["chiave"] for f in s["fonti"]} >= {"gdpr:4", "gdpr:33", "gdpr:34"}
    termini = " ".join(v["testo"] for v in s["sezioni"]["termini"]["voci"])
    assert "72 ore" in termini and "motivi del ritardo" in termini
    for sezione, contenuto in s["sezioni"].items():
        for voce in contenuto["voci"]:
            if sezione == "documenti" and voce["verifica"].startswith("dato da raccogliere"):
                assert not voce["fonti"]
                continue
            assert voce["verifica"].startswith(("ancora", "frase esatta"))
            assert voce["fonti"]
    assert [x["id"] for x in s["strumenti"] if x["tipo"] == "procedura_guidata"] == ["violazione_dati_personali"]
    assert [x["id"] for x in consultazione.schede_per_procedura("violazione_dati_personali")] == ["ist-data-breach"]


def test_data_instaurazione_campi_del_lettore_priorita_e_numero_di_ruolo():
    from types import SimpleNamespace as F

    from lex.conoscenza.applicabile import applicabilita_scheda, data_instaurazione, periodo_da_ruolo

    def fatto(campo, valore, verifica="verificata", contesto=""):
        return F(campo=campo, valore=valore, verifica=verifica, contesto=contesto)

    # Ricorso: prima il deposito, poi l'iscrizione a ruolo (7E2736A4 e 5BEF516E nella prova del lettore).
    r = data_instaurazione([fatto("data_iscrizione_ruolo", "2025-01-23"), fatto("data_deposito_ricorso", "2025-01-23")])
    assert r["certa"] and r["campo"] == "data_deposito_ricorso" and r["data"] == "2025-01-23"
    r = data_instaurazione([fatto("data_iscrizione_ruolo", "2023-05-31")])
    assert r["certa"] and r["campo"] == "data_iscrizione_ruolo" and "iscrizione a ruolo" in r["motivo"]
    # Citazione: vale la notifica, anche se c'è un'iscrizione a ruolo successiva.
    r = data_instaurazione([fatto("data_notifica_citazione", "2023-02-20"), fatto("data_iscrizione_ruolo", "2023-03-10")])
    assert r["certa"] and r["campo"] == "data_notifica_citazione" and r["data"] == "2023-02-20"
    # Numero di ruolo: ≥ 2024 basta per «dopo», ≤ 2022 per «prima», il 2023 no.
    assert periodo_da_ruolo({2024})["periodo"] == "dopo" and periodo_da_ruolo({2021})["periodo"] == "prima"
    assert periodo_da_ruolo({2023})["periodo"] == "" and periodo_da_ruolo({2022, 2024})["periodo"] == ""
    solo_rg = data_instaurazione([fatto("numero_ruolo", "13289/2025"), fatto("data_deposito_ricorso", "2025-11-03", "plausibile")])
    assert not solo_rg["certa"] and solo_rg["periodo"] == "dopo" and "numero di ruolo del 2025" in solo_rg["motivo"]
    ambiguo = data_instaurazione([fatto("numero_ruolo", "1654/2023")])
    assert ambiguo["periodo"] == "" and "2023" in ambiguo["motivo"]
    scheda = consultazione.scheda("ist-comparsa")
    dopo = applicabilita_scheda(scheda, solo_rg)["cpc:167"]
    assert dopo["versione"] == "vigente" and dopo["motivo"].startswith("numero di ruolo del 2025")
    prima = applicabilita_scheda(scheda, data_instaurazione([fatto("numero_ruolo", "4593/2022")]))["cpc:167"]
    assert prima["versione"] == "anteriore"
    assert applicabilita_scheda(scheda, ambiguo)["cpc:167"]["versione"] == "entrambe"


# ------------------------------------------------------------------------------------------------ seconda revisione
def _voci(ident: str, sezione: str | None = None) -> list[str]:
    s = consultazione.scheda(ident)
    return [v["testo"] for k, z in s["sezioni"].items() if sezione in (None, k) for v in z["voci"]]


def test_illegittimita_costituzionale_solo_sul_comma_colpito():
    """Seconda revisione, punto 7: la regola vale per il comma colpito, mai per tutto l'articolo."""
    from lex.conoscenza import correzioni

    # Art. 1 l. 107/2015: le sentenze colpiscono i commi 153, 181 e 110; la carta del docente è al comma 121 (punto 4).
    carta = _voci("ist-carta-docente")
    assert not any("251/2017" in t or "284/2016" in t or "L'articolo non si applica" in t for t in carta)
    assert not correzioni.riguarda({"commi": ["110"]}, {"121"}) and correzioni.riguarda({"commi": ["110"]}, set())
    assert correzioni.riguarda({"commi": []}, {"121"})
    # «L'articolo non si applica» solo se la sentenza colpisce l'articolo intero.
    intere = {k for k in ("cc:274", "cc:592", "cc:781") if correzioni.illegittimo_per_intero(k)}
    assert intere == {"cc:274", "cc:592", "cc:781"}
    assert not correzioni.illegittimo_per_intero("cp:503") and not correzioni.illegittimo_per_intero("l107:1")
    for s in consultazione.schede():
        for z in s["sezioni"].values():
            for v in z["voci"]:
                if "L'articolo non si applica" in v["testo"]:
                    assert "dell'intero articolo" in v["testo"], s["id"]
    # Una pronuncia su un testo poi riscritto non è regola attuale (causa C): mediazione obbligatoria, art. 201 cod. strada.
    assert all(x["storica"] for x in correzioni.pronunce("dlgs28:5"))
    assert correzioni.pronunce("dlgs285:201")[0]["storica"] and not correzioni.pronunce("l604:6")[0]["storica"]
    assert not any("272/2012 ha dichiarato" in t for t in _voci("ist-mediazione") + _voci("ist-delibera-condominio"))
    assert any("272/2012 riguarda un testo anteriore" in x for x in consultazione.scheda("ist-mediazione")["lacune"])


def test_dieci_schede_del_rilascio_regole_della_seconda_revisione():
    # Punto 1: art. 6 l. 604/1966 con Corte cost. 212/2020 e 111/2025, fra i termini.
    for ident in ("ist-licenziamento", "ist-ricorso-414"):
        termini = " ".join(_voci(ident, "termini"))
        assert "ricorso cautelare anteriore alla causa" in termini and "212/2020" in termini
        assert "duecentoquaranta giorni" in termini and "111/2025" in termini
        assert "sessanta giorni dal rifiuto o dal mancato accordo" in termini
    # Punto 2: la prescrizione delle retribuzioni non decorre durante il rapporto di lavoro privato.
    for ident in ("ist-ricorso-414", "ist-differenze-retributive", "ist-di-retribuzioni"):
        assert any("non decorre durante il rapporto di lavoro" in t and "63/1966" in t for t in _voci(ident, "termini"))
        assert not any(t.startswith("La prescrizione decorre dal giorno in cui il diritto può essere fatto valere")
                       for t in _voci(ident))
    assert not any("63/1966" in t for t in _voci("ist-sfratto-morosita"))     # canoni: la regola sulle retribuzioni non entra
    # Punto 3: niente competenza per valore né giudice di pace nei crediti di lavoro; opposizione con ricorso depositato.
    for ident in ("ist-di-retribuzioni", "ist-tfr"):
        tutte = _voci(ident)
        assert not any("giudice competente per valore" in t or "giudice di pace o il tribunale" in t for t in tutte)
        assert any("sempre al tribunale in funzione di giudice del lavoro" in t for t in _voci(ident, "giudice_rito"))
        assert any("ricorso, che va depositato in cancelleria entro i quaranta giorni" in t for t in _voci(ident, "termini"))
    # Punto 5: foro esclusivo per gli enti previdenziali e giudice dell'ottemperanza per le sentenze del TAR.
    giudice = " ".join(_voci("ist-esecuzione-contro-pa", "giudice_rito"))
    assert "INPS, INAIL" in giudice and "improcedibilità rilevabile d'ufficio" in giudice and "salvo quanto disposto dalle leggi speciali" in giudice
    assert "al giudice che ha emesso il provvedimento" in giudice
    assert any("perde efficacia se entro un anno" in t for t in _voci("ist-esecuzione-contro-pa", "termini"))
    # Punto 6: diciotto mesi e nove anni per alberghi e teatri.
    rimedi = " ".join(_voci("ist-sfratto-finita-locazione", "rimedi"))
    assert "alberghiere o teatrali" in rimedi and "diciotto mesi prima" in rimedi and "nove anni in nove anni" in rimedi


def test_sospensione_feriale_letta_dal_motore_dei_termini():
    """Seconda revisione, n. 16 e n. 135: il reclamo cautelare e il ricorso al prefetto non sono sospesi in agosto."""
    assert generatore._sospensione_dal_motore("CIV_RECLAMO_CAUTELARE_669_TERDECIES") is False
    assert generatore._sospensione_dal_motore("CDS_RICORSO_PREFETTO_60GG") is False
    assert generatore._sospensione_dal_motore("CIV_APPELLO_BREVE") is True and generatore._sospensione_dal_motore("") is None
    for ident in ("ist-reclamo-cautelare", "ist-ricorso-prefetto"):
        calcoli = [v for v in consultazione.scheda(ident)["sezioni"]["termini"]["voci"] if v.get("calcolo")]
        assert calcoli and all(v["calcolo"]["sospensione_feriale"] is False and "(senza sospensione feriale)" in v["testo"]
                               for v in calcoli)
    for s in consultazione.schede():
        for v in s["sezioni"]["termini"]["voci"]:
            c = v.get("calcolo")
            if c and c["sospensione_feriale"] is True:
                assert generatore._sospensione_dal_motore(c["modello_motore"]) is True, s["id"]


def test_presentazione_delle_schede_del_rilascio(monkeypatch):
    """Seconda revisione, punti 8-10: dicitura visibile, prassi nascosta, niente segnaposto, decadenza fra i termini."""
    monkeypatch.setenv("IUSENTRA_CONOSCENZA_RILASCIO", "graduale")
    for s in consultazione.visibili():
        assert "prassi" not in s["sezioni"] and s["rilascio"]["dicitura"]
        pagina = deposito.pagina_scheda(consultazione.scheda(s["id"]))
        assert "Da verificare da parte dell'avvocato" in pagina.split("**Sintesi.**")[0] and "## Prassi" not in pagina
        assert "da completare]" not in pagina
    # Chi non è stato riletto da un giurista lo dice; le schede della revisione giuridica conservano la loro nota.
    non_riletta = deposito.pagina_scheda(consultazione.scheda("ist-tfr"))
    assert "non ancora riletta da un giurista" in non_riletta.split("**Sintesi.**")[0]
    riletta = deposito.pagina_scheda(consultazione.scheda("ist-licenziamento"))
    assert "corretta dopo la revisione giuridica" in riletta.split("**Sintesi.**")[0]
    assert not any("da completare]" in v["testo"] for s in consultazione.schede() for z in s["sezioni"].values() for v in z["voci"])
    termini = _voci("ist-ricorso-442", "termini")
    assert termini[0].startswith("Decadenza:") and not any(t.startswith("Decadenza:") for t in _voci("ist-ricorso-442", "rimedi"))


def test_niente_norme_di_competenza_scelte_per_una_parola_del_nome():
    """Seconda revisione, causa A: la «disciplina speciale: l'art. X nomina l'istituto» è spenta."""
    for s in consultazione.schede():
        for z in s["sezioni"].values():
            assert not any(v.get("etichetta") == "Disciplina speciale" or "nomina l'istituto" in v.get("provenienza", "")
                           for v in z["voci"]), s["id"]
    # I giudici sbagliati trovati dal valutatore non ci sono più: la sezione resta «da completare» e lo dichiara.
    for ident in ("ist-responsabilita-amministratori", "ist-dlgs165-rapporto-di-lavoro", "ist-privacy-tutela-giurisdizionale"):
        g = consultazione.scheda(ident)["sezioni"]["giudice_rito"]
        assert g["stato"] == "mancante" and g["motivo"].startswith("da completare"), ident
        assert consultazione.scheda(ident)["stato_verifica"] == "lacune"


def test_niente_calcoli_automatici_della_pena_nelle_pagine_penali():
    """Seconda revisione, causa B: pena, prescrizione, competenza e rito dei reati non si calcolano dal testo."""
    for s in consultazione.schede():
        for z in s["sezioni"].values():
            assert not any("calcolo dal testo" in v.get("provenienza", "") or "pena solo pecuniaria" in v["testo"]
                           or "pena massima di" in v["testo"] for v in z["voci"]), s["id"]
    s = consultazione.scheda("ist-cp-delitti-contro-l-economia-pubblica")     # art. 499 c.p.: reclusione da tre a dodici anni
    assert s["stato_verifica"] == "lacune" and s["sezioni"]["termini"]["stato"] == "mancante"
    # Giudice e rito: solo l'articolo che la legge nomina (art. 512-bis); per l'art. 499 nessuna voce, lacuna dichiarata.
    assert not any("art. 499" in v["testo"] for v in s["sezioni"]["giudice_rito"]["voci"])
    assert any(x.startswith("Sezione incompleta") for x in s["lacune"])
    assert any("non sono calcolate in automatico" in x for x in s["lacune"])


def test_terza_revisione_punti_del_rilascio():
    # Crediti previdenziali: interessi e rivalutazione non si cumulano (art. 16, comma 6, l. 412/1991).
    rimedi = " ".join(_voci("ist-ricorso-442", "rimedi"))
    assert "non si cumulano" in rimedi and "art. 16, comma 6, l. 412/1991" in rimedi
    assert not any("ha dichiarato «" in t and ("156/1991" in t or "196/1993" in t) for t in _voci("ist-ricorso-442"))
    assert any("445-bis" in t and "sei mesi" in t for t in _voci("ist-ricorso-442", "eccezioni"))
    # Corte cost. 137/1984 sull'art. 648, secondo comma, c.p.c. vale ancora: non è «testo anteriore».
    s = consultazione.scheda("ist-di-retribuzioni")
    assert not any("137/1984 riguarda un testo anteriore" in x for x in s["lacune"])


def test_testo_anteriore_solo_se_e_cambiato_lo_stesso_comma():
    """Terza revisione, causa C-bis: una modifica di un altro comma non rende «storica» la sentenza."""
    from lex.conoscenza import correzioni

    def storica(chiave, numero):
        return next(x["storica"] for x in correzioni._pronunce()[chiave] if x["estremi"].endswith(numero))

    for chiave, numero in (("cpc:648", "137/1984"), ("cpc:668", "89/1972"), ("cpc:696bis", "222/2023"), ("cc:2751bis", "326/1983"),
                           ("l742:1", "49/1990"), ("cpp:34", "496/1990"), ("l604:6", "212/2020")):
        assert not storica(chiave, numero), (chiave, numero)
    for chiave, numero in (("dlgs28:5", "272/2012"), ("dlgs285:201", "198/1996"), ("dlgs285:120", "354/1998"), ("cc:278", "494/2002"),
                           ("dlgs285:130", "251/2001"), ("dlgs285:126bis", "27/2005")):
        assert storica(chiave, numero), (chiave, numero)
    assert not any("riguarda un testo anteriore" in x and ("137/1984" in x or "89/1972" in x or "222/2023" in x or "49/1990" in x)
                   for s in consultazione.schede() for x in s["lacune"])
    assert any("89/1972" in t for t in _voci("ist-sfratto-morosita"))


def test_modifiche_non_ancora_in_vigore_non_date_per_vigenti():
    """Terza revisione, causa F: l'art. 27 d.lgs. 116/2017 entra in vigore il 31 ottobre 2027 (art. 32, comma 3)."""
    from datetime import date

    from lex.conoscenza import non_in_vigore

    assert non_in_vigore.attive(date(2026, 11, 26)) and not non_in_vigore.attive(date(2027, 10, 31))
    assert non_in_vigore.dice_il_testo_futuro("cc:485", "può ottenere dal giudice di pace del luogo una proroga", date(2026, 11, 26))
    assert non_in_vigore.dice_il_testo_futuro("dispattcc:64", "Contro il provvedimento del giudice di pace può essere proposto "
                                              "reclamo in tribunale entro dieci giorni dalla notificazione", date(2026, 11, 26))
    assert non_in_vigore.dice_il_testo_futuro("dispattcc:79", "Il giudice di pace provvede con decreto, sentito il creditore.",
                                              date(2026, 11, 26))
    assert len(non_in_vigore.modifiche("cpc:765", date(2026, 11, 26))) == 2
    assert not non_in_vigore.dice_il_testo_futuro("cc:485", "può ottenere dal giudice di pace una proroga", date(2027, 11, 1))
    assert not non_in_vigore.dice_il_testo_futuro("cc:485", "deve fare l'inventario entro tre mesi", date(2026, 11, 26))
    if not non_in_vigore.attive():
        return
    # Nessuna voce tratta da un articolo toccato riporta le parole future; al loro posto la regola di oggi.
    for s in consultazione.schede():
        for z in s["sezioni"].values():
            for v in z["voci"]:
                if v.get("etichetta") in (non_in_vigore.ETICHETTA, "Regola dell'istituto (revisione giuridica)"):
                    continue
                for f in v["fonti"]:
                    if f.get("tipo") == "norma":
                        assert not non_in_vigore.dice_il_testo_futuro(f["chiave"], v["testo"]), (s["id"], f["chiave"])
    giudice = _voci("ist-cc-beneficio-d-inventario", "giudice_rito")
    assert any("oggi «tribunale», dal 31 ottobre 2027 «giudice di pace»" in t for t in giudice)
    assert not any("dal giudice di pace del luogo in cui si è aperta la successione una proroga" in t
                   for t in _voci("ist-cc-beneficio-d-inventario"))


def test_terza_revisione_errori_pieni_e_ancora_presenti():
    alcol = _voci("ist-dlgs285-guida-sotto-l-influenza-dell-alcool", "presupposti")
    assert any(t.startswith("Lettera a)") and "da tre a sei mesi" in t for t in alcol)
    assert any(t.startswith("Lettera b)") and "da sei mesi a un anno" in t for t in alcol)
    assert any(t.startswith("Lettera c)") and "da uno a due anni" in t for t in alcol)
    assert not any("da tre a sei mesi; b)" in t or "ad un anno; c)" in t for t in alcol)        # frasi tagliate fra due lettere
    depositi = consultazione.scheda("ist-cc-depositi-bancari")
    assert any("triplo dell'assegno sociale" in t for t in _voci("ist-cc-depositi-bancari", "eccezioni"))
    assert not any("assoggettabili a espropriazione forzata" in v["testo"] for v in depositi["sezioni"]["orientamenti"]["voci"])
    assert any("comincia dalla data dell'atto interruttivo" in t for t in _voci("ist-cc-interruzione-della-prescrizione", "termini"))
    minori = _voci("ist-cpc-disposizioni-relative-a-minori-interdetti-e-inabilitati", "giudice_rito")
    assert minori and minori[0].startswith("Vendita dei beni del minore o dell'interdetto: oggi autorizza il giudice tutelare")
    permesso = consultazione.scheda("ist-permesso-soggiorno")
    assert permesso["sintesi"].startswith("Diniego, revoca o mancato rinnovo del permesso di soggiorno: ricorso al TAR")
    assert not any(t.startswith("Il TAR non è il giudice di questi provvedimenti") for t in _voci("ist-permesso-soggiorno"))
    correzione = consultazione.scheda("ist-cpc-correzione-delle-sentenze-e-delle-ordinanze")
    assert any("anche se appellate" in t and "335/2004" in t for t in _voci(correzione["id"], "presupposti"))
    assert not any("solo se contro le prime non sia stato proposto appello" in v["testo"]
                   for v in correzione["sezioni"]["orientamenti"]["voci"])


def test_opposizione_a_decreto_ingiuntivo_con_l_atto_introduttivo_del_rito():
    """Terza revisione, punto 7: art. 645 c.p.c. dopo il d.lgs. 164/2024 («atto introduttivo», non la sola citazione)."""
    from lex.harness.norme import contiene

    assert contiene("cpc:645", "L'atto introduttivo e' notificato al ricorrente")
    assert contiene("cpc:645", "il giudizio si svolge secondo le norme del processo di cognizione davanti al giudice adito")
    for ident in ("ist-opposizione-di", "ist-provvisoria-esecuzione", "ist-opposizione-tardiva-di"):
        s = consultazione.scheda(ident)
        testo = s["sintesi"] + " " + " ".join(_voci(ident))
        assert "con atto di citazione" not in testo and "atto di citazione in opposizione" not in testo, ident
        assert "rito del lavoro" in testo and "ricorso" in testo, ident


def test_scheda_con_errore_segnalato_non_e_verificata():
    """Terza revisione, punto 5 del giudizio: «verificata» non può stare su una scheda con un errore segnalato."""
    segnalate = generatore.errori_segnalati()
    assert len(segnalate) >= 25
    for ident, errori in segnalate.items():
        s = consultazione.scheda(ident)
        if s is None or s.get("stato_ciclo") == "ritirata" or all(e["stato"] == "ricontrollato" for e in errori):
            continue
        assert s["stato_verifica"] == "lacune", ident
        assert any(x.startswith("Errore segnalato dalla revisione giuridica") for x in s["lacune"]), ident
    # Corretto ma non ancora riletto dal valutatore: resta «con lacune» e lo dichiara.
    for ident, errori in segnalate.items():
        if any(e["stato"] == "corretto_da_ricontrollare" for e in errori) and consultazione.scheda(ident):
            assert any("non ancora ricontrollato" in x for x in consultazione.scheda(ident)["lacune"]), ident
    # Un errore ricontrollato dal valutatore non blocca più: la scheda non lo riporta fra le lacune.
    assert all(e["stato"] == "ricontrollato" for e in segnalate["ist-opposizione-di"])
    assert not any(x.startswith("Errore segnalato dalla revisione giuridica")
                   for x in consultazione.scheda("ist-opposizione-di")["lacune"])


def test_lotto_1_dodici_errori_aperti_corretti_sul_testo_vigente():
    def ha(ident, sezione, *parole):
        testi = _voci(ident, sezione)
        assert any(all(p in t for p in parole) for t in testi), (ident, sezione, parole)

    ha("ist-ricorso-tar", "termini", "non si applica al procedimento cautelare", "appello cautelare")
    ha("ist-ricorso-700", "giudice_rito", "giudice di pace", "al tribunale")
    ha("ist-garanzia-conformita", "termini", "Beni usati", "non inferiore a un anno")
    ha("ist-pignoramento-immobiliare", "termini", "quarantacinque giorni", "inefficacia del pignoramento")
    assert not any("antinomia" in t for t in _voci("ist-pignoramento-immobiliare", "orientamenti"))
    ha("ist-cc-tirocinio", "eccezioni", "vale anche per gli apprendisti", "169/1973")
    assert not any("La formulazione dell'art. 10 della legge n. 604" in t for t in _voci("ist-cc-tirocinio"))
    ha("ist-cc-affitto-di-fondi-rustici", "termini", "quindici anni", "almeno un anno prima della scadenza")
    ha("ist-cc-affitto-di-fondi-rustici", "giudice_rito", "sezioni specializzate agrarie", "rito del lavoro")
    ha("ist-cc-locazione-disposizioni-generali", "presupposti", "quattro anni", "sei anni")
    assert not any("254/2006" in t for t in _voci("ist-cc-associazioni-e-delle-fondazioni"))
    ha("ist-cpc-controversie-in-materia-di-previdenza-e-di-assistenza-obbligatorie", "termini", "sei mesi", "445-bis")
    ha("ist-cpc-controversie-in-materia-di-previdenza-e-di-assistenza-obbligatorie", "termini", "tre anni", "un anno")
    ha("ist-cpp-provvedimenti-sulla-giurisdizione-e-sulla-competenza", "termini", "udienza predibattimentale", "precluse")
    ha("ist-mediazione", "presupposti", "condizione di procedibilità", "condominio")
    assert not any(t.startswith("Mediazione: la domanda non rientra fra le materie") for t in _voci("ist-mediazione"))
    ha("ist-ordinanza-ingiunzione", "giudice_rito", "codice della strada", "resta il giudice di pace")
    # Le norme aggiunte al registro: l. 203/1982 da Normattiva, art. 10 l. 604/1966 e art. 11 d.lgs. 150/2011 dalla biblioteca.
    from lex.harness.norme import contiene

    assert contiene("l203:1", "hanno la durata minima di quindici anni") and contiene("dlgs150:11", "sezioni specializzate agrarie")


def test_lotto_2_penale_procedibilita_e_competenza_solo_con_fonte_certa():
    from lex.conoscenza import penale

    nominati = penale.competenze_nominate()
    # Elenchi letti alla lettera, con le loro limitazioni; gli intervalli non si leggono.
    assert any(g.startswith("competenza del giudice di pace") and "limitatamente alle fattispecie perseguibili a querela" in a
               for _n, a, g, _s in nominati["cp:590"])
    assert [a for _n, a, _g, _s in nominati["cp:635"]] == ["635, primo comma", "635, terzo ((e quarto)) comma"]
    assert nominati["cp:564"][0][1] == "564" and "cp:600bis" not in nominati and "cp:499" not in nominati
    assert any(g.startswith("corte di assise") for _n, _a, g, _s in nominati["cp:584"])
    # Procedibilità: la frase dell'articolo; se la frase porta la pena resta solo l'inciso sulla querela.
    frasi = penale.frasi_procedibilita("cp:646")
    assert frasi and all("reclusione" not in leggibile and "lire" not in leggibile for _a, leggibile, _t in frasi)
    assert any(t for _a, _l, t in penale.frasi_procedibilita("cp:612bis"))          # termine proprio di sei mesi
    liberta = consultazione.scheda("ist-cp-delitti-contro-la-liberta-personale")
    presupposti = " ".join(v["testo"] for v in liberta["sezioni"]["presupposti"]["voci"])
    assert "art. 605 c.p.: Nell'ipotesi prevista dal primo comma, il delitto è punibile a querela" in presupposti
    termini = " ".join(v["testo"] for v in liberta["sezioni"]["termini"]["voci"])
    assert "dodici mesi" in termini and "entro tre mesi dal giorno della notizia del fatto" in termini
    assert "art. 609-septies" not in next(v["testo"] for v in liberta["sezioni"]["termini"]["voci"] if v["testo"].startswith("Querela ("))
    assert liberta["stato_verifica"] == "lacune" and any(x.startswith("Sezione incompleta") for x in liberta["lacune"])
    # Nessuna pena calcolata, nessuna voce con la pena copiata da un testo che può non essere aggiornato.
    for s in consultazione.schede():
        if s["materia"] == "penale":
            assert not any(v.get("etichetta") == penale.ETICHETTA_PROCEDIBILITA and penale._PENA.search(v["testo"])
                           for z in s["sezioni"].values() for v in z["voci"]), s["id"]
    # I dodici istituti penali con regole di Lex hanno giudice e rito scritti a mano dal c.p.p.
    for ident in ("ist-abbreviato", "ist-appello-penale", "ist-messa-alla-prova", "ist-opposizione-archiviazione", "ist-parte-civile",
                  "ist-patteggiamento", "ist-querela", "ist-remissione-querela", "ist-giustizia-riparativa", "ist-cassazione-penale"):
        s = consultazione.scheda(ident)
        assert s["sezioni"]["giudice_rito"]["stato"] == "compilata" and s["stato_verifica"] == "verificata", ident
    assert any("solo prima della condanna" in t for t in _voci("ist-remissione-querela", "termini"))


def test_articoli_stampati_senza_le_ultime_modifiche_consolidati_alla_fonte():
    """Art. 646 c.p.: Normattiva stampa ancora la pena anteriore alla l. 3/2019 e riporta la modifica solo nella nota.
    Nel registro di Lex il testo porta le parole vigenti, con la nota come fonte; i casi dubbi restano fuori dalle schede."""
    from lex.conoscenza import correzioni
    from lex.conoscenza.testo_norme import frasi
    from lex.harness.norme import contiene

    cons = correzioni.norme_consolidate()
    assert sum(v["stato"] == "consolidata" for v in cons.values()) == 15 and cons["cp:646"]["modifiche"][0]["fonte"].startswith("nota (294)")
    for chiave, vigenti, stampate in (
            ("cp:646", "con la reclusione fino a cinque anni e con la multa da euro 1.000 a euro 3.000", "reclusione fino a tre anni"),
            ("cp:628", "con la reclusione da cinque a dieci anni e con la multa da euro 927 a euro 2.500", "reclusione da tre a dieci anni"),
            ("cp:625", "della reclusione da due a sei anni e della multa da euro 927 a euro 1.500", "reclusione da uno a sei anni"),
            ("cp:639", "con la multa fino a euro 309", "multa fino a lire mille"),
            ("cc:343", "responsabilita' genitoriale", "patria potesta'"),
            ("cpc:67", "pena pecuniaria da euro 250 a euro 500", "non superiore a lire cinquemila")):
        assert contiene(chiave, vigenti) and not correzioni.testo_non_aggiornato(chiave), chiave
        corpo = __import__("lex.harness.norme", fromlist=["testo_norma"]).testo_norma(chiave).testo.split("AGGIORNAMENTO")[0]
        assert stampate not in " ".join(corpo.split()), chiave
    # Art. 646 c.p.: dopo la l. 3/2019 la Corte cost. n. 46/2024 ha sostituito «da due a cinque anni» con «fino a cinque anni».
    corpo_646 = __import__("lex.harness.norme", fromlist=["testo_norma"]).testo_norma("cp:646").testo.split("AGGIORNAMENTO")[0]
    assert "reclusione da due a cinque anni" not in " ".join(corpo_646.split())       # resta solo nella nota (294)
    assert cons["cp:646"]["modifiche"][-1]["fonte"].startswith("nota (356)")
    assert not correzioni.testo_non_aggiornato("l689:22") and not correzioni.testo_non_aggiornato("tub:117")     # falsi allarmi
    # Casi dubbi: la nota non combacia con il testo stampato; nessuna frase copiata.
    for chiave in ("dlgs165:34bis", "dlgs285:121", "dlgs285:123"):
        assert correzioni.testo_non_aggiornato(chiave) and frasi(chiave) == [], chiave
    for s in consultazione.schede():
        for z in s["sezioni"].values():
            for v in z["voci"]:
                if v.get("verifica", "").startswith("frase esatta"):
                    assert not any(correzioni.testo_non_aggiornato(f["chiave"]) for f in v["fonti"] if f.get("tipo") == "norma"), s["id"]


def test_lotto_3_competenza_dalla_cornice_edittale():
    """Competenza dalla pena scritta nell'articolo (artt. 4, 5, 6, 33-bis, 33-ter e 550 c.p.p.): solo cornici chiare, con il
    ragionamento scritto; nessuna pena concreta calcolata; i casi dubbi restano lacuna dichiarata."""
    from lex.conoscenza import penale
    from lex.conoscenza.correzioni import illegittimo_per_intero

    def testi(chiave):
        return [p.testo for p, _e in penale.competenza_dalla_pena(chiave)[0]]

    # Fino a quattro anni: monocratico con citazione diretta (art. 610 c.p., reclusione fino a quattro anni).
    t = testi("cp:610")
    assert len(t) == 1 and "pena massima: reclusione fino a quattro anni" in t[0] and "citazione diretta: sì" in t[0]
    # Oltre quattro e fino a dieci: monocratico, udienza preliminare; le ipotesi con pena propria sono voci separate.
    t = testi("cp:589")
    assert "fatto base" in t[0] and "monocratica" in t[0] and "citazione diretta: no" in t[0]
    assert any("infortuni sul lavoro" in x and "fino a sette anni" in x for x in t)
    assert any("arte sanitaria" in x and "fino a dieci anni" in x and "monocratica" in x for x in t)   # dieci non è «oltre dieci»
    # Oltre dieci: collegiale (art. 33-bis, comma 2).
    assert any("collegiale" in x and "33-bis, comma 2" in x for x in testi("cp:419"))
    # Capo I del titolo II: collegiale qualunque sia la pena (lett. b), salvo le eccezioni dell'elenco.
    assert "lett. b)" in testi("cp:318")[0] and "collegiale" in testi("cp:318")[0]
    assert "monocratica" in testi("cp:329")[0]
    assert testi("cp:331") == [] and "primo comma" in penale.competenza_dalla_pena("cp:331")[1]
    # Ergastolo: corte di assise; contravvenzioni e sola multa: citazione diretta.
    assert "corte di assise" in testi("cp:438")[0]
    assert "contravvenzione" in testi("cp:734bis")[0] and "sola multa" in testi("cp:365")[0]
    # Dubbi: morte come evento di un delitto doloso (art. 5, lett. c), pena toccata dalla Corte costituzionale, prima frase
    # della pena non leggibile, «non inferiore a» senza massimo, intervallo 600-bis/600-sexies, titolo I.
    for chiave in ("cp:578", "cp:630", "cp:437bis", "cp:575", "cp:600ter", "cp:388"):
        voci, motivo = penale.competenza_dalla_pena(chiave)
        assert voci == [] and motivo, chiave
    assert "lett. c)" in penale.competenza_dalla_pena("cp:578")[1]
    # Articoli dichiarati illegittimi per somma di sentenze: niente procedibilità, querela o giudice.
    assert illegittimo_per_intero("cp:559") and illegittimo_per_intero("cp:560")
    s = consultazione.scheda("ist-cp-delitti-contro-il-matrimonio")
    assert not any(t.startswith(("art. 559 c.p.:", "art. 560 c.p.:", "art. 563 c.p.:")) and "querela" in t
                   for t in _voci("ist-cp-delitti-contro-il-matrimonio", "presupposti"))
    assert not any(t.startswith("Querela (") for t in _voci("ist-cp-delitti-contro-il-matrimonio", "termini"))
    assert not any("autorità maritale" in t for t in _voci("ist-cp-delitti-contro-il-matrimonio", "termini"))
    assert not any("resta in vigore" in t for t in _voci("ist-cp-delitti-contro-il-matrimonio") if "art. 559" in t)
    assert any(x.startswith("Sezione incompleta") for x in s["lacune"])                   # art. 558 c.p.: pena non letta
    # Ogni voce scrive il ragionamento fino al rito; nessuna pena concreta calcolata.
    for sc in consultazione.schede():
        if sc["materia"] != "penale":
            continue
        for v in sc["sezioni"]["giudice_rito"]["voci"]:
            if v.get("etichetta") == penale.ETICHETTA_CORNICE:
                assert "→" in v["testo"] and "citazione diretta:" in v["testo"], sc["id"]
                assert "pena concreta" not in v["testo"] and "pena massima di" not in v["testo"], sc["id"]


def test_lotto_4_contratti_sezioni_con_fonte_certa():
    """Contratti: giudice e rito delle cause sul contratto, termini, rimedi e nozioni scritti sul testo vigente, solo nelle
    sezioni vuote; mediazione obbligatoria solo per i contratti che l'art. 5 d.lgs. 28/2010 nomina; dubbi dichiarati."""
    from lex.conoscenza import contratti

    schede = [s for s in consultazione.schede() if s["materia"] == "contratti"]
    # Dopo la quarta revisione le schede con un errore corretto restano «con lacune» finché il revisore non le ricontrolla.
    aperti = {k for k, v in generatore.errori_segnalati().items() if any(e["stato"] != "ricontrollato" for e in v)}
    assert sum(s["stato_verifica"] == "verificata" for s in schede) + sum(s["id"] in aperti for s in schede) >= 40
    for s in schede:
        assert not any("esclusa" in x for x in s["lacune"]), s["id"]
    # Mediazione: comodato e assicurazione sì; appalto no (dubbio dichiarato); negoziazione solo fuori dalla mediazione.
    g = " ".join(_voci("ist-cc-comodato", "giudice_rito"))
    assert "mediazione obbligatoria" in g and "447-bis" in g and "negoziazione assistita" not in g
    assert "mediazione obbligatoria" in " ".join(_voci("ist-cc-assicurazione-contro-i-danni", "giudice_rito"))
    g = " ".join(_voci("ist-cc-appalto", "giudice_rito"))
    assert "Prima della causa, mediazione obbligatoria" not in g and "negoziazione assistita" in g
    assert any("comprenda l'appalto" in x for x in consultazione.scheda("ist-cc-appalto")["lacune"])
    # Agenzia: rito del lavoro, foro del domicilio dell'agente.
    g = " ".join(_voci("ist-cc-contratto-di-agenzia", "giudice_rito"))
    assert "giudice del lavoro" in g and "domicilio dell'agente" in g
    # Termini propri letti dal testo: cinque anni per l'annullamento, sei mesi per la fideiussione, quindici giorni.
    assert any("cinque anni" in t for t in _voci("ist-cc-vizi-del-consenso", "termini"))
    assert any("entro sei mesi" in t for t in _voci("ist-cc-fideiussione-disposizioni-generali", "termini"))
    assert any("quindici giorni" in t for t in _voci("ist-diffida-1454", "termini"))
    # Dove la legge non dà un termine proprio la sezione resta mancante (nessuna prescrizione generica).
    assert consultazione.scheda("ist-cc-simulazione")["sezioni"]["termini"]["stato"] == "mancante"
    assert consultazione.scheda("ist-ccii-garanzie-in-favore-degli-acquirenti-di-immobili-da-costruire")[
        "sezioni"]["giudice_rito"]["stato"] == "mancante"
    assert set(contratti.SENZA_GIUDICE) <= {s["id"] for s in schede}


def test_revisione_4_querela_solo_per_il_reato_dell_articolo():
    """Quarta revisione, E-P1: «a querela» in una frase in negativo (artt. 361 e 362, omessa denuncia) non rende il reato
    procedibile a querela; le regole del libro I e gli elenchi di casi non hanno un termine di querela."""
    gruppi = " ".join(t for s in consultazione.schede() if s["materia"] == "penale"
                      for t in _voci(s["id"], "termini") if t.startswith("Querela ("))
    for art in ("361", "362", "8", "9", "10", "58-bis", "127", "152", "158", "623-ter", "649-bis"):
        assert f"art. {art} c.p." not in gruppi, art
    assert "art. 610 c.p." in gruppi and "art. 646 c.p." in gruppi and "art. 617-quater c.p." in gruppi
    pres = " ".join(_voci("ist-cp-delitti-contro-la-liberta-morale", "presupposti"))
    assert "querela è comunque irrevocabile" in pres
    assert "già ammonito dal questore" in pres and "art. 8, comma 4, d.l. 11/2009" in pres
    assert not any(re.search(r"322-bis\. 352", t) for t in _voci("ist-cp-legge-penale"))


def test_revisione_4_contratti_errori_pieni():
    """Quarta revisione, errori pieni del lotto contratti: la norma decisiva per la situazione della scheda."""
    t = " ".join(_voci("ist-cc-incapacita", "termini"))
    assert "art. 428" in t and "dal giorno in cui il contratto è stato concluso" in t
    t = _voci("ist-vizi-appalto", "termini")
    assert "dieci anni dal compimento" in t[0] and "un anno dalla denunzia" in t[0]
    t = _voci("ist-cc-obbligazioni-del-venditore", "termini")
    assert "ventisei mesi" in t[0] and "due anni dalla consegna" in t[0]
    aperti = {k for k, v in generatore.errori_segnalati().items() if any(e["stato"] != "ricontrollato" for e in v)}
    for ident in ("ist-cc-incapacita", "ist-vizi-appalto", "ist-cc-obbligazioni-del-venditore"):
        s = consultazione.scheda(ident)
        assert (s["stato_verifica"] == "lacune") if ident in aperti else True, ident


def test_revisione_4_contratti_norme_decisive_e_foro_del_consumatore():
    """Quarta revisione, attenuati e difetti seri: la scheda riporta la norma decisiva per la situazione che indica."""
    attese = {
        "ist-annullamento": "art. 428", "ist-cc-vizi-del-consenso": "Dolo incidente",
        "ist-cc-causa-del-contratto": "buon costume non può ripetere", "ist-cc-cessione-del-contratto": "entro tre mesi",
        "ist-cc-oggetto-del-contratto": "equo apprezzamento", "ist-cc-estinzione-della-fideiussione": "deroga all'art. 1957",
        "ist-rescissione": "art. 2947", "ist-risarcimento-contrattuale": "danno che si poteva prevedere",
        "ist-cc-assicurazione-contro-i-danni": "avviso del sinistro", "ist-cc-assicurazione-disposizioni-generali": "sospesa",
        "ist-cc-assicurazione-sulla-vita": "diritto proprio", "ist-cc-trasporto-di-cose": "1 euro per ogni chilogrammo",
        "ist-cc-comodato": "restituzione immediata", "ist-cc-fideiussione-disposizioni-generali": "importo massimo",
        "ist-cc-forma-del-contratto": "luogo dove si trova l'immobile",
    }
    for ident, parole in attese.items():
        testi = " ".join(_voci(ident))
        assert parole.lower() in testi.lower(), (ident, parole)
        s = consultazione.scheda(ident)
        assert not any("esclusa dal controllore" in x for x in s["lacune"]), ident
    assert any("inderogabile" in t for t in _voci("ist-cc-mutuo", "giudice_rito"))
    assert any("Giudice per valore" in t for t in _voci("ist-cc-fideiussione-disposizioni-generali", "giudice_rito"))
    assert any("da verificare" in x or "va verificato" in x for x in consultazione.scheda("ist-cc-rapporti-tra-creditore-e-fideiussore")["lacune"])


def test_revisione_4_schede_corrette_restano_con_lacune():
    """Quarta revisione, punto 4: ogni errore della quarta revisione è registrato «corretto_da_ricontrollare» e la sua
    scheda resta «con lacune» finché il valutatore non la ricontrolla."""
    quarta = {k: v for k, v in generatore.errori_segnalati().items()
              if any(e.get("revisione", "").startswith("quarta") for e in v)}
    assert len(quarta) >= 20
    for ident, errori in quarta.items():
        stati = {e["stato"] for e in errori if e["revisione"].startswith("quarta")}
        assert stati <= {"corretto_da_ricontrollare", "ricontrollato"}, ident
        if "corretto_da_ricontrollare" in stati:
            s = consultazione.scheda(ident)
            assert s["stato_verifica"] == "lacune", ident
            assert any(x.startswith("Errore segnalato dalla revisione giuridica") for x in s["lacune"]), ident


def test_revisione_4_difetti_minori():
    """Quarta revisione, difetti minori dei lotti 1 e 3."""
    from lex.conoscenza import penale

    assert not any("da essa decorrono" in t for t in _voci("ist-garanzia-conformita", "documenti"))
    assert any("proporzionale senza limite massimo" in t for t in _voci("ist-ordinanza-ingiunzione", "giudice_rito"))
    assert any("canone concordato" in t and "tre anni" in t for t in _voci("ist-cc-locazione-disposizioni-generali"))
    assert "lett. c)" in penale.competenza_dalla_pena("cp:591")[1]
    multa = penale.competenza_dalla_pena("cp:365")[0][0][0].testo
    assert "stampato in lire" in multa and "euro" in multa


def test_revisione_4_seconda_rilettura():
    """E-P2: la lett. c) dell'art. 5 c.p.p. vale solo per i delitti dolosi; art. 428 c.c. per i contratti: solo malafede."""
    from lex.conoscenza import penale

    for chiave in ("cp:589", "cp:589bis"):
        assert "lett. c)" not in penale.competenza_dalla_pena(chiave)[1], chiave
    assert "lett. c)" in penale.competenza_dalla_pena("cp:591")[1]
    for ident in ("ist-cp-omicidio-colposo", "ist-cp-omicidio-stradale-o-nautico",
                  "ist-cp-delitti-contro-la-vita-e-l-incolumita-individuale"):
        s = consultazione.scheda(ident)
        if s is not None:
            assert not any(re.search(r"589[^;]*lett\. c\)", x) for x in s["lacune"]), ident
    t = " ".join(_voci("ist-annullamento", "termini"))
    assert "malafede dell'altro contraente" in t and "atti unilaterali" in t
    assert any("trattativa individuale" in v for v in _voci("ist-cc-mutuo", "giudice_rito"))
    assert any("art. 56" in v for s in consultazione.schede() if s["materia"] == "penale" for v in _voci(s["id"], "giudice_rito"))
    assert any("senza dolo o colpa grave" in v for v in _voci("ist-cc-assicurazione-disposizioni-generali", "eccezioni"))


def test_tentativo_dei_delitti_puniti_con_l_ergastolo():
    """Art. 56 c.p.: il tentativo di un delitto punito con l'ergastolo è punito con la reclusione non inferiore a dodici
    anni; resta la corte di assise, salvo il tentato omicidio escluso dall'art. 5, lett. a), c.p.p."""
    from lex.conoscenza import penale

    t = penale.competenza_dalla_pena("cp:438")[0][0][0].testo
    assert "non inferiore a dodici anni" in t and "tranne il tentato omicidio" in t
