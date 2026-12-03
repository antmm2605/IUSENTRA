"""Verifica dei riferimenti quando si riassegna un appuntamento."""
from __future__ import annotations

from .fascicolo_accesso import fascicoli_per_riferimento
from .http_crea_appuntamento import _identita_cliente


def _verifica_dipendenze(appuntamento, destinazione_id):
    from web.helpers import get_scadenziario, get_wizard_pro

    if appuntamento.id_fascicolo == destinazione_id:
        return
    try:
        scadenze = get_scadenziario().tutte(solo_aperte=False)
        preparazioni = get_wizard_pro().lista()
    except RuntimeError as exc:
        raise ValueError("Non è stato possibile verificare le scadenze e le preparazioni collegate.") from exc
    if any(s.id_appuntamento == appuntamento.id for s in scadenze):
        raise ValueError("L’appuntamento è collegato a una scadenza. Rivedi il collegamento nello Scadenziario prima di riassegnarlo.")
    if any(appuntamento.id in {s.id_appuntamento, s.id_appuntamento_rinvio} for s in preparazioni):
        raise ValueError("L’appuntamento è collegato a una preparazione d’udienza. Rivedi la preparazione prima di riassegnarlo.")



def prepara_collegamenti(appuntamento, pratica, opzioni, utente):
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from .http_completa_scadenza import _identita_fascicolo

    destinazione = pratica
    cambia_pratica = "fascicolo" in opzioni
    if cambia_pratica:
        if not utente.ha_permesso("fascicoli.leggi"):
            raise ValueError("Il profilo attivo non consente di consultare il fascicolo.")
        riferimento = opzioni["fascicolo"]
        destinazione = None
        if normalize_text(riferimento) != "nessuno":
            candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento)
            if len(candidati) != 1:
                raise ValueError("Indica un solo fascicolo di destinazione visibile, usando l’ID o il R.G. con l’ufficio.")
            destinazione = candidati[0]

    clienti = loader_clienti_visibili(get_clienti)()
    cliente = None
    if riferimento := opzioni.get("cliente"):
        if normalize_text(riferimento) != "nessuno":
            candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(riferimento))
            if len(candidati) != 1:
                raise ValueError("Indica un solo cliente visibile, usando il codice fiscale, la partita IVA o l’ID.")
            cliente = candidati[0]
    elif cid := getattr(destinazione, "id_cliente", ""):
        cliente = clienti.get(cid)
        if not cliente:
            raise ValueError("L’anagrafica del cliente del fascicolo non è disponibile.")
    if destinazione and destinazione.id_cliente and getattr(cliente, "id", "") != destinazione.id_cliente:
        raise ValueError("Il cliente indicato non coincide con quello del fascicolo.")

    campi = {"id_cliente": getattr(cliente, "id", ""), "cliente": getattr(cliente, "nome_completo", ""),
             "cf_cliente": getattr(cliente, "codice_fiscale", "") or ""}
    if cambia_pratica:
        campi.update(id_fascicolo=getattr(destinazione, "id", ""), procedimento=getattr(destinazione, "rg_completo", ""),
                     tribunale=getattr(destinazione, "tribunale", ""))
        _verifica_dipendenze(appuntamento, campi["id_fascicolo"])

    return campi, {
        "id_fascicolo": getattr(destinazione, "id", ""),
        "fascicolo": _identita_fascicolo(destinazione) if destinazione else [],
        "id_cliente": getattr(cliente, "id", ""), "cliente": _identita_cliente(cliente) if cliente else [],
    }


def verifica_collegamenti(appuntamento, proposta, utente):
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili
    from .http_completa_scadenza import _identita_fascicolo

    if fid := proposta["id_fascicolo"]:
        if not utente.ha_permesso("fascicoli.leggi"):
            raise ValueError("Il fascicolo di destinazione non è più visibile.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), "", fid)
        if len(candidati) != 1 or _identita_fascicolo(candidati[0]) != proposta["fascicolo"]:
            raise ValueError("Il fascicolo di destinazione è cambiato. Riapri la proposta.")
    if cid := proposta["id_cliente"]:
        cliente = loader_clienti_visibili(get_clienti)().get(cid)
        if not cliente or _identita_cliente(cliente) != proposta["cliente"]:
            raise ValueError("L’anagrafica del cliente è cambiata. Riapri la proposta.")
    _verifica_dipendenze(appuntamento, proposta["id_fascicolo"])
