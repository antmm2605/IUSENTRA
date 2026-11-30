"""Norme nella ricerca unica: l'atto, l'elenco dei suoi articoli, l'articolo cercato e il suo testo vigente.

Fonte principale: i testi vigenti della biblioteca (atti Normattiva verificati, «Codici e leggi» → «Testi vigenti»).
Se l'atto non è fra i vigenti si usa la raccolta «Codici e leggi» (``codici_leggi.sqlite``). Un atto presente più volte
(stesso numero e stessa data, anche con titoli diversi) è un solo risultato: si mostra l'edizione con più articoli e
si conservano gli altri titoli. Lettura in sola lettura; ogni ricerca per parole ha un tempo massimo.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode

from lex.ricerca_unica.domanda import Domanda
from lex.ricerca_unica.nomi_atti import ATTI_NOTI, PER_CHIAVE, AttoNoto, normalizza
from lex.ricerca_unica.risultato import Fonte, Risultato, chiave_atto, data_italiana

_log = logging.getLogger(__name__)
VIGENTI = "Testi vigenti (Normattiva)"
RACCOLTA = "Codici e leggi"
_TIPI_LEGISLATIVI = ("Decreto legislativo", "Legge", "D.P.R.", "Decreto-legge", "Regio decreto", "Codice",
                     "Costituzione", "Legge costituzionale")


# ---------------------------------------------------------------- catalogo degli atti

def _catalogo_vigenti(config: Mapping[str, Any]) -> list[dict]:
    from lex.normativa.cerdef_biblioteca import VIGENTE_BASE
    from lex.normativa.cerdef_catalogo_salvato import catalogo_cerdef_salvato

    data_dir = config.get("DATA_DIR") or os.getenv("PCT_DATA_DIR") or ""
    if not data_dir:
        return []
    try:
        return catalogo_cerdef_salvato(data_dir, (VIGENTE_BASE,)) or []
    except (OSError, sqlite3.Error):
        _log.warning("Catalogo dei testi vigenti non leggibile", exc_info=True)
        return []


def _catalogo_raccolta() -> list[dict]:
    from lex.normativa.consultazione import catalogo
    from lex.retrieval.normativa_catalog import consultation_path

    try:
        return catalogo(consultation_path())
    except (OSError, sqlite3.Error, RuntimeError):
        _log.warning("Raccolta «Codici e leggi» non leggibile", exc_info=True)
        return []


_CACHE_INDICE: dict[tuple, dict] = {}


def indice_catalogo(config: Mapping[str, Any]) -> dict:
    """Indice degli atti per estremi (numero, data) e per tipo; ricostruito solo se un catalogo cambia."""
    vigenti, raccolta = _catalogo_vigenti(config), _catalogo_raccolta()
    identita = (id(vigenti), len(vigenti), len(raccolta), raccolta[0]["id"] if raccolta else 0,
                raccolta[-1]["id"] if raccolta else 0)
    salvato = _CACHE_INDICE.get(identita)
    if salvato is not None:
        return salvato
    voci = [dict(a, _origine="vigenti") for a in vigenti] + [dict(a, _origine="raccolta") for a in raccolta]
    per_estremi: dict[tuple[str, str], list[dict]] = {}
    per_tipo: dict[str, list[dict]] = {}
    for voce in voci:
        numero = str(voce.get("numero") or "").strip().lstrip("0")
        data = str(voce.get("data_atto") or "")[:10]
        if numero and data:
            per_estremi.setdefault((numero, data), []).append(voce)
        per_tipo.setdefault(str(voce.get("tipo") or ""), []).append(voce)
        voce["_testo"] = normalizza(f"{voce.get('label', '')} {voce.get('title', '')}")
    salvato = {"per_estremi": per_estremi, "per_tipo": per_tipo, "voci": voci}
    _CACHE_INDICE.clear()
    _CACHE_INDICE[identita] = salvato
    return salvato


def _migliore(edizioni: list[dict]) -> tuple[dict, list[str]]:
    """L'edizione da mostrare (vigenti, poi più articoli) e i titoli delle altre edizioni dello stesso atto."""
    if all(":unione.europea:" in str(v.get("urn") or "") for v in edizioni):
        # Atti UE: Normattiva non ne pubblica un «testo vigente»; tutte le edizioni vengono da EUR-Lex e vale la più
        # completa (l'AI Act fra i testi vigenti ha 96 articoli, senza gli artt. 5-27: collaudo del 30/11/2026).
        ordinate = sorted(edizioni, key=lambda v: (-(v.get("articles") or 0), v["_origine"] != "vigenti"))
    else:
        ordinate = sorted(edizioni, key=lambda v: (v["_origine"] != "vigenti", -(v.get("articles") or 0)))
    principale = ordinate[0]
    altri = []
    for voce in ordinate[1:]:
        titolo = str(voce.get("label") or voce.get("title") or "")
        if titolo and titolo != principale.get("label") and titolo not in altri:
            altri.append(titolo)
    return principale, altri


def _edizioni_atto(indice: dict, noto: AttoNoto) -> list[dict]:
    if noto.tipo_catalogo:
        return list(indice["per_tipo"].get(noto.tipo_catalogo, []))
    return list(indice["per_estremi"].get((noto.numero, noto.data), []))


def _edizioni_per_estremi(indice: dict, tipo_nir: str, numero: str, anno: str) -> list[list[dict]]:
    """Atti con quel numero e quell'anno, raggruppati per data (uno per atto); i tipi legislativi prima."""
    gruppi: dict[str, list[dict]] = {}
    for (n, data), voci in indice["per_estremi"].items():
        if n == numero and data.startswith(anno):
            scelte = [v for v in voci if not tipo_nir or tipo_nir.replace(".", " ") in normalizza(
                f"{v.get('tipo', '')} {v.get('urn', '')} {v.get('label', '')}").replace("d lgs", "decreto legislativo")
                .replace("d p r", "decreto del presidente della repubblica")] or ([] if tipo_nir else voci)
            if scelte:
                gruppi[data] = scelte
    return sorted(gruppi.values(), key=lambda g: (str(g[0].get("tipo")) not in _TIPI_LEGISLATIVI,
                                                  -max(v.get("articles") or 0 for v in g)))


def _nome_noto(voce: dict) -> AttoNoto | None:
    numero = str(voce.get("numero") or "").lstrip("0")
    data = str(voce.get("data_atto") or "")[:10]
    for noto in ATTI_NOTI:
        if (noto.numero and noto.numero == numero and noto.data == data) or (
                noto.tipo_catalogo and noto.tipo_catalogo == voce.get("tipo")):
            return noto
    return None


def _link_atto(voce: dict) -> str:
    # «Codici e leggi» ha due viste: «vigenti» e «storico» (raccolta e archivio storico); «tutti» la riportava ai vigenti.
    vista = "vigenti" if voce["_origine"] == "vigenti" else "storico"
    return f"/ricerca-legale/codici?vista={vista}&act={voce['id']}"


def _risultato_atto(voce: dict, altri_titoli: list[str], *, punteggio: float) -> Risultato:
    noto = _nome_noto(voce)
    etichetta = str(voce.get("label") or voce.get("title") or "")
    titolo = noto.nome if noto else etichetta
    altri_titoli = [t for t in altri_titoli if t.casefold() not in {titolo.casefold(), etichetta.casefold()}]
    estremi = noto.estremi if noto else _estremi_da_voce(voce)
    articoli = int(voce.get("articles") or 0)
    urn = str(voce.get("urn") or (noto.urn if noto else ""))
    fonti = [Fonte(VIGENTI if voce["_origine"] == "vigenti" else RACCOLTA, _link_atto(voce))]
    return Risultato(
        tipo="norme", chiave=chiave_atto(str(voce.get("data_atto") or ""), voce.get("numero")) or f"atto:{voce['id']}",
        titolo=titolo, estremi=estremi, data=data_italiana(voce.get("data_atto")),
        anno=str(voce.get("data_atto") or "")[:4],
        brano=(f"{articoli:,} articoli".replace(",", ".") + (f" · {voce['materia']}" if voce.get("materia") else "")
               + (f" · {etichetta}" if noto and etichetta and etichetta != titolo else "")),
        link=_link_atto(voce), link_ufficiale=collegamento_ufficiale(urn),
        fonti=fonti, punteggio=punteggio,
        dettagli={"genere": "atto", "act_id": voce["id"], "articoli": articoli, "vista": "vigenti" if voce["_origine"] == "vigenti" else "storico",
                  "urn": urn, "altri_titoli": altri_titoli, "sfogliabile": articoli > 0},
    )


def _estremi_da_voce(voce: dict) -> str:
    tipo = str(voce.get("tipo") or "").replace("Decreto legislativo", "D.Lgs.").replace("Decreto-legge", "D.L.").replace(
        "Regio decreto", "R.D.").replace("Legge", "L.").replace("Decreto ministeriale", "D.M.")
    numero, data = voce.get("numero"), data_italiana(voce.get("data_atto"))
    return " ".join(x for x in (tipo, data and f"{data},", numero and f"n. {numero}") if x).strip(" ,")


# ---------------------------------------------------------------- articoli

def collegamento_ufficiale(urn: str, numero: str = "") -> str:
    """Fonte ufficiale: EUR-Lex per gli atti dell'Unione europea, Normattiva (con l'articolo) per gli atti italiani."""
    from lex.normativa.ue_trattati import collegamento_eurlex
    from lex.testi_ufficiali import chiave_articolo, collegamento_normattiva

    if ":unione.europea:" in str(urn or ""):
        return collegamento_eurlex(urn)
    if not str(urn or "").startswith("urn:nir"):
        return ""
    return collegamento_normattiva(urn, chiave_articolo(numero)) if numero else collegamento_normattiva(urn)


def _vigente(act_id: int) -> bool:
    from lex.normativa.cerdef_biblioteca import ID_BASE, VIGENTE_BASE

    return VIGENTE_BASE < act_id < 4 * ID_BASE


def completa_elenco_articoli(voci: list[dict], act_id: int = 0, config: Mapping[str, Any] | None = None) -> list[dict]:
    """Elenco degli articoli di «Codici e leggi»: la rubrica mancante si legge dall'inizio del testo («Art. 213.
    (Stabilimenti destinati…)»), il nome dell'atto è quello d'uso («Codice penale», non «Approvazione del testo
    definitivo del Codice Penale.»). Nessun articolo cambia: solo titolo e nome dell'atto mostrati."""
    nome = ""
    if act_id:
        try:
            voce = next((v for v in indice_catalogo(config or {})["voci"] if v["id"] == act_id), None)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            voce = None
        noto = _nome_noto(voce) if voce else None
        nome = noto.nome if noto else ""
    for voce_articolo in voci:
        if not str(voce_articolo.get("title") or "").strip():
            inizio = str(voce_articolo.get("text") or "")[:400]
            if not inizio and _vigente(int(voce_articolo.get("id") or 0)):
                inizio = _inizio_testo(int(voce_articolo["id"]))
            voce_articolo["title"] = _rubrica("", inizio) or voce_articolo.get("title")
        if nome:
            voce_articolo["act_title"] = nome
    return voci


def varianti_numero(numero: str) -> list[str]:
    """Le grafie dello stesso numero di articolo negli archivi: «21-nonies», «21 nonies», «21nonies», «21-novies».

    Normattiva scrive «novies» (art. 21-novies l. 241/1990) dove l'uso forense dice anche «nonies»; la raccolta
    «Codici e leggi» scrive talvolta «10bis» senza separatore.
    """
    base = str(numero or "").strip()
    m = re.match(r"^(\d+)[\s-]*([a-z]+)?(.*)$", base.lower())
    if not m or not m.group(2):
        return [base]
    suffissi = [m.group(2)] + [alt for a, alt in (("nonies", "novies"), ("novies", "nonies")) if m.group(2) == a]
    uscita = [base]
    for suffisso in suffissi:
        for separatore in ("-", " ", ""):
            voce = f"{m.group(1)}{separatore}{suffisso}{m.group(3)}"
            if voce not in uscita:
                uscita.append(voce)
    return uscita


def trova_articolo(act_id: int, numero: str, urn: str = "") -> dict | None:
    """L'articolo con quel numero nell'atto (id del catalogo), in ogni grafia del numero; None se non c'è."""
    for variante in varianti_numero(numero):
        trovato = _trova_articolo(act_id, variante, urn)
        if trovato is not None:
            return trovato
    return None


def _trova_articolo(act_id: int, numero: str, urn: str = "") -> dict | None:
    from lex.normativa.cerdef_biblioteca import is_linked, linked_articles

    try:
        if _vigente(act_id):
            esito = linked_articles(act_id, article=numero, vigente=True, limit=3)
        elif is_linked(act_id):
            esito = linked_articles(act_id, article=numero, limit=3)
        else:
            # Raccolta «Codici e leggi»: prima l'elenco degli articoli dell'atto (rapido); la ricerca per numero con
            # l'archivio generale richiedeva fino a 29 s per «art. 5 TUE» (collaudo del 30/11/2026).
            dall_indice = _articolo_dall_indice(act_id, numero, urn == PER_CHIAVE["cc"].urn)
            if dall_indice is not None:
                return dall_indice
            from lex.normativa.consultazione import articoli
            from lex.retrieval.normativa_catalog import consultation_path

            esito = articoli(consultation_path(), act=act_id, article=numero, limit=3, includi_archivio_generale=True)
    except (ValueError, OSError, sqlite3.Error):
        return None
    voci = esito.get("items") or []
    if not voci:
        return None
    # Il R.D. 262/1942 contiene anche le preleggi (artt. 1-31): l'articolo del codice civile è l'ultimo con quel numero.
    return voci[-1] if urn == PER_CHIAVE["cc"].urn else voci[0]


# «Art. 646. (Appropriazione indebita)»; «Art. 645. (( (Opposizione). ))» con i segni di modifica di Normattiva.
_RUBRICA = re.compile(r"^\s*Art(?:icolo)?\.?\s*[0-9]+[a-z.\- ]*?[.\s]+(?:\(\(\s*)?\(([^()\n]{2,200})\)", re.IGNORECASE)


def _rubrica(titolo: str, inizio_testo: str) -> str:
    titolo = " ".join(str(titolo or "").split()).strip()
    if titolo and not re.match(r"^1\s+(?:Art\.|La Camera)", titolo):
        return titolo.strip("().").strip()
    m = _RUBRICA.match(inizio_testo or "")
    if m:
        return m.group(1).strip().rstrip(".")
    return _rubrica_modificata(inizio_testo)


_INIZIO_ARTICOLO = re.compile(r"^\s*Art(?:icolo)?\.?\s*[0-9]+[a-z.\- ]*?[.\s]+", re.IGNORECASE)


def _rubrica_modificata(inizio_testo: str) -> str:
    """Rubrica con le parti modificate segnate da Normattiva: «Art. 624-bis. (Furto in abitazione ((,)) furto con
    strappo ((e furto con destrezza in casi particolari)) )» → «Furto in abitazione, furto con strappo e furto con
    destrezza in casi particolari». Le parentesi si contano, i segni «(( ))» si tolgono."""
    testo = str(inizio_testo or "")
    m = _INIZIO_ARTICOLO.match(testo)
    if not m:
        return ""
    resto = testo[m.end():].lstrip()
    if not resto.startswith("("):
        return ""
    livello = 0
    for i, c in enumerate(resto[:300]):
        livello += 1 if c == "(" else -1 if c == ")" else 0
        if livello == 0:
            interno = resto[1:i]
            break
    else:
        return ""
    interno = re.sub(r"\(\(|\)\)", "", interno)
    interno = " ".join(re.sub(r"\s+([,.;])", r"\1", interno).split()).strip(" .")
    return interno if 2 <= len(interno) <= 200 else ""


@lru_cache(maxsize=48)
def _indice_articoli_vigente(act_id: int) -> tuple[tuple[int, str, str], ...]:
    from lex.normativa.cerdef_biblioteca import TESTO_PRESENTE, VIGENTE_BASE, _linked_connection

    documento = act_id - VIGENTE_BASE
    with _linked_connection(VIGENTE_BASE) as conn:
        if conn is None:
            return ()
        righe = conn.execute(
            "SELECT a.id, a.article_number, a.article_title, substr(a.article_text, 1, 400) "
            "FROM cerdef.atti i JOIN normative_documents d ON d.id=i.document_id AND d.xml_sha256=i.sha256 "
            "JOIN normative_articles a ON a.document_id=d.id WHERE i.document_id=? AND " + TESTO_PRESENTE +
            " ORDER BY a.id", (documento,)).fetchall()
    return tuple((int(r[0]) + VIGENTE_BASE, _numero_mostrato(r[1]), _rubrica(r[2], r[3])) for r in righe)


def _inizio_testo(article_id: int) -> str:
    from lex.normativa.cerdef_biblioteca import VIGENTE_BASE, _linked_connection

    try:
        with _linked_connection(VIGENTE_BASE) as conn:
            riga = conn.execute("SELECT substr(article_text,1,400) FROM normative_articles WHERE id=?",
                                (article_id - VIGENTE_BASE,)).fetchone() if conn is not None else None
    except sqlite3.Error:
        return ""
    return str(riga[0] or "") if riga else ""


def _numero_mostrato(numero: Any) -> str:
    testo = str(numero or "").strip()
    testo = re.sub(r"^art(?:icolo)?\.?\s*", "", testo, flags=re.IGNORECASE).strip().rstrip(".")
    return testo


def indice_articoli(act_id: int) -> list[dict[str, Any]]:
    """Tutti gli articoli dell'atto (numero e rubrica), per «Sfoglia gli articoli»."""
    if _vigente(act_id):
        return [{"id": i, "numero": n, "rubrica": r} for i, n, r in _indice_articoli_vigente(act_id)]
    from lex.normativa.cerdef_biblioteca import is_linked, linked_articles

    if is_linked(act_id):
        voci = linked_articles(act_id, limit=5000).get("items") or []
    else:
        from lex.normativa.consultazione import articoli
        from lex.retrieval.normativa_catalog import consultation_path

        # La raccolta restituisce al più 100 articoli per pagina: si leggono tutte le pagine (TFUE: 358 articoli).
        voci = []
        while True:
            pagina = articoli(consultation_path(), act=act_id, limit=100, offset=len(voci),
                              includi_archivio_generale=True).get("items") or []
            voci.extend(pagina)
            if len(pagina) < 100 or len(voci) >= 5000:
                break
    return [{"id": v["id"], "numero": _numero_mostrato(v.get("number")), "rubrica": str(v.get("title") or "")} for v in voci]


def filtra_articoli(articoli: list[dict[str, Any]], filtro: str) -> list[dict[str, Any]]:
    """Filtro dell'elenco: per numero («186», «126 bis», «art. 126-bis») o per parole della rubrica («patente»).

    Il numero trova l'articolo esatto e quelli che ne derivano (126 → 126, 126-bis, 126-ter); le parole, accenti
    esclusi, devono comparire tutte nella rubrica (anche come inizio di parola: «veloc» trova «velocità»).
    """
    from lex.ricerca_unica.domanda import _NUMERO_NUDO, numero_articolo

    testo = normalizza(filtro)
    if not testo:
        return list(articoli)
    m = _NUMERO_NUDO.match(testo)
    if m:
        cercato = numero_articolo(m.group("num"), m.group("suff"), m.group("sub")).lower()
        esatti = [a for a in articoli if a["numero"].lower().replace(" ", "-") == cercato]
        if m.group("suff"):
            return esatti
        derivati = [a for a in articoli if a not in esatti and re.match(rf"^{re.escape(cercato)}[- ]?[a-z]", a["numero"].lower())]
        return esatti + derivati
    parole = [p for p in testo.split() if p not in {"art", "articolo", "di", "del", "della", "e", "il", "la"}]
    uscita = []
    for a in articoli:
        rubrica = normalizza(a.get("rubrica"))
        parole_rubrica = rubrica.split()
        if all(any(w.startswith(p) for w in parole_rubrica) or p in rubrica for p in parole):
            uscita.append(a)
    return uscita


def testo_vigente(article_id: int) -> dict[str, Any] | None:
    """Il testo dell'articolo come lo mostra «Codici e leggi»: lettura preparata, commi e note di aggiornamento."""
    from lex.normativa.cerdef_biblioteca import is_linked, linked_article
    from lex.normativa.consultazione import dettaglio
    from lex.normativa.presentazione_articolo import arricchisci
    from lex.retrieval.normativa_catalog import consultation_path

    voce = linked_article(article_id) if is_linked(article_id) else dettaglio(
        consultation_path(), article_id, includi_archivio_generale=True)
    return arricchisci(voce) if voce else None


def _risultato_articolo(voce_atto: dict, art: dict, *, punteggio: float, con_testo: bool) -> Risultato:
    noto = _nome_noto(voce_atto)
    numero = _numero_mostrato(art.get("number") or art.get("numero"))
    rubrica = _rubrica(art.get("title") or art.get("rubrica") or "", art.get("text") or "")
    if not rubrica and not art.get("text") and _vigente(int(art["id"])):
        rubrica = _rubrica("", _inizio_testo(int(art["id"])))
    nome_atto = noto.nome if noto else str(voce_atto.get("label") or "")
    urn = str(voce_atto.get("urn") or (noto.urn if noto else ""))
    link = _link_atto(voce_atto) + "&" + urlencode({"article": numero})
    risultato = Risultato(
        tipo="norme", chiave=f"articolo:{chiave_atto(str(voce_atto.get('data_atto') or ''), voce_atto.get('numero')) or voce_atto['id']}:{numero.lower()}",
        titolo=f"Art. {numero}" + (f" — {rubrica}" if rubrica else ""),
        estremi=f"{nome_atto}" + (f" ({noto.sigla})" if noto and noto.sigla != noto.nome else ""),
        data=data_italiana(voce_atto.get("data_atto")), anno=str(voce_atto.get("data_atto") or "")[:4],
        link=link, link_ufficiale=collegamento_ufficiale(urn, numero),
        fonti=[Fonte(VIGENTI if voce_atto["_origine"] == "vigenti" else RACCOLTA, link)], punteggio=punteggio,
        dettagli={"genere": "articolo", "act_id": voce_atto["id"], "article_id": art["id"], "numero": numero,
                  "rubrica": rubrica, "vista": "vigenti" if voce_atto["_origine"] == "vigenti" else "storico", "urn": urn},
    )
    if con_testo:
        dettaglio = testo_vigente(int(art["id"]))
        if dettaglio:
            risultato.brano = str(dettaglio.get("text_lettura") or dettaglio.get("text") or "")
            risultato.dettagli["testo_vigente"] = risultato.brano
            risultato.dettagli["aggiornato_con_note"] = bool(dettaglio.get("aggiornamento_note"))
            aggiornamento = dettaglio.get("aggiornamento_note") or {}
            risultato.dettagli["avvisi_note"] = [str(a.get("testo") or "") for a in aggiornamento.get("avvisi") or [] if a.get("testo")]
            # Le note di aggiornamento restano sempre con il testo: una modifica o una pronuncia della Corte
            # costituzionale riportata solo nella nota non deve sparire dalla risposta.
            risultato.dettagli["note_aggiornamento"] = str(dettaglio.get("note_aggiornamento") or "")
            risultato.dettagli["testo_verificato_al"] = data_italiana(dettaglio.get("verified_as_of") or dettaglio.get("updated_at"))
    return risultato


# ---------------------------------------------------------------- ricerca per parole

def _atti_per_titolo(indice: dict, parole: list[str], limite: int = 6) -> list[list[dict]]:
    if not parole:
        return []
    radici = [p[:6] if len(p) > 7 else p for p in parole]
    gruppi: dict[str, list[dict]] = {}
    for voce in indice["voci"]:
        testo = voce["_testo"]
        parole_titolo = testo.split()
        if all(any(w.startswith(r) for w in parole_titolo) for r in radici):
            chiave = chiave_atto(str(voce.get("data_atto") or ""), voce.get("numero")) or f"id:{voce['id']}"
            gruppi.setdefault(chiave, []).append(voce)
    return sorted(gruppi.values(), key=lambda g: (str(g[0].get("tipo")) not in _TIPI_LEGISLATIVI,
                                                  -max(v.get("articles") or 0 for v in g)))[:limite]


def _articoli_per_parole(parole: list[str], scadenza: float, limite: int = 12) -> list[dict]:
    """Articoli vigenti che contengono tutte le parole (indice FTS), entro il tempo massimo."""
    from lex.normativa.cerdef_biblioteca import VIGENTE_BASE, _linked_connection

    if not parole:
        return []
    domanda = " AND ".join('"' + p.replace('"', "") + '"' for p in parole[:8])
    with _linked_connection(VIGENTE_BASE) as conn:
        if conn is None:
            return []
        conn.set_progress_handler(lambda: 1 if time.monotonic() > scadenza else 0, 20000)
        for ordine in ("ORDER BY rank", ""):
            try:
                ids = [r[0] for r in conn.execute(
                    "SELECT DISTINCT c.article_id FROM normative_fts f JOIN normative_chunks c ON c.id=f.rowid "
                    f"WHERE normative_fts MATCH ? {ordine} LIMIT ?", (domanda, limite * 4)).fetchall()]
                break
            except sqlite3.OperationalError as exc:
                if "interrupt" not in str(exc).lower():
                    raise
                scadenza = time.monotonic() + 0.6  # seconda prova senza ordinamento, breve
                conn.set_progress_handler(lambda: 1 if time.monotonic() > scadenza else 0, 20000)
                ids = []
        conn.set_progress_handler(None, 0)
        if not ids:
            return []
        segnaposto = ",".join("?" for _ in ids)
        righe = conn.execute(
            "SELECT a.id, a.article_number, a.article_title, substr(a.article_text,1,700), d.id, d.numero, d.data_atto "
            "FROM normative_articles a JOIN normative_documents d ON d.id=a.document_id "
            "JOIN cerdef.atti i ON i.document_id=d.id AND d.xml_sha256=i.sha256 "
            f"WHERE a.id IN ({segnaposto})", ids).fetchall()
    return [{"id": r[0] + VIGENTE_BASE, "number": r[1], "title": r[2], "text": r[3], "act_id": r[4] + VIGENTE_BASE,
             "numero_atto": r[5], "data_atto": r[6]} for r in righe]


def _brano(testo: str, parole: list[str], lunghezza: int = 320) -> str:
    pulito = " ".join(str(testo or "").split())
    norm = normalizza(pulito)
    posizione = min((norm.find(p) for p in parole if norm.find(p) >= 0), default=0)
    inizio = max(0, posizione - 80)
    return ("…" if inizio else "") + pulito[inizio:inizio + lunghezza] + ("…" if len(pulito) > inizio + lunghezza else "")


# Codici in cui cercare l'istituto nella rubrica degli articoli, nell'ordine in cui si mostrano.
CODICI_RUBRICA = ("cc", "cpc", "cp", "cpp", "cost")
_PER_CODICE_RUBRICA = 6


def articoli_dei_codici_per_rubrica(indice: dict, parole: list[str]) -> list[Risultato]:
    """Articoli dei codici (testi vigenti) la cui rubrica contiene tutte le parole della domanda.

    Stesso filtro di «Sfoglia gli articoli» (inizio di parola, accenti esclusi); al più sei articoli per codice, in
    ordine di articolo: «usucapione» → artt. 1158, 1159, 1159-bis, 1160… c.c.
    """
    parole = [p for p in parole if len(p) > 3]
    if not parole:
        return []
    uscita: list[Risultato] = []
    for posizione, chiave in enumerate(CODICI_RUBRICA):
        noto = PER_CHIAVE.get(chiave)
        edizioni = [v for v in (_edizioni_atto(indice, noto) if noto else []) if v["_origine"] == "vigenti"]
        if not edizioni:
            continue
        voce, _altri = _migliore(edizioni)
        try:
            articoli = indice_articoli(int(voce["id"]))
        except (OSError, sqlite3.Error, ValueError):
            continue
        if chiave == "cc":
            articoli = _senza_preleggi(articoli)
        for n, art in enumerate(filtra_articoli(articoli, " ".join(parole))[:_PER_CODICE_RUBRICA]):
            r = _risultato_articolo(voce, art, punteggio=80 - 5 * posizione - 0.1 * n, con_testo=False)
            r.brano = _brano(_inizio_testo(int(art["id"])) if _vigente(int(art["id"])) else "", parole)
            uscita.append(r)
    return uscita


def _numero_confrontabile(numero: str) -> str:
    return re.sub(r"[\s-]", "", str(numero or "").lower()).replace("nonies", "novies")


def _articolo_dall_indice(act_id: int, numero: str, codice_civile: bool = False) -> dict | None:
    """L'articolo dall'elenco già in memoria dell'atto («Sfoglia gli articoli»), senza interrogare l'archivio."""
    try:
        articoli = indice_articoli(act_id)
    except (OSError, sqlite3.Error, ValueError):
        return None
    if codice_civile:
        articoli = _senza_preleggi(articoli)
    cercato = _numero_confrontabile(numero)
    trovato = next((a for a in articoli if _numero_confrontabile(a["numero"]) == cercato), None)
    if trovato is None:
        return None
    return {"id": trovato["id"], "number": trovato["numero"], "title": trovato["rubrica"]}


def articoli_degli_istituti(indice: dict, domanda: str) -> list[Risultato]:
    """Gli articoli degli istituti nominati nella domanda, nell'ordine del lessico (prima la norma che li regola)."""
    from lex.ricerca_unica.istituti import istituti_nominati

    uscita: list[Risultato] = []
    visti: set[Any] = set()
    parole = domanda.split()
    for posizione, istituto in enumerate(istituti_nominati(domanda)):
        for n, (chiave, numero) in enumerate(istituto.articoli):
            noto = PER_CHIAVE.get(chiave)
            edizioni = _edizioni_atto(indice, noto) if noto else []
            if not edizioni:
                continue
            voce, _altri = _migliore(edizioni)
            art = _articolo_dall_indice(int(voce["id"]), numero, chiave == "cc")
            if art is None or art["id"] in visti:
                continue
            visti.add(art["id"])
            r = _risultato_articolo(voce, art, punteggio=98 - 5 * posizione - 0.5 * n, con_testo=False)
            r.brano = _brano(_inizio_testo(int(art["id"])) if _vigente(int(art["id"])) else str(art.get("text") or ""), parole)
            uscita.append(r)
    return uscita


def _senza_preleggi(articoli: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Il R.D. 262/1942 comincia con le preleggi (artt. 1-31): fra due articoli con lo stesso numero vale il secondo."""
    ultimo: dict[str, dict[str, Any]] = {}
    for art in articoli:
        ultimo[art["numero"].lower()] = art
    return [a for a in articoli if ultimo[a["numero"].lower()] is a]


# ---------------------------------------------------------------- ingresso

def cerca_norme(d: Domanda, *, config: Mapping[str, Any], scadenza: float, con_testo: bool = False,
                limite: int = 12) -> tuple[list[Risultato], str]:
    """Risultati del gruppo «Norme» e un avviso (vuoto se tutto è andato bene)."""
    indice = indice_catalogo(config)
    risultati: list[Risultato] = []
    avviso = ""
    gruppi: list[list[dict]] = []
    if d.atto:
        edizioni = _edizioni_atto(indice, d.atto)
        if edizioni:
            gruppi.append(edizioni)
        else:
            ue = ":unione.europea:" in d.atto.urn
            avviso = f"{d.atto.nome} ({d.atto.sigla}) non è ancora nella biblioteca: aprilo su {'EUR-Lex' if ue else 'Normattiva'}."
            risultati.append(Risultato(
                tipo="norme", chiave=chiave_atto(d.atto.data, d.atto.numero) or d.atto.chiave, titolo=d.atto.nome,
                estremi=d.atto.estremi, data=data_italiana(d.atto.data), anno=d.atto.data[:4],
                brano="Atto non ancora acquisito nella biblioteca del software.",
                link_ufficiale=collegamento_ufficiale(d.atto.urn, d.articolo),
                fonti=[Fonte("EUR-Lex" if ue else "Normattiva", collegamento_ufficiale(d.atto.urn))], punteggio=50,
                dettagli={"genere": "atto", "sfogliabile": False, "urn": d.atto.urn}))
    elif d.estremi:
        gruppi.extend(_edizioni_per_estremi(indice, *d.estremi)[:4])
        if not gruppi:
            avviso = f"{d.sigla_estremi} non è nella biblioteca del software."
    for posizione, edizioni in enumerate(gruppi):
        voce, altri = _migliore(edizioni)
        if d.articolo:
            art = trova_articolo(int(voce["id"]), d.articolo, str(voce.get("urn") or ""))
            if art is None:
                # Nell'edizione vigente manca: si prova nelle altre edizioni dello stesso atto.
                for altra in sorted(edizioni, key=lambda v: v["_origine"] != "vigenti"):
                    if altra is not voce and (art := trova_articolo(int(altra["id"]), d.articolo, str(altra.get("urn") or ""))):
                        voce = altra
                        break
            if art is not None:
                risultati.append(_risultato_articolo(voce, art, punteggio=100 - posizione, con_testo=con_testo))
            elif posizione == 0:
                avviso = f"L'articolo {d.articolo} non risulta nel testo archiviato: controlla il numero o sfoglia gli articoli."
        risultati.append(_risultato_atto(voce, altri, punteggio=90 - posizione))
    if d.parole and not d.articolo and time.monotonic() < scadenza:
        if not d.atto and not d.estremi:
            for gruppo in _atti_per_titolo(indice, d.parole):
                voce, altri = _migliore(gruppo)
                # Sotto gli articoli che hanno le parole nella rubrica: il titolo di un atto le contiene spesso per caso.
                risultati.append(_risultato_atto(voce, altri, punteggio=45))
        gia = set()
        if not d.atto and not d.estremi:
            # L'istituto nominato per nome («decreto ingiuntivo», «patteggiamento»): prima gli articoli che lo
            # disciplinano (lex/ricerca_unica/istituti.py), anche quando la rubrica non ne riporta il nome.
            # Sulla domanda intera: «risoluzione», «ordinanza», «tribunale» sono anche nomi di fonti e di corti.
            for r in articoli_degli_istituti(indice, d.normalizzata):
                gia.add(r.dettagli.get("article_id"))
                risultati.append(r)
            # L'istituto nominato nella rubrica di un articolo dei codici («usucapione» → artt. 1158 ss. c.c.) viene
            # prima delle leggi speciali che lo menzionano nel testo.
            for r in articoli_dei_codici_per_rubrica(indice, d.parole):
                if r.dettagli.get("article_id") in gia:
                    continue
                gia.add(r.dettagli.get("article_id"))
                risultati.append(r)
        try:
            trovati = _articoli_per_parole(d.parole, scadenza)
        except sqlite3.Error:
            trovati = []
            avviso = avviso or "La ricerca nel testo degli articoli non è disponibile in questo momento."
        per_id = {v["id"]: v for v in indice["voci"]}
        for art in trovati:
            voce = per_id.get(art["act_id"])
            if voce is None or (d.atto and _nome_noto(voce) != d.atto) or art["id"] in gia:
                continue
            r = _risultato_articolo(voce, art, punteggio=40, con_testo=False)
            r.brano = _brano(art["text"], d.parole)
            rubrica = normalizza(r.dettagli.get("rubrica"))
            r.punteggio += 15 * sum(1 for p in d.parole if p in rubrica)
            risultati.append(r)
    risultati.sort(key=lambda r: -r.punteggio)
    return risultati[:limite], avviso


__all__ = ["cerca_norme", "filtra_articoli", "indice_articoli", "indice_catalogo", "testo_vigente", "trova_articolo"]
