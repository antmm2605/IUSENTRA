"""Raccordo dei motori con la prenotazione SQL della singola fonte."""
from contextlib import contextmanager

from pct.registro_letture.controller_modello import (
    FonteSuperata, PrenotazionePersa, StatoPrenotazione,
)
from web.services.archivio_letture_tentativi import errore_di_sistema, lettura_non_riuscita


def oggetto_letto(registro, tenant, fascicolo, oggetto):
    """Il digest può avanzare soltanto tramite l'associazione CAS del file letto."""
    claim = registro.lettura_corrente()
    corrente = registro.oggetto(tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id)
    if (not corrente or not corrente.presente or not claim
            or claim.chiave[:4] != (str(tenant), str(fascicolo), oggetto.tipo, oggetto.oggetto_id)
            or corrente.impronta != claim.impronta):
        raise FonteSuperata("La fonte è cambiata durante la lettura.")
    return corrente


@contextmanager
def lettura_prenotata(registro, tenant, fascicolo, oggetto, lettore, versione, conteggi):
    esito = registro.prenota_lettura(tenant, fascicolo, oggetto, lettore)
    if esito.stato != StatoPrenotazione.ACQUISITA:
        yield False
        return
    with registro.lettura_in_corso(esito.prenotazione):
        try:
            yield True
        except PrenotazionePersa:
            # Nessuna ricevuta negativa e nessuna cache di un altro lavoratore.
            raise
        except Exception as exc:
            claim = registro.lettura_corrente()
            if errore_di_sistema(exc):
                registro.rilascia_lettura(claim)
                raise
            corrente = oggetto_letto(registro, tenant, fascicolo, oggetto)
            chiuso = lettura_non_riuscita(registro, tenant, fascicolo, corrente, lettore, versione, exc)
            campo = "chiusi_per_errore" if chiuso else "errori_temporanei"
            conteggi[campo] = int(conteggi.get(campo) or 0) + 1


@contextmanager
def pubblicazione_derivata():
    """Tiene il fence del worker durante la transazione del consumer, senza estrarre testi."""
    from pct.registro_letture.pubblicazione import ha_evento_in_corso

    if not ha_evento_in_corso():
        yield
        return
    from web.services.registro_letture_runtime import registro_corrente

    current = registro_corrente(sola_lettura=True)
    if current.evento_corrente() is None:
        raise PrenotazionePersa("Il consumer non appartiene allo studio dell'evento corrente")
    with registro_corrente().pubblicazione_evento():
        yield
