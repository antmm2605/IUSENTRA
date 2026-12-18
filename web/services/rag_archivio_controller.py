"""Consegna RAG da testo salvato: prenotazione per documento, senza originali."""
from __future__ import annotations

from contextlib import contextmanager, suppress

from pct.registro_letture.consegne_prenotazioni import prenota, rilascia, verifica
from pct.registro_letture.controller_modello import Prenotazione, PrenotazionePersa, PresidiNonDisponibili
from pct.registro_letture.pubblicazione import verifica_fonte


@contextmanager
def pubblicazione_testo(registro, tenant, fascicolo, oggetto, *, recupero=False):
    """Serializza il solo destinatario derivato, senza riaprire letture positive.

    La fonte originale resta letta. Un recupero esplicito può ricostruire i
    frammenti dal testo SQL; la chiave include studio, fascicolo e documento.
    Le scritture RAG sono idempotenti: se il processo termina dopo il commit
    del destinatario, la ripresa usa la stessa identità e non legge il file.
    """
    target = "rag_locale:" + oggetto.oggetto_id
    claim = prenota(registro, tenant, fascicolo, target, secondi=600)
    if claim is None:
        raise PresidiNonDisponibili("Consegna dei testi a Lex già in corso.")
    source = Prenotazione(str(tenant), str(fascicolo), oggetto.tipo,
                          oggetto.oggetto_id, oggetto.impronta, "rag_locale", "")
    try:
        with registro.transazione_pubblicazione() as conn:
            verifica(registro, conn, claim)
            verifica_fonte(registro, conn, source)
            previous = conn.execute(
                "SELECT stato FROM letture WHERE tenant_id=? AND fascicolo_id=? "
                "AND tipo=? AND oggetto_id=? AND sha256=? AND lettore='rag_locale'",
                (tenant, fascicolo, oggetto.tipo, oggetto.oggetto_id, oggetto.impronta),
            ).fetchone()
            # Il controllo si ripete dopo la prenotazione: due processi possono
            # aver costruito la stessa lista di pendenti prima del primo commit.
            allowed = recupero or not previous or previous["stato"] != "letto"
            yield allowed
            verifica(registro, conn, claim)
            verifica_fonte(registro, conn, source)
            conn.execute(
                "UPDATE letture_consegne_lavori SET token='',lease_until='',aggiornato_il=? "
                "WHERE tenant_id=? AND fascicolo_id=? AND presidio=? AND token=? AND generazione=?",
                (registro._adesso(), *claim.chiave, claim.token, claim.generazione),
            )
    except BaseException:
        with suppress(PrenotazionePersa):
            rilascia(registro, claim)
        raise
