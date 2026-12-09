"""La consegna: l'archivio dà il fatto al presidio, il presidio scrive e conferma.

È l'atto che chiude la catena. I due motori leggono e scrivono i fatti
nell'archivio; l'archivio sa quali presìdi usano quali fatti; qui glieli
consegna. Il presidio che ha un registro proprio — lo scadenziario, l'agenda —
ci scrive una riga e **conferma** indicando quale riga ha creato. Da quel
momento l'archivio non gli ripropone più quel fatto: niente doppioni, e il
giro si ferma.

Tre esiti, tutti dichiarati, nessuno silenzioso:

- **consegnato**: il presidio ha scritto la riga, e il riferimento la ritrova;
- **non pertinente**: il presidio ha guardato e non la scrive, perché quel dato
  è già nel suo registro (una scadenza per quella data esiste già) o perché non
  lo riguarda. Non torna più;
- **rifiutato**: il presidio non è riuscito a scriverla. Il motivo resta e al
  giro successivo si riprova.

Si consegnano solo i fatti che il collaudo ha **verificato** o che l'avvocato
ha **corretto**: una data soltanto plausibile non finisce nello scadenziario
senza che nessuno l'abbia confermata, si chiede nel riquadro delle conferme.

Base normativa delle scadenze create: le stesse del fatto d'origine (termini
processuali del c.p.c. e del D.Lgs. 149/2022); la riga creata resta una
proposta da confermare, non un termine calcolato d'ufficio.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any

from pct.archivio_letture.distribuzione import PRESIDI_CHE_SCRIVONO
from pct.registro_letture import RegistroLetture
from pct.registro_letture.controller_modello import PrenotazionePersa
from pct.ora_italiana import oggi_roma

logger = logging.getLogger(__name__)

# Le scadenze e gli appuntamenti nati da una lettura si riconoscono da questa
# etichetta: l'avvocato deve poter vedere che cosa ha scritto il software.
ORIGINE = "archivio delle letture"
NOTA_CONSEGNA = "Creata dalla lettura automatica dei documenti: da confermare."


def _testo(valore: Any) -> str:
    return " ".join(str(valore or "").split()).strip()


def _giorno(valore: Any) -> str:
    giorno = _testo(valore)[:10]
    if len(giorno) == 10 and giorno[4] == "-" and giorno[7] == "-":
        try:
            date.fromisoformat(giorno)
        except ValueError:
            return ""
        return giorno
    return ""


def _ora(fatto: Any) -> str:
    """L'ora letta insieme alla data, se il motore l'ha trovata: «2026-11-10T09:30»."""
    valore = _testo(getattr(fatto, "valore", ""))
    return valore[11:16] if len(valore) >= 16 and valore[10] == "T" else ""


def _dati_note_scritte(fatto: Any) -> dict[str, str]:
    """Restituisce la modalità solo quando deriva da prova/istituto espliciti."""
    prove = list(getattr(fatto, "prove", []) or [])
    modalita = next((p for p in prove if p.get("codice") == "modalita_note" and p.get("esito") == "ok"), None)
    istituto = next((str(p.get("dettaglio") or "") for p in prove if p.get("codice") == "istituto" and p.get("esito") == "ok"), "")
    etichetta = _testo(getattr(fatto, "etichetta", "")).casefold()
    if not (modalita or istituto == "note_127_ter" or any(x in etichetta for x in ("note in sostituzione", "note scritte"))):
        return {}
    ora = _ora(fatto) or _testo((modalita or {}).get("ora_termine"))[:5]
    return {"hearing_mode": "note_scritte", "hearing_time": ora, "legal_due_at": _giorno(fatto.valore) + (f"T{ora}:00" if ora else "")}


# ---- scadenziario ----------------------------------------------------------

def _modalita_termine(testo: str) -> str:
    from pct.archivio_letture.identita_eventi import adempimento_da_testo
    return adempimento_da_testo(testo)


def _stato(riga: Any) -> str:
    return str(getattr(getattr(riga, "stato", ""), "value", getattr(riga, "stato", ""))).upper()


def _stessa_scadenza(riga: Any, fatto: Any) -> bool:
    if _stato(riga) in {"ANNULLATO", "ANNULLATA", "CANCELLATO"} or _giorno(riga.data_scadenza) != _giorno(fatto.valore):
        return False
    testo = _testo(getattr(riga, "titolo", "")) + " " + _testo(getattr(riga, "note", ""))
    if fatto.id and "ARCHIVIO_FATTO:" + fatto.id in testo:
        return True
    # Anche una scadenza manuale richiede lo stesso adempimento: la sola data
    # non autorizza a sopprimere una notifica o un altro termine distinto.
    from pct.archivio_letture.identita_eventi import adempimento_fatto
    modalita = adempimento_fatto(fatto)
    if "ARCHIVIO_FATTO:" in testo:
        # Voce già creata dall'archivio: lo stesso provvedimento letto da un'altra copia (allegato PEC,
        # documento del fascicolo) o una data generica «Termine del …» nello stesso giorno è lo stesso
        # adempimento, salvo che i due testi indichino adempimenti diversi.
        modalita = modalita or _modalita_termine(f"{_testo(getattr(fatto, 'etichetta', ''))} {_testo(getattr(fatto, 'contesto', ''))}")
        della_riga = _modalita_termine(f"{_testo(getattr(riga, 'titolo', ''))} {_testo(getattr(riga, 'descrizione', ''))}")
        return not modalita or not della_riga or modalita == della_riga
    if modalita:
        return modalita == _modalita_termine(getattr(riga, "titolo", ""))
    return bool(fatto.oggetto_id and fatto.oggetto_id in testo and _testo(riga.titolo) == _testo(fatto.etichetta))


def _consegna_scadenziario(fascicolo: Any, fatti: list[Any]) -> list[dict[str, str]]:
    """Consegna per fatto, tipo e fonte: due adempimenti nello stesso giorno restano distinti."""
    from pct.scadenziario import TipoTermine
    from web.helpers import get_scadenziario
    from pct.formatting import format_date_it
    from web.services.consegna_destinatari_sql import identita_destinazione, snapshot_destinatario
    from web.services.registro_letture_runtime import tenant_corrente

    fid = _testo(fascicolo.id)
    gestore = snapshot_destinatario(get_scadenziario(), "scadenziario", fascicolo_id=fid)
    tenant = tenant_corrente()
    esistenti = list(gestore.tutte(id_fascicolo=fid, solo_aperte=False))
    esiti = []
    for fatto in fatti:
        giorno = _giorno(fatto.valore)
        if not giorno:
            esiti.append({"fatto_id":fatto.id, "stato":"non_pertinente", "motivo":"Il fatto non porta una data di calendario."})
            continue
        stessa = next((s for s in esistenti if _stessa_scadenza(s, fatto)), None)
        if stessa:
            testo_esistente = _testo(getattr(stessa, "note", ""))
            automatico_stesso_fatto = bool(fatto.id and "ARCHIVIO_FATTO:" + fatto.id in testo_esistente)
            esiti.append({
                "fatto_id": fatto.id,
                "stato": "consegnato" if automatico_stesso_fatto else "non_pertinente",
                "riferimento": stessa.id,
                "motivo": "Stesso adempimento già registrato; fonte collegata senza duplicarlo.",
            })
            continue
        if giorno < oggi_roma().isoformat():
            esiti.append({"fatto_id":fatto.id, "stato":"non_pertinente", "motivo":"Data storica del " + format_date_it(giorno) + ": conservata nella lettura, senza creare una nuova urgenza."})
            continue
        destination_id = identita_destinazione(tenant, fid, "scadenziario", fatto.id)
        precedente = next((s for s in esistenti if s.id == destination_id or
                           "ARCHIVIO_FATTO:" + fatto.id in str(getattr(s, "note", "") or "")), None)
        if precedente:
            esiti.append({"fatto_id": fatto.id, "stato": "rifiutato", "riferimento": precedente.id,
                          "motivo": "La riga già consegnata differisce dal fatto corrente: verifica la rettifica, senza creare un duplicato."})
            continue
        modalita = _modalita_termine(fatto.etichetta + " " + fatto.contesto)
        # La parola «termine» non ne prova la natura perentoria.
        from pct.archivio_letture.adempimenti import perentorieta_documentata
        perentorio = perentorieta_documentata(fatto)
        tipo = TipoTermine.TERMINE_PERENTORIO if perentorio else TipoTermine.DEPOSITO_ATTO if modalita == "deposito_note" else TipoTermine.ADEMPIMENTO
        nota = "Data verificata nell’archivio delle letture. Creata dalla lettura automatica dei documenti: da confermare.\nARCHIVIO_FATTO:" + fatto.id + "\nFonte: " + fatto.tipo + ":" + fatto.oggetto_id
        try:
            dati_note = _dati_note_scritte(fatto)
            nuova = gestore.nuova(
                id=destination_id, titolo=fatto.etichetta[:120] or "Termine letto dai documenti",
                tipo=tipo, data_scadenza=giorno, id_fascicolo=fid,
                descrizione=fatto.contesto[:300], note=nota, perentorio=perentorio,
                hearing_mode=dati_note.get("hearing_mode", ""),
                hearing_time=dati_note.get("hearing_time", ""),
                hearing_mode_source=(f"{fatto.tipo}:{fatto.oggetto_id}" if dati_note else ""),
                legal_due_at=dati_note.get("legal_due_at", ""),
            )
            esistenti.append(nuova)
            esiti.append({"fatto_id":fatto.id, "stato":"consegnato", "riferimento":nuova.id})
        except Exception as exc:
            esiti.append({"fatto_id":fatto.id, "stato":"rifiutato", "motivo":f"{type(exc).__name__}: {exc}"[:200]})
    return esiti


# ---- agenda ----------------------------------------------------------------

def _procedimento(fascicolo: Any) -> str:
    """Il riferimento con cui l'agenda lega un impegno al fascicolo: il numero di ruolo.

    L'appuntamento non ha un campo «fascicolo»: il legame passa dal campo
    `procedimento`, dove lo studio scrive «RG numero/anno».
    """
    numero = _testo(getattr(fascicolo, "numero_rg", ""))
    anno = _testo(getattr(fascicolo, "anno_rg", ""))
    if numero and anno:
        return f"RG {numero}/{anno}"
    return _testo(getattr(fascicolo, "numero", "")) or _testo(getattr(fascicolo, "titolo", ""))[:60]


def _consegna_agenda(fascicolo: Any, fatti: list[Any]) -> list[dict[str, str]]:
    """Una vera udienza richiede data e ora lette: nessun orario inventato."""
    from pct.agenda import TipoAppuntamento
    from pct.agenda_eventi_equivalenti import evento_udienza, ora_da_confermare, riunisci_fonte
    from web.helpers import get_agenda
    from web.services.consegna_destinatari_sql import identita_destinazione, snapshot_destinatario
    from web.services.registro_letture_runtime import tenant_corrente

    gestore = snapshot_destinatario(get_agenda(), "agenda")
    tenant, fid = tenant_corrente(), _testo(fascicolo.id)
    procedimento = _procedimento(fascicolo)
    from pct.pec_case_identity import case_identity_evidence
    candidati = [a for a in gestore.tutti() if _testo(a.procedimento) == procedimento
                 and (not _testo(a.id_fascicolo) or _testo(a.id_fascicolo) == fid)
                 and _stato(a) not in {"ANNULLATO", "CANCELLATO"}]
    esistenti = []
    identita_incomplete = []
    for appuntamento in candidati:
        profile = {"numero_ruolo_certificato": _testo(appuntamento.procedimento),
                   "cliente": _testo(getattr(appuntamento, "cliente", "")),
                   "ufficio": _testo(getattr(appuntamento, "tribunale", "")),
                   "cliente_origine": "agenda: anagrafica dell'appuntamento"}
        identity = case_identity_evidence(profile, fascicolo)
        if all(identity[key] for key in ("rg_match", "client_name_match", "office_match")) and not identity["conflicts"]:
            esistenti.append(appuntamento)
        elif not profile["cliente"] or not profile["ufficio"]:
            identita_incomplete.append(appuntamento)
    esiti = []
    for fatto in fatti:
        giorno, ora = _giorno(fatto.valore), _ora(fatto)
        # Ora compatibile anche con la voce di un'altra fonte che ha l'ora «da confermare» (segnaposto):
        # l'ora letta nei documenti la sostituisce, senza creare una seconda voce.
        stessa = next((a for a in esistenti if evento_udienza(a) and _giorno(a.data_ora) == giorno and (not ora or str(a.data_ora)[11:16] == ora or ora_da_confermare(a))), None)
        if stessa:
            if ora and ora_da_confermare(stessa):
                stessa = riunisci_fonte(gestore, stessa, fonte="ARCHIVIO_FATTO:" + fatto.id, data_ora=f"{giorno}T{ora}:00", ora_certa=True)
            esiti.append({"fatto_id":fatto.id, "stato":"consegnato", "riferimento":stessa.id, "motivo":"Udienza già presente con data e ora concordanti."})
            continue
        incompleta = next((a for a in identita_incomplete if evento_udienza(a) and _giorno(a.data_ora) == giorno and (not ora or str(a.data_ora)[11:16] == ora)), None)
        if incompleta:
            esiti.append({"fatto_id": fatto.id, "stato": "rifiutato", "riferimento": incompleta.id,
                          "motivo": "Appuntamento con lo stesso R.G., giorno e ora ma identità incompleta: verifica cliente e ufficio prima di creare una seconda voce."})
            continue
        if not giorno or giorno < oggi_roma().isoformat():
            esiti.append({"fatto_id":fatto.id, "stato":"non_pertinente", "motivo":"Data storica conservata nella lettura; non si crea un appuntamento passato."})
            continue
        if not ora:
            esiti.append({"fatto_id":fatto.id, "stato":"rifiutato", "motivo":"La fonte indica il giorno ma non l’orario: l’udienza resta visibile nel fascicolo con ora da acquisire."})
            continue
        destination_id = identita_destinazione(tenant, fid, "agenda", fatto.id)
        precedente = next((a for a in gestore.tutti() if a.id == destination_id or
                           "ARCHIVIO_FATTO:" + fatto.id in str(getattr(a, "note", "") or "")), None)
        if precedente:
            esiti.append({"fatto_id": fatto.id, "stato": "rifiutato", "riferimento": precedente.id,
                          "motivo": "L’appuntamento già consegnato differisce dal fatto corrente: verifica la rettifica, senza creare un duplicato."})
            continue
        try:
            nuova = gestore.aggiungi(id=destination_id, id_fascicolo=fid, titolo=fatto.etichetta[:120] or "Udienza letta dai documenti", tipo=TipoAppuntamento.UDIENZA, data_ora=f"{giorno}T{ora}:00", luogo=_testo(fascicolo.tribunale), allow_overlap=True, procedimento=procedimento, tribunale=_testo(fascicolo.tribunale), cliente=_testo(fascicolo.nome_cliente), id_cliente=_testo(fascicolo.id_cliente), note="Data e ora verificate nell’archivio.\nARCHIVIO_FATTO:" + fatto.id + "\nFonte: " + fatto.tipo + ":" + fatto.oggetto_id)
            esistenti.append(nuova)
            esiti.append({"fatto_id":fatto.id, "stato":"consegnato", "riferimento":nuova.id})
        except Exception as exc:
            esiti.append({"fatto_id":fatto.id, "stato":"rifiutato", "motivo":f"{type(exc).__name__}: {exc}"[:200]})
    return esiti


def _consegna_parti(fascicolo: Any, fatti: list[Any]) -> list[dict[str, str]]:
    from web.services.parti_lette_runtime import consegna_parti

    return consegna_parti(fascicolo, fatti)


def _consegna_dati_fascicolo(fascicolo: Any, fatti: list[Any]) -> list[dict[str, str]]:
    from web.services.giudice_fascicolo_runtime import consegna_giudice
    return consegna_giudice(fascicolo, fatti)


CONSEGNATARI = {"scadenziario": _consegna_scadenziario, "agenda": _consegna_agenda, "parti": _consegna_parti, "dati_fascicolo": _consegna_dati_fascicolo}


# ---- il giro di consegna ----------------------------------------------------

def riconcilia_consegne(
    fascicolo: Any,
    registro: RegistroLetture,
    tenant: str,
    *,
    applica: bool = True,
) -> dict[str, Any]:
    """Rettifica proposte automatiche intatte con fonti respinte o rimosse.

    La ricerca usa sia i fatti grezzi sia la vista canonica. Se l'identità
    canonica è cambiata dopo la riconvalida, il riferimento della consegna e
    giorno/campo permettono di ritrovare le fonti; una riga modificata
    dall'avvocato resta intatta e viene segnalata per verifica. ``applica=False``
    produce lo stesso piano senza scrivere agenda, scadenziario o consegne.
    """
    from pct.archivio_letture import fatti_canonici
    from web.helpers import get_scadenziario, get_agenda

    fid = _testo(getattr(fascicolo, "id", ""))
    grezzi = registro.fatti_storici(tenant, fid)
    canonici = fatti_canonici(grezzi)
    fatti = {f.id: f for f in [*grezzi, *canonici]}
    oggetti = {(o.tipo, o.oggetto_id): o for o in registro.oggetti(tenant, fid, solo_presenti=False)}
    def fonte_rimossa(fatto: Any) -> bool:
        oggetto = oggetti.get((fatto.tipo, fatto.oggetto_id))
        return oggetto is not None and not oggetto.presente and fatto.verifica != 'corretta'
    scadenziario, agenda = get_scadenziario(), get_agenda()
    scadenze = {s.id: s for s in scadenziario.tutte(id_fascicolo=fid, solo_aperte=False)}
    appuntamenti = {a.id: a for a in agenda.tutti()}
    conti: dict[str, Any] = {
        "scadenze_rettificate": 0,
        "agenda_rettificata": 0,
        "da_verificare": 0,
        "da_rettificare": [],
        "dry_run": not applica,
    }

    def fonti_respinte(consegna: Any, riga: Any) -> list[Any]:
        fatto = fatti.get(consegna.fatto_id)
        if fatto is not None:
            return [fatto] if fatto.verifica in {"respinta", "ignorata"} or fonte_rimossa(fatto) else []
        giorno = _giorno(getattr(riga, "data_scadenza", "") if consegna.presidio == "scadenziario" else getattr(riga, "data_ora", ""))
        campi = {"termine", "costituzione"} if consegna.presidio == "scadenziario" else {"udienza"}
        fonti = [f for f in grezzi if f.categoria == "data" and f.campo in campi and _giorno(f.valore) == giorno]
        return fonti if fonti and all(f.verifica in {"respinta", "ignorata"} or fonte_rimossa(f) for f in fonti) else []

    def riga_automatica_integra(consegna: Any, riga: Any, fonti: list[Any]) -> bool:
        if riga is None:
            return False
        stato = _stato(riga)
        atteso = "APERTO" if consegna.presidio == "scadenziario" else "PROGRAMMATO"
        if stato != atteso or getattr(riga, 'id_utente_responsabile', ''):
            return False
        nota = str(getattr(riga, "note", "") or "")
        prime_righe = (
            {"Data verificata nell’archivio delle letture.", "Data verificata nell’archivio delle letture. " + NOTA_CONSEGNA}
            if consegna.presidio == "scadenziario"
            else {"Data e ora verificate nell’archivio."}
        )
        righe_nota = nota.splitlines()
        if len(righe_nota) != 3 or righe_nota[0] not in prime_righe or righe_nota[1] != "ARCHIVIO_FATTO:" + consegna.fatto_id or not righe_nota[2].startswith("Fonte: "):
            return False
        giorno = _giorno(getattr(riga, "data_scadenza", "") if consegna.presidio == "scadenziario" else getattr(riga, "data_ora", ""))
        compatibili = [f for f in fonti if _giorno(f.valore) == giorno and _testo(f.etichetta)[:120] == _testo(getattr(riga, "titolo", ""))]
        return bool(compatibili)

    for consegna in registro.consegne(tenant, fid):
        if consegna.stato != "consegnato" or consegna.presidio not in {"scadenziario", "agenda"}:
            continue
        riga = scadenze.get(consegna.riferimento) if consegna.presidio == "scadenziario" else appuntamenti.get(consegna.riferimento)
        fonti = fonti_respinte(consegna, riga)
        if not fonti:
            continue
        if not riga_automatica_integra(consegna, riga, fonti):
            conti["da_verificare"] += 1
            continue
        motivo = ('Il documento sorgente è stato rimosso dal fascicolo; la proposta automatica non è più sostenuta da una fonte corrente.' if any(fonte_rimossa(f) for f in fonti) else next((
            str(p.get("dettaglio") or "")
            for fatto in fonti for p in reversed(fatto.prove)
            if p.get("esito") in {"respinta", "errore"} and p.get("dettaglio")
        ), "La fonte corrente non conferma più il dato consegnato."))
        conti["da_rettificare"].append({
            "presidio": consegna.presidio,
            "riferimento": consegna.riferimento,
            "fatto_id": consegna.fatto_id,
            "motivo": motivo,
        })
        if not applica:
            continue
        import json
        import uuid
        from pct.document_intelligence.models import utc_now
        from web.services.document_intelligence_runtime import build_document_ai_service
        repository = build_document_ai_service().repository
        if repository.backend_kind not in {'sqlite', 'postgresql'}:
            raise RuntimeError('Rettifica interrotta: il registro delle operazioni SQL non è disponibile.')
        audit_id = "rettifica-consegna-" + uuid.uuid4().hex
        evidenza = {
            "versione": "2026.10.05.riconciliazione.v3", "presidio": consegna.presidio,
            "riferimento": riga.id, "fatto_id": consegna.fatto_id, "motivo": motivo,
            "stato_precedente": _stato(riga),
            "fonti": [{"fatto_id": f.id, "tipo": f.tipo, "oggetto_id": f.oggetto_id,
                       "sha256": f.sha256, "verifica": f.verifica,
                       "rimossa": fonte_rimossa(f)} for f in fonti],
        }
        repository.append_audit_event({
            "id": audit_id, "tenant_id": tenant, "fascicolo_id": fid,
            "document_id": None, "user_id": "archivio_letture",
            "event_type": "archive.delivery_reconciliation", "timestamp": utc_now(),
            "status": "planned", "payload": evidenza,
        })
        nota = str(getattr(riga, "note", "") or "") + "\nRettifica automatica della lettura: " + motivo
        if consegna.presidio == "scadenziario":
            originale_trace = str(getattr(riga, "trace_json", "") or "[]")
            try:
                traccia = json.loads(originale_trace)
            except (TypeError, ValueError):
                traccia = [{"storico": originale_trace}]
            if not isinstance(traccia, list):
                traccia = [{"storico": traccia}]
            traccia.append({"operazione": evidenza["versione"], "audit_id": audit_id, **evidenza})
            from pct.scadenze_rettifiche_repository import ScadenzeRettificheRepository
            from web.helpers import _studio_db
            backend = _studio_db('SCADENZIARIO_DB')
            ScadenzeRettificheRepository(backend).annulla_proposta(riga, nota=nota, traccia=traccia)
            # Il JSON è soltanto il mirror rigenerato dopo la scrittura primaria.
            from pct import cache as mirror_cache
            righe_correnti = backend.fetchall_readonly('SELECT id,dati_json FROM scadenze')
            mirror_cache.save(scadenziario.db_path, {str(item['id']): json.loads(item['dati_json']) for item in righe_correnti})
            conti["scadenze_rettificate"] += 1
        else:
            from pct.agenda import StatoAppuntamento
            agenda.modifica(riga.id, stato=StatoAppuntamento.ANNULLATO, note=nota)
            conti["agenda_rettificata"] += 1
        registro.segna_consegna(
            tenant, fid, consegna.fatto_id, consegna.presidio,
            stato="non_pertinente", riferimento=riga.id,
            motivo="Proposta automatica annullata: " + motivo,
            versione_presidio="2026.10.05.riconciliazione.v3",
        )
        repository.append_audit_event({
            "id": audit_id + "-esito", "tenant_id": tenant, "fascicolo_id": fid,
            "document_id": None, "user_id": "archivio_letture",
            "event_type": "archive.delivery_reconciliation", "timestamp": utc_now(),
            "status": "applied", "payload": {"audit_id": audit_id, **evidenza},
        })
    if applica and (conti["scadenze_rettificate"] or conti["agenda_rettificata"]):
        from web.services.lettura_cache import invalida_lettura
        invalida_lettura(fid)
    return conti



def riconcilia_modalita_note(fascicolo: Any, registro: RegistroLetture, tenant: str, *, applica: bool = False) -> dict[str, Any]:
    """Allinea ora e modalità delle sole proposte PEC automatiche ancora intatte."""
    import json
    from web.helpers import get_agenda, get_scadenziario

    fid = _testo(getattr(fascicolo, "id", ""))
    oggetti = {(o.tipo, o.oggetto_id): o.impronta for o in registro.oggetti(tenant, fid)}
    fatti = [
        f for f in registro.fatti(tenant, fid, verifiche=("verificata", "corretta"))
        if oggetti.get((f.tipo, f.oggetto_id)) == f.sha256 and f.campo == "termine" and _dati_note_scritte(f).get("hearing_time")
    ]
    per_giorno: dict[str, list[Any]] = {}
    for fatto in fatti:
        per_giorno.setdefault(_giorno(fatto.valore), []).append(fatto)
    scadenziario, agenda = get_scadenziario(), get_agenda()
    piano = []
    for scadenza in scadenziario.tutte(id_fascicolo=fid, solo_aperte=False):
        giorno = _giorno(scadenza.data_scadenza)
        marker = f"PEC_AUDIT:docpresidio:{fid}:"
        note = str(getattr(scadenza, "note", "") or "")
        fonte = re.search(re.escape(marker) + r"([^:\n]+):termine:" + re.escape(giorno), note)
        fatto = next((f for f in per_giorno.get(giorno, []) if fonte and f.oggetto_id == fonte.group(1)), None)
        if not fatto or _stato(scadenza) != "APERTO" or getattr(scadenza, "deadline_profile_code", "") != "PEC_AUTO_PRESIDIO" or getattr(scadenza, "source_event_type", "") != "fascicolo_documenti_audit" or _modalita_termine(scadenza.titolo) != "deposito_note":
            continue
        dati = _dati_note_scritte(fatto)
        appuntamento_id = getattr(scadenza, "id_appuntamento", "")
        appuntamento = agenda.get(appuntamento_id) if appuntamento_id else None
        if appuntamento_id and not (appuntamento is not None and _stato(appuntamento) == "PROGRAMMATO" and str(getattr(appuntamento, "tipo", "").value) == "SCADENZA" and _giorno(appuntamento.data_ora) == giorno and getattr(appuntamento, "external_profile_id", "") == "pec_scadenziario" and marker in str(getattr(appuntamento, "note", "") or "")):
            continue
        if getattr(scadenza, "hearing_mode", "") == "note_scritte" and getattr(scadenza, "hearing_time", "") == dati["hearing_time"] and (appuntamento is None or (appuntamento.hearing_mode == "note_scritte" and appuntamento.hearing_time == dati["hearing_time"] and str(appuntamento.data_ora)[11:16] == dati["hearing_time"])):
            continue
        voce = {"scadenza_id": scadenza.id, "appuntamento_id": getattr(appuntamento, "id", ""), "fatto_id": fatto.id, "giorno": giorno, "ora": dati["hearing_time"]}
        piano.append(voce)
        if not applica:
            continue
        try:
            traccia = json.loads(getattr(scadenza, "trace_json", "") or "[]")
        except (TypeError, ValueError):
            traccia = [{"storico": getattr(scadenza, "trace_json", "")}]
        if not isinstance(traccia, list):
            traccia = [{"storico": traccia}]
        traccia.append({"origine": "archivio_letture", "operazione": "modalita_note_scritte", "versione": "2026.09.21.v1", "fatto_id": fatto.id, "fonte": f"{fatto.tipo}:{fatto.oggetto_id}", "ora_termine": dati["hearing_time"]})
        scadenziario.aggiorna(scadenza.id, hearing_mode="note_scritte", hearing_time=dati["hearing_time"], hearing_mode_source=f"{fatto.tipo}:{fatto.oggetto_id}", legal_due_at=dati["legal_due_at"], trace_json=json.dumps(traccia, ensure_ascii=False))
        if appuntamento is not None:
            agenda.modifica(appuntamento.id, data_ora=f"{giorno}T{dati['hearing_time']}:00", hearing_mode="note_scritte", hearing_time=dati["hearing_time"], note=(str(appuntamento.note or "") + "\nModalità e ora riconciliate dalla fonte documentale verificata: deposito note scritte.").strip())
    if applica and piano:
        from web.services.lettura_cache import invalida_lettura
        invalida_lettura(fid)
    return {"dry_run": not applica, "da_rettificare": piano, "rettificate": len(piano) if applica else 0}


def riconcilia_adempimenti(
    fascicolo: Any, registro: RegistroLetture, tenant: str, *, applica: bool = True,
    lettura: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggiorna solo scadenze automatiche con prova documentale concordante.

    Le note possono essere riscontrate dalla Lettura, che collega il decreto,
    l'atto depositato, la conferma di consegna e l'accettazione della stessa busta.
    L'archivio conserva anche il riscontro dei provvedimenti che attestano il deposito.
    Conserva note, riferimenti e audit. Nessun cambiamento al flusso deposito.
    """
    import json
    from pct.archivio_letture.adempimenti import perentorieta_documentata, prove_note_depositate
    from pct.agenda import StatoAppuntamento
    from web.helpers import get_agenda, get_scadenziario
    fid = _testo(fascicolo.id)
    fatti = []
    prove = []
    conclusioni = []
    if lettura is None:
        oggetti = {(o.tipo, o.oggetto_id): o for o in registro.oggetti(tenant, fid)}
        fatti = [f for f in registro.fatti(tenant, fid, verifiche=("verificata", "corretta"))
                 if (f.tipo, f.oggetto_id) in oggetti and f.sha256 == oggetti[(f.tipo, f.oggetto_id)].impronta]
        prove = prove_note_depositate(fatti)
    else:
        conclusioni = [v for v in (lettura.get("ragionamento") or {}).get("conclusioni") or []
                       if v.get("codice") == "note_127ter"]
        if not any(v.get("stato") == "fatto" and v.get("prova_deposito") for v in conclusioni):
            return {"completate": [], "perentorieta": []}
    scadenziario, agenda = get_scadenziario(), get_agenda()
    scadenze = list(scadenziario.tutte(id_fascicolo=fid, solo_aperte=False))
    esito = {"completate": [], "perentorieta": []}
    for s in scadenze:
        if _stato(s) != "APERTO" or _modalita_termine(_testo(s.titolo)) != "deposito_note":
            continue
        automatica = getattr(s, "deadline_profile_code", "") == "PEC_AUTO_PRESIDIO" and "PEC_AUDIT:" in s.note
        automatica = automatica or ("ARCHIVIO_FATTO:" in s.note and "Data verificata nell’archivio" in s.note)
        if not automatica:
            continue
        giorno = _giorno(s.data_scadenza)
        letture_del_giorno = [v for v in conclusioni if (v.get("termine") or {}).get("scadenza_iso") == giorno]
        esatte = [v for v in letture_del_giorno if v.get("stato") == "fatto" and v.get("prova_deposito")]
        scadenze_del_giorno = [x for x in scadenze if _giorno(x.data_scadenza) == giorno and _stato(x) == "APERTO"
                              and _modalita_termine(_testo(x.titolo)) == "deposito_note"] if esatte else []
        prova = next((p for p in prove if p["giorno"] == giorno), None)
        depositi = []
        if prova:
            precedenti = [_giorno(x.data_scadenza) for x in scadenze if _modalita_termine(_testo(x.titolo)) == "deposito_note" and _giorno(x.data_scadenza) < giorno]
            limite = max(precedenti, default="0001-01-01")
            depositi = [d for d in list(getattr(fascicolo, "depositi_pct", []) or []) if _stato(d) == "ACCETTATO_CANCELLERIA" and _modalita_termine("deposito " + _testo(getattr(d, "nome_atto_principale", ""))) == "deposito_note" and limite < _giorno(getattr(d, "timestamp", "")) <= giorno]
        tipo_rettifica = ""
        if len(esatte) == len(letture_del_giorno) == len(scadenze_del_giorno) == 1:
            voce = esatte[0]
            tipo_rettifica = "note_depositate"
            evidenza = {**voce["prova_deposito"], "decreto_id": (voce.get("letto") or {}).get("documento_id")}
            nota = voce["prova_o_motivo"]
            esito["completate"].append(s.id)
        elif prova and depositi:
            tipo_rettifica = "note_depositate"
            evidenza = {**prova, "depositi_accettati": sorted(d.id for d in depositi)}
            nota = "Adempimento riscontrato: il provvedimento dà atto del deposito delle note scritte; la cancelleria ne ha accettato il deposito. Fonte: " + prova["tipo"] + ":" + prova["oggetto_id"] + "; SHA-256: " + prova["sha256"] + "; fatti: " + ", ".join(prova["fatti"]) + "; depositi: " + ", ".join(evidenza["depositi_accettati"]) + "."
            esito["completate"].append(s.id)
        elif not s.perentorio:
            perentori = [f for f in fatti if _giorno(f.valore) == giorno and perentorieta_documentata(f)]
            if not perentori:
                continue
            tipo_rettifica = "perentorieta_documentata"
            evidenza = {"fatti": [f.id for f in perentori], "fonti": [{"tipo": f.tipo, "oggetto_id": f.oggetto_id, "sha256": f.sha256, "estratto": f.contesto} for f in perentori]}
            nota = "Natura perentoria indicata espressamente nel provvedimento: " + ", ".join(f.id for f in perentori) + "."
            esito["perentorieta"].append(s.id)
        if not applica or not tipo_rettifica:
            continue
        try:
            traccia = json.loads(s.trace_json or "[]")
        except (ValueError, TypeError):
            traccia = [{"storico": s.trace_json}]
        if not isinstance(traccia, list):
            traccia = [{"storico": traccia}]
        traccia.append({"origine": "archivio_letture", "operazione": tipo_rettifica, "versione": "2026.09.17.v1", "prova": evidenza})
        scadenziario.aggiorna(s.id, trace_json=json.dumps(traccia, ensure_ascii=False), **({"perentorio": True, "note": (s.note + "\n" + nota).strip()} if tipo_rettifica == "perentorieta_documentata" else {}))
        if tipo_rettifica == "note_depositate":
            scadenziario.completa(s.id, note=nota)
            appuntamento = agenda.get(getattr(s, "id_appuntamento", "")) if getattr(s, "id_appuntamento", "") else None
            if appuntamento and _stato(appuntamento) == "PROGRAMMATO" and _giorno(appuntamento.data_ora) == giorno and _modalita_termine(appuntamento.titolo) == "deposito_note" and _testo(appuntamento.procedimento) == _procedimento(fascicolo):
                agenda.modifica(appuntamento.id, stato=StatoAppuntamento.COMPLETATO, note=(appuntamento.note + "\n" + nota).strip())
    if applica and any(esito.values()):
        from web.services.lettura_cache import invalida_lettura
        invalida_lettura(fid)
    return esito


def riconcilia_notifiche_ordinate(fascicolo: Any, lettura: dict[str, Any]) -> list[str]:
    """Chiude proposte e termini automatici della stessa ordinanza già eseguita."""
    from pct.agenda import StatoAppuntamento
    from pct.scadenziario import StatoTermine
    from web.helpers import get_agenda, get_scadenziario

    fid = str(fascicolo.id)
    prove = {}
    for voce in (lettura.get("ragionamento") or {}).get("conclusioni") or ():
        if voce.get("codice") != "notifica_ordinata" or voce.get("stato") != "fatto" or not voce.get("prova_notifica"):
            continue
        oid = (voce.get("letto") or {}).get("documento_id")
        giorno = (voce.get("termine") or {}).get("scadenza_iso")
        if oid and giorno:
            prove[(oid, giorno)] = voce
    if not prove:
        return []
    scadenziario, agenda = get_scadenziario(), get_agenda()
    marcatori = re.compile(
        rf"(?m)^(?:PEC_DOCUMENT_PRESIDIO|PEC_AUDIT):docpresidio:{re.escape(fid)}:([^:\s]+):termine:"
        r"(\d{4}-\d{2}-\d{2})(?::[^\s]+)?\s*$"
    )
    completate = []
    for scadenza in scadenziario.tutte(id_fascicolo=fid, solo_aperte=False):
        if scadenza.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO, StatoTermine.BOZZA, StatoTermine.COMPLETATO}:
            continue
        if not re.search(r"\b(?:notificare|notifica|notificazione|rinnovazione)\b", str(scadenza.titolo or ""), re.I):
            continue
        ancore = set(marcatori.findall(str(scadenza.note or "")))
        if len(ancore) != 1:
            continue
        chiave = next(iter(ancore))
        prova = prove.get(chiave)
        if not prova or chiave[1] != _giorno(scadenza.data_scadenza):
            continue
        riscontro = prova["prova_o_motivo"]
        fonti = prova["prova_notifica"]
        nota = f"{riscontro}\nOrdinanza {chiave[0]}, PEC {fonti['invio_id']}, accettazione {fonti['accettazione_id']}, consegne {', '.join(fonti['consegne_ids'])}."
        if scadenza.stato != StatoTermine.COMPLETATO:
            scadenziario.completa(scadenza.id, note=nota)
            completate.append(scadenza.id)
        appuntamento = agenda.get(scadenza.id_appuntamento) if scadenza.id_appuntamento else None
        tipo_appuntamento = getattr(appuntamento, "tipo", "")
        if (appuntamento and _stato(appuntamento) == "PROGRAMMATO"
                and _testo(getattr(tipo_appuntamento, "value", tipo_appuntamento)).upper() == "SCADENZA"
                and _giorno(appuntamento.data_ora) == chiave[1] and chiave in marcatori.findall(appuntamento.note or "")):
            agenda.modifica(appuntamento.id, stato=StatoAppuntamento.COMPLETATO, note=(appuntamento.note + "\n" + nota).strip())
            if scadenza.id not in completate:
                completate.append(scadenza.id)
    return completate


def _consegna_prenotata(fascicolo: Any, *, registro: RegistroLetture, tenant: str, applica_riconciliazioni: bool = True) -> dict[str, Any]:
    """Consegna ai presìdi i fatti che spettano loro e non hanno ancora preso.

    Non rilegge nulla: prende i fatti dall'archivio, chiede al presidio di
    scriverli, registra la conferma. A consegne chiuse questa funzione non ha
    più niente da fare e il giro si ferma.
    """
    from pct.archivio_letture.deduplica import fatti_canonici

    fascicolo_id = _testo(getattr(fascicolo, "id", ""))
    esito: dict[str, Any] = {"fascicolo_id": fascicolo_id, "presidi": {}, "consegnati": 0, "non_pertinenti": 0, "rifiutati": 0}
    if not fascicolo_id:
        return esito
    esito["riconciliazione"] = riconcilia_consegne(fascicolo, registro, tenant, applica=applica_riconciliazioni)
    esito["modalita_note"] = riconcilia_modalita_note(fascicolo, registro, tenant, applica=applica_riconciliazioni)
    esito["adempimenti"] = riconcilia_adempimenti(fascicolo, registro, tenant, applica=applica_riconciliazioni)
    from web.services.rettifiche_letture_storiche import riconcilia_storico
    esito["riconciliazione_storica"] = riconcilia_storico(fascicolo, registro, tenant, applica=applica_riconciliazioni)
    from web.services.rettifiche_termini_runtime import riconcilia_termini_riletti
    esito["termini_riletti"] = riconcilia_termini_riletti(fascicolo, registro, tenant, applica=applica_riconciliazioni)
    sostituite = {(r["documento"], r["data"]) for r in esito["termini_riletti"].get("fonti_udienze_sostituite", [])}
    tutti = fatti_canonici(registro.fatti(tenant, fascicolo_id, verifiche=("verificata", "corretta")))
    for presidio in PRESIDI_CHE_SCRIVONO:
        spettanti = [fatto for fatto in tutti if presidio.gli_serve(fatto)]
        da_prendere = registro.da_consegnare(tenant, fascicolo_id, presidio.nome, spettanti)
        # Il vecchio confronto sul solo giorno non registrava il riferimento:
        # riconciliare quelle consegne con le identità semantiche attuali.
        da_rivedere = {c.fatto_id for c in registro.consegne(tenant, fascicolo_id) if c.presidio == presidio.nome and c.versione_presidio != presidio.versione and c.stato == "non_pertinente" and not c.riferimento}
        aggiunti = {f.id for f in da_prendere}
        da_prendere.extend(f for f in spettanti if f.id in da_rivedere and f.id not in aggiunti)
        if not da_prendere:
            esito["presidi"][presidio.nome] = {"spettanti": len(spettanti), "consegnati": 0, "non_pertinenti": 0, "rifiutati": 0}
            continue
        consegnatario = CONSEGNATARI.get(presidio.nome)
        storiche = []
        try:
            if presidio.nome == "agenda" and sostituite:
                da_consegnare = []
                for fatto in da_prendere:
                    if (fatto.oggetto_id, _giorno(fatto.valore)) in sostituite:
                        storiche.append({
                            "fatto_id": fatto.id, "stato": "non_pertinente",
                            "motivo": "Il provvedimento sostituisce la comparizione con un distinto termine per le note.",
                        })
                    else:
                        da_consegnare.append(fatto)
                da_prendere = da_consegnare
            if consegnatario is None:
                raise RuntimeError("Il presidio non ha un destinatario configurato.")
            risultati = storiche + (consegnatario(fascicolo, da_prendere) if da_prendere else [])
        except PrenotazionePersa:
            raise
        except Exception as exc:
            # Il presidio non ha potuto lavorare: i fatti restano da consegnare
            # e il motivo si registra su ciascuno, così si riprova al giro dopo.
            logger.exception("Consegna al presidio %s non riuscita per il fascicolo %s", presidio.nome, fascicolo_id)
            risultati = storiche + [
                {"fatto_id": fatto.id, "stato": "rifiutato", "motivo": f"{type(exc).__name__}: {exc}"[:200]}
                for fatto in da_prendere
            ]
        conteggi = {"spettanti": len(spettanti), "consegnati": 0, "non_pertinenti": 0, "rifiutati": 0}
        fatti_attesi = {f.id: f for f in spettanti if f.id in {v["fatto_id"] for v in storiche} or f in da_prendere}
        riferiti = [str(r.get("fatto_id") or "") for r in risultati]
        if len(riferiti) != len(set(riferiti)) or set(riferiti) != set(fatti_attesi):
            raise RuntimeError("Il presidio non ha restituito una conferma distinta per ogni fatto.")
        for riga in risultati:
            stato = str(riga.get("stato") or "rifiutato")
            # Un errore di conferma deve interrompere il lotto: il prossimo
            # tentativo ritrova la destinazione, non dichiara un falso successo.
            registro.segna_consegna(
                tenant, fascicolo_id, str(riga.get("fatto_id") or ""), presidio.nome,
                stato=stato, riferimento=str(riga.get("riferimento") or ""),
                motivo=str(riga.get("motivo") or ""), versione_presidio=presidio.versione,
                fatto=fatti_attesi[str(riga.get("fatto_id") or "")],
            )
            chiave = {"consegnato": "consegnati", "non_pertinente": "non_pertinenti", "rifiutato": "rifiutati"}.get(stato, "rifiutati")
            conteggi[chiave] += 1
            esito[chiave] += 1
        esito["presidi"][presidio.nome] = conteggi
    if esito["consegnati"]:
        from web.services.lettura_cache import invalida_lettura

        invalida_lettura(fascicolo_id)
    return esito


def consegna_fascicolo(fascicolo: Any, *, registro: RegistroLetture | None = None, applica_riconciliazioni: bool = True) -> dict[str, Any]:
    """Un proprietario per il lotto, fatti correnti e ricevute persistenti."""
    from pct.registro_letture.consegne_prenotazioni import prenota, pubblicazione, rilascia
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente

    registro = registro or registro_corrente()
    tenant, fid = tenant_corrente(), _testo(getattr(fascicolo, "id", ""))
    if not fid:
        return {"fascicolo_id": "", "presidi": {}, "consegnati": 0, "non_pertinenti": 0, "rifiutati": 0}
    claim = prenota(registro, tenant, fid)
    if claim is None:
        return {"fascicolo_id": fid, "presidi": {}, "consegnati": 0, "non_pertinenti": 0,
                "rifiutati": 0, "in_corso": True, "errore": "Consegna già in corso da un altro lavoratore."}
    try:
        with pubblicazione(registro, claim):
            return _consegna_prenotata(fascicolo, registro=registro, tenant=tenant,
                                       applica_riconciliazioni=applica_riconciliazioni)
    except BaseException:
        try:
            rilascia(registro, claim)
        except PrenotazionePersa:
            pass
        raise


__all__ = ["CONSEGNATARI", "NOTA_CONSEGNA", "ORIGINE", "consegna_fascicolo", "riconcilia_modalita_note"]
