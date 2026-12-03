"""Lettura di schede anagrafiche dei soggetti e ruoli processuali nei fascicoli."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_AZIONE = r"(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|quali sono)"
_SOGGETTO = re.compile(
    rf"\s*{_AZIONE}\s+(?:(?:tutti )?i dati (?:anagrafici )?del |la scheda del |il )?soggetto\s+(.+?)\s*[?!]?\s*$",
    re.I,
)
_PARTI = re.compile(
    rf"\s*{_AZIONE}\s+(?:(?:tutte\s+)?le\s+)?parti(?: processuali)?\s+del fascicolo(?:\s+(.+?))?\s*[?!]?\s*$",
    re.I,
)
_PARTI_RUOLO = re.compile(
    rf"\s*(?:{_AZIONE}|chi (?:è|sono)|qual [èe])\s+"
    r"(?:(?:il|lo|i|la|le|gli)\s+|l['’])?(.+?)\s+del fascicolo"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_RUOLI_ALTERNATIVI = {
    "controparti": "CONTROPARTE", "testimoni": "TESTIMONE", "ctu": "PERITO_CTU", "ctp": "PERITO_CTP",
    "difensori della controparte": "DIFENSORE_CONTROPARTE", "difensore della controparte": "DIFENSORE_CONTROPARTE",
    "assistiti": "ASSISTITO", "creditori": "CREDITORE", "debitori": "DEBITORE",
    "periti ctu": "PERITO_CTU", "periti ctp": "PERITO_CTP",
}

_INCARICHI_PROFILO = {
    "CANCELLIERE": ("cancelliere", "Cancelliere"),
    "ISTRUTTORE_PM_GIP": ("istruttore_pm_gip", "Istruttore / PM / GIP"),
    "GIUDICE": ("giudice", "Giudice"),
    "PERITO_CTU": ("ctu", "Perito CTU"),
    "PERITO_CTP": ("ctp", "Perito CTP"),
    "CONTROPARTE": ("controparte", "Controparte"),
}
_RIFERIMENTI_PROFILO = {
    "cancelliere": "CANCELLIERE", "istruttore": "ISTRUTTORE_PM_GIP",
    "gip": "ISTRUTTORE_PM_GIP", "istruttore pm gip": "ISTRUTTORE_PM_GIP",
}

_FASCICOLI_SOGGETTO = re.compile(
    rf"\s*(?:{_AZIONE})\s+(?:i\s+)?fascicoli(?: collegati)?\s+(?:del|al) soggetto\s+(.+?)\s*[.!?]?\s*$"
    r"|\s*in quali fascicoli compare\s+(?:il soggetto\s+)?(.+?)\s*[.!?]?\s*$",
    re.I,
)
_COLLEGA = re.compile(
    r"\s*collega\s+(?:il soggetto\s+)?(.+?)\s+come\s+(.+?)\s+al fascicolo"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_NOTA_COLLEGAMENTO = re.compile(
    r'(?P<comando>\s*collega\s+.+?)(?:\s*;\s*nota(?: del collegamento)?\s+|\s+con nota\s+(?=[«“"]))'
    r"(?P<nota>.+?)\s*$",
    re.I | re.S,
)

_AMBITO_COLLEGAMENTO = "collegamento_soggetto"
_CONFERMA_LEGAME = re.compile(
    r"conferma (collegamento|scollegamento) soggetto ([a-f0-9]{24})", re.I,
)

_SCOLLEGA = re.compile(
    r"\s*scollega\s+(?:il soggetto\s+)?(.+?)\s+come\s+(.+?)\s+dal fascicolo"
    r"(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_ETICHETTE = {
    "codice_fiscale": "Codice fiscale", "partita_iva": "Partita IVA", "data_nascita": "Data di nascita",
    "luogo_nascita": "Luogo di nascita", "provincia_nascita": "Provincia di nascita", "pec": "PEC",
    "cap": "CAP", "sito_web": "Sito web", "id_cliente": "ID cliente collegato",
}


def ruolo_soggetto_per_riferimento(riferimento: str):
    from pct.soggetti import RuoloSoggetto
    from pct.template_atti_lex_service import normalize_text

    chiave = normalize_text(riferimento)
    if codice := _RUOLI_ALTERNATIVI.get(chiave):
        return RuoloSoggetto(codice)
    return next((voce for voce in RuoloSoggetto if chiave in {
        normalize_text(voce.value), *(normalize_text(label) for label in voce.label.split("/")),
    }), None)


def _riferimento(question: str) -> tuple[str, str] | None:
    if match := _FASCICOLI_SOGGETTO.fullmatch(question):
        return "fascicoli_soggetto", (match[1] or match[2]).strip(' “„”«»"')
    if match := _SOGGETTO.fullmatch(question):
        return "soggetto", match[1].strip(' “„”«»"')
    if match := _PARTI.fullmatch(question):
        return "parti", (match[1] or "").strip(' “„”«»"')
    return None


def _identita_collegamento(fascicolo, soggetto) -> list:
    return [
        fascicolo.titolo, fascicolo.id_cliente, fascicolo.rg_completo, getattr(fascicolo, "tribunale", ""),
        soggetto.nome_completo, soggetto.id_cliente, soggetto.codice_fiscale, soggetto.partita_iva,
    ]


def soggetti_parti_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    conferma = _CONFERMA_LEGAME.fullmatch(question.strip().rstrip(".!?"))
    scollega = _SCOLLEGA.fullmatch(question)
    nota_match = _NOTA_COLLEGAMENTO.fullmatch(question)
    collega_con_nota = _COLLEGA.fullmatch(nota_match["comando"]) if nota_match else None
    collegamento = scollega or collega_con_nota or _COLLEGA.fullmatch(question)
    nota_collegamento = nota_match["nota"].strip() if collega_con_nota else ""
    if nota_collegamento.startswith(("«", "“", '"')):
        chiusura = {"«": "»", "“": "”", '"': '"'}[nota_collegamento[0]]
        fine = nota_collegamento.rfind(chiusura)
        if fine > 0 and nota_collegamento[fine + 1:].strip(".!? ") == "":
            nota_collegamento = nota_collegamento[1:fine].strip()
    from pct.template_atti_lex_service import normalize_text

    richiesta = _riferimento(question)
    ruolo_filtrato = None
    incarico_profilo = None
    if richiesta is None and (per_ruolo := _PARTI_RUOLO.fullmatch(question)):
        ruolo_filtrato = ruolo_soggetto_per_riferimento(per_ruolo[1])
        codice = ruolo_filtrato.value if ruolo_filtrato else _RIFERIMENTI_PROFILO.get(normalize_text(per_ruolo[1]))
        incarico_profilo = _INCARICHI_PROFILO.get(codice)
        if ruolo_filtrato is not None or incarico_profilo:
            richiesta = ("parti", (per_ruolo[2] or "").strip(' “„”«»"'))
    if richiesta is None and collegamento is None and conferma is None:
        return None

    from flask import current_app, g, session
    from pct.soggetti import RuoloSoggetto, SoggettoConcurrentUpdate
    from pct.template_atti_lex_service import clienti_per_riferimento
    from web.helpers import get_fascicoli, get_soggetti
    from web.services.clienti_visibilita import cliente_visibile
    from web.services.deposito_participant_correction import party_link_revision
    from web.services.react_clienti_bridge import _soggetto_form_values
    from web.services.react_soggetti_bridge import _tipo_label

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="soggetti_parti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Soggetti e Parti IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def scheda(soggetto, ruolo: str = "", annotazioni: str = "") -> dict:
        valori = _soggetto_form_values(soggetto)
        valori["tipo"] = _tipo_label(valori["tipo"])
        campi = [{"label": _ETICHETTE.get(k, k.replace("_", " ").capitalize()), "value": v}
                 for k, v in valori.items() if not k.startswith("_") and v]
        if annotazioni:
            campi.append({"label": "Note del ruolo nel fascicolo", "value": annotazioni})
        return {
            "type": "client_card", "title": soggetto.nome_completo,
            "subtitle": ruolo, "fields": campi, "url": f"/soggetti/{quote(str(soggetto.id), safe='')}",
        }

    utente = g.get("utente_corrente")
    if collegamento or conferma:
        if not utente or not all(utente.ha_permesso(permesso) for permesso in (
            "clienti.leggi", "fascicoli.leggi", "fascicoli.scrivi",
        )):
            return risposta("Il profilo attivo non consente di modificare i collegamenti al fascicolo.")
        if collega_con_nota and not nota_collegamento:
            return risposta("Indica il testo della nota da registrare con il ruolo.")
        archivio = get_soggetti()
        gestore_fascicoli = get_fascicoli()
        studio = session.get("tenant_slug")
        if conferma:
            percorso = percorso_conferma(_AMBITO_COLLEGAMENTO, conferma[2].casefold())
            scaduta = "La conferma non è più valida. Riapri la proposta."
            try:
                proposta = json.loads(percorso.read_text(encoding="utf-8"))
                if (proposta["utente"] != str(utente.id) or proposta["studio"] != studio
                        or time.time() - proposta["creato"] > TTL
                        or proposta.get("azione", "collegamento") != conferma[1].casefold()):
                    return risposta(scaduta)
                percorso.unlink()
            except FileNotFoundError:
                return risposta(scaduta)
            fascicoli = fascicoli_per_riferimento(gestore_fascicoli, "", proposta["fascicolo"])
            soggetto = archivio.get(proposta["soggetto"])
            if (not fascicoli or not soggetto
                    or (soggetto.id_cliente and not cliente_visibile(soggetto.id_cliente))):
                return risposta("Il fascicolo o il soggetto non è più accessibile.")
            fascicolo = fascicoli[0]
            if proposta["identita"] != _identita_collegamento(fascicolo, soggetto):
                return risposta("I dati identificativi sono cambiati. Riapri la proposta.")
            ruolo = RuoloSoggetto(proposta["ruolo"])
            legami = [(parte, voce) for parte, voce in archivio.parti_fascicolo(fascicolo.id)
                      if parte.ruolo == ruolo and voce.id == soggetto.id]
            rimuovi = conferma[1].casefold() == "scollegamento"
            try:
                if rimuovi:
                    if (len(legami) != 1 or legami[0][0].id != proposta["parte"]
                            or party_link_revision(*legami[0]) != proposta["revisione"]):
                        return risposta("Il collegamento è cambiato. Riapri la proposta.")
                    archivio.rimuovi_parte(fascicolo.id, proposta["parte"])
                else:
                    if legami:
                        return risposta("Il soggetto è già collegato al fascicolo con questo ruolo.")
                    archivio.aggiungi_parte(fascicolo.id, soggetto.id, ruolo, note=proposta.get("nota", ""))
            except SoggettoConcurrentUpdate:
                return risposta("Le parti del fascicolo sono cambiate. Riapri la proposta.")
            audit = current_app.extensions["core_runtime"]["audit"]
            if rimuovi:
                audit("soggetti.rimuovi_parte", "fascicolo", fascicolo.id, dettagli=proposta["parte"])
                return risposta(f"«{soggetto.nome_completo}» scollegato dal fascicolo come {ruolo.label}.")
            audit("soggetti.aggiungi_parte", "fascicolo", fascicolo.id,
                  dettagli=f"{soggetto.nome_completo} -> {ruolo.label}")
            return risposta(f"«{soggetto.nome_completo}» collegato al fascicolo come {ruolo.label}.")
        nome, ruolo_indicato, riferimento = collegamento.groups()
        ruolo = ruolo_soggetto_per_riferimento(ruolo_indicato)
        if ruolo is None:
            return risposta("Indica un ruolo registrabile in Soggetti e parti, ad esempio Controparte, Testimone o Perito CTU.")
        fascicoli = fascicoli_per_riferimento(gestore_fascicoli, riferimento or "", fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Se il RG è condiviso, specifica l’ufficio giudiziario.")
        fascicolo = fascicoli[0]
        legami = [(parte, voce) for parte, voce in archivio.parti_fascicolo(fascicolo.id) if parte.ruolo == ruolo]
        soggetti = [voce for _, voce in legami] if scollega else archivio.tutti()
        candidati = clienti_per_riferimento(
            [voce for voce in soggetti if not voce.id_cliente or cliente_visibile(voce.id_cliente)],
            normalize_text(nome),
        )
        if scollega and not candidati:
            return risposta("Non ho trovato un soggetto visibile collegato al fascicolo con questo nome e ruolo.")
        if len(candidati) != 1:
            return risposta("Indica un solo soggetto visibile tramite nome completo, codice fiscale, partita IVA o ID.")
        soggetto = candidati[0]
        legami_soggetto = [(parte, voce) for parte, voce in legami if voce.id == soggetto.id]
        if not scollega and legami_soggetto:
            return risposta("Il soggetto è già collegato al fascicolo con questo ruolo.")
        parametri = {
            "fascicolo": fascicolo.id, "soggetto": soggetto.id, "nome": soggetto.nome_completo,
            "ruolo": ruolo.value, "etichetta": ruolo.label,
        }
        campi = [
            {"label": "Ruolo da scollegare" if scollega else "Ruolo proposto", "value": ruolo.label},
            {"label": "ID soggetto", "value": soggetto.id},
            {"label": "ID fascicolo", "value": fascicolo.id},
            {"label": "Registro generale", "value": fascicolo.rg_completo},
            {"label": "Ufficio giudiziario", "value": getattr(fascicolo, "tribunale", "")},
        ]
        if nota_collegamento:
            campi.append({"label": "Nota del ruolo nel fascicolo", "value": nota_collegamento})
        azione = "scollegamento" if scollega else "collegamento"
        if scollega:
            if len(legami_soggetto) != 1:
                return risposta("Più collegamenti corrispondono. Apri Soggetti e parti per verificare il ruolo.")
            parte, voce = legami_soggetto[0]
            parametri.update(parte=parte.id, revisione=party_link_revision(parte, voce))
        href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}#soggetti"
        if not nota_collegamento:
            href += "?" + urlencode(parametri)
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_COLLEGAMENTO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(),
            "fascicolo": fascicolo.id, "soggetto": soggetto.id, "ruolo": ruolo.value,
            "identita": _identita_collegamento(fascicolo, soggetto), "azione": azione,
            "parte": parametri.get("parte"), "revisione": parametri.get("revisione"), "nota": nota_collegamento,
        })
        azioni = [
            {"label": "Apri Soggetti e parti", "href": href},
            {"label": f"Conferma {azione} soggetto", "kind": "mutation", "requires_confirmation": True,
             "prompt": f"Conferma {azione} soggetto {nonce}"},
        ]
        articolo = "lo" if scollega else "il"
        testo = f"Verifica soggetto e ruolo prima di confermare {articolo} {azione}."
        return risposta(testo, [{
            "type": "client_card", "title": soggetto.nome_completo, "subtitle": fascicolo.titolo,
            "fields": [campo for campo in campi if campo["value"]], "actions": azioni,
        }])

    area, riferimento = richiesta
    if not utente or not utente.ha_permesso("clienti.leggi"):
        return risposta("Il profilo attivo non consente di consultare Soggetti e Parti.")
    ruolo_fascicoli = None
    pagina_fascicoli = 1
    if area == "fascicoli_soggetto":
        if pagina := re.search(r"\s+pagina ([1-9]\d{0,3})$", riferimento, re.I):
            pagina_fascicoli = int(pagina[1])
            riferimento = riferimento[:pagina.start()].strip(' “„”«»"')
        if filtro := re.search(r"\s+solo come (.+)$", riferimento, re.I):
            ruolo_fascicoli = ruolo_soggetto_per_riferimento(filtro[1])
            if ruolo_fascicoli is None:
                return risposta("Indica un ruolo registrabile in Soggetti e Parti, come testimone o controparte.")
            riferimento = riferimento[:filtro.start()].strip(' “„”«»"')
    chiave = normalize_text(riferimento)
    if area in {"soggetto", "fascicoli_soggetto"}:
        if area == "fascicoli_soggetto" and not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare i fascicoli.")
        archivio = get_soggetti()
        candidati = clienti_per_riferimento(
            [voce for voce in archivio.tutti() if not voce.id_cliente or cliente_visibile(voce.id_cliente)],
            chiave,
        ) if chiave else []
        if not candidati:
            return risposta("Non ho trovato una scheda soggetto visibile con questo riferimento.")
        if len(candidati) > 1:
            return risposta("Più schede soggetto corrispondono. Indica il codice fiscale, la partita IVA o l’ID della scheda.")
        soggetto = candidati[0]
        if area == "soggetto":
            return risposta("Ho consultato la scheda del soggetto.", [scheda(soggetto)])

        gestore = get_fascicoli()
        blocchi = []
        for fid in dict.fromkeys(archivio.fascicoli_con_soggetto(soggetto.id)):
            pratica = gestore.get(fid)
            if not pratica or (pratica.id_cliente and not cliente_visibile(pratica.id_cliente)):
                continue
            legami = [
                parte for parte, voce in archivio.parti_fascicolo(fid)
                if voce.id == soggetto.id and (ruolo_fascicoli is None or parte.ruolo == ruolo_fascicoli)
            ]
            ruoli = list(dict.fromkeys(parte.ruolo.label for parte in legami))
            if not ruoli:
                continue
            campi = [
                {"label": etichetta, "value": valore}
                for etichetta, valore in (
                    ("Ruoli", ", ".join(ruoli)),
                    ("Numero interno", pratica.numero),
                    ("RG", pratica.rg_completo),
                    ("Ufficio giudiziario", pratica.tribunale),
                    ("Stato", pratica.stato.value.replace("_", " ").capitalize()),
                )
                if valore
            ]
            campi.extend(
                {"label": f"Nota del ruolo {parte.ruolo.label}", "value": parte.note}
                for parte in legami if parte.note
            )
            blocchi.append({
                "type": "client_card", "title": pratica.titolo, "fields": campi,
                "url": f"/fascicoli/{quote(str(fid), safe='')}#soggetti",
            })
        if not blocchi:
            testo = f"Non risultano fascicoli visibili collegati a «{soggetto.nome_completo}»."
        elif len(blocchi) == 1:
            testo = f"«{soggetto.nome_completo}» compare in un fascicolo visibile."
        else:
            testo = f"«{soggetto.nome_completo}» compare in {len(blocchi)} fascicoli visibili."
        per_pagina = 8
        pagine = (len(blocchi) + per_pagina - 1) // per_pagina
        inizio = (pagina_fascicoli - 1) * per_pagina
        risultato = blocchi[inizio:inizio + per_pagina]
        if ruolo_fascicoli:
            testo += f" Ruolo cercato: {ruolo_fascicoli.label}."
        if risultato and pagine > 1:
            testo += f" Pagina {pagina_fascicoli} di {pagine}."
        elif pagine and not risultato:
            testo += f" La pagina {pagina_fascicoli} non esiste. Pagine disponibili: {pagine}."
        azioni = [{"label": "Apri scheda soggetto", "href": f"/soggetti/{quote(str(soggetto.id), safe='')}"}]
        if pagina_fascicoli < pagine:
            filtro = f" solo come {ruolo_fascicoli.value}" if ruolo_fascicoli else ""
            azioni.append({
                "label": "Pagina successiva",
                "prompt": f"Mostra i fascicoli del soggetto id {soggetto.id}{filtro} pagina {pagina_fascicoli + 1}",
            })
        return risposta(testo, [*risultato, {"type": "actions", "title": "Fonte", "items": azioni}])

    if not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i fascicoli.")
    if not chiave and not fascicolo_id:
        return risposta("Indica il titolo, il numero interno o l’ID del fascicolo.")
    candidati = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
    if not candidati:
        return risposta("Non ho trovato un fascicolo visibile con questo riferimento.")
    if len(candidati) > 1:
        return risposta("Più fascicoli corrispondono. Indica l’ufficio giudiziario, il numero interno o l’ID del fascicolo.")

    fascicolo = candidati[0]
    href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}"
    fonte = {"type": "actions", "title": "Fonte", "items": [{"label": "Apri il fascicolo", "href": href}]}
    parti = [
        (parte, soggetto) for parte, soggetto in get_soggetti().parti_fascicolo(fascicolo.id)
        if not soggetto.id_cliente or cliente_visibile(soggetto.id_cliente)
    ]
    if ruolo_filtrato is not None or incarico_profilo:
        etichetta = ruolo_filtrato.label if ruolo_filtrato else incarico_profilo[1]
        blocchi = [{
            "type": "client_card", "title": soggetto.nome_completo,
            "subtitle": etichetta,
            "fields": [{"label": "Note del ruolo nel fascicolo", "value": parte.note}] if parte.note else [],
            "url": f"/soggetti/{quote(str(soggetto.id), safe='')}",
        } for parte, soggetto in parti if parte.ruolo == ruolo_filtrato]
        if incarico_profilo:
            campo, label = incarico_profilo
            valore = str(getattr(fascicolo, campo, "") or "").strip()
            if valore and not any(normalize_text(blocco["title"]) == normalize_text(valore) for blocco in blocchi):
                blocchi.append({
                    "type": "client_card", "title": valore,
                    "subtitle": f"{label} · Profilo fascicolo", "url": href + "#profilo",
                })
        testo = (
            f"Ruolo «{etichetta}» nel fascicolo «{fascicolo.titolo}»."
            if blocchi else f"Nessun soggetto visibile con ruolo «{etichetta}» nel fascicolo «{fascicolo.titolo}»."
        )
        return risposta(testo, [*blocchi, fonte])
    blocchi = [scheda(soggetto, parte.ruolo.label, parte.note) for parte, soggetto in parti]
    if fascicolo.id_cliente and fascicolo.nome_cliente:
        blocchi.insert(0, {
            "type": "client_card", "title": fascicolo.nome_cliente, "subtitle": "Cliente del fascicolo",
            "url": f"/clienti/{quote(str(fascicolo.id_cliente), safe='')}/cartella",
        })
    if fascicolo.controparte and not any(
        normalize_text(fascicolo.controparte) == normalize_text(soggetto.nome_completo)
        and parte.ruolo.value == "CONTROPARTE" for parte, soggetto in parti
    ):
        blocchi.append({
            "type": "client_card", "title": fascicolo.controparte, "subtitle": "Controparte registrata nel fascicolo",
            "fields": [{"label": "Codice fiscale", "value": fascicolo.cf_controparte}] if fascicolo.cf_controparte else [],
            "url": href,
        })
    if not blocchi:
        return risposta("Non risultano parti registrate nel fascicolo.", [fonte])
    return risposta(f"Parti e collegamenti del fascicolo «{fascicolo.titolo}».", [*blocchi, fonte])
