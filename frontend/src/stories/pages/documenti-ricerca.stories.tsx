import type { Meta, StoryObj } from '@storybook/react-vite'

import { ApplicazionePage } from '../../components/ApplicazionePage'
import { ChecklistAttiPage } from '../../components/ChecklistAttiPage'
import { ContrattiPage } from '../../components/ContrattiPage'
import { CodiciLeggiPage } from '../../components/CodiciLeggiPage'
import { ConoscenzaPage } from '../../components/ConoscenzaPage'
import { DocumentEditorPage } from '../../components/DocumentEditorPage'
import { DocumentToolsPage } from '../../components/DocumentToolsPage'
import { EditorProfessionalePage } from '../../components/EditorProfessionalePage'
import { GazzettaUfficialePage } from '../../components/GazzettaUfficialePage'
import { GiurisprudenzaPage } from '../../components/GiurisprudenzaPage'
import { LegalIntelligencePage } from '../../components/LegalIntelligencePage'
import { LexLearningPage } from '../../components/LexLearningPage'
import { LexOperativoPage } from '../../components/LexOperativoPage'
import { RedazioneAttiPage } from '../../components/RedazioneAttiPage'
import { RicercaLegaleSchedaPage } from '../../components/RicercaLegaleSchedaPage'
import { RicercaStudioPage } from '../../components/RicercaStudioPage'
import { RicercaUnicaPage } from '../../components/RicercaUnicaPage'
import { SchedeFontiPage } from '../../components/SchedeFontiPage'
import { SitoStudioContenutiPage } from '../../components/SitoStudioContenutiPage'
import { TemplateAttiPage } from '../../components/TemplateAttiPage'
import { TemplateStudioPage } from '../../components/TemplateStudioPage'
import { createPageStory } from '../pageStory'

const meta = {
  title: 'IUSENTRA/Pagine/Documenti e ricerca',
  tags: ['autodocs'],
} satisfies Meta

export default meta
type Story = StoryObj<typeof meta>

export const TemplateAtti: Story = createPageStory({ sourcePath: 'src/components/TemplateAttiPage.tsx', title: 'Template atti', render: () => <TemplateAttiPage /> })
export const ModelloDiStudio: Story = createPageStory({ sourcePath: 'src/components/TemplateStudioPage.tsx', title: 'Modello di studio', render: () => <TemplateStudioPage /> })
export const EditorFascicolo: Story = createPageStory({ sourcePath: 'src/components/DocumentEditorPage.tsx', title: 'Editor fascicolo', render: () => <DocumentEditorPage /> })
export const StrumentiDocumentali: Story = createPageStory({ sourcePath: 'src/components/DocumentToolsPage.tsx', title: 'Strumenti documentali', render: () => <DocumentToolsPage /> })
export const EditorProfessionale: Story = createPageStory({ sourcePath: 'src/components/EditorProfessionalePage.tsx', title: 'Editor professionale', render: () => <EditorProfessionalePage /> })
export const RicercaLegale: Story = createPageStory({ sourcePath: 'src/components/LegalIntelligencePage.tsx', title: 'Aggiornamenti e registro mediazione', render: () => <LegalIntelligencePage /> })
export const CercaNormeSentenzePrassi: Story = createPageStory({ sourcePath: 'src/components/RicercaUnicaPage.tsx', title: 'Cerca norme, sentenze e prassi', render: () => <RicercaUnicaPage /> })
export const CodiciLeggi: Story = createPageStory({ sourcePath: 'src/components/CodiciLeggiPage.tsx', title: 'Codici e leggi', render: () => <CodiciLeggiPage /> })
export const GazzettaUfficiale: Story = createPageStory({ sourcePath: 'src/components/GazzettaUfficialePage.tsx', title: 'Gazzetta Ufficiale', render: () => <GazzettaUfficialePage /> })
export const Conoscenza: Story = createPageStory({ sourcePath: 'src/components/ConoscenzaPage.tsx', title: 'Conoscenza — schede di istituto', render: () => <ConoscenzaPage /> })
export const NormeModelliAtto: Story = createPageStory({ sourcePath: 'src/components/SchedeFontiPage.tsx', title: 'Norme dei modelli d’atto', render: () => <SchedeFontiPage /> })
export const ContenutiSitoStudio: Story = createPageStory({ sourcePath: 'src/components/SitoStudioContenutiPage.tsx', title: 'Contenuti del sito dello studio', render: () => <SitoStudioContenutiPage /> })
export const ChecklistAtti: Story = createPageStory({ sourcePath: 'src/components/ChecklistAttiPage.tsx', title: 'Checklist degli atti', render: () => <ChecklistAttiPage /> })
export const Contratti: Story = createPageStory({ sourcePath: 'src/components/ContrattiPage.tsx', title: 'Catalogo dei contratti', render: () => <ContrattiPage percorso="/contratti" /> })
export const Applicazione: Story = createPageStory({ sourcePath: 'src/components/ApplicazionePage.tsx', title: 'Funzione del catalogo applicazioni', render: () => <ApplicazionePage applicazione="interessi-legali" /> })
export const SchedaRicercaLegale: Story = createPageStory({ sourcePath: 'src/components/RicercaLegaleSchedaPage.tsx', title: 'Scheda della Ricerca legale', render: () => <RicercaLegaleSchedaPage /> })
export const Giurisprudenza: Story = createPageStory({ sourcePath: 'src/components/GiurisprudenzaPage.tsx', title: 'Archivio giurisprudenza', render: () => <GiurisprudenzaPage /> })
export const RedazioneAtti: Story = createPageStory({ sourcePath: 'src/components/RedazioneAttiPage.tsx', title: 'Redazione atti', render: () => <RedazioneAttiPage /> })
export const LexOperativo: Story = createPageStory({ sourcePath: 'src/components/LexOperativoPage.tsx', title: 'Lex operativo', render: () => <LexOperativoPage /> })
export const ApprendimentoLex: Story = createPageStory({ sourcePath: 'src/components/LexLearningPage.tsx', title: 'Cosa sta imparando Lex', render: () => <LexLearningPage /> })
export const RicercaStudio: Story = createPageStory({ sourcePath: 'src/components/RicercaStudioPage.tsx', title: 'Ricerca studio', render: () => <RicercaStudioPage initialQuery="fascicolo" /> })
