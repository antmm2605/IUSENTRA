"""Consultazione degli incarichi registrati in CTU e perizie."""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|quali sono)\s+(?:(?:gli|le|i|la)\s+|l[\x27’])?"
    r"(?:incaric(?:o|hi) (?:ctu|perital[ei])|nomine (?:ctu|peritali)|consulenze peritali|consulenti di parte)"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)


_NUOVO = re.compile(
    r"\s*(?:registra|prepara|crea)\s+(?:un\s+)?(?:nuovo\s+)?incarico\s+ctu\s+"
    r'(?:per\s+)?(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)\s+'
    r"(?:nel fascicolo|nella pratica)(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)
_SCADENZE = re.compile(
    r"\s*(?:proponi|prepara)\s+(?:le\s+)?scadenze(?:\s+in bozza)?\s+(?:del\s+)?ctu"
    r'(?:\s+(?:di\s+)?(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»))?'
    r"\s+(?:del|nel) fascicolo(?:\s+(.+?))?\s*[.!?]?\s*$",
    re.I,
)

_CITAZIONE = r'(?:"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»)'
_NUOVO_CTP = re.compile(
    rf"\s*(?:aggiungi|registra)\s+(?:il\s+)?(?:ctp|consulente di parte)\s+(?P<nome>{_CITAZIONE})"
    rf"(?:\s+per la parte\s+(?P<parte>{_CITAZIONE}))?(?:\s+email\s+(?P<email>{_CITAZIONE}))?"
    rf"\s+all['’]incarico\s+ctu(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?"
    r"\s+(?:del|nel) fascicolo(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_OPERAZIONI = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|quali sono)\s+(?:le\s+)?operazioni\s+peritali"
    rf"(?:\s+(?:del\s+)?ctu(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?)?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_LIQUIDAZIONE = re.compile(
    r"\s*(?:mostra(?:mi)?|leggi(?:mi)?|qual [èe]|dammi)\s+"
    r"(?:(?:la|il|lo|i)\s+)?(?:liquidazione|dati di liquidazione|importo liquidato|stato della liquidazione)"
    rf"\s*(?:del\s+)?ctu(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_ISTANZA = re.compile(
    r"\s*(?:prepara|genera|crea)\s+(?:(?:la|una)\s+)?(?:bozza (?:dell['’]istanza|di istanza)|l['’]istanza|istanza)\s+di liquidazione"
    rf"\s+(?:del\s+)?ctu(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?"
    r"\s+(?:del|nel) fascicolo(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_DATA = r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
_AGGIORNA_LIQUIDAZIONE = re.compile(
    r"\s*(?:registra|imposta|aggiorna)\s+(?:l['’])?importo liquidato"
    rf"\s+(?:del\s+)?ctu(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?"
    r"\s+(?:del fascicolo|della pratica)(?:\s+(?P<fascicolo>.+?))?\s+(?:a|pari a)\s+"
    rf"(?P<importo>\d{{1,3}}(?:\.\d{{3}}){{1,3}}(?:,\d{{1,2}})?|\d{{1,10}}(?:[,.]\d{{1,2}})?)(?:\s*(?:euro|€))?"
    rf"(?:\s+decreto comunicato il\s+(?P<decreto>{_DATA}))?\s*[.!?]?\s*$",
    re.I,
)

_NUOVA_OPERAZIONE = re.compile(
    rf"\s*(?:registra|prepara|aggiungi)\s+(?:un[ao]?\s+)?(?:operazione peritale(?: di)?\s+)?"
    rf"(?P<tipo>inizio operazioni|inizio|sopralluogo|riunione|udienza|studio e redazione|studio)\s+(?:il|del)\s+(?P<data>{_DATA})"
    r"(?:\s+alle\s+(?P<ora>\d{1,2}:\d{2}))?(?:\s+durata\s+(?P<minuti>\d{1,4})\s+minut[io])?"
    rf"(?:\s+luogo\s+(?P<luogo>{_CITAZIONE}))?(?:\s+descrizione\s+(?P<descrizione>{_CITAZIONE}))?"
    rf"(?P<presenza>\s+alla presenza del giudice)?\s+(?:per|nell['’]|all['’])(?:\s*il\s+|\s+)?(?:incarico\s+)?ctu"
    rf"(?:\s+(?:di\s+)?(?P<ctu>{_CITAZIONE}))?\s+(?:del|nel) fascicolo"
    r"(?:\s+(?P<fascicolo>.+?))?\s*[.!?]?\s*$",
    re.I,
)

_VOCE_DATA = rf"(nomina|bozza|osservazioni|deposito)\s+({_DATA})"
_DATE_FINALI = re.compile(rf"(?:^|\s+)con\s+((?:{_VOCE_DATA})(?:\s+{_VOCE_DATA})*)$", re.I)
_CAMPI_DATE = {"nomina": "dataNomina", "bozza": "termineBozza",
               "osservazioni": "termineOsservazioni", "deposito": "termineDeposito"}


def _data_iso(testo: str) -> str:
    if "/" in testo:
        return datetime.strptime(testo, "%d/%m/%Y").date().isoformat()
    return date.fromisoformat(testo).isoformat()


def incarichi_ctu_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    nuovo = _NUOVO.fullmatch(question)
    scadenze = _SCADENZE.fullmatch(question)
    nuovo_ctp = _NUOVO_CTP.fullmatch(question)
    operazioni = _OPERAZIONI.fullmatch(question)
    nuova_operazione = _NUOVA_OPERAZIONE.fullmatch(question)
    liquidazione = _LIQUIDAZIONE.fullmatch(question)
    aggiorna_liquidazione = _AGGIORNA_LIQUIDAZIONE.fullmatch(question)
    istanza = _ISTANZA.fullmatch(question)
    match = nuovo or scadenze or nuovo_ctp or operazioni or nuova_operazione or liquidazione or aggiorna_liquidazione or istanza or _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app
    from web.bootstrap.ctu_routes import _incarico_payload
    from web.helpers import get_fascicoli
    from web.services.permessi_route import utente_ha_permesso
    from web.services.react_fascicoli_bridge import _italian_dates_in_text

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="incarichi_ctu")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "CTU e perizie IUSENTRA", "renderer_blocks": blocchi}
        return payload

    if not utente_ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare gli incarichi peritali.")
    if (nuovo or scadenze or nuovo_ctp or nuova_operazione or aggiorna_liquidazione or istanza) and not utente_ha_permesso("fascicoli.scrivi"):
        return risposta("Il profilo attivo non consente questa operazione sugli incarichi peritali.")
    campi_bozza = {}
    if nuovo:
        *nomi, riferimento = nuovo.groups()
        nome = next(voce.strip() for voce in nomi if voce is not None)
        if not nome or len(nome) > 160:
            return risposta("Indica il nominativo del CTU tra virgolette, fino a 160 caratteri.")
        campi_bozza["nomeCtu"] = nome
        if date_finali := _DATE_FINALI.search(riferimento or ""):
            riferimento = riferimento[:date_finali.start()]
            try:
                for voce, valore in re.findall(_VOCE_DATA, date_finali[1], re.I):
                    campo = _CAMPI_DATE[voce.casefold()]
                    if campo in campi_bozza:
                        raise ValueError("termine ripetuto")
                    campi_bozza[campo] = _data_iso(valore)
            except ValueError:
                return risposta("Indica una sola data valida per ciascuna voce: nomina, bozza, osservazioni e deposito.")
    elif nuovo_ctp:
        riferimento = nuovo_ctp["fascicolo"]
        nome_incarico = (nuovo_ctp["ctu"] or "")[1:-1].strip()
        ctp = {campo: (nuovo_ctp[campo] or "")[1:-1].strip() for campo in ("nome", "parte", "email")}
        if not ctp["nome"] or any(len(valore) > 160 for valore in ctp.values()):
            return risposta("Indica il nome del consulente e usa al massimo 160 caratteri per campo.")
        if ctp["email"] and not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", ctp["email"]):
            return risposta("Indica un solo indirizzo email valido per il consulente.")
    elif nuova_operazione:
        riferimento = nuova_operazione["fascicolo"]
        nome_incarico = (nuova_operazione["ctu"] or "")[1:-1].strip()
        operazione_bozza = {
            "tipo": nuova_operazione["tipo"].casefold().split()[0],
            "luogo": (nuova_operazione["luogo"] or "")[1:-1].strip(),
            "descrizione": (nuova_operazione["descrizione"] or "")[1:-1].strip(),
        }
        try:
            operazione_bozza["data"] = _data_iso(nuova_operazione["data"])
            if ora := nuova_operazione["ora"]:
                operazione_bozza["ora"] = datetime.strptime(ora, "%H:%M").strftime("%H:%M")
        except ValueError:
            return risposta("Indica una data e, se presente, un orario valido per l’operazione peritale.")
        if durata := nuova_operazione["minuti"]:
            minuti = int(durata)
            if minuti > 1440:
                return risposta("Indica una durata compresa tra 0 e 1440 minuti.")
            operazione_bozza.update(ore=str(minuti // 60), minuti=str(minuti % 60))
        if nuova_operazione["presenza"]:
            operazione_bozza["presenza_giudice"] = "1"
        if len(operazione_bozza["luogo"]) > 160 or len(operazione_bozza["descrizione"]) > 300:
            return risposta("Usa al massimo 160 caratteri per il luogo e 300 per la descrizione.")
    elif aggiorna_liquidazione:
        riferimento = aggiorna_liquidazione["fascicolo"]
        nome_incarico = (aggiorna_liquidazione["ctu"] or "")[1:-1].strip()
        importo = aggiorna_liquidazione["importo"]
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", importo):
            importo = importo.replace(".", "")
        parte_intera, _, decimali = importo.replace(".", ",").partition(",")
        if len(parte_intera) > 10:
            return risposta("Indica un importo con al massimo dieci cifre intere.")
        liquidazione_bozza = {"importoLiquidato": f"{int(parte_intera)},{decimali.ljust(2, '0')}"}
        if decreto := aggiorna_liquidazione["decreto"]:
            try:
                liquidazione_bozza["dataComunicazioneDecreto"] = _data_iso(decreto)
            except ValueError:
                return risposta("Indica una data valida per la comunicazione del decreto.")
    elif consultazione := operazioni or liquidazione or istanza:
        riferimento = consultazione["fascicolo"]
        nome_incarico = (consultazione["ctu"] or "")[1:-1].strip()
    elif scadenze:
        *nominativi, riferimento = scadenze.groups()
        nome_incarico = next((voce.strip() for voce in nominativi if voce is not None), "")
    else:
        riferimento = match[1]
    riferimento = (riferimento or "").strip(' “„”«»"')
    try:
        pratiche = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(pratiche) != 1:
            return risposta("Indica un solo fascicolo visibile. Per un RG condiviso, specifica anno e ufficio giudiziario.")
        fascicolo = pratiche[0]
        get_ctu = (current_app.extensions.get("core_runtime") or {}).get("get_ctu")
        if not callable(get_ctu):
            return risposta("Il registro degli incarichi peritali non è disponibile.")
        if not nuovo:
            incarichi_registrati = get_ctu().per_fascicolo(fascicolo.id)
            if not scadenze and not nuovo_ctp and not operazioni and not nuova_operazione and not liquidazione and not aggiorna_liquidazione and not istanza:
                incarichi = [_incarico_payload(incarico) for incarico in incarichi_registrati]
    except Exception:
        current_app.logger.exception("Lettura Lex degli incarichi peritali non riuscita")
        return risposta("Il registro degli incarichi peritali non è leggibile in questa richiesta.")

    fid = quote(str(fascicolo.id), safe="")
    if nuovo:
        parametri = urlencode({"fascicolo": fascicolo.id, **campi_bozza})
        return risposta("Verifica il nominativo e i termini nel modulo CTU, poi premi «Registra incarico».", [{
            "type": "client_card", "title": campi_bozza["nomeCtu"], "subtitle": fascicolo.titolo,
            "fields": [{"label": "Ufficio giudiziario", "value": fascicolo.tribunale}] if fascicolo.tribunale else [],
            "actions": [{"label": "Apri Nuovo incarico CTU", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
        }])
    if scadenze or nuovo_ctp or operazioni or nuova_operazione or liquidazione or aggiorna_liquidazione or istanza:
        from pct.ctu import proposte_scadenze_incarico
        from pct.template_atti_lex_service import normalize_text

        candidati = [
            incarico for incarico in incarichi_registrati
            if not nome_incarico or normalize_text(nome_incarico) in {
                normalize_text(incarico.nome_ctu), normalize_text(incarico.id),
            }
        ]
        if not candidati:
            return risposta("Non ho trovato un incarico CTU con questo riferimento nel fascicolo.")
        if liquidazione and (not nome_incarico or len(candidati) == 1):
            from web.bootstrap.ctu_routes import _STATO_LABEL

            blocchi = []
            for incarico in candidati:
                campi = [{"label": "Stato dell’incarico", "value": _STATO_LABEL.get(incarico.stato, incarico.stato)}]
                if fascicolo.tribunale:
                    campi.append({"label": "Ufficio giudiziario", "value": fascicolo.tribunale})
                if incarico.data_deposito_relazione:
                    campi.append({"label": "Relazione depositata", "value": _italian_dates_in_text(incarico.data_deposito_relazione)})
                if incarico.data_comunicazione_decreto:
                    campi.append({"label": "Comunicazione del decreto", "value": _italian_dates_in_text(incarico.data_comunicazione_decreto)})
                importo = str(incarico.importo_liquidato).strip() if incarico.importo_liquidato is not None else ""
                campi.append({"label": "Importo liquidato (€)", "value": importo or "Non registrato"})
                parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id, "gestione": "1"})
                blocchi.append({
                    "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
                    "fields": campi,
                    "actions": [{"label": "Apri Stato e liquidazione", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
                })
            return risposta(f"Liquidazione registrata negli incarichi CTU di «{fascicolo.titolo}».", blocchi)
        if operazioni and (not nome_incarico or len(candidati) == 1):
            blocchi = []
            for incarico in candidati:
                campi = []
                for operazione in incarico.operazioni:
                    quando = " ".join(
                        str(voce) for voce in (
                            _italian_dates_in_text(operazione.get("data", "")), operazione.get("ora"),
                        ) if voce
                    )
                    minuti = operazione.get("minuti")
                    dettagli = " · ".join(str(voce) for voce in (
                        operazione.get("descrizione"), operazione.get("luogo"),
                        f"{minuti} min" if minuti else "",
                        "Alla presenza del giudice" if operazione.get("presenza_giudice") else "",
                    ) if voce)
                    tipo = str(operazione.get("tipo") or "Operazione").replace("_", " ").capitalize()
                    campi.append({"label": f"{quando} · {tipo}" if quando else tipo, "value": dettagli or "Registrata"})
                parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id, "gestione": "1"})
                blocchi.append({
                    "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
                    "fields": campi or [{"label": "Operazioni", "value": "Nessuna registrata"}],
                    "actions": [{"label": "Apri Operazioni peritali", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
                })
            return risposta(f"Registro delle operazioni peritali di «{fascicolo.titolo}».", blocchi)
        if len(candidati) > 1:
            return risposta("Più incarichi CTU corrispondono. Indica il nominativo completo o l’ID dell’incarico tra virgolette.", [{
                "type": "client_card", "title": "Incarichi corrispondenti",
                "fields": [{"label": incarico.nome_ctu or "CTU", "value": incarico.id} for incarico in candidati],
            }])
        incarico = candidati[0]
        if istanza:
            if incarico.ruolo_studio != "AUSILIARIO":
                return risposta("Il comando per la bozza è disponibile negli incarichi in cui lo studio assiste il CTU.")
            criterio = (incarico.compenso_input or {}).get("modalita")
            campi = [{"label": "Ufficio giudiziario", "value": fascicolo.tribunale}] if fascicolo.tribunale else []
            if criterio in {"tabella", "vacazioni"}:
                campi.append({"label": "Criterio di compenso salvato", "value": criterio.capitalize()})
                testo = "Rivedi i dati salvati del compenso, poi premi «Bozza istanza di liquidazione»."
            else:
                testo = "Compila i dati del compenso nel modulo, poi premi «Bozza istanza di liquidazione»."
            parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id,
                                   "gestione": "1", "compenso": "1"})
            return risposta(testo, [{
                "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
                "fields": campi,
                "actions": [{"label": "Apri Bozza istanza di liquidazione", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
            }])
        if aggiorna_liquidazione:
            parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id,
                                   "gestione": "1", **liquidazione_bozza})
            campi = [{"label": "Importo liquidato (€)", "value": liquidazione_bozza["importoLiquidato"]}]
            if decreto := liquidazione_bozza.get("dataComunicazioneDecreto"):
                campi.append({"label": "Comunicazione del decreto", "value": _italian_dates_in_text(decreto)})
            return risposta("Verifica i dati e premi «Salva» in Stato e liquidazione.", [{
                "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
                "fields": campi,
                "actions": [{"label": "Apri Modifica liquidazione CTU", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
            }])
        if nuova_operazione:
            parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id,
                                   "gestione": "1", "operazione": "1", **operazione_bozza})
            return risposta("Verifica i dati nella scheda dell’incarico e premi «Registra operazione».", [{
                "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
                "fields": [
                    {"label": "Attività", "value": operazione_bozza["tipo"].capitalize()},
                    {"label": "Data", "value": _italian_dates_in_text(operazione_bozza["data"])},
                ],
                "actions": [{"label": "Apri Registra operazione peritale", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
            }])
        if nuovo_ctp:
            if any(
                normalize_text(voce.nome) == normalize_text(ctp["nome"])
                and normalize_text(voce.parte) == normalize_text(ctp["parte"])
                for voce in incarico.consulenti_parte
            ):
                return risposta("Il consulente risulta già registrato per questa parte nell’incarico.")
            parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id, "ctp": "1", **ctp})
            return risposta("Verifica il consulente nella scheda dell’incarico e premi «Registra consulente».", [{
                "type": "client_card", "title": ctp["nome"], "subtitle": fascicolo.titolo,
                "fields": [{"label": "Incarico CTU", "value": incarico.nome_ctu or incarico.id}],
                "actions": [{"label": "Apri Aggiungi consulente di parte", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
            }])
        proposte = proposte_scadenze_incarico(incarico)
        if not proposte:
            return risposta("Nell’incarico non risultano date da proporre nello scadenziario.")
        parametri = urlencode({"fascicolo": fascicolo.id, "incarico": incarico.id})
        return risposta("Verifica le date e premi «Proponi scadenze» nel registro CTU per generare le bozze.", [{
            "type": "client_card", "title": incarico.nome_ctu or "Incarico CTU", "subtitle": fascicolo.titolo,
            "fields": [
                {"label": proposta["titolo"], "value": _italian_dates_in_text(proposta["data_scadenza"])}
                for proposta in proposte
            ],
            "actions": [{"label": "Apri Proponi scadenze CTU", "href": f"/fascicoli/{fid}#ctu?{parametri}"}],
        }])

    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri CTU e perizie", "href": f"/fascicoli/{fid}#ctu"},
    ]}
    if not incarichi:
        return risposta(f"Non risultano incarichi registrati in CTU e perizie per «{fascicolo.titolo}».", [fonte])

    blocchi = []
    for incarico in incarichi:
        campi = [
            {"label": label, "value": valore}
            for label, valore in (
                ("Ufficio giudiziario", fascicolo.tribunale), ("Stato", incarico["statoLabel"]),
                ("Ruolo dello studio", incarico["ruoloStudio"]), ("Albo", incarico["albo"]),
                ("PEC CTU", incarico["pecCtu"]), ("Quesiti", incarico["quesiti"]),
            )
            if valore
        ]
        campi.extend(
            {"label": tappa["label"], "value": _italian_dates_in_text(tappa["data"])}
            for tappa in incarico["timeline"] if tappa["data"]
        )
        campi.extend({
            "label": "Consulente di parte",
            "value": " · ".join(dato for dato in (ctp["nome"], ctp["parte"], ctp["email"]) if dato),
        } for ctp in incarico["consulentiParte"] if ctp["nome"])
        campi.extend({"label": "Avviso sui termini", "value": avviso} for avviso in incarico["avvisi"])
        blocchi.append({
            "type": "client_card", "title": incarico["nomeCtu"] or "Incarico CTU",
            "subtitle": fascicolo.titolo, "fields": campi,
        })
    return risposta(f"Incarichi registrati in CTU e perizie per «{fascicolo.titolo}».", [*blocchi, fonte])
