"""Creazione di una scheda soggetto dai campi dell'anagrafica nativa."""
from web.services.territorio_forms import address_fields_from_form


def crea_soggetto_da_campi(soggetti, tipo, form, *, collegamento=None):
    from pct.clienti import Indirizzo, Recapiti

    indirizzo = Indirizzo(**address_fields_from_form(form))
    recapiti = Recapiti(
        telefono=form.get("telefono", ""),
        cellulare=form.get("cellulare", ""),
        email=form.get("email", ""),
        pec=form.get("pec", ""),
        fax=form.get("fax", ""),
        sito_web=form.get("sito_web", ""),
    )
    tag = [item.strip() for item in form.get("tag", "").split(",") if item.strip()]
    return soggetti.crea(
        tipo=tipo,
        **({"collegamento": collegamento} if collegamento else {}),
        nome=form.get("nome", ""),
        cognome=form.get("cognome", ""),
        codice_fiscale=form.get("codice_fiscale", ""),
        data_nascita=form.get("data_nascita", ""),
        luogo_nascita=form.get("luogo_nascita", ""),
        provincia_nascita=form.get("provincia_nascita", ""),
        sesso=form.get("sesso", ""),
        ragione_sociale=form.get("ragione_sociale", ""),
        partita_iva=form.get("partita_iva", ""),
        forma_giuridica=form.get("forma_giuridica", ""),
        rappresentante_legale=form.get("rappresentante_legale", ""),
        qualifica=form.get("qualifica", ""),
        ordine=form.get("ordine", ""),
        numero_iscrizione=form.get("numero_iscrizione", ""),
        indirizzo=indirizzo,
        recapiti=recapiti,
        id_cliente="",
        note=form.get("note", ""),
        tag=tag,
    )
