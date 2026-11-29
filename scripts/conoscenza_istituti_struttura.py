"""Istituti ricavati dalla STRUTTURA dei testi vigenti (albero di Normattiva + biblioteca di consultazione).

Uso:
  python scripts/conoscenza_istituti_struttura.py --db codici_leggi.sqlite [--citazioni conteggi.json] [--prova]

Un istituto è un gruppo di articoli con una rubrica comune (capo, sezione, paragrafo dell'albero ufficiale) e una
disciplina riconoscibile. Il nome viene dalla rubrica ufficiale della partizione (solo la preposizione iniziale «Del/Della…»
si toglie e, se due partizioni hanno la stessa rubrica, si aggiunge fra parentesi quella della partizione che le contiene);
la materia dalla posizione nel codice (libro, titolo). Le partizioni senza disciplina utile all'avvocato (organi e uffici,
vigilanza, disposizioni transitorie e finali, abrogazioni) non diventano istituti: le regole di selezione sono qui sotto,
una per riga, con la materia.

Nei capi del codice penale con molti articoli, i reati più applicati diventano istituti a sé: il «più applicato» non si
sceglie a memoria ma dal numero di decisioni della Cassazione (SentenzeWeb) che citano l'articolo (``--citazioni``,
calcolato con le stesse interrogazioni di ``scripts/sentenze_per_norma.py``); il reato è l'articolo con la sua rubrica,
più gli articoli seguenti che lo completano (circostanze, casi di procedibilità).

Scrive:
- ``lex/harness/dati/norme_vigenti_istituti.json.gz``: il testo vigente degli articoli degli istituti (registro delle norme
  di Lex: chiave, estremi, citazione, rubrica, URN Normattiva, impronta), dalla biblioteca in sola lettura;
- ``lex/conoscenza/dati/istituti.json``: gli istituti nuovi (origine «struttura») e, per gli istituti già presenti che
  coprono la stessa partizione, le norme della partizione aggiunte a quelle di riferimento.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

from lex.conoscenza.istituti import TASSONOMIA, slug  # noqa: E402
from lex.conoscenza.struttura import carica as carica_struttura, rubrica_leggibile  # noqa: E402
from lex.conoscenza.testo_norme import abrogazione_nelle_note  # noqa: E402

USCITA_NORME = RADICE / "lex" / "harness" / "dati" / "norme_vigenti_istituti.json.gz"

# Atto: estremi per il registro (come «art. N <estremi>») e sigla della citazione («art. N <sigla>»).
ESTREMI = {
    "cc": ("r.d. 262/1942", "c.c."), "cpc": ("r.d. 1443/1940", "c.p.c."), "cp": ("r.d. 1398/1930", "c.p."),
    "cpp": ("d.p.r. 447/1988", "c.p.p."), "cpa": ("d.lgs. 104/2010", "c.p.a."),
    "dlgs206": ("d.lgs. 206/2005", "d.lgs. 206/2005 (codice del consumo)"),
    "ccii": ("d.lgs. 14/2019", "d.lgs. 14/2019 (CCII)"), "tub": ("d.lgs. 385/1993", "d.lgs. 385/1993 (TUB)"),
    "tuf": ("d.lgs. 58/1998", "d.lgs. 58/1998 (TUF)"), "privacy": ("d.lgs. 196/2003", "d.lgs. 196/2003"),
    "dlgs285": ("d.lgs. 285/1992", "d.lgs. 285/1992 (codice della strada)"),
    "dlgs286": ("d.lgs. 286/1998", "d.lgs. 286/1998"), "dlgs165": ("d.lgs. 165/2001", "d.lgs. 165/2001"),
    "dlgs546": ("d.lgs. 546/1992", "d.lgs. 546/1992"),
    "tu175": ("d.lgs. 175/2024", "d.lgs. 175/2024 (TU giustizia tributaria)"),
    "dlgs28": ("d.lgs. 28/2010", "d.lgs. 28/2010"), "l392": ("l. 392/1978", "l. 392/1978"),
    "l431": ("l. 431/1998", "l. 431/1998"),
    "dlgs274": ("d.lgs. 274/2000", "d.lgs. 274/2000"), "dlgs168": ("d.lgs. 168/2003", "d.lgs. 168/2003"),
    "dlgs150_11": ("d.lgs. 150/2011", "d.lgs. 150/2011"), "dl269": ("d.l. 269/2003", "d.l. 269/2003"),
}

# Norme di competenza, rito e procedibilità che le schede citano anche se la loro partizione non è un istituto
# (regole di Lex e revisione giuridica): collegio e giudice monocratico, azione penale d'ufficio, giudice di pace penale,
# sezioni specializzate in materia di impresa.
EXTRA = [("cpc", "regio.decreto:1940-10-28;1443", "50bis"), ("cpc", "regio.decreto:1940-10-28;1443", "50ter"),
         ("cpp", "decreto.del.presidente.della.repubblica:1988-09-22;447", "50"),
         ("cp", "regio.decreto:1930-10-19;1398", "160"), ("cp", "regio.decreto:1930-10-19;1398", "161"),
         ("dlgs274", "decreto.legislativo:2000-08-28;274", "4"), ("dlgs168", "decreto.legislativo:2003-06-27;168", "3"),
         ("dlgs150_11", "decreto.legislativo:2011-09-01;150", "18"), ("dl269", "decreto.legge:2003-09-30;269", "42"),
         ("cpc", "regio.decreto:1940-10-28;1443", "669quaterdecies")]

# Selezione: (atto, espressione cercata nel percorso «NUMERO rubrica > …» della partizione, materia | None = esclusa).
# Vale la prima regola che corrisponde; una partizione senza regola resta fuori.
S = [
    # ---------------------------------------------------------------- codice civile, libro I
    ("cc", r"DELLA PARENTELA", "famiglia e minori"),
    ("cc", r"LIBRO PRIMO.*(PERSONE FISICHE|PERSONE GIURIDICHE|DOMICILIO|ASSENZA)", "persone ed enti"),
    ("cc", r"Disposizioni penali", None),
    ("cc", r"LEGITTIMAZIONE DEI FIGLI NATURALI|adozione speciale", None),
    ("cc", r"LIBRO PRIMO", "famiglia e minori"),
    # ---------------------------------------------------------------- libro II
    ("cc", r"LIBRO SECONDO", "successioni"),
    # ---------------------------------------------------------------- libro III
    ("cc", r"riordinamento della proprietà rurale|bonifica integrale|vincoli idrogeologici|ordine corporativo", None),
    ("cc", r"DEL POSSESSO|DENUNZIA DI NUOVA OPERA", "possessorio"),
    ("cc", r"LIBRO TERZO", "diritti reali e condominio"),
    # ---------------------------------------------------------------- libro IV
    ("cc", r"LIBRO QUARTO.*DEI FATTI ILLECITI", "responsabilità civile"),
    ("cc", r"LIBRO QUARTO.*(locazione|DELLA LOCAZIONE)", "locazioni"),
    ("cc", r"LIBRO QUARTO.*(contratti bancari|Del conto corrente)", "bancario e finanziario"),
    ("cc", r"LIBRO QUARTO.*(DELLE OBBLIGAZIONI IN GENERALE|PROMESSE UNILATERALI|TITOLI DI CREDITO|GESTIONE DI AFFARI|"
           r"PAGAMENTO DELL'INDEBITO|ARRICCHIMENTO SENZA CAUSA)", "obbligazioni"),
    ("cc", r"LIBRO QUARTO", "contratti"),
    # ---------------------------------------------------------------- libro V
    ("cc", r"LIBRO QUINTO.*(ordinanze corporative|contratto collettivo di lavoro e delle norme equiparate|TITOLO I DELLA "
           r"DISCIPLINA DELLE ATTIVITÀ PROFESSIONALI.*Disposizioni generali$)", None),
    ("cc", r"mezzadria|colonia parziaria|soccida|Disposizione finale$|IMPRESA AGRICOLA.*Disposizioni generali", None),
    ("cc", r"LIBRO QUINTO.*(DISPOSIZIONI PENALI IN MATERIA DI SOCIETÀ|Delle falsità|illeciti commessi|altri illeciti)",
     "penale"),
    ("cc", r"LIBRO QUINTO.*(Dei collaboratori dell.imprenditore|Del rapporto di lavoro|LAVORO SUBORDINATO IN PARTICOLARI RAPPORTI|Del tirocinio|lavoro "
           r"domestico|DEL LAVORO AUTONOMO.*Disposizioni generali)", "lavoro"),
    ("cc", r"Delle professioni intellettuali", "contratti"),
    ("cc", r"ASSOCIAZIONE IN PARTECIPAZIONE", "contratti"),
    ("cc", r"LIBRO QUINTO", "società e impresa"),
    # ---------------------------------------------------------------- libro VI
    ("cc", r"DELLE PROVE", "prove"),
    ("cc", r"DELLA PRESCRIZIONE E DELLA DECADENZA", "prescrizione e decadenza"),
    ("cc", r"TUTELA GIURISDIZIONALE DEI DIRITTI", "esecuzione"),
    ("cc", r"DELLA TRASCRIZIONE", "diritti reali e condominio"),
    ("cc", r"LIBRO SESTO", "garanzie del credito"),
    # ---------------------------------------------------------------- codice di procedura civile
    ("cpc", r"DEL PUBBLICO MINISTERO|Del cancelliere|designazione del giudice istruttore|composizione del tribunale", None),
    ("cpc", r"Dell'istruzione probatoria", "prove"),
    ("cpc", r"DELLE IMPUGNAZIONI", "impugnazioni civili"),
    ("cpc", r"previdenza e di assistenza", "previdenza"),
    ("cpc", r"CONTROVERSIE IN MATERIA DI LAVORO", "lavoro"),
    ("cpc", r"persone, minorenni e famiglie", "famiglia e minori"),
    ("cpc", r"LIBRO TERZO", "esecuzione"),
    ("cpc", r"procedimento d'ingiunzione", "monitorio"),
    ("cpc", r"convalida di sfratto", "locazioni"),
    ("cpc", r"procedimenti cautelari|Del sequestro|denuncia di nuova opera|istruzione preventiva|provvedimenti d'urgenza",
     "cautelare e urgenza"),
    ("cpc", r"procedimenti possessori", "possessorio"),
    ("cpc", r"APERTURA DELLE SUCCESSIONI", "successioni"),
    ("cpc", r"SCIOGLIMENTO DI COMUNIONI|LIBERAZIONE DEGLI IMMOBILI", "diritti reali e condominio"),
    ("cpc", r"ARBITRATO", "arbitrato"),
    ("cpc", r"PROCEDIMENTI COLLETTIVI", "consumatori"),
    ("cpc", r"COPIA E DELLA COLLAZIONE", None),
    ("cpc", r"LIBRO (PRIMO|SECONDO|QUARTO)", "civile ordinario"),
    # ---------------------------------------------------------------- codice penale
    ("cp", r".", "penale"),
    # ---------------------------------------------------------------- codice di procedura penale
    ("cpp", r"CASELLARIO|SPESE|ROGATORIE|SENTENZE PENALI STRANIERE|TRASFERIMENTO DEI PROCEDIMENTI|MUTUO RICONOSCIMENTO|"
            r"RAPPORTI GIURISDIZIONALI CON AUTORITÀ STRANIERE.*DISPOSIZIONI GENERALI|PUBBLICO MINISTERO|POLIZIA GIUDIZIARIA$",
     None),
    ("cpp", r".", "procedura penale"),
    # ---------------------------------------------------------------- codice del processo amministrativo
    ("cpa", r"NORME FINALI|Organi della giurisdizione|Ausiliari del giudice|contenzioso elettorale|operazioni elettorali|"
            r"procedimenti elettorali", None),
    ("cpa", r".", "amministrativo"),
    # ---------------------------------------------------------------- codice del consumo
    ("dlgs206", r"Pratiche commerciali|Applicazione$|DEI CONTRATTI DEL CONSUMATORE IN GENERALE|Dei diritti dei consumatori|"
                r"Informazioni precontrattuali|Altri diritti del consumatore|Commercio elettronico|multiproprietà|"
                r"SICUREZZA DEI PRODOTTI|PRODOTTI DIFETTOSI|RIPARAZIONE DEI BENI|vendita di beni|contenuto digitale|"
                r"RISOLUZIONE EXTRAGIUDIZIALE|COMMERCIALIZZAZIONE A DISTANZA DI SERVIZI FINANZIARI|Indicazione dei prezzi",
     "consumatori"),
    # ---------------------------------------------------------------- codice della crisi
    ("ccii", r"DISPOSIZIONI PENALI", "penale"),
    ("ccii", r"ATTUAZIONE DEL CODICE|MODIFICHE AL CODICE CIVILE|DISPOSIZIONI FINALI E TRANSITORIE|Giurisdizione "
             r"internazionale|Pubblicazione delle informazioni|autorità amministrative di vigilanza", None),
    ("ccii", r"GARANZIE IN FAVORE DEGLI ACQUIRENTI", "contratti"),
    ("ccii", r".", "crisi d'impresa e sovraindebitamento"),
    # ---------------------------------------------------------------- TUB e TUF
    ("tub", r"Credito fondiario|DECRETO INGIUNTIVO|OPERAZIONI E SERVIZI BANCARI|CREDITO IMMOBILIARE AI CONSUMATORI|"
            r"CREDITO AI CONSUMATORI|SERVIZI DI PAGAMENTO|Trasparenza e comparabilità|Trasferimento dei servizi|"
            r"Conto di base|REGOLE GENERALI E CONTROLLI", "bancario e finanziario"),
    ("tub", r"ABUSIVISMO BANCARIO", "penale"),
    ("tuf", r"SVOLGIMENTO DEI SERVIZI E DELLE ATTIVITÀ|OFFERTA FUORI SEDE|TUTELA DEGLI INVESTITORI", "bancario e finanziario"),
    ("tuf", r"Diritti dei soci", "società e impresa"),
    ("tuf", r"ABUSI DI MERCATO.*SANZIONI PENALI|SANZIONI PENALI.*INTERMEDIARI E MERCATI", "penale"),
    # ---------------------------------------------------------------- codice privacy
    ("privacy", r"\(PRINCIPI\)|DIRITTI DELL'INTERESSATO\)|CONTROLLO A DISTANZA|SERVIZI DI COMUNICAZIONE ELETTRONICA|"
                r"GIORNALISMO.*PROFILI GENERALI|TUTELA DINANZI AL GARANTE|TUTELA GIURISDIZIONALE|ALTERNATIVITÀ|"
                r"ILLECITI PENALI|TRATTAMENTO DI DATI RIGUARDANTI I PRESTATORI", "privacy"),
    # ---------------------------------------------------------------- codice della strada
    ("dlgs285", r"GUIDA DEI VEICOLI|NORME DI COMPORTAMENTO", "circolazione stradale"),
    ("dlgs285", r"illeciti amministrativi importanti|sanzioni amministrative accessorie a sanzioni amministrative",
     "violazioni amministrative"),
    ("dlgs285", r"DEGLI ILLECITI PENALI", "penale"),
    # ---------------------------------------------------------------- testi unici e leggi di settore
    ("dlgs286", r"INGRESSO E IL SOGGIORNO|RESPINGIMENTO ED ESPULSIONE|CARATTERE UMANITARIO|DISCIPLINA DEL LAVORO|"
                r"UNITÀ FAMILIARE|DISCRIMINAZIONI", "immigrazione"),
    ("dlgs165", r"mobilità e accessi|CONTRATTAZIONE COLLETTIVA|RAPPORTO D[Il] LAVORO|GIURISDIZIONE", "pubblico impiego"),
    ("dlgs546", r"DISPOSIZIONI FINALI E TRANSITORIE", None),
    ("dlgs546", r".", "tributario"),
    # Il testo unico della giustizia tributaria si applica dal 1° gennaio 2027 (art. 131 d.lgs. 175/2024, testo vigente):
    # oggi il processo tributario è quello del d.lgs. 546/1992. Le sue norme entrano nelle schede del 546 come disciplina
    # futura (lex/conoscenza/testo_norme.py), non come istituti a sé.
    ("tu175", r".", None),
    ("dlgs28", r"PROCEDIMENTO DI MEDIAZIONE|patrocinio a spese dello Stato", "stragiudiziale"),
    ("l392", r"DEL CONTRATTO DI LOCAZIONE|DISPOSIZIONI FINALI", "locazioni"),
    ("l431", r"USO ABITATIVO|ACCORDI DEFINITI IN SEDE LOCALE|RILASCIO DEGLI IMMOBILI|DISPOSIZIONI FINALI", "locazioni"),
]

# Partizioni con disciplina di uso raro nello studio o solo organizzativa: non diventano istituti (nome già ricavato).
ESCLUDI_NOMI: dict[str, str] = {
    "cpa": r"^(Correzione di errore|Disposizioni di rinvio|Deliberazione|Discussione|Udienze|Riunione dei ricorsi|"
           r"Astensione e ricusazione|Mezzi di prova|Incidente di falso|Principi e organi)",
    "cpc": r"^(Arbitrato secondo regolamenti|Lodi stranieri|Rapporti tra collegio|Udienze|Atti in generale|Provvedimenti$|"
           r"Doveri delle parti|Efficacia delle sentenze straniere|Procedimenti relativi all'apertura|Apposizione dei sigilli|"
           r"Rimozione dei sigilli|Curatore dell'eredità|Beneficio d'inventario|Inventario|Liberazione degli immobili|"
           r"Distribuzione della somma ricavata \(espropriazione (mobiliare|forzata)|Procedimenti in camera di consiglio$|"
           r"Espropriazione contro il terzo|Amministrazione giudiziaria|Intervento dei creditori \(espropriazione mobiliare|"
           r"Espropriazione: disposizioni generali|Poteri del giudice istruttore|Rendimento dei conti)",
    "cc": r"^(Servizio bancario delle cassette|Sconto bancario|Anticipazione bancaria|Riassicurazione|Assicurazione: "
          r"disposizioni finali|Rapporti tra più fideiussori|Riporto|Vendita a termine di titoli|Deposito nei magazzini|"
          r"Rendita perpetua|Mandato di credito|Anticresi|Sequestro convenzionale|Spedizione|Contratti del consumatore|"
          r"Vendita su documenti|Appoggio e dell'infissione|Elettrodotto coattivo|Somministrazione coattiva|Servitù di presa|"
          r"Servitù degli scoli|Beni in generale|Modi di acquisto della proprietà|Servitù coattive|Stillicidio|"
          r"Trascrizione relativamente ad altri beni|Beni appartenenti allo Stato|Cessazione del tutore|Comunione convenzionale|"
          r"Matrimonio dei cittadini|Matrimonio celebrato davanti a ministri|Forme dell'adozione|Giudice tutelare|"
          r"Tutela dei minori|Rendimento del conto finale|Prove della celebrazione|Formalità preliminari|Opposizioni al "
          r"matrimonio|Rinunzia e dell'astensione del creditore|Effetti dell'ipoteca rispetto al terzo datore|Ordine delle "
          r"ipoteche|Modo di liberare i beni|Ragioni eventuali|Taglie o tacche|Atti di ricognizione|Copie degli atti|"
          r"Scritture contabili delle imprese soggette|Società di interesse nazionale|Società con partecipazione dello Stato|"
          r"Trasferimento della sede|Mutue assicuratrici|Consorzi|Controlli dell'autorità governativa|Società costituite "
          r"all'estero|Sistema con comitato|Sistema con consiglio di sorveglianza|Costituzione per pubblica sottoscrizione|"
          r"Promotori e dei soci fondatori|Patrimoni destinati|Società per azioni$|Libri sociali|Successione dello Stato|"
          r"Successioni legittime$|Capacità di disporre per testamento|Sostituzione fedecommissaria|Confusione|"
          r"Titoli nominativi|Titoli al portatore|Disciplina della concorrenza|Impresa agricola|Collaboratori dell'impresa|"
          r"Enfiteusi|Trascrizione relativamente alle navi|Pubblicità dei registri immobiliari|Riscatto convenzionale|"
          r"Vendita di eredità|Deposito in albergo|Trasporto di persone|Ipoteca legale|Effetti dell'ipoteca rispetto al terzo "
          r"acquirente|Diritto di brevetto per modelli|Società: disposizioni generali|Obbligo di registrazione|Assenza$|"
          r"Dichiarazione di morte presunta|Affitto a coltivatore diretto|Giuoco|Illeciti commessi mediante omissione|"
          r"Costituzione$|Controlli$|Organi sociali|Quote e delle azioni|Modificazioni dell'atto costitutivo \(società coop|"
          r"Obbligazioni$|Diritto di brevetto|Commissione|Contratto estimatorio|Vendita con riserva di gradimento|"
          r"Trasporto: disposizioni generali|Associazione in partecipazione|Capacità di succedere|Disposizioni condizionali|"
          r"Sostituzione ordinaria|Testamenti speciali|Atti dello stato civile|Emancipazione|Adozione di persone maggiori|"
          r"Celebrazione del matrimonio|Frutti|Occupazione e dell'invenzione|Proprietà fondiaria|Acquedotto|Acque$|"
          r"Privilegi sopra determinati mobili|Pegno di crediti|Riduzione delle ipoteche|Rinnovazione|Cancellazione "
          r"dell'iscrizione|Obbligazioni divisibili)",
    "cp": r"^(Delitti contro gli Stati esteri|Delitti contro i diritti politici|Delitti contro la personalità internazionale|"
          r"Delitti contro la politica estera|Contravvenzioni concernenti (la vigilanza|l'attività sociale|la polizia sanitaria|"
          r"la custodia|la tutela preventiva|la prevenzione di delitti contro la fede|la prevenzione di infortuni)|"
          r"Disposizioni generali e comuni ai capi precedenti|Delitti contro le confessioni|Delitti contro il patrimonio "
          r"agroalimentare|Delitti contro l'economia pubblica, l'industria|Spendita e introduzione|Introduzione nello Stato|"
          r"Fraudolento danneggiamento|Delitti contro la personalità interna|Delitti contro il patrimonio culturale|"
          r"Delitti contro la pietà|Falsità in monete|Falsità in sigilli|Delitti contro la maternità|Delitti contro lo stato "
          r"di famiglia|Delitti contro la morale famigliare|Contravvenzioni concernenti (l'inosservanza|l'incolumità|la "
          r"prevenzione dell'alcoolismo|la prevenzione di delitti contro il patrimonio|la polizia dei costumi)|Misure di "
          r"sicurezza personali: disposizioni speciali|Esecuzione della pena|Estinzione del reato e della pena: disposizioni|"
          r"Pene principali|Delitti contro la moralità pubblica e il buon costume: disposizioni)",
    "cpp": r"^(Partecipazione a distanza|Traduzione degli atti|Documentazione degli atti|Capacità e composizione|"
           r"Provvedimenti sulla composizione|Conflitti di giurisdizione|Confronti|Esperimenti giudiziali|Ricognizioni|"
           r"Procedimento \(estradizione|Estradizione|Discussione finale|Deliberazione|Applicazione provvisoria|"
           r"Procedimento davanti al tribunale in composizione monocratica: disposizione generale|Indagini preliminari e "
           r"udienza preliminare: disposizioni generali|Atti successivi alla deliberazione|Riunione e separazione|"
           r"Ispezioni|Esame delle parti|Prove: disposizioni generali|Rimessione del processo|Atti e provvedimenti del giudice|"
           r"Misure cautelari$|Procedimenti speciali|Dibattimento: disposizioni generali|Atti preliminari al dibattimento|"
           r"Revoca della sentenza di non luogo|Giurisdizione)",
    "ccii": r"^(Giurisdizione|Disposizioni relative ai gruppi|Regolazione della crisi o insolvenza del gruppo|Procedura "
            r"unitaria|Strumenti di regolazione della crisi e dell'insolvenza e procedure di insolvenza di imprese|Natura e "
            r"norme applicabili|Procedimento \(liquidazione coatta|Liquidazione giudiziale e misure cautelari penali|Obblighi "
            r"dei soggetti|Reati commessi nelle procedure di composizione|Concordato nella liquidazione giudiziale|"
            r"Liquidazione giudiziale e concordato nella liquidazione|Custodia e amministrazione|Esercizio dell'impresa e "
            r"liquidazione|Vendita dei beni|Cessazione dell'attività|Provvedimenti immediati|Organi e amministrazione|"
            r"Disposizioni di procedura)",
    "tub": r"^(Regole generali e controlli|Trasferimento dei servizi|Trasparenza e comparabilità|Conto di base|Abusivismo)",
    "tuf": r"^(Intermediari e mercati|Sanzioni penali)",
    "dlgs285": r"^(Disposizioni generali in tema di reati)",
    "dlgs206": r"^(Applicazione|Indicazione dei prezzi|Commercio elettronico|Informazioni precontrattuali per i consumatori "
               r"nei contratti diversi)",
    "privacy": r"^(Tutela amministrativa e giurisdizionale|Trattamento di dati riguardanti)",
}

# Doppioni segnalati dalla revisione giuridica (25/11/2026): la partizione si fonde nell'istituto vero, che ne riceve le
# norme, e non diventa una scheda a sé.
FONDI = {"privacy_tutela_dinanzi_al_garante": "reclamo_garante",
         "cpc_procedimento_per_convalida_di_sfratto": "sfratto_morosita",
         "dlgs206_vendita_di_beni": "garanzia_conformita",
         "cpc_procedimenti_possessori": "manutenzione",
         "cc_azioni_a_difesa_del_possesso": "reintegrazione"}


def nome_leggibile(nome: str, atto: str, articoli: list[str]) -> str:
    """Il nome si corregge solo nella forma: via le preposizioni rimaste dalla rubrica dopo «e» o la virgola («Luci e delle
    vedute» → «Luci e vedute»); i nomi di una o due parole si qualificano con l'atto e gli articoli («Giurisdizione» →
    «Giurisdizione (d.lgs. 165/2001, artt. 63-66)»)."""
    n = re.sub(r"(\s+e|,)\s+(?:dell['’]|della|dello|delle|degli|dei|del)\s*", r"\1 ", nome)
    n = re.sub(r"\s{2,}", " ", n).strip()
    if len(re.findall(r"\w+", re.split(r"[(:]", n)[0])) <= 1 and "(" not in n:
        da, a = (re.sub(r"^(\d+)([a-z]+)", r"\1-\2", x) for x in (articoli[0], articoli[-1]))
        n = f"{n} ({ESTREMI[atto][1]}, {'art. ' + da if da == a else 'artt. ' + da + '-' + a})"
    return n[:1].upper() + n[1:]


# Rubriche dell'albero con un refuso evidente (lettera «l» al posto di «I»): si legge la parola giusta.
REFUSI = {"RAPPORTO Dl LAVORO": "RAPPORTO DI LAVORO"}

# Rubriche generiche: il nome prende anche la rubrica della partizione che le contiene.
GENERICHE = re.compile(r"^(disposizioni? (generali|generale|preliminari|comuni|di carattere generale|finali|speciali|"
                       r"varie)|principi generali|profili generali|norme comuni|disposizioni comuni.*|disposizione generale)$",
                       re.I)
_PREPOSIZIONE = re.compile(r"^(?:(?:della|dello|delle|degli|del|dei|di|sulla|sulle|sui|sul)\s+|dell['’]\s*)", re.I)
# Nel codice penale una rubrica che completa il reato precedente (non è un reato a sé).
_COMPLEMENTO = re.compile(r"^(circostanz|casi? |pena |pene |aggravant|attenuant|causa di non punibilit|disposizioni? |"
                          r"querela|procedibilit|confisca|pene accessorie|definizion|nozione|estinzione)", re.I)
SOGLIA_REATO = 250    # decisioni della Cassazione che citano l'articolo: sopra la soglia il reato è un istituto a sé
CAPO_GRANDE = 8      # capi del codice penale con più articoli vigenti di questa soglia si dividono per reato
MASSIMO_NORME = 30


def nome_da_rubrica(rubrica: str) -> str:
    from lex.conoscenza.struttura import accenti

    rubrica = accenti(REFUSI.get(rubrica.strip(), rubrica))
    r = rubrica_leggibile(rubrica.replace("((", "").replace("))", "")).strip(" .()")
    r = re.sub(r"\s*(?:CAPO|SEZIONE|TITOLO) ABROGAT.*$", "", r, flags=re.I).strip(" .")
    r = _PREPOSIZIONE.sub("", r, count=1)
    return r[:1].upper() + r[1:]


def _testo(conn, doc: int, numero: str) -> tuple[int, str, str] | None:
    r = conn.execute("SELECT id, article_text, coalesce(article_title,'') FROM normative_articles WHERE document_id=? "
                     "AND article_number=? ORDER BY length(article_text) DESC LIMIT 1", (doc, numero)).fetchone()
    return (r[0], " ".join((r[1] or "").split()), r[2]) if r else None


_ABROGATO = re.compile(r"^Art\.\s*[\w.-]+\.?\s*\(?\(?\s*(?:ARTICOLO|PROVVEDIMENTO) ABROGAT|\(\(\s*ARTICOLO ABROGAT|"
                       r"^Art\.\s*[\w.-]+\.?\s*\(\(\s*ABROGATO\s*\)\)", re.I)


def rubrica_articolo(testo: str, titolo: str) -> str:
    from lex.conoscenza.struttura import accenti

    if titolo:
        return accenti(" ".join(titolo.replace("((", "").replace("))", "").split()).strip(" ().")).strip(" ().")
    grezzo = " ".join(testo.split())
    # Rubrica modificata, segnata solo con «((…))»: «Art. 143. ((Diritti e doveri reciproci dei coniugi.)) ((Con…».
    m0 = re.search(r"Art\.\s*[\w.-]+\s*\.?\s*\(\(\s*\(?\s*([^()]{3,200}?)\s*\)?\s*\.?\s*\)\)", grezzo)
    if m0 and m0.start() < 40:
        return accenti(m0.group(1).strip(" ."))
    t = re.sub(r"\(\s*\(", "(", " ".join(testo.replace("((", " ").replace("))", " ").split()))
    m = re.search(r"Art\.\s*[\w.-]+\s*\.?\s*\(([^()]{3,200})\)", t)
    if m and m.start() < 40:
        return accenti(m.group(1).strip(" ."))
    m2 = re.search(r"Art\.\s*([\w.-]+?)\s*\.?\s", t)
    # Indice delle rubriche di Normattiva (non per il codice civile, dove mescola le preleggi con gli articoli).
    if m2 and _CODICE_CORRENTE and _CODICE_CORRENTE[0] != "cc":
        r = _rubriche_codici().get(_CODICE_CORRENTE[0], {}).get(m2.group(1).replace("-", ""), "")
        if r:
            return accenti(r)
    # Rubrica scritta senza parentesi prima del testo («Art. 416-bis. Associazioni di tipo mafioso anche straniere
    # Chiunque fa parte…»): le parole fra il numero e l'inizio della prima frase della norma.
    m3 = re.match(r"Art\.\s*[\w.-]+\.?\s+(.{3,160}?)\s+(?=Chiunque|1\.\s|Il |La |Le |I |Gli |Lo |L'|Se |Quando |"
                  r"Nei |Nel |Salvo|Fuori|E' |È |Qualora|Ai fini|Per |\(\s*articol)", t)
    return accenti(m3.group(1).strip(" .")) if m3 else ""


_CODICE_CORRENTE: list[str] = []


def _rubriche_codici() -> dict:
    f = RADICE / "lex" / "harness" / "dati" / "rubriche_codici.json"
    return json.loads(f.read_text(encoding="utf-8")).get("rubriche", {}) if f.is_file() else {}


def _radici(testo: str) -> set[str]:
    from lex.harness.norme import normalizza

    return {w[:6] for w in re.findall(r"[a-z]+", normalizza(testo)) if len(w) >= 5}


def _affini(a: str, b: str) -> bool:
    """Due nomi parlano dello stesso istituto se hanno almeno una parola significativa in comune."""
    vuote = {"disposi", "generali", "genera", "contra", "codice", "proced", "dispos"}
    return bool((_radici(a) - vuote) & (_radici(b) - vuote))


def citazione(atto: str, numero: str) -> str:
    n = re.sub(r"^(\d+)([a-z]+)", r"\1-\2", numero)   # 473bis.12 → 473-bis.12
    return f"art. {n} {ESTREMI[atto][1]}"


def estremi(atto: str, numero: str) -> str:
    n = re.sub(r"^(\d+)([a-z]+)", r"\1-\2", numero)
    return f"art. {n} {ESTREMI[atto][0]}"


def materia_di(atto: str, percorso: str) -> str | None | bool:
    for a, rx, materia in S:
        if a == atto and re.search(rx, percorso):
            return materia
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--citazioni", type=Path)
    ap.add_argument("--prova", action="store_true", help="stampa senza scrivere")
    a = ap.parse_args()
    from lex.harness.norme import NORME

    per_estremi = {n.estremi: k for k, n in NORME.items()}
    conteggi = json.loads(a.citazioni.read_text()) if a.citazioni and a.citazioni.is_file() else {}
    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    struttura = carica_struttura()["atti"]
    registro: dict[str, dict] = {}
    candidati: list[dict] = []
    esclusi = 0

    def chiave_di(atto: str, numero: str) -> str:
        e = estremi(atto, numero)
        return per_estremi.get(e) or f"{atto}:{numero.replace('.', '')}"

    def registra(atto: str, doc: int, numero: str, urn_atto: str = "") -> str | None:
        r = _testo(conn, doc, numero)
        if r is None or _ABROGATO.search(r[1][:250]):
            return None
        k = chiave_di(atto, numero)
        if k not in registro:
            vig = conn.execute("SELECT coalesce(vigenza,'') FROM normative_documents WHERE id=?", (doc,)).fetchone()[0]
            agg = date.fromisoformat(vig[11:]).strftime("%d/%m/%Y") if vig.startswith("VIGENTE_AL:") else ""
            urn = urn_atto or struttura[atto]["urn"].replace("urn:nir:stato:", "")
            registro[k] = {"estremi": estremi(atto, numero), "citazione": citazione(atto, numero),
                           "rubrica": rubrica_articolo(r[1], r[2]), "testo": r[1],
                           "url": f"https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:{urn}~art{numero.replace('.', '')}",
                           "aggiornamento": agg, "vigente": True, "document_id": str(doc), "article_id": str(r[0]),
                           "origine": "biblioteca di consultazione (testo vigente Normattiva)",
                           "sha256": hashlib.sha256(r[1].encode()).hexdigest()}
        return k

    for atto, dati in struttura.items():
        _CODICE_CORRENTE[:] = [atto]
        doc = dati.get("documento_biblioteca")
        for i, p in enumerate(dati.get("partizioni", [])):
            percorso = " > ".join(f"{c['numero']} {c['rubrica']}".strip() for c in p["percorso"])
            materia = materia_di(atto, percorso)
            if atto == "tu175":
                # Testo unico tributario: nel registro per le voci sulla disciplina futura, non come istituti.
                for n in p["articoli"]:
                    registra(atto, doc, n)
            if not materia:
                esclusi += 1
                continue
            norme = [k for k in (registra(atto, doc, n) for n in p["articoli"]) if k]
            if not norme or not p["percorso"]:
                esclusi += 1
                continue
            ultimo = p["percorso"][-1]
            nome = nome_da_rubrica(ultimo["rubrica"]) if ultimo["rubrica"] else ""
            genitore = next((nome_da_rubrica(c["rubrica"]) for c in reversed(p["percorso"][:-1]) if c["rubrica"]), "")
            if not nome or GENERICHE.match(nome):
                if nome and genitore:
                    nome = f"{genitore}: {nome.lower()}"
                elif nome:
                    nome = f"{nome} ({ESTREMI[atto][1]})"   # partizione di primo livello: si dice di quale atto
                else:
                    nome = genitore
            if re.search(ESCLUDI_NOMI.get(atto, r"(?!)"), nome):
                esclusi += 1
                continue
            fonte = {"atto": atto, "partizione": i, "percorso": percorso, "url": dati["url"],
                     "vigente_al": dati["vigente_al"], "sha256_albero": dati["sha256_pagina"][:16]}
            candidati.append({"atto": atto, "materia": materia, "nome": nome, "genitore": genitore, "norme": norme,
                              "fonte": fonte, "articoli": p["articoli"]})
            # Codice penale: i reati più applicati dei capi grandi diventano istituti a sé.
            if atto in ("cp", "dlgs285") and len(norme) > CAPO_GRANDE and conteggi:
                vigenti = [n for n in p["articoli"] if chiave_di(atto, n) in norme]
                gruppo: list[str] = []
                for n in vigenti + [None]:
                    rub = registro[chiave_di(atto, n)]["rubrica"] if n else ""
                    if n and gruppo and _COMPLEMENTO.match(rub):
                        gruppo.append(n)
                        continue
                    if gruppo:
                        testa = gruppo[0]
                        nome_reato = re.sub(r"\s+,", ",", nome_da_rubrica(registro[chiave_di(atto, testa)]["rubrica"]))
                        if not nome_reato or re.search(ESCLUDI_NOMI.get(atto, r"(?!)"), nome_reato):
                            gruppo = [n] if n else []
                            continue
                        k = chiave_di(atto, testa)
                        if conteggi.get(k, 0) >= SOGLIA_REATO and not _COMPLEMENTO.match(registro[k]["rubrica"]):
                            candidati.append({"atto": atto, "materia": materia, "nome": nome_reato,
                                              "genitore": nome, "norme": [chiave_di(atto, x) for x in gruppo],
                                              "fonte": {**fonte, "articolo": testa, "citazioni_cassazione": conteggi[k]},
                                              "articoli": gruppo, "reato": True})
                    gruppo = [n] if n else []

    from scripts.conoscenza_struttura_atti import _documento

    for atto, urn, numero in EXTRA:
        doc = _documento(conn, urn)
        if doc is not None:
            _CODICE_CORRENTE[:] = [atto]
            registra(atto, doc, numero, urn)

    # Nomi uguali: si aggiunge la rubrica della partizione che li contiene.
    nomi: dict[str, int] = {}
    for c in candidati:
        nomi[c["nome"].lower()] = nomi.get(c["nome"].lower(), 0) + 1
    for c in candidati:
        if nomi[c["nome"].lower()] > 1 and c["genitore"] and c["genitore"].lower() not in c["nome"].lower():
            c["nome"] = f"{c['nome']} ({c['genitore'][:1].lower()}{c['genitore'][1:]})"

    tassonomia = json.loads(TASSONOMIA.read_text(encoding="utf-8"))
    esistenti = [i for i in tassonomia["istituti"] if i.get("origine") != "struttura"]
    norme_esistenti = {i["id"]: {n["chiave"] for n in i.get("norme", [])} for i in esistenti}
    nuovi, fusi = [], {}
    usati: set[str] = set()
    for c in candidati:
        insieme = set(c["norme"])
        unito = None
        if c.get("reato"):
            testa = c["norme"][0]
            unito = next((i for i in esistenti if testa in norme_esistenti[i["id"]]), None)
        else:
            for i in esistenti:
                e = norme_esistenti[i["id"]]
                comuni = e & insieme
                if e and len(comuni) >= 0.5 * len(e) and len(comuni) >= 0.3 * len(insieme) and _affini(i["nome"], c["nome"]):
                    unito = i
                    break
        if unito is not None:
            fusi.setdefault(unito["id"], []).append(c)
            continue
        ident = f"{c['atto']}_{slug(c['nome']).replace('-', '_')}"[:70].rstrip("_")
        while ident in usati:
            ident += "_bis"
        usati.add(ident)
        if ident in FONDI:
            fusi.setdefault(FONDI[ident], []).append(c)
            continue
        nuovi.append({"id": ident, "materia": c["materia"], "nome": nome_leggibile(c["nome"], c["atto"], c["articoli"]),
                      "regole": [],
                      # Un articolo abrogato secondo le note di Normattiva (artt. 1, 3, 12-26 l. 392/1978 per le locazioni
                      # abitative) non è norma di riferimento.
                      "norme": [{"chiave": k, "citazione": registro[k]["citazione"], "rubrica": registro[k]["rubrica"],
                                 "stato_biblioteca": "vigente"} for k in c["norme"][:MASSIMO_NORME]
                                if not (abrogazione_nelle_note(k) and "abitazione" in c["nome"].lower())],
                      "origine": "struttura", "fonte_struttura": c["fonte"]})
    for i in esistenti:
        for c in fusi.get(i["id"], []):
            presenti = {n["chiave"] for n in i.get("norme", [])}
            for k in c["norme"]:
                if k not in presenti and len(i["norme"]) < MASSIMO_NORME and k not in {
                        a.get("chiave") for a in i.get("norme_abrogate", [])}:
                    i["norme"].append({"chiave": k, "citazione": registro[k]["citazione"], "rubrica": registro[k]["rubrica"],
                                       "stato_biblioteca": "vigente", "da_struttura": True})
                    presenti.add(k)
            i.setdefault("fonti_struttura", [])
            if c["fonte"] not in i["fonti_struttura"]:
                i["fonti_struttura"].append(c["fonte"])
    # Descrizioni (sinonimi e situazioni da cliente), scritte e controllate a parte: si riprendono per ID.
    descr_file = RADICE / "lex" / "conoscenza" / "dati" / "descrizioni_istituti.json"
    descrizioni = json.loads(descr_file.read_text(encoding="utf-8")).get("istituti", {}) if descr_file.is_file() else {}
    for i in esistenti + nuovi:
        d = descrizioni.get(i["id"])
        if d:
            i["sinonimi"], i["situazioni"] = d.get("sinonimi", []), d.get("situazioni", [])
    materie = list(tassonomia["materie"])
    for i in nuovi:
        if i["materia"] not in materie:
            materie.append(i["materia"])
    print(json.dumps({"partizioni_escluse": esclusi, "candidati": len(candidati), "nuovi": len(nuovi),
                      "uniti_a_esistenti": sum(len(v) for v in fusi.values()), "istituti_totali": len(esistenti) + len(nuovi),
                      "norme_registro": len(registro), "reati_a_se": sum(1 for c in candidati if c.get("reato"))},
                     ensure_ascii=False))
    if a.prova:
        for i in nuovi:
            print(i["materia"], "|", i["id"], "|", i["nome"], "|", len(i["norme"]))
        for k, v in fusi.items():
            print("UNITO", k, [c["nome"] for c in v])
        return 0
    tassonomia["istituti"] = esistenti + nuovi
    tassonomia["materie"] = materie
    tassonomia["origine_struttura"] = ("istituti ricavati dall'albero ufficiale di Normattiva (lex/conoscenza/dati/"
                                       "struttura_atti.json) con scripts/conoscenza_istituti_struttura.py: nome dalla rubrica "
                                       "della partizione, norme dalla biblioteca vigente")
    TASSONOMIA.write_text(json.dumps(tassonomia, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with gzip.open(USCITA_NORME, "wt", encoding="utf-8") as f:
        json.dump({"generata_il": date.today().isoformat(), "archivio": a.db.name, "norme": registro}, f,
                  ensure_ascii=False, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
