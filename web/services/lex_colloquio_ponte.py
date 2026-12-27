"""Ponte tra il colloquio vocale e il motore completo di Lex AI.

Il colloquio (``lex_colloquio_studio``) risponde da sé, in sola lettura, su agenda, udienze, PEC,
scadenze, depositi, fascicoli, clienti e atti. Tutto il resto del gestionale lo conosce Lex AI
(``/api/assistente/chat``): quando il colloquio non riconosce l'argomento, la domanda passa a Lex AI
con lo stesso utente, lo stesso studio, gli stessi permessi, le stesse guardie anti-invenzione e gli
stessi limiti di tempo della chat (``lex.limite_tempo.con_limite``). Le operazioni che modificano
dati restano soggette alle conferme esplicite del motore di Lex AI: il ponte non ne aggiunge né
ne toglie.

Base normativa: nessuna funzione nuova; il ponte espone a voce le funzioni già governate di Lex
(principio delle fonti certe, ``lex/guards``).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from flask import current_app, g, has_request_context

from web.services.lex_voce_naturale import lex_parlato, testo_pulito

STORIA_TURNI = 3
STORIA_CARATTERI = 220
RISPOSTA_SCRITTA_MASSIMA = 1400
_servizio = None


class Parlato(str):
    """Risposta detta a voce con il seguito non ancora letto (``lex_parlato(resto=[])``), da offrire all'avvocato."""

    resto: str = ""

    def __new__(cls, detto: str, resto: str = ""):
        oggetto = super().__new__(cls, detto)
        oggetto.resto = resto
        return oggetto


def attivo() -> bool:
    """Il ponte è spento nei test unitari del colloquio, che verificano le sue risposte da sole."""
    if not has_request_context():
        return False
    valore = current_app.config.get("LEX_COLLOQUIO_PONTE_LEX_AI")
    return bool(valore) if valore is not None else not current_app.testing


def _lex():
    global _servizio
    if _servizio is None:
        from lex.runtime_dependencies import build_runtime_lex_dependencies
        from lex.service import LexService

        _servizio = LexService(dependency_factory=build_runtime_lex_dependencies)
    return _servizio


def aggiorna_storia(stato: dict[str, Any], domanda: str, risposta: str) -> None:
    """Ultimi turni del colloquio, brevi, nel contesto firmato: servono a Lex AI per i seguiti («e domani?»)."""
    storia = list(stato.get("storia") or [])[-(STORIA_TURNI - 1):]
    storia.append([domanda[:STORIA_CARATTERI], risposta[:STORIA_CARATTERI]])
    stato["storia"] = storia


def _messaggi(storia: list, domanda: str) -> list[dict[str, str]]:
    messaggi: list[dict[str, str]] = []
    for turno in storia[-STORIA_TURNI:]:
        if isinstance(turno, (list, tuple)) and len(turno) == 2:
            messaggi += [{"role": "user", "content": str(turno[0])}, {"role": "assistant", "content": str(turno[1])}]
    return messaggi + [{"role": "user", "content": domanda}]


def leggi_risposta(corpo: str) -> str:
    """Testo finale di una risposta della chat di Lex (flusso SSE o JSON)."""
    return leggi_risposta_completa(corpo)[0]


def _blocchi(payload) -> list:
    unificata = payload.get("lex_unified_chat") if isinstance(payload, dict) else None
    blocchi = unificata.get("renderer_blocks") if isinstance(unificata, dict) else None
    return blocchi if isinstance(blocchi, list) else []


def leggi_risposta_completa(corpo: str) -> tuple[str, list]:
    """(testo finale, blocchi strutturati della risposta: schede e azioni da confermare)."""
    corpo = corpo or ""
    if "data:" not in corpo:
        try:
            dati = json.loads(corpo)
        except ValueError:
            return "", []
        if not isinstance(dati, dict):
            return "", []
        return str(dati.get("answer") or dati.get("risposta") or ""), _blocchi(dati)
    testo, finale, blocchi = "", "", []
    for riga in corpo.splitlines():
        if not riga.startswith("data: "):
            continue
        grezzo = riga[6:].strip()
        if grezzo == "[DONE]":
            continue
        try:
            dato = json.loads(grezzo)
        except ValueError:
            continue
        if not isinstance(dato, dict):
            continue
        if dato.get("token"):
            testo += str(dato["token"])
        elif isinstance(dato.get("payload"), dict) and dato["payload"].get("answer"):
            finale = str(dato["payload"]["answer"])
            blocchi = _blocchi(dato["payload"]) or blocchi
        elif dato.get("errore"):
            finale = finale or "Non sono riuscito a completare la richiesta: " + str(dato["errore"])
    return finale or testo, blocchi


_UDIENZA_DEL_GIORNO = re.compile(r"\budienz\w* (?:di |del |per )?(oggi|domani|dopodomani|lunedi|martedi|mercoledi|giovedi|"
                                 r"venerdi|sabato|domenica)\b")


def fascicolo_della_domanda(domanda: str, stato: dict[str, Any]) -> str:
    """Il fascicolo di cui si parla: quello del contesto, dell'udienza appena citata o dell'unica udienza del giorno detto."""
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import norm, period

    if stato.get("case"):
        return str(stato["case"])
    udienza = stato.get("udienza")
    if isinstance(udienza, dict) and udienza.get("case"):
        return str(udienza["case"])
    giorno = _UDIENZA_DEL_GIORNO.search(norm(domanda))
    if not giorno or not db.allowed("agenda.leggi"):
        return ""
    try:
        inizio, fine = period(giorno[1], datetime.now(db.ROME).date(), "udienze")
        udienze = [u for u in db.appointments(inizio, fine, True) if getattr(u, "id_fascicolo", "")]
    except Exception:  # agenda non leggibile: si chiede a Lex AI senza fascicolo
        return ""
    fascicoli = {u.id_fascicolo for u in udienze}
    return fascicoli.pop() if len(fascicoli) == 1 else ""


_IMPERSONALE = {"notifico": "si notifica", "deposito": "si deposita", "calcolo": "si calcola", "propongo": "si propone",
                "impugno": "si impugna", "iscrivo": "si iscrive", "nomino": "si nomina", "redigo": "si redige",
                "faccio": "si fa", "chiedo": "si chiede", "introduco": "si introduce"}


def forma_impersonale(domanda: str) -> str:
    """«Come notifico un atto via PEC?» → «Come si notifica un atto via PEC?»: Lex AI riconosce la procedura, non chi la fa."""
    return re.sub(r"\b([Cc]ome) (?:lo |la |li )?(" + "|".join(_IMPERSONALE) + r")\b",
                  lambda m: f"{m[1]} {_IMPERSONALE[m[2]]}", domanda)


def risposta_di_lex(domanda: str, stato: dict[str, Any], aperto: str = "") -> tuple[str, list] | None:
    """(testo grezzo, blocchi) della risposta di Lex AI alla domanda; None se il motore non ha risposto."""
    from lex.limite_tempo import con_limite, limita_cronologia_chat

    utente, studio = g.get("utente_corrente"), g.get("studio_corrente")
    aperto = aperto or fascicolo_della_domanda(domanda, stato)
    dati = limita_cronologia_chat({
        "question": domanda,
        "messages": _messaggi(stato.get("storia") or [], domanda),
        "session_id": "colloquio-" + str(getattr(utente, "id", "") or ""),
        "fascicolo_id": aperto or str(stato.get("case") or ""),
        "context_label": "Colloquio vocale",
        "page_context": "colloquio vocale",
        "mode": "general",
        "page_section": "colloquio vocale",
    })
    chiave = str(getattr(utente, "id", "") or "colloquio")
    from lex.harness import in_chiamata

    g.lex_voce = True  # colloquio vocale: modello della voce, se configurato (24/12/2026)
    in_chiamata.scade()
    try:
        risposta = con_limite(lambda: _lex().chat(user=utente, studio=studio, data=dati), chiave=chiave, dati=dati,
                              secondi=in_chiamata.limite() + 5)
    except Exception as exc:  # guardie di Lex, permessi o motore non disponibile: mai un errore tecnico a voce
        current_app.logger.warning("Ponte del colloquio verso Lex AI non riuscito (%s)", type(exc).__name__)
        return None
    corpo = risposta.get_data(as_text=True) if hasattr(risposta, "get_data") else str(risposta or "")
    grezzo, blocchi = leggi_risposta_completa(corpo)
    return grezzo.strip(), blocchi


_CHIEDE_LA_MATERIA = re.compile(r"non dice se il procedimento è (?:civile|penale)|Intende (?:il )?(?:procedimento|processo) "
                                r"(?:civile|penale|amministrativo|tributario) o (?:il )?(?:procedimento|processo) "
                                r"(?:civile|penale|amministrativo|tributario)", re.IGNORECASE)


def _con_la_materia_della_pratica(domanda: str, grezzo: str, stato: dict[str, Any], aperto: str) -> tuple[str, list] | None:
    """Se Lex AI chiede «civile o penale?» e la chiamata è dentro una pratica, vale la materia della pratica.

    Chiedere è l'ultima risorsa: la domanda viene riproposta con la materia che il fascicolo dichiara (tipo di
    procedimento, area, ufficio). Se il fascicolo non lo dice con sicurezza, resta la domanda di Lex AI.
    """
    if not _CHIEDE_LA_MATERIA.search(grezzo or ""):
        return None
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_segretaria_documenti import materia_del_fascicolo

    chiave = aperto or fascicolo_della_domanda(domanda, stato)
    try:
        materia = materia_del_fascicolo(db.case_by_id(chiave)) if chiave else ""
    except Exception:  # fascicolo non leggibile: si lascia la domanda di chiarimento
        materia = ""
    if not materia:
        return None
    seconda = risposta_di_lex(f"{domanda.rstrip(' ?.!')} nel procedimento {materia}?", stato, aperto)
    if not seconda or not seconda[0] or _CHIEDE_LA_MATERIA.search(seconda[0]):
        return None
    return f"Per questa pratica, che è un procedimento {materia}: {seconda[0]}", seconda[1]


def chiedi_a_lex(domanda: str, stato: dict[str, Any], aperto: str = "") -> tuple[str, str, str, str]:
    """Pone la domanda a Lex AI. Restituisce (testo scritto, testo parlato, fonte, comando di conferma in attesa)."""
    domanda = forma_impersonale(domanda)
    esito = risposta_di_lex(domanda, stato, aperto)
    if esito is None:
        testo = ("Su questo non riesco a darle adesso una risposta verificata. "
                 "Può riformularla o aprire Lex AI per vedere i dettagli?")
        return testo, testo, "Lex AI", ""
    grezzo, blocchi = esito
    if not grezzo:
        testo = "Non sono riuscito a ottenere una risposta. Può riformulare la domanda?"
        return testo, testo, "", ""
    if precisata := _con_la_materia_della_pratica(domanda, grezzo, stato, aperto):
        grezzo, blocchi = precisata
    from web.services.lex_colloquio_operazioni import proposta

    scritto_proposta, parlato_proposta, conferma = proposta(blocchi)
    if conferma:
        return scritto_proposta, lex_parlato(parlato_proposta), "Lex AI", conferma
    scritto = testo_pulito(grezzo)
    from web.services.lex_colloquio_operazioni import risultato

    scritto_risultato, parlato_risultato = risultato(blocchi)
    if scritto_risultato:
        scritto = f"{scritto} {scritto_risultato}".strip()
        if parlato_risultato:
            return scritto, lex_parlato(parlato_risultato, massimo=600), "Lex AI", ""
    from web.services.lex_voce_naturale import _predeposito_parlato

    if controlli := _predeposito_parlato(scritto):
        return scritto, controlli, "Lex AI", ""
    if len(scritto) > RISPOSTA_SCRITTA_MASSIMA:
        scritto = scritto[:RISPOSTA_SCRITTA_MASSIMA].rsplit(" ", 1)[0] + "… (risposta completa in Lex AI)"
    resto: list[str] = []
    parlato = lex_parlato(grezzo, domanda=domanda, resto=resto)
    return scritto, Parlato(parlato, " ".join(resto)), "Lex AI", ""
