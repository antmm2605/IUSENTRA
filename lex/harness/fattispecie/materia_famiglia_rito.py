"""Rito unificato delle persone, dei minorenni e delle famiglie (artt. 473-bis e seguenti c.p.c.): appello, reclamo dei
provvedimenti temporanei, memorie prima dell'udienza, difesa del convenuto.

Nate dal collaudo in chat del 06/12/2026: l'appello della sentenza di divorzio riceveva la citazione del rito ordinario
(art. 342 c.p.c.) mentre nel rito della famiglia l'appello si propone con ricorso (art. 473-bis.30 c.p.c.); il coniuge a
cui è chiesto l'assegno divorzile riceveva il ricorso di chi agisce. Le regole del rito ordinario (citazione, memorie
dell'art. 171-ter, appello con citazione, reclamo cautelare) escludono queste materie con ``FAMIGLIA``.

Base normativa (testo vigente): artt. 325, 327, 341, 342, 473-bis.12, 473-bis.14, 473-bis.16, 473-bis.17, 473-bis.22,
473-bis.24, 473-bis.30, 473-bis.31, 473-bis.32 c.p.c.; art. 5 l. 898/1970; art. 156 c.c.
"""
from __future__ import annotations

import re

from ..comprensione import Comprensione
from ..fatti import Fatti
from ..norme import piano
from ..termini import data_breve, termine_giorni, tocca_agosto
from .materia_difese_processuali import SchedaDifesa
from .schede import R, Scadenza, Scheda, p
from .strumenti import data_evento

# Materie del rito unificato (art. 473-bis c.p.c.), testo senza accenti: servono anche alle regole del rito ordinario
# per escludersi.
FAMIGLIA = (r"divorzi|separazion\w* (?:personale|giudiziale|consensuale|dei coniugi|con addebito)|\bseparazion|assegno divorzil|"
            r"assegno di mantenimento|mantenimento (?:dei|del|della|per i) figli|affidament\w* (?:dei|del|della) (?:figli|minor)|"
            r"collocament\w* (?:dei|del) (?:figli|minor)|responsabilita genitorial|stato delle persone|"
            r"scioglimento (?:del matrimonio|dell unione civile)|cessazione degli effetti civili|unione civile|473-?bis|"
            r"tribunale per i minorenni|dichiarazione (?:giudiziale )?di paternita|disconoscimento (?:di|della) paternita|"
            r"modifica delle condizioni (?:di|della) (?:separazione|divorzio)|rito (?:della )?famiglia|rito unificato")

_NOTIFICA = r"(?:sentenza|decisione)[^0-9]{0,40}(?:notificat\w*|comunicat\w*)(?: il)?"
_PUBBLICAZIONE = r"(?:pubblicat\w*|depositat\w*)(?: il)?"

APPELLO = Scheda(
    regola="fam_appello", materia="famiglia", nome="appello nel rito della famiglia (art. 473-bis.30 c.p.c.)",
    segnali=(r"appell|impugn\w*[^.?]{0,60}sentenz|sentenz\w*[^.?]{0,160}(?:si impugna|impugnar|impugnazion)|secondo grado", FAMIGLIA),
    esclusi=(r"cassazion|revocazion|penal|imputat|reato|provvediment\w* (?:temporane|provvisor|urgent)|reclam",), punteggio=8,
    capito="Impugnazione con appello di una sentenza pronunciata nel rito delle persone, dei minorenni e delle famiglie "
           "(separazione, divorzio, figli, stato delle persone).",
    rimedio="ricorso in appello alla corte d'appello, con i motivi specifici dell'art. 342 c.p.c.; non l'atto di citazione",
    giudice="corte d'appello nella cui circoscrizione ha sede il tribunale che ha pronunciato la sentenza",
    conclusione=[
        p("Nel rito della famiglia l'appello si propone con ricorso, che deve contenere le indicazioni previste dall'art. 342 "
          "c.p.c.: motivazione chiara, sintetica e specifica e, per ciascun motivo, a pena di inammissibilità, il capo "
          "impugnato con le censure in fatto e le violazioni di legge.",
          R("cpc:473bis30", "L'appello si propone con ricorso"),
          R("cpc:342", "deve essere motivato in modo chiaro, sintetico e specifico"), R("cpc:342", "a pena di inammissibilita'")),
        p("L'appello contro le sentenze del tribunale si propone alla corte d'appello nella cui circoscrizione ha sede il "
          "giudice che ha pronunciato la sentenza.", R("cpc:341", "si propone rispettivamente al tribunale ed alla corte di appello")),
        p("Depositato il ricorso, il presidente della corte fissa l'udienza e il termine entro cui l'appellante deve notificare "
          "ricorso e decreto all'appellato; fra la notificazione e l'udienza devono intercorrere almeno novanta giorni "
          "(centocinquanta se la notificazione è all'estero).",
          R("cpc:473bis31", "il termine entro il quale l'appellante deve provvedere alla notificazione del ricorso e del decreto"),
          R("cpc:473bis31", "un termine non minore di novanta giorni")),
        p("L'appellato si costituisce almeno trenta giorni prima dell'udienza con comparsa di costituzione, nella quale può "
          "proporre, a pena di decadenza, l'appello incidentale; l'appellante può replicare con memoria fino a venti giorni "
          "prima dell'udienza e l'appellato fino a dieci giorni prima.",
          R("cpc:473bis32", "almeno trenta giorni prima dell'udienza"), R("cpc:473bis32", "a pena di decadenza, proporre appello incidentale"),
          R("cpc:473bis32", "venti giorni prima dell'udienza"), R("cpc:473bis32", "dieci giorni prima")),
    ],
    termini=[
        p("Termine breve: trenta giorni dalla notificazione della sentenza; senza notificazione, sei mesi dalla "
          "pubblicazione.",
          R("cpc:325", "e' di trenta giorni"), R("cpc:326", "decorrono dalla notificazione della sentenza"),
          R("cpc:327", "dalla pubblicazione della sentenza")),
        p("Contro la sentenza che decide sullo stato delle persone mentre il processo continua per le altre domande è "
          "ammesso solo l'appello immediato.", R("cpc:473bis22", "è ammesso solo appello immediato")),
    ],
    scadenze=[Scadenza("appello con ricorso entro", 30, "giorni", _NOTIFICA, (R("cpc:325", "e' di trenta giorni"),),
                       modello="CIV_APPELLO_BREVE"),
              Scadenza("appello con ricorso (termine lungo) entro", 6, "mesi", _PUBBLICAZIONE,
                       (R("cpc:327", "dalla pubblicazione della sentenza"),), modello="CIV_APPELLO_LUNGO")],
    avvertenze=[p("Il rito unificato si applica ai procedimenti instaurati dopo il 28 febbraio 2023: per quelli pendenti a "
                  "quella data valgono le disposizioni anteriori.",
                  R("cpc:473bis30", "si applicano ai procedimenti instaurati successivamente a tale data"))],
    cosa_fare=["Verificare data di pubblicazione e di notificazione della sentenza e la data in cui è cominciato il primo grado.",
               "Consiglio operativo: depositare il ricorso entro il termine di impugnazione, senza attendere la notificazione.",
               "Redigere il ricorso con i motivi specifici per ciascun capo impugnato e depositarlo nel termine.",
               "Dopo il decreto del presidente, notificare ricorso e decreto all'appellato nel termine fissato."],
    dati=["sentenza, data di pubblicazione e di notificazione", "capi impugnati (stato, figli, assegni, casa)",
          "data di inizio del giudizio di primo grado"],
)


def _termine_reclamo(a, c: Comprensione, f: Fatti) -> None:
    dal = data_evento(f, r"(?:pronunciat\w*|comunicat\w*|notificat\w*|emess\w*|depositat\w*)(?: in udienza)?(?: il| in data)?")
    if dal is None:
        return
    al = termine_giorni(dal, 10, sospensione_feriale=False)
    a.termini.append(p(f"Provvedimento del {data_breve(dal)}: reclamo da depositare entro {data_breve(al)} (dieci giorni).",
                       R("cpc:473bis24", "entro il termine perentorio di dieci giorni")))
    if tocca_agosto(dal, al):
        a.dubbi.append("Il termine cade nel periodo feriale: verificare se nel caso concreto si applica la sospensione dal "
                       "1° al 31 agosto; la data indicata è calcolata senza sospensione, cioè nel modo più prudente.")


RECLAMO = Scheda(
    regola="fam_reclamo_provvedimenti", materia="famiglia",
    nome="reclamo dei provvedimenti temporanei e urgenti nel rito della famiglia (art. 473-bis.24 c.p.c.)",
    segnali=(r"reclam|impugn|contest", r"provvediment\w* (?:temporane|provvisor|urgent|president)|ordinanza[^.]{0,60}(?:temporane|"
                                       r"provvisor|urgent)|473-?bis\.? ?2[24]", FAMIGLIA),
    esclusi=(r"cassazion|penal",), punteggio=9,
    capito="Reclamo contro i provvedimenti temporanei e urgenti dati nel procedimento di separazione, divorzio o sui figli.",
    rimedio="reclamo con ricorso alla corte d'appello",
    giudice="corte d'appello",
    conclusione=[
        p("Si può proporre reclamo con ricorso alla corte d'appello contro i provvedimenti temporanei e urgenti dati alla "
          "prima udienza e contro quelli emessi in corso di causa che sospendono o limitano in modo sostanziale la "
          "responsabilità genitoriale o modificano in modo sostanziale affidamento e collocazione dei minori.",
          R("cpc:473bis24", "Si può proporre reclamo con ricorso alla corte d'appello"),
          R("cpc:473bis24", "sostanziali modifiche dell'affidamento e della collocazione dei minori")),
        p("Il reclamo va proposto entro il termine perentorio di dieci giorni dalla pronuncia del provvedimento in udienza, "
          "oppure dalla comunicazione o dalla notificazione se anteriore.",
          R("cpc:473bis24", "entro il termine perentorio di dieci giorni dalla pronuncia del provvedimento in udienza")),
    ],
    termini=[p("Il collegio decide con ordinanza entro sessanta giorni dal deposito del ricorso; l'ordinanza è immediatamente "
               "esecutiva.", R("cpc:473bis24", "entro sessanta giorni dal deposito del ricorso"))],
    extra=_termine_reclamo,
    avvertenze=["Consiglio operativo: non è il reclamo cautelare dell'art. 669-terdecies c.p.c. (quindici giorni, al "
                "collegio del tribunale): qui il termine è di dieci giorni e il giudice è la corte d'appello.",
                "Consiglio operativo: le circostanze sopravvenute si deducono davanti al giudice del merito, non con il reclamo."],
    dati=["data della pronuncia in udienza o della comunicazione dell'ordinanza", "contenuto del provvedimento reclamato"],
)

MEMORIE = Scheda(
    regola="fam_memorie_473bis17", materia="famiglia",
    nome="memorie prima dell'udienza nel rito della famiglia (art. 473-bis.17 c.p.c.)",
    segnali=(r"memori|ulteriori difese|473-?bis\.? ?17", FAMIGLIA), esclusi=(r"appell|cassazion|penal",), punteggio=8,
    tipi=frozenset({"parere", "redazione", "termine"}),
    capito="Termini e contenuto delle memorie che precedono la prima udienza nel rito della famiglia.",
    rimedio="memorie dell'attore e del convenuto a venti, dieci e cinque giorni prima dell'udienza (art. 473-bis.17 c.p.c.)",
    conclusione=[
        p("Entro venti giorni prima dell'udienza l'attore può depositare una memoria per prendere posizione sui fatti "
          "allegati dal convenuto e, a pena di decadenza, modificare o precisare domande e conclusioni, proporre le domande e "
          "le eccezioni conseguenti alle difese del convenuto, indicare mezzi di prova e produrre documenti.",
          R("cpc:473bis17", "Entro venti giorni prima della data dell'udienza, l'attore")),
        p("Entro dieci giorni prima dell'udienza il convenuto può depositare un'ulteriore memoria per precisare e modificare, "
          "a pena di decadenza, domande, eccezioni e conclusioni e indicare mezzi di prova, anche a prova contraria.",
          R("cpc:473bis17", "Entro dieci giorni prima della data dell'udienza, il convenuto")),
        p("Entro cinque giorni prima dell'udienza l'attore può depositare un'ulteriore memoria per le sole indicazioni di "
          "prova contraria.", R("cpc:473bis17", "Entro cinque giorni prima della data dell'udienza, l'attore")),
    ],
    avvertenze=["Consiglio operativo: non sono le tre memorie dell'art. 171-ter c.p.c. (quaranta, venti e dieci giorni): nel "
                "rito della famiglia i termini sono venti, dieci e cinque giorni prima dell'udienza."],
    dati=["data dell'udienza fissata nel decreto", "parte assistita (attore o convenuto)"],
)


def _assegni(a, c: Comprensione, f: Fatti) -> None:
    t = piano(f.testo)
    if re.search(r"assegno divorzil|divorzi", t):
        a.conclusione.insert(0, p(
            "Assegno divorzile: il tribunale lo dispone quando il coniuge che lo chiede non ha mezzi adeguati o non può "
            "procurarseli per ragioni oggettive, tenuto conto delle condizioni dei coniugi, delle ragioni della decisione, "
            "del contributo personale ed economico dato da ciascuno alla conduzione familiare e alla formazione del "
            "patrimonio, del reddito di entrambi e della durata del matrimonio. Chi resiste contesta questi presupposti: "
            "documenta redditi, patrimonio e capacità di lavoro dell'altro coniuge e il contributo dato da ciascuno.",
            R("l898:5", "non ha mezzi adeguati o comunque non può procurarseli per ragioni oggettive"),
            R("l898:5", "del contributo personale ed economico dato da ciascuno alla conduzione familiare"),
            R("l898:5", "anche in rapporto alla durata del matrimonio")))
        a.conclusione.insert(1, p("L'obbligo di corrispondere l'assegno cessa se il coniuge che lo riceve passa a nuove nozze.",
                                  R("l898:5", "cessa se il coniuge, al quale deve essere corrisposto, passa a nuove nozze")))
    elif re.search(r"separazion|mantenimento (?:della moglie|del marito|del coniuge)", t):
        a.conclusione.insert(0, p(
            "Mantenimento nella separazione: spetta al coniuge a cui la separazione non è addebitabile e che non ha adeguati "
            "redditi propri, ed è determinato in relazione alle circostanze e ai redditi dell'obbligato. Chi resiste può "
            "chiedere l'addebito, provare i redditi propri dell'altro coniuge e documentare i propri.",
            R("cc:156", "cui non sia addebitabile la separazione"), R("cc:156", "qualora egli non abbia adeguati redditi propri")))


DIFESA_CONVENUTO = SchedaDifesa(
    regola="fam_difesa_convenuto", materia="famiglia — difesa del convenuto", processo="famiglia", lato="passivo",
    nome="difesa del coniuge o del genitore convenuto nel rito della famiglia (art. 473-bis.16 c.p.c.)",
    segnali=(FAMIGLIA,), esclusi=(r"appell|cassazion|penal|reclam",), punteggio=10,
    capito="Assisto il coniuge (o il genitore) contro cui è proposta la domanda di separazione, divorzio, assegno o "
           "regolamento dei figli.",
    rimedio="comparsa di risposta del convenuto nel rito della famiglia, depositata nel termine assegnato dal giudice",
    giudice="tribunale davanti al quale è proposto il ricorso",
    conclusione=[
        p("Il convenuto si costituisce nel termine assegnato dal giudice depositando la comparsa di risposta, che contiene, "
          "anche a pena di decadenza, le indicazioni degli artt. 167 e 473-bis.12 c.p.c.: difese, eccezioni non rilevabili "
          "d'ufficio, domande riconvenzionali, mezzi di prova e documenti.",
          R("cpc:473bis16", "Il convenuto si costituisce nel termine assegnato dal giudice, depositando comparsa di risposta"),
          R("cpc:473bis16", "anche a pena di decadenza")),
        p("Se ci sono domande di contributo economico o figli minori vanno depositati le dichiarazioni dei redditi degli "
          "ultimi tre anni, la documentazione su immobili, beni mobili registrati e quote sociali e gli estratti conto degli "
          "ultimi tre anni.", R("cpc:473bis12", "le dichiarazioni dei redditi degli ultimi tre anni"),
          R("cpc:473bis12", "gli estratti conto dei rapporti bancari e finanziari relativi agli ultimi tre anni")),
    ],
    termini=[
        p("Il decreto del presidente fissa il termine per la costituzione del convenuto, che deve avvenire almeno trenta "
          "giorni prima dell'udienza; la costituzione oltre il termine comporta le decadenze degli artt. 38 e 167 c.p.c.",
          R("cpc:473bis14", "almeno trenta giorni prima dell'udienza"),
          R("cpc:473bis14", "implica le decadenze di cui agli articoli 38 e 167")),
        p("Dopo la comparsa, il convenuto può depositare un'ulteriore memoria entro dieci giorni prima dell'udienza.",
          R("cpc:473bis17", "Entro dieci giorni prima della data dell'udienza, il convenuto")),
    ],
    extra=_assegni,
    avvertenze=["Consiglio operativo: il termine per costituirsi è scritto nel decreto di fissazione dell'udienza notificato "
                "con il ricorso: annotarlo subito, perché da esso dipendono le decadenze."],
    cosa_fare=["Leggere nel decreto la data dell'udienza e il termine assegnato per la costituzione.",
               "Raccogliere redditi, patrimonio ed estratti conto degli ultimi tre anni da depositare con la comparsa.",
               "Decidere le domande riconvenzionali (affidamento, assegnazione della casa, assegni; nella separazione anche l'addebito)."],
    dati=["decreto di fissazione dell'udienza e termine assegnato", "domande proposte dalla controparte",
          "redditi e patrimonio delle due parti", "figli minori o non autosufficienti"],
)

SCHEDE = (DIFESA_CONVENUTO, RECLAMO, APPELLO, MEMORIE)
