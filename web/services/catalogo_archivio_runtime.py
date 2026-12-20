"""Aggiorna il catalogo del singolo fascicolo dai testi SQL correnti."""
from __future__ import annotations
from typing import Any
from pct.document_intelligence.catalog_context import fascicolo_catalog_context
from pct.document_intelligence.catalog_pipeline import FascicoloDocumentCatalogPipeline
from pct.document_intelligence.catalog_resolver import RESOLVER_VERSION, resolve_profile
from pct.document_intelligence.sources import DocumentAISource

# Dopo un aggiornamento delle regole (RESOLVER_VERSION) il giro automatico ricataloga i documenti già catalogati
# dai testi salvati, senza rileggerli: al più questo numero per fascicolo e per giro, il resto al giro successivo
# (registro delle letture, letture incrementali). I documenti nuovi o cambiati non aspettano il lotto.
LOTTO_RICATALOGAZIONE = 200


def _text(value: Any) -> str:
    return str(getattr(value, 'value', value) or '').strip()


def _human(assignment: Any) -> bool:
    """Decisione dell'avvocato da non rileggere: la correzione scritta a mano sempre; la conferma di una proposta
    automatica solo finché le regole sono quelle con cui è stata fatta (poi si ricontrolla e, se il contenuto dice
    altro, torna proposta con la spiegazione: ``catalog_pipeline._rivedi_conferma``)."""
    if assignment is None:
        return False
    if assignment.source_state == 'manual_override':
        return True
    return assignment.status == 'confirmed' and assignment.resolver_version == RESOLVER_VERSION


def prepara_catalogo(fascicolo: Any, oggetti: list[Any], repository: Any, tenant: str, *, document_ids: set[str] | None = None, retry: bool = False, assegnazioni=None) -> tuple[list, dict, dict]:
    """Solo documenti presenti: l'ID del fascicolo resta distinto dall'ID DocumentAI."""
    fid = str(fascicolo.id)
    # Un documento si riconosce dall'impronta del contenuto in chiaro quando è nota,
    # altrimenti da quella del file conservato: DocumentAI registra l'una o l'altra
    # a seconda che abbia letto il contenuto o solo l'inventario.
    candidati: dict[str, list[str]] = {}
    for o in oggetti:
        if o.tipo != 'documento' or not o.presente or (document_ids is not None and str(o.oggetto_id) not in document_ids):
            continue
        impronte = [i for i in dict.fromkeys((_text(o.sha256), _text(getattr(o, 'sha256_archivio', '')))) if i]
        if impronte:
            candidati[o.oggetto_id] = impronte
    tutte = {i for impronte in candidati.values() for i in impronte}
    ready = {}
    for record in sorted(repository.list_documents(tenant, fid), key=lambda r: _text(r.updated_at), reverse=True):
        if _text(record.status) == 'ready' and record.sha256 in tutte:
            ready.setdefault(record.sha256, record)
    hashes = {doc_id: next((i for i in impronte if i in ready), impronte[0]) for doc_id, impronte in candidati.items()}
    assignments = {}
    if assegnazioni is None:
        assegnazioni = repository.list_catalog_assignments(tenant, fid)
    for assignment in sorted(assegnazioni, key=lambda a: _text(a.updated_at), reverse=True):
        assignments.setdefault((assignment.document_id, assignment.document_sha256), assignment)
    context = fascicolo_catalog_context(fascicolo)
    profile, _ = resolve_profile(context)
    report = {'fascicolo_id': fid, 'source_of_truth': repository.backend_kind, 'read_mode': 'sql_text_only', 'file_reads': 0,
              'resolver_version': RESOLVER_VERSION, 'current_documents': len(fascicolo.documenti),
              'stale_assignments': 0, 'missing_assignments': 0, 'manual_or_confirmed_preserved': 0,
              'waiting_for_text': 0, 'eligible_documents': 0, 'deferred_to_next_round': 0, 'status': 'unchanged'}
    lotto = LOTTO_RICATALOGAZIONE if document_ids is None and not retry else None
    ricatalogati = 0
    sources, texts = [], {}
    for doc in fascicolo.documenti:
        doc_id = str(doc.id)
        if document_ids is not None and doc_id not in document_ids:
            continue
        sha = hashes.get(doc_id, '')
        record = ready.get(sha)
        if record is None:
            report['waiting_for_text'] += 1
            continue
        assignment = assignments.get((doc_id, sha))
        if _human(assignment):
            report['manual_or_confirmed_preserved'] += 1
            continue
        stale = assignment is None or assignment.resolver_version != RESOLVER_VERSION or (assignment.document_version_id or '') != record.current_version_id
        if assignment is not None and profile:
            stale = stale or any((getattr(assignment, attr, '') or '') != value for attr, value in (
                ('profile_id', profile), ('legal_area', context.get('area') or ''),
                ('legal_branch', context.get('branca') or ''), ('legal_subfamily', context.get('sottobranca') or '')))
        if not stale and not retry:
            continue
        if assignment is not None and lotto is not None:
            if ricatalogati >= lotto:
                report['deferred_to_next_round'] += 1
                continue
            ricatalogati += 1
        report['missing_assignments' if assignment is None else 'stale_assignments'] += 1
        extracted = repository.get_extracted_text(tenant, fid, record.id, record.current_version_id)
        text = _text(getattr(extracted, 'text', ''))
        # Anche un corpo email letto dal file ancora cifrato a riposo («Corpo email: PCTENC…»): byte, non testo.
        if not text or 'PCTENC' in text[:400] or 'binary-best-effort' in _text(getattr(extracted, 'extraction_engine', '')) or _text(getattr(extracted, 'extraction_engine', '')) == 'email.message':
            report['waiting_for_text'] += 1
            continue
        filename = _text(getattr(doc, 'nome', '')) or record.original_filename
        source = DocumentAISource(
            tenant_id=tenant, fascicolo_id=fid, source_id=doc_id,
            source_type='portale_telematico' if _text(getattr(doc, 'fonte_documento', '')) == 'PORTALE_TELEMATICO' else 'documenti_fascicolo',
            filename=filename, safe_filename=record.safe_filename, file_type=record.file_type,
            mime_type=record.mime_type, size_bytes=record.size_bytes, sha256=sha, updated_at=record.updated_at,
            supported=True, metadata={
                'documento_id': doc_id, 'document_ai_id': record.id, 'document_version_id': record.current_version_id,
                'fonte_documento': _text(getattr(doc, 'fonte_documento', '')), 'tipo_documento': _text(getattr(doc, 'tipo', '')),
                'id_deposito_pct': _text(getattr(doc, 'id_deposito_pct', '')), 'nome_portale': _text(getattr(doc, 'nome_portale', '')),
                'classificazione_portale': _text(getattr(doc, 'classificazione_portale', '')), 'archive_reading': True})
        sources.append(source)
        texts[doc_id] = text
    report['eligible_documents'] = len(sources)
    return sources, texts, report


def conferma_catalogo_archiviato(registro, tenant: str, fascicolo_id: str, oggetti, assegnazioni) -> int:
    """Riallinea le ricevute alle assegnazioni già salvate per lo stesso contenuto."""
    per_documento = {(a.document_id, a.document_sha256): a for a in assegnazioni}
    esistenti = {}
    for oggetto in oggetti:
        if oggetto.tipo != "documento" or not oggetto.presente:
            continue
        for sha in (oggetto.sha256, oggetto.sha256_archivio):
            if sha and (assegnazione := per_documento.get((oggetto.oggetto_id, sha))) is not None:
                esistenti[oggetto.oggetto_id] = (oggetto, assegnazione)
                break
    da_confermare = registro.da_confermare(
        tenant, fascicolo_id, "catalogo", oggetti=(o for o, _ in esistenti.values()),
    )
    per_versione = {}
    for oggetto in da_confermare:
        versione = _text(esistenti[oggetto.oggetto_id][1].resolver_version)
        per_versione.setdefault(versione, []).append(oggetto)
    return sum(registro.segna_letti(
        tenant, fascicolo_id, gruppo, "catalogo", versione=versione or None,
        esito={"fonte": "assegnazione di catalogo", "resolver_version": versione},
    ) for versione, gruppo in per_versione.items())


def _oggetti_documento(oggetti) -> dict[str, Any]:
    return {str(o.oggetto_id): o for o in oggetti if o.tipo == 'documento' and o.presente}


def _senza_errori_gia_registrati(registro, tenant: str, fascicolo_id: str, oggetti, sources: list, report: dict) -> list:
    """Un documento già fallito con queste regole e questa impronta non si ritenta a ogni giro.

    Si riprova con il comando esplicito (``retry``) o quando cambiano le regole del catalogo.
    """
    correnti = _oggetti_documento(oggetti)
    falliti = {
        lettura.oggetto_id for lettura in registro.letture(tenant, fascicolo_id, lettore='catalogo')
        if lettura.tipo == 'documento' and lettura.stato == 'errore'
        and (oggetto := correnti.get(lettura.oggetto_id)) is not None and lettura.sha256 == oggetto.impronta
        and _text((lettura.esito or {}).get('resolver_version')) == RESOLVER_VERSION}
    report['previous_errors_skipped'] = sum(1 for source in sources if source.source_id in falliti)
    return [source for source in sources if source.source_id not in falliti]


def _registra_errori_catalogo(registro, tenant: str, fascicolo_id: str, oggetti, falliti: set[str]) -> int:
    """Ricevuta negativa del solo documento non classificato, con il motivo in italiano."""
    from pct.document_intelligence.motivi_lettura import MOTIVI

    correnti = _oggetti_documento(oggetti)
    registrati = 0
    for document_id in sorted(falliti):
        oggetto = correnti.get(document_id)
        if oggetto is None:
            continue
        registro.segna_letto(tenant, fascicolo_id, oggetto, 'catalogo', stato='errore', esito={
            'error_code': 'catalog_pipeline_error', 'motivo': MOTIVI['catalog_pipeline_error'],
            'resolver_version': RESOLVER_VERSION})
        registrati += 1
    return registrati


def aggiorna_catalogo_da_archivio(fascicolo: Any, registro: Any = None, *, applica: bool = True, document_ids: set[str] | None = None, retry: bool = False, actor: str = "archivio-letture.catalogo") -> dict[str, Any]:
    from web.services.document_intelligence_runtime import build_document_ai_service, document_ai_tenant_id, _registra_catalogo
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    registro = registro or registro_corrente()
    tenant = document_ai_tenant_id()
    repository = build_document_ai_service().repository
    if repository.backend_kind not in {'sqlite', 'postgresql'}:
        raise ValueError('Catalogo archivio richiede una fonte SQL')
    tenant_registro = tenant_corrente()
    oggetti = registro.oggetti(tenant_registro, fascicolo.id)
    assegnazioni = repository.list_catalog_assignments(tenant, fascicolo.id)
    sources, texts, report = prepara_catalogo(fascicolo, oggetti, repository, tenant, document_ids=document_ids, retry=retry, assegnazioni=assegnazioni)
    report['dry_run'] = not applica
    if not applica:
        return report
    if not retry:
        sources = _senza_errori_gia_registrati(registro, tenant_registro, fascicolo.id, oggetti, sources, report)
    if not sources:
        if assegnazioni:
            report['ricevute_registro'] = conferma_catalogo_archiviato(
                registro, tenant_registro, fascicolo.id, oggetti, assegnazioni,
            )
        return report
    precedenti = {}
    if retry and document_ids is not None:
        for source in sources:
            precedente = repository.get_catalog_assignment(tenant, fascicolo.id, source.source_id, document_sha256=source.sha256)
            if precedente is not None:
                precedenti[source.source_id] = precedente
    from web.services.identita_cliente_runtime import identita_del_cliente

    identita = identita_del_cliente(fascicolo)
    pipeline = FascicoloDocumentCatalogPipeline(repository, text_provider=lambda doc_id: texts.get(doc_id, ''),
        client_name=identita['nome'], client_id=identita['id'], client_tax_code=identita['codice_fiscale'],
        client_birth_date=identita['data_nascita'])
    run = pipeline.run(tenant_id=tenant, fascicolo=fascicolo, sources=sources, actor=actor, process=True, retry=retry)
    report['run'] = run.to_dict()
    # Il guasto di un documento resta suo (ricevuta «catalogo» in errore con il motivo): la consegna del
    # fascicolo non fallisce e non si ritenta a ogni giro. Un errore senza documento è invece della consegna.
    falliti = set(run.failed_document_ids)
    report['documents_in_error'] = _registra_errori_catalogo(registro, tenant_registro, fascicolo.id, oggetti, falliti)
    errori_consegna = len(run.errors) > len(falliti)
    report['status'] = 'error' if errori_consegna else ('updated' if run.processed else 'unchanged')
    if run.processed and precedenti:
        from pct.document_intelligence.models import new_id, utc_now
        for document_id, precedente in precedenti.items():
            repository.append_audit_event({
                'id': new_id('catalog-audit'), 'tenant_id': tenant, 'fascicolo_id': fascicolo.id,
                'document_id': document_id, 'version_id': precedente.document_version_id,
                'user_id': actor, 'event_type': 'document_catalog.reclassified_from_archive',
                'timestamp': utc_now(), 'sha256': precedente.document_sha256,
                'payload': {'motivo': 'Rilettura puntuale richiesta sul testo corrente già archiviato',
                            'precedente': {'etichetta': precedente.document_label,
                                'status': precedente.status, 'confidence': precedente.confidence,
                                'source_state': precedente.source_state, 'motivo': precedente.reason,
                                'lex_lettura': dict((precedente.metadata or {}).get('lex_lettura') or {})}},
            })
    assignments = repository.list_catalog_assignments(tenant, fascicolo.id)
    _registra_catalogo(fascicolo.id, sources, {(a.document_id, a.document_sha256): a for a in assignments})
    return report
