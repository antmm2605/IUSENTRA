"""Due pareri sullo stesso fatto raccontato: la regola trovata dalle parole e il modello di decisione.

Misura del 26/12/2026 su 476 frasi mai viste: quando i due sono d'accordo la risposta è giusta 163 volte su 164; quando
discordano la regola ha ragione tre volte su quattro se è una scheda di base, meno di una su due se è uno strumento che
chiede i fatti (nasce per i casi scritti con date e importi, non per «hanno cambiato la serratura mentre rientravo»).
In disaccordo Lex non tira a indovinare: risponde dicendo che cosa ha capito e tiene l'altra lettura a disposizione,
oppure chiede. Senza il modello, o con un caso scritto con i suoi fatti, resta la regola.
"""
from __future__ import annotations

PAROLE_MASSIME = 30
PAROLE_CON_IMPORTO = 20   # con un importo, sopra questo numero di parole è un caso scritto
ALTERNATIVA = 0.30   # sotto, il parere contrario del modello è troppo debole per mettere in dubbio la regola
# Quando le parole della scheda breve e il modello dicono voci diverse: quanto basta al modello per rispondere lui. Misura del
# 27/12/2026 su 1.300 frasi mai viste: sopra queste soglie ha ragione 37 volte a 1 sulle domande e 33 a 3 sui racconti.
MODELLO_DOMANDA, MODELLO_RACCONTO = 0.60, 0.80
# Su una domanda, da qui l'argomento nato per quel punto passa davanti allo strumento intero; una voce più larga (licenziamento
# collettivo, silenzio del Comune) solo se la domanda è detta in generale e la lettura è quasi piena. Misura del 27/12/2026 sui
# banchi mai visti: 24 volte a 3 per il modello.
PUNTO_PRECISO, VOCE_IN_GENERALE = 0.92, 0.99
SECONDA = 0.10       # d'accordo sulla voce ma non certi: un'altra lettura che vale almeno tanto resta a un clic


def _caso_scritto(domanda: str) -> bool:
    """Un caso scritto con i suoi fatti (date, parti, importi in una frase lunga) lo legge lo strumento. Un importo solo in
    una frase breve («prendo millequattrocento euro al mese, quanto mi possono pignorare?») è ancora un racconto."""
    import re

    from .fattispecie.schede import segnali_del_testo
    from .fattispecie.voce import CASO

    testo = segnali_del_testo(domanda)
    senza_importi = re.sub(r"\[importo\]|\beuro\b", "", testo)
    return "strumento:" in domanda or bool(re.search(CASO, senza_importi)) or (
        "[importo]" in testo and len(domanda.split()) > PAROLE_CON_IMPORTO)


def _letta(domanda: str):
    """La decisione del modello su una frase breve, senza i fatti di un caso scritto, che parla di diritto; None se non si applica."""
    from . import decisione, voci_vicine

    if len(domanda.split()) > PAROLE_MASSIME or _caso_scritto(domanda):
        return None
    presa = decisione.decidi(domanda)
    return None if presa is None or presa.fuori >= voci_vicine.FUORI_DAL_DIRITTO or not presa.di_diritto else presa


def _nominato(regola: str, domanda: str) -> bool:
    """La frase chiama lo strumento per nome: con le parole di ``nomi_espliciti`` o con il nome intero del catalogo."""
    from . import voci_vicine
    from .nomi_espliciti import strumento_scritto
    from .norme import piano

    nome = piano(voci_vicine.nome_della_regola(regola))
    return bool(strumento_scritto(regola, domanda)) or (len(nome.split()) > 1 and nome in piano(domanda))


def _concordi(regola: str, presa) -> bool:
    from . import decisione

    return regola in decisione.gemelli().get(presa.regola, (presa.regola,))


def _d_accordo(domanda: str, regola: str, presa, oggi=None):
    """La regola e il modello dicono la stessa voce. Se il modello è certo la risposta resta com'è (None); se un'altra
    lettura è possibile («quanto ci mette il giudice a mandarlo via?») la risposta la tiene a disposizione."""
    from . import voci_vicine

    altre = [r for r, p in presa.altre[:2] if p >= SECONDA]
    if presa.sicura or not altre:
        return None
    return voci_vicine.con_il_dubbio(domanda, regola, altre, presa.certezza, oggi)


def scheda_di_base(domanda: str, regola: str, oggi=None):
    """La scheda di base e il modello discordano: la risposta della scheda (o quella del modello, se la sua certezza è
    alta) con l'altra lettura a un clic. None: la scheda resta com'è."""
    from ..ambito_domande import puo_essere_raccontata
    from . import voci_vicine

    if (presa := _letta(domanda)) is None:
        return None
    if _concordi(regola, presa):
        return _d_accordo(domanda, regola, presa, oggi)
    if presa.certezza < ALTERNATIVA:
        return None
    basta = MODELLO_RACCONTO if puo_essere_raccontata(domanda) else MODELLO_DOMANDA
    # «Fino a quando si può chiedere la messa alla prova?» dice la scheda con il suo nome: cede solo a una lettura certa.
    prima_il_modello = presa.sicura or (presa.certezza >= basta and not _nominato(regola, domanda))
    prima, altra = (presa.regola, regola) if prima_il_modello else (regola, presa.regola)
    return voci_vicine.con_il_dubbio(domanda, prima, [altra], presa.certezza, oggi)


_DEL_CASO = (r"\b(?:mi|ci|mio|mia|miei|mie|nostr\w+|ho|abbiamo|hanno|posso|devo|voglio|vogliamo|sono|siamo|\w{3,}iamo|client\w+|"
             r"assistit\w+|assist[oe]|difend[oe]|rappresent[oaie]|controparte|lui|lei|gli|suo|sua|ieri|oggi|adesso|ora)\b|\d")


def _in_generale(domanda: str) -> bool:
    """«Il licenziamento collettivo quali criteri di scelta deve seguire?»: chiede che cosa dice la legge, senza un caso."""
    import re

    from .norme import piano

    return not re.search(_DEL_CASO, piano(domanda))


def _punto_preciso(presa, domanda: str) -> bool:
    """Il modello ha letto senza dubbi un argomento nato per quella sola domanda («vanno depositate le dichiarazioni dei
    redditi?», «i fatti non contestati si danno per provati?»): lo strumento intero (separazione, comparsa) resta a un clic."""
    from . import argomenti

    if presa.regola in argomenti.schede():
        return presa.certezza >= PUNTO_PRECISO
    return presa.certezza >= VOCE_IN_GENERALE and _in_generale(domanda)


def _scavalca_il_nome(presa) -> bool:
    """Un racconto usa le parole di uno strumento per dire altro («non mi ridà la caparra» dell'affitto): basta un argomento
    nato per quel fatto letto con buona certezza, oppure un'altra voce con certezza da racconto (27/12/2026)."""
    from . import argomenti

    return presa.probabile and (presa.regola in argomenti.schede() or presa.certezza >= MODELLO_RACCONTO)


def _al_punto(domanda: str, regola: str, presa, oggi=None):
    from ..ambito_domande import puo_essere_raccontata
    from . import voci_vicine

    if puo_essere_raccontata(domanda) or not _punto_preciso(presa, domanda):
        return None
    return voci_vicine.con_il_dubbio(domanda, presa.regola, [regola], presa.certezza, oggi)


def punto_preciso(domanda: str, regola: str, oggi=None):
    """La domanda dell'avvocato ha già il suo strumento, ma il modello vi legge senza dubbi un argomento nato per quel punto
    («il contumace può ancora costituirsi?»): risponde l'argomento. None: resta lo strumento."""
    presa = _letta(domanda)
    return None if presa is None or _concordi(regola, presa) else _al_punto(domanda, regola, presa, oggi)


def strumento(domanda: str, regola: str, oggi=None):
    """Lo strumento che chiede i fatti e il modello discordano. Su una domanda risponde lo strumento; su un fatto raccontato
    la voce del modello se la certezza è buona, altrimenti Lex chiede fra lo strumento e le due voci più vicine. None: lo
    strumento resta com'è."""
    from ..ambito_domande import puo_essere_raccontata
    from . import affini, decisione, voce_avvocato, voci_vicine

    if voce_avvocato.chiede_il_rimedio(domanda) or (presa := _letta(domanda)) is None:
        return None
    if _concordi(regola, presa):
        return _d_accordo(domanda, regola, presa, oggi)
    if presa.tolta and presa.tolta in affini.affini(regola):
        # Un confine ha tolto la scheda breve («decreto ingiuntivo per lo stipendio») proprio perché risponde lo strumento.
        return None
    if (precisa := _al_punto(domanda, regola, presa, oggi)) is not None:
        return precisa
    if not puo_essere_raccontata(domanda) or (_nominato(regola, domanda) and not _scavalca_il_nome(presa)):
        # Una domanda («entro quando si propone il reclamo?») nomina lo strumento, e qualche racconto anche («voglio rinunciare
        # all'eredità»): è quello, e la lettura certa del modello resta a un clic. Misura del 27/12/2026 sulle domande in cui
        # i due discordano: strumento 246 volte, modello 4.
        return voci_vicine.con_il_dubbio(domanda, regola, [presa.regola], presa.certezza, oggi) if presa.sicura else None
    if presa.probabile:
        seconda = [r for r, _ in presa.altre[:1] if r != regola]
        return voci_vicine.con_il_dubbio(domanda, presa.regola, [*seconda, regola], presa.certezza, oggi)
    if presa.certezza < decisione.VICINA:
        return None
    # Per dubitare dello strumento serve un'altra lettura vicina, oppure uno strumento che non c'entra con nessuna lettura.
    if not affini.estraneo(regola, presa) and presa.certezza < voci_vicine.CERTO_RACCONTO[0]:
        return None
    return voci_vicine.chiede_fra(domanda, [regola, presa.regola, *(r for r, _ in presa.altre[:1])])


def strumenti_incerti(domanda: str, strumenti: tuple[str, ...]):
    """Le parole fanno pensare a più strumenti e nessuno è sicuro. Per un fatto raccontato, o se il primo non c'entra con
    quello che il modello ha letto, Lex chiede fra le due voci più vicine e il primo strumento che c'entra. None: restano
    gli strumenti, con la risposta pronta del primo."""
    from ..ambito_domande import puo_essere_raccontata
    from . import affini, decisione, voce_avvocato, voci_vicine

    if (not strumenti or voce_avvocato.chiede_il_rimedio(domanda) or _nominato(strumenti[0], domanda)
            or (presa := _letta(domanda)) is None):
        return None
    if presa.certezza < decisione.VICINA or _concordi(strumenti[0], presa):
        return None
    if not puo_essere_raccontata(domanda):  # una domanda nomina i suoi strumenti: restano, con la risposta pronta del primo
        return None
    adatti = [s for s in strumenti if not affini.estraneo(s, presa)]
    altre = [r for r, _ in presa.altre if r not in strumenti]
    return voci_vicine.chiede_fra(domanda, list(dict.fromkeys([presa.regola, *adatti[:1], *altre]))[:voci_vicine.MASSIMO])
