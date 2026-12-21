"""Controllo dei permessi per le rotte storiche (moduli classici e azioni POST).

Le rotte React passano da ``_session_user_can`` in ``api_v1_react``; le rotte
storiche dei fascicoli, dei clienti, dei backup e del registro privacy usavano
solo l'accesso, senza verificare il permesso dell'azione. Questo modulo dà una
risposta unica: JSON 403 per le chiamate dell'interfaccia, avviso e rimando
per i moduli classici.

Base: art. 32 GDPR (misure tecniche adeguate, controllo degli accessi) e
art. 2-quaterdecies D.Lgs. 196/2003 (persone autorizzate al trattamento).
"""

from __future__ import annotations

from typing import Any

from flask import flash, g, jsonify, redirect, request, url_for

from web.services.request_mode import richiede_json


def utente_ha_permesso(permesso: str) -> bool:
    utente = getattr(g, "utente_corrente", None)
    return bool(utente is not None and utente.ha_permesso(permesso))


def rimando_home() -> str:
    """Pagina iniziale dello studio; «/» se l'applicazione non la registra (app ridotte, servizi)."""
    from werkzeug.routing import BuildError

    try:
        return url_for("dashboard")
    except BuildError:
        return "/"


def _indirizzo_rimando(rimando) -> str:
    # Il rimando si calcola solo quando l'accesso è negato: prima ogni chiamata costruiva
    # url_for("dashboard") anche per chi aveva il permesso, e fuori dall'app completa falliva.
    return rimando() if callable(rimando) else rimando


def permesso_negato(permesso: str, messaggio: str, rimando):
    """Risposta 403 se l'utente corrente non ha ``permesso``, altrimenti ``None``."""
    if utente_ha_permesso(permesso):
        return None
    if richiede_json():
        return jsonify({"ok": False, "message": messaggio, "messaggio": messaggio, "permesso": permesso}), 403
    flash(messaggio, "danger")
    return redirect(_indirizzo_rimando(rimando))


_MESSAGGI_FASCICOLI = {
    "fascicoli.scrivi": "Non hai il permesso per modificare i fascicoli.",
    "fascicoli.archivia": "Non hai il permesso per archiviare o ripristinare i fascicoli.",
    "fascicoli.elimina": "Non hai il permesso per eliminare i fascicoli.",
}


def permesso_fascicolo_negato(permesso: str, id_fasc: str = ""):
    """Rifiuto per le azioni dei fascicoli: rimanda al fascicolo o all'elenco."""
    rimando = url_for("dettaglio_fascicolo", id_fasc=id_fasc) if id_fasc else url_for("lista_fascicoli")
    return permesso_negato(permesso, _MESSAGGI_FASCICOLI[permesso], rimando)


def _chiave_api_dello_studio() -> bool:
    """La richiesta è autenticata con la chiave API dello studio (integrazioni): come nelle rotte React, vale da permesso."""
    if getattr(g, "utente_corrente", None) is not None:
        return False
    try:
        from web.services.tenant_api_auth import api_key_valid_for_request

        return bool(api_key_valid_for_request())
    except Exception:
        return False


def _risposta_json() -> bool:
    """Le chiamate dell'interfaccia e le rotte ``/api/`` ricevono JSON, mai un rimando a una pagina."""
    return richiede_json() or request.is_json or str(request.path or "").startswith("/api/")


def uno_dei_permessi_negato(permessi: tuple[str, ...], messaggio: str, rimando):
    """Risposta 403 se l'utente corrente non ha nessuno dei ``permessi``, altrimenti ``None``."""
    if any(utente_ha_permesso(permesso) for permesso in permessi) or _chiave_api_dello_studio():
        return None
    if _risposta_json():
        return jsonify({"ok": False, "message": messaggio, "messaggio": messaggio, "permesso": permessi[0]}), 403
    flash(messaggio, "danger")
    return redirect(_indirizzo_rimando(rimando))


def risposta_non_disponibile(messaggio: str, rimando: str):
    """404 per una risorsa che l'utente non può vedere: JSON per l'interfaccia, avviso e rimando per i moduli."""
    if _risposta_json():
        return jsonify({"ok": False, "message": messaggio, "messaggio": messaggio}), 404
    flash(messaggio, "warning")
    return redirect(rimando)


def cliente_non_visibile(id_cliente: str, messaggio: str, rimando: str):
    """Risposta 404 se il cliente indicato non è visibile all'utente corrente, altrimenti ``None``.

    Il cliente è visibile con ``clienti.leggi`` oppure se la sua cartella è condivisa
    con l'utente (``clienti_visibilita.cliente_visibile``). Senza cliente non c'è nulla da negare.
    """
    from web.services.clienti_visibilita import cliente_visibile

    if not str(id_cliente or "").strip() or cliente_visibile(str(id_cliente).strip()) or _chiave_api_dello_studio():
        return None
    return risposta_non_disponibile(messaggio, rimando)


def fascicolo_non_visibile(id_fasc: str, rimando: str = ""):
    """Risposta 404 se il fascicolo indicato non è fra quelli che l'utente può vedere, altrimenti ``None``."""
    from lex.fascicolo_accesso import fascicolo_accessibile

    if not str(id_fasc or "").strip():
        return None
    if (utente_ha_permesso("fascicoli.leggi") and fascicolo_accessibile(id_fasc)) or _chiave_api_dello_studio():
        return None
    return risposta_non_disponibile("Fascicolo non disponibile.", rimando or url_for("lista_fascicoli"))


def scrittura_fascicolo_negata(permessi: str | tuple[str, ...], id_fasc: str, messaggio: str):
    """Rifiuto per le azioni che scrivono in un fascicolo o lo depositano.

    403 se manca il permesso dell'azione (uno fra ``permessi``); 404 se il fascicolo non
    è fra quelli che l'utente può vedere (``fascicoli.leggi`` e cliente visibile, regola di
    ``lex.fascicolo_accesso.fascicolo_accessibile``). I dati sono già quelli dello studio
    corrente: i gestori leggono i percorsi del tenant della richiesta.
    """
    richiesti = (permessi,) if isinstance(permessi, str) else tuple(permessi)
    rimando = url_for("dettaglio_fascicolo", id_fasc=id_fasc) if id_fasc else url_for("lista_fascicoli")
    negato = uno_dei_permessi_negato(richiesti, messaggio, rimando)
    if negato is not None:
        return negato
    return fascicolo_non_visibile(id_fasc)


# Preparare la busta (predeposito) è consentito anche a chi può depositare; l'invio
# all'ufficio giudiziario richiede ``telematico.deposita`` (profili in ``pct/auth.py``).
PERMESSI_PREPARAZIONE_DEPOSITO = ("telematico.valida", "telematico.deposita")


def preparazione_deposito_negata(id_fasc: str):
    """Rifiuto per chi non può preparare la busta di un deposito (predeposito) in questo fascicolo."""
    return scrittura_fascicolo_negata(
        PERMESSI_PREPARAZIONE_DEPOSITO, id_fasc, "Non hai il permesso per preparare un deposito telematico.",
    )


def invio_deposito_negato(id_fasc: str):
    """Rifiuto per chi non può inviare un deposito all'ufficio giudiziario da questo fascicolo."""
    return scrittura_fascicolo_negata("telematico.deposita", id_fasc, "Non hai il permesso per inviare un deposito telematico.")


def firma_negata():
    """Rifiuto per chi non può firmare: stessa regola della firma remota (``PERMESSI_FIRMA``)."""
    from web.services.firma_profilo_runtime import PERMESSI_FIRMA

    return uno_dei_permessi_negato(
        PERMESSI_FIRMA, "Serve il permesso di lavorare sui fascicoli per firmare.", url_for("lista_fascicoli"),
    )


def descrizione_fascicolo(fascicolo: Any) -> str:
    """Numero, titolo e cliente del fascicolo per il registro delle attività."""
    parti = (str(getattr(fascicolo, campo, "") or "").strip() for campo in ("numero", "titolo", "nome_cliente"))
    return " - ".join(parte for parte in parti if parte)


# Le credenziali della casella PEC e della posta ordinaria (password in chiaro, token
# WhatsApp) le riceve solo chi ha il permesso dedicato «Usa la password della PEC e della
# posta dello studio» (decisione dell'avvocato del 20/12/2026): è nei profili Avvocato,
# Collaboratore e Segreteria e si può revocare al singolo utente dalla gestione utenti.
# Chi configura lo studio o i canali le riceve sempre. Gli altri non le ricevono né possono
# farle usare dal server verso un server di posta scelto da loro.
PERMESSI_CREDENZIALI_CASELLE = (
    "messaggi.credenziali_caselle",
    "admin.configura",
    "telematico.configura",
)

MESSAGGIO_CREDENZIALI_CASELLE = (
    "Le credenziali della casella PEC e della posta dello studio sono riservate a chi "
    "ha il permesso «Usa la password della PEC e della posta dello studio» o configura "
    "lo studio. Chiedi all'amministratore dello studio di abilitarlo per il tuo utente."
)


def credenziali_caselle_negate():
    """403 JSON se l'utente corrente non può ricevere o usare le credenziali delle caselle, altrimenti ``None``.

    Sempre JSON: queste rotte sono chiamate solo dall'interfaccia. La chiave API dello
    studio non vale da permesso, perché le credenziali non devono uscire verso le integrazioni.
    """
    if any(utente_ha_permesso(permesso) for permesso in PERMESSI_CREDENZIALI_CASELLE):
        return None
    return jsonify({
        "ok": False,
        "message": MESSAGGIO_CREDENZIALI_CASELLE,
        "messaggio": MESSAGGIO_CREDENZIALI_CASELLE,
        "errore": MESSAGGIO_CREDENZIALI_CASELLE,
        "permesso": PERMESSI_CREDENZIALI_CASELLE[0],
    }), 403


# Chi deposita o invia notifiche può provare la casella solo con i parametri salvati:
# cambiare server, porta, utente o sicurezza farebbe usare la password dello studio
# verso un server scelto nella richiesta. Le sostituzioni spettano a chi configura.
PERMESSI_CONFIGURA_CASELLE = ("admin.configura", "telematico.configura")

MESSAGGIO_PARAMETRI_CASELLE = (
    "Per provare la casella con server, porta, utente o sicurezza diversi da quelli salvati "
    "serve il permesso di configurare lo studio o i canali telematici. Puoi ripetere la "
    "prova con i parametri salvati."
)

# Stessi valori di ``react_impostazioni_bridge._bool``: un valore che le due letture capiscono in modo
# diverso (per esempio «sì», o un campo vuoto che la prova classica legge come «senza SSL») conta come
# parametro cambiato, così la password salvata non parte mai con una sicurezza diversa da quella salvata.
_VERO = {"1", "true", "on", "si", "yes"}
_FALSO = {"0", "false", "off", "no"}
_ILLEGGIBILE = "\x00illeggibile"


def _confrontabile(valore: Any, salvato: Any) -> str:
    if isinstance(salvato, bool):
        if isinstance(valore, bool):
            return "true" if valore else "false"
        testo = str(valore).strip().lower() if isinstance(valore, str) else ""
        if testo in _VERO:
            return "true"
        if testo in _FALSO:
            return "false"
        return _ILLEGGIBILE
    if isinstance(salvato, int):
        try:
            return str(int(str(valore).strip()))
        except (TypeError, ValueError):
            return str(valore).strip().lower()
    return str(valore if valore is not None else "").strip().lower()


def parametri_connessione_cambiati(richiesta: dict | None, salvati: dict[str, Any]) -> list[str]:
    """Parametri di connessione della richiesta diversi da quelli salvati (i campi vuoti non contano)."""
    cambiati = []
    for chiave, salvato in salvati.items():
        valore = (richiesta or {}).get(chiave)
        if valore is None:
            continue
        # Un campo vuoto non conta solo per i testi; per la sicurezza (SSL/TLS) la prova classica
        # lo leggerebbe come «spento», quindi non coincide con un valore salvato acceso.
        if isinstance(valore, str) and not valore.strip() and not isinstance(salvato, bool):
            continue
        if _confrontabile(valore, salvato) != _confrontabile(salvato, salvato):
            cambiati.append(chiave)
    return cambiati


def parametri_connessione_negati(richiesta: dict | None, salvati: dict[str, Any]):
    """403 JSON se la richiesta sostituisce parametri salvati senza permesso di configurazione, altrimenti ``None``."""
    if not parametri_connessione_cambiati(richiesta, salvati):
        return None
    if any(utente_ha_permesso(permesso) for permesso in PERMESSI_CONFIGURA_CASELLE):
        return None
    return jsonify({
        "ok": False,
        "message": MESSAGGIO_PARAMETRI_CASELLE,
        "messaggio": MESSAGGIO_PARAMETRI_CASELLE,
        "errore": MESSAGGIO_PARAMETRI_CASELLE,
        "permesso": PERMESSI_CONFIGURA_CASELLE[0],
    }), 403
