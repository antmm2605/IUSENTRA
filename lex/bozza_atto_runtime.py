"""La bozza completa in chat con i dati reali dello studio, e il suo salvataggio nel fascicolo solo su conferma.

Carica dal software ciò che ``lex/bozza_atto.componi_bozza`` compone: fascicolo, cliente, parti collegate, dati
dello studio, fatti letti dall'archivio delle letture (solo verificati o corretti dall'avvocato) e documenti del
fascicolo; fa scrivere al modello di linguaggio locale le sole parti narrative con la stesura controllata
(``web/services/redazione_lex_runtime.stesura``); verifica le norme citate sulla biblioteca vigente.

Nulla viene scritto senza conferma: la bozza si mostra in chat; «Salva la bozza nel fascicolo» crea una conferma
temporanea (``lex/conferme_operazioni``, stesso schema delle altre operazioni di Lex) e solo il comando di conferma,
dello stesso utente e dello stesso studio entro il tempo massimo, salva il PDF tra le bozze del fascicolo.

Base: art. 13 L. 247/2012 e art. 14 CDF (l'atto è dell'avvocato); art. 20 CAD (impronta del documento salvato).
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .bozza_atto import BozzaAtto, componi_bozza, e_generico, modello_per_frase, scegli_modello
from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

_log = logging.getLogger(__name__)
AMBITO = "bozza_atto"
_CONFERMA = re.compile(r"conferma salvataggio bozza ([a-f0-9]{24})", re.I)
_SEZIONE_HARNESS = re.compile(
    r"\n*\*\*(?:Bozza dell'atto|Anteprima della procura da (?:verificare|completare))\*\*.*?"
    r"(?=\n\nAttenzione: questi riferimenti|\n\nScheda di istituto consultata|\n\n_Risposta costruita|\n\n\*\*|\Z)",
    re.S,
)


_SCELTA_STRUMENTO = re.compile(
    r"\*\*(?:Serve una precisazione|Scegli una delle domande e rimandala)\*\*.*?(?=\n\n\*\*|\Z)\n*", re.S)


def _utente():
    from flask import g

    return g.get("utente_corrente")


def _puo(permesso: str) -> bool:
    utente = _utente()
    return bool(utente is not None and callable(getattr(utente, "ha_permesso", None)) and utente.ha_permesso(permesso))


def _clienti_visibili() -> list[Any]:
    try:
        from web.helpers import get_clienti
        from web.services.clienti_visibilita import cliente_visibile

        return [c for c in get_clienti().tutti() if cliente_visibile(getattr(c, "id", ""))]
    except Exception:  # noqa: BLE001 - senza anagrafica si compila con i soli dati della domanda
        _log.warning("Anagrafica non disponibile per la bozza di Lex", exc_info=True)
        return []


def _config_studio() -> dict[str, Any]:
    try:
        from web.blueprints.api_v1_react import _studio_prefill_config
        from web.blueprints.template_atti import _studio_config_for_prefill

        config = dict(_studio_config_for_prefill() or {})
        config.update({k: v for k, v in _studio_prefill_config().items() if k in {"STUDIO_AVVOCATO", "PCT_STUDIO_AVVOCATO"}})
        return config
    except Exception:  # noqa: BLE001 - i dati dello studio mancanti restano segnalati nell'atto
        _log.warning("Dati dello studio non disponibili per la bozza di Lex", exc_info=True)
        return {}


def _timbro():
    try:
        from web.blueprints.template_atti import _get_studio_timbro

        return _get_studio_timbro()
    except Exception:  # noqa: BLE001
        return None


from .bozza_atto import documento_di_merito  # noqa: E402 - riesportato per i test


_CAMPI_DOCUMENTI = {"written_evidence", "documents_offered", "supporting_documents", "documents_list_detailed",
                    "admissible_evidence_or_documents", "supporting_attachments", "essential_attachments"}


def _dati_dal_fascicolo(model_code: str, fascicolo: Any) -> tuple[dict[str, tuple[Any, str]], list[str]]:
    """Valori dei campi del modello dall'archivio delle letture (solo fatti verificati) e dai documenti presenti."""
    from pct.compilatore_atti import prefill_payload

    try:
        from web.services.schede_compilazione_runtime import compilazione_per_modello

        risolta = compilazione_per_modello(model_code, prefill_payload(model_code, fascicolo=fascicolo), fascicolo)
    except Exception:  # noqa: BLE001
        _log.warning("Scheda del modello %s non risolta", model_code, exc_info=True)
        return {}, []
    if not risolta:
        return {}, []
    from pct.schede_compilazione import scheda_per_modello

    scheda = {c["campo"]: c for c in (scheda_per_modello(model_code) or {}).get("campi", [])}
    try:
        from web.services.archivio_letture_runtime import fatti_fascicolo

        fatti = list(fatti_fascicolo(fascicolo))
    except Exception:  # noqa: BLE001
        fatti = []
    from pct.schede_compilazione import _fatti_del_campo

    valori: dict[str, tuple[Any, str]] = {}
    da_confermare: list[str] = []
    for voce in risolta.get("campi", []):
        from .bozza_atto import CAMPI_NARRATIVI

        # Le parti narrative le scrive la stesura dai fatti; qui solo dati puntuali (date, importi, titoli, documenti).
        campi = [c for c in (scheda.get(voce["campo"]) or {}).get("compilatore") or [] if c not in CAMPI_NARRATIVI]
        if not campi:
            continue
        if voce.get("stato") == "documento_presente" and voce.get("valore"):
            # I nomi dei documenti valgono solo nei campi che elencano documenti, mai come titolo o fatto.
            elenchi = [c for c in campi if c in _CAMPI_DOCUMENTI]
            nomi = [n.strip() for n in str(voce["valore"]).split(";") if documento_di_merito(n)]
            if elenchi and nomi:
                valori[elenchi[0]] = (nomi, "documenti del fascicolo")
        elif voce.get("stato") == "da_confermare":
            letti = _fatti_del_campo(scheda[voce["campo"]], fatti)
            certi = [str(getattr(f, "valore", "")).strip() for f in letti
                     if getattr(f, "verifica", "") in {"verificata", "corretta"}]
            # Solo valori leggibili: niente impronte, codici interni o categorie del motore di lettura.
            certi = list(dict.fromkeys(v for v in certi if v and not re.fullmatch(r"[0-9a-f]{32,}|[a-z_]+|[\w.-]*v\d+[\w.-]*", v)))
            if certi:
                valori[campi[0]] = ("; ".join(certi), "fatti letti dai documenti e verificati")
            else:
                da_confermare.append(f"{voce['etichetta']}: {voce.get('valore')} (letto dai documenti, da confermare "
                                     "nel pannello «Letture e verifiche» prima di inserirlo nell'atto)")
    da_confermare += scarta_date_senza_atto(model_code, valori)
    return valori, da_confermare


def scarta_date_senza_atto(model_code: str, valori: dict[str, tuple[Any, str]]) -> list[str]:
    """Una data di notifica vale per un atto preciso: senza quell'atto (titolo esecutivo, decreto ingiuntivo) la data
    letta è di un'altra notifica del fascicolo (es. ricorso e decreto di fissazione dell'udienza) e non si usa."""
    from .bozza_atto import _etichetta

    avvisi = []
    for data, atto in _DATE_DI_UN_ATTO.items():
        if data in valori and atto not in valori:
            valore, _ = valori.pop(data)
            avvisi.append(f"{_etichetta(model_code, data)}: il dato {valore} letto nel fascicolo non risulta riferita a "
                          f"«{_etichetta(model_code, atto)}», che manca: non è stata inserita")
    return avvisi


# Dati che valgono solo insieme all'atto a cui si riferiscono (le somme del precetto sono quelle del titolo).
_DATE_DI_UN_ATTO = {"title_service_date": "enforcement_title", "principal_amount": "enforcement_title",
                    "injunction_service_date": "injunction_number", "injunction_date": "injunction_number"}


def fatti_per_stesura(fascicolo: Any, cliente: Any, payload: dict[str, Any]) -> list[str]:
    """I FATTI numerati per la stesura: dati del fascicolo, fatti verificati dell'archivio delle letture e documenti.

    Solo dati già presenti nel software (nessuna lettura di documenti in questa richiesta). I fatti «plausibili» o
    respinti non entrano: un fatto non verificato non si presenta come accertato."""
    from .bozza_atto import _attr, _data_it, _euro, _testo

    fatti: list[str] = []

    def aggiungi(testo: str) -> None:
        testo = " ".join(str(testo or "").split()).strip()
        if testo and testo not in fatti:
            fatti.append(testo)

    aggiungi(f"Parte assistita: {_testo(payload.get('client_or_sender'))}")
    aggiungi(f"Controparte: {_testo(payload.get('counterparty_or_recipient'))}")  # già estesa dall'IndicePA
    ufficio = ", ".join(x for x in (_attr(fascicolo, "tribunale"), _attr(fascicolo, "sezione")) if x)
    if ufficio:
        aggiungi(f"Ufficio giudiziario: {ufficio}")
    rg = re.sub(r"^R\.?\s*G\.?\s*", "", _attr(fascicolo, "rg_completo"))
    if rg:
        aggiungi(f"Ruolo generale: R.G. n. {rg}")
    if _attr(fascicolo, "giudice"):
        aggiungi(f"Giudice: {_attr(fascicolo, 'giudice')}")
    if _attr(fascicolo, "oggetto"):
        aggiungi(f"Oggetto della causa: {_attr(fascicolo, 'oggetto')}")
    try:
        valore = float(getattr(fascicolo, "valore_causa", 0) or 0)
    except (TypeError, ValueError):
        valore = 0
    if valore:
        aggiungi(f"Valore della causa: {_euro(valore)}")
    if _attr(fascicolo, "data_prossima_udienza"):
        aggiungi(f"Prossima udienza: {_data_it(_attr(fascicolo, 'data_prossima_udienza'))}")
    try:
        from web.services.archivio_letture_runtime import fatti_fascicolo

        letti = list(fatti_fascicolo(fascicolo)) if fascicolo is not None else []
    except Exception:  # noqa: BLE001 - senza archivio restano i dati del fascicolo
        letti = []
    precedenti = documenti_precedenti(letti)
    oggi = datetime.now(ZoneInfo("Europe/Rome")).date().isoformat()  # il giorno dell'avvocato, non quello del server
    for f in letti:
        if getattr(f, "verifica", "") not in {"verificata", "corretta"} or str(getattr(f, "oggetto_id", "")) in precedenti:
            continue
        if str(getattr(f, "campo", "")).startswith("merito_") or getattr(f, "campo", "") in {
                "data_decisione_sentenza", "esito_sentenza", "spese_sentenza", "esito_controllato", "controllo_economico"}:
            continue  # il merito si racconta a parte; le decisioni lette possono essere di precedenti allegati
        valore_data = str(getattr(f, "valore", "") or "")[:10]
        if getattr(f, "categoria", "") == "data" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", valore_data) and valore_data > oggi:
            continue  # un termine o un'udienza futuri non sono fatti accaduti
        if re.match(r"(?i)termine del\b", str(getattr(f, "etichetta", "") or "")):
            continue  # un termine senza il suo istituto non spiega nulla
        if getattr(f, "campo", "") in {"impronta_testo_atto", "natura_documentale"} or getattr(f, "categoria", "") == "parte":
            continue
        etichetta = _testo(getattr(f, "etichetta", ""))
        valore = _testo(getattr(f, "valore", ""))
        if not etichetta or re.fullmatch(r"[0-9a-f]{32,}|[a-z_]+", valore or "x") and not re.search(r"\d", etichetta):
            continue
        gia = not valore or valore in etichetta or _data_it(valore) in etichetta or re.search(r"\d", etichetta)
        aggiungi(etichetta if gia else f"{etichetta}: {_data_it(valore)}")
    for documento in (getattr(fascicolo, "documenti", None) or [])[:200]:
        nome = _testo(getattr(documento, "nome", ""))
        if not documento_di_merito(nome):
            continue
        aggiungi(f"Documento nel fascicolo: {nome}")
        if len(fatti) >= 60:
            break
    return fatti


def documenti_precedenti(letti: list[Any]) -> set[str]:
    """Gli oggetti che sono precedenti giurisprudenziali allegati: le loro date e decisioni non sono della causa."""
    return {str(getattr(f, "oggetto_id", "")) for f in letti
            if getattr(f, "campo", "") == "natura_documentale" and getattr(f, "valore", "") == "precedente_giurisprudenziale"}


def merito_da_fatti(letti: list[Any], nomi: dict[str, str]) -> list[dict[str, str]]:
    """I fatti di merito per il racconto: frase intera, data, documento, pagina e segnale «da controllare».

    Verificati e corretti dall'avvocato entrano come accertati; i plausibili entrano con «da controllare» (l'avvocato
    ha comunque il racconto); respinti e ignorati no. Esclusi i precedenti allegati e le PEC; un fatto ripetuto in più
    documenti (la stessa diffida in PDF e in copia) compare una volta, dalla fonte migliore."""
    precedenti = documenti_precedenti(letti)
    candidati = []
    for f in letti:
        campo = str(getattr(f, "campo", ""))
        verifica = getattr(f, "verifica", "")
        oggetto = str(getattr(f, "oggetto_id", ""))
        if not campo.startswith("merito_") or verifica not in {"verificata", "corretta", "plausibile"} or oggetto in precedenti:
            continue
        documento = nomi.get(oggetto, "")
        if re.search(r"(?i)\.(?:eml|msg)$|^(?:consegna|accettazione|posta certificata|deposito telematico)", documento):
            continue
        prove = {p.get("codice"): p.get("dettaglio") for p in getattr(f, "prove", []) or [] if isinstance(p, dict)}
        frase = str(getattr(f, "valore_letto", "") or "")
        if not frase.endswith("."):
            continue  # letture della prima versione (frasi tronche): si rileggono con la regola corrente
        candidati.append({"data": str(prove.get("data_fatto") or ""), "frase": frase, "documento": documento,
                          "pagina": str(prove.get("pagina") or ""), "campo": campo,
                          "da_controllare": verifica == "plausibile"})
    migliori: dict[tuple[str, str], dict[str, str]] = {}
    for c in sorted(candidati, key=lambda c: (c["da_controllare"], not c["pagina"])):
        chiave = (c["campo"], c["data"] or c["frase"][:80])
        migliori.setdefault(chiave, c)
    return list(migliori.values())


def fatti_di_merito(fascicolo: Any) -> list[dict[str, str]]:
    """I fatti di merito letti dai documenti (archivio delle letture, motore documenti), mai riletti nella richiesta."""
    try:
        from web.services.archivio_letture_runtime import fatti_fascicolo

        letti = list(fatti_fascicolo(fascicolo)) if fascicolo is not None else []
    except Exception:  # noqa: BLE001 - senza archivio il fatto resta quello dei dati del fascicolo
        return []
    nomi = {str(getattr(d, "id", "")): str(getattr(d, "nome", "") or "") for d in (getattr(fascicolo, "documenti", None) or [])}
    return merito_da_fatti(letti, nomi)


def norme_per_stesura(model_code: str) -> list[dict[str, str]]:
    """Le NORME della scheda del modello con il testo vigente della biblioteca (le stesse fonti della redazione)."""
    from pathlib import Path

    from pct.schede_compilazione import scheda_per_modello
    from web.blueprints.api_v1_ricerca_legale import _normativa_db
    from web.blueprints.api_v1_schede_fonti import _studio_db
    from web.services.schede_fonti_runtime import RepositoryFontiStudio

    from .procedura_atti.fonti_scheda import fonti_per_scheda

    scheda = scheda_per_modello(model_code)
    if not scheda:
        return []
    biblioteca = Path(_normativa_db())
    fonti = fonti_per_scheda(scheda["id"], biblioteca, repository=RepositoryFontiStudio(biblioteca, _studio_db()))
    norme = []
    for ref in fonti.fonti_ref:
        testo = fonti.fonti.get(int(ref["n"]), "")
        if testo:
            norme.append({"citazione": f"art. {ref['articolo']} {ref.get('sigla') or ref.get('atto', '')}".strip(),
                          "testo": testo})
    return norme


_RADICI_DEL_RITO = {"ricor", "lavor", "giudi", "proce", "domand", "citaz", "istan", "atto", "civil", "ordin", "speci",
                    "somma", "opposi", "appel", "tribu"}


def principi_dall_harness(domanda: str, fatti: list[str]) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Principi di diritto già verificati dall'harness di Lex per la causa (richiesta, oggetto e documenti di merito).

    Ogni principio ha le sue norme e le parole del testo vigente che lo fondano (controllo dell'harness): il diritto
    dell'atto parte da qui, non da un testo libero del modello."""
    oggetto = [f.split(":", 1)[1].strip() for f in fatti if f.startswith("Oggetto della causa:")]
    documenti = [f.split(":", 1)[1].strip() for f in fatti if f.startswith("Documento nel fascicolo:")][:20]
    testo = domanda + (f". Oggetto: {oggetto[0]}" if oggetto else "") + (". Documenti: " + "; ".join(documenti) if documenti else "")
    try:
        from lex.harness import rispondi

        risposta = rispondi(testo)
    except Exception:  # noqa: BLE001 - senza analisi il diritto si scrive dalle norme della scheda
        _log.warning("Principi dell'harness non disponibili per la bozza", exc_info=True)
        return [], "", []
    if risposta is not None and (risposta.registro or {}).get("scelte"):
        # L'harness chiede di scegliere lo strumento: decide il fascicolo, se uno solo degli strumenti proposti
        # compare nei suoi documenti e nell'oggetto («Lettera di diffida Carta Docenti» → carta del docente).
        contesto = " ".join(oggetto + documenti).lower()
        punteggi = []
        for scelta in risposta.registro["scelte"]:
            nome = (re.search(r"\(strumento: ([^)]+)\)\s*$", scelta) or [None, ""])[1]
            # Le parole del rito («ricorso», «lavoro», «giudizio») non distinguono lo strumento: contano quelle della materia.
            radici = {w[:5] for w in re.findall(r"[a-zà-ù]{5,}", nome.lower())} - _RADICI_DEL_RITO
            punteggi.append((sum(1 for r in radici if r in contesto), scelta))
        migliori = [x for x in punteggi if x[0] == max((p for p, _ in punteggi), default=0) and x[0] > 0]
        if len(migliori) == 1:
            try:
                risposta = rispondi(migliori[0][1])
            except Exception:  # noqa: BLE001
                risposta = None
    if risposta is None or not risposta.registro:
        return [], "", []
    registro = risposta.registro
    punti = [p for p in (registro.get("6_rimedio", {}).get("conclusione") or []) + (registro.get("11_inquadramento") or [])
             if p.get("fonti")]
    return punti, str(registro.get("6_rimedio", {}).get("rimedio") or ""), list(registro.get("13_dati_mancanti") or [])


def _chiamata_breve(gateway, user_id: str, provider: str):
    """Una chiamata per blocco, con risposta breve e il tempo massimo della stesura in sfondo."""
    def chiama(sistema: str, messaggio: str):
        risposta = gateway.ask(user_id=user_id, prompt=messaggio, task="redazione_atto", requested_provider=provider,
                               allow_external=False, system_prompt=sistema, max_tokens=900,
                               extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        return risposta.content, f"{risposta.provider}:{risposta.model}"
    return chiama


def _narrativa(fascicolo: Any, cliente: Any, domanda: str):
    """Le parti narrative dal modello locale, per blocchi brevi, con fatti e norme inseriti dal codice."""
    if os.getenv("LEX_BOZZA_NARRATIVA", "1").strip().lower() in {"0", "no", "false", "off"}:
        return None

    def scrivi(model_code: str, payload: dict[str, Any]) -> dict[str, Any]:
        import dataclasses

        from lex.gateway.service import LexGateway
        from pct.compilatore_atti import campi_modello, get_modello
        from web.services import redazione_lex_runtime as runtime

        from .bozza_narrativa import scrivi_blocchi_brevi

        gateway = LexGateway()
        provider = runtime.provider_locale(gateway)
        if not provider:
            return {"avvertenze": ["Nessun modello di linguaggio locale attivo: le parti narrative restano da completare."]}
        # La stesura gira in sfondo: un blocco può chiedere qualche minuto al modello locale sotto carico.
        secondi = int(os.getenv("LEX_BOZZA_NARRATIVA_TIMEOUT", "420"))
        motore = gateway.providers.get(provider)
        if motore is not None and dataclasses.is_dataclass(getattr(motore, "config", None)):
            motore.config = dataclasses.replace(motore.config, timeout_seconds=max(secondi, motore.config.timeout_seconds))
        fatti = fatti_per_stesura(fascicolo, cliente, payload)
        merito = fatti_di_merito(fascicolo)
        norme = norme_per_stesura(model_code)
        punti, rimedio, dati_mancanti = principi_dall_harness(domanda, fatti)
        campi = [str(c.get("name") if isinstance(c, dict) else c) for c in (campi_modello(model_code) or [])]
        campi += [c for c in ("facts", "requests_or_conclusions") if c in payload and c not in campi]
        esito = scrivi_blocchi_brevi(
            model_code=model_code, payload=payload, campi_modello=campi, atto=str(get_modello(model_code)["name"]),
            richiesta=domanda, fatti=fatti, norme=norme,
            chiama_modello=_chiamata_breve(gateway, str(getattr(_utente(), "id", "")), provider), noti=[domanda],
            punti=punti, rimedio=rimedio, dati_da_acquisire=dati_mancanti, fatti_merito=merito)
        avvertenze = list(esito.avvertenze)
        if esito.campi:
            avvertenze.insert(0, f"Parti narrative scritte da Lex ({esito.modello}) in {esito.secondi} s, con fatti e "
                                 "norme inseriti dal software: vanno rilette dall'avvocato.")
        fonti_principi = [p["testo"] for p in punti] + [f.get("ancora", "") for p in punti for f in p.get("fonti", [])]
        return {"campi": esito.campi, "avvertenze": avvertenze, "modello": f"Lex, modello {esito.modello}",
                "fonti": fatti + [n["testo"] for n in norme] + fonti_principi + [m.get("frase", "") for m in merito],
                "dettaglio": esito.dettaglio, "documenti": esito.documenti}

    return scrivi


def verifica_norma(estremi: str) -> dict[str, str]:
    """Stato della norma citata nella biblioteca vigente (archivio Normattiva del software)."""
    from pathlib import Path

    from lex.retrieval.normativa_catalog import consultation_path, runtime_general_path
    from web.services.ricerca_legale_norma_citata import estremi as leggi_estremi
    from web.services.ricerca_legale_norma_citata import norma_citata

    e = leggi_estremi(estremi)
    if not e:
        return {"stato": "non verificata"}
    scheda = None
    # Archivio Normattiva generale (lo stesso dell'harness, PCT_NORMATTIVA_DB), poi la biblioteca di consultazione.
    for archivio in dict.fromkeys((str(runtime_general_path()), str(consultation_path()))):
        trovata = norma_citata(Path(archivio), e)
        if trovata and trovata.get("normaCitata"):
            scheda = trovata
            break
    if not scheda:
        return {"stato": "non trovata"}
    contesto = str(scheda.get("officialContext") or "").upper()
    if "ABROGAT" in contesto[:200]:
        return {"stato": "abrogata", "url": str(scheda.get("sourceHref") or ""), "titolo": str(scheda.get("title") or "")}
    return {"stato": "vigente" if scheda.get("approvalTone") == "success" else "non verificata",
            "url": str(scheda.get("sourceHref") or ""), "titolo": str(scheda.get("title") or "")}


def prepara_bozza(domanda: str, *, fascicolo_id: str = "", model_code: str = "",
                  con_narrativa: bool = False) -> BozzaAtto | None:
    """La bozza completa per la richiesta, oppure None se il catalogo non ha un modello certo per essa."""
    scelto = (model_code, "") if model_code else scegli_modello(domanda)
    if not scelto:
        return None
    model_code = scelto[0]
    fascicolo = cliente = None
    parti: Any = None
    dati_fascicolo: dict[str, tuple[Any, str]] = {}
    avvertenze: list[str] = []
    if not fascicolo_id:
        # Cliente (ed eventuale fascicolo) nominati nella domanda: stessa risoluzione del compilatore guidato,
        # con i suoi controlli su omonimi e identificativi discordanti.
        from pct.template_atti_lex_service import resolve_act_context, riferimenti_anagrafici_atto

        if riferimenti_anagrafici_atto(domanda)[0]:
            from flask import session

            contesto = resolve_act_context(str(session.get("tenant_slug") or ""), str(getattr(_utente(), "id", "") or ""),
                                           "", "", domanda)
            if contesto.forbidden or contesto.client_options or contesto.cliente is None:
                return None
            cliente = contesto.cliente
            if contesto.fascicolo is not None and not contesto.case_options:
                fascicolo_id = str(getattr(contesto.fascicolo, "id", "") or "")
    if fascicolo_id:
        from web.blueprints.api_v1_react import _redazione_carica_fascicolo_cliente
        from web.blueprints.template_atti import _build_parti_template_context

        fascicolo, cliente_del_fascicolo, errore = _redazione_carica_fascicolo_cliente(
            fascicolo_id, str(getattr(cliente, "id", "") or ""))
        cliente = cliente_del_fascicolo or cliente
        if errore or fascicolo is None:
            return None
        try:
            _, parti = _build_parti_template_context(fascicolo.id)
        except Exception:  # noqa: BLE001 - senza parti collegate valgono i dati del fascicolo
            parti = None
        dati_fascicolo, avvertenze = _dati_dal_fascicolo(model_code, fascicolo)
    bozza = componi_bozza(
        domanda, model_code, fascicolo=fascicolo, cliente=cliente, utente=_utente(), config=_config_studio(),
        parti=parti, studio_timbro=_timbro(), dati_fascicolo=dati_fascicolo,
        clienti_noti=_clienti_visibili() if not fascicolo_id and cliente is None else (),
        narrativa=_narrativa(fascicolo, cliente, domanda) if fascicolo is not None and con_narrativa else None,
        verifica_norme=verifica_norma,
    )
    bozza.avvertenze += avvertenze
    return bozza


# ---------------------------------------------------------------- parti narrative in sfondo

# La stesura del modello locale dura alcuni minuti, oltre il tempo massimo di una risposta in chat (60 s): si avvia
# su richiesta esplicita, gira in sfondo con il contesto della richiesta e il risultato si apre con un secondo comando.
AMBITO_NARRATIVA = "bozza_narrativa"
_SCRIVI = re.compile(r"scrivi le parti narrative della bozza ([a-f0-9]{24})", re.I)
_MOSTRA = re.compile(r"mostra la bozza con le parti narrative ([a-f0-9]{24})", re.I)
_LAVORI: dict[str, str] = {}
_ESECUTORE_NARRATIVA = None


def _esecutore():
    global _ESECUTORE_NARRATIVA
    if _ESECUTORE_NARRATIVA is None:
        from concurrent.futures import ThreadPoolExecutor

        # Un solo lavoro alla volta: il modello locale è uno e serve anche alle altre richieste.
        _ESECUTORE_NARRATIVA = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lex-bozza-narrativa")
    return _ESECUTORE_NARRATIVA


def _proposta_valida(ambito: str, nonce: str, *, consuma: bool) -> dict[str, Any] | None:
    from flask import session

    percorso = percorso_conferma(ambito, nonce.lower())
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if (proposta.get("utente") != str(getattr(_utente(), "id", "")) or proposta.get("studio") != session.get("tenant_slug")
            or time.time() - float(proposta.get("creato") or 0) > TTL):
        return None
    if consuma:
        percorso.unlink(missing_ok=True)
    return proposta


def _payload_bozza(question: str, testo: str, blocchi: list[dict[str, Any]] | None = None,
                   bozza: BozzaAtto | None = None) -> dict[str, Any]:
    from .formatting.ui_payloads import direct_answer_payload

    payload = direct_answer_payload(question, testo, query_type=AMBITO)
    if bozza is not None:
        payload["lex_bozza_atto"] = bozza.to_dict()
    if blocchi:
        payload["lex_unified_chat"] = {"engine": "Lex · catalogo atti IUSENTRA", "renderer_blocks": blocchi}
    return payload


def narrativa_http_payload(question: str) -> dict[str, Any] | None:
    """«Scrivi le parti narrative della bozza <codice>» e «Mostra la bozza con le parti narrative <codice>»."""
    testo = " ".join(str(question or "").split()).rstrip(".!?")
    scrivi, mostra = _SCRIVI.fullmatch(testo), _MOSTRA.fullmatch(testo)
    if not (scrivi or mostra):
        return None
    if not (_puo("ai.usa") and _puo("fascicoli.leggi")):
        return _payload_bozza(question, "Il profilo attivo non consente di far scrivere a Lex le parti dell'atto.")
    nonce = (scrivi or mostra)[1].lower()
    proposta = _proposta_valida(AMBITO_NARRATIVA, nonce, consuma=False)
    if proposta is None:
        return _payload_bozza(question, "La richiesta non è più valida: chiedi di nuovo la bozza a Lex.")
    mostra_azione = {"label": "Mostra la bozza con le parti narrative", "prompt": f"Mostra la bozza con le parti narrative {nonce}"}
    if scrivi:
        if nonce not in _LAVORI:
            from flask import copy_current_request_context, g

            stato_g = dict(vars(g))

            @copy_current_request_context
            def lavora() -> None:
                for nome, valore in stato_g.items():
                    setattr(g, nome, valore)
                try:
                    bozza = prepara_bozza(proposta["domanda"], fascicolo_id=proposta["fascicolo"],
                                          model_code=proposta["modello"], con_narrativa=True)
                    esito = {"bozza": bozza.to_dict() if bozza else None,
                             "stesura": (bozza.narrativa or {}).get("dettaglio", []) if bozza else [],
                             "sezione": bozza.sezione(con_testo=False) if bozza else "",
                             "testo_da_salvare": _testo_da_salvare(bozza) if bozza else ""}
                except Exception as exc:  # noqa: BLE001 - l'esito dice cosa non è riuscito, la bozza resta quella compilata
                    _log.exception("Parti narrative della bozza non scritte")
                    esito = {"errore": f"{type(exc).__name__}"}
                percorso_conferma(AMBITO_NARRATIVA, nonce + "-esito").write_text(json.dumps(esito), encoding="utf-8")

            _LAVORI[nonce] = "in corso"
            _esecutore().submit(lavora)
        return _payload_bozza(question, "Lex sta scrivendo le parti narrative con il modello locale e i controlli della "
                                        "stesura (fonti vigenti, revisione indipendente). Ci vogliono alcuni minuti: "
                                        "poi apri la bozza aggiornata. Nulla viene salvato.",
                              [{"type": "actions", "title": "Bozza con le parti narrative", "items": [mostra_azione]}])
    percorso = percorso_conferma(AMBITO_NARRATIVA, nonce + "-esito")
    if not percorso.exists():
        return _payload_bozza(question, "Lex sta ancora scrivendo le parti narrative: riprova fra un minuto.",
                              [{"type": "actions", "title": "Bozza con le parti narrative", "items": [mostra_azione]}])
    esito = json.loads(percorso.read_text(encoding="utf-8"))
    if not esito.get("bozza"):
        return _payload_bozza(question, "Le parti narrative non sono state scritte"
                              + (f" ({esito['errore']})" if esito.get("errore") else "") + ": la bozza resta quella compilata.")
    bozza = _da_dizionario(esito["bozza"])
    azioni = _azioni_salvataggio(bozza, proposta["fascicolo"], esito["testo_da_salvare"])
    return _payload_bozza(question, esito["sezione"], [_blocco_documento(bozza),
                                                        {"type": "actions", "title": "Bozza dell'atto: nulla è stato salvato",
                                                         "items": azioni}], bozza)


def _da_dizionario(dati: dict[str, Any]) -> BozzaAtto:
    from .bozza_atto import Dato, Mancante

    return BozzaAtto(model_code=dati["model_code"], nome_modello=dati["nome_modello"], testo=dati["testo"],
                     compilati=[Dato(**d) for d in dati.get("compilati", [])],
                     mancanti=[Mancante(m["etichetta"], m["motivo"]) for m in dati.get("mancanti", [])],
                     avvertenze=list(dati.get("avvertenze", [])), norme=list(dati.get("norme", [])),
                     senza_provenienza=list(dati.get("senza_provenienza", [])), fascicolo_id=dati.get("fascicolo_id", ""))


def _azioni_salvataggio(bozza: BozzaAtto, fascicolo_id: str, testo: str) -> list[dict[str, Any]]:
    azioni: list[dict[str, Any]] = [{"label": "Apri il modello nel compilatore", "href": f"/template-atti/compila/{bozza.model_code}"
                                     + (f"?id_fascicolo={fascicolo_id}" if fascicolo_id else "")}]
    if fascicolo_id and _puo("fascicoli.scrivi"):
        from flask import session

        nonce = secrets.token_hex(12)
        crea_conferma(AMBITO, nonce, {
            "utente": str(getattr(_utente(), "id", "")), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo_id, "modello": bozza.model_code, "titolo": bozza.nome_modello, "testo": testo,
        })
        azioni.insert(0, {"label": "Salva la bozza nel fascicolo", "kind": "mutation", "requires_confirmation": True,
                          "prompt": f"Conferma salvataggio bozza {nonce}"})
    return azioni


# ---------------------------------------------------------------- risposta in chat e conferma


def _testo_da_salvare(bozza: BozzaAtto) -> str:
    """I dati mancanti nel formato del registro delle bozze: «[da completare: dato (motivo)]»."""
    testo = bozza.testo
    for m in bozza.mancanti:
        testo = testo.replace(m.marcatore, f"[da completare: {m.etichetta} ({m.motivo})]")
    return testo


def _blocco_documento(bozza: BozzaAtto) -> dict[str, Any]:
    """Il testo dell'atto in un riquadro che conserva gli a capo (la chat unirebbe le righe del markdown)."""
    return {"type": "document_text", "title": bozza.titolo, "subtitle": bozza.sottotitolo, "text": bozza.testo}


def _scheda_con_parti_di_lex(model_code: str) -> bool:
    from pct.schede_compilazione import scheda_per_modello

    scheda = scheda_per_modello(model_code)
    return bool(scheda and scheda.get("scrive_lex"))


def aggiungi_bozza(payload: dict[str, Any] | None, domanda: str, *, fascicolo_id: str = "",
                   bozza_della_regola: str = "") -> dict[str, Any] | None:
    """Mette la bozza completa nella risposta di Lex (al posto della bozza di regola) con le azioni proposte.

    Vince il modello più specifico: se la regola dell'harness ha già scritto la bozza dello strumento riconosciuto
    (es. istanza di rinvio pregiudiziale, art. 267 TFUE) e il catalogo offre solo un modello generico (istanza
    generica), resta la bozza della regola."""
    if not payload:
        return payload
    # Il modello generico non prende il posto dello strumento specifico che l'harness ha riconosciuto o propone.
    if bozza_della_regola.strip() or "**Serve una precisazione**" in str(payload.get("answer") or ""):
        scelto = scegli_modello(domanda)
        if scelto is None or e_generico(scelto[0]):
            return payload
    try:
        bozza = prepara_bozza(domanda, fascicolo_id=fascicolo_id)
    except Exception:  # noqa: BLE001 - la risposta di Lex resta valida anche senza bozza compilata
        _log.exception("Bozza compilata non disponibile per la richiesta")
        return payload
    if bozza is None:
        return payload
    risposta = str(payload.get("answer") or "")
    risposta = _SEZIONE_HARNESS.sub("", risposta)
    chat = payload.get("lex_unified_chat") if isinstance(payload.get("lex_unified_chat"), dict) else {}
    if modello_per_frase(domanda) == bozza.model_code:
        # L'atto è nominato senza ambiguità («lettera al cliente»): la scelta fra strumenti non serve.
        risposta = _SCELTA_STRUMENTO.sub("", risposta).lstrip()
        chat = {**chat, "renderer_blocks": [b for b in (chat.get("renderer_blocks") or [])
                                            if b.get("title") != "Scegli lo strumento"]}
        payload.pop("choices", None)
    risposta = re.sub(r"Nessuna bozza (?:finale )?è stata creata", "Nessuna bozza è stata salvata", risposta)
    risposta = risposta.replace(
        "Ho trovato più modelli pertinenti. Scegli quello da produrre fra le alternative proposte; poi collegheremo "
        "cliente e fascicolo e completeremo soltanto i dati mancanti.",
        "Ho compilato il modello più pertinente del catalogo; le varianti sono fra i pulsanti «Scegli il modello da produrre».")
    # I conteggi del compilatore guidato valgono per il suo modulo, non per la bozza: i dati mancanti veri sono
    # quelli elencati sotto la bozza.
    risposta = re.sub(r"(?m)^(?:Dati precompilati: \d+\.|Dati mancanti: .*|Controlli: i campi obbligatori risultano compilati\.)\n?",
                      "", risposta)
    sezione = bozza.sezione(con_testo=False)
    piede = risposta.find("\n\n_Risposta costruita")
    risposta = (risposta[:piede] + "\n\n" + sezione + risposta[piede:]) if piede >= 0 else (risposta.rstrip() + "\n\n" + sezione)
    payload["answer"] = risposta.strip()
    payload["lex_bozza_atto"] = bozza.to_dict()
    azioni = _azioni_salvataggio(bozza, fascicolo_id, _testo_da_salvare(bozza))
    if fascicolo_id and bozza.narrativi_vuoti and _puo("ai.usa") and _scheda_con_parti_di_lex(bozza.model_code):
        from flask import session

        nonce = secrets.token_hex(12)
        crea_conferma(AMBITO_NARRATIVA, nonce, {
            "utente": str(getattr(_utente(), "id", "")), "studio": session.get("tenant_slug"), "creato": time.time(),
            "fascicolo": fascicolo_id, "modello": bozza.model_code, "domanda": domanda,
        })
        azioni.insert(1 if len(azioni) > 1 else 0, {"label": "Fai scrivere a Lex le parti narrative",
                                                    "prompt": f"Scrivi le parti narrative della bozza {nonce}"})
    blocco = [_blocco_documento(bozza),
              {"type": "actions", "title": "Bozza dell'atto: nulla è stato salvato", "items": azioni}]
    # Un solo salvataggio: se il compilatore guidato propone già il suo (con la sua conferma), resta quello.
    gia = any(isinstance(i, dict) and i.get("id") == "save_template_in_case"
              for b in (chat.get("renderer_blocks") or []) if isinstance(b, dict) for i in (b.get("items") or []))
    if gia:
        azioni[:] = [a for a in azioni if a.get("label") != "Salva la bozza nel fascicolo"]
    # L'elenco «Dati mancanti» del compilatore guidato riguarda il suo modulo (fatti, conclusioni…): i dati da
    # completare dell'atto sono quelli della bozza, elencati nella risposta.
    precedenti = [b for b in (chat.get("renderer_blocks") or [])
                  if not (isinstance(b, dict) and str(b.get("title") or "").strip() == "Dati mancanti")]
    chat = {**chat, "renderer_blocks": [*precedenti, *blocco]}
    chat.setdefault("engine", "Lex · catalogo atti IUSENTRA")
    payload["lex_unified_chat"] = chat
    return payload


def conferma_salvataggio_http_payload(question: str) -> dict[str, Any] | None:
    """«Conferma salvataggio bozza <codice>»: salva il PDF tra le bozze del fascicolo, solo per chi l'ha chiesta."""
    trovato = _CONFERMA.fullmatch(" ".join(str(question or "").split()).rstrip(".!?"))
    if not trovato:
        return None
    from flask import session

    from .formatting.ui_payloads import direct_answer_payload

    def risposta(testo: str) -> dict[str, Any]:
        return direct_answer_payload(question, testo, query_type=AMBITO)

    if not _puo("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente di salvare bozze nel fascicolo.")
    scaduta = "La conferma non è più valida: chiedi di nuovo la bozza a Lex."
    percorso = percorso_conferma(AMBITO, trovato[1].lower())
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if (proposta["utente"] != str(getattr(_utente(), "id", "")) or proposta["studio"] != session.get("tenant_slug")
                or time.time() - proposta["creato"] > TTL):
            return risposta(scaduta)
        percorso.unlink()
    except FileNotFoundError:
        return risposta(scaduta)
    from .fascicolo_accesso import fascicolo_accessibile

    if not fascicolo_accessibile(proposta["fascicolo"]):
        return risposta("Il fascicolo non è accessibile con il profilo attivo.")
    from web.services.lex_bozza_fascicolo import nota_nella_risposta, salva_bozza

    esito = salva_bozza(proposta["fascicolo"], titolo=proposta["titolo"], testo=proposta["testo"], modello=proposta["modello"])
    return risposta(nota_nella_risposta(esito).strip().replace("**Bozza nel fascicolo**\n", ""))
