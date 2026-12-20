"""Ingresso mirato per i comandi espliciti di compilazione da template."""
from __future__ import annotations

import re
from typing import Any


_SCHEDA_COMPILAZIONE = re.compile(
    r"(?:mostra(?:mi)?|consulta|leggi) (?:la )?scheda di compilazione (?:del|per il) modello "
    r"(?:ID |codice )?([a-z0-9_-]+)[.!?]?",
    re.I,
)


def scheda_compilazione_http_payload(question: str) -> dict | None:
    match = _SCHEDA_COMPILAZIONE.fullmatch(question.strip())
    if not match:
        return None

    from flask import g, has_request_context
    from pct.schede_compilazione import risolvi_scheda, scheda_per_template

    from .formatting.ui_payloads import direct_answer_payload

    def risposta(testo: str) -> dict:
        return direct_answer_payload(question, testo, query_type="scheda_compilazione_modello")

    if not has_request_context() or not g.get("utente_corrente"):
        return risposta("Acceda allo studio per consultare le schede di compilazione.")
    codice = match[1].upper()
    scheda = scheda_per_template(codice)
    if scheda is None:
        return risposta(f"Non risulta una scheda di compilazione per il modello {codice}.")
    def riferimenti(voci: list[dict]) -> str:
        return "\n".join(
            f"{voce['atto']}, art. {voce['articolo']}" + (f" · {voce['perche']}" if voce.get("perche") else "")
            for voce in voci
        )

    guida = risolvi_scheda(scheda, {})
    domande = {voce["campo"]: voce for voce in guida["domande"]}
    blocchi = []
    for campo in guida["campi"]:
        domanda = domande.get(campo["campo"], {})
        campi = [
            {"label": "Obbligatorio", "value": "Sì" if campo["obbligatorio"] else "No"},
        ]
        for label, valore in (
            ("Codice campo", campo["campo"]),
            ("Fonte", campo.get("fonte")),
            ("Dato richiesto", domanda.get("domanda")),
            ("Regola di calcolo", campo.get("regola")),
            ("Compito redazionale", campo.get("compito")),
            ("Se manca", domanda.get("se_manca")),
            ("Riferimenti", riferimenti(campo.get("norma") or [])),
        ):
            if valore:
                campi.append({"label": label, "value": valore})
        blocchi.append({"type": "client_card", "title": campo["etichetta"], "fields": campi})
    for titolo, testo in (
        ("Sezioni redazionali", "\n".join(f"{voce['blocco']} · {voce['compito']}" for voce in guida["scrive_lex"])),
        ("Condizioni di astensione", "\n".join(guida["astensione"])),
        ("Base normativa della scheda", riferimenti(guida["base_normativa"])),
    ):
        if testo:
            blocchi.append({"type": "document_text", "title": titolo, "text": testo})
    blocchi.append({"type": "actions", "title": "Catalogo atti", "items": [
        {"label": "Apri la scheda nel catalogo", "href": f"/template-atti/catalogo?scheda={codice}"},
    ]})
    payload = risposta(f"{guida['titolo']} ({codice}). Campi di compilazione: {len(guida['campi'])}.")
    payload["lex_unified_chat"] = {"engine": "Catalogo atti IUSENTRA", "renderer_blocks": blocchi}
    return payload


def template_http_payload(*, user, studio, data: dict[str, Any], question: str, attachments):
    from .http_bounded_bridge import (
        _is_template_act_request,
        _manual_free_web_enabled,
        build_bounded_http_payload,
    )

    if attachments or _manual_free_web_enabled(data):
        return None
    # Intento di redazione, separato dal nome dell'atto: nessuna frase completa codificata.
    from .http_bounded_bridge import _VERBI_REDAZIONE
    from pct.template_atti_lex_service import (
        clienti_per_riferimento, codice_modello_esplicito, errore_battitura_minimo, normalize_text, procura_del_fascicolo,
        redazione_del_fascicolo, riferimenti_anagrafici_atto, resolve_template_for_query,
    )

    verbi = [v for v in _VERBI_REDAZIONE if v not in {"bozza", "template", "modello", "catalogo", "fac-simile", "facsimile"}]
    verbi += ["usa", "preparami", "compilami", "redigimi", "creami", "stendi", "predisponi", "produci", "genera", "elabora", "imposta", "fammi una bozza", "fammi un modello"]
    comando = "(?:" + "|".join(re.escape(v) for v in verbi) + r")\b"
    infinito = r"(?:usare|preparare|compilare|redigere|scrivere|creare|stendere|predisporre|produrre|generare|elaborare|impostare)\b"
    richiesta = r"(?:vorrei|voglio|desidero|devo|dovrei|intendo)\s+" + infinito
    domanda = r"(?:puoi|potresti)\s+(?:aiutarmi\s+a\s+)?" + infinito
    testo = re.sub(r"^\s*(?:(?:ciao|buongiorno|per favore|gentilmente)[,!:]?\s+)+", "", question, flags=re.I)
    words = testo.split(maxsplit=1)
    if words and len(words[0]) >= 5 and words[0].lower() not in verbi:
        vicini = [v for v in verbi if " " not in v and errore_battitura_minimo(words[0].lower(), v)]
        if len(vicini) == 1:
            testo = vicini[0] + (" " + words[1] if len(words) > 1 else "")
    necessita = r"(?:mi serve|mi occorre|ho bisogno di|ho necessita di)\s+(.*)"
    azione = re.match(r"\s*(?:" + comando + "|" + richiesta + "|" + domanda + r")\s*(.*)", testo, re.I)
    if not azione:
        azione = re.match(necessita, normalize_text(testo), re.I)
    if not azione:
        return None
    oggetto = normalize_text(azione.group(1))
    if re.match(r"(?:un[ao]?\s+)?(?:spiegazione|analisi|sintesi|riassunto|commento|sapere|capire|parere\s+su)\b", oggetto):
        # Un parere con titolo completo del catalogo e un modello redigibile;
        # una domanda informativa o un parere generico resta fuori dal percorso.
        if not re.match(r"(?:un[ao]?\s+)?parere\s+su\b", oggetto):
            return None
        catalog_match = resolve_template_for_query(testo)
        catalog_name = normalize_text(catalog_match.name)
        if not catalog_match.found or not catalog_name or f" {catalog_name} " not in f" {oggetto} ":
            return None
    active = data.get("active_context") if isinstance(data.get("active_context"), dict) else {}
    fascicolo_id = str(data.get("fascicolo_id") or "").strip()
    procura_attiva = procura_del_fascicolo(
        question, solo_esplicita=not (fascicolo_id or data.get("_fascicolo_negato")),
    )
    richiesta_contestuale = redazione_del_fascicolo(question)
    nel_fascicolo = bool(procura_attiva or richiesta_contestuale)
    if not nel_fascicolo and not _is_template_act_request(question, {"active_context": active}, {}):
        match = resolve_template_for_query(testo, {"active_context": active})
        if not match.found and codice_modello_esplicito(testo):
            from .formatting.ui_payloads import direct_answer_payload

            return direct_answer_payload(question, match.reason, query_type="template_act")
        tokens = set(oggetto.split()) - {"un", "una", "il", "la", "lo", "di", "del", "della", "per", "atto", "bozza", "modello"}
        if not match.found or not (match.score >= 0.35 or tokens.intersection(normalize_text(match.name).split())):
            return None

    riferimento_cliente, riferimento_fascicolo = riferimenti_anagrafici_atto(question)
    if nel_fascicolo or riferimento_cliente:
        from .formatting.ui_payloads import direct_answer_payload

        puo = getattr(user, "ha_permesso", None)
        if not callable(puo) or not all(puo(p) for p in ("clienti.leggi", "fascicoli.leggi")):
            return direct_answer_payload(
                question, "Il Suo profilo non consente di consultare anagrafiche e fascicoli per compilare il modello.",
                query_type="template_act", sources=[], citations=[], legal_reference_guard_active=True,
            )
    if nel_fascicolo:
        from web.helpers import get_clienti, get_fascicoli
        from .fascicolo_accesso import fascicoli_per_riferimento
        from pct.template_atti_lex_service import fascicolo_nominato_corrisponde

        if not fascicolo_id:
            messaggio = (
                "Il fascicolo indicato non è accessibile con il profilo attivo."
                if data.get("_fascicolo_negato") else "Apri il fascicolo del cliente per compilare il modello."
            )
            return direct_answer_payload(question, messaggio, query_type="template_act")
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id)
        if not fascicoli:
            return direct_answer_payload(
                question, "Il fascicolo indicato non è accessibile con il profilo attivo.", query_type="template_act",
            )
        fascicolo = fascicoli[0]
        cliente_id = str(fascicolo.id_cliente or "").strip()
        if not cliente_id:
            return direct_answer_payload(
                question, "Il fascicolo aperto non ha un cliente collegato. Collega l’anagrafica per compilare il modello.",
                query_type="template_act",
            )
        if riferimento_cliente:
            cliente = get_clienti().get(cliente_id)
            if not cliente or not clienti_per_riferimento([cliente], riferimento_cliente):
                return direct_answer_payload(
                    question, "Il cliente indicato non coincide con l’anagrafica collegata al fascicolo aperto.",
                    query_type="template_act",
                )
        if riferimento_fascicolo and not fascicolo_nominato_corrisponde(fascicolo, riferimento_fascicolo):
            return direct_answer_payload(
                question, "I riferimenti indicati non coincidono con il fascicolo aperto.", query_type="template_act",
            )
        active = {**active, "case_id": fascicolo_id, "client_id": cliente_id}
        active.pop("modelCode", None)
        active.pop("model_code", None)
        if procura_attiva:
            active["model_code"] = "CIV_PROC_001"
        data = {**data, "active_context": active}
    payload = build_bounded_http_payload(
        user=user, studio=studio, data=data, current_user_message=question,
        resolved_effective_question=question, attachments=[],
        studio_context={"effective_question": question, "focus_topic": "template_act",
                        "focus_label": "Template atti", "active_context": active,
                        "request_profile": {"intent": "template_act_prefill", "source_mode": "internal"}},
    )
    risposta = str((payload or {}).get("answer") or "")
    # Con più clienti o fascicoli compatibili, con un cliente non trovato o con riferimenti discordanti la scelta resta
    # all'avvocato: nessuna bozza su un'ipotesi. Con più
    # modelli possibili la bozza si compila solo se il catalogo ne indica uno certo (lex/bozza_atto.scegli_modello).
    rifiuti = ("non scelgo al posto Suo", "Non ho trovato un cliente visibile", "non coincide", "Non posso usare il fascicolo",
               "Non ho trovato un fascicolo visibile", "Il Suo profilo non consente")
    if not any(frase in risposta for frase in rifiuti):
        from .bozza_atto_runtime import aggiungi_bozza

        payload = aggiungi_bozza(payload, question, fascicolo_id=str(active.get("case_id") or ""))
    return payload
