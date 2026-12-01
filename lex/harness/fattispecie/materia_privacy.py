"""Protezione dei dati personali: reclamo al Garante e ricorso al giudice ordinario.

Base normativa (testo vigente): artt. 77, 79, 82 Reg. UE 2016/679; artt. 140-bis, 141, 142, 152 d.lgs. 196/2003;
art. 10 d.lgs. 150/2011.
"""
from __future__ import annotations

import re

from ..norme import piano
from .schede import R, Scheda, p

_DATI = (r"provvedimento del garante|(?:reclamo|segnalazione|ricorso) al garante|garante (?:della )?privacy|garante per la protezione|privacy|dati personali|\bgdpr\b|trattamento (?:dei|illecito)|"
         r"dati (?:sanitari|sensibili)|telecamer|videosorveglianz|telemarketing|chiamate pubblicitarie|diritto (?:di accesso|all oblio)")

RECLAMO_GARANTE = Scheda(
    regola="priv_reclamo_garante", materia="privacy", nome="reclamo al Garante per la protezione dei dati personali",
    segnali=(_DATI, r"garante|reclamo|segnalar"), esclusi=(r"risarciment|tribunale|opposizione al provvedimento|ricorr\w* al giudice|rigettat\w* il reclamo|"
                                                   r"garante ha (?:sanzionat|ingiunt|ordinat|respint|archiviat)|ordinanza|ci opponiamo|oppor",),
    punteggio=6,
    capito="Interessato che lamenta un trattamento dei propri dati in violazione del GDPR.",
    rimedio="reclamo al Garante (in alternativa al ricorso al giudice per lo stesso oggetto)",
    conclusione=[
        p("L'interessato che ritenga violati i propri diritti può proporre reclamo al Garante o ricorso all'autorità "
          "giudiziaria: il reclamo non si propone se per lo stesso oggetto e fra le stesse parti è già adito il giudice, e lo "
          "rende poi improponibile.",
          R("privacy:140bis", "puo' proporre reclamo al Garante o ricorso dinanzi all'autorita' giudiziaria"),
          R("privacy:140bis", "rende improponibile un'ulteriore domanda dinanzi all'autorita' giudiziaria")),
        p("Il reclamo indica in modo dettagliato fatti, disposizioni violate, misure richieste e titolare del trattamento, ed "
          "è sottoscritto dall'interessato o da un ente del terzo settore su suo mandato.",
          R("privacy:142", "indicazione per quanto possibile dettagliata dei fatti e delle circostanze"),
          R("privacy:141", "mediante reclamo ai sensi dell'articolo 77 del Regolamento")),
    ],
    cosa_fare=["Esercitare prima i diritti verso il titolare (accesso, cancellazione, opposizione) e conservare la richiesta.",
               "Predisporre il reclamo con documenti e misure richieste."],
    dati=["titolare del trattamento", "fatti e date", "richieste già fatte al titolare e risposte"],
)

RICORSO_GIUDICE_PRIVACY = Scheda(
    regola="priv_ricorso_giudice", materia="privacy", nome="ricorso al giudice per violazione dei dati personali e opposizione ai provvedimenti del Garante",
    segnali=(_DATI + r"|garante ha (?:sanzionat|ingiunt|ordinat)|sanzion\w*[^.]{0,60}trattamento dei dati",
             r"risarciment|giudice|tribunale|ricorso|opposizione al provvedimento|provvedimento del garante|danno|"
             r"garante ha (?:sanzionat|ingiunt|ordinat|respint|archiviat)|ci opponiamo|oppor"),
    punteggio=6,
    capito="Azione giudiziaria per violazione della normativa sui dati personali o contro un provvedimento del Garante.",
    rimedio="ricorso al tribunale (rito del lavoro) del luogo del titolare o dell'interessato",
    conclusione=[
        p("Chi subisce un danno materiale o immateriale da violazione del GDPR ha diritto al risarcimento dal titolare o dal "
          "responsabile del trattamento.", R("gdpr:82", "ha il diritto di ottenere il risarcimento del danno")),
        p("Le controversie sono del giudice ordinario e seguono il rito del lavoro; sono competenti in alternativa il tribunale "
          "del luogo del titolare o quello di residenza dell'interessato.",
          R("privacy:152", "sono attribuite all'autorita' giudiziaria ordinaria"),
          R("dlgs150:10", "sono regolate dal rito del lavoro"),
          R("dlgs150:10", "il tribunale del luogo di residenza dell'interessato")),
        p("Il ricorso contro i provvedimenti del Garante si propone, a pena di inammissibilità, entro trenta giorni dalla "
          "comunicazione (sessanta se il ricorrente risiede all'estero).",
          R("dlgs150:10", "entro trenta giorni dalla data di comunicazione del provvedimento")),
    ],
    dati=["titolare del trattamento e sua sede", "violazione e danno", "eventuale provvedimento del Garante e data di comunicazione"],
)

def _ruolo_data_breach(analisi, _comprensione, fatti):
    testo = piano(fatti.testo)
    ruoli = set(re.findall(
        r"(?<!non )\b(?:sono|siamo|come|in qualita di) (?:(?:il|la) )?(titolare|responsabile) del trattamento\b",
        testo,
    ))
    if len(ruoli) != 1:
        return
    analisi.dati_mancanti.pop(0)
    if ruoli == {"responsabile"}:
        analisi.conclusione = [analisi.conclusione[1]]
        analisi.dati_mancanti.pop(0)


DATA_BREACH = Scheda(
    regola="data_breach", materia="privacy", nome="notifica di una violazione dei dati personali",
    segnali=(r"data breach|violazion\w* (?:di|dei) dati personali",
             r"notific|comunic|72 ore|quanto tempo|entro quando|obblig"),
    esclusi=(r"risarciment|impugn|ricorso contro|sanzion\w* del garante",),
    tipi=frozenset({"parere", "termine"}),
    punteggio=9,
    capito="Obblighi di notifica o comunicazione per una possibile violazione di dati personali.",
    conclusione=[
        p("Il titolare notifica all'autorità competente senza ingiustificato ritardo e, ove possibile, "
          "entro 72 ore da quando viene a conoscenza della violazione, salvo che sia improbabile un "
          "rischio per i diritti e le libertà delle persone. Se la notifica è tardiva, il titolare ne "
          "spiega i motivi.",
          R("gdpr:33", "senza ingiustificato ritardo e, ove possibile, entro 72 ore"),
          R("gdpr:33", "a meno che sia improbabile"),
          R("gdpr:33", "è corredata dei motivi del ritardo")),
        p("Il responsabile del trattamento informa il titolare senza ingiustificato ritardo "
          "dopo aver appreso della violazione.",
          R("gdpr:33", "Il responsabile del trattamento informa il titolare del trattamento "
            "senza ingiustificato ritardo")),
        p("In caso di rischio elevato il titolare comunica la violazione agli interessati senza "
          "ingiustificato ritardo. Il titolare può ometterla se le protezioni applicate rendono i dati "
          "incomprensibili agli estranei oppure se misure successive scongiurano il rischio elevato. Se la comunicazione "
          "individuale richiede sforzi sproporzionati, serve una comunicazione pubblica o una "
          "misura analoga altrettanto efficace.",
          R("gdpr:34", "rischio elevato per i diritti e le libertà delle persone fisiche"),
          R("gdpr:34", "quali la cifratura"),
          R("gdpr:34", "misure atte a scongiurare il sopraggiungere di un rischio elevato"),
          R("gdpr:34", "detta comunicazione richiederebbe sforzi sproporzionati"),
          R("gdpr:34", "una comunicazione pubblica o a una misura simile")),
    ],
    dati=["ruolo di chi ha ricevuto la notizia (titolare o responsabile)",
          "momento in cui il titolare ha avuto conoscenza della violazione",
          "rischio per gli interessati e misure effettivamente adottate"],
    sinonimi=("violazione dei dati personali", "notifica di data breach"),
    situazioni=(
        "Il titolare scopre un accesso non autorizzato a dati personali e chiede se deve notificare la violazione.",
        "Il responsabile scopre una perdita di dati personali e chiede quando avvisare il titolare.",
        "Una violazione presenta un rischio elevato e il titolare chiede se deve informare gli interessati.",
    ),
    extra=_ruolo_data_breach,
)


SCHEDE = (RECLAMO_GARANTE, RICORSO_GIUDICE_PRIVACY, DATA_BREACH)
