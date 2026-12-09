"""Qualificazione professionale delle decorrenze PEC, distinta dalla prova del trasporto.

Consulta esclusivamente fatti e prove SQL correnti. Le decisioni e l'evento
per i presidi sono pubblicati nella stessa transazione del registro letture.
Il controllo ripetuto delle prove esterne non promette atomicità tra database.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import replace
from urllib.parse import quote

from flask import g, has_request_context

from pct.decorrenze_notifica import CAMPO, ORIGINE, decorrenze_da_prove
from pct.formatting import format_date_it, format_datetime_it
from pct.registro_letture.modello import impronta_oggetto

_AMBITO = "decorrenza_notifica"
_MANCANTE = "qualificazione_professionale_mancante"


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), default=str).encode()).hexdigest()


def _attore():
    return g.get("utente_corrente") if has_request_context() else None


def _puo_decidere():
    actor = _attore()
    return bool(actor and all(actor.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")))


def _fascicolo_corrente(fid):
    from web.helpers import get_fascicoli
    from web.services.clienti_visibilita import cliente_visibile

    fascicolo = get_fascicoli().get(fid)
    if not fascicolo or (getattr(fascicolo, "id_cliente", "") and not cliente_visibile(fascicolo.id_cliente)):
        raise PermissionError("Il fascicolo non è consultabile con il profilo attivo.")
    return fascicolo


def _fonti(fascicolo, registro):
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.registro_letture_runtime import tenant_corrente

    fatti = registro.fatti(tenant_corrente(), str(fascicolo.id), campo=CAMPO, verifiche=None)
    if not any(f.origine == ORIGINE for f in fatti):
        return {}, []
    # Le decisioni ignorate restano escluse dalla lista e dai consumatori.
    spedizioni = spedizioni_fascicolo_salvate(fascicolo)
    eventi = decorrenze_da_prove(fatti, spedizioni, fascicolo_id=str(fascicolo.id), tenant=_tenant_id())
    return {f.id: f for f in fatti}, eventi


def _ancore(evento):
    return {key: value for key, value in evento.to_dict().items()
            if key not in {"qualificata", "decisione_professionale", "decisione_esito", "motivi", "data"}}


def _revisione(fatto, evento):
    return _digest({"ancore": _ancore(evento), "fonte": fatto.sha256, "valore": fatto.valore,
                    "verifica": fatto.verifica, "prove": fatto.prove})


def _ammissibile(evento):
    return not (set(evento.motivi) - {_MANCANTE})


def _documento(fascicolo, ident):
    return next((d for d in getattr(fascicolo, "documenti", ()) or ()
                 if str(d.id) == str(ident) and not getattr(d, "eliminato_il", "")), None)


def _link_documento(fid, documento):
    return (f"/fascicoli/{quote(fid, safe='')}/documenti/{quote(str(documento.id), safe='')}/visualizza"
            if documento is not None else "")


def qualificazioni_fascicolo(fascicolo, *, registro, fatti=None):
    """Basi forti utilizzabili su scelta professionale; nessun nuovo pendente del lettore."""
    if fatti is not None and not any(f.campo == CAMPO and f.origine == ORIGINE for f in fatti):
        return {"fascicolo_id": str(fascicolo.id), "items": [], "puo_decidere": _puo_decidere()}
    actor = _attore()
    if actor is None or not actor.ha_permesso("fascicoli.leggi"):
        # La sezione propone decisioni al professionista autenticato. I job e
        # gli accessi con sola API key non devono aggiungere questa proiezione.
        return {"fascicolo_id": str(fascicolo.id), "items": [], "puo_decidere": False}
    try:
        fascicolo = _fascicolo_corrente(str(fascicolo.id))
    except PermissionError:
        return {"fascicolo_id": str(fascicolo.id), "items": [], "puo_decidere": False}
    fatti, eventi = _fonti(fascicolo, registro)
    conteggio = Counter(e.fatto_id for e in eventi)
    righe = []
    for evento in eventi:
        if not _ammissibile(evento) or conteggio[evento.fatto_id] != 1:
            continue
        fatto = fatti[evento.fatto_id]
        atto = _documento(fascicolo, evento.atto_documento_id)
        fonte = _documento(fascicolo, fatto.oggetto_id) if fatto.tipo == "documento" else None
        # Il riferimento completo della prova resta nei fatti; la UI riceve solo
        # il contesto necessario e collegamenti risolti da metadati autorevoli.
        righe.append({
            "id": fatto.id, "revisione": _revisione(fatto, evento),
            "stato": "qualificata" if evento.qualificata else "da_qualificare",
            "data": evento.data, "data_it": format_date_it(evento.data),
            "istante_it": format_datetime_it(evento.istante_osservato),
            "atto_id": evento.atto_documento_id,
            "atto": str(getattr(atto, "nome", "") or evento.atto_documento_id),
            "atto_url": _link_documento(str(fascicolo.id), atto),
            "destinatario_pec": evento.destinatario_pec,
            "destinatario_codice_fiscale": evento.destinatario_codice_fiscale,
            "message_id": evento.message_id,
            "fonte": str(getattr(fonte, "nome", "") or evento.fonte_id),
            "fonte_url": _link_documento(str(fascicolo.id), fonte),
            "motivo": ("Decorrenza qualificata dall’avvocato per questo atto e destinatario."
                       if evento.qualificata else
                       "La prova del trasporto è verificata. Per calcolare un termine dalla notifica "
                       "occorre qualificare la decorrenza riferita a questo atto e destinatario."),
        })
    return {"fascicolo_id": str(fascicolo.id),
            "items": sorted(righe, key=lambda r: (r["data"], r["atto_id"], r["destinatario_pec"], r["id"])),
            "puo_decidere": _puo_decidere()}


def _fatto_bloccato(registro, conn, tenant, fid, fatto_id):
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute(
        "SELECT * FROM letture_fatti WHERE tenant_id=? AND fascicolo_id=? AND id=?" + lock,
        (tenant, fid, fatto_id)).fetchone()
    if row is None:
        raise ValueError("Fatto non trovato nel fascicolo.")
    return registro._fatto(dict(row))


def _blocca_evento(registro, conn, tenant, fid):
    # Stesso ordine dei produttori: evento, fonte, fatto. Nessuna attesa sul
    # lock dell'evento dopo aver già bloccato una fonte o il suo fatto.
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute(
        "SELECT fascicolo_id FROM letture_eventi WHERE tenant_id=? AND fascicolo_id=?" + lock,
        (tenant, fid)).fetchone()
    if row is None:
        # Anche un archivio storico senza evento ha un aggancio persistente.
        # Se il CAS viene rifiutato, questa creazione viene annullata con esso.
        registro.accoda_evento(tenant, fid, presidi=True)
    return row is None


def _fonte_corrente(registro, conn, tenant, fid, identita):
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    row = conn.execute(
        "SELECT sha256,sha256_archivio,dimensione,presente FROM letture_oggetti "
        "WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=?" + lock,
        (tenant, fid, identita["tipo"], identita["oggetto_id"])).fetchone()
    if not row or not row["presente"] or impronta_oggetto(dict(row)) != identita["sha256"]:
        raise ValueError("La fonte del fatto è cambiata. Ricarica le letture prima di decidere.")


def _evento_provato(fascicolo, fatto):
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate
    from web.services.notification_presidia_runtime import _tenant_id

    # Per il solo controllo di un replay ignorato si esamina la prova conservata,
    # senza rendere nuovamente utilizzabile la decisione nei calcolatori.
    controllato = replace(fatto, verifica="verificata") if fatto.verifica == "ignorata" else fatto
    eventi = decorrenze_da_prove([controllato], spedizioni_fascicolo_salvate(fascicolo),
                                fascicolo_id=str(fascicolo.id), tenant=_tenant_id())
    if len(eventi) != 1 or not _ammissibile(eventi[0]):
        raise ValueError("La prova della decorrenza non è completa e corrente. Ricarica le letture.")
    return eventi[0]


def decidi_qualificazione(
    fatto_id, *, esito, valore, fascicolo_id, registro, qualificazione,
):
    """Restituisce None per i fatti ordinari; il client non può fornire prove o fiducia."""
    from web.services.registro_letture_runtime import tenant_corrente, utente_corrente_id

    tenant, fid = tenant_corrente(), str(fascicolo_id or "").strip()
    with registro.connection() as conn:
        row = conn.execute(
            "SELECT campo,origine,fascicolo_id,tipo,oggetto_id,sha256 FROM letture_fatti "
            "WHERE tenant_id=? AND id=?", (tenant, fatto_id)).fetchone()
    if row is None or row["campo"] != CAMPO or row["origine"] != ORIGINE:
        if qualificazione is not None:
            raise ValueError("La richiesta di qualificazione non corrisponde a una decorrenza PEC.")
        return None
    if not _puo_decidere() or not str(utente_corrente_id() or "").strip():
        raise PermissionError("La qualificazione richiede il permesso di modificare il fascicolo.")
    if not fid:
        raise ValueError("Indica il fascicolo della decorrenza.")
    if (not isinstance(qualificazione, dict) or set(qualificazione) != {"revisione"}
            or not isinstance(qualificazione["revisione"], str)
            or len(qualificazione["revisione"]) != 64):
        raise ValueError("Qualifica la decorrenza dalla sezione Letture e verifiche aggiornata.")
    revisione = qualificazione["revisione"]
    richiesta = _digest({"revisione": revisione, "esito": esito, "valore": valore})
    identita = dict(row)
    if identita["fascicolo_id"] != fid:
        raise ValueError("Fatto non trovato nel fascicolo.")
    with registro.transazione_pubblicazione() as conn:
        evento_creato = _blocca_evento(registro, conn, tenant, fid)
        _fonte_corrente(registro, conn, tenant, fid, identita)
        fatto = _fatto_bloccato(registro, conn, tenant, fid, fatto_id)
        if (fatto.tipo, fatto.oggetto_id, fatto.sha256) != (
                identita["tipo"], identita["oggetto_id"], identita["sha256"]):
            raise ValueError("La fonte del fatto è cambiata. Ricarica le letture prima di decidere.")
        fascicolo = _fascicolo_corrente(fid)
        evento = _evento_provato(fascicolo, fatto)
        impronta_prova = _digest(_ancore(evento))
        decisioni = [p for p in fatto.prove if p.get("codice") == "decisione_avvocato"]
        ultima = decisioni[-1] if decisioni else {}
        if (ultima.get("ambito") == _AMBITO and ultima.get("richiesta") == richiesta
                and ultima.get("impronta_prova") == impronta_prova):
            return fatto.to_dict()
        if revisione != _revisione(fatto, evento):
            raise ValueError("La decorrenza o la sua decisione sono cambiate. Ricarica le letture.")
        deciso = registro.decidi_fatto(tenant, fatto_id, verifica=esito, valore=valore,
                                       utente_id=utente_corrente_id(), fascicolo_id=fid)
        raw = conn.execute("SELECT prove_json FROM letture_fatti WHERE tenant_id=? AND id=?",
                           (tenant, fatto_id)).fetchone()
        prove = json.loads(raw["prove_json"])
        prove[-1].update(ambito=_AMBITO, richiesta=richiesta, revisione_richiesta=revisione,
                         impronta_prova=impronta_prova)
        conn.execute("UPDATE letture_fatti SET prove_json=? WHERE tenant_id=? AND id=?",
                     (json.dumps(prove, ensure_ascii=False, sort_keys=True), tenant, fatto_id))
        # Metadati freschi prima dell'ack: un'altra fonte cambiata non viene
        # accettata per il solo fatto che la ricevuta selezionata è invariata.
        recente = _evento_provato(_fascicolo_corrente(fid), fatto)
        if _digest(_ancore(recente)) != impronta_prova:
            raise ValueError("Le prove sono cambiate durante la decisione. Ricarica le letture.")
        if not evento_creato:
            registro.accoda_evento(tenant, fid, presidi=True)
        return {**deciso.to_dict(), "prove": prove}
