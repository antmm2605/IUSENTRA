"""Consultazione del registro di Prima nota dal pannello Lex."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .periodo_consultazione import estrai_periodo_con_limiti

_RICHIESTA = re.compile(
    r"(?:mostra(?:mi)?|elenca(?:mi)?|consulta|apri|qual è)\s+(?:"
    r"(?P<tipo>(?:gli\s+)?incassi|(?:i\s+)?pagamenti|(?:i\s+)?movimenti)\s+(?:in|della)\s+"
    r"|(?P<riconciliazione>(?:i\s+)?movimenti\s+da\s+riconciliare)\s+(?:in|della)\s+"
    r"|(?P<riepilogo>(?:il\s+)?riepilogo\s+(?:della\s+)?)|(?:la\s+)?)prima nota",
    re.I,
)
_ESPORTA = re.compile(
    r"(?:esporta|scarica(?:mi)?|genera(?:mi)?)\s+(?:(?:il\s+)?csv\s+(?:della\s+)?|(?:la\s+)?"
    r"|(?P<tipo>(?:gli\s+)?incassi|(?:i\s+)?pagamenti)\s+(?:in|della)\s+)prima nota\b"
    r"(?:\s+(?:in\s+)?csv\b)?",
    re.I,
)
_DETTAGLIO = re.compile(
    r"(?:leggi|mostra(?:mi)?) (?:il )?movimento (?:di|in) prima nota id ([a-z0-9_-]{1,64})", re.I,
)
_RIGA_ESTRATTO = re.compile(
    r"(?:leggi|mostra(?:mi)?|trova(?:mi)?) (?:il )?movimento (?:di|in) prima nota "
    r"(?:per|della|associato alla) riga (?:dell['’]estratto conto|estratto conto) id ([a-z0-9_-]{1,128})",
    re.I,
)
_STORNO = re.compile(
    r'(?:storna|prepara (?:lo )?storno (?:del )?)\s*(?:il\s+)?movimento (?:di|in) prima nota'
    r'\s+(?:id\s+)?([a-z0-9_-]{1,64})(?:\s+(?:del|in data)\s+(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}))?(?:\s+motivo\s+(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»))?',
    re.I,
)
_CONFERMA_STORNO = re.compile(r"conferma storno prima nota ([a-f0-9]{24})", re.I)
_AMBITO_STORNO = "storno_prima_nota"
_PAGINA = re.compile(r"\s+pagina ([1-9]\d{0,4})$", re.I)
_PER_PAGINA = 8


def prima_nota_http_payload(question: str) -> dict | None:
    domanda = question.strip().rstrip(".!?").rstrip()
    richiesta = _RICHIESTA.match(domanda)
    esporta = _ESPORTA.match(domanda)
    dettaglio = _DETTAGLIO.fullmatch(domanda)
    riga_estratto = _RIGA_ESTRATTO.fullmatch(domanda)
    storno = _STORNO.fullmatch(domanda)
    conferma_storno = _CONFERMA_STORNO.fullmatch(domanda)
    if not (richiesta or esporta or dettaglio or riga_estratto or storno or conferma_storno):
        return None
    comando = esporta or richiesta
    coda = domanda[comando.end():] if comando else ""
    pagina = _PAGINA.search(coda) if richiesta else None
    coda = coda[:pagina.start()] if pagina else coda
    intervallo, *criteri = coda.split(";")

    from flask import current_app, g, session
    from pct.formatting import format_date_it
    from pct.ora_italiana import oggi_roma
    from web.services.react_prima_nota_bridge import build_react_prima_nota_payload, opzioni_prima_nota

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="prima_nota")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Prima nota IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fatturazione.leggi"):
        return risposta("Il profilo attivo non consente di consultare la Prima nota.")

    if (storno or conferma_storno) and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di stornare movimenti in Prima nota.")

    filtri = {}
    if intervallo.strip():
        try:
            periodo = estrai_periodo_con_limiti(intervallo.rstrip(), oggi_roma())
        except ValueError:
            return risposta("Indica date valide per consultare la Prima nota.")
        if periodo is None or periodo[0] != 0:
            return risposta("Indica il periodo, una data iniziale o una data finale per esportare il registro.") if esporta else None
        _, dal, al = periodo
        if dal and al and al < dal:
            return risposta("La data iniziale deve precedere o coincidere con quella finale.")
        if dal:
            filtri["dal"] = dal.isoformat()
        if al:
            filtri["al"] = al.isoformat()
    tipo = (comando["tipo"] or "").casefold().rpartition(" ")[2] if comando else ""
    if tipo in {"incassi", "pagamenti"}:
        filtri["tipo"] = {"incassi": "INCASSO", "pagamenti": "PAGAMENTO"}[tipo]
    if richiesta and richiesta["riconciliazione"]:
        filtri["da_riconciliare"] = "1"
    opzioni = opzioni_prima_nota()
    for criterio in criteri:
        match = re.fullmatch(r"(categoria|metodo)\s+(.+)", criterio.strip(), flags=re.I)
        if not match or match[1].casefold() in filtri:
            return risposta("Indica una sola categoria e un solo metodo. Per esempio «categoria onorari; metodo POS».")
        campo, valore = match[1].casefold(), match[2].strip(' “„”«»"').casefold()
        candidati = opzioni["metodi"] if campo == "metodo" else opzioni["categorieIncasso"] + opzioni["categoriePagamento"]
        opzione = next((voce["value"] for voce in candidati if valore in {voce["value"].casefold(), voce["label"].casefold()}), "")
        if campo == "metodo" and valore == "bonifico":
            opzione = "banca"
        if not opzione:
            return risposta(f"Il filtro {campo} non corrisponde a un valore della Prima nota.")
        filtri[campo] = opzione
    if esporta:
        href = "/prima-nota/esporta.csv"
        if filtri:
            href += "?" + urlencode(filtri)
        limiti = [(nome, filtri[nome]) for nome in ("dal", "al") if nome in filtri]
        periodo_export = " ".join(f"{nome} {format_date_it(data)}" for nome, data in limiti) or "per tutte le date"
        oggetto = {"incassi": "gli incassi", "pagamenti": "i pagamenti"}.get(tipo, "i movimenti")
        return risposta(f"Scarica il CSV con {oggetto} della Prima nota {periodo_export}.", [{
            "type": "actions", "title": "Esportazione Prima nota",
            "items": [{"label": "Scarica il CSV della Prima nota", "href": href}],
        }])

    try:
        lettore = current_app.extensions["core_runtime"]["get_prima_nota"]
        registro = build_react_prima_nota_payload(get_prima_nota=lettore, query=filtri)
    except Exception:
        current_app.logger.exception("Lettura della Prima nota da Lex non riuscita")
        return risposta("Il registro della Prima nota non è disponibile. Riprova il caricamento.")

    riepilogo = registro["summary"]
    movimenti = registro["movimenti"]
    def scheda_movimento(movimento, azioni):
        riconciliato_il = movimento["riconciliatoIl"]
        valori = (
            ("Data", format_date_it(movimento["data"])), ("Importo", movimento["importoLabel"]),
            ("Categoria", movimento["categoriaLabel"]), ("Controparte", movimento["controparte"]),
            ("Metodo", movimento["metodo"]), ("Documento", movimento["documento"]),
            ("Note", movimento["note"]), ("ID movimento", movimento["id"]),
            ("Storno di", movimento["stornoDi"]),
            ("Riconciliato il", format_date_it(riconciliato_il[:10]) if riconciliato_il else ""),
            ("ID riga dell’estratto conto", movimento["rigaEstrattoId"]),
        )
        verso = {"INCASSO": "Incasso", "PAGAMENTO": "Pagamento"}.get(movimento["tipo"], movimento["tipo"])
        return {"type": "client_card", "title": f"{verso} · {movimento['causale'] or movimento['categoriaLabel']}",
                "actions": azioni, "fields": [{"label": nome, "value": valore} for nome, valore in valori if valore]}

    if dettaglio or riga_estratto:
        from .fascicolo_accesso import fascicolo_accessibile

        if riga_estratto:
            corrispondenze = [voce for voce in movimenti if voce["rigaEstrattoId"] == riga_estratto[1]]
            if not corrispondenze:
                return risposta("Non ho trovato un movimento di Prima nota associato a questa riga dell’estratto conto.")
            if len(corrispondenze) > 1:
                return risposta("Più movimenti risultano associati a questa riga dell’estratto conto. Indica l’ID del movimento.")
            movimento = corrispondenze[0]
        else:
            movimento = next((voce for voce in movimenti if voce["id"].casefold() == dettaglio[1].casefold()), None)
            if not movimento:
                return risposta("Non ho trovato un movimento di Prima nota con questo ID.")
        azioni = []
        if movimento["incassoCollegato"] and movimento["parcellaId"]:
            azioni.append({"label": "Mostra gli incassi della parcella",
                           "prompt": f"Mostra gli incassi della parcella id {movimento['parcellaId']}"})
        if movimento["fascicoloId"] and utente.ha_permesso("fascicoli.leggi") and fascicolo_accessibile(movimento["fascicoloId"]):
            azioni.append({"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(movimento['fascicoloId'], safe='')}"})
        periodo = urlencode({"dal": movimento["data"], "al": movimento["data"]})
        selezione = urlencode({"dal": movimento["data"], "al": movimento["data"], "movimento": movimento["id"]})
        azioni.append({"label": "Apri il movimento in Prima nota", "href": f"/prima-nota?{selezione}"})
        azioni.append({"label": "Apri il giorno in Prima nota", "href": f"/prima-nota?{periodo}"})
        if movimento["stornoDi"]:
            azioni.append({"label": "Leggi il movimento originale",
                           "prompt": f"Leggi il movimento di Prima nota id {movimento['stornoDi']}"})
        return risposta("Ho consultato il movimento di Prima nota.", [scheda_movimento(movimento, azioni)])

    if conferma_storno:
        percorso = percorso_conferma(_AMBITO_STORNO, conferma_storno[1].casefold())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != session.get("tenant_slug")
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri lo storno.")
            originale = next((voce for voce in movimenti if voce["id"] == proposta["movimento"]["id"]), None)
            if (originale != proposta["movimento"] or originale["incassoCollegato"] or not originale["stornabile"]
                    or any(voce["stornoDi"] == originale["id"] for voce in movimenti)):
                return risposta("Il movimento è cambiato o non è più stornabile. Riapri il registro.")
            percorso.unlink()
            gestore = lettore()
            nuovo = gestore.storna(originale["id"], motivo=proposta["motivo"], attore=utente.username)
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri lo storno.")
        except (ValueError, KeyError) as exc:
            return risposta(str(exc))
        if gestore.write_protocol["persistentCommands"]:
            gestore.confirm_audit(nuovo.id)
        elif audit := (current_app.extensions.get("core_runtime") or {}).get("audit"):
            audit("prima_nota.stornato", "prima_nota", originale["id"], dettagli=nuovo.causale)
        return risposta("Storno registrato. Il movimento originale resta nel registro.", [{
            "type": "actions", "title": "Prima nota", "items": [
                {"label": "Apri Prima nota", "href": "/prima-nota"},
            ],
        }])
    if storno:
        data_storno = storno[2]
        motivo = next((valore.strip() for valore in storno.groups()[2:] if valore), "")
        if len(motivo) > 250:
            return risposta("Indica un motivo di massimo 250 caratteri.")
        movimento = next((m for m in movimenti if m["id"].casefold() == storno[1].casefold()), None)
        if not movimento:
            return risposta("Non ho trovato un movimento di Prima nota con questo ID.")
        marcatore = f"storno di {movimento['id']}".casefold()
        if not movimento["stornabile"] or any(
            m["stornoDi"] == movimento["id"] or marcatore in str(m["note"] or "").casefold()
            for m in movimenti
        ):
            return risposta("Il movimento è già stornato oppure è a sua volta uno storno.")
        if movimento["incassoCollegato"] and movimento["parcellaId"] and data_storno and motivo:
            from .http_registra_incasso import registra_incasso_http_payload

            return registra_incasso_http_payload(
                f"Storna il movimento id {movimento['id']} della parcella id {movimento['parcellaId']} "
                f"in data {data_storno} motivo {motivo}"
            )
        if data_storno and not movimento["incassoCollegato"]:
            return risposta("Per un movimento manuale il registro usa la data corrente dello storno. Indica il motivo.")
        giorno = movimento["data"]
        parametri = urlencode({"id": movimento["id"], "motivo": "" if movimento["incassoCollegato"] else motivo})
        periodo_storno = urlencode({"dal": giorno, "al": giorno})
        titolo = f"{movimento['importoLabel']} · {movimento['causale'] or movimento['categoriaLabel']}"
        testo = ("Verifica l’incasso nella scheda della parcella, indica il motivo e conferma lo storno."
                 if movimento["incassoCollegato"] else "Verifica il movimento nel registro e conferma lo storno.")
        azioni = [{"label": "Apri lo storno", "href": f"/prima-nota?{periodo_storno}#storna?{parametri}"}]
        blocchi_storno = []
        if movimento["incassoCollegato"] and movimento["parcellaId"]:
            azioni.append({"label": "Mostra gli incassi della parcella",
                           "prompt": f"Mostra gli incassi della parcella id {movimento['parcellaId']}"})
            testo = ("Per preparare lo storno da Lex, indica la data dello storno e il motivo insieme all’ID del movimento. "
                     "Puoi consultare gli incassi della parcella prima di procedere.")
        if motivo and not movimento["incassoCollegato"]:
            nonce = secrets.token_hex(12)
            crea_conferma(_AMBITO_STORNO, nonce, {"movimento": movimento, "motivo": motivo,
                                                  "utente": str(utente.id), "studio": session.get("tenant_slug"),
                                                  "creato": time.time()})
            blocchi_storno.append({"type": "client_card", "title": f"Storno · {titolo}", "fields": [
                {"label": "Movimento originale", "value": movimento["id"]},
                {"label": "Motivo", "value": motivo},
            ]})
            azioni.append({"label": "Conferma lo storno", "kind": "mutation", "requires_confirmation": True,
                           "prompt": f"Conferma storno Prima nota {nonce}"})
        blocchi_storno.append({"type": "actions", "title": f"Storno · {titolo}", "items": azioni})
        return risposta(testo, blocchi_storno)
    blocchi = [{"type": "client_card", "title": "Totali del periodo", "fields": [
        {"label": "Incassi", "value": riepilogo["incassiLabel"]},
        {"label": "Pagamenti", "value": riepilogo["pagamentiLabel"]},
        {"label": "Saldo", "value": riepilogo["saldoLabel"]},
        {"label": "Movimenti nel periodo", "value": str(riepilogo["movimenti"])},
        {"label": "Movimenti da riconciliare", "value": str(registro["nonRiconciliati"])},
    ]}]
    filtrato = registro["filteredSummary"]
    if filtrato is not None:
        blocchi.append({"type": "client_card", "title": "Totali dei movimenti filtrati", "fields": [
            {"label": "Incassi", "value": filtrato["incassiLabel"]},
            {"label": "Pagamenti", "value": filtrato["pagamentiLabel"]},
            {"label": "Saldo filtrato", "value": filtrato["saldoLabel"]},
            {"label": "Movimenti filtrati", "value": str(filtrato["movimenti"])},
        ]})
    navigazione = []
    if richiesta["riepilogo"]:
        riepilogo = filtrato if filtrato is not None else riepilogo
        if riepilogo["perCategoria"]:
            blocchi.append({"type": "client_card", "title": "Totali per categoria", "fields": [
                {"label": voce["label"], "value": voce["importoLabel"]} for voce in riepilogo["perCategoria"]
            ]})
        testo = "Riepilogo della Prima nota."
    else:
        numero = int(pagina[1]) if pagina else 1
        pagine = max(1, (len(movimenti) + _PER_PAGINA - 1) // _PER_PAGINA)
        if numero > pagine:
            return risposta(f"Il registro filtrato contiene {pagine} pagine.")
        offset = (numero - 1) * _PER_PAGINA
        for movimento in movimenti[offset:offset + _PER_PAGINA]:
            blocchi.append(scheda_movimento(movimento, [{
                "label": "Leggi il movimento", "prompt": f"Leggi il movimento di Prima nota id {movimento['id']}",
            }]))
        testo = f"Movimenti corrispondenti ai filtri {len(movimenti)}. Pagina {numero} di {pagine}." if movimenti else (
            "Non risultano movimenti per i filtri indicati."
        )
        comando_filtrato = (domanda[:pagina.start() + comando.end()] if pagina else domanda).rstrip()
        if numero > 1:
            navigazione.append({"label": "Pagina precedente", "prompt": f"{comando_filtrato} pagina {numero - 1}"})
        if numero < pagine:
            navigazione.append({"label": "Pagina successiva", "prompt": f"{comando_filtrato} pagina {numero + 1}"})
    href = f"/prima-nota?{urlencode(filtri)}" if filtri else "/prima-nota"
    azioni = [*navigazione, {"label": "Apri il registro", "href": href}]
    if richiesta["riconciliazione"]:
        azioni.append({"label": "Scarica i movimenti da riconciliare",
                       "href": "/prima-nota/esporta.csv?" + urlencode(filtri)})
    blocchi.append({"type": "actions", "title": "Prima nota", "items": azioni})
    return risposta(testo, blocchi)
