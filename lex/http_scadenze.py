"""Consultazione delle scadenze registrate nello Scadenziario."""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import quote, urlencode

from .formatting.ui_payloads import direct_answer_payload
from .periodo_consultazione import estrai_periodo_con_limiti

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|elenca(?:mi)?|leggi(?:mi)?|quali sono|quali (?:ho|abbiamo)|che)\s+"
    r"(?:(?P<tutte>tutte)\s+)?(?:le\s+)?scadenze\b"
    r"(?:\s+(?P<vista>aperte|scadute|imminenti|completate|tutte|critiche|alte|avanzate|operative|PEC|da presidiare|esiti udienza)\b)?",
    re.I,
)
_ESPORTA_SCADENZE = re.compile(
    r"(?:esporta|scarica)\s+((?:tutte\s+)?(?:le\s+)?scadenze.*?)\s+(?:in\s+)?(csv|pdf|ical|ics)[.!?]?",
    re.I,
)
_FORMATI_ESPORTAZIONE = {
    "csv": ("/scadenziario/export.csv", "CSV"), "pdf": ("/scadenziario/pdf", "PDF"),
    "ical": ("/scadenziario/export.ics", "iCal"), "ics": ("/scadenziario/export.ics", "iCal"),
}
_PER_PAGINA = 8


def _filtri_scadenze(question: str, oggi: date) -> tuple[dict[str, str], str, int] | str | None:
    richiesta = _RICHIESTA.match(question)
    if not richiesta:
        return None
    testo = question[richiesta.end():].strip(" ?.!")
    testo = re.sub(r"^(?:(?:ho|abbiamo)\b\s*|in scadenziario\b\s*)+", "", testo, flags=re.I)
    pagina = re.search(r"(?:^|\s)pagina ([1-9]\d{0,4})$", testo, re.I)
    if pagina:
        testo = testo[:pagina.start()].strip()
    testo, *clausole = (parte.strip() for parte in testo.split(";"))
    filtri = {"vista": (richiesta["vista"] or richiesta["tutte"] or "aperte").lower().replace(" ", "_")}
    facoltativi = {"solo perentorie": "perentorio", "solo calcolo avanzato": "avanzate", "solo operative": "operative"}
    from pct.scadenziario import PrioritaTermine, TipoTermine

    for clausola in clausole:
        nome = clausola.casefold()
        if flag := facoltativi.get(nome):
            filtri[flag] = "1"
            continue
        if valore := re.fullmatch(r"(tipo|priorit[àa]|fascicolo|cerca)\s+(.+)", clausola, flags=re.I):
            chiave = valore[1].casefold().replace("à", "a")
            if chiave == "cerca":
                chiave = "q"
            if chiave in filtri:
                return "Indica ciascun filtro dello Scadenziario una sola volta."
            if chiave in {"fascicolo", "q"}:
                filtri[chiave] = valore[2].strip(' “„”«»"')
            else:
                opzione = (TipoTermine if chiave == "tipo" else PrioritaTermine)
                try:
                    filtri[chiave] = opzione(valore[2].strip().upper().replace(" ", "_")).value
                except ValueError:
                    return f"Il filtro {chiave} non corrisponde a un valore dello Scadenziario."
            continue
        return "Usa filtri come «tipo deposito memoria», «priorità alta», «fascicolo ID …» o «solo perentorie»."

    try:
        periodo = estrai_periodo_con_limiti(testo, oggi)
    except ValueError:
        return "Indica una data valida per consultare lo Scadenziario."
    if periodo:
        posizione, inizio, fine = periodo
        testo = testo[:posizione].strip()
        if inizio and fine and inizio > fine:
            return "La data iniziale deve precedere o coincidere con quella finale."
        if inizio:
            filtri["dal"] = inizio.isoformat()
        if fine:
            filtri["al"] = fine.isoformat()
    cliente = re.fullmatch(r"(?:per\s+(?:il\s+)?|del\s+)cliente\s+(.+)", testo, re.I)
    fascicolo = re.fullmatch(r"(?:(?:del|nel|per il) fascicolo|della pratica)\s+(.+)", testo, re.I)
    if fascicolo:
        if "fascicolo" in filtri:
            return "Indica ciascun filtro dello Scadenziario una sola volta."
        riferimento = fascicolo[1].strip(' “„”«»"')
        if not riferimento:
            return "Indica il titolo, il numero interno o l’ID del fascicolo."
        filtri["fascicolo"] = riferimento
    elif testo and not cliente:
        return "Indica il cliente, il fascicolo o il periodo. Per esempio «Mostrami le scadenze aperte del cliente Mario Rossi questa settimana»."
    return filtri, cliente[1].strip(' “„”«»"') if cliente else "", int(pagina[1]) if pagina else 1


def esporta_scadenze_filtrate_http_payload(question: str) -> dict | None:
    match = _ESPORTA_SCADENZE.fullmatch(question.strip())
    if not match or re.fullmatch(r"(?:le )?scadenze", match[1], re.I):
        return None
    return scadenze_http_payload(question)


def scadenze_http_payload(question: str) -> dict | None:
    from pct.formatting import DISPLAY_TIMEZONE

    esporta = _ESPORTA_SCADENZE.fullmatch(question.strip())
    ricerca = question
    if esporta:
        selezione = re.sub(r"^tutte (?:le )?scadenze", "scadenze tutte", esporta[1], flags=re.I)
        ricerca = "Mostra " + selezione
    richiesta = _filtri_scadenze(ricerca, datetime.now(DISPLAY_TIMEZONE).date())
    if richiesta is None:
        return None

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_scadenziario
    from web.services.clienti_visibilita import loader_clienti_visibili
    from web.services.react_scadenziario_bridge import _row
    from web.services.scadenziario_export_filtri import scadenze_visibili_filtrate

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="scadenze_registrate")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("scadenziario.leggi"):
        return risposta("Il profilo attivo non consente di consultare lo Scadenziario.")
    if isinstance(richiesta, str):
        return risposta(richiesta)
    filtri, riferimento, pagina = richiesta
    id_cliente = ""
    if riferimento:
        clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
        candidati = clienti_per_riferimento(list(clienti), normalize_text(riferimento))
        if not candidati:
            return risposta("Non ho trovato una scheda cliente visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede cliente visibili corrispondono. Indica il codice fiscale o l’ID della scheda.")
        id_cliente = candidati[0].id

    if fascicolo := filtri.pop("fascicolo", ""):
        from .fascicolo_accesso import fascicoli_per_riferimento

        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare i fascicoli.")
        pratiche = fascicoli_per_riferimento(get_fascicoli(), fascicolo)
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Per un RG ambiguo, specifica l’ufficio giudiziario.")
        filtri["id_fascicolo"] = pratiche[0].id

    if esporta and pagina != 1:
        return risposta("L’esportazione include tutte le pagine dei risultati. Rimuovi il numero di pagina.")
    filtri_export = {**filtri, "id_cliente": id_cliente} if id_cliente else filtri
    risultati, fascicoli = scadenze_visibili_filtrate(get_scadenziario(), get_fascicoli, utente, filtri_export)
    if esporta:
        if not risultati:
            return risposta("Non risultano scadenze registrate visibili con questi filtri.")
        percorso, formato = _FORMATI_ESPORTAZIONE[esporta[2].casefold()]
        quantita = "1 scadenza visibile" if len(risultati) == 1 else f"{len(risultati)} scadenze visibili"
        return risposta(f"Esportazione {formato} per {quantita}.", [{
            "type": "actions", "title": "Scadenziario", "items": [{
                "label": f"Scarica {formato}", "href": percorso + "?" + urlencode(filtri_export),
            }],
        }])
    parametri = urlencode(filtri_export)
    fonte = {"type": "actions", "title": "Fonte", "items": [{
        "label": "Apri lo Scadenziario", "href": f"/scadenziario?{parametri}",
    }]}
    if not risultati:
        return risposta("Non risultano scadenze registrate visibili con questi filtri.", [fonte])
    totale = (len(risultati) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"Le scadenze sono disponibili in {totale} pagine.", [fonte])
    richiesta_base = re.sub(r"\s+pagina [1-9]\d{0,4}$", "", question.strip().rstrip(".!?"), flags=re.I)
    for titolo, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale:
            fonte["items"].append({"label": titolo, "prompt": f"{richiesta_base} pagina {numero}"})
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for voce in risultati[primo:primo + _PER_PAGINA]:
        dati = _row(voce, gestione_fascicoli=fascicoli, gestione_utenti=None)
        url = f"/scadenziario/{quote(dati['id'], safe='')}?{parametri}"
        blocchi.append({
            "type": "client_card", "title": dati["title"], "subtitle": dati["dateLabel"],
            "url": url,
            "actions": [{"label": "Apri dettaglio scadenza", "href": url}],
            "fields": [{"label": label, "value": dati[key]} for key, label in (
                ("typeLabel", "Tipo"), ("statusLabel", "Stato"), ("priorityLabel", "Priorità"),
                ("operationalDueLabel", "Data operativa"), ("fascicoloLabel", "Fascicolo"),
                ("clientLabel", "Cliente"), ("officeLabel", "Ufficio giudiziario"),
                ("ownerLabel", "Responsabile"), ("detailDescription", "Dettagli"),
            ) if dati.get(key)],
        })
    testo = f"Risultano {len(risultati)} scadenze registrate visibili. Pagina {pagina} di {totale}."
    return risposta(testo, [*blocchi, fonte])


_DETTAGLIO_SCADENZA = re.compile(
    r"(?:mostra(?:mi)?|leggi|apri)\s+(?:(?:il dettaglio|i dettagli) della |la fonte della |la )?scadenza\s+"
    r"(.+?)(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?[.!?]?",
    re.I,
)


def dettaglio_scadenza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _DETTAGLIO_SCADENZA.fullmatch(question.strip())
    if not match:
        return None

    from pathlib import Path

    from flask import g
    from pct.template_atti_lex_service import normalize_text
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.helpers import get_agenda, get_fascicoli, get_scadenziario, get_utenti
    from web.services.react_scadenziario_bridge import build_react_scadenziario_payload
    from web.services.tenant_paths import TenantDataPathError, tenant_data_path

    from .fascicolo_accesso import fascicoli_per_riferimento, fascicolo_accessibile
    from .http_lettura_email import prompt_fonti_pec_audit

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="dettaglio_scadenza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("scadenziario.leggi"):
        return risposta("Il profilo attivo non consente di consultare lo Scadenziario.")
    titolo, riferimento = match.groups()
    titolo = titolo.strip(' “„”«»"')
    id_esatto = titolo[3:].strip() if titolo.casefold().startswith("id ") else ""
    pratica = None
    puo_leggere_fascicoli = utente.ha_permesso("fascicoli.leggi")
    if riferimento or fascicolo_id:
        if not puo_leggere_fascicoli:
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(get_fascicoli(), (riferimento or "").strip(' “„”«»"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando l’ID o il RG con l’ufficio giudiziario.")
        pratica = candidati[0]
    gestore = get_scadenziario()
    chiave = normalize_text(titolo)
    diretta = gestore.get(id_esatto) if id_esatto else None
    trovate = ([diretta] if diretta else []) if id_esatto else [
        voce for voce in gestore.tutte(solo_aperte=False) if chiave and normalize_text(voce.titolo) == chiave
    ]
    visibili = [voce for voce in trovate if (
        (not pratica or voce.id_fascicolo == pratica.id)
        and (not voce.id_fascicolo or (puo_leggere_fascicoli and fascicolo_accessibile(voce.id_fascicolo)))
    )]
    if not visibili:
        return risposta("Non ho trovato una scadenza visibile con questo riferimento.")
    if len(visibili) != 1:
        return risposta("Più scadenze corrispondono. Indica l’ID o il fascicolo con l’ufficio giudiziario.")
    voce = visibili[0]
    if voce.id_fascicolo and pratica is None:
        pratica = get_fascicoli().get(voce.id_fascicolo)
        if not pratica:
            return risposta("Il fascicolo della scadenza non è disponibile.")
    try:
        email_db = tenant_data_path("EMAIL_CASELLA_DB", require_tenant=True)
    except TenantDataPathError:
        email_db = ""
    payload = build_react_scadenziario_payload(
        gestione_scadenziario=gestore,
        gestione_fascicoli={pratica.id: pratica} if pratica else {},
        gestione_utenti=get_utenti(carica_audit=False),
        gestione_agenda=get_agenda(),
        query_args={"vista": "tutte", "focus_id": str(voce.id), "compatto": "1", "calcolatore": "0"},
        pec_audit_db=str(Path(email_db).parent / "pec_audit.sqlite") if email_db else "",
        tenant_id=_tenant_runtime_label(),
        scadenze_visibili=[voce],
    )
    riga = payload["items"][0]
    dettagli = [
        ("typeLabel", "Tipo"), ("statusLabel", "Stato"), ("priorityLabel", "Priorità"),
        ("officeLabel", "Ufficio giudiziario"), ("fascicoloLabel", "Fascicolo"), ("clientLabel", "Cliente"),
        ("ownerLabel", "Responsabile"), ("sourceEventTypeLabel", "Tipo evento origine"),
        ("sourceEventAt", "Evento origine"), ("operationalDueAt", "Termine operativo"),
        ("officePatronLabel", "Regola locale"), ("officeVerifiedAt", "Ultima verifica registrata"),
        ("proceduralFinding", "Riscontro registrato"), ("reconciliationReason", "Motivo della rettifica"),
    ]
    campi = [(label, riga.get(key)) for key, label in dettagli]
    campi.extend([
        ("R.G.", pratica.rg_completo if pratica else ""),
        ("ID scadenza", voce.id), ("Termine legale", voce.legal_due_at or voce.data_scadenza),
        ("Descrizione", voce.descrizione), ("Note", voce.note), ("Completata il", voce.completata_il),
        ("Profilo termine", voce.deadline_profile_code), ("Data iniziale del calcolo", voce.raw_due_at),
        ("Fonte registrata", riga.get("sourceLabel")), ("Documento indicato", voce.source_document_name),
        (voce.source_snippet_label or "Passaggio registrato dalla fonte", voce.source_snippet),
        ("Fonte della regola locale", voce.judicial_office_source_url),
        ("Traccia di calcolo", "\n".join(str(passo) for passo in voce.trace)),
    ])
    url = f"/scadenziario/{quote(str(voce.id), safe='')}?vista=tutte"
    azioni = [{"label": "Apri la scadenza", "href": url}]
    href = str(riga.get("sourceHref") or "")
    percorsi_pec = ("/api/v1/ui/email/source/", "/email/?audit_id=", "/email/?pec_audit=")
    puo_leggere_pec = utente.ha_permesso("messaggi.leggi")
    if riga.get("sourceVerified") and href.startswith("/"):
        if riga.get("sourceKind") == "documento":
            prefisso = f"/fascicoli/{quote(str(voce.id_fascicolo), safe='')}/documenti/"
            if pratica and any(
                href == f"{prefisso}{quote(str(documento.id), safe='')}/visualizza"
                for documento in pratica.documenti
            ):
                azioni.append({"label": "Apri il documento nel fascicolo", "href": href})
        elif puo_leggere_pec and riga.get("sourceKind") == "pec" and href.startswith(percorsi_pec):
            azioni.append({"label": "Apri la fonte PEC", "href": href})
            if prompt := prompt_fonti_pec_audit(href):
                azioni.append({"label": "Leggi la fonte PEC in chat", "prompt": prompt})
    alternative = []
    candidati_pec = riga.get("sourceCandidates") if puo_leggere_pec else None
    for numero, candidata in enumerate(candidati_pec or [], start=1):
        collegamento = str(candidata.get("href") or "")
        if not collegamento.startswith(percorsi_pec):
            continue
        particolari = [str(candidata[campo]) for campo in ("label", "receiptKind", "receivedAt") if candidata.get(campo)]
        etichetta = " · ".join([f"Verifica fonte PEC {numero}", *particolari])
        alternative.append({"label": etichetta, "href": collegamento})
        if prompt := prompt_fonti_pec_audit(collegamento):
            alternative.append({"label": f"Leggi la possibile fonte PEC {numero} in chat", "prompt": prompt})
    blocchi = [
        {"type": "client_card", "title": riga["title"], "subtitle": riga["dateLabel"], "url": url,
         "fields": [{"label": label, "value": valore} for label, valore in campi if valore]},
        {"type": "actions", "title": "Scadenziario", "items": azioni},
    ]
    if alternative:
        blocchi.append({"type": "actions", "title": "Possibili fonti PEC da verificare", "items": alternative})
    return risposta("Dettaglio della scadenza registrata nello Scadenziario.", blocchi)
