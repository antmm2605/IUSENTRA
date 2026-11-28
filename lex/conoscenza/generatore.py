"""Costruzione della scheda di istituto dalle fonti canoniche del software.

Fonti usate (nessuna nuova verità): le regole dell'harness di Lex (``lex.harness.fattispecie.REGOLE``) eseguite sul
nome dell'istituto, con il controllore anti-invenzione dell'harness (``verifica_analisi`` per le ancore nel testo
vigente, ``citazioni`` per gli articoli citati nel testo libero); le norme di riferimento del catalogo verificate nella
biblioteca; l'indice delle pronunce per norma con il passaggio letto (``dati/passaggi_pronunce.json``); i modelli
d'atto (``pct/template_atti_schede``); il motore dei termini (``pct/termini_processuali``).

Regole di prudenza:
- una sezione senza fonte resta «mancante» con il motivo, mai riempita a parole;
- un testo libero della regola (avvertenze, questioni) entra solo se cita almeno un articolo e TUTTI gli articoli citati
  esistono nell'archivio; si dichiara che la norma è citata ma l'affermazione non è ancorata al testo;
- una pronuncia entra negli orientamenti solo con il passaggio letto; se c'è solo la massima lo si dichiara;
  nessuna classificazione automatica «favorevole/contrario» e nessuna prevalenza (lo decide l'avvocato).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from lex.harness.modello import Punto, Rif

from .istituti import DATI, Istituto
from . import principi
from .trasversali import questioni_per, termini_istituto, voci_per

PIPELINE = "schede-istituto/1"
RADICE = Path(__file__).resolve().parents[2]
PASSAGGI = DATI / "passaggi_pronunce.json"

# Sezioni della scheda, nell'ordine di lettura dell'avvocato.
SEZIONI: tuple[tuple[str, str], ...] = (
    ("presupposti", "Presupposti"),
    ("eccezioni", "Eccezioni e tranelli"),
    ("termini", "Termini"),
    ("rimedi", "Rimedi e forme"),
    ("giudice_rito", "Giudice e rito"),
    ("prove_oneri", "Prove e oneri"),
    ("documenti", "Documenti e dati da verificare"),
    ("questioni", "Questioni interpretative"),
    ("orientamenti", "Giurisprudenza che cita le norme (orientamenti da valutare)"),
    ("prassi", "Prassi amministrativa che cita le norme (Agenzia delle Entrate, INPS)"),
)
ESSENZIALI = ("presupposti", "rimedi", "giudice_rito", "termini")
ETICHETTA_GENERALE = "Norma generale della materia"   # voce di lex/conoscenza/testo_norme.punti_generali
# Importi e dati di un caso (regole nate da casi di collaudo): non entrano nelle schede generali.
_CASO_CONCRETO = re.compile(r"€\s?\d|\bper una causa di\b|\bla causa \(|\bsomma ingiunta\b|\bCALC=", re.I)
# Termini perentori noti (revisione giuridica, §5.3): se la norma è fra quelle dell'istituto, il termine si riporta.
TERMINI_PERENTORI_NOTI: tuple[tuple[str, str, str], ...] = (
    ("cpc:305", "deve essere proseguito o riassunto entro il termine perentorio di",
     "Il processo interrotto deve essere proseguito o riassunto entro il termine perentorio di tre mesi dall'interruzione, "
     "altrimenti si estingue."),
    ("cpc:435", "nei dieci giorni successivi al deposito del decreto, provvede alla notifica",
     "Appello nel rito del lavoro: l'appellante notifica ricorso e decreto nei dieci giorni successivi al deposito del decreto."),
    ("cpc:660", "debbono intercorrere termini liberi non minori di venti giorni",
     "Fra la notificazione dell'intimazione di licenza o di sfratto e l'udienza devono intercorrere termini liberi non minori "
     "di venti giorni."),
    ("cpc:668", "Se sono decorsi dieci giorni dall'esecuzione, l'opposizione non è più ammessa",
     "Opposizione tardiva alla convalida: non è più ammessa se sono decorsi dieci giorni dall'esecuzione."),
    ("cc:2847", "L'iscrizione conserva il suo effetto per venti anni dalla sua data",
     "L'iscrizione ipotecaria conserva il suo effetto per venti anni e cessa se non è rinnovata prima della scadenza."),
    ("cpc:828", "L'impugnazione per nullità si propone, nel termine di novanta giorni dalla notificazione del lodo",
     "Impugnazione per nullità del lodo: novanta giorni dalla notificazione, davanti alla corte d'appello del distretto della "
     "sede dell'arbitrato."),
    ("cpc:617", "con atto di citazione da notificarsi nel termine perentorio di",
     "Opposizione agli atti esecutivi prima dell'esecuzione: citazione da notificare nel termine perentorio di venti giorni "
     "dalla notificazione del titolo esecutivo o del precetto."),
    ("l24:8", "entro novanta giorni dal deposito della relazione",
     "Responsabilità sanitaria: dopo la consulenza tecnica preventiva gli effetti della domanda sono salvi se il giudizio è "
     "promosso entro novanta giorni dal deposito della relazione o dalla scadenza del termine perentorio."),
    ("dl269:42", "La domanda giudiziale e' proposta, a pena di decadenza",
     "Invalidità civile: la domanda giudiziale si propone, a pena di decadenza, entro sei mesi dalla comunicazione del "
     "provvedimento amministrativo."),
)
# Materie in cui la scheda cerca la prassi dell'Agenzia delle Entrate e dell'INPS (scripts/conoscenza_altre_fonti.py).
MATERIE_PRASSI = frozenset({"tributario", "previdenza", "lavoro", "pubblico impiego", "crisi d'impresa e sovraindebitamento"})


def impronta(dati: Any) -> str:
    return hashlib.sha256(json.dumps(dati, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


# --------------------------------------------------------------------------------------------- fonti: norme
def fonte_norma(chiave: str, *, comma: str = "", ancora: str = "") -> dict[str, Any] | None:
    """La norma con la sua versione: testo vigente letto dall'archivio (impronta SHA-256), URL, data di aggiornamento."""
    from lex.harness.norme import NORME, testo_norma

    n = NORME.get(chiave)
    t = testo_norma(chiave) if n else None
    if n is None or t is None:
        return None
    abrogazione = _ABROGATO.search(t.testo[:400])
    from .testo_norme import abrogazione_nelle_note

    nota_abrogazione = abrogazione_nelle_note(chiave) if not abrogazione else ""
    anteriore = _anteriori().get(chiave)
    extra = {}
    if anteriore:
        extra["testo_anteriore"] = {k: anteriore.get(k, "") for k in ("stato", "vigente_al", "versione", "url")}
        extra["testo_anteriore"]["decorrenza_letta"] = (anteriore.get("decorrenza_letta") or [""])[-1][:600]
    if chiave.startswith(("tu175:", "dlgs175:")):
        # Testo unico della giustizia tributaria: vigente ma applicabile dal 1° gennaio 2027 (art. 131, testo vigente).
        extra["applicabile_dal"] = "01/01/2027"
    from . import non_in_vigore

    if non_in_vigore.modifiche(chiave):
        extra["modifica_non_in_vigore"] = {"dal": non_in_vigore.IN_VIGORE_DAL.strftime("%d/%m/%Y"), "fonte": non_in_vigore.FONTE}
    return {**extra, "tipo": "norma", "chiave": chiave, "citazione": n.citazione, "rubrica": n.rubrica, "comma": comma,
            "ancora": ancora, "url": t.url, "aggiornamento": t.aggiornamento, "origine": t.origine,
            "vigente": t.vigente and not abrogazione and not nota_abrogazione,
            "stato": "abrogata" if abrogazione else "abrogata in parte" if nota_abrogazione else "vigente",
            # Abrogazione riportata solo nelle note di Normattiva (artt. 1, 3, 12-26 l. 392/1978 per le locazioni abitative).
            "nota_abrogazione": (" ".join(abrogazione.group(0).strip("() ").split()).capitalize() if abrogazione
                                 else "abrogazione riportata nelle note di Normattiva: " + nota_abrogazione
                                 if nota_abrogazione else ""),
            "versione": hashlib.sha256(t.testo.encode()).hexdigest()[:16]}


TESTI_ANTERIORI = DATI / "testi_anteriori.json"


@lru_cache(maxsize=1)
def _anteriori() -> dict[str, Any]:
    """Testi anteriori al d.lgs. 149/2022 (scripts/conoscenza_testi_anteriori.py): per le cause col rito anteriore."""
    try:
        return json.loads(TESTI_ANTERIORI.read_text(encoding="utf-8")).get("norme", {})
    except (OSError, ValueError):
        return {}


# Nota di Normattiva sull'articolo abrogato per intero («((ARTICOLO ABROGATO DAL D.LGS. …))»).
_ABROGATO = re.compile(r"\(\(\s*ARTICOLO ABROGATO[^)]*\)\)|\(\(\s*ABROGATO\s*\)\)", re.I)


def _voce_punto(p, provenienza: str) -> dict[str, Any] | None:
    fonti = [fonte_norma(r.chiave, comma=r.comma, ancora=r.ancora) for r in p.rif]
    if not fonti or any(f is None for f in fonti):
        return None
    # Stessa norma citata con più ancore: una sola fonte (la prima ancora porta al passaggio).
    fonti = [f for i, f in enumerate(fonti) if all((g["chiave"], g["comma"]) != (f["chiave"], f["comma"]) for g in fonti[:i])]
    return {"testo": p.testo, "fonti": fonti, "verifica": "ancora letterale trovata nel testo vigente",
            "provenienza": provenienza}


_ARTICOLO_NUDO = re.compile(r"\bartt?\.\s*(\d{1,4}(?:-(?:bis|ter|quater|quinquies|sexies|septies|octies))?(?:\.\d{1,3})?)"
                            r"(?:\s*(?:,\s*)?(?:e|,)\s*(\d{1,4}(?:-(?:bis|ter|quater|quinquies|sexies|septies|octies))?))?", re.I)
_SIGLE_EXTRA = {"tui": "dlgs286", "t.u.i.": "dlgs286", "testo unico immigrazione": "dlgs286"}


def _articolo(numero: str) -> str:
    return numero.lower().replace("-", "").replace(".", "")


def completa_citazioni(testo: str, chiavi_regola: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Articoli citati senza l'atto («art. 413, secondo comma»): l'atto si deduce SOLO dalle norme che la stessa
    regola cita con l'atto (contesto certo); se nessuna o più norme della regola hanno quel numero, resta irrisolto.
    Ogni articolo completato deve esistere nel testo vigente dell'archivio."""
    from lex.harness.controllo import citazioni

    qualificate = {m for m, _ in citazioni(testo)}
    fonti, irrisolte = [], []
    t = testo.lower()
    for m in _ARTICOLO_NUDO.finditer(testo):
        for numero in [x for x in m.groups() if x]:
            if any(q.startswith(f"art. {numero} ") or q == f"art. {numero}" for q in qualificate):
                continue
            atti = {k.split(":")[0] for k in chiavi_regola}
            atti |= {v for sigla, v in _SIGLE_EXTRA.items() if sigla in t}
            candidati = sorted({f"{a}:{_articolo(numero)}" for a in atti} & (set(chiavi_regola) | _esistenti(atti, numero)))
            if len(candidati) != 1:
                irrisolte.append(f"art. {numero}")
                continue
            f = fonte_norma(candidati[0])
            if f is None:
                irrisolte.append(f"art. {numero}")
                continue
            da_sigla = candidati[0].split(":")[0] in {v for sigla, v in _SIGLE_EXTRA.items() if sigla in t} - \
                {k.split(":")[0] for k in chiavi_regola}
            f["atto_dedotto"] = ("atto indicato dalla sigla nel testo" if da_sigla
                                 else "atto dedotto dalle norme citate dalla stessa regola")
            if all(g["chiave"] != f["chiave"] for g in fonti):
                fonti.append(f)
    return fonti, irrisolte


def _esistenti(atti: set[str], numero: str) -> set[str]:
    from lex.harness.norme import NORME

    return {f"{a}:{_articolo(numero)}" for a in atti if f"{a}:{_articolo(numero)}" in NORME}


def _voce_testo_libero(testo: str, provenienza: str, chiavi_regola: set[str] | None = None
                       ) -> tuple[dict[str, Any] | None, str]:
    """Testo libero della regola: entra solo se cita norme e tutte esistono nell'archivio. Gli articoli citati senza
    l'atto si completano solo dal contesto certo della regola (``completa_citazioni``)."""
    from lex.harness.controllo import citazioni

    trovate = citazioni(testo)
    dedotte, irrisolte = completa_citazioni(testo, chiavi_regola or set())
    if irrisolte:
        return None, "cita " + ", ".join(irrisolte) + " senza l'atto e il contesto della regola non basta a stabilirlo"
    if not trovate and not dedotte:
        return None, "senza norma citata"
    fonti = []
    for citata, chiave in trovate:
        f = fonte_norma(chiave) if chiave else None
        if f is None:
            return None, f"cita {citata}, non presente nell'archivio delle norme"
        if f not in fonti:
            fonti.append(f)
    fonti += [f for f in dedotte if all(g["chiave"] != f["chiave"] for g in fonti)]
    verifica = "norme citate esistenti nel testo vigente; affermazione non ancorata parola per parola"
    if dedotte:
        verifica += "; " + "; ".join(f"{f['citazione']}: {f['atto_dedotto']}" for f in dedotte)
    return {"testo": testo, "fonti": fonti, "provenienza": provenienza, "verifica": verifica}, ""


# --------------------------------------------------------------------------------------------- fonti: pronunce
@lru_cache(maxsize=1)
def _passaggi() -> dict[str, Any]:
    try:
        return json.loads(PASSAGGI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pronunce_per_norma(chiave: str) -> list[dict[str, Any]]:
    """Cassazione e Corte costituzionale (passaggi_pronunce.json), poi giustizia amministrativa (passaggi_altre_fonti.json)."""
    return list((_passaggi().get("norme") or {}).get(chiave, [])) + list(
        (_altre_fonti().get("giustizia_amministrativa") or {}).get(chiave, []))


ALTRE_FONTI = DATI / "passaggi_altre_fonti.json"


@lru_cache(maxsize=1)
def _altre_fonti() -> dict[str, Any]:
    """Passaggi letti nei testi della giustizia amministrativa e nella prassi (scripts/conoscenza_altre_fonti.py)."""
    try:
        return json.loads(ALTRE_FONTI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def prassi_per_norma(chiave: str) -> list[dict[str, Any]]:
    return list((_altre_fonti().get("prassi") or {}).get(chiave, []))


def chiave_prassi(p: dict[str, Any]) -> str:
    return f"{p['ente']}|{p['tipo']} {p['numero']}/{p['anno']}"


# --------------------------------------------------------------------------------------------- regole
@lru_cache(maxsize=1)
def _regole() -> dict[str, Any]:
    from lex.harness.fattispecie import REGOLE

    return {r[0]: r for r in REGOLE}


@lru_cache(maxsize=1)
def _schede_harness() -> dict[str, Any]:
    from lex.harness.fattispecie.materie import SCHEDE

    return {s.regola: s for s in SCHEDE}


@lru_cache(maxsize=1)
def _procedure_guidate() -> dict[str, str]:
    """Le procedure guidate del software (catalogo dei percorsi di LegalSkills), per ID."""
    try:
        from lex.legal_skills.prompt_library.pathways import get_pathway_catalog

        return {p.percorso_id: p.nome for p in get_pathway_catalog().percorsi()}
    except Exception:  # noqa: BLE001 - catalogo non caricabile: i collegamenti risultano lacune dichiarate
        return {}


@lru_cache(maxsize=1)
def _istituti_della_regola() -> dict[str, int]:
    from .istituti import carica

    conteggi: dict[str, int] = {}
    for i in carica()[1]:
        for r in i.regole:
            conteggi[r] = conteggi.get(r, 0) + 1
    return conteggi


@dataclass
class _Esito:
    analisi: Any
    tolte: list[str]
    errore: str = ""


def _esegui_regola(regola: str, testi: list[str], oggi: date) -> _Esito:
    """La regola dell'harness sul nome dell'istituto (o sulla frase d'esempio), poi il controllore delle ancore."""
    from lex.harness.comprensione import Comprensione
    from lex.harness.controllo import verifica_analisi
    from lex.harness.fatti import leggi_fatti

    voce = _regole().get(regola)
    if voce is None:
        return _Esito(None, [], f"regola «{regola}» non presente nell'harness")
    ultimo = ""
    for testo in testi:
        if not testo:
            continue
        try:
            a = voce[2](Comprensione("parere", giuridica=True), leggi_fatti(testo, oggi=oggi))
        except Exception as exc:  # noqa: BLE001 - una regola che chiede fatti concreti non blocca la scheda
            ultimo = f"la regola «{regola}» richiede fatti concreti ({type(exc).__name__})"
            continue
        esito = verifica_analisi(a)
        return _Esito(a, list(esito.affermazioni_tolte))
    return _Esito(None, [], ultimo or f"regola «{regola}» non eseguibile")


# --------------------------------------------------------------------------------------------- strumenti
@lru_cache(maxsize=256)
def _modello_atto(codice: str) -> dict[str, str] | None:
    p = RADICE / "pct" / "template_atti_schede" / f"{codice}.json"
    if not codice or not p.is_file():
        return None
    try:
        dati = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {"tipo": "modello_atto", "id": codice, "titolo": str(dati.get("titolo") or codice),
            "collegamento": f"/template-atti?scheda={codice}"}


def _termine_calcolabile(s, regola: str) -> dict[str, Any] | None:
    fonti = [fonte_norma(r.chiave, comma=r.comma, ancora=r.ancora) for r in s.rif]
    if not fonti or any(f is None for f in fonti):
        return None
    from lex.harness.norme import contiene

    if any(not contiene(r.chiave, r.ancora) for r in s.rif):
        return None
    # Sospensione feriale: la dice il modello del motore dei termini (che ha la norma dell'esclusione), mai il valore
    # predefinito della regola. Senza modello vale solo l'esclusione dichiarata dalla regola; altrimenti resta da verificare.
    sospesa = _sospensione_dal_motore(s.modello)
    if sospesa is None:
        sospesa = False if (s.sostanziale or not s.sospensione_feriale) else None
    feriale = {True: "con sospensione feriale", False: "senza sospensione feriale",
               None: "sospensione feriale da verificare: la regola non indica il modello del motore dei termini"}[sospesa]
    return {"testo": f"{s.descrizione[:1].upper()}{s.descrizione[1:]} {s.quantita} {s.unita}, con la decorrenza indicata dalla "
                     f"norma citata ({feriale}); la data si calcola dal fatto del fascicolo con il motore dei termini.",
            "fonti": fonti, "verifica": "ancora letterale trovata nel testo vigente", "provenienza": f"regola {regola}",
            "calcolo": {"quantita": s.quantita, "unita": s.unita, "sospensione_feriale": sospesa,
                        "sostanziale": bool(s.sostanziale), "modello_motore": s.modello,
                        "calcolatore": "/scadenziario/calcola-termini"}}


@lru_cache(maxsize=256)
def _sospensione_dal_motore(codice: str) -> bool | None:
    """Il modello del motore dei termini sospende il termine dal 1° al 31 agosto? ``None`` se il modello non esiste."""
    if not codice:
        return None
    from lex.harness.termini import _modelli_harness
    from pct.termini_processuali import DEFAULT_TEMPLATES

    modello = _modelli_harness().get(codice) or next((t for t in DEFAULT_TEMPLATES if t.code == codice), None)
    return None if modello is None else bool(modello.suspend_august)


# --------------------------------------------------------------------------------------------- scheda
def _sezione(voci: list[dict[str, Any]], motivo: str) -> dict[str, Any]:
    if voci:
        return {"stato": "compilata", "voci": voci}
    return {"stato": "mancante", "voci": [], "motivo": motivo}


_PROVE = re.compile(r"\bonere\b|\boneri\b|\bprov[ae] (?:del|della|dei|che)\b|\bdeve provare\b|\bpresunzion", re.I)


def _aggiungi(lista: list[dict[str, Any]], voce: dict[str, Any] | None, tutte: dict[str, list] | None = None) -> None:
    """Ogni dato in un solo punto: una voce già presente in un'altra sezione non si ripete; le voci verificate che
    parlano di oneri e prove vanno nella sezione «Prove e oneri»."""
    if not voce:
        return
    if tutte is not None:
        if any(v["testo"] == voce["testo"] for lst in tutte.values() for v in lst):
            return
        if voce.get("verifica", "").startswith("ancora") and _PROVE.search(voce["testo"]):
            lista = tutte["prove_oneri"]
    if all(v["testo"] != voce["testo"] for v in lista):
        lista.append(voce)


def genera_scheda(ist: Istituto, *, oggi: date | None = None) -> dict[str, Any]:
    oggi = oggi or date.today()
    sez: dict[str, list[dict[str, Any]]] = {k: [] for k, _ in SEZIONI}
    lacune: list[str] = []
    strumenti: list[dict[str, Any]] = []
    rimedi_sintesi: list[str] = []
    giudici: list[str] = []
    norme_usate: list[str] = []
    for regola in ist.regole:
        es = _esegui_regola(regola, [ist.nome, ist.frase_esempio], oggi)
        if es.analisi is None:
            lacune.append(es.errore)
            continue
        a = es.analisi
        prov = f"regola {regola}"
        chiavi_regola = {r.chiave for p in a.punti() for r in p.rif}
        scheda_r = _schede_harness().get(regola)
        chiavi_regola |= {r.chiave for sc in (scheda_r.scadenze if scheda_r else []) for r in sc.rif}
        strumenti.append({"tipo": "regola_lex", "id": regola, "titolo": f"Regola di Lex «{regola}»", "collegamento": ""})
        for p in a.competenza + a.rito:
            _aggiungi(sez["giudice_rito"], _voce_punto(p, prov), sez)
        for p in a.termini:
            _aggiungi(sez["termini"], _voce_punto(p, prov), sez)
        for p in a.inquadramento:
            _aggiungi(sez["presupposti"], _voce_punto(p, prov), sez)
        for p in a.procedibilita:
            v = _voce_punto(p, prov)
            if v:
                v["etichetta"] = "Condizione di procedibilità"
            _aggiungi(sez["presupposti"], v, sez)
        for p in a.conclusione:
            _aggiungi(sez["rimedi"], _voce_punto(p, prov), sez)
        if a.conclusione and a.rimedio:
            rimedi_sintesi.append(a.rimedio)
        if (a.competenza or a.rito) and a.giudice:
            giudici.append(a.giudice)
        scheda_h = _schede_harness().get(regola)
        for s in (scheda_h.scadenze if scheda_h else []):
            _aggiungi(sez["termini"], _termine_calcolabile(s, regola), sez)
        for testo in a.avvertenze:
            if not isinstance(testo, str):
                # Avvertenza con la sua norma (Punto): già controllata dal controllore delle ancore.
                _aggiungi(sez["eccezioni"], _voce_punto(testo, prov) if getattr(testo, "verificato", True) else None, sez)
                continue
            if testo.startswith("Consiglio operativo:"):
                continue
            v, perche = _voce_testo_libero(testo, prov, chiavi_regola)
            _aggiungi(sez["eccezioni"], v, sez)
            if v is None:
                lacune.append(f"Avvertenza della regola {regola} non riportata ({perche}): «{testo[:140]}»")
        for testo in a.dubbi:
            if testo.startswith("Non affermato perché") or testo.startswith("Vigenza:"):
                continue
            v, perche = _voce_testo_libero(testo, prov, chiavi_regola)
            _aggiungi(sez["questioni"], v, sez)
            if v is None:
                lacune.append(f"Questione della regola {regola} non riportata ({perche}): «{testo[:140]}»")
        for testo in a.dati_mancanti:
            _aggiungi(sez["documenti"], {"testo": testo, "fonti": [], "provenienza": prov,
                                         "verifica": "dato da raccogliere indicato dalla regola (non è un'affermazione giuridica)"})
        lacune += [f"Affermazione esclusa dal controllore ({regola}): {t}" for t in es.tolte]
        m = _modello_atto(a.modello)
        if m and m not in strumenti:
            strumenti.append(m)
        elif a.modello and not m:
            lacune.append(f"Modello d'atto «{a.modello}» indicato dalla regola ma assente dal catalogo dei modelli.")
    for lista in sez.values():
        for v in lista:
            for f in v["fonti"]:
                if f["chiave"] not in norme_usate:
                    norme_usate.append(f["chiave"])
    for pid in ist.procedure:
        nome = _procedure_guidate().get(pid)
        if nome is None:
            lacune.append(f"Procedura guidata «{pid}» collegata all'istituto ma assente dal catalogo delle procedure.")
            continue
        strumenti.append({"tipo": "procedura_guidata", "id": pid, "titolo": f"Procedura guidata: {nome}",
                          "collegamento": f"/legal-skills/percorsi?percorso={pid}"})
    if sez["termini"]:
        strumenti.append({"tipo": "calcolatore", "id": "calcola-termini", "titolo": "Calcolo dei termini processuali",
                          "collegamento": "/scadenziario/calcola-termini"})
    if any(c.startswith("dpr115:") for c in norme_usate):
        strumenti.append({"tipo": "calcolatore", "id": "contributo-unificato", "titolo": "Contributo unificato e spese",
                          "collegamento": "/strumenti-legali/"})

    # Norme di riferimento del catalogo dell'istituto: fonti dirette anche senza regola.
    from . import correzioni as _cz_testo

    riferimento = []
    abrogate_note: list[dict[str, str]] = []
    for n in ist.norme:
        f = fonte_norma(n.chiave)
        if f is None:
            lacune.append(f"Norma di riferimento {n.citazione or n.chiave} presente in biblioteca ma non nel registro delle "
                          f"norme di Lex: testo non letto dalla scheda.")
            continue
        f["stato_biblioteca"] = n.stato_biblioteca
        if f["stato"] == "abrogata" or n.stato_biblioteca == "abrogato":
            # Una norma abrogata non è mai una norma di riferimento: si dichiara come storico.
            lacune.append(f"{f['citazione']} è abrogato ({f['nota_abrogazione'] or 'biblioteca: abrogato'}): non è usato come "
                          f"norma di riferimento; va tolto dal catalogo dell'istituto.")
            abrogate_note.append({"citazione": f["citazione"], "abrogata_da": f["nota_abrogazione"] or "biblioteca: abrogato",
                                  "decorrenza": "", "sede_vigente": ""})
            continue
        if n.nota_commi:
            f["comma_pertinente"], f["nota_commi"] = n.comma, n.nota_commi
        from .testo_norme import abrogazione_nelle_note

        nota_abr = abrogazione_nelle_note(n.chiave)
        if nota_abr:
            f["nota_abrogazione_note"] = nota_abr
            lacune.append(f"{f['citazione']}: le note di aggiornamento di Normattiva riportano l'abrogazione («{nota_abr}»); "
                          f"il testo resta stampato ma le sue frasi non sono riportate nella scheda.")
        cons = _cz_testo.norme_consolidate().get(n.chiave, {})
        if cons.get("stato") == "consolidata":
            f["consolidato"] = cons["modifiche"]
            passi = cons["modifiche"]
            lacune.append(f"{f['citazione']}: Normattiva stampa ancora le parole anteriori all'ultima modifica; nel registro di "
                          f"Lex il testo è aggiornato secondo le note ("
                          + "; poi ".join(f"«{m['vigenti']}», {m['fonte']}" for m in passi) + ")"
                          + (f". Vigono le parole dell'ultimo passaggio: «{passi[-1]['vigenti']}»." if len(passi) > 1 else "."))
        if _cz_testo.testo_non_aggiornato(n.chiave):
            f["testo_non_aggiornato"] = True
            lacune.append(f"{f['citazione']}: la biblioteca avvisa che le note di Normattiva riportano modifiche che potrebbero "
                          f"non risultare nel testo stampato; le frasi dell'articolo non sono copiate nella scheda e il testo "
                          f"va letto con le note.")
        riferimento.append(f)
        if f.get("applicabile_dal"):
            lacune.append(f"{f['citazione']}: testo unico della giustizia tributaria, si applica dal 1° gennaio 2027 (art. 131 "
                          f"d.lgs. 175/2024): fino ad allora vale la norma corrispondente del d.lgs. 546/1992.")
        if n.stato_biblioteca and n.stato_biblioteca != "vigente" and not n.nota_commi:
            lacune.append(f"{f['citazione']}: in biblioteca «{n.stato_biblioteca}»; verificare il comma applicabile.")
    abrogate = [dict(a) for a in ist.norme_abrogate] + [a for a in abrogate_note if all(
        a["citazione"] != b.get("citazione") for b in ist.norme_abrogate)]

    # Termini dell'istituto: il nome e il significato delle sole regole proprie (una regola condivisa con altri istituti,
    # come il decreto ingiuntivo nella scheda del TFR, non rende pertinente un passaggio sul suo tema).
    termini, scartate = termini_istituto(ist.nome, tuple(r for r in ist.regole if r == ist.id or _istituti_della_regola().get(r, 0) == 1)), []
    termini_orient = termini | _radici_descrizione(ist, riferimento)
    scartate_orient: list[str] = []
    # Giurisprudenza: solo il principio di diritto della pronuncia (frase intera che afferma una regola sull'articolo
    # con il suo atto: lex/conoscenza/principi.py) e solo se parla dell'istituto. Prima le Sezioni Unite, poi le più
    # recenti; prima le norme della conclusione. Il principio su una questione controversa va fra le questioni.
    for chiave in list(dict.fromkeys([f["chiave"] for v in sez["rimedi"] + sez["presupposti"] for f in v["fonti"]]
                                     + [f["chiave"] for f in riferimento])):
        for p in sorted(pronunce_per_norma(chiave), key=lambda p: (str(p.get("sezione", "")).upper() not in ("U", "UN", "SU"),
                                                                  -int(str(p.get("anno") or 0)[:4] or 0))):
            if not p.get("passaggio"):
                continue
            testo, massima = principio_della_pronuncia(p)
            if not testo:
                scartate_orient.append(p["estremi"])
                continue
            if not any(w.startswith(r) for w in re.findall(r"[a-z]+", principi.piano(testo)) for r in termini_orient):
                scartate.append(p["estremi"])
                continue
            voce = {"testo": testo, "provenienza": f"principio di diritto di una pronuncia che applica {p.get('citazione_norma') or chiave}",
                    "verifica": ("massima: fatti e motivazione della decisione non letti" if massima
                                 else "passaggio letto nel testo integrale della pronuncia: frase intera con il principio di diritto"),
                    "orientamento": "non classificato (lo valuta l'avvocato; nessuna prevalenza automatica)",
                    "fonti": [{"tipo": "pronuncia", "chiave": f"{p['organo']}|{p['numero']}/{p['anno']}",
                               "citazione": p["estremi"], "url": p.get("url", ""), "tipo_testo": p.get("tipo_testo", ""),
                               "data": p.get("data", ""), "versione": p.get("versione", ""), "norma": chiave}]}
            if not massima and principi.e_controversa(testo):
                if len(sez["questioni"]) < 6:
                    voce["etichetta"] = "Questione affrontata dalla pronuncia"
                    _aggiungi(sez["questioni"], voce)
                continue
            if len(sez["orientamenti"]) < 6:
                _aggiungi(sez["orientamenti"], voce)
                if massima:
                    lacune.append(f"{p['estremi']}: disponibile solo la massima; fatti e motivazione non letti.")
        if len(sez["orientamenti"]) >= 6 and len(sez["questioni"]) >= 6:
            break

    if scartate_orient:
        lacune.append(f"{len(scartate_orient)} passaggi delle pronunce non riportati fra gli orientamenti perché non contengono "
                      f"un principio di diritto leggibile sull'articolo (raccontano fatti o motivi delle parti, o la frase è "
                      f"troncata): {', '.join(scartate_orient[:6])}.")
    if scartate:
        lacune.append(f"{len(scartate)} passaggi con la motivazione della Corte scartati perché fuori tema "
                      f"(il principio cita la norma ma non parla dell'istituto): {', '.join(scartate[:6])}.")
    # Prove, oneri ed eccezioni dalle norme generali e speciali (lex/conoscenza/trasversali.py), ancorate al testo
    # vigente con il controllore di Lex: entrano solo negli istituti indicati per materia e rito.
    from lex.harness.controllo import _verifica_punto

    for v, punto in voci_per(ist.id):
        _verifica_punto(punto)
        if not punto.verificato:
            lacune.append(f"Voce «{v.id}» esclusa dal controllore: {punto.motivo}")
            continue
        _aggiungi(sez[v.sezione], _voce_punto(punto, f"norma {'generale' if len(v.istituti) > 3 else 'speciale'} "
                                                     f"dell'istituto (voce «{v.id}»)"), sez)
        if v.lacuna:
            lacune.append(v.lacuna)

    # Frasi esatte del testo vigente delle norme di riferimento (lex/conoscenza/testo_norme.py), controllate con le ancore;
    # poi, solo per le sezioni essenziali rimaste vuote, la norma generale della materia dichiarata come tale.
    from .testo_norme import punti_generali, punti_testo_unico, voci_dal_testo

    chiavi_rif = [f["chiave"] for f in riferimento]
    # Istituti con regole di Lex: le frasi delle norme completano solo le sezioni che le regole lasciano vuote (una norma
    # generale come l'art. 63 d.lgs. 165/2001 ha commi che non riguardano l'istituto).
    da_completare = {k for k, _ in SEZIONI if not sez[k]} if ist.regole else {k for k, _ in SEZIONI}
    aggiunte: dict[str, int] = {}
    for sezione, punto, etichetta, provenienza in voci_dal_testo(chiavi_rif) + punti_testo_unico(chiavi_rif):
        if sezione not in da_completare or (ist.regole and aggiunte.get(sezione, 0) >= 2):
            continue
        aggiunte[sezione] = aggiunte.get(sezione, 0) + 1
        _verifica_punto(punto)
        if not punto.verificato:
            lacune.append(f"Frase della norma esclusa dal controllore: {punto.motivo}")
            continue
        v = _voce_punto(punto, provenienza)
        if v:
            v["etichetta"] = etichetta
            v["verifica"] = "frase esatta del testo vigente (ancora letterale controllata)"
        _aggiungi(sez[sezione], v, sez)
    # Seconda revisione giuridica, causa B: competenza, rito, prescrizione e procedibilità dei reati NON si calcolano più
    # dal testo dell'articolo. Il calcolo leggeva male la pena («pena solo pecuniaria» per l'art. 499 c.p., reclusione
    # da tre a dodici anni; tribunale monocratico per le lesioni colpose a querela, che sono del giudice di pace) e
    # non conosceva la procedibilità a querela introdotta dalle riforme. Finché non c'è un lettore della pena
    # collaudato articolo per articolo, queste sezioni restano «da completare» e la pagina lo dichiara.
    from .speciali import nozione

    if ist.materia == "penale" and chiavi_rif and not ist.regole:
        # Completamento del lotto penale: procedibilità dalla frase dell'articolo, termine di querela dall'art. 124 c.p.,
        # competenza e rito solo per gli articoli che la legge nomina per numero (lex/conoscenza/penale.py).
        from .penale import punti_penali

        voci_pen, lacune_pen = punti_penali(chiavi_rif)
        for sezione, punto, etichetta in voci_pen:
            _verifica_punto(punto)
            if not punto.verificato:
                lacune.append(f"Voce penale esclusa dal controllore: {punto.motivo}")
                continue
            v = _voce_punto(punto, "testo vigente dell'articolo e norme sulla competenza che lo nominano")
            if v:
                v["etichetta"] = etichetta
            _aggiungi(sez[sezione], v, sez)
        lacune += lacune_pen
        lacune.append("Pena e prescrizione del reato non sono calcolate in automatico dal testo dell'articolo: vanno lette "
                      "sulla norma (art. 157 c.p.).")
    # Correzioni della revisione giuridica (lex/conoscenza/correzioni.py) e regola risultante dalle sentenze della Corte
    # costituzionale riportate nelle note del testo vigente.
    from . import correzioni as _cz
    from .correzioni import correzione as _correzione, punti as _punti_corr

    corr = _correzione(ist.id)
    da_aggiungere = list(_punti_corr(corr)) if corr else []
    if ist.materia == "contratti":
        # Completamento del lotto contratti: giudice e rito delle cause sul contratto, termini, rimedi e presupposti
        # scritti sul testo vigente, solo nelle sezioni ancora vuote (lex/conoscenza/contratti.py).
        from .contratti import punti_contratti

        from .testo_norme import ETICHETTA_NON_SINTESI as _NON_SINTESI

        vuote_c = {k for k in sez if not sez[k]}
        if sez["presupposti"] and all(v.get("etichetta") == _NON_SINTESI for v in sez["presupposti"]):
            vuote_c.add("presupposti_senza_nozione")
        voci_c, lacune_c = punti_contratti(ist.id_scheda, vuote_c)
        da_aggiungere += voci_c
        lacune += lacune_c
    # Termini perentori noti delle norme dell'istituto: si riportano sempre (lista chiusa, frase della norma).
    for chiave, ancora_t, testo_t in TERMINI_PERENTORI_NOTI:
        if chiave in chiavi_rif:
            da_aggiungere.append(("termini", Punto(testo_t, [Rif(chiave, ancora_t)]), "Termine perentorio dell'istituto"))
    if corr:
        for sezione, rx in corr.togli:
            for k in ([sezione] if sezione != "*" else list(sez)):
                prima = len(sez[k])
                sez[k][:] = [v for v in sez[k] if not re.search(rx, v["testo"], re.I)]
                if len(sez[k]) < prima:
                    lacune.append(f"Voci tolte da «{k}» dopo la revisione giuridica ({corr.motivo}): non pertinenti o errate.")
    def _aggiungi_regole(elenco) -> None:
        for sezione, punto, etichetta in elenco:
            _verifica_punto(punto)
            if not punto.verificato:
                lacune.append(f"Voce esclusa dal controllore: {punto.motivo}")
                if etichetta == "Termine perentorio dell'istituto":
                    lacune.append("Affermazione esclusa dal controllore: termine perentorio noto non riportato")
                continue
            v = _voce_punto(punto, "regola dell'istituto con le parole della norma vigente")
            if v:
                v["etichetta"] = etichetta
            _aggiungi(sez[sezione], v, sez)

    _aggiungi_regole(da_aggiungere)
    if ist.materia == "contratti":
        # La norma decisiva scritta dalla revisione giuridica va in testa alla sezione (ordinamento stabile).
        for k in sez:
            sez[k].sort(key=lambda v: v.get("etichetta") != _cz.Aggiunta.etichetta)
    # Corte costituzionale: per ogni norma usata dalla scheda (di riferimento o citata da una voce) la regola che risulta
    # dalle dichiarazioni di illegittimità annotate sul testo, solo per il comma colpito (lex/conoscenza/correzioni.py).
    from lex.harness.norme import NORME as _NORME, testo_norma as _testo_norma

    commi_usati: dict[str, set[str]] = {}
    for lista in sez.values():
        for v in lista:
            for f in v["fonti"]:
                if f.get("tipo") != "norma":
                    continue
                t_n = _testo_norma(f["chiave"])
                c = str(f.get("comma") or "") or (_cz.comma_dell_ancora(t_n.testo, f.get("ancora", "")) if t_n else "")
                commi_usati.setdefault(f["chiave"], set()).update({c} if c else set())
    senza_regola_cost: list[str] = []
    # La stessa norma può essere registrata con due chiavi («l107:1» e «l107_2015:1»): i commi usati e le pronunce già
    # trattate si contano per citazione.
    commi_cit: dict[str, set[str]] = {}
    for k, cc in commi_usati.items():
        commi_cit.setdefault(_NORME[k].citazione if k in _NORME else k, set()).update(cc)
    trattate: set[tuple[str, str]] = set()
    for chiave in list(dict.fromkeys(chiavi_rif + list(commi_usati))):
        for x in _cz.pronunce(chiave):
            fonte = fonte_norma(chiave)
            if fonte is None or (fonte["citazione"], x["estremi"]) in trattate:
                continue
            trattate.add((fonte["citazione"], x["estremi"]))
            if not _cz.riguarda(x, commi_cit.get(fonte["citazione"], set())) or not _cz.pertinente_alla_materia(
                    chiave, x["estremi"], ist.materia):
                continue   # colpisce un comma che la scheda non usa, o una materia diversa
            if x["storica"]:
                lacune.append(f"{fonte['citazione']}: {x['estremi']} riguarda un testo anteriore ({x['motivo_storica']}); non è "
                              f"riportata come regola attuale.")
                continue
            scritte = _cz.regola_scritta(chiave, x["estremi"])
            if scritte:
                prima_n = sum(len(v) for v in sez.values())
                _aggiungi_regole([(a.sezione, Punto(a.testo, [Rif(k, an) for k, an in a.rif]), a.etichetta) for a in scritte])
                if sum(len(v) for v in sez.values()) == prima_n and not any(
                        x["estremi"].split("n. ")[1] in v["testo"] for lst in sez.values() for v in lst):
                    senza_regola_cost.append(f"{fonte['citazione']} ({x['estremi']})")
                continue
            _aggiungi(sez["eccezioni"], _cz.voce_costituzionale(chiave, x, fonte), sez)
    if senza_regola_cost:
        lacune.append("Affermazione esclusa: manca la regola che risulta dalla dichiarazione di illegittimità costituzionale di "
                      + ", ".join(senza_regola_cost) + ".")
    # Voci da togliere dopo la revisione giuridica: valgono anche per le voci aggiunte dai passi automatici qui sopra, non
    # per le regole scritte dalla revisione stessa.
    if corr:
        for sezione, rx in corr.togli:
            for k in ([sezione] if sezione != "*" else list(sez)):
                prima = len(sez[k])
                sez[k][:] = [v for v in sez[k] if v.get("etichetta") == _cz.Aggiunta.etichetta or not re.search(rx, v["testo"], re.I)]
                if len(sez[k]) < prima and not any("Voci tolte da «" + k in x for x in lacune):
                    lacune.append(f"Voci tolte da «{k}» dopo la revisione giuridica ({corr.motivo}): non pertinenti o errate.")
    if corr:
        for da, a_sez, rx in corr.sposta:
            mosse = [v for v in sez[da] if re.search(rx, v["testo"], re.I)]
            sez[da][:] = [v for v in sez[da] if v not in mosse]
            sez[a_sez][:0] = [v for v in mosse if all(v["testo"] != w["testo"] for w in sez[a_sez])]
    if corr:
        for k in corr.in_testa:
            sez[k].sort(key=lambda v: v.get("etichetta") != _cz.Aggiunta.etichetta)   # ordinamento stabile
    # Segnaposto del caso concreto lasciati dalla regola («[luogo da completare]»): in una scheda generale si tolgono.
    for lista in sez.values():
        for v in lista:
            v["testo"] = re.sub(r"\s*\[[^\]\[]{0,60}da completare\]", "", v["testo"])
    # Dati di un caso concreto (importi, «la causa (€ …)») non entrano in una scheda generale.
    for k in list(sez):
        prima = len(sez[k])
        sez[k][:] = [v for v in sez[k] if not _CASO_CONCRETO.search(v["testo"])]
        if len(sez[k]) < prima:
            lacune.append(f"Voci di «{k}» con dati di un caso concreto escluse: la scheda generale riporta solo la regola.")

    # Disciplina speciale: le sezioni essenziali senza voce propria si cercano fra le norme speciali che nominano
    # l'istituto; se non c'è nulla la sezione resta «da completare» (mai la sola norma generale della materia).
    from lex.harness.norme import NORME as _NORME

    ricerca: dict[str, dict[str, Any]] = {}
    vuote = [k for k in ESSENZIALI if not sez[k]]
    # Reati: il rimedio civile (restituzioni e risarcimento, parte civile) è quello generale ed è corretto.
    if ist.materia == "penale" and "rimedi" in vuote:
        for sezione, punto, etichetta, provenienza in punti_generali(ist.materia, chiavi_rif, {"rimedi"}):
            _verifica_punto(punto)
            v = _voce_punto(punto, provenienza) if punto.verificato else None
            if v:
                v["etichetta"] = etichetta
                _aggiungi(sez["rimedi"], v, sez)
        vuote = [k for k in vuote if k != "rimedi" or not sez["rimedi"]]
    # Seconda revisione giuridica, causa A: la ricerca automatica delle norme che «nominano l'istituto» è spenta. Metteva
    # in «giudice e rito» e «termini» norme di competenza scelte per una parola del nome (foro erariale nel pubblico
    # impiego, foro delle successioni nella responsabilità degli amministratori, rito di famiglia per il Garante). Una
    # norma di competenza o un termine entrano solo da una regola di Lex o da una correzione della revisione giuridica;
    # altrimenti la sezione resta «da completare».
    for k in vuote:
        ricerca[k] = {"esito": "nessuna", "norme": [],
                      "cercato": "ricerca automatica per parole del nome dell'istituto spenta dopo la seconda revisione "
                                 "giuridica: la norma entra solo da una regola di Lex o dalla revisione"}
    # Presupposti: se nessuna voce dà la nozione o la fattispecie, la si cerca fra le frasi delle norme dell'istituto.
    from .testo_norme import ETICHETTA_NON_SINTESI

    senza_nozione = bool(sez["presupposti"]) and all(v.get("etichetta") == ETICHETTA_NON_SINTESI for v in sez["presupposti"])
    if senza_nozione:
        punto = nozione(chiavi_rif, {v["testo"] for lst in sez.values() for v in lst})
        if punto is not None:
            _verifica_punto(punto)
            v = _voce_punto(punto, f"nozione nel testo di {_NORME[punto.rif[0].chiave].citazione}") if punto.verificato else None
            if v:
                v["etichetta"] = "Nozione o fattispecie nel testo della norma"
                sez["presupposti"].insert(0, v)
                senza_nozione = False
        if senza_nozione:
            lacune.append("Presupposti: le norme dell'istituto non contengono una frase che dia la nozione o la fattispecie; "
                          "le voci riportano il testo della norma, non la sintesi dei presupposti.")

    # Questioni mirate su una norma (es. giudicato implicito sulla giurisdizione, art. 37 c.p.c.): passaggi letti che
    # contengono il tema e la motivazione della Corte; nessuna prevalenza automatica.
    for q in questioni_per(ist.id):
        trovate = 0
        for p in pronunce_per_norma(q.norma):
            testo = principio_della_pronuncia(p)[0] if p.get("passaggio") else ""
            if not testo or not re.search(q.tema, testo, re.I):
                continue
            voce = {"testo": testo, "etichetta": q.titolo,
                    "provenienza": f"motivazione di una pronuncia sull'{p.get('citazione_norma') or q.norma}",
                    "verifica": "passaggio letto nel testo integrale della pronuncia",
                    "orientamento": "non classificato (lo valuta l'avvocato; nessuna prevalenza automatica)",
                    "fonti": [{"tipo": "pronuncia", "chiave": f"{p['organo']}|{p['numero']}/{p['anno']}",
                               "citazione": p["estremi"], "url": p.get("url", ""), "tipo_testo": p.get("tipo_testo", ""),
                               "data": p.get("data", ""), "versione": p.get("versione", ""), "norma": q.norma}]}
            _aggiungi(sez["questioni"], voce)
            trovate += 1
            if trovate >= 6:
                break
        if not trovate:
            lacune.append(f"Nessuna pronuncia letta con la motivazione su: {q.titolo}.")

    # Prassi dell'Agenzia delle Entrate e dell'INPS che cita le norme dell'istituto: passaggio letto, con estremi; è
    # l'interpretazione dell'amministrazione, non una fonte del diritto (lo si dichiara nella voce).
    for chiave in [f["chiave"] for f in riferimento]:
        for p in prassi_per_norma(chiave):
            if len(sez["prassi"]) >= 6:
                break
            _aggiungi(sez["prassi"], {
                "testo": p["passaggio"], "etichetta": f"{p['ente']}: {p['tipo'].lower()}",
                "provenienza": f"documento di prassi che cita {p.get('citazione_norma') or chiave}",
                "verifica": "passaggio letto nel testo del documento; interpretazione dell'amministrazione, non vincola il giudice",
                "fonti": [{"tipo": "prassi", "chiave": chiave_prassi(p), "citazione": p["estremi"], "url": p.get("url", ""),
                           "tipo_testo": p.get("tipo_testo", ""), "data": p.get("data", ""), "versione": p.get("versione", ""),
                           "norma": chiave}]})

    # Modifiche stampate nel testo ma non ancora in vigore (art. 27 d.lgs. 116/2017, dal 31 ottobre 2027): una voce che
    # riporta le parole future («giudice di pace» nell'art. 485 c.c.) si toglie e si scrive la regola di oggi.
    from . import non_in_vigore as _niv

    rinviate: list[str] = []
    for k in list(sez):
        tieni = []
        for v in sez[k]:
            toccate = [f["chiave"] for f in v["fonti"] if f.get("tipo") == "norma" and _niv.modifiche(f["chiave"], oggi)]
            if toccate and v.get("etichetta") not in (_cz.Aggiunta.etichetta, _niv.ETICHETTA) and any(
                    _niv.dice_il_testo_futuro(c, v["testo"], oggi) for c in toccate):
                rinviate += toccate
                continue
            tieni.append(v)
        sez[k][:] = tieni
    for chiave in dict.fromkeys(rinviate + [c for c in chiavi_rif if _niv.modifiche(c, oggi)]):
        f_r = fonte_norma(chiave)
        v_r = _niv.voce(chiave, f_r, oggi) if f_r else None
        if v_r:
            parole = " ".join(a + " " + b for a, b in _niv.modifiche(chiave, oggi))
            _aggiungi(sez["giudice_rito" if re.search(r"giudice|tribunale|pretore|corte", parole) else "eccezioni"], v_r, sez)
    if rinviate:
        lacune.append("Voci tolte perché riportavano come vigenti parole che entrano in vigore il 31 ottobre 2027 (art. 27 "
                      "d.lgs. 116/2017): " + ", ".join(dict.fromkeys(_NORME[c].citazione for c in rinviate if c in _NORME)) + ".")
    motivi = {
        "presupposti": "nessuna regola con inquadramento ancorato al testo vigente",
        "eccezioni": "nessuna avvertenza della regola con norma citata verificata",
        "termini": "da completare: nessun termine proprio o speciale dell'istituto (la sola prescrizione generale non basta)",
        "rimedi": "nessuna conclusione verificata nelle regole dell'istituto",
        "giudice_rito": "da completare: nessuna norma propria o speciale su giudice e rito (la sola norma generale della "
                        "materia non basta)",
        "prove_oneri": "nessuna affermazione su oneri e prove ancorata al testo vigente nelle regole dell'istituto",
        "documenti": "nessun dato da raccogliere indicato dalle regole",
        "questioni": "nessuna questione interpretativa con norma citata verificata",
        "orientamenti": "nessun principio di diritto leggibile nelle pronunce lette che citano le norme dell'istituto",
        "prassi": "nessun documento di prassi letto che cita le norme dell'istituto",
    }
    sezioni = {k: _sezione(sez[k], motivi[k]) for k, _ in SEZIONI}
    if not sez["prassi"] and ist.materia not in MATERIE_PRASSI:
        del sezioni["prassi"]   # la prassi dell'Agenzia delle Entrate e dell'INPS non riguarda questa materia
    fonti: dict[str, dict[str, Any]] = {}
    for f in riferimento + [f for s in sezioni.values() for v in s["voci"] for f in v["fonti"]]:
        if f["tipo"] == "norma" and any(g["tipo"] == "norma" and g["citazione"] == f["citazione"] for g in fonti.values()):
            continue  # stessa norma registrata con due chiavi («cpc:473bis69» e «cpc:473bis.69»)
        fonti.setdefault(f["tipo"] + ":" + f["chiave"], {k: v for k, v in f.items() if k not in ("comma", "ancora")})
    mancanti = [titolo for k, titolo in SEZIONI if k in sezioni and sezioni[k]["stato"] == "mancante"]
    if mancanti:
        lacune.insert(0, "Sezioni senza fonte: " + ", ".join(mancanti) + ".")
    if not ist.regole:
        lacune.insert(0, "Nessuna regola di Lex per questo istituto: la scheda riporta " + (
            "le norme di riferimento e le voci ancorate al loro testo." if any(sezioni[k]["voci"] for k, _ in SEZIONI)
            else "solo le norme di riferimento."))
    sintesi = (corr.sintesi if corr and corr.sintesi else _sintesi(ist, rimedi_sintesi, giudici, riferimento))
    for f in fonti.values():
        if f.get("stato") == "abrogata":
            lacune.append(f"{f['citazione']} è citato come norma abrogata ({f['nota_abrogazione']}): vale per i fatti e i "
                          f"giudizi anteriori secondo la disciplina transitoria, non come diritto vigente.")
    segnalati = [e for e in errori_segnalati().get(ist.id_scheda, []) if e.get("stato") != "ricontrollato"]
    for e in reversed(segnalati):
        lacune.insert(0, ("Errore segnalato dalla revisione giuridica, non ancora corretto" if e["stato"] == "aperto" else
                          f"Errore segnalato dalla revisione giuridica, corretto il {_data_breve(e.get('corretto_il', ''))} e non "
                          f"ancora ricontrollato dal valutatore") + f" ({e['sezione']}): {e['errore'][:400]}"
                      + (f" Regola corretta indicata: {e['regola_corretta'][:400]}" if e["stato"] == "aperto" and
                         e.get("regola_corretta") else ""))
    contenuto = {"sezioni": sezioni, "fonti": list(fonti.values()), "strumenti": strumenti, "lacune": lacune,
                 "sintesi": sintesi, "norme_abrogate": abrogate, "ricerca_speciale": ricerca}
    if ist.extra.get("sinonimi") or ist.extra.get("situazioni"):
        # Descrizioni per trovare la scheda: non sono affermazioni giuridiche (dati/descrizioni_istituti.json).
        tolti_s = corr.togli_sinonimi if corr else ()
        tolte_sit = corr.togli_situazioni if corr else ()
        contenuto["descrizione"] = {"natura": "descrizione, non affermazione giuridica",
                                    "sinonimi": [x for x in ist.extra.get("sinonimi", []) if x not in tolti_s],
                                    "situazioni": [x for x in ist.extra.get("situazioni", [])
                                                   if not any(re.search(r, x, re.I) for r in tolte_sit)]}
    if ist.extra.get("fonte_struttura"):
        contenuto["struttura"] = ist.extra["fonte_struttura"]
    return {
        "id": ist.id_scheda, "istituto": ist.id, "materia": ist.materia, "titolo": ist.nome,
        # Le partizioni ricavate dai codici senza regola di Lex sono pagine di norma (vista per articoli), non istituti:
        # Lex non le usa come scheda dell'istituto.
        "tipo": "pagina_di_norma" if ist.origine == "struttura" and not ist.regole else "istituto",
        "regole": list(ist.regole), "pipeline": PIPELINE, **contenuto,
        "fonti_dirette": len(fonti), "sezioni_compilate": len(sezioni) - len(mancanti),
        # Una scheda con un errore segnalato dalla revisione giuridica non è «verificata» finché il valutatore non l'ha
        # riletta (lex/conoscenza/dati/errori_segnalati.json): il controllo automatico dice solo che le frasi sono ancorate.
        "sezioni_mancanti": mancanti, "stato_verifica": ("lacune" if segnalati else stato_verifica(
            sezioni, lacune, ricerca, senza_nozione, _illegittimita_senza_regola(chiavi_rif))),
        "errori_segnalati": segnalati,
        "dipendenze": {k: v.get("versione", "") for k, v in fonti.items()},
        "impronta": impronta(contenuto),
    }


ERRORI_SEGNALATI = DATI / "errori_segnalati.json"


@lru_cache(maxsize=1)
def errori_segnalati() -> dict[str, list[dict[str, Any]]]:
    """Errori pericolosi segnalati dalla revisione giuridica, per ID di scheda."""
    try:
        return json.loads(ERRORI_SEGNALATI.read_text(encoding="utf-8")).get("schede", {})
    except (OSError, ValueError):
        return {}


def _data_breve(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso


def _illegittimita_nelle_note(chiave: str) -> list[str]:
    """Le sentenze della Corte costituzionale che, secondo le note di aggiornamento del testo vigente, hanno dichiarato
    illegittima una parte dell'articolo («La Corte costituzionale, con sentenza 1-10 giugno 1966, n. 63 … ha dichiarato
    l'illegittimità»)."""
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None:
        return []
    out = []
    for m in re.finditer(r"Corte [Cc]ostituzionale,?\s+con (?:la )?sentenza\s+([^,]{0,40}?(\d{4}))?,?\s*n\.\s*(\d+)"
                         r"[^;]{0,300}?ha dichiarato l'illegittimit", t.testo):
        anno = m.group(2) or ""
        voce = f"Corte cost. n. {m.group(3)}" + (f"/{anno}" if anno else "")
        if voce not in out:
            out.append(voce)
    return out[:6]


def _radici_descrizione(ist: Istituto, riferimento: list[dict[str, Any]]) -> frozenset[str]:
    """Radici delle parole dei sinonimi dell'istituto e delle rubriche delle sue norme (per la pertinenza dei passaggi)."""
    from lex.harness.norme import normalizza

    testi = list(ist.extra.get("sinonimi", [])) + [f.get("rubrica", "") for f in riferimento]
    return frozenset(w[:7] for t in testi for w in re.findall(r"[a-z]+", normalizza(t)) if len(w) >= 6 and w not in
                     _PAROLE_GENERICHE)


# Racconto dello svolgimento del processo (chi ha convenuto chi, che cosa ha chiesto la parte): non è un orientamento.
_PAROLE_GENERICHE = frozenset("disposizioni generali articolo articoli codice decreto legislativo norme comma commi".split())


def principio_della_pronuncia(p: dict[str, Any]) -> tuple[str, bool]:
    """(principio di diritto, è una massima). Il principio è letto nel testo intero della pronuncia da
    scripts/conoscenza_passaggi_pronunce.py (campo ``principio``); per le fonti che hanno solo il passaggio ritagliato
    (giustizia amministrativa, ricerche mirate) vale solo se il ritaglio contiene la frase intera."""
    from .citazioni import modello_citazione

    modello = modello_citazione(p.get("citazione_norma") or "")
    if "principio" in p:
        # Riletto con le regole di oggi: una regola che si stringe vale subito, senza rileggere gli archivi.
        massima = p.get("principio_da") == "massima"
        return (principi.principio(p["principio"], modello, massima=massima) if p["principio"] else ""), massima
    massima = p.get("tipo_testo") == "massima"
    return principi.principio(p.get("passaggio") or "", modello, massima=massima, intero=massima), massima


def _sintesi(ist: Istituto, rimedi: list[str], giudici: list[str], riferimento: list[dict[str, Any]]) -> str:
    parti = []
    if rimedi:
        parti.append(rimedi[0].rstrip("."))
    if giudici and giudici[0] not in " ".join(parti):
        parti.append(giudici[0].rstrip("."))
    if parti:
        return "; ".join(parti) + "."
    if riferimento:
        return "Norme di riferimento: " + ", ".join(f["citazione"] for f in riferimento[:4]) + "."
    return "Scheda in attesa di fonti."


def stato_verifica(sezioni: dict[str, Any], lacune: list[str], ricerca: dict[str, Any] | None = None,
                   senza_nozione: bool = False, illegittimita: bool = False) -> str:
    """Tre stati, detti da avvocato (regola di blocco della revisione giuridica):
    - «lacune»: manca una sezione essenziale (giudice e termini non si reggono mai sulla sola norma generale: senza norma
      propria o speciale la sezione è «da completare»), un'affermazione è stata esclusa (anche un termine perentorio noto),
      i presupposti non danno la nozione, oppure un articolo dell'istituto è stato dichiarato incostituzionale e la regola
      risultante non è stata scritta;
    - «completa_norme_generali»: tutto presente, ma il rimedio si regge solo sulla norma generale (es. art. 185 c.p.);
    - «verificata»: ogni sezione essenziale ha una norma propria o speciale dell'istituto.
    «da_riesaminare» lo decide la riconvalida, quando cambia una fonte dopo la generazione."""
    if any(sezioni[k]["stato"] == "mancante" for k in ESSENZIALI):
        return "lacune"
    if any(x.startswith(("Affermazione esclusa", "Sezione incompleta")) for x in lacune) or senza_nozione or illegittimita:
        return "lacune"
    if any(all(v.get("etichetta") == ETICHETTA_GENERALE for v in sezioni[k]["voci"]) for k in ESSENZIALI):
        return "completa_norme_generali"
    return "verificata"


def _illegittimita_senza_regola(chiavi: list[str]) -> bool:
    """Un articolo dell'istituto ha nelle note una dichiarazione di illegittimità di cui non si è letto il dispositivo."""
    from .correzioni import pronunce

    return any(_illegittimita_nelle_note(k) and not pronunce(k) for k in chiavi)


def testi_ricerca(scheda: dict[str, Any]) -> str:
    """Il testo su cui si cerca (senza embeddings): titolo, materia, sintesi, voci e citazioni delle fonti."""
    parti = [scheda["titolo"], scheda["materia"], scheda.get("sintesi", ""), scheda["istituto"].replace("_", " ")]
    d = scheda.get("descrizione") or {}
    parti += list(d.get("sinonimi", [])) + list(d.get("situazioni", []))
    for s in scheda["sezioni"].values():
        for v in s["voci"]:
            parti.append(v["testo"])
    parti += [f.get("citazione", "") + " " + f.get("rubrica", "") for f in scheda["fonti"]]
    return re.sub(r"\s+", " ", " ".join(parti))
