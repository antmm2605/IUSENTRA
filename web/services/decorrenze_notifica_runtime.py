"""Caricamento autorevole delle decorrenze: soli fatti e prove SQL correnti."""
from __future__ import annotations

from pct.decorrenze_notifica import CAMPO, ORIGINE, decorrenze_da_prove


def decorrenze_fascicolo(fascicolo, *, fatti=None):
    if fascicolo is None:
        return []
    if fatti is None:
        from web.services.archivio_letture_runtime import fatti_fascicolo
        fatti = fatti_fascicolo(fascicolo)
    fatti = list(fatti)
    def value(item, key):
        return item.get(key) if isinstance(item, dict) else getattr(item, key, None)
    if not any(value(f, "campo") == CAMPO and value(f, "origine") == ORIGINE for f in fatti):
        return []
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.notifiche_pec_storiche_fonti import spedizioni_fascicolo_salvate
    # Il loader verifica inventario completo e tenant nativo, senza DDL o file originali.
    from web.services.registro_letture_runtime import registro_consultivo, registro_corrente, tenant_corrente
    with registro_consultivo():
        # Le proiezioni canoniche possono unire più fonti: la decisione deve
        # appartenere alla riga SQL esatta, non trasferirsi a un'altra prova.
        originali = registro_corrente().fatti(
            tenant_corrente(), str(fascicolo.id), campo=CAMPO, verifiche=None)
    shipments = spedizioni_fascicolo_salvate(fascicolo)
    return decorrenze_da_prove(originali, shipments, fascicolo_id=str(fascicolo.id), tenant=_tenant_id())
