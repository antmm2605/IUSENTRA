/**
 * Voce attiva del menu laterale: si accende una sola voce per pagina.
 *
 * Una voce resta attiva sulle pagine figlie del proprio indirizzo («Calendario» su /agenda/2026-12-19), ma non
 * quando un'altra voce del menu ha un indirizzo più specifico per quella pagina: su /agenda/note è attiva solo
 * «Le mie note», non anche «Calendario» (collaudo del 19/12/2026).
 */
export function voceMenuAttiva(href: string, path: string, hrefDelMenu: readonly string[]): boolean {
  if (path === href) return true
  if (!path.startsWith(`${href}/`)) return false
  return !hrefDelMenu.some((altro) => altro.length > href.length && altro.startsWith(`${href}/`) && (path === altro || path.startsWith(`${altro}/`)))
}
