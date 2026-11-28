// Indirizzi della casella unica «Cerca norme, sentenze e prassi»: la pagina principale della Ricerca giuridica e gli
// indirizzi storici della stessa ricerca (/ricerca-legale/ricerca, /legal-intelligence, /legal-intelligence/ricerca).
const ROTTE = new Set(['/ricerca-legale', '/ricerca-legale/ricerca', '/legal-intelligence', '/legal-intelligence/ricerca'])

export function isRicercaUnicaRoute(routeKey: string) {
  return ROTTE.has((routeKey || '').replace(/\/+$/, '').toLowerCase())
}
