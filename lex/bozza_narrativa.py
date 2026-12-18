"""Parti narrative della bozza scritte dal modello locale per blocchi brevi, con fatti e norme inseriti dal codice.

Il modello piccolo (iusentra-lex:9b) non riesce a copiare alla lettera le norme né a riportare date e importi senza
errori: qui non deve farlo. Riceve i FATTI del fascicolo e le NORME della scheda, numerati, e scrive solo il
ragionamento di un blocco alla volta (fatto, diritto, conclusioni) usando richiami: {F3} per un fatto, {N2} per la
citazione di una norma, {T2} per il testo letterale della norma. Il codice sostituisce i richiami con il testo
verificato (fatti dell'archivio delle letture e del fascicolo, testo vigente della biblioteca normativa).

Controlli, per ogni blocco: richiami inesistenti, dati o articoli scritti a mano dal modello (cifre, «art.»),
provenienza di ogni dato dopo la sostituzione (``lex/bozza_atto.dati_senza_provenienza``), citazione letterale
presente nel testo della fonte. Un blocco che non li supera non entra nell'atto; se i fatti non bastano il modello
risponde «MANCANO: …» e il blocco resta da completare con l'indicazione di cosa manca.

Base: art. 13 L. 247/2012 e art. 14 CDF (l'atto resta dell'avvocato); norme dichiarate nella scheda del modello.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

# Blocco → campi del compilatore in cui può andare, in ordine di preferenza.
# Il blocco «Fatto» riceve solo i fatti; le norme servono al «Diritto». Prompt brevi: il modello piccolo sbaglia
# di più con elenchi lunghi.
MASSIMO_FATTI = 25
MASSIMO_NORME = 8
BLOCCHI: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Fatto", "esposizione dei fatti rilevanti in ordine cronologico, ciascuno con il documento da cui risulta",
     ("facts", "position_on_facts", "relevant_facts", "defence_on_facts", "breach_description", "request_reason")),
    ("Diritto", "ragioni di diritto: quali norme si applicano ai fatti e perché sostengono la domanda dell'assistito",
     ("legal_arguments", "merit_exceptions", "grounds_of_opposition")),
    ("Conclusioni", "conclusioni: che cosa si chiede al giudice, coerente con la richiesta dell'avvocato e con i fatti",
     ("requests_or_conclusions", "final_conclusions", "request_content")),
)

SISTEMA = (
    "Sei Lex, assistente di uno studio legale italiano. Scrivi in italiano forense, chiaro e preciso, SOLO il blocco "
    "richiesto, in uno-tre paragrafi, senza titoli né saluti.\n"
    "Regole obbligatorie:\n"
    "- Usa solo i FATTI e le NORME numerati che ricevi.\n"
    "- Per un fatto scrivi il suo richiamo, per esempio {F3}; per citare una norma scrivi {N2}; per riportarne il testo "
    "scrivi {T2}. Il software sostituirà i richiami con il testo verificato.\n"
    "- Non scrivere mai a mano date, importi, numeri, nomi di persone o enti, numeri di articolo o di legge: usa i "
    "richiami. Le parti si chiamano «il ricorrente» o «la parte assistita» e «la controparte».\n"
    "- Non aggiungere fatti, domande o circostanze che non risultano dai FATTI.\n"
    "- Se i FATTI non bastano per scrivere il blocco, rispondi soltanto: MANCANO: seguito da che cosa manca."
)
_RICHIAMO = re.compile(r"\{([FNT])(\d{1,3})\}")


@dataclass
class EsitoBlocchi:
    campi: dict[str, str] = field(default_factory=dict)
    avvertenze: list[str] = field(default_factory=list)
    modello: str = ""
    secondi: float = 0.0
    dettaglio: list[dict[str, Any]] = field(default_factory=list)
    documenti: list[str] = field(default_factory=list)  # ordine dei «doc. n» citati nel fatto


def citazione_letterale(testo: str, *, massimo: int = 320) -> str:
    """Il primo periodo del testo vigente (senza il numero e la rubrica dell'articolo), copiato senza modifiche."""
    corpo = re.sub(r"^\s*Art\.?\s*[\w-]+\.?\s*(?:\([^)]*\)\.?)?\s*", "", str(testo or "")).strip()
    fine = re.search(r"[.;:](?=\s|$)", corpo[40:])
    estratto = corpo[: 40 + fine.end()] if fine else corpo[:massimo]
    return estratto[:massimo].strip()


def sostituisci(testo: str, fatti: list[str], norme: list[dict[str, str]]) -> tuple[str, list[str]]:
    """Sostituisce i richiami con il testo verificato; restituisce il testo e gli errori (richiami inesistenti)."""
    errori: list[str] = []

    def uno(m: re.Match) -> str:
        tipo, n = m.group(1), int(m.group(2))
        if tipo == "F":
            if 1 <= n <= len(fatti):
                return fatti[n - 1]
        elif 1 <= n <= len(norme):
            norma = norme[n - 1]
            if tipo == "N":
                return norma["citazione"]
            citazione = citazione_letterale(norma["testo"])
            if citazione and citazione in norma["testo"]:
                return f"«{citazione}» ({norma['citazione']})"
        errori.append(m.group(0))
        return m.group(0)

    return _RICHIAMO.sub(uno, testo), errori


def _scritto_a_mano(testo: str, fatti: list[str] = (), norme: list[dict[str, str]] = ()) -> list[str]:
    """Dati che il modello ha scritto da sé e che non coincidono con i FATTI o le NORME ricevuti.

    Una cifra copiata identica da un fatto (es. «01/06/2026») o un articolo citato come nelle NORME
    («art. 633 c.p.c.») è ammessa: il controllo di provenienza la riscontra. Il resto si scarta."""
    libero = _RICHIAMO.sub(" ", testo)
    fonte = " ".join(fatti)
    citazioni = " ".join(n["citazione"] for n in norme)
    problemi = [f"cifra «{c}»" for c in (x.rstrip(".,;:") for x in re.findall(r"\d[\d.,/]*", libero))
                if c and c not in fonte and c not in citazioni]
    for r in re.finditer(r"(?i)\bartt?\.\s*([\w-]+)", libero):
        if f"art. {r.group(1)} " not in citazioni + " ":
            problemi.append(f"riferimento «{r.group(0)}»")
    return problemi


def messaggio(blocco: str, compito: str, *, atto: str, richiesta: str, fatti: list[str], norme: list[dict[str, str]],
              gia_scritti: dict[str, str]) -> str:
    righe = [f"Atto: {atto}", f"Richiesta dell'avvocato: {richiesta}", "", "FATTI (richiamali con {F1}, {F2}…):"]
    righe += [f"F{n}. {f}" for n, f in enumerate(fatti, 1)] or ["(nessun fatto)"]
    righe += ["", "NORME (citazione con {N1}…, testo letterale con {T1}…):"]
    righe += [f"N{n}. {r['citazione']} — {r['testo'][:500]}" for n, r in enumerate(norme, 1)] or ["(nessuna norma)"]
    if gia_scritti:
        righe += ["", "Blocchi già scritti (per coerenza, non ripeterli):"]
        righe += [f"### {b}\n{t[:600]}" for b, t in gia_scritti.items()]
    righe += ["", f"Scrivi ora SOLO il blocco «{blocco}»: {compito}."]
    return "\n".join(righe)


SISTEMA_DIRITTO = (
    "Sei Lex, assistente di uno studio legale italiano. Ricevi i FATTI di una causa e alcune NORME numerate. "
    "Per ciascuna norma che si applica davvero ai fatti scrivi UNA riga nel formato\n"
    "N<numero>: <una o due frasi in italiano forense che spiegano perché la norma sostiene la domanda della parte "
    "assistita>\n"
    "Regole: nelle frasi non scrivere date, cifre, importi, nomi di persone o enti, numeri di articolo o di legge "
    "(li inserisce il software); chiama le parti «la parte assistita» e «la controparte»; ignora le norme che non "
    "c'entrano. Se nessuna norma si applica, rispondi soltanto: MANCANO: seguito da che cosa manca."
)
SISTEMA_COLLEGAMENTO = (
    "Sei Lex, assistente di uno studio legale italiano. Ricevi i PRINCIPI DI DIRITTO numerati (P1, P2…) già "
    "verificati sulle norme e i FATTI numerati (F1, F2…) del fascicolo. Per ogni principio indica quali fatti lo "
    "sostengono, una riga per principio nel formato: P1: F3, F7. Indica solo fatti che lo sostengono davvero; se nessun "
    "fatto sostiene un principio non scrivere la sua riga. Non scrivere altro."
)
SISTEMA_CONCLUSIONI = (
    "Sei Lex, assistente di uno studio legale italiano. Scegli fra le FORMULE numerate quelle coerenti con la "
    "richiesta dell'avvocato e con i fatti. Rispondi SOLO con i numeri scelti separati da virgola, per esempio: C1, C3. "
    "Se nessuna formula è coerente rispondi: MANCANO: seguito da che cosa manca."
)


def formule_conclusioni(model_code: str, fatti: list[str], rimedio: str = "") -> list[str]:
    """Formule chiuse delle conclusioni, ciascuna con la sua norma: il modello sceglie, non scrive domande nuove."""
    oggetto = next((f.split(":", 1)[1].strip() for f in fatti if f.startswith("Oggetto della causa:")), "")
    lavoro = model_code.startswith("LAV_") or "LAVRIC" in model_code or any("lavoro" in f.lower() for f in fatti[:8])
    accessori = ("oltre interessi legali e rivalutazione monetaria dalla maturazione dei singoli crediti al saldo "
                 "(art. 429, comma 3, c.p.c.)" if lavoro else "oltre interessi legali dalla domanda al saldo (art. 1282 c.c.)")
    formule = [
        "accertare e dichiarare il diritto della parte assistita" + (f" in ordine a: {oggetto}" if oggetto else ""),
        f"condannare la controparte al pagamento in favore della parte assistita delle somme dovute, {accessori}",
        "condannare la controparte alla rifusione delle spese e dei compensi del giudizio (art. 91 c.p.c.)",
        "rigettare le domande avversarie in quanto infondate in fatto e in diritto",
    ]
    # Il rimedio della regola dell'harness («… per l'accertamento del diritto alla carta … e la condanna …»).
    specifico = re.search(r"\bper (l['’].+|la .+|il .+)$", rimedio or "")
    if specifico:
        formule.insert(0, "disporre " + specifico.group(1).strip().rstrip("."))
    return formule


def diritto_dai_principi(punto: dict[str, Any]) -> str:
    """«<principio> (art. 1 l. 107/2015), che prevede tra l'altro: «<parole della norma>».»: testo dell'harness già
    confrontato con la norma vigente, citazione letterale dall'ancora verificata."""
    testo = str(punto.get("testo") or "").strip().rstrip(".")
    fonti = list(punto.get("fonti") or [])
    if not testo:
        return ""
    norme = list(dict.fromkeys(f["norma"] + (f", comma {f['comma']}" if f.get("comma") else "") for f in fonti if f.get("norma")))
    ancore = [f for f in fonti if f.get("ancora")]
    frase = testo + (f" ({'; '.join(norme)})" if norme else "") + "."
    if ancore:
        frase += f" La norma prevede, tra l'altro: «{ancore[0]['ancora']}» ({ancore[0]['norma']})."
    return frase


def racconto_di_merito(fatti_merito: list[dict[str, str]], documenti: list[str]) -> tuple[str, list[str]]:
    """Il fatto di merito in ordine cronologico, ogni fatto con il documento che lo prova («doc. n»).

    Le frasi sono le etichette dei fatti letti (parole del documento o forme fisse dell'estrattore); i documenti sono
    numerati nell'ordine della prima citazione e la stessa numerazione va nell'elenco dei documenti prodotti."""
    ordinati = sorted(fatti_merito, key=lambda f: (f.get("data") or "9999", f.get("frase") or f.get("etichetta", "")))
    numerati: list[str] = []
    righe = []
    for n, fatto in enumerate(ordinati, 1):
        documento = fatto.get("documento") or ""
        rif = ""
        if documento:
            if documento not in numerati:
                numerati.append(documento)
            rif = f" (doc. {numerati.index(documento) + 1}" + (f", pag. {fatto['pagina']}" if fatto.get("pagina") else "") + ")"
        frase = (fatto.get("frase") or fatto.get("etichetta") or "").rstrip(".")
        controllo = " [da controllare: letto con una sola lettura OCR]" if fatto.get("da_controllare") else ""
        righe.append(f"{n}. {frase}{rif}{controllo}.")
    altri = [d for d in documenti if d not in numerati]
    return "\n".join(righe), numerati + altri


def fatto_dal_fascicolo(fatti: list[str]) -> str:
    """Il «Fatto» ricostruito dal codice con i soli fatti del software, in ordine di data: nessuna parola inventata."""
    from datetime import datetime

    intestazione = [f for f in fatti if f.split(":", 1)[0] in {"Parte assistita", "Controparte", "Ufficio giudiziario",
                                                                "Ruolo generale", "Giudice", "Oggetto della causa",
                                                                "Valore della causa"}]
    documenti = [f.split(":", 1)[1].strip() for f in fatti if f.startswith("Documento nel fascicolo:")]
    datati = []
    for f in fatti:
        if f in intestazione or f.startswith("Documento nel fascicolo:") or f.startswith("Prossima udienza"):
            continue
        # Le ricevute PEC e le decorrenze tecniche non sono fatti della causa.
        if re.match(r"(?i)(ricevuta|decorrenza|comunicazione del|data dell'atto|deposito del|provvedimento del|"
                    r"notifica del)\b", f):
            continue
        m = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\b", f)
        if m:
            datati.append((datetime(int(m[3]), int(m[2]), int(m[1])), f))
    datati.sort(key=lambda x: x[0])
    righe = []
    if intestazione:
        righe.append("Dati della causa risultanti dal fascicolo: " + "; ".join(intestazione).rstrip(".") + ".")
    if datati:
        righe.append("In ordine cronologico risultano:")
        righe += [f"- {f.rstrip('.')};" for _, f in datati]
    if documenti:
        righe.append("Documenti di merito presenti nel fascicolo: " + "; ".join(documenti[:20]) + ".")
    return "\n".join(righe)


def scrivi_blocchi_brevi(*, model_code: str, payload: dict[str, Any], campi_modello: list[str], atto: str,
                         richiesta: str, fatti: list[str], norme: list[dict[str, str]],
                         chiama_modello: Callable[[str, str], tuple[str, str]], noti: list[str],
                         blocchi: tuple = BLOCCHI, punti: list[dict[str, Any]] = (), rimedio: str = "",
                         dati_da_acquisire: list[str] = (), fatti_merito: list[dict[str, str]] = ()) -> EsitoBlocchi:
    """Fatto, diritto e conclusioni dei campi vuoti: il fatto dal codice, il diritto e la scelta delle conclusioni dal
    modello in risposte brevi e strutturate, con citazioni, testi di legge e dati inseriti dal codice."""
    from .bozza_atto import _testo, dati_senza_provenienza

    esito = EsitoBlocchi()
    inizio = time.monotonic()
    fonti_noti = noti + fatti + [r["testo"] for r in norme] + [r["citazione"] for r in norme]
    campi = {blocco: next((c for c in candidati if c in campi_modello and not _testo(payload.get(c))), "")
             for blocco, _, candidati in blocchi}
    fatti_brevi = [f for f in fatti if not f.startswith("Documento nel fascicolo:")][:MASSIMO_FATTI]
    fatti_brevi += [f for f in fatti if f.startswith("Documento nel fascicolo:")][:MASSIMO_FATTI - len(fatti_brevi)]

    def chiama(sistema: str, testo: str) -> str:
        risposta, nome = chiama_modello(sistema, testo)
        esito.modello = nome or esito.modello
        return str(risposta or "").strip()

    def elenco(etichetta: str, voci: list[str]) -> str:
        return "\n".join(f"{etichetta}{n}. {v}" for n, v in enumerate(voci, 1))

    # Fatto: il racconto di merito dai fatti letti nei documenti (con «doc. n»), poi i dati della causa.
    documenti_merito = [f.split(":", 1)[1].strip() for f in fatti if f.startswith("Documento nel fascicolo:")]
    if campi.get("Fatto") and fatti_merito:
        racconto, esito.documenti = racconto_di_merito(list(fatti_merito), documenti_merito)
        testo = racconto + "\n" + fatto_dal_fascicolo([f for f in fatti if not f.startswith("Documento nel fascicolo:")])
        if not dati_senza_provenienza(testo, fonti_noti + [m.get("frase") or m.get("etichetta", "") for m in fatti_merito]):
            esito.campi[campi["Fatto"]] = testo.strip()
            esito.dettaglio.append({"blocco": "Fatto", "campo": campi["Fatto"], "esito": "fatti di merito letti"})
        else:
            esito.avvertenze.append("Fatto: il racconto di merito non ha superato il controllo di provenienza.")
    elif campi.get("Fatto"):
        testo = fatto_dal_fascicolo(fatti)
        if testo and not dati_senza_provenienza(testo, fonti_noti):
            esito.campi[campi["Fatto"]] = testo
            esito.dettaglio.append({"blocco": "Fatto", "campo": campi["Fatto"], "esito": "dal fascicolo"})
            esito.avvertenze.append("Fatto: riporta i soli dati verificati del fascicolo; il racconto di merito (rapporto, "
                                    "contratti, richieste rimaste senza esito) va completato con i documenti indicati.")
        else:
            esito.avvertenze.append("Fatto: da completare, il fascicolo non contiene fatti verificati sufficienti.")

    # Diritto con i principi già verificati dall'harness sulle norme vigenti: li scrive il codice, con la citazione
    # letterale (le parole della norma su cui ciascuno si fonda); il modello aggiunge solo il collegamento ai fatti.
    norme_brevi = norme[:MASSIMO_NORME]
    if campi.get("Diritto") and punti:
        paragrafi = [diritto_dai_principi(p) for p in list(punti)[:6]]
        paragrafi = [x for x in paragrafi if x]
        voce = {"blocco": "Diritto", "campo": campi["Diritto"], "esito": "principi verificati"}
        # Il modello collega i principi ai fatti scegliendo i numeri; le frasi le scrive il codice con i fatti veri.
        # Si collegano documenti e fatti datati, non i dati anagrafici della causa.
        # Un principio di merito si collega alle prove: i documenti del fascicolo, non le date del processo.
        fatti_brevi = [f for f in fatti if f.startswith("Documento nel fascicolo:")][:MASSIMO_FATTI]
        try:
            grezzo = chiama(SISTEMA_COLLEGAMENTO, f"Richiesta dell'avvocato: {richiesta}\n\nPRINCIPI DI DIRITTO:\n"
                                                  + "\n".join(f"P{n}. {p['testo']}" for n, p in enumerate(punti[:6], 1))
                                                  + f"\n\nFATTI:\n{elenco('F', fatti_brevi)}")
        except Exception as exc:  # noqa: BLE001
            grezzo = ""
            esito.avvertenze.append(f"Diritto: collegamento ai fatti non scritto ({type(exc).__name__}).")
        voce["grezzo"] = grezzo[:1000]
        collegati = 0
        for riga in grezzo.splitlines():
            m = re.match(r"\s*[-*]?\s*P(\d)\s*[:.)-]\s*(.+)", riga)
            if not m or not (1 <= int(m.group(1)) <= len(paragrafi)):
                continue
            scelti = [fatti_brevi[int(n) - 1] for n in re.findall(r"F(\d{1,2})", m.group(2))
                      if 1 <= int(n) <= len(fatti_brevi)]
            scelti = [f.split(":", 1)[1].strip() if f.startswith("Documento nel fascicolo:") else f for f in dict.fromkeys(scelti)]
            # Chi sceglie tutto non sceglie: oltre quattro documenti il collegamento non distingue e non si scrive.
            if scelti and len(scelti) <= 4:
                paragrafi[int(m.group(1)) - 1] += " Nel caso in esame il principio trova riscontro in: " + "; ".join(scelti) + "."
                collegati += 1
        voce["collegamento"] = collegati
        if not collegati:
            esito.avvertenze.append("Diritto: il collegamento fra principi e fatti del caso va completato dall'avvocato.")
        if dati_da_acquisire:
            esito.avvertenze.append("Per completare il diritto servono anche: " + "; ".join(dati_da_acquisire) + ".")
        if paragrafi:
            esito.campi[campi["Diritto"]] = "\n\n".join(paragrafi)
        esito.dettaglio.append(voce)
    elif campi.get("Diritto") and norme_brevi:
        richiesta_modello = (f"Atto: {atto}\nRichiesta dell'avvocato: {richiesta}\n\nFATTI:\n{elenco('F', fatti_brevi)}"
                             f"\n\nNORME:\n" + "\n".join(f"N{n}. {r['citazione']} — {r['testo'][:400]}"
                                                         for n, r in enumerate(norme_brevi, 1)))
        voce = {"blocco": "Diritto", "campo": campi["Diritto"]}
        try:
            grezzo = chiama(SISTEMA_DIRITTO, richiesta_modello)
        except Exception as exc:  # noqa: BLE001
            grezzo = ""
            esito.avvertenze.append(f"Diritto: il modello locale non ha risposto ({type(exc).__name__}).")
        voce["grezzo"] = grezzo[:1500]
        paragrafi, scartate = [], []
        for riga in grezzo.splitlines():
            m = re.match(r"\s*[-*]?\s*\{?N(\d{1,2})\}?\s*[:.)-]\s*(.+)", riga)
            if not m or not (1 <= int(m.group(1)) <= len(norme_brevi)):
                continue
            norma, frase = norme_brevi[int(m.group(1)) - 1], m.group(2).strip()
            problemi = _scritto_a_mano(frase)
            if problemi:
                scartate.append(f"{norma['citazione']}: {problemi[0]}")
                continue
            letterale = citazione_letterale(norma["testo"])
            testo_norma = f", secondo cui «{letterale}»" if letterale and letterale in norma["testo"] else ""
            paragrafi.append(f"Ai sensi dell'{norma['citazione']}{testo_norma}. {frase[0].upper() + frase[1:]}")
        if paragrafi:
            esito.campi[campi["Diritto"]] = "\n\n".join(dict.fromkeys(paragrafi))
            voce["esito"] = "scritto"
        elif grezzo.upper().startswith("MANCANO"):
            esito.avvertenze.append(f"Diritto: da completare, mancano {grezzo.split(':', 1)[-1].strip().rstrip('.')}.")
            voce["esito"] = "mancano"
        else:
            esito.avvertenze.append("Diritto: nessuna motivazione ha superato i controlli"
                                    + (f" ({'; '.join(scartate[:3])})" if scartate else "") + "; resta da completare.")
            voce["esito"] = "scartato"
        if scartate and paragrafi:
            esito.avvertenze.append("Diritto: scartate le motivazioni con dati scritti dal modello: " + "; ".join(scartate[:3]) + ".")
        esito.dettaglio.append(voce)

    # Conclusioni: il modello sceglie fra formule chiuse, ciascuna con la sua norma.
    if campi.get("Conclusioni"):
        formule = formule_conclusioni(model_code, fatti, rimedio)
        voce = {"blocco": "Conclusioni", "campo": campi["Conclusioni"]}
        try:
            grezzo = chiama(SISTEMA_CONCLUSIONI, f"Atto: {atto}\nRichiesta dell'avvocato: {richiesta}\n"
                                                + (f"Rimedio indicato dall'analisi: {rimedio}\n" if rimedio else "") + "\n"
                                                f"FATTI:\n{elenco('F', fatti_brevi)}\n\nFORMULE:\n{elenco('C', formule)}")
        except Exception as exc:  # noqa: BLE001
            grezzo = ""
            esito.avvertenze.append(f"Conclusioni: il modello locale non ha risposto ({type(exc).__name__}).")
        voce["grezzo"] = grezzo[:500]
        scelte = [int(n) for n in re.findall(r"C\s*(\d)", grezzo) if 1 <= int(n) <= len(formule)]
        scelte = list(dict.fromkeys(scelte))
        rigetto = formule.index("rigettare le domande avversarie in quanto infondate in fatto e in diritto") + 1
        if rigetto in scelte and len(scelte) > 1 and not model_code.startswith(("CIV_COM", "LAV_MEM", "CIV_LAVMEM", "CIV_OPPDI")):
            scelte.remove(rigetto)  # chi agisce non chiede il rigetto delle domande avversarie
        if scelte:
            esito.campi[campi["Conclusioni"]] = "Voglia l'Ill.mo Giudice adito, ogni contraria istanza disattesa:\n" + \
                "\n".join(f"{n}) {formule[i - 1]};" for n, i in enumerate(scelte, 1))
            voce["esito"] = "scritto"
        else:
            esito.avvertenze.append("Conclusioni: da completare" + (
                f", mancano {grezzo.split(':', 1)[-1].strip().rstrip('.')}" if grezzo.upper().startswith("MANCANO") else
                ": il modello non ha scelto formule coerenti") + ".")
            voce["esito"] = "mancano"
        esito.dettaglio.append(voce)
    esito.secondi = round(time.monotonic() - inizio, 1)
    return esito
