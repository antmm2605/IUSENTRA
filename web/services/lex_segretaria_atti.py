"""Bozze di atti e di messaggi al telefono: sintesi letta a voce, salvataggio e invio solo su conferma.

* L'atto lo compone il compilatore di IUSENTRA con l'anagrafica del fascicolo, dello studio e della controparte
  (``lex/http_template_bridge.py``, ``lex/bozza_atto_runtime.py``): qui si legge a voce una sintesi (modello, parti,
  dati ancora da completare) e si prepara la conferma del salvataggio, che resta quella monouso di Lex AI
  (``lex/http_salva_procura.py``, ``lex/bozza_atto_runtime.py``). Se il controllo di conformità del modello blocca
  il salvataggio, lo si dice insieme ai dati che mancano: nulla viene completato a fantasia.
* L'email o la PEC si prepara come bozza (``lex/http_bozza_messaggio.py``), si rilegge a voce per intero
  (destinatario, oggetto, testo) e resta nel compositore: l'invio è una richiesta distinta, con conferma esplicita.

Base normativa: modelli e fonti del catalogo atti (``pct/template_atti_legal_sources.py``); per i messaggi ai
clienti art. 13 L. 247/2012 (riservatezza) e D.P.R. 68/2005 per la PEC. Nessuna funzione giuridica nuova.
"""
from __future__ import annotations

import re

_SALVA = re.compile(r"^salva (?:la )?bozza .*(?:nel|in questo) fascicolo", re.IGNORECASE)
# Il nome del destinatario si cerca in due passi lineari (inizio, poi la prima parola che lo chiude): un'unica
# espressione con «.+?» seguito da «\s+» rallentava in modo quadratico su frasi con molti spazi (CodeQL, 21/12/2026).
_INIZIO_DESTINATARIO = re.compile(r"\b(?:al|per il|per la) cliente\s", re.IGNORECASE)
_FINE_DESTINATARIO = re.compile(r"\s(?:(?:nel|del|per il) fascicolo\b|(?:con\s+)?oggetto\b|(?:con\s+)?testo\b)", re.IGNORECASE)


def _destinatario(comando: str) -> tuple[str, int, int] | None:
    """«al cliente Sara Spagnolo con oggetto …» → («Sara Spagnolo», inizio, fine) nel comando; None se manca."""
    inizio = _INIZIO_DESTINATARIO.search(comando)
    if not inizio:
        return None
    da = inizio.end()
    while da < len(comando) and comando[da].isspace() and comando[da] != "\n":
        da += 1
    riga = comando.find("\n", da)
    limite = len(comando) if riga < 0 else riga
    fine = _FINE_DESTINATARIO.search(comando, da, limite)
    a = fine.start() if fine else limite
    while a > da and comando[a - 1].isspace():
        a -= 1
    return (comando[da:a], da, a) if a > da else None


def _voci(blocchi: list):
    from web.services.lex_colloquio_operazioni import _voci_di_azione

    return list(_voci_di_azione(blocchi))


def _da_completare(grezzo: str) -> list[str]:
    sezione = re.search(r"\*\*Dati da completare\*\*\s*\n((?:- .+\n?)+)", grezzo or "")
    if not sezione:
        return []
    voci = [riga[2:].split(":")[0].strip() for riga in sezione[1].splitlines() if riga.startswith("- ")]
    return [v for v in voci if v and not v.lower().startswith("nessuno")]


_PAROLE_DI_SERVIZIO = {"della", "dello", "delle", "degli", "nella", "nello", "nelle", "sulla", "questa", "questo", "quella",
                       "quello", "anche", "pure", "dove", "come", "bozza", "atto", "pratica", "fascicolo", "cliente", "avvocato"}


def dettaglio_non_inserito(dettaglio: str, grezzo: str, blocchi: list) -> bool:
    """Il dettaglio detto dall'avvocato («per il giudizio di appello», «con facoltà di transigere») è nella bozza?

    Si confrontano le parole significative (radice di sei lettere) con il testo e il titolo della bozza compilata:
    se ne manca più della metà, il dettaglio non è entrato e va detto, non taciuto.
    """
    from web.services.lex_colloquio_studio import norm

    parole = [w for w in norm(dettaglio).split() if len(w) > 3 and w not in _PAROLE_DI_SERVIZIO]
    if not parole:
        return False
    testi = [grezzo or ""] + [f"{b.get('title') or ''} {b.get('text') or ''}" for b in blocchi or []
                              if isinstance(b, dict) and b.get("type") == "document_text"]
    testo = norm(" ".join(testi))
    mancanti = [w for w in parole if w[:6] not in testo]
    return len(mancanti) * 2 > len(parole)


def turno_atto(comando: str, stato: dict, aperto: str, dettaglio: str = "") -> tuple[str, str, str, str]:
    """(testo scritto, sintesi parlata, fonte, comando di conferma del salvataggio) per la bozza di un atto."""
    from web.services.lex_colloquio_operazioni import proposta
    from web.services.lex_colloquio_ponte import RISPOSTA_SCRITTA_MASSIMA, risposta_di_lex
    from web.services.lex_segretaria_conferme import ComandoDiConferma
    from web.services.lex_voce_naturale import lex_parlato, testo_pulito

    esito = risposta_di_lex(comando, stato, aperto)
    if esito is None or not esito[0]:
        testo = "In questo momento non riesco a preparare la bozza. Non ho salvato nulla: può riprovare tra poco."
        return testo, testo, "Lex AI", ""
    grezzo, blocchi = esito
    modello = re.search(r"Template individuato: (.+?) \(", grezzo)
    if not modello:
        # Il compilatore non ha scelto un modello (richiesta generica o dato mancante): si riferisce la risposta di Lex AI.
        _scritto, _parlato, conferma = proposta(blocchi)
        scritto = testo_pulito(grezzo)
        if len(scritto) > RISPOSTA_SCRITTA_MASSIMA:
            scritto = scritto[:RISPOSTA_SCRITTA_MASSIMA].rsplit(" ", 1)[0] + "… (risposta completa in Lex AI)"
        if conferma:
            return scritto, lex_parlato(_parlato), "Lex AI", conferma
        return scritto, lex_parlato(grezzo, domanda=comando), "Lex AI", ""
    cliente = re.search(r"^Cliente: (.+?)\.?$", grezzo, re.MULTILINE)
    controparte = re.search(r"^Controparte: (.+?)\.?$", grezzo, re.MULTILINE)
    mancano = _da_completare(grezzo)
    bloccata = "gate bloccante" in grezzo
    chi = (f" per {cliente[1]}" if cliente else "") + (f" contro {controparte[1]}" if controparte else "")
    sintesi = f"Ho preparato la bozza «{modello[1]}»{chi}, con l’anagrafica del fascicolo e i dati dello studio. "
    if mancano:
        sintesi += "Restano da completare: " + "; ".join(mancano[:4]) + (f" e altri {len(mancano) - 4} dati" if len(mancano) > 4 else "") + ". "
    else:
        sintesi += "Tutti i dati dell’atto risultano dal fascicolo. "
    if dettaglio and dettaglio_non_inserito(dettaglio, grezzo, blocchi):
        sintesi += (f"Quello che mi ha indicato in più, «{dettaglio}», non l’ho inserito: il modello prende i dati dal "
                    "fascicolo. Lo aggiunga nell’editor dopo il salvataggio. ")
    _scritto, _parlato, conferma = proposta(blocchi)
    if not conferma and not bloccata:
        richiesta = next((str(v["prompt"]) for v in _voci(blocchi) if _SALVA.search(str(v.get("prompt") or ""))), "")
        if richiesta:
            # La richiesta di salvataggio non scrive: prepara soltanto la conferma monouso di Lex AI.
            seconda = risposta_di_lex(richiesta, stato, aperto)
            conferma = proposta(seconda[1])[2] if seconda else ""
    if conferma:
        cosa = f"Salvo nel fascicolo la bozza «{modello[1]}»{chi}"
        conferma = ComandoDiConferma(str(conferma), "scrittura", cosa)
        sintesi += "Non l’ho ancora salvata. La salvo nel fascicolo? Dica «sì, salva»."
    elif bloccata:
        sintesi += ("Finché mancano questi dati il controllo di conformità del modello non mi permette di salvarla. "
                    "Può ripetermi la richiesta aggiungendo i dati, oppure completarla nel compilatore. Non ho salvato nulla.")
    else:
        sintesi += "Non ho salvato nulla: la trova in Lex AI per rivederla e salvarla."
    return sintesi, lex_parlato(sintesi, massimo=900), "Compilatore degli atti", conferma


def cliente_esatto(comando: str) -> str:
    """«al cliente Sara Spagnolo» → «al cliente Spagnolo Sara»: il nome come è scritto in anagrafica, se è uno solo."""
    from web import helpers
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import matches, norm

    m = _destinatario(comando)
    if not m or not db.allowed("clienti.leggi"):
        return comando
    parole = [w for w in norm(m[0]).split() if len(w) > 2 and w not in {"cliente", "signor", "signora", "dottor", "avvocato"}]
    if not parole:
        return comando
    try:
        candidati = [c for c in helpers.get_clienti().tutti() if matches(parole, c.nome_completo)]
    except Exception:  # anagrafica non leggibile: il comando resta com'è e Lex AI chiede il nome
        return comando
    if len(candidati) != 1:
        return comando
    return comando[:m[1]] + str(candidati[0].nome_completo).strip() + comando[m[2]:]


_ALLEGATO = re.compile(r"\b(?:con|allegando|allegandogli|allega(?:ndo)?)\s+(?:in allegato\s+)?(?:la|il|l['’]|lo|copia (?:della|del|dell['’]))\s*"
                       r"(procura(?: alle liti)?|mandato|atto|ricorso|sentenza|decreto|ordinanza|documento|preventivo|fattura|parcella|"
                       r"contratto|diffida|comparsa|citazione|verbale)\b", re.IGNORECASE)


def allegato_richiesto(richiesta: str) -> str:
    """«manda una email al cliente con la procura» → «procura»: il documento che l'avvocato vuole allegare."""
    prima_del_testo = re.split(r"\b(?:con oggetto|oggetto|testo|dicendo|scrivendo|per dire|che)\b", richiesta or "", maxsplit=1)[0]
    m = _ALLEGATO.search(prima_del_testo)
    return m[1].lower() if m else ""


def _non_allegato(documento: str) -> str:
    femminile = documento.startswith("procura") or documento.endswith(("a", "ione"))
    articolo = "L’" if documento[:1] in "aeiou" else ("La " if femminile else "Il ")
    return (f"{articolo}{documento} non l’ho {'allegata' if femminile else 'allegato'}: da qui non posso aggiungere allegati, "
            f"{'la' if femminile else 'lo'} alleghi nel compositore prima dell’invio. ")


def turno_messaggio(comando: str, stato: dict, aperto: str, richiesta: str = "") -> tuple[tuple[str, str, str, str], bool]:
    """((scritto, parlato, fonte, conferma), bozza pronta) per la bozza di un'email, di una PEC o di un messaggio.

    Senza un nome («al cliente») il destinatario è il cliente del fascicolo aperto (``lex/http_bozza_messaggio.py``).
    Il compositore non allega documenti da qui: se l'avvocato ne ha chiesto uno, lo si dice invece di tacerlo.
    """
    from web.services.lex_colloquio_operazioni import proposta
    from web.services.lex_colloquio_ponte import risposta_di_lex
    from web.services.lex_voce_naturale import lex_parlato, testo_pulito

    esito = risposta_di_lex(comando, stato, aperto)
    if esito is None or not esito[0]:
        testo = "In questo momento non riesco a preparare la bozza. Non ho inviato nulla."
        return (testo, testo, "Lex AI", ""), False
    grezzo, blocchi = esito
    scritto_proposta, parlato_proposta, conferma = proposta(blocchi)
    if conferma:
        return (scritto_proposta, lex_parlato(parlato_proposta, massimo=900), "Lex AI", conferma), False
    pronta = any("compositore" in str(v.get("label") or "").lower() or "/messaggi" in str(v.get("href") or "")
                 or "/email" in str(v.get("href") or "") for b in blocchi if isinstance(b, dict)
                 for v in (b.get("items") or b.get("actions") or []) if isinstance(v, dict))
    if not pronta:
        scritto = testo_pulito(grezzo)
        if scritto.startswith("Indica il cliente destinatario o il fascicolo"):
            scritto = ("Non ho una pratica aperta da cui prendere il cliente. A quale cliente la mando? "
                       "Mi dica nome e cognome oppure apra il fascicolo. Non ho preparato nulla.")
            return (scritto, scritto, "Lex AI", ""), False
        if mancante := re.match(r"Nell’anagrafica di (.+?) manca un (indirizzo|numero) valido per (.+?)\.", scritto):
            scritto = (f"Non posso prepararla: nella scheda di {mancante[1]} non c’è un {mancante[2]} valido per {mancante[3]}. "
                       "Lo aggiunga nell’anagrafica del cliente e me lo richieda. Non ho preparato nulla.")
            return (scritto, scritto, "Lex AI", ""), False
        if scritto.startswith("Il fascicolo non ha un cliente visibile collegato"):
            scritto = ("La pratica aperta non ha un cliente collegato in anagrafica, quindi non so a chi mandarla. "
                       "Mi dica nome e cognome del destinatario. Non ho preparato nulla.")
            return (scritto, scritto, "Lex AI", ""), False
        if scritto.startswith("Indica il nominativo completo"):
            scritto = ("In anagrafica non trovo un solo cliente con questo nome: possono essercene due uguali o nessuno. "
                       "Mi dice nome e cognome completi oppure il codice fiscale? Non ho preparato nulla.")
            return (scritto, scritto, "Lex AI", ""), False
        return (scritto, lex_parlato(grezzo, domanda=comando), "Lex AI", ""), False
    canale = re.search(r"bozza (pec|email|sms|whatsapp)", comando, re.IGNORECASE)
    canale = {"pec": "la PEC", "email": "l’email", "sms": "l’SMS", "whatsapp": "il messaggio WhatsApp"}[canale[1].lower()] if canale else "il messaggio"
    trovato = _destinatario(comando)
    destinatario = ["", trovato[0]] if trovato else None
    oggetto = re.search(r"oggetto “([^”]+)”", comando)
    testo = re.search(r"testo “([^”]+)”", comando)
    if not destinatario:
        nome = re.search(r"bozza per (.+?) con l’indirizzo", grezzo or "")
        destinatario = ["", nome[1]] if nome else None
    riletta = f"Ho preparato {canale}" + (f" per {destinatario[1]}" if destinatario else "") + ". "
    if oggetto:
        riletta += f"Oggetto: {oggetto[1]}. "
    if testo:
        riletta += f"Testo: {testo[1]}. "
    if allegato := allegato_richiesto(richiesta):
        riletta += _non_allegato(allegato)
    riletta += "È una bozza, non l’ho inviata: la trova nel compositore. Se vuole che la invii, dica «inviala»."
    return (riletta, lex_parlato(riletta, massimo=900), "Messaggi", ""), True
