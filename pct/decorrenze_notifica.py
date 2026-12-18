"""Decorrenze di notifica qualificate, separate dai soli eventi di trasporto.

Il chiamante passa fatti persistiti e prove SQL già confrontate con l'inventario
corrente. Qui non si leggono archivi, non si attribuisce valore normativo alla RAC
e non si sceglie una data tra destinatari o tentativi diversi.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Iterable, Mapping

CAMPO = "perfezionamento_notifica_pec_gestore"
ORIGINE = "ricevute_pec_gestore"


def _get(value: Any, key: str, default: Any = "") -> Any:
    return value.get(key, default) if isinstance(value, Mapping) else getattr(value, key, default)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _pec(value: Any) -> str:
    return _text(value).casefold()


def _msg(value: Any) -> str:
    return _text(value).strip("<>")  # Message-ID distinti per maiuscole/minuscole.


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(_text(value))
    except ValueError:
        return None


def _decisione(fatto: Any) -> dict:
    prove = _get(fatto, "prove", [])
    decisions = [p for p in prove if isinstance(p, Mapping) and p.get("codice") == "decisione_avvocato"]
    return dict(decisions[-1]) if decisions else {}


@dataclass(frozen=True)
class DecorrenzaNotifica:
    tenant: str
    fascicolo_id: str
    atto_documento_id: str
    atto_sha256: str
    destinatario_pec: str
    destinatario_codice_fiscale: str
    message_id: str
    data: str
    istante_osservato: str
    giorno_efficace_prova: str
    fatto_id: str
    fonte_id: str
    fonte_sha256: str
    revisione_sql: str
    impronta_fonti: str
    qualificata: bool
    decisione_professionale: str = ""
    decisione_esito: str = ""
    motivi: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class EsitoDecorrenza:
    data: date | None
    fonti: tuple[dict, ...] = ()
    motivi: tuple[str, ...] = ()
    osservate: tuple[dict, ...] = ()


def _spedizione_corrente(prova, spedizioni, fid, tenant):
    matching = [s for s in spedizioni
                if s.get("tenant") == tenant and s.get("fascicolo_id") == fid and s.get("corrente") is True
                and s.get("tipo_verifica") == "ricevute_gestore" and s.get("verifica_crittografica") is True
                and _msg(s.get("msgid")) == _msg(prova.get("message_id"))
                and s.get("fonti") == prova.get("fonti")
                and s.get("impronta_fonti") == prova.get("impronta_fonti")
                and _text(s.get("revisione_sql"))]
    return matching[0] if len(matching) == 1 else None


def _consegna_corrente(prova, spedizione):
    if not spedizione:
        return None
    acts = [a for a in spedizione.get("atti") or ()
            if a.get("documento_id") == prova.get("atto_documento_id")
            and a.get("sha256") == prova.get("atto_sha256")]
    deliveries = [d for d in spedizione.get("consegne") or ()
                  if d.get("prova_completa") is True
                  and _pec(d.get("destinatario")) == _pec(prova.get("destinatario_pec"))
                  and _text(d.get("codice_fiscale")).upper() == _text(prova.get("destinatario_codice_fiscale")).upper()
                  and d.get("riferimento") == prova.get("riferimento")
                  and d.get("sha256") == prova.get("sha256_ricevuta")
                  and d.get("data") == prova.get("istante_osservato")
                  and d.get("data_perfezionamento") == prova.get("giorno_efficace")]
    return deliveries[0] if len(acts) == len(deliveries) == 1 else None


def decorrenze_da_prove(fatti: Iterable[Any], spedizioni: Iterable[dict], *, fascicolo_id: str, tenant: str) -> list[DecorrenzaNotifica]:
    """La conferma dell'avvocato riguarda la medesima fonte e tutte le sue ancore."""
    shipments = list(spedizioni)
    events = []
    for fatto in fatti:
        if _get(fatto, "campo") != CAMPO or _get(fatto, "origine") != ORIGINE:
            continue
        if _get(fatto, "fascicolo_id") != fascicolo_id or _get(fatto, "verifica") in {"respinta", "ignorata"}:
            continue
        proofs = [p for p in _get(fatto, "prove", []) if isinstance(p, Mapping)
                  and p.get("codice") == "notifica_pec_prova_completa"]
        decision = _decisione(fatto)
        for proof in proofs:
            reasons = []
            shipment = _spedizione_corrente(proof, shipments, fascicolo_id, tenant)
            delivery = _consegna_corrente(proof, shipment)
            if not shipment or not delivery or not proof.get("fonti") or not proof.get("impronta_fonti"):
                reasons.append("fonti_non_correnti")
            if proof.get("prova_completa") is not True or proof.get("verifica_crittografica") is not True:
                reasons.append("prova_non_completa")
            if (decision.get("esito") not in {"verificata", "corretta"}
                    or decision.get("esito") != _get(fatto, "verifica")
                    or not _text(decision.get("dettaglio")) or not _text(_get(fatto, "id"))):
                reasons.append("qualificazione_professionale_mancante")
            selected_day = _text(_get(fatto, "valore"))
            if _date(selected_day) is None:
                reasons.append("data_non_valida")
            if (selected_day != _text(proof.get("giorno_efficace"))
                    and decision.get("esito") != "corretta"):
                reasons.append("data_discordante_dalla_prova")
            if (not _text(proof.get("atto_documento_id")) or not _text(proof.get("atto_sha256"))
                    or not _pec(proof.get("destinatario_pec")) or not _msg(proof.get("message_id"))):
                reasons.append("identita_non_univoca")
            events.append(DecorrenzaNotifica(
                tenant=tenant, fascicolo_id=fascicolo_id, atto_documento_id=_text(proof.get("atto_documento_id")),
                atto_sha256=_text(proof.get("atto_sha256")), destinatario_pec=_pec(proof.get("destinatario_pec")),
                destinatario_codice_fiscale=_text(proof.get("destinatario_codice_fiscale")).upper(),
                message_id=_msg(proof.get("message_id")), data=selected_day,
                istante_osservato=_text(proof.get("istante_osservato")),
                giorno_efficace_prova=_text(proof.get("giorno_efficace")), fatto_id=_text(_get(fatto, "id")),
                fonte_id=_text(proof.get("riferimento")), fonte_sha256=_text(proof.get("sha256_ricevuta")),
                revisione_sql=_text((shipment or {}).get("revisione_sql")),
                impronta_fonti=_text(proof.get("impronta_fonti")), qualificata=not reasons,
                decisione_professionale=_text(decision.get("dettaglio")),
                decisione_esito=_text(decision.get("esito")), motivi=tuple(dict.fromkeys(reasons))))
    return events


def seleziona_notifica(eventi: Iterable[DecorrenzaNotifica | dict], *, fascicolo_id: str = "",
                      atto_documento_id: str = "", destinatario_pec: str = "",
                      destinatario_codice_fiscale: str = "", message_id: str = "",
                      fatto_id: str = "") -> EsitoDecorrenza:
    """I selettori restringono prove già qualificate; non possono creare una data."""
    events = [e.to_dict() if isinstance(e, DecorrenzaNotifica) else dict(e) for e in eventi]
    selectors = {"fascicolo_id": fascicolo_id, "atto_documento_id": atto_documento_id,
                 "destinatario_pec": _pec(destinatario_pec),
                 "destinatario_codice_fiscale": _text(destinatario_codice_fiscale).upper(),
                 "message_id": _msg(message_id), "fatto_id": fatto_id}
    events = [e for e in events if all(not value or _text(e.get(key)) == value for key, value in selectors.items())]
    observations = tuple(events)
    qualified = [e for e in events if e.get("qualificata") is True and _date(e.get("data")) is not None]
    if not qualified:
        reasons = tuple(dict.fromkeys(reason for e in events for reason in e.get("motivi") or ()))
        return EsitoDecorrenza(None, motivi=reasons or ("perfezionamento_notifica_non_disponibile",), osservate=observations)
    scopes = (
        ({e.get("tenant") for e in qualified}, "fonti_di_studi_diversi"),
        ({e.get("fascicolo_id") for e in qualified}, "fascicolo_da_selezionare"),
        ({e.get("atto_documento_id") for e in qualified}, "atto_da_selezionare"),
        ({(e.get("destinatario_pec"), e.get("destinatario_codice_fiscale")) for e in qualified}, "destinatario_da_selezionare"),
        ({e.get("message_id") for e in qualified}, "tentativo_da_selezionare"),
        ({e["data"] for e in qualified}, "date_discordanti"),
    )
    ambiguous = tuple(reason for identities, reason in scopes if len(identities) > 1)
    if ambiguous:
        return EsitoDecorrenza(None, motivi=ambiguous, osservate=observations)
    # Duplicati dello stesso fatto non generano più termini.
    distinct = {(e.get("fatto_id"), e.get("revisione_sql"), e.get("fonte_id")): e for e in qualified}
    return EsitoDecorrenza(_date(qualified[0]["data"]), tuple(distinct.values()), osservate=observations)


def descrivi_motivi(motivi: Iterable[str]) -> str:
    labels = {
        "fonti_di_studi_diversi": "Le fonti appartengono a studi diversi e non possono essere combinate.",
        "fascicolo_da_selezionare": "Le fonti appartengono a fascicoli diversi.",
        "fonti_non_correnti": "Le fonti della notifica sono cambiate: occorre riesaminare la prova corrente.",
        "prova_non_completa": "Manca una prova completa della notifica al destinatario.",
        "qualificazione_professionale_mancante": "La data PEC osservata richiede la conferma professionale della decorrenza.",
        "data_non_valida": "La data registrata non è valida.",
        "data_discordante_dalla_prova": "La data registrata non coincide con la prova qualificata.",
        "identita_non_univoca": "Atto, destinatario o tentativo non sono identificati univocamente.",
        "atto_da_selezionare": "Sono presenti notifiche di atti diversi: selezionare l'atto pertinente.",
        "destinatario_da_selezionare": "Sono presenti destinatari diversi: selezionare quello pertinente.",
        "tentativo_da_selezionare": "Sono presenti più tentativi di notifica: selezionare quello pertinente.",
        "date_discordanti": "Le date di decorrenza sono discordanti e richiedono una scelta esplicita.",
        "perfezionamento_notifica_non_disponibile": "Non risulta una decorrenza di notifica corrente e qualificata.",
    }
    return " ".join(labels.get(reason, "La decorrenza richiede verifica.") for reason in dict.fromkeys(motivi))


def selettori_decorrenza(valori):
    """Una richiesta può selezionare una prova salvata; non può fornire esiti o date."""
    selection = valori.get("decorrenza_notifica") if isinstance(valori, dict) else None
    if not isinstance(selection, dict):
        return {}
    keys = ("atto_documento_id", "destinatario_pec", "destinatario_codice_fiscale", "message_id", "fatto_id")
    return {key: str(selection[key]).strip() for key in keys
            if isinstance(selection.get(key), str) and selection[key].strip()}
