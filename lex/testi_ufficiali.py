"""Testo di un articolo e di una sentenza precisa: dagli archivi ufficiali locali.

Quando l'avvocato chiede il testo di un articolo («art. 2043 c.c.», «art. 3-bis
L. 53/1994») o una sentenza precisa («Cass. n. 12345/2023»), Lex non lo chiede
a un modello linguistico e non lo ricostruisce a memoria:

* l'articolo si legge dai cataloghi ufficiali locali già acquisiti.
  Si riporta il testo come importato, con l'URN,
  il collegamento ufficiale all'articolo e la data dell'importazione;
* la sentenza si cerca nell'archivio giurisprudenza dello studio, alimentato
  dalle fonti ufficiali (Corte di cassazione, Corte costituzionale, giustizia
  amministrativa…): numero e anno devono coincidere. Si riportano massima o
  principio di diritto come registrati, con il collegamento alla pagina ufficiale
  e lo stato di verifica della fonte.

Se l'articolo o la sentenza non sono negli archivi, Lex lo dice e indica dove
leggerli sulla fonte ufficiale: non inventa il contenuto.

Base: D.P.R. 1092/1985 e L. 69/2009 art. 1 (Normattiva e pubblicità legale dei
testi normativi); art. 2 D.Lgs. 82/2005 (CAD); regola delle fonti certe (CLAUDE.md).
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lex.voce_giuridica.suffissi import ALTERNATIVE as _SUFFISSO_RE
from lex.voce_giuridica.suffissi import stesso_articolo
from pct.formatting import format_date_it

NORMATTIVA_URI = "https://www.normattiva.it/uri-res/N2Ls?"
SENTENZEWEB = "https://www.italgiure.giustizia.it/sncass/"


@dataclass(frozen=True)
class Codice:
    chiave: str
    etichetta: str
    urn: str
    sinonimi: tuple[str, ...]
    chiave_biblioteca: str = ""


# URN NIR dei codici (Normattiva). L'ordine conta: le sigle più lunghe prima.
CODICI: tuple[Codice, ...] = (
    Codice("disp_att_cpc", "disposizioni di attuazione del c.p.c.", "urn:nir:stato:regio.decreto:1941-12-18;1368",
           ("disp. att. c.p.c.", "disp att cpc", "disposizioni di attuazione del codice di procedura civile")),
    Codice("disp_att_cpp", "norme di attuazione del c.p.p.", "urn:nir:stato:decreto.legislativo:1989-07-28;271",
           ("disp. att. c.p.p.", "disp att cpp", "norme di attuazione del codice di procedura penale")),
    Codice("cpc", "codice di procedura civile", "urn:nir:stato:regio.decreto:1940-10-28;1443",
           ("c.p.c.", "cpc", "codice di procedura civile", "codice procedura civile", "procedura civile", "cod. proc. civ."),
           "codice_procedura_civile"),
    Codice("cpp", "codice di procedura penale", "urn:nir:presidente.repubblica:decreto:1988-09-22;447",
           ("c.p.p.", "cpp", "codice di procedura penale", "codice procedura penale", "procedura penale", "cod. proc. pen."),
           "codice_procedura_penale"),
    Codice("cc", "codice civile", "urn:nir:stato:regio.decreto:1942-03-16;262",
           ("c.c.", "cc", "codice civile", "cod. civ."), "codice_civile"),
    Codice("cp", "codice penale", "urn:nir:stato:regio.decreto:1930-10-19;1398",
           ("c.p.", "cp", "codice penale", "cod. pen."), "codice_penale"),
    Codice("cost", "Costituzione", "urn:nir:stato:costituzione:1947-12-27",
           ("cost.", "costituzione", "della costituzione"), "costituzione"),
)

_URN_CODICE_CIVILE = next(c.urn for c in CODICI if c.chiave == "cc")

# Tipi di atto: sigla scritta dall'avvocato → parte dell'URN NIR.
TIPI_ATTO: tuple[tuple[str, str, str], ...] = (
    (r"d\.?\s?lgs\.?|decreto legislativo", "decreto.legislativo", "D.Lgs."),
    (r"d\.?\s?l\.?|decreto[- ]legge", "decreto.legge", "D.L."),
    (r"d\.?\s?p\.?\s?r\.?|decreto del presidente della repubblica", "presidente.repubblica:decreto", "D.P.R."),
    (r"d\.?\s?m\.?|decreto ministeriale", "ministero", "D.M."),
    (r"l\.|legge", "stato:legge", "L."),
)


def _urn_canonico(urn: str) -> str:
    """Equivalenza del tipo di atto NIR, conservando data e numero interi."""
    return str(urn or "").replace(
        "urn:nir:stato:decreto.del.presidente.della.repubblica:",
        "urn:nir:presidente.repubblica:decreto:", 1,
    )


def _varianti_urn(urn: str) -> tuple[str, ...]:
    canonical = _urn_canonico(urn)
    legacy = canonical.replace(
        "urn:nir:presidente.repubblica:decreto:",
        "urn:nir:stato:decreto.del.presidente.della.repubblica:", 1,
    )
    return tuple(dict.fromkeys((canonical, legacy)))


def collegamento_normattiva(urn: str, articolo: str = "") -> str:
    if not urn:
        return "https://www.normattiva.it/"
    urn = _urn_canonico(urn)
    # I codici allegati non sono gli articoli del decreto di approvazione.
    # Il c.p.p., invece, è nel corpo principale: non aggiungere un allegato.
    allegati = {"cpc": 1, "cc": 2, "cp": 1, "disp_att_cpc": 1, "disp_att_cpp": 1}
    if articolo:
        for codice in CODICI:
            if urn == codice.urn and codice.chiave in allegati:
                urn = f"{urn}:{allegati[codice.chiave]}"
                break
    return f"{NORMATTIVA_URI}{urn}" + (f"~art{articolo}" if articolo else "")


@dataclass(frozen=True)
class RichiestaArticolo:
    numero: str          # «2043», «3-bis»
    chiave: str          # «2043», «3bis», «473bis.12» (per il confronto)
    etichetta_atto: str  # «codice civile», «L. 53/1994»
    urn: str             # URN esatto (codici) o vuoto
    urn_parti: tuple[str, str, str] = ("", "", "")  # (tipo, anno, numero) per le leggi

    @property
    def citazione(self) -> str:
        return f"art. {self.numero} {self.etichetta_atto}"

    def collegamento(self, urn: str = "") -> str:
        return collegamento_normattiva(urn or self.urn, self.chiave)


@dataclass(frozen=True)
class RichiestaSentenza:
    organo: str   # «cassazione», «costituzionale», «consiglio di stato», «cga», «tar», ""
    numero: str
    anno: str

    @property
    def citazione(self) -> str:
        nomi = {"cassazione": "Cass.", "costituzionale": "Corte cost.", "consiglio di stato": "Cons. Stato", "cga": "C.G.A.R.S.",
                "tar": "T.A.R."}
        prefisso = nomi.get(self.organo, "Sentenza")
        return f"{prefisso} n. {self.numero}/{self.anno}"


def _norm(testo: str) -> str:
    base = unicodedata.normalize("NFKD", str(testo or "").lower())
    return "".join(c for c in base if not unicodedata.combining(c)).replace("’", "'")


def chiave_articolo(numero: str) -> str:
    """«Art. 3-bis.» → «3bis»; «473-bis.12» e «473bis12» → «473bis.12». Vuota se non è un numero di articolo."""
    m = _NUMERO_ARTICOLO.search(_norm(numero))
    return _composto(m[1], m[2], m[3]) if m else ""


def _composto(numero: str, suffisso: str | None, punto: str | None, trattino: str = "") -> str:
    """Numero, suffisso latino e numero dopo il punto degli articoli come il 473-bis.12 c.p.c."""
    latino = re.sub(r"\s", "", suffisso or "")
    return numero + (trattino + latino if latino else "") + (f".{punto}" if latino and punto else "")


_NUMERO_ARTICOLO = re.compile(rf"(?<!\d)(\d{{1,5}})(?:\s{{0,3}}-?\s{{0,3}}({_SUFFISSO_RE})(?:[.\s]?(\d{{1,2}}))?)?(?![a-z0-9])")
# «473-bis.12» scritto; «473 bis 12 c.p.c.» detto: il numero senza punto vale solo se segue l'atto, non un comma.
_ART = (rf"\bart(?:icolo|\.)?\s{{0,3}}(\d{{1,5}})(?:\s{{0,3}}-?\s{{0,3}}({_SUFFISSO_RE})"
        r"(?:\.(\d{1,2})|\s(?:punto\s)?(\d{1,2})(?=\s{0,2}(?:,|del|cod|c\.?\s?[cp])))?)?(?![a-z0-9])")
_RICHIESTA_TESTO = re.compile(
    r"\b(testo|cosa (?:dice|prevede|stabilisce)|che cosa (?:dice|prevede)|riporta(?:mi)?|leggi(?:mi)?|legga(?:mi)?|trascrivi(?:mi)?|dimmi|mostra(?:mi)?|recita|contenuto)\b"
)


def riconosci_articolo(domanda: str, *, solo_citazione: bool = False) -> RichiestaArticolo | None:
    """Riconosce la richiesta del testo di un articolo con atto identificato con certezza."""
    testo = _norm(domanda).strip()
    m = (re.match if solo_citazione else re.search)(_ART, testo)
    if not m:
        return None
    if not _RICHIESTA_TESTO.search(testo) and not re.fullmatch(r"\s*" + _ART + r".{0,40}", testo.strip()):
        return None
    numero = _composto(m[1], m[2], m[3] or m[4], "-")
    chiave = _composto(m[1], m[2], m[3] or m[4])
    coda = testo[m.end():] if solo_citazione else testo[m.end():m.end() + 80]
    riconosci_coda = re.fullmatch if solo_citazione else re.match
    fine = r"[\s.?!]*" if solo_citazione else ""
    for codice in CODICI:
        for sinonimo in codice.sinonimi:
            s = re.escape(_norm(sinonimo))
            if riconosci_coda(rf"\s*(?:,\s*)?(?:comma \d+\s*,?\s*)?(?:del(?:la|l')?\s+)?{s}(?![a-z]){fine}", coda):
                return RichiestaArticolo(numero, chiave, codice.etichetta, codice.urn)
    noto = _atto_noto_dopo_articolo(coda, solo_citazione=solo_citazione)
    if noto is not None:
        # Codici e testi unici chiamati con il nome dell'uso forense (codice della strada, TUSL, TUB...): stesso elenco
        # della ricerca unica (lex/ricerca_unica/nomi_atti.py), così Lex e la pagina riconoscono gli stessi atti.
        return RichiestaArticolo(numero, chiave, f"{noto.nome} ({noto.sigla})" if noto.sigla != noto.nome else noto.nome,
                                 noto.urn)
    for modello, parte_urn, sigla in TIPI_ATTO:
        ml = riconosci_coda(rf"\s*(?:,\s*)?(?:comma \d+\s*,?\s*)?(?:del(?:la|l')?\s+|della\s+)?(?:{modello})\s*(?:n\.?\s*)?(\d{{1,5}})\s*(?:/|,?\s*del)\s*(\d{{4}}|\d{{2}})\b{fine}", coda)
        if ml:
            anno = ml.group(2)
            if len(anno) == 2:
                anno = ("19" if int(anno) > 30 else "20") + anno
            return RichiestaArticolo(numero, chiave, f"{sigla} {ml.group(1)}/{anno}", "", (parte_urn, anno, ml.group(1)))
    return None


def _atto_noto_dopo_articolo(coda: str, *, solo_citazione: bool = False):
    """L'atto noto nominato subito dopo il numero dell'articolo («art. 186 del codice della strada»)."""
    from lex.ricerca_unica.nomi_atti import normalizza, trova_nomi

    testo = normalizza(coda)
    testo = re.sub(r"^(?:comma \d+ )?(?:del |della |dello |dell |d )?", "", testo)
    nomi = trova_nomi(testo)
    if not nomi or nomi[0][1][0] != 0:
        return None
    atto, (_, fine) = nomi[0]
    return None if solo_citazione and testo[fine:].strip() else atto


def _connessione(percorso: str | Path) -> sqlite3.Connection | None:
    p = Path(str(percorso or ""))
    if not str(percorso or "") or not p.is_file():
        return None
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _documenti(conn: sqlite3.Connection, richiesta: RichiestaArticolo, *, document_id: int | None = None) -> list[sqlite3.Row]:
    colonne = "id, urn, titolo, vigenza, data_pubblicazione, imported_at, collection_name"
    if document_id is not None:
        righe = conn.execute(f"SELECT {colonne} FROM normative_documents WHERE id = ?", (document_id,)).fetchall()
        if richiesta.urn:
            wanted = _urn_canonico(richiesta.urn)
            righe = [r for r in righe if _urn_canonico(r["urn"]) == wanted
                     or _urn_canonico(r["urn"]).startswith((wanted + "!", wanted + "~"))]
        else:
            tipo, anno, numero = richiesta.urn_parti
            righe = [r for r in righe if f":{tipo}:{anno}-" in _urn_canonico(r["urn"])
                     and re.search(rf":{anno}-\d\d-\d\d;{numero}(?!\d)", r["urn"] or "")]
    elif richiesta.urn:
        variants = _varianti_urn(richiesta.urn)
        righe = conn.execute(
            f"SELECT {colonne} FROM normative_documents WHERE " + " OR ".join(
                "(urn = ? OR urn LIKE ? OR urn LIKE ?)" for _ in variants
            ),
            tuple(value for urn in variants for value in (urn, urn + "!%", urn + "~%")),
        ).fetchall()
    else:
        tipo, anno, numero = richiesta.urn_parti
        tipi = (tipo, "stato:decreto.del.presidente.della.repubblica") if tipo == "presidente.repubblica:decreto" else (tipo,)
        righe = [
            r for r in conn.execute(
                f"SELECT {colonne} FROM normative_documents WHERE (" + " OR ".join("urn LIKE ?" for _ in tipi) + ") AND urn LIKE ?",
                tuple(f"%{item}%" for item in tipi) + (f"%:{anno}-%",),
            ).fetchall()
            if re.search(rf":{anno}-\d\d-\d\d;{numero}(?!\d)", r["urn"] or "")
        ]
    if richiesta.urn == _URN_CODICE_CIVILE:
        # Il pacchetto separa preleggi e codice, pur conservando lo stesso URN.
        # Una raccolta più recente non può sostituire quella richiesta.
        righe = [r for r in righe if not str(r["collection_name"] or "").startswith("Lex fonti: ")
                 or r["collection_name"] == "Lex fonti: codice_civile"]
    # Più recente prima, senza attestare la vigenza attuale.
    return sorted(righe, key=lambda r: (str(r["imported_at"] or ""), int(r["id"])), reverse=True)


def testo_articolo(percorso_db: str | Path, richiesta: RichiestaArticolo, *, document_id: int | None = None,
                   article_id: int | None = None) -> dict[str, Any] | None:
    """Il testo dell'articolo come importato da Normattiva, o None se l'archivio non lo contiene."""
    try:
        conn = _connessione(percorso_db)
    except sqlite3.Error:
        return None
    if conn is None:
        return None
    try:
        for documento in _documenti(conn, richiesta, document_id=document_id):
            # Il codice civile può avere due articoli con lo stesso numero
            # nello stesso atto: resta la scelta nativa dell'ultimo (non preleggi).
            point_article = article_id is not None and richiesta.urn != _URN_CODICE_CIVILE
            article_clause = " AND id = ?" if point_article else ""
            params = (documento["id"], article_id) if point_article else (documento["id"],)
            articoli = [
                a for a in conn.execute(
                    "SELECT id, article_number, article_text FROM normative_articles WHERE document_id = ?" + article_clause + " ORDER BY id",
                    params,
                ).fetchall()
                if stesso_articolo(chiave_articolo(a["article_number"] or ""), richiesta.chiave) and len(a["article_text"] or "") >= 12
            ]
            if not articoli:
                continue
            # Il R.D. 262/1942 contiene anche le preleggi (artt. 1-31): l'articolo del
            # codice civile è l'ultimo con quel numero.
            scelto = articoli[-1] if richiesta.urn == _URN_CODICE_CIVILE else articoli[0]
            stampato = str(scelto["article_text"]).strip()
            return {
                **_con_parole_vigenti(stampato, richiesta.numero, documento["urn"] or richiesta.urn),
                "urn": documento["urn"] or richiesta.urn,
                "titolo_atto": documento["titolo"] or "",
                "vigenza": documento["vigenza"] or "",
                "importato_il": str(documento["imported_at"] or "")[:10],
                "raccolta": documento["collection_name"] or "",
            }
        return None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


_ORGANI = (
    (r"\bcass(?:azione|\.)?\b|suprema corte|\bs\.?u\.?\b|sezioni unite", "cassazione"),
    (r"corte cost(?:ituzionale|\.)?|\bc\.?\s?cost\.?", "costituzionale"),
    (r"consiglio di stato|cons\.?\s?stato|\bcds\b", "consiglio di stato"),
    (r"consiglio di giustizia amministrativa|\bc\.?g\.?a\.?(?=\s|$|,)", "cga"),
    (r"\btar\b|tribunale amministrativo", "tar"),
)
_NUMERO_ANNO = re.compile(r"\b(?:n\.?|nr\.?|numero|sent(?:enza|\.)?|ord(?:inanza|\.)?)\s*(\d{1,6})\s*(?:/\s*|del\s+(?:\d{1,2}[./-]\d{1,2}[./-])?|dell'anno\s+)(\d{4})\b")


_ORGANO_NUMERO = re.compile(r"\b(?:cass(?:azione|\.)?|corte cost(?:ituzionale|\.)?|cons\.?\s?stato|consiglio di stato|tar|cga)[^0-9]{0,40}?(\d{1,6})\s*/\s*(\d{4})\b")


def riconosci_sentenza(domanda: str) -> RichiestaSentenza | None:
    testo = _norm(domanda)
    if not re.search(r"sentenz|ordinanz|pronuncia|decision|cass|corte|consiglio di stato|cons\.?\s?stato|\bcds\b|\btar\b|\bcga\b", testo):
        return None
    m = _NUMERO_ANNO.search(testo) or _ORGANO_NUMERO.search(testo)
    if not m:
        return None
    organo = next((nome for modello, nome in _ORGANI if re.search(modello, testo)), "")
    return RichiestaSentenza(organo, m.group(1), m.group(2))


def _numero_coincide(valore: str, richiesta: RichiestaSentenza) -> bool:
    for parte in re.split(r"[;,]", str(valore or "")):
        m = re.search(r"(\d{1,6})\s*(?:/\s*(\d{2,4}))?", parte)
        if m and m.group(1).lstrip("0") == richiesta.numero.lstrip("0"):
            anno = m.group(2) or ""
            if not anno or anno == richiesta.anno or (len(anno) == 2 and richiesta.anno.endswith(anno)):
                return True
    return False


def _organo_coincide(riga: dict[str, Any], richiesta: RichiestaSentenza) -> bool:
    if not richiesta.organo:
        return True
    testo = _norm(" ".join(str(riga.get(k) or "") for k in ("organo_giudicante", "ufficio", "source_system", "titolo")))
    chiavi = {
        "cassazione": ("cassazione", "cass"),
        "costituzionale": ("costituzional",),
        "consiglio di stato": ("consiglio di stato", "giustizia_amministrativa", "cds"),
        "cga": ("giustizia amministrativa per la regione siciliana", "cga"),
        "tar": ("tribunale amministrativo", "tar "),
    }[richiesta.organo]
    return any(c in testo for c in chiavi)


def trova_sentenza(sentenze: Iterable[dict[str, Any]], richiesta: RichiestaSentenza) -> dict[str, Any] | None:
    """La sentenza con numero e anno esatti (e organo, se indicato) nell'archivio."""
    for riga in sentenze:
        anno = str(riga.get("anno") or str(riga.get("data_deposito") or riga.get("data_decisione") or "")[:4])
        if not _numero_coincide(riga.get("numero_provvedimento", ""), richiesta):
            continue
        numero_con_anno = "/" in str(riga.get("numero_provvedimento") or "")
        if not numero_con_anno and anno and anno != richiesta.anno:
            continue
        if _organo_coincide(riga, richiesta):
            return riga
    return None


def _con_parole_vigenti(stampato: str, numero: str, urn: str) -> dict[str, Any]:
    """Il testo con le parole vigenti che le note di aggiornamento indicano con certezza; lo stampato resta a parte."""
    from lex.normativa.note_vigenti import consolida

    esito = consolida(stampato, numero, urn)
    return {"testo": esito.testo, "testo_stampato": stampato,
            "aggiornamento_note": esito.come_dict() if (esito.modifiche or esito.avvisi) else None}


def _righe_aggiornamento(aggiornamento: dict[str, Any] | None) -> list[str]:
    """Le righe che dicono quali parole vengono dalle note e quali note leggere (date in gg/mm/aaaa)."""
    if not aggiornamento:
        return []
    righe = []
    if aggiornamento.get("etichetta"):
        righe.append(aggiornamento["etichetta"] + ".")
        for modifica in aggiornamento["modifiche"]:
            data = f" del {modifica['data_atto']}" if modifica.get("data_atto") else ""
            if modifica["tipo"] == "soppressione":
                cambio = f"soppresse le parole «{modifica['stampate']}», ancora stampate su Normattiva"
            elif modifica["tipo"].startswith("inserimento"):
                cambio = f"inserite le parole «{modifica['vigenti']}», che il testo stampato su Normattiva non riporta"
            elif modifica.get("nel_testo_stampato", True):
                cambio = (f"il testo stampato su Normattiva dice «{modifica['stampate']}», il testo vigente "
                          f"«{modifica['vigenti']}»")
            else:
                cambio = f"le parole «{modifica['stampate']}» della modifica precedente diventano «{modifica['vigenti']}»"
            righe.append(f"- Nota {modifica['nota']}, {modifica['atto']}{data}: {cambio}.")
    righe.extend(avviso["testo"] for avviso in aggiornamento.get("avvisi") or [])
    return righe


def _blocco_citato(testo: str) -> str:
    return "\n".join("> " + riga if riga.strip() else ">" for riga in str(testo).splitlines())


def risposta_articolo(domanda: str, percorso_db: str | Path, *, runtime_catalog: bool = False) -> dict[str, Any] | None:
    richiesta = riconosci_articolo(domanda)
    if richiesta is None:
        return None
    unica = _articolo_dalla_ricerca_unica(domanda, richiesta)
    if unica is not None:
        return unica
    diagnostics = []
    trovato = None
    if runtime_catalog:
        from lex.retrieval.normativa_catalog import (
            NormativaIndexUnavailable,
            diagnostic_messages,
            query_indexed_catalogs,
            runtime_general_path,
        )

        try:
            codes = []
            general = Path(percorso_db) if percorso_db else runtime_general_path()
            for path, _, rows in query_indexed_catalogs(general, richiesta.citazione, limit=8, diagnostics=codes):
                for row in rows:
                    document_id = row.get("document_id")
                    article_id = (row.get("metadata") or {}).get("article_id")
                    if row.get("riferimento_esatto") is not True or not isinstance(document_id, int) or not isinstance(article_id, int):
                        continue
                    trovato = testo_articolo(path, richiesta, document_id=document_id, article_id=article_id)
                    if trovato is not None:
                        break
                if trovato is not None:
                    break
            diagnostics = diagnostic_messages(codes)
        except NormativaIndexUnavailable:
            return {
                "testo": diagnostic_messages(["normativa_index_unavailable"])[0],
                "fonti": [],
                "tipo": "testo_articolo_indice_non_disponibile",
            }
    else:
        trovato = testo_articolo(percorso_db, richiesta)
    if trovato is None:
        from lex.normativa.biblioteca.recupero_domanda import recupera_nel_comando

        recovered=recupera_nel_comando(domanda)
        if recovered is not None:
            article=recovered["articolo"];doc=article["provenienza_archivio"]
            trovato={"urn":doc.get("urn") or "",**_con_parole_vigenti(article["testo"],richiesta.numero,doc.get("urn") or ""),
                     "importato_il":doc.get("imported_at") or "",
                     "vigenza":"versione richiesta al "+recovered["data_riferimento"]}
    if trovato is None:
        collegamento = richiesta.collegamento()
        return {
            "testo": (
                f"Il testo dell'{richiesta.citazione} non è stato reperito nella consultazione Normattiva eseguita, quindi non lo riporto: "
                "non ricostruisco a memoria il testo di una norma. Puoi leggerlo nella versione vigente sulla fonte "
                f"ufficiale: {collegamento}" + ("\n\n" + "\n".join(diagnostics) if diagnostics else "")
            ),
            "fonti": [{"title": f"Normattiva — {richiesta.citazione}", "url": collegamento}],
            "tipo": "testo_articolo_assente",
        }
    collegamento = richiesta.collegamento(trovato["urn"].split("!")[0].split("~")[0])
    righe = [
        f"**{richiesta.citazione[0].upper()}{richiesta.citazione[1:]}** — testo dall'archivio Normattiva di IUSENTRA "
        f"(importato il {format_date_it(trovato['importato_il']) or 'data non registrata'}):",
        "",
        _blocco_citato(trovato["testo"]),
        "",
        *_righe_aggiornamento(trovato.get("aggiornamento_note")),
        f"Fonte ufficiale: {collegamento}",
    ]
    if trovato["vigenza"]:
        versione = trovato["vigenza"]
        if versione.upper() == "EDIZIONE_ACQUISITA":
            versione = "edizione acquisita, vigenza attuale non attestata"
        righe.append(f"Versione dell'archivio: {versione}.")
    righe.extend(diagnostics)
    righe.append("Prima di citarlo in un atto verifica sulla fonte ufficiale le modifiche successive all'importazione.")
    return {
        "testo": "\n".join(righe),
        "fonti": [{"title": f"Normattiva — {richiesta.citazione}", "url": collegamento}],
        "tipo": "testo_articolo",
    }


def _articolo_dalla_ricerca_unica(domanda: str, richiesta: RichiestaArticolo) -> dict[str, Any] | None:
    """Il testo vigente dalla biblioteca, con la stessa ricerca della pagina «Cerca norme, sentenze e prassi».

    La ricerca unica legge i testi della biblioteca con le note di aggiornamento consolidate.
    Se non trova l'articolo, Lex prosegue con gli altri archivi.
    """
    try:
        from lex.ricerca_unica import cerca

        esito = cerca(domanda, ["norme"], con_testo=True, tempo=4)
    except Exception:
        return None
    for r in (esito.get("gruppi", {}).get("norme", {}).get("risultati") or []):
        dettagli = r.get("dettagli") or {}
        testo = str(dettagli.get("testo_vigente") or "").strip()
        if dettagli.get("genere") != "articolo" or not testo or chiave_articolo(str(dettagli.get("numero") or "")) != richiesta.chiave:
            continue
        collegamento = r.get("link_ufficiale") or richiesta.collegamento(str(dettagli.get("urn") or ""))
        citazione = f"art. {dettagli['numero']} {r.get('estremi') or richiesta.etichetta_atto}"
        verificato = dettagli.get("testo_verificato_al") or ""
        fonte = "EUR-Lex" if ":unione.europea:" in str(dettagli.get("urn") or "") else "Normattiva"
        raccolte = ", ".join(f["nome"] for f in r.get("fonti") or [])
        righe = [
            f"**{citazione[0].upper()}{citazione[1:]}**" + (f" — {dettagli['rubrica']}" if dettagli.get("rubrica") else "")
            + f" — testo dalla biblioteca normativa di IUSENTRA ({fonte}"
            + (f", verificato al {verificato}" if verificato else "") + "):",
            "",
            _blocco_citato(testo),
            "",
            f"Fonte ufficiale: {collegamento}",
        ]
        if raccolte and fonte != "EUR-Lex":
            righe.append(f"Fonti della biblioteca: {raccolte}.")
        if dettagli.get("aggiornato_con_note"):
            righe.append(f"Il testo riporta le parole vigenti indicate nelle note di aggiornamento di {fonte}.")
        righe.extend(f"**Attenzione:** {avviso}" for avviso in dettagli.get("avvisi_note") or [])
        note = " ".join(str(dettagli.get("note_aggiornamento") or "").split())
        if note:
            if not dettagli.get("aggiornato_con_note"):
                righe.append(f"**Attenzione:** {fonte} riporta note di aggiornamento che possono modificare il testo "
                             "stampato (sostituzioni, abrogazioni, pronunce della Corte costituzionale): leggile prima di citarlo.")
            righe.append(f"Note di aggiornamento di {fonte}: " + (note[:1500] + "…" if len(note) > 1500 else note))
        righe.append("Prima di citarlo in un atto verifica sulla fonte ufficiale le modifiche successive alla verifica.")
        return {"testo": "\n".join(righe), "fonti": [{"title": f"{fonte} — {citazione}", "url": collegamento}],
                "tipo": "testo_articolo"}
    return None


_ORGANI_AMMINISTRATIVI = {"consiglio di stato", "cga", "tar"}
_TESTO_MASSIMO = 12000


def testo_amministrativo_ufficiale(domanda: str, richiesta: RichiestaSentenza) -> dict[str, Any] | None:
    """Il testo integrale dall'archivio dei testi amministrativi o, se manca, letto subito dal sito ufficiale."""
    import os

    from pct.giustizia_amministrativa_testi import ArchivioTestiGA, testo_su_richiesta

    percorso = os.environ.get("PCT_GA_TESTI_DB", "").strip()
    if not percorso and os.environ.get("PCT_LEGAL_INTELLIGENCE_DB", "").strip():
        percorso = str(Path(os.environ["PCT_LEGAL_INTELLIGENCE_DB"]).resolve().parent / "ga_testi.sqlite")
    if not percorso or not Path(percorso).is_file():
        return None
    from pct.fonti_in_sfondo import catalogo_openga

    organo = {"consiglio di stato": "Consiglio di Stato", "cga": "CGA"}.get(richiesta.organo, domanda)
    return testo_su_richiesta(ArchivioTestiGA(percorso), anno=richiesta.anno, numero=richiesta.numero, organo=organo,
                              catalogo=catalogo_openga(dict(os.environ)))


def _risposta_testo_amministrativo(richiesta: RichiestaSentenza, esito: dict[str, Any]) -> dict[str, Any]:
    url = str(esito.get("url") or "https://www.giustizia-amministrativa.it/")
    if not esito.get("ok"):
        return {"testo": f"{esito.get('messaggio') or 'Testo non disponibile.'} Pagina ufficiale: {url}",
                "fonti": [{"title": "Giustizia amministrativa", "url": url}], "tipo": "sentenza_assente"}
    testo = str(esito["testo"])
    righe = [f"**{richiesta.citazione}** — testo integrale dal sito della Giustizia amministrativa"
             + (f", pubblicato il {esito['pubblicato_il']}" if esito.get("pubblicato_il") else "") + ":", "",
             _blocco_citato(testo[:_TESTO_MASSIMO])]
    if len(testo) > _TESTO_MASSIMO:
        righe += ["", f"(Riportati i primi {_TESTO_MASSIMO} caratteri su {len(testo)}: il testo completo è sulla pagina ufficiale.)"]
    righe += ["", f"Pagina ufficiale: {url}"]
    return {"testo": "\n".join(righe), "fonti": [{"title": richiesta.citazione, "url": url}], "tipo": "sentenza"}


def risposta_sentenza(domanda: str, sentenze: Callable[[], Iterable[dict[str, Any]]] | None, *,
                      testo_amministrativo: Callable[[str, RichiestaSentenza], dict[str, Any] | None] | None = None
                      ) -> dict[str, Any] | None:
    richiesta = riconosci_sentenza(domanda)
    if richiesta is None:
        return None
    riga = None
    if sentenze is not None:
        try:
            riga = trova_sentenza(sentenze(), richiesta)
        except Exception:
            riga = None
    if riga is None and richiesta.organo in _ORGANI_AMMINISTRATIVI:
        try:
            esito = (testo_amministrativo or testo_amministrativo_ufficiale)(domanda, richiesta)
        except Exception:
            esito = None
        if esito is not None:
            return _risposta_testo_amministrativo(richiesta, esito)
    if riga is None:
        fonte = {
            "cassazione": ("SentenzeWeb (Corte di cassazione)", SENTENZEWEB),
            "costituzionale": ("Corte costituzionale", f"https://www.cortecostituzionale.it/scheda-pronuncia/{richiesta.anno}/{richiesta.numero}"),
            "consiglio di stato": ("Giustizia amministrativa", "https://www.giustizia-amministrativa.it/"),
            "cga": ("Giustizia amministrativa", "https://www.giustizia-amministrativa.it/"),
            "tar": ("Giustizia amministrativa", "https://www.giustizia-amministrativa.it/"),
        }.get(richiesta.organo, ("Portale della giurisprudenza ufficiale", SENTENZEWEB))
        return {
            "testo": (
                f"La pronuncia {richiesta.citazione} non è nell'archivio giurisprudenza di IUSENTRA, quindi non ne riporto "
                f"il contenuto: non ricostruisco a memoria massime o principi. Puoi consultarla su {fonte[0]}: {fonte[1]}"
            ),
            "fonti": [{"title": fonte[0], "url": fonte[1]}],
            "tipo": "sentenza_assente",
        }
    url = str(riga.get("url_pagina_ufficiale") or riga.get("url_origine") or "")
    verificata = bool(riga.get("fonte_ufficiale_confermata")) or str(riga.get("stato_verifica_fonte") or "") in {"verificata", "verificato", "confermata"}
    righe = [f"**{riga.get('titolo') or richiesta.citazione}**"]
    dettagli = [str(riga.get(k) or "") for k in ("organo_giudicante", "sezione", "tipo_provvedimento")]
    data = str(riga.get("data_deposito") or riga.get("data_decisione") or "")
    if data:
        dettagli.append(f"depositata il {data[8:10]}/{data[5:7]}/{data[:4]}" if len(data) >= 10 else data)
    dettagli = [d for d in dettagli if d]
    if dettagli:
        righe.append(" · ".join(dettagli))
    for chiave, etichetta in (("massima", "Massima"), ("principio_diritto", "Principio di diritto")):
        if riga.get(chiave):
            righe.extend(["", f"{etichetta} (come registrata nell'archivio):", _blocco_citato(riga[chiave])])
    if not riga.get("massima") and not riga.get("principio_diritto"):
        righe.extend(["", "Nell'archivio non sono registrati massima né principio di diritto di questa pronuncia."])
    righe.append("")
    righe.append(f"Pagina ufficiale: {url}" if url else "Pagina ufficiale non registrata nell'archivio.")
    if not verificata:
        righe.append("Fonte non ancora confermata sull'originale: verificala prima di citarla in un atto.")
    return {
        "testo": "\n".join(righe),
        "fonti": [{"title": richiesta.citazione, "url": url}] if url else [],
        "tipo": "sentenza",
    }


__all__ = [
    "CODICI",
    "RichiestaArticolo",
    "RichiestaSentenza",
    "chiave_articolo",
    "riconosci_articolo",
    "riconosci_sentenza",
    "risposta_articolo",
    "risposta_sentenza",
    "testo_articolo",
    "trova_sentenza",
]
