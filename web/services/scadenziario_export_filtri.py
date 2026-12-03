"""Selezione condivisa per le viste filtrate e i download dello Scadenziario."""
from __future__ import annotations

from collections.abc import Mapping


def scadenze_visibili_filtrate(scadenziario, carica_fascicoli, utente, filtri: Mapping[str, str]):
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.react_scadenziario_bridge import (
        _all_scadenze, _filtered_scadenze, build_react_scadenziario_payload,
    )

    id_cliente = filtri.get("id_cliente", "").strip()
    if id_cliente and not cliente_visibile(id_cliente):
        return [], {}
    puo_leggere_fascicoli = bool(utente and utente.ha_permesso("fascicoli.leggi"))
    fascicoli, visibilita, base = {}, {}, []
    gestore_fascicoli = None
    for voce in _all_scadenze(scadenziario):
        fid = voce.id_fascicolo
        if not fid:
            if not id_cliente:
                base.append(voce)
            continue
        if not puo_leggere_fascicoli:
            continue
        if fid not in visibilita:
            if gestore_fascicoli is None:
                gestore_fascicoli = carica_fascicoli()
            fascicolo = gestore_fascicoli.get(fid)
            visibilita[fid] = bool(
                fascicolo and (not id_cliente or fascicolo.id_cliente == id_cliente)
                and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente))
            )
            if visibilita[fid]:
                fascicoli[fid] = fascicolo
        if visibilita[fid]:
            base.append(voce)
    risultati, query = _filtered_scadenze(scadenziario, filtri, base_items=base)
    if query["q"]:
        from pathlib import Path

        from web.blueprints.api_v1_react import _tenant_runtime_label
        from web.helpers import get_agenda, get_utenti
        from web.services.tenant_paths import tenant_data_path

        email_db = Path(tenant_data_path("EMAIL_CASELLA_DB", "./email/casella.json", require_tenant=True))
        payload = build_react_scadenziario_payload(
            gestione_scadenziario=scadenziario,
            gestione_fascicoli=fascicoli,
            gestione_utenti=get_utenti(carica_audit=False),
            gestione_agenda=get_agenda(),
            query_args={**filtri, "calcolatore": "0", "compatto": "0"},
            pec_audit_db=str(email_db.parent / "pec_audit.sqlite"),
            tenant_id=_tenant_runtime_label(),
            proposta_visibile=lambda _: False,
            scadenze_visibili=risultati,
        )
        ids = {voce["id"] for voce in payload["items"]}
        risultati = [voce for voce in risultati if str(voce.id) in ids]
    return risultati, fascicoli
