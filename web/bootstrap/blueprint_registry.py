"""Registro dichiarativo dei blueprint Flask del gestionale."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module

from flask import Blueprint


@dataclass(frozen=True)
class BlueprintRegistration:
    """Definisce un blueprint registrabile e la sua policy minima."""

    name: str
    module_path: str
    attribute_name: str
    url_prefix: str = ""
    feature_flag: str = ""

    def is_enabled(self, config: dict[str, object] | None = None) -> bool:
        if not self.feature_flag:
            return True
        return bool((config or {}).get(self.feature_flag, False))

    def load_blueprint(self) -> Blueprint:
        module = import_module(self.module_path)
        blueprint = getattr(module, self.attribute_name)
        if not isinstance(blueprint, Blueprint):  # pragma: no cover - guardrail difensivo
            raise TypeError(
                f"{self.module_path}.{self.attribute_name} non espone un Blueprint Flask valido."
            )
        return blueprint


BLUEPRINT_REGISTRY: tuple[BlueprintRegistration, ...] = (
    BlueprintRegistration("api_v1", "web.blueprints.api_v1", "api_v1", "/api/v1"),
    BlueprintRegistration("legal_audit", "audit.routes", "audit_blueprint", ""),
    BlueprintRegistration("api_v1_react", "web.blueprints.api_v1_react", "api_v1_react", "/api/v1/ui"),
    BlueprintRegistration(
        "api_v1_accesso_pubblico",
        "web.blueprints.api_v1_accesso_pubblico",
        "api_v1_accesso_pubblico",
        "/api/v1/pubblico/accesso",
    ),
    BlueprintRegistration(
        "api_v1_template_studio",
        "web.blueprints.api_v1_template_studio",
        "api_v1_template_studio",
        "/api/v1/ui/template-atti/studio",
    ),
    BlueprintRegistration(
        "api_v1_fatturazione_scheda",
        "web.blueprints.api_v1_fatturazione_scheda",
        "api_v1_fatturazione_scheda",
        "/api/v1/ui/fatturazione",
    ),
    BlueprintRegistration(
        "api_v1_ricerca_legale",
        "web.blueprints.api_v1_ricerca_legale",
        "api_v1_ricerca_legale",
        "/api/v1/ui/ricerca-legale",
    ),
    BlueprintRegistration(
        "api_v1_schede_fonti",
        "web.blueprints.api_v1_schede_fonti",
        "api_v1_schede_fonti",
        "/api/v1/ui/schede-fonti",
    ),
    BlueprintRegistration(
        "api_v1_note_avvocato",
        "web.blueprints.api_v1_note_avvocato",
        "api_v1_note_avvocato",
        "/api/v1/ui/note-avvocato",
    ),
    BlueprintRegistration(
        "api_v1_conoscenza",
        "web.blueprints.api_v1_conoscenza",
        "api_v1_conoscenza",
        "/api/v1/ui/conoscenza",
    ),
    BlueprintRegistration(
        "api_v1_redazione_lex",
        "web.blueprints.api_v1_redazione_lex",
        "api_v1_redazione_lex",
        "/api/v1/ui/redazione-atti/lex",
    ),
    BlueprintRegistration(
        "api_v1_checklist",
        "web.blueprints.api_v1_checklist",
        "api_v1_checklist",
        "/api/v1/ui/checklist",
    ),
    BlueprintRegistration(
        "api_v1_applicazioni",
        "web.blueprints.api_v1_applicazioni",
        "api_v1_applicazioni",
        "/api/v1/ui/applicazioni",
    ),
    BlueprintRegistration(
        "api_v1_sito_studio_contenuti",
        "web.blueprints.api_v1_sito_studio_contenuti",
        "api_v1_sito_studio_contenuti",
        "/api/v1/ui/sito-studio/contenuti",
    ),
    BlueprintRegistration(
        "api_v1_piattaforma",
        "web.blueprints.api_v1_piattaforma",
        "api_v1_piattaforma",
        "/api/v1/ui/piattaforma",
    ),
    BlueprintRegistration(
        "api_v1_document_tools",
        "web.blueprints.api_v1_document_tools",
        "api_v1_document_tools",
        "/api/v1/ui/document-tools",
    ),
    BlueprintRegistration(
        "api_v1_penale",
        "web.blueprints.api_v1_penale",
        "api_v1_penale",
        "/api/v1/ui/penale",
    ),
    BlueprintRegistration(
        "api_v1_amministrativo",
        "web.blueprints.api_v1_amministrativo",
        "api_v1_amministrativo",
        "/api/v1/ui/amministrativo",
    ),
    BlueprintRegistration(
        "api_v1_tributario",
        "web.blueprints.api_v1_tributario",
        "api_v1_tributario",
        "/api/v1/ui/tributario",
    ),
    BlueprintRegistration(
        "api_v1_contratti",
        "web.blueprints.api_v1_contratti",
        "api_v1_contratti",
        "/api/v1/ui/contratti",
    ),
    BlueprintRegistration(
        "api_v1_notification_presidia",
        "web.blueprints.api_v1_notification_presidia",
        "api_v1_notification_presidia",
        "/api/v1/ui/notifiche-legali",
    ),
    BlueprintRegistration(
        "api_v1_client_portal",
        "web.blueprints.api_v1_client_portal",
        "api_v1_client_portal",
        "/api/v1/ui/client-portal",
    ),
    BlueprintRegistration(
        "api_v1_sentenza_economic",
        "web.blueprints.api_v1_sentenza_economic",
        "api_v1_sentenza_economic",
        "/api/v1/ui/sentenza-economic",
    ),
    BlueprintRegistration(
        "api_v1_guida_pratica",
        "web.blueprints.api_v1_guida_pratica",
        "api_v1_guida_pratica",
        "/api/v1/ui",
    ),
    BlueprintRegistration(
        "api_guida_pratica",
        "web.blueprints.api_v1_guida_pratica",
        "api_guida_pratica",
        "",
    ),
    BlueprintRegistration("pec_pipeline_api", "web.blueprints.pec_pipeline_api", "pec_pipeline_api", "/api/pec"),
    BlueprintRegistration("pec_control_tower_api", "web.blueprints.pec_control_tower_api", "pec_control_tower_api", "/api"),
    BlueprintRegistration("legal_documents_api", "web.blueprints.legal_documents_api", "legal_documents_api", "/api"),
    BlueprintRegistration(
        "api_v1_legal_skills",
        "web.blueprints.api_v1_legal_skills",
        "api_v1_legal_skills",
        "/api/v1/legal-skills",
    ),
    BlueprintRegistration(
        "api_v1_prompt_library",
        "web.blueprints.api_v1_prompt_library",
        "api_v1_prompt_library",
        "/api/v1/legal-skills/prompt-library",
    ),
    BlueprintRegistration(
        "api_v1_prompt_pathways",
        "web.blueprints.api_v1_prompt_pathways",
        "api_v1_prompt_pathways",
        "/api/v1/legal-skills/prompt-library/percorsi",
    ),
    BlueprintRegistration("api_v1_documenti_ai", "web.blueprints.api_v1_documenti_ai", "api_v1_documenti_ai", "/api/v1/ui"),
    BlueprintRegistration("api_v1_editor_ai", "web.blueprints.api_v1_editor_ai", "api_v1_editor_ai", "/api/v1/ui"),
    BlueprintRegistration("api_v1_lex_learning", "web.blueprints.api_v1_lex_learning", "api_v1_lex_learning", "/api/v1/ui"),
    BlueprintRegistration("api_v1_daily_plan", "web.blueprints.api_v1_daily_plan", "api_v1_daily_plan", "/api/v1/ui"),
    BlueprintRegistration("api_v1_passaggi", "web.blueprints.api_v1_passaggi", "api_v1_passaggi", "/api/v1/ui"),
    BlueprintRegistration("api_v1_catena", "web.blueprints.api_v1_catena", "api_v1_catena", "/api/v1/ui"),
    BlueprintRegistration("api_v1_gazzetta", "web.blueprints.api_v1_gazzetta", "api_v1_gazzetta", "/api/v1/ui"),
    BlueprintRegistration("api_v1_prassi", "web.blueprints.api_v1_prassi", "api_v1_prassi", "/api/v1/ui"),
    BlueprintRegistration(
        "api_v1_fascicolo_normativa",
        "web.blueprints.api_v1_fascicolo_normativa",
        "api_v1_fascicolo_normativa",
        "/api/v1/ui",
    ),
    BlueprintRegistration(
        "api_v1_portale_token",
        "web.blueprints.api_v1_portale_token",
        "api_v1_portale_token",
        "/api/v1/pubblico",
    ),
    BlueprintRegistration("react_shell", "web.blueprints.react_shell", "react_shell", ""),
    BlueprintRegistration("client_portal_shell", "web.blueprints.client_portal", "client_portal_shell", ""),
    BlueprintRegistration("portale_cliente", "web.blueprints.client_portal", "portale_cliente", ""),
    BlueprintRegistration("portale", "web.blueprints.portale", "portale", "/portale"),
    BlueprintRegistration("fatturazione", "web.blueprints.fatturazione", "fatturazione", "/fatturazione"),
    BlueprintRegistration("notifiche", "web.blueprints.notifiche", "notifiche", "/notifiche"),
    BlueprintRegistration("template_atti", "web.blueprints.template_atti", "template_atti", "/template-atti"),
    BlueprintRegistration("statistiche", "web.blueprints.statistiche", "statistiche", "/statistiche"),
    BlueprintRegistration("legal_intelligence", "web.blueprints.legal_intelligence", "legal_intelligence", "/legal-intelligence"),
    BlueprintRegistration("ricerca_legale", "web.blueprints.legal_intelligence", "legal_intelligence", "/ricerca-legale"),
    BlueprintRegistration("giurisprudenza", "web.blueprints.giurisprudenza", "giurisprudenza", "/giurisprudenza"),
    BlueprintRegistration("export_csv", "web.blueprints.export_csv", "export_csv", "/export"),
    BlueprintRegistration("pagamenti", "web.blueprints.pagamenti", "pagamenti", "/pagamenti"),
    BlueprintRegistration("admin", "web.blueprints.admin", "admin_bp", "/admin"),
    BlueprintRegistration(
        "installation_pack_admin",
        "web.blueprints.installation_pack_admin",
        "installation_pack_admin",
        "",
    ),
    BlueprintRegistration(
        "operational_resilience_admin",
        "web.blueprints.operational_resilience_admin",
        "operational_resilience_admin",
        "",
    ),
    BlueprintRegistration(
        "server_maintenance_admin",
        "web.blueprints.server_maintenance_admin",
        "server_maintenance_admin",
        "",
    ),
    BlueprintRegistration("scheduler_admin", "web.blueprints.scheduler_admin", "scheduler_admin", ""),
    BlueprintRegistration("support_remote", "web.blueprints.support_remote", "support_remote", ""),
    BlueprintRegistration("studio_site_admin", "web.blueprints.studio_site_admin", "studio_site_admin", ""),
    BlueprintRegistration("studio_site", "web.blueprints.studio_site", "studio_site", ""),
    BlueprintRegistration("studio_site_builder", "web.blueprints.studio_site_builder", "studio_site_builder", ""),
    BlueprintRegistration("studio_site_public", "web.blueprints.studio_site_public", "studio_site_public", ""),
    BlueprintRegistration("global_search", "web.blueprints.global_search", "global_search", ""),
    BlueprintRegistration("api_topbar", "web.blueprints.topbar", "topbar", ""),
    BlueprintRegistration("api_push_notifications", "web.blueprints.push_notifications", "push_notifications", ""),
    BlueprintRegistration("terminology_aliases", "web.blueprints.terminology_aliases", "terminology_aliases", ""),
    BlueprintRegistration("legal_coverage_admin", "web.blueprints.legal_coverage_admin", "legal_coverage_admin", "/admin/copertura-ai"),
    BlueprintRegistration("legal_updates_admin", "web.blueprints.legal_updates_admin", "legal_updates_admin", "/admin/aggiornamenti-legali"),
    BlueprintRegistration("impostazioni", "web.blueprints.impostazioni", "impostazioni", ""),
    BlueprintRegistration("email_client", "web.blueprints.email_client", "email_client", "/email"),
    BlueprintRegistration("email_ordinaria", "web.blueprints.email_ordinaria", "email_ordinaria", "/email-ordinaria"),
    BlueprintRegistration("assistente", "web.blueprints.assistente", "assistente", ""),
    BlueprintRegistration("preventivi", "web.blueprints.preventivi", "preventivi", "/preventivi"),
    BlueprintRegistration("strumenti_legali", "web.blueprints.strumenti_legali", "strumenti_legali", "/strumenti-legali"),
    BlueprintRegistration("sigp_redirects", "web.blueprints.sigp_redirects", "sigp_redirects", ""),
    BlueprintRegistration("applicazioni", "web.blueprints.applicazioni", "applicazioni", "/applicazioni"),
    BlueprintRegistration("wizard_pro", "web.blueprints.wizard_pro", "wizard_pro_bp", "/wizard-pro"),
)
