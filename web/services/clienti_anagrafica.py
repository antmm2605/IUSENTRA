"""Creazione del cliente con tutti i campi del modulo anagrafico."""
from pct.clienti import DocumentoIdentita, Indirizzo, Recapiti, TipoDocumento
from web.services.territorio_forms import address_fields_from_form

_DATI_CLIENTE = (
    "nome", "cognome", "ragione_sociale", "codice_fiscale", "partita_iva", "forma_giuridica",
    "data_nascita", "luogo_nascita", "provincia_nascita", "sesso", "nazionalita",
    "rappresentante_legale", "cf_rappresentante", "avvocato_referente", "provenienza", "note",
)
_RECAPITI = ("telefono", "cellulare", "email", "pec", "fax", "sito_web")
_DOCUMENTO = ("numero", "rilasciato_da", "data_rilascio", "data_scadenza")


def crea_cliente_da_campi(gestore, tipo, form):
    dati = {chiave: form.get(chiave, "") for chiave in _DATI_CLIENTE}
    dati["nazionalita"] = form.get("nazionalita", "Italiana")
    dati["cf_rappresentante"] = dati["cf_rappresentante"].upper()
    dati["indirizzo_residenza"] = Indirizzo(**address_fields_from_form(form))
    dati["indirizzo_domicilio"] = Indirizzo(**address_fields_from_form(form, "dom_"))
    dati["indirizzo_sede_legale"] = Indirizzo(**address_fields_from_form(form, "sl_"))
    dati["recapiti"] = Recapiti(**{chiave: form.get(chiave, "") for chiave in _RECAPITI})
    documento = {chiave: form.get(f"doc_{chiave}", "") for chiave in _DOCUMENTO}
    if any(documento.values()):
        dati["documento"] = DocumentoIdentita(
            tipo=TipoDocumento(form.get("doc_tipo", TipoDocumento.CARTA_IDENTITA.value)), **documento,
        )
    return gestore.nuovo(tipo, verifica_controllo=True, **dati)
