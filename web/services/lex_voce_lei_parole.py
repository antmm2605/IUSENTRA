"""Parole con cui gli argomenti di legge parlano a chi legge («se vendi», «agisci subito») e la loro forma con il Lei.

Aggiunte il 28/12/2026 con gli oltre 4.000 argomenti: i verbi mancanti uscivano con il «tu» in mezzo a una frase con il
Lei («Se prendi la disoccupazione può spettarle…»). Le regole stanno in ``lex_voce_lei.py``; qui ci sono solo le parole.
"""
from __future__ import annotations

import re


def _voci(testo: str, separatore: str = " ") -> list[str]:
    return testo.split(separatore)


def _coppie(testo: str) -> dict[str, str]:
    return dict(coppia.split(":") for coppia in _voci(testo))


#: Seconda persona che non è mai un nome né un'altra forma del verbo.
VERBI = _coppie(
    "ammetti:ammette agisci:agisce approvassi:approvasse avessi:avesse capisci:capisce chiudi:chiude correggi:corregge credevi:credeva "
    "descrivi:descrive dici:dice difendi:difende discuti:discute dovevi:doveva estingui:estingue farai:farà faresti:farebbe "
    "finisci:finisce firmerai:firmerà fornisci:fornisce gestisci:gestisce intendi:intende mancavi:mancava obbedisci:obbedisce offri:offre "
    "ottieni:ottiene prendi:prende pretendi:pretende prevedi:prevede rendi:rende restituisci:restituisce riconosci:riconosce "
    "riesci:riesce riproponi:ripropone rispondi:risponde scendi:scende sciogli:scioglie segui:segue seguivi:seguiva senti:sente "
    "smaltisci:smaltisce spegni:spegne taci:tace trascrivi:trascrive trasferisci:trasferisce unisci:unisce vedi:vede vendi:vende "
    "versavi:versava vinci:vince")
#: Anche nomi o congiuntivi («i lavori», «che il giudice controlli»): solo dopo «se», «quando», «finché», «quello che», o prima di «lei».
DOPO_SE = _coppie(
    "accetti:accetta affitti:affitta aiuti:aiuta alleghi:allega aspetti:aspetta avvisi:avvisa blocchi:blocca cambi:cambia cancelli:cancella "
    "chiami:chiama compri:compra comunichi:comunica confermi:conferma consegni:consegna contesti:contesta continui:continua "
    "controlli:controlla crei:crea denunci:denuncia depositi:deposita dichiari:dichiara dimentichi:dimentica diventi:diventa entri:entra "
    "erediti:eredita fermi:ferma firmi:firma giri:gira guidi:guida impari:impara incassi:incassa indichi:indica lasci:lascia "
    "lavori:lavora manchi:manca notifichi:notifica parli:parla partecipi:partecipa passi:passa pedali:pedala peggiori:peggiora "
    "pensi:pensa porti:porta presti:presta provochi:provoca racconti:racconta reclami:reclama resti:resta ricordi:ricorda "
    "rimedi:rimedia rinunci:rinuncia rispetti:rispetta risulti:risulta rovini:rovina salti:salta scambi:scambia sospetti:sospetta "
    "spieghi:spiega sposti:sposta superi:supera tardi:tarda temi:teme tocchi:tocca tratti:tratta versi:versa viaggi:viaggia voti:vota")
ORDINI = _coppie(
    "agisci:agisca chiudi:chiuda correggi:corregga descrivi:descriva offri:offra ottieni:ottenga pretendi:pretenda prevedi:preveda "
    "scendi:scenda spegni:spenga trascrivi:trascriva") | {
    "allontanati": "si allontani", "chiedetela": "la chieda", "conservala": "la conservi", "correggila": "la corregga",
    "domandala": "la domandi", "fattela": "se la faccia", "mandala": "la mandi", "mettila": "la metta", "presentala": "la presenti",
    "ridalla": "la ridia", "rimandala": "la rimandi", "rimettila": "la rimetta", "sistemala": "la sistemi", "versala": "la versi"}


def _ordine(verbo: str) -> str:
    """L'ordine dato con il Lei: «segnala» → «segnali», «indica» → «indichi», «denuncia» → «denunci», «prendi» → «prenda»."""
    if verbo[-1] == "i":
        return verbo[:-1] + "a"
    radice = verbo[:-1]
    return radice + "hi" if radice[-1] in "cg" else radice if radice[-1] == "i" else radice + "i"


#: Verbi che altrove raccontano («paga la società»): ordini solo in queste forme; l'asterisco segna il verbo da cambiare.
_FRASI = _voci(
    "*aggiorna il valore;*avvia subito;*avvisa il vicino;*avvisa il datore;*blocca subito;*blocca conto;*blocca la carta;*calcola imposte;*calcola prima;"
    "*cambia le password;*cambia subito;*cambia persone;*cita i testimoni;*compra un esemplare;*consegna il certificato;*consegna la diagnosi;"
    "*consegna il telefono;*conserva la carta;*conserva lo scontrino;*conserva le ricevute;*conserva le prove;*contatta subito;*controlla chi è;"
    "*controlla il regolamento;*controlla prima;*convoca gli altri;*denuncia il caso;*denuncia il furto;*denuncia l'infortunio;*denuncia per iscritto;"
    "poi *denuncia, ;carta e *denuncia;*segnala e denuncia;*deposita prima;*deposita la richiesta;*deposita la sentenza;*deposita di nuovo;*deposita subito;"
    "*dichiara sempre;*dichiara i vecchi;*documenta con;*elenca gli atti uno;*ferma lo scavo;*ferma subito;*filma il drone;*firma solo dopo;"
    "*firma scrivendo;*firma solo quando;*firma e allega;e *firma l'autorizzazione;*indica subito;*indica atti;*indica chi può;*indica chi gestisce;"
    "*indica il documento;*indica la pagina;*indica le frasi;: *indica quale documento;*lascia una copia a;*leggi bene;*leggi prima;*metti al sicuro;"
    "*paga con bonifico;*paga con mezzi;*paga con carta;*paga con il bonifico;*paga il canone;*paga l'assegno;*paga la somma;*paga sempre;*paga subito;"
    "*parla subito;*parla con un avvocato;*parla con l'avvocato;*parla con un sindacato;*parla con i vicini;*pesa ogni;*protesta subito;*prova subito;"
    "*prova a parlargli;*prova il bisogno;*prova il collegamento;causa *prova il reclamo;*prova prima a;*prova che l'agente;*resta in casa nelle fasce;"
    "*ricorda che gli altri;*rifiuta le offerte;*rifiuta per iscritto;*rileggi l'intestazione;*scarica subito;*scarica dalla;*scarica dal sito;"
    "*segnala il problema;*sistema il difetto;*sposta stipendio;*stampa l'avviso;*telefona subito;*telefona, ;o *trova testimoni;*senti subito;*senti anche;"
    "*rispondi subito;*rispondi per iscritto;*rispondi con una;*rispondi al fisco;il cantiere e *porta;l'ordinanza e *porta", ";")
ORDINI_IN_CONTESTO = {
    frase.replace("*", ""): re.sub(r"\*(\w+)", lambda m: _ordine(m[1]), frase) for frase in _FRASI} | {
    "firma e allega": "firmi e alleghi", "segnala e denuncia": "segnali e denunci", "informati in comune": "si informi in Comune",
    "procurati i": "si procuri i", "senti la asl": "senta la ASL", "portali subito": "li porti subito",
    "vai subito": "vada subito", "vai dal medico": "vada dal medico", "al catasto trovi": "al catasto trova", "prima chiedi e più": "prima chiede e più",
    # «Che», «cui» ed «e» reggono anche altri soggetti: qui è sempre chi ascolta.
    "ciò che compri": "ciò che compra", "danni che provochi": "danni che provoca", "mestiere che impari": "mestiere che impara",
    "documento che consegni": "documento che consegna", "che cosa consegni": "che cosa consegna", "parte che non contesti": "parte che non contesta",
    "scrivi che contesti": "scriva che contesta", "scrivi subito che contesti": "scriva subito che contesta", "a cui partecipi": "a cui partecipa",
    "che voti contro": "che vota contro", "o la rovini": "o la rovina", "e rinunci a": "e rinuncia a", "offerta rinunci al": "offerta rinuncia al",
    "rifiuti aspetti la": "rifiuta aspetta la", "e porti le armi": "e porta le armi", "e continui a prendere": "e continua a prendere",
    "e non lo reclami": "e non lo reclama"}
CLITICI = _coppie(
    "arrangiar:si aspettar:si bloccar:le cancellar:la candidar:si collegar:si comunicar:le consegnar:le costringer:la danneggiar:la "
    "escluder:la fermar:si giustificar:si indicar:le metter:le negar:le offrir:le operar:la punir:la render:le richiamar:la ridur:si "
    "riconoscer:la scartar:la scoraggiar:la segnalar:la sospender:la spettar:le spiegar:le spostar:la tirar:si toglier:le vietar:le")
#: «Ti trasferisci», «ti ammali»: il pronome è di chi agisce.
RIFLESSIVI = _coppie(
    "allontani:allontana ammali:ammala difendi:difende dimetti:dimette fermi:ferma iscrivi:iscrive rivali:rivale senti:sente "
    "separi:separa sposi:sposa trovi:trova trasferisci:trasferisce")
#: «Ti hanno obbligato» → «l'hanno obbligato»; con «ti hanno dato» resta «le hanno dato».
INGANNATO = "accusat|avvicinat|coinvolt|curat|esclus|informat|obbligat|querelat|registrat|segnalat|spint|umiliat|urtat|vist"
#: «Sei libero», «sei un erede», «se sei»: il verbo. «Da sei a dodici anni», «se mesi sei» restano numeri.
SEI_PRIMA = ("se", "se non", "mentre", "finché", "da quando", "chi", "se lei", "cui")
SEI_DOPO = ("di nuovo", "a disposizione", "a posto", "disponibile", "libero", "fuori", "complice", "punibile", "in regola", "in conflitto", "già", "lei",
            "sotto i", "un", "una", "più legat[oa]", "solo un", "ancora in")
SEI_NUMERO = "mesi|anni|giorni|ore|settimane|persone|volte|rate|euro|metri|punti|miglia|notti|minuti"

#: «Segnalalo» → «lo segnali», «chiedilo» → «lo chieda»: soltanto ordini, dovunque stiano nella frase.
CON_PRONOME = {
    verbo + pronome: f"{'si' if pronome == 'ti' else pronome} {_ordine(verbo)}"
    for verbo, pronome in (coppia.split("+") for coppia in _voci(
        "aggiungi+la allega+la allontana+lo avvisa+li avvisa+lo chiedi+le chiedi+li chiedi+lo comunica+gli comunica+lo confronta+lo contesta+la "
        "contesta+lo controlla+le controlla+li controlla+lo correggi+lo denuncia+lo diffida+lo distruggi+lo documenta+lo fotografa+li fotografa+lo "
        "iscrivi+la iscrivi+ti leggi+lo manda+gli manda+lo metti+ti mostra+lo mostra+ne muovi+ti nomina+ne offri+la offri+le parla+ne passa+le "
        "prendi+lo prepara+li racconta+lo rileggi+lo rivolgi+ti salva+li scrivi+gli scrivi+le scrivi+lo segnala+lo spiega+lo telefona+gli usa+lo"))}
#: «Prima di firmare chiedi», «per un pozzo scrivi»: dopo un complemento è un ordine; dopo queste parole è un racconto («se chiedi», «che lavoro fai»).
ORDINE_DOPO_COMPLEMENTO = frozenset(("chiedi", "fai", "raccogli", "scrivi", "trascrivi"))
RACCONTO_DOPO = frozenset(_voci(
    "se non che chi cui dove quando mentre finché appena quello come lo la li le ne ci ti si mi gli glielo gliela quanto quale perché lei tu cosa lavoro più"))
