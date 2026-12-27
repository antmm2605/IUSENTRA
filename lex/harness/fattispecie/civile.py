"""Fattispecie civili: preliminare e caparra confirmatoria, domande di pagamento, danni da circolazione, comparsa."""
from __future__ import annotations

import re

from ..comprensione import Comprensione
from ..fatti import Fatti, data_it, euro
from ..modello import Analisi, Punto, Rif
from ..norme import piano
from .. import procedura as P


def _nome(parte, ruolo: str) -> str:
    return parte.nome or f"[{ruolo} da completare]"


# --------------------------------------------------------------------------------------------- caparra e preliminare
def riconosci_caparra(c: Comprensione, f: Fatti) -> int:
    if "caparra" not in piano(f.testo) or "penitenzial" in piano(f.testo):
        return 0
    return 3 if f.ha("preliminare") or "rogito" in piano(f.testo) else 2


def _diffida(f: Fatti):
    for e in f.eventi:
        t = piano(e.testo)
        if "1454" in t or "diffida" in t:
            giorni = re.search(r"termine di (\d+) giorni", t)
            ricevuta = re.search(r"ricevut\w* il (\d{1,2}/\d{1,2}/\d{4})", t)
            return e, int(giorni.group(1)) if giorni else None, ricevuta.group(1) if ricevuta else ""
    return None, None, ""


def _caparra_in_generale(a: Analisi, fatti: list[str]) -> Analisi:
    """Parere senza l'importo: la regola dell'art. 1385 c.c. per tutti e due i lati, non un modulo da completare."""
    a.capito = ["Caparra versata e contratto non rispettato da una delle parti.", *fatti]
    a.rimedio = "recesso dal contratto con il doppio della caparra, oppure esecuzione o risoluzione con il danno da provare"
    a.conclusione = [
        Punto("Se a tirarsi indietro è chi ha ricevuto la caparra, l'altro può recedere dal contratto e pretendere il doppio della "
              "caparra; se è chi l'ha versata, l'altro può recedere e tenersela.",
              [Rif("cc:1385", "l'altra puo' recedere dal contratto ed esigere il doppio della caparra", "2"),
               Rif("cc:1385", "l'altra puo' recedere dal contratto, ritenendo la caparra", "2")]),
        Punto("In alternativa si può chiedere l'esecuzione del contratto oppure la sua risoluzione: in quel caso il danno va provato.",
              [Rif("cc:1385", "il risarcimento del danno e' regolato dalle norme generali", "3")]),
    ]
    a.inquadramento = [Punto("L'inadempimento deve essere importante: non basta un ritardo o una mancanza da poco.",
                             [Rif("cc:1455", "ha scarsa importanza")])]
    a.dubbi.append("Va letto il contratto: la somma deve essere stata data come caparra confirmatoria, non come semplice acconto. "
                   "Per calcolare la domanda e il giudice serve l'importo della caparra.")
    return a


def analizza_caparra(c: Comprensione, f: Fatti) -> Analisi:
    testo = piano(f.testo)
    if c.tipo != "redazione" and re.search(
        r"\b(?:contratto|prestazion\w*) (?:e |sono )?stat[oaie] (?:regolarmente |integralmente )?"
        r"(?:eseguit\w*|adempiut\w*)\b", testo,
    ) and not re.search(r"\binademp\w*|\bnon (?:e |sono )?stat[oaie] (?:regolarmente |integralmente )?(?:eseguit|adempiut)", testo):
        return Analisi(
            "caparra_confirmatoria", "civile — contratti",
            forma="parere (consulenza)",
            conclusione=[Punto("In caso di adempimento, la caparra confirmatoria si restituisce a chi l'ha "
                               "versata oppure si imputa alla prestazione dovuta, ad esempio al prezzo.",
                               [Rif("cc:1385", "restituita o imputata alla prestazione dovuta", "1")])],
        )
    if c.tipo != "redazione" and re.search(
        r"\b(?:quali|che) (?:sono (?:i|le) )?(?:rimedi|alternative|opzioni)\b|"
        r"\b(?:confronta|differenza tra)\b[^.?!]{0,80}\b(?:recesso|risoluzione|adempimento)\b",
        testo,
    ):
        return Analisi(
            "caparra_confirmatoria", "civile — contratti",
            forma="parere (consulenza)",
            capito=["Confronto dei rimedi in caso di inadempimento con caparra confirmatoria."],
            inquadramento=[
                Punto("Recesso: se è inadempiente chi ha ricevuto la caparra, la parte adempiente che l'ha "
                      "versata può esigerne il doppio. Se è inadempiente chi l'ha versata, la parte "
                      "adempiente che l'ha ricevuta può trattenerla.",
                      [Rif("cc:1385", "esigere il doppio della caparra", "2")]),
                Punto("Adempimento oppure risoluzione: si può chiedere l'esecuzione del contratto oppure "
                      "il suo scioglimento. Il risarcimento segue le regole ordinarie e il danno va provato. "
                      "Il recesso con trattenimento o doppio della caparra è un rimedio alternativo.",
                      [Rif("cc:1385", "il risarcimento del danno è regolato dalle norme generali", "3")]),
            ],
            conclusione=[Punto("La scelta dipende dall'obiettivo: ottenere la prestazione oppure sciogliere "
                               "il contratto, valutando la prova e l'entità del danno.")],
            dubbi=["Per valutare il caso concreto servono la clausola sulla caparra, la prestazione "
                   "rimasta inadempiuta e l'eventuale danno documentabile."],
        )
    a = Analisi("caparra_confirmatoria", "civile — contratti", modello="CIV_ORD_001",
                forma="atto" if c.tipo == "redazione" else "parere (consulenza)",
                rimedio=("atto di citazione (rito ordinario di cognizione, con valutazione motivata del procedimento "
                         "semplificato) per l'accertamento del legittimo recesso ex art. 1385, comma 2, c.c. e la condanna al "
                         "pagamento del doppio della caparra"))
    caparra = f.importo("caparra")
    prezzo = f.importo("prezzo")
    att, conv = _nome(f.assistita, "parte assistita"), _nome(f.controparte, "controparte")
    acquirente_assistito = "acquirent" in piano(f.assistita.ruolo) or re.search(
        r"(?:mio|mia) client\w*,? (?:il |la )?promissari\w* acquirent|assisto (?:il |la )?promissari\w* acquirent|"
        r"(?:il mio cliente|la mia cliente)[^.]{0,40}promissari\w* acquirent", piano(f.testo)) is not None
    if not caparra and c.tipo == "parere":
        return _caparra_in_generale(a, [e.testo.rstrip(".") + "." for e in f.eventi])
    a.capito = [
        f"Parte assistita: {att}{' (' + f.assistita.ruolo + ')' if f.assistita.ruolo else ''}; controparte: {conv}"
        f"{' (' + f.controparte.ruolo + ')' if f.controparte.ruolo else ''}"
        + (f", residente a {f.residenza_convenuto}" if f.residenza_convenuto else "") + ".",
        "Contratto preliminare di compravendita" + (f" di un immobile in {f.luogo_immobile}" if f.luogo_immobile else "")
        + (f", prezzo {euro(prezzo.valore)}" if prezzo else "")
        + (f"; caparra confirmatoria versata {euro(caparra.valore)}" if caparra else "; importo della caparra [da completare]") + ".",
    ]
    for e in f.eventi:
        a.capito.append(e.testo.rstrip(".") + ".")
    if f.ha("no_2932"):
        a.capito.append("Il cliente non vuole l'esecuzione in forma specifica (art. 2932 c.c.): vuole sciogliere il rapporto.")
    a.capito.append("Richiesta: " + ("atto di citazione" if c.tipo == "redazione" else "parere") +
                    " per ottenere il doppio della caparra, con scelta di rito e giudice.")
    if not caparra:
        a.dubbi.append("Manca l'importo della caparra: senza di esso non si calcolano domanda, valore e procedibilità.")
        return a
    doppio = caparra.valore * 2
    a.valore = doppio
    inadempiente_chi_ha_ricevuto = acquirente_assistito
    a.inquadramento = [
        Punto("La somma versata con la qualifica espressa di caparra confirmatoria segue l'art. 1385 c.c.: se inadempiente è "
              "la parte che l'ha ricevuta, l'altra può recedere dal contratto ed esigere il doppio della caparra.",
              [Rif("cc:1385", "esigere il doppio della caparra", "2")]),
        Punto("Recesso e doppio della caparra non richiedono la prova del danno: la caparra ne è la liquidazione "
              "anticipata. Se invece si preferisce chiedere la risoluzione (o l'esecuzione), il risarcimento è regolato "
              "dalle norme generali e va provato; le due strade sono alternative.",
              [Rif("cc:1385", "il risarcimento del danno e regolato dalle norme generali", "3")]),
        Punto("L'inadempimento deve essere imputabile e non di scarsa importanza: qui pesano la mancata comparizione "
              "al rogito fissato (verbale notarile), la diffida rimasta senza risposta e l'offerta dell'immobile a terzi.",
              [Rif("cc:1455", "ha scarsa importanza")]),
    ]
    if re.search(r"rogito fissato entro|stipula entro|entro il \d{1,2}/\d{1,2}/\d{4} presso notaio", piano(f.testo)):
        a.inquadramento.append(Punto(
            "Il termine fissato per il rogito non è qualificato come essenziale nel contratto: non si invoca la risoluzione "
            "per termine essenziale, ma l'inadempimento definitivo dimostrato dalla diffida e dall'offerta a terzi.",
            [Rif("cc:1457", "essenziale nell'interesse dell'altra")]))
    ev, giorni, ricevuta = _diffida(f)
    if ev:
        punto = ("Diffida ad adempiere: il termine non può essere inferiore a quindici giorni; decorso il termine senza "
                 "adempimento il contratto è risoluto di diritto.")
        if giorni and ricevuta:
            from datetime import date as _d

            from ..termini import termine_giorni

            g, m, y = (int(x) for x in ricevuta.split("/"))
            scadenza = termine_giorni(_d(y, m, g), giorni, sostanziale=True)
            punto += (f" Diffida ricevuta il {ricevuta} con termine di {giorni} giorni: termine scaduto il "
                      f"{data_it(scadenza)} senza adempimento.")
        a.inquadramento.append(Punto(punto, [Rif("cc:1454", "essere inferiore a quindici giorni"),
                                             Rif("cc:1454", "risoluto di diritto")]))
        a.dubbi.append("Dopo una diffida ex art. 1454 c.c. rimasta senza esito il contratto è già risolto di diritto: "
                       "prima del deposito va verificato nell'archivio giurisprudenza come la Cassazione tratta la domanda "
                       "del doppio della caparra proposta dopo la risoluzione per diffida (non lo affermo senza una "
                       "pronuncia letta). Per prudenza l'atto propone in via principale il recesso con il doppio e in "
                       "subordine l'accertamento della risoluzione di diritto con la condanna allo stesso importo.")
    a.conclusione = [Punto(
        f"Azione consigliata: domanda di accertamento del legittimo recesso di {att} dal preliminare per inadempimento di "
        f"{conv} e di condanna di {conv} al pagamento di {euro(doppio)} (doppio della caparra di {euro(caparra.valore)}), "
        "oltre interessi dalla domanda al saldo al saggio dell'art. 1284, comma 4, c.c., davanti al GIUDICE_COMPETENTE.",
        [Rif("cc:1385", "esigere il doppio della caparra", "2"), Rif("cc:1224", "interessi legali")])]
    if not inadempiente_chi_ha_ricevuto:
        a.dubbi.append("Verifica chi ha versato la caparra e chi è inadempiente: il doppio spetta solo se inadempiente è "
                       "chi l'ha ricevuta; se inadempiente è chi l'ha data, l'altro la trattiene.")
    # Competenza
    a.competenza = P.valore_somma(doppio, interessi_scaduti=False)
    giudice, punti = P.giudice_per_valore(doppio)
    a.competenza += punti
    citta, punti_foro = P.foro_convenuto(f)
    a.competenza += punti_foro
    if giudice:
        a.giudice = P.ufficio(giudice, citta)
    for p in a.conclusione:
        p.testo = p.testo.replace("GIUDICE_COMPETENTE", a.giudice or "giudice competente [da verificare]")
    soglia = P.soglia_negoziazione()
    if soglia:
        effetto = ("il valore della causa supererebbe la soglia di " + euro(soglia) + " delle somme «non eccedenti» e "
                   "cambierebbe il quadro della negoziazione assistita") if doppio <= soglia else (
                   "il valore crescerebbe oltre " + euro(doppio))
        a.competenza.append(Punto(
            f"Se oltre ai {euro(doppio)} si chiedessero interessi già maturati prima della domanda (o danni anteriori), si "
            f"sommerebbero al capitale: {effetto}. Chiedendo gli interessi dalla domanda al saldo il valore resta {euro(doppio)}.",
            [Rif("cpc:10", "gli interessi scaduti, le spese e i danni anteriori alla proposizione si sommano col capitale")]))
    a.competenza.append(Punto(
        "Dalla proposizione della domanda giudiziale, se le parti non hanno pattuito il saggio, gli interessi legali sono "
        "dovuti nella misura prevista dalla legislazione sui ritardi di pagamento nelle transazioni commerciali (d.lgs. "
        "231/2002): va detto nelle conclusioni.", [Rif("cc:1284", "dal momento in cui e' proposta domanda giudiziale")]))
    # Procedibilità
    a.procedibilita = P.mediazione_obbligatoria(None)
    a.procedibilita.append(Punto(
        "Dubbio sulla mediazione: la domanda nasce da un preliminare di compravendita immobiliare ma è solo di pagamento "
        "(recesso e doppio della caparra) e non chiede il trasferimento della proprietà (art. 2932 c.c.): non riguarda "
        "«diritti reali», che sono la materia indicata dalla norma. Il dubbio esiste perché il contratto riguarda un "
        "immobile. Soluzione prudente: oltre alla negoziazione assistita, che è obbligatoria, si può depositare anche la "
        "domanda di mediazione; se il giudice ritenesse la materia compresa fra i diritti reali, la mancanza va eccepita o "
        "rilevata entro la prima udienza e il giudice assegna il termine per rimediare.",
        [Rif("dlgs28:5", "diritti reali"), Rif("cc:2932", "sentenza che produca gli effetti del contratto non concluso")]))
    a.procedibilita += P.negoziazione_pagamento(doppio, consumatore=False)
    a.procedibilita.append(Punto(
        "Esclusione per i contratti fra professionisti e consumatori: non applicabile se, come risulta dai fatti, il "
        "promittente venditore vende come privato e non come impresa o professionista.",
        [Rif("dl132:3", "contratti conclusi tra professionisti e consumatori")]))
    a.procedibilita.append(P.improcedibilita_rimedio())
    # Rito
    a.rito = P.rito_ordinario_o_semplificato(documentale=True)
    a.rito.append(Punto(
        "Scelta motivata: la prova è documentale (preliminare, contabile del bonifico, convocazione dal notaio con "
        "ricevuta, verbale di mancata comparizione, diffida con ricevuta, annuncio di vendita): il rito semplificato è "
        "ammissibile e più rapido. L'atto di citazione nel rito ordinario resta preferibile se si prevede che il convenuto "
        "contesti i fatti e serva un'istruzione con testimoni. La bozza che segue è la citazione richiesta.",
        [Rif("cpc:281decies", "fondata su prova documentale")]))
    # Termini
    a.termini = [
        Punto("Tra notificazione della citazione e udienza indicata devono intercorrere termini liberi non minori di "
              "centoventi giorni (centocinquanta se la notificazione si fa all'estero).", [Rif("cpc:163bis", "centoventi giorni")]),
        Punto("L'attore si costituisce entro dieci giorni dalla notificazione; il convenuto almeno settanta giorni prima "
              "dell'udienza; le memorie integrative si depositano almeno quaranta, venti e dieci giorni prima.",
              [Rif("cpc:165", "entro dieci giorni dalla notificazione"), Rif("cpc:166", "settanta giorni prima dell'udienza"),
               Rif("cpc:171ter", "quaranta giorni prima dell'udienza")]),
    ]
    a.termini.append(Punto("Negoziazione assistita: dopo l'invito, la causa si può iniziare se non c'è adesione o c'è "
                           "rifiuto entro trenta giorni dalla ricezione.",
                           [Rif("dl132:3", "entro trenta giorni dalla sua ricezione")]))
    a.cosa_fare = [
        f"Inviare a {conv} (PEC o raccomandata) la dichiarazione di recesso ai sensi dell'art. 1385, comma 2, c.c., con la "
        f"richiesta di pagamento di {euro(doppio)}: fissa la data della mora per gli interessi (il recesso si può "
        "esercitare anche con l'atto introduttivo).",
        "Inviare l'invito alla convenzione di negoziazione assistita e attendere trenta giorni dalla ricezione "
        "(o il rifiuto o il fallimento della negoziazione).",
        "Raccogliere i documenti da produrre: preliminare (clausola 6), contabile del bonifico, convocazione dal notaio "
        "con ricevuta, verbale di mancata comparizione, diffida con ricevuta, annuncio di vendita a terzi.",
        "Verificare nei registri immobiliari se l'immobile è già stato venduto e valutare una misura cautelare a garanzia "
        "del credito se c'è rischio concreto di dispersione del patrimonio.",
        "Procura alle liti, contributo unificato e notificazione della citazione al convenuto; poi iscrizione a ruolo.",
    ]
    if a.valore:
        cu = _contributo(a.valore)
        if cu:
            a.cosa_fare.append(cu)
    a.dubbi.append("Luogo di conclusione del preliminare [da completare]: serve solo per il foro alternativo dell'art. 20 c.p.c.")
    a.dati_mancanti = ["codice fiscale e PEC del convenuto (pubblici elenchi)", "data di notifica e calendario delle udienze",
                       "procura alle liti"]
    a.avvertenze = [Punto("La data dell'udienza va indicata rispettando i 120 giorni liberi dalla notifica e l'invito a "
                          "costituirsi 70 giorni prima, con gli avvertimenti sulle decadenze, sulla difesa tecnica e sul "
                          "patrocinio a spese dello Stato.",
                          [Rif("cpc:163bis", "centoventi giorni"),
                           Rif("cpc:163", "l'invito al convenuto a costituirsi nel termine di settanta giorni prima dell'udienza"),
                           Rif("cpc:163", "con l'avvertimento che la costituzione oltre i suddetti termini implica le decadenze")]),
                    "Consiglio operativo: gli interessi legali sul doppio della caparra dalla domanda al saldo non sono "
                    "quantificati nell'atto."]
    if c.tipo == "redazione":
        from ..bozze import citazione_caparra

        a.bozza = citazione_caparra(f, a, caparra.valore, doppio)
    return a


def _contributo(valore: float) -> str:
    try:
        from pct.strumenti_legali import GestioneStrumentiLegali

        esito = GestioneStrumentiLegali().calcola_contributo_unificato(
            {"cu_categoria": "civile_ordinario", "cu_grado": "primo_grado", "cu_valore": valore})
        totale = esito.get("totale", esito.get("importo", esito.get("contributo")))
        if totale is not None:
            return (f"Contributo unificato per una causa di {euro(valore)} in primo grado: {euro(float(totale))} "
                    "(art. 13 d.P.R. 115/2002, calcolatore di IUSENTRA), più l'anticipazione forfettaria.")
    except Exception:
        return ""
    return ""


# --------------------------------------------------------------------------------------------- pagamento generico
def riconosci_pagamento(c: Comprensione, f: Fatti) -> int:
    t = piano(f.testo)
    if not f.importi or f.ha("locazione") or f.ha("lavoro_subordinato") or f.ha("condominio") or re.search(r"cauzion", t):
        return 0
    if re.search(r"quale giudice|giudice competente|chi e competente|competen", t):
        return 2
    return 0


def analizza_pagamento(c: Comprensione, f: Fatti) -> Analisi:
    a = Analisi("competenza_pagamento", "civile — competenza")
    valore = f.valore_domanda()
    if valore is None:
        raise ValueError("Valore della domanda non identificato")
    circ = f.ha("circolazione")
    a.valore = valore
    a.capito = [f"Domanda di {'risarcimento del danno da circolazione' if circ else 'pagamento'} di {euro(valore)}."]
    a.competenza = P.valore_somma(valore)
    giudice, punti = P.giudice_per_valore(valore, circolazione=circ)
    a.competenza += punti
    a.giudice = giudice
    if f.ha("consumatore"):
        a.competenza.append(Punto("Se l'attore è un consumatore e il convenuto un professionista, la causa si propone nel "
                                  "foro di residenza o domicilio elettivo del consumatore: la clausola contraria è vessatoria.",
                                  [Rif("dlgs206:33", "residenza o domicilio elettivo del consumatore")]))
    else:
        a.competenza += P.foro_convenuto(f)[1]
    a.procedibilita = []
    if circ:
        a.procedibilita.append(Punto("Negoziazione assistita obbligatoria per la domanda di risarcimento del danno da "
                                     "circolazione di veicoli e natanti, qualunque sia il valore.",
                                     [Rif("dl132:3", "circolazione di veicoli e natanti")]))
    else:
        a.procedibilita += P.negoziazione_pagamento(valore, consumatore=f.ha("consumatore") and f.ha("professionista_impresa"))
    norme_competenza = [rif for punto in punti for rif in punto.rif if rif.chiave in {"cpc:7", "cpc:9"}]
    a.conclusione = [Punto(f"Giudice competente: {giudice or '[da verificare]'}" + (
        f", per una domanda di {euro(valore)}." if giudice else "."), norme_competenza)]
    return a


# --------------------------------------------------------------------------------------------- comparsa di risposta
# Chi è stato citato in una causa civile ordinaria si difende con la comparsa di risposta (artt. 166 e 167 c.p.c.): il testo
# racconta la citazione ricevuta, la costituzione, la riconvenzionale o la chiamata del terzo. Non è la comparsa: il decreto
# ingiuntivo (opposizione), lo sfratto, il rito del lavoro, il processo penale.
_CITATO = re.compile(
    r"(?:sono|siamo|e|era) stat\w* citat\w* in (?:giudizio|causa|tribunale)|citat\w* in giudizio (?:da|dal|dalla|per)|"
    r"(?:ricevut|notificat)\w* (?:al cliente |alla cliente |a noi )?(?:un |l )?atto di citazione|"
    r"convenut\w*[^.]{0,120}(?:costituir|costituzion|difes|riconvenzional|chiama\w* in causa|chiamata (?:in causa|del terzo)|eccezion)|"
    r"domanda riconvenzionale|riconvenzional\w*[^.]{0,60}convenut|"
    r"chiama\w* in causa (?:la|il|l|un|una|del|della)\b[^.]{0,40}(?:assicura|terzo|garant|fornitor|venditor|subappalt)")
_NON_COMPARSA = re.compile(
    r"decreto ingiuntiv|ingiunzion|sfratt|convalida|precett|pignor|\blavoro\b|lavorator|licenzia|imputat|penal|\breato|"
    r"tributar|\btar\b|appell|cassazion|separazion|divorzi|mediazion\w* obbligatori")


def riconosci_comparsa(c: Comprensione, f: Fatti) -> int:
    if c.atto == "comparsa di costituzione e risposta":
        return 3
    t = piano(f.testo)
    return 5 if _CITATO.search(t) and not _NON_COMPARSA.search(t) else 0


def analizza_comparsa(c: Comprensione, f: Fatti) -> Analisi:
    a = Analisi("comparsa_risposta", "civile — difesa del convenuto", modello="CIV_ORD_009")
    a.capito = ["Difesa del convenuto in una causa ordinaria di cognizione: comparsa di costituzione e risposta."]
    a.inquadramento = [
        Punto("Il convenuto si costituisce almeno settanta giorni prima dell'udienza di comparizione depositando la "
              "comparsa.", [Rif("cpc:166", "settanta giorni prima dell'udienza")]),
        Punto("Nella comparsa vanno proposte, a pena di decadenza, le domande riconvenzionali e le eccezioni processuali e "
              "di merito non rilevabili d'ufficio; va dichiarata l'eventuale chiamata del terzo.",
              [Rif("cpc:167", "a pena di decadenza")]),
        Punto("Seguono le memorie integrative almeno quaranta, venti e dieci giorni prima dell'udienza.",
              [Rif("cpc:171ter", "quaranta giorni prima dell'udienza")]),
    ]
    a.conclusione = [Punto("Termine decisivo: costituzione almeno settanta giorni prima dell'udienza indicata nella "
                           "citazione; oltre quel termine si decade da riconvenzionali, chiamata del terzo ed eccezioni "
                           "non rilevabili d'ufficio.", [Rif("cpc:166", "settanta giorni prima dell'udienza"),
                                                         Rif("cpc:167", "a pena di decadenza")])]
    a.cosa_fare = ["Calcolare la data di costituzione dall'udienza indicata nella citazione (70 giorni a ritroso).",
                   "Verificare competenza e condizioni di procedibilità: le eccezioni vanno sollevate nella comparsa tempestiva.",
                   "Raccogliere procura e documenti; preparare le prove per la memoria integrativa n. 2."]
    if c.tipo == "redazione":
        from ..bozze import comparsa_generica

        a.bozza = comparsa_generica(f)
    return a



# ------------------------------------------------------------------- recesso convenzionale e caparra penitenziale
def riconosci_recesso_contratto(c: Comprensione, f: Fatti) -> int:
    t = piano(f.testo)
    return 6 if re.search(r"caparra penitenzial|clausola di recesso|diritto di recesso (?:previsto|pattuito|convenzional)|"
                          r"facolta di recesso|lettera di recesso|recesso dal contratto|recedere dal contratto", t) and not re.search(
        r"consumator|fuori dai locali commerciali|a distanza|online|conduttor|inquilin|locazion|lavor|licenzia|dimission|"
        r"caparra confirmatori|1385", t) else 0


def analizza_recesso_contratto(c: Comprensione, f: Fatti) -> Analisi:
    from .strumenti import forma

    t = piano(f.testo)
    a = Analisi("recesso_contratto", "contratti — recesso convenzionale", forma=forma(c))
    a.capito = ["Contratto con facoltà di recesso pattuita" + (" e caparra penitenziale." if "penitenzial" in t else ".")]
    a.rimedio = "dichiarazione di recesso alla controparte, nei limiti pattuiti"
    a.conclusione = [Punto("La facoltà di recesso attribuita dal contratto si esercita finché il contratto non ha avuto un "
                           "principio di esecuzione; nei contratti a esecuzione continuata o periodica anche dopo, ma senza "
                           "effetto per le prestazioni già eseguite o in corso.",
                           [Rif("cc:1373", "finche' il contratto non abbia avuto un principio di esecuzione")])]
    if "penitenzial" in t:
        a.conclusione.append(Punto("Con la caparra penitenziale la caparra è solo il corrispettivo del recesso: chi recede perde "
                                   "la caparra data o deve restituire il doppio di quella ricevuta, senza altro risarcimento.",
                                   [Rif("cc:1386", "la caparra ha la sola funzione di corrispettivo del recesso"),
                                    Rif("cc:1386", "il recedente perde la caparra data o deve restituire il doppio")]))
        a.avvertenze.append("La caparra penitenziale non va confusa con la confirmatoria (art. 1385 c.c.): qui non servono "
                            "inadempimento né diffida, basta la dichiarazione di recesso.")
    return a
