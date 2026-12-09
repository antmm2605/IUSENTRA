"""Verificatori di confronto: pubblicazione dopo la lettura, GET solo SQL."""
from __future__ import annotations
import logging
import hashlib
import json
from pct.discordanze_letture_repository import RegistroDiscordanze
from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

logger = logging.getLogger(__name__)


class StudioNonIdentificato(RuntimeError):
    """Nessuno studio identificato (studio unico o contesto mancante): le discordanze non si calcolano (V48)."""


def repository(*, sola_lettura=False):
    tenant = tenant_corrente()
    if not tenant or tenant in {'single-studio','default'}:
        raise StudioNonIdentificato('Studio non identificato per la verifica delle discordanze')
    return RegistroDiscordanze(registro_corrente(sola_lettura=sola_lettura)), tenant


def verifica_discordanze_fascicolo(fascicolo):
    from pct.archivio_letture.confronto_cliente import discordanza_codice_fiscale, discordanza_nome
    from pct.archivio_letture.parti_fascicolo import parti_lette, stesso_nome
    from web.helpers import get_clienti
    from web.services.archivio_letture_runtime import fatti_fascicolo
    repo, tenant = repository()
    client_id = str(getattr(fascicolo,'id_cliente','') or '')
    cliente = get_clienti().get(client_id) if client_id else None
    cf = str(getattr(cliente,'codice_fiscale','') or '').strip().upper()
    nome = str(getattr(cliente, 'nome_completo', '') or fascicolo.nome_cliente).strip()
    # Il confronto usa le prove di ogni originale. La vista canonica fonde
    # le copie e può conservare ciascun coassistito sotto un documento diverso.
    fatti = fatti_fascicolo(fascicolo, categoria='parte', canonico=False)
    docs = {d.id: d for d in fascicolo.documenti}
    assistiti = []
    for fatto in fatti:
        parti = parti_lette([fatto])
        if len(parti) == 1 and parti[0].ruolo == 'assistito' and fatto.oggetto_id in docs:
            assistiti.append((fatto, parti[0]))
    atti_con_cliente = {
        (fatto.oggetto_id, fatto.sha256)
        for fatto, parte in assistiti
        if fatto.sha256 and parte.verifica in {'verificata', 'corretta'} and stesso_nome(parte.nome, nome)
    }
    fonti_nome = []
    for fatto, parte in assistiti:
        # Nello stesso originale possono essere presenti più parti assistite.
        stesso_cf = bool(cf and parte.codice_fiscale == cf)
        if (fatto.oggetto_id, fatto.sha256) in atti_con_cliente and not stesso_cf:
            continue
        if discordanza_nome(parte.nome, nome, citazione=fatto.contesto, cf_anagrafica=cf):
            fonti_nome.append({'id': fatto.oggetto_id, 'sha256': fatto.sha256,
                               'valore': parte.nome, 'citazione': fatto.contesto[:300]})
    if nome and assistiti:
        pubblica_discordanza_nome_cliente(fascicolo, nome, fonti_nome, cf_anagrafica=cf)
    voci = []
    if cf:
        docs = {d.id:d for d in fascicolo.documenti}
        sources = []
        values = set()
        for fatto in fatti:
            parti = parti_lette([fatto])
            if len(parti) != 1 or parti[0].ruolo != 'assistito' or not stesso_nome(parti[0].nome,fascicolo.nome_cliente):
                continue
            actual = parti[0].codice_fiscale
            # Un codice che non supera il carattere di controllo è una lettura sbagliata, non un dato diverso.
            if not discordanza_codice_fiscale(actual, cf):
                continue
            doc = docs.get(fatto.oggetto_id)
            if not doc:
                continue
            values.add(actual)
            sources.append({'id':doc.id,'sha256':fatto.sha256,'label':doc.nome,
                            'href':f'/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza',
                            'valore':actual,'citazione':fatto.contesto[:300]})
        unique = {(s['id'],s['sha256'],s['valore']):s for s in sources}
        if unique:
            voci.append({'chiave':client_id,'codice':'cf_cliente_atto','titolo':'Codice fiscale discordante',
                         'fascicoloId':fascicolo.id,'fascicolo':fascicolo.titolo,
                         'cliente':fascicolo.nome_cliente,'clienteId':client_id,
                         'rg':f'{fascicolo.numero_rg}/{fascicolo.anno_rg}',
                         'numeroFascicolo':str(getattr(fascicolo,'numero','') or ''),
                         'valoreAnagrafica':cf,'valoriAtto':sorted(values),
                         'fonti':sorted(unique.values(),key=lambda s:s['id']),
                         'nota':'I valori non coincidono. Confronta il documento originale con la scheda cliente; il software non corregge automaticamente nessuno dei due.'})
    # L'assenza del cliente/CF non dimostra che una discordanza precedente
    # sia stata risolta: conserva l'avviso finché è possibile rifare il confronto.
    if cf:
        repo.riconcilia(tenant,fascicolo.id,'cf_cliente_atto',voci)


def pubblica_discordanza_nome_cliente(fascicolo, nome_anagrafica, fonti, *, cf_anagrafica=''):
    """Materializza un confronto provato; non modifica cliente o collegamenti.

    Le fonti vengono dai motori condivisi o da una riconvalida puntuale già
    verificata. L'assenza di fatti non invoca questa funzione e non supera
    una discordanza precedente. La GET della top bar resta soltanto SQL.
    """
    from pct.archivio_letture.confronto_cliente import discordanza_nome
    repo, tenant = repository()
    docs = {str(d.id):d for d in fascicolo.documenti}
    prove = {}
    for fonte in fonti:
        doc = docs.get(str(fonte.get('id') or ''))
        valore = str(fonte.get('valore') or '').strip()
        # L'impronta dei fatti letti dall'archivio porta il prefisso «archivio:» (impronta del file conservato).
        impronta = str(fonte.get('sha256') or '').strip().lower().removeprefix('archivio:')
        if doc is None or not valore or len(impronta) != 64 or any(c not in '0123456789abcdef' for c in impronta):
            # Una fonte non verificabile si scarta: non deve interrompere la lettura del fascicolo (07/11/2026).
            logger.warning('Confronto del nome: fonte senza documento o impronta verificabile, ignorata (%s)', fascicolo.id)
            continue
        if not discordanza_nome(valore, nome_anagrafica, citazione=fonte.get('citazione'), cf_anagrafica=cf_anagrafica):
            continue
        prove[(doc.id, impronta, valore)] = {
            'id':doc.id, 'sha256':impronta, 'label':doc.nome, 'valore':valore,
            'href':f'/fascicoli/{fascicolo.id}/documenti/{doc.id}/visualizza',
            'citazione':str(fonte.get('citazione') or '')[:300],
        }
    voci = []
    if prove:
        numero, anno = str(fascicolo.numero_rg or ''), str(fascicolo.anno_rg or '')
        voci.append({
            'chiave':f'{fascicolo.id_cliente}:nome', 'codice':'nome_cliente_atto',
            'titolo':'Nome e cognome discordanti', 'fascicoloId':fascicolo.id,
            'fascicolo':fascicolo.titolo, 'cliente':nome_anagrafica,
            'clienteId':fascicolo.id_cliente, 'rg':f'{numero}/{anno}' if numero and anno else 'da acquisire',
            'numeroFascicolo':str(getattr(fascicolo,'numero','') or ''),
            'valoreAnagrafica':nome_anagrafica,
            'valoriAtto':sorted({p['valore'] for p in prove.values()}),
            'fonti':sorted(prove.values(), key=lambda p:(p['id'],p['sha256'],p['valore'])),
            'nota':'Confronta la grafia nell’originale con la procura o un documento di identità, '
                   'usando il codice fiscale per verificare a chi si riferisce. Correggi il dato solo dopo il riscontro.',
        })
    repo.riconcilia(tenant, fascicolo.id, 'nome_cliente_atto', voci)


def ancora_discordante(voce):
    """Le regole di confronto correnti applicate a una discordanza già registrata (sola lettura).

    Le discordanze aperte con regole superate (enti al posto del cliente, secondo nome, codici fiscali letti
    male) si chiudono alla rilettura del fascicolo; finché questa non è avvenuta non si mostrano più
    (verifica del 01/11/2026: 11 delle 13 discordanze erano false).
    """
    from pct.archivio_letture.confronto_cliente import discordanza_codice_fiscale, discordanza_nome
    codice = str(voce.get('codice') or '')
    anagrafica = str(voce.get('valoreAnagrafica') or '')
    fonti = list(voce.get('fonti') or [])
    if codice == 'nome_cliente_atto':
        return any(discordanza_nome(f.get('valore'), anagrafica, citazione=f.get('citazione')) for f in fonti) or (
            not fonti and any(discordanza_nome(v, anagrafica) for v in voce.get('valoriAtto') or []))
    if codice == 'cf_cliente_atto':
        return any(discordanza_codice_fiscale(v, anagrafica) for v in voce.get('valoriAtto') or [])
    return True


def riepilogo_discordanze(page=1):
    repo, tenant = repository(sola_lettura=True)
    result = repo.aperte(tenant,page=page)
    vere = [voce for voce in result['voci'] if ancora_discordante(voce)]
    result['totale'] = max(0, int(result.get('totale') or 0) - (len(result['voci']) - len(vere)))
    result['voci'] = vere
    from web.services.controllo_studio_letture import repository as letture
    from web.services.registro_letture_runtime import utente_corrente_id
    archivio = letture(sola_lettura=True)
    viste = archivio.viste(utente_corrente_id())
    result['nonLette'] = int(archivio.non_viste(utente_corrente_id()))
    for voce in result['voci']:
        voce['giaLetta'] = viste.get((voce['fascicoloId'],voce['codice'],voce['chiave'])) == voce['revisione']
    result['ok'] = True
    return result
