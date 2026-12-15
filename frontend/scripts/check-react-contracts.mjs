import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')

function read(path) {
  return readFileSync(resolve(root, path), 'utf8')
}

function assertContains(source, expected, label) {
  if (!source.includes(expected)) {
    throw new Error(`${label}: manca "${expected}"`)
  }
}

function assertNotContains(source, unexpected, label) {
  if (source.includes(unexpected)) {
    throw new Error(`${label}: contiene ancora "${unexpected}"`)
  }
}

function assertNoBootstrapClass(source, label) {
  const classRegex = /className\s*=\s*["']([^"']+)["']/g
  for (const match of source.matchAll(classRegex)) {
    const tokens = match[1].split(/\s+/).filter(Boolean)
    const forbidden = tokens.find((token) => ['btn', 'card', 'container', 'row'].includes(token) || token.startsWith('col-'))
    if (forbidden) {
      throw new Error(`${label}: contiene classe Bootstrap vietata "${forbidden}"`)
    }
  }
}

function assertNoPasswordUseState(source, label) {
  if (/useState\s*(?:<[^>]*>)?\s*\([^)]*password/i.test(source)) {
    throw new Error(`${label}: non deve salvare password nello state React`)
  }
}

function assertNoFetchPost(source, label) {
  if (/fetch\s*\([^)]*method\s*:\s*['"]POST['"]/is.test(source) || /method\s*:\s*['"]POST['"][^)]*fetch\s*\(/is.test(source)) {
    throw new Error(`${label}: non deve usare fetch POST`)
  }
}

function assertNoFetchBlob(source, label) {
  for (const snippet of ['response.blob', 'URL.createObjectURL', 'new Blob']) {
    if (source.includes(snippet)) {
      throw new Error(`${label}: non deve gestire download con blob React`)
    }
  }
}

function assertNoFiscalLogic(source, label) {
  for (const pattern of [
    /ivaRate/i,
    /aliquotaIva/i,
    /cassaRate/i,
    /aliquotaCassa/i,
    /ritenutaRate/i,
    /calculateVat/i,
    /calculateIva/i,
    /calculateTax/i,
    /calculateTotal/i,
    /imponibile\s*\*/i,
    /totale\s*=\s*imponibile/i,
    /Math\.round/i,
    /\.toFixed\s*\(/i,
  ]) {
    if (pattern.test(source)) {
      throw new Error(`${label}: contiene logica fiscale canonica vietata`)
    }
  }
}

function assertNoClientStorage(source, label) {
  for (const storage of ['localStorage', 'sessionStorage']) {
    if (source.includes(storage)) {
      throw new Error(`${label}: non deve usare ${storage}`)
    }
  }
}

function assertNoSensitivePayloadWords(source, label) {
  const sanitizedSource = source
    .replace(/SENSITIVE_KEY\s*=\s*\/.*?\n/s, '')
    .replace(/secrets_exposed/g, '')
    // HTML autocomplete tokens describe browser behaviour, not credentials.
    // Only remove the literal attribute; payload keys and values stay checked.
    .replace(/\bautoComplete\s*=\s*["'](?:new|current)-password["']/g, '')
  for (const word of ['api_key', 'apikey', 'password', 'smtp_password', 'pec_password', 'password_hash', 'private_key', 'access_key', 'access_token', 'refresh_token', 'oauth_token', 'client_secret', 'provider_secret', 'webhook_secret', 'bearer']) {
    if (new RegExp(word, 'i').test(sanitizedSource)) {
      throw new Error(`${label}: contiene parola riservata nel payload o nella UI: ${word}`)
    }
  }
}

function pythonTupleSource(source, name) {
  const match = source.match(new RegExp(`${name}\\s*=\\s*\\(([^]*?)\\)`, 'm'))
  return match ? match[1] : ''
}

const app = read('src/App.tsx')
const mainEntrypoint = read('src/main.tsx')
const reactEntry = read('src/reactEntry.tsx')
const viteConfig = read('vite.config.ts')
const appRoutes = read('src/app/routes.ts')
const appRouter = read('src/app/router.tsx')
const featureFlags = read('src/lib/featureFlags.ts')
const dailyPlanPage = read('src/pages/daily-plan/OggiPage.tsx')
const dailyPlanApi = read('src/pages/daily-plan/api.ts')
const dailyPlanDetail = read('src/pages/daily-plan/ItemDetailPanel.tsx')
const dailyPlanDateControls = read('src/pages/daily-plan/DailyPlanDateControls.tsx')
const dailyPlanPageParts = read('src/pages/daily-plan/DailyPlanPageParts.tsx')
const dailyPlanItemCard = read('src/pages/daily-plan/ItemCard.tsx')
const dailyPlanSourceWorkspace = read('src/pages/daily-plan/SourceWorkspace.tsx')
const dailyPlanSourceViewer = read('src/pages/daily-plan/SourceViewer.tsx')
const appV2Routing = read('../web/services/app_v2_routing.py')
const legacyRoutingMap = read('../docs/legacy-to-app-v2-routing-map.md')
const packageJson = JSON.parse(read('package.json'))
const dashboardData = read('src/data.ts')
const dashboardHook = read('src/hooks/useDashboardData.ts')
const agenda = read('src/components/AgendaPage.tsx')
const agendaData = read('src/agendaData.ts')
const agendaRuolo = read('src/features/agenda/ruolo/AgendaRuolo.tsx')
const agendaScheda = read('src/features/agenda/ruolo/AgendaScheda.tsx')
const appointment = read('src/components/NuovoAppuntamentoPage.tsx')
const floatingLex = read('src/components/FloatingLex.tsx')
const widgetJs = read('../web/static/js/pct-lex-assistant.js')
const search = read('src/components/RicercaStudioPage.tsx')
const searchData = read('src/searchData.ts')
const email = read('src/components/EmailPecPage.tsx')
const emailData = read('src/emailData.ts')
const notificheLegali = read('src/components/NotificheLegaliPage.tsx')
const notificheLegaliData = read('src/notificheLegaliData.ts')
const notificheLegaliBridge = read('../web/services/react_notifiche_legali_bridge.py')
const messaggi = read('src/components/MessaggiPage.tsx')
const messaggiData = read('src/messaggiData.ts')
const fascicoli = read('src/components/FascicoliPage.tsx')
const fascicoliCss = read('src/components/FascicoliPage.css')
const documentiAiPage = read('src/components/DocumentiAIPage.tsx')
const documentiAiData = read('src/documentiAiData.ts')
const documentUploadPanel = read('src/components/DocumentUploadPanel.tsx')
const documentListPanel = read('src/components/DocumentListPanel.tsx')
const documentDetailPanel = read('src/components/DocumentDetailPanel.tsx')
const documentTextPanel = read('src/components/DocumentTextPanel.tsx')
const documentSearchPanel = read('src/components/DocumentSearchPanel.tsx')
const documentStatusBadge = read('src/components/DocumentStatusBadge.tsx')
const documentAiEmptyState = read('src/components/DocumentAIEmptyState.tsx')
const documentEditor = read('src/components/DocumentEditorPage.tsx')
const editorProfessionalePage = read('src/components/EditorProfessionalePage.tsx')
const documentEditorData = read('src/documentEditorData.ts')
const documentEditorBridge = read('../web/services/react_document_editor_bridge.py')
const fascicoliData = read('src/fascicoliData.ts')
const fascicoliBridge = read('../web/services/react_fascicoli_bridge.py')
const fascicoloDocumentPresidio = read('../pct/fascicolo_document_presidio.py')
const fascicoloOperationalPresidio = read('../pct/fascicolo_operational_presidio.py')
const praticheCollegateCatalog = read('../pct/data/pratiche_collegate_catalog.json')
const codiciOggettoPstCatalog = read('../pct/data/cataloghi/codici_oggetto_pst.json')
const praticheCollegateTs = read('src/data/praticheCollegateCatalog.ts')
const scadenziario = read('src/components/ScadenziarioPage.tsx')
const scadenziarioData = read('src/scadenziarioData.ts')
const nuovaScadenza = read('src/components/NuovaScadenzaPage.tsx')
const cartellaCliente = read('src/components/CartellaClientePage.tsx')
const cartellaClienteData = read('src/clientiCartellaData.ts')
const telematico = read('src/components/TelematicoPage.tsx')
const telematicoData = read('src/telematicoData.ts')
const telematicoSurface = read('src/components/TelematicoSurfacePage.tsx')
const telematicoSurfaceCss = read('src/components/TelematicoSurfacePage.css')
const studioModules = read('src/studioModuleData.ts')
const studioModulePage = read('src/components/StudioModulePage.tsx')
const studioModuleCss = read('src/components/StudioModulePage.css')
const adminDatabase = read('src/components/AdminDatabasePage.tsx')
const adminDatabaseData = read('src/adminDatabaseData.ts')
const adminDatabaseCss = read('src/components/AdminDatabasePage.css')
const adminDatabaseBridge = read('../web/services/react_admin_database_bridge.py')
const apiBridge = read('../web/blueprints/api_v1_react.py')
const apiBridgeNormalized = apiBridge.replace(/\r\n/g, '\n')
const statistiche = read('src/components/StatistichePage.tsx')
const statisticheData = read('src/statisticheData.ts')
const statisticheBridge = read('../web/services/react_statistiche_bridge.py')
const auditPage = read('src/components/AuditPage.tsx')
const auditData = read('src/auditData.ts')
const auditBridge = read('../web/services/react_audit_bridge.py')
const utentiPage = read('src/components/UtentiPage.tsx')
const utentiData = read('src/utentiData.ts')
const utentiBridge = read('../web/services/react_utenti_bridge.py')
const profiliPage = read('src/components/ProfiliPage.tsx')
const profiliData = read('src/profiliData.ts')
const profiliBridge = read('../web/services/react_profili_bridge.py')
const backupPage = read('src/components/BackupPage.tsx')
const backupSettingsPanel = read('src/features/impostazioni/components/BackupSettingsPanel.tsx')
const calendarSettingsPanel = read('src/features/impostazioni/components/CalendarSettingsPanel.tsx')
const backupData = read('src/backupData.ts')
const backupBridge = read('../web/services/react_backup_bridge.py')
const sitoStudioPage = read('src/components/SitoStudioPage.tsx')
const sitoStudioData = read('src/sitoStudioData.ts')
const sitoStudioBridge = read('../web/services/react_sito_studio_bridge.py')
const studioPage = read('src/components/StudioPage.tsx')
const studioData = read('src/studioData.ts')
const studioBridge = read('../web/services/react_studio_bridge.py')
const amministrazionePage = read('src/components/AmministrazionePage.tsx')
const amministrazioneData = read('src/amministrazioneData.ts')
const amministrazioneBridge = read('../web/services/react_amministrazione_bridge.py')
const impostazioniPage = read('src/features/impostazioni/ImpostazioniPage.tsx')
const impostazioniForm = read('src/features/impostazioni/components/SettingsSectionForm.tsx')
const impostazioniActions = read('src/features/impostazioni/components/SettingsActions.tsx')
const impostazioniLocalSigner = read('src/features/impostazioni/localSigner.ts')
const impostazioniApi = read('src/features/impostazioni/api.ts')
const impostazioniBridge = read('../web/services/react_impostazioni_bridge.py')
const fatturazionePage = read('src/components/FatturazionePage.tsx')
const fatturazioneData = read('src/fatturazioneData.ts')
const fatturazioneBridge = read('../web/services/react_fatturazione_bridge.py')
const incassiPagamentiPage = read('src/components/IncassiPagamentiPage.tsx')
const incassiPagamentiData = read('src/incassiPagamentiData.ts')
const incassiPagamentiBridge = read('../web/services/react_incassi_pagamenti_bridge.py')
const preventiviPage = read('src/components/PreventiviPage.tsx')
const preventiviData = read('src/preventiviData.ts')
const preventiviBridge = read('../web/services/react_preventivi_bridge.py')
const preventivoWizardPage = read('src/components/PreventivoWizardPage.tsx')
const preventivoWizardCss = read('src/components/PreventivoWizardPage.css')
const preventivoWizardData = read('src/preventivoWizardData.ts')
const preventivoWizardUtils = read('src/preventivoWizardUtils.ts')
const preventivoWizardBridge = read('../web/services/react_preventivo_wizard_bridge.py')
const compensiForensiPage = read('src/components/CompensiForensiPage.tsx')
const compensiForensiData = read('src/compensiForensiData.ts')
const compensiForensiBridge = read('../web/services/react_compensi_forensi_bridge.py')
const tariffarioPage = read('src/components/TariffarioPage.tsx')
const tariffarioCss = read('src/components/TariffarioPage.css')
const tariffarioData = read('src/tariffarioData.ts')
const tariffarioBridge = read('../web/services/react_tariffario_bridge.py')
const templateAttiPage = read('src/components/TemplateAttiPage.tsx')
const templateAttiData = read('src/templateAttiData.ts')
const templateAttiBridge = read('../web/services/react_template_atti_bridge.py')
const redazioneAttiPage = read('src/components/RedazioneAttiPage.tsx')
const redazioneAttiData = read('src/redazioneAttiData.ts')
const redazioneAttiBridge = read('../web/services/react_redazione_atti_bridge.py')
const impeccableOpenDesignCss = read('src/theme/impeccable-open-design.css')
const openDesign = read('src/ui/openDesign.ts')
const tranche8aOpenDesignReport = read('../artifacts/react-migration/tranche-8a-open-design.md')
const reactRouteGate = read('../web/bootstrap/react_route_gate.py')
const reactShellBlueprint = read('../web/blueprints/react_shell.py')
const timesheet = read('src/components/TimesheetPage.tsx')
const timesheetData = read('src/timesheetData.ts')
const timesheetBridge = read('../web/services/react_timesheet_bridge.py')
const cartelleCondivise = read('src/components/CartelleCondivisePage.tsx')
const cartelleCondiviseData = read('src/cartelleCondiviseData.ts')
const cartelleCondiviseBridge = read('../web/services/react_condivisioni_bridge.py')
const wizardPro = read('src/components/WizardProPage.tsx')
const wizardProStep = read('src/components/WizardProStepPage.tsx')
const wizardProComplete = read('src/components/WizardProCompletePage.tsx')
const wizardProShared = read('src/components/PreparazioneUdienzaPassi.tsx')
const wizardProData = [read('src/components/preparazioneUdienzaTipi.ts'), read('src/components/preparazioneUdienzaApi.ts')].join('\n')
const wizardProBridge = [read('../web/services/preparazione_udienza_runtime.py'), read('../web/services/preparazione_udienza_elenco.py'), read('../web/bootstrap/preparazione_udienza_routes.py')].join('\n')
const css = read('src/index.css')
const reactShell = read('../web/templates/react_shell.html')
const topbar = read('src/components/layout/TopBar.tsx')
const topbarSearch = read('src/components/layout/TopBarSearch.tsx')
const topbarCreate = read('src/components/layout/TopBarCreateMenu.tsx')
const topbarToday = read('src/components/layout/TopBarTodayMenu.tsx')
const topbarNotifications = read('src/components/layout/TopBarNotifications.tsx')
const topbarDeadlines = read('src/components/layout/TopBarDeadlines.tsx')
const topbarRecent = read('src/components/layout/TopBarRecentItems.tsx')
const topbarTimer = read('src/components/layout/TopBarTimeTracker.tsx')
const topbarApi = read('src/services/topbarApi.ts')
const topbarTypes = read('src/types/topbar.ts')
const iusentraPreset = read('src/components/iusentra/IusentraPreset.tsx')
const iusentraComponentsIndex = read('src/components/iusentra/index.ts')
const iusentraDesignSystemCss = read('src/styles/iusentra-design-system.css')
const visualLoadAudit = read('../scripts/react-migration/visual-load-audit.mjs')
const routeManifest = JSON.parse(read('../tools/react-migration/route-manifest.json'))
const auditMigration = read('../scripts/react-migration/audit-react-migration.mjs')
const auditAntiMascheramento = read('../scripts/react-migration/audit-anti-mascheramento.mjs')
const captureLegacyContracts = read('../scripts/react-migration/capture-legacy-contracts.py')
const checkRouteGate = read('../scripts/react-migration/check-route-gate.mjs')
const checkNoFakeReactFull = read('../scripts/react-migration/check-no-fake-react-full.mjs')
const checkAntiMascheramentoPilot = read('../scripts/react-migration/check-anti-mascheramento-pilot.mjs')
const checkUiConsistency = read('../scripts/react-migration/check-ui-consistency.mjs')
const runSafeReactMigration = read('../scripts/react-migration/run-safe-react-migration.mjs')
const tranche2aGate = read('../scripts/react-migration/check-tranche-2a-gate.py')
const tranche3aGate = read('../scripts/react-migration/check-tranche-3a-gate.py')
const tranche4aGate = read('../scripts/react-migration/check-tranche-4a-gate.py')
const tranche4aSecrets = read('../scripts/react-migration/check-tranche-4a-secrets.mjs')
const tranche5aGate = read('../scripts/react-migration/check-tranche-5a-gate.py')
const tranche5aSecrets = read('../scripts/react-migration/check-tranche-5a-secrets.mjs')
const tranche6aGate = read('../scripts/react-migration/check-tranche-6a-gate.py')
const tranche6aSecrets = read('../scripts/react-migration/check-tranche-6a-secrets.mjs')
const tranche6aNoFiscalLogic = read('../scripts/react-migration/check-tranche-6a-no-fiscal-logic.mjs')
const tranche7aGate = read('../scripts/react-migration/check-tranche-7a-gate.py')
const tranche7aSecrets = read('../scripts/react-migration/check-tranche-7a-secrets.mjs')
const tranche7aNoCompensiLogic = read('../scripts/react-migration/check-tranche-7a-no-compensi-logic.mjs')
const tranche7aNoDocumentGeneration = read('../scripts/react-migration/check-tranche-7a-no-document-generation.mjs')
const tranche8aGate = read('../scripts/react-migration/check-tranche-8a-gate.py')
const tranche8aSecrets = read('../scripts/react-migration/check-tranche-8a-secrets.mjs')
const tranche8aNoCompensiLogic = read('../scripts/react-migration/check-tranche-8a-no-compensi-logic.mjs')
const tranche8aNoDocumentGeneration = read('../scripts/react-migration/check-tranche-8a-no-document-generation.mjs')
const tranche8aOpenDesign = read('../scripts/react-migration/check-tranche-8a-open-design.mjs')
const tranche9aGate = read('../scripts/react-migration/check-tranche-9a-gate.py')
const tranche9aSecrets = read('../scripts/react-migration/check-tranche-9a-secrets.mjs')
const tranche9aNoDocumentRaw = read('../scripts/react-migration/check-tranche-9a-no-document-raw.mjs')
const tranche9aNoLegalGeneration = read('../scripts/react-migration/check-tranche-9a-no-legal-generation.mjs')
const tranche9aNoDocumentGeneration = read('../scripts/react-migration/check-tranche-9a-no-document-generation.mjs')
const tranche9aOpenDesign = read('../scripts/react-migration/check-tranche-9a-open-design.mjs')
const tranche10aGate = read('../scripts/react-migration/check-tranche-10a-gate.py')
const tranche10aSecrets = read('../scripts/react-migration/check-tranche-10a-secrets.mjs')
const tranche10aNoExternalFetch = read('../scripts/react-migration/check-tranche-10a-no-external-fetch.mjs')
const tranche10aNoAiGeneration = read('../scripts/react-migration/check-tranche-10a-no-ai-generation.mjs')
const tranche10aNoDocumentRaw = read('../scripts/react-migration/check-tranche-10a-no-document-raw.mjs')
const tranche10aOpenDesign = read('../scripts/react-migration/check-tranche-10a-open-design.mjs')
const tranche17aOperational = read('../scripts/react-migration/check-tranche-17a-fatturazione-nuova-operational.mjs')
const tranche17aApi = read('../scripts/react-migration/check-tranche-17a-fatturazione-nuova-api.py')
const tranche17aNoFiscalLogic = read('../scripts/react-migration/check-tranche-17a-no-fiscal-logic.mjs')
const uiAllowedClasses = read('../tools/react-migration/ui-allowed-classes.json')
const routeRiskRules = read('../tools/react-migration/route-risk-rules.json')
const uiPage = read('src/ui/Page.tsx')
const uiPageHeader = read('src/ui/PageHeader.tsx')
const uiButton = read('src/ui/Button.tsx')
const uiBadge = read('src/ui/Badge.tsx')
const uiPanel = read('src/ui/Panel.tsx')
const uiEmptyState = read('src/ui/EmptyState.tsx')
const uiLoadingState = read('src/ui/LoadingState.tsx')
const uiKpiCard = read('src/ui/KpiCard.tsx')
const uiDataTable = read('src/ui/DataTable.tsx')
const uiFormField = read('src/ui/FormField.tsx')
const uiActionBar = read('src/ui/ActionBar.tsx')
const uiTabs = read('src/ui/Tabs.tsx')
const uiLegacyPostForm = read('src/ui/LegacyPostForm.tsx')
const uiCss = read('src/ui/ui.css')
const uiTokens = read('src/theme/tokens.css')
const uiLayout = read('src/theme/layout.css')
const giurisprudenzaPage = read('src/components/GiurisprudenzaPage.tsx')
const giurisprudenzaCss = read('src/components/GiurisprudenzaPage.css')
const giurisprudenzaData = read('src/giurisprudenzaData.ts')
const giurisprudenzaBridge = read('../web/services/react_giurisprudenza_bridge.py')
const legalIntelligencePage = read('src/components/LegalIntelligencePage.tsx')
const legalIntelligenceCss = read('src/components/LegalIntelligencePage.css')
const legalIntelligenceData = read('src/legalIntelligenceData.ts')
const legalIntelligenceBridge = read('../web/services/react_legal_intelligence_bridge.py')
const lexUiSources = [
  app,
  agenda,
  search,
  email,
  emailData,
  messaggi,
  fascicoli,
  documentiAiPage,
  documentiAiData,
  documentEditor,
  scadenziario,
  nuovaScadenza,
  telematico,
  telematicoSurface,
  timesheet,
  timesheetData,
  cartelleCondivise,
  cartelleCondiviseData,
  wizardPro,
  wizardProData,
  wizardProBridge,
  apiBridge,
].join('\n')
const legacyLexContextHref = '/lex' + '?context='
const legacyLexHrefAttribute = 'href=' + '"/lex'
const legacyAgendaLexHref = 'href=' + '"/lex' + '?context=agenda"'

const legacyOperationalTuple = pythonTupleSource(reactRouteGate, '_PORTALI_SOTTOPERCORSI_FLASK')
const shellLegacyFirstTuple = pythonTupleSource(reactShellBlueprint, '_LEGACY_FIRST_PREFIXES')

for (const dependency of ['@mui/material', '@mui/icons-material', '@reduxjs/toolkit', 'redux', '@tanstack/react-query', 'zustand', 'react-router', 'react-router-dom']) {
  if (packageJson.dependencies?.[dependency] || packageJson.devDependencies?.[dependency]) {
    throw new Error(`dipendenze frontend: non deve comparire ${dependency}`)
  }
}

assertContains(auditMigration, 'route-inventory.json', 'script audit produce inventario route')
assertContains(auditMigration, '_REACT_PREFIXES', 'script audit legge prefissi React')
assertContains(auditMigration, '_PORTALI_SOTTOPERCORSI_FLASK', 'script audit legge i sotto-percorsi tecnici dei portali')
assertContains(auditAntiMascheramento, 'anti-mascheramento-audit.json', 'audit anti-mascheramento produce JSON')
assertContains(auditAntiMascheramento, 'anti-mascheramento-audit.md', 'audit anti-mascheramento produce Markdown')
assertContains(auditAntiMascheramento, 'LegacyPostForm', 'audit anti-mascheramento censisce LegacyPostForm')
assertContains(auditAntiMascheramento, '?_legacy=1', 'audit anti-mascheramento censisce fallback legacy')
assertContains(checkNoFakeReactFull, 'no-fake-react-full-report.md', 'check no fake React full produce report')
assertContains(checkNoFakeReactFull, 'react_operational_full', 'check no fake React full presidia full operativi')
assertContains(checkAntiMascheramentoPilot, '@api_v1_react.post("/utenti/nuovo")', 'check pilota presidia endpoint nuovo utente')
assertContains(checkAntiMascheramentoPilot, 'localStorage', 'check pilota blocca storage browser')
assertContains(captureLegacyContracts, 'create_app', 'contract capture usa Flask test_client')
assertContains(captureLegacyContracts, '_legacy=1', 'contract capture usa fallback legacy')
assertContains(checkRouteGate, 'unlockFromGate=true richiede status react_bridge/react_operational_partial/react_operational_full', 'route gate blocca unlock non classificati')
assertContains(checkRouteGate, 'Tranche 4A', 'route gate limita gli sblocchi della Tranche 4A')
assertContains(checkRouteGate, 'Tranche 5A', 'route gate include gli sblocchi della Tranche 5A')
assertContains(checkRouteGate, 'Tranche 6A', 'route gate include gli sblocchi della Tranche 6A')
assertContains(checkRouteGate, 'Tranche 7A', 'route gate include gli sblocchi della Tranche 7A')
assertContains(checkRouteGate, 'Tranche 8A', 'route gate include gli sblocchi della Tranche 8A')
assertContains(checkRouteGate, 'Tranche 9A', 'route gate include gli sblocchi della Tranche 9A')
assertContains(checkRouteGate, 'Tranche 10A', 'route gate include gli sblocchi della Tranche 10A')
assertContains(checkUiConsistency, 'ui-allowed-classes.json', 'UI consistency usa policy classi')
assertContains(checkUiConsistency, 'href placeholder #', 'UI consistency blocca href placeholder')
assertContains(runSafeReactMigration, 'cleanRequired()', 'runner richiede working tree pulito')
assertContains(runSafeReactMigration, '--tranche=2a', 'runner supporta Tranche 2A')
assertContains(runSafeReactMigration, '--tranche=3a', 'runner supporta Tranche 3A')
assertContains(runSafeReactMigration, '--tranche=4a', 'runner supporta Tranche 4A')
assertContains(runSafeReactMigration, '--tranche=5a', 'runner supporta Tranche 5A')
assertContains(runSafeReactMigration, '--tranche=6a', 'runner supporta Tranche 6A')
assertContains(runSafeReactMigration, '--tranche=7a', 'runner supporta Tranche 7A')
assertContains(runSafeReactMigration, '--tranche=8a', 'runner supporta Tranche 8A')
assertContains(runSafeReactMigration, '--tranche=9a', 'runner supporta Tranche 9A')
assertContains(runSafeReactMigration, 'pnpm --filter @iusentra/studio test', 'runner esegue test frontend')
assertContains(runSafeReactMigration, 'pnpm --filter @iusentra/studio typecheck', 'runner esegue typecheck frontend')
assertContains(runSafeReactMigration, 'pnpm --filter @iusentra/studio build', 'runner esegue build frontend')
assertContains(tranche2aGate, '/statistiche', 'check Tranche 2A verifica statistiche')
assertContains(tranche2aGate, '/registro-attivita', 'check Tranche 2A verifica registro attivita')
assertContains(tranche3aGate, '/utenti/nuovo', 'check Tranche 3A verifica nuovo utente')
assertContains(tranche3aGate, '/backup', 'check Tranche 3A verifica backup legacy')
assertContains(tranche4aGate, '/sito-studio/contatti', 'check Tranche 4A verifica contatti Sito Studio')
assertContains(tranche4aGate, '/impostazioni?tab=firma', 'check Tranche 4A protegge firma digitale')
assertContains(tranche4aSecrets, 'react_sito_studio_bridge.py', 'check Tranche 4A anti-segreti scansiona bridge Sito Studio')
assertContains(tranche5aGate, '/amministrazione/qualunque', 'check Tranche 5A verifica subpath amministrazione')
assertContains(tranche5aSecrets, 'react_amministrazione_bridge.py', 'check Tranche 5A anti-segreti scansiona bridge amministrazione')
assertContains(tranche6aGate, '/fatturazione/qualunque/pdf', 'check Tranche 6A verifica PDF legacy')
assertContains(tranche6aSecrets, 'react_fatturazione_bridge.py', 'check Tranche 6A anti-segreti scansiona bridge fatturazione')
assertContains(tranche6aNoFiscalLogic, 'calculateIva', 'check Tranche 6A blocca calcolo fiscale frontend')
assertContains(tranche17aOperational, '@api_v1_react.post("/fatturazione/nuova")', 'check Tranche 17A presidia POST JSON nuova fatturazione')
assertContains(tranche17aOperational, 'Percorso di recupero', 'check Tranche 17A presidia recupero governato')
assertContains(tranche17aApi, 'manager.crea(', 'check Tranche 17A API presidia riuso GestioneFatturazione')
assertContains(tranche17aApi, 'fatturazione.scrivi', 'check Tranche 17A API presidia permessi backend')
assertContains(tranche17aNoFiscalLogic, 'calculateIva', 'check Tranche 17A blocca calcolo fiscale frontend')
assertContains(tranche7aGate, '/preventivi/conferimento/nuovo', 'check Tranche 7A verifica nuovo conferimento')
assertContains(tranche7aSecrets, 'react_preventivi_bridge.py', 'check Tranche 7A anti-segreti scansiona bridge preventivi')
assertContains(tranche7aNoCompensiLogic, 'calculateCompenso', 'check Tranche 7A blocca logica compensi frontend')
assertContains(tranche7aNoDocumentGeneration, 'generatePdf', 'check Tranche 7A blocca generazione documenti')
assertContains(tranche8aGate, '/compensi-forensi', 'check Tranche 8A verifica compensi forensi')
assertContains(tranche8aGate, '/tariffario', 'check Tranche 8A verifica tariffario')
assertContains(tranche8aSecrets, 'react_compensi_forensi_bridge.py', 'check Tranche 8A anti-segreti scansiona bridge compensi')
assertContains(tranche8aNoCompensiLogic, 'calculateCompenso', 'check Tranche 8A blocca logica compensi frontend')
assertContains(tranche8aNoDocumentGeneration, 'generatePdf', 'check Tranche 8A blocca generazione documenti')
assertContains(tranche8aOpenDesign, 'impeccable-open-design.css', 'check Tranche 8A verifica token Open Design')
assertContains(tranche9aGate, '/template-atti/catalogo', 'check Tranche 9A verifica catalogo template')
assertContains(tranche9aGate, '/redazione-atti', 'check Tranche 9A verifica redazione atti')
assertContains(tranche9aSecrets, 'react_template_atti_bridge.py', 'check Tranche 9A anti-segreti scansiona bridge template')
assertContains(tranche9aNoDocumentRaw, 'dangerouslySetInnerHTML', 'check Tranche 9A blocca document raw')
assertContains(tranche9aNoLegalGeneration, 'generateAtto', 'check Tranche 9A blocca redazione automatica')
assertContains(tranche9aNoDocumentGeneration, 'generatePdf', 'check Tranche 9A blocca produzione file')
assertContains(tranche9aOpenDesign, 'openDesignDocumentSurface', 'check Tranche 9A verifica Open Design documentale')
assertContains(uiAllowedClasses, '"allowedPrefix": "iu-"', 'policy classi UI prefisso iu')
assertContains(routeRiskRules, '"critical"', 'regole rischio route critical')
assertContains(impeccableOpenDesignCss, '--iu-od-space-', 'token Open Design spazio')
assertContains(impeccableOpenDesignCss, '--iu-od-focus', 'token Open Design focus')
assertContains(impeccableOpenDesignCss, '--iu-od-doc-gap', 'token Open Design documentale gap')
assertContains(impeccableOpenDesignCss, '.iu-od-action-row', 'utility Open Design azioni documentali')
assertContains(openDesign, 'Impeccable / Open Design', 'contratto Open Design interno')
assertContains(openDesign, "classPrefix: 'iu-'", 'contratto Open Design prefisso classi')
assertContains(openDesign, 'openDesignDocumentSurface', 'contratto Open Design superficie documentale')
assertContains(tranche8aOpenDesignReport, 'Token creati', 'report Open Design 8A')
if (routeManifest.policy?.currentReleaseUnlocksRoutes !== true) {
  throw new Error('route manifest: currentReleaseUnlocksRoutes deve essere true nelle tranche di promozione')
}
const allowedGovernedUnlocks = new Set(['/', '/admin/database', '/agenda', '/agenda/importa', '/agenda/nuovo', '/amministrazione', '/app/portale-clienti', '/audit', '/backup', '/cartelle-condivise', '/clienti', '/clienti/:id/cartella', '/clienti/:id/collaboratori', '/clienti/nuovo', '/compensi-forensi', '/deposito/checklist', '/documenti', '/email', '/email-ordinaria', '/notifiche-legali', '/fascicoli', '/fascicoli/archivio', '/fascicoli/nuovo', '/fascicoli/:id/deposito/prepara', '/fatturazione', '/fatturazione/nuova', '/giurisprudenza', '/giurisprudenza/nuova', '/global-search', '/importa-pratiche', '/importa-pratiche-studio-telematico', '/impostazioni', '/impostazioni-studio', '/impostazioni/calendario', '/impostazioni/pagamenti', '/impostazioni/sdi', '/incassi-pagamenti', '/legal-intelligence', '/legal-intelligence/mediazione', '/legal-intelligence/news', '/legal-skills', '/messaggi', '/messaggi/nuovo', '/notifiche', '/notifiche-whatsapp', '/oggi', '/portale-cliente', '/preventivi', '/preventivi/conferimento/:id', '/preventivi/conferimento/nuovo', '/preventivi/nuovo', '/preventivi/wizard', '/privacy/registro', '/privacy/registro/nuovo', '/procedure-completion', '/profilo', '/profili', '/redazione-atti', '/regia-operativa', '/registro-attivita', '/registro-gdpr', '/ricerca-legale', '/ricerca-studio', '/scadenziario', '/scadenziario/nuova', '/scadenziario/:id', '/scadenziario/:id/modifica', '/sincronizzazione-calendari', '/sito-studio', '/sito-studio/articoli/:id/modifica', '/sito-studio/builder', '/sito-studio/contatti', '/sito-studio/redazione-ai', '/soggetti', '/soggetti/nuovo', '/statistiche', '/strumenti-legali', '/strumenti-operativi', '/studio', '/tariffario', '/template-atti', '/template-atti/catalogo', '/timesheet', '/utenti', '/utenti/nuovo', '/wizard-pro', '/workflow-agents', '/workspace-intelligente'])
allowedGovernedUnlocks.add('/editor-professionale')
const governedTelematicoGraphicalRoutes = ['/telematico', '/servizi-telematici', '/polisWeb', '/pdp', '/pat', '/sigit', '/tribunali', '/guida/firma-digitale']
const governedTelematicoAcquisitionRoutes = ['/portali/pst/acquisizione', '/portali/pdp/acquisizione', '/portali/pat/acquisizione', '/portali/ptt/acquisizione', '/portali/sigit/acquisizione']
for (const route of governedTelematicoGraphicalRoutes) allowedGovernedUnlocks.add(route)
for (const route of governedTelematicoAcquisitionRoutes) allowedGovernedUnlocks.add(route)
const governedExpectedStatuses = new Map([
  ['/', 'react_operational_full'],
  ['/admin/database', 'react_operational_full'],
  ['/agenda', 'react_operational_full'],
  ['/agenda/importa', 'react_operational_full'],
  ['/agenda/nuovo', 'react_operational_full'],
  ['/amministrazione', 'react_operational_full'],
  ['/app/portale-clienti', 'react_operational_full'],
  ['/audit', 'react_operational_full'],
  ['/backup', 'react_operational_full'],
  ['/cartelle-condivise', 'react_operational_full'],
  ['/clienti', 'react_operational_full'],
  ['/clienti/:id/cartella', 'react_operational_full'],
  ['/clienti/:id/collaboratori', 'react_operational_full'],
  ['/clienti/nuovo', 'react_operational_full'],
  ['/compensi-forensi', 'react_operational_full'],
  ['/deposito/checklist', 'react_operational_full'],
  ['/documenti', 'react_operational_full'],
  ['/editor-professionale', 'react_operational_full'],
  ['/email', 'react_operational_full'],
  ['/email-ordinaria', 'react_operational_full'],
  ['/notifiche-legali', 'react_operational_full'],
  ['/fascicoli', 'react_operational_full'],
  ['/fascicoli/archivio', 'react_operational_full'],
  ['/fascicoli/nuovo', 'react_operational_full'],
  ['/fascicoli/:id/deposito/prepara', 'react_operational_full'],
  ['/fatturazione', 'react_operational_full'],
  ['/fatturazione/nuova', 'react_operational_full'],
  ['/giurisprudenza', 'react_operational_full'],
  ['/giurisprudenza/nuova', 'react_operational_full'],
  ['/global-search', 'react_operational_full'],
  ['/importa-pratiche', 'react_operational_full'],
  ['/importa-pratiche-studio-telematico', 'react_operational_full'],
  ['/impostazioni', 'react_operational_full'],
  ['/impostazioni-studio', 'react_operational_full'],
  ['/impostazioni/calendario', 'react_operational_full'],
  ['/impostazioni/pagamenti', 'react_operational_full'],
  ['/impostazioni/sdi', 'react_operational_full'],
  ['/impostazioni/sdi', 'react_operational_full'],
  ['/incassi-pagamenti', 'react_operational_full'],
  ['/legal-intelligence', 'react_operational_full'],
  ['/legal-intelligence/mediazione', 'react_operational_full'],
  ['/legal-intelligence/news', 'react_operational_full'],
  ['/legal-skills', 'react_operational_full'],
  ['/messaggi', 'react_operational_full'],
  ['/messaggi/nuovo', 'react_operational_full'],
  ['/notifiche', 'react_operational_full'],
  ['/notifiche-whatsapp', 'react_operational_full'],
  ['/portale-cliente', 'react_operational_full'],
  ['/preventivi', 'react_operational_full'],
  ['/preventivi/conferimento/:id', 'react_operational_full'],
  ['/preventivi/conferimento/nuovo', 'react_operational_full'],
  ['/preventivi/nuovo', 'react_operational_full'],
  ['/preventivi/wizard', 'react_operational_full'],
  ['/privacy/registro', 'react_operational_full'],
  ['/privacy/registro/nuovo', 'react_operational_full'],
  ['/profilo', 'react_operational_full'],
  ['/profili', 'react_operational_full'],
  ['/redazione-atti', 'react_operational_full'],
  ['/regia-operativa', 'react_operational_full'],
  ['/registro-attivita', 'react_operational_full'],
  ['/registro-gdpr', 'react_operational_full'],
  ['/ricerca-legale', 'react_operational_full'],
  ['/ricerca-studio', 'react_operational_full'],
  ['/scadenziario', 'react_operational_full'],
  ['/scadenziario/nuova', 'react_operational_full'],
  ['/scadenziario/:id', 'react_operational_full'],
  ['/scadenziario/:id/modifica', 'react_operational_full'],
  ['/sincronizzazione-calendari', 'react_operational_full'],
  ['/sito-studio', 'react_operational_full'],
  ['/sito-studio/articoli/:id/modifica', 'react_operational_full'],
  ['/sito-studio/builder', 'react_operational_full'],
  ['/sito-studio/contatti', 'react_operational_full'],
  ['/sito-studio/redazione-ai', 'react_operational_full'],
  ['/procedure-completion', 'react_operational_full'],
  ['/soggetti', 'react_operational_full'],
  ['/soggetti/nuovo', 'react_operational_full'],
  ['/statistiche', 'react_operational_full'],
  ['/strumenti-legali', 'react_operational_full'],
  ['/strumenti-operativi', 'react_operational_full'],
  ['/studio', 'react_operational_full'],
  ['/tariffario', 'react_operational_full'],
  ['/template-atti', 'react_operational_full'],
  ['/template-atti/catalogo', 'react_operational_full'],
  ['/timesheet', 'react_operational_full'],
  ['/utenti', 'react_operational_full'],
  ['/utenti/nuovo', 'react_operational_full'],
  ['/wizard-pro', 'react_operational_full'],
  ['/oggi', 'react_operational_full'],
  ['/workflow-agents', 'react_operational_full'],
  ['/workspace-intelligente', 'react_operational_full'],
])
for (const route of governedTelematicoAcquisitionRoutes) governedExpectedStatuses.set(route, 'react_operational_full')
for (const route of governedTelematicoGraphicalRoutes) governedExpectedStatuses.set(route, 'react_operational_full')
assertContains(dailyPlanPage, 'role="status"', 'Oggi espone il feedback aggiornamento')
assertContains(dailyPlanPage, 'window.setTimeout(poll, attesa < 60_000 ? 5000 : 15_000)', 'Oggi riallinea il piano richiesto (5 s nel primo minuto, poi 15 s)')
assertContains(dailyPlanPage, 'Piano aggiornato con le attività disponibili.', 'Oggi conferma il piano aggiornato')
assertContains(dailyPlanPage, 'fetchStatoAggiornamento', 'Oggi legge lo stato reale del job di aggiornamento')
assertContains(dailyPlanPage, "stato === 'done'", 'Oggi aggiorna i dati solo dopo il completamento del job')
assertContains(dailyPlanPage, "stato === 'running'", 'Oggi comunica l’elaborazione in corso')
assertContains(dailyPlanPage, "stato === 'failed'", 'Oggi comunica il fallimento reale del job')
assertContains(dailyPlanPage, 'L’elaborazione prosegue in background. Puoi tornare a questa pagina per consultare il piano aggiornato.', 'Oggi distingue il timeout da un esito positivo')
assertContains(dailyPlanPage, '05:30, ora italiana', 'Oggi spiega la generazione automatica del piano')
assertContains(dailyPlanPage, 'formatTimeIt', 'Oggi formatta gli orari in Europe/Rome')
assertNotContains(dailyPlanPage, 'evento.data_ora.slice', 'Oggi non espone orari ISO tagliati')
assertContains(dailyPlanApi, 'avvio_immediato_richiesto?: boolean', 'API Oggi tipizza il dispatch immediato')
assertContains(dailyPlanApi, '/daily-plan/jobs/', 'API Oggi richiede lo stato del job')
assertContains(dailyPlanApi, 'run_id?: string', 'API Oggi conserva l’identificativo del dispatch')
assertContains(dailyPlanApi, 'crypto.randomUUID()', 'Oggi usa una chiave distinta per ogni refresh esplicito')
assertContains(dailyPlanApi, 'date: targetDate', 'Oggi invia al job la data selezionata')
assertContains(dailyPlanApi, 'pianoCache = new Map', 'Oggi separa la cache ETag per data e utente')
assertContains(dailyPlanDateControls, "label: 'Domani'", 'Piano del giorno espone Domani')
assertContains(dailyPlanDateControls, "label: 'Dopodomani'", 'Piano del giorno espone Dopodomani')
assertContains(dailyPlanDateControls, '<CampoData', 'Piano del giorno permette una data libera')
assertContains(dailyPlanDateControls, 'new FormData(event.currentTarget)', 'Piano del giorno conferma la data dal form nativo')
assertContains(dailyPlanDateControls, 'aria-label="Apri data selezionata"', 'Piano del giorno espone il comando data accessibile')
assertContains(dailyPlanPageParts, 'sequence={false}', 'Piano del giorno mantiene i titoli sopra i contenuti locali')
assertContains(dailyPlanDetail, 'role="alert"', 'dettaglio Oggi espone gli errori delle evidenze')
assertContains(dailyPlanDetail, '> Riprova', 'dettaglio Oggi permette di ricaricare le evidenze')
assertContains(dailyPlanItemCard, 'onClick={() => onOpenSource(item)}', 'Oggi: Apri apre la fonte sopra la pagina, non il fascicolo')
assertContains(dailyPlanPage, '<SourceWorkspace', 'Oggi monta il lettore della fonte sopra il piano')
assertContains(dailyPlanApi, '/fonti`', 'API Oggi risolve le fonti puntuali dell’attività')
assertContains(dailyPlanSourceViewer, '<SourceDocumentReader', 'Oggi usa il lettore interno unico delle fonti')
assertContains(dailyPlanSourceWorkspace, "event.key === 'ArrowRight'", 'Oggi permette di scorrere le attività dal lettore')
const allowedManifestStatuses = new Set(['legacy_operational', 'react_shell', 'react_bridge', 'react_operational_partial', 'react_operational_full'])
const unlockStatuses = new Set(['react_bridge', 'react_operational_partial', 'react_operational_full'])
for (const entry of routeManifest.routes ?? []) {
  if (entry.unlockFromGate === true && !allowedGovernedUnlocks.has(entry.route)) {
    throw new Error(`route manifest: ${entry.route} non puo essere sbloccata nelle tranche governate`)
  }
  if (!allowedManifestStatuses.has(entry.status)) {
    throw new Error(`route manifest: ${entry.route} ha status non ammesso ${entry.status}`)
  }
  if (entry.status === 'react_full') {
    throw new Error(`route manifest: ${entry.route} usa react_full deprecato`)
  }
  if (entry.unlockFromGate === true && !unlockStatuses.has(entry.status)) {
    throw new Error(`route manifest: ${entry.route} sbloccata con status non operativo ${entry.status}`)
  }
  if (!entry.route || !entry.family || !entry.status || !entry.risk || !entry.targetComponent || !entry.targetData || !entry.targetBridge || !entry.legacyContract) {
    throw new Error(`route manifest: entry incompleta per ${entry.route || 'route senza nome'}`)
  }
}
for (const [route, status] of [
  ['/agenda/importa', 'react_operational_full'],
  ['/statistiche', 'react_operational_full'],
  ['/utenti/nuovo', 'react_operational_full'],
  ['/utenti', 'react_operational_full'],
  ['/profilo', 'react_operational_full'],
  ['/profili', 'react_operational_full'],
  ['/backup', 'react_operational_full'],
  ['/studio', 'react_operational_full'],
  ['/amministrazione', 'react_operational_full'],
  ['/sito-studio', 'react_operational_full'],
  ['/sito-studio/articoli/:id/modifica', 'react_operational_full'],
  ['/sito-studio/builder', 'react_operational_full'],
  ['/sito-studio/contatti', 'react_operational_full'],
  ['/sito-studio/redazione-ai', 'react_operational_full'],
  ['/fatturazione/nuova', 'react_operational_full'],
  ['/preventivi/wizard', 'react_operational_full'],
  ['/tariffario', 'react_operational_full'],
  ['/giurisprudenza', 'react_operational_full'],
  ['/legal-intelligence', 'react_operational_full'],
  ['/legal-intelligence/news', 'react_operational_full'],
  ['/legal-intelligence/mediazione', 'react_operational_full'],
  ['/ricerca-legale', 'react_operational_full'],
  ['/impostazioni', 'react_operational_full'],
  ['/impostazioni-studio', 'react_operational_full'],
  ['/impostazioni/calendario', 'react_operational_full'],
  ['/impostazioni/pagamenti', 'react_operational_full'],
  ['/notifiche-legali', 'react_operational_full'],
  ['/notifiche', 'react_operational_full'],
  ['/notifiche-whatsapp', 'react_operational_full'],
  ['/sincronizzazione-calendari', 'react_operational_full'],
  ['/documenti', 'react_operational_full'],
  ['/editor-professionale', 'react_operational_full'],
  ['/deposito/checklist', 'react_operational_full'],
  ['/telematico', 'react_operational_full'],
  ['/servizi-telematici', 'react_operational_full'],
  ['/polisWeb', 'react_operational_full'],
  ['/pdp', 'react_operational_full'],
  ['/pat', 'react_operational_full'],
  ['/sigit', 'react_operational_full'],
  ['/tribunali', 'react_operational_full'],
  ['/guida/firma-digitale', 'react_operational_full'],
  ['/portali/pst/acquisizione', 'react_operational_full'],
  ['/portali/pdp/acquisizione', 'react_operational_full'],
  ['/portali/pat/acquisizione', 'react_operational_full'],
  ['/portali/ptt/acquisizione', 'react_operational_full'],
  ['/portali/sigit/acquisizione', 'react_operational_full'],
  ['/strumenti-legali', 'react_operational_full'],
  ['/strumenti-operativi', 'react_operational_full'],
]) {
  const entry = (routeManifest.routes ?? []).find((item) => item.route === route)
  if (!entry || entry.status !== status || entry.unlockFromGate !== true) {
    throw new Error(`route manifest: ${route} deve essere ${status} con unlockFromGate=true`)
  }
}

for (const [route, status] of governedExpectedStatuses) {
  const entry = (routeManifest.routes ?? []).find((item) => item.route === route)
  if (!entry || entry.status !== status || entry.unlockFromGate !== true) {
    throw new Error(`route manifest richieste utente: ${route} deve essere ${status} con unlockFromGate=true`)
  }
}

for (const route of ['/fatturazione/*', '/preventivi/*', '/compensi-forensi/*', '/tariffario/*', '/template-atti/nuovo', '/template-atti/*', '/redazione-atti/*', '/giurisprudenza/*', '/legal-intelligence/*', '/ricerca-legale/*']) {
  const entry = (routeManifest.routes ?? []).find((item) => item.route === route)
  // Viste Jinja tolte il 10/11/2026: servita da React, ancora governata (unlockFromGate=false).
  if (!entry || entry.status !== 'react_operational_partial' || entry.unlockFromGate !== false) {
    throw new Error(`route manifest: ${route} deve essere react_operational_partial con unlockFromGate=false`)
  }
}
for (const route of ['/utenti', '/profilo', '/profili', '/audit', '/registro-attivita', '/studio', '/amministrazione', '/impostazioni', '/impostazioni-studio', '/impostazioni/calendario', '/impostazioni/pagamenti', '/impostazioni/sdi', '/notifiche-legali', '/notifiche', '/notifiche-whatsapp', '/sincronizzazione-calendari', '/backup', '/sito-studio', '/sito-studio/articoli/:id/modifica', '/sito-studio/contatti', '/sito-studio/builder', '/sito-studio/redazione-ai', '/statistiche', '/fatturazione', '/fatturazione/nuova', '/fatturazione/*', '/incassi-pagamenti', '/preventivi', '/preventivi/nuovo', '/preventivi/conferimento/nuovo', '/preventivi/*', '/preventivi/wizard', '/compensi-forensi', '/compensi-forensi/*', '/tariffario', '/tariffario/*', '/documenti', '/editor-professionale', '/template-atti', '/template-atti/catalogo', '/template-atti/nuovo', '/template-atti/*', '/redazione-atti', '/redazione-atti/*', '/checklist', '/giurisprudenza', '/giurisprudenza/nuova', '/giurisprudenza/*', '/legal-intelligence', '/legal-intelligence/news', '/legal-intelligence/mediazione', '/legal-intelligence/*', '/ricerca-legale', '/ricerca-legale/*', '/deposito/checklist', '/strumenti-legali', '/strumenti-operativi', '/telematico', '/servizi-telematici', '/polisWeb', '/pdp', '/pat', '/sigit', '/sigp', '/tribunali', '/guida/firma-digitale', '/portali/pst/acquisizione', '/portali/*']) {
  if (!(routeManifest.routes ?? []).some((entry) => entry.route === route)) {
    throw new Error(`route manifest: manca ${route}`)
  }
}
for (const route of governedTelematicoAcquisitionRoutes) {
  if (!(routeManifest.routes ?? []).some((entry) => entry.route === route)) {
    throw new Error(`route manifest: manca ${route}`)
  }
}
assertContains(uiPage, 'PageHeader', 'UI kit Page usa PageHeader')
assertContains(uiPageHeader, 'iu-page-heading', 'UI kit PageHeader presente')
assertContains(uiButton, 'iu-btn--${tone}', 'UI kit Button presente')
assertContains(uiBadge, 'iu-badge--', 'UI kit Badge presente')
assertContains(uiPanel, 'iu-panel__header', 'UI kit Panel presente')
assertContains(uiEmptyState, 'iu-empty-state', 'UI kit EmptyState presente')
assertContains(uiLoadingState, 'Caricamento in corso', 'UI kit LoadingState italiano')
assertContains(uiKpiCard, 'iu-kpi-card', 'UI kit KpiCard presente')
assertContains(uiDataTable, 'iu-data-table', 'UI kit DataTable presente')
assertContains(uiFormField, 'iu-form-field', 'UI kit FormField presente')
assertContains(uiActionBar, 'iu-action-bar', 'UI kit ActionBar presente')
assertContains(uiTabs, 'role="tablist"', 'UI kit Tabs accessibile')
assertContains(uiLegacyPostForm, 'document.querySelector(\'meta[name="csrf-token"]\')', 'LegacyPostForm legge CSRF da meta')
assertContains(uiLegacyPostForm, 'method={method.toLowerCase()}', 'LegacyPostForm usa form HTML standard')
assertNotContains(uiLegacyPostForm, 'fetch(', 'LegacyPostForm non usa fetch')
assertNotContains(uiLegacyPostForm, 'dangerouslySetInnerHTML', 'LegacyPostForm non usa HTML pericoloso')
assertContains(uiCss, '--iu-border', 'UI kit CSS usa token IUSENTRA')
assertContains(uiCss, 'prefers-reduced-motion', 'UI kit rispetta motion ridotta')
assertContains(uiTokens, 'var(--iu-bg-app)', 'theme tokens usa token esistenti')
assertContains(uiLayout, '.iu-layout-stack', 'theme layout presente')
assertContains(iusentraPreset, 'IusentraPageShell', 'preset globale espone PageShell')
assertContains(iusentraPreset, 'IusentraMainArea', 'preset globale espone MainArea')
assertContains(iusentraPreset, 'IusentraMainSurface', 'preset globale espone MainSurface')
assertContains(iusentraPreset, 'IusentraSupportRail', 'preset globale espone SupportRail')
assertContains(iusentraPreset, 'IusentraDataSurface', 'preset globale espone DataSurface')
assertContains(iusentraPreset, 'IusentraFiltersBar', 'preset globale espone FiltersBar')
assertContains(iusentraPreset, 'IusentraContextFilters', 'preset globale espone ContextFilters')
assertContains(iusentraPreset, 'IusentraPaginationBar', 'preset globale espone PaginationBar')
assertContains(iusentraPreset, 'IusentraRoutePresetFrame', 'preset globale espone RoutePresetFrame')
assertContains(iusentraPreset, 'PRESET_ROUTE_LAYOUT_SELECTORS', 'preset globale registra layout locali delle rotte')
assertContains(iusentraPreset, 'IUSENTRA_PAGE_SEQUENCE', 'preset globale espone sequenza pagina canonica')
assertContains(iusentraPreset, 'applyRouteSequencePreset', 'preset globale applica la sequenza alle rotte')
assertContains(iusentraPreset, 'classifySequenceSlot', 'preset globale classifica header, azioni, filtri, contenuto e supporto')
assertContains(iusentraPreset, 'IUSENTRA_SEQUENCE_ROOT_SELECTORS', 'preset globale registra radici sequenza')
assertContains(iusentraPreset, "'main[class*=\"-page\"]'", 'preset globale include le pagine React locali come radici sequenza')
assertContains(iusentraPreset, "'.iusentra-main-area'", 'preset globale include MainArea tra le radici sequenza')
assertContains(iusentraPreset, 'iusentraSequenceManaged', 'preset globale preserva gli slot dichiarati dai componenti')
assertContains(iusentraPreset, 'applySequencePart', 'preset globale promuove sottotitolo e azioni a slot verificabili')
assertContains(iusentraPreset, "classifySequenceSlot(child) ?? 'main-content'", 'preset globale manda ogni blocco non riconosciuto nel contenuto principale')
assertContains(iusentraPreset, '/(?:tabs|tablist|switcher)$/', 'preset globale classifica tab e switcher come filtri')
assertContains(iusentraPreset, '/(?:note|summary)$/', 'preset globale classifica note e riepiloghi come contesto')
assertContains(iusentraPreset, 'ResizeObserver', 'preset globale misura altezza SupportRail')
assertContains(iusentraPreset, '--iusentra-support-rail-min-height', 'preset globale passa min-height alla MainSurface')
for (const sequenceSlot of [
  'page-header',
  'operational-subtitle',
  'primary-actions',
  'filters',
  'context-filters',
  'main-content',
  'pagination-footer',
  'support-sidebar',
]) {
  assertContains(iusentraPreset, `'${sequenceSlot}'`, `preset globale registra slot sequenza ${sequenceSlot}`)
  assertContains(iusentraDesignSystemCss, `data-iusentra-sequence-slot="${sequenceSlot}"`, `CSS preset ordina slot ${sequenceSlot}`)
}
for (const routeLayoutSelector of [
  '.iu-ag-layout',
  '.iu-cli-layout',
  '.iu-sogg-layout',
  '.iu-mail-layout',
  '.iu-msg-layout',
  '.iu-scad-layout',
  '.iu-sm-layout',
  '.iu-tel-surface-grid',
  '.iu-tel-tribunali-workspace',
  '.iu-template-compiler-layout',
  '.iu-pwiz-layout',
  '.iu-db-layout',
]) {
  assertContains(iusentraPreset, routeLayoutSelector, `preset globale registra ${routeLayoutSelector}`)
}
assertContains(iusentraComponentsIndex, 'IusentraMainArea', 'componenti IUSENTRA esportano il preset globale')
assertContains(iusentraComponentsIndex, 'IusentraRoutePresetFrame', 'componenti IUSENTRA esportano RoutePresetFrame')
assertContains(iusentraComponentsIndex, 'IUSENTRA_PAGE_SEQUENCE', 'componenti IUSENTRA esportano la sequenza globale')
assertContains(iusentraDesignSystemCss, '--iusentra-support-rail-width', 'CSS preset centralizza larghezza rail')
assertContains(iusentraDesignSystemCss, '--iusentra-support-rail-width: 420px', 'CSS preset usa rail laterale leggibile')
assertContains(iusentraDesignSystemCss, 'grid-template-columns: minmax(0, 1fr) minmax(380px, var(--iusentra-support-rail-width))', 'CSS preset definisce griglia desktop leggibile')
assertContains(iusentraDesignSystemCss, 'max-height: none;', 'CSS preset evita scroll interno nel rail')
assertContains(iusentraDesignSystemCss, 'overflow: visible;', 'CSS preset mantiene leggibile il rail laterale')
assertContains(iusentraDesignSystemCss, '.iusentra-route-preset--active .iusentra-route-grid', 'CSS preset normalizza griglie di rotta')
assertContains(iusentraDesignSystemCss, '.iusentra-route-preset--active .iu-content.iusentra-route-sequence', 'CSS preset impone la sequenza sul contenuto pagina')
assertContains(iusentraDesignSystemCss, '.iusentra-route-grid > .iusentra-route-rail', 'CSS preset forza il rail laterale verticale')
assertContains(iusentraDesignSystemCss, '.iusentra-route-preset--active .iusentra-route-sequence > :not([data-iusentra-sequence-slot])', 'CSS preset impedisce ai blocchi senza slot di precedere il titolo')
assertContains(iusentraDesignSystemCss, 'section[class*="-hero"][data-iusentra-sequence-slot="page-header"]', 'CSS preset normalizza gli hero locali come header pagina unico')
assertContains(iusentraPreset, 'IUSENTRA_ROUTE_PRESET_RUNTIME_CSS', 'preset globale inietta runtime CSS sopra gli stili locali')
assertContains(iusentraPreset, 'data-iusentra-runtime-preset', 'preset globale espone marker runtime CSS')
assertContains(mainEntrypoint, "import './index.css'\nimport './styles/iusentra-design-system.css'", 'entrypoint React importa il CSS del preset globale dopo gli stili locali')
assertNotContains(mainEntrypoint, "import React from 'react'", 'entrypoint React leggero senza import React statico')
assertNotContains(mainEntrypoint, "react-dom/client", 'entrypoint React leggero senza ReactDOM statico')
assertNotContains(mainEntrypoint, "import App from './app/App'", 'entrypoint React non deve importare l’app prima della telemetria bootstrap')
assertNotContains(mainEntrypoint, "import SupportOperatorRoom from './components/SupportOperatorRoom'", 'entrypoint React non deve importare supporto remoto prima della telemetria bootstrap')
assertContains(mainEntrypoint, "import { mountReactApp } from './reactEntry'", 'entrypoint React importa il mount operativo senza import dinamico fragile')
assertNotContains(mainEntrypoint, "await import('./reactEntry')", 'entrypoint React non usa import dinamico reactEntry in produzione')
assertContains(reactEntry, "import App from './app/App'", 'reactEntry importa l app operativa senza ciclo con index')
assertNotContains(reactEntry, "import SupportOperatorRoom from './components/SupportOperatorRoom'", 'supporto operatore non entra nel caricamento iniziale delle pagine studio')
assertContains(reactEntry, "shouldMountSupportOperator\n              ? await import('./components/SupportOperatorRoom')", 'supporto operatore caricato solo quando richiesto')
assertNotContains(reactEntry, "await import('./app/App')", 'reactEntry non usa import dinamico App che reimporta index')
const supportOperatorEntrypoint = read('src/components/SupportOperatorRoom.tsx')
assertNotContains(supportOperatorEntrypoint, "from '../index", 'supporto operatore non reimporta bootstrap index')
assertNotContains(supportOperatorEntrypoint, "import('../index", 'supporto operatore non reimporta dinamicamente bootstrap index')
assertNotContains(reactEntry, "from './index", 'reactEntry non importa bootstrap index')
assertContains(reactEntry, 'function resolveDefaultComponent', 'reactEntry risolve il componente senza default export fragile')
assertContains(reactEntry, 'record.default ?? record.A', 'reactEntry tollera export minificati dal bundle')
assertContains(mainEntrypoint, 'const moduleUrl = new URL(import.meta.url)', 'entrypoint React legge la URL reale del modulo')
assertContains(mainEntrypoint, "moduleUrl.searchParams.has('v')", 'entrypoint React parte solo se caricato dalla shell versionata')
assertContains(mainEntrypoint, "moduleUrl.searchParams.has('iu_boot_retry')", 'entrypoint React parte anche dal retry anti-cache')
assertContains(mainEntrypoint, 'window.__IUSENTRA_INLINE_REACT_ENTRY__ === true', 'entrypoint React parte quando la shell lo carica inline')
assertContains(mainEntrypoint, 'if (shouldRunBootstrap)', 'entrypoint React non riesegue il bootstrap quando importato come helper Vite')
assertContains(mainEntrypoint, 'document.documentElement.dataset.iusentraEntryRuntime', 'entrypoint React registra gli errori runtime del bootstrap')
assertContains(reactShellBlueprint, 'def _global_manifest_css', 'shell React include CSS globale prodotto da Vite')
assertContains(reactShellBlueprint, 'manifest.get("style.css")', 'shell React aggancia style.css quando cssCodeSplit=false')
assertContains(visualLoadAudit, 'sequenza_header_non_primo', 'visual audit blocca pagine con contenuto sopra al titolo')
assertContains(visualLoadAudit, 'builder_preset_attivo', 'visual audit verifica che il builder resti fuori dal preset')
assertContains(visualLoadAudit, 'dettaglio_fascicolo_preset_attivo', 'visual audit verifica che i dettagli fascicolo restino fuori dal preset')
assertContains(visualLoadAudit, "['Dettaglio Fascicolo DC5BF1DB', '/fascicoli/DC5BF1DB']", 'visual audit include dettaglio fascicolo personalizzato')
assertContains(visualLoadAudit, 'support_rail_card_troppo_stretta', 'visual audit blocca rail spezzati in micro-card')
assertContains(visualLoadAudit, 'agenda_settimana_incompleta', 'visual audit blocca Agenda settimana desktop incompleta')
assertContains(visualLoadAudit, 'agenda_supporto_non_verticale', 'visual audit blocca supporto Agenda in colonne strette')
assertContains(visualLoadAudit, 'email_preview_troppo_stretta', 'visual audit blocca split email incoerenti')
assertContains(visualLoadAudit, 'header_preset_scuro', 'visual audit blocca hero/header fuori preset')
assertContains(visualLoadAudit, "['Documenti', '/documenti']", 'visual audit include Documenti')
assertContains(visualLoadAudit, "['Tribunali / PEC', '/tribunali']", 'visual audit include Tribunali')
assertContains(visualLoadAudit, "['Sito Studio Builder', '/sito-studio/builder']", 'visual audit include il builder escluso')
assertContains(visualLoadAudit, "name: 'tablet', width: 1024", 'visual audit copre il viewport tablet richiesto')
assertContains(iusentraDesignSystemCss, 'order: 10', 'CSS preset mette header prima')
assertContains(iusentraDesignSystemCss, 'order: 30', 'CSS preset mette azioni principali prima dei filtri')
assertContains(iusentraDesignSystemCss, 'order: 40', 'CSS preset mette filtri dopo le azioni')
assertContains(iusentraDesignSystemCss, 'order: 70', 'CSS preset mette paginazione dopo il contenuto')
assertContains(iusentraDesignSystemCss, 'order: 80', 'CSS preset mette supporto dopo il footer nel flusso')
assertContains(iusentraDesignSystemCss, '--iusentra-route-rail-height', 'CSS preset usa altezza rail di rotta')
assertContains(iusentraDesignSystemCss, '.iusentra-data-surface--fill', 'CSS preset fa crescere DataSurface')
assertContains(iusentraDesignSystemCss, 'margin-top: auto', 'CSS preset ancora la paginazione in basso')
assertContains(iusentraDesignSystemCss, '.iusentra-preset-active .iu-panel', 'CSS preset normalizza pannelli globali')

assertContains(app, '/global-search', 'nav ricerca studio')
assertContains(app, "const isFascicoloDetailViewPage = /^\\/fascicoli\\/(?!nuovo$|archivio$|importa$)[^/]+$/.test(routeKey)", 'preset globale esclude tutte le visualizzazioni dettaglio fascicolo con pattern stretto')
assertContains(app, 'const isPresetExcludedPage = isSitoStudioBuilderPage || isFascicoloDetailViewPage', 'preset globale esclude solo builder e dettagli fascicolo')
assertContains(app, "isPresetExcludedPage?'excluded':'active'", 'shell React usa esclusione preset centralizzata')
assertContains(app, 'IusentraRoutePresetFrame routeKey={routeKey} enabled={!isPresetExcludedPage}', 'App avvolge le rotte React nel frame preset quando consentito')
assertContains(app, 'iusentra-preset-active', 'shell React applica preset globale')
assertContains(app, 'iusentra-preset-excluded', 'shell React conserva grafica builder esclusa')
assertContains(app, '/agenda', 'nav agenda')
assertContains(app, 'AgendaImportPage', 'route import agenda react')
assertContains(app, '/agenda/nuovo', 'nav nuovo appuntamento')
assertContains(app, '/workspace-intelligente', 'nav regia operativa')
assertContains(app, "/email/", 'nav email pec')
assertContains(app, "/notifiche-legali", 'nav notifiche legali')
assertContains(app, "/messaggi", 'nav messaggi')
assertContains(app, "/messaggi/nuovo", 'nav nuovo messaggio')
assertContains(app, "/scadenziario", 'nav scadenziario')
assertContains(app, "/scadenziario/nuova", 'nav nuova scadenza')
assertContains(app, "/telematico", 'nav telematico')
assertContains(app, "CartellaClientePage", 'route cartella cliente')
assertContains(app, "ScadenziarioPage", 'route scadenziario')
assertContains(app, "NuovaScadenzaPage", 'route nuova scadenza')
assertContains(app, "TimesheetPage", 'route timesheet react')
assertContains(app, "ProfiloPage", 'route profilo react')
assertContains(app, "CartelleCondivisePage", 'route cartelle condivise react')
assertContains(app, "WizardProStepPage", 'route step wizard pro react')
assertContains(app, "WizardProCompletePage", 'route completo wizard pro react')
assertContains(app, "TelematicoPage", 'route telematico')
assertContains(app, "NotificheLegaliPage", 'route notifiche legali react')
assertContains(app, "StudioModulePage", 'route blocco finale studio')
assertContains(app, "isStudioModulePage?<StudioModulePage/>", 'render blocco finale studio')
assertContains(app, "AdminDatabasePage", 'route database amministrativo')
assertContains(app, "isAdminDatabasePage?<AdminDatabasePage/>", 'render database amministrativo')
assertContains(app, "StatistichePage", 'route statistiche react')
assertContains(app, "AuditPage", 'route audit react')
assertContains(app, "UtentiPage", 'route utenti react')
assertContains(app, "ProfiliPage", 'route profili react')
assertContains(app, "BackupPage", 'route backup react')
assertContains(app, "SitoStudioPage", 'route sito studio react')
assertContains(app, "StudioPage", 'route studio react')
assertContains(app, "AmministrazionePage", 'route amministrazione react')
assertContains(app, "FatturazionePage", 'route fatturazione react')
assertContains(app, "IncassiPagamentiPage", 'route incassi pagamenti react')
assertContains(app, "PreventiviPage", 'route preventivi react')
assertContains(app, "PreventivoWizardPage", 'route preventivo guidato react')
assertContains(app, "CompensiForensiPage", 'route compensi forensi react')
assertContains(app, "TariffarioPage", 'route tariffario react')
assertContains(app, "TemplateAttiPage", 'route template atti react')
assertContains(app, "RedazioneAttiPage", 'route redazione atti react')
assertContains(app, "isStatistichePage", 'detection statistiche react')
assertContains(app, "isAuditPage", 'detection audit react')
assertContains(app, "isRegistroAttivitaPage", 'detection registro attivita react')
assertContains(app, "isUtentiPage", 'detection utenti react')
assertContains(app, "isProfiliPage", 'detection profili react')
assertContains(app, "isBackupPage", 'detection backup react')
assertContains(app, "isSitoStudioPage", 'detection sito studio react')
assertContains(app, "isStudioPage", 'detection studio react')
assertContains(app, "isAmministrazionePage", 'detection amministrazione react')
assertContains(app, "isFatturazionePage", 'detection fatturazione react')
assertContains(app, "isIncassiPagamentiPage", 'detection incassi pagamenti react')
assertContains(app, "isPreventiviPage", 'detection preventivi react')
assertContains(app, "isPreventivoWizardPage", 'detection preventivo guidato react')
assertContains(app, "isCompensiForensiPage", 'detection compensi forensi react')
assertContains(app, "isTariffarioPage", 'detection tariffario react')
assertContains(app, "isTemplateAttiPage", 'detection template atti react')
assertContains(app, "isRedazioneAttiPage", 'detection redazione atti react')
assertContains(app, "isStatistichePage?<StatistichePage/>", 'render statistiche prima dello studio module')
assertContains(app, "isAuditPage||isRegistroAttivitaPage?<AuditPage/>", 'render audit e registro attivita')
assertContains(app, "isUtentiPage?<UtentiPage/>", 'render utenti prima dello studio module')
assertContains(app, "isProfiliPage?<ProfiliPage/>", 'render profili prima dello studio module')
assertContains(app, "isBackupPage?<BackupPage/>", 'render backup prima dello studio module')
assertContains(app, "isSitoStudioPage?<SitoStudioPage/>", 'render sito studio prima dello studio module')
assertContains(app, "isStudioPage?<StudioPage/>", 'render studio prima dello studio module')
assertContains(app, "isAmministrazionePage?<AmministrazionePage/>", 'render amministrazione prima dello studio module')
assertContains(app, "isNotificheLegaliPage?<NotificheLegaliPage/>", 'render notifiche legali prima delle email')
assertContains(app, "isFatturazionePage?<FatturazionePage/>", 'render fatturazione prima dello studio module')
assertContains(app, "isIncassiPagamentiPage?<IncassiPagamentiPage/>", 'render incassi prima dello studio module')
assertContains(app, "isPreventivoWizardPage?<PreventivoWizardPage/>", 'render preventivo guidato prima della lista preventivi')
assertContains(app, "isPreventiviPage?<PreventiviPage/>", 'render preventivi prima dello studio module')
assertContains(app, "isCompensiForensiPage?<CompensiForensiPage/>", 'render compensi prima dello studio module')
assertContains(app, "isTariffarioPage?<TariffarioPage/>", 'render tariffario prima dello studio module')
assertContains(app, "isTemplateAttiPage?<TemplateAttiPage/>", 'render template atti prima dello studio module')
assertContains(app, "isRedazioneAttiPage?<RedazioneAttiPage/>", 'render redazione atti prima dello studio module')
assertContains(statistiche, 'getStatistichePage', 'StatistichePage usa getStatistichePage')
assertContains(auditPage, 'getAuditPage', 'AuditPage usa getAuditPage')
assertContains(utentiPage, 'getUtentiPage', 'UtentiPage usa getUtentiPage')
assertContains(profiliPage, 'getProfiliPage', 'ProfiliPage usa getProfiliPage')
assertContains(backupPage, 'ImpostazioniPage', 'BackupPage rimanda alla scheda Impostazioni')
assertContains(backupSettingsPanel, 'createBackup', 'scheda Backup crea copie via client JSON')
assertContains(backupSettingsPanel, 'verifyBackupIntegrity', 'scheda Backup verifica copie via client JSON')
assertContains(calendarSettingsPanel, 'createCalendarProfile', 'scheda Calendari crea profili')
assertContains(calendarSettingsPanel, 'regenerateCalendarLinks', 'scheda Calendari rigenera link riservati')
assertContains(sitoStudioPage, 'getSitoStudioPage', 'SitoStudioPage usa getSitoStudioPage')
assertContains(sitoStudioPage, 'getSitoStudioContattiPage', 'SitoStudioPage usa getSitoStudioContattiPage')
assertContains(notificheLegali, 'Notifica ex L. 53/1994', 'NotificheLegaliPage separa notifica legale')
assertNotContains(notificheLegali, 'Deposito prova notifica', 'NotificheLegaliPage senza prova deposito')
assertContains(notificheLegali, 'Comunica al cliente', 'NotificheLegaliPage separa comunicazione cliente')
assertContains(notificheLegali, 'Anteprima modello relata', 'NotificheLegaliPage mostra anteprima modelli relata')
assertContains(notificheLegali, 'Anteprima compilata', 'NotificheLegaliPage mostra relata compilata')
assertContains(notificheLegali, 'Modifica bozza relata', 'NotificheLegaliPage consente bozza relata modificabile')
assertContains(notificheLegali, 'Salva bozza per questa notifica', 'NotificheLegaliPage salva bozza distinta dal modello')
assertContains(notificheLegali, 'Modelli comunicazione cliente', 'NotificheLegaliPage separa modelli comunicazione cliente')
assertContains(notificheLegali, 'Nuovo modello su misura', 'NotificheLegaliPage consente nuovi modelli relata')
assertContains(notificheLegali, 'Campi automatici disponibili', 'NotificheLegaliPage espone campi IUSENTRA inseribili')
assertNotContains(notificheLegali, 'Compilazione da pratica IUSENTRA', 'NotificheLegaliPage senza blocco deposito precompilato')
assertContains(notificheLegali, 'Compilazione informativa da IUSENTRA', 'Comunicazione cliente precompilata da pratica')
assertContains(notificheLegali, 'data.mandatorySubject', 'NotificheLegaliPage blocca oggetto L53 via payload')
assertNotContains(notificheLegali, 'Ricevuta di consegna completa', 'NotificheLegaliPage senza ricevuta successiva all invio')
assertContains(notificheLegali, 'Relata firmata', 'NotificheLegaliPage presidia relata firmata')
assertContains(notificheLegaliData, 'saveLegalRelataTemplate', 'NotificheLegaliData salva modelli relata personalizzati')
assertContains(notificheLegaliData, 'previewLegalRelata', 'NotificheLegaliData anteprima relata compilata')
assertContains(notificheLegaliData, 'saveLegalRelataDraft', 'NotificheLegaliData salva bozze relata')
assertContains(notificheLegaliData, 'modelliComunicazioneCliente', 'NotificheLegaliData normalizza modelli cliente separati')
assertContains(notificheLegaliData, 'campiDisponibili', 'NotificheLegaliData normalizza campi automatici')
assertContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/notifica', 'NotificheLegaliData endpoint notifica')
assertContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/anteprima-relata', 'NotificheLegaliData endpoint anteprima relata')
assertContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/bozze-relata', 'NotificheLegaliData endpoint bozze relata')
assertContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/comunicazione-cliente', 'NotificheLegaliData endpoint comunicazione cliente')
assertNotContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/prova-deposito', 'NotificheLegaliData senza endpoint prova deposito')
assertContains(notificheLegaliData, '/api/v1/ui/notifiche-legali/modelli-relata', 'NotificheLegaliData endpoint modelli relata')
assertContains(notificheLegaliBridge, 'LEGAL_NOTIFICATION_SUBJECT', 'bridge notifiche legali oggetto obbligatorio')
assertNotContains(notificheLegaliBridge, 'depositProofWithOriginalReceipts', 'bridge notifiche legali senza prova deposito')
assertContains(apiBridge, '@api_v1_react.get("/notifiche-legali")', 'API notifiche legali payload React')
assertContains(apiBridge, '@api_v1_react.post("/notifiche-legali/notifica")', 'API notifiche legali notifica')
assertContains(apiBridge, '@api_v1_react.post("/notifiche-legali/anteprima-relata")', 'API notifiche legali anteprima relata')
assertContains(apiBridge, '@api_v1_react.post("/notifiche-legali/bozze-relata")', 'API notifiche legali bozze relata')
assertContains(apiBridge, '@api_v1_react.post("/notifiche-legali/comunicazione-cliente")', 'API notifiche legali comunicazione cliente')
assertNotContains(apiBridge, '@api_v1_react.post("/notifiche-legali/prova-deposito")', 'API notifiche legali senza prova deposito')
assertContains(apiBridge, '@api_v1_react.post("/notifiche-legali/modelli-relata")', 'API notifiche legali salva modelli relata')
assertContains(studioPage, 'getStudioPage', 'StudioPage usa getStudioPage')
assertContains(amministrazionePage, 'getAmministrazionePage', 'AmministrazionePage usa getAmministrazionePage')
assertContains(fatturazionePage, 'getFatturazionePage', 'FatturazionePage usa getFatturazionePage')
assertContains(fatturazionePage, 'getNuovaFatturaPage', 'FatturazionePage usa getNuovaFatturaPage')
assertContains(incassiPagamentiPage, 'getIncassiPagamentiPage', 'IncassiPagamentiPage usa getIncassiPagamentiPage')
assertContains(preventiviPage, 'getPreventiviPage', 'PreventiviPage usa getPreventiviPage')
assertContains(preventiviPage, 'getNuovoPreventivoPage', 'PreventiviPage usa getNuovoPreventivoPage')
assertContains(preventiviPage, 'getNuovoConferimentoPage', 'PreventiviPage usa getNuovoConferimentoPage')
assertContains(preventivoWizardPage, 'getPreventivoWizardPage', 'PreventivoWizardPage usa getPreventivoWizardPage')
assertContains(preventivoWizardPage, 'runPreventivoWizardCalculation', 'PreventivoWizardPage usa calcolo wizard reale')
assertContains(preventivoWizardPage, 'createPreventivoWizard', 'PreventivoWizardPage usa creazione wizard reale')
assertContains(preventivoWizardPage, 'CodiceOggettoPstSelect', 'PreventivoWizardPage seleziona codice oggetto PST governato')
assertContains(preventivoWizardPage, 'CodiceOggettoPstSearch', 'PreventivoWizardPage usa ricerca rapida CodiceOggetto PST')
assertContains(preventivoWizardPage, 'codiceOggettoPstSource', 'PreventivoWizardPage usa fonte ufficiale del CodiceOggetto')
assertContains(preventivoWizardPage, 'codice_oggetto_pst: codiceOggettoPst', 'PreventivoWizardPage invia codice oggetto PST')
assertContains(preventivoWizardData, 'codiceOggettoPst', 'preventivoWizardData normalizza codice oggetto da fascicolo')
assertContains(preventivoWizardPage, 'Cliente e contesto', 'PreventivoWizardPage espone step cliente')
assertContains(preventivoWizardPage, 'Tipologia e motore preventivo', 'PreventivoWizardPage espone step tipologia')
assertContains(preventivoWizardPage, 'Compenso base e fasi', 'PreventivoWizardPage espone step calcolo')
assertContains(preventivoWizardPage, 'Bozza del preventivo', 'PreventivoWizardPage espone step bozza')
assertContains(preventivoWizardPage, 'practiceMatchesFilters', 'PreventivoWizardPage filtri pratica coerenti')
assertContains(preventivoWizardPage, 'Azzera filtri visibili', 'PreventivoWizardPage recupero filtri visibili incoerenti')
assertContains(preventivoWizardPage, 'Aggiungi voce area pratica', 'PreventivoWizardPage aggiunta voce area pratica')
assertContains(preventivoWizardPage, 'iu-pwiz-added-practices', 'PreventivoWizardPage riepilogo voci area pratica aggiunte')
assertContains(preventivoWizardPage, 'Il cliente ha accettato il preventivo', 'PreventivoWizardPage richiede accettazione prima del conferimento')
assertContains(preventivoWizardPage, 'preventivo_accettato', 'PreventivoWizardPage invia stato accettazione preventivo')
assertContains(preventivoWizardPage, 'quando la tabella ministeriale espone solo un importo unico', 'PreventivoWizardPage spiega il riparto operativo del compenso unico')
assertContains(preventivoWizardPage, 'compenso_unico: phases.includes', 'PreventivoWizardPage lascia decidere all avvocato il flag compenso unico')
assertNotContains(preventivoWizardPage, 'CLASSIFICAZIONE OPERATIVA', 'PreventivoWizardPage classificazione operativa silenziosa')
assertNotContains(preventivoWizardPage, 'Tassonomia tecnica di supporto', 'PreventivoWizardPage tassonomia tecnica silenziosa')
assertContains(preventivoWizardPage, 'iu-pwiz-action-label-short', 'PreventivoWizardPage CTA footer compatta')
assertContains(preventivoWizardCss, "grid-template-areas: 'sidebar main'", 'PreventivoWizardPage riepilogo a sinistra')
assertContains(preventivoWizardCss, '.iu-pwiz-money-grid > div', 'PreventivoWizardPage riepilogo economico affiancato')
assertContains(apiBridge, 'conferimento_richiesto_senza_accettazione', 'PreventivoWizardPage blocca conferimento senza accettazione')
assertContains(apiBridge, 'codice_oggetto_pst_non_valido', 'PreventivoWizardPage rifiuta codice oggetto non ufficiale')
assertContains(preventivoWizardBridge, 'codice_oggetto_pst_payload', 'bridge wizard preventivo propaga codice oggetto ufficiale')
assertNotContains(preventivoWizardBridge, 'Il calcolo economico resta nel motore preventivo Python.', 'PreventivoWizardPage senza avviso motore backend visibile')
assertNotContains(preventivoWizardBridge, 'La vista tecnica storica resta disponibile con ?_legacy=1.', 'PreventivoWizardPage senza avviso legacy visibile')
assertContains(compensiForensiPage, 'getCompensiForensiPage', 'CompensiForensiPage usa getCompensiForensiPage')
assertContains(tariffarioPage, 'getTariffarioPage', 'TariffarioPage usa getTariffarioPage')
assertContains(templateAttiPage, 'getTemplateAttiPage', 'TemplateAttiPage usa getTemplateAttiPage')
assertContains(templateAttiPage, 'getTemplateAttiCatalogoPage', 'TemplateAttiPage usa getTemplateAttiCatalogoPage')
assertContains(redazioneAttiPage, 'getRedazioneAttiPage', 'RedazioneAttiPage usa getRedazioneAttiPage')
assertNotContains(utentiPage, 'LegacyPostForm', 'UtentiPage non usa LegacyPostForm nel flusso principale')
assertContains(utentiData, 'apiPostJson<unknown>', 'utentiData usa apiPostJson per le azioni utenti')
assertContains(utentiPage, 'updateUtenteStatus', 'UtentiPage aggiorna stato via data client')
assertContains(utentiPage, 'updateUtenteRole', 'UtentiPage aggiorna ruolo via data client')
assertContains(utentiPage, 'resetUtentePassword', 'UtentiPage resetta credenziale via data client')
assertContains(utentiPage, 'updateUtenteProfile', 'UtentiPage aggiorna profilo via data client')
assertContains(utentiPage, 'Operazione completata', 'UtentiPage gestisce success')
assertContains(utentiPage, 'Controlla i dati', 'UtentiPage gestisce errori validazione')
assertContains(utentiPage, 'Permesso negato', 'UtentiPage gestisce errore permesso')
assertContains(utentiPage, 'Errore di rete', 'UtentiPage gestisce errore server')
assertContains(utentiPage, 'passwordRef', 'UtentiPage non conserva password nello stato React')
assertNotContains(utentiPage, 'localStorage', 'UtentiPage non usa localStorage')
assertNotContains(utentiPage, 'sessionStorage', 'UtentiPage non usa sessionStorage')
assertNotContains(profiliPage, 'LegacyPostForm', 'ProfiliPage non usa LegacyPostForm nel flusso principale')
assertContains(profiliPage, 'saveProfiliPermissions', 'ProfiliPage salva profili via JSON')
assertNotContains(backupPage, 'LegacyPostForm', 'BackupPage non usa LegacyPostForm nel flusso principale')
assertContains(backupSettingsPanel, 'createBackup', 'scheda Backup crea backup via data client JSON')
assertContains(backupSettingsPanel, 'verifyBackupIntegrity', 'scheda Backup verifica integrita via data client JSON')
assertNotContains(sitoStudioPage, 'LegacyPostForm', 'SitoStudioPage non usa LegacyPostForm nel flusso principale')
assertContains(sitoStudioData, 'apiPostJson', 'sitoStudioData usa apiPostJson per azioni sito supportate')
assertContains(sitoStudioPage, 'linkSitoContatto', 'SitoStudioPage collega contatti via API JSON')
assertNotContains(fatturazionePage, 'LegacyPostForm', 'FatturazionePage non usa LegacyPostForm nel flusso nuova fatturazione')
assertContains(fatturazionePage, 'createFattura', 'FatturazionePage salva nuova parcella via JSON')
assertContains(fatturazionePage, 'saveStatus', 'FatturazionePage gestisce saving/success/error')
assertContains(fatturazionePage, 'Nuova proforma', 'FatturazionePage espone il flusso operativo di creazione proforma')
assertNotContains(fatturazionePage, 'Percorso di recupero', 'FatturazionePage non espone fallback tecnico nella UI')
assertContains(fatturazioneData, 'apiPostJson<CreateFatturaResult>', 'fatturazioneData usa apiPostJson per nuova parcella')
assertContains(fatturazioneBridge, '"writes": "json_api"', 'bridge nuova fatturazione dichiara scrittura JSON')
assertContains(fatturazioneBridge, '"canonical_calculation": "backend"', 'bridge nuova fatturazione dichiara calcolo canonico backend')
assertContains(apiBridge, '@api_v1_react.post("/fatturazione/nuova")', 'endpoint JSON crea nuova parcella')
assertContains(apiBridge, '_puo_scrivere_fatturazione()', 'nuova parcella controlla permesso scrittura fatturazione')
assertNotContains(preventiviPage, 'LegacyPostForm', 'PreventiviPage non usa LegacyPostForm nel flusso principale')
assertContains(preventiviPage, 'createPreventivo', 'PreventiviPage crea preventivo via JSON')
assertContains(preventiviPage, 'createConferimento', 'PreventiviPage crea conferimento via JSON')
assertContains(preventiviPage, 'getPreventivoDetail', 'PreventiviPage legge dettaglio preventivo via JSON')
assertContains(preventiviPage, 'updatePreventivoStatus', 'PreventiviPage aggiorna stato preventivo via JSON')
assertContains(preventiviPage, 'CodiceOggettoPstSearch', 'PreventiviPage seleziona codice oggetto PST con ricerca rapida')
assertContains(preventiviData, 'codice_oggetto_pst', 'payload preventivi/conferimenti porta codice oggetto PST')
assertContains(preventiviBridge, 'codice_oggetto_pst_entry', 'bridge preventivi valida codice oggetto da catalogo')
assertNotContains(preventiviPage, 'Percorso di recupero', 'PreventiviPage non espone il fallback tecnico nella UI')
assertContains(preventiviData, 'apiPostJson<CreatePreventivoResult>', 'preventiviData usa apiPostJson per nuovo preventivo')
assertContains(preventiviData, 'apiPostJson<CreateConferimentoResult>', 'preventiviData usa apiPostJson per nuovo conferimento')
assertContains(preventiviData, 'apiPostJson<PreventivoMutationResult>', 'preventiviData usa apiPostJson per azioni archivio preventivi')
assertContains(apiBridge, '@api_v1_react.post("/preventivi/nuovo")', 'endpoint JSON crea preventivo')
assertContains(apiBridge, '@api_v1_react.post("/preventivi/conferimento/nuovo")', 'endpoint JSON crea conferimento')
assertContains(apiBridge, '@api_v1_react.get("/preventivi/<id_preventivo>")', 'endpoint JSON dettaglio preventivo')
assertContains(apiBridge, '@api_v1_react.post("/preventivi/<id_preventivo>/stato")', 'endpoint JSON stato preventivo')
assertContains(fatturazionePage, 'getFatturazioneDetail', 'FatturazionePage legge dettaglio archivio via JSON')
assertContains(fatturazionePage, 'updateFatturazioneStatus', 'FatturazionePage aggiorna stato archivio via JSON')
assertContains(fatturazionePage, "if (stato === 'PAGATA') { openDetailTab(record, 'incassi'); return }", 'FatturazionePage richiede il fatto di cassa per lo stato pagato')
assertContains(fatturazionePage, 'InvoiceReceiptsPanel', 'FatturazionePage usa il registro incassi SQL')
assertNotContains(fatturazionePage, 'markFatturazionePaid', 'FatturazionePage non sostituisce la ricevuta con uno stato')
assertContains(fatturazioneData, 'apiPostJson<FatturazioneMutationResult>', 'fatturazioneData usa apiPostJson per azioni archivio')
assertContains(apiBridge, '@api_v1_react.get("/fatturazione/<id_documento>")', 'endpoint JSON dettaglio fatturazione')
assertContains(apiBridge, '@api_v1_react.post("/fatturazione/<id_documento>/stato")', 'endpoint JSON stato fatturazione')
assertNotContains(compensiForensiPage, 'LegacyPostForm', 'CompensiForensiPage senza LegacyPostForm operativo')
assertNotContains(tariffarioPage, 'LegacyPostForm', 'TariffarioPage senza LegacyPostForm operativo')
assertContains(compensiForensiPage, 'calculateCompensiForensi', 'CompensiForensiPage calcola tramite API JSON backend')
assertContains(tariffarioPage, 'calculateTariffario', 'TariffarioPage calcola tramite API JSON backend')
assertContains(compensiForensiData, "apiPostJson<unknown>('/api/v1/ui/compensi-forensi/calcola'", 'compensiForensiData usa apiPostJson per calcolo backend')
assertContains(tariffarioData, "apiPostJson<unknown>('/api/v1/ui/tariffario/calcola'", 'tariffarioData usa apiPostJson per calcolo backend')
assertContains(tariffarioPage, 'RIEPILOGO IN TEMPO REALE', 'TariffarioPage espone riepilogo economico in tempo reale')
assertContains(tariffarioPage, 'iu-tar-summary-sticky', 'TariffarioPage rende sticky il riepilogo economico')
assertContains(tariffarioPage, 'Calcola e aggiorna il quadro', 'TariffarioPage porta il refresh nel riepilogo sticky')
assertContains(tariffarioPage, 'aria-live="polite"', 'TariffarioPage aggiorna il riepilogo senza rumore')
assertNotContains(tariffarioPage, '<StatsGrid', 'TariffarioPage senza KPI tecniche sopra il workspace')
assertNotContains(tariffarioPage, '<WarningList', 'TariffarioPage senza avvisi tecnici bootstrap in pagina')
assertContains(tariffarioCss, '.iu-tar-summary-sticky', 'TariffarioPage CSS sticky dedicato al riepilogo')
if (tariffarioCss.includes('position: sticky;')) {
  assertContains(tariffarioCss, 'position: sticky;', 'TariffarioPage riepilogo segue lo scroll desktop')
} else {
  assertContains(tariffarioPage, "position: 'fixed'", 'TariffarioPage riepilogo flottante segue lo scroll desktop')
}
assertContains(tariffarioCss, '.iu-tar-realtime-head', 'TariffarioPage azioni compatte nel riepilogo')
assertNotContains(tariffarioBridge, 'Creazione preventivo, parcella e flussi fiscali restano sulle route Flask esistenti.', 'Bridge tariffario senza avviso scritture legacy visibile')
assertNotContains(tariffarioBridge, 'Il motore tariffario canonico resta nel backend Python.', 'Bridge tariffario senza avviso motore backend visibile')
assertContains(statisticheData, '/api/v1/ui/statistiche', 'statisticheData usa endpoint statistiche')
assertContains(auditData, '/api/v1/ui/audit', 'auditData usa endpoint audit')
assertContains(auditData, '/api/v1/ui/registro-attivita', 'auditData usa endpoint registro attivita')
assertContains(utentiData, '/api/v1/ui/utenti', 'utentiData usa endpoint utenti')
assertContains(profiliData, '/api/v1/ui/profili', 'profiliData usa endpoint profili')
assertContains(profiliData, 'apiPostJson<SaveProfiliResult>', 'profiliData usa apiPostJson per salvataggio profili')
assertContains(backupData, '/api/v1/ui/backup', 'backupData usa endpoint backup')
assertContains(backupData, 'apiPostJson', 'backupData usa apiPostJson per azioni backup')
assertContains(sitoStudioData, '/api/v1/ui/sito-studio', 'sitoStudioData usa endpoint sito studio')
assertContains(sitoStudioData, '/api/v1/ui/sito-studio/contatti', 'sitoStudioData usa endpoint contatti sito studio')
assertContains(sitoStudioData, '/api/v1/ui/sito-studio/articoli/', 'sitoStudioData usa endpoint modifica articolo sito studio')
assertContains(sitoStudioData, 'saveSitoArticle', 'sitoStudioData salva articoli con richiesta JSON')
assertContains(studioData, '/api/v1/ui/studio', 'studioData usa endpoint studio')
assertContains(amministrazioneData, '/api/v1/ui/amministrazione', 'amministrazioneData usa endpoint amministrazione')
assertContains(fatturazioneData, '/api/v1/ui/fatturazione', 'fatturazioneData usa endpoint fatturazione')
assertContains(fatturazioneData, '/api/v1/ui/fatturazione/nuova', 'fatturazioneData usa endpoint nuova parcella')
assertContains(incassiPagamentiData, '/api/v1/ui/incassi-pagamenti', 'incassiPagamentiData usa endpoint incassi pagamenti')
assertContains(preventiviData, '/api/v1/ui/preventivi', 'preventiviData usa endpoint preventivi')
assertContains(preventiviData, '/api/v1/ui/preventivi/nuovo', 'preventiviData usa endpoint nuovo preventivo')
assertContains(preventiviData, '/api/v1/ui/preventivi/conferimento/nuovo', 'preventiviData usa endpoint nuovo conferimento')
assertContains(preventivoWizardData, '/api/v1/ui/preventivi/wizard', 'preventivoWizardData usa endpoint bootstrap wizard')
assertContains(preventivoWizardData, '/api/v1/ui/preventivi/wizard/calculate', 'preventivoWizardData usa endpoint calcolo wizard')
assertContains(preventivoWizardData, '/api/v1/ui/preventivi/wizard/create', 'preventivoWizardData usa endpoint creazione wizard')
assertContains(compensiForensiData, '/api/v1/ui/compensi-forensi', 'compensiForensiData usa endpoint compensi forensi')
assertContains(tariffarioData, '/api/v1/ui/tariffario', 'tariffarioData usa endpoint tariffario')
assertContains(templateAttiData, '/api/v1/ui/template-atti', 'templateAttiData usa endpoint template atti')
assertContains(templateAttiData, '/api/v1/ui/template-atti/catalogo', 'templateAttiData usa endpoint catalogo template atti')
assertContains(redazioneAttiData, '/api/v1/ui/redazione-atti', 'redazioneAttiData usa endpoint redazione atti')
assertContains(giurisprudenzaData, '/api/v1/ui/giurisprudenza/nuova', 'giurisprudenzaData usa endpoint nuova scheda')
assertContains(giurisprudenzaData, 'apiPostJson', 'giurisprudenzaData salva schede con richiesta JSON')
assertContains(giurisprudenzaPage, 'getGiurisprudenzaCreatePage', 'GiurisprudenzaPage carica nuova scheda React')
assertContains(giurisprudenzaPage, 'createGiurisprudenzaRecord', 'GiurisprudenzaPage salva nuova scheda React')
assertContains(statisticheBridge, '"route_owner": "react_shell"', 'bridge statistiche route_owner react_shell')
assertContains(auditBridge, '"route_owner": "react_shell"', 'bridge audit route_owner react_shell')
assertContains(utentiBridge, '"route_owner": "react_shell"', 'bridge utenti route_owner react_shell')
assertContains(profiliBridge, '"route_owner": "react_shell"', 'bridge profili route_owner react_shell')
assertContains(backupBridge, '"route_owner": "react_shell"', 'bridge backup route_owner react_shell')
assertContains(backupBridge, '"writes": "json_api"', 'bridge backup scritture JSON operative')
assertContains(backupBridge, '"restore_migrated": False', 'bridge backup restore non migrato')
assertContains(sitoStudioBridge, '"route_owner": "react_shell"', 'bridge sito studio route_owner react_shell')
assertContains(fatturazioneBridge, '"route_owner": "react_shell"', 'bridge fatturazione route_owner react_shell')
assertContains(incassiPagamentiBridge, '"route_owner": "react_shell"', 'bridge incassi pagamenti route_owner react_shell')
assertContains(preventiviBridge, '"route_owner": "react_shell"', 'bridge preventivi route_owner react_shell')
assertContains(preventivoWizardBridge, '"route_owner": "react_shell"', 'bridge preventivo guidato route_owner react_shell')
assertContains(preventivoWizardBridge, '"writes": "operational_routes"', 'bridge preventivo guidato scritture operative')
assertContains(preventivoWizardBridge, '"mock_fallback": False', 'bridge preventivo guidato senza mock fallback')
assertContains(preventivoWizardBridge, 'motore_calcola', 'bridge preventivo guidato riusa motore tariffario')
assertContains(compensiForensiBridge, '"route_owner": "react_shell"', 'bridge compensi route_owner react_shell')
assertContains(tariffarioBridge, '"route_owner": "react_shell"', 'bridge tariffario route_owner react_shell')
assertContains(templateAttiBridge, '"route_owner": "react_shell"', 'bridge template atti route_owner react_shell')
assertContains(redazioneAttiBridge, '"route_owner": "react_shell"', 'bridge redazione atti route_owner react_shell')
assertContains(apiBridge, '@api_v1_react.get("/statistiche")', 'endpoint UI statistiche')
assertContains(apiBridge, '@api_v1_react.get("/audit")', 'endpoint UI audit')
assertContains(apiBridge, '@api_v1_react.get("/registro-attivita")', 'endpoint UI registro attivita')
assertContains(apiBridge, '@api_v1_react.get("/utenti")', 'endpoint UI utenti')
assertContains(apiBridge, '@api_v1_react.post("/utenti/nuovo")', 'endpoint UI nuovo utente JSON')
assertContains(apiBridge, 'def utenti_nuovo_crea', 'handler JSON nuovo utente')
assertContains(apiBridge, '_puo_scrivere_utenti()', 'nuovo utente controlla permesso scrittura')
assertContains(apiBridge, 'manager.crea(', 'nuovo utente riusa manager utenti')
assertContains(apiBridge, 'manager.registra_evento(', 'nuovo utente registra audit')
assertNotContains(apiBridge, '"password":', 'API React non restituisce password')
assertContains(apiBridge, '@api_v1_react.get("/profili")', 'endpoint UI profili')
assertContains(apiBridge, '@api_v1_react.post("/profili")', 'endpoint JSON scrittura profili')
assertContains(apiBridge, '@api_v1_react.get("/backup")', 'endpoint UI backup')
assertContains(apiBridge, '@api_v1_react.post("/backup/crea")', 'endpoint JSON crea backup')
assertContains(apiBridge, '@api_v1_react.post("/backup/verifica")', 'endpoint JSON verifica backup')
assertContains(apiBridge, '@api_v1_react.get("/sito-studio")', 'endpoint UI sito studio')
assertContains(apiBridge, '@api_v1_react.get("/sito-studio/contatti")', 'endpoint UI contatti sito studio')
assertContains(apiBridge, '@api_v1_react.get("/sito-studio/articoli/<int:article_id>/modifica")', 'endpoint UI modifica articolo sito studio')
assertContains(apiBridge, '@api_v1_react.post("/sito-studio/articoli/<int:article_id>/modifica")', 'endpoint JSON salva articolo sito studio')
assertContains(apiBridge, '@api_v1_react.get("/studio")', 'endpoint UI studio')
assertContains(apiBridge, '@api_v1_react.get("/amministrazione")', 'endpoint UI amministrazione')
assertContains(apiBridge, '@api_v1_react.get("/fatturazione")', 'endpoint UI fatturazione')
assertContains(apiBridge, '@api_v1_react.get("/fatturazione/nuova")', 'endpoint UI nuova parcella')
assertContains(apiBridge, '@api_v1_react.get("/incassi-pagamenti")', 'endpoint UI incassi pagamenti')
assertContains(apiBridge, '@api_v1_react.get("/preventivi")', 'endpoint UI preventivi')
assertContains(apiBridge, '@api_v1_react.get("/preventivi/nuovo")', 'endpoint UI nuovo preventivo')
assertContains(apiBridge, '@api_v1_react.get("/preventivi/conferimento/nuovo")', 'endpoint UI nuovo conferimento')
assertContains(apiBridge, '@api_v1_react.get("/preventivi/wizard")', 'endpoint UI preventivo guidato')
assertContains(apiBridge, '@api_v1_react.post("/preventivi/wizard/calculate")', 'endpoint calcolo preventivo guidato')
assertContains(apiBridge, '@api_v1_react.post("/preventivi/wizard/create")', 'endpoint creazione preventivo guidato')
assertContains(apiBridge, '@api_v1_react.get("/compensi-forensi")', 'endpoint UI compensi forensi')
assertContains(apiBridge, '@api_v1_react.get("/tariffario")', 'endpoint UI tariffario')
assertContains(apiBridge, '@api_v1_react.get("/template-atti")', 'endpoint UI template atti')
assertContains(apiBridge, '@api_v1_react.get("/template-atti/catalogo")', 'endpoint UI catalogo template atti')
assertContains(apiBridge, '@api_v1_react.get("/redazione-atti")', 'endpoint UI redazione atti')
assertContains(apiBridge, '@api_v1_react.get("/giurisprudenza/nuova")', 'endpoint UI nuova scheda giurisprudenza')
assertContains(apiBridge, '@api_v1_react.post("/giurisprudenza/nuova")', 'endpoint JSON nuova scheda giurisprudenza')
assertContains(apiBridge, 'create_react_giurisprudenza_record', 'endpoint giurisprudenza salva tramite bridge React')
assertContains(apiBridge, '@api_v1_react.get("/impostazioni")', 'endpoint UI impostazioni')
assertContains(apiBridge, '@api_v1_react.get("/impostazioni-studio")', 'endpoint alias UI impostazioni studio')
assertContains(apiBridge, '@api_v1_react.post("/impostazioni/<section>")', 'endpoint salvataggio impostazioni')
assertContains(apiBridge, '@api_v1_react.post("/impostazioni/test/<test_id>")', 'endpoint test impostazioni')
assertContains(apiBridge, '@api_v1_react.get("/impostazioni/ai/status")', 'endpoint stato AI locale impostazioni')
assertContains(apiBridge, '@api_v1_react.post("/impostazioni/ai/bootstrap")', 'endpoint bootstrap AI locale impostazioni')
assertContains(apiBridge, '@api_v1_react.post("/impostazioni/calendari/profili")', 'endpoint profili calendario impostazioni')
assertContains(apiBridge, '@api_v1_react.post("/impostazioni/calendari/rigenera-link")', 'endpoint rigenera link calendario impostazioni')
assertContains(app, 'const ImpostazioniPage = lazy', 'shell carica pagina impostazioni React')
assertContains(app, 'isImpostazioniPage?<ImpostazioniPage/>', 'shell instrada impostazioni React')
assertContains(impostazioniPage, 'SETTINGS_SECTIONS', 'pagina impostazioni ha tab completi')
assertContains(impostazioniPage, 'SettingsSummary', 'pagina impostazioni ha riepilogo operativo')
assertContains(impostazioniForm, 'Eye, EyeOff', 'campi segreti con icona occhio')
assertContains(impostazioniForm, 'Mostra valore inserito', 'toggle visibilita valore digitato')
assertContains(impostazioniActions, 'checkLocalSigner', 'firma digitale verifica Local Signer dal browser')
assertContains(impostazioniLocalSigner, 'token_probe_fresh', 'Local Signer accetta token probe fresco')
assertContains(impostazioniApi, 'iusentra-local-signer://restart', 'Local Signer riavvio via protocollo')
assertContains(impostazioniApi, '/api/v1/ui/impostazioni', 'client impostazioni usa API JSON')
assertNotContains(impostazioniApi, '_legacy=1', 'client impostazioni senza rollback legacy')
assertContains(impostazioniBridge, '"secrets_exposed": False', 'bridge impostazioni dichiara segreti non esposti')
assertContains(impostazioniBridge, '_secret_state(cfg.pec.password)', 'bridge impostazioni redige password PEC')
assertContains(impostazioniBridge, '_secret_state(cfg.whatsapp.callmebot_key)', 'bridge impostazioni redige chiave CallMeBot')
assertContains(impostazioniBridge, '_audit(section)', 'bridge impostazioni registra audit')
assertNotContains(legacyOperationalTuple, '"/statistiche"', 'gate legacy senza statistiche')
assertNotContains(legacyOperationalTuple, '"/audit"', 'gate legacy senza audit')
assertNotContains(legacyOperationalTuple, '"/registro-attivita"', 'gate legacy senza registro attivita')
assertNotContains(legacyOperationalTuple, '"/utenti"', 'gate legacy senza utenti')
assertNotContains(legacyOperationalTuple, '"/profili"', 'gate legacy senza profili')
assertNotContains(legacyOperationalTuple, '"/backup"', 'gate legacy senza backup')
assertNotContains(legacyOperationalTuple, '"/sito-studio"', 'gate legacy senza sito studio')
assertNotContains(legacyOperationalTuple, '"/studio"', 'gate legacy senza studio exact')
assertNotContains(legacyOperationalTuple, '"/amministrazione"', 'gate legacy senza amministrazione exact')
assertNotContains(legacyOperationalTuple, '"/fatturazione"', 'gate legacy senza fatturazione exact')
assertNotContains(legacyOperationalTuple, '"/incassi-pagamenti"', 'gate legacy senza incassi pagamenti exact')
assertNotContains(legacyOperationalTuple, '"/preventivi"', 'gate legacy senza preventivi exact')
assertNotContains(legacyOperationalTuple, '"/compensi-forensi"', 'gate legacy senza compensi forensi exact')
assertNotContains(legacyOperationalTuple, '"/tariffario"', 'gate legacy senza tariffario exact')
assertNotContains(legacyOperationalTuple, '"/template-atti"', 'gate legacy senza template atti exact')
assertNotContains(legacyOperationalTuple, '"/documenti"', 'gate legacy senza documenti exact')
assertNotContains(legacyOperationalTuple, '"/redazione-atti"', 'gate legacy senza redazione atti exact')
assertNotContains(legacyOperationalTuple, '"/impostazioni"', 'gate legacy senza impostazioni full React')
assertNotContains(legacyOperationalTuple, '"/impostazioni-studio"', 'gate legacy senza impostazioni studio full React')
assertNotContains(legacyOperationalTuple, '"/sincronizzazione-calendari"', 'gate legacy senza sincronizzazione calendari exact')
assertContains(legacyOperationalTuple, '"/checklist"', 'gate legacy mantiene checklist')
assertNotContains(legacyOperationalTuple, '"/deposito/checklist"', 'gate legacy senza deposito checklist full React')
assertNotContains(legacyOperationalTuple, '"/strumenti-legali"', 'gate legacy senza strumenti forensi full React')
assertNotContains(legacyOperationalTuple, '"/strumenti-operativi"', 'gate legacy senza strumenti operativi full React')
assertNotContains(legacyOperationalTuple, '"/giurisprudenza"', 'gate legacy senza giurisprudenza exact')
assertNotContains(legacyOperationalTuple, '"/legal-intelligence"', 'gate legacy senza legal intelligence exact')
assertNotContains(legacyOperationalTuple, '"/ricerca-legale"', 'gate legacy senza ricerca legale exact')
assertContains(reactRouteGate, 'lower.startswith("/utenti/") and lower != "/utenti/nuovo"', 'gate protegge nested utenti non migrati')
assertContains(reactRouteGate, 'lower.startswith("/profili/")', 'gate protegge nested profili non migrati')
assertContains(reactRouteGate, 'lower.startswith("/backup/")', 'gate protegge subpath backup legacy')
assertContains(reactRouteGate, '_SITO_STUDIO_REACT_SUBPATHS', 'gate usa allowlist sito studio migrata')
assertContains(reactRouteGate, '"/sito-studio/builder"', 'gate consente builder sito studio React')
assertContains(reactRouteGate, '"/sito-studio/redazione-ai"', 'gate consente redazione AI sito studio React full')
assertContains(reactRouteGate, 'def _sito_studio_react_allowed', 'gate consente modifica articolo sito studio React full per pattern')
assertContains(reactRouteGate, 'lower.startswith("/studio/")', 'gate protegge subpath studio legacy')
assertContains(reactRouteGate, 'lower.startswith("/amministrazione/")', 'gate protegge subpath amministrazione legacy')
assertContains(reactRouteGate, 'lower.startswith("/fatturazione/") and lower != "/fatturazione/nuova"', 'gate protegge subpath fatturazione legacy')
assertContains(reactRouteGate, 'lower.startswith("/incassi-pagamenti/")', 'gate protegge subpath incassi legacy')
assertContains(reactRouteGate, 'lower.startswith("/impostazioni/pagamenti/")', 'gate protegge subpath impostazioni pagamenti')
assertNotContains(reactRouteGate, 'lower == "/impostazioni/pagamenti" or lower.startswith("/impostazioni/pagamenti/")', 'gate non blocca pagamenti exact')
assertContains(reactRouteGate, 'lower.startswith("/impostazioni/calendario/")', 'gate protegge subpath impostazioni calendario')
assertNotContains(reactRouteGate, 'lower == "/impostazioni/calendario" or lower.startswith("/impostazioni/calendario/")', 'gate non blocca calendario exact')
assertNotContains(reactRouteGate, 'lower == "/impostazioni" or lower.startswith("/impostazioni/")', 'gate non blocca impostazioni full React')
assertNotContains(reactRouteGate, 'lower == "/impostazioni-studio" or lower.startswith("/impostazioni-studio/")', 'gate non blocca impostazioni studio full React')
assertContains(reactRouteGate, 'lower.startswith("/sincronizzazione-calendari/")', 'gate protegge subpath sincronizzazione calendari')
assertNotContains(reactRouteGate, 'lower == "/sincronizzazione-calendari" or lower.startswith("/sincronizzazione-calendari/")', 'gate non blocca sincronizzazione calendari exact')
assertContains(reactRouteGate, 'lower.startswith("/preventivi/") and lower not in {', 'gate protegge nested preventivi non migrati')
assertContains(reactRouteGate, '"/preventivi/nuovo"', 'gate consente nuovo preventivo')
assertContains(reactRouteGate, '"/preventivi/wizard"', 'gate consente preventivo guidato react')
assertContains(reactRouteGate, '"/preventivi/conferimento/nuovo"', 'gate consente nuovo conferimento')
assertNotContains(reactRouteGate, 'lower == "/compensi-forensi" or lower.startswith("/compensi-forensi/")', 'gate non blocca exact compensi forensi')
assertNotContains(reactRouteGate, 'lower == "/tariffario" or lower.startswith("/tariffario/")', 'gate non blocca exact tariffario')
assertContains(reactRouteGate, 'lower.startswith("/compensi-forensi/")', 'gate protegge nested compensi forensi')
assertContains(reactRouteGate, 'lower.startswith("/tariffario/")', 'gate protegge nested tariffario')
assertContains(reactRouteGate, 'lower == "/template-atti/nuovo"', 'gate protegge nuovo template atti legacy')
assertContains(reactRouteGate, 'lower.startswith("/template-atti/") and lower != "/template-atti/catalogo"', 'gate protegge nested template atti legacy')
assertContains(reactRouteGate, 'lower.startswith("/redazione-atti/")', 'gate protegge nested redazione atti legacy')
assertContains(reactRouteGate, 'lower == "/checklist" or lower.startswith("/checklist/")', 'gate protegge checklist legacy')
assertContains(reactRouteGate, 'lower.startswith("/deposito/checklist/")', 'gate protegge sottopercorsi deposito checklist legacy')
assertNotContains(reactRouteGate, 'lower == "/deposito/checklist" or lower.startswith("/deposito/checklist/")', 'gate non blocca deposito checklist exact')
assertContains(reactRouteGate, '_REACT_TELEMATICO_ACQUISITION_PATHS', 'gate allowlist acquisizioni telematiche React')
assertContains(reactRouteGate, 'lower in _REACT_TELEMATICO_ACQUISITION_PATHS', 'gate sblocca acquisizioni PDP PAT PTT SIGIT exact')
assertContains(reactRouteGate, 'lower.startswith("/giurisprudenza/") and lower != "/giurisprudenza/nuova"', 'gate protegge nested giurisprudenza legacy')
assertContains(reactRouteGate, 'lower.startswith("/legal-intelligence/") and lower not in {', 'gate protegge nested legal intelligence legacy')
assertContains(reactRouteGate, '"/legal-intelligence/news"', 'gate consente legal intelligence news')
assertContains(reactRouteGate, '"/legal-intelligence/mediazione"', 'gate consente legal intelligence mediazione')
assertContains(reactRouteGate, 'lower.startswith("/ricerca-legale/")', 'gate protegge nested ricerca legale legacy')
assertNotContains(shellLegacyFirstTuple, '"/statistiche"', 'shell legacy-first senza statistiche')
assertNotContains(shellLegacyFirstTuple, '"/audit"', 'shell legacy-first senza audit')
assertNotContains(shellLegacyFirstTuple, '"/registro-attivita"', 'shell legacy-first senza registro attivita')
assertNotContains(shellLegacyFirstTuple, '"/utenti"', 'shell legacy-first senza utenti')
assertNotContains(shellLegacyFirstTuple, '"/profili"', 'shell legacy-first senza profili')
assertNotContains(shellLegacyFirstTuple, '"/backup"', 'shell legacy-first senza backup')
assertNotContains(shellLegacyFirstTuple, '"/sito-studio"', 'shell legacy-first senza sito studio')
assertNotContains(shellLegacyFirstTuple, '"/studio"', 'shell legacy-first senza studio exact')
assertNotContains(shellLegacyFirstTuple, '"/amministrazione"', 'shell legacy-first senza amministrazione exact')
assertNotContains(shellLegacyFirstTuple, '"/fatturazione"', 'shell legacy-first senza fatturazione exact')
assertNotContains(shellLegacyFirstTuple, '"/incassi-pagamenti"', 'shell legacy-first senza incassi exact')
assertNotContains(shellLegacyFirstTuple, '"/preventivi"', 'shell legacy-first senza preventivi exact')
assertNotContains(shellLegacyFirstTuple, '"/compensi-forensi"', 'shell legacy-first senza compensi exact')
assertNotContains(shellLegacyFirstTuple, '"/tariffario"', 'shell legacy-first senza tariffario exact')
assertNotContains(shellLegacyFirstTuple, '"/template-atti"', 'shell legacy-first senza template atti exact')
assertNotContains(shellLegacyFirstTuple, '"/documenti"', 'shell legacy-first senza documenti exact')
assertNotContains(shellLegacyFirstTuple, '"/redazione-atti"', 'shell legacy-first senza redazione atti exact')
assertNotContains(shellLegacyFirstTuple, '"/impostazioni"', 'shell legacy-first senza impostazioni full React')
assertNotContains(shellLegacyFirstTuple, '"/impostazioni-studio"', 'shell legacy-first senza impostazioni studio full React')
assertNotContains(shellLegacyFirstTuple, '"/sincronizzazione-calendari"', 'shell legacy-first senza sincronizzazione calendari exact')
assertNotContains(shellLegacyFirstTuple, '"/deposito/checklist"', 'shell legacy-first senza deposito checklist full React')
assertContains(reactRouteGate, '_REACT_TELEMATICO_ACQUISITION_PATHS', 'shell allowlist acquisizioni telematiche React')
assertContains(reactRouteGate, 'lower in _REACT_TELEMATICO_ACQUISITION_PATHS', 'shell sblocca acquisizioni PDP PAT PTT SIGIT exact')
assertNotContains(shellLegacyFirstTuple, '"/strumenti-legali"', 'shell legacy-first senza strumenti forensi full React')
assertNotContains(shellLegacyFirstTuple, '"/strumenti-operativi"', 'shell legacy-first senza strumenti operativi full React')
assertNotContains(shellLegacyFirstTuple, '"/giurisprudenza"', 'shell legacy-first senza giurisprudenza exact')
assertNotContains(shellLegacyFirstTuple, '"/legal-intelligence"', 'shell legacy-first senza legal intelligence exact')
assertNotContains(shellLegacyFirstTuple, '"/ricerca-legale"', 'shell legacy-first senza ricerca legale exact')
assertContains(reactRouteGate, 'lower.startswith("/utenti/") and lower != "/utenti/nuovo"', 'shell protegge nested utenti non migrati')
assertContains(reactRouteGate, 'lower.startswith("/profili/")', 'shell protegge nested profili non migrati')
assertContains(reactRouteGate, 'lower.startswith("/backup/")', 'shell protegge subpath backup legacy')
assertContains(reactShellBlueprint, '_SITO_STUDIO_REACT_SUBPATHS', 'shell usa allowlist sito studio migrata')
assertContains(reactShellBlueprint, '"/sito-studio/builder"', 'shell consente builder sito studio React')
assertContains(reactShellBlueprint, '"/sito-studio/redazione-ai"', 'shell consente redazione AI sito studio React full')
assertContains(reactShellBlueprint, 'def _sito_studio_react_allowed', 'shell consente modifica articolo sito studio React full per pattern')
assertContains(reactRouteGate, 'lower.startswith("/studio/")', 'shell protegge subpath studio legacy')
assertContains(reactRouteGate, 'lower.startswith("/amministrazione/")', 'shell protegge subpath amministrazione legacy')
assertContains(reactRouteGate, 'lower.startswith("/fatturazione/") and lower != "/fatturazione/nuova"', 'shell protegge subpath fatturazione legacy')
assertContains(reactRouteGate, 'lower.startswith("/incassi-pagamenti/")', 'shell protegge subpath incassi legacy')
assertContains(reactRouteGate, 'lower.startswith("/impostazioni/pagamenti/")', 'shell protegge subpath impostazioni pagamenti')
assertNotContains(reactShellBlueprint, 'lower == "/impostazioni/pagamenti" or lower.startswith("/impostazioni/pagamenti/")', 'shell non blocca pagamenti exact')
assertContains(reactRouteGate, 'lower.startswith("/impostazioni/calendario/")', 'shell protegge subpath impostazioni calendario')
assertNotContains(reactShellBlueprint, 'lower == "/impostazioni/calendario" or lower.startswith("/impostazioni/calendario/")', 'shell non blocca calendario exact')
assertNotContains(reactShellBlueprint, 'lower == "/impostazioni" or lower.startswith("/impostazioni/")', 'shell non blocca impostazioni full React')
assertNotContains(reactShellBlueprint, 'lower == "/impostazioni-studio" or lower.startswith("/impostazioni-studio/")', 'shell non blocca impostazioni studio full React')
assertContains(reactRouteGate, 'lower.startswith("/sincronizzazione-calendari/")', 'shell protegge subpath sincronizzazione calendari')
assertNotContains(reactShellBlueprint, 'lower == "/sincronizzazione-calendari" or lower.startswith("/sincronizzazione-calendari/")', 'shell non blocca sincronizzazione calendari exact')
assertContains(reactRouteGate, 'lower.startswith("/preventivi/") and lower not in {', 'shell protegge nested preventivi non migrati')
assertContains(reactRouteGate, '"/preventivi/wizard"', 'shell consente preventivo guidato react')
assertNotContains(reactShellBlueprint, 'lower == "/compensi-forensi" or lower.startswith("/compensi-forensi/")', 'shell non blocca exact compensi forensi')
assertNotContains(reactShellBlueprint, 'lower == "/tariffario" or lower.startswith("/tariffario/")', 'shell non blocca exact tariffario')
assertContains(reactRouteGate, 'lower.startswith("/compensi-forensi/")', 'shell protegge nested compensi forensi')
assertContains(reactRouteGate, 'lower.startswith("/tariffario/")', 'shell protegge nested tariffario')
assertContains(reactRouteGate, 'lower == "/template-atti/nuovo"', 'shell protegge nuovo template atti legacy')
assertContains(reactRouteGate, 'lower.startswith("/template-atti/") and lower != "/template-atti/catalogo"', 'shell protegge nested template atti legacy')
assertContains(reactRouteGate, 'lower.startswith("/redazione-atti/")', 'shell protegge nested redazione atti legacy')
assertContains(reactRouteGate, 'lower.startswith("/giurisprudenza/") and lower != "/giurisprudenza/nuova"', 'shell protegge nested giurisprudenza legacy')
assertContains(reactRouteGate, 'lower.startswith("/legal-intelligence/") and lower not in {', 'shell protegge nested legal intelligence legacy')
assertContains(reactRouteGate, '"/legal-intelligence/news"', 'shell consente legal intelligence news')
assertContains(reactRouteGate, '"/legal-intelligence/mediazione"', 'shell consente legal intelligence mediazione')
assertContains(reactRouteGate, 'lower.startswith("/ricerca-legale/")', 'shell protegge nested ricerca legale legacy')
for (const [label, source] of [
  ['StatistichePage', statistiche],
  ['AuditPage', auditPage],
  ['UtentiPage', utentiPage],
  ['ProfiliPage', profiliPage],
  ['BackupPage', backupPage],
  ['SitoStudioPage', sitoStudioPage],
  ['StudioPage', studioPage],
  ['AmministrazionePage', amministrazionePage],
  ['FatturazionePage', fatturazionePage],
  ['IncassiPagamentiPage', incassiPagamentiPage],
  ['PreventiviPage', preventiviPage],
  ['CompensiForensiPage', compensiForensiPage],
  ['TariffarioPage', tariffarioPage],
  ['TemplateAttiPage', templateAttiPage],
  ['RedazioneAttiPage', redazioneAttiPage],
]) {
  assertNoBootstrapClass(source, `${label} senza classi Bootstrap`)
  assertNotContains(source, 'href="#"', `${label} senza href placeholder`)
  assertNotContains(source, 'mockResults', `${label} senza mockResults`)
  assertNotContains(source, 'mock_fallback: true', `${label} senza mock fallback true`)
  assertNoFetchPost(source, `${label} senza fetch POST`)
  assertNoPasswordUseState(source, `${label} senza password in useState`)
  assertNoClientStorage(source, `${label} senza storage client per dati amministrativi`)
}
assertNoBootstrapClass(preventivoWizardPage, 'PreventivoWizardPage senza classi Bootstrap')
assertNotContains(preventivoWizardPage, 'href="#"', 'PreventivoWizardPage senza href placeholder')
assertNotContains(preventivoWizardPage, 'mockResults', 'PreventivoWizardPage senza mockResults')
assertNotContains(preventivoWizardPage, 'mock_fallback: true', 'PreventivoWizardPage senza mock fallback true')
assertNotContains(preventivoWizardPage, 'alert(', 'PreventivoWizardPage senza alert')
assertNoFetchPost(preventivoWizardPage, 'PreventivoWizardPage senza fetch POST')
assertNoPasswordUseState(preventivoWizardPage, 'PreventivoWizardPage senza password in useState')
assertNoSensitivePayloadWords(preventivoWizardPage, 'PreventivoWizardPage senza campi riservati')
for (const [label, source] of [
  ['statisticheData', statisticheData],
  ['auditData', auditData],
  ['utentiData', utentiData],
  ['profiliData', profiliData],
  ['backupData', backupData],
  ['sitoStudioData', sitoStudioData],
  ['studioData', studioData],
  ['amministrazioneData', amministrazioneData],
  ['react_statistiche_bridge', statisticheBridge],
  ['react_audit_bridge', auditBridge],
  ['react_utenti_bridge', utentiBridge],
  ['react_profili_bridge', profiliBridge],
  ['react_backup_bridge', backupBridge],
  ['react_sito_studio_bridge', sitoStudioBridge],
  ['react_studio_bridge', studioBridge],
  ['react_amministrazione_bridge', amministrazioneBridge],
  ['react_fatturazione_bridge', fatturazioneBridge],
  ['react_incassi_pagamenti_bridge', incassiPagamentiBridge],
  ['react_preventivi_bridge', preventiviBridge],
  ['react_preventivo_wizard_bridge', preventivoWizardBridge],
  ['react_compensi_forensi_bridge', compensiForensiBridge],
  ['react_tariffario_bridge', tariffarioBridge],
  ['react_template_atti_bridge', templateAttiBridge],
  ['react_redazione_atti_bridge', redazioneAttiBridge],
  ['fatturazioneData', fatturazioneData],
  ['incassiPagamentiData', incassiPagamentiData],
  ['preventiviData', preventiviData],
  ['preventivoWizardData', preventivoWizardData],
  ['preventivoWizardUtils', preventivoWizardUtils],
  ['compensiForensiData', compensiForensiData],
  ['tariffarioData', tariffarioData],
  ['templateAttiData', templateAttiData],
  ['redazioneAttiData', redazioneAttiData],
]) {
  assertNotContains(source, 'mockResults', `${label} senza mockResults`)
  assertNotContains(source, 'mock_fallback: true', `${label} senza mock fallback true`)
}
assertNoFetchPost(utentiData, 'utentiData senza fetch POST')
assertNoFetchPost(profiliData, 'profiliData senza fetch POST')
assertNoFetchPost(backupData, 'backupData senza fetch POST')
assertNoFetchPost(sitoStudioData, 'sitoStudioData senza fetch POST')
assertNoFetchPost(studioData, 'studioData senza fetch POST')
assertNoFetchPost(amministrazioneData, 'amministrazioneData senza fetch POST')
assertNoFetchPost(fatturazionePage, 'FatturazionePage senza fetch POST')
assertNoFetchPost(incassiPagamentiPage, 'IncassiPagamentiPage senza fetch POST')
assertNoFetchPost(preventiviPage, 'PreventiviPage senza fetch POST')
assertNoFetchPost(preventivoWizardPage, 'PreventivoWizardPage senza fetch POST')
assertNoFetchPost(templateAttiPage, 'TemplateAttiPage senza fetch POST')
assertNoFetchPost(redazioneAttiPage, 'RedazioneAttiPage senza fetch POST')
assertNoFetchPost(fatturazioneData, 'fatturazioneData senza fetch POST')
assertNoFetchPost(incassiPagamentiData, 'incassiPagamentiData senza fetch POST')
assertNoFetchPost(preventiviData, 'preventiviData senza fetch POST')
assertNoFetchPost(preventivoWizardData, 'preventivoWizardData senza fetch POST')
assertNoFetchPost(templateAttiData, 'templateAttiData senza fetch POST')
assertNoFetchPost(redazioneAttiData, 'redazioneAttiData senza fetch POST')
for (const [label, source] of [
  ['react_backup_bridge', backupBridge],
  ['react_sito_studio_bridge', sitoStudioBridge],
  ['react_studio_bridge', studioBridge],
  ['react_amministrazione_bridge', amministrazioneBridge],
  ['react_fatturazione_bridge', fatturazioneBridge],
  ['react_incassi_pagamenti_bridge', incassiPagamentiBridge],
  ['react_preventivi_bridge', preventiviBridge],
  ['react_preventivo_wizard_bridge', preventivoWizardBridge],
  ['react_compensi_forensi_bridge', compensiForensiBridge],
  ['react_tariffario_bridge', tariffarioBridge],
  ['react_template_atti_bridge', templateAttiBridge],
  ['react_redazione_atti_bridge', redazioneAttiBridge],
  ['backupData', backupData],
  ['sitoStudioData', sitoStudioData],
  ['studioData', studioData],
  ['amministrazioneData', amministrazioneData],
  ['fatturazioneData', fatturazioneData],
  ['incassiPagamentiData', incassiPagamentiData],
  ['preventiviData', preventiviData],
  ['preventivoWizardData', preventivoWizardData],
  ['preventivoWizardUtils', preventivoWizardUtils],
  ['compensiForensiData', compensiForensiData],
  ['tariffarioData', tariffarioData],
  ['templateAttiData', templateAttiData],
  ['redazioneAttiData', redazioneAttiData],
  ['BackupPage', backupPage],
  ['SitoStudioPage', sitoStudioPage],
  ['StudioPage', studioPage],
  ['AmministrazionePage', amministrazionePage],
  ['FatturazionePage', fatturazionePage],
  ['IncassiPagamentiPage', incassiPagamentiPage],
  ['PreventiviPage', preventiviPage],
  ['CompensiForensiPage', compensiForensiPage],
  ['TariffarioPage', tariffarioPage],
  ['TemplateAttiPage', templateAttiPage],
  ['RedazioneAttiPage', redazioneAttiPage],
]) {
  assertNoSensitivePayloadWords(source, `${label} senza campi riservati`)
  assertNoClientStorage(source, `${label} senza storage client`)
}
for (const source of [backupPage, sitoStudioPage, backupData, sitoStudioData]) {
  assertNotContains(source, 'URL.createObjectURL', 'nessun download gestito con blob React')
  assertNotContains(source, 'response.blob', 'nessun download gestito con blob React')
  assertNotContains(source, 'new Blob', 'nessun download gestito con blob React')
}
const fiscalPreviewLabels = new Set(['FatturazionePage', 'fatturazioneData', 'TariffarioPage', 'tariffarioData'])

for (const [label, source] of [
  ['FatturazionePage', fatturazionePage],
  ['IncassiPagamentiPage', incassiPagamentiPage],
  ['PreventiviPage', preventiviPage],
  ['CompensiForensiPage', compensiForensiPage],
  ['TariffarioPage', tariffarioPage],
  ['fatturazioneData', fatturazioneData],
  ['incassiPagamentiData', incassiPagamentiData],
  ['preventiviData', preventiviData],
  ['compensiForensiData', compensiForensiData],
  ['tariffarioData', tariffarioData],
  ['TemplateAttiPage', templateAttiPage],
  ['RedazioneAttiPage', redazioneAttiPage],
  ['templateAttiData', templateAttiData],
  ['redazioneAttiData', redazioneAttiData],
]) {
  assertNoFetchBlob(source, `${label} senza fetch blob`)
  if (
    !fiscalPreviewLabels.has(label)
    && !label.includes('Template')
    && !label.includes('Redazione')
    && !label.includes('templateAtti')
    && !label.includes('redazioneAtti')
  ) {
    assertNoFiscalLogic(source, `${label} senza calcolo fiscale canonico`)
  }
}
for (const [label, source] of [
  ['PreventiviPage', preventiviPage],
  ['preventiviData', preventiviData],
]) {
  const sourceWithoutBackendContract = source.replaceAll('dm55_calculation', '')
  assertNotContains(sourceWithoutBackendContract, 'calculate', `${label} senza calculate frontend`)
  assertNotContains(sourceWithoutBackendContract, 'DM55', `${label} senza DM55 frontend`)
  assertNotContains(sourceWithoutBackendContract, 'dm55', `${label} senza dm55 frontend`)
  assertNotContains(sourceWithoutBackendContract, 'Math.round', `${label} senza arrotondamenti economici`)
  assertNotContains(sourceWithoutBackendContract, '.toFixed(', `${label} senza formattazioni economiche calcolate`)
}
for (const [label, source] of [
  ['CompensiForensiPage', compensiForensiPage],
  ['TariffarioPage', tariffarioPage],
  ['TemplateAttiPage', templateAttiPage],
  ['RedazioneAttiPage', redazioneAttiPage],
]) {
  assertNotContains(source, 'style={{', `${label} senza inline style`)
  assertNotContains(source, '#', `${label} senza colori hardcoded`)
  assertNotContains(source, 'dangerouslySetInnerHTML', `${label} senza HTML pericoloso`)
  assertNotContains(source, 'contentEditable', `${label} senza editor inline`)
}
for (const [label, source] of [
  ['TemplateAttiPage', templateAttiPage],
  ['RedazioneAttiPage', redazioneAttiPage],
  ['templateAttiData', templateAttiData],
  ['redazioneAttiData', redazioneAttiData],
  ['react_template_atti_bridge', templateAttiBridge],
  ['react_redazione_atti_bridge', redazioneAttiBridge],
]) {
  assertNotContains(source, 'template_raw', `${label} senza template raw`)
  assertNotContains(source, 'document_raw', `${label} senza document raw`)
  assertNotContains(source, 'html_raw', `${label} senza html raw`)
  assertNotContains(source, 'pdf_raw', `${label} senza pdf raw`)
  assertNotContains(source, 'docx_raw', `${label} senza docx raw`)
  assertNotContains(source, 'templateBody', `${label} senza corpo template React`)
  assertNotContains(source, 'templateHtml', `${label} senza HTML template React`)
  assertNotContains(source, 'documentText', `${label} senza testo documento React`)
  assertNotContains(source, 'generatedText', `${label} senza testo generato React`)
  assertNotContains(source, 'promptAI', `${label} senza prompt AI`)
  assertNotContains(source, 'promptLex', `${label} senza prompt Lex`)
  assertNotContains(source, 'generatePdf', `${label} senza produzione PDF`)
  assertNotContains(source, 'generateDocx', `${label} senza produzione DOCX`)
  assertNotContains(source, 'generateAtto', `${label} senza generazione atto`)
  assertNotContains(source, 'OpenAI', `${label} senza chiamate OpenAI`)
  assertNotContains(source, 'ChatCompletion', `${label} senza chat completion`)
}
assertNotContains(utentiBridge, 'password_hash', 'bridge utenti non serializza hash password')
assertNotContains(utentiBridge, 'totp_secret', 'bridge utenti non serializza segreti TOTP')
assertNotContains(utentiBridge, 'reset_token', 'bridge utenti non serializza reset token')
assertContains(app, "DocumentEditorPage", 'route editor documento react')
assertContains(app, "isDocumentEditorPage?<DocumentEditorPage/>", 'render editor documento react')
assertContains(app, "/^\\/fascicoli\\/[^/]+\\/documenti\\/[^/]+\\/editor$/.test(routeKey)", 'match route profonda editor documento')
assertNotContains(fascicoli, 'DocumentiAIPage', 'Documenti AI non visibile come archivio separato nel fascicolo')
assertNotContains(fascicoli, 'id="documenti-ai"', 'nessuna ancora Documenti AI nel dettaglio fascicolo')
assertNotContains(fascicoli, 'href="#documenti-ai"', 'nessuna CTA standard verso Documenti AI')
assertContains(fascicoli, 'Indicizzazione Lex', 'stato indicizzazione Lex integrato nei documenti fascicolo')
assertContains(fascicoli, 'Lex può leggere i documenti del fascicolo.', 'messaggio indice Lex pronto')
assertContains(fascicoli, 'refreshLexIndex', 'azione aggiorna indice Lex')
assertContains(fascicoli, 'retryLexIndexErrors', 'azione riprova errori indice Lex')
assertContains(fascicoliData, 'lexIndexing', 'payload indicizzazione Lex nel dettaglio fascicolo')
assertContains(fascicoliBridge, '"lex_indexing"', 'bridge fascicolo espone indicizzazione Lex')
assertContains(documentiAiPage, 'Presidio documenti', 'stato operativo Documenti AI')
assertContains(documentiAiPage, 'fetchDocumentAIList', 'pagina Documenti AI usa API reali')
assertContains(documentiAiData, '/api/v1/ui/fascicoli/', 'client API Documenti AI')
assertContains(documentiAiData, 'mock_fallback: false', 'contratto mock_fallback=false Documenti AI')
assertContains(documentUploadPanel, 'PDF, DOCX, DOC, TXT, EML', 'upload formati Documenti AI')
assertContains(documentListPanel, 'SHA-256', 'lista mostra hash Documenti AI')
assertContains(documentDetailPanel, 'Versioni', 'dettaglio versioni Documenti AI')
assertContains(documentTextPanel, 'Testo estratto', 'testo estratto Documenti AI')
assertContains(documentSearchPanel, 'Nessun risultato nel documento selezionato.', 'empty state ricerca Documenti AI')
assertContains(documentStatusBadge, 'Pronto', 'badge stato Documenti AI')
assertContains(documentAiEmptyState, 'Nessun documento AI nel fascicolo', 'empty state Documenti AI')
for (const [label, source] of [
  ['DocumentiAIPage', documentiAiPage],
  ['DocumentUploadPanel', documentUploadPanel],
  ['DocumentListPanel', documentListPanel],
  ['DocumentDetailPanel', documentDetailPanel],
  ['DocumentTextPanel', documentTextPanel],
  ['DocumentSearchPanel', documentSearchPanel],
  ['DocumentAIEmptyState', documentAiEmptyState],
]) {
  assertNotContains(source, 'href="#"', `${label} senza href placeholder`)
}
assertContains(app, "readShellBootstrap", 'bootstrap profilo reale shell react')
assertContains(app, "profile.displayName", 'nome profilo reale in sidebar react')
assertContains(app, 'className="iu-sidebar__logout-form" method="post" action={logoutAction}', 'logout react via form POST reale')
assertNotContains(app, '<JsonPostForm action={logoutAction}>', 'logout react non usa submit JSON')
assertContains(app, "findStudioModule(route)", 'contesto lex blocco finale')
assertContains(app, "const OPEN_LEX_WIDGET_HREF = '#lex'", 'cta lex usa widget flottante')
assertNotContains(app, legacyLexContextHref, 'shell react senza link funzionali /lex')
assertNotContains(app, legacyLexHrefAttribute, 'shell react senza pagina lex standalone')
assertNotContains(lexUiSources, legacyLexContextHref, 'sorgenti react/bridge senza pagina lex standalone')
assertNotContains(lexUiSources, legacyLexHrefAttribute, 'sorgenti react/bridge senza href lex standalone')
assertContains(app, "isSearchPage?<RicercaStudioPage", 'route ricerca studio')
assertContains(app, "isNewAppointmentPage||isAppointmentEditPage?<NuovoAppuntamentoPage", 'route nuovo/modifica appuntamento')
assertContains(app, "isAgendaPage?<AgendaPage/>", 'route agenda')
assertContains(app, "isRegiaPage?<ControlloStudioPage/>", 'route Controllo Studio')
assertContains(app, "isEmailPage?<EmailPecPage/>", 'route email pec')
assertContains(app, "isMessagesPage?<MessaggiPage/>", 'route messaggi')
assertContains(app, "isNewMessagePage?<NuovoMessaggioPage/>", 'route nuovo messaggio')
assertContains(app, "isClientFolderPage?<CartellaClientePage/>", 'route cartella cliente')
assertContains(app, "isNewDeadlinePage||isDeadlineEditPage?<NuovaScadenzaPage/>", 'route nuova/modifica scadenza')
assertContains(app, "isScadenziarioPage?<ScadenziarioPage/>", 'route scadenziario')
assertContains(app, "isTimesheetPage?<TimesheetPage/>", 'render timesheet react')
assertContains(app, "isCartelleCondivisePage?<CartelleCondivisePage/>", 'render cartelle condivise react')
assertContains(app, "isWizardProStep?<WizardProStepPage/>", 'render step wizard pro react')
assertContains(app, "isWizardProComplete?<WizardProCompletePage/>", 'render completo wizard pro react')
assertContains(app, "isWizardProDashboard?<WizardProPage/>", 'render dashboard wizard pro react')
assertContains(app, "isTelematicoPage?<TelematicoPage/>", 'route telematico')
assertContains(app, "preparazione-udienza-briefing", 'contesto lex wizard briefing')
assertContains(app, "preparazione-udienza-documenti", 'contesto lex wizard documenti')
assertContains(app, "preparazione-udienza-strategia", 'contesto lex wizard strategia')
assertContains(app, "preparazione-udienza-precheck", 'contesto lex wizard precheck')
assertContains(app, "preparazione-udienza-esito", 'contesto lex wizard esito')
assertContains(app, "preparazione-udienza-riepilogo", 'contesto lex wizard riepilogo')
assertContains(app, "route === '/admin/database'", 'contesto lex database amministrativo')
assertContains(app, 'AppErrorBoundary', 'barriera errore shell react')
assertContains(app, 'openSectionId === section.id', 'nav sezione attiva unica')
assertContains(app, 'onCloseMobile', 'nav drawer mobile')
assertContains(app, 'mobileNavCollapsed', 'nav mobile comprimibile')
assertContains(app, 'iu-mobile__rail', 'nav mobile scorrevole')
assertContains(app, 'aria-controls="iu-mobile-links"', 'nav mobile accessibile')
assertNotContains(app, 'Lex - Assistente Legale', 'nav senza voce Lex separata')
assertNotContains(app, 'Centro operativo di oggi', 'panoramica separata')
assertNotContains(app, 'vista storica', 'copy app-v2 senza vista storica')
assertNotContains(app, 'Avv. Roberto Rossi', 'profilo shell senza dati inventati')
assertNotContains(app, '<span>8</span>', 'badge notifiche senza conteggio inventato')
assertNotContains(app, '2026/004 - N.RG', 'recenti senza fascicolo inventato')
assertContains(app, "TopBar onOpenMenu", 'top bar operativa modulare')
assertNotContains(app, 'Cerca fascicolo, cliente, pratica, scadenza...', 'top bar senza placeholder legacy')
assertContains(dashboardData, 'getDashboard(options: { refresh?: boolean; allowStale?: boolean } = {})', 'dashboard refresh esplicito')
assertContains(dashboardData, "if (options.allowStale === false) query.set('stale', '0')", 'dashboard riallinea il quadro mostrato in attesa')
assertContains(dashboardData, 'DASHBOARD_TRANSIENT_STATUSES.has(res.status)', 'dashboard ritenta 502/503/504 prima di dichiararsi non raggiungibile')
assertContains(dashboardHook, 'if (payload.stale && !options.revalidate)', 'panoramica mostra subito l ultimo quadro valido e lo riallinea')
assertContains(app, 'aggiornamento in corso...', 'panoramica dichiara l ora del quadro in riallineamento')
assertContains(dashboardData, "query.set('refresh', '1')", 'dashboard usa refresh=1 solo esplicito')
assertContains(dashboardData, 'syncDashboardMailboxes', 'sync mailbox panoramica non bloccante')
assertContains(app, 'useDashboardData(!effectiveStandalonePage)', 'panoramica usa lo stato dashboard governato')
assertContains(dashboardHook, 'syncDashboardMailboxes()', 'panoramica avvia sync mailbox dopo primo payload')
assertContains(dashboardHook, "getDashboard({refresh:true})", 'panoramica ricarica cache dopo sync')
assertContains(dashboardHook, "document.visibilityState !== 'visible'", 'auto refresh solo a scheda visibile')
assertContains(dashboardData, "status: 'errore'", 'panoramica dichiara il quadro non raggiungibile')
assertNotContains(dashboardData, "query.set('_ts', String(Date.now()))", 'dashboard senza timestamp anti-cache')
assertNotContains(dashboardData, "cache:'no-store'", 'dashboard senza no-store fetch compatto')
assertNotContains(dashboardData, "cache: 'no-store'", 'dashboard senza no-store fetch')

assertContains(topbar, 'TopBarSearch', 'top bar ricerca modulare')
assertContains(topbar, 'TopBarCreateMenu', 'top bar menu nuovo')
assertContains(topbar, 'TopBarTodayMenu', 'top bar oggi')
assertContains(topbar, 'TopBarNotifications', 'top bar notifiche')
assertContains(topbar, 'TopBarDeadlines', 'top bar scadenze')
assertContains(topbar, 'TopBarRecentItems', 'top bar recenti')
assertContains(topbar, 'TopBarTimeTracker', 'top bar timer')
assertContains(topbarSearch, 'isCommandK', 'shortcut Ctrl K / Cmd K')
assertContains(topbarSearch, 'role="dialog"', 'palette ricerca accessibile')
assertContains(topbarSearch, 'role="listbox"', 'risultati ricerca tastiera')
assertContains(topbarSearch, "event.key === 'ArrowDown'", 'navigazione frecce ricerca')
assertContains(topbarSearch, "event.key === 'Enter'", 'enter apre risultato')
assertContains(topbarCreate, "Nuovo fascicolo", 'azione nuovo fascicolo')
assertContains(topbarCreate, "Nuovo cliente", 'azione nuovo cliente')
assertContains(topbarCreate, "Nuova scadenza", 'azione nuova scadenza')
assertContains(topbarCreate, "Nuova udienza", 'azione nuova udienza')
assertContains(topbarCreate, "Nuova attività", 'azione nuova attività')
assertContains(topbarCreate, "Nuovo documento", 'azione nuovo documento')
assertContains(topbarCreate, "Nuova fattura", 'azione nuova fattura')
assertContains(topbarToday, 'useTodaySummary', 'hook oggi')
assertContains(topbarApi, 'markNotificationRead', 'mark notification read')
assertContains(topbarNotifications, 'markAllRead', 'mark all notifications read')
assertContains(topbarDeadlines, 'useQuickDeadlines', 'hook scadenze rapide')
assertContains(topbarRecent, 'useRecentItems', 'hook recenti')
assertContains(topbarTimer, 'useTimeTracker', 'hook timer top bar')
assertContains(topbarTimer, 'Avvia attività', 'timer start UI')
assertContains(topbarTimer, 'Pausa', 'timer pausa UI')
assertContains(topbarTimer, 'Riprendi', 'timer resume UI')
assertContains(topbarTimer, 'Stop', 'timer stop UI')
assertContains(topbarTimer, 'searchTimerLinks', 'timer: fascicolo e cliente scelti per nome, non per identificativo')
assertContains(topbarTimer, 'Stop e registra', 'timer: lo stop registra il tempo nel timesheet')
assertContains(topbarTimer, 'Scarta senza registrare', 'timer: scarto esplicito del tempo')
assertContains(topbarTimer, 'Registrato oggi', 'timer: ore registrate oggi')
assertContains(topbarApi, '/api/search/global', 'api ricerca top bar')
assertContains(topbarApi, '/api/dashboard/today', 'api oggi top bar')
assertContains(topbarApi, '/api/notifications', 'api notifiche top bar')
assertContains(topbarApi, '/api/deadlines/quick-summary', 'api scadenze top bar')
assertContains(topbarApi, '/api/recent', 'api recenti top bar')
assertContains(topbarApi, '/api/time-tracking/active', 'api timer top bar')
assertContains(topbarTypes, 'GlobalSearchResult', 'tipi ricerca top bar')
assertContains(topbarTypes, 'TimeTrackingTimer', 'tipi timer top bar')

assertNotContains(search, 'mockResults', 'ricerca studio')
assertContains(searchData, '/api/global-search', 'api ricerca studio')
assertContains(searchData, '/api/global-search/stats', 'stats ricerca studio endpoint leggero')
assertContains(searchData, 'reindexStudioSearch', 'reindicizzazione ricerca studio')

assertContains(agenda, 'AgendaPage', 'pagina agenda')
assertContains(agenda, 'FloatingLex', 'lex agenda')
assertContains(agenda, 'createAppointmentHref', 'slot agenda cliccabili')
assertContains(agenda, 'onCreateSlot', 'creazione da slot')
assertContains(agendaRuolo, 'iu-ag-slot', 'slot orari agenda')
assertContains(agendaRuolo, 'iu-ruolo-mese', 'vista mese agenda')
assertContains(agendaRuolo, 'onDropEvent', 'trascinamento agenda verso giorno e ora')
assertContains(agendaScheda, '/api/v1/ui/agenda/lavorazione', 'scheda di lavorazione dell’impegno')
assertContains(agendaScheda, 'confermaHref', 'conferma delle proposte dall’agenda')
assertContains(agenda, '/api/agenda/${encodeURIComponent(event.id)}/sposta', 'drag drop agenda persistente')
assertContains(agenda, 'messageReminderHref', 'automazioni agenda promemoria react')
assertContains(agenda, 'linkedDeadlineHref', 'automazioni agenda scadenza react')
assertContains(agenda, 'action="/timesheet/nuovo"', 'automazione timesheet operativa')
assertContains(agenda, 'iusentra:open-floating-lex', 'automazione lex in pagina')
assertContains(agenda, 'iusentra:lex-context', 'agenda pubblica il contesto lex')
assertContains(agenda, 'caseId: event.matterId', 'lex agenda riceve il fascicolo selezionato')
assertContains(agenda, "contextType: 'fascicolo'", 'lex agenda qualifica il contesto del fascicolo')
assertNotContains(agenda, 'href="/timesheet"', 'agenda senza link timesheet legacy')
assertNotContains(agenda, legacyAgendaLexHref, 'agenda senza link lex legacy')
assertContains(agendaData, '/api/v1/ui/agenda', 'api agenda react')
assertContains(agendaData, 'errore_controllato', 'agenda: errore esplicito della fonte primaria')
assertNotContains(agendaData, "fetchAgendaEndpoint('/api/v1/agenda'", 'agenda senza recupero alternativo che nasconde errori')
assertContains(agendaData, 'moveEventToDay', 'spostamento agenda')
assertContains(agendaData, 'moveEventToDateTime', 'spostamento agenda con orario')
assertContains(agendaData, 'agendaRange', 'range agenda per vista')

assertContains(appointment, 'formAction = isEditMode ? `/agenda/${encodeURIComponent(editId)}/modifica` : \'/agenda/nuovo\'', 'salvataggio appuntamento operativo')
assertContains(appointment, "params.get('ora')", 'precompilazione ora appuntamento')
assertContains(appointment, '/api/clienti', 'autocomplete clienti appuntamento')
assertContains(appointment, "autocomplete: '1'", 'autocomplete clienti payload minimale')
assertContains(appointment, 'safeJson', 'autocomplete clienti robusto su payload non JSON')
assertContains(appointment, 'normaliseClientSuggestion', 'normalizzazione risultati clienti')
assertContains(appointment, 'clientSuggestionsFromPayload', 'supporto wrapper api clienti')
assertContains(appointment, 'firstText', 'estrazione testo difensiva clienti')
assertContains(appointment, 'safeClientMatches', 'render autocomplete clienti sanitizzato')
assertContains(appointment, 'const value = event.currentTarget.value', 'autocomplete cliente senza SyntheticEvent riusato')
assertContains(appointment, "cf_cliente: '',", 'cambio cliente pulisce codice fiscale derivato')
assertContains(appointment, "procedimento: '',", 'cambio cliente pulisce procedimento derivato')
assertContains(appointment, "tribunale: '',", 'cambio cliente pulisce ufficio derivato')
assertContains(appointment, '/api/v1/ui/agenda/nuovo/defaults', 'avvocato responsabile precompilato')
assertContains(appointment, "Array.isArray(payload)", 'supporto array api clienti')
assertContains(appointment, "Array.isArray(payload.data)", 'supporto payload data api clienti')
assertContains(appointment, 'agendaItemsFromPayload', 'normalizzazione agenda per sovrapposizioni')
assertContains(appointment, 'romeInstant(asText(item.data_ora))', 'data agenda difensiva nel fuso italiano')
assertContains(appointment, 'if (itemStart === null) return false', 'data agenda non valida esclusa dalle sovrapposizioni')
assertContains(appointment, 'Cliente senza nome', 'render cliente difensivo')
assertContains(appointment, '/api/agenda?da=', 'controllo sovrapposizioni appuntamento')
assertContains(appointment, 'toUpperCase', 'codice fiscale normalizzato')
assertContains(appointment, 'Contesto appuntamento pronto per Lex', 'contesto appuntamento per lex unico')
assertContains(floatingLex, 'IUSENTRA_LEX_CONTEXT', 'bridge contesto lex globale')
assertContains(floatingLex, 'iusentra:lex-context', 'evento contesto lex globale')
assertContains(floatingLex, 'return null', 'bridge react senza secondo widget lex')
assertContains(widgetJs, 'function buildChatRequestPayload(text)', 'payload chat lex centralizzato')
assertContains(widgetJs, "fetch(widget.dataset.chatUrl || '/api/assistente/chat'", 'widget invia alla rotta chat canonica')
assertContains(widgetJs, 'mode: mode', 'widget conserva mode lex')
assertContains(widgetJs, 'page_section: payload.page_context || mode', 'widget conserva page_section compatibile')
assertContains(widgetJs, "document.addEventListener('click', openFloatingLexFromLegacyLink)", 'intercettazione link legacy lex')
assertContains(widgetJs, "url.origin !== window.location.origin || url.pathname !== '/lex'", 'link lex legacy solo same-origin')
assertContains(widgetJs, "applyLexPageContext(detail, { open: true })", 'click legacy apre widget lex')
assertNotContains(widgetJs, 'sendVia' + 'Companion(text);', 'send non usa companion come risposta finale')

assertContains(email, 'Casella PEC dello studio', 'pagina email pec')
assertContains(email, 'Cartelle PEC', 'tab cartelle pec')
assertContains(email, 'Apri casella', 'azione casella operativa')
assertContains(email, 'Visualizza', 'azione visualizza allegato email senza download')
assertContains(email, 'target="_blank"', 'visualizzazione allegato email in nuova scheda')
assertContains(emailData, '/api/v1/ui/email', 'api email pec')
assertContains(emailData, 'operationalInbox', 'azione inbox operativa')
assertContains(messaggi, 'Nuovo messaggio', 'pagina messaggi')
assertContains(messaggi, 'Alternativa Web', 'canale WhatsApp alternativo')
assertContains(messaggiData, '/api/v1/ui/messaggi', 'api messaggi')
assertContains(messaggiData, 'sendEndpoint', 'endpoint invio operativo')
assertNotContains(email, 'Vista storica', 'email senza copy storico')
assertNotContains(messaggi, 'Vista storica', 'messaggi senza copy storico')
assertNotContains(messaggi, 'Fallback Web', 'messaggi senza fallback visibile')
assertContains(fascicoli, "rawPath.startsWith('/app-v2/fascicoli')", 'routing difensivo dettaglio fascicolo app-v2')
assertContains(fascicoli, "return { kind: 'detail', id: decodeURIComponent(parts[0] || '') }", 'routing dettaglio fascicolo')
assertContains(fascicoli, 'id="presidio-fascicolo"', 'presidio fascicolo unico')
assertContains(fascicoli, 'id="cabina-regia"', 'ancora storica cabina di regia preservata')
assertContains(fascicoli, 'Presidio del deposito', 'titolo presidio unico: dal 10/11/2026 sta nella sezione Deposito telematico')
assertNotContains(fascicoli, 'Presidio del fascicolo', 'nessun secondo titolo del presidio')
assertContains(fascicoli, 'ProceduralProfileConfirmation', 'presidio propone il profilo procedurale senza applicarlo in lettura')
assertContains(fascicoli, "page_state === 'profilo_da_confermare'", 'presidio gestisce la conferma esplicita del profilo')
assertContains(fascicoli, 'Profilo procedurale da confermare', 'proposta procedurale spiegabile')
assertContains(fascicoli, 'Conferma profilo', 'applicazione profilo esplicita e auditabile')
assertContains(fascicoli, 'id="lettura-fascicolo"', 'sezione Lettura del fascicolo presente nel dettaglio')
assertContains(fascicoli, 'LetturaFascicoloPanel', 'lettura del fascicolo servita dal pannello dedicato')
assertContains(fascicoli, 'Conferma tutte le proposte', 'catalogazione con conferma massiva delle proposte')
assertContains(fascicoli, 'conferma-proposte', 'conferma massiva passa dall\'endpoint dedicato')
assertContains(fascicoli, 'Ho letto le prove delle proposte e attesto la conferma', 'conferma massiva richiede attestazione di lettura delle prove')
assertContains(fascicoli, 'Registra bonifico ricevuto', 'controllo economico registra il bonifico ricevuto in un passaggio')
assertContains(fascicoli, 'bonifico-ricevuto', 'registrazione bonifico passa dall\'endpoint dedicato')
assertContains(fascicoli, 'openQualityDestination', 'ogni esito qualità apre il relativo pannello del fascicolo')
assertContains(fascicoli, 'openDetailSectionById(sectionId)', 'l’esito qualità apre anche i pannelli chiusi')
assertContains(fascicoli, 'summary.focus({ preventScroll: true })', 'l’apertura qualità trasferisce il focus al pannello operativo')
assertContains(fascicoli, 'Controlli prioritari', 'presidio riunisce controlli reali prioritari')
assertContains(fascicoli, 'Comunicazioni, PEC e notifica', 'relata e comunicazioni unificate')
assertContains(fascicoli, 'Contesto economico', 'economia e percorso cliente-incasso unificati')
assertContains(fascicoli, 'Eventi tecnici e acquisizioni', 'acquisizioni tecniche separate dalle attività processuali')
assertNotContains(fascicoli, '<FascicoloDecisionWorkspace', 'nessun presidio decisionale duplicato')
assertNotContains(fascicoli, '<OperationalPresidioPanel data={data}', 'presidio operativo non replicato fuori dalla cabina')
assertNotContains(fascicoli, 'className="iu-fas-ai-board"', 'rimozione duplicazione quadro AI fascicolo')
assertNotContains(fascicoli, 'className="iu-fas-smart-board"', 'rimozione duplicazione quadro operativo fascicolo')
assertContains(fascicoli, 'Catalogazione confermata manualmente', 'catalogo espone correzione governata dell’avvocato')
assertContains(fascicoli, 'Acquisisci dal PST', 'documenti portale espongono acquisizione reale')
assertContains(fascicoli, 'Catalogato dal contenuto', 'catalogazione da contenuto distinta dai metadati')
assertContains(fascicoliCss, '.iu-fas-doc-action', 'azioni documentali con icona ed etichetta visibile')
assertContains(fascicoliCss, '.iu-fas-doc-actions.iu-fas-actions>a.iu-fas-doc-action', 'azioni documentali testuali non compresse dal layout icon-only')
assertContains(fascicoliCss, '.iu-fas-catalog__correction', 'form di correzione catalogo accessibile')
assertContains(fascicoli, 'portalDocumentsToAcquire', 'quadro fascicolo separa documenti acquisiti e documenti portale')
assertContains(fascicoli, 'Caricamento quadro fascicolo', 'quadro fascicolo espone stato di caricamento senza dati fittizi')
assertContains(fascicoli, 'Riesegui lettura documentale', 'presidio documenti espone la riesecuzione reale dell’indice')
assertContains(fascicoli, 'Apri fonte', 'presidio documenti apre la fonte collegata nel lettore interno')
assertContains(fascicoli, 'Prepara scadenza', 'presidio documenti precompila la scadenza senza registrarla automaticamente')
assertContains(fascicoli, "if (section === 'scadenze') return ['scadenze', 'documenti']", 'apertura diretta delle udienze carica anche i metadati della fonte')
assertContains(fascicoli, 'Registra attività processuale', 'avanzamento vuoto porta alla registrazione reale di attività')
assertContains(fascicoli, 'Il pacchetto probatorio si scarica dopo il primo evento registrato.', 'audit non propone bundle vuoti')
assertContains(fascicoli, 'iu-fas-quadro-mini__action', 'ogni mini-card del quadro espone un’azione contestuale')
assertContains(fascicoli, 'actionLabel="Apri controlli economici"', 'asse economico del quadro ha un’azione contestuale')
assertContains(fascicoliCss, '.iu-fascicolo-quadro-page .iu-fas-quadro-flow{display:grid!important', 'mini-carte del quadro non vengono compresse da regole generiche')
assertContains(fascicoliCss, '.iu-fascicolo-quadro-page .iu-fas-quadro-quality>span{display:grid!important', 'stati qualità del quadro mantengono badge e testo allineati')
assertContains(fascicoliCss, '.iu-fascicolo-quadro-page .iu-fas-back-top{display:flex!important', 'controllo torna su del quadro mantiene icona centrata')
assertContains(fascicoliCss, '.iu-fascicolo-quadro-page .iu-fas-quadro-axis__action', 'azione asse quadro con focus e target dedicato')
assertContains(fascicoloDocumentPresidio, 'verifica_collegamento_documento', 'documento collegato senza R.G. genera verifica esplicita')
assertContains(fascicoloDocumentPresidio, 'Nessun termine è escluso finché', 'presidio non esclude silenziosamente termini')
assertNotContains(fascicoloDocumentPresidio, 'documento ignorato perché non contiene riferimenti sufficienti', 'presidio non scarta documenti già collegati')
assertContains(fascicoliBridge, 'Lettura documentale non completata', 'bridge espone mancanza di testo come stato aperto')
assertContains(fascicoloOperationalPresidio, 'Confermare la data di comunicazione PEC', 'presidio PEC segnala la data mancante per un termine che dipende dalla comunicazione')
assertContains(fascicoloOperationalPresidio, 'Nessuna comunicazione o ricevuta collegata', 'presidio PEC comunica con stato neutro l’assenza di comunicazioni collegate')
assertNotContains(fascicoloOperationalPresidio, 'Verificare comunicazioni PEC e ricevute', 'presidio PEC non crea verifiche generiche per l’assenza di comunicazioni collegate')
assertContains(fascicoloOperationalPresidio, 'Controllo doppioni completato', 'presidio doppioni attesta il controllo solo dopo la comparazione')
assertContains(fascicoloOperationalPresidio, 'Controllo doppioni non eseguibile', 'presidio doppioni espone il blocco quando manca il perimetro')
assertNotContains(fascicoloOperationalPresidio, 'Nessun doppione rilevato', 'presidio doppioni non usa una certezza generica')
assertContains(fascicoliBridge, 'nessuna_notifica', 'bridge fascicoli distingue l’assenza di notifica dal monitoraggio attivo')
assertContains(fascicoli, 'FascicoloGuardrailsPanel', 'guardrail deposito form fascicolo')
assertContains(fascicoli, 'data.guardrails', 'payload guardrail form fascicolo')
assertContains(fascicoli, 'PraticheCollegateField', 'campo catalogo pratiche collegate nel form fascicolo')
assertContains(fascicoli, 'CodiceOggettoPstSearch', 'form fascicolo usa ricerca rapida CodiceOggetto PST')
assertContains(fascicoli, 'codice_oggetto_pst', 'codice oggetto PST salvato dal form fascicolo')
assertContains(fascicoli, 'fonte_codice_oggetto', 'fonte codice oggetto salvata dal form fascicolo')
assertContains(fascicoli, 'IusentraPageShell', 'Fascicoli usa PageShell del preset globale')
assertContains(fascicoli, 'IusentraMainArea', 'Fascicoli usa MainArea del preset globale')
assertContains(fascicoli, 'IusentraMainSurface', 'Fascicoli usa MainSurface del preset globale')
assertContains(fascicoli, 'IusentraSupportRail', 'Fascicoli usa SupportRail del preset globale')
assertContains(fascicoli, 'IusentraDataSurface', 'Fascicoli usa DataSurface del preset globale')
assertContains(fascicoli, 'IusentraFiltersBar', 'Fascicoli usa FiltersBar del preset globale')
assertContains(fascicoli, 'IusentraContextFilters', 'Fascicoli usa ContextFilters del preset globale')
assertContains(fascicoli, 'iu-fas-context-summary', 'Fascicoli espone sempre il riepilogo del contesto filtri')
assertContains(fascicoli, 'fill', 'Fascicoli fa crescere la DataSurface')
assertContains(fascicoli, 'footer={paginationControls}', 'Fascicoli ancora la paginazione nella DataSurface')
assertContains(fascicoli, 'className="iu-fas-page-size"', 'Fascicoli mantiene Per pagina in alto a destra')
assertContains(fascicoli, 'Precedente', 'Fascicoli espone paginazione precedente')
assertContains(fascicoli, 'Successiva', 'Fascicoli espone paginazione successiva')
assertContains(fascicoli, 'fascicoliListCacheKey', 'Fascicoli conserva cache per cambio pagina rapido')
assertContains(fascicoli, 'pageCacheRef', 'Fascicoli conserva payload pagina gia letti')
assertContains(fascicoli, 'pageRequestsRef', 'Fascicoli evita richieste duplicate durante la paginazione')
assertNotContains(fascicoli, 'onPagePrefetch', 'Fascicoli carica soltanto la pagina richiesta, senza hover/focus')
assertContains(fascicoli, 'Caricamento pagina {pendingPage}...', 'Fascicoli mostra stato visibile quando una pagina non e pronta')
assertNotContains(fascicoli, 'warmEconomicFirstPages', 'Fascicoli non apre la vista economica non richiesta')
assertNotContains(fascicoli, '[2, 3].forEach', 'Fascicoli non anticipa pagine successive prima del click')
assertContains(fascicoli, 'const presidioDue = Number(data.summary.economicAnalysisDue || 0)', 'Fascicoli avvia il presidio automatico solo se ci sono documenti da analizzare')
assertNotContains(fascicoli, 'data.summary.invoicesToIssue || 0) + Number(data.summary.economicAnalysisDue', 'Fascicoli non rilancia il presidio solo per parcelle da emettere')
assertNotContains(fascicoli, 'data.generatedAt, data.summary.economicAnalysisDue', 'Fascicoli non rilancia il presidio a ogni payload generato')
assertContains(fascicoliCss, '.iu-fas-layout.iusentra-main-area', 'CSS Fascicoli applica preset MainArea')
assertContains(fascicoliCss, '.iu-fas-insights.iusentra-support-rail', 'CSS Fascicoli applica preset SupportRail')
assertContains(fascicoliCss, '.iu-fas-table-card.iusentra-data-surface', 'CSS Fascicoli applica preset DataSurface')
assertContains(fascicoliCss, '.iu-fas-page-loading', 'CSS Fascicoli mantiene indicatore pagina in caricamento')
assertContains(fascicoliCss, '.iu-fas-advanced.is-compact', 'CSS Fascicoli mantiene ContextFilters visibile anche chiuso')
assertContains(fascicoliCss, 'grid-template-columns:minmax(0,1fr) minmax(340px,360px)', 'CSS Fascicoli usa rail desktop coerente')
assertContains(fascicoliCss, 'position:sticky', 'CSS Fascicoli mantiene rail desktop allineata')
assertContains(fascicoli, "message !== 'Presidio economico non completato.'", 'Vista economica non mostra il default tecnico del presidio automatico come errore rosso')
assertContains(fascicoli, 'Controllo economico da ricontrollare', 'Vista economica usa messaggio operativo solo per errori specifici del controllo economico')
assertNotContains(fascicoli, "tone: 'danger', message: error instanceof Error ? error.message : 'Presidio economico non completato.'", 'Vista economica evita toast danger generico nel presidio proforma automatico')
assertContains(fascicoliCss, '.iu-fas-toast--warning', 'Vista economica ha stile warning governato per avvisi proforma specifici')
assertContains(praticheCollegateTs, "@iusentra-data/pratiche_collegate_catalog.json", 'catalogo pratiche importato da tabella dati versionata')
assertContains(praticheCollegateTs, "@iusentra-data/cataloghi/codici_oggetto_pst_ui.json", 'catalogo UI CodiceOggetto importato da tabella dati compatta')
assertContains(praticheCollegateTs, 'NUOVO_FASCICOLO_LABELS', 'label apertura nuovo fascicolo centralizzate')
assertContains(praticheCollegateCatalog, '"tipo": "PST_XSD"', 'catalogo pratiche con fonte PST XSD')
assertContains(praticheCollegateCatalog, '"codice": "014001"', 'catalogo pratiche contiene codice PST 014001')
assertContains(codiciOggettoPstCatalog, '"versione": "2026-10-19.pst-xsd-official"', 'catalogo tecnico ufficiale CodiceOggetto allineato agli XSD SICI in esercizio dal 19/10/2026')
assertContains(codiciOggettoPstCatalog, '"zipFonte": "XSD_SICI_20260720.zip"', 'catalogo CodiceOggetto SICID derivato dal pacchetto XSD SICI in esercizio')
assertNotContains(codiciOggettoPstCatalog, 'XSD_SICI_20260116', 'catalogo CodiceOggetto senza riferimenti al pacchetto SICI superato')
assertContains(codiciOggettoPstCatalog, '"codice": "111604"', 'catalogo tecnico ufficiale contiene aggiornamento CodiceOggetto 111604')
assertNotContains(fascicoli, 'const PRATICHE_COLLEGATE = [', 'catalogo pratiche non hardcoded nel componente fascicoli')
assertContains(fascicoliData, 'FascicoloFormGuardrails', 'tipo guardrail form fascicolo')
assertContains(fascicoliData, 'guardrails: guardrails ?', 'normalizzazione guardrail form fascicolo')
assertContains(fascicoliData, 'statusLabel: string', 'stato documento fascicolo normalizzato')
assertContains(fascicoliData, 'statusTone: Tone', 'tono documento fascicolo normalizzato')
assertContains(fascicoliData, 'FascicoliPagination', 'paginazione fascicoli tipizzata')
assertContains(fascicoliData, "query.set('page_size'", 'query page_size fascicoli')
assertContains(fascicoliData, 'getFascicoloDetailSection', 'caricamento lazy sezioni fascicolo')
assertContains(fascicoli, "loadLazySection('regia')", 'regia fascicolo lazy')
assertContains(fascicoli, "const FascicoloDepositoPage = lazy(() => import('./FascicoloDepositoPage')", 'deposito telematico separato dal chunk iniziale fascicoli')
assertContains(fascicoli, "const OfficeDocumentsPanel = lazy(() => import('./OfficeDocumentsPanel')", 'documenti d’ufficio separati dal chunk iniziale fascicoli')
assertContains(fascicoliBridge, 'include_sections', 'payload dettaglio fascicolo con sezioni lazy')
assertContains(fascicoliBridge, '_item_light', 'lista fascicoli item light')
assertContains(fascicoli, 'doc.statusLabel', 'badge documento da payload backend')
assertNotContains(fascicoli, 'className="iu-fas-detail-section" open', 'sezioni dettaglio chiuse di default')
assertContains(fascicoliBridge, '"href": f"/fascicoli/{fid}"', 'link ufficiale dettaglio fascicolo')
assertContains(fascicoliBridge, '"editHref": f"/fascicoli/{fid}/modifica"', 'link ufficiale modifica fascicolo')
assertContains(fascicoliBridge, '_lead_lawyer_label', 'referente studio normalizzato')
assertContains(fascicoliBridge, '_next_hearing_value', 'udienza dettaglio normalizzata')
assertContains(fascicoliBridge, '_closure_date_value', 'chiusura dettaglio normalizzata')
assertContains(fascicoliBridge, '_italian_dates_in_text', 'normalizzazione date italiane nei testi fascicolo')
assertContains(fascicoliBridge, 'statusLabel": "Da acquisire"', 'documenti portale non scaricati marcati da acquisire')
assertContains(fascicoliBridge, '_new_fascicolo_guardrails', 'guardrail backend form fascicolo')
assertContains(fascicoliBridge, '_deposit_channel_for_type', 'mappatura canali deposito form fascicolo')
assertContains(fascicoliBridge, '_source_practice_prefill', 'preventivi e conferimenti precompilano apertura fascicolo')
assertContains(fascicoliBridge, 'codiceOggettoPst', 'codice oggetto PST propagato al form fascicolo')
assertNotContains(fascicoliBridge, '/app-v2/fascicoli', 'bridge fascicoli senza URL tecnici app-v2')
assertContains(documentEditor, 'Editor di atti e documenti', 'pagina editor documento react')
assertContains(app, "EditorProfessionalePage", 'route Editor professionale React')
assertContains(app, "href: '/editor-professionale?modalita=editor'", 'nav Editor professionale apre la creazione del documento')
assertContains(app, "href: '/documenti'", 'archivio documenti unificato distinto dalla creazione')
assertContains(editorProfessionalePage, 'Redazione atti', 'Editor professionale collega Redazione Atti')
assertContains(editorProfessionalePage, 'title="Documenti"', 'archivio documenti unificato')
assertContains(editorProfessionalePage, 'Riepilogo archivio documenti', 'riepilogo archivio documenti accessibile')
assertContains(editorProfessionalePage, 'data.facets.formats.map', 'Archivio documenti espone i formati reali disponibili')
assertContains(documentEditor, 'contentEditable', 'editor documento modificabile')
assertContains(documentEditor, 'saveDocument', 'salvataggio editor documento')
assertContains(documentEditor, 'exportFile(data.endpoints.exportPdf', 'export pdf editor documento')
assertContains(documentEditor, 'FloatingLex', 'lex editor documento')
assertNotContains(documentEditor, 'https://esm.sh', 'editor documento senza CDN esm.sh')
assertContains(documentEditorData, '/api/v1/ui/fascicoli/${encodeURIComponent(idFascicolo)}/documenti/${encodeURIComponent(idDocumento)}/editor', 'api payload editor documento')
assertContains(documentEditorBridge, 'build_react_document_editor_payload', 'bridge editor documento')
assertContains(documentEditorBridge, '"mock_fallback": False', 'contratto editor documento senza mock')
assertContains(documentEditorBridge, "\"loadHtml\": f\"/api/editor/{fid}/{document['id']}/html\"", 'endpoint contenuto editor documento')

assertContains(scadenziario, 'OperativeCards', 'card operative scadenziario')
assertContains(scadenziario, 'runBulkComplete', 'bulk completa scadenziario')
assertContains(scadenziario, 'routeDeadlineId', 'dettaglio scadenza react')
assertContains(scadenziario, 'iu-scad-focus-card', 'focus scadenza profonda')
assertContains(scadenziarioData, '/api/v1/ui/scadenziario', 'api scadenziario react')
assertContains(scadenziario, 'postDeadlineAction', 'azioni post scadenziario')
assertContains(nuovaScadenza, 'writeEndpoint = context.actions?.write_endpoint', 'salvataggio nuova/modifica scadenza operativo')
assertContains(nuovaScadenza, '/scadenziario/calcola-termine', 'calcolo termine operativo')
assertContains(cartellaCliente, 'CartellaClientePage', 'cartella cliente react')
assertContains(cartellaCliente, 'iu-cart-actions', 'card operative cartella cliente')
assertContains(cartellaCliente, 'data.actions.newDeadline', 'azione nuova scadenza cartella')
assertContains(cartellaCliente, 'data.actions.newMatter', 'azione nuovo fascicolo cartella')
assertContains(cartellaCliente, 'Faldone cliente', 'azione faldone cliente senza fallback classico')
assertNotContains(cartellaCliente, '?_legacy=1', 'cartella cliente non deve esporre fallback classico')
assertContains(cartellaClienteData, '/api/v1/ui/clienti/${encodeURIComponent(idCliente)}/cartella', 'api cartella cliente')
assertContains(cartellaClienteData, 'operational_routes', 'scritture operative cartella cliente')
assertContains(telematico, 'Tutti i depositi telematici', 'pagina telematico react')
assertContains(telematico, 'FloatingLex', 'lex telematico')
assertContains(telematico, 'context="telematico"', 'contesto lex telematico')
assertContains(telematicoData, '/api/v1/ui/telematico', 'api telematico react')
assertContains(telematicoData, 'mock_fallback: false', 'contratto telematico senza mock')
assertContains(telematicoSurface, 'id="acquisizione-portale"', 'ancora acquisizione superfici telematiche')
assertContains(telematicoSurface, 'id="operazione-attiva"', 'pannello operativo superfici telematiche')
assertContains(telematicoSurface, 'navigateAction', 'click card superfici telematiche')
assertContains(telematicoSurface, 'isSameSurfaceAction', 'intercetto card stessa superficie telematica')
assertContains(telematicoSurface, 'window.history.pushState', 'URL coerente superfici telematiche')
assertContains(telematicoSurfaceCss, '.iu-tel-op-card.is-selected', 'card selezionata superfici telematiche')
assertContains(telematicoSurfaceCss, '.iu-tel-active-op', 'pannello operativo superfici telematiche')

for (const label of [
  'Studio',
  'Parcelle e Fatture',
  'Preventivi e Incarichi',
  'Calcolo compensi forensi',
  'Documenti',
  'Editor di atti e documenti',
  'Atti da modello',
  'Importa pratica da PST',
  'Statistiche',
  'Cerca norme, sentenze e prassi',
  'Archivio sentenze per corte',
  'Strumenti Forensi',
  'Strumenti Operativi',
  'Ore lavorate',
  'Cartelle Condivise',
  'Sito Studio',
  'Notifiche',
  'Incassi e Pagamenti',
  'Backup',
  'Impostazioni Studio',
  'Collega Google o Outlook',
  'Amministrazione',
  'Utenti',
  'Profili e Permessi',
  'Registro attività degli utenti',
  'Database',
  'Privacy: registro dei trattamenti',
]) {
  assertContains(studioModules, label, `blocco finale ${label}`)
}
for (const route of [
  '/studio',
  '/fatturazione',
  '/fatturazione/nuova',
  '/preventivi',
  '/preventivi/nuovo',
  '/preventivi/wizard',
  '/preventivi/conferimento/nuovo',
  '/compensi-forensi',
  '/documenti',
  '/editor-professionale',
  '/redazione-atti',
  '/template-atti/catalogo',
  '/template-atti/nuovo',
  '/portali/pst/acquisizione',
  '/statistiche',
  '/ricerca-legale',
  '/legal-intelligence/news',
  '/legal-intelligence/mediazione',
  '/giurisprudenza',
  '/giurisprudenza/nuova',
  '/strumenti-legali',
  '/strumenti-operativi',
  '/timesheet',
  '/cartelle-condivise',
  '/sito-studio',
  '/sito-studio/articoli/:id/modifica',
  '/sito-studio/builder',
  '/sito-studio/contatti',
  '/sito-studio/redazione-ai',
  '/notifiche',
  '/notifiche-whatsapp',
  '/incassi-pagamenti',
  '/backup',
  '/impostazioni-studio',
  '/sincronizzazione-calendari',
  '/amministrazione',
  '/utenti',
  '/utenti/nuovo',
  '/profili',
  '/registro-attivita',
  '/audit',
  '/admin/osservabilita',
  '/admin/database',
  '/registro-gdpr',
  '/privacy/registro/nuovo',
]) {
  assertContains(studioModules, route, `route blocco finale ${route}`)
}
assertNotContains(studioModules, '_legacy=1', 'nessun rollback legacy visibile nel blocco React')
assertContains(studioModules, 'clean.length > best.length', 'matching moduli operativi annidati con rotta piu specifica')
assertNotContains(studioModules, "href: legacy('/fatturazione", 'nav reale fatturazione senza legacy')
assertNotContains(studioModules, "href: legacy('/preventivi", 'nav reale preventivi senza legacy')
assertNotContains(studioModules, "href: legacy('/utenti", 'nav reale utenti senza legacy')
assertNotContains(studioModules, "legacy(", 'nessun helper legacy nelle card React')
assertNotContains(studioModules, "/lex-operativo", 'nessun link a Lex operativo non migrato')
assertContains(studioModules, "href: '/portali/pst/acquisizione'", 'acquisizione PST guidata esplicita')
assertContains(studioModules, "href: '/portali/pst/acquisizione#checklist-operativa'", 'checklist PST guidata esplicita')
assertContains(studioModules, "href: '/impostazioni#dati-studio'", 'impostazioni studio operative ancorate')
assertContains(studioModules, "href: '/impostazioni?tab=pec'", 'impostazioni PEC operative')
assertContains(studioModules, "href: '/impostazioni?tab=firma'", 'impostazioni firma operative')
assertContains(studioModulePage, 'anchorForCard', 'ancore card operative blocco finale')
assertContains(studioModulePage, 'handleActivateCard', 'click card operative blocco finale')
assertContains(studioModulePage, 'isSameModuleHref', 'intercetto card stessa pagina blocco finale')
assertContains(studioModulePage, 'id="funzione-operativa"', 'pannello operativo blocco finale')
assertContains(studioModulePage, 'window.history.pushState', 'URL coerente dopo click blocco finale')
assertContains(studioModulePage, 'iusentra:open-floating-lex', 'lex contestuale blocco finale')
assertContains(studioModulePage, 'iusentra:lex-context', 'contesto lex blocco finale')
assertContains(studioModuleCss, '.iu-sm-cards', 'stili card operative blocco finale')
assertContains(studioModuleCss, '.iu-sm-card.is-selected', 'card selezionata blocco finale')
assertContains(studioModuleCss, '.iu-sm-focus', 'pannello operativo blocco finale')
assertContains(studioModuleCss, '.iu-sm-hero aside{\n    display:none;', 'lex nascosto tablet mobile blocco finale')
assertNotContains(studioModuleCss, 'clamp(', 'font blocco finale senza scala viewport')
assertNotContains(studioModuleCss, 'letter-spacing:-', 'tracking blocco finale non negativo')

assertContains(adminDatabaseData, '/api/v1/ui/admin/database', 'api database amministrativo')
assertContains(adminDatabaseData, 'mock_fallback: false', 'contratto database senza mock')
assertContains(adminDatabase, 'runIntegrity', 'verifica integrita database')
assertContains(adminDatabase, 'data.actions.verify', 'endpoint verifica database')
assertContains(adminDatabase, 'data.actions.repair', 'endpoint riparazione database')
assertContains(adminDatabase, 'data.actions.optimize', 'endpoint ottimizzazione database')
assertContains(adminDatabase, 'data.actions.migrate', 'endpoint migrazione database')
assertContains(adminDatabase, 'data.actions.activateSqlite', 'endpoint attivazione sqlite database')
assertContains(adminDatabase, 'data.actions.exportZip', 'export zip database')
assertContains(adminDatabase, "'X-CSRF-Token': csrfToken()", 'csrf database post amministrativi')
assertContains(adminDatabase, 'window.confirm', 'conferma attivazione sqlite')
assertContains(adminDatabase, 'FloatingLex', 'lex database contestuale')
assertContains(adminDatabaseCss, '.iu-db-page', 'stili database amministrativo')
assertContains(adminDatabaseCss, '@media(max-width:900px)', 'responsive database amministrativo')
assertContains(adminDatabaseBridge, 'build_react_admin_database_payload', 'bridge database amministrativo')
assertContains(adminDatabaseBridge, '/admin/database/verifica-ripara', 'endpoint verifica e ripara database')
assertContains(adminDatabaseBridge, '"writes": "operational_routes"', 'scritture database su route operative')
assertNotContains(adminDatabaseBridge, 'governance', 'governance piattaforma non esposta nel contratto admin database')
assertNotContains(adminDatabaseBridge, 'systemHealth', 'salute sistema non esposta nel contratto admin database')
assertNotContains(adminDatabase, 'Governance', 'governance resta fuori dagli accessi tenant admin')
assertNotContains(adminDatabase, 'Salute sistema', 'salute sistema resta fuori dagli accessi tenant admin')
assertNotContains(adminDatabase, '_legacy=1', 'database amministrativo senza fallback visibile')

assertContains(css, '.iu-search-page', 'stili ricerca studio')
assertContains(css, '.iu-agenda-page', 'stili agenda')
assertContains(css, '.iu-react-error', 'errore react')
assertContains(css, '.iu-ag-slot', 'stili slot agenda')
assertContains(css, '.iu-ag-week--month', 'stili vista mese agenda')
assertContains(css, '.iu-mobile__rail', 'stili nav mobile scorrevole')
assertContains(css, 'overflow-x:auto', 'nav mobile con scorrimento orizzontale')
assertContains(css, '.iu-mobile.is-collapsed', 'nav mobile richiudibile')
assertContains(css, '.iu-mobile__toggle', 'pulsante nav mobile apri chiudi')
assertContains(css, 'order:2', 'toggle nav mobile in fondo alla barra')
assertContains(app, 'const openMobileLex = () => {', 'azione Lex AI nella nav mobile')
assertContains(app, 'className="iu-mobile__lex"', 'pulsante Lex AI nella nav mobile')
assertContains(css, '.iu-mobile__lex', 'stile pulsante Lex AI mobile')
assertContains(css, 'bottom:calc(84px + env(safe-area-inset-bottom,0px))!important', 'lex react sopra nav mobile')
assertNotContains(css, '.iu-lex-float{display:none!important}', 'lex react non nascosto su tablet e mobile')
assertContains(reactShell, 'id="lex-widget-root"', 'lex unico incluso nella shell react (radice del widget React)')
assertContains(reactShell, 'pct-lex-assistant.js', 'runtime lex unico nella shell react')
assertContains(reactShell, 'iusentra-react-bootstrap', 'bootstrap JSON profilo reale')
assertContains(reactShell, 'window.__IUSENTRA_REACT_BOOTSTRAP_STATE__', 'stato bootstrap react contro pagina bianca')
assertContains(reactShell, 'data-iusentra-react-entry', 'entry react primaria inline con riferimento diagnostico all asset hashato')
assertContains(reactShell, 'inline_entry_code | safe', 'entry react inline per evitare il fallimento del modulo esterno principale')
assertContains(reactShell, 'window.__IUSENTRA_INLINE_REACT_ENTRY__ = true', 'shell segnala al bootstrap React il caricamento inline')
assertContains(reactShell, "iusentraEntryScript = 'loaded'", 'telemetria non visibile per load entry react')
assertContains(reactShell, "iusentraEntryScript = 'error'", 'telemetria non visibile per errore entry react')
assertContains(reactShell, 'nonce="{{ csp_nonce() }}"', 'script in linea della shell con nonce CSP')
assertNotContains(reactShell, 'onload=', 'nessun gestore in linea nella shell react (CSP)')
assertContains(reactShell, 'entrySource()', 'watchdog react usa anche l entry inline come sorgente diagnostica')
assertContains(reactShell, 'retryEntryUrl()', 'recupero avvio entry react con URL anti cache fallita se il root resta vuoto')
assertContains(reactShell, 'iu_boot_retry', 'recupero avvio entry react evita il modulo fallito in cache')
assertContains(reactShell, 'Interfaccia non avviata', 'messaggio utente se React non parte')
assertNotContains(reactShell, 'Failed to fetch dynamically imported module', 'nessun errore tecnico del browser visibile nella shell')
assertContains(reactShell, '<script type="module" src="{{ js_file }}?v={{ app_version }}"', 'script react principale hashato con versione anti-cache')
assertContains(reactShellBlueprint, 'def _inline_react_entry_code', 'backend prepara entry react inline dalla build Vite')
assertContains(reactShellBlueprint, ".replace('from\"./'", 'backend riscrive import statici relativi dell entry inline')
assertContains(reactShellBlueprint, ".replace('import(\"./'", 'backend riscrive import dinamici relativi dell entry inline')
assertContains(reactShellBlueprint, '.replace("import(`./"', 'backend riscrive anche import dinamici Vite con template literal')
assertContains(viteConfig, 'modulePreload', 'config Vite presidia il preload del bootstrap React')
assertContains(viteConfig, 'modulePreload: false', 'entry React senza helper modulepreload prima del bootstrap')
assertContains(viteConfig, 'cssCodeSplit: true', 'build React separa il CSS per rispettare il budget degli asset')
assertContains(viteConfig, 'manualChunks(', 'build React separa i vendor in chunk governati')
assertContains(viteConfig, "return 'vendor-react'", 'build React isola il runtime React')
assertContains(viteConfig, "return 'vendor-icons'", 'build React isola le icone condivise')
assertContains(viteConfig, 'enforceBundleBudget()', 'build React blocca asset superiori al budget')
assertContains(mainEntrypoint, 'function renderLoadingShell', 'entry React mostra subito stato di caricamento governato')
assertContains(mainEntrypoint, 'bootstrapState.renderScheduled = true', 'entry React marca il render prima dei chunk pesanti')
assertContains(mainEntrypoint, 'bootstrapState.renderCompleted = true', 'entry React marca il completamento del mount operativo')
assertContains(css, '.iu-react-loading', 'stato di caricamento React visibile e governato')
assertContains(css, '@media(max-width:760px)', 'responsive agenda')
assertContains(css, 'prefers-reduced-motion', 'motion agenda')

const wizardBundle = [wizardPro, wizardProStep, wizardProComplete, wizardProShared, wizardProData].join('\n')
const newReactBundle = [timesheet, timesheetData, cartelleCondivise, cartelleCondiviseData, wizardBundle].join('\n')

assertContains(timesheet, 'TimesheetPage', 'TimesheetPage presente')
assertContains(timesheetData, 'TimesheetData', 'timesheetData tipizzato')
assertContains(timesheetBridge, 'build_react_timesheet_payload', 'bridge backend timesheet')
assertContains(apiBridge, '@api_v1_react.get("/timesheet")', 'endpoint /api/v1/ui/timesheet')
assertContains(timesheetBridge, '"mock_fallback": False', 'timesheet mock_fallback false')
assertContains(timesheetBridge, '"writes": "operational_routes"', 'timesheet writes operational_routes')
assertContains(timesheetBridge, '"route_owner": "react_shell"', 'timesheet route_owner react_shell')
assertContains(timesheet, '<JsonPostForm className="iu-timesheet-form" action={data.actions.create}', 'submit React timesheet nuovo')
assertContains(timesheetData, "create: '/timesheet/nuovo'", 'azione /timesheet/nuovo')
assertContains(timesheet, '<JsonPostForm className="iu-timesheet-status" action={entry.stateAction}', 'submit React stato timesheet')
assertContains(timesheetBridge, 'f"/timesheet/{entry_id}/stato"', 'azione /timesheet/<id>/stato')
assertContains(timesheet, '<JsonPostForm className="iu-timesheet-billing" action={data.billing.action}', 'submit React genera parcella')
assertContains(timesheetData, "action: '/timesheet/genera-parcella'", 'azione /timesheet/genera-parcella')
assertNotContains(timesheet, 'href="#"', 'timesheet senza href vuoto')
assertNotContains(timesheetData, '_legacy=1', 'timesheet data senza route tecnica')

assertContains(cartelleCondivise, 'CartelleCondivisePage', 'CartelleCondivisePage presente')
assertContains(cartelleCondiviseData, 'CartelleCondiviseData', 'cartelleCondiviseData tipizzato')
assertContains(cartelleCondiviseBridge, 'build_react_condivisioni_payload', 'bridge backend cartelle condivise')
assertContains(apiBridge, '@api_v1_react.get("/cartelle-condivise")', 'endpoint /api/v1/ui/cartelle-condivise')
assertContains(cartelleCondiviseBridge, '"mock_fallback": False', 'cartelle condivise mock_fallback false')
assertContains(cartelleCondiviseBridge, '"writes": "operational_routes"', 'cartelle condivise writes operational_routes')
assertContains(cartelleCondiviseBridge, '"route_owner": "react_shell"', 'cartelle condivise route_owner react_shell')
assertContains(cartelleCondivise, 'data.actions.cleanupExpired', 'pulizia scaduti via endpoint reale')
assertContains(cartelleCondiviseData, "'/api/v1/condivisioni/pulizia-scaduti'", 'endpoint pulizia scaduti')
assertContains(cartelleCondiviseData, "'/api/v1/condivisioni/statistiche'", 'endpoint statistiche condivisioni')
assertNotContains(cartelleCondivise, 'href="#"', 'cartelle condivise senza href vuoto')
assertNotContains(cartelleCondiviseData, '_legacy=1', 'cartelle condivise data senza route tecnica')

assertContains(wizardPro, 'WizardProPage', 'WizardProPage presente')
assertContains(wizardProStep, 'WizardProStepPage', 'WizardProStepPage presente')
assertContains(wizardProComplete, 'WizardProCompletePage', 'WizardProCompletePage presente')
assertContains(wizardProData, 'SchedaUdienza', 'preparazione udienza tipizzata')
assertContains(wizardPro, "'/api/v1/ui/preparazione-udienza'", 'elenco udienze da endpoint reale')
assertContains(wizardPro, "'/api/v1/ui/preparazione-udienza/avvia'", 'avvio preparazione da endpoint reale')
assertContains(wizardProStep, '/api/v1/ui/preparazione-udienza/${encodeURIComponent(id)}', 'scheda udienza da endpoint reale')
assertContains(wizardProBridge, '@app.route("/api/v1/ui/preparazione-udienza")', 'endpoint elenco preparazione udienza')
assertContains(wizardProBridge, '@app.route("/api/v1/ui/preparazione-udienza/<sid>/<azione>", methods=["POST"])', 'endpoint azioni preparazione udienza')
assertContains(wizardProBridge, 'def registra_esito', 'esito con seguiti in agenda e scadenziario')
assertNotContains(wizardBundle, 'actions.legacy', 'wizard pro senza actions.legacy')
assertNotContains(wizardBundle, 'Vista classica', 'wizard pro senza vista classica')
assertNotContains(wizardBundle, '_legacy=1', 'wizard pro senza link tecnico')
assertNotContains(wizardBundle, 'legacy', 'wizard pro componenti/data senza stringa legacy')
assertNotContains(wizardBundle, 'href="#"', 'wizard pro senza href vuoto')
for (const field of [
  'step1_note',
  'note_preparazione',
  'argomenti_principali',
  'richieste_giudice',
  'eccezioni_da_sollevare',
  'precheck_firma_ok',
  'precheck_docs_pronti',
  'precheck_cliente_notificato',
  'precheck_trasporto_ok',
  'precheck_note',
  'tipo_udienza',
  'rinvioData',
  'noteVerbale',
]) {
  assertContains(wizardBundle, field, `campo preparazione udienza ${field}`)
}
assertNotContains(newReactBundle, 'href="#"', 'nuove superfici senza href vuoto')
assertNotContains(newReactBundle, '_legacy=1', 'nuove superfici senza route tecnica visibile')
assertNotContains(newReactBundle, 'Vista classica', 'nuove superfici senza vista classica')

const tranche10aFrontendBundle = [
  giurisprudenzaPage,
  giurisprudenzaData,
  legalIntelligencePage,
  legalIntelligenceData,
].join('\n')
const tranche10aFullBundle = [
  tranche10aFrontendBundle,
  giurisprudenzaBridge,
  legalIntelligenceBridge,
].join('\n')

function manifestRoute(route) {
  return (routeManifest.routes ?? []).find((entry) => entry.route === route)
}

function assertManifestRoute(route, status, unlockFromGate) {
  const entry = manifestRoute(route)
  if (!entry || entry.status !== status || entry.unlockFromGate !== unlockFromGate) {
    throw new Error(`route manifest 10A: ${route} deve essere ${status} con unlockFromGate=${unlockFromGate}`)
  }
}

assertContains(featureFlags, 'appV2RouteFlagRules', 'feature flag App V2 con mappa percorsi')
assertContains(featureFlags, 'appV2FeatureFlagForPath', 'helper frontend flag App V2')
assertContains(featureFlags, "'routes.appV2.documents.list'", 'flag canonico documenti')
assertContains(featureFlags, "'routes.appV2.dashboard.home'", 'flag canonico panoramica')
assertContains(featureFlags, "'routes.appV2.notifications.mobilePush'", 'flag canonico notifiche dispositivo')
assertContains(app, 'appV2FeatureFlagForPath(routeKey)', 'guard App V2 in App.tsx')
assertContains(app, 'appV2FlagProtectedPath', 'guard App V2 limitata alla shell sperimentale')
assertContains(app, 'effectiveStandalonePage', 'guard App V2 sospende fetch pagina')
assertContains(app, 'FeatureUnavailablePage', 'stato flag off App V2')
assertContains(appRoutes, 'MAIN_NAV_ROUTES', 'menu App V2 filtrato per feature flag')
assertContains(appRouter, 'stripRoutingDecorators', 'router App V2 normalizza query/hash prima del match')
assertContains(appRouter, 'LEGACY_ROUTE_TARGETS[clean] || clean', 'router App V2 conserva alias legacy espliciti')
assertContains(appV2Routing, 'SAFE_QUERY_PARAMS', 'routing App V2 whitelist query')
assertContains(appV2Routing, 'UNSAFE_QUERY_PARAMS', 'routing App V2 blocca query sensibili')
assertContains(appV2Routing, 'def is_safe_internal_path', 'routing App V2 blocca open redirect')
assertContains(appV2Routing, 'def should_redirect_to_app_v2', 'routing App V2 flag-gated')
assertContains(legacyRoutingMap, 'Redirect attivati live in fase 4: 0', 'mappa routing fase 4 senza redirect globali')
assertContains(legacyRoutingMap, 'Query bloccate', 'mappa routing documenta query bloccate')
for (const route of [
  '/app',
  '/app/regia',
  '/app/fascicoli',
  '/app/anagrafiche',
  '/app/agenda',
  '/app/mandato',
  '/app/documenti',
  '/app/telematico',
  '/app/comunicazioni',
  '/app/lex',
  '/app/amministrazione',
  '/app/impostazioni',
]) {
  const pattern = new RegExp(`path:\\s*'${route.replace(/\//g, '\\/')}'[^\\n]*featureFlag:\\s*'routes\\.appV2\\.`)
  if (!pattern.test(appRoutes)) {
    throw new Error(`App Routes: ${route} deve avere featureFlag canonico routes.appV2.*`)
  }
}

assertContains(app, 'GiurisprudenzaPage', 'App.tsx contiene GiurisprudenzaPage')
assertContains(app, 'LegalIntelligencePage', 'App.tsx contiene LegalIntelligencePage')
assertContains(app, 'isGiurisprudenzaPage', 'App.tsx contiene isGiurisprudenzaPage')
assertContains(app, 'isLegalIntelligencePage', 'App.tsx contiene isLegalIntelligencePage')
assertContains(giurisprudenzaPage, 'getGiurisprudenzaPage', 'GiurisprudenzaPage usa getGiurisprudenzaPage')
assertContains(legalIntelligencePage, 'getLegalIntelligencePage', 'LegalIntelligencePage usa getLegalIntelligencePage')
assertContains(legalIntelligencePage, 'getLegalIntelligenceNewsPage', 'LegalIntelligencePage usa getLegalIntelligenceNewsPage')
assertContains(legalIntelligencePage, 'getLegalIntelligenceMediazionePage', 'LegalIntelligencePage usa getLegalIntelligenceMediazionePage')
assertContains(legalIntelligencePage, 'getRicercaLegalePage', 'LegalIntelligencePage usa getRicercaLegalePage')
assertNoFetchPost(giurisprudenzaPage, 'GiurisprudenzaPage')
assertNoFetchPost(legalIntelligencePage, 'LegalIntelligencePage')
assertNoFetchBlob(giurisprudenzaPage, 'GiurisprudenzaPage')
assertNoFetchBlob(legalIntelligencePage, 'LegalIntelligencePage')
assertNotContains(giurisprudenzaPage, 'dangerouslySetInnerHTML', 'GiurisprudenzaPage senza HTML non sicuro')
assertNotContains(legalIntelligencePage, 'dangerouslySetInnerHTML', 'LegalIntelligencePage senza HTML non sicuro')
assertNotContains(giurisprudenzaPage, 'contentEditable', 'GiurisprudenzaPage senza editor inline')
assertNotContains(legalIntelligencePage, 'contentEditable', 'LegalIntelligencePage senza editor inline')
assertContains(legalIntelligencePage, 'Contesto in IUSENTRA', 'LegalIntelligencePage mostra il contesto fonte dentro IUSENTRA')
assertContains(legalIntelligencePage, 'Scheda interna IUSENTRA', 'LegalIntelligencePage chiarisce che il contenuto vive in IUSENTRA')
assertContains(legalIntelligencePage, 'Leggi scheda', 'LegalIntelligencePage evita schede solo collegamento')
assertContains(legalIntelligencePage, 'sourceContext.join', 'LegalIntelligencePage filtra anche sul contesto fonte')
assertContains(legalIntelligencePage, 'record.officialContext', 'LegalIntelligencePage rende il testo letto in IUSENTRA')
assertContains(legalIntelligencePage, 'record.contextSummary', 'LegalIntelligencePage rende il riepilogo di contesto')
assertContains(legalIntelligencePage, 'record.keyPoints', 'LegalIntelligencePage rende i punti scheda')
assertContains(legalIntelligencePage, 'record.operationalChecks', 'LegalIntelligencePage rende i controlli studio')
assertContains(legalIntelligencePage, 'record.contextCompleted', 'LegalIntelligencePage rende lo stato di completezza del contesto')
assertContains(legalIntelligencePage, 'Punti della scheda', 'LegalIntelligencePage mostra punti interni della scheda')
assertContains(legalIntelligencePage, 'Contenuto disponibile in IUSENTRA', 'LegalIntelligencePage distingue il contenuto disponibile dalla lettura integrale')
assertContains(legalIntelligencePage, 'non attesta la lettura integrale', 'LegalIntelligencePage non trasforma la scheda interna in ricevuta di lettura')
assertContains(legalIntelligencePage, 'Controlli per lo studio', 'LegalIntelligencePage mostra controlli operativi')
assertContains(legalIntelligencePage, 'contextCompleted', 'LegalIntelligencePage distingue contesto completo in pagina')
assertContains(legalIntelligencePage, 'Fonte originale', 'LegalIntelligencePage tiene il link esterno alla fonte originale')
assertContains(legalIntelligencePage, 'DataAccessPanel', 'LegalIntelligencePage rende operative le metriche in accessi dati')
assertContains(legalIntelligencePage, 'Dati disponibili', 'LegalIntelligencePage mostra i conteggi come azioni pratiche')
assertContains(legalIntelligencePage, 'fonti-monitorate-list', 'LegalIntelligencePage espone la lista fonti monitorate')
assertContains(legalIntelligencePage, 'onArchiveSearch', 'LegalIntelligencePage collega fonti e archivi alla ricerca')
assertContains(legalIntelligencePage, '/ricerca-legale?q=', 'LegalIntelligencePage usa /ricerca-legale come ricerca primaria')
assertContains(legalIntelligenceCss, '.iu-li-filter-grid', 'LegalIntelligencePage espone filtri strutturati')
assertContains(legalIntelligenceCss, 'repeat(3, minmax(0, 1fr))', 'LegalIntelligencePage mostra risultati compatti in colonne')
assertContains(legalIntelligenceCss, '.iu-li-card-points', 'LegalIntelligencePage mostra punti scheda compatti nelle card')
assertContains(legalIntelligenceCss, '.iu-li-detail__status', 'LegalIntelligencePage evidenzia la scheda interna IUSENTRA nel dettaglio')
assertContains(giurisprudenzaPage, 'giurisprudenzaMetricHref', 'GiurisprudenzaPage rende operative le metriche')
assertContains(giurisprudenzaPage, 'practicalUse', 'GiurisprudenzaPage mostra uso professionale della scheda')
assertContains(giurisprudenzaCss, '.iu-legal-record-grid', 'GiurisprudenzaPage mostra provvedimenti compatti in colonne')
assertContains(giurisprudenzaData, '/api/v1/ui/giurisprudenza', 'giurisprudenzaData endpoint')
assertContains(legalIntelligenceData, '/api/v1/ui/legal-intelligence', 'legalIntelligenceData dashboard endpoint')
assertContains(legalIntelligenceData, '/api/v1/ui/legal-intelligence/news', 'legalIntelligenceData news endpoint')
assertContains(legalIntelligenceData, '/api/v1/ui/legal-intelligence/mediazione', 'legalIntelligenceData mediazione endpoint')
assertContains(legalIntelligenceData, '/api/v1/ui/ricerca-legale', 'legalIntelligenceData ricerca legale endpoint')
assertContains(legalIntelligenceData, 'sourceContext: string[]', 'legalIntelligenceData normalizza contesto fonte')
assertContains(legalIntelligenceData, 'officialContext: string', 'legalIntelligenceData normalizza testo ufficiale letto')
assertContains(legalIntelligenceData, 'contextSummary: string', 'legalIntelligenceData tipizza riepilogo contesto')
assertContains(legalIntelligenceData, 'keyPoints: string[]', 'legalIntelligenceData normalizza punti scheda')
assertContains(legalIntelligenceData, 'operationalChecks: string[]', 'legalIntelligenceData normalizza controlli operativi')
assertContains(legalIntelligenceData, 'contextCompleted: boolean', 'legalIntelligenceData tipizza completezza contesto')
assertContains(legalIntelligenceData, 'practicalUse: string', 'legalIntelligenceData normalizza uso pratico')
assertContains(legalIntelligenceData, 'officialContext: display(item.officialContext)', 'legalIntelligenceData legge officialContext dal payload')
assertContains(legalIntelligenceData, 'contextSummary: display(item.contextSummary)', 'legalIntelligenceData legge contextSummary dal payload')
assertContains(legalIntelligenceData, 'keyPoints: textList(item.keyPoints)', 'legalIntelligenceData legge keyPoints dal payload')
assertContains(legalIntelligenceData, 'operationalChecks: textList(item.operationalChecks)', 'legalIntelligenceData legge operationalChecks dal payload')
assertContains(legalIntelligenceData, 'contextCompleted: item.contextCompleted === true', 'legalIntelligenceData legge contextCompleted dal payload')
assertContains(legalIntelligenceBridge, '_enrich_record_context', 'bridge legal intelligence arricchisce il contesto fonte')
assertContains(legalIntelligenceBridge, '"sourceContext"', 'bridge legal intelligence espone contesto fonte')
assertContains(legalIntelligenceBridge, '_extract_news_excerpt', 'bridge legal intelligence ripulisce news cumulative')
assertContains(legalIntelligenceBridge, '_news_area_branch', 'bridge legal intelligence corregge area da contesto fonte')
assertContains(legalIntelligenceBridge, '_complete_record_context_from_official_source', 'bridge legal intelligence completa contesto da fonte ufficiale')
assertContains(legalIntelligenceBridge, '"officialContext"', 'bridge legal intelligence espone testo letto in pagina')
assertContains(legalIntelligenceBridge, '"keyPoints"', 'bridge legal intelligence espone punti scheda')
assertContains(legalIntelligenceBridge, '"operationalChecks"', 'bridge legal intelligence espone controlli studio')
assertContains(apiBridge, '@api_v1_react.get("/giurisprudenza")', 'API React giurisprudenza')
assertContains(apiBridge, '@api_v1_react.get("/legal-intelligence")', 'API React legal intelligence')
assertContains(apiBridge, '@api_v1_react.get("/legal-intelligence/news")', 'API React legal intelligence news')
assertContains(apiBridge, '@api_v1_react.get("/legal-intelligence/mediazione")', 'API React legal intelligence mediazione')
assertContains(apiBridge, '@api_v1_react.get("/ricerca-legale")', 'API React ricerca legale')
assertContains(apiBridgeNormalized, '"ricerca-legale",\n        "artifacts/react-migration/legacy-contracts/ricerca-legale.json"', 'API /ricerca-legale usa ricerca operativa')

const legacyPrefixes10a = pythonTupleSource(reactRouteGate, '_PORTALI_SOTTOPERCORSI_FLASK')
assertNotContains(legacyPrefixes10a, '"/giurisprudenza"', 'gate senza /giurisprudenza nei legacy prefix')
assertNotContains(legacyPrefixes10a, '"/legal-intelligence"', 'gate senza /legal-intelligence nei legacy prefix')
assertNotContains(legacyPrefixes10a, '"/ricerca-legale"', 'gate senza /ricerca-legale nei legacy prefix')
for (const snippet of [
  'lower.startswith("/giurisprudenza/")',
  'lower.startswith("/legal-intelligence/") and lower not in {',
  '"/legal-intelligence/news",',
  '"/legal-intelligence/mediazione",',
  'lower.startswith("/ricerca-legale/")',
  'lower == "/checklist" or lower.startswith("/checklist/")',
  'lower.startswith("/deposito/checklist/")',
]) {
  assertContains(reactRouteGate, snippet, `protezione route gate ${snippet}`)
}
assertManifestRoute('/giurisprudenza', 'react_operational_full', true)
assertManifestRoute('/giurisprudenza/nuova', 'react_operational_full', true)
assertManifestRoute('/giurisprudenza/*', 'react_operational_partial', false)
assertManifestRoute('/legal-intelligence', 'react_operational_full', true)
assertManifestRoute('/legal-intelligence/news', 'react_operational_full', true)
assertManifestRoute('/legal-intelligence/mediazione', 'react_operational_full', true)
assertManifestRoute('/legal-intelligence/*', 'react_operational_partial', false)
assertManifestRoute('/ricerca-legale', 'react_operational_full', true)
assertManifestRoute('/ricerca-legale/*', 'react_operational_partial', false)
assertManifestRoute('/sito-studio/articoli/:id/modifica', 'react_operational_full', true)
assertManifestRoute('/deposito/checklist', 'react_operational_full', true)
assertManifestRoute('/strumenti-legali', 'react_operational_full', true)
assertManifestRoute('/strumenti-operativi', 'react_operational_full', true)

for (const [source, label] of [
  [giurisprudenzaPage, 'GiurisprudenzaPage'],
  [legalIntelligencePage, 'LegalIntelligencePage'],
]) {
  assertNoBootstrapClass(source, label)
  assertNotContains(source, 'href="#"', `${label} senza href vuoto`)
  assertNotContains(source, 'style={{', `${label} senza stili inline`)
  if (/#[0-9A-Fa-f]{3,8}\b/.test(source)) {
    throw new Error(`${label}: contiene colore hex hardcoded`)
  }
}
for (const [source, label] of [
  [giurisprudenzaData, 'giurisprudenzaData'],
  [legalIntelligenceData, 'legalIntelligenceData'],
]) {
  assertNoFetchPost(source, label)
  assertNoFetchBlob(source, label)
  assertNoClientStorage(source, label)
  assertNoSensitivePayloadWords(source, label)
}
assertNotContains(tranche10aFrontendBundle, 'mockResults', '10A senza mockResults')
assertNotContains(tranche10aFrontendBundle, 'mock_fallback: true', '10A senza mock fallback frontend')
for (const word of ['prompt_raw', 'ai_output_raw', 'document_raw', 'html_raw', 'pdf_raw', 'docx_raw']) {
  assertNotContains(tranche10aFullBundle, word, `10A senza campo ${word}`)
}
for (const term of ['fetch("http', "fetch('http", 'requests.get', 'requests.post', 'httpx.', 'urllib.request', 'BeautifulSoup', 'bs4', 'selenium', 'playwright', 'external_fetch: true']) {
  assertNotContains(tranche10aFullBundle, term, `10A senza chiamata esterna ${term}`)
}
for (const term of ['generateMassima', 'generateCitation', 'generateSummary', 'generateOrientamento', 'classifyCase', 'classifySentenza', 'autoClassifica', 'ai_generation: true', 'sintesiGenerata', 'massimaGenerata', 'citazioneGenerata', 'orientamentoGenerato', 'MOCK_NEWS', 'DEMO_NEWS', 'SAMPLE_SENTENZA', 'MOCK_SENTENZA']) {
  assertNotContains(tranche10aFullBundle, term, `10A senza generazione ${term}`)
}
for (const term of ['rawHtml', 'rawText', 'documentText', 'documentHtml', 'sentenzaIntegrale', 'testoIntegrale', 'provvedimentoIntegrale', 'new Blob', 'URL.createObjectURL', 'FileReader', 'application/pdf']) {
  assertNotContains(tranche10aFullBundle, term, `10A senza documento raw ${term}`)
}
assertContains(impeccableOpenDesignCss, '--iu-od-source-gap', 'token source gap')
assertContains(impeccableOpenDesignCss, '.iu-od-source-card', 'utility source card')
assertContains(impeccableOpenDesignCss, '.iu-od-inference-warning', 'utility inference warning')
assertContains(openDesign, 'openDesignLegalKnowledgeSurface', 'contratto Open Design legal knowledge')
assertContains(giurisprudenzaCss, '.iu-legal-evidence-row', 'stili fonte/inferenza giurisprudenza')
assertContains(legalIntelligenceCss, '.iu-li-evidence-row', 'stili fonte/inferenza legal intelligence')
assertContains(runSafeReactMigration, "--tranche=10a", 'runner supporta tranche 10A')
assertContains(tranche10aGate, '/giurisprudenza', 'gate test 10A giurisprudenza')
assertContains(tranche10aSecrets, 'tranche-10a-secrets.md', 'check segreti 10A report')
assertContains(tranche10aNoExternalFetch, 'tranche-10a-no-external-fetch.md', 'check external 10A report')
assertContains(tranche10aNoAiGeneration, 'tranche-10a-no-ai-generation.md', 'check AI 10A report')
assertContains(tranche10aNoDocumentRaw, 'tranche-10a-no-document-raw.md', 'check document raw 10A report')
assertContains(tranche10aOpenDesign, 'tranche-10a-open-design-check.md', 'check Open Design 10A report')

console.log('Contratti React verificati.')
