"""Panoramica dello studio nel colloquio con Lex: le domande d'insieme che un avvocato fa al telefono.

«Quanti clienti abbiamo?», «che pratiche ho aperte?», «che pratiche ha Edilsud?» (e il seguito «e Laura
Bianchi?»), «ci sono documenti nel fascicolo?», «cosa ho in agenda domani?», «sono libero martedì
pomeriggio?», «quali sono perentorie?», «quanto abbiamo fatturato questo mese?», «ci sono fatture non
pagate?», «quante ore ho lavorato questa settimana?», «che attività ho fatto oggi?».

Sola lettura, con gli stessi permessi del colloquio (``lex_colloquio_fonti``): clienti.leggi,
fascicoli.leggi (con la visibilità per cliente e fascicolo), agenda, scadenziario, fatturazione.leggi; il
timesheet è sempre e solo quello dell'utente che parla. Ogni gestore restituisce (testo, fonte, contesto)
oppure None se la domanda non è sua.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from flask import g

from web import helpers
from web.services import lex_colloquio_fonti as db
from web.services.lex_colloquio_udienza import con_chi

_CHIUSI = {"DEFINITO", "ARCHIVIATO"}
_NUMERI = {1: "un", 2: "due", 3: "tre", 4: "quattro", 5: "cinque", 6: "sei", 7: "sette", 8: "otto", 9: "nove", 10: "dieci"}
_FASCE = {"mattina": (8, 13), "mattinata": (8, 13), "pomeriggio": (13, 19), "sera": (19, 22), "serata": (19, 22)}


def _norm(testo):
    from web.services.lex_colloquio_studio import norm

    return norm(testo)


def _quanti(n, singolare, plurale, femminile=False):
    if n == 1:
        return ("una " if femminile else "un ") + singolare
    return f"{_NUMERI.get(n, str(n))} {plurale}"


def _euro(valore):
    return f"{valore:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " euro"


def _oggi():
    return datetime.now(db.ROME).date()


def periodo(q, oggi, predefinito="oggi"):
    """(inizio, fine, etichetta) da «oggi», «ieri», «questa settimana», «questo mese», «quest'anno»…"""
    lunedi = oggi - timedelta(days=oggi.weekday())
    if re.search(r"\b(?:settimana scorsa|scorsa settimana)\b", q):
        return lunedi - timedelta(days=7), lunedi - timedelta(days=1), "la settimana scorsa"
    if "settimana" in q:
        return lunedi, lunedi + timedelta(days=6), "questa settimana"
    if re.search(r"\bmese scorso\b", q):
        fine = oggi.replace(day=1) - timedelta(days=1)
        return fine.replace(day=1), fine, "il mese scorso"
    if "mese" in q:
        prossimo = (oggi.replace(day=28) + timedelta(days=4)).replace(day=1)
        return oggi.replace(day=1), prossimo - timedelta(days=1), "questo mese"
    if re.search(r"\b(?:anno|quest anno)\b", q):
        return date(oggi.year, 1, 1), date(oggi.year, 12, 31), "quest’anno"
    if "ieri" in q:
        return oggi - timedelta(days=1), oggi - timedelta(days=1), "ieri"
    if predefinito == "oggi" or "oggi" in q:
        return oggi, oggi, "oggi"
    return None


# ------------------------------------------------------------------ clienti e pratiche
def _clienti_conteggio(q, state):
    if not re.search(r"\b(?:quanti clienti|numero (?:dei|di) clienti|quanti sono i clienti)\b", q):
        return None
    if not db.allowed("clienti.leggi"):
        raise PermissionError
    clienti = helpers.get_clienti().tutti()
    societa = sum(1 for c in clienti if str(getattr(c, "tipo", "")).endswith("GIURIDICA"))
    persone = len(clienti) - societa
    testo = f"In anagrafica ci sono {_quanti(len(clienti), 'cliente', 'clienti')}"
    if persone and societa:
        testo += (f": {_quanti(persone, 'persona fisica', 'persone fisiche', True)} e "
                  f"{_quanti(societa, 'società o ente', 'società o enti', True)}")
    return testo + ".", "Anagrafica", {}


def _etichetta(f):
    from web.services.lex_colloquio_studio import label, short

    return short(label(f), 110)


def _pratiche_aperte(q, state):
    if not re.search(r"\b(?:(?:che|quali|quante) pratiche (?:ho|abbiamo|ci sono)|pratiche (?:aperte|in corso|attive)|"
                     r"fascicoli (?:aperti|in corso|attivi)|quanti fascicoli)\b", q) or re.search(r"\bha\b", q):
        return None
    try:
        pratiche = [f for f in db.cases("") if str(getattr(f.stato, "value", f.stato)) not in _CHIUSI]
    except db.TooMany:
        return ("Le pratiche aperte sono più di cento: mi dica un cliente o un ufficio e le cerco per lei.",
                "Fascicoli", {"topic": "fascicoli"})
    if not pratiche:
        return "Non risultano pratiche aperte.", "Fascicoli", {}
    elenco = "; ".join(_etichetta(f) for f in pratiche[:3])
    resto = len(pratiche) - 3
    altre = "" if resto <= 0 else (" e un’altra" if resto == 1 else f" e altre {_NUMERI.get(resto, resto)}")
    return (f"Ha {_quanti(len(pratiche), 'pratica aperta', 'pratiche aperte', True)}: {elenco}{altre}.",
            "Fascicoli", {"topic": "fascicoli"})


def _clienti_per_nome(nome):
    parole = [w for w in _norm(nome).split() if len(w) > 2 and w not in {"cliente", "signor", "signora", "societa", "srl", "spa"}]
    if not parole or not db.allowed("clienti.leggi"):
        return []
    from web.services.lex_colloquio_studio import matches

    return [c for c in helpers.get_clienti().tutti() if matches(parole, c.nome_completo)]


def _pratiche_di(nome, state):
    clienti = _clienti_per_nome(nome)
    if not clienti:
        return None
    if len(clienti) > 1:
        nomi = ", ".join(c.nome_completo for c in clienti[:3])
        return f"Ho più clienti con questo nome: {nomi}. Quale intende?", "Anagrafica", {"seguito": "pratiche_cliente"}
    cliente = clienti[0]
    pratiche = db.cases("", client_id=cliente.id)
    if not pratiche:
        return (f"{cliente.nome_completo} non ha pratiche registrate.", "Fascicoli",
                {"seguito": "pratiche_cliente", "client": cliente.id})
    aperte = [f for f in pratiche if str(getattr(f.stato, "value", f.stato)) not in _CHIUSI]
    elenco = "; ".join(_etichetta(f) for f in (aperte or pratiche)[:3])
    stato = "aperte" if aperte else "registrate"
    n = len(aperte or pratiche)
    testo = (f"{cliente.nome_completo} ha {_quanti(n, 'pratica ' + stato[:-1] + 'a', 'pratiche ' + stato, True)}: "
             f"{elenco}.")
    contesto = {"seguito": "pratiche_cliente", "client": cliente.id}
    if n == 1:
        contesto["case"] = (aperte or pratiche)[0].id
    return testo, "Fascicoli", contesto


def _pratiche_cliente(q, state, question):
    m = re.search(r"\b(?:che|quali|quante) pratiche (?:ha|segue|ha in corso) (?:il cliente |la cliente |la societa )?(.+)$", q) \
        or re.search(r"\bpratiche (?:di|del|della|dello) (?:cliente )?(.+)$", q)
    if m:
        return _pratiche_di(m[1], state)
    seguito = re.fullmatch(r"(?:e|invece) (?:per |di |del |della )?(?:il cliente |la cliente )?(.+?)", q)
    if seguito and state.get("seguito") == "pratiche_cliente":
        return _pratiche_di(seguito[1], state)
    return None


def _documenti(q, state):
    if not re.search(r"\b(?:documenti|atti|allegati|carte)\b", q) or not re.search(
            r"\b(?:fascicolo|pratica|causa|ci sono|quanti|quali|che)\b", q):
        return None
    chiave = state.get("case") or (state.get("udienza") or {}).get("case") or state.get("ultimo_fascicolo")
    if not chiave or re.search(r"\b(?:rg|ruolo)\b|\d", q):
        return None
    pratica = db.case_by_id(chiave)
    if pratica is None:
        return None
    documenti = list(getattr(pratica, "documenti", []) or [])
    if not documenti:
        return (f"Nel fascicolo {_etichetta(pratica)} non ci sono ancora documenti.", "Fascicolo",
                {"case": pratica.id})
    recenti = sorted(documenti, key=lambda d: str(getattr(d, "data_caricamento", "") or getattr(d, "data", "")),
                     reverse=True)[:3]
    # Gli stessi nomi della sezione Documenti del fascicolo: il documento non ha un campo «titolo».
    try:
        from web.services.lex_lettura_atti import nomi_visibili

        visibili = nomi_visibili(pratica)
    except Exception:  # i nomi sono un aiuto: senza, resta il nome del file
        visibili = {}
    nomi = "; ".join(str(visibili.get(id(d)) or getattr(d, "nome", "") or getattr(d, "nome_file", "")
                         or "documento senza nome") for d in recenti)
    return (f"Nel fascicolo ci sono {_quanti(len(documenti), 'documento', 'documenti')}. I più recenti: {nomi}.",
            "Fascicolo", {"case": pratica.id})


_RUOLI = [("avvocato_controparte", r"avvocato (?:di |della )?controparte|difensore (?:di |della )?controparte|legale (?:avversario|di controparte)|difensore avversario",
            "il difensore di controparte"),
           ("ctu", r"ctu|consulente tecnico (?:d ufficio)?|perito", "il consulente tecnico d’ufficio"),
           ("ctp", r"ctp|consulente di parte", "il nostro consulente di parte"),
           ("cancelliere", r"cancelliere", "il cancelliere"),
           ("istruttore_pm_gip", r"pubblico ministero|pm|gip|istruttore", "il magistrato indicato")]


def _parti(q, state):
    """Parti e soggetti del processo dal fascicolo di cui si parla (attore, convenuto, difensori, ausiliari)."""
    tutte = re.search(r"\b(?:chi sono le|quali sono le|mi dica le|dimmi le) parti\b|\bparti (?:processuali|della causa|del giudizio)", q)
    ruolo = next((r for r in _RUOLI if re.search(rf"\bchi (?:e|è) (?:il |l |lo )?(?:{r[1]})\b", q)), None)
    if not (tutte or ruolo):
        return None
    chiave = state.get("case") or (state.get("udienza") or {}).get("case") or state.get("ultimo_fascicolo")
    pratica = db.case_by_id(chiave) if chiave else None
    if pratica is None:
        return "Di quale pratica parliamo? Mi dica il cliente o il numero di ruolo.", "Fascicoli", {}
    if ruolo:
        valore = str(getattr(pratica, ruolo[0], "") or "").strip()
        if not valore:
            return f"Nel fascicolo non è indicato {ruolo[2]}.", "Fascicolo", {"case": pratica.id}
        return f"{ruolo[2][:1].upper() + ruolo[2][1:]} è {valore}.", "Fascicolo", {"case": pratica.id}
    righe = []
    if pratica.nome_cliente:
        righe.append(f"assistiamo {pratica.nome_cliente}")
    if pratica.controparte:
        righe.append(f"la controparte è {pratica.controparte}"
                     + (f", difesa da {pratica.avvocato_controparte}" if pratica.avvocato_controparte else ""))
    if pratica.giudice:
        righe.append(f"il giudice è {pratica.giudice}")
    if pratica.ctu:
        righe.append(f"il consulente d’ufficio è {pratica.ctu}")
    if not righe:
        return "Nel fascicolo le parti non sono ancora indicate.", "Fascicolo", {"case": pratica.id}
    testo = "; ".join(righe)
    return f"Nella causa {_etichetta(pratica)}: {testo}.", "Fascicolo", {"case": pratica.id}


# ------------------------------------------------------------------ agenda e scadenze
_GIORNO = r"(?:oggi|domani|dopodomani|lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica|\d{1,2} \w+)"


def _scadenze_nel_periodo(inizio, fine) -> bool:
    if not db.allowed("scadenziario.leggi"):
        return False
    return any(True for _ in db.deadlines(inizio, fine, "", ""))


def _agenda(q, state):
    from web.services.lex_colloquio_studio import LIBERO_DETTO

    libero = re.search(rf"\b(?:{LIBERO_DETTO}|ho qualcosa)\b", q)
    agenda = re.search(r"\b(?:cosa|che cosa|che) (?:ho|c e|abbiamo) (?:in agenda|da fare|oggi|domani|dopodomani|"
                       r"lunedi|martedi|mercoledi|giovedi|venerdi|sabato|domenica)\b|\bin agenda\b|\bimpegni\b", q)
    if not (libero or agenda) or re.search(r"\b(?:udienz\w*|scadenz\w*|appuntament\w*)\b", q):
        return None
    if not re.search(_GIORNO, q) and not re.search(r"\bsettimana\b", q):
        return None
    if not libero:
        # «Che impegni ho…», «cosa ho in agenda…»: risponde il colloquio con udienze, appuntamenti e scadenze insieme
        # (24/12/2026: qui si contavano solo udienze e appuntamenti e tre scadenze perentorie diventavano «nessun impegno»).
        return None
    if not db.allowed("agenda.leggi"):
        # Senza il permesso dell'agenda risponde il colloquio, che dice cosa si può leggere (revisione 25/12/2026).
        return None
    from web.services.lex_colloquio_studio import Clarify, period

    try:
        inizio, fine = period(q, _oggi(), "appuntamenti")
    except Clarify as exc:
        return str(exc), "Agenda", {}
    eventi = sorted(list(db.appointments(inizio, fine, True)) + list(db.appointments(inizio, fine, False)),
                    key=lambda e: e.data_ora_dt)
    fascia = next((f for f in _FASCE if re.search(rf"\b{f}\b", q)), "")
    if fascia:
        da, a = _FASCE[fascia]
        eventi = [e for e in eventi if da <= e.data_ora_dt.hour < a]
    oggi = _oggi()
    quando = ("oggi" if inizio == oggi else "domani" if inizio == oggi + timedelta(days=1)
              else "il " + inizio.strftime("%d/%m/%Y")) if inizio == fine else f"dal {inizio:%d/%m/%Y} al {fine:%d/%m/%Y}"
    momento = f" {fascia}" if fascia else ""
    if libero:
        if not fascia and _scadenze_nel_periodo(inizio, fine):
            # Una persona non dice «è libero» se quel giorno scade un termine: con scadenze nel periodo risponde il
            # colloquio, con udienze, appuntamenti e scadenze insieme (prova a voce del 24/12/2026).
            return None
        # «Sono libero?» e «ho impegni?» chiedono la stessa cosa con il sì e il no rovesciati.
        chiede_impegni = re.search(r"\b(?:ho qualcosa|ho impegni|abbiamo impegni|sono impegnat[oa]|siamo impegnati)\b", q)
        if not eventi:
            # L'argomento resta «impegni»: «e la prossima settimana?» legge di nuovo agenda e scadenziario insieme.
            # «Né scadenze» solo a chi può leggere lo scadenziario: per gli altri non è stato guardato.
            fonti = "né scadenze" if not fascia and db.allowed("scadenziario.leggi") else ""
            return (f"{'No' if chiede_impegni else 'Sì'}, {quando}{momento} non ha impegni in agenda{' ' + fonti if fonti else ''}.",
                    "Agenda e scadenziario" if fonti else "Agenda", {"topic": "impegni"})
        primo = eventi[0]
        return (f"{'Sì' if chiede_impegni else 'No'}, {quando}{momento} ha {_quanti(len(eventi), 'impegno', 'impegni')}: "
                f"{_voce_evento(primo, inizio != fine)}" + (" e altri." if len(eventi) > 1 else "."), "Agenda",
                {"topic": "impegni"})
    if not eventi:
        return f"{quando[:1].upper() + quando[1:]}{momento} non ha impegni in agenda.", "Agenda", {"topic": "appuntamenti"}
    righe = "; ".join(_voce_evento(e, inizio != fine) for e in eventi[:4])
    altri = f"; e altri {len(eventi) - 4}" if len(eventi) > 4 else ""
    return (f"{quando[:1].upper() + quando[1:]}{momento} ha {_quanti(len(eventi), 'impegno', 'impegni')}: {righe}{altri}.",
            "Agenda", {"topic": "appuntamenti"})


def _voce_evento(evento, con_giorno):
    from web.services.lex_colloquio_studio import short

    quando = evento.data_ora_dt.strftime("%d/%m/%Y alle %H:%M" if con_giorno else "alle %H:%M")
    luogo = short(getattr(evento, "luogo", "") or getattr(evento, "tribunale", ""), 60)
    titolo = short(evento.titolo, 80)
    titolo = titolo[:1].lower() + titolo[1:] if titolo[:1].isupper() and not titolo[:2].isupper() else titolo
    testo = titolo + (f", {luogo}" if luogo and luogo.lower() not in titolo.lower() else "")
    # Anche qui per chi è: «alle 09:30 udienza, Tribunale di Bari, per Mario Rossi» (richiesta del 27/12/2026).
    return f"{quando} {con_chi(testo, evento)}"


def _perentorie(q, state):
    if not re.search(r"\b(?:quali|quante|ci sono|che) (?:\w+ )?(?:sono )?perentori\w*|\bperentori\w* (?:quali|ci sono)", q):
        return None
    if not db.allowed("scadenziario.leggi"):
        raise PermissionError
    oggi = _oggi()
    voci = sorted((due, s) for due, s in db.deadlines(oggi - timedelta(days=30), oggi + timedelta(days=90), "", "")
                  if s.perentorio)
    if not voci:
        return "Nei prossimi tre mesi non ha scadenze perentorie aperte.", "Scadenziario", {"topic": "scadenze"}
    elenco = "; ".join(f"{s.titolo.strip()}, il {due:%d/%m/%Y}" for due, s in voci[:4])
    return (f"Le scadenze perentorie aperte sono {_NUMERI.get(len(voci), len(voci)) if len(voci) > 1 else 'una'}: {elenco}.",
            "Scadenziario", {"topic": "scadenze"})


# ------------------------------------------------------------------ economia e tempi
def _parcelle_visibili():
    if not db.allowed("fatturazione.leggi"):
        raise PermissionError
    return helpers.get_fatturazione().tutte()


def _fatturato(q, state):
    if not re.search(r"\b(?:quanto (?:abbiamo|ho|hai) fatturato|fatturato|quanto (?:abbiamo|ho) emesso|fatture emesse)\b", q) \
            or re.search(r"\b(?:non pagat|da incassare|insolut|scadut)\w*", q):
        return None
    inizio, fine, etichetta = periodo(q, _oggi(), "mese") or (None, None, "")
    if inizio is None:
        inizio, fine, etichetta = periodo("questo mese", _oggi())
    emesse = [p for p in _parcelle_visibili() if str(getattr(p.stato, "value", p.stato)) in {"EMESSA", "PAGATA", "SCADUTA"}
              and inizio.isoformat() <= str(p.data_emissione)[:10] <= fine.isoformat()]
    if not emesse:
        return f"{etichetta[:1].upper() + etichetta[1:]} non risultano fatture emesse.", "Fatturazione", {}
    totale = sum(p.totale for p in emesse)
    incassato = sum(p.totale for p in emesse if str(getattr(p.stato, "value", p.stato)) == "PAGATA")
    return (f"{etichetta[:1].upper() + etichetta[1:]} ha emesso {_quanti(len(emesse), 'fattura', 'fatture', True)} "
            f"per {_euro(totale)}; " + (f"di cui già incassati {_euro(incassato)}." if incassato
                                       else "nessuna è ancora stata incassata."), "Fatturazione", {})


def _insoluti(q, state):
    if not re.search(r"\b(?:fatture (?:non pagate|da incassare|insolute|scadute|aperte)|non (?:ci )?(?:hanno|ha) pagato|"
                     r"chi (?:non )?(?:ci )?deve pagare|crediti (?:aperti|da incassare)|da incassare)\b", q):
        return None
    aperte = [p for p in _parcelle_visibili() if str(getattr(p.stato, "value", p.stato)) in {"EMESSA", "SCADUTA"}]
    if not aperte:
        return "Non ci sono fatture da incassare.", "Fatturazione", {}
    clienti = helpers.get_clienti()
    vecchia = min(aperte, key=lambda p: str(p.data_scadenza or p.data_emissione))
    cliente = getattr(clienti.get(vecchia.id_cliente), "nome_completo", "") if vecchia.id_cliente else ""
    scadenza = str(vecchia.data_scadenza or "")[:10]
    dettaglio = f"La più vecchia è la numero {vecchia.numero}" + (f" di {cliente}" if cliente else "")
    if scadenza:
        dettaglio += f", scadenza il {scadenza[8:10]}/{scadenza[5:7]}/{scadenza[:4]}"
    return (f"Ci sono {_quanti(len(aperte), 'fattura', 'fatture', True)} da incassare per "
            f"{_euro(sum(p.totale for p in aperte))}. {dettaglio}.", "Fatturazione", {})


def _mie_voci_timesheet(inizio, fine):
    utente = g.get("utente_corrente")
    username = str(getattr(utente, "username", "") or "")
    return [v for v in helpers.get_timesheet().tutte()
            if (v.username == username or v.id_utente == str(getattr(utente, "id", "")))
            and inizio.isoformat() <= str(v.data_attivita)[:10] <= fine.isoformat()]


def _ore(q, state):
    if not re.search(r"\b(?:quante ore|ore (?:lavorate|registrate|fatte)|quanto (?:ho|abbiamo) lavorato|timesheet)\b", q):
        return None
    inizio, fine, etichetta = periodo(q, _oggi(), "settimana") or periodo("questa settimana", _oggi())
    voci = _mie_voci_timesheet(inizio, fine)
    minuti = sum(int(v.minuti or 0) for v in voci)
    if not minuti:
        return f"{etichetta[:1].upper() + etichetta[1:]} non ha ore registrate.", "Timesheet", {}
    ore, resto = divmod(minuti, 60)
    durata = f"{ore} ore" + (f" e {resto} minuti" if resto else "")
    fatturabili = sum(int(v.minuti or 0) for v in voci if v.fatturabile)
    if fatturabili == minuti:
        return f"{etichetta[:1].upper() + etichetta[1:]} ha registrato {durata}, tutte fatturabili.", "Timesheet", {}
    return (f"{etichetta[:1].upper() + etichetta[1:]} ha registrato {durata}, di cui "
            f"{fatturabili // 60} ore{f' e {fatturabili % 60} minuti' if fatturabili % 60 else ''} fatturabili.",
            "Timesheet", {})


def _attivita(q, state):
    if not re.search(r"\b(?:che|quali) attivit\w* (?:ho|abbiamo) (?:fatto|svolto|registrato)\b|\bcosa ho fatto (?:oggi|ieri)\b", q):
        return None
    inizio, fine, etichetta = periodo(q, _oggi())
    voci = _mie_voci_timesheet(inizio, fine)
    if not voci:
        return f"{etichetta[:1].upper() + etichetta[1:]} non ha attività registrate.", "Timesheet", {}
    elenco = "; ".join(f"{v.descrizione.strip() or 'attività'} ({int(v.minuti or 0)} minuti)" for v in voci[:4])
    return (f"{etichetta[:1].upper() + etichetta[1:]} ha registrato {_quanti(len(voci), 'attività', 'attività', True)}: "
            f"{elenco}.", "Timesheet", {})


# ------------------------------------------------------------------ depositi telematici (D.M. 44/2011, flusso PCT)
def _depositi(q, state):
    if not re.search(r"\b(?:che|quali|quanti) depositi|\b(?:ultim\w* (?:busta|deposito)|stato (?:dei|del) deposit\w*|"
                     r"(?:e|sono) stat\w* accettat\w*|esito (?:del|dei) deposit\w*)\b", q):
        return None
    from pct.practice_engine.fase_deposito import deposito_reale

    chiave = state.get("case") or state.get("ultimo_fascicolo")
    try:
        pratiche = [db.case_by_id(chiave)] if chiave and re.search(r"\b(?:busta|questa|pratica|fascicolo)\b", q) else db.cases("")
    except db.TooMany:
        return "Mi dica di quale pratica e le leggo lo stato del deposito.", "Depositi", {}
    depositi = []
    for pratica in filter(None, pratiche):
        reale = deposito_reale(pratica)
        if reale.presente:
            depositi.append((reale.data, pratica, reale))
    if not depositi:
        dove = f"nel fascicolo {_etichetta(pratiche[0])}" if len(pratiche) == 1 and pratiche[0] else "nelle pratiche che vedo"
        return f"Non risultano depositi telematici {dove}.", "Depositi", {}
    depositi.sort(key=lambda voce: voce[0], reverse=True)
    data, pratica, reale = depositi[0]
    atto = reale.tipo_atto or "atto"
    giorno = f" del {data[8:10]}/{data[5:7]}/{data[:4]}" if len(data) >= 10 else ""
    testo = f"L’ultimo deposito{giorno} è {atto} per {_etichetta(pratica)}: stato {reale.etichetta.lower()}."
    if len(depositi) > 1:
        testo = f"Risultano {_quanti(len(depositi), 'pratica', 'pratiche', True)} con depositi. " + testo
    return testo, "Depositi", {"case": pratica.id}


# ------------------------------------------------------------------ modelli di atto e preventivi
def _modelli(q, state, question):
    m = re.search(r"\b(?:che|quali) (?:modelli|schemi|template|formulari)(?: di atto| di atti)? (?:abbiamo|ho|ci sono|esistono)"
                  r"(?: (?:per|sul|sulla|sui|sulle|di|del|della) (.+))?$|\bc e un (?:modello|template) (?:per|di) (.+)$", q)
    if not m:
        return None
    if not db.allowed("fascicoli.leggi"):
        raise PermissionError
    from flask import current_app
    from pct.template_atti import GestioneTemplateAtti

    tema = (m[1] or m[2] or "").strip()
    percorso = str((getattr(g, "data_paths", {}) or {}).get("TEMPLATE_ATTI_DB") or current_app.config.get("TEMPLATE_ATTI_DB") or "")
    gestore = GestioneTemplateAtti(percorso or "./template_atti/templates.json")
    if not tema:
        return (f"Nel catalogo ci sono {len(gestore.tutti())} modelli di atto. Mi dica la materia o l’atto e le "
                "indico i più adatti.", "Modelli di atto", {})
    scelta = gestore.select_best_templates(tema, limit=3)
    modelli = [x for x in [scelta.get("best_template")] + list(scelta.get("alternatives") or []) if x]
    titoli = [str(x.get("titolo") or x.get("title") or "").strip() for x in modelli]
    titoli = [t for t in dict.fromkeys(titoli) if t][:3]
    if not titoli:
        return f"Non ho un modello per {tema}. Posso cercare fra le altre materie se me la descrive meglio.", "Modelli di atto", {}
    return (f"Per {tema} il modello più adatto è «{titoli[0]}»" +
            (f"; in alternativa {' e '.join('«' + t + '»' for t in titoli[1:])}" if len(titoli) > 1 else "") +
            ". Lo trova nei Modelli di atto, già collegato ai dati del fascicolo.", "Modelli di atto", {})


def _preventivi(q, state):
    if not re.search(r"\b(?:che|quali|quanti) preventivi|\bpreventivi (?:in attesa|aperti|inviati|accettati|da inviare)|"
                     r"\b(?:e|è) stato accettato (?:il )?preventivo", q):
        return None
    if not db.allowed("fatturazione.leggi"):
        raise PermissionError
    tutti = helpers.get_preventivi_readonly().tutti_preventivi()
    stato = lambda p: str(getattr(p.stato, "value", p.stato))
    attesa = [p for p in tutti if stato(p) in {"INVIATO", "APERTO", "VERIFICATO", "GENERATO"}]
    accettati = [p for p in tutti if stato(p) in {"ACCETTATO", "CONVERTITO"}]
    if not tutti:
        return "Non ci sono preventivi registrati.", "Preventivi", {}
    testo = (f"Ha {_quanti(len(tutti), 'preventivo', 'preventivi')}: {_quanti(len(attesa), 'in attesa', 'in attesa')} "
             f"di risposta del cliente e {_quanti(len(accettati), 'accettato', 'accettati')}.")
    if attesa:
        clienti = helpers.get_clienti()
        p = attesa[0]
        nome = getattr(clienti.get(p.id_cliente), "nome_completo", "") if db.allowed("clienti.leggi") else ""
        testo += f" Il più recente in attesa è il numero {p.numero}" + (f" per {nome}" if nome else "") + \
            (f", «{p.oggetto.strip()}»." if p.oggetto.strip() else ".")
    return testo, "Preventivi", {}


# ------------------------------------------------------------------ costi della mediazione (D.M. 150/2023, artt. 28, 30, 31)
def _mediazione(q, state):
    if not re.search(r"\bmediazion\w*", q) or not re.search(
            r"\b(?:quanto costa|costo|costi|spese|indennit\w*|quanto si paga|quanto (?:paga|pagano|paghiamo))\b", q):
        return None
    from pct.mediazione_dm150 import (ESITO_PRIMO_INCONTRO_SENZA_ACCORDO, ESITO_SUCCESSIVI_CON_ACCORDO,
                                      REGIME_OBBLIGATORIA, REGIME_VOLONTARIA, calcola_costi_mediazione_dm150)
    from web.services.lex_colloquio_operazioni import _valore

    valore = _valore(q)
    indeterminabile = bool(re.search(r"\bindeterminabil\w*", q))
    if not valore and not indeterminabile:
        return "Qual è il valore della lite? Le dico subito le spese dell’organismo di mediazione.", "Mediazione", {}
    obbligatoria = bool(re.search(r"\b(?:obbligatori\w*|demandat\w*|condizione di procedibilita)\b", q))
    volontaria = bool(re.search(r"\bvolontari\w*\b", q))
    regime = REGIME_OBBLIGATORIA if obbligatoria and not volontaria else REGIME_VOLONTARIA
    primo = calcola_costi_mediazione_dm150(valore or 0, regime=regime, esito=ESITO_PRIMO_INCONTRO_SENZA_ACCORDO,
                                           indeterminabile=indeterminabile)
    pieno = calcola_costi_mediazione_dm150(valore or 0, regime=regime, esito=ESITO_SUCCESSIVI_CON_ACCORDO,
                                           indeterminabile=indeterminabile)
    tipo = "obbligatoria o demandata dal giudice" if regime == REGIME_OBBLIGATORIA else "volontaria"
    oggetto = "di valore indeterminabile" if indeterminabile else f"da {_euro(valore)}"
    testo = (f"Per una mediazione {tipo} {oggetto}, nello scaglione {primo.scaglione.replace('€ ', '').lower()} euro, ogni parte versa "
             f"all’organismo {_euro(primo.spese_avvio)} di spese di avvio e {_euro(primo.spese_mediazione_primo_incontro)} "
             f"per il primo incontro: {_euro(primo.totale_organismo)} se finisce lì senza accordo. Nel caso più oneroso, con "
             f"più incontri e l’accordo raggiunto, si arriva a {_euro(pieno.totale_organismo)}. Sono importi oltre IVA, secondo gli "
             f"articoli 28, 30 e 31 del decreto ministeriale 150 del 2023.")
    if regime == REGIME_VOLONTARIA and not volontaria:
        testo += " Se la mediazione è obbligatoria, gli importi sono ridotti di un quinto."
    return testo, "Mediazione D.M. 150/2023", {}


def panoramica(question, state):
    """Risposta a una domanda d'insieme sullo studio, oppure None."""
    q = _norm(question)
    for gestore in (_clienti_conteggio, _pratiche_aperte, lambda q, s: _pratiche_cliente(q, s, question), _documenti,
                    _parti, _mediazione, lambda q, s: _modelli(q, s, question), _preventivi, _agenda, _perentorie, _depositi, _fatturato, _insoluti, _ore, _attivita):
        risposta = gestore(q, state)
        if risposta is not None:
            return risposta
    return None
