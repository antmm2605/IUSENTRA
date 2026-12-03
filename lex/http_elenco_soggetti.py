"""Consultazione paginata dell'anagrafica Soggetti e Parti."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_ELENCO = re.compile(
    r"(?:elenca(?:mi)?|mostra(?:mi)?|cerca(?:mi)?) (?:i )?soggetti(?: e parti)?(?:\s+(.*))?", re.I | re.S,
)
_PARAMETRI = re.compile(r"(tipo|qualifica|ruolo|fascicolo|cerca|ordina per|pagina)\s+(.+)", re.I | re.S)
_METRICHE = {"da completare", "senza recapiti", "con fascicoli", "enti e societa", "persone fisiche"}
_COLONNE_RICERCA = ("name", "typeLabel", "role", "identifier", "email", "phone", "pec", "city", "province", "clientName")
_PER_PAGINA = 12


def elenco_soggetti_http_payload(question: str) -> dict | None:
    match = _ELENCO.fullmatch(question.strip().rstrip(".!?"))
    if not match:
        return None

    from flask import g
    from pct.soggetti import TipoSoggetto
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_soggetti
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.react_soggetti_bridge import _subject_items, soggetti_con_ruolo_processuale

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="elenco_soggetti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare Soggetti e Parti.")

    filtri = {}
    metrica = ""
    ordine = "nome"
    pagina = 1
    suffisso = match[1] or ""
    parti = [voce.strip() for voce in re.split(r"[;\n]+", suffisso) if voce.strip()]
    for parte in parti:
        chiave = normalize_text(parte)
        if chiave in _METRICHE and not metrica:
            metrica = chiave
            continue
        filtro = _PARAMETRI.fullmatch(parte)
        if not filtro and len(parti) == 1:
            filtri["cerca"] = parte
            continue
        nome = filtro[1].casefold() if filtro else ""
        if not nome or nome in filtri:
            return risposta("Indica filtri distinti tra tipo, qualifica, ruolo, fascicolo, ricerca, ordinamento e pagina.")
        filtri[nome] = filtro[2].strip()
    if "pagina" in filtri:
        if not re.fullmatch(r"[1-9][0-9]{0,5}", filtri["pagina"]):
            return risposta("Indica un numero di pagina positivo.")
        pagina = int(filtri["pagina"])
    if "ordina per" in filtri:
        ordine = normalize_text(filtri["ordina per"])
        if ordine not in {"nome", "fascicoli", "completezza"}:
            return risposta("Puoi ordinare per nome, fascicoli o completezza.")
    tipi = {normalize_text(tipo.value): tipo.value for tipo in TipoSoggetto}
    tipo = tipi.get(normalize_text(filtri.get("tipo", "")))
    if "tipo" in filtri and not tipo:
        return risposta("Indica un tipo di soggetto supportato dall’anagrafica.")

    ruolo = None
    if "ruolo" in filtri:
        from .http_soggetti_parti import ruolo_soggetto_per_riferimento

        ruolo = ruolo_soggetto_per_riferimento(filtri["ruolo"])
        if ruolo is None and ("fascicolo" in filtri or "qualifica" in filtri):
            return risposta("Indica un ruolo processuale, come testimone o controparte.")

    puo_leggere_fascicoli = utente.ha_permesso("fascicoli.leggi")
    richiede_fascicoli = "fascicolo" in filtri or ruolo is not None or metrica == "con fascicoli" or ordine == "fascicoli"
    if richiede_fascicoli and not puo_leggere_fascicoli:
        return risposta("Il profilo attivo non consente la consultazione dei fascicoli collegati.")
    gestore_fascicoli = get_fascicoli() if puo_leggere_fascicoli else None
    fascicolo_id = ""
    if "fascicolo" in filtri:
        candidati = fascicoli_per_riferimento(gestore_fascicoli, filtri["fascicolo"])
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
        fascicolo_id = candidati[0].id

    def fascicolo_visibile(fid: str) -> bool:
        fascicolo = gestore_fascicoli.get(fid) if gestore_fascicoli else None
        return bool(fascicolo and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente)))

    archivio = get_soggetti()
    soggetti = [voce for voce in archivio.tutti() if not voce.id_cliente or cliente_visibile(voce.id_cliente)]
    righe = _subject_items(archivio, soggetti, get_clienti().tutti(),
                           (lambda: gestore_fascicoli) if gestore_fascicoli else None, fascicolo_visibile)
    ricerca = normalize_text(filtri.get("cerca", ""))
    qualifica = normalize_text(filtri.get("qualifica", ""))
    if ruolo is None and "ruolo" in filtri:
        qualifica = normalize_text(filtri["ruolo"])
    if tipo:
        righe = [riga for riga in righe if riga["type"] == tipo]
    qualifica_originale = next((riga["role"] for riga in righe if normalize_text(riga["role"]) == qualifica), "")
    if qualifica:
        righe = [riga for riga in righe if normalize_text(riga["role"]) == qualifica]
    if fascicolo_id:
        righe = [riga for riga in righe if fascicolo_id in riga["matterIds"]]
    if ruolo is not None:
        righe = soggetti_con_ruolo_processuale(archivio, righe, ruolo, fascicolo_id)
    if ricerca:
        righe = [riga for riga in righe if ricerca in normalize_text(" ".join(
            [riga[colonna] for colonna in _COLONNE_RICERCA] + riga["matterRefs"],
        ))]
    def senza_recapiti(riga):
        return not any(riga[campo] for campo in ("email", "phone", "pec"))

    if metrica == "da completare":
        righe = [riga for riga in righe if riga["missingFields"] or senza_recapiti(riga)]
    elif metrica == "senza recapiti":
        righe = [riga for riga in righe if senza_recapiti(riga)]
    elif metrica == "con fascicoli":
        righe = [riga for riga in righe if riga["matters"]]
    elif metrica == "enti e societa":
        righe = [riga for riga in righe if riga["isLegal"]]
    elif metrica == "persone fisiche":
        righe = [riga for riga in righe if riga["type"] == "PERSONA_FISICA"]
    if not righe:
        return risposta("Nessun soggetto visibile corrisponde ai filtri.")
    chiave_nome = lambda riga: normalize_text(riga["name"])
    if ordine == "fascicoli":
        righe.sort(key=lambda riga: (-riga["matters"], chiave_nome(riga)))
    elif ordine == "completezza":
        righe.sort(key=lambda riga: (-len(riga["missingFields"]), not senza_recapiti(riga), chiave_nome(riga)))
    else:
        righe.sort(key=chiave_nome)

    totale = len(righe)
    pagine = (totale + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"La pagina {pagina} non esiste. Le pagine disponibili sono {pagine}.")
    inizio = (pagina - 1) * _PER_PAGINA
    blocchi = []
    etichetta_ruolo = "Ruolo nel fascicolo" if fascicolo_id else "Ruolo nei fascicoli visibili"
    for riga in righe[inizio:inizio + _PER_PAGINA]:
        valori = (
            ("ID soggetto", riga["id"]), ("Qualifica", riga["role"]), (etichetta_ruolo, ruolo.label if ruolo else ""),
            ("Identificativo fiscale", riga["identifier"]), ("Comune", riga["city"]),
            ("PEC", riga["pec"]), ("Email", riga["email"]), ("Telefono", riga["phone"]),
            ("Fascicoli visibili", str(riga["matters"]) if puo_leggere_fascicoli else ""),
            ("Da completare", ", ".join(riga["missingFields"])),
        )
        scheda = {
            "type": "client_card", "title": riga["name"], "subtitle": riga["typeLabel"], "url": riga["href"],
            "fields": [{"label": label, "value": valore} for label, valore in valori if valore and valore != "-"],
            "actions": [{"label": "Leggi anagrafica", "prompt": f"Mostra la scheda del soggetto ID {riga['id']}"}],
        }
        if puo_leggere_fascicoli and riga["matters"]:
            ruolo_prompt = f" solo come {ruolo.label}" if ruolo else ""
            scheda["actions"].append({
                "label": "Mostra i fascicoli collegati",
                "prompt": f"Mostra i fascicoli del soggetto ID {riga['id']}{ruolo_prompt}",
            })
        blocchi.append(scheda)
    metriche_pagina = {
        "da completare": "qualita", "senza recapiti": "recapiti", "con fascicoli": "fascicoli",
        "enti e societa": "enti", "persone fisiche": "fisiche",
    }
    parametri = {
        "q": filtri.get("cerca"), "fascicolo": fascicolo_id,
        "tipo": tipo, "qualifica": qualifica_originale, "ruolo_processuale": ruolo.value if ruolo is not None else "", "metrica": metriche_pagina.get(metrica),
        "ordine": ordine if ordine != "nome" else "",
    }
    parametri = {nome: valore for nome, valore in parametri.items() if valore}
    url = "/soggetti" + ("?" + urlencode(parametri) if parametri else "")
    azioni = [{"label": "Apri Soggetti e parti", "href": url}]
    filtri_prompt = [f"{nome} {valore}" for nome, valore in filtri.items() if nome != "pagina"]
    if metrica:
        filtri_prompt.insert(0, metrica)
    for titolo, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            prompt = "; ".join([*filtri_prompt, f"pagina {numero}"])
            azioni.append({"label": titolo, "prompt": f"Elenca soggetti {prompt}"})
    blocchi.append({"type": "actions", "title": "Elenco soggetti", "items": azioni})
    conteggio = "1 soggetto visibile" if totale == 1 else f"{totale} soggetti visibili"
    return risposta(f"{conteggio}. Pagina {pagina} di {pagine}.", blocchi)
