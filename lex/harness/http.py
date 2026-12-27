"""Ingresso HTTP dell'harness: la domanda giuridica passa dall'harness prima delle ricerche operative.

Ordine: 1) harness (redazione, parere, termine con fattispecie, testo di un articolo del catalogo);
2) se l'harness non ha una regola per una domanda di termine, calcolo o norma, i motori certi di Lex
   (``risposta_certa``: termini, contributo unificato, articoli e sentenze dagli archivi), con la nota sulla materia;
3) altrimenti None: la domanda prosegue nel percorso ordinario, ma i router operativi non la deviano più su PEC,
   scadenze o anagrafiche perché riconoscono la richiesta giuridica.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from . import comprendi, rispondi
from .norme import normalizza

_log = logging.getLogger(__name__)

_NOTA_LAVORO = ("Se la sentenza è resa in una controversia di lavoro o previdenza, il termine breve per l'appello è di "
                "trenta giorni dalla notificazione e la sospensione feriale non si applica (art. 434 c.p.c.; art. 3 "
                "l. 742/1969): dimmi se è una causa di lavoro e ricalcolo.")


_SUL_FASCICOLO = (r"entro quando|quando scade|scadenz|termine|prossim\w* (?:udienz|pass|adempiment)|udienz|"
                  r"cosa (?:devo|dobbiamo) fare|che cosa resta|note scritte|memori")


def _domanda_sul_fascicolo(domanda: str) -> bool:
    return re.search(_SUL_FASCICOLO, normalizza(domanda)) is not None


def _manca_un_dato(domanda: str, risposta: str) -> bool:
    """Il calcolatore chiede una data o una somma e la domanda non ne contiene nessuna: «il licenziamento orale entro quando
    si impugna?» chiede la regola, non il calcolo di un caso (banco del 27/12/2026)."""
    return risposta.startswith("Per il calcolo «") and "mi manca un dato:" in risposta and not re.search(r"\d", domanda)


def _ha_una_regola(domanda: str) -> bool:
    esito = rispondi(domanda)
    return esito is not None and esito.regola not in {"chiarimento_strumento", "fuori_materia"}


def _etichetta(valore: float) -> str:
    return "alta" if valore >= 0.8 else "media" if valore >= 0.55 else "bassa"


def payload_del_dizionario(domanda: str) -> dict[str, Any] | None:
    """Latino giuridico e struttura dei codici: risposte certe, lette dai cataloghi senza chiamare alcun modello.

    Vengono prima di ogni altro controllo (27/12/2026): «che cosa vuol dire solve et repete?» aspettava otto secondi i
    modelli che servono a capire le domande aperte."""
    from . import glossario_latino, partizioni

    if latino := glossario_latino.rispondi(domanda):
        return _payload(domanda, latino.testo, latino.affidabilita, "Glossario del latino giuridico di IUSENTRA, con la norma vigente.",
                        latino.fonti, latino.regola)
    if struttura := partizioni.rispondi(domanda):
        return _payload(domanda, struttura.testo, struttura.affidabilita, "Struttura ufficiale del codice su Normattiva.",
                        struttura.fonti, struttura.regola)
    return None


def payload_harness(domanda: str, *, risposta_certa: Callable[[str], str] | None = None, fascicolo_id: str = "",
                    causa: Callable[[str], Any] | None = None) -> dict[str, Any] | None:
    from .strumenti_documentali import strumento_richiesto

    strumento = strumento_richiesto(domanda)
    if strumento:
        titolo, indirizzo, istruzioni = strumento
        payload = _payload(domanda, istruzioni, 0.9, "Strumento documentale di IUSENTRA.", [], "strumento_documentale")
        payload.update(
            disable_exports=True,
            lex_unified_chat={"engine": "Strumenti legali", "renderer_blocks": [{
                "type": "actions",
                "title": "Strumento documentale",
                "items": [{"kind": "document_tool", "label": titolo, "href": indirizzo}],
            }]},
        )
        return payload
    if certa := payload_del_dizionario(domanda):
        return certa
    # Chi dichiara di assistere la parte che subisce passa dal controllo del lato dell'harness: i calcolatori di chi
    # agisce non rispondono prima (collaudo in chat del 06/12/2026: al datore di lavoro arrivava il termine del lavoratore).
    from .lato import difesa_dichiarata

    difesa = difesa_dichiarata(domanda)
    if risposta_certa is not None and not fascicolo_id and not difesa:
        from lex.calcoli_certi.riconoscimento import titolo_di_calcolo_richiesto

        if titolo_di_calcolo_richiesto(domanda) and (risposta := risposta_certa(domanda)):
            return _payload(domanda, risposta, 0.9, "Richiesta a Strumenti legali di IUSENTRA.", [], "motori_certi")
    try:
        c = comprendi(domanda)
    except Exception:
        _log.exception("harness: comprensione della domanda non riuscita")
        return None
    if risposta_certa is not None and not fascicolo_id and c.tipo != "redazione":
        from lex.testi_ufficiali import riconosci_articolo

        t = normalizza(domanda).lstrip()
        if re.match(r"^(?:mostra(?:mi)?|riporta(?:mi)?|trascrivi(?:mi)?|leggi(?:mi)?)\s+", t):
            articolo = riconosci_articolo(domanda)
            if articolo:
                testo_articolo = risposta_certa(domanda)
                if testo_articolo:
                    return _payload(domanda, testo_articolo, 0.9,
                                    "Testo dalla biblioteca normativa di IUSENTRA.", [], "motori_certi")
    if not fascicolo_id and c.tipo == "redazione":
        t = normalizza(domanda)
        if re.search(r"\bistanza.{0,45}trattazione scritta|\bistanza.{0,60}sostituzione dell\s?udienza", t) and re.search(
            r"\bcongiunt\w*\b|\ble parti concordano\b|\btutte le parti.{0,30}chiedono\b", t,
        ):
            from .bozze import istanza_congiunta_trattazione_scritta
            from lex.testi_ufficiali import risposta_articolo

            articolo = risposta_articolo("art. 127-ter c.p.c.", "", runtime_catalog=True)
            if articolo and articolo["tipo"] == "testo_articolo" and "parti costituite" in normalizza(articolo["testo"]):
                return _payload(domanda, istanza_congiunta_trattazione_scritta(), 0.9,
                                "Bozza CIV_ORD_026 verificata sul testo dell’art. 127-ter c.p.c.",
                                articolo["fonti"], "bozza_istanza_trattazione_scritta")
            return _payload(domanda, "La bozza richiede il testo dell’art. 127-ter c.p.c. La biblioteca non "
                            "ha restituito un testo verificabile per questa richiesta.", 0.0,
                            "Fonte normativa da verificare.", [], "bozza_fonte_non_verificata")
    if risposta_certa is not None and not fascicolo_id and c.tipo != "redazione":
        from lex.risposte_certe import chiede_scadenze_memorie

        if chiede_scadenze_memorie(domanda) and (testo_memorie := risposta_certa(domanda)):
            return _payload(domanda, testo_memorie, 0.9, "Calcolo dei termini di deposito delle memorie.",
                            [], "termini_171_ter")
    if not fascicolo_id and c.tipo != "redazione":
        from lex.risposte_certe import confronto_contributo_civile, distinzione_rinvio_ue, riparto_coniuge_figli

        pena = _confronto_pena_abbreviato(domanda)
        if pena is not None:
            return pena
        rinvio = distinzione_rinvio_ue(domanda)
        if rinvio is not None:
            return _payload(domanda, rinvio.testo, 0.9, "Art. 267 TFUE e pronunce della Corte di giustizia.",
                            rinvio.fonti, rinvio.tipo)
        riparto = riparto_coniuge_figli(domanda)
        if riparto is not None:
            return _payload(domanda, riparto.testo, 0.9, "Riparto tramite il calcolatore della successione legittima.",
                            riparto.fonti, riparto.tipo)
        confronto = confronto_contributo_civile(domanda)
        if confronto is not None:
            return _payload(domanda, confronto.testo, 0.9, "Confronto tramite il calcolatore del contributo unificato.",
                            confronto.fonti, confronto.tipo)
    if not fascicolo_id and c.tipo != "redazione" and not difesa:
        from lex.risposte_certe import risposta_termine_opposizione

        opposizione = risposta_termine_opposizione(domanda)
        if opposizione:
            return _payload(domanda, opposizione.testo, 0.9, "Termine tratto dall’archivio IUSENTRA.",
                            opposizione.fonti, opposizione.tipo)
    if not fascicolo_id and c.tipo in {"termine", "calcolo", "parere"} and not difesa:
        from lex.strumenti.calcolatori_mancanti import spiegazione_senza_termine

        spiegazione = spiegazione_senza_termine(domanda)
        if spiegazione:
            return _payload(domanda, spiegazione, 0.9, "Regola sul termine tratta dalla norma vigente.",
                            [], "istituto_senza_termine")
    if risposta_certa is not None and not fascicolo_id and c.tipo in {"termine", "calcolo", "parere", "altro"} and not difesa:
        from lex.calcoli_certi import nuovo_calcolo_richiesto

        if nuovo_calcolo_richiesto(domanda):
            risposta = risposta_certa(domanda)
            if risposta and not (_manca_un_dato(domanda, risposta) and _ha_una_regola(domanda)):
                return _payload(domanda, risposta, 0.9,
                                "Calcolo tramite gli Strumenti legali di IUSENTRA.", [], "motori_certi")
    if not c.per_harness and not (fascicolo_id and _domanda_sul_fascicolo(domanda)):
        from . import domanda_generale

        # Dentro una pratica aperta le frasi libere possono parlare dei suoi fatti: lì conta solo la scheda certa.
        c, _ = domanda_generale(domanda, c, per_significato=not fascicolo_id)
        if not c.per_harness:
            return None
    try:
        esito = rispondi(domanda, comprensione=c)
    except Exception as exc:
        # Domanda giuridica riconosciuta ma regola in errore: si dichiara, non si devia in silenzio sui router operativi.
        _log.exception("harness: errore nella regola per una domanda di tipo %s", c.tipo)
        return _payload(domanda, "**Analisi non completata**\n- La domanda è stata riconosciuta come richiesta giuridica "
                        f"({c.tipo}), ma il passo di analisi si è interrotto per un errore interno ({type(exc).__name__}). "
                        "Non do una risposta parziale: l'errore è registrato nel log e va corretto; nel frattempo la "
                        "questione va esaminata senza Lex.", 0.0, f"Errore interno dell'harness: {type(exc).__name__}.",
                        [], "errore_harness", {"rule": "errore_harness", "errore": type(exc).__name__})
    # Dentro un fascicolo i fatti vengono dal modello della causa (pct/ragionamento), con documento e data.
    from .causa import fatti_del_fascicolo

    dal_fascicolo = fatti_del_fascicolo(fascicolo_id, costruttore=causa) if fascicolo_id else None
    if esito is None and dal_fascicolo is not None and (c.tipo in {"termine", "parere"} or _domanda_sul_fascicolo(domanda)):
        return _payload(domanda, "**Cosa ho capito**\n- Domanda sul fascicolo aperto: rispondo con il modello della causa, "
                        "che ha già letto atti, notifiche, udienze e termini.\n\n" + dal_fascicolo.sezione()
                        + "\n\n_Fonte: modello della causa di IUSENTRA; ogni punto indica il documento e la data da cui è "
                        "letto. Nessun atto è stato salvato, firmato o inviato._", 0.85,
                        "Modello della causa del fascicolo (pct/ragionamento).", [], "modello_causa",
                        {"rule": "modello_causa", "2_fatti": {"origine": "modello_causa", **dal_fascicolo.to_dict()}})
    if esito is None:
        if c.tipo not in {"termine", "norma", "parere", "calcolo"} or risposta_certa is None:
            return None
        if difesa:
            # Nessuna regola per la difesa richiesta: la norma dalla rubrica ufficiale, non il calcolatore di chi agisce.
            return _risposta_da_rubrica(domanda, c)
        testo = risposta_certa(domanda)
        if not testo:
            return _risposta_da_rubrica(domanda, c)
        t = normalizza(domanda)
        if re.search(r"\bappell", t) and not re.search(r"lavor|previdenz|penal|tar\b|tributar", t):
            testo += "\n\n" + _NOTA_LAVORO
        return _payload(domanda, testo, 0.9, "Risposta dai calcolatori o dalla biblioteca normativa di IUSENTRA.",
                        [], "motori_certi")
    # Non quando a chiedere è la modalità S (vicini, gemelli, disaccordo, lato, segnale forte mancante, domanda vaga):
    # lì la domanda di precisazione è voluta, e una rubrica trovata per somiglianza di parole non la sostituisce (una
    # delibera condominiale non è l'art. 1109 c.c. della comunione). Resta solo per il ripiego sulle sole regole.
    fonte = str((esito.registro.get("riconoscimento") or {}).get("fonte") or "")
    dai_vicini = bool(fonte) and fonte != "regole"
    if esito.regola in {"chiarimento_strumento", "fuori_materia"} and not dai_vicini and dal_fascicolo is None and not c.racconto:
        # Domanda di diritto senza fatti: se la rubrica ufficiale trova la norma, la norma vigente vale più di una scelta.
        da_rubrica = _risposta_da_rubrica(domanda, c)
        if da_rubrica is not None:
            return da_rubrica
    if dal_fascicolo is not None:
        esito.testo = esito.testo.replace("**Norme applicate**", dal_fascicolo.sezione() + "\n\n**Norme applicate**", 1) \
            if "**Norme applicate**" in esito.testo else esito.testo + "\n\n" + dal_fascicolo.sezione()
        esito.registro.setdefault("2_fatti", {})["dal_fascicolo"] = dal_fascicolo.to_dict()
    from .scrittura import scrivi

    stesura = scrivi(esito.testo)
    if stesura.scrittore != "deterministico":
        esito.testo = stesura.testo
    motivo = (f"Regola «{esito.regola}»: {len(esito.norme_verificate)} norme confrontate con il testo vigente"
              + (f"; stesura di {stesura.scrittore} controllata" if stesura.accettata and stesura.scrittore != "deterministico" else "")
              + (f"; {len(esito.affermazioni_tolte)} affermazioni non verificate escluse" if esito.affermazioni_tolte else "")
              + (f"; {len(esito.citazioni_non_verificate)} riferimenti da controllare" if esito.citazioni_non_verificate else "")
              + ".")
    payload = _payload(domanda, esito.testo, esito.affidabilita, motivo, esito.fonti, esito.regola, esito.to_dict())
    _scelte_a_un_clic(payload, esito)
    return payload


def _scelte_a_un_clic(payload: dict[str, Any], esito) -> None:
    """Strumento non certo: le scelte diventano pulsanti che rimandano la domanda con lo strumento indicato.

    Risposta pronta sulla prima scelta: il segnale del dubbio sta nel payload (``scelta: "proposta"``, lo strumento
    proposto e le ``alternative``) e nella motivazione dell'affidabilità, così la chat lo mostra sempre."""
    registro = esito.registro or {}
    if registro.get("scelta") == "proposta":
        proposto, alternative = registro["strumento_proposto"], registro["alternative"]
        payload["lex_harness"].update(scelta="proposta", strumento_proposto=proposto, alternative=alternative)
        a_un_clic = f", con {len(alternative)} alternativa/e a un clic" if alternative else ""
        payload["confidence_reason"] = (f"Strumento non certo: risposta preparata per «{proposto['nome']}»{a_un_clic}. "
                                        + payload["confidence_reason"])
        titolo, sopra = "Se invece il caso è…", True
        voci = [(a["nome"], a["domanda"]) for a in alternative]
    elif esito.regola == "chiarimento_strumento" and registro.get("nomi_scelte"):
        titolo, sopra = "Scegli lo strumento", False
        voci = list(zip(registro["nomi_scelte"], registro["scelte"]))
    else:
        return
    if not voci:
        return
    # Le alternative di una risposta pronta stanno sopra la risposta (placement «top»): il dubbio si vede subito.
    blocchi: list[dict[str, Any]] = [{"type": "actions", "title": titolo, **({"placement": "top"} if sopra else {}), "items": [
        {"kind": "lex_strumento", "label": nome, "prompt": domanda, "icon": "arrow-repeat"} for nome, domanda in voci]}]
    if esito.fonti:
        # Con i blocchi della chat le fonti si mostrano in un blocco: senza, il riquadro «Fonti» non comparirebbe.
        blocchi.append({"type": "source_card", "title": "Fonti", "items": [
            {"title": fonte["title"], "url": fonte["url"]} for fonte in esito.fonti]})
    payload["lex_unified_chat"] = {"engine": payload["engine"], "renderer_blocks": blocchi}


def _confronto_pena_abbreviato(domanda: str) -> dict[str, Any] | None:
    testo = normalizza(domanda)
    caso = re.match(
        r"^calcola la pena in rito abbreviato per un delitto con pena base di (\d+|uno|due|tre|quattro|cinque) ann[oi]\.",
        testo,
    )
    if not caso or "in caso di mancata impugnazione" not in testo:
        return None
    numeri = {"uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5}
    anni = int(caso[1]) if caso[1].isdigit() else numeri[caso[1]]
    if not 1 <= anni <= 30:
        return None
    from pct.calcolatori.pena_riti_alternativi import calcola

    dati = {"pena_anni": anni, "pena_tipo_reato": "delitto", "pena_rito": "abbreviato"}
    ordinaria = calcola(dati)["pena_finale_testo"]
    ridotta = calcola({**dati, "pena_mancata_impugnazione": "1"})["pena_finale_testo"]
    return _payload(
        domanda,
        f"**Rito abbreviato per un delitto:** dopo la riduzione di un terzo, **{ordinaria}** "
        "(art. 442, comma 2, c.p.p.).\n\n"
        "Se né l’imputato né il difensore impugnano la condanna, il giudice dell’esecuzione "
        f"applica un ulteriore sesto alla pena risultante: **{ridotta}** (art. 442, comma 2-bis, c.p.p.).",
        0.9, "Confronto tramite il calcolatore della pena.",
        [{"title": "Art. 442 c.p.p.", "url": "https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.del.presidente.della.repubblica:1988-09-22;447~art442"}],
        "calcolatore:pena_riti_alternativi",
    )


def _risposta_da_rubrica(domanda: str, c) -> dict[str, Any] | None:
    """Domanda di diritto senza fatti e senza regola dedicata: la norma vigente trovata dalla rubrica ufficiale."""
    if c.racconto:
        return None
    from .rubriche import rispondi_da_rubrica

    try:
        esito = rispondi_da_rubrica(domanda, c.tipo)
    except Exception:
        _log.exception("harness: ricerca della norma per rubrica non riuscita")
        return None
    if esito is None:
        return None
    riferimenti = "\n".join(f"- {fonte['title']}: {fonte['url']}" for fonte in esito.fonti)
    if not riferimenti:
        return None
    testo = ("**Possibili riferimenti per la ricerca**\n"
             "Questi articoli hanno una rubrica simile alla domanda. Per individuare la norma applicabile "
             "indica il tipo di procedimento, l'atto o l'evento a cui ti riferisci.\n\n" + riferimenti)
    return _payload(domanda, testo, 0.65, "Riferimenti di ricerca ricavati dalle rubriche archiviate.",
                    esito.fonti, "norma_per_rubrica",
                    {"rule": "norma_per_rubrica", "kind": "chiarimento", "candidate_norms": esito.norme,
                     "deterministic": True})


def _payload(domanda: str, testo: str, affidabilita: float, motivo: str, fonti: list[dict[str, str]], regola: str,
             dettaglio: dict[str, Any] | None = None) -> dict[str, Any]:
    from lex.formatting.ui_payloads import direct_answer_payload

    payload = direct_answer_payload(domanda, testo, query_type="lex_harness", sources=fonti,
                                    citations=[f["title"] for f in fonti], legal_reference_guard_active=True)
    payload.update({
        "confidence": affidabilita, "confidence_label": _etichetta(affidabilita), "confidence_reason": motivo,
        "engine": "Lex — harness passo per passo", "focus_topic": "harness_giuridico",
        "focus_label": "Analisi giuridica e redazione", "lex_harness": dettaglio or {"rule": regola},
    })
    payload["execution_policy"]["summary_label"] = "harness deterministico: norme vigenti e regole del software"
    return payload
