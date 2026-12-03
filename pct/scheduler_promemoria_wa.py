"""Esecuzione dei promemoria WhatsApp con la configurazione dello studio."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from pct.agenda import Agenda
from pct.clienti import GestioneClienti
from pct.config_studio import GestioneConfigStudio
from pct.notifiche_wa import ConfigWA, promemoria_appuntamenti_di_domani
from pct.prima_nota_transition import prima_nota_source_lock
from pct.registro_notifiche_whatsapp import aggiungi_al_registro_whatsapp


def _prenota_giornata(marker: Path, giorno: str) -> bool:
    with prima_nota_source_lock(marker):
        if marker.is_file() and marker.read_text(encoding="ascii").strip() == giorno:
            return False
        temporaneo = None
        try:
            with tempfile.NamedTemporaryFile(dir=marker.parent, delete=False) as handle:
                temporaneo = Path(handle.name)
                handle.write(giorno.encode("ascii"))
                handle.flush()
                os.fsync(handle.fileno())
            temporaneo.replace(marker)
        finally:
            if temporaneo is not None:
                temporaneo.unlink(missing_ok=True)
        return True


def esegui_promemoria_studio(
    paths: dict, ora: datetime, *, backend: Callable[[], Any], mirror: Callable[[dict, str, str], str],
    usa_orario_studio: bool = True,
) -> dict[str, int] | None:
    raw = paths.get("STUDIO_CONFIG") or paths.get("CONFIG_STUDIO_DB")
    if not raw or not Path(raw).is_file():
        return None
    with prima_nota_source_lock(raw):
        studio = GestioneConfigStudio(str(raw)).config
    if not studio.scheduler.wa_reminder_abilitato:
        return None
    if usa_orario_studio and studio.scheduler.wa_reminder_ora != ora.strftime("%H:%M"):
        return None

    wa = studio.whatsapp
    config = ConfigWA(twilio_sid=wa.twilio_sid, twilio_token=wa.twilio_token,
                      twilio_numero=wa.twilio_numero, callmebot_key=wa.callmebot_key)
    if not (config.ha_twilio or config.ha_callmebot):
        return {"inviati": 0, "errori": 1}

    registro = Path(mirror(paths, "NOTIFICHE_LOG", "notifiche/log.json"))
    db = backend()
    agenda = Agenda(db_path=mirror(paths, "AGENDA_DB", "agenda/appuntamenti.json"), studio_db=db)
    clienti = GestioneClienti(db_path=mirror(paths, "CLIENTI_DB", "clienti/anagrafica.json"), studio_db=db)
    oggi = ora.date()
    marker = Path(raw).with_name("promemoria_whatsapp_ultima_giornata")
    # Una consegna può essere riuscita anche se l'invio successivo fallisce.
    # Prenotiamo il giorno prima del trasporto per non ripetere una consegna.
    if not _prenota_giornata(marker, oggi.isoformat()):
        return None

    risultati = promemoria_appuntamenti_di_domani(
        agenda, clienti.get, config, studio.studio.nome or "IUSENTRA", oggi=oggi,
    )
    aggiungi_al_registro_whatsapp(registro, [
        {
            "ts": ora.isoformat(),
            "tipo": "promemoria_appuntamento",
            "cliente": voce["cliente"],
            "numero": voce["numero"],
            "id_appuntamento": voce["id_appuntamento"],
            "esito": {"ok": voce["esito"].get("ok")},
            "origine": "scheduler",
        }
        for voce in risultati
    ])
    inviati = sum(voce["esito"].get("ok") is True for voce in risultati)
    return {"inviati": inviati, "errori": len(risultati) - inviati}
