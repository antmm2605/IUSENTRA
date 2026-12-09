"""Passo 2 dell'harness: i fatti scritti dall'avvocato, letti senza supporre nulla.

Si estraggono soltanto dati presenti nel testo (date, importi con la parola che li qualifica, parti con il loro ruolo,
luoghi di residenza o sede, immobile) e i segnali che le regole giuridiche usano (caparra confirmatoria, diffida
ex art. 1454 c.c., mediazione non avviata, rinuncia all'esecuzione in forma specifica…). Un dato che non c'è resta
vuoto: la risposta lo chiede o lo segna «[da completare]».
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .norme import piano

_DATA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_IMPORTO = re.compile(r"(?:€|euro)\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)(?!\s*%)"
                      r"|(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:€|euro)", re.I)
_NOME = r"([A-ZÀ-Ý][\w'’À-ÿ]+(?:\s+(?:di\s+|de\s+|del\s+)?[A-ZÀ-Ý][\w'’À-ÿ]+){0,3}(?:\s+(?:s\.?r\.?l\.?|s\.?p\.?a\.?|s\.?a\.?s\.?|s\.?n\.?c\.?))?)"
_CITTA = r"([A-ZÀ-Ý][a-zà-ÿ'’]+(?:\s+(?:di\s+)?[A-ZÀ-Ý][a-zà-ÿ'’]+)?)"


def _data(g: re.Match) -> date | None:
    try:
        return date(int(g.group(3)), int(g.group(2)), int(g.group(1)))
    except ValueError:
        return None


def euro(valore: float) -> str:
    testo = f"{valore:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return "€ " + (testo[:-3] if testo.endswith(",00") else testo)


def data_it(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "[data da completare]"


@dataclass
class Importo:
    valore: float
    qualifica: str      # caparra | prezzo | canone | credito | retribuzione | danno | interessi | altro
    contesto: str
    # Grandezza dell'importo, solo se il testo la dice: «periodico» (al mese, mensile, di canone, a rata), «totale»
    # (sono, in tutto, complessivi, totale); vuota se il segnale manca. Senza segnale non si moltiplica e non si somma.
    misura: str = ""


@dataclass
class Parte:
    nome: str = ""
    ruolo: str = ""      # testo fra parentesi o ruolo dichiarato
    persona_giuridica: bool = False


@dataclass
class Evento:
    data: date
    testo: str


class DatoIncerto(ValueError):
    """Un importo, una data o una durata non si lega con certezza a una grandezza: Lex chiede quale è, non sceglie."""

    def __init__(self, domanda: str):
        super().__init__(domanda)
        self.domanda = domanda


@dataclass
class Fatti:
    testo: str
    oggi: date
    assistita: Parte = field(default_factory=Parte)
    controparte: Parte = field(default_factory=Parte)
    importi: list[Importo] = field(default_factory=list)
    eventi: list[Evento] = field(default_factory=list)
    residenza_convenuto: str = ""
    luogo_immobile: str = ""
    luogo_lavoro: str = ""
    segnali: set[str] = field(default_factory=set)
    richiesta: str = ""
    righe: list[str] = field(default_factory=list)   # il testo con gli a capo: elenchi puntati e righe datate
    sede_assistita: str = ""

    def importo(self, qualifica: str) -> Importo | None:
        return next((i for i in self.importi if i.qualifica == qualifica), None)

    def importo_certo(self, *qualifiche: str) -> Importo | None:
        """L'importo che il testo lega a una delle qualifiche; senza qualifica, l'unico importo del testo. Fra più
        importi non qualificati non si sceglie «il primo» né «il più alto»: il dato resta da completare."""
        for q in qualifiche:
            trovato = self.importo(q)
            if trovato:
                return trovato
        # Una somma che il testo qualifica come interessi è un accessorio: non diventa il capitale, il prezzo o il credito.
        altri = [i for i in self.importi if i.qualifica != "interessi"]
        return altri[0] if len({i.valore for i in altri}) == 1 else None

    def valore_domanda(self) -> float | None:
        """Importo associato alla domanda o al credito, solo se univoco."""
        testo = piano(self.testo)
        valori = set()
        for m in _IMPORTO.finditer(testo):
            prima = testo[max(0, m.start() - 70):m.start()]
            dopo = testo[m.end():m.end() + 42]
            riferito = re.search(
                r"\b(?:valore (?:della causa|della domanda|della controversia)|controversia(?: civile)?|causa(?: civile)?|"
                r"credit\w*|debit\w*|fattur\w*|pagamento|restituzione|risarcimento(?: (?:dei danni|del danno) da (?:incidente|sinistro) stradale)?|prestito|"
                r"mi deve|gli devo|mi devono|chiedo|reclamo|domando)"
                r"(?: (?:residuo|contestato|richiesto|insolut\w*|complessivo|non pagato))?"
                r"(?: (?:di|da|per|e di|pari a|ammonta a))?\s*[:=]?\s*$", prima,
            ) or re.match(r"\s+(?:chiest\w*|contestat\w*|non pagat\w*|di credito|di (?:un |del )?prestito|prestat[io]\s+a)\b", dopo)
            if riferito:
                valori.add(float((m.group(1) or m.group(2)).replace(".", "").replace(",", ".")))
        return next(iter(valori)) if len(valori) == 1 else None

    def ha(self, segnale: str) -> bool:
        return segnale in self.segnali


_QUALIFICHE = (
    ("caparra", r"caparra"),
    ("prezzo", r"prezzo|corrispettivo della vendita"),
    ("canone", r"canon|mensilit|pigione|affitto"),
    ("retribuzione", r"retribu|stipend|differenz|tfr|trattamento di fine|straordinar|ferie"),
    ("danno", r"dann|risarc"),
    ("deposito", r"deposito cauzionale|cauzion"),
    ("credito", r"fattur|credit|debit|pagament|somm|importo|pagare|insolut|non pagat"),
)

_SEGNALI = {
    "caparra_confirmatoria": r"caparra confirmatoria|titolo di caparra|1385",
    "caparra_penitenziale": r"caparra penitenziale|1386",
    "preliminare": r"preliminare|compromesso",
    "diffida_1454": r"diffida ad adempiere|1454",
    "rogito_mancato": r"non si e presentat|mancata comparizione|non (?:ha )?stipulat|rifiutat\w* di stipulare|non e comparso",
    "no_2932": r"non vuole (?:il )?trasferimento coattivo|non (?:vuole|intende).{0,40}2932|senza (?:il )?2932",
    "mediazione_non_avviata": r"nessuna (?:procedura di )?mediazione|mediazione non (?:e stata )?avviata|non (?:e stata )?avviata (?:alcuna )?mediazione",
    "negoziazione_non_avviata": r"nessuna negoziazione|negoziazione non (?:e stata )?avviata",
    "recesso": r"recedere|recesso",
    "doppio_caparra": r"doppio della caparra|doppio",
    "vendita_a_terzi": r"terzi|agenzia|annuncio",
    "consumatore": r"\bconsumator",
    "professionista_impresa": r"\bimpres|\bsocieta\b|s\.r\.l|srl\b|s\.p\.a|spa\b|professionista|negozio|venditore professionale",
    "circolazione": r"incidente stradale|sinistro stradale|circolazione|tamponament|veicol",
    "abitativo": r"abitativ|appartamento|abitazione",
    "locazione": r"locazion|conduttor|locator|canon|inquilin|affitt(?!o (?:d |di |dell )?(?:azienda|ramo))|pigion",
    "morosita": r"moros|non (?:mi |ci |gli |le )?paga|mancato pagamento|canoni non pagati|non (?:mi |ci |gli |le )?ha pagato|non versa|arretrat|insolut",
    "figli_minori": r"figli\w* minor|minore|minorenn",
    "lavoro_subordinato": r"dipendent|subordinat|lavorator|datore di lavoro",
    "licenziamento": r"licenzia",
    "fattura": r"fattur",
    "titolo_giudiziale": r"sentenza|decreto ingiuntivo esecutivo|titolo esecutivo|ordinanza",
    "condominio": r"condomin",
    "interessi": r"interess",
    "rivalutazione": r"rivalutaz",
}


def _parte(etichetta: str, testo: str) -> Parte:
    m = re.search(etichetta + r"\s*:?\s*" + _NOME + r"\s*(?:\(([^)]*)\))?", testo)
    if not m:
        return Parte()
    nome = m.group(1).strip()
    ruolo = (m.group(2) or "").strip()
    pg = re.search(r"s\.?r\.?l|s\.?p\.?a|s\.?a\.?s|s\.?n\.?c|societa", piano(nome)) is not None
    return Parte(nome, ruolo, pg)


# Segnali espliciti della grandezza, letti accanto all'importo (testo senza accenti): mai dedotti dal resto del racconto.
_PERIODICO_DOPO = re.compile(r"^\s*(?:nett[oi] |lord[oi] |circa )?(?:al mese|mensil\w+|ogni mese|/ ?mese|a mese|al trimestre|"
                             r"trimestral\w+|all anno|annu\w+|l anno|a rata|per rata|ciascun\w+|cadaun\w+|l un[oa]\b|"
                             r"di (?:canone|affitto|pigione|rata)\b)")
_PERIODICO_PRIMA = re.compile(r"(?:canone(?: mensile| annuo| di locazione)?|pigione|affitto(?: mensile)?|rat[ae](?: mensil[ei])?|"
                              r"mensilita|assegno mensile|retribuzione mensile|stipendio mensile)"
                              r"(?: (?:e|era|pari a|di|da|e di|era di))?(?: circa)?(?: (?:euro|€))?\s*$|"
                              # «quattro canoni non pagati da 550 euro», «tre rate scadute da 300 euro»: importo di ciascuno
                              r"(?:canoni|mensilita|rate)(?: [a-z ]{0,25})? da(?: circa)?(?: (?:euro|€))?\s*$")
_TOTALE_PRIMA = re.compile(r"(?:\bsono|\bin tutto|\bin totale|complessiv\w+|\btotale|per un totale|ammonta\w*|"
                           r"arretrat\w+|morosita|debito|scopert\w+)"
                           r"(?: (?:e|di|a|per|pari a|e di|e pari a|accumulat\w+ di|maturat\w+ di))?(?: circa)?(?: (?:euro|€))?\s*$")
_TOTALE_DOPO = re.compile(r"^\s*(?:in tutto|in totale|complessiv\w+|total[ei]\b|di (?:arretrat\w+|morosita|debito|"
                          r"canoni (?:non pagati|arretrati|scaduti|insoluti)))")
_INTERESSI_DOPO = re.compile(r"^\s*(?:di|per|a titolo di) interess")
_INTERESSI_PRIMA = re.compile(r"interess\w+(?: (?:moratori|legali|maturati|di mora))?(?: (?:di|per|pari a|e di))?(?: (?:euro|€))?\s*$")


def _misura(prima: str, dopo: str) -> str:
    """«periodico», «totale» o vuota: decide solo un segnale scritto accanto all'importo."""
    prima, dopo = piano(prima), piano(dopo)
    if _PERIODICO_DOPO.search(dopo):
        return "periodico"
    if _TOTALE_DOPO.search(dopo) or _TOTALE_PRIMA.search(prima):
        return "totale"
    return "periodico" if _PERIODICO_PRIMA.search(prima) else ""


def _qualifica(contesto: str) -> str:
    c = piano(contesto)
    for nome, espr in _QUALIFICHE:
        if re.search(espr, c):
            return nome
    return "altro"


# Limiti dell'estrazione: il lavoro non cresce senza misura con il testo dell'utente.
TESTO_MASSIMO = 20000
IMPORTI_MASSIMI = 200
EVENTI_MASSIMI = 200


# Formule della richiesta in qualunque punto della frase («la cliente vuole sapere…», «voglio fare ricorso»).
_CHIEDE_OVUNQUE = re.compile(
    r"\b(?:voglio|vogliamo|vorrei|vorremmo|vuole (?:sapere|fare|chiedere|presentare|proporre|impugnare|opporsi|agire|"
    r"aspettare|querelare|denunciare)|posso|possiamo|devo|dobbiamo|come faccio|come facciamo|come procedo|mi chiede|"
    r"ci chiede|chiede se|intendo|intendiamo|e possibile|si puo)\b")


def leggi_fatti(testo: str, *, oggi: date | None = None) -> Fatti:
    testo = str(testo or "")[:TESTO_MASSIMO]
    grezzo = " ".join(testo.split())
    t = piano(grezzo)
    # «Data di oggi: 16/11/2026», «Oggi è il 16/11/2026», «in data odierna (16/11/2026)»
    m_oggi = re.search(r"(?:data di oggi|oggi e il|oggi e|oggi,|in data odierna|data odierna)\s*:?\s*\(?(\d{1,2})/(\d{1,2})/(\d{4})", t)
    giorno = _data(m_oggi) if m_oggi else None
    f = Fatti(testo=grezzo, oggi=giorno or oggi or date.today())
    f.righe = [r.strip() for r in str(testo or "").splitlines() if r.strip()]
    # La parte assistita in tutte le formulazioni dell'avvocato: «Parte assistita: X», «Assisto X», «il mio cliente è X»,
    # «per conto di X», «difendo X», «rappresento X», «nell'interesse di X», «Cliente: X».
    f.assistita = _parte(r"(?i:parte assistita|assisto (?:il|la|lo) (?:locatore|locatrice|conduttore|conduttrice|moglie|marito|"
                         r"lavoratore|lavoratrice|creditore|creditrice|promissario acquirente|promittente venditore)|"
                         r"(?:il|la) mi[oa] client[ea] (?:e|è)|assisto|difendo|rappresento|per conto (?:di|del|della)|"
                         r"nell'interesse (?:di|del|della)|cliente\s*:|"
                         r"assistito|assistita|il mio cliente|la mia cliente|mio cliente|mia cliente|ricorrente)", grezzo)
    if f.assistita.nome and re.fullmatch(r"(?i)(?:il|la|lo|l|un|una|e|è)", f.assistita.nome.split()[0]):
        f.assistita = Parte()
    if not f.assistita.nome and not re.search(r"opposizion|mi oppongo|opporsi|difendere il debitore", t):
        # «creditore Alfa srl, debitore Beta srl» in una richiesta di pagamento: chi chiede è il creditore (F23).
        f.assistita = _parte(r"(?i:creditore|creditrice)", grezzo)
    f.controparte = _parte(r"(?i:controparte|convenuto|resistente|debitore|conduttore moroso)", grezzo)
    if not f.controparte.nome:
        f.controparte = _parte(r"(?i:verso|contro|nei confronti di|dipendente di|alle dipendenze di|commissionat\w* a|affidat\w* a|"
                               r"incassare da|deve avere da|credito verso|debitrice|debitore|da parte di|il promittente venditore|"
                               r"la promittente venditrice|il venditore|il conduttore|il locatore|il datore di lavoro)", grezzo)
        if f.controparte.nome and f.controparte.nome == f.assistita.nome:
            f.controparte = Parte()
    if not f.controparte.nome:
        # «Beta Impianti s.p.a. non paga due fatture», «Rossi non ha pagato»
        m = re.search(_NOME + r"\s+(?:non (?:paga|ha pagato|ha saldato|ha restituito)|e debitric\w|è debitric\w|deve pagare)", grezzo)
        if m and m.group(1) != f.assistita.nome:
            nome = m.group(1).strip()
            f.controparte = Parte(nome, "", re.search(r"s\.?r\.?l|s\.?p\.?a|s\.?a\.?s|s\.?n\.?c|societa", piano(nome)) is not None)
    # Sede o residenza della parte assistita («Alfa s.r.l., con sede a Vicenza», «Assisto Alfa s.r.l. (Vicenza)»).
    if f.assistita.nome:
        m = re.search(re.escape(f.assistita.nome) + r"[^.;]{0,40}?(?:(?i:con sede|residente|domiciliat\w)\s+(?i:a|in)\s+|\()" + _CITTA, grezzo)
        if m:
            f.sede_assistita = m.group(1).strip()
    for m in _IMPORTO.finditer(grezzo):
        if len(f.importi) >= IMPORTI_MASSIMI:
            break
        grezzo_num = (m.group(1) or m.group(2) or "").replace(".", "").replace(",", ".")
        try:
            valore = float(grezzo_num)
        except ValueError:
            continue
        if valore < 1:
            continue
        contesto = grezzo[max(0, m.start() - 70): m.end() + 40]
        # La qualifica più vicina vince: prima le parole che seguono l'importo («25.000 euro a titolo di caparra»),
        # poi quelle immediatamente prima («canone di 700 euro»), poi il contesto più ampio.
        # Le parole di un'altra proposizione non qualificano l'importo: «reddito di 75.000 euro; fattura di 9.000 euro»
        # non fa del reddito un credito. Si legge fino al punto, al punto e virgola o ai due punti più vicini.
        prima = re.split(r"[.;:](?=\s)", grezzo[max(0, m.start() - 70): m.start()])[-1]
        dopo = re.split(r"[.;:](?=\s|$)", grezzo[m.end(): m.end() + 45])[0]
        qualifica = _qualifica(dopo)
        if qualifica == "altro":
            qualifica = _qualifica(prima[-30:])
        if qualifica == "altro":
            qualifica = _qualifica(prima + " " + dopo[:15])
        prima = prima[-45:]
        if _INTERESSI_DOPO.search(piano(dopo)) or _INTERESSI_PRIMA.search(piano(prima)):
            qualifica = "interessi"      # una somma di interessi non è il capitale né il canone
        f.importi.append(Importo(valore, qualifica, contesto, _misura(prima, dopo)))
    # Frasi: con l'elenco dei «Fatti:» ogni voce è una frase; altrimenti si separa solo davanti a una maiuscola,
    # così «ex art. 1454» resta nella stessa frase.
    i_fatti = next((i for i, r in enumerate(f.righe) if re.match(r"(?i)(?:fatti del fascicolo|fatti|i fatti)\s*:?\s*$", r)), None)
    sorgente = ([r.lstrip("-•* ").strip() for r in f.righe[i_fatti + 1:]] if i_fatti is not None
                else re.split(r"(?<=[.;])\s+(?=[A-ZÀ-Ý])", grezzo))
    for frase in sorgente[:EVENTI_MASSIMI * 2]:
        if len(f.eventi) >= EVENTI_MASSIMI:
            break
        frase = re.sub(r"^(?:Fatti del fascicolo|Fatti)\s*:?\s*", "", frase.strip())
        for m in _DATA.finditer(frase):
            d = _data(m)
            if d and not (m_oggi and d == giorno and re.search(r"data di oggi|\boggi\b|data odierna", piano(frase))):
                f.eventi.append(Evento(d, frase.strip()))
                break
    # Le parole chiave non distinguono maiuscole; il nome della città sì («a Lecce non paga» → «Lecce»).
    luogo = r"(?i:residente|residenti|domiciliat\w|con sede legale|con sede)\s+(?i:a|in)\s+" + _CITTA
    candidati = [r"(?i:residenza del convenuto)\s*:?\s*" + _CITTA]
    if f.controparte.nome:
        candidati.append(re.escape(f.controparte.nome) + r"[^.;]{0,60}?" + luogo)
    candidati += [r"(?i:convenuto|controparte|debitore|datore|conduttore)[^.]{0,80}?" + luogo]
    if not f.assistita.nome:
        candidati.append(luogo)
    for espr in candidati:
        m = re.search(espr, grezzo)
        if m:
            f.residenza_convenuto = m.group(1).strip()
            break
    m = re.search(r"(?i:immobile|appartamento|locale|negozio|unita immobiliare|villa|box)[^.]{0,30}?\b(?i:in|a|sito in|sito a)\s+" + _CITTA, grezzo)
    if m:
        f.luogo_immobile = m.group(1).strip()
    m = re.search(r"(?i:sede di lavoro)\s*:?\s*" + _CITTA, grezzo) or re.search(
        r"(?i:lavorato|lavora|prestato servizio|presta servizio|addetto)[^.]{0,40}?\b(?i:a|in|presso la sede di)\s+" + _CITTA, grezzo)
    if m:
        f.luogo_lavoro = m.group(1).strip()
    for nome, espr in _SEGNALI.items():
        if re.search(espr, t):
            f.segnali.add(nome)
    m = re.search(r"richiesta dell avvocato\s*:?\s*(.+?)(?:fatti del fascicolo|$)", t)
    f.richiesta = m.group(1).strip() if m else ""
    if not f.richiesta and f.righe:
        # Testo libero: la richiesta è la domanda o il comando rivolto a Lex («Cosa facciamo…?», «Prepara l'atto…»);
        # se il testo è su più righe, il primo capoverso prima di «Oggi è il», delle parti e dei «Fatti:».
        primo = f.righe[0] if len(f.righe) > 1 else ""
        domande_primo = [x for x in re.split(r"(?<=[.?!])\s+(?=[A-ZÀ-Ý])", primo) if "?" in x or re.match(
            r"(?i)(?:prepar|redig|scriv|predispon|stend|fammi|mi serve|vorrei|valuta|dimmi|indica)", x.strip())]
        if primo and not re.match(r"(?i)(?:oggi|data di oggi|parte assistita|controparte|fatti)\b", primo):
            # Il primo capoverso può contenere fatti e domanda insieme: la richiesta è la domanda, se c'è.
            f.richiesta = piano(" ".join(domande_primo) if domande_primo and re.search(r"\d{1,2}/\d{1,2}/\d{4}", primo) else primo)
        else:
            frasi_testo = re.split(r"(?<=[.?!])\s+(?=[A-ZÀ-Ý])", grezzo)
            chieste = [x for x in frasi_testo if "?" in x or re.match(
                r"(?i)(?:prepar|redig|scriv|predispon|stend|fammi|mi serve|vorrei|valuta|dimmi|indica|cosa|come|quale|"
                r"possiamo|devo|dobbiamo)", x.strip()) or _CHIEDE_OVUNQUE.search(piano(x))]
            f.richiesta = piano(" ".join(chieste))
    return f
