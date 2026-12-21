"""Salvataggio confermato della procura nell'editor del fascicolo."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from flask import current_app, g

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_MODELLO = "CIV_PROC_001"
_AMBITO = "salvataggio_procura"
_RIFERIMENTO_CLIENTE = r"(?: per il cliente id (?P<cliente>[a-z0-9_-]+))?"
_SALVA = re.compile(
    r"salva (?:la )?bozza (?:di|della) procura(?: alle liti)? (?:nel|in questo) fascicolo(?: id (?P<fascicolo>[a-z0-9_-]+))?" + _RIFERIMENTO_CLIENTE, re.I,
)
_SALVA_MODELLO = re.compile(
    r"salva (?:la )?bozza (?:del )?modello (?P<modello>[a-z0-9_]{1,60})"
    r" (?:nel|in questo) fascicolo(?: id (?P<fascicolo>[a-z0-9_-]+))?" + _RIFERIMENTO_CLIENTE, re.I,
)
_CONFERMA = re.compile(r"conferma salvataggio (procura|bozza) ([a-f0-9]{24})", re.I)

def salva_procura_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _SALVA.fullmatch(testo)
    richiesta_modello = _SALVA_MODELLO.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not richiesta and not richiesta_modello and not conferma:
        return None
    conferma_assente = bool(conferma) and not percorso_conferma(_AMBITO, conferma[2].casefold()).is_file()
    if conferma_assente and conferma[1].casefold() == "bozza":
        # «Conferma salvataggio bozza <codice>» è anche la conferma della bozza dell'atto composta in chat
        # (lex/bozza_atto_runtime.py, ambito «bozza_atto»): se il codice non è di questo ambito si lascia
        # proseguire, altrimenti quel salvataggio rispondeva sempre «La conferma non è più valida».
        # «Conferma salvataggio procura» invece è solo di questo modulo: già usata o scaduta, lo si dice.
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="salvataggio_procura")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Compilatore IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if conferma_assente:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("clienti.leggi", "fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di salvare la bozza nel fascicolo.")

    from pct.compilatore_atti import get_modello, prefill_payload
    from pct.template_atti_lex_service import render_template_act
    from pct.template_normative_compliance import analyze_template_compliance, enforce_generation_gate
    from web.blueprints.template_atti import (
        _build_parti_template_context, _get_studio_timbro, _importa_compilazione_editor_professionale,
        _studio_config_for_prefill,
    )
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.helpers import get_clienti, get_fascicoli

    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[2].casefold())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != _tenant_runtime_label()
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            fascicolo_id = proposta["fascicolo"]
            codice = proposta.get("modello", _MODELLO)
        else:
            comando = richiesta_modello or richiesta
            fascicolo_id = comando["fascicolo"] or fascicolo_id
            codice = richiesta_modello["modello"].upper() if richiesta_modello else _MODELLO

        modello = get_modello(codice)
        if not modello:
            return risposta("Il modello richiesto non è disponibile nel compilatore.")
        procura = codice == _MODELLO
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fascicolo_id)
        if not fascicoli:
            return risposta("Apri o indica un fascicolo accessibile per salvare la bozza.")
        fascicolo = fascicoli[0]
        if not conferma and comando["cliente"]:
            if str(fascicolo.id_cliente or "").casefold() != comando["cliente"].casefold():
                return risposta("Il cliente collegato al fascicolo è cambiato o non coincide con quello indicato. Riapri l’anteprima.")
        cliente = get_clienti().get(fascicolo.id_cliente) if fascicolo.id_cliente else None
        if not cliente:
            return risposta("Collega l’anagrafica del cliente al fascicolo prima di salvare la bozza.")
        _, parti = _build_parti_template_context(fascicolo.id)
        dati = prefill_payload(
            codice, fascicolo=fascicolo, cliente=cliente, utente=utente,
            config=_studio_config_for_prefill(), studio_timbro=_get_studio_timbro(), parti=parti,
        )
        dati.update(case_id=fascicolo.id, id_cliente=cliente.id)
        bozza = render_template_act(codice, dati)
        if not bozza.ok or not bozza.text:
            return risposta("Il compilatore non ha prodotto una bozza del modello.")
        conformita = analyze_template_compliance(
            codice, payload=dati, fascicolo=fascicolo, cliente=cliente,
            documents=list(fascicolo.documenti or []), studio_timbro_payload=dati.get("_studio_timbro"),
            strict_payload=False,
        )
        ammessa, _, motivo = enforce_generation_gate(conformita, requested_draft="working_draft", confirmed_warning=True)
        if not ammessa:
            return risposta(motivo)
        impronta = hashlib.sha256(bozza.text.encode("utf-8")).hexdigest()
        if conferma:
            if proposta["impronta"] != impronta or proposta["cliente"] != cliente.id:
                return risposta("I dati della bozza sono cambiati. Riapri la proposta.")
            percorso.unlink()
            creato = _importa_compilazione_editor_professionale(
                model_code=codice, model=modello, payload=dati, testo_generato=bozza.text,
                selected_fascicolo=fascicolo, compliance_result=conformita,
                requested_draft="working_draft", confirmed_warning=True,
            )
            if not creato:
                return risposta("La bozza non è stata salvata.")
            azioni = [{"label": "Apri bozza nell’editor", "href": creato["editor_url"]}]
            azioni.append({
                "label": "Elenca bozze del modello",
                "prompt": f"Elenca le bozze del modello {codice} nel fascicolo id {fascicolo.id}",
            })
            esito = "Procura salvata come bozza modificabile nel fascicolo." if procura else "Bozza modificabile salvata nel fascicolo."
            return risposta(esito, [{"type": "actions", "title": "Bozza salvata", "items": azioni}])

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": _tenant_runtime_label(), "creato": time.time(),
            "fascicolo": fascicolo.id, "cliente": cliente.id, "impronta": impronta, "modello": codice,
        })
        scheda = _scheda(str(modello.get("name") or codice), [
            ("Cliente", cliente.nome_completo), ("Fascicolo", fascicolo.titolo),
            ("Ufficio", fascicolo.tribunale), ("R.G.", fascicolo.rg_completo),
        ])
        conferma_label = "Conferma salvataggio procura" if procura else "Conferma salvataggio bozza"
        scheda["actions"] = [{
            "label": conferma_label, "kind": "mutation", "requires_confirmation": True,
            "prompt": f"{conferma_label} {nonce}",
        }]
        blocchi = [
            {"type": "document_text", "title": "Anteprima della bozza", "text": bozza.text},
            scheda,
        ]
        return risposta("Verifica i riferimenti e conferma per salvare la bozza modificabile.", blocchi)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Salvataggio bozza da Lex non riuscito")
        return risposta("Non ho potuto salvare la bozza nel fascicolo.")


_ELENCO = re.compile(
    r'(?:mostra(?:mi)?|elenca|apri|ritrova) (?:le |la )?bozz[ae]'
    r'(?: (?:di|della) (?P<tipo>procura(?: alle liti)?|precetto|citazione)'
    r'| (?:del )?modello (?P<modello>[a-z0-9_]{1,60})| (?P<tutte>del compilatore))'
    r'(?: (?:nel|del|di questo|in questo) fascicolo(?: id (?P<fascicolo>[a-z0-9_-]+))?)?'
    r'(?: documento id (?P<documento>[a-z0-9_-]+)| pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)
_MODELLI_ELENCO = {"procura": _MODELLO, "precetto": "CIV_PREC_001", "citazione": "CIV_CIT_001"}
_PER_PAGINA = 8


def bozze_atti_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    richiesta = _ELENCO.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from urllib.parse import quote

    from pct.compilatore_atti import MODEL_INDEX
    from pct.formatting import format_datetime_it
    from web.helpers import get_fascicoli

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="bozze_atti")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Fascicolo IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare le bozze nel fascicolo.")
    fid = richiesta["fascicolo"] or fascicolo_id
    if not fid:
        return risposta("Apri il fascicolo o indica il suo ID per consultare le bozze del compilatore.")
    fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", fid)
    if not fascicoli:
        return risposta("Il fascicolo indicato non è accessibile con il profilo attivo.")
    fascicolo = fascicoli[0]
    selezionato = (richiesta["documento"] or "").casefold()
    tipo = (richiesta["tipo"] or "").casefold().split()
    modello = (richiesta["modello"] or "").upper() or (_MODELLI_ELENCO[tipo[0]] if tipo else "")
    if modello and modello not in MODEL_INDEX:
        return risposta("Il modello richiesto non è disponibile nel compilatore.")
    documenti = []
    for documento in fascicolo.documenti:
        if (not documento.id or documento.eliminato_il or documento.firmato_digitalmente
                or documento.fonte_documento != "TEMPLATE_ATTI_COMPILATORE"
                or (selezionato and str(documento.id).casefold() != selezionato)):
            continue
        tags = {str(tag).strip().upper() for tag in documento.tags or []}
        codici = tags.intersection(MODEL_INDEX)
        if "BOZZA-EDITOR" in tags and len(codici) == 1:
            codice = next(iter(codici))
            if not modello or codice == modello:
                documenti.append((documento, codice))
    if not documenti:
        return risposta("La bozza indicata non è disponibile nel fascicolo." if selezionato
                        else "Nel fascicolo non risultano bozze modificabili del compilatore per questa richiesta.")
    documenti.sort(key=lambda voce: (voce[0].data_caricamento, voce[0].id), reverse=True)
    pagina = int(richiesta["pagina"] or 1)
    inizio = (pagina - 1) * _PER_PAGINA
    pagina_documenti = documenti[inizio:inizio + _PER_PAGINA]
    if not pagina_documenti:
        return risposta("Non risultano altre bozze in questa pagina.")
    schede = []
    for documento, codice in pagina_documenti:
        scheda = _scheda(documento.nome, [
            ("ID documento", documento.id), ("Fascicolo", fascicolo.titolo),
            ("Modello", MODEL_INDEX[codice]["name"]),
            ("Caricata il", format_datetime_it(documento.data_caricamento)),
        ])
        percorso = f"/fascicoli/{quote(str(fascicolo.id), safe='')}/documenti/{quote(str(documento.id), safe='')}"
        scheda["actions"] = [
            {"label": "Apri documento", "href": percorso + "/visualizza"},
            {"label": "Scarica il DOCX salvato", "kind": "download", "href": percorso + "/scarica"},
            {"label": "Versioni della bozza", "prompt": f"Elenca le versioni del documento id {documento.id} nel fascicolo {fascicolo.id}"},
        ]
        if utente.ha_permesso("fascicoli.scrivi"):
            scheda["actions"].append({"label": "Apri bozza nell’editor", "href": percorso + "/editor"})
        schede.append(scheda)
    if len(documenti) > inizio + _PER_PAGINA:
        filtro = f"del modello {modello}" if modello else "del compilatore"
        schede.append({"type": "actions", "title": "Bozze del compilatore", "items": [{
            "label": "Pagina successiva",
            "prompt": f"Elenca le bozze {filtro} nel fascicolo id {fid} pagina {pagina + 1}",
        }]})
    return risposta(f"Bozze del compilatore nel fascicolo «{fascicolo.titolo}» • pagina {pagina}", schede)
