// Prova di Astryx (meta/astryx, licenza MIT) sull'elenco fascicoli di IUSENTRA, solo in Storybook.
// Dati inventati: nessun dato di clienti. Date a video gg/mm/aaaa, settimana del calendario dal lunedì.
import '@astryxdesign/theme-neutral/fonts.css'
import '@astryxdesign/core/astryx.css'
import '@astryxdesign/theme-neutral/theme.css'
import './provaAstryx.css'

import { useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import type { Meta, StoryObj } from '@storybook/react-vite'
import { Theme } from '@astryxdesign/core/theme'
import { InternationalizationProvider } from '@astryxdesign/core/i18n'
import { neutralTheme } from '@astryxdesign/theme-neutral/built'
import { Badge } from '@astryxdesign/core/Badge'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Card } from '@astryxdesign/core/Card'
import { ClickableCard } from '@astryxdesign/core/ClickableCard'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Dialog } from '@astryxdesign/core/Dialog'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Pagination } from '@astryxdesign/core/Pagination'
import { Selector } from '@astryxdesign/core/Selector'
import { Stack } from '@astryxdesign/core/Stack'
import { Table, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Text } from '@astryxdesign/core/Text'
import { TextInput } from '@astryxdesign/core/TextInput'
import itIT from '@astryxdesign/core/locales/it-IT.json'

const MESSAGGI = Object.fromEntries(
  Object.entries(itIT as Record<string, { defaultMessage: string }>).map(([chiave, voce]) => [chiave, voce.defaultMessage]),
)

type Stato = 'Aperto' | 'In attesa' | 'Sospeso' | 'Chiuso'
type Fascicolo = {
  id: string
  titolo: string
  cliente: string
  ufficio: string
  rg: string
  stato: Stato
  udienza: string
  [chiave: string]: unknown
}

const FASCICOLI_DI_PROVA: Fascicolo[] = [
  { id: 'F-001', titolo: 'Rossi c. Bianchi', cliente: 'Mario Rossi', ufficio: 'Tribunale di Torino', rg: '1234/2026', stato: 'Aperto', udienza: '2027-01-14' },
  { id: 'F-002', titolo: 'Alfa S.r.l. c. Beta S.p.A.', cliente: 'Alfa S.r.l.', ufficio: 'Tribunale di Milano', rg: '987/2026', stato: 'In attesa', udienza: '2027-02-03' },
  { id: 'F-003', titolo: 'Verdi c. Comune di Asti', cliente: 'Giulia Verdi', ufficio: 'TAR Piemonte', rg: '455/2026', stato: 'Aperto', udienza: '2027-01-08' },
  { id: 'F-004', titolo: 'Neri - opposizione a decreto ingiuntivo', cliente: 'Paolo Neri', ufficio: 'Giudice di pace di Torino', rg: '3321/2026', stato: 'Sospeso', udienza: '' },
  { id: 'F-005', titolo: 'Gamma Costruzioni - recupero crediti', cliente: 'Gamma Costruzioni S.r.l.', ufficio: 'Tribunale di Torino', rg: '2210/2025', stato: 'Chiuso', udienza: '' },
  { id: 'F-006', titolo: 'Esposito c. INPS', cliente: 'Anna Esposito', ufficio: 'Tribunale di Torino, sezione lavoro', rg: '765/2026', stato: 'Aperto', udienza: '2027-03-10' },
  { id: 'F-007', titolo: 'Ferri - separazione consensuale', cliente: 'Luca Ferri', ufficio: 'Tribunale di Cuneo', rg: '112/2026', stato: 'In attesa', udienza: '2027-01-28' },
  { id: 'F-008', titolo: 'Conti c. Assicurazioni Delta', cliente: 'Elena Conti', ufficio: 'Tribunale di Milano', rg: '4410/2026', stato: 'Aperto', udienza: '2027-02-17' },
]

const STATI: Stato[] = ['Aperto', 'In attesa', 'Sospeso', 'Chiuso']
const COLORE: Record<Stato, 'success' | 'info' | 'warning' | 'neutral'> = {
  Aperto: 'success', 'In attesa': 'info', Sospeso: 'warning', Chiuso: 'neutral',
}
const PER_PAGINA = 5
const GIORNO = 86_400_000

function oggiRoma(): string {
  // «Oggi» dell'avvocato è quello di Roma (Europe/Rome), non quello del fuso del computer.
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Rome' }).format(new Date())
}

function dataItaliana(iso: string): string {
  if (!iso) return ''
  const [anno, mese, giorno] = iso.slice(0, 10).split('-')
  return `${giorno}/${mese}/${anno}`
}

function giorniDa(oggi: string, iso: string): number {
  return Math.round((Date.parse(`${iso}T00:00:00Z`) - Date.parse(`${oggi}T00:00:00Z`)) / GIORNO)
}

function ConAstryx({ children }: { children: ReactNode }) {
  return (
    <InternationalizationProvider locale="it-IT" messages={{ 'it-IT': MESSAGGI }}>
      <Theme theme={neutralTheme}>{children}</Theme>
    </InternationalizationProvider>
  )
}

function ProssimaUdienza({ data, oggi }: { data: string; oggi: string }) {
  if (!data) return <Text color="secondary">Non fissata</Text>
  const mancano = giorniDa(oggi, data)
  const avviso = mancano >= 0 && mancano <= 21
  return (
    <span className="prova-astryx-udienza">
      <Text weight={avviso ? 'semibold' : 'normal'}>{dataItaliana(data)}</Text>
      {avviso ? <Badge variant="warning" label={mancano === 0 ? 'oggi' : `fra ${mancano} giorni`} /> : null}
    </span>
  )
}

type NuovoFascicolo = { titolo: string; cliente: string; ufficio: string | null; rg: string; udienza: string | null }
const VUOTO: NuovoFascicolo = { titolo: '', cliente: '', ufficio: null, rg: '', udienza: null }

function ModuloNuovoFascicolo({ aperto, uffici, oggi, onChiudi, onCrea }: {
  aperto: boolean
  uffici: string[]
  oggi: string
  onChiudi: () => void
  onCrea: (dati: NuovoFascicolo) => void
}) {
  const [dati, setDati] = useState<NuovoFascicolo>(VUOTO)
  const [provato, setProvato] = useState(false)
  const rgValido = /^\d{1,6}\/\d{4}$/.test(dati.rg.trim())
  const completo = Boolean(dati.titolo.trim() && dati.cliente.trim() && dati.ufficio && rgValido)
  const chiudi = () => { setDati(VUOTO); setProvato(false); onChiudi() }
  const crea = () => {
    setProvato(true)
    if (!completo) return
    onCrea(dati)
    setDati(VUOTO)
    setProvato(false)
  }
  return (
    <Dialog isOpen={aperto} onOpenChange={(valore) => { if (!valore) chiudi() }} purpose="form" width={600}>
      <div className="prova-astryx-modulo">
        <div className="prova-astryx-titoli">
          <Text type="large" weight="semibold" as="h2" display="block">Nuovo fascicolo</Text>
          <Text color="secondary" display="block">I campi contrassegnati sono obbligatori. Nulla viene salvato in questa prova.</Text>
        </div>
        <TextInput label="Titolo del fascicolo" isRequired value={dati.titolo}
          onChange={(valore) => setDati({ ...dati, titolo: valore })}
          status={provato && !dati.titolo.trim() ? { type: 'error', message: 'Indica il titolo del fascicolo.' } : undefined} />
        <div className="prova-astryx-modulo-due">
          <TextInput label="Cliente" isRequired value={dati.cliente}
            onChange={(valore) => setDati({ ...dati, cliente: valore })}
            status={provato && !dati.cliente.trim() ? { type: 'error', message: 'Indica il cliente.' } : undefined} />
          <TextInput label="Numero di ruolo (R.G.)" isRequired description="Formato numero/anno, per esempio 1234/2026"
            value={dati.rg} onChange={(valore) => setDati({ ...dati, rg: valore })}
            status={provato && !rgValido ? { type: 'error', message: 'Scrivi il numero come numero/anno.' } : undefined} />
        </div>
        <div className="prova-astryx-modulo-due">
          <Selector label="Ufficio giudiziario" isRequired hasClear options={uffici} value={dati.ufficio}
            onChange={(valore) => setDati({ ...dati, ufficio: valore })}
            status={provato && !dati.ufficio ? { type: 'error', message: "Scegli l'ufficio giudiziario." } : undefined} />
          <DateInput label="Prima udienza" isOptional weekStartsOn="mon" format={(valore: string) => dataItaliana(valore)}
            min={oggi as never} value={dati.udienza as never}
            onChange={(valore: unknown) => setDati({ ...dati, udienza: (valore as string | null) ?? null })} />
        </div>
        <div className="prova-astryx-modulo-azioni">
          <Button label="Annulla" variant="secondary" onClick={chiudi} />
          <Button label="Crea il fascicolo" variant="primary" onClick={crea} />
        </div>
      </div>
    </Dialog>
  )
}

function ElencoFascicoli() {
  const oggi = oggiRoma()
  const [fascicoli, setFascicoli] = useState<Fascicolo[]>(FASCICOLI_DI_PROVA)
  const [ricerca, setRicerca] = useState('')
  const [stato, setStato] = useState<string | null>(null)
  const [ufficio, setUfficio] = useState<string | null>(null)
  const [soloUdienzeVicine, setSoloUdienzeVicine] = useState(false)
  const [pagina, setPagina] = useState(1)
  const [nuovo, setNuovo] = useState(false)
  const [creato, setCreato] = useState('')

  const uffici = useMemo(() => [...new Set(fascicoli.map((f) => f.ufficio))].sort((a, b) => a.localeCompare(b, 'it')), [fascicoli])
  const vicina = (f: Fascicolo) => Boolean(f.udienza) && giorniDa(oggi, f.udienza) >= 0 && giorniDa(oggi, f.udienza) <= 30
  const trovati = useMemo(() => {
    const testo = ricerca.trim().toLowerCase()
    return fascicoli.filter((f) => (!stato || f.stato === stato) && (!ufficio || f.ufficio === ufficio)
      && (!soloUdienzeVicine || vicina(f))
      && (!testo || [f.titolo, f.cliente, f.ufficio, f.rg].some((v) => v.toLowerCase().includes(testo))))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fascicoli, ricerca, stato, ufficio, soloUdienzeVicine, oggi])
  const { sortedData, sortConfig } = useTableSortableState<Fascicolo>({ data: trovati })
  const ordinamento = useTableSortable<Fascicolo>(sortConfig)
  const pagine = Math.max(1, Math.ceil(sortedData.length / PER_PAGINA))
  const paginaValida = Math.min(pagina, pagine)
  const visibili = sortedData.slice((paginaValida - 1) * PER_PAGINA, paginaValida * PER_PAGINA)
  const filtriAttivi = Boolean(ricerca || stato || ufficio || soloUdienzeVicine)

  const sintesi = [
    { etichetta: 'Fascicoli aperti', valore: fascicoli.filter((f) => f.stato === 'Aperto').length, filtra: () => { setStato('Aperto'); setSoloUdienzeVicine(false) } },
    { etichetta: 'In attesa', valore: fascicoli.filter((f) => f.stato === 'In attesa').length, filtra: () => { setStato('In attesa'); setSoloUdienzeVicine(false) } },
    { etichetta: 'Udienze nei prossimi 30 giorni', valore: fascicoli.filter(vicina).length, filtra: () => { setStato(null); setSoloUdienzeVicine(true) } },
    { etichetta: 'Sospesi', valore: fascicoli.filter((f) => f.stato === 'Sospeso').length, filtra: () => { setStato('Sospeso'); setSoloUdienzeVicine(false) } },
  ]

  const colonne: TableColumn<Fascicolo>[] = [
    {
      key: 'titolo', header: 'Fascicolo', sortable: true,
      renderCell: (f) => (
        <span className="prova-astryx-cella-titolo">
          <Text weight="semibold">{f.titolo}</Text>
          <Text color="secondary" size="sm">R.G. {f.rg}</Text>
        </span>
      ),
    },
    { key: 'cliente', header: 'Cliente', sortable: true },
    { key: 'ufficio', header: 'Ufficio giudiziario', sortable: true },
    { key: 'stato', header: 'Stato', sortable: true, renderCell: (f) => <Badge variant={COLORE[f.stato]} label={f.stato} /> },
    { key: 'udienza', header: 'Prossima udienza', sortable: true, renderCell: (f) => <ProssimaUdienza data={f.udienza} oggi={oggi} /> },
    { key: 'azioni', header: 'Azioni', renderCell: (f) => <Button label="Apri" variant="secondary" size="sm" aria-label={`Apri il fascicolo ${f.titolo}`} /> },
  ]

  const azzera = () => { setRicerca(''); setStato(null); setUfficio(null); setSoloUdienzeVicine(false); setPagina(1) }

  return (
    <div className="prova-astryx-pagina">
      <Stack direction="vertical" gap={5}>
        <div className="prova-astryx-intestazione">
          <div className="prova-astryx-titoli">
            <Text color="secondary" size="sm" weight="semibold" display="block">Studio legale · Pratiche</Text>
            <Text type="display-3" as="h1" display="block">Fascicoli</Text>
            <Text color="secondary" display="block">Le pratiche dello studio con stato, ufficio giudiziario e prossima udienza.</Text>
          </div>
          <div className="prova-astryx-azioni">
            <Button label="Esporta l'elenco" variant="secondary" />
            <Button label="Nuovo fascicolo" variant="primary" onClick={() => setNuovo(true)} />
          </div>
        </div>

        {creato ? (
          <Banner status="success" title="Fascicolo creato" description={`«${creato}» è stato aggiunto all'elenco della prova.`}
            isDismissable dismissLabel="Chiudi l'avviso" onDismiss={() => setCreato('')} />
        ) : null}

        <div className="prova-astryx-sintesi">
          {sintesi.map((voce) => (
            <ClickableCard key={voce.etichetta} label={`Mostra: ${voce.etichetta}`} onClick={() => { voce.filtra(); setPagina(1) }}>
              <span className="prova-astryx-riquadro">
                <Text type="display-3" display="block">{String(voce.valore)}</Text>
                <Text color="secondary" display="block">{voce.etichetta}</Text>
              </span>
            </ClickableCard>
          ))}
        </div>

        <Card padding={4}>
          <div className="prova-astryx-filtri">
            <TextInput type="search" label="Cerca per fascicolo, cliente, ufficio o R.G." value={ricerca}
              onChange={(valore) => { setRicerca(valore); setPagina(1) }} />
            <Selector label="Stato" hasClear options={STATI} value={stato}
              onChange={(valore) => { setStato(valore); setPagina(1) }} />
            <Selector label="Ufficio giudiziario" hasClear options={uffici} value={ufficio}
              onChange={(valore) => { setUfficio(valore); setPagina(1) }} />
            <Button label="Azzera i filtri" variant="ghost" isDisabled={!filtriAttivi} onClick={azzera} />
          </div>
        </Card>

        <Text color="secondary" display="block">
          {soloUdienzeVicine ? 'Solo fascicoli con udienza nei prossimi 30 giorni. ' : ''}
          {`Fascicoli trovati: ${sortedData.length} su ${fascicoli.length}.`}
        </Text>

        {visibili.length ? (
          <Table data={visibili} columns={colonne} idKey="id" plugins={{ sortable: ordinamento }} />
        ) : (
          <EmptyState title="Nessun fascicolo trovato" description="Modifica la ricerca o azzera i filtri."
            actions={<Button label="Azzera i filtri" variant="secondary" onClick={azzera} />} />
        )}

        {pagine > 1 ? (
          <Pagination page={paginaValida} totalPages={pagine} totalItems={sortedData.length} pageSize={PER_PAGINA} onChange={setPagina} />
        ) : null}
      </Stack>

      <ModuloNuovoFascicolo aperto={nuovo} uffici={uffici} oggi={oggi} onChiudi={() => setNuovo(false)}
        onCrea={(dati) => {
          setFascicoli((elenco) => [{
            id: `F-${String(elenco.length + 1).padStart(3, '0')}`, titolo: dati.titolo.trim(), cliente: dati.cliente.trim(),
            ufficio: dati.ufficio ?? '', rg: dati.rg.trim(), stato: 'Aperto', udienza: dati.udienza ?? '',
          }, ...elenco])
          setCreato(dati.titolo.trim())
          setNuovo(false)
          azzera()
        }} />
    </div>
  )
}

const meta = {
  title: 'Prova Astryx/Elenco fascicoli',
  parameters: { layout: 'fullscreen' },
} satisfies Meta

export default meta
type Story = StoryObj<typeof meta>

export const ConAstryxNeutro: Story = {
  name: 'Elenco fascicoli con Astryx',
  render: () => <ConAstryx><ElencoFascicoli /></ConAstryx>,
}
