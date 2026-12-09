"""Proietta nell'archivio i riscontri PEC già verificati dal motore incrementale."""

from __future__ import annotations

from pct.registro_letture.fatti_repository import Fatto

_CAMPO = "riscontro_notifica_pec_storica"


def registra_riscontri_notifiche(fascicolo, registro, tenant: str) -> int:
    from pct.registro_letture.controller_modello import FonteSuperata
    from pct.registro_letture.pubblicazione import identita
    from web.services.archivio_letture_runtime import _formato_documento
    from web.services.notifiche_pec_storiche_fatti import verifica_inventario
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    fascicolo_id = str(fascicolo.id)
    documenti = {str(d.id): d for d in fascicolo.documenti if _formato_documento(d) == ".eml"}
    if not documenti:
        return 0
    if tenant != tenant_corrente() or identita(registro) != identita(registro_corrente(sola_lettura=True)):
        raise FonteSuperata("Studio del riscontro PEC discordante con il registro corrente")
    oggetti = registro.oggetti(tenant, fascicolo_id)
    correnti = {o.oggetto_id: o for o in oggetti if o.presente and o.tipo == "documento"}
    riscontri = {}
    for spedizione in spedizioni_fascicolo_salvate(fascicolo):
        if not (spedizione.get("corrente") and spedizione.get("provata")
                and spedizione.get("verifica_crittografica") and spedizione.get("fascicolo_id") == fascicolo_id):
            continue
        invio, rac = spedizione.get("invio") or {}, spedizione.get("accettazione") or {}
        consegne = spedizione.get("consegne") or []
        oid = invio.get("riferimento") if invio.get("riferimento") in documenti else rac.get("riferimento")
        fonti_eml = [rac, *consegne, *([invio] if oid == invio.get("riferimento") else [])]
        if oid not in documenti or not consegne or not all(
            voce.get("riferimento") in documenti and voce.get("riferimento") in correnti
            and voce.get("sha256") == correnti[voce["riferimento"]].sha256
            for voce in fonti_eml
        ):
            continue
        prova = {
            "accettazione_id": rac["riferimento"], "accettazione_data": rac["data"],
            "consegne": [{"documento_id": r["riferimento"], "data": r["data"]} for r in consegne],
            "impronte_allegati": sorted({a["sha256"] for a in spedizione["atti"]}
                                         | {spedizione["relata"]["sha256"]}),
            "impronte_eml": {r["riferimento"]: r["sha256"] for r in fonti_eml},
            "fonte": "notifiche_pec_gestore_sql",
        }
        if oid != invio.get("riferimento"):
            prova["originale_nella_ricevuta"] = True
        riscontri[oid] = prova

    scritti = 0
    with registro.pubblicazione_evento() as conn:
        verifica_inventario(registro, conn, tenant, fascicolo_id, oggetti)
        precedenti = {f.oggetto_id: f for f in registro.fatti(tenant, fascicolo_id, campo=_CAMPO, verifiche=None)}
        for oid in (precedenti.keys() | riscontri.keys()) & documenti.keys():
            oggetto = correnti.get(oid)
            if oggetto is None:
                continue
            prova = riscontri.get(oid)
            fatti = []
            if prova:
                fatti.append(Fatto(
                    categoria="metadato_fascicolo", campo=_CAMPO, valore=oggetto.impronta,
                    etichetta="Riscontro documentale della notifica PEC",
                    origine="ricevute_pec_originali", verifica="plausibile", prove=[prova],
                ))
            precedente = precedenti.get(oid)
            if precedente and fatti and precedente.sha256 == oggetto.impronta and precedente.prove == fatti[0].prove:
                continue
            if precedente is None and not fatti:
                continue
            esito = registro.registra_fatti(tenant, fascicolo_id, oggetto, "pec", fatti,
                                            versione="notifiche_storiche_v3_sql", campo=_CAMPO)
            scritti += esito["nuovi"] + esito["aggiornati"] + esito["rimossi"]
    return scritti
