// Schermata «chiamata» del colloquio con Lex nella shell dello studio: sul telefono a tutto schermo, sul computer
// come scheda al centro della pagina (stessa presentazione: avatar, durata, stato, sottotitoli, tasti).
// Il motore resta quello di lex-colloquio.js: questo modulo aggiunge soltanto la presentazione
// da telefonata (avatar, durata, stato, sottotitoli) e tasti che comandano i pulsanti del motore.
const root = document.getElementById('lex-colloquio')
const dialog = root?.querySelector('dialog')
const telefono = () => matchMedia('(max-width: 920px), (pointer: coarse)').matches

if (root && dialog && document.body.classList.contains('react-shell-page')) {
  const voce = dialog.querySelector('[data-voce]')
  const fine = dialog.querySelector('[data-fine]')
  const stato = dialog.querySelector('[role=status]')
  const risposta = dialog.querySelector('[data-risposta]')
  const domanda = dialog.querySelector('[data-domanda]')

  const testa = document.createElement('div')
  testa.className = 'lex-chiamata__testa'
  testa.innerHTML = '<span class="lex-chiamata__durata">00:00</span>' +
    '<div class="lex-chiamata__avatar" aria-hidden="true"></div>' +
    '<strong class="lex-chiamata__nome">Lex</strong>' +
    '<span class="lex-chiamata__stato" aria-live="polite">Chiamata in corso…</span>'
  const sottotitoli = document.createElement('p')
  sottotitoli.className = 'lex-chiamata__sottotitoli'
  const tasti = document.createElement('div')
  tasti.className = 'lex-chiamata__tasti'
  tasti.innerHTML =
    '<button type="button" data-chiamata="muto" aria-pressed="false"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4"/></svg><b>Muto</b></button>' +
    '<button type="button" data-chiamata="testo" aria-pressed="false"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg><b>Testo</b></button>'
  const riaggancia = document.createElement('button')
  riaggancia.type = 'button'
  riaggancia.className = 'lex-chiamata__riaggancia'
  riaggancia.setAttribute('aria-label', 'Riaggancia')
  dialog.prepend(testa)
  dialog.append(sottotitoli, tasti, riaggancia)

  const durata = testa.querySelector('.lex-chiamata__durata')
  const etichetta = testa.querySelector('.lex-chiamata__stato')
  const muto = tasti.querySelector('[data-chiamata=muto]')
  const testo = tasti.querySelector('[data-chiamata=testo]')
  let inizio = 0, timer = 0, silenziato = false

  // Stati del motore detti come in una telefonata.
  function fase() {
    const s = (stato?.textContent || '').trim()
    if (silenziato) return 'Microfono disattivato'
    if (/sta parlando|preparo la voce/i.test(s)) return 'Lex sta parlando'
    if (/in ascolto|attendo il microfono/i.test(s)) return 'Ti ascolto…'
    if (/trascrivo|verifico|controllo|momento|attimo|consulto|verifica/i.test(s)) return 'Lex sta pensando…'
    return s || 'Chiamata in corso…'
  }
  function aggiorna() {
    etichetta.textContent = fase()
    dialog.dataset.fase = /parlando/.test(etichetta.textContent) ? 'parla'
      : /ascolto/.test(etichetta.textContent) ? 'ascolto' : /pensando/.test(etichetta.textContent) ? 'pensa' : ''
    sottotitoli.textContent = ((risposta?.textContent && risposta.dataset.voce) || risposta?.textContent || domanda?.textContent || '').trim()
  }
  const osservatore = new MutationObserver(aggiorna)
  for (const nodo of [stato, risposta, domanda].filter(Boolean)) {
    osservatore.observe(nodo, {childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['data-voce']})
  }

  function apri() {
    dialog.classList.add('is-chiamata')
    dialog.classList.toggle('is-scrivania', !telefono())
    dialog.classList.remove('is-testo')
    silenziato = false
    muto.setAttribute('aria-pressed', 'false')
    testo.setAttribute('aria-pressed', 'false')
    inizio = Date.now()
    clearInterval(timer)
    timer = setInterval(() => {
      const s = Math.floor((Date.now() - inizio) / 1000)
      durata.textContent = String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0')
    }, 1000)
    try { navigator.vibrate?.(40) } catch { /* nessuna vibrazione */ }
    aggiorna()
  }
  function chiudi() {
    clearInterval(timer)
    dialog.classList.remove('is-chiamata', 'is-testo', 'is-scrivania')
  }
  new MutationObserver(() => (dialog.open ? apri() : chiudi())).observe(dialog, {attributes: true, attributeFilter: ['open']})

  // Muto: ferma l'ascolto del motore; riattivando riparte l'ascolto.
  muto.addEventListener('click', () => {
    const attivo = voce && voce.textContent.trim() !== 'Avvia voce'
    if (!silenziato && attivo) voce.click()
    if (silenziato && voce && voce.textContent.trim() === 'Avvia voce') voce.click()
    silenziato = !silenziato
    muto.setAttribute('aria-pressed', String(silenziato))
    muto.querySelector('b').textContent = silenziato ? 'Riattiva' : 'Muto'
    aggiorna()
  })
  testo.addEventListener('click', () => {
    const acceso = dialog.classList.toggle('is-testo')
    testo.setAttribute('aria-pressed', String(acceso))
  })
  riaggancia.addEventListener('click', () => fine?.click())
}
