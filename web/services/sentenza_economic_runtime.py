"""Runtime applicativo del controllo economico sentenze (avvio manuale).

Separazione netta:
- `run_analysis(...)` è il **core iniettabile** (fascicolo, testo, repo, tiers): puro
  rispetto a Flask, quindi testabile in isolamento;
- i wrapper (`analyze_fascicolo_document`, `build_sentenza_economic_payload`,
  `confirm_economic_action`) risolvono tenant/permessi/OCR dal contesto e delegano
  al core.

Niente `tenant_id` dal client (risolto server-side), nessun path filesystem nelle
risposte, nessun testo sentenza nei log.
"""

from __future__ import annotations

from typing import Any

from pct.sentenza_economic_audit import build_audit
from pct.sentenza_economic_dashboard import build_sentenze_economiche_summary
from pct.sentenza_economic_repository import SentenzaEconomicRepository

# Azioni del motore che diventano eventi economici del fascicolo.
_ACTION_BENEFICIARY_EVENTS = {
    "apri_credito_cliente",
    "apri_credito_avvocato_antistatario",
    "monitora_decreto_gratuito_patrocinio",
    "verifica_contributo_unificato",
    "scadenza_invito_cu",
    "verifica_riconciliazione",
}
_CONFIRM_STATUS = {"confirm": "confirmed", "reject": "rejected", "review": "to_review"}
_SENTENZA_DOC_TYPES = {"SENTENZA", "ORDINANZA", "DECRETO", "VERBALE"}
_SENTENZA_DOC_TOKENS = ("sentenza", "ordinanza", "decreto", "provvedimento", "p.q.m", "definitivamente pronunciando")


def run_analysis(
    *,
    fascicolo: Any,
    testo: str,
    repo: SentenzaEconomicRepository,
    cu_tiers: list[tuple[float, float]] | None = None,
    fonte: str = "FASCICOLO",
    documento_id: str = "",
    document_hash_sha256: str = "",
    message_id: str = "",
    valore_causa: float = 0.0,
    cu_evidence: dict[str, Any] | None = None,
    actor_id: str = "",
    tenant_id: str = "",
) -> dict[str, Any]:
    """Core: costruisce l'audit, persiste audit+eventi+decisione firmata."""

    audit = build_audit(
        fascicolo=fascicolo,
        testo=testo,
        fonte=fonte,
        documento_id=documento_id,
        document_hash_sha256=document_hash_sha256,
        message_id=message_id,
        valore_causa=valore_causa,
        cu_tiers=cu_tiers,
        cu_evidence=cu_evidence,
    )
    return _save_audit(audit, fascicolo=fascicolo, repo=repo, fonte=fonte,
        documento_id=documento_id, document_hash_sha256=document_hash_sha256,
        message_id=message_id, actor_id=actor_id, tenant_id=tenant_id)


def _save_audit(audit: Any, *, fascicolo: Any, repo: Any, fonte: str,
                documento_id: str, document_hash_sha256: str,
                message_id: str = "", actor_id: str = "", tenant_id: str = "",
                validate_source=None) -> dict[str, Any]:
    audit_dict = audit.to_dict()
    fascicolo_id = str(getattr(fascicolo, "id", "") or "")

    saved = repo.save_sentenza_audit(
        tenant_id,
        fascicolo_id=fascicolo_id,
        documento_id=documento_id,
        message_id=message_id,
        document_hash_sha256=document_hash_sha256,
        fonte=fonte,
        rg_numero_rilevato=audit.match.rg_rilevato,
        rg_anno_rilevato=audit.match.anno_rg_rilevato,
        cliente_rilevato=audit.match.cliente_rilevato,
        tribunale_rilevato=audit.match.tribunale_rilevato,
        match_score=audit.match.overall_score,
        safe_to_attach=audit.safe_to_attach,
        human_review_required=audit.human_review_required,
        status=audit.status,
        audit=audit_dict,
    )

    from web.services.sentenza_economic_delivery import consegna_audit_salvato

    return consegna_audit_salvato(saved, repo=repo, tenant=tenant_id, actor_id=actor_id,
                                 validate_source=validate_source)


def _credito_gemello(repo: Any, tenant_id: str, fascicolo_id: str, saved: dict[str, Any], azione: Any) -> dict[str, Any] | None:
    """Il credito già registrato da un'altra fonte con stessa impronta o stesso capo spese, natura, beneficiario e importo."""
    from pct.sentenza_automatica import CREDITI, gruppi_crediti

    if azione.type not in CREDITI:
        return None
    sorgente = str(saved.get("id") or "")
    eventi = [e for e in repo.list_economic_events(tenant_id, fascicolo_id=fascicolo_id)
              if e.get("source_type") == "sentenza_economic_audit" and str(e.get("source_id") or "") != sorgente]
    if not eventi:
        return None
    candidato = {"id": "", "event_type": azione.type, "beneficiary_type": azione.beneficiary_type,
                 "amount": azione.amount, "source_id": sorgente, "status": "to_review", "created_at": "~"}
    audits = [*repo.list_sentenza_audits(tenant_id, fascicolo_id=fascicolo_id), saved]
    for gruppo in gruppi_crediti([*eventi, candidato], audits):
        if len(gruppo) > 1 and any(e is candidato for e in gruppo):
            return next(e for e in gruppo if e is not candidato)
    return None


def _fondi_doppioni_salvati(repo: Any, tenant_id: str, fascicolo_id: str) -> int:
    """Riconvalida: i doppioni già salvati e ancora da confermare si chiudono sul credito che resta."""
    from pct.sentenza_automatica import STATO_DOPPIONE, doppioni_da_chiudere

    try:
        audits = repo.list_sentenza_audits(tenant_id, fascicolo_id=fascicolo_id)
        eventi = [e for e in repo.list_economic_events(tenant_id, fascicolo_id=fascicolo_id)
                  if e.get("source_type") == "sentenza_economic_audit"]
        chiusi = 0
        for doppione, resta in doppioni_da_chiudere(eventi, audits):
            chiusi += int(repo.aggiorna_evento_se(
                tenant_id, doppione, da_stato="to_review", a_stato=STATO_DOPPIONE, revisore="riconvalida:doppione",
                nota={"kind": "doppione", "credito": resta, "motivo": "Stesso credito dalla stessa sentenza"}))
        return chiusi
    except Exception:
        from flask import current_app
        current_app.logger.exception("Doppioni dei crediti da sentenza non riconvalidati")
        raise


def fonte_audit(audit: dict[str, Any], inventory: list[Any], fascicolo_id: str) -> dict[str, str] | None:
    """Il documento o l'allegato PEC presente nel fascicolo da cui è nato il controllo economico."""
    from urllib.parse import quote, urlencode

    sha = str(audit.get("document_hash_sha256") or "").lower()
    if not sha:
        return None
    for obj in inventory:
        if not obj.presente or obj.impronta.lower() != sha:
            continue
        if audit.get("message_id"):
            if obj.tipo != "allegato_pec" or obj.origine != audit["message_id"]:
                continue
            href = "/api/v1/ui/email/source/" + quote(obj.origine, safe="") + "?" + urlencode({"name": obj.nome, "sha256": sha})
        else:
            if obj.tipo != "documento" or obj.oggetto_id != audit.get("documento_id"):
                continue
            href = f"/fascicoli/{quote(fascicolo_id, safe='')}/documenti/{quote(obj.oggetto_id, safe='')}/visualizza"
        return {"href": href, "label": obj.nome, "documentoId": obj.oggetto_id if obj.tipo == "documento" else "", "sha256": sha}
    return None


# --------------------------------------------------------------------------- #
# Wrapper con contesto (tenant/OCR/permessi)                                    #
# --------------------------------------------------------------------------- #


def _flag_on() -> bool:
    from flask import current_app
    from web.services.feature_flags import is_feature_enabled

    return bool(is_feature_enabled("features.sentenzaEconomicControl", current_app.config))


def _tenant_id() -> str:
    from flask import g, has_app_context
    from web.services.registro_letture_context import database_del_tenant, tenant_corrente

    if not has_app_context():
        return ""
    # Il worker non impersona un utente. Lo studio singolo e lo slug risolto
    # dal server hanno la stessa identità usata per i fatti del registro.
    tenant_id = tenant_corrente()
    tenant = getattr(g, "tenant", None)
    if tenant is not None:
        database_del_tenant(tenant)
    return tenant_id


def _repo() -> SentenzaEconomicRepository:
    from web.services.tenant_paths import TenantDataPathError, CROSS_STUDIO_DATA_MESSAGE, tenant_data_path

    if not _tenant_id():
        raise TenantDataPathError(CROSS_STUDIO_DATA_MESSAGE)
    db_path = tenant_data_path("SENTENZA_ECONOMIC_DB", require_tenant=True)
    return SentenzaEconomicRepository(db_path)


def _cu_tiers() -> list[tuple[float, float]] | None:
    try:
        from web.helpers import get_normative_tables

        return get_normative_tables().contributo_tiers("civile")
    except Exception:
        return None


def _actor_id() -> str:
    from flask import g

    return str(getattr(g.get("utente_corrente"), "id", "") or "")


def _fascicoli_repository_mirato():
    """Riuso il repository mirato della richiesta prima del helper legacy.

    Il dettaglio React ha gia' aperto `get_fascicoli_mirato()` e lo conserva
    in `flask.g`; riusarlo evita che il controllo economico ricarichi tutti i
    fascicoli. Il fallback mantiene compatibilita' per chiamate fuori Flask.
    """
    try:
        from flask import current_app, g

        repository = getattr(g, "_fascicoli_mirato", None)
        if repository is not None:
            return repository
        extensions = getattr(current_app, "extensions", {}) or {}
        core_runtime = extensions.get("core_runtime", {}) or {}
        loader = core_runtime.get("get_fascicoli_mirato")
        if callable(loader):
            return loader()
    except (ImportError, RuntimeError, AttributeError):
        pass
    from web.helpers import get_fascicoli

    try:
        return get_fascicoli()
    except RuntimeError:
        # Il payload di sola lettura puo' essere usato anche da test/CLI senza
        # contesto Flask: gli audit gia' persistiti restano consultabili.
        return None


def _resolve_fascicolo(fascicolo_id: str, *, fascicolo: Any | None = None):
    if fascicolo is not None and str(getattr(fascicolo, "id", "") or "") == str(fascicolo_id or ""):
        return fascicolo
    gestione = _fascicoli_repository_mirato()
    if gestione is None:
        return None
    getter = getattr(gestione, "get", None)
    if callable(getter):
        return gestione.get(fascicolo_id)
    for fascicolo in getattr(gestione, "tutti", lambda: [])():
        if str(getattr(fascicolo, "id", "")) == fascicolo_id:
            return fascicolo
    return None


def _document_id(documento: Any) -> str:
    return str(getattr(documento, "id", "") or "")


def _document_hash(documento: Any) -> str:
    return str(getattr(documento, "hash_sha256", "") or "")


def _document_name(documento: Any) -> str:
    return str(getattr(documento, "nome", "") or getattr(documento, "nome_file", "") or getattr(documento, "filename", "") or "")


def _document_type_value(documento: Any) -> str:
    value = getattr(documento, "tipo", "")
    return str(getattr(value, "value", value) or "").upper()


def _is_sentenza_candidate(documento: Any) -> bool:
    tipo = _document_type_value(documento)
    haystack = " ".join([
        tipo,
        _document_name(documento),
        str(getattr(documento, "descrizione", "") or ""),
        str(getattr(documento, "note", "") or ""),
    ]).casefold()
    return tipo in _SENTENZA_DOC_TYPES or any(token in haystack for token in _SENTENZA_DOC_TOKENS)


def _already_analyzed(audits: list[dict[str, Any]], documento: Any) -> bool:
    """Gia' analizzato se un audit porta la stessa impronta; a parita' di id conta il contenuto.

    Un documento sostituito sotto lo stesso id (nuova versione della sentenza)
    ha un'impronta diversa e va rianalizzato: l'id da solo non basta.
    """
    doc_id = _document_id(documento)
    doc_hash = _document_hash(documento)
    for audit in audits:
        audit_hash = str(audit.get("document_hash_sha256") or "").strip().lower()
        if doc_hash and audit_hash == doc_hash.lower():
            return True
        if doc_id and str(audit.get("documento_id") or "") == doc_id and (not doc_hash or not audit_hash):
            return True
    return False


def _document_texts_for_fascicolo(fascicolo: Any, tenant_id: str) -> dict[str, str]:
    from web.services.archivio_letture_runtime import testi_indice_archivio
    return testi_indice_archivio(fascicolo)


def _document_text(fascicolo: Any, documento_id: str, document_ai_texts: dict[str, str] | None = None) -> tuple[str, str]:
    """Ritorna (testo, hash) dal documento del fascicolo via cache OCR."""

    documento = next(
        (doc for doc in getattr(fascicolo, "documenti", []) if str(getattr(doc, "id", "")) == documento_id),
        None,
    )
    if documento is None:
        return "", ""
    hash_doc = str(getattr(documento, "hash_sha256", "") or "")
    document_ai_text = (document_ai_texts or {}).get(documento_id) or ""
    if document_ai_text.strip():
        return document_ai_text, hash_doc
    return "", hash_doc


def ensure_fascicolo_sentenza_economic_analysis(fascicolo_id: str) -> dict[str, Any]:
    if not _flag_on():
        return {"ok": False, "code": "feature_disabled", "analyzed": 0}
    tenant_id = _tenant_id()
    if not tenant_id:
        return {"ok": False, "code": "tenant_context_required", "analyzed": 0}
    fascicolo = _resolve_fascicolo(str(fascicolo_id or "").strip())
    if fascicolo is None:
        return {"ok": False, "code": "not_found", "analyzed": 0}

    repo = _repo()
    audits = repo.list_sentenza_audits(tenant_id, fascicolo_id=str(getattr(fascicolo, "id", "") or ""))
    report = {"ok": True, "analyzed": 0, "skipped": 0, "missing_text": 0, "errors": 0, "candidates": 0, "recovered": 0}
    from web.services.archivio_letture_runtime import fatti_fascicolo
    from pct.archivio_letture.pertinenza_documentale import precedenti_del_fascicolo

    esclusi = precedenti_del_fascicolo(fascicolo, fatti_fascicolo(fascicolo, canonico=False))
    # Il motore documenti riconosce la sentenza anche dal testo: un documento con
    # il suo controllo economico è candidato qualunque tipo gli abbia dato il nome del file.
    fatti = fatti_fascicolo(fascicolo, canonico=False, verifiche=("verificata", "corretta", "plausibile"))
    correnti = {f.oggetto_id: f for f in fatti if f.campo == "controllo_economico"
                and f.tipo == "documento" and str(f.fascicolo_id) == str(fascicolo.id)}
    from pct.sentenza_economic_publication import revision
    from pct.registro_letture.controller_modello import PrenotazionePersa
    from web.services.sentenza_economic_delivery import (
        KIND, audit_from_saved, consegna_audit_salvato, verifica_fatto_corrente,
    )
    from web.services.archivio_letture_controller import pubblicazione_derivata

    da_analizzare: list[Any] = []
    for documento in getattr(fascicolo, "documenti", []) or []:
        if _document_id(documento) in esclusi or not (_is_sentenza_candidate(documento) or _document_id(documento) in correnti):
            continue
        report["candidates"] += 1
        digest = _document_hash(documento)
        current_audits = [a for a in audits if a.get("fonte") == "ARCHIVIO_LETTURE"
                          and a.get("documento_id") == _document_id(documento)
                          and digest and a.get("document_hash_sha256") == digest]
        if len(current_audits) > 1:
            report["errors"] += 1  # più audit correnti: non sceglierne uno arbitrariamente
            continue
        saved = current_audits[0] if current_audits else None
        if saved and repo.publication_complete(tenant_id, KIND, saved["id"], revision(saved["audit"])):
            report["skipped"] += 1
            continue
        da_analizzare.append((documento, saved))
    if not da_analizzare:
        # Tutte le sentenze candidate sono gia' state analizzate con questa impronta:
        # i testi del catalogo non si caricano nemmeno.
        report["doppioni_fusi"] = _fondi_doppioni_salvati(repo, tenant_id, str(fascicolo.id))
        report["riscontro_cu"] = _reconcile_archived_cu(fascicolo, repo, tenant_id)
        return report
    import json
    for documento, saved in da_analizzare:
        doc_id, digest = _document_id(documento), _document_hash(documento)
        fatto = correnti.get(doc_id)
        prova = next((p for p in fatto.prove if p.get("codice") == "audit_economico"), None) if fatto else None
        if saved is None and not prova:
            report["missing_text"] += 1
            continue
        try:
            def validate_source():
                from pct.sentenza_economic_publication import SourcePublicationChanged
                current = _resolve_fascicolo(str(fascicolo.id))
                document = next((d for d in getattr(current, "documenti", ()) or ()
                                 if _document_id(d) == doc_id), None)
                if not document or not digest or _document_hash(document) != digest:
                    raise SourcePublicationChanged("La sentenza è cambiata prima della consegna economica.")
                if saved is None:
                    verifica_fatto_corrente(fatto, str(fascicolo.id), digest)
            with pubblicazione_derivata():
                validate_source()
                if saved is not None:
                    result = consegna_audit_salvato(
                        saved, repo=repo, tenant=tenant_id,
                        actor_id=_actor_id() or "archivio-letture", validate_source=validate_source)
                    report["recovered"] += int(bool(result.get("delivery_completed")))
                else:
                    result = _save_audit(audit_from_saved(json.loads(prova["dettaglio"])),
                        fascicolo=fascicolo, repo=repo, fonte="ARCHIVIO_LETTURE",
                        documento_id=doc_id, document_hash_sha256=digest,
                        actor_id=_actor_id() or "archivio-letture", tenant_id=tenant_id,
                        validate_source=validate_source)
                    if result.get("ok"):
                        report["analyzed"] += 1
                        audits.append(result["audit"])
        except PrenotazionePersa:
            raise
        except Exception:
            from flask import current_app
            current_app.logger.exception("Consegna economica dall’archivio non riuscita")
            report["errors"] += 1
    report["doppioni_fusi"] = _fondi_doppioni_salvati(repo, tenant_id, str(fascicolo.id))
    report["riscontro_cu"] = _reconcile_archived_cu(fascicolo, repo, tenant_id)
    return report


def _reconcile_archived_cu(fascicolo: Any, repo: Any, tenant_id: str) -> dict[str, int]:
    """Il produttore riconcilia le richieste CU con le prove correnti, senza OCR."""
    from pct.archivio_letture.presidio_economico import contributo_verificato
    from web.services.archivio_letture_runtime import fatti_fascicolo
    from web.services.registro_letture_runtime import registro_corrente

    fascicolo_id = str(fascicolo.id)
    events = repo.list_economic_events(tenant_id, fascicolo_id=fascicolo_id)
    if not any(e.get("event_type") == "verifica_contributo_unificato"
               and ((e.get("status") == "to_review" and not e.get("reviewed_by"))
                    or e.get("reviewed_by") == "archivio_letture:riscontro_cu")
               for e in events):
        return {"resolved": 0, "reopened": 0, "unchanged": 0}
    inventory = registro_corrente().oggetti(tenant_id, fascicolo_id)
    current = {(o.tipo, o.oggetto_id, o.impronta) for o in inventory if o.presente}
    facts = [f for f in fatti_fascicolo(fascicolo, canonico=False)
             if f.fascicolo_id == fascicolo_id and (f.tipo, f.oggetto_id, f.sha256) in current]
    proof = contributo_verificato(facts)
    resolution = None
    if proof and not proof["richiedeConferma"] and not proof["verificheMancanti"]:
        sources = sorted(
            ({"fact_id": f.id, "object_id": f.oggetto_id, "sha256": f.sha256, "field": f.campo}
             for f in facts if f.campo in {"contributo_unificato", "esenzione_cu_dichiarata"}
             and f.verifica in {"verificata", "corretta"} and len(f.sha256) == 64 and f.id),
            key=lambda s: (s["object_id"], s["fact_id"]),
        )
        if sources and proof["status"] in {"pagato", "non_previsto"}:
            resolution = {"status": proof["status"], "amount": proof["importo"],
                          "payment_date": proof["data_pagamento"], "sources": sources}
    return repo.reconcile_contributo_checks(tenant_id, fascicolo_id, resolution)


def analyze_fascicolo_document(payload: dict[str, Any]) -> dict[str, Any]:
    if not _flag_on():
        return {"ok": False, "code": "feature_disabled", "message": "Controllo economico sentenze non attivo."}
    tenant_id = _tenant_id()
    if not tenant_id:
        return {"ok": False, "code": "tenant_context_required", "message": "Contesto studio non disponibile."}
    fascicolo_id = str(payload.get("fascicoloId") or "").strip()
    documento_id = str(payload.get("documentoId") or "").strip()
    testo = str(payload.get("testo") or "")
    if not fascicolo_id:
        return {"ok": False, "code": "validation_error", "message": "Fascicolo obbligatorio."}
    fascicolo = _resolve_fascicolo(fascicolo_id)
    if fascicolo is None:
        return {"ok": False, "code": "not_found", "message": "Fascicolo non trovato."}
    document_hash = ""
    if not testo and documento_id:
        testo, document_hash = _document_text(fascicolo, documento_id, _document_texts_for_fascicolo(fascicolo, tenant_id))
    if not testo.strip():
        return {"ok": False, "code": "validation_error", "message": "Testo del provvedimento non disponibile (OCR mancante): incollalo o esegui prima l'OCR."}
    result = run_analysis(
        fascicolo=fascicolo,
        testo=testo,
        repo=_repo(),
        cu_tiers=_cu_tiers(),
        fonte=str(payload.get("fonte") or "FASCICOLO"),
        documento_id=documento_id,
        document_hash_sha256=document_hash,
        valore_causa=float(getattr(fascicolo, "valore_causa", 0.0) or 0.0),
        actor_id=_actor_id(),
        tenant_id=tenant_id,
    )
    return result


def build_sentenza_economic_payload(fascicolo_id: str = "") -> dict[str, Any]:
    if not _flag_on():
        return {"ok": False, "code": "feature_disabled", "message": "Controllo economico sentenze non attivo."}
    tenant_id = _tenant_id()
    if not tenant_id:
        return {"ok": False, "code": "tenant_context_required", "message": "Contesto studio non disponibile."}
    # Reading is performed by the motors' job, never by this GET projection.
    auto_report = {"ok":True, "source":"archivio_letture", "analyzed":0}
    repo = _repo()
    audits = repo.list_sentenza_audits(tenant_id, fascicolo_id=fascicolo_id)
    events = repo.list_economic_events(tenant_id, fascicolo_id=fascicolo_id)
    from web.services.archivio_letture_runtime import fatti_fascicolo
    fascicolo = _resolve_fascicolo(fascicolo_id) if fascicolo_id else None
    if fascicolo is not None:
        fatti = fatti_fascicolo(fascicolo, canonico=False)
        from pct.archivio_letture.pertinenza_documentale import precedenti_del_fascicolo

        esclusi = precedenti_del_fascicolo(fascicolo, fatti)
        impronte = {_document_id(d): _document_hash(d) for d in getattr(fascicolo, "documenti", [])}
        from pct.sentenza_automatica import CREDITI

        # Le vecchie letture potevano attribuire a una memoria il credito che
        # l'avvocato chiedeva nelle conclusioni. Conserva le decisioni esplicite.
        crediti_decisi = {
            e.get("source_id") for e in events
            if e.get("event_type") in CREDITI and e.get("status") in {"confirmed", "rejected"}
        }
        audits = [a for a in audits if str(a.get("documento_id") or "") not in esclusi
                  and not (a.get("fonte") == "ARCHIVIO_LETTURE" and a["id"] not in crediti_decisi
                           and ((a.get("audit") or {}).get("sentenza") or {}).get("tipo_provvedimento") == "incerto")
                  and (a.get("fonte") not in {"FASCICOLO_AUTO", "ARCHIVIO_LETTURE"}
                       or (a.get("fonte") == "ARCHIVIO_LETTURE"
                           and a.get("document_hash_sha256") == impronte.get(str(a.get("documento_id") or ""))))]

        validi = {a["id"] for a in audits}
        events = [e for e in events if e.get("source_type") != "sentenza_economic_audit" or e.get("source_id") in validi]
    # Un credito una volta sola, anche se la sentenza è arrivata da più vie: la decisione dell'avvocato prevale.
    from pct.sentenza_automatica import fondi_doppioni

    events = fondi_doppioni(events, audits)
    summary = build_sentenze_economiche_summary(audits, events)
    # Ogni card economica apre solo le fonti degli eventi che la alimentano.
    # Nessuna associazione per importo, nome file o documento più recente.
    from web.services.registro_letture_runtime import registro_corrente
    inventory = registro_corrente().oggetti(tenant_id, fascicolo_id) if fascicolo else []
    by_audit = {str(a["id"]): a for a in audits}
    kinds = {
        "Spese liquidate da incassare (cliente)": "apri_credito_cliente",
        "Spese distratte in favore dell'avvocato": "apri_credito_avvocato_antistatario",
    }
    for card in summary["worklist"]:
        event_type = kinds.get(card["label"])
        if not event_type:
            continue
        sources = []
        seen = set()
        for event in events:
            if event.get("event_type") != event_type or event.get("status") not in {"to_review", "confirmed"}:
                continue
            audit = by_audit.get(str(event.get("source_id") or ""))
            if not audit or event.get("source_type") != "sentenza_economic_audit":
                continue
            fonte = fonte_audit(audit, inventory, fascicolo_id)
            if fonte is None or fonte["href"] in seen:
                continue
            seen.add(fonte["href"])
            detail = audit.get("audit") or {}
            capo = (detail.get("sentenza") or {}).get("spese_liquidate") or {}
            sources.append({"href": fonte["href"], "label": fonte["label"],
                            "context": str(capo.get("testo_capo_spese") or "Fonte della voce economica")})
        card["sources"] = sources
    return {"ok": True, "fascicoloId": fascicolo_id, "audits": audits, "eventi": events, "summary": summary, "autoAnalysis": auto_report}


def confirm_economic_action(payload: dict[str, Any]) -> dict[str, Any]:
    if not _flag_on():
        return {"ok": False, "code": "feature_disabled", "message": "Controllo economico sentenze non attivo."}
    tenant_id = _tenant_id()
    if not tenant_id:
        return {"ok": False, "code": "tenant_context_required", "message": "Contesto studio non disponibile."}
    event_id = str(payload.get("eventId") or "").strip()
    decision = str(payload.get("decision") or "").strip().lower()
    if not event_id or decision not in _CONFIRM_STATUS:
        return {"ok": False, "code": "validation_error", "message": "Evento o decisione non validi."}
    repo = _repo()
    actor_id = _actor_id()
    repo.update_event_status(tenant_id, event_id, status=_CONFIRM_STATUS[decision], reviewed_by=actor_id)
    repo.record_decision(
        tenant_id=tenant_id, actor_id=actor_id, kind="economic_action_review",
        subject_ref=event_id, decision=_CONFIRM_STATUS[decision],
        rationale=f"Revisione avvocato: {decision}", evidence={"event_id": event_id},
    )
    return {"ok": True, "eventId": event_id, "status": _CONFIRM_STATUS[decision]}


def run_pec_economic_trigger(
    *,
    classification: dict[str, Any],
    fascicolo: Any,
    testo: str,
    repo: SentenzaEconomicRepository,
    cu_tiers: list[tuple[float, float]] | None = None,
    tenant_id: str = "",
    message_id: str = "",
    document_hash_sha256: str = "",
    actor_id: str = "pec-presidio",
) -> dict[str, Any]:
    """Auto-trigger dal presidio PEC: SOLO su 'deposito_sentenza', SOLO in anteprima.

    Non scrive nulla di definitivo: l'audit e gli eventi restano `to_review` come
    alert 'documento da verificare economicamente'. La conferma resta manuale.
    """

    from pct.sentenza_economic_workflow import should_trigger_economic_audit

    if not should_trigger_economic_audit(classification):
        return {"ok": False, "code": "not_triggered", "message": "PEC non classificata come deposito di sentenza."}
    if not testo.strip():
        return {"ok": False, "code": "validation_error", "message": "Testo del provvedimento non disponibile: OCR mancante."}
    return run_analysis(
        fascicolo=fascicolo,
        testo=testo,
        repo=repo,
        cu_tiers=cu_tiers,
        fonte="PEC",
        message_id=message_id,
        document_hash_sha256=document_hash_sha256,
        valore_causa=float(getattr(fascicolo, "valore_causa", 0.0) or 0.0),
        actor_id=actor_id,
        tenant_id=tenant_id,
    )


def genera_parcella_from_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Wrapper con contesto: genera la parcella da un credito confermato."""

    if not _flag_on():
        return {"ok": False, "code": "feature_disabled", "message": "Controllo economico sentenze non attivo."}
    tenant_id = _tenant_id()
    if not tenant_id:
        return {"ok": False, "code": "tenant_context_required", "message": "Contesto studio non disponibile."}
    event_id = str(payload.get("eventId") or "").strip()
    fascicolo_id = str(payload.get("fascicoloId") or "").strip()
    if not event_id or not fascicolo_id:
        return {"ok": False, "code": "validation_error", "message": "Evento e fascicolo obbligatori."}
    repo = _repo()
    evento = next(
        (e for e in repo.list_economic_events(tenant_id, fascicolo_id=fascicolo_id) if e.get("id") == event_id),
        None,
    )
    if evento is None:
        return {"ok": False, "code": "not_found", "message": "Evento economico non trovato."}
    fascicolo = _resolve_fascicolo(fascicolo_id)
    if fascicolo is None:
        return {"ok": False, "code": "not_found", "message": "Fascicolo non trovato."}
    from web.services.sentenza_proposte_runtime import _parcelle_per_evento

    gia_generata = _parcelle_per_evento(fascicolo_id).get(event_id)
    if gia_generata:
        # Una parcella per credito: il secondo clic non duplica la voce.
        return {"ok": True, "eventId": event_id, "parcella": gia_generata, "alreadyPresent": True}
    try:
        from pct.fatturazione import parcella_revision
        from pct.sentenza_economic_workflow import genera_parcella_da_credito
        from web.helpers import get_fatturazione
        from web.services.proforma_da_sentenza import proforma_della_liquidazione
        from web.services.registro_letture_runtime import registro_corrente

        fatturazione = get_fatturazione()
        if evento.get("status") == "confirmed":
            sorgente = str(evento.get("source_id") or "")
            audit = next(
                (riga for riga in repo.list_sentenza_audits(tenant_id, fascicolo_id=fascicolo_id)
                 if riga.get("id") == sorgente),
                None,
            )
            if audit:
                registro = registro_corrente(sola_lettura=True)
                inventario = registro.oggetti(tenant_id, fascicolo_id) if registro else []
                fonte = fonte_audit(audit, inventario, fascicolo_id)
                if fonte and fonte["label"] and {o.impronta.lower() for o in inventario
                        if o.presente and o.nome == fonte["label"]} == {fonte["sha256"]}:
                    proforma = proforma_della_liquidazione(
                        fatturazione.per_fascicolo(fascicolo_id), evento=evento, documento=fonte["label"],
                        id_cliente=str(getattr(fascicolo, "id_cliente", "") or ""),
                    )
                    if proforma:
                        fatturazione.aggiorna(
                            proforma.id, expected_revision=parcella_revision(proforma),
                            dati_personalizzati={
                                **(proforma.dati_personalizzati or {}),
                                "event_id": event_id,
                                "sentenza_economic_audit_id": sorgente,
                                "beneficiario_credito": evento.get("beneficiary_type"),
                            },
                        )
                        return {"ok": True, "eventId": event_id, "parcella": proforma.numero,
                                "parcellaId": proforma.id, "alreadyPresent": True}
        result = genera_parcella_da_credito(
            evento=evento, fascicolo=fascicolo, fatturazione=fatturazione,
            creato_da=_actor_id(), audit_id=str(evento.get("source_id", "") or ""),
        )
    except Exception:
        return {"ok": False, "code": "error", "message": "Generazione parcella non riuscita."}
    if result.get("ok"):
        parcella = result.get("parcella")
        repo.record_decision(
            tenant_id=tenant_id, actor_id=_actor_id(), kind="parcella_generata_da_sentenza",
            subject_ref=fascicolo_id, decision="parcella_creata",
            rationale=f"Parcella origine=sentenza da evento {event_id}",
            evidence={"event_id": event_id, "parcella_id": str(getattr(parcella, "id", "") or "")},
        )
        return {"ok": True, "parcellaId": str(getattr(parcella, "id", "") or ""), "eventId": event_id}
    return result


__all__ = [
    "run_analysis",
    "ensure_fascicolo_sentenza_economic_analysis",
    "analyze_fascicolo_document",
    "build_sentenza_economic_payload",
    "confirm_economic_action",
    "run_pec_economic_trigger",
    "genera_parcella_from_event",
]
