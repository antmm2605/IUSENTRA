"""Gli articoli citati negli appunti telegrafici dell'avvocato: quale rimedio indicano.

Chi scrive in modo telegrafico («Sent. trib. notif. 4/11, art. 342 c.p.c., 30 gg», «Fumus e periculum, art. 700 c.p.c.»,
«istanza ex art. 47 d.lgs. 546/92») non nomina il rimedio: lo indica con l'articolo che lo regola. Questo modulo legge le
citazioni «art./artt./ex N [codice]» e «N codice» e restituisce le regole del catalogo che quegli articoli regolano.

Non decide da solo (riconoscimento.py, modalità S):
- se S tace o chiede soltanto di che cosa si tratta, una sola regola indicata dagli articoli, con il codice scritto e
  senza segni che il testo parli di un atto da impugnare, decide; altrimenti le regole citate vanno in testa alle scelte;
- se S ha deciso una regola che gli articoli non indicano, si chiede fra quella e le regole citate.

Un articolo conta solo con il suo codice (scritto dopo il numero, o poco prima della citazione), salvo pochi numeri che
nella pratica indicano un solo istituto anche senza codice (700, 669-terdecies, 348-bis, 17-bis, 10-quater, 2932).
Le corrispondenze articolo-istituto sono quelle dei codici vigenti (c.p.c., c.c., c.p., c.p.p., d.lgs. 14/2019,
d.lgs. 546/1992, l. 212/2000, d.lgs. 218/1997, c.p.a.); ogni regola cita poi le proprie norme lette in biblioteca.
"""
from __future__ import annotations

import re

from lex.voce_giuridica.suffissi import ALTERNATIVE

from .norme import piano

# Codici: (nome, espressione sul testo piano).
_CODICI: tuple[tuple[str, re.Pattern], ...] = (
    ("ccii", re.compile(r"\bccii\b|c\.\s?c\.\s?i\.\s?i\.|codice della crisi|d\.?\s?lgs\.?\s*(?:n\.?\s*)?14/2019")),
    ("cpc", re.compile(r"\bc\.?\s?p\.?\s?c\b\.?|\bcpc\b|codice di procedura civile")),
    ("cpp", re.compile(r"\bc\.?\s?p\.?\s?p\b\.?|\bcpp\b|codice di procedura penale")),
    ("cpa", re.compile(r"\bc\.?\s?p\.?\s?a\b\.?|\bcpa\b|codice del processo amministrativo")),
    ("cp", re.compile(r"\bc\.\s?p\.(?!\s?[cpa]\b)|\bcp\b|codice penale")),
    ("cc", re.compile(r"\bc\.\s?c\.(?!\s?i)|\bcc\b(?!\s?i)|codice civile")),
    ("546", re.compile(r"546\s?(?:/|del)\s?(?:19)?92\b|processo tributario")),
    ("212", re.compile(r"212\s?(?:/|del)\s?2000\b|statuto (?:dei diritti )?del contribuente")),
    ("218", re.compile(r"218\s?(?:/|del)\s?(?:19)?97\b")),
)
_SUFFISSO = rf"(?:\s?-?\s?(?:{ALTERNATIVE}))?"
_NUMERO = re.compile(r"(\d{1,4})(" + _SUFFISSO + r")")
# «art. 342», «artt. 339-341», «ex 700», «art. 268 ss.»: la lista di numeri dopo la parola che li introduce.
_LISTA = re.compile(r"\b(?:artt?\.?|articol[oi]|ex(?: art\.?)?)\s*((?:\d{1,4}" + _SUFFISSO +
                    r"(?:\s?(?:,|e|-|/|ss\.?|segg?\.?|e ss\.?)\s?)*)+)")
# «700 cpc», «268 ccii», «47 d.lgs. 546/92» senza «art.».
_DIRETTO = re.compile(r"(?<![\d/.,])(\d{1,4}" + _SUFFISSO + r")\s?(?:ss\.?\s?)?(?=c\.?\s?p\.?\s?[cpa]\b|cpc\b|cpp\b|ccii\b|c\.\s?c\.|d\.?\s?lgs)")

# (codice, articolo) -> regola. Gli intervalli valgono per ogni articolo compreso.
_MAPPA: dict[tuple[str, str], str] = {}


def _metti(codice: str, articoli, regola: str) -> None:
    for a in articoli:
        _metti_uno(codice, str(a), regola)


def _metti_uno(codice: str, articolo: str, regola: str) -> None:
    _MAPPA[(codice, articolo)] = regola


_metti("cpc", ("339", "341", "342", "343", "345", "348bis", "350", "351"), "civ_appello")
_metti("cpc", ("360", "360bis", "362", "365", "366", "369", "370", "375", "380bis"), "civ_cassazione")
_metti("cpc", ("395", "396", "398"), "civ_revocazione")
_metti("cpc", ("404",), "civ_opposizione_terzo")
_metti("cpc", ("42", "43", "47"), "civ_regolamento_competenza")
_metti("cpc", ("163", "163bis"), "civ_citazione")
_metti("cpc", ("166", "167"), "comparsa_risposta")
_metti("cpc", ("171ter",), "civ_memorie_171ter")
_metti("cpc", ("700",), "cau_700")
_metti("cpc", ("669terdecies",), "cau_reclamo")
_metti("cpc", ("670", "671"), "cau_sequestro")
_metti("cpc", ("696", "696bis"), "cau_atp")
_metti("cpc", ("692",), "cau_istruzione_preventiva")
_metti("cpc", ("633", "641"), "mon_ricorso_credito")
_metti("cpc", ("645",), "mon_opposizione_di")
_metti("cpc", ("650",), "mon_opposizione_tardiva")
_metti("cpc", ("642", "648"), "mon_provvisoria_esecuzione")
_metti("cpc", ("615",), "es_opposizione_esecuzione")
_metti("cpc", ("617",), "opposizione_atti_esecutivi")
_metti("cpc", ("619",), "es_opposizione_terzo")
_metti("cpc", ("492bis",), "es_ricerca_beni")
_metti("cpc", ("495",), "es_conversione_pignoramento")
_metti("cpc", ("543",), "es_pignoramento_terzi")
_metti("cpc", ("555",), "es_pignoramento_immobiliare")
_metti("cpc", ("513", "518"), "es_pignoramento_mobiliare")
_metti("cpc", ("612",), "es_obblighi_fare")
_metti("cpc", ("414",), "lav_ricorso_414")
_metti("cpc", ("433", "434"), "lav_appello")
_metti("cc", ("2932",), "con_esecuzione_2932")
_metti("cc", ("1385",), "caparra_confirmatoria")
_metti("cc", ("1453",), "con_risoluzione")
_metti("cc", ("1418",), "con_nullita")
_metti("cc", ("1427", "1439", "1441"), "con_annullamento")
_metti("cc", ("1447", "1448"), "con_rescissione")
_metti("cc", ("2050",), "rc_attivita_pericolose")
_metti("cc", ("2051",), "rc_cose_in_custodia")
_metti("cc", ("2054",), "rc_sinistro")
_metti("cc", ("1158",), "dr_usucapione")
_metti("cc", ("1168",), "pos_reintegrazione")
_metti("cc", ("1170",), "pos_manutenzione")
_metti("cc", ("1171", "1172"), "pos_nuova_opera_danno_temuto")
_metti("cc", ("949",), "dr_negatoria")
_metti("cc", ("1079",), "dr_confessoria")
_metti("cc", ("950",), "dr_regolamento_confini")
_metti("cc", ("1129",), "dr_revoca_amministratore")
_metti("cc", ("2377", "2378"), "soc_impugnazione_delibere")
_metti("cc", ("2437",), "soc_recesso_socio")
_metti("cc", ("2392", "2393", "2394", "2476"), "soc_responsabilita_amministratori")
_metti("cc", ("484",), "suc_beneficio_inventario")
_metti("cc", ("519",), "suc_rinuncia_eredita")
_metti("cc", ("533",), "suc_petizione_eredita")
_metti("cc", ("553", "554"), "suc_riduzione")
_metti("cc", ("713",), "suc_divisione")
_metti("cc", ("1283",), "ban_anatocismo")
_metti("cc", ("1815",), "ban_usura")
_metti("ccii", [str(n) for n in range(268, 278)], "crisi_liquidazione_controllata")
_metti("ccii", [str(n) for n in range(278, 284)], "crisi_esdebitazione")
_metti("ccii", [str(n) for n in range(67, 74)], "crisi_ristrutturazione_consumatore")
_metti("ccii", [str(n) for n in range(12, 26)], "crisi_composizione_negoziata")
_metti("ccii", [str(n) for n in range(84, 121)], "crisi_concordato_preventivo")
_metti("cpp", ("593",), "pen_appello")
_metti("cpp", ("606", "607", "610", "611"), "pen_cassazione")
_metti("cpp", ("309", "310"), "pen_riesame")
_metti("cpp", ("444", "446", "448"), "pen_patteggiamento")
_metti("cpp", ("438", "441", "442"), "pen_abbreviato")
_metti("cpp", ("464bis",), "pen_messa_alla_prova")
_metti("cpp", ("336", "337"), "pen_querela")
_metti("cpp", ("340",), "pen_remissione_querela")
_metti("cpp", ("410",), "pen_opposizione_archiviazione")
_metti("cpp", ("74", "76", "78", "79"), "pen_parte_civile")
_metti("cpp", ("666", "670"), "pen_esecuzione")
_metti("cp", ("120", "124"), "pen_querela")
_metti("cp", ("152",), "pen_remissione_querela")
_metti("cp", ("168bis",), "pen_messa_alla_prova")
_metti("546", ("47",), "sospensione_tributaria")
_metti("546", ("17bis",), "reclamo_mediazione_tributaria")
_metti("546", ("18", "19", "21", "22"), "ricorso_tributario")
_metti("546", ("51", "52", "53"), "appello_tributario")
_metti("212", ("10quater", "10quinquies"), "trib_autotutela")
_metti("cpa", ("55", "56"), "amm_sospensiva")
_metti("cpa", ("29", "41"), "ricorso_tar")
_metti("cpa", ("116",), "accesso_atti")
_metti("cpa", ("117",), "silenzio")
_metti("cpa", ("112", "114"), "ottemperanza")
_metti("cpa", ("119", "120"), "appalti_120")
# Numeri che nella pratica indicano un solo istituto anche senza il codice scritto.
_DA_SOLI: dict[str, tuple[str, str]] = {
    "700": ("cpc", "cau_700"), "669terdecies": ("cpc", "cau_reclamo"), "348bis": ("cpc", "civ_appello"),
    "17bis": ("546", "reclamo_mediazione_tributaria"), "10quater": ("212", "trib_autotutela"),
    "10quinquies": ("212", "trib_autotutela"), "2932": ("cc", "con_esecuzione_2932"), "171ter": ("cpc", "civ_memorie_171ter"),
}
# Regole che sono un atto da proporre per primo (non un rimedio contro un altro atto): con queste parole nel testo
# l'articolo può indicare l'atto ricevuto o già proposto, non quello da fare.
_ATTI_DI_PARTENZA = frozenset({"mon_ricorso_credito", "cau_700", "cau_sequestro", "cau_atp", "cau_istruzione_preventiva",
                               "lav_ricorso_414", "civ_citazione", "ricorso_tributario", "ricorso_tar", "pen_querela",
                               "crisi_liquidazione_controllata", "crisi_ristrutturazione_consumatore",
                               "crisi_concordato_preventivo", "crisi_composizione_negoziata"})
_ATTO_RICEVUTO = re.compile(r"rigett|respint|accolt|emess|concess|negat|impugn|oppor|opposizion|reclam|\bcontro (?:il|l|la|lo)\b|"
                            r"\bavverso\b|notificat")
_VICINO = 60          # caratteri entro cui il codice si lega alla citazione


def _norma_numero(n: str) -> str:
    return re.sub(r"[\s-]", "", n)


def _codice_vicino(t: str, inizio: int, fine: int) -> str | None:
    """Il codice scritto subito dopo la citazione (entro _VICINO caratteri), o subito prima."""
    dopo, prima = t[fine:fine + _VICINO], t[max(0, inizio - _VICINO):inizio]
    trovati = []
    for nome, espr in _CODICI:
        m = espr.search(dopo)
        if m:
            trovati.append((m.start(), nome))
    if trovati:
        return min(trovati)[1]
    trovati = []
    for nome, espr in _CODICI:
        for m in espr.finditer(prima):
            trovati.append((-m.end(), nome))
    return min(trovati)[1] if trovati else None


def _numeri(lista: str) -> list[str]:
    """I numeri di una lista «339-341», «268 ss.», «47, 52»; un intervallo vale per gli articoli che comprende."""
    nums = [_norma_numero(a + b) for a, b in _NUMERO.findall(lista)]
    if re.fullmatch(r"\s*\d{1,4}\s?-\s?\d{1,4}\s*", lista.strip(" ,.;")):
        a, b = (int(x) for x in re.findall(r"\d+", lista))
        if 0 < b - a <= 15:
            nums = [str(n) for n in range(a, b + 1)]
    return nums


# Rimedio escluso dal testo: «non vuole il trasferimento coattivo ex 2932», «senza ricorso ex 700».
_NEGATO = re.compile(r"non (?:vuole|voglio|vogliamo|vogliono|chiede|chiediamo|intende|intendiamo|interessa|serve)|\bniente\b|"
                     r"\bsenza\b|esclud|esclus|anziche|invece (?:del|della|dell|di)|\bno (?:al|alla|all)\b")
_RICHIESTA = re.compile(r"richiesta dell avvocato\s*:?\s*(.+?)(?:\bfatti del fascicolo\b|$)")


def _negato(t: str, inizio: int) -> bool:
    prima = re.split(r"[.;:?!]", t[max(0, inizio - 60):inizio])[-1]
    return bool(_NEGATO.search(prima))


def citati(testo: str) -> list[tuple[str, bool]]:
    """Le regole indicate dagli articoli citati, nell'ordine del testo: (regola, codice scritto). Nel formato a
    intestazione contano solo gli articoli della richiesta dell'avvocato: quelli dei fatti sono la storia della pratica
    (la diffida ex 1454 già inviata), non il rimedio chiesto. Un rimedio negato dal testo non conta."""
    t = piano(testo)
    m = _RICHIESTA.search(t)
    if m:
        t = m.group(1)
    out: list[tuple[str, bool]] = []
    negati: set[str] = set()

    def aggiungi(regola: str | None, scritto: bool, inizio: int = -1) -> None:
        if not regola:
            return
        if inizio >= 0 and _negato(t, inizio):
            negati.add(regola)
            return
        if regola not in [r for r, _ in out]:
            out.append((regola, scritto))

    for m in _LISTA.finditer(t):
        codice = _codice_vicino(t, m.start(), m.end())
        for n in _numeri(m.group(1)):
            if codice:
                aggiungi(_MAPPA.get((codice, n)), True, m.start())
            elif n in _DA_SOLI:
                aggiungi(_DA_SOLI[n][1], False, m.start())
    for m in _DIRETTO.finditer(t):
        n = _norma_numero(m.group(1))
        codice = _codice_vicino(t, m.end(), m.end())
        if codice:
            aggiungi(_MAPPA.get((codice, n)), True, m.start())
    for n, (_codice, regola) in _DA_SOLI.items():
        cifre, suffisso = re.match(r"(\d+)(\D*)", n).groups()
        espr = (r"\b" + cifre + r"\s?-?\s?" + suffisso + r"\b") if suffisso else (r"(?:\bex|\bartt?\.?)\s*" + cifre + r"\b")
        trovato = re.search(espr, t)
        if trovato:
            aggiungi(regola, False, trovato.start())
    return [(r, scritto) for r, scritto in out if r not in negati]


def regole_citate(testo: str) -> list[str]:
    return [r for r, _ in citati(testo)]


def puo_decidere(regola: str, testo: str) -> bool:
    """La citazione basta a decidere? Codice scritto (o numero che vale da solo) e, per un atto di partenza, nessun segno
    che il testo parli dell'atto ricevuto o da impugnare (il ricorso ex 633 notificato chiede l'opposizione)."""
    return not (regola in _ATTI_DI_PARTENZA and _ATTO_RICEVUTO.search(piano(testo)))


# Rimedio citato insieme all'atto che impugna: vale il rimedio (il reclamo ex 669-terdecies contro l'ordinanza ex 700).
_PREVALE: dict[str, frozenset[str]] = {
    "cau_reclamo": frozenset({"cau_700", "cau_sequestro", "cau_atp", "cau_istruzione_preventiva"}),
    "mon_opposizione_di": frozenset({"mon_ricorso_credito"}),
    "mon_opposizione_tardiva": frozenset({"mon_ricorso_credito", "mon_opposizione_di"}),
    "es_opposizione_esecuzione": frozenset({"es_pignoramento_mobiliare", "es_pignoramento_immobiliare", "es_pignoramento_terzi"}),
    "opposizione_atti_esecutivi": frozenset({"es_pignoramento_mobiliare", "es_pignoramento_immobiliare", "es_pignoramento_terzi"}),
    "appello_tributario": frozenset({"ricorso_tributario"}),
    "pen_opposizione_archiviazione": frozenset({"pen_querela"}),
    "pen_remissione_querela": frozenset({"pen_querela"}),
}


def rimedi_citati(testo: str) -> list[tuple[str, bool]]:
    """Come ``citati``, senza gli atti impugnati da un rimedio citato nello stesso testo."""
    c = citati(testo)
    via = set().union(*(_PREVALE.get(r, frozenset()) for r, _ in c)) if c else set()
    return [(r, s) for r, s in c if r not in via]
