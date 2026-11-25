"""Correzioni delle schede dalla revisione giuridica indipendente (25/11/2026), ciascuna sul testo vigente.

Ogni voce aggiunta è una regola scritta da avvocato con le parole della norma come ancora (controllata dal controllore
di Lex come ogni altra voce); ogni voce tolta è indicata con la sezione e il motivo. Le correzioni valgono per ID di
istituto: se l'istituto cambia nome resta la stessa correzione.

Le pronunce della Corte costituzionale riportate nelle note di Normattiva diventano voci della scheda con il loro
dispositivo letterale (``pronunce_costituzionali``): un articolo dichiarato illegittimo per intero non entra più nelle
voci; una dichiarazione «nella parte in cui» si riporta accanto al testo come regola risultante.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from lex.harness.modello import Punto, Rif


@dataclass(frozen=True)
class Aggiunta:
    sezione: str
    testo: str
    rif: tuple[tuple[str, str], ...]
    etichetta: str = "Regola dell'istituto (revisione giuridica)"


@dataclass(frozen=True)
class Correzione:
    aggiungi: tuple[Aggiunta, ...] = ()
    togli: tuple[tuple[str, str], ...] = ()          # (sezione o «*», espressione sul testo della voce)
    togli_sinonimi: tuple[str, ...] = ()
    togli_situazioni: tuple[str, ...] = ()            # espressioni sul testo della situazione
    motivo: str = ""


A = Aggiunta
_CAUTELARE = (
    A("rimedi", "Contro l'ordinanza che concede o nega il provvedimento cautelare si propone reclamo al collegio nel termine "
                "perentorio di quindici giorni dalla pronuncia in udienza o dalla comunicazione o notificazione, se anteriore; "
                "non si appella e non si applicano i mezzi di impugnazione delle sentenze.",
      (("cpc:669terdecies", "è ammesso reclamo nel termine perentorio di quindici giorni dalla pronuncia in udienza ovvero "
                            "dalla comunicazione o dalla notificazione se anteriore"),)),
    A("termini", "Se il provvedimento è concesso prima della causa, il giudizio di merito va iniziato nel termine perentorio "
                 "fissato dal giudice, non superiore a sessanta giorni, o in mancanza entro sessanta giorni, a pena di "
                 "inefficacia.",
      (("cpc:669octies", "deve fissare un termine perentorio non superiore a sessanta giorni per l'inizio del giudizio di merito"),
       ("cpc:669octies", "la causa di merito deve essere iniziata entro il termine perentorio di sessanta giorni"))),
    A("giudice_rito", "La domanda cautelare si propone con ricorso al giudice competente, non con citazione.",
      (("cpc:669bis", "La domanda si propone con ricorso"),)),
)
_SEQUESTRO = _CAUTELARE + (
    A("termini", "Il provvedimento che autorizza il sequestro perde efficacia se non è eseguito entro trenta giorni dalla "
                 "pronuncia.", (("cpc:675", "perde efficacia, se non e' eseguito entro il termine di trenta giorni dalla pronuncia"),)),
    A("presupposti", "Il sequestro conservativo si autorizza su istanza del creditore che ha fondato timore di perdere la "
                     "garanzia del proprio credito.",
      (("cpc:671", "su istanza del creditore che ha fondato timore di perdere la garanzia del proprio credito"),)),
)
_OPPOSIZIONE_DI = (
    A("giudice_rito", "Competenza funzionale e inderogabile: l'opposizione si propone davanti all'ufficio giudiziario al quale "
                      "appartiene il giudice che ha emesso il decreto (anche il giudice di pace); il criterio del valore non "
                      "si applica.", (("cpc:645", "L'opposizione si propone davanti all'ufficio giudiziario al quale appartiene "
                                                  "il giudice che ha emesso il decreto"),)),
    A("eccezioni", "L'opponente (il debitore) è attore in senso formale: eccezioni e domande riconvenzionali vanno proposte "
                   "nell'atto introduttivo dell'opposizione, notificato al ricorrente; la comparsa di risposta è dell'opposto.",
      (("cpc:645", "L'atto introduttivo e' notificato al ricorrente nei modi di cui all'articolo 638"),)),
)
_GARANTE = (
    A("termini", "Il Garante decide il reclamo entro nove mesi dalla presentazione (dodici con motivate esigenze istruttorie "
                 "comunicate all'interessato).",
      (("privacy:143", "Il Garante decide il reclamo entro nove mesi dalla data di presentazione"),
       ("privacy:143", "il reclamo e' deciso entro dodici mesi"))),
    A("rimedi", "Contro il provvedimento del Garante si ricorre al tribunale, a pena di inammissibilità, entro trenta giorni "
                "dalla comunicazione (sessanta se il ricorrente risiede all'estero); scaduto il termine per la decisione senza "
                "provvedimento, entro trenta giorni dalla scadenza.",
      (("dlgs150_11:10", "è proposto, a pena di inammissibilità, entro trenta giorni dalla data di comunicazione del provvedimento"),
       ("dlgs150_11:10", "entro trenta giorni dalla scadenza del predetto termine, ricorrere al Tribunale"))),
    A("giudice_rito", "Il ricorso segue il rito del lavoro davanti al tribunale del luogo del titolare del trattamento o della "
                      "residenza dell'interessato, in via alternativa.",
      (("dlgs150_11:10", "sono regolate dal rito del lavoro"),
       ("dlgs150_11:10", "il tribunale del luogo in cui il titolare del trattamento risiede o ha sede ovvero il tribunale del "
                         "luogo di residenza dell'interessato"))),
)

CORREZIONI: dict[str, Correzione] = {
    "cpa_procedimento_di_ingiunzione": Correzione(aggiungi=(
        A("presupposti", "Davanti al giudice amministrativo il decreto ingiuntivo si chiede nelle controversie di giurisdizione "
                         "esclusiva su diritti soggettivi di natura patrimoniale, con le norme del codice di procedura civile.",
          (("cpa:118", "Nelle controversie devolute alla giurisdizione esclusiva del giudice amministrativo, aventi ad oggetto "
                       "diritti soggettivi di natura patrimoniale"),)),
        A("termini", "L'opposizione al decreto si propone con ricorso nel termine di quaranta giorni dalla notificazione del "
                     "decreto indicato nell'ingiunzione (non il termine di sessanta giorni dell'azione di annullamento).",
          (("cpa:118", "L'opposizione si propone con ricorso"), ("cpc:641", "nel termine di quaranta giorni"))),
        A("giudice_rito", "Per l'ingiunzione è competente il presidente o un magistrato da lui delegato.",
          (("cpa:118", "Per l'ingiunzione e' competente il presidente o un magistrato da lui delegato"),))),
        togli=(("termini", r"azione di annullamento"),), motivo="revisione n. 4"),
    "cpc_sequestro": Correzione(aggiungi=_SEQUESTRO, togli=(("rimedi", r"mezzi per impugnare le sentenze"),
                                                           ("giudice_rito", r"citazione a comparire"),), motivo="revisione n. 13"),
    "cc_sequestro_conservativo_mezzi_di_conservazione_della_garanzia_patrim": Correzione(
        aggiungi=_SEQUESTRO, togli=(("giudice_rito", r"citazione a comparire|Il tribunale è competente|giudice di pace è competente"),
                                    ("termini", r"dieci anni|tempo determinato dalla legge")), motivo="revisione n. 53"),
    "foro_consumatore": Correzione(aggiungi=(
        A("giudice_rito", "Il foro del consumatore fissa solo il luogo (residenza o domicilio del consumatore); il giudice si "
                          "sceglie per valore e materia: giudice di pace fino a diecimila euro per le cause sui beni mobili, "
                          "altrimenti il tribunale.",
          (("dlgs206:66bis", "la competenza territoriale inderogabile e' del giudice del luogo di residenza o di domicilio del "
                             "consumatore"),
           ("cpc:7", "beni mobili di valore non superiore a diecimila euro"),
           ("cpc:9", "Il tribunale e' competente per tutte le cause che non sono di competenza di altro giudice"))),),
        togli=(("*", r"€\s?\d|Giudice di pace del luogo di residenza"),), motivo="revisione n. 27"),
    "cc_mediazione": Correzione(aggiungi=(
        A("termini", "Il diritto del mediatore al pagamento della provvigione si prescrive in un anno.",
          (("cc:2950", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione"),)),),
        togli=(("termini", r"dieci anni|tempo determinato dalla legge"),), motivo="revisione n. 31"),
    "cc_prescrizioni_brevi": Correzione(aggiungi=(
        A("termini", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione.",
          (("cc:2950", "Si prescrive in un anno il diritto del mediatore al pagamento della provvigione"),)),
        A("termini", "Si prescrivono in un anno i diritti derivanti dai contratti di spedizione e di trasporto (diciotto mesi "
                     "se il trasporto ha inizio o termine fuori d'Europa).",
          (("cc:2951", "Si prescrivono in un anno i diritti derivanti dal contratto di spedizione e dal contratto di trasporto"),
           ("cc:2951", "diciotto mesi se il trasporto ha inizio o termine fuori d'Europa"))),
        A("termini", "Gli altri diritti derivanti dal contratto di assicurazione si prescrivono in due anni dal fatto su cui il "
                     "diritto si fonda (dieci anni per l'assicurazione sulla vita); le rate di premio in un anno.",
          (("cc:2952", "si prescrivono in due anni dal giorno in cui si e' verificato il fatto su cui il diritto si fonda"),
           ("cc:2952", "Il diritto al pagamento delle rate di premio si prescrive in un anno dalle singole scadenze")))),
        motivo="revisione n. 93"),
    "cc_luci_e_delle_vedute": Correzione(aggiungi=(
        A("termini", "L'azione del proprietario contro la veduta illegittima è un'azione reale (negatoria) e non si estingue per "
                     "il decorso di dieci anni: il limite è l'acquisto della servitù da parte del vicino per usucapione "
                     "ventennale.",
          (("cc:949", "Il proprietario puo' agire per far dichiarare l'inesistenza di diritti affermati da altri sulla cosa"),
           ("cc:1158", "si acquistano in virtu' del possesso continuato per venti anni"))),),
        togli=(("termini", r"dieci anni|tempo determinato dalla legge"),), motivo="revisione n. 39"),
    "dlgs286_controllo_delle_frontiere_respingimento_ed_espulsione": Correzione(aggiungi=(
        A("giudice_rito", "Il decreto di espulsione del prefetto si impugna davanti al giudice di pace del luogo in cui ha sede "
                          "l'autorità che ha disposto l'espulsione, con il rito semplificato di cognizione.",
          (("dlgs286:13", "Avverso il decreto di espulsione può essere presentato ricorso all'autorità giudiziaria ordinaria"),
           ("dlgs150:18", "È competente il giudice di pace del luogo in cui ha sede l'autorità che ha disposto l'espulsione"),
           ("dlgs150:18", "sono regolate dal rito semplificato di cognizione"))),
        A("termini", "Il ricorso contro il decreto di espulsione si propone, a pena di inammissibilità, entro venti giorni dalla "
                     "notificazione (quaranta se il ricorrente risiede all'estero).",
          (("dlgs150:18", "entro venti giorni dalla notificazione del provvedimento, ovvero entro quaranta giorni"),))),
        motivo="revisione n. 55"),
    "cpc_impugnazioni_in_generale": Correzione(aggiungi=(
        A("giudice_rito", "L'appello contro le sentenze del giudice di pace si propone al tribunale, quello contro le sentenze "
                          "del tribunale alla corte d'appello del luogo del giudice che ha pronunciato.",
          (("cpc:341", "L'appello contro le sentenze del giudice di pace e del tribunale si propone rispettivamente al tribunale "
                       "ed alla corte di appello"),)),
        A("giudice_rito", "Le sentenze d'appello o in unico grado si impugnano con ricorso per cassazione; la revocazione si "
                          "propone davanti allo stesso giudice che ha pronunciato la sentenza.",
          (("cpc:360", "Le sentenze pronunciate in grado d'appello o in unico grado possono essere impugnate con ricorso per "
                       "cassazione"),
           ("cpc:398", "La revocazione si propone con citazione davanti allo stesso giudice che ha pronunciato la sentenza "
                       "impugnata")))),
        togli=(("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente|citazione a comparire"),),
        motivo="revisione n. 58"),
    "opposizione_di": Correzione(aggiungi=_OPPOSIZIONE_DI, togli=(
        ("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente per le cause"),
        ("eccezioni", r"comparsa di risposta")), motivo="revisione n. 73"),
    "opposizione_tardiva_di": Correzione(aggiungi=_OPPOSIZIONE_DI[:1], togli=(
        ("giudice_rito", r"Il tribunale è competente per tutte|giudice di pace è competente per le cause"),
        ("eccezioni", r"comparsa di risposta")), motivo="revisione n. 70"),
    "reclamo_garante": Correzione(aggiungi=_GARANTE, togli=(("termini", r"dieci anni|tempo determinato dalla legge"),),
                                  motivo="revisione n. 98"),
    "privacy_tutela_dinanzi_al_garante": Correzione(aggiungi=_GARANTE[1:], motivo="revisione n. 101"),
    "atpo_445bis": Correzione(aggiungi=(
        A("termini", "Invalidità civile: la domanda giudiziale (oggi l'istanza di accertamento tecnico preventivo) si propone, "
                     "a pena di decadenza, entro sei mesi dalla comunicazione del provvedimento amministrativo; il ricorso "
                     "amministrativo non si applica.",
          (("dl269:42", "La domanda giudiziale e' proposta, a pena di decadenza, avanti alla competente autorita' giudiziaria "
                        "entro e non oltre sei mesi dalla data di comunicazione all'interessato del provvedimento emanato in "
                        "sede amministrativa"),
           ("dl269:42", "non trovano applicazione le disposizioni in materia di ricorso amministrativo"))),), motivo="revisione n. 95"),
    "deposito_cauzionale": Correzione(aggiungi=(
        A("termini", "La restituzione del deposito è un credito che sorge alla riconsegna dell'immobile e si prescrive nel "
                     "termine ordinario di dieci anni; gli interessi legali annuali sul deposito seguono la prescrizione "
                     "quinquennale delle prestazioni periodiche.",
          (("cc:2946", "i diritti si estinguono per prescrizione con il decorso di dieci anni"),
           ("l392:11", "Esso e' produttivo di interessi legali che debbono essere corrisposti al conduttore alla fine di ogni anno"),
           ("cc:2948", "tutto cio' che deve pagarsi periodicamente ad anno o in termini piu' brevi"))),),
        togli=(("termini", r"pigioni delle case"),), motivo="revisione n. 147"),
    "l392_locazione_di_immobili_urbani_adibiti_ad_uso_di_abitazione": Correzione(aggiungi=(
        A("eccezioni", "Per le locazioni abitative gli artt. 1, 3 e da 12 a 26 l. 392/1978 (durata, rinnovazione, equo canone) "
                       "sono abrogati; durata e rinnovo seguono la l. 431/1998 (canale libero e canale concordato).",
          (("l392:1", "ha disposto (con l'art. 14 comma 4) l'abrogazione del presente articolo \"limitatamente alle locazioni "
                      "abitative\""),
           ("l431:2", "durata non inferiore a quattro anni"))),),
        togli_sinonimi=("rinnovazione tacita", "equo canone"),
        togli_situazioni=(r"rinnov|equo canone|disdetta",), motivo="revisione n. 68"),
    "cc_dichiarazione_giudiziale_della_paternita_e_della_maternita": Correzione(aggiungi=(
        A("giudice_rito", "L'azione si propone direttamente, senza giudizio di ammissibilità (l'art. 274 c.c. è stato "
                          "dichiarato illegittimo per intero), con il rito per le persone, i minorenni e le famiglie.",
          (("cc:274", "ha dichiarato l'illegittimita' costituzionale del presente articolo"),
           ("cpc:473bis", "Le disposizioni del presente titolo si applicano ai procedimenti relativi allo stato delle persone"))),),
        togli=(("*", r"ammissibilit|inchiesta"),), motivo="revisione n. 47"),
}


def correzione(istituto: str) -> Correzione | None:
    return CORREZIONI.get(istituto)


def punti(c: Correzione) -> list[tuple[str, Punto, str]]:
    return [(a.sezione, Punto(a.testo, [Rif(k, an) for k, an in a.rif]), a.etichetta) for a in c.aggiungi]


# --------------------------------------------------------------------------------------------- Corte costituzionale
_SENTENZA = re.compile(
    r"La Corte [Cc]ostituzionale,?\s+con (?:la )?sentenza\s+(?P<data>[^,(]{0,60}?)\s*,?\s*n\.\s*(?P<num>\d+)"
    r"(?P<mezzo>[^;]{0,240}?)ha dichiarato\s*(?P<disp>[\"“]?\s*l'illegittimita'? costituzionale.{0,900}?)"
    r"(?=\s*-{4,}|\s*AGGIORNAMENTO \(|$)", re.S)


@lru_cache(maxsize=4096)
def pronunce_costituzionali(chiave: str) -> tuple[tuple[str, str, bool], ...]:
    """(estremi, dispositivo letterale, illegittimo per intero) per ogni dichiarazione di illegittimità nelle note."""
    from lex.harness.norme import testo_norma

    t = testo_norma(chiave)
    if t is None:
        return ()
    out = []
    for m in _SENTENZA.finditer(" ".join(t.testo.split())):
        anno = re.search(r"(\d{4})\s*$", m.group("data") or "")
        estremi = f"Corte cost. n. {m.group('num')}" + (f"/{anno.group(1)}" if anno else "")
        disp = m.group("disp").strip(" .\"”")
        intero = bool(re.search(r"costituzionale (?:del|dell'intero) presente articolo\s*$|costituzionale del presente "
                                r"articolo\b(?!\s*,?\s*nella parte)", disp))
        if all(e != estremi for e, _, _ in out):
            out.append((estremi, disp[:600], intero))
    return tuple(out)


def illegittimo_per_intero(chiave: str) -> str:
    return next((e for e, _d, intero in pronunce_costituzionali(chiave) if intero), "")


def punti_costituzionali(chiave: str) -> list[tuple[str, Punto, str]]:
    """La regola che risulta dalle sentenze della Corte costituzionale, con il dispositivo letterale delle note."""
    from lex.harness.norme import NORME

    out = []
    for estremi, disp, intero in pronunce_costituzionali(chiave):
        testo = (f"{NORME[chiave].citazione}: {estremi} ha dichiarato «{disp}»."
                 + (" L'articolo non si applica." if intero else " Il testo si legge con questa regola."))
        ancora = re.split(r"[\"“”]", disp)[-1] if '"' in disp or "“" in disp else disp
        ancora = max((p.strip(" .,") for p in re.split(r"[\"“”]", disp)), key=len)[:400]
        out.append(("eccezioni", Punto(testo, [Rif(chiave, ancora)]), "Pronuncia della Corte costituzionale sul testo"))
    return out
