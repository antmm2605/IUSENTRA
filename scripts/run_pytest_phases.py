#!/usr/bin/env python3
"""Run the IUSENTRA pytest suite in explicit, reviewable phases.

The historical ``python -m pytest -q`` command is still valid, but it can be
too opaque for local release work: a single long-running process hides which
domain is slow or broken. This runner keeps the same tests reachable while
splitting them into named phases that can be launched independently or in
sequence.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, TypeVar


REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_ROOTS = [REPO_ROOT / "tests", REPO_ROOT / "lex" / "tests"]
T = TypeVar("T")
LEX_CROSS_SUITE: tuple[Path, ...] = tuple(
    sorted((REPO_ROOT / "tests").glob("test_lex_*.py"))
)
#  Numero di fasi del gate "Pytest core": deve coincidere con
#  --core-total-shards nella matrice di .github/workflows/ci.yml.
CORE_CI_TOTAL_SHARDS = 10
CORE_CI_SUBSHARDS: dict[int, int] = {
    2: 16,
    3: 3,
    4: 4,
    5: 12,
    6: 16,
    7: 16,
    8: 16,
    9: 6,
    # 20/12/2026: la fase 10 da sola durava 313 s, oltre i 5 minuti per fase.
    10: 2,
}
CORE_CI_ITEM_SPLIT_PHASES = set(CORE_CI_SUBSHARDS)

#  File ancorati a una fase precisa. Senza ancoraggio la fase dipende dalla
#  posizione alfabetica del file dentro CORE_TARGETS, quindi ogni file aggiunto
#  alla lista sposta silenziosamente i vicini in un'altra fase.
#  La chiave e' il percorso, il valore il numero di fase come lo scrivono
#  CORE_CI_SUBSHARDS e le "phase:" di ci.yml (numerazione da 1).
CORE_CI_PINNED_PHASES: dict[str, int] = {
    "tests/test_hetzner_cleanup_build_cache.py": 10,
    "tests/test_hetzner_post_deploy_cleanup.py": 10,
    "tests/test_deposit_query_worker_runtime.py": 9,
    "tests/test_lex_deposit_query_tool.py": 9,
    "tests/test_pec_audit_query_connection.py": 9,
    "tests/test_pec_deposit_query_migration.py": 9,
    "tests/test_pec_deposit_query_projection.py": 9,
    "tests/test_pec_deposit_query_repository.py": 9,
    "tests/test_receipt_archive_query.py": 9,
    "tests/test_receipt_sources_consultation.py": 9,
    "tests/test_fascicoli_list_query.py": 7,
    "tests/test_fascicoli_list_migration.py": 7,
    "tests/test_fascicoli_list_writer.py": 7,
    "tests/test_fascicoli_list_preparation.py": 7,
    "tests/test_operational_query_preparation.py": 7,
    "tests/test_calendar_query_preparation.py": 7,
    "tests/test_calendar_query_events.py": 7,
    "tests/test_calendar_query_projection.py": 7,
    "tests/test_calendar_query_repository.py": 7,
    "tests/test_calendar_sql_records.py": 7,
    "tests/test_operational_readonly_storage.py": 7,
    "tests/test_studio_readonly_request.py": 7,
    "tests/test_email_mailbox_query_index.py": 7,
    "tests/test_legal_notification_consultations.py": 9,
    "tests/test_legal_notification_readonly.py": 9,
    "tests/test_lex_notification_query_tool.py": 9,
    "tests/test_lex_operational_query_cursor.py": 9,
    "tests/test_lex_operational_query_dates.py": 9,
    "tests/test_lex_operational_query_selection.py": 9,
    "tests/test_operational_live_vertical_repositories.py": 7,
    "tests/test_agenda_fascicolo_defaults.py": 7,
    "tests/test_preparazioni_sql_repository.py": 7,
    "tests/test_preparazioni_outcome_delivery.py": 7,
    "tests/test_preparazioni_commands.py": 7,
    "tests/test_preparazioni_adoption.py": 7,
    "tests/test_preparazioni_runtime.py": 7,
    "tests/test_agenda_sql_concurrency.py": 7,
    "tests/test_agenda_concurrent_api.py": 7,
    "tests/test_prima_nota.py": 8,
    "tests/test_prima_nota_sql_repository.py": 8,
    "tests/test_parcella_incassi_repository.py": 8,
    "tests/test_invoice_receipts_routes.py": 8,
    "tests/test_invoice_receipts_preparation.py": 8,
    "tests/test_invoice_receipts_sql_lifecycle.py": 8,
    "tests/test_payment_links_sql.py": 8,
    "tests/test_payment_evidence.py": 8,
    "tests/test_payment_confirmations.py": 8,
    "tests/test_client_document_reader.py": 8,
    "tests/test_identity_front_rear_link.py": 8,
    "tests/test_document_ai_reacquire.py": 8,
    "tests/test_pdf_inspector_engine.py": 8,
    "tests/test_client_existing_identity.py": 8,
    "tests/test_identity_client_backfill.py": 8,
    "tests/test_operational_live_partial_schema.py": 7,
    "tests/test_scheduler_connection_release.py": 7,
    "tests/test_pec_case_identity.py": 8,
    "tests/test_embeddinggemma2_migration_job.py": 8,
    "tests/test_rag_source_provenance.py": 8,
    "tests/test_observability_runtime.py": 7,
    "tests/test_ocr_worker.py": 8,
    #  Da solo supera i 4 minuti e la fase intera ha un limite di 5: deve
    #  restare in una fase suddivisa per item, altrimenti va in timeout.
    "tests/test_react_shell.py": 5,
}

#  File che non reggono una fase non suddivisa: se perdesse la suddivisione,
#  la CI andrebbe in timeout senza che il motivo sia leggibile dal log.
CORE_CI_REQUIRE_ITEM_SPLIT: frozenset[str] = frozenset(
    {"tests/test_react_shell.py"}
)
COMPLEMENTARE = "complementare"

CI_TEST_SUITES: dict[str, tuple[Path, ...]] = {
    # Letture e consegne: CI PostgreSQL nativo, quattro shard, 5 minuti per comando.
    "reading-native": (
        REPO_ROOT / "tests/test_archivio_letture_controller41.py",
        REPO_ROOT / "tests/test_consegne_controller41.py",
        REPO_ROOT / "tests/test_decorrenze_notifica41.py",
        REPO_ROOT / "tests/test_decorrenze_notifica_runtime41.py",
        REPO_ROOT / "tests/test_decorrenze_qualificazione_http41.py",
        REPO_ROOT / "tests/test_document_ai_controller41.py",
        REPO_ROOT / "tests/test_document_ai_readonly41.py",
        REPO_ROOT / "tests/test_document_ai_worker41.py",
        REPO_ROOT / "tests/test_forensic_applicability41.py",
        REPO_ROOT / "tests/test_global_search_unavailable.py",
        REPO_ROOT / "tests/test_hetzner_verify_reading_registries.py",
        REPO_ROOT / "tests/test_legal_document_controller41.py",
        REPO_ROOT / "tests/test_lex_originali_notificati.py",
        REPO_ROOT / "tests/test_local_pec_send_evidence.py",
        REPO_ROOT / "tests/test_local_pec_snapshot_http.py",
        REPO_ROOT / "tests/test_local_pec_snapshot_pdf.py",
        REPO_ROOT / "tests/test_local_pec_snapshots.py",
        REPO_ROOT / "tests/test_notification_presidia_native41.py",
        REPO_ROOT / "tests/test_notification_presidia_proofs41.py",
        REPO_ROOT / "tests/test_notification_presidia_receipts41.py",
        REPO_ROOT / "tests/test_notifiche_pec_storiche_fatti.py",
        REPO_ROOT / "tests/test_notifiche_pec_storiche_sql.py",
        REPO_ROOT / "tests/test_obblighi_notifica_completamento41.py",
        REPO_ROOT / "tests/test_obblighi_notifica_fonti41.py",
        REPO_ROOT / "tests/test_ocr_controller41.py",
        REPO_ROOT / "tests/test_ocr_native41.py",
        REPO_ROOT / "tests/test_prepare_core_reading_schemas.py",
        REPO_ROOT / "tests/test_prepare_historic_notification_schema.py",
        REPO_ROOT / "tests/test_prepare_local_pec_snapshots.py",
        REPO_ROOT / "tests/test_prepare_reading_controller41.py",
        REPO_ROOT / "tests/test_prepare_reading_runtime_riprova.py",
        REPO_ROOT / "tests/test_pubblicazioni_letture41.py",
        REPO_ROOT / "tests/test_rag_controller41.py",
        REPO_ROOT / "tests/test_reading_required_gates41.py",
        REPO_ROOT / "tests/test_registro_letture_context41.py",
        REPO_ROOT / "tests/test_registro_letture_controller41.py",
        REPO_ROOT / "tests/test_registro_letture_legacy_owner41.py",
        REPO_ROOT / "tests/test_registro_letture_raw_config41.py",
        REPO_ROOT / "tests/test_sentenza_consegne41.py",
        REPO_ROOT / "tests/test_sentenza_economic_context41.py",
        REPO_ROOT / "tests/test_sentenza_proposte_consegne41.py",
        REPO_ROOT / "tests/test_studio_readonly_context41.py",
    ),
    "reading-regressions": (
        REPO_ROOT / "tests/test_archivio_letture_runtime.py",
        REPO_ROOT / "tests/test_archivio_letture_turni.py",
        REPO_ROOT / "tests/test_ci_cd_gates_phase11.py",
        REPO_ROOT / "tests/test_ci_no_regression_contract.py",
        REPO_ROOT / "tests/test_consegna_presidi.py",
        REPO_ROOT / "tests/test_controllo_studio_completamento_collettivo.py",
        REPO_ROOT / "tests/test_document_intelligence_auto_indexing.py",
        REPO_ROOT / "tests/test_global_search.py",
        REPO_ROOT / "tests/test_global_search_api.py",
        REPO_ROOT / "tests/test_global_search_stats.py",
        REPO_ROOT / "tests/test_hetzner_backup_publication.py",
        REPO_ROOT / "tests/test_hetzner_post_deploy_cleanup.py",
        REPO_ROOT / "tests/test_hetzner_structured_backup.py",
        REPO_ROOT / "tests/test_hetzner_structured_backup_diagnosis.py",
        REPO_ROOT / "tests/test_hetzner_verify_search_runtime.py",
        REPO_ROOT / "tests/test_legal_document_ingestion.py",
        REPO_ROOT / "tests/test_letture_verifiche_lavoro.py",
        REPO_ROOT / "tests/test_lex_docling_parser.py",
        REPO_ROOT / "tests/test_lex_document_source_outcomes.py",
        REPO_ROOT / "tests/test_lex_document_tools_auto_index.py",
        REPO_ROOT / "tests/test_lex_fascicolo_documents_tools.py",
        REPO_ROOT / "tests/test_lex_studio_database_source.py",
        REPO_ROOT / "tests/test_notifiche_atto_causa.py",
        REPO_ROOT / "tests/test_notifiche_legali.py",
        REPO_ROOT / "tests/test_notifiche_pec_storiche_incrementali.py",
        REPO_ROOT / "tests/test_notifiche_pec_storiche_registro.py",
        REPO_ROOT / "tests/test_obblighi_notifica.py",
        REPO_ROOT / "tests/test_ocr_archivio_tenant_context.py",
        REPO_ROOT / "tests/test_ocr_worker.py",
        REPO_ROOT / "tests/test_rag_archivio_runtime.py",
        REPO_ROOT / "tests/test_rag_rinviato.py",
        REPO_ROOT / "tests/test_ricevute_pec_gestore.py",
        REPO_ROOT / "tests/test_rilettura_notturna_catena.py",
        REPO_ROOT / "tests/test_riletture_graduali.py",
        REPO_ROOT / "tests/test_schede_compilazione.py",
        REPO_ROOT / "tests/test_sentenza_automatica.py",
        REPO_ROOT / "tests/test_sentenza_economic_runtime.py",
        REPO_ROOT / "tests/test_sentenza_proposte_definizione.py",
        REPO_ROOT / "tests/test_studio_readonly_request.py",
        REPO_ROOT / "tests/test_topbar_operational_api.py",
        REPO_ROOT / "tests/test_web_bootstrap.py",
    ),
    # Archivio controllato obbligatorio SQLite/PostgreSQL; nessun dato studio.
    # Eseguire in quattro shard con --timeout-minutes 5 e database di prova.
    "mailbox-storage": (
        REPO_ROOT / "tests" / "test_email_mailbox_sql_repository.py",
        REPO_ROOT / "tests" / "test_email_mailbox_core_schema.py",
        REPO_ROOT / "tests" / "test_email_sql_client.py",
        REPO_ROOT / "tests" / "test_email_storage_runtime.py",
        REPO_ROOT / "tests" / "test_email_storage_errors.py",
        REPO_ROOT / "tests" / "test_email_bulk_read.py",
        REPO_ROOT / "tests" / "test_email_bulk_read_api.py",
        REPO_ROOT / "tests" / "test_mailbox_selection.py",
        REPO_ROOT / "tests" / "test_email_selection_api.py",
        REPO_ROOT / "tests" / "test_controllo_mailbox_sql.py",
        REPO_ROOT / "tests" / "test_mailbox_plan_apply.py",
        REPO_ROOT / "tests" / "test_mailbox_callers_errors.py",
        REPO_ROOT / "tests" / "test_mailbox_routes_wiring.py",
        REPO_ROOT / "tests" / "test_mailbox_native_sqlite_flow.py",
    ),
    "react-shell": (REPO_ROOT / "tests" / "test_react_shell.py",),
    # Calcolata da discover_complementary_test_files: tutto ciò che non è altrove.
    COMPLEMENTARE: (),
    "acquisition-ocr": (
        REPO_ROOT / "tests" / "test_document_ocr.py",
        REPO_ROOT / "tests" / "test_document_ocr_documento.py",
        REPO_ROOT / "tests" / "test_document_ocr_formato.py",
        REPO_ROOT / "tests" / "test_editor_html_docx.py",
        REPO_ROOT / "tests" / "test_document_tools.py",
        REPO_ROOT / "tests" / "test_document_capture_contracts.py",
        REPO_ROOT / "tests" / "test_template_editor_acquisition_contract.py",
        REPO_ROOT / "tests" / "test_ocr_impaginazione.py",
        REPO_ROOT / "tests" / "test_ricerca_cliente_fascicolo.py",
        REPO_ROOT / "tests" / "test_formulario_legale.py",
        REPO_ROOT / "tests" / "test_motore_ocr_unico.py",
        REPO_ROOT / "tests" / "test_ocr_utility_word.py",
        REPO_ROOT / "tests" / "test_document_intelligence_extraction.py",
        REPO_ROOT / "tests" / "test_document_intelligence_service.py",
        REPO_ROOT / "tests" / "test_ocr_pipeline_adapter.py",
        REPO_ROOT / "tests" / "test_pdf_inspector_engine.py",
        REPO_ROOT / "tests" / "test_legal_ocr_pipeline.py",
        REPO_ROOT / "tests" / "test_legal_ocr_structured.py",
        REPO_ROOT / "tests" / "test_pec_ocr_pipeline.py",
        REPO_ROOT / "tests" / "test_strumenti_legali_end_to_end.py",
    ),
    "legal-tools": (
        REPO_ROOT / "tests" / "test_calcolatori_decadenze_e_cassazione.py",
        REPO_ROOT / "tests" / "test_normative_article_reader.py",
        REPO_ROOT / "tests" / "test_strumenti_legali.py",
        REPO_ROOT / "tests" / "test_strumenti_legali_end_to_end.py",
        REPO_ROOT / "tests" / "test_strumenti_processuali.py",
        REPO_ROOT / "tests" / "test_termini_processuali.py",
        REPO_ROOT / "tests" / "test_normative_tables.py",
        REPO_ROOT / "tests" / "test_istat_serie_storica.py",
        REPO_ROOT / "tests" / "test_vista_documenti_preferenze.py",
        REPO_ROOT / "tests" / "test_tariffario.py",
    ),
    "coverage-critical": (
        REPO_ROOT / "tests" / "test_voice_demo_critical.py",
        REPO_ROOT / "tests" / "test_lex_modello_voce.py",
        REPO_ROOT / "tests" / "test_voice_demo_identity.py",
        REPO_ROOT / "tests" / "test_voice_demo_release.py",
        REPO_ROOT / "tests" / "test_voice_demo_turn.py",
        REPO_ROOT / "tests" / "test_lex_lettura_email.py",
        REPO_ROOT / "tests" / "test_lex_storico_messaggi.py",
        REPO_ROOT / "tests" / "test_prima_nota.py",
        REPO_ROOT / "tests" / "test_regia_api_payloads.py",
        REPO_ROOT / "tests" / "test_database.py",
        REPO_ROOT / "tests" / "test_ptt_sigit_api.py",
        REPO_ROOT / "tests" / "test_clienti_export_selezione.py",
        REPO_ROOT / "tests" / "test_react_tariffario_console.py",
        REPO_ROOT / "tests" / "test_gazzetta_ufficiale.py",
        REPO_ROOT / "tests" / "test_clienti_cartella_stato_archivio.py",
        REPO_ROOT / "tests" / "test_migrazione_react_sito_studio.py",
        REPO_ROOT / "tests" / "test_telematico_dashboard.py",
        REPO_ROOT / "tests" / "test_collaboratori_fascicolo_api.py",
        REPO_ROOT / "tests" / "test_react_condivisioni.py",
        REPO_ROOT / "tests" / "test_client_portal_api.py",
        REPO_ROOT / "tests" / "test_impostazioni_sdi_config.py",
        REPO_ROOT / "tests" / "test_push_notifications.py",
        REPO_ROOT / "tests" / "test_pec_notification_presidio.py",
        REPO_ROOT / "tests" / "test_lex_archivia_pec.py",
        REPO_ROOT / "tests" / "test_notification_presidia_rollout_api.py",
        REPO_ROOT / "tests" / "test_pat_formweb_api.py",
        REPO_ROOT / "tests" / "test_penale_pdp_api.py",
        REPO_ROOT / "tests" / "test_crm_routes.py",
        REPO_ROOT / "tests" / "test_impostazioni_firma.py",
        REPO_ROOT / "tests" / "test_preparazioni_http.py",
        REPO_ROOT / "tests" / "test_impostazioni_pec_local_signer_react.py",
        REPO_ROOT / "tests" / "test_lex_case_law_exact_search.py",
        REPO_ROOT / "tests" / "test_global_search.py",
        REPO_ROOT / "tests" / "test_controllo_studio_completamento_collettivo.py",
        REPO_ROOT / "tests" / "test_fascicolo_quadro.py",
        REPO_ROOT / "tests" / "test_daily_plan_api.py",
        REPO_ROOT / "tests" / "test_lex_completa_scadenza.py",
        REPO_ROOT / "tests" / "test_backup.py",
        REPO_ROOT / "tests" / "test_client_portal_signing_api.py",
        REPO_ROOT / "tests" / "test_react_timesheet.py",
        REPO_ROOT / "tests" / "test_calendar_api.py",
        REPO_ROOT / "tests" / "test_correlazioni_ricevute_archivio.py",
        REPO_ROOT / "tests" / "test_lex_assistente_context_real_requests.py",
        REPO_ROOT / "tests" / "test_lex_calcoli_certi.py",
        REPO_ROOT / "tests" / "test_lex_calcoli_certi_rami.py",
        REPO_ROOT / "tests" / "test_lex_operational_knowledge.py",
        REPO_ROOT / "tests" / "test_admin_database_operational_source.py",
        REPO_ROOT / "tests" / "test_operational_catalog_regressions.py",
        REPO_ROOT / "tests" / "test_operational_surfaces.py",
        REPO_ROOT / "tests" / "test_dashboard_mailbox_sync.py",
        REPO_ROOT / "tests" / "test_strumenti_legali_end_to_end.py",
        REPO_ROOT / "tests" / "test_export_csv_fascicoli_economico.py",
        REPO_ROOT / "tests" / "test_pec_pipeline_tenant_isolation.py",
        REPO_ROOT / "tests" / "test_react_privacy_registry_sources.py",
        REPO_ROOT / "tests" / "test_scheduler_admin.py",
        REPO_ROOT / "tests" / "test_quickorganizer_import_api.py",
        REPO_ROOT / "tests" / "test_contratti_pratiche.py",
        REPO_ROOT / "tests" / "test_passaggi_regole_studio.py",
        REPO_ROOT / "tests" / "test_bozze_passi.py",
        REPO_ROOT / "tests" / "test_official_web_gazzetta.py",
        REPO_ROOT / "tests" / "test_assistente_language_guidance.py",
        REPO_ROOT / "tests" / "test_assistente_social_intent.py",
        REPO_ROOT / "tests" / "test_exact_legal_reference_guard.py",
        REPO_ROOT / "tests" / "test_fascicolo_normativa.py",
        REPO_ROOT / "tests" / "test_fonti_url_ufficiali.py",
        REPO_ROOT / "tests" / "test_giurisprudenza.py",
        REPO_ROOT / "tests" / "test_legal_source_expansion.py",
        REPO_ROOT / "tests" / "test_legal_update_web_verification_attachments.py",
        REPO_ROOT / "tests" / "test_legal_updates_pipeline.py",
        REPO_ROOT / "tests" / "test_official_sources_retriever.py",
        REPO_ROOT / "tests" / "test_openga_catalogo.py",
        REPO_ROOT / "tests" / "test_pec_audit_pipeline.py",
        REPO_ROOT / "tests" / "test_pec_control_tower.py",
        REPO_ROOT / "tests" / "test_ue_regolamenti_guue.py",
        REPO_ROOT / "tests" / "test_advanced_ai_runtime.py",
        REPO_ROOT / "tests" / "test_assistente_followup.py",
        REPO_ROOT / "tests" / "test_lex_document_context.py",
        REPO_ROOT / "tests" / "test_lex_editor_ai_tools.py",
        REPO_ROOT / "tests" / "test_lex_lettura_fascicolo.py",
        REPO_ROOT / "tests" / "test_lex_module.py",
        REPO_ROOT / "tests" / "test_lex_nightly_agents.py",
        REPO_ROOT / "tests" / "test_local_ai.py",
        REPO_ROOT / "tests" / "test_local_deep_research_integration.py",
        REPO_ROOT / "tests" / "test_schede_lex.py",
        REPO_ROOT / "tests" / "test_legal_skills_engine.py",
        REPO_ROOT / "tests" / "test_storage_sqlite_recovery.py",
        REPO_ROOT / "tests" / "test_conoscenza_schede_istituto.py",
        REPO_ROOT / "tests" / "test_conoscenza_deposito_aggiunte.py",
        REPO_ROOT / "tests" / "test_conoscenza_struttura.py",
        REPO_ROOT / "tests" / "test_conoscenza_penale_competenza.py",
        REPO_ROOT / "tests" / "test_scrittura_controllore_rafforzato.py",
        REPO_ROOT / "tests" / "test_tempo_ricerca.py",
        # Ricerca legale unica (2.490.15): il motore comune della pagina e di Lex nel perimetro critico.
        REPO_ROOT / "tests" / "test_ricerca_unica.py",
        REPO_ROOT / "tests" / "test_articolo_lettura_e_sentenze.py",
        REPO_ROOT / "tests" / "test_note_vigenti.py",
        REPO_ROOT / "tests" / "test_ricerca_unica_lex.py",
        REPO_ROOT / "tests" / "test_ricerca_unica_rami.py",
        REPO_ROOT / "tests" / "test_ricerca_unica_collaudo_2490_15.py",
        REPO_ROOT / "tests" / "test_ricerca_unica_istituti.py",
        REPO_ROOT / "tests" / "test_refusi_fonte.py",
        REPO_ROOT / "tests" / "test_fonti_ue_trattati.py",
        # Moduli di Lex nati dopo il 18/12/2026 con i loro test fuori dal perimetro critico (21/12/2026).
        REPO_ROOT / "tests" / "test_archivio_merito.py",
        REPO_ROOT / "tests" / "test_installa_indice_vicini.py",
        REPO_ROOT / "tests" / "test_filtro_ricerca_esterna.py",
        REPO_ROOT / "tests" / "test_react_legal_intelligence_search.py",
        REPO_ROOT / "tests" / "test_react_document_archive.py",
        *sorted((REPO_ROOT / "tests").glob("test_lex_harness_*.py")),
        REPO_ROOT / "tests" / "test_download_fonti_native.py",
        REPO_ROOT / "tests" / 'test_sentenzeweb_acquisizione.py',
        REPO_ROOT / "tests" / 'test_sentenzeweb_runtime.py',
        REPO_ROOT / "tests" / 'test_sentenzeweb_nightly.py',
        REPO_ROOT / "tests" / 'test_sentenzeweb_bridge.py',
        REPO_ROOT / "tests" / 'test_sentenzeweb_recovery.py',
        REPO_ROOT / "tests" / 'test_native_corpus_readers.py',
        REPO_ROOT / "tests" / 'test_giurisprudenza_translation.py',
        REPO_ROOT / "tests" / 'test_translation_local_client.py',
        REPO_ROOT / "tests" / 'test_translation_verified_worker.py',
        REPO_ROOT / "tests" / 'test_schede_modelli_catalogo.py',
        REPO_ROOT / "tests" / 'test_giurisprudenza_testo_archiviato.py',
        REPO_ROOT / "tests" / "test_monitor_biblioteca_locale.py",
        REPO_ROOT / "tests" / "test_normativa_live_revision.py",
        REPO_ROOT / "tests" / "test_legal_payload_revision_cache.py",
        REPO_ROOT / "tests" / "test_ricerca_codice_articolo.py",
        REPO_ROOT / "tests" / "test_ora_italiana.py",
        REPO_ROOT / "tests" / "test_calendar_microsoft_fuso.py",
        REPO_ROOT / "tests" / "test_scadenziario_171ter_ritroso.py",
        REPO_ROOT / "tests" / "test_verita_catalogo.py",
        REPO_ROOT / "tests" / "test_fonti_audit_20261029.py",
        REPO_ROOT / "tests" / "test_normativa_full_text_prompt.py",
        REPO_ROOT / "tests" / "test_storage_postgres_contracts.py",
        REPO_ROOT / "tests" / "test_critical_source_reading_contracts.py",
        REPO_ROOT / "tests" / "test_selezione_fonti.py",
        REPO_ROOT / "tests" / "test_lettura_normativa_receipts.py",
        REPO_ROOT / "tests" / "test_redazione_lex.py",
        REPO_ROOT / "tests" / "test_schede_fonti.py",
        REPO_ROOT / "tests" / "test_procedura_atti.py",
        REPO_ROOT / "tests" / "test_procedura_atti_provenienza.py",
        REPO_ROOT / "tests" / "test_procedura_atti_contratti.py",
        REPO_ROOT / "tests" / "test_calendar_sql_metadata_preservation.py",
        REPO_ROOT / "tests" / "test_clienti_concurrent_sql.py",
        REPO_ROOT / "tests" / "test_offline_case_capture.py",
        REPO_ROOT / "tests" / "test_fascicolo_edit_revision.py",
        REPO_ROOT / "tests" / "test_offline_atomic_business.py",
        REPO_ROOT / "tests" / "test_offline_replication.py",
        REPO_ROOT / "tests" / "test_offline_change_log.py",
        REPO_ROOT / "tests" / "test_template_catalog_preparation.py",
        REPO_ROOT / "tests" / "test_template_catalog_request_scope.py",
        REPO_ROOT / "tests" / "test_redazione_client_search_sql.py",
        REPO_ROOT / "tests" / "test_timesheet_sql_concurrency.py",
        REPO_ROOT / "tests" / "test_tracking_passivo_sql.py",
        REPO_ROOT / "tests" / "test_tracking_passivo_migration.py",
        REPO_ROOT / "tests" / "test_docker_cleanup_rollback.py",
        REPO_ROOT / "tests" / "test_hetzner_cleanup_build_cache.py",
        REPO_ROOT / "tests" / "test_hetzner_post_deploy_cleanup.py",
        REPO_ROOT / "tests" / "test_preventivi_sql_concurrency.py",
        REPO_ROOT / "tests" / "test_timesheet_command_json.py",
        REPO_ROOT / "tests" / "test_timer_timesheet_atomico.py",
        REPO_ROOT / "tests" / "test_template_runtime_snapshot_sql.py",
        REPO_ROOT / "tests" / "test_deposit_query_worker_runtime.py",
        REPO_ROOT / "tests" / "test_lex_deposit_query_tool.py",
        REPO_ROOT / "tests" / "test_pec_audit_query_connection.py",
        REPO_ROOT / "tests" / "test_pec_deposit_query_migration.py",
        REPO_ROOT / "tests" / "test_pec_deposit_query_projection.py",
        REPO_ROOT / "tests" / "test_pec_deposit_query_repository.py",
        REPO_ROOT / "tests" / "test_receipt_archive_query.py",
        REPO_ROOT / "tests" / "test_receipt_sources_consultation.py",
        REPO_ROOT / "tests" / "test_fascicoli_list_query.py",
        REPO_ROOT / "tests" / "test_fascicoli_list_migration.py",
        REPO_ROOT / "tests" / "test_fascicoli_list_writer.py",
        REPO_ROOT / "tests" / "test_fascicoli_list_preparation.py",
        REPO_ROOT / "tests" / "test_operational_query_preparation.py",
        REPO_ROOT / "tests" / "test_calendar_query_preparation.py",
        REPO_ROOT / "tests" / "test_calendar_query_events.py",
        REPO_ROOT / "tests" / "test_calendar_query_projection.py",
        REPO_ROOT / "tests" / "test_calendar_query_repository.py",
        REPO_ROOT / "tests" / "test_calendar_sql_records.py",
        REPO_ROOT / "tests" / "test_email_mailbox_query_index.py",
        REPO_ROOT / "tests" / "test_legal_notification_consultations.py",
        REPO_ROOT / "tests" / "test_legal_notification_readonly.py",
        REPO_ROOT / "tests" / "test_lex_notification_query_tool.py",
        REPO_ROOT / "tests" / "test_lex_operational_query_cursor.py",
        REPO_ROOT / "tests" / "test_lex_operational_query_dates.py",
        REPO_ROOT / "tests" / "test_lex_operational_query_selection.py",
        REPO_ROOT / "tests" / "test_operational_readonly_storage.py",
        REPO_ROOT / "tests" / "test_studio_readonly_request.py",
        REPO_ROOT / "tests" / "test_normativa_runtime_catalog.py",
        REPO_ROOT / "tests" / "test_public_source_html_charset.py",
        REPO_ROOT / "tests" / "test_public_source_html_structure.py",
        REPO_ROOT / "tests" / "test_public_page_reader.py",
        REPO_ROOT / "tests" / "test_public_page_evidence.py",
        REPO_ROOT / "tests" / "test_public_search_recovery.py",
        REPO_ROOT / "tests" / "test_public_semantic_selection.py",
        REPO_ROOT / "tests" / "test_public_query_scope.py",
        REPO_ROOT / "tests" / "test_public_research_synthesis.py",
        REPO_ROOT / "tests" / "test_public_web_http_synthesis.py",
        REPO_ROOT / "tests" / "test_public_web_stream_scope.py",
        REPO_ROOT / "tests" / "test_public_provider_retry_completion.py",
        REPO_ROOT / "tests" / "test_lex_model_runtime_tenant_cache.py",
        REPO_ROOT / "tests" / "test_tenant_path_batch.py",
        REPO_ROOT / "tests" / "test_operational_read_revision.py",
        REPO_ROOT / "tests" / "test_archivio_fatti_request_snapshot.py",
        REPO_ROOT / "tests" / "test_document_catalog_read_scope.py",
        REPO_ROOT / "tests" / "test_document_ai_sql_without_json.py",
        REPO_ROOT / "tests" / "test_document_ai_prepared_schema.py",
        REPO_ROOT / "tests" / "test_archivio_event_retry_budget.py",
        REPO_ROOT / "tests" / "test_local_ai_request_paths.py",
        REPO_ROOT / "tests" / "test_document_source_registry_scope.py",
        REPO_ROOT / "tests" / "test_document_hash_batch.py",
        REPO_ROOT / "tests" / "test_catalogo_lex_pertinenza.py",
        REPO_ROOT / "tests" / "test_pdf_reader_long_geometry.py",
        REPO_ROOT / "tests" / "test_fascicoli_rinomina_sql_mirata.py",
        REPO_ROOT / "tests" / "test_fascicoli_clienti_index.py",
        REPO_ROOT / "tests" / "test_soggetti_concurrent_sql.py",
        REPO_ROOT / "tests" / "test_clienti_cartella_stato_archivio.py",
        REPO_ROOT / "tests" / "test_fascicolo_bonifico_ricevuto.py",
        REPO_ROOT / "tests" / "test_fascicolo_sentenza_economica.py",
        REPO_ROOT / "tests" / "test_sentenza_economic_dashboard.py",
        REPO_ROOT / "tests" / "test_sentenza_economic_repository.py",
        REPO_ROOT / "tests" / "test_sentenza_economic_runtime.py",
        REPO_ROOT / "tests" / "test_sentenza_a_verbale_catena_economica.py",
        REPO_ROOT / "tests" / "test_fascicolo_lettura_verifiche.py",
        REPO_ROOT / "tests" / "test_react_fascicoli_sentenze_economiche.py",
        REPO_ROOT / "tests" / "test_giudice_archivio_recovery.py",
        REPO_ROOT / "tests" / "test_pec_case_identity.py",
        REPO_ROOT / "lex" / "tests",
        *LEX_CROSS_SUITE,
        REPO_ROOT / "tests" / "test_auth.py",
        REPO_ROOT / "tests" / "test_storage_strategy.py",
        REPO_ROOT / "tests" / "test_storage_governance.py",
        REPO_ROOT / "tests" / "test_telematico_repository.py",
        REPO_ROOT / "tests" / "test_telematico_workflow.py",
        REPO_ROOT / "tests" / "test_telematico_resilience.py",
        # 12 test, quanti gli shard: la divisione è per posizione in ordine alfabetico, quindi ogni shard ne
        # riceve uno e tutti gli altri test restano nello shard di prima.
        REPO_ROOT / "tests" / "test_storage_invalidazione_connessioni.py",
        # Flussi nativi richiamati da Lex: portali, sito, CRM e attività dello studio.
        REPO_ROOT / "tests" / "test_pat_formweb_api.py",
        REPO_ROOT / "tests" / "test_penale_pdp_api.py",
        REPO_ROOT / "tests" / "test_migrazione_react_sito_studio.py",
        REPO_ROOT / "tests" / "test_telematico_dashboard.py",
        REPO_ROOT / "tests" / "test_mediazione_procedimenti.py",
        REPO_ROOT / "tests" / "test_crm_routes.py",
        REPO_ROOT / "tests" / "test_ptt_sigit_api.py",
        REPO_ROOT / "tests" / "test_preparazioni_http.py",
        REPO_ROOT / "tests" / "test_pec_notification_presidio.py",
        REPO_ROOT / "tests" / "test_parcella_incassi_repository.py",
        REPO_ROOT / "tests" / "test_invoice_receipts_routes.py",
        REPO_ROOT / "tests" / "test_migrazione_react_checklist_portali.py",
        REPO_ROOT / "tests" / "test_react_statistiche_context.py",
        REPO_ROOT / "tests" / "test_contabilita_studio.py",
        REPO_ROOT / "tests" / "test_uffici_competenti.py",
        REPO_ROOT / "tests" / "test_prima_nota.py",
        REPO_ROOT / "tests" / "test_editor_new_document_routes.py",
        REPO_ROOT / "tests" / "test_document_ocr_documento.py",
        REPO_ROOT / "tests" / "test_email_mailbox_sql_repository.py",
        REPO_ROOT / "tests" / "test_strumenti_legali.py",
        # 25/12/2026 (2.502.26): prove del rilascio e prove che stavano solo nella «complementare», che nessun
        # workflow esegue. Lì si erano rotte senza avvisi: l'editor PDF rispondeva «Modifica PDF non salvata»
        # dopo aver già sostituito il file (OCR accodato prima del registro delle letture), e diverse prove
        # descrivevano ancora pagine Jinja eliminate il 10/11 o regole superate il 03/12 e il 09/12.
        REPO_ROOT / "tests" / "test_app_v2_frontend_phase7.py",
        REPO_ROOT / "tests" / "test_catalogo_portale_acquisiti.py",
        REPO_ROOT / "tests" / "test_fascicolo_catalogo_depositi_leggero.py",
        REPO_ROOT / "tests" / "test_fascicolo_cliente_da_collegare.py",
        REPO_ROOT / "tests" / "test_fascicolo_pagina_sezioni.py",
        REPO_ROOT / "tests" / "test_fascicolo_pec_cancelleria.py",
        REPO_ROOT / "tests" / "test_gazzetta_riserva_sola_lettura.py",
        REPO_ROOT / "tests" / "test_hetzner_scadenziario_cutover.py",
        REPO_ROOT / "tests" / "test_pannelli_pronti.py",
        REPO_ROOT / "tests" / "test_pannelli_pronti_versione_8080.py",
        REPO_ROOT / "tests" / "test_polisweb.py",
        REPO_ROOT / "tests" / "test_presidio_economico_letture_ripetute.py",
        REPO_ROOT / "tests" / "test_pst_acquisizione_versionata.py",
        REPO_ROOT / "tests" / "test_react_document_editor.py",
        REPO_ROOT / "tests" / "test_react_preventivo_wizard_console.py",
        REPO_ROOT / "tests" / "test_responsabile_conformita.py",
    ),
    "e2e-smoke": (
        REPO_ROOT / "tests" / "e2e" / "test_studio_reale_flow.py",
    ),
    "signer": (
        REPO_ROOT / "tests" / "test_local_signer.py",
        REPO_ROOT / "tests" / "test_build_dist.py",
        REPO_ROOT / "tests" / "test_visible_signature.py",
    ),
    "quality-overlay": (
        REPO_ROOT / "tests" / "test_lex_quality_gates.py",
        REPO_ROOT / "tests" / "test_performance_budget.py",
        REPO_ROOT / "tests" / "test_local_signer_ai_cache.py",
        REPO_ROOT / "tests" / "test_estrazione_parti.py",
        REPO_ROOT / "tests" / "test_archivio_letture.py",
        REPO_ROOT / "tests" / "test_atto_della_causa_registro_ricorsi.py",
        REPO_ROOT / "tests" / "test_discordanze_letture.py",
        REPO_ROOT / "tests" / "test_giudice_da_provvedimento.py",
        REPO_ROOT / "tests" / "test_timesheet_canonical_sql.py",
    ),
    "release-readiness": (
        REPO_ROOT / "tests" / "test_release_readiness.py",
    ),
    "e2e-nightly": (
        REPO_ROOT / "tests" / "e2e" / "test_studio_reale_flow.py",
        REPO_ROOT / "tests" / "e2e" / "test_ai_pipeline_full.py",
        REPO_ROOT / "tests" / "e2e" / "test_tenant_migration_full.py",
        REPO_ROOT / "tests" / "e2e" / "test_operational_crash_day.py",
    ),
}
CORE_TARGETS: tuple[Path, ...] = (
    REPO_ROOT / "tests" / "test_deposit_query_worker_runtime.py",
    REPO_ROOT / "tests" / "test_lex_deposit_query_tool.py",
    REPO_ROOT / "tests" / "test_pec_audit_query_connection.py",
    REPO_ROOT / "tests" / "test_pec_deposit_query_migration.py",
    REPO_ROOT / "tests" / "test_pec_deposit_query_projection.py",
    REPO_ROOT / "tests" / "test_pec_deposit_query_repository.py",
    REPO_ROOT / "tests" / "test_receipt_archive_query.py",
    REPO_ROOT / "tests" / "test_receipt_sources_consultation.py",
    REPO_ROOT / "tests" / "test_fascicoli_list_query.py",
    REPO_ROOT / "tests" / "test_fascicoli_list_migration.py",
    REPO_ROOT / "tests" / "test_fascicoli_list_writer.py",
    REPO_ROOT / "tests" / "test_fascicoli_list_preparation.py",
    REPO_ROOT / "tests" / "test_operational_query_preparation.py",
    REPO_ROOT / "tests" / "test_calendar_query_preparation.py",
    REPO_ROOT / "tests" / "test_calendar_query_events.py",
    REPO_ROOT / "tests" / "test_calendar_query_projection.py",
    REPO_ROOT / "tests" / "test_calendar_query_repository.py",
    REPO_ROOT / "tests" / "test_calendar_sql_records.py",
    REPO_ROOT / "tests" / "test_email_mailbox_query_index.py",
    REPO_ROOT / "tests" / "test_legal_notification_consultations.py",
    REPO_ROOT / "tests" / "test_legal_notification_readonly.py",
    REPO_ROOT / "tests" / "test_lex_notification_query_tool.py",
    REPO_ROOT / "tests" / "test_lex_operational_query_cursor.py",
    REPO_ROOT / "tests" / "test_lex_operational_query_dates.py",
    REPO_ROOT / "tests" / "test_lex_operational_query_selection.py",
    REPO_ROOT / "tests" / "test_operational_readonly_storage.py",
    REPO_ROOT / "tests" / "test_studio_readonly_request.py",
    REPO_ROOT / "tests" / "test_normativa_runtime_catalog.py",
    REPO_ROOT / "tests" / "test_public_source_html_charset.py",
    REPO_ROOT / "tests" / "test_public_source_html_structure.py",
    REPO_ROOT / "tests" / "test_public_page_reader.py",
    REPO_ROOT / "tests" / "test_public_page_evidence.py",
    REPO_ROOT / "tests" / "test_public_search_recovery.py",
    REPO_ROOT / "tests" / "test_public_semantic_selection.py",
    REPO_ROOT / "tests" / "test_public_query_scope.py",
    REPO_ROOT / "tests" / "test_public_research_synthesis.py",
    REPO_ROOT / "tests" / "test_public_web_http_synthesis.py",
    REPO_ROOT / "tests" / "test_public_web_stream_scope.py",
    REPO_ROOT / "tests" / "test_public_provider_retry_completion.py",
    REPO_ROOT / "tests" / "test_lex_model_runtime_tenant_cache.py",
    REPO_ROOT / "tests" / "test_tenant_path_batch.py",
    REPO_ROOT / "tests" / "test_operational_read_revision.py",
    REPO_ROOT / "tests" / "test_archivio_fatti_request_snapshot.py",
    REPO_ROOT / "tests" / "test_document_catalog_read_scope.py",
    REPO_ROOT / "tests" / "test_document_ai_sql_without_json.py",
    REPO_ROOT / "tests" / "test_document_ai_prepared_schema.py",
    REPO_ROOT / "tests" / "test_archivio_event_retry_budget.py",
    REPO_ROOT / "tests" / "test_local_ai_request_paths.py",
    REPO_ROOT / "tests" / "test_document_source_registry_scope.py",
    REPO_ROOT / "tests" / "test_document_hash_batch.py",
        REPO_ROOT / "tests" / "test_catalogo_lex_pertinenza.py",
        REPO_ROOT / "tests" / "test_pdf_reader_long_geometry.py",
    REPO_ROOT / "tests" / "test_fascicoli_rinomina_sql_mirata.py",
    REPO_ROOT / "tests" / "test_fascicoli_clienti_index.py",
    REPO_ROOT / "tests" / "test_soggetti_concurrent_sql.py",
    REPO_ROOT / "tests" / "test_clienti_cartella_stato_archivio.py",
    # Natura degli importi, proforme, pagamenti e ripetizione delle letture:
    # il solo indice documentale non presidia le conseguenze economiche.
    REPO_ROOT / "tests" / "test_fascicolo_bonifico_ricevuto.py",
    REPO_ROOT / "tests" / "test_fascicolo_sentenza_economica.py",
    REPO_ROOT / "tests" / "test_sentenza_economic_dashboard.py",
    REPO_ROOT / "tests" / "test_sentenza_economic_repository.py",
    REPO_ROOT / "tests" / "test_sentenza_economic_runtime.py",
    REPO_ROOT / "tests" / "test_sentenza_a_verbale_catena_economica.py",
    REPO_ROOT / "tests" / "test_operational_live_vertical_repositories.py",
    REPO_ROOT / "tests" / "test_agenda_fascicolo_defaults.py",
    REPO_ROOT / "tests" / "test_preparazioni_sql_repository.py",
    REPO_ROOT / "tests" / "test_preparazioni_outcome_delivery.py",
    REPO_ROOT / "tests" / "test_preparazioni_commands.py",
    REPO_ROOT / "tests" / "test_preparazioni_adoption.py",
    REPO_ROOT / "tests" / "test_preparazioni_runtime.py",
    REPO_ROOT / "tests" / "test_agenda_sql_concurrency.py",
    REPO_ROOT / "tests" / "test_agenda_concurrent_api.py",
    REPO_ROOT / "tests" / "test_prima_nota.py",
    REPO_ROOT / "tests" / "test_prima_nota_sql_repository.py",
    REPO_ROOT / "tests" / "test_parcella_incassi_repository.py",
    REPO_ROOT / "tests" / "test_invoice_receipts_routes.py",
    REPO_ROOT / "tests" / "test_invoice_receipts_preparation.py",
    REPO_ROOT / "tests" / "test_invoice_receipts_sql_lifecycle.py",
    REPO_ROOT / "tests" / "test_payment_links_sql.py",
    REPO_ROOT / "tests" / "test_payment_evidence.py",
    REPO_ROOT / "tests" / "test_payment_confirmations.py",
    REPO_ROOT / "tests" / "test_client_document_reader.py",
    REPO_ROOT / "tests" / "test_identity_front_rear_link.py",
    REPO_ROOT / "tests" / "test_document_ai_reacquire.py",
    REPO_ROOT / "tests" / "test_pdf_inspector_engine.py",
    REPO_ROOT / "tests" / "test_client_existing_identity.py",
    REPO_ROOT / "tests" / "test_identity_client_backfill.py",
    REPO_ROOT / "tests" / "test_operational_live_partial_schema.py",
    REPO_ROOT / "tests" / "test_scheduler_connection_release.py",
    REPO_ROOT / "lex" / "tests",
    REPO_ROOT / "tests" / "test_auth.py",
    REPO_ROOT / "tests" / "test_scheduler.py",
    REPO_ROOT / "tests" / "test_scheduler_worker.py",
    #  Console Pianificazioni e agenti delegati: restava solo nella suite complementare (mai eseguita da CI e gate)
    #  e due test fallivano in silenzio per il rapporto scritto fuori dalla cartella del test (23/11/2026).
    REPO_ROOT / "tests" / "test_scheduler_registry.py",
    #  Funzioni di fine novembre 2026 rimaste nella suite complementare (né CI né gate): Gazzetta Ufficiale,
    #  biblioteca vigente e abrogazioni differite, commi, bozze PDF, catena notturna, harness Lex, tempo massimo
    #  delle ricerche, prassi, testi della Giustizia amministrativa. Due difetti veri erano passati inosservati
    #  (catalogo normativo non aggiornato in WAL, salvataggio integrale dell'automazione della sentenza).
    REPO_ROOT / "tests/test_abrogazioni_differite.py",
    REPO_ROOT / "tests/test_articolo_lettura_e_sentenze.py",
    REPO_ROOT / "tests/test_biblioteca_20261019.py",
    REPO_ROOT / "tests/test_biblioteca_confronto_vigente.py",
    REPO_ROOT / "tests/test_biblioteca_identita.py",
    REPO_ROOT / "tests/test_biblioteca_lettura.py",
    REPO_ROOT / "tests/test_bozze_passi.py",
    REPO_ROOT / "tests/test_bozze_pdf_riallineamento.py",
    REPO_ROOT / "tests/test_catena_esito_anelli.py",
    REPO_ROOT / "tests/test_catena_notturna_fascicolo_completo.py",
    REPO_ROOT / "tests/test_cerdef_biblioteca_edizioni.py",
    REPO_ROOT / "tests/test_commi_da_fonte_ufficiale.py",
    REPO_ROOT / "tests/test_fonti_in_sfondo.py",
    REPO_ROOT / "tests/test_gazzetta_connector.py",
    REPO_ROOT / "tests/test_gazzetta_da_normattiva.py",
    REPO_ROOT / "tests/test_gazzetta_edizione_rettifiche.py",
    REPO_ROOT / "tests/test_gazzetta_storico_testi.py",
    REPO_ROOT / "tests/test_gazzetta_tempo_storico.py",
    REPO_ROOT / "tests/test_gazzetta_ufficiale.py",
    REPO_ROOT / "tests/test_giurisprudenza_citazioni.py",
    REPO_ROOT / "tests/test_giustizia_amministrativa_testi.py",
    REPO_ROOT / "tests/test_lex_testi_ufficiali.py",
    REPO_ROOT / "tests/test_normative_consultation.py",
    REPO_ROOT / "tests/test_normattiva_akn_accesso.py",
    REPO_ROOT / "tests/test_normattiva_client.py",
    REPO_ROOT / "tests/test_normattiva_commi_xml.py",
    REPO_ROOT / "tests/test_normattiva_importer.py",
    REPO_ROOT / "tests/test_normattiva_ripresa_zip.py",
    REPO_ROOT / "tests/test_normattiva_runtime_audit.py",
    REPO_ROOT / "tests/test_official_web_gazzetta.py",
    REPO_ROOT / "tests/test_pannelli_pronti_contatori_notifiche.py",
    REPO_ROOT / "tests/test_prassi.py",
    REPO_ROOT / "tests/test_procedure_guidate_norme_vigenti.py",
    REPO_ROOT / "tests/test_prova_catena_notturna.py",
    REPO_ROOT / "tests/test_riallinea_articoli_normattiva.py",
    REPO_ROOT / "tests/test_ricerca_legale_altre_corti.py",
    REPO_ROOT / "tests/test_ricerca_legale_cassazione_tempo.py",
    REPO_ROOT / "tests/test_rilettura_notturna_catena.py",
    REPO_ROOT / "tests/test_scheduler_corsie.py",
    REPO_ROOT / "tests/test_scrittura_controllore_rafforzato.py",
    REPO_ROOT / "tests/test_snapshot_normattiva_public.py",
    REPO_ROOT / "tests/test_stesura_biblioteca_mancante.py",
    REPO_ROOT / "tests/test_tempo_ricerca.py",
    REPO_ROOT / "tests/test_verifica_catena_letture.py",
    REPO_ROOT / "tests" / "test_storage_strategy.py",
    REPO_ROOT / "tests" / "test_observability_runtime.py",
    REPO_ROOT / "tests" / "test_ocr_worker.py",
    REPO_ROOT / "tests" / "test_assistente_followup.py",
    REPO_ROOT / "tests" / "test_assistente_language_guidance.py",
    REPO_ROOT / "tests" / "test_assistente_social.py",
    REPO_ROOT / "tests" / "test_assistente_social_intent.py",
    REPO_ROOT / "tests" / "test_assistente_legal_reference_guard.py",
    REPO_ROOT / "tests" / "test_web_bootstrap.py",
    REPO_ROOT / "tests" / "test_web_security.py",
    REPO_ROOT / "tests" / "test_database.py",
    REPO_ROOT / "tests" / "test_local_ai.py",
    REPO_ROOT / "tests" / "test_rag_source_provenance.py",
    REPO_ROOT / "tests" / "test_embeddinggemma2_migration_job.py",
    REPO_ROOT / "tests" / "test_pec_case_identity.py",
    REPO_ROOT / "tests" / "test_pst_catalog.py",
    REPO_ROOT / "tests" / "test_giurisprudenza_repository.py",
    REPO_ROOT / "tests" / "test_legal_intelligence_repository.py",
    REPO_ROOT / "tests" / "test_telematico_repository.py",
    REPO_ROOT / "tests" / "test_template_atti_repository.py",
    REPO_ROOT / "tests" / "test_template_catalog_preparation.py",
    REPO_ROOT / "tests" / "test_template_catalog_request_scope.py",
    REPO_ROOT / "tests" / "test_redazione_client_search_sql.py",
    REPO_ROOT / "tests" / "test_timesheet_sql_concurrency.py",
    REPO_ROOT / "tests" / "test_tracking_passivo_sql.py",
    REPO_ROOT / "tests" / "test_tracking_passivo_migration.py",
    REPO_ROOT / "tests" / "test_docker_cleanup_rollback.py",
    REPO_ROOT / "tests" / "test_hetzner_cleanup_build_cache.py",
    REPO_ROOT / "tests" / "test_hetzner_post_deploy_cleanup.py",
    REPO_ROOT / "tests" / "test_preventivi_sql_concurrency.py",
    REPO_ROOT / "tests" / "test_timesheet_command_json.py",
    REPO_ROOT / "tests" / "test_template_runtime_snapshot_sql.py",
    REPO_ROOT / "tests" / "test_preventivi_repository.py",
    REPO_ROOT / "tests" / "test_applicazioni_repository.py",
    REPO_ROOT / "tests" / "test_lex_module.py",
    #  Contratti UI React: restavano fuori dal core, quindi una regressione
    #  poteva arrivare in produzione con i required check verdi (2.282.0).
    REPO_ROOT / "tests" / "test_regia_ui_react.py",
    REPO_ROOT / "tests" / "test_react_shell.py",
    REPO_ROOT / "tests" / "test_document_capture_contracts.py",
    #  Acquisizione dall'editor (scanner, webcam, fotocamera) e OCR di pagina:
    #  un difetto qui produce PDF sbagliati o testo non riconosciuto nel fascicolo.
    REPO_ROOT / "tests" / "test_document_ocr.py",
    REPO_ROOT / "tests" / "test_template_editor_acquisition_contract.py",
    #  Presidia la Panoramica condivisa tra worker: senza questo file in CI la
    #  regressione di prestazioni tornerebbe invisibile ai required check.
    REPO_ROOT / "tests" / "test_react_dashboard_swr.py",
    #  Modifica del termine comunicata dalla cancelleria: sposta una scadenza
    #  processuale gia' fissata, quindi una regressione qui si vede sul
    #  calendario dello studio e non in un log.
    REPO_ROOT / "tests" / "test_pec_term_modification.py",
    #  Presidio PEC end-to-end. Restavano fuori dalla CI e nel frattempo si
    #  erano rotti in silenzio: collegamento all'udienza salvato malformato,
    #  PEC da assegnare mai mostrate nel centro notifiche, termine legale non
    #  riportato in scadenziario. Sono difetti che si vedono sul lavoro dello
    #  studio, non in un log.
    REPO_ROOT / "tests" / "test_pec_audit_pipeline.py",
    REPO_ROOT / "tests" / "test_pec_legal_deadline_cablaggio.py",
    REPO_ROOT / "tests" / "test_email_client.py",
)


@dataclass(frozen=True)
class Phase:
    name: str
    description: str
    pattern: re.Pattern[str]


PHASES: tuple[Phase, ...] = (
    Phase(
        "00-ci-contracts",
        "Contratti CI, packaging, sicurezza minima e guardrail tecnici rapidi.",
        re.compile(
            r"("
            r"test_ci_|test_packaging_consistency|test_release_readiness|test_backup|"
            r"test_build_dist|test_docker_entrypoint|test_hetzner_|test_portainer_deploy|"
            r"test_performance_budget|test_secrets_manager|test_security_headers|"
            r"test_upload_security|test_rate_limit|test_cache|test_circuit_breaker|"
            r"test_structured_logging|test_metrics_endpoint|test_jobs"
            r")"
        ),
    ),
    Phase(
        "01-flask-core",
        "Bootstrap Flask, autenticazione, sicurezza web, osservabilita' e superfici operative.",
        re.compile(
            r"("
            r"test_auth|test_auth_management_routes|test_web_bootstrap|test_web_security|"
            r"test_audit_hmac|"
            r"test_healthcheck|test_observability_runtime|test_operational_resilience|"
            r"test_operational_surfaces|test_product_governance_surface|"
            r"test_server_maintenance_surface|test_support_remote|test_config_studio|"
            r"test_config_studio_smtp|test_runtime_resilience|test_scheduler|"
            r"test_scheduler_worker"
            r")"
        ),
    ),
    Phase(
        "02-react-ui",
        "Contratti React, regia, topbar, layout mobile e coerenza design system.",
        re.compile(
            r"("
            r"test_react_|test_regia_|test_topbar_operational_api|"
            r"test_mobile_layout|test_design_tokens|test_dashboard_mailbox_sync|"
            r"test_lex_widget_contract|test_fascicolo_detail_ux"
            r")"
        ),
    ),
    Phase(
        "03-core-business",
        "Domini gestionali: clienti, fascicoli, agenda, preventivi, tariffario e workflow economico.",
        re.compile(
            r"("
            r"test_agenda|test_applicazioni|test_calendar_sync|test_checklist_atti|"
            r"test_clienti|test_compensi|test_condivisione|test_economic_dashboard|"
            r"test_economico_context|test_fascicoli|test_fatturazione|test_messaggi|"
            r"test_motore_preventivo|test_portale_economici|test_preventivi|"
            r"test_profili|test_reports|test_responsabile_conformita|"
            r"test_scadenziario|test_studio_site|test_strumenti_legali|"
            r"test_tariffario|test_tassonomia_preventivi|test_termini_processuali|"
            r"test_timesheet|test_workflow_|test_workspace_intelligente"
            r")"
        ),
    ),
    Phase(
        "04-storage",
        "Persistenza, migrazioni, tenant, repository SQL e parita' storage.",
        re.compile(
            r"("
            r"test_database|test_database_migration|test_repository_sql_parity|"
            r"test_storage_|test_tenant_|test_migration_assistant|test_sync|"
            r"test_email_mailbox_|test_email_sql_client|test_email_storage_|test_email_bulk_read|"
            r"test_mailbox_|test_email_selection_api|test_controllo_mailbox_sql"
            r")"
        ),
    ),
    Phase(
        "05-documents",
        "Documenti, template atti, editor, firma visibile e intelligenza documentale.",
        re.compile(
            r"("
            r"test_compilatore_atti|test_document_|test_editor_|test_template_atti|"
            r"test_visible_signature|test_firme_cades"
            r")"
        ),
    ),
    Phase(
        "06-telematico",
        "PCT, PEC, portali telematici, SIGP, buste, Local Signer e deposito.",
        re.compile(
            r"("
            r"test_busta|test_conformita_pst|test_deposito|test_firma_|"
            r"test_local_pec_bridge|test_local_signer|test_pdp_|test_pec|"
            r"test_polisweb|test_portali_|test_pst_|test_reginde|"
            r"test_sigp_|test_simulazione_deposito|test_sync_uffici|"
            r"test_telematico"
            r")"
        ),
    ),
    Phase(
        "07-lex-ai",
        "Lex, assistenti, fonti ufficiali, legal intelligence, coverage AI e ricerca.",
        re.compile(
            r"("
            r"lex/tests/|test_ai_coverage|test_assistente_|test_gazzetta|"
            r"test_giurisprudenza|test_global_search|test_legal_|test_lex_|"
            r"test_local_ai|test_local_deep_research|test_normative|"
            r"test_normattiva|test_official_sources|test_search_index"
            r")"
        ),
    ),
    Phase(
        "08-e2e",
        "Flussi end-to-end e golden path ufficiali.",
        re.compile(r"(tests/e2e/|test_end_to_end_studio|test_golden_paths)"),
    ),
)

MISC_PHASE = Phase(
    "09-misc",
    "Test non classificati dalle regole sopra: fase di sicurezza, non va ignorata.",
    re.compile(r".*"),
)

PRESETS: dict[str, tuple[str, ...]] = {
    "react-migration": ("00-ci-contracts", "01-flask-core", "02-react-ui"),
    "ci-core-local": (
        "00-ci-contracts",
        "01-flask-core",
        "04-storage",
        "06-telematico",
        "07-lex-ai",
    ),
    "full": tuple(phase.name for phase in (*PHASES, MISC_PHASE)),
}


def rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def discover_test_files() -> list[Path]:
    files: list[Path] = []
    for root in TEST_ROOTS:
        if not root.exists():
            continue
        files.extend(path for path in root.rglob("test_*.py") if path.is_file())
    return sorted(files, key=rel)


def discover_core_test_files() -> list[Path]:
    files: list[Path] = []
    missing: list[str] = []
    for target in CORE_TARGETS:
        if target.is_dir():
            files.extend(path for path in target.rglob("test_*.py") if path.is_file())
        elif target.is_file():
            files.append(target)
        else:
            missing.append(rel(target))

    if missing:
        raise SystemExit(f"Target Pytest core mancanti: {', '.join(missing)}")

    deduped = dict.fromkeys(files)
    return sorted(deduped, key=rel)


#  Suite «complementare»: ogni file di test che non sta nel core né in un'altra suite.
#  Prima del 31/10/2026 circa 800 file non giravano in CI e si erano allontanati dal codice.
#  Si esegue un file per processo (--batch-size 1) perché molti file condividono stato globale.


def discover_complementary_test_files() -> list[Path]:
    coperti = {rel(path) for path in discover_core_test_files()}
    for name in CI_TEST_SUITES:
        if name != COMPLEMENTARE:
            coperti |= {rel(path) for path in discover_suite_test_files(name)}
    return [path for path in discover_test_files() if rel(path) not in coperti]


def discover_suite_test_files(suite_name: str) -> list[Path]:
    if suite_name == COMPLEMENTARE:
        return discover_complementary_test_files()
    try:
        targets = CI_TEST_SUITES[suite_name]
    except KeyError as exc:
        known = ", ".join(sorted(CI_TEST_SUITES))
        raise SystemExit(f"Suite CI sconosciuta: {suite_name}. Valori ammessi: {known}") from exc

    files: list[Path] = []
    missing: list[str] = []
    for target in targets:
        if target.is_dir():
            files.extend(path for path in target.rglob("test_*.py") if path.is_file())
        elif target.is_file():
            files.append(target)
        else:
            missing.append(rel(target))

    if missing:
        raise SystemExit(f"Target suite {suite_name} mancanti: {', '.join(missing)}")

    deduped = dict.fromkeys(files)
    return sorted(deduped, key=rel)


def validate_core_pinning() -> None:
    """Verifica che l'ancoraggio delle fasi sia coerente con la matrice CI.

    Fallisce subito e con un messaggio esplicito, invece di lasciare che la CI
    vada in timeout su una fase troppo pesante.
    """

    for target, phase in sorted(CORE_CI_PINNED_PHASES.items()):
        if not 1 <= phase <= CORE_CI_TOTAL_SHARDS:
            raise SystemExit(
                f"{target} e' ancorato alla fase {phase}, fuori dalle "
                f"{CORE_CI_TOTAL_SHARDS} fasi del gate core."
            )
        if target in CORE_CI_REQUIRE_ITEM_SPLIT and phase not in CORE_CI_SUBSHARDS:
            raise SystemExit(
                f"{target} deve stare in una fase suddivisa per item, ma la "
                f"fase {phase} non compare in CORE_CI_SUBSHARDS: aggiungila "
                "li' e allinea la matrice di .github/workflows/ci.yml."
            )


def split_core_shards(
    items: list[T],
    total_shards: int,
    *,
    pin_phases: bool = False,
) -> list[list[T]]:
    """Distribuisce gli item sulle fasi.

    Con ``pin_phases`` i file elencati in CORE_CI_PINNED_PHASES vanno nella
    fase dichiarata invece che in quella dettata dall'ordine alfabetico. Si usa
    solo per la divisione in fasi del gate core: la suddivisione interna di una
    fase e quella delle suite hanno una numerazione propria, dove quelle fasi
    non vorrebbero dire nulla.
    """

    if total_shards < 1:
        raise SystemExit("--core-total-shards deve essere almeno 1")

    pinning = pin_phases and total_shards == CORE_CI_TOTAL_SHARDS
    if pinning:
        validate_core_pinning()

    shards: list[list[T]] = [[] for _ in range(total_shards)]
    for index, item in enumerate(items):
        if pinning and isinstance(item, Path):
            phase = CORE_CI_PINNED_PHASES.get(rel(item))
            if phase is not None:
                shards[phase - 1].append(item)
                continue
        shards[index % total_shards].append(item)
    return shards


def discover_test_items(files: Iterable[Path]) -> list[str]:
    """Espande i file in node id pytest per diagnosi a grana fine."""
    items: list[str] = []
    for path in files:
        relative = rel(path)
        # L'AST conta una sola funzione per i casi generati da corpus o cataloghi.
        # Raccogli i node ID effettivi prima di distribuire questi casi fra shard.
        if relative in {
            "lex/tests/test_strumenti_mappa.py",
            "tests/test_lex_banco_prova.py",
            "tests/test_strumenti_legali_end_to_end.py",
        }:
            collected = subprocess.run(
                [sys.executable, "-m", "pytest", "-o", "addopts=", "--collect-only", "-q", relative],
                cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=False,
            )
            node_ids = [line.strip() for line in collected.stdout.splitlines()
                        if line.startswith(f"{relative}::")]
            if collected.returncode or not node_ids or len(node_ids) != len(set(node_ids)):
                raise RuntimeError(f"Raccolta item pytest di {relative} fallita: {collected.stdout}\n{collected.stderr}")
            items.extend(node_ids)
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except SyntaxError:
            items.append(relative)
            continue

        found = False
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                items.append(f"{relative}::{node.name}")
                found = True
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name.startswith("test_"):
                        items.append(f"{relative}::{node.name}::{child.name}")
                        found = True
        if not found:
            items.append(relative)
    return items


def group_tests(files: Iterable[Path]) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {phase.name: [] for phase in (*PHASES, MISC_PHASE)}
    for path in files:
        relative = rel(path)
        for phase in PHASES:
            if phase.pattern.search(relative):
                groups[phase.name].append(path)
                break
        else:
            groups[MISC_PHASE.name].append(path)
    return groups


def phase_by_name(name: str) -> Phase:
    for phase in (*PHASES, MISC_PHASE):
        if phase.name == name:
            return phase
    raise KeyError(name)


def expand_requested_phases(values: list[str] | None) -> list[str]:
    if not values:
        return list(PRESETS["full"])

    expanded: list[str] = []
    for value in values:
        for item in value.split(","):
            name = item.strip()
            if not name:
                continue
            if name in PRESETS:
                expanded.extend(PRESETS[name])
            elif name == "all":
                expanded.extend(PRESETS["full"])
            else:
                expanded.append(name)

    known = {phase.name for phase in (*PHASES, MISC_PHASE)}
    unknown = [name for name in expanded if name not in known]
    if unknown:
        raise SystemExit(f"Fasi sconosciute: {', '.join(unknown)}")

    deduped: list[str] = []
    for name in expanded:
        if name not in deduped:
            deduped.append(name)
    return deduped


def build_summary(groups: dict[str, list[Path]]) -> dict[str, object]:
    phases = []
    for phase in (*PHASES, MISC_PHASE):
        files = groups[phase.name]
        phases.append(
            {
                "name": phase.name,
                "description": phase.description,
                "fileCount": len(files),
                "files": [rel(path) for path in files],
            }
        )
    return {
        "totalFiles": sum(len(files) for files in groups.values()),
        "phases": phases,
        "presets": {key: list(value) for key, value in PRESETS.items()},
    }


def print_list(summary: dict[str, object]) -> None:
    print("Fasi pytest IUSENTRA")
    print("====================")
    print(f"File test totali: {summary['totalFiles']}")
    print("")
    for phase in summary["phases"]:  # type: ignore[index]
        print(f"{phase['name']}: {phase['fileCount']} file")  # type: ignore[index]
        print(f"  {phase['description']}")  # type: ignore[index]
    print("")
    print("Preset:")
    for name, phases in summary["presets"].items():  # type: ignore[index]
        print(f"  {name}: {', '.join(phases)}")


def _target_label(target: Path | str) -> str:
    if isinstance(target, Path):
        return rel(target)
    return target


def build_core_summary(total_shards: int) -> dict[str, object]:
    files = discover_core_test_files()
    shards = split_core_shards(files, total_shards, pin_phases=True)
    shard_entries: list[dict[str, object]] = []
    for index, shard in enumerate(shards, start=1):
        total_subshards = CORE_CI_SUBSHARDS.get(index, 1)
        item_mode = index in CORE_CI_ITEM_SPLIT_PHASES
        targets: list[Path | str] = discover_test_items(shard) if item_mode else list(shard)
        subshards = split_core_shards(targets, total_subshards)
        shard_entries.append(
            {
                "name": f"core-{index:02d}",
                "fileCount": len(shard),
                "files": [rel(path) for path in shard],
                "targetMode": "test-items" if item_mode else "files",
                "totalSubshards": total_subshards,
                "subshards": [
                    {
                        "name": f"core-{index:02d}.{subindex:02d}",
                        "targetCount": len(subshard),
                        "targets": [_target_label(target) for target in subshard],
                    }
                    for subindex, subshard in enumerate(subshards, start=1)
                ],
            }
        )
    return {
        "totalFiles": len(files),
        "totalShards": total_shards,
        "splitPhases": CORE_CI_SUBSHARDS,
        "shards": shard_entries,
    }


def build_ci_suites_summary() -> dict[str, object]:
    suites: dict[str, object] = {}
    for name in sorted(CI_TEST_SUITES):
        files = discover_suite_test_files(name)
        suites[name] = {
            "fileCount": len(files),
            "itemCount": len(discover_test_items(files)),
            "files": [rel(path) for path in files],
        }
    return {"suites": suites}


def print_core_list(summary: dict[str, object]) -> None:
    print("Fasi Pytest core IUSENTRA")
    print("=========================")
    print(f"File test core totali: {summary['totalFiles']}")
    print(f"Shard paralleli: {summary['totalShards']}")
    print("")
    for shard in summary["shards"]:  # type: ignore[index]
        detail = f"{shard['fileCount']} file"  # type: ignore[index]
        if shard["totalSubshards"] != 1:  # type: ignore[index]
            detail += f", {shard['totalSubshards']} sotto-fasi {shard['targetMode']}"  # type: ignore[index]
        print(f"{shard['name']}: {detail}")  # type: ignore[index]
        for subshard in shard["subshards"]:  # type: ignore[index]
            if shard["totalSubshards"] != 1:  # type: ignore[index]
                print(f"  {subshard['name']}: {subshard['targetCount']} target")  # type: ignore[index]


def print_suite_list(summary: dict[str, object]) -> None:
    print("Suite test CI IUSENTRA")
    print("=====================")
    for name, suite in summary["suites"].items():  # type: ignore[index]
        print(f"{name}: {suite['fileCount']} file, {suite['itemCount']} test item")  # type: ignore[index]


def run_file_set(
    label: str,
    description: str,
    files: list[Path | str],
    *,
    collect_only: bool,
    pytest_args: list[str],
    timeout_minutes: int | None,
    batch_size: int | None = None,
) -> int:
    if not files:
        print(f"\n[{label}] nessun file da eseguire.")
        return 0

    if batch_size and batch_size > 0 and len(files) > batch_size:
        batches = [files[index : index + batch_size] for index in range(0, len(files), batch_size)]
        for index, batch_files in enumerate(batches, start=1):
            batch_label = f"{label}#{index}/{len(batches)}"
            code = run_file_set(
                batch_label,
                description,
                batch_files,
                collect_only=collect_only,
                pytest_args=pytest_args,
                timeout_minutes=timeout_minutes,
            )
            if code != 0:
                return code
        return 0

    cmd = [sys.executable, "-m", "pytest", "-q", *[str(path) for path in files]]
    if collect_only:
        cmd.append("--collect-only")
    cmd.extend(pytest_args)

    print(f"\n[{label}] {description}")
    print(f"[{label}] target: {len(files)}")
    print(f"[{label}] comando: {' '.join(cmd)}")

    started = time.monotonic()
    try:
        completed = subprocess.run(
            cmd,
            cwd=REPO_ROOT,
            check=False,
            timeout=None if timeout_minutes is None else timeout_minutes * 60,
        )
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - started
        print(f"[{label}] timeout dopo {elapsed:.1f}s")
        return 124

    elapsed = time.monotonic() - started
    print(f"[{label}] esito {completed.returncode} in {elapsed:.1f}s")
    return completed.returncode


def run_phase(
    phase_name: str,
    files: list[Path],
    *,
    collect_only: bool,
    pytest_args: list[str],
    timeout_minutes: int | None,
    batch_size: int | None,
    item_batch_size: int | None,
) -> int:
    phase = phase_by_name(phase_name)
    if batch_size and item_batch_size:
        raise SystemExit("Usa solo uno tra --batch-size e --item-batch-size.")
    if item_batch_size and item_batch_size > 0:
        return run_file_set(
            phase.name,
            phase.description,
            discover_test_items(files),
            collect_only=collect_only,
            pytest_args=pytest_args,
            timeout_minutes=timeout_minutes,
            batch_size=item_batch_size,
        )
    return run_file_set(
        phase.name,
        phase.description,
        files,
        collect_only=collect_only,
        pytest_args=pytest_args,
        timeout_minutes=timeout_minutes,
        batch_size=batch_size,
    )


def write_report(path: Path, summary: dict[str, object], results: list[dict[str, object]] | None = None) -> None:
    payload = dict(summary)
    if results is not None:
        payload["results"] = results
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Esegue pytest IUSENTRA per fasi.")
    parser.add_argument("--phase", action="append", help="Fase, elenco separato da virgola, preset o 'all'.")
    parser.add_argument("--list", action="store_true", help="Mostra fasi, conteggi e preset senza eseguire pytest.")
    parser.add_argument("--core-list", action="store_true", help="Mostra i 10 shard del gate Pytest core CI.")
    parser.add_argument("--core-shard", type=int, help="Esegue uno shard 1-based del gate Pytest core CI.")
    parser.add_argument("--core-total-shards", type=int, default=10, help="Numero di shard Pytest core CI.")
    parser.add_argument("--core-subshard", type=int, default=1, help="Sotto-shard 1-based dentro uno shard Pytest core.")
    parser.add_argument(
        "--core-total-subshards",
        type=int,
        default=1,
        help="Numero di sotto-shard dentro lo shard Pytest core selezionato.",
    )
    parser.add_argument(
        "--core-subdivide-items",
        action="store_true",
        help="Divide lo shard Pytest core in sotto-shard di singoli test item invece che di file.",
    )
    parser.add_argument("--suite-list", action="store_true", help="Mostra le suite test CI aggiuntive.")
    parser.add_argument("--suite", choices=sorted(CI_TEST_SUITES), help="Esegue una suite test CI governata.")
    parser.add_argument("--suite-shard", type=int, default=1, help="Shard 1-based della suite CI selezionata.")
    parser.add_argument("--suite-total-shards", type=int, default=1, help="Numero di shard della suite CI selezionata.")
    parser.add_argument(
        "--suite-subdivide-items",
        action="store_true",
        help="Divide la suite CI in sotto-shard di singoli test item invece che di file.",
    )
    parser.add_argument("--json", action="store_true", help="Con --list stampa JSON invece del riepilogo testuale.")
    parser.add_argument("--collect-only", action="store_true", help="Passa --collect-only a pytest per validare la raccolta.")
    parser.add_argument("--timeout-minutes", type=int, help="Timeout massimo per singola fase.")
    parser.add_argument(
        "--batch-size",
        type=int,
        help="Spezza ogni fase in batch da N file. Usa 1 per isolare un file lento o bloccato.",
    )
    parser.add_argument(
        "--item-batch-size",
        type=int,
        help="Spezza ogni fase in batch da N test item per diagnosticare file molto lenti.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Scrive un report JSON delle fasi e, se eseguite, dei risultati.",
    )
    parser.add_argument(
        "pytest_args",
        nargs=argparse.REMAINDER,
        help="Argomenti extra da passare a pytest dopo '--'.",
    )
    args = parser.parse_args()

    pytest_args = args.pytest_args
    if pytest_args and pytest_args[0] == "--":
        pytest_args = pytest_args[1:]

    if args.suite_list:
        suite_summary = build_ci_suites_summary()
        if args.json:
            print(json.dumps(suite_summary, indent=2, ensure_ascii=False))
        else:
            print_suite_list(suite_summary)
        if args.report:
            write_report(args.report, suite_summary)
        if args.suite is None:
            return 0

    if args.suite is not None:
        suite_files = discover_suite_test_files(args.suite)
        targets: list[Path | str] = discover_test_items(suite_files) if args.suite_subdivide_items else list(suite_files)
        suite_shards = split_core_shards(targets, args.suite_total_shards)
        suite_index = args.suite_shard - 1
        if suite_index < 0 or suite_index >= args.suite_total_shards:
            raise SystemExit(
                "--suite-shard deve essere tra 1 e "
                f"{args.suite_total_shards}: ricevuto {args.suite_shard}"
            )

        suite_targets = suite_shards[suite_index]
        label = f"{args.suite}-{args.suite_shard:02d}-{args.suite_total_shards}"
        code = run_file_set(
            label,
            f"Suite CI {args.suite}, shard {args.suite_shard}/{args.suite_total_shards}.",
            suite_targets,
            collect_only=args.collect_only,
            pytest_args=pytest_args,
            timeout_minutes=args.timeout_minutes,
            batch_size=args.batch_size,
        )
        if args.report:
            write_report(
                args.report,
                build_ci_suites_summary(),
                [{"phase": label, "exitCode": code, "targetCount": len(suite_targets)}],
            )
        return code

    if args.core_list or args.core_shard is not None:
        core_summary = build_core_summary(args.core_total_shards)
        if args.core_list:
            if args.json:
                print(json.dumps(core_summary, indent=2, ensure_ascii=False))
            else:
                print_core_list(core_summary)
            if args.report:
                write_report(args.report, core_summary)
            if args.core_shard is None:
                return 0

        shard_index = args.core_shard - 1
        if shard_index < 0 or shard_index >= args.core_total_shards:
            raise SystemExit(
                f"--core-shard deve essere tra 1 e {args.core_total_shards}: ricevuto {args.core_shard}"
            )

        files = discover_core_test_files()
        shards = split_core_shards(files, args.core_total_shards, pin_phases=True)
        shard_files = shards[shard_index]
        targets: list[Path | str] = discover_test_items(shard_files) if args.core_subdivide_items else list(shard_files)
        subshards = split_core_shards(targets, args.core_total_subshards)
        subshard_index = args.core_subshard - 1
        if subshard_index < 0 or subshard_index >= args.core_total_subshards:
            raise SystemExit(
                "--core-subshard deve essere tra 1 e "
                f"{args.core_total_subshards}: ricevuto {args.core_subshard}"
            )

        shard_targets = subshards[subshard_index]
        label = f"core-{args.core_shard:02d}"
        if args.core_total_subshards > 1:
            label = f"{label}.{args.core_subshard:02d}-{args.core_total_subshards}"
        code = run_file_set(
            label,
            (
                f"Shard {args.core_shard}/{args.core_total_shards}, "
                f"sotto-shard {args.core_subshard}/{args.core_total_subshards} "
                "del gate Pytest core CI."
            ),
            shard_targets,
            collect_only=args.collect_only,
            pytest_args=pytest_args,
            timeout_minutes=args.timeout_minutes,
            batch_size=args.batch_size,
        )
        if args.report:
            write_report(
                args.report,
                core_summary,
                [{"phase": label, "exitCode": code, "targetCount": len(shard_targets)}],
            )
        return code

    files = discover_test_files()
    groups = group_tests(files)
    summary = build_summary(groups)

    if args.list:
        if args.json:
            print(json.dumps(summary, indent=2, ensure_ascii=False))
        else:
            print_list(summary)
        if args.report:
            write_report(args.report, summary)
        return 0

    requested = expand_requested_phases(args.phase)
    results: list[dict[str, object]] = []
    exit_code = 0
    for name in requested:
        code = run_phase(
            name,
            groups[name],
            collect_only=args.collect_only,
            pytest_args=pytest_args,
            timeout_minutes=args.timeout_minutes,
            batch_size=args.batch_size,
            item_batch_size=args.item_batch_size,
        )
        results.append({"phase": name, "exitCode": code, "fileCount": len(groups[name])})
        if code != 0:
            exit_code = code
            break

    if args.report:
        write_report(args.report, summary, results)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
