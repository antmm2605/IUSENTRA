"""API React del deposito penale telematico (Portale Deposito atti Penali).

Base normativa: art. 111-bis c.p.p.; D.M. 217/2023 e modifiche; provvedimento
DGSIA 11/07/2023. Il deposito lo invia l'avvocato dal PDP: queste API
preparano, controllano, registrano ricevute e stati, importano gli export.
"""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import Blueprint, current_app, jsonify, request

from pct.penale_pdp import catalogo
from web.blueprints.api_v1_react import _api_key_valida, _audit_event, _richiedi_auth, _session_user_can
from web.services import penale_pdp_contesto as contesto
from web.services import penale_pdp_depositi as depositi
from web.services.penale_pdp_import import importa

from pct.deposito_documenti import ClassificazioneDepositoAggiornata

api_v1_penale = Blueprint("api_v1_penale", __name__)
LIMITE_UPLOAD = 20 * 1024 * 1024


def _risposta(func: Callable[..., Any]) -> Callable[..., Any]:
    """Errori del dominio come JSON con il codice HTTP giusto, mai un 500 generico."""
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any):
        try:
            return func(*args, **kwargs)
        except LookupError as exc:
            return jsonify(ok=False, message=str(exc).strip("'")), 404
        except PermissionError:
            return jsonify(ok=False, message="Operazione non autorizzata."), 403
        except ClassificazioneDepositoAggiornata as exc:
            return jsonify(ok=False, message=str(exc)), 409
        except ValueError as exc:
            return jsonify(ok=False, message=str(exc)), 400
        except Exception:
            current_app.logger.exception("Errore API deposito penale")
            return jsonify(ok=False, message="Operazione non riuscita: riprova fra poco."), 500
    return wrapper


def _scrittura(func: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any):
        if not (_api_key_valida() or _session_user_can("fascicoli.scrivi")):
            return jsonify(ok=False, message="Operazione non autorizzata."), 403
        return func(*args, **kwargs)
    return wrapper


def _json() -> dict[str, Any]:
    dati = request.get_json(silent=True)
    return dati if isinstance(dati, dict) else {}


def _file(nome: str) -> tuple[str, bytes]:
    caricato = request.files.get(nome)
    if caricato is None:
        return "", b""
    contenuto = caricato.read(LIMITE_UPLOAD + 1)
    if len(contenuto) > LIMITE_UPLOAD:
        raise ValueError("File troppo grande (massimo 20 MB).")
    return str(caricato.filename or ""), contenuto


@api_v1_penale.get("/fascicoli/<fid>")
@_richiedi_auth
@_risposta
def quadro(fid: str):
    if not (_api_key_valida() or _session_user_can("fascicoli.leggi")):
        return jsonify(ok=False, message="Operazione non autorizzata."), 403
    return jsonify(contesto.quadro(fid))


@api_v1_penale.post("/fascicoli/<fid>/procedimento")
@_richiedi_auth
@_scrittura
@_risposta
def procedimento(fid: str):
    aggiorna_procedimento_con_audit(fid, _json())
    return jsonify(contesto.quadro(fid))


def aggiorna_procedimento_con_audit(fid: str, dati: dict[str, Any]) -> None:
    contesto.aggiorna_procedimento(fid, dati)
    _audit_event("penale_pdp_procedimento", "fascicolo", fid, str(sorted(dati)))


@api_v1_penale.post("/fascicoli/<fid>/registri")
@_richiedi_auth
@_scrittura
@_risposta
def registro_nuovo(fid: str):
    dati = _json()
    if "revisioneRegistri" in dati:
        return jsonify(ok=True, registro=contesto.salva_registro_da_proposta(fid, dati))
    return jsonify(ok=True, registro=contesto.salva_registro(fid, dati))


@api_v1_penale.delete("/fascicoli/<fid>/registri/<rid>")
@_richiedi_auth
@_scrittura
@_risposta
def registro_elimina(fid: str, rid: str):
    contesto.archivio().elimina_registro(contesto.caso(fid)["id"], rid)
    return jsonify(ok=True)


@api_v1_penale.post("/fascicoli/<fid>/soggetti")
@_richiedi_auth
@_scrittura
@_risposta
def soggetto_nuovo(fid: str):
    dati = _json()
    if "revisioneSoggetto" in dati:
        return jsonify(ok=True, soggetto=contesto.salva_soggetto_da_proposta(fid, dati))
    return jsonify(ok=True, soggetto=contesto.salva_soggetto(fid, dati))


@api_v1_penale.delete("/fascicoli/<fid>/soggetti/<sid>")
@_richiedi_auth
@_scrittura
@_risposta
def soggetto_elimina(fid: str, sid: str):
    contesto.archivio().elimina_soggetto(contesto.caso(fid)["id"], sid)
    return jsonify(ok=True)


@api_v1_penale.get("/fascicoli/<fid>/atti")
@_richiedi_auth
@_risposta
def atti(fid: str):
    caso = contesto.caso(fid)
    arch = contesto.archivio()
    ufficio = request.args.get("ufficio") or contesto.ufficio_corrente(caso, arch.registri(caso["id"]))
    scelti = set(filter(None, request.args.get("soggetti", "").split(",")))
    ruoli = [s["role_code"] for s in arch.soggetti(caso["id"]) if not scelti or s["id"] in scelti]
    principali = {"1": True, "0": False}.get(request.args.get("principali", ""))
    voci = catalogo.atti_ammessi(ufficio, ruoli, avocato_pg=bool(caso.get("avocato_pg")), principali=principali,
                                 fase=request.args.get("fase", ""), cerca=request.args.get("cerca", ""))
    return jsonify(ok=True, ufficio=ufficio, autorizzato=bool(caso.get("authorized")), atti=[
        {"codice": v.codice, "nome": v.nome, "principale": v.principale, "fase": v.fase, "norma": v.norma,
         "confermaRicezione": v.conferma_ricezione} for v in voci
    ])


@api_v1_penale.get("/panoramica")
@_richiedi_auth
@_risposta
def panoramica():
    from web.services.penale_pdp_panoramica import panoramica as costruisci

    api_key = _api_key_valida()
    if not (api_key or _session_user_can("fascicoli.leggi")):
        return jsonify(ok=False, message="Operazione non autorizzata."), 403
    return jsonify(**costruisci(api_key=api_key))


@api_v1_penale.get("/atti/<codice>")
@_richiedi_auth
@_risposta
def scheda_atto(codice: str):
    scheda = catalogo.scheda(codice)
    ruoli = list(filter(None, request.args.get("ruoli", "").split(",")))
    contestuali = catalogo.contestuali_per(codice, request.args.get("ufficio", ""), ruoli)
    return jsonify(ok=True, atto=scheda, contestuali=[{"codice": v.codice, "nome": v.nome} for v in contestuali])


@api_v1_penale.post("/fascicoli/<fid>/depositi")
@_richiedi_auth
@_scrittura
@_risposta
def deposito_nuovo(fid: str):
    return jsonify(ok=True, **prepara_deposito_con_audit(fid, _json()))


def prepara_deposito_con_audit(
    fid: str, dati: dict[str, Any], *, impronte_attese: dict[str, str] | None = None,
) -> dict[str, Any]:
    esito = depositi.prepara(fid, dati, impronte_attese=impronte_attese)
    _audit_event("penale_pdp_deposito_preparato", "fascicolo", fid, esito["deposito"]["atto"])
    return esito


@api_v1_penale.get("/fascicoli/<fid>/depositi/<did>")
@_richiedi_auth
@_risposta
def deposito_dettaglio(fid: str, did: str):
    return jsonify(ok=True, **depositi.dettaglio(fid, did))


@api_v1_penale.post("/fascicoli/<fid>/depositi/<did>")
@_richiedi_auth
@_scrittura
@_risposta
def deposito_aggiorna(fid: str, did: str):
    return jsonify(ok=True, **depositi.prepara(fid, _json(), deposito_id=did))


@api_v1_penale.delete("/fascicoli/<fid>/depositi/<did>")
@_richiedi_auth
@_scrittura
@_risposta
def deposito_elimina(fid: str, did: str):
    depositi.elimina(fid, did)
    return jsonify(ok=True)


@api_v1_penale.post("/fascicoli/<fid>/depositi/<did>/ricevuta")
@_richiedi_auth
@_scrittura
@_risposta
def deposito_ricevuta(fid: str, did: str):
    nome, contenuto = _file("ricevuta")
    manuale = {k: request.form.get(k, "") for k in ("identificativo", "dataInvio", "stato", "motivazione")}
    if "revisioneRicevuta" in request.form:
        esito = depositi.registra_ricevuta_da_proposta(
            fid, did, contenuto=contenuto, nome=nome, revisione=request.form.get("revisioneRicevuta", ""),
            tipo=request.form.get("tipoRicevuta", ""),
        )
    else:
        esito = depositi.registra_ricevuta(fid, did, contenuto=contenuto, nome=nome, manuale=manuale)
    _audit_event("penale_pdp_ricevuta", "fascicolo", fid, esito["deposito"]["identificativo"])
    return jsonify(ok=True, **esito)


def associa_ricevuta_archiviata_con_audit(fid: str, did: str, **dati: str) -> dict[str, Any]:
    esito = depositi.registra_ricevuta_archiviata(fid, did, **dati)
    _audit_event("penale_pdp_ricevuta", "fascicolo", fid, esito["deposito"]["identificativo"])
    return esito


@api_v1_penale.post("/fascicoli/<fid>/depositi/<did>/stato")
@_richiedi_auth
@_scrittura
@_risposta
def deposito_stato(fid: str, did: str):
    return jsonify(ok=True, **aggiorna_stato_con_audit(fid, did, _json()))


def aggiorna_stato_con_audit(fid: str, did: str, dati: dict[str, Any]) -> dict[str, Any]:
    esito = depositi.aggiorna_stato(fid, did, dati)
    _audit_event("penale_pdp_stato", "fascicolo", fid, esito["deposito"]["stato"])
    return esito


@api_v1_penale.post("/fascicoli/<fid>/import")
@_richiedi_auth
@_scrittura
@_risposta
def importa_export(fid: str):
    _nome, contenuto = _file("export")
    if not contenuto:
        raise ValueError("Scegli il file esportato dal PDP (.xlsx o .csv).")
    anteprima = request.form.get("anteprima", "1") != "0"
    atteso = request.form.get("contestoExport")
    argomenti = {"anteprima": anteprima, "contesto_atteso": atteso,
                 "revisione_attesa": request.form.get("revisioneExport"), "tipo_atteso": request.form.get("tipoExport", ""),
                 "storico_confermato": request.form.get("storicoConfermato") == "1"}
    return jsonify(ok=True, **importa_export_con_audit(fid, contenuto, **argomenti))


def importa_export_con_audit(
    fid: str, contenuto: bytes, *, anteprima: bool, contesto_atteso: str | None,
    revisione_attesa: str | None = None, tipo_atteso: str = "", storico_confermato: bool = False,
) -> dict[str, Any]:
    argomenti = {
        "anteprima": anteprima, "contesto_atteso": contesto_atteso, "revisione_attesa": revisione_attesa,
        "tipo_atteso": tipo_atteso, "storico_confermato": storico_confermato,
    }
    if contesto_atteso is not None and not anteprima:
        from pathlib import Path

        from pct.sync import FileLock
        from web.services.tenant_paths import tenant_data_path

        percorso = Path(tenant_data_path("FASCICOLI_DB", require_tenant=True))
        with FileLock(str(percorso.parent / f".pdp-export-{fid}")):
            esito = importa(fid, contenuto, **argomenti)
    else:
        esito = importa(fid, contenuto, **argomenti)
    if not anteprima:
        _audit_event("penale_pdp_import", "fascicolo", fid, f"{esito['tipo']}: {esito['importati']}")
    return esito


@api_v1_penale.get("/catalogo-apertura")
@_richiedi_auth
@_risposta
def catalogo_apertura():
    from web.services.penale_pdp_apertura import catalogo_apertura as costruisci

    return jsonify(costruisci(request.args.get("ufficio", "")[:200], request.args.get("codice", "PM-U")[:12]))


@api_v1_penale.get("/fascicoli/<fid>/accesso-atti")
@_richiedi_auth
@_risposta
def accesso_atti(fid: str):
    from web.services.penale_accesso_atti import quadro as quadro_accesso

    return jsonify(quadro_accesso(fid))


@api_v1_penale.post("/fascicoli/<fid>/accesso-atti/<azione>")
@_richiedi_auth
@_scrittura
@_risposta
def accesso_atti_azione(fid: str, azione: str):
    from web.services.penale_accesso_atti import (
        collega_da_proposta, crea_attivita_da_proposta, esegui, genera_da_proposta, importa_da_proposta,
        registra_richiesta_da_proposta,
    )

    if azione == "importa-scaricato" and "revisioneImportazione" in request.form:
        return jsonify(importa_da_proposta(fid, request.form.get("revisioneImportazione", "")))
    if azione == "richiesta" and "revisioneRichiesta" in request.form:
        return jsonify(registra_richiesta_da_proposta(fid, request.form.get("revisioneRichiesta", "")))
    if azione == "collega-documento" and "revisioneCollegamento" in request.form:
        return jsonify(collega_da_proposta(fid, request.form.get("local_doc_id", ""), request.form.get("document_role", ""),
                                           request.form.get("revisioneCollegamento", "")))
    if azione == "nuova-attivita" and "revisioneNuovaAttivita" in request.form:
        return jsonify(crea_attivita_da_proposta(fid, request.form.get("revisioneNuovaAttivita", "")))
    if azione == "genera-richiesta" and "revisioneGenerazione" in request.form:
        return jsonify(genera_da_proposta(fid, request.form.get("revisioneGenerazione", "")))
    return jsonify(esegui(fid, azione, str(request.form.get("task_id") or "")))


@api_v1_penale.get("/casella-pec")
@_richiedi_auth
@_risposta
def casella_pec():
    from web.services.pec_capienza_runtime import stato_casella

    return jsonify(ok=True, **stato_casella(forza=request.args.get("forza") == "1"))
