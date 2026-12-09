"""Diritto dell'Unione europea davanti al giudice: ricorso di annullamento, rinvio pregiudiziale, opposizione
all'ingiunzione di pagamento europea.

Base normativa (testo ufficiale): artt. 263 e 267 TFUE (versione consolidata, GU C 202 del 7.6.2016); artt. 58, 59 e
60 del regolamento di procedura del Tribunale (GU L 105 del 23.4.2015); artt. 16, 17 e 20 del regolamento (CE) n.
1896/2006 (biblioteca di consultazione di IUSENTRA).

Nate dal collaudo in chat del 06/12/2026: il ricorso dell'art. 263 TFUE finiva nella protezione internazionale per le
parole «decisione della Commissione»; l'ingiunzione di pagamento europea riceveva i quaranta giorni dell'art. 641 c.p.c.
al posto dei trenta dell'art. 16 del regolamento; l'istanza per il rinvio pregiudiziale non aveva uno strumento.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from ..termini import data_breve
from .schede import Bozza, R, Scheda, p
from .strumenti import data_evento

# Segnali dell'ordinamento dell'Unione (testo senza accenti e apostrofi): servono anche alle altre schede per escludersi.
UNIONE = (r"\btfue\b|trattato sul funzionamento|corte di giustizia|tribunale dell unione|tribunale ue\b|\bcgue\b|\bguue\b|"
          r"gazzetta ufficiale dell unione|commissione europea|ricorso (?:di|per) annullamento[^.]{0,40}(?:263|unione|ue\b)|"
          r"(?:\b(?:art\w*\.?|ex)\s*)26[37]\b[^.]{0,12}tfue")
INGIUNZIONE_EUROPEA = (r"ingiunzion\w* (?:di pagamento )?europe\w*|decreto ingiuntivo europeo|1896\s*/\s*2006|"
                       r"procedimento europeo d ?ingiunzione|european order for payment")


def _piu_mesi(d: date, mesi: int) -> date:
    """Stesso numero di giorno nel mese di arrivo; se manca, l'ultimo giorno di quel mese (art. 58, par. 1, lett. b)."""
    anno, mese = d.year + (d.month - 1 + mesi) // 12, (d.month - 1 + mesi) % 12 + 1
    return date(anno, mese, min(d.day, calendar.monthrange(anno, mese)[1]))


def _fine_settimana(a, scadenza: date, festivita: str) -> None:
    if scadenza.weekday() >= 5:
        a.dubbi.append(f"Il {data_breve(scadenza)} è un sabato o una domenica: {festivita}")


def _termine_annullamento(a, c, f) -> None:
    pubblicazione = data_evento(f, r"pubblicat\w*(?: nella| in| sulla)?(?: guue| gazzetta[^0-9]{0,40})?(?: il| in data)?")
    notifica = data_evento(f, r"(?:notificat\w*|comunicat\w*)(?: al ricorrente| alla societa| al destinatario)?(?: il| in data)?")
    if pubblicazione and not notifica:
        decorrenza = pubblicazione + timedelta(days=14)
        due_mesi = _piu_mesi(decorrenza, 2)
        scadenza = due_mesi + timedelta(days=10)
        a.termini.append(p(
            f"Atto pubblicato nella Gazzetta ufficiale dell'Unione europea il {data_breve(pubblicazione)}: il termine si "
            f"calcola dalla fine del quattordicesimo giorno successivo ({data_breve(decorrenza)}); due mesi scadono il "
            f"{data_breve(due_mesi)}; con i dieci giorni per la distanza il ricorso va depositato entro "
            f"{data_breve(scadenza)}.",
            R("tfue:263", "nel termine di due mesi"), R("rptue:59", "quattordicesimo giorno successivo"),
            R("rptue:60", "termine forfettario in ragione della distanza di dieci giorni")))
    elif notifica and not pubblicazione:
        due_mesi = _piu_mesi(notifica, 2)
        scadenza = due_mesi + timedelta(days=10)
        a.termini.append(p(
            f"Atto notificato al ricorrente il {data_breve(notifica)}: due mesi scadono il {data_breve(due_mesi)}; con i "
            f"dieci giorni per la distanza il ricorso va depositato entro {data_breve(scadenza)}.",
            R("tfue:263", "dalla sua notificazione al ricorrente"),
            R("rptue:60", "termine forfettario in ragione della distanza di dieci giorni")))
    else:
        if pubblicazione and notifica:
            a.dubbi.append("La domanda indica sia la pubblicazione sia la notificazione: il termine decorre dalla "
                           "notificazione per il destinatario dell'atto e dalla pubblicazione per gli altri; precisare la "
                           "posizione del ricorrente.")
        return
    a.dati_mancanti = [d for d in a.dati_mancanti if not d.startswith("data di pubblicazione")]
    _fine_settimana(a, scadenza, "la scadenza è prorogata alla fine del successivo giorno non festivo (art. 58, par. 2, "
                                 "del regolamento di procedura); controllare anche l'elenco delle festività della Corte.")


ANNULLAMENTO = Scheda(
    regola="ue_ricorso_annullamento", materia="diritto dell'Unione europea",
    nome="ricorso di annullamento di un atto dell'Unione (art. 263 TFUE)",
    segnali=(r"annullament|impugn|ricorso|ricorrere",
             r"\b263\b[^.]{0,20}tfue|tfue[^.]{0,30}\b263\b|tribunale dell unione|tribunale ue\b|"
             r"(?:decisione|regolamento|atto|provvedimento) (?:della|del|di un|dell) (?:commissione europea|consiglio dell unione|"
             r"banca centrale europea|parlamento europeo|agenzia europea)|"
             r"(?:decisione|atto) della commissione[^.]{0,60}(?:guue|gazzetta ufficiale dell unione|aiuti di stato|concorrenza|antitrust)|"
             r"(?:guue|gazzetta ufficiale dell unione)[^.]{0,80}(?:ricorso|annullament|impugn)"),
    esclusi=(r"commissione territoriale|protezione internazionale|asilo|rinvio pregiudiziale|\b267\b",), punteggio=9,
    capito="Impugnazione di un atto di un'istituzione dell'Unione europea davanti al giudice dell'Unione.",
    rimedio="ricorso di annullamento davanti al giudice dell'Unione europea (art. 263 TFUE)",
    giudice="Corte di giustizia dell'Unione europea (per i ricorsi dei privati il Tribunale: competenza da confermare "
            "sull'art. 256 TFUE e sullo statuto, che non sono nell'archivio di IUSENTRA)",
    conclusione=[
        p("Qualsiasi persona fisica o giuridica può proporre ricorso contro gli atti adottati nei suoi confronti o che la "
          "riguardano direttamente e individualmente, e contro gli atti regolamentari che la riguardano direttamente e che "
          "non comportano misure d'esecuzione; i motivi sono incompetenza, violazione delle forme sostanziali, violazione "
          "dei trattati o delle regole relative alla loro applicazione, sviamento di potere.",
          R("tfue:263", "che la riguardano direttamente e individualmente"), R("tfue:263", "sviamento di potere")),
        p("Il ricorso va proposto nel termine di due mesi che decorre, secondo i casi, dalla pubblicazione dell'atto, dalla "
          "sua notificazione al ricorrente o, in mancanza, dal giorno in cui il ricorrente ne ha avuto conoscenza.",
          R("tfue:263", "nel termine di due mesi")),
    ],
    termini=[
        p("Se il termine decorre dalla pubblicazione nella Gazzetta ufficiale dell'Unione europea, si calcola dalla fine del "
          "quattordicesimo giorno successivo alla pubblicazione.", R("rptue:59", "quattordicesimo giorno successivo")),
        p("I termini processuali sono aumentati di un termine forfettario di dieci giorni in ragione della distanza.",
          R("rptue:60", "termine forfettario in ragione della distanza di dieci giorni")),
        p("Il giorno dell'evento non si conta; il termine in mesi scade il giorno con lo stesso numero; i termini comprendono "
          "sabati, domeniche e festività e non sono sospesi durante le ferie giudiziarie; se l'ultimo giorno è sabato, "
          "domenica o festività riconosciuta, la scadenza è prorogata alla fine del successivo giorno non festivo.",
          R("rptue:58", "non è incluso nel termine"), R("rptue:58", "non sono sospesi durante le ferie giudiziarie"),
          R("rptue:58", "prorogata sino alla fine del successivo giorno non festivo")),
    ],
    extra=_termine_annullamento,
    avvertenze=["Consiglio operativo: gli articoli 58, 59 e 60 sono letti dal testo del regolamento di procedura del "
                "Tribunale pubblicato nella GU L 105 del 23.4.2015; prima del deposito controllare la versione consolidata "
                "sul sito della Corte di giustizia.",
                "Consiglio operativo: non si applicano la sospensione feriale italiana né i termini del processo nazionale "
                "(non è un ricorso al TAR né alla sezione immigrazione)."],
    cosa_fare=["Stabilire se il cliente è destinatario dell'atto o se ne è riguardato direttamente e individualmente.",
               "Fissare il giorno da cui decorre il termine: pubblicazione, notificazione o conoscenza.",
               "Depositare il ricorso entro la scadenza calcolata, con le modalità indicate dal giudice dell'Unione."],
    dati=["data di pubblicazione nella GUUE oppure di notificazione dell'atto", "istituzione che ha adottato l'atto",
          "posizione del ricorrente rispetto all'atto (destinatario o terzo)"],
)

RINVIO = Scheda(
    regola="ue_rinvio_pregiudiziale", materia="diritto dell'Unione europea",
    nome="istanza al giudice per il rinvio pregiudiziale alla Corte di giustizia (art. 267 TFUE)",
    segnali=(r"rinvio pregiudiziale|questione pregiudiziale[^.]{0,60}(?:corte di giustizia|unione|ue\b)|"
             r"\b267\b[^.]{0,20}tfue|tfue[^.]{0,30}\b267\b",),
    esclusi=(r"363-?bis|rinvio pregiudiziale (?:alla|in) cassazione|corte di cassazione",), punteggio=9,
    tipi=frozenset({"parere", "redazione"}),
    capito="Richiesta al giudice della causa di rivolgersi alla Corte di giustizia dell'Unione europea in via pregiudiziale.",
    rimedio="istanza al giudice della causa perché disponga il rinvio pregiudiziale alla Corte di giustizia (art. 267 TFUE)",
    giudice="giudice davanti al quale pende la causa",
    conclusione=[
        p("La Corte di giustizia è competente a pronunciarsi in via pregiudiziale sull'interpretazione dei trattati e sulla "
          "validità e l'interpretazione degli atti delle istituzioni, degli organi e degli organismi dell'Unione.",
          R("tfue:267", "in via pregiudiziale"), R("tfue:267", "sulla validità e l'interpretazione degli atti")),
        p("Il giudice nazionale può rivolgersi alla Corte quando reputa la decisione sul punto necessaria per emanare la sua "
          "sentenza; il giudice contro le cui decisioni non è ammesso ricorso giurisdizionale di diritto interno è tenuto a "
          "farlo.", R("tfue:267", "qualora reputi necessaria per emanare la sua sentenza"),
          R("tfue:267", "tale giurisdizione è tenuta a rivolgersi alla Corte")),
    ],
    avvertenze=["Consiglio operativo: il rinvio lo dispone il giudice, non la parte: l'istanza deve mostrare che la questione "
                "è rilevante per decidere la causa e indicare la disposizione dell'Unione, il dubbio interpretativo e il "
                "quesito proposto."],
    cosa_fare=["Indicare la disposizione dell'Unione da interpretare (articolo e atto) e la norma interna in conflitto.",
               "Spiegare perché la risposta della Corte è necessaria per decidere la causa.",
               "Proporre il testo del quesito e depositare l'istanza nel fascicolo della causa pendente."],
    dati=["giudice e numero di ruolo della causa pendente", "disposizione dell'Unione da interpretare",
          "norma o clausola nazionale di cui si discute", "quesito da proporre alla Corte"],
    bozza=Bozza(
        titolo="ISTANZA DI RINVIO PREGIUDIZIALE ALLA CORTE DI GIUSTIZIA DELL'UNIONE EUROPEA (art. 267 TFUE)",
        oggetto="istanza perché il giudice disponga il rinvio pregiudiziale alla Corte di giustizia dell'Unione europea",
        diritto=["La Corte di giustizia dell'Unione europea è competente a pronunciarsi in via pregiudiziale "
                 "sull'interpretazione dei trattati e sulla validità e l'interpretazione degli atti delle istituzioni "
                 "(art. 267, primo comma, TFUE).",
                 "Il giudice nazionale può domandare alla Corte di pronunciarsi quando reputa la decisione necessaria per "
                 "emanare la sua sentenza; vi è tenuto il giudice contro le cui decisioni non è ammesso ricorso "
                 "giurisdizionale di diritto interno (art. 267, secondo e terzo comma, TFUE).",
                 "Disposizione dell'Unione di cui si chiede l'interpretazione: [da completare: articolo e atto].",
                 "Rilevanza della questione per la decisione della causa: [da completare].",
                 "Quesito proposto: [da completare]."],
        conclusioni="disporre il rinvio pregiudiziale alla Corte di giustizia dell'Unione europea sul quesito indicato e "
                    "sospendere il giudizio fino alla pronuncia della Corte",
        documenti="atti della causa da cui risulta la rilevanza della questione; testo della disposizione dell'Unione",
        norme_struttura="art. 267 TFUE",
    ),
)


def _termine_opposizione_europea(a, c, f) -> None:
    notifica = data_evento(f, r"notificat\w*(?: al convenuto| al debitore| alla societa| al mio cliente| alla mia cliente)?"
                              r"(?: il| in data)?")
    if notifica is None:
        return
    scadenza = notifica + timedelta(days=30)
    a.termini.append(p(
        f"Ingiunzione notificata al convenuto il {data_breve(notifica)}: l'opposizione va inviata al giudice d'origine entro "
        f"{data_breve(scadenza)} (trenta giorni dalla notificazione).",
        R("reg1896:16", "30 giorni che decorrono dal momento in cui l'ingiunzione è stata notificata al convenuto")))
    a.dati_mancanti = [d for d in a.dati_mancanti if not d.startswith("data della notificazione")]
    _fine_settimana(a, scadenza, "verificare la proroga al giorno lavorativo successivo con le regole di computo dei "
                                 "termini dell'Unione e con i giorni festivi dello Stato del giudice d'origine.")


OPPOSIZIONE_INGIUNZIONE_EUROPEA = Scheda(
    regola="ue_opposizione_ingiunzione_europea", materia="diritto dell'Unione europea",
    nome="opposizione all'ingiunzione di pagamento europea (Reg. CE 1896/2006)",
    segnali=(INGIUNZIONE_EUROPEA,), punteggio=10, lato="passivo",
    capito="Convenuto che ha ricevuto un'ingiunzione di pagamento europea e vuole opporsi.",
    rimedio="opposizione con il modulo standard F inviata al giudice d'origine che ha emesso l'ingiunzione",
    giudice="giudice d'origine (quello dello Stato membro che ha emesso l'ingiunzione)",
    conclusione=[
        p("Il convenuto può presentare opposizione all'ingiunzione di pagamento europea davanti al giudice d'origine con il "
          "modulo standard F; il termine per l'invio è di trenta giorni dalla notificazione dell'ingiunzione al convenuto.",
          R("reg1896:16", "dinanzi al giudice d'origine utilizzando il modulo standard F"),
          R("reg1896:16", "30 giorni che decorrono dal momento in cui l'ingiunzione è stata notificata al convenuto")),
        p("Nell'opposizione il convenuto indica che contesta il credito, senza essere tenuto a precisarne le ragioni.",
          R("reg1896:16", "senza essere tenuto a precisarne le ragioni")),
        p("Se l'opposizione è presentata nel termine, il procedimento prosegue davanti ai giudici competenti dello Stato "
          "membro d'origine, salvo che il ricorrente abbia chiesto l'estinzione in tale caso.",
          R("reg1896:17", "il procedimento prosegue dinanzi ai giudici competenti dello Stato membro d'origine")),
    ],
    termini=[p("Scaduto il termine, il riesame dell'ingiunzione si può chiedere solo nei casi eccezionali previsti.",
               R("reg1896:20", "Scaduto il termine di cui all'articolo 16, paragrafo 2"))],
    extra=_termine_opposizione_europea,
    avvertenze=["Consiglio operativo: non è un decreto ingiuntivo italiano: non valgono i quaranta giorni dell'art. 641 "
                "c.p.c. né la sospensione feriale, e l'opposizione non si propone con atto di citazione al giudice italiano "
                "ma con il modulo F al giudice che ha emesso l'ingiunzione.",
                "Consiglio operativo: conservare la prova della data di notificazione e della data di invio del modulo F."],
    cosa_fare=["Leggere sull'ingiunzione (modulo E) il giudice d'origine e la data di notificazione.",
               "Compilare e firmare il modulo standard F e inviarlo al giudice d'origine entro il termine.",
               "Preparare la difesa per il giudizio che prosegue nello Stato membro d'origine."],
    dati=["data della notificazione dell'ingiunzione al convenuto", "giudice d'origine e Stato membro",
          "importo richiesto e ragioni della contestazione"],
)

SCHEDE = (ANNULLAMENTO, RINVIO, OPPOSIZIONE_INGIUNZIONE_EUROPEA)
