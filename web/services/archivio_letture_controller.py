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


def _fonte_saltata(registro, claim, conteggi, *, incolpevole=False):
    """La sola fonte cambiata durante la lettura: token rilasciato, nessuna ricevuta, il giro prosegue."""
    registro.rilascia_lettura(claim, incolpevole=incolpevole)
    conteggi["fonti_cambiate"] = int(conteggi.get("fonti_cambiate") or 0) + 1


@contextmanager
def lettura_prenotata(registro, tenant, fascicolo, oggetto, lettore, versione, conteggi):
    """Una fonte per volta: il guasto di un documento resta suo e gli altri oggetti del fascicolo proseguono.

    Classificazione unica in ``pct/document_intelligence/guasti.py``. Una fonte cambiata mentre la si legge si
    salta (la riprende il giro successivo, con l'inventario riallineato); solo la perdita della prenotazione
    del fascicolo o un guasto di sistema risalgono al giro, sempre dopo aver rilasciato il proprio token.
    """
    from pct.document_intelligence.guasti import (
        CODICE_LETTORE_CADUTO, TENTATIVI_INTERROTTI_MASSIMI, registra_nel_log,
    )
    from pct.document_intelligence.motivi_lettura import motivo_per_avvocato

    try:
        esito = registro.prenota_lettura(tenant, fascicolo, oggetto, lettore)
    except FonteSuperata:
        conteggi["fonti_cambiate"] = int(conteggi.get("fonti_cambiate") or 0) + 1
        yield False
        return
    if esito.stato != StatoPrenotazione.ACQUISITA:
        yield False
        return
    claim = esito.prenotazione
    with registro.lettura_in_corso(claim):
        yielded = False
        try:
            if claim.tentativi > TENTATIVI_INTERROTTI_MASSIMI:
                # Le letture precedenti di questa revisione non si sono mai concluse (lettore caduto, memoria
                # esaurita): l'oggetto si chiude senza riaprirlo, il fascicolo prosegue.
                registro.segna_letto(
                    tenant, fascicolo, oggetto_letto(registro, tenant, fascicolo, oggetto), lettore,
                    stato="non_leggibile", versione=versione,
                    esito={"error_code": CODICE_LETTORE_CADUTO, "motivo": motivo_per_avvocato(CODICE_LETTORE_CADUTO),
                           "causa": f"{claim.tentativi - 1} letture interrotte senza esito"})
                conteggi["chiusi_per_errore"] = int(conteggi.get("chiusi_per_errore") or 0) + 1
                yielded = True
                yield False
                return
            yielded = True
            yield True
        except FonteSuperata:
            _fonte_saltata(registro, claim, conteggi)
            if not yielded:
                yield False
        except PrenotazionePersa:
            # Nessuna ricevuta negativa e nessuna cache di un altro lavoratore; il proprio token si libera.
            registro.rilascia_lettura(claim)
            raise
        except Exception as exc:
            guasto = registra_nel_log(exc, fascicolo=str(fascicolo), documento=oggetto.oggetto_id, lettore=lettore)
            if guasto.sistema:
                registro.rilascia_lettura(claim, incolpevole=not isinstance(exc, MemoryError))
                raise
            try:
                corrente = oggetto_letto(registro, tenant, fascicolo, oggetto)
                chiuso = lettura_non_riuscita(registro, tenant, fascicolo, corrente, lettore, versione, exc)
            except FonteSuperata:
                _fonte_saltata(registro, claim, conteggi)
            except PrenotazionePersa:
                registro.rilascia_lettura(claim)
                raise
            else:
                campo = "chiusi_per_errore" if chiuso else "errori_temporanei"
                conteggi[campo] = int(conteggi.get(campo) or 0) + 1
            if not yielded:
                yield False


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
