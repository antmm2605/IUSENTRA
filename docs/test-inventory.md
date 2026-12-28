# Inventario test IUSENTRA

Aggiornato: 2026-05-14, fase 14 `fasereact`.

Inventario generato da `scripts/react-migration/generate_app_v2_test_docs.py`. Non sostituisce l'esecuzione dei test: classifica i file presenti e rende visibili gap, aree e stato.

## Sintesi

- File pytest censiti: 1694.
- Smoke/script censiti: 6.
- Runner frontend component/VRT rilevati: nessuno; copertura UI tramite gate statici fase 9.

| Tipo test | Conteggio |
| --- | --- |
| API contract | 147 |
| Backend | 266 |
| E2E | 16 |
| Frontend static gate | 1 |
| Frontend/UI | 538 |
| RBAC | 268 |
| Security | 67 |
| Smoke CLI | 6 |
| Tenant isolation | 392 |

## Fasi pytest governate

| Fase | Descrizione | File censiti |
| --- | --- | --- |
| 00-ci-contracts | Contratti CI, packaging, sicurezza minima e guardrail tecnici rapidi. | 41 |
| 01-flask-core | Bootstrap Flask, autenticazione, sicurezza web, osservabilita' e superfici operative. | 30 |
| 02-react-ui | Contratti React, regia, topbar, layout mobile e coerenza design system. | 37 |
| 03-core-business | Domini gestionali: clienti, fascicoli, agenda, preventivi, tariffario e workflow economico. | 99 |
| 04-storage | Persistenza, migrazioni, tenant, repository SQL e parita' storage. | 35 |
| 05-documents | Documenti, template atti, editor, firma visibile e intelligenza documentale. | 80 |
| 06-telematico | PCT, PEC, portali telematici, SIGP, buste, Local Signer e deposito. | 98 |
| 07-lex-ai | Lex, assistenti, fonti ufficiali, legal intelligence, coverage AI e ricerca. | 385 |
| 08-e2e | Flussi end-to-end e golden path ufficiali. | 6 |
| 09-misc | Test non classificati dalle fasi principali | 883 |

## Suite CI aggiuntive

| Suite | Target | Esempi |
| --- | --- | --- |
| acquisition-ocr | 20 | tests/test_document_ocr.py, tests/test_document_ocr_documento.py, tests/test_document_ocr_formato.py, tests/test_editor_html_docx.py, tests/test_document_tools.py ... |
| complementare | 0 | n.d. |
| coverage-critical | 570 | tests/test_voice_demo_critical.py, tests/test_lex_modello_voce.py, tests/test_voice_demo_identity.py, tests/test_voice_demo_release.py, tests/test_voice_demo_turn.py ... |
| e2e-nightly | 4 | tests/e2e/test_studio_reale_flow.py, tests/e2e/test_ai_pipeline_full.py, tests/e2e/test_tenant_migration_full.py, tests/e2e/test_operational_crash_day.py |
| e2e-smoke | 1 | tests/e2e/test_studio_reale_flow.py |
| legal-tools | 10 | tests/test_calcolatori_decadenze_e_cassazione.py, tests/test_normative_article_reader.py, tests/test_strumenti_legali.py, tests/test_strumenti_legali_end_to_end.py, tests/test_strumenti_processuali.py ... |
| mailbox-storage | 14 | tests/test_email_mailbox_sql_repository.py, tests/test_email_mailbox_core_schema.py, tests/test_email_sql_client.py, tests/test_email_storage_runtime.py, tests/test_email_storage_errors.py ... |
| quality-overlay | 9 | tests/test_lex_quality_gates.py, tests/test_performance_budget.py, tests/test_local_signer_ai_cache.py, tests/test_estrazione_parti.py, tests/test_archivio_letture.py ... |
| react-shell | 1 | tests/test_react_shell.py |
| reading-native | 42 | tests/test_archivio_letture_controller41.py, tests/test_consegne_controller41.py, tests/test_decorrenze_notifica41.py, tests/test_decorrenze_notifica_runtime41.py, tests/test_decorrenze_qualificazione_http41.py ... |
| reading-regressions | 41 | tests/test_archivio_letture_runtime.py, tests/test_archivio_letture_turni.py, tests/test_ci_cd_gates_phase11.py, tests/test_ci_no_regression_contract.py, tests/test_consegna_presidi.py ... |
| release-readiness | 1 | tests/test_release_readiness.py |
| signer | 3 | tests/test_local_signer.py, tests/test_build_dist.py, tests/test_visible_signature.py |

## Inventario completo

| Area | Tipo test | File | Copre | Gap | Stato |
| --- | --- | --- | --- | --- | --- |
| API contracts | API contract | tests/test_ci_no_regression_contract.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_critical_source_reading_contracts.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_data_flow_contract.py | 403/RBAC, tenant, contratto, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_document_capture_contracts.py | file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_fascicolo_document_catalog_schema_contract.py | tenant, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_lex_widget_contract.py | 403/RBAC | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_openapi_contracts_phase6.py | 403/RBAC, tenant, contratto, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| API contracts | API contract | tests/test_template_atti_frontend_contract.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_agenda.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_calendar_credentials.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_calendar_demo_provider.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_calendar_microsoft_fuso.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_calendar_sync.py | audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_calendar_sync_engine.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | API contract | tests/test_lex_agenda_scadenze_knowledge_matrix.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Agenda | Backend | tests/test_calendar_query_projection.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Backend | tests/test_scadenza_proposta_agenda.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Frontend/UI | tests/test_agenda_actual_duration.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_agenda_cambio_ora.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_agenda_fascicolo_defaults.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_agenda_lavorazione.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_agenda_orario_da_verificare.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_calendar_sql_metadata_preservation.py | 403/RBAC, tenant, feature flag, contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_calendar_sql_records.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | Frontend/UI | tests/test_preparazioni_agenda_links.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Agenda | RBAC | tests/test_agenda_concurrent_api.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | RBAC | tests/test_agenda_del_fascicolo_ruolo.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | RBAC | tests/test_agenda_linguaggio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | RBAC | tests/test_agenda_sql_concurrency.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | RBAC | tests/test_calendar_api.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Security | tests/test_agenda_new_case_context.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_agenda_archivio_source.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_agenda_sql_adoption.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_calendar_query_events.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_calendar_query_preparation.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_calendar_query_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Agenda | Tenant isolation | tests/test_calendar_sql_legacy_reconciliation.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| App V2 | API contract | tests/scripts/test_smoke_app_v2_all.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| App V2 | API contract | tests/test_app_v2_frontend_phase7.py | 403/RBAC, tenant, feature flag, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| App V2 | API contract | tests/test_app_v2_test_plan_phase10.py | tenant, feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| App V2 | Frontend/UI | tests/test_app_v2_page_registry.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| App V2 | Security | tests/test_app_v2_feature_flags.py | feature flag, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| App V2 | Tenant isolation | tests/test_app_v2_area_requirements_phase8.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| App V2 | Tenant isolation | tests/test_app_v2_routing.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | API contract | tests/test_audit_integrations.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Audit | Backend | tests/test_audit_canonical.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Backend | tests/test_audit_hashing.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Backend | tests/test_normattiva_runtime_audit.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Backend | tests/test_pec_audit_20261029.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Frontend/UI | tests/test_audit_merkle.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | Frontend/UI | tests/test_audit_signing.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | Frontend/UI | tests/test_fonti_audit_20261029.py | feature flag, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | Frontend/UI | tests/test_functional_parity_audit.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | Frontend/UI | tests/test_sentenza_economic_audit.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | Frontend/UI | tests/test_termini_audit_20261029.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Audit | RBAC | tests/test_economia_audit_20261029.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Security | tests/test_audit_hmac.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Security | tests/test_audit_worm.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_bundle.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_chain.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_duplicate_presidia.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_emit.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_legal_source_delivery.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_leggibile.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_proof.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_routes.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_audit_snapshot.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_catalogo_audit_20261029.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_extraction_audit_messages.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_pec_audit_pipeline.py | 401 anonimo, 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Audit | Tenant isolation | tests/test_pec_audit_query_connection.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Auth/RBAC | RBAC | tests/test_auth.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Auth/RBAC | RBAC | tests/test_auth_management_routes.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Auth/RBAC | RBAC | tests/test_profili.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | API contract | tests/test_advanced_ai_runtime.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_antiriciclaggio_cliente.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_assistente_followup.py | file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_capability_truth_registry.py | tenant, feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_client_signature_providers.py | 401 anonimo, tenant, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_correlazioni_ricevute_archivio.py | 403/RBAC, tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_daily_plan_service.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_daily_plan_sources.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_embedding_docker_gateway.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_embeddinggemma2_migration_job.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_firma_remota.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_firma_remota_prestatori.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_golden_journeys.py | 403/RBAC, tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_legal_skills_engine.py | 401 anonimo, 403/RBAC, tenant, feature flag, contratto, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_legal_updates_pipeline.py | 403/RBAC, tenant, contratto, file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_local_ai.py | tenant, feature flag, contratto, file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_local_ai_request_paths.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_local_pec_runtime.py | audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_local_pec_snapshot_pdf.py | 401 anonimo, 403/RBAC, tenant, contratto, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_local_pec_snapshots.py | 403/RBAC, tenant, contratto, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_normativa_full_text_prompt.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_normativa_runtime_catalog.py | tenant, contratto, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_notification_presidia_proofs41.py | tenant, contratto, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_observability_runtime.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_ordinary_smtp_transport.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_packaging_consistency.py | tenant, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_payment_evidence.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_payment_links_sql.py | contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_pdf_inspector_engine.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_pec_legal_deadline_cablaggio.py | tenant, contratto, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_pec_term_modification.py | audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_performance_budget.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_permessi_scritture_studio.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_public_provider_retry_completion.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_public_web_http_synthesis.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_rag_rinviato.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_reading_archive_consistency.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_sdi_pec_provenance.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_template_catalog_request_scope.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_transactional_outbox.py | tenant, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | API contract | tests/test_voice_demo_critical.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Backend domain | Backend | tests/test_ai_riserva.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_analyze_caddy_latency.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_anteprima_pdf_malformato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_antiriciclaggio.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_applicazioni_catalogo_lotto1.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_atto_della_causa_registro_ricorsi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_biblioteca_20261019.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_brocardi_adapter.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_cache.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_calcolatori_decadenze_e_cassazione.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_cassa_forense_collaudo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_catalogo_memoria_conclusionale.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_catalogo_varianti_materie.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_catena_esito_anelli.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ciclo_letture.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_collaudo_pagine_cancello.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_compensi_a_tempo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_competenza_lavoro_monitorio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_confronto_cliente.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_conoscenza_penale_competenza.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_conoscenza_schede_istituto.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_contesto_studio_isolato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_contratti_pratiche.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_contributo_esenzioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_contributo_preventivo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_contributo_unificato_stato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_controlli_operativi_chiusura_database.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_crm_intake.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_daily_plan_assignment.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_daily_plan_serializers.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_data_riferimento_edizione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_database_migration.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_date_semantiche.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_deploy_normative_verification.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_design_tokens.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_esenzione_cu_importata.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_esito_udienza.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_exact_legal_reference_guard.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_feriale_per_materia.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_finestra_diurna.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_firma_dispositivi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_fonti_tabelle_indirizzi_stabili.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_fonti_ue_trattati.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_formatting.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_giustizia_amministrativa_testi.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_identita_akn_riscontrata.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_identita_congiunta.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_identity_image_diagnosis.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_identity_preparation.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_identity_reader_resolution.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_indice_impronta_archivio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_indice_sentenza_salvataggio_mirato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_installa_indice_vicini.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_istat_aggiornamento.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_istat_serie_ufficiale.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_istituti_processuali.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_jobs.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_kpi_engine.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_legal_regex_pack.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_legal_update_source_parsers.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_lessico_hunspell.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_lettori_attestati.py | feature flag, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_lettura_a_parti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_lettura_giudicato_prima_archivio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_letture_verifiche_lavoro.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_local_signer_ai_cache.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_local_signer_installer_atomic.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_mediazione_dm150.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_mediazione_procedimenti.py | 403/RBAC, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_mediazione_resource_catalog.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_normativa_struttura.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_normattiva_commi_xml.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_normattiva_importer.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_notification_legal_terms.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_notification_presidia_receipts41.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_notiziario_fonti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_notizie_utili.py | 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_obblighi_notifica.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ocr_marcatori_export.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ocr_page_margins.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ocr_pipeline_adapter.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_offline_case_capture.py | tenant, contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_identita.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_installazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_query.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_reranker.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_riformulazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_openga_server_benchmark.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_operational_live_partial_schema.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ora_italiana.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_outbox_card_catalogo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_pannelli_pronti_calcolatore_raccolto.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_paper_address_recovery.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_pdf_reader_long_geometry.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_pdf_style.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_pec.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_pec_legal_workflow.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_polisweb_diff.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_portali_certificati.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_practice_engine_salvataggio_unico.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_preriscaldamento_archivi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_presidio_udienza_remota_passata.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_procedura_fasi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_procedure_xsd_mapper.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_prompt_library.py | 401 anonimo, 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_public_semantic_selection.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_public_source_html_charset.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_quadro_notifica_ordinatoria.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_quadro_notifica_ordinatoria_versione_8080.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_recupero_crediti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_regia_apertura_fascicolo.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_regia_channels.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_registro_contributo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_revisione_2410_integrita.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_riallinea_proforma_regime.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ricerca_cliente_fascicolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ricerca_legale_norma_citata_numeri.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_ricerca_legale_senza_scritture_ripetute.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_riqualifica_lettore_ripresa.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_riscaldamento_avvio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_runtime_service_checks.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_schede_fonti_decisioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_schede_fonti_per_atto.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scheduler_connection_release.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scheduler_guardiano.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scheduler_health_fallimento_precedente.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scheduler_health_schedule_state.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scheduler_registry_run_index.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_scrittura_controllore_rafforzato.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_semaforo_motori.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_sentenza_archiviazione_signed_source.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_stati_atomici_riconvalida.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_strumenti_lotto2a.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_strumenti_processuali.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_tassi_storici.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_termine_lungo_giurisdizioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_termine_lungo_sentenza.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_termine_lungo_testi_fascicolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_termine_lungo_testi_fascicolo_versione_8080.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_termini_mesi_feriali.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_testi_archiviati.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_time_tracking_passivo.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_topbar_deadline_state_consistency.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_tracking_passivo_migration.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_tracking_passivo_sql.py | tenant, feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_translation_local_client.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_translation_verified_worker.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_uffici_alias_normalization_cache.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_uffici_competenti.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_versione_modello_embedding.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Backend | tests/test_voice_demo_turn.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | E2E | tests/e2e/test_ai_pipeline_full.py | audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/e2e/test_operational_crash_day.py | tenant, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/e2e/test_studio_reale_flow.py | happy/edge path dominio | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_cassazione_atti_v21_predisposti.py | contratto, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_cassazione_datiatto_schemi_esercizio.py | contratto, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_ci_cd_gates_phase11.py | 401 anonimo, 403/RBAC, tenant, feature flag, contratto, file, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_end_to_end_studio.py | tenant | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_golden_paths.py | tenant | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_pec_ocr_pipeline.py | tenant | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_portali_telematici_matrix.py | 401 anonimo | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | E2E | tests/test_strumenti_legali_end_to_end.py | tenant, contratto | richiede ambiente/credenziali quando esce dal test client | censito |
| Backend domain | Frontend/UI | tests/legal_deposit/test_payment_policies.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_abrogazioni_differite.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_adempimenti_provati.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ai_coverage_pipeline.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_aml_screening.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_anagrafica_cliente_portale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ancoraggio_pagamenti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_app_mobile.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_apparenza_campi_pdf.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_applicazioni_repository.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_archivio_contenitori_regressioni.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_archivio_merito.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_archivio_sentenze_per_corte.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_articolo_lettura_e_sentenze.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_assistente_competencies.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_assistente_context_cache.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_avanzamento_transizioni_ripetute.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_biblioteca_confronto_vigente.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_biblioteca_identita.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_biblioteca_lettura.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_bozze_passi.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_bozze_pdf_riallineamento.py | 401 anonimo, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_busta.py | contratto, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_cades_signed_attrs.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_caratteri_incorporati.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catalogo_codici_leggero.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catalogo_conteggi_certezza.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catalogo_profilo_parziale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_collaudo_materie.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_collaudo_notturno.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_guardiano.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_guardiano_runtime.py | 401 anonimo, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_mappa.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_catena_notturna_fascicolo_completo.py | tenant, feature flag, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_censimento_spazio.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_cerdef_biblioteca_edizioni.py | 401 anonimo, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_codici_oggetto_sici_xsd_esercizio.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_coerenza_modello_causa.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_collaudo_lettore.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_collaudo_motori.py | tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_commi_da_fonte_ufficiale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_compact_deadline_priority.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_compensi_catalog_context.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_compensi_forensi_bridge_calcolo.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_compilatore_atti.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_contratti_catalogo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_contributo_quote.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_controllo_studio_preparazione_udienza.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_controllo_studio_udienze_passate.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_copertine_pdf.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_csp_senza_codice_in_linea.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ctu_compensi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ctu_concurrency.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_da_docx.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_danno_biologico_tabelle.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_danno_milano_tabelle.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_dashboard_panoramica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_dashboard_pec_da_esaminare.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_dati_periodici_ufficiali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_decorrenze_qualificazione_http41.py | 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_deploy_chown_collegamenti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_discordanze_senza_studio.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_docker_cleanup_rollback.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_economia_riconvalida.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_economic_dashboard.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_economico_context.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_eidas_tl_monitor.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_evento_confermato_fonti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_evidence_vault.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_bonifico_ricevuto.py | 401 anonimo, 403/RBAC, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_catalogo_depositi_leggero.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_conto_economico.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_gestione_stato.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_lettura.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_lettura_versione_8080.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_operational_presidio.py | 403/RBAC, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_pagina_sezioni.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_quadro.py | 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fascicolo_quadro_versione_8080.py | tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fasi_lente_fascicolo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fasi_mediazione_etichette.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_feature_flags.py | 403/RBAC, feature flag, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_firma_modulo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_firma_pkcs11.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_firma_posizionamento_automatico.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_firma_remota_rotte.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_firme_cades.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fonti_ufficiali_registry.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_fonti_url_ufficiali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gazzetta_da_normattiva.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gazzetta_edizione_rettifiche.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gazzetta_interesse.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gazzetta_tempo_storico.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gazzetta_ufficiale.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_giudice_da_provvedimento.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gunicorn_blocking_requests.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_gunicorn_diagnosi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_hetzner_deploy_sync.py | 403/RBAC, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_hetzner_official_sources_network.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_hetzner_runtime_sources.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_barcode.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_front_rear_link.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_geometry.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_native_source.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_paper_inside.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_preflight.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_identity_preparation_feedback.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_imap_cartelle_effettive.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_incassi_export_request_cache.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_integrazione_leggi_essenziali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_istat_serie_storica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_lacune_norme_composte.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_coverage_ai_resilience.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_coverage_pipeline.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_intelligence.py | 401 anonimo, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_intelligence_daily_engine.py | tenant, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_notification_rulepack.py | contratto, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_official_context.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_platform_catalog.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_source_expansion.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_sources_registry.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_autofetch.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_batch_runner.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_job_queue.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_publish_context.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_surface_jobs.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_update_surface_truth.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_legal_updates_backfill_official_context.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_lettore_tutti_i_formati.py | 401 anonimo, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_lettura_pdf.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_lettura_sentenza_e_trattazione_scritta.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_local_pec_bridge.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_local_pec_send_evidence.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_local_signer.py | 401 anonimo, 403/RBAC, tenant, feature flag, contratto, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_login_brute_force_guard.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_mailbox_callers_errors.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_mailbox_selection.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_manutenzione_chunk_rag.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_materie_oggetto_atto.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_mediazione_sveglia_apertura.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_metadati_akn_riscontrati.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_metrics_endpoint.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_mobile_responsive_css.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_moduli_compilabili.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_moduli_compilazione_contratto.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_monitor_biblioteca_locale.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_motore_preventivo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normativa_akn_identita_numeri.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normativa_akn_trasporto.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normativa_applicabilita.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normativa_mount_image.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normativa_partizioni_versionate.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normative_article_reader.py | 401 anonimo, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normative_consultation.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normative_tables.py | feature flag, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_normattiva_akn_accesso.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_notifica_ricorso_lavoro.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_notification_relata_fascicolo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_notification_workflow.py | 403/RBAC, tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_notifications_projection_governance.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_notiziario_giro.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ocr_utility_word.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_official_sources_registry.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_official_web_gazzetta.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_openga_html.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_openga_lista_unica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_openga_organi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_openga_release_availability.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_openga_worker_update.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagamenti_giustizia.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagamenti_link_pubblici.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagine_errore.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagopa_avvisi_runtime.py | 401 anonimo, 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagopa_captcha_proxy.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pagopa_riuso_e_recupero.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_paper_cover_recovery.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_passi_urgenza_e_collegati.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pat_formweb.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_patch_24410_guardrails.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_patrocinio_adeguamento.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pdf_deadline_import.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pdf_reader_text.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_allegati_firmati.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_change_receipt.py | 401 anonimo, tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_deposit_query_projection.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_hearing_understanding.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_legal_deadline_proposer.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pec_legal_families.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_percorso_grado_giurisdizione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_percorso_pratica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_pianificazioni_registro_e_codice.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_polisweb_eventi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_polisweb_sync_job.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_post_acceptance_obligations.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_practice_engine_profiles.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_practice_engine_state_machine.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_practice_engine_structure.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_practice_engine_validators.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_prassi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_precedenti_notifica.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_preparazioni_commands.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_preparazioni_forms.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_preparazioni_start.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_prepare_historic_notification_schema.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_prepare_reading_runtime_riprova.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_presidio_economico_letture_ripetute.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_presidio_health.py | tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_prestazioni_verifica_visiva_per.py | 401 anonimo, 403/RBAC, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedura_atti_provenienza.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_completion_api.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_completion_fusion.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_completion_models.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_completion_source_plan.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_completion_validator.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_inventory_importer.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_procedure_lifecycle_edges.py | tenant, contratto, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_profilo_procedurale_dati_certi.py | tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_proforma_da_sentenza.py | tenant, feature flag, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_proiezione_cache_akn.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_proposte_decorse.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_provenienza_edizione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_provvedimenti_formule_tribunali.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_public_page_evidence.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_public_query_scope.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_public_web_stream_scope.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_quadro_una_verita.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_recupero_norme_puntuale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_redazione_semplificato_pubblico_impiego.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_refusi_fonte.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_regia_api_payloads.py | 403/RBAC, feature flag, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_regia_controllo_studio.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_regia_no_shortcuts.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_regia_scoped_loading.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_regia_worklist.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_reginde.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_registro_applicabilita_runtime.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_registro_ppaa_harvest_public.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_rendering_pdf.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_reports.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_revisione_2410_template.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riallinea_articoli_normattiva.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_codice_articolo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_fonti_partizioni.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_legale_altre_corti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_legale_cassazione_tempo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_legale_news_contesto.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_legale_pertinenza_estremi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricerca_numero_articolo_veloce.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricevuta_pagopa_caricata.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ricevute_pec_gestore.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riconciliazione_bancaria.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riconvalida_akn.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riconvalida_economia_runtime.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riconvalida_termine_lungo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riconvalida_termine_lungo_versione_8080.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_riunione_doppioni.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_runtime_resilience.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_schede_fonti_partizioni_sql.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_schede_modelli_catalogo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_scheduler_admin.py | tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_scheduler_corsie.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_scheduler_memoria.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_scheduler_notturno.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_scheduler_registry_intervalli.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_selezione_fonti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sentenza_economic_dashboard.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sentenzeweb_recovery.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_signed_attachment_preview.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sqlite_module_repair.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_statistiche_chiusure.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_stime_motivate.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_structured_logging.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_strumenti_lotto2b.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_strumenti_lotto2b2.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_studio_demo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_studio_voice_assistant.py | 403/RBAC, feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sveglia_lettura_sentenze.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sync.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_sync_uffici.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_tabelle_doppia_rappresentazione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_template_normative_compliance.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_template_runtime_snapshot_sql.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_tempo_ricerca.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_termini_esclusioni_feriali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_termini_penali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_termini_processuali.py | tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_termini_riti.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_terminology_aliases.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_territorio_italia.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_timer_timesheet_atomico.py | 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_timesheet.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_timesheet_canonical_sql.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_topbar_hooks.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_ue_regolamenti_guue.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_uffici_giudiziari_comuni_db.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_utility_correzioni_20261119.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_verita_catalogo.py | tenant, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_visible_signature.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_workflow_commerciale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_workflow_onboarding.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | Frontend/UI | tests/test_workflow_pipeline.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Backend domain | RBAC | tests/legal_deposit/test_penal_deposit_rules.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_addestramento_catalogo.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_admin_database_operational_source.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_api_schede_fonti.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_applicazioni.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_archivio_letture.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_assistente_execution_policy.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_assistente_focus.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_attestazione_conformita.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_caratteri_reali.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_catalogo_provvedimento_giudice.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_catalogo_revisione_20261110.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_classificatore_catalogo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_coda_letture_equa.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_coerenza_termini_20261110.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_collaboratori_fascicolo_api.py | 401 anonimo, 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_collaudo_estinzione_e_compensazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_collaudo_pec_ostili.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_compliance_cockpit.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_comunicazioni_cancelleria_eventi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_condivisione.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_conoscenza_struttura.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_conservazione_pdv.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_contabilita_studio.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_conto_economico_sentenza_letta.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_controllo_mailbox_sql.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_controllo_presa_visione.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_correzioni_pec_20261108.py | 401 anonimo, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ctu.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ctu_routes_integrity.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_dashboard_pec_da_esaminare_versione_8080.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_database.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_date_instaurazione_letture.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_destinatari_notifica_pa.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_digital_signature_workflow.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_esportazione_fedele.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_estrazione_esito.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_estrazione_parti.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_estrazione_parti_toponimi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_fascicolo_controparti_aggiuntive.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_fascicolo_edit_revision.py | 401 anonimo, 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_fascicolo_invoice_options.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_fascicolo_normativa.py | 401 anonimo, 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_fascicolo_pec_cancelleria.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_filtro_ricerca_esterna.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_firma_personale.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_formulario_legale.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_gazzetta_riserva_sola_lettura.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_gazzetta_storico_testi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_guasti_catena_intera.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_invoice_receipts_routes.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_legal_ocr_structured.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_lessico_correttore.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_lettura_normativa_receipts.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_lettura_rito_fase_udienze_vere.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_local_ai_contesto_unico.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ministerial_xsd_catalog.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_mobile_layout.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_motore_ocr_unico.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_native_corpus_readers.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_normativa_materie.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_note_127_ter_decreto_senza_data.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_note_vigenti.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_notiziario_rilevanza_norme.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ocr_consenso_revisioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ocr_impaginazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_openga_catalogo.py | 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_openga_metadati.py | 403/RBAC, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_operational_catalog_regressions.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pannelli_fonti_ambiti.py | feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pannelli_profilo_cambiato.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pat_contributo_modulo.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pat_formweb_api.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pec_case_identity.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pec_collegamento_certo.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pec_collegamento_ufficio.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pec_economia_contributo_unificato.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_pec_legal_event_understanding.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_percorso_dopo_sentenza.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_permessi_credenziali_caselle.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_permessi_scritture_economia.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_polisweb_cerca_rg.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_polisweb_fascicolo_sync.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_portale_economici.py | 403/RBAC, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_preparazioni_classic_routes.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_preparazioni_http.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_prepare_core_reading_schemas.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_presidio_fascicolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_presidio_processuale_ruleset.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_prima_nota.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_procedura_atti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_procedura_atti_contratti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_procedure_lifecycle.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_profilo_esecuzione.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_provvedimenti_giudice.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ptt_sigit.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ptt_sigit_api.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ragionamento_casi_collaudo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ragionamento_casi_collaudo_versione_8080.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ragionamento_regole.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_reginde_sync_cache.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_registro_ppaa_sync_cache.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_registro_sintesi_fascicolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_responsabile_conformita.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_revisione_2410_sicurezza.py | 401 anonimo, 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_rg_non_riferimento_normativo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_legale_norma_citata.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_openga_cli.py | 403/RBAC, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_unica.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_unica_collaudo_2490_15.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_unica_consulta_direttive.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_unica_istituti.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricerca_unica_rami.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ricevuta_prima_del_ruolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_riconvalida_letture.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ripristino_udienze_cancelleria.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ruolo_esteso.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_schede_compilazione.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_scheduler_registry.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_scrittura_sicura.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_sentenza_a_verbale_catena_economica.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_sentenza_proposte_definizione.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_sentenzeweb_runtime.py | 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_sicurezza_accesso_registro_csv.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_sincronizzazione_pec_leggera.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_stato_fascicolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_stesura_biblioteca_mancante.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_telematic_deposit_workflow.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_telematic_registry_fail_closed.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_termine_scritto_e_collettivi.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_timesheet_command_json.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_timesheet_sql_concurrency.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ufficio_amministrativo_e_profilo_pec.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_ufficio_troncato_sentenza.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_unlimited_ocr_integration.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_utility_catalog.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_verifica_fedelta.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | RBAC | tests/test_viewer_pdf_forms.py | 403/RBAC, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_assistente_legal_reference_guard.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_assistente_social.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_assistente_social_intent.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_ci_scaricamento_codice.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_codeql_sarif_gate.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_date_campi_modello.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_download_fonti_native.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_gazzetta_connector.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_healthcheck.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_identity_image_adapter.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_legal_intelligence_repository.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_legal_update_safe_diagnostics.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_legal_update_source_capabilities.py | contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_legal_update_web_verification_attachments.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_load_verified_release_image.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_mailbox_routes_wiring.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_normattiva_client.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_normattiva_ripresa_zip.py | 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_official_sources_retriever.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_openga_recupero.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_pagopa_prefill.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_pat_verifica_modulo.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_pdf_reader_activity_assets.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_pec_pagopa_rt.py | contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_pillow_imagemath_non_usato.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_portainer_deploy.py | feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_procedure_coverage_ext.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_procedure_knowledge_pipeline.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_public_page_reader.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_public_source_html_structure.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_rate_limit.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_schede_fonti.py | 401 anonimo, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_scheduler.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_secrets_manager.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_sentenzeweb_bridge.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_sentenzeweb_nightly.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Security | tests/test_snapshot_normattiva_public.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/scripts/test_smoke_lib.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_admin_database_statistics_cache.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_analisi_fatti_respinti.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_event_retry_budget.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_fatti_request_snapshot.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_letture_controller41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_letture_occupato.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_letture_runtime.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_archivio_letture_turni.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_assistente_redazionale.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_backfill_archivio_batches.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_catalogo_casi_reali.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_checklist_atti.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_client_existing_identity.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_codeql_public_surface_regressions.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_collaudo_correzioni.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_condivisioni_sql_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_consegna_presidi.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_consegne_controller41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_controllo_studio_completamento_collettivo.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_crm_routes.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ctu_deadline_delivery.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ctu_runtime.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ctu_sql_adoption.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ctu_sql_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_api.py | 401 anonimo, 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_collectors.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_deduplication.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_eventi_unici.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_models.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_perf.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_priority.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_repository.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_scheduler.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_daily_plan_scheduling.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_dashboard_mailbox_sync.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_decorrenze_notifica41.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_decorrenze_notifica_runtime41.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_deposit_query_worker_runtime.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_diagnosi_errori_app.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_discordanze_letture.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_docker_entrypoint.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_esito_sentenze_recovery.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_esperienza_conclusi_non_blocca_la_coda.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fascicolo_cliente_da_collegare.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fascicolo_detail_ux.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fascicolo_lettura_verifiche.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fascicolo_pec_presidio.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fascicolo_sentenza_economica.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fatti_revalidation_cas.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_fonti_in_sfondo.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_forensic_applicability41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_giudice_archivio_recovery.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_guasti_sistema_e_riavvii.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_hetzner_post_deploy_cleanup.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_hetzner_termini_cutover.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_hetzner_verify_reading_registries.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_identity_client_backfill.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_identity_sources_sql.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_import_center.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_indice_fonte_disallineata.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_installation_packs.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_invoice_receipts_preparation.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_invoice_receipts_sql_lifecycle.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_legal_coverage_surface.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_legal_notification_consultations.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_legal_notification_readonly.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_legal_ocr_pipeline.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_legal_payload_revision_cache.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_letture_interrotte_recupero_notturno.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_letture_panoramica.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_local_pec_snapshot_http.py | 401 anonimo, 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_mailbox_native_sqlite_flow.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_mailbox_plan_apply.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_manutenzione_collegamenti_pec.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_manutenzione_copia_doppia.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_manutenzione_database.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_mediazione_offices_directory.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_mediazione_source_refresh.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_migra_termini_sql.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_migration_assistant.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_normativa_live_revision.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notification_presidia_native41.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notification_presidia_payloads.py | 401 anonimo, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notification_presidia_reconcile_runtime.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notification_presidia_rollout_api.py | 403/RBAC, tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notification_relata_materializer.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_notifications_operational_pages.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_obblighi_notifica_completamento41.py | 401 anonimo, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_obblighi_notifica_fonti41.py | 401 anonimo, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ocr_controller41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ocr_native41.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ocr_reconciliation.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ocr_worker.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_offline_atomic_business.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_offline_change_log.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_offline_replication.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_operational_live_vertical_repositories.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_operational_query_preparation.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_operational_read_revision.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_operational_resilience.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_operational_surfaces.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ordinary_local_smtp.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pagamenti_webhook_studi.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pannelli_fonti_effettive.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pannelli_pronti.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pannelli_pronti_copertura.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pannelli_pronti_versione_8080.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_parcella_incassi_repository.py | 401 anonimo, 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_passaggi_api.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_passaggi_regole_studio.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_payment_confirmations.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_allegati_testo_integro.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_control_tower.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_deadline_legacy_repair.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_deposit_query_migration.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_deposit_query_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_economic_auto_trigger.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_fascicolo_cliente.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_notification_presidio.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_operational_chain.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_ricevute_archivio.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_source_context_selection.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pec_source_revisions.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_polisweb.py | 401 anonimo, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_polling_depositi_studi.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_posta_automatica_studi_veri.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_practice_engine_sql_source.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_preparazioni_adoption.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_preparazioni_outcome_delivery.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_preparazioni_runtime.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_preparazioni_sql_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prepare_local_pec_snapshots.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prepare_reading_controller41.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prima_nota_runtime.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prima_nota_sql_repository.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prima_nota_transition.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_procedure_completion_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_procedure_completion_service.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_procedure_lifecycle_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_product_governance_surface.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_prova_catena_notturna.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_provenienza_ai.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_provenienza_vista.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_pubblicazioni_letture41.py | 401 anonimo, 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_push_notifications.py | 401 anonimo, 403/RBAC, tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_rag_archivio_runtime.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_rag_controller41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_rag_source_provenance.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_receipt_archive_query.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_receipt_sources_consultation.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_reconcile_reviewed_sources.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_context41.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_controller41.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_idempotenza_richiesta.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_legacy_owner41.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_osservatore.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_runtime.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_registro_letture_wal.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_release_readiness.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_repository_sql_parity.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_revisione_2419_sicurezza.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_revisione_2420_link_pubblici.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_revisioni_senza_verticali.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ricerca_legale_tempi.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_ricevute_consegna_transazioni_brevi.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_rilettura_notturna_catena.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_riletture_graduali.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_riprova_errori_recupero_mirato.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_scheduler_promemoria_wa.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_scheduler_worker.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_automatica.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_consegne41.py | tenant, feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_crediti_senza_capo_spese.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_economic_context41.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_economic_repository.py | tenant, feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_economic_runtime.py | 401 anonimo, 403/RBAC, tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_economic_workflow.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sentenza_proposte_consegne41.py | 401 anonimo, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_server_maintenance_surface.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_sito_card_cataloghi.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_source_reader_receipt_details.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_strumenti_legali.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_studio_readonly_context41.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_studio_readonly_request.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_studio_site.py | tenant, feature flag, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_studio_site_assets.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_studio_site_public_blocks.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_support_remote.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_template_catalog_preparation.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_template_compiler_readonly.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_termine_lungo_contesto_studio.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_termini_runtime.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_termini_sql_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_topbar_operational_api.py | 401 anonimo, 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_utf8_integrity.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_verifica_catena_letture.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_verifica_visiva_studio.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_voice_demo_identity.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_voice_demo_release.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_voice_demo_routes.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_web_bootstrap.py | 401 anonimo, 403/RBAC, tenant, feature flag, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Backend domain | Tenant isolation | tests/test_workspace_intelligente.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | API contract | lex/tests/unit/test_sentenze_clienti_fix.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Clienti/anagrafiche | Backend | tests/test_clienti_concurrent_sql.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Backend | tests/test_clienti_workflow.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Frontend/UI | tests/test_clienti.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Clienti/anagrafiche | Frontend/UI | tests/test_clienti_cartella_agenda_links.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Clienti/anagrafiche | Frontend/UI | tests/test_clienti_route_filters.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Clienti/anagrafiche | Frontend/UI | tests/test_clienti_salvataggio_destinazione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Clienti/anagrafiche | Frontend/UI | tests/test_lex_riservatezza_clienti.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Clienti/anagrafiche | RBAC | tests/test_clienti_cartella_stato_archivio.py | 401 anonimo, 403/RBAC, tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | RBAC | tests/test_clienti_permessi_e_identificativi.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | RBAC | tests/test_soggetti_concurrent_sql.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Security | tests/test_clienti_export_selezione.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Security | tests/test_lex_sentenze_clienti_fix.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Tenant isolation | tests/test_clienti_cartella_snapshot_performance.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Clienti/anagrafiche | Tenant isolation | tests/test_import_center_clienti_sink.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | API contract | tests/test_notifiche_calendari_audit_20261029.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Comunicazioni | Backend | tests/test_notifiche_pec_storiche_registro.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Frontend/UI | tests/test_email_bulk_read.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Comunicazioni | Frontend/UI | tests/test_impronta_notifiche_legali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Comunicazioni | Frontend/UI | tests/test_messaggi_errore_leggibile.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Comunicazioni | Frontend/UI | tests/test_notifiche_obblighi.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Comunicazioni | Frontend/UI | tests/test_notifiche_ricevute.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Comunicazioni | RBAC | tests/test_lex_storico_messaggi.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | RBAC | tests/test_notifiche_atto_causa.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | RBAC | tests/test_notifiche_legali.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Security | tests/test_messaggi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_attachment_dedup.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_bulk_read_api.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_card_filters.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_client.py | 403/RBAC, tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_mailbox_core_schema.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_mailbox_query_index.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_mailbox_sql_repository.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_selection_api.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_email_sql_client.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_lex_email_knowledge_matrix.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_lex_lettura_email.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_notifiche_l53_collegamento.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_notifiche_pec_storiche_fatti.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_notifiche_pec_storiche_incrementali.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_notifiche_pec_storiche_sql.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Comunicazioni | Tenant isolation | tests/test_pannelli_pronti_contatori_notifiche.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | API contract | lex/tests/unit/test_template_atti_source.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Documenti | Backend | tests/test_editor_ai_italian_validator.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Backend | tests/test_editor_export_conversione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Backend | tests/test_editor_export_rtf.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Backend | tests/test_editor_pdf_cid.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Backend | tests/test_editor_word_tabs.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Backend | tests/test_template_atti_sources.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Frontend/UI | tests/test_editor_ai_edit_proposals.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_editor_ai_renderer.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_editor_ai_template_resolver.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_editor_grammar.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_editor_html_docx.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_editor_language.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_fascicolo_agenda_e_normativa_editor.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_pdf_editor_release.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_pdf_overlay_editor.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_cartabia_strict.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_export_layout.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_generation_gate.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_inventory.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_prefill_strict.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_timbro.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | Frontend/UI | tests/test_template_atti_unified_catalog.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Documenti | RBAC | tests/test_editor_linked_fields.py | 401 anonimo, 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_editor_native_pdf.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_editor_personal_template_routes.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_template_atti_cartabia_prefill_timbro.py | contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_template_atti_legal_sources_registry.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_template_atti_master_catalog.py | contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | RBAC | tests/test_template_atti_repository.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_editor_ai_api.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_editor_ai_draft_generation.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_editor_ai_repository.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_lex_editor_ai_tools.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_template_atti_api_strict.py | 401 anonimo, 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_template_atti_editor.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Documenti | Tenant isolation | tests/test_template_atti_workspace.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | API contract | tests/test_fascicoli_pagination.py | tenant, contratto, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Fascicoli | Backend | tests/test_fascicoli_clienti_links_audit.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Backend | tests/test_fascicoli_partial_write_guard.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Frontend/UI | tests/test_fascicoli_card_perimeter.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Fascicoli | Frontend/UI | tests/test_fascicoli_clienti_index.py | 403/RBAC, tenant, contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Fascicoli | Frontend/UI | tests/test_fascicoli_list_query.py | 403/RBAC, tenant, contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Fascicoli | Frontend/UI | tests/test_fascicoli_signature_options.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Fascicoli | Frontend/UI | tests/test_fascicoli_stato_e_filtri_economici.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Fascicoli | RBAC | tests/test_export_csv_fascicoli_economico.py | 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_fascicoli_dati_json_snello.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_fascicoli_elenco_senza_allegati.py | feature flag, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_fascicoli_lettura_mirata.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_fascicoli_rinomina_sql_mirata.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_fascicoli_verifica_visiva_fas.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | RBAC | tests/test_permessi_fascicoli_scrittura.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Tenant isolation | tests/test_fascicoli.py | tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Tenant isolation | tests/test_fascicoli_list_migration.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Tenant isolation | tests/test_fascicoli_list_preparation.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Fascicoli | Tenant isolation | tests/test_fascicoli_list_writer.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | API contract | tests/test_client_document_reader_sources.py | tenant, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| File/document security | API contract | tests/test_document_intelligence_extraction.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| File/document security | Backend | tests/test_caratteri_documento_fedele.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_date_documento_identita_non_termini.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_catalog_read_scope.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_catalog_structural_identity.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_intelligence_pdf_quality.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_pdf_word_hyperlinks.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_word_geometry.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_document_word_review.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_fascicoli_document_resilience.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_fascicolo_document_autonomy_audit.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_firma_documento_cache.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_grafica_documento_fedele.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_integrita_documenti.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_scadenza_documento_identita.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Backend | tests/test_soglie_nei_documenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | E2E | tests/test_lex_harness_strumenti_documentali.py | happy/edge path dominio | richiede ambiente/credenziali quando esce dal test client | censito |
| File/document security | Frontend/UI | tests/test_cf_document_comparison.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_client_document_reader.py | 403/RBAC, tenant, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_client_document_reader_conflicts.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_document_management.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_document_ocr_documento.py | 403/RBAC, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_eidas_document_formats.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_eidas_document_validation.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_fascicolo_document_presidio.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_geometria_documento_fedele.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_identita_documento_normativo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_lex_document_context.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_lex_documenti_cache.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_openga_documento.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_portal_document_identity.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_sorgente_documento_fedele.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_tabelle_documento_fedele.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_verifica_visiva_documenti_redazione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | Frontend/UI | tests/test_vista_documenti_preferenze.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| File/document security | RBAC | tests/test_document_catalog_fields.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_document_intelligence_api.py | 403/RBAC, tenant, feature flag, contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_document_intelligence_catalog_api.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_document_ocr.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_document_ocr_formato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_document_reader_cms.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_documento_deposito_notifica_caricamento.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_documento_fedele.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_editor_new_document_routes.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_fascicolo_document_catalog.py | tenant, contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_fascicolo_registry_document.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | RBAC | tests/test_lex_segretaria_documenti_note.py | 401 anonimo, 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Security | tests/test_document_intelligence_frontend.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Security | tests/test_document_ocr_native_fidelity.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Security | tests/test_document_tools.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Security | tests/test_document_web_reader.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_backfill_fascicolo_document_texts.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_ctu_document_delivery.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_controller41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_index_concurrency.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_prepared_schema.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_readonly41.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_sql_without_json.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_ai_worker41.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_catalog_conferma.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_catalog_identita_personale.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_catalog_titoli.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_hash_batch.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_auto_indexing.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_catalog_governance.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_repository.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_repository_sql.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_service.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_intelligence_versioning.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_source_registry_scope.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_tools_preview_download.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_document_word_fonts.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_fascicolo_document_catalog_pipeline.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_guasti_documento_isolati.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_legal_document_controller41.py | 403/RBAC, tenant, contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_legal_document_ingestion.py | tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_lex_document_source_outcomes.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_lex_document_tools_auto_index.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_lex_fascicolo_documents_tools.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_openga_document_jobs.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_pec_fascicolo_documenti.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_riparazione_documenti.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_run_fascicolo_document_presidio.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| File/document security | Tenant isolation | tests/test_signed_document_name_audit.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | API contract | lex/tests/unit/test_guida_pratica_source.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_data_consistency_react_api.py | 401 anonimo, 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_guida_pratica_set33_import.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_hetzner_buildx_history_contract.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_impostazioni_ai_locale_react.py | feature flag, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_impostazioni_pec_local_signer_react.py | 403/RBAC, feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_migrazione_react_2418.py | 403/RBAC, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_pagamento_portale_stati_react.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_product_readiness_react_api.py | 401 anonimo, 403/RBAC | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_condivisioni.py | 403/RBAC | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_crm_bridge.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_preventivo_wizard_console.py | 401 anonimo, feature flag, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_privacy_registry_sources.py | 403/RBAC, tenant, feature flag, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_shell.py | 401 anonimo, 403/RBAC, tenant, feature flag, contratto, file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_tariffario_console.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_react_timesheet.py | 403/RBAC | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_reading_required_gates41.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | API contract | tests/test_template_editor_acquisition_contract.py | file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Frontend React | Frontend static gate | frontend/package.json | contratti React, App V2 frontend, UI coverage fase 9, typecheck e build | nessun Vitest/Jest/RTL coverage; nessun VRT attivo | censito |
| Frontend React | Frontend/UI | lex/tests/unit/test_autonomy_query_builder.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_alias_pagine_react.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_assistente_language_guidance.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_circuit_breaker.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_curate_codex_guida_pratica_completion.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_fase_endpoint.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_fase_runtime.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_giurisprudenza_runtime.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_api.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_rettifiche_20261108.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_set34_41_import.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_set42_49_import.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_shared_service.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_term_revisions.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_user_kb_import.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guida_pratica_vigenza.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_guide_pratiche_20261109.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_hetzner_cleanup_build_cache.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_import_guida_pratica_termini_processuali.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lettore_sentenze_react.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_battute.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_come_persona.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_impegni_anagrafica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_questioni_generali.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_scelte.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_seguiti_compenso.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_termini_di_legge.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_colloquio_vita_quotidiana.py | 401 anonimo, 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_guida_software.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_tokenjuice.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_lex_widget_react.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_migrazione_react_2413.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_migrazione_react_applicazioni.py | 401 anonimo, 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_migrazione_react_checklist_portali.py | 403/RBAC, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_migrazione_react_piattaforma.py | 401 anonimo, 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_migrazione_react_piattaforma_azioni.py | 401 anonimo, 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_notifiche_legali_preview_ui.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_pst_acquisizione_versionata.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_quickorganizer_import_api.py | 401 anonimo, 403/RBAC, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_asset_retention.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_dashboard_cache.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_dashboard_swr.py | tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_document_editor.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_event_updaters.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_fascicoli_sentenze_economiche.py | tenant, feature flag, contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_lex_learning_bridge.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_payload_cache.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_react_wizard_pro.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_redazione_guidata.py | 401 anonimo, 403/RBAC, tenant, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_regia_ui_react.py | 403/RBAC, feature flag, contratto, file, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_sentenzeweb_acquisizione.py | file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | Frontend/UI | tests/test_spese_liquidate_esito.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Frontend React | RBAC | tests/test_agenda_eventi_equivalenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_build_space_guard.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_catalogo_portale_acquisiti.py | contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_deposito_guidato.py | feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_lex_colloquio_naturale.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_lex_colloquio_orario_note.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_lex_colloquio_revisione_20261225.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_lex_colloquio_udienza_cliente.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_lex_colloquio_voce_e_ponte.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_migrazione_react_2412.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_migrazione_react_portale_pagamenti.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_procedure_guidate_norme_vigenti.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_quickorganizer_import.py | tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_react_email_datetime.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_react_fatturazione_bridge.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | RBAC | tests/test_react_statistiche_context.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Security | tests/test_build_dist.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Security | tests/test_document_intelligence_hidden_ui.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Security | tests/test_guida_pratica_service.py | 401 anonimo, feature flag, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Security | tests/test_impostazioni_firma_local_signer_versione_react.py | feature flag, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Security | tests/test_migrazione_react_supporto.py | 401 anonimo, 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_document_ai_reacquire.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_accesso.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_aggiornamenti.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_server_manutenzione.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_sito_studio.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_studi.py | 401 anonimo, 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_migrazione_react_support_cliente.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_notiziario_react.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_notiziario_react_versione_8080.py | tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_pec_auto_acquire.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_portali_payload_import_ui.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_quickorganizer_progress.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_react_document_archive.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_react_legal_intelligence_search.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_react_scadenziario_additions.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_sito_pubblico_react.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_studio_site_builder_api.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_studio_site_builder_blocks.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_ui_api_security_matrix.py | 401 anonimo, 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Frontend React | Tenant isolation | tests/test_ui_coverage_phase9.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Backend | tests/test_backup_dir_resolution.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Backend | tests/test_config_studio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Backend | tests/test_config_studio_smtp.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Frontend/UI | tests/test_backup.py | 403/RBAC, tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | Frontend/UI | tests/test_ci_coverage_config.py | 403/RBAC, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | Frontend/UI | tests/test_hetzner_backup_sotto_scrittura.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | Frontend/UI | tests/test_hetzner_deploy_cartella_backup.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | Frontend/UI | tests/test_hetzner_performance_config.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | Frontend/UI | tests/test_hetzner_prebackup_images.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Impostazioni | RBAC | tests/test_backup_rotte_storiche_permessi.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Security | tests/test_postgres_backup.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_config_per_studio.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_hetzner_backup_publication.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_hetzner_backup_retention.py | tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_hetzner_structured_backup.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_hetzner_structured_backup_diagnosis.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_impostazioni_firma.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_impostazioni_sdi_config.py | 403/RBAC, tenant, feature flag, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_registro_letture_raw_config41.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Impostazioni | Tenant isolation | tests/test_scheduler_backup_registro.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | API contract | lex/tests/test_archivi_pubblici_lex.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_citation_guard_strict.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_evaluation_metrics.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_gateway_router.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_gateway_status.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_hallucination_guard.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_http_bounded_bridge.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_http_bounded_bridge_governed_only.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_legal_reference_guard_strict.py | tenant, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_official_web.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_ollama_provider_strict_no_evidence.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_orchestrator_http_raw_chat_blocked.py | feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_professional_answer_needs_review.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_provider_health_and_citations.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_rami_vuoti_memoria_e_modello.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_router_citazioni.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/test_service.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_autonomy_local_archive_provider.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_autonomy_local_corpus_provider.py | contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_bundle_scenarios.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_deterministic_provider.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_embeddinggemma2_local.py | tenant, contratto, file | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_giurisprudenza_evidence_consulta.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_guard_orchestrator.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_memory_service.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_ollama_provider.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_professional_answer.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_rag_prompt_modello.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_registry.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_retrieval_orchestrator.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_router.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_source_policy_invariants.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | lex/tests/unit/test_template_act_workflow.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/lex_routing/test_esito_onesto.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_hetzner_verify_search_runtime.py | 401 anonimo, 403/RBAC | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_ai_quality_framework.py | tenant, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_autonomous_cli.py | feature flag, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_autonomous_discovery_web.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_autonomous_learning.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_autonomous_nightly.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_bozza_atto_runtime_rami.py | 401 anonimo, 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_citazioni_cliccabili.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_docling_parser.py | feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_fascicolo_first_retrieval.py | tenant, feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_generazione_contesto_think.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_giurisprudenza_workflow.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_italian_response_guard.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_legal_source_engine.py | feature flag | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_lettura_fascicolo.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_memory_answers.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_model_install.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_model_routing_governance.py | contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_modello_voce.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_module.py | 401 anonimo, 403/RBAC, tenant, contratto, file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_professional_upgrade.py | tenant, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_prova_server_20261003.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_lex_studio_database_source.py | 403/RBAC, tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | API contract | tests/test_public_research_synthesis.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Lex/Ricerca | Backend | lex/tests/test_conoscenza_runtime_paths.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/test_gateway_privacy_guard.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/test_grounding.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/test_strumenti_varianti.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_autonomy_detail_links.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_autonomy_gap_detector.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_concept_graph.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_evaluation_learning_metrics.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_knowledge_base.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_learning_citation_extractor.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | lex/tests/unit/test_sources_polite_fetcher.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/lex_routing/test_routing.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_assistente_studio_context_giurisprudenza.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_citazioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_corpus.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_corte_costituzionale_opendata.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_fts_bm25.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_inventory.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_giurisprudenza_translation.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_autonomy_detail_links.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_calcoli_certi.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_case_law_exact_search.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_fascicolo_piu_recente.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_argomenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_avvio_a_freddo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_calcolo_senza_dati.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_chiarimenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_classificatore.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_collaudo_chat.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_decisione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_fasi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_giurisprudenza.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_instradamento.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_lato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_materia_banca_impresa_privacy.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_materia_lavoro_previdenza.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_meno_domande.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_numeri_articolo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_ogni_argomento.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_opposizione_fase.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_partizioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_precisazioni.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_preparazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_c.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_e.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_f.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_g.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_s.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_riconoscimento_w.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_scrittura_gdpr.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_separazione_consensuale.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_strumenti_vicini.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_testo_libero.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_harness_testo_unico_tributario.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_quality_gates.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_ricerca_ufficiale.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_ricerca_ufficiale_archivio.py | 401 anonimo, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_ricerca_ufficiale_prassi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_ricerca_ufficiale_rami.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_source_corpus_generator.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_termini_motore_unico.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_tools_copertura.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_lex_voce_tempo_lineare.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_public_search_recovery.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Backend | tests/test_search_bootstrap_assets.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/test_dependencies.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/test_orchestrator.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/test_runtime_dependencies.py | 401 anonimo | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/test_strumenti_mappa.py | tenant, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/test_strumenti_predefinita.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_autonomy_improvement_proposer.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_autonomy_memory_inspection.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_autonomy_research_planner.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_autonomy_safety.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_embedding_paralleli.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_learning_language_analyzer.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_learning_models.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_retrieval_learning_memory.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_ricerca_giuridica_fts.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_ricerca_giuridica_vettori.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_source_policy.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_source_registry.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | lex/tests/unit/test_sources_trust.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_calcolatori_lexday.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_carica_fonti_lex_transaction.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_collaudo_20261219_lex.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_cursore_sentenze_lex.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_giurisprudenza_alimentazione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_giurisprudenza_repository.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_giurisprudenza_richiami.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_giurisprudenza_scheda.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_giurisprudenza_semantica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_legal_practice_research_matrix.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_banco_prova.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_bozza_atto.py | 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_bozza_narrativa_rami.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_calcoli_certi_rami.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_comandi_chat_rami.py | 401 anonimo, 403/RBAC, contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_dataset_training_status.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_drafting_intent.py | 403/RBAC, tenant, feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_eval_scorecard_surface.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_fonti_banco.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_fonti_locali.py | contratto, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_giurisprudenza_tema.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_causa.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_collaudo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_collaudo_sicura.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_competenza_lavoro_feriale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_frasi_lette.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_ingresso.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_instradamento_libero.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_lato_ruoli.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_materia_civile_cautelare.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_materia_civile_sostanziale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_materia_integrazioni.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_materia_penale.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_materia_varie.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_normalizzazione.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_numeri_articoli.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_opposizione_durata.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_regex_importi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_risposta_pronta.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_rubriche.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_harness_voci_vicine.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_operational_query_dates.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_operational_query_selection.py | 403/RBAC | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_private_dedicated_mounts.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_ricerca_ufficiale_norme.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_segretaria_capacita.py | 403/RBAC, tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_segretaria_del_lei.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_sources_and_studio_data.py | tenant | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_suffissi_articoli.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_termine_generico.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_testi_ufficiali.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_voce_code_e_scheda_video.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_voce_giuridica_ascolto.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_voce_giuridica_parti_romani_latino.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_voce_giuridica_pronuncia.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_voce_testi_ostili.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_lex_workflow_agents_planner.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_mediazione_channel_research.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_procedure_source_research.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_revisione_2410_lex.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_schede_lex.py | 403/RBAC, tenant, file | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | Frontend/UI | tests/test_search_index.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Lex/Ricerca | RBAC | lex/tests/test_strumenti_calcolatori_30_11.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | lex/tests/test_strumenti_estrazione.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | lex/tests/test_strumenti_usi.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | lex/tests/unit/test_social_intent_routing.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_giurisprudenza.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_giurisprudenza_classifica_estremi.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_giurisprudenza_corpus_sola_lettura.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_bozza_fascicolo.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_daily_plan_tool.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_fascicolo_accesso.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_accesso_atti.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_avvertenze.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_conferma.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_confini.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_deviazioni.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_domande_comuni.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_domande_di_base.py | feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_domande_frequenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_domande_generali.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_domande_pratiche.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_errori_pericolosi.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_fonti_fallback.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_glossario_latino.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_importi_date.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_in_chiamata.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_materia_complementi.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_materia_esecuzione_monitorio.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_materia_pubblico_impiego.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_nome_scritto.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_norme_complete.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_preambolo.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_precedenze_strumenti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_regole_nuove.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_regole_revisione.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_schemi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_scrittura.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_significato.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_harness_testi_unici_fiscali.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_lettura_norme.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_limite_tempo.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_segretaria_saluto.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_tool_registry_governance.py | 403/RBAC, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_voce_comandi_detti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_voce_giuridica_latino_sentito.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_voce_lei.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_voce_nomi_e_luoghi.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_lex_voce_sigle_sentite.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_openga_search_service.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_redazione_client_search_sql.py | 403/RBAC, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_redazione_lex.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_reginde_cache_search.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | RBAC | tests/test_ricerca_unica_lex.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Security | lex/tests/test_routes.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Security | tests/test_lex_source_export.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Security | tests/test_lex_voce_naturale_stile.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Security | tests/test_private_lex_bridge.py | 401 anonimo, 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | lex/tests/test_tool_archivi_operativi.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | lex/tests/unit/test_studio_context.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_backfill_sentenza_lex_economics.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_catalogo_lex.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_catalogo_lex_pertinenza.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_giurisprudenza_testo_archiviato.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search_api.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search_consolidamento.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search_indexer.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search_stats.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_global_search_unavailable.py | 403/RBAC, tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_archivia_pec.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_assistente_context_real_requests.py | 403/RBAC, tenant, feature flag, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_atti_redazione_knowledge_matrix.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_collaudo_segretaria_20261220.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_dataset_nightly.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_dataset_review_queue.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_deposit_query_tool.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_economic_context_tools.py | tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_economic_knowledge_matrix.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_indice_busta_cifrata.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_legal_studio_full.py | tenant, feature flag, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_legal_studio_tools_normativa.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_memory_tree.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_nightly_agents.py | tenant, contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_notification_query_tool.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_operational_knowledge.py | 403/RBAC, tenant, feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_operational_query_cursor.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_originali_notificati.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_pc_privato.py | 401 anonimo, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_privacy_admin_knowledge_matrix.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_private_case_evidence.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_procedure_completion_tools.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_sito_studio_knowledge_matrix.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_software_domain_dataset_matrix.py | 403/RBAC, tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_studio_dataset_pipeline.py | tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_api.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_collaudo_2111.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_executor.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_metrics.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_models.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_lex_workflow_agents_policies.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Lex/Ricerca | Tenant isolation | tests/test_local_deep_research_integration.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_fattura_pa.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_fatturazione_numerazione_proforma.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_fatturazione_regime.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_tariffario_fascia_alta.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_tariffario_tabelle_ufficiali.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Backend | tests/test_tassonomia_preventivi.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Frontend/UI | tests/test_fatturazione.py | 403/RBAC, contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | Frontend/UI | tests/test_preventivi_conferimento_route.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | Frontend/UI | tests/test_preventivi_repository.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | Frontend/UI | tests/test_preventivi_wizard_tariffario_audit.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | Frontend/UI | tests/test_tariffario.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | Frontend/UI | tests/test_tariffario_catalogo_coverage.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Mandato/economico | RBAC | tests/test_preventivi_sql_concurrency.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | RBAC | tests/test_preventivi_wizard.py | feature flag, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | RBAC | tests/test_tariffario_routes.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Mandato/economico | Tenant isolation | tests/test_fatturazione_sdi_receipts.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Portale Cliente | Frontend/UI | tests/test_client_portal_moduli.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Portale Cliente | Frontend/UI | tests/test_client_portal_privacy.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Portale Cliente | Security | tests/test_client_portal_signing_api.py | 401 anonimo, 403/RBAC, tenant, feature flag, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Portale Cliente | Tenant isolation | tests/test_client_portal_access.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Portale Cliente | Tenant isolation | tests/test_client_portal_api.py | 401 anonimo, 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Portale Cliente | Tenant isolation | tests/test_client_portal_repository.py | tenant, feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Backend | tests/test_scadenze_da_udienza.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Frontend/UI | tests/test_guardiano_scadenze.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_prossima_scadenza_unica.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenze_aperte_v28_conteggi.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenze_pdf_sfondo.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenze_proposte_pec.py | tenant, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenze_superate_sentenza.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenziario_171ter_ritroso.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenziario_dettaglio_mobile.py | feature flag | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | Frontend/UI | tests/test_scadenziario_reconciliation_display.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Scadenze | RBAC | tests/test_polisweb_scadenze_registri.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | RBAC | tests/test_scadenza_proposta_accesso.py | 403/RBAC | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | RBAC | tests/test_scadenziario_sql_concurrency.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_hetzner_scadenziario_cutover.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_lex_completa_scadenza.py | 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_lex_scadenze_intervallo.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_scadenze_rettifiche_cas.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_scadenziario.py | 401 anonimo, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_scadenziario_draft_source_loading.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Scadenze | Tenant isolation | tests/test_scadenziario_sql_adoption.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | API contract | tests/test_backend_security_phase5.py | 401 anonimo, tenant, file, audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Security | API contract | tests/test_cache_security.py | audit | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Security | Security | tests/test_pdf_image_parser_security.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Security | tests/test_security_headers.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Security | tests/test_uffici_giudiziari_security.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Security | tests/test_upload_security.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Security | tests/test_web_security.py | 401 anonimo, 403/RBAC, tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Tenant isolation | tests/test_daily_plan_security.py | 403/RBAC, tenant, feature flag | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Tenant isolation | tests/test_document_intelligence_security.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Tenant isolation | tests/test_lex_workflow_agents_security.py | 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Tenant isolation | tests/test_procedure_completion_security.py | 403/RBAC, tenant, feature flag, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Security | Tenant isolation | tests/test_security_redaction.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Smoke | Smoke CLI | scripts/smoke_app_v2_all.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Smoke | Smoke CLI | scripts/smoke_app_v2_pages.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Smoke | Smoke CLI | scripts/smoke_app_v2_routing.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Smoke | Smoke CLI | scripts/smoke_app_v2_workflows.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Smoke | Smoke CLI | scripts/smoke_backend_security.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Smoke | Smoke CLI | scripts/smoke_lib.py | readiness, route, workflow o sicurezza runtime | autenticazione completa solo con env smoke dedicate | censito |
| Telematico | API contract | tests/test_local_signer_deposito_regression.py | happy/edge path dominio | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Telematico | Backend | tests/test_conoscenza_deposito_aggiunte.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Backend | tests/test_deposito_adempimento.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Backend | tests/test_deposito_contributo_pertinente.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Backend | tests/test_import_pst_xsd_codici_oggetto.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Backend | tests/test_pst_services.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Backend | tests/test_ricevute_deposito_pct.py | tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | E2E | tests/test_deposito_partecipanti_duplicati.py | contratto, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Telematico | E2E | tests/test_deposito_sicid_campi.py | contratto, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Telematico | E2E | tests/test_deposito_telematico_catalogo.py | tenant, feature flag, contratto, audit | richiede ambiente/credenziali quando esce dal test client | censito |
| Telematico | Frontend/UI | tests/test_codici_oggetto_pst_catalog.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_conformita_pst.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_deposito_compatibilita.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_deposito_profile_backfill.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_deposito_route_helpers.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_deposito_server_dry_run_audit.py | audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_pagopa_pst_receipts.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_pst_xsd_catalog_importer.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_regia_deposito_receipts.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_simulazione_deposito.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_telematico_repository.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_telematico_resilience.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_telematico_source_recovery.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | Frontend/UI | tests/test_telematico_truth_registry.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Telematico | RBAC | tests/test_deposito.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_deposito_anagrafica_ministeriale.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_deposito_destination_tables.py | audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_deposito_workflow.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_pdp_penale_web.py | file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_pdp_penale_workflow.py | tenant, contratto, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_penale_pdp.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_penale_pdp_api.py | 401 anonimo, 403/RBAC, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_profilo_deposito.py | 401 anonimo | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_pst_ministerial_tables.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_sigp_integration.py | contratto | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_sigp_sync.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | RBAC | tests/test_telematico_workflow.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Security | tests/test_canali_telematici_deposito.py | 401 anonimo, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Security | tests/test_pst_catalog.py | file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Security | tests/test_telematico_case_catalog.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Tenant isolation | tests/test_pst_original_presidio_runtime.py | 401 anonimo, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Tenant isolation | tests/test_ricevute_deposito_archivio.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Tenant isolation | tests/test_telematico_dashboard.py | 403/RBAC, tenant, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Telematico | Tenant isolation | tests/test_telematico_export_cache.py | tenant, file | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | API contract | tests/test_lex_model_runtime_tenant_cache.py | tenant | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Tenant isolation | API contract | tests/test_storage_postgres_contracts.py | 403/RBAC, contratto | provider verification copre campione; estendere schema response P0/P1 puntuali | censito |
| Tenant isolation | Backend | tests/test_storage_connessioni_thread_finiti.py | happy/edge path dominio | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | E2E | tests/e2e/test_tenant_migration_full.py | tenant | richiede ambiente/credenziali quando esce dal test client | censito |
| Tenant isolation | Frontend/UI | tests/test_email_storage_errors.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Tenant isolation | Frontend/UI | tests/test_storage_governance.py | contratto, audit | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Tenant isolation | Frontend/UI | tests/test_storage_invalidazione_connessioni.py | contratto | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Tenant isolation | Frontend/UI | tests/test_storage_sqlite_recovery.py | happy/edge path dominio | nessun runner component/VRT dedicato; copertura via gate statici e browser smoke | censito |
| Tenant isolation | RBAC | tests/test_operational_readonly_storage.py | 403/RBAC, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_audit_lex_tenant_sources.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_email_storage_runtime.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_ocr_archivio_tenant_context.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_pec_pipeline_tenant_isolation.py | 403/RBAC, tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_storage_compaction_script.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_storage_postgres_migration.py | tenant, contratto, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_storage_strategy.py | 403/RBAC, tenant, contratto, file, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_tenant_admin_legacy.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_tenant_calendar_sql_creation.py | tenant, audit | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_tenant_isolation_runtime.py | 401 anonimo, 403/RBAC, tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_tenant_migration_full.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
| Tenant isolation | Tenant isolation | tests/test_tenant_path_batch.py | tenant | estendere solo se emerge una route/area non coperta dalla matrice | censito |
