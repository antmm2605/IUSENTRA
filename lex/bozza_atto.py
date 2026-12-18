"""La bozza completa dell'atto chiesta a Lex in chat: modello del catalogo compilato con i dati del software.

Il motore è quello dei modelli del software (``pct/compilatore_atti``): Lex sceglie il modello del catalogo, il
compilatore lo riempie con anagrafica del cliente e della controparte, dati dello studio, fascicolo (ufficio, R.G.,
giudice, importi, documenti) e con i dati scritti nella domanda. Il modello di linguaggio scrive al più le parti
narrative (``narrativa``), con i controlli della stesura guidata; tutto il resto è codice.

Regole:
- un dato non si inventa: ciò che manca davvero resta nell'atto come «[nome del dato: motivo]» e va nell'elenco
  «Dati da completare»;
- ogni dato dell'atto (nomi di società, codici fiscali, partite IVA, PEC, date, importi, numeri di ruolo) deve
  provenire dal fascicolo, dall'anagrafica, dallo studio, dalla domanda o da un calcolo del software:
  ``dati_senza_provenienza`` lo controlla a ogni bozza;
- le norme citate nell'atto si verificano sulla biblioteca vigente (``norme_citate``);
- nulla si salva: il salvataggio nel fascicolo passa dalla conferma (``lex/bozza_atto_runtime.py``).

Base: art. 2229 ss. c.c. e art. 13 L. 247/2012 (l'atto resta dell'avvocato, che lo rivede e lo firma);
art. 125 c.p.c. e art. 163 c.p.c. (contenuto degli atti di parte); art. 83 c.p.c. (procura).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any

# ---------------------------------------------------------------- motivi dei dati mancanti

ANAGRAFICA = "non presente in anagrafica"
FASCICOLO = "non presente nel fascicolo"
STUDIO = "non presente nei dati dello studio (Impostazioni)"
DOMANDA = "non presente nel fascicolo né indicato nella domanda"


@dataclass
class Mancante:
    etichetta: str
    motivo: str

    @property
    def marcatore(self) -> str:
        return f"[{self.etichetta}: {self.motivo}]"


@dataclass
class Dato:
    etichetta: str
    valore: str
    fonte: str


@dataclass
class BozzaAtto:
    model_code: str
    nome_modello: str
    testo: str
    compilati: list[Dato] = field(default_factory=list)
    mancanti: list[Mancante] = field(default_factory=list)
    avvertenze: list[str] = field(default_factory=list)
    norme: list[dict[str, str]] = field(default_factory=list)
    senza_provenienza: list[str] = field(default_factory=list)
    narrativa: dict[str, Any] = field(default_factory=dict)
    fascicolo_id: str = ""
    narrativi_vuoti: list[str] = field(default_factory=list)

    @property
    def completa(self) -> bool:
        return not self.mancanti and not self.senza_provenienza

    @property
    def titolo(self) -> str:
        if self.model_code == "CIV_PROC_001":
            return "Anteprima della procura da " + ("completare" if self.mancanti else "verificare")
        return f"Bozza dell'atto — {self.nome_modello}"

    @property
    def sottotitolo(self) -> str:
        return (f"Modello {self.model_code} del catalogo atti di IUSENTRA, compilato con i dati del software. "
                "Da rivedere e firmare: nulla è stato salvato.")

    def sezione(self, *, con_testo: bool = True) -> str:
        """La sezione della risposta in chat: atto (se richiesto), dati da completare, provenienza e norme.

        In chat il testo dell'atto va nel blocco documento, che conserva gli a capo (``con_testo=False``)."""
        righe = [f"**{self.titolo}** (modello `{self.model_code}` del catalogo atti di IUSENTRA, compilato con i dati "
                 "del software)" + ("" if con_testo else ": il testo completo è nel riquadro qui sotto."), ""]
        if con_testo:
            # Una riga vuota fra le righe: la chat rende il testo come markdown e unirebbe le righe semplici.
            righe.append("\n\n".join(r for r in self.testo.splitlines() if r.strip()))
            righe.append("")
        righe += ["**Dati da completare**"]
        if self.mancanti:
            righe += [f"- {m.etichetta}: {m.motivo}." for m in self.mancanti]
        else:
            righe.append("- Nessuno: tutti i dati dell'atto risultano dal fascicolo, dall'anagrafica, dallo studio o "
                         "dalla domanda.")
        if self.compilati:
            righe += ["", "**Da dove vengono i dati**"]
            righe += [f"- {d.etichetta}: {d.valore} ({d.fonte})" for d in self.compilati]
        if self.norme:
            righe += ["", "**Norme citate nell'atto** (verificate sulla biblioteca normativa vigente di IUSENTRA)"]
            for n in self.norme:
                righe.append(f"- {n['citazione']} — {n['esito']}" + (f": {n['url']}" if n.get("url") else ""))
        if self.senza_provenienza:
            righe += ["", "**Attenzione**",
                      "- Questi dati compaiono nell'atto ma non risultano dal fascicolo, dall'anagrafica, dallo studio "
                      "né dalla domanda: vanno verificati prima di ogni uso: " + ", ".join(self.senza_provenienza) + "."]
        if self.avvertenze:
            righe += ["", "**Avvertenze sulla bozza**"] + [f"- {a}" for a in self.avvertenze]
        return "\n".join(righe)

    def to_dict(self) -> dict[str, Any]:
        return {"model_code": self.model_code, "nome_modello": self.nome_modello, "testo": self.testo,
                "compilati": [d.__dict__ for d in self.compilati],
                "mancanti": [{"etichetta": m.etichetta, "motivo": m.motivo, "marcatore": m.marcatore} for m in self.mancanti],
                "avvertenze": list(self.avvertenze), "norme": list(self.norme),
                "senza_provenienza": list(self.senza_provenienza), "completa": self.completa,
                "fascicolo_id": self.fascicolo_id}


# ---------------------------------------------------------------- scelta del modello

# Richieste che il solo punteggio del catalogo non distingue bene: la frase decide il modello.
_MODELLI_PER_FRASE: tuple[tuple[str, str], ...] = (
    (r"\blettera (?:al|per il|alla|per la) client", "STR_COM_001"),
    (r"\b(?:lettera|comunicazione) (?:informativa|di aggiornamento)\b", "STR_COM_001"),
    (r"\bmessa in mora\b", "STR_MM_001"),
    (r"\bopposizione (?:a|al|contro (?:il|un)) decreto ingiuntivo\b", "CIV_OPPDI_001"),
    (r"\bricorso (?:per|in materia di|di) (?:diritto del )?lavoro\b|\bricorso (?:ex )?art\.? ?414\b", "LAV_RIC_001"),
    (r"\bcomparsa di costituzione\b", "CIV_COM_001"),
    (r"\bprocura alle liti\b", "CIV_PROC_001"),
    (r"\batto di precetto\b|\bprecetto\b", "CIV_PREC_001"),
)
# Modelli generici: valgono solo quando non c'è niente di più specifico (né nel catalogo né nella bozza della regola
# dell'harness, per esempio l'istanza di rinvio pregiudiziale ex art. 267 TFUE).
_GENERICI_PER_FRASE: tuple[tuple[str, str], ...] = (
    (r"\bistanza\b", "CIV_IST_001"),
)
MODELLI_GENERICI = {"CIV_IST_001", "PEN_IST_001", "TRIB_IST_001", "CIV_MEM_001", "AMM_SEG_001", "CIV_ICAUT_001"}
# Sotto questa soglia un modello «ambiguo» del catalogo è una coincidenza di parole: non si compila.
SOGLIA_AMBIGUO = 0.45


def modello_per_frase(domanda: str) -> str:
    """Il modello che la richiesta nomina senza ambiguità («lettera al cliente», «procura alle liti»…), se c'è."""
    from pct.compilatore_atti import get_modello
    from pct.template_atti_lex_service import normalize_text

    testo = normalize_text(domanda)
    return next((codice for schema, codice in _MODELLI_PER_FRASE if re.search(schema, testo) and get_modello(codice)), "")


def scegli_modello(domanda: str) -> tuple[str, str] | None:
    """Codice e nome del modello del catalogo da compilare, oppure None se il catalogo non ne ha uno certo."""
    from pct.compilatore_atti import get_modello
    from pct.template_atti_lex_service import resolve_template_for_query

    codice = modello_per_frase(domanda)
    if codice:
        return codice, str(get_modello(codice)["name"])
    trovato = resolve_template_for_query(domanda)
    certo = trovato.found and trovato.model_code and get_modello(trovato.model_code) and not (
        trovato.ambiguous and trovato.score < SOGLIA_AMBIGUO)
    if certo and trovato.model_code not in MODELLI_GENERICI:
        return trovato.model_code, str(get_modello(trovato.model_code)["name"])
    # Nessun modello specifico: il generico solo se la richiesta lo nomina (o se il catalogo stesso indica quello).
    from pct.template_atti_lex_service import normalize_text

    testo = normalize_text(domanda)
    generico = next((c for schema, c in _GENERICI_PER_FRASE if re.search(schema, testo) and get_modello(c)), "")
    generico = generico or (trovato.model_code if certo else "")
    return (generico, str(get_modello(generico)["name"])) if generico else None


def e_generico(model_code: str) -> bool:
    return model_code in MODELLI_GENERICI


# ---------------------------------------------------------------- dati scritti nella domanda

_RUOLI = (
    r"creditor[ea]|debitor[ea]|ricorrente|resistente|attor[ea]|attrice|convenut[oa]|committente|appaltatore|"
    r"conduttor[ea]|conduttrice|locator[ea]|locatrice|lavorat(?:ore|rice)|datore di lavoro|cliente|controparte|"
    r"mittente|destinatari[oa]|opponente|oppost[oa]|intimat[oa]|consumat(?:ore|rice)|venditor[ea]|contribuente|"
    r"imputat[oa]|interessat[oa]|fornitore|assistit[oa]|condomin[oa]|ingiunt[oa]"
)
_SUFFISSO_SOCIETA = r"(?:s\.?\s?r\.?\s?l\.?(?:s\.?)?|s\.?\s?p\.?\s?a\.?|s\.?\s?n\.?\s?c\.?|s\.?\s?a\.?\s?s\.?|soc\.? coop\.?)"
_PAROLA_NOME = r"(?:[A-ZÀ-Ý][\w'’&.-]*|d['’][A-ZÀ-Ý][\w'’-]*|di|de|del|della|dei|degli|van|von)"
_NOME = rf"(?P<nome>[A-ZÀ-Ý][\w'’&.-]*(?:\s+{_PAROLA_NOME})*(?:\s+{_SUFFISSO_SOCIETA})?)"
_PARTE = re.compile(rf"\b(?P<ruolo>{_RUOLI})\s+(?:fittizi[oa]\s+|di nome\s+|signor[ea]?\s+|sig\.(?:ra)?\s+)?{_NOME}")
_IMPORTO = re.compile(r"(?:€\s*(?P<a>\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)"
                      r"|(?P<b>\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:euro|eur|€))", re.I)
_CAUSALE = re.compile(r"(?:euro|€)\s+(?:di|da|per|a titolo di)\s+(?P<causale>[^,.;()\n]{3,80})", re.I)
_DATA = r"(\d{1,2}/\d{1,2}/\d{4})"
_DECRETO = re.compile(r"decreto ingiuntivo\s+n\.?\s*(?P<numero>\d{1,7}\s*/\s*\d{4})", re.I)
_NOTIFICATO = re.compile(r"notificat[oa]\s+(?:il|in data)\s+" + _DATA, re.I)
_EMESSO = re.compile(r"(?:emess[oa]|del|in data)\s+" + _DATA, re.I)

# Ruoli della parte assistita negli atti di chi agisce; negli atti di chi si difende si invertono.
_ATTIVI = {"creditore", "creditrice", "ricorrente", "attore", "attrice", "committente", "locatore", "locatrice",
           "lavoratore", "lavoratrice", "mittente", "consumatore", "consumatrice", "contribuente", "interessato",
           "interessata", "fornitore", "condominio", "opponente"}
_PASSIVI = {"debitore", "debitrice", "resistente", "convenuto", "convenuta", "appaltatore", "conduttore",
            "conduttrice", "datore di lavoro", "destinatario", "destinataria", "venditore", "venditrice",
            "intimato", "intimata", "condomino", "condomina", "opposto", "opposta", "ingiunto", "ingiunta"}
_SEMPRE_ASSISTITO = {"cliente", "assistito", "assistita", "imputato", "imputata"}
_SEMPRE_CONTROPARTE = {"controparte"}
# Atti in cui l'assistito è chi si difende o chi si oppone (debitore ingiunto, convenuto, resistente).
MODELLI_DIFESA = {"CIV_OPPDI_001", "CIV_COM_001", "CIV_LAVMEM_001", "LAV_MEM_001", "CIV_OPESE_001",
                  "CIV_OPATTESE_001", "STR_RISDIFF_001", "CIV_CONCL_001", "CIV_REPL_001"}
_INVERSIONI = {"creditore": "debitore", "creditrice": "debitore", "debitore": "creditore", "debitrice": "creditore",
               "attore": "convenuto", "attrice": "convenuto", "convenuto": "attore", "convenuta": "attore",
               "ricorrente": "resistente", "resistente": "ricorrente", "opposto": "creditore", "opposta": "creditore",
               "ingiunto": "creditore", "ingiunta": "creditore"}


@dataclass
class DatiDomanda:
    assistito: str = ""
    controparte: str = ""
    importo: str = ""
    causale: str = ""
    numero_decreto: str = ""
    data_decreto: str = ""
    data_notifica: str = ""
    letti: list[Dato] = field(default_factory=list)


def _pulisci_nome(nome: str) -> str:
    nome = re.sub(r"\s+", " ", nome).strip(" .,;:")
    # «Mario Rossi Che» non capita; «Beta Srl» sì: si conserva il suffisso così come scritto.
    return nome


def dati_dalla_domanda(domanda: str, model_code: str = "") -> DatiDomanda:
    """Parti, importo e causale scritti dall'avvocato nella richiesta («creditore Alfa srl, debitore Beta srl»)."""
    testo = " ".join(str(domanda or "").split())
    dati = DatiDomanda()
    difesa = model_code in MODELLI_DIFESA
    for trovato in _PARTE.finditer(testo):
        ruolo = trovato["ruolo"].lower()
        nome = _pulisci_nome(trovato["nome"])
        if not nome or len(nome) < 3:
            continue
        if ruolo in _SEMPRE_ASSISTITO:
            lato = "assistito"
        elif ruolo in _SEMPRE_CONTROPARTE:
            lato = "controparte"
        elif ruolo in _ATTIVI:
            lato = "controparte" if difesa and ruolo not in {"opponente"} else "assistito"
        elif ruolo in _PASSIVI:
            if ruolo in {"opposto", "opposta"}:
                lato = "controparte"
            else:
                lato = "assistito" if difesa else "controparte"
        else:
            continue
        if lato == "assistito" and not dati.assistito:
            dati.assistito = nome
            dati.letti.append(Dato(f"Parte assistita ({ruolo})", nome, "domanda"))
        elif lato == "controparte" and not dati.controparte:
            dati.controparte = nome
            dati.letti.append(Dato(f"Controparte ({ruolo})", nome, "domanda"))
    importo = _IMPORTO.search(testo)
    if importo:
        cifra = importo["a"] or importo["b"]
        try:
            valore = Decimal(cifra.replace(".", "").replace(",", "."))
            dati.importo = format(valore.quantize(Decimal("0.01")), "f")
            dati.letti.append(Dato("Importo", _euro(valore), "domanda"))
        except InvalidOperation:
            pass
    causale = _CAUSALE.search(testo)
    if causale:
        dati.causale = causale["causale"].strip()
        dati.letti.append(Dato("Titolo del credito", dati.causale, "domanda"))
    decreto = _DECRETO.search(testo)
    if decreto:
        dati.numero_decreto = decreto["numero"].replace(" ", "")
        dati.letti.append(Dato("Numero del decreto ingiuntivo", dati.numero_decreto, "domanda"))
        emesso = _EMESSO.search(testo[decreto.end():decreto.end() + 60])
        if emesso:
            dati.data_decreto = _iso(emesso.group(1))
    notifica = _NOTIFICATO.search(testo)
    if notifica:
        dati.data_notifica = _iso(notifica.group(1))
        dati.letti.append(Dato("Data di notificazione", notifica.group(1), "domanda"))
    return dati


def _iso(data_it: str) -> str:
    g, m, a = (int(x) for x in data_it.split("/"))
    try:
        return date(a, m, g).isoformat()
    except ValueError:
        return ""


def _euro(valore: Decimal | float | str) -> str:
    numero = Decimal(str(valore)).quantize(Decimal("0.01"))
    intero, decimali = f"{numero:.2f}".split(".")
    gruppi = []
    while len(intero) > 3:
        gruppi.insert(0, intero[-3:])
        intero = intero[:-3]
    gruppi.insert(0, intero)
    return f"€ {'.'.join(gruppi)},{decimali}"


# ---------------------------------------------------------------- composizione

_ENTE = re.compile(r"\b(?:s\.?\s?r\.?\s?l|s\.?\s?p\.?\s?a|s\.?\s?n\.?\s?c|s\.?\s?a\.?\s?s|societ[àa]|cooperativa|consorzio|"
                   r"fondazione|associazione|comune|ministero|agenzia|ente|banca|condominio|istituto|regione|provincia)\b",
                   re.I)


def _testo(valore: Any) -> str:
    if valore is None:
        return ""
    if isinstance(valore, (list, tuple)):
        return "; ".join(_testo(v) for v in valore if _testo(v))
    if hasattr(valore, "value") and not isinstance(valore, (str, int, float)):
        return _testo(valore.value)
    return " ".join(str(valore).split()).strip()


def _attr(obj: Any, *nomi: str) -> str:
    for nome in nomi:
        valore = obj.get(nome) if isinstance(obj, dict) else getattr(obj, nome, "")
        if _testo(valore):
            return _testo(valore)
    return ""


def _e_ente(cliente: Any, nome: str) -> bool:
    tipo = _attr(cliente, "tipo").upper()
    if "GIURIDICA" in tipo:
        return True
    if "FISICA" in tipo:
        return False
    return bool(_ENTE.search(nome or ""))


def _cliente_dalla_domanda(nome: str) -> SimpleNamespace:
    """Cliente indicato solo per nome nella domanda: nessun altro dato, nessuna invenzione."""
    from pct.clienti import Indirizzo

    ente = bool(_ENTE.search(nome))
    return SimpleNamespace(id="", tipo="PERSONA_GIURIDICA" if ente else "PERSONA_FISICA", nome="", cognome="",
                           ragione_sociale=nome, nome_completo=nome, codice_fiscale="", partita_iva="",
                           indirizzo_residenza=Indirizzo(), indirizzo_domicilio=Indirizzo(),
                           indirizzo_sede_legale=Indirizzo(), rappresentante_legale="", cf_rappresentante="",
                           recapiti=SimpleNamespace(pec="", email=""), dalla_domanda=True)


def _fascicolo_dalla_domanda(dati: DatiDomanda, cliente: Any) -> SimpleNamespace:
    return SimpleNamespace(id="", numero="", titolo="", tipo=None, id_cliente="", nome_cliente=_attr(cliente, "nome_completo"),
                           controparte=dati.controparte, cf_controparte="", tribunale="", sezione="", giudice="",
                           numero_rg="", anno_rg=0, rg_completo="", oggetto="", note="",
                           valore_causa=float(dati.importo) if dati.importo else 0.0, documenti=[],
                           data_prossima_udienza="", codice_oggetto_pst="", dalla_domanda=True)


def _data_it(valore: str) -> str:
    try:
        return date.fromisoformat(str(valore)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(valore or "")


def _riempi(payload: dict[str, Any], valore: Any, *campi: str) -> list[str]:
    """Scrive ``valore`` nei soli campi vuoti fra quelli indicati; restituisce i campi scritti."""
    scritti = []
    if not _testo(valore):
        return scritti
    for campo in campi:
        if campo in payload and not _testo(payload.get(campo)):
            payload[campo] = valore
            scritti.append(campo)
    return scritti


# Campi «di parte» del compilatore: assistito e controparte per ogni modello.
_CAMPI_ASSISTITO = ("claimant", "creditor", "sender", "plaintiff", "employee", "landlord", "opponent", "applicant",
                    "granting_party", "client", "filing_party", "party", "applicant_party", "assisted_person",
                    "proceeding_creditor", "requesting_party", "spouse_1", "appellant", "company", "complainant_person",
                    "civil_party", "foreigner_applicant", "respondent_party", "appealing_party")
_CAMPI_CONTROPARTE = ("debtor", "recipient", "defendant", "employer", "tenant", "opposed_party", "respondent",
                      "enforced_debtor", "appellee", "respondent_administration", "tax_authority_or_resistant_party",
                      "reported_person", "defendant_person")
# Campi in cui si scrive l'importo e il titolo del credito indicati nella domanda.
_CAMPI_IMPORTO = ("requested_amount", "principal_amount", "requested_amount_or_performance",
                  "remaining_amount_or_obligation", "attached_credits_or_amounts", "rent_or_charges_due")
_CAMPI_CAUSALE = ("credit_source", "credit_reason", "legal_relationship_title", "claim_subject")
# Parti narrative: le scrive il modello di linguaggio (stesura controllata) o restano da completare.
CAMPI_NARRATIVI = ("facts", "legal_arguments", "position_on_facts", "merit_exceptions", "procedural_exceptions",
                   "grounds_of_opposition", "breach_description", "communication_body", "request_content",
                   "request_reason", "credit_or_amount_or_procedure_objections", "relevant_facts",
                   "defence_on_facts", "exceptions", "requests_or_conclusions", "final_conclusions",
                   "clarifications_or_arguments", "contested_facts")


def _studio(config: dict[str, Any]) -> dict[str, str]:
    studio = config.get("studio") if isinstance(config.get("studio"), dict) else {}
    return {
        "foro": _testo(studio.get("ordine_avvocati") or config.get("STUDIO_ORDINE_AVVOCATI") or config.get("STUDIO_ORDINE")),
        "regime": _testo(studio.get("regime_fiscale") or config.get("STUDIO_REGIME_FISCALE")).upper(),
    }


def _foro(valore: str) -> str:
    valore = _testo(valore)
    if not valore:
        return ""
    if re.match(r"(?i)foro\b|ordine\b", valore):
        return valore[0].upper() + valore[1:]
    return f"Foro di {valore}"


_MINUSCOLE = {"di", "del", "della", "dei", "degli", "delle", "e", "per", "il", "la", "lo", "in", "a", "da"}


def _nome_proprio(testo: str) -> str:
    """«TRIBUNALE DI TORINO» → «Tribunale di Torino»; un testo già scritto in minuscole resta com'è."""
    if not testo.isupper():
        return testo
    parole = testo.lower().split()
    return " ".join(p if i and p in _MINUSCOLE else p[:1].upper() + p[1:] for i, p in enumerate(parole))


def _stato_causa(fascicolo: Any, parti: Any) -> str:
    """Il testo della lettera al cliente: soli dati del fascicolo, nell'ordine in cui l'avvocato li riferisce."""
    ufficio = _attr(fascicolo, "tribunale")
    sezione = _attr(fascicolo, "sezione")
    rg = _attr(fascicolo, "rg_completo")
    if not rg and _attr(fascicolo, "numero_rg"):
        rg = f"{_attr(fascicolo, 'numero_rg')}/{_attr(fascicolo, 'anno_rg')}".rstrip("/0")
    rg = re.sub(r"^R\.?\s*G\.?\s*", "", rg)
    giudice = _attr(fascicolo, "giudice")
    controparte = _attr(fascicolo, "controparte")
    oggetto = _attr(fascicolo, "oggetto")
    udienza = _attr(fascicolo, "data_prossima_udienza")
    frasi = []
    if ufficio:
        frase = "il giudizio " + (f"R.G. n. {rg} " if rg else "") + f"è pendente davanti al {_nome_proprio(ufficio)}"
        if sezione:
            frase += f", {sezione.lower() if sezione.isupper() else sezione}"
        if giudice:
            frase += f", giudice {_nome_proprio(giudice)}"
        frasi.append(frase)
    if controparte:
        frasi.append(f"la controparte è {controparte}")
    if oggetto:
        frasi.append(f"l'oggetto della causa è: {oggetto}")
    if udienza:
        frasi.append(f"la prossima udienza è fissata per il giorno {_data_it(udienza)}")
    if not frasi:
        return ""
    testo = "Le scrivo per aggiornarLa sullo stato della causa: " + "; ".join(frasi) + "."
    return testo


def _precetto_competenze(totale: Decimal, regime: str) -> tuple[str, Decimal] | None:
    """Competenze del precetto dal tariffario del software (D.M. 55/2014, tabella 6), con gli accessori certi."""
    try:
        from pct.bozze_passi.catalogo import competenze_precetto
    except ImportError:
        return None
    esito = competenze_precetto(totale, iva="forfetario" if regime in {"RF19", "RF02"} else "")
    if not esito:
        return None
    base = esito["compenso"]
    rimborso = (base * Decimal("0.15")).quantize(Decimal("0.01"))
    cpa = ((base + rimborso) * Decimal("0.04")).quantize(Decimal("0.01"))
    voci = [f"compenso {_euro(base)}", f"rimborso forfettario 15% {_euro(rimborso)}", f"C.P.A. 4% {_euro(cpa)}"]
    imponibile = base + rimborso + cpa
    if regime in {"RF19", "RF02"}:
        voci.append("I.V.A. non dovuta (regime forfetario dello studio)")
        return ", ".join(voci), imponibile
    if regime == "RF01":
        # Aliquota ordinaria (art. 16 d.P.R. 633/1972) sul compenso, sul rimborso e sulla C.P.A.
        iva = (imponibile * Decimal("0.22")).quantize(Decimal("0.01"))
        voci.append(f"I.V.A. 22% {_euro(iva)}")
        return ", ".join(voci), imponibile + iva
    voci.append(Mancante("I.V.A. sulle competenze", "regime fiscale " + STUDIO).marcatore)
    return ", ".join(voci), imponibile


def componi_bozza(
    domanda: str,
    model_code: str,
    *,
    fascicolo: Any = None,
    cliente: Any = None,
    utente: Any = None,
    config: dict[str, Any] | None = None,
    parti: Any = None,
    studio_timbro: Any = None,
    dati_fascicolo: dict[str, tuple[Any, str]] | None = None,
    clienti_noti: Iterable[Any] = (),
    narrativa: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    verifica_norme: Callable[[str], dict[str, str]] | None = None,
    oggi: date | None = None,
) -> BozzaAtto:
    """Compila il modello ``model_code`` e restituisce l'atto con dati compilati, mancanti e controlli.

    ``dati_fascicolo``: valori già risolti dal fascicolo per i campi del modello (``campo -> (valore, fonte)``),
    per esempio i fatti letti dall'archivio delle letture e i documenti presenti. ``narrativa(model_code, payload)``
    restituisce ``{"campi": {campo: testo}, "avvertenze": [...], "modello": "..."}`` per le sole parti narrative.
    """
    from pct.compilatore_atti import get_modello, prefill_payload, render_compiled_act

    modello = get_modello(model_code)
    if not modello:
        raise ValueError(f"Modello {model_code} non presente nel catalogo atti.")
    config = dict(config or {})
    oggi = oggi or date.today()
    dati = dati_dalla_domanda(domanda, model_code)
    compilati: list[Dato] = list(dati.letti)
    avvertenze: list[str] = []
    lettera_cliente = model_code == "STR_COM_001" and re.search(r"(?i)\bclient", domanda or "")
    # Parcella o compenso non pagati dal cliente: scrive l'avvocato, destinatario è il cliente.
    verso_cliente = bool(model_code.startswith("STR_") and not lettera_cliente
                         and re.search(r"(?i)\bparcell|\bcompens[oi] (?:professional|dell'avvocato|dello studio)", domanda or ""))

    # 1. Il cliente nominato nella domanda si cerca in anagrafica: se c'è (uno solo), valgono i suoi dati.
    if cliente is None and dati.assistito:
        from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text

        trovati = clienti_per_riferimento(list(clienti_noti), normalize_text(dati.assistito))
        # Un codice fiscale o una partita IVA scritti nella domanda devono coincidere con l'anagrafica trovata.
        indicati = {c.upper() for c in re.findall(r"\b(?:[A-Za-z]{6}\d{2}[A-Za-z]\d{2}[A-Za-z]\d{3}[A-Za-z]|\d{11})\b", domanda or "")}
        if indicati and len(trovati) == 1 and not indicati & {
                _attr(trovati[0], "codice_fiscale").upper(), _attr(trovati[0], "partita_iva").upper()}:
            avvertenze.append("Il codice fiscale o la partita IVA indicati non coincidono con l'anagrafica di "
                              f"«{_attr(trovati[0], 'nome_completo')}»: l'anagrafica non è stata usata.")
            trovati = []
        if len(trovati) == 1:
            cliente = trovati[0]
            compilati.append(Dato("Cliente", _attr(cliente, "nome_completo"), "anagrafica dei clienti"))
        else:
            cliente = _cliente_dalla_domanda(dati.assistito)
            avvertenze.append(f"«{dati.assistito}» non risulta in anagrafica"
                              + (" in modo univoco" if trovati else "")
                              + ": i suoi dati identificativi vanno completati.")
    elif cliente is not None and dati.assistito:
        nome_anagrafica = _attr(cliente, "nome_completo")
        from pct.template_atti_lex_service import normalize_text

        if normalize_text(dati.assistito) not in {normalize_text(nome_anagrafica), normalize_text(_attr(cliente, "ragione_sociale"))}:
            avvertenze.append(f"La domanda indica «{dati.assistito}», ma il cliente del fascicolo è «{nome_anagrafica}»: "
                              "l'atto usa l'anagrafica del fascicolo.")
    if fascicolo is None:
        fascicolo = _fascicolo_dalla_domanda(dati, cliente)
    elif dati.controparte and not _attr(fascicolo, "controparte"):
        fascicolo = SimpleNamespace(**{**getattr(fascicolo, "__dict__", {}), "controparte": dati.controparte})

    payload = prefill_payload(model_code, fascicolo=fascicolo, cliente=cliente, utente=utente, config=config,
                              studio_timbro=studio_timbro, parti=parti or [])
    payload.pop("_prefill_resolution", None)
    studio = _studio(config)
    # Gli allegati li sceglie l'avvocato: tutti i documenti del fascicolo (ricevute PEC comprese) non sono allegati.
    presenti = len(payload.get("attachments_list") or [])
    payload["attachments_list"] = []
    if presenti:
        avvertenze.append(f"Allegati: il fascicolo contiene {presenti} documenti; quelli da allegare all'atto li "
                          "sceglie l'avvocato (nella bozza sono elencati solo i documenti richiamati dal modello).")

    # 2. Dati scritti nella domanda: entrano nei campi rimasti vuoti.
    if dati.controparte:
        _riempi(payload, dati.controparte, "counterparty_or_recipient", *_CAMPI_CONTROPARTE)
    if dati.assistito and getattr(cliente, "dalla_domanda", False):
        _riempi(payload, dati.assistito, "client_or_sender", *_CAMPI_ASSISTITO)
    if dati.importo:
        _riempi(payload, dati.importo, *_CAMPI_IMPORTO)
        if model_code in {"STR_DIFF_001"}:
            richiesta = f"pagamento della somma di {_euro(dati.importo)}" + (f" a titolo di {dati.causale}" if dati.causale else "")
            _riempi(payload, richiesta, "specific_request")
        if not _testo(payload.get("_case_value")):
            payload["_case_value"] = dati.importo
    if dati.causale:
        _riempi(payload, dati.causale, *_CAMPI_CAUSALE)
        _riempi(payload, dati.causale.capitalize(), "subject")
    if dati.numero_decreto:
        _riempi(payload, dati.numero_decreto, "injunction_number", "enforcement_title")
    if dati.data_decreto:
        _riempi(payload, dati.data_decreto, "injunction_date")
    if dati.data_notifica:
        _riempi(payload, dati.data_notifica, "injunction_service_date", "title_service_date", "service_date")

    # Documenti offerti o prodotti: solo quelli di merito, mai ricevute PEC, buste o file tecnici del deposito.
    for campo in ("documents_offered", "written_evidence", "supporting_documents", "documents_list_detailed"):
        if isinstance(payload.get(campo), list):
            payload[campo] = [d for d in payload[campo] if documento_di_merito(d)]

    # 3. Dati già risolti dal fascicolo (fatti letti, documenti): campi ancora vuoti.
    for campo, (valore, fonte) in (dati_fascicolo or {}).items():
        if campo.startswith("_") and campo not in payload:
            payload[campo] = ""  # dato accessorio del compilatore (es. procedibilità) senza campo nel modello
        if _riempi(payload, valore, campo):
            compilati.append(Dato(_etichetta(model_code, campo), _mostra(valore), fonte))

    # 4. Lettera al cliente: scrive l'avvocato al cliente, con lo stato della causa dal fascicolo.
    if lettera_cliente:
        nome_cliente = _attr(cliente, "nome_completo") or dati.assistito
        payload["sender"] = payload.get("lawyer") or ""
        payload["recipient"] = nome_cliente
        payload["client_or_sender"] = nome_cliente
        payload["counterparty_or_recipient"] = nome_cliente
        payload["subject"] = "Aggiornamento sullo stato della causa" + (
            f" — {_attr(fascicolo, 'oggetto')}" if _attr(fascicolo, "oggetto") else "")
        payload["_lettera_cliente"] = True
        payload["_client_pec"] = _attr(getattr(cliente, "recapiti", None), "pec")
        stato = _stato_causa(fascicolo, parti)
        if stato:
            payload["communication_body"] = stato
            compilati.append(Dato("Stato della causa", "ufficio, R.G., giudice, controparte, oggetto e prossima udienza",
                                  "fascicolo"))
        payload["final_request"] = payload.get("final_request") or (
            "Resto a disposizione per ogni chiarimento e per fissare un incontro in vista della prossima udienza.")

    if verso_cliente:
        _scrive_lo_studio(payload, cliente, dati, compilati)

    # Oggetto: senza fascicolo, il titolo del credito indicato nella domanda (non il nome del modello).
    if getattr(fascicolo, "dalla_domanda", False) and _testo(payload.get("subject")) == str(modello["name"]) and dati.causale:
        payload["subject"] = (f"Pagamento di {_euro(dati.importo)} — " if dati.importo else "") + dati.causale

    if lettera_cliente:
        from pct.compilatore_atti import _resolve_cliente_address

        indirizzo = _resolve_cliente_address(cliente) if not getattr(cliente, "dalla_domanda", False) else ""
        payload["_client_address"] = indirizzo
        if _attr(cliente, "nome") and _attr(cliente, "cognome"):
            payload["_client_salutation"] = f"{_attr(cliente, 'nome')} {_attr(cliente, 'cognome')}"
    if model_code == "CIV_CIT_001" and _testo(payload.get("hearing_date")) and \
            _testo(payload.get("hearing_date"))[:10] == _attr(fascicolo, "data_prossima_udienza")[:10]:
        # La citazione introduce un giudizio nuovo: l'udienza è quella che sceglie l'attore (art. 163-bis c.p.c.),
        # non la prossima udienza di una causa già pendente.
        payload["hearing_date"] = ""
    if _attr(fascicolo, "giudice") and not getattr(fascicolo, "dalla_domanda", False):
        payload["_giudice"] = _attr(fascicolo, "giudice")

    # Controparte pubblica: sede, codice fiscale e PEC dall'Indice delle Pubbliche Amministrazioni (archivio locale).
    if not lettera_cliente:
        _controparte_pubblica(payload, fascicolo, compilati)

    # 5. Rappresentante legale e foro: dati dell'anagrafica e dello studio che il compilatore non scrive da sé.
    nome_assistito = _testo(payload.get("client_or_sender"))
    if _e_ente(cliente, nome_assistito) and not verso_cliente:
        _riempi(payload, _attr(cliente, "rappresentante_legale"), "_client_representative")
        if "_client_representative" not in payload:
            payload["_client_representative"] = _attr(cliente, "rappresentante_legale")
        if not _testo(payload.get("_client_representative_cf")):
            payload["_client_representative_cf"] = _attr(cliente, "cf_rappresentante")
    if studio["foro"]:
        payload["_lawyer_bar"] = _foro(studio["foro"])

    # 6. Parti narrative: il modello di linguaggio scrive solo queste, con la stesura controllata.
    richiesti = set(modello.get("required_extra_fields") or [])
    vuoti_narrativi = [c for c in CAMPI_NARRATIVI if c in richiesti and not _testo(payload.get(c))]
    if narrativa is not None and vuoti_narrativi:
        try:
            esito = narrativa(model_code, payload) or {}
        except Exception as exc:  # noqa: BLE001 - la stesura non blocca la bozza: i campi restano da completare
            esito = {"avvertenze": [f"Parti narrative non inserite: la stesura del modello locale non è disponibile o non "
                                    f"ha superato i controlli ({exc}). Restano da completare."]}
        for campo, testo in (esito.get("campi") or {}).items():
            if campo in CAMPI_NARRATIVI and campo in payload and not _testo(payload.get(campo)) and _testo(testo):
                payload[campo] = testo
                compilati.append(Dato(_etichetta(model_code, campo), "scritto da Lex, da rivedere",
                                      esito.get("modello") or "modello di linguaggio locale"))
        avvertenze += list(esito.get("avvertenze") or [])
        if esito.get("documenti"):
            # La numerazione «doc. n» del fatto è quella dell'elenco dei documenti prodotti.
            for campo in ("documents_offered", "written_evidence"):
                if campo in payload:
                    payload[campo] = list(esito["documenti"])
        narrativa_esito = {k: v for k, v in esito.items() if k != "campi"}
    else:
        narrativa_esito = {}

    # 7. Precetto: competenze dell'atto dal tariffario del software.
    if model_code == "CIV_PREC_001":
        somme = [payload.get(k) for k in ("principal_amount", "interest_amount", "costs_amount")]
        try:
            totale = sum((Decimal(str(v).replace(",", ".")) for v in somme if _testo(v)), Decimal("0"))
        except InvalidOperation:
            totale = Decimal("0")
        if totale > 0:
            # Somma delle voci intimate: la calcola il compilatore nell'atto, è un dato del software.
            payload["_precetto_totale_voci"] = format(totale, "f")
            competenze = _precetto_competenze(totale, studio["regime"])
            if competenze:
                payload["_precetto_competenze"] = competenze[0]
                compilati.append(Dato("Competenze del precetto", competenze[0], "tariffario del software, D.M. 55/2014"))

    # 8. Dati identificativi essenziali: se mancano davvero, restano nell'atto con il loro nome.
    mancanti: list[Mancante] = []
    for campo, etichetta, motivo, serve in _essenziali(model_code, payload, cliente, bool(lettera_cliente), verso_cliente):
        if not serve:
            continue
        if _testo(payload.get(campo)):
            continue
        mancante = Mancante(etichetta, motivo)
        payload[campo] = mancante.marcatore
        mancanti.append(mancante)

    testo = render_compiled_act(model_code, payload)
    testo = completa_parti(testo, model_code, payload)
    testo = _accorda_genere(testo, _genere(cliente), _testo(payload.get("client_or_sender")))
    testo, dal_modello = _marcatori(testo)
    for m in dal_modello:
        if m.etichetta not in {x.etichetta for x in mancanti}:
            mancanti.append(m)

    compilati = _compilati(payload, cliente, fascicolo, compilati, lettera_cliente=bool(lettera_cliente),
                           verso_cliente=verso_cliente)
    nome_modello = "Lettera al cliente sullo stato della causa" if lettera_cliente else str(modello["name"])
    bozza = BozzaAtto(model_code=model_code, nome_modello=nome_modello, testo=testo, compilati=compilati,
                      mancanti=mancanti, avvertenze=avvertenze, narrativa=narrativa_esito,
                      fascicolo_id=_attr(fascicolo, "id") if not getattr(fascicolo, "dalla_domanda", False) else "")
    noti = valori_noti(domanda, payload, cliente, fascicolo, parti, config, oggi=oggi,
                       escludi=set(CAMPI_NARRATIVI) if narrativa_esito or narrativa is not None else set())
    noti += [str(f) for f in narrativa_esito.get("fonti", []) or []]  # fatti e norme dati alla stesura
    bozza.senza_provenienza = dati_senza_provenienza(testo, noti)
    mancano_parti = parti_mancanti(testo, model_code)
    if mancano_parti:
        bozza.avvertenze.append("Parti dell'atto ancora da scrivere: " + ", ".join(mancano_parti) + ".")
    bozza.narrativi_vuoti = [c for c in vuoti_narrativi if not _testo(payload.get(c)) or payload[c].startswith("[")]
    if verifica_norme is not None:
        bozza.norme = norme_citate(testo, verifica_norme)
        abrogate = [n["citazione"] for n in bozza.norme if n.get("stato") == "abrogata"]
        if abrogate:
            bozza.avvertenze.append("Norme citate non più vigenti: " + ", ".join(abrogate) + ". Vanno sostituite.")
    return bozza


def _controparte_pubblica(payload: dict[str, Any], fascicolo: Any, compilati: list[Dato]) -> None:
    """Completa i dati di una controparte pubblica dall'IndicePA e, se è difesa dall'Avvocatura dello Stato, ne
    indica il domicilio ex lege presso l'Avvocatura distrettuale (art. 11 R.D. 1611/1933)."""
    nome = _testo(payload.get("counterparty_or_recipient"))
    if not nome or nome.startswith("["):
        return
    from pct.indice_pa import fonte, sede, trova_ente

    ente = trova_ente(nome, _testo(payload.get("_counterparty_tax_id")))
    if not ente:
        return
    origine = f"IndicePA, {fonte().get('url', 'indicepa.gov.it')}, archivio del {_data_it(fonte().get('scaricato_il', ''))}"
    if re.fullmatch(r"[A-Z]{2,10}", nome) and ente.get("nome"):
        # «MIM» nel fascicolo: nell'atto la denominazione completa dell'ente, con la sigla.
        completo = f"{ente['nome'][0].upper()}{ente['nome'][1:]} ({nome})"
        for campo in ("counterparty_or_recipient", "recipient", "debtor", "defendant", "respondent", "opposed_party",
                      "employer", "respondent_administration", "appellee", "enforced_debtor"):
            if _testo(payload.get(campo)) == nome:
                payload[campo] = completo
        compilati.append(Dato("Denominazione della controparte", completo, origine))
    for campo, valore, etichetta in (("_counterparty_tax_id", ente.get("cf", ""), "Codice fiscale della controparte"),
                                     ("_counterparty_address", sede(ente), "Sede della controparte"),
                                     ("_counterparty_pec", ente.get("pec", ""), "PEC della controparte")):
        if valore and not _testo(payload.get(campo)):
            payload[campo] = valore
            compilati.append(Dato(etichetta, valore, origine))
    avvocato = _attr(fascicolo, "avvocato_controparte")
    if re.search(r"(?i)avvocatura", avvocato) and _testo(payload.get("_counterparty_address")):
        payload["_counterparty_address"] = (f"{payload['_counterparty_address']}, con domicilio ex lege presso "
                                            f"l'{avvocato} (art. 11 R.D. 1611/1933)")
        compilati.append(Dato("Difesa della controparte", avvocato, "fascicolo"))


def _scrive_lo_studio(payload: dict[str, Any], cliente: Any, dati: DatiDomanda, compilati: list[Dato]) -> None:
    """La diffida per il compenso non pagato: l'avvocato scrive in nome proprio, il cliente è il destinatario."""
    from pct.compilatore_atti import _resolve_cliente_address, _resolve_cliente_tax_id

    nome_cliente = _attr(cliente, "nome_completo") or dati.assistito
    avvocato = _testo(payload.get("lawyer"))
    for campo in ("sender", "creditor", "client_or_sender"):
        if campo in payload:
            payload[campo] = avvocato
    for campo in ("recipient", "debtor", "counterparty_or_recipient"):
        if campo in payload:
            payload[campo] = nome_cliente
    payload["_counterparty_tax_id"] = _resolve_cliente_tax_id(cliente) if not getattr(cliente, "dalla_domanda", False) else ""
    payload["_counterparty_address"] = _resolve_cliente_address(cliente) if not getattr(cliente, "dalla_domanda", False) else ""
    payload["_counterparty_pec"] = _attr(getattr(cliente, "recapiti", None), "pec")
    payload["_client_tax_id"] = ""
    payload["_client_address"] = ""
    payload["_client_representative"] = ""
    payload["_in_proprio"] = True
    compilati[:] = [d for d in compilati if not d.etichetta.startswith("Parte assistita")]


# ---------------------------------------------------------------- parti che l'avvocato si aspetta

# «In diritto» di base per modello: solo affermazioni che discendono dalla norma citata, valide per ogni caso del
# modello. Le ragioni di merito del singolo caso restano alla stesura (o all'avvocato) e, se mancano, sono segnalate.
DIRITTO_DI_BASE: dict[str, str] = {
    "CIV_RDI_001": ("Il credito ha ad oggetto una somma liquida di danaro ed è fondato su prova scritta: ricorrono le "
                    "condizioni per l'emissione del decreto ingiuntivo (artt. 633 e 634 c.p.c.). La domanda è proposta "
                    "al giudice che sarebbe competente per la domanda proposta in via ordinaria (art. 637 c.p.c.)."),
    "CIV_COM_001": ("Il convenuto si costituisce depositando la comparsa nel termine dell'art. 166 c.p.c.; prende "
                    "posizione sui fatti posti dall'attore a fondamento della domanda e propone le eccezioni processuali "
                    "e di merito non rilevabili d'ufficio, a pena di decadenza (art. 167 c.p.c.)."),
    "CIV_OPPDI_001": ("L'opposizione si propone davanti all'ufficio giudiziario cui appartiene il giudice che ha emesso "
                      "il decreto, con atto di citazione notificato entro il termine indicato nel decreto (art. 645 c.p.c.); "
                      "nel giudizio di opposizione il creditore opposto ha la posizione sostanziale di attore."),
    "CIV_IST_001": ("L'istanza è rivolta al giudice del procedimento in corso, che provvede con ordinanza (art. 176 c.p.c.)."),
}
# Diffida: l'intimazione scritta del creditore costituisce in mora (art. 1219, comma 1, c.c.) e interrompe la
# prescrizione (art. 2943, comma 4, c.c.).
_MORA = ("La presente vale quale intimazione ad adempiere e costituzione in mora ai sensi dell'art. 1219 c.c. e quale "
         "atto interruttivo della prescrizione ai sensi dell'art. 2943, comma 4, c.c.")
_DIRITTO = re.compile(r"(?mi)^\s*(?:IN DIRITTO|DIRITTO|MOTIVI\b.*|MOTIVO DELLA RICHIESTA:?|MOTIVI DI OPPOSIZIONE:?)\s*$")
_CONCLUSIONI = re.compile(r"(?m)^\s*(?:CONCLUSIONI|CHIEDE|RICHIESTE E CONCLUSIONI|Tutto ciò premesso.*)\s*$")
_PRIMA_DEL_DIRITTO = re.compile(r"(?m)^\s*(?:MEZZI DI PROVA|MEZZI ISTRUTTORI.*|IN VIA ISTRUTTORIA|CONCLUSIONI|CHIEDE|"
                                r"RICHIESTE E CONCLUSIONI|Tutto ciò premesso.*)\s*$")
_DOPO_LE_PARTI = re.compile(r"(?m)^\s*(?:IN DIRITTO|DIRITTO|ULTERIORI ELEMENTI|RICHIESTE E CONCLUSIONI|CONCLUSIONI|"
                            r"MEZZI ISTRUTTORI.*|ALLEGATI)\s*$|^[^\n]{0,80}, \d{2}/\d{2}/\d{4}\s*$")
_ALLEGATI_O_CHIUSURA = re.compile(r"(?m)^\s*(?:ULTERIORI ELEMENTI|ALLEGATI)\s*$|^[^\n]{0,80}, \d{2}/\d{2}/\d{4}\s*$")
_CHIUSURA = re.compile(r"(?m)^[^\n]{0,80}, (?:\d{2}/\d{2}/\d{4}|\[[^\]]*data[^\]]*\])\s*$")


def _giudiziale(model_code: str) -> bool:
    return not model_code.startswith("STR_") and model_code not in {"CIV_PROC_001", "CIV_PROCBASE_001", "CIV_PREC_001"}


def completa_parti(testo: str, model_code: str, payload: dict[str, Any]) -> str:
    """Aggiunge all'atto le parti che l'avvocato si aspetta e che il modello non stampa: «In diritto» con le norme,
    gli allegati con la procura alle liti (art. 83, comma 3, c.p.c.), la costituzione in mora nella diffida."""
    righe = testo.splitlines()

    def inserisci_prima(schema: re.Pattern[str], nuove: list[str], *, in_fondo: bool = False) -> None:
        indici = [i for i, r in enumerate(righe) if schema.search(r)]
        posizione = (indici[-1] if in_fondo else indici[0]) if indici else len(righe)
        righe[posizione:posizione] = [*nuove, ""]

    if _giudiziale(model_code) and not re.search(r"(?mi)^\s*(?:IN FATTO|FATTO|PREMESSO CHE|PRESA DI POSIZIONE SUI FATTI)\s*$",
                                                 "\n".join(righe)):
        fatti = _testo(payload.get("request_reason")) or _testo(payload.get("facts"))
        inserisci_prima(_DOPO_LE_PARTI, ["IN FATTO", fatti or "[da indicare: esposizione dei fatti]"])
    if _giudiziale(model_code) and not any(_DIRITTO.match(r) for r in righe):
        base = DIRITTO_DI_BASE.get(model_code, "")
        merito = _testo(payload.get("legal_arguments"))
        corpo = [x for x in (base, merito) if x] or []
        # Le ragioni di merito possono già stare nelle eccezioni o nei motivi del modello (comparsa, opposizione).
        altrove = any(_testo(payload.get(c)) for c in ("merit_exceptions", "grounds_of_opposition", "request_reason"))
        if not merito and not altrove and model_code not in {"CIV_RDI_001"}:
            corpo.append("[da indicare: ragioni di diritto del caso con le norme applicabili]")
        inserisci_prima(_PRIMA_DEL_DIRITTO if any(_PRIMA_DEL_DIRITTO.search(r) for r in righe) else _ALLEGATI_O_CHIUSURA,
                        ["IN DIRITTO", *corpo])
    if _giudiziale(model_code) and not any(_CONCLUSIONI.search(r) for r in righe):
        richiesta = _testo(payload.get("request_content")) or _testo(payload.get("requests_or_conclusions"))
        inserisci_prima(_ALLEGATI_O_CHIUSURA, ["CONCLUSIONI", "Voglia l'Ill.mo Giudice adito:",
                                               richiesta or "[da indicare: provvedimento richiesto al giudice]"])
    if _giudiziale(model_code) and not re.search(r"(?mi)^\s*ALLEGATI\b", "\n".join(righe)):
        allegati = ["Procura alle liti (art. 83, comma 3, c.p.c.)"]
        if model_code == "CIV_COM_001" or model_code.startswith("LAV_"):
            pass
        inserisci_prima(_CHIUSURA, ["ALLEGATI", *[f"{n}. {a}" for n, a in enumerate(allegati, 1)]], in_fondo=True)
    if model_code == "STR_DIFF_001" and "1219" not in "\n".join(righe):
        inserisci_prima(re.compile(r"^AVVERTIMENTO FINALE$"), [_MORA])
    return "\n".join(righe)


def parti_mancanti(testo: str, model_code: str) -> list[str]:
    """Le parti che un avvocato si aspetta in questo tipo di atto e che il testo non contiene."""
    t = testo or ""
    righe = [r.strip() for r in t.splitlines() if r.strip()]
    finale = "\n".join(righe[-4:])
    controlli: list[tuple[str, bool]] = [
        ("data e luogo", bool(re.search(r"\b\d{2}/\d{2}/\d{4}\b", finale))),
        ("firma", "Avv." in finale or "Firma" in finale),
    ]
    if _giudiziale(model_code):
        controlli += [
            ("intestazione", bool(re.search(r"(?i)tribunale|corte|giudice|t\.?a\.?r|commissione|\[ufficio",
                                            " ".join(righe[:9])))),
            ("parti", bool(re.search(r"(?mi)^(?:contro|per:?|ricorre|per\s)", t))),
            ("fatto", bool(re.search(r"(?mi)^(?:IN FATTO|FATTO|PREMESSO CHE|PRESA DI POSIZIONE SUI FATTI)", t))),
            ("diritto con le norme", bool(any(_DIRITTO.match(r) for r in t.splitlines())) and "art." in t),
            ("conclusioni", bool(_CONCLUSIONI.search(t))),
            ("allegati", bool(re.search(r"(?mi)^ALLEGATI\b", t))),
            ("procura", "procura alle liti" in t.lower()),
        ]
        if model_code != "CIV_IST_001":
            controlli.append(("istanze istruttorie e documenti",
                              bool(re.search(r"(?i)istruttori|mezzi di prova|si producono|documenti prodotti|si offrono", t))))
    elif model_code.startswith("STR_"):
        controlli += [
            ("destinatario", bool(re.search(r"(?m)^(?:Spett\.le|Gentile|Destinatario|Alla cortese attenzione)", t))),
            ("oggetto", bool(re.search(r"(?mi)^(?:OGGETTO|Oggetto:)", t))),
        ]
        if model_code != "STR_COM_001":
            controlli.append(("norme", "art." in t))
    elif model_code == "CIV_PREC_001":
        controlli += [("titolo esecutivo", "titolo esecutivo" in t), ("intimazione", "INTIMA" in t),
                      ("avvertimenti dell'art. 480 c.p.c.", "art. 480" in t)]
    elif model_code in {"CIV_PROC_001", "CIV_PROCBASE_001"}:
        controlli += [("conferimento del mandato", "difensore" in t), ("elezione di domicilio", "domicilio" in t)]
    return [nome for nome, presente in controlli if not presente]


def _genere(cliente: Any) -> str:
    """«F» o «M» per la persona fisica: dall'anagrafica o dal codice fiscale (giorno di nascita aumentato di 40 per le
    donne, D.M. 23/12/1976); vuoto per gli enti o se il dato manca."""
    if cliente is None or "GIURIDICA" in _attr(cliente, "tipo").upper():
        return ""
    sesso = _attr(cliente, "sesso").upper()[:1]
    if sesso in {"M", "F"}:
        return sesso
    cf = _attr(cliente, "codice_fiscale").upper()
    if re.fullmatch(r"[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]", cf):
        return "F" if int(cf[9:11]) > 40 else "M"
    return ""


def _accorda_genere(testo: str, genere: str, nome: str) -> str:
    """Il testo del modello per una persona fisica concorda con il genere dell'assistito («Il/La sottoscritto/a»)."""
    if genere not in {"M", "F"}:
        return testo
    femminile = genere == "F"
    testo = testo.replace("Il/La ", "La " if femminile else "Il ")
    testo = re.sub(r"\b(\w+)o/a\b", lambda m: m.group(1) + ("a" if femminile else "o"), testo)
    if femminile and nome:
        for maschile, femm in (("rappresentato e difeso", "rappresentata e difesa"),
                               ("elettivamente domiciliato", "elettivamente domiciliata")):
            testo = re.sub(rf"({re.escape(nome)}[^\n]{{0,400}}?){maschile}", rf"\g<1>{femm}", testo, count=1)
    return testo


_TECNICI = re.compile(r"(?i)^\s*(?:\d{1,2}_\d{2}_\d{4}\s+ore_?\s*\d{1,2}_\d{2}\s+)?(?:accettazione|consegna|posta certificata|"
                      r"anomalia|copia non crittografata|deposito telematico|notificazione ai sensi|datiatto|"
                      r"indicedocumentidepositati|rt_|attestazione di conformit|relata di notifica|nota d.?iscrizione|"
                      r"decreto (?:di )?fissazione|procura\b|documenti? di identit|autocertificazione)|"
                      r"\(originale notificato\)|\.(?:xml|p7m|eml|p7s|tsd)\s*$|^\s*\d+s?\.pdf\s*$")


def documento_di_merito(nome: Any) -> bool:
    """Un documento da offrire o produrre: non le ricevute PEC, le buste telematiche o i file tecnici del deposito."""
    nome = _testo(nome)
    return bool(nome) and not _TECNICI.search(nome)


def _etichetta(model_code: str, campo: str) -> str:
    from pct.compilatore_atti import campi_modello

    for voce in campi_modello(model_code):
        if voce.get("name") == campo:
            return str(voce.get("label") or campo)
    return campo.replace("_", " ")


def _mostra(valore: Any) -> str:
    testo = _testo(valore)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", testo):
        return _data_it(testo)
    return testo


_GIUDIZIALI_IN_CORSO = {"CIV_COM_001", "CIV_IST_001", "CIV_MEM_001", "CIV_DEPDOC_001", "CIV_CONCL_001", "CIV_REPL_001",
                        "CIV_LAVMEM_001", "LAV_MEM_001", "CIV_ICAUT_001"}


def _essenziali(model_code: str, payload: dict[str, Any], cliente: Any, lettera_cliente: bool, verso_cliente: bool = False):
    """(campo, etichetta, motivo, serve): i dati identificativi che ogni atto deve riportare."""
    if verso_cliente:
        # Mittente lo studio, destinatario il cliente: si chiedono i dati del cliente destinatario.
        return [
            ("counterparty_or_recipient", "nome e cognome o ragione sociale del cliente", ANAGRAFICA, True),
            ("_counterparty_tax_id", "codice fiscale o partita IVA del cliente", ANAGRAFICA, True),
            ("_counterparty_address", "residenza o sede del cliente", ANAGRAFICA, True),
            ("lawyer", "nome dell'avvocato", STUDIO, True),
            ("_lawyer_tax_id", "codice fiscale dell'avvocato", STUDIO, True),
            ("_lawyer_pec", "PEC dell'avvocato", STUDIO, True),
            ("_studio_address", "domicilio dello studio", STUDIO, True),
        ]
    ente = _e_ente(cliente, _testo(payload.get("client_or_sender")))
    procura = model_code in {"CIV_PROC_001", "CIV_PROCBASE_001"}
    stragiudiziale = model_code.startswith("STR_")
    giudiziale = not stragiudiziale
    controparte_serve = not lettera_cliente and not procura
    return [
        ("client_or_sender", "nome e cognome o ragione sociale del cliente", ANAGRAFICA, True),
        ("_client_tax_id", "codice fiscale o partita IVA del cliente", ANAGRAFICA, not lettera_cliente),
        ("_client_address", "residenza o sede del cliente", ANAGRAFICA, True),
        ("_client_representative", "legale rappresentante del cliente", ANAGRAFICA, ente and not lettera_cliente),
        ("counterparty_or_recipient", "controparte", DOMANDA, controparte_serve),
        ("_counterparty_tax_id", "codice fiscale o partita IVA della controparte", ANAGRAFICA, controparte_serve),
        ("_counterparty_address", "residenza o sede della controparte", ANAGRAFICA, controparte_serve),
        ("lawyer", "nome dell'avvocato", STUDIO, True),
        ("_lawyer_tax_id", "codice fiscale dell'avvocato", STUDIO, giudiziale),
        ("_lawyer_pec", "PEC dell'avvocato", STUDIO, giudiziale or not lettera_cliente),
        ("_lawyer_bar", "foro di iscrizione dell'avvocato", STUDIO, giudiziale),
        ("_studio_address", "domicilio dello studio", STUDIO, True),
        ("proceeding_number", "numero di ruolo generale del procedimento", FASCICOLO,
         model_code in _GIUDIZIALI_IN_CORSO and "proceeding_number" in payload),
    ]


_DA_INDICARE = re.compile(r"\[(?:data )?da indicare:?\s*([^\[\]]+?)\]|\[([^\[\]]+?) da completare\]|\[verificare: ([^\[\]]+)\]",
                          re.I)


def _marcatori(testo: str) -> tuple[str, list[Mancante]]:
    """«[da indicare: importo del credito]» del compilatore diventa «[importo del credito: motivo]»."""
    mancanti: list[Mancante] = []
    # Una sezione rimasta vuota («FATTO» seguito da «-») diventa un dato da completare con il suo nome.
    righe = testo.splitlines()
    for i, riga in enumerate(righe):
        if riga.strip() != "-":
            continue
        # La sezione a cui appartiene la riga: il titolo in maiuscolo più vicino sopra di essa.
        titolo = next((r.strip() for r in reversed(righe[:i])
                       if r.strip() and r.strip().upper() == r.strip() and len(r.strip()) < 60
                       and re.search(r"[A-Z]", r)), "")
        if titolo:
            righe[i] = f"[da indicare: {titolo.lower().rstrip(':')}]"
    testo = "\n".join(righe)

    def sostituisci(m: re.Match) -> str:
        if m.group(3):
            return m.group(0)  # avvertimento di verifica del compilatore: resta com'è
        etichetta = (m.group(1) or m.group(2) or "").strip().rstrip(".")
        if etichetta.isupper():
            etichetta = etichetta.lower()
        mancante = Mancante(etichetta, DOMANDA)
        if etichetta not in {x.etichetta for x in mancanti}:
            mancanti.append(mancante)
        return mancante.marcatore

    return _DA_INDICARE.sub(sostituisci, testo), mancanti


def _compilati(payload: dict[str, Any], cliente: Any, fascicolo: Any, gia: list[Dato], *, lettera_cliente: bool,
               verso_cliente: bool = False) -> list[Dato]:
    dalla_domanda_cliente = getattr(cliente, "dalla_domanda", False)
    dalla_domanda_fascicolo = getattr(fascicolo, "dalla_domanda", False)
    fonte_cliente = "domanda" if dalla_domanda_cliente else "anagrafica del cliente"
    voci = [
        ("Cliente", "client_or_sender", fonte_cliente),
        ("Codice fiscale o partita IVA del cliente", "_client_tax_id", "anagrafica del cliente"),
        ("Residenza o sede del cliente", "_client_address", "anagrafica del cliente"),
        ("Legale rappresentante", "_client_representative", "anagrafica del cliente"),
        ("Controparte", "counterparty_or_recipient", "domanda" if dalla_domanda_fascicolo else "fascicolo"),
        ("Codice fiscale o partita IVA della controparte", "_counterparty_tax_id", "anagrafica della controparte"),
        ("Residenza o sede della controparte", "_counterparty_address", "anagrafica della controparte"),
        ("Avvocato", "lawyer", "dati dello studio"),
        ("Codice fiscale dell'avvocato", "_lawyer_tax_id", "dati dello studio"),
        ("PEC dell'avvocato", "_lawyer_pec", "dati dello studio"),
        ("Foro", "_lawyer_bar", "dati dello studio"),
        ("Domicilio", "_studio_address", "dati dello studio"),
        ("Ufficio giudiziario", "recipient_or_court", "fascicolo"),
        ("Riferimento del procedimento", "case_reference_display", "fascicolo"),
    ]
    out: list[Dato] = []
    visti = set()
    for etichetta, campo, fonte in voci:
        if lettera_cliente and campo in {"counterparty_or_recipient", "_counterparty_tax_id", "_counterparty_address"}:
            continue
        if verso_cliente:
            if campo in {"client_or_sender", "_client_tax_id", "_client_address", "_client_representative"}:
                continue
            if campo.startswith("_counterparty") or campo == "counterparty_or_recipient":
                etichetta = etichetta.replace("della controparte", "del cliente destinatario").replace(
                    "Controparte", "Cliente destinatario")
                fonte = fonte_cliente
        valore = _testo(payload.get(campo))
        if not valore or valore.startswith("["):
            continue
        # Un dato preso dall'IndicePA si elenca una volta sola, con la sua fonte (non come «anagrafica»).
        if campo.startswith("_counterparty") and any(d.fonte.startswith("IndicePA") and d.valore and valore.startswith(d.valore)
                                                     for d in gia):
            continue
        if campo in {"recipient_or_court", "case_reference_display"} and dalla_domanda_fascicolo:
            continue
        out.append(Dato(etichetta, valore, fonte))
        visti.add(etichetta)
    if _attr(fascicolo, "giudice") and not dalla_domanda_fascicolo:
        out.append(Dato("Giudice", _attr(fascicolo, "giudice"), "fascicolo"))
    for d in gia:
        if d.etichetta not in visti and not (d.etichetta == "Cliente" and "Cliente" in visti):
            out.append(d)
            visti.add(d.etichetta)
    return out


# ---------------------------------------------------------------- provenienza dei dati

_CF = re.compile(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b")
_PIVA = re.compile(r"(?<![\d/])\d{11}(?![\d/])")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_DATA_IT = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_IMPORTO_EURO = re.compile(r"€\s?(\d{1,3}(?:\.\d{3})*,\d{2})")
_RUOLO = re.compile(r"\b(\d{1,7})\s?/\s?(\d{4})\b")
_SOCIETA = re.compile(r"\b((?:[A-ZÀ-Ý][\w'’&-]*[ \t]+){1,5}(?i:" + _SUFFISSO_SOCIETA + r"))(?=[\s,.;:)]|$)")
# Le citazioni normative non sono dati del caso: «D.P.R. 115/2002», «D.Lgs. 231/2002», «Reg. UE 2016/679».
_NORMA = re.compile(r"(?:r\.\s?d\.|d\.?\s?p\.?\s?r\.?|d\.?\s?lgs\.?|d\.?\s?l\.?|d\.?\s?m\.?|l\.|legge|reg\.?(?:\s?\(?ue\)?)?|"
                    r"regolamento(?:\s?\(?ue\)?)?|direttiva(?:\s?\(?ue\)?)?|n\.)\s*(?:n\.\s*)?\d{1,5}\s?/\s?\d{4}", re.I)


def _compatto(testo: str) -> str:
    return re.sub(r"[\W_]+", "", str(testo or "").casefold())


def valori_noti(domanda: str, payload: dict[str, Any], cliente: Any, fascicolo: Any, parti: Any,
                config: dict[str, Any], *, oggi: date, escludi: set[str] = frozenset()) -> list[str]:
    """Tutti i valori che l'atto può contenere: domanda, campi compilati (non narrativi), anagrafica, fascicolo,
    parti, studio e data di oggi. Le parti narrative scritte dal modello non sono una fonte."""
    noti = [domanda, oggi.strftime("%d/%m/%Y"), oggi.isoformat()]
    for chiave, valore in payload.items():
        if chiave in escludi or chiave.startswith("_prefill"):
            continue
        noti.append(_testo(valore) if not isinstance(valore, dict) else " ".join(_testo(v) for v in valore.values()))
    for obj in (cliente, fascicolo):
        if obj is None:
            continue
        dati = obj if isinstance(obj, dict) else getattr(obj, "__dict__", {})
        for chiave, valore in dati.items():
            if chiave in {"documenti", "note_riservate"}:
                continue
            noti.append(_testo(valore))
        if not isinstance(obj, dict):
            noti.append(_testo(getattr(obj, "rg_completo", "")))
    noti.extend(_valori_annidati(parti))
    noti.extend(_testo(v) for v in config.values() if isinstance(v, (str, int, float)))
    studio = config.get("studio") if isinstance(config.get("studio"), dict) else {}
    noti.extend(_testo(v) for v in studio.values())
    for documento in getattr(fascicolo, "documenti", None) or []:
        noti.append(_testo(getattr(documento, "nome", "")))
    return [n for n in noti if n]


def _valori_annidati(obj: Any, profondita: int = 4) -> list[str]:
    """I valori testuali di parti e soggetti (dizionari, elenchi, oggetti), fino a pochi livelli."""
    if obj is None or profondita < 0:
        return []
    if isinstance(obj, (str, int, float)):
        return [_testo(obj)]
    if isinstance(obj, dict):
        figli = obj.values()
    elif isinstance(obj, (list, tuple, set)):
        figli = obj
    elif hasattr(obj, "__dict__"):
        figli = vars(obj).values()
    else:
        return [_testo(obj)]
    out: list[str] = []
    for figlio in figli:
        out.extend(_valori_annidati(figlio, profondita - 1))
    return out


def _numeri(testo: str) -> set[Decimal]:
    out = set()
    for cifra in re.findall(r"\d[\d.,]*", testo):
        pulita = cifra.rstrip(".,")
        for forma in (pulita.replace(".", "").replace(",", "."), pulita.replace(",", "")):
            try:
                out.add(Decimal(forma).quantize(Decimal("0.01")))
            except InvalidOperation:
                continue
    return out


def dati_senza_provenienza(testo: str, noti: list[str]) -> list[str]:
    """Dati dell'atto che non risultano da nessuna fonte del software né dalla domanda.

    Controlla codici fiscali, partite IVA, PEC/e-mail, date, importi, numeri di ruolo e denominazioni di società.
    I segnaposto «[…]» e le citazioni normative non sono dati del caso."""
    corpo = re.sub(r"\[[^\[\]]*\]", " ", testo or "")
    corpo = _NORMA.sub(" ", corpo)
    corpo = re.sub(r"(?i)\bart(?:t)?\.\s*[\d\w-]+(?:\s*(?:,|e)\s*(?:comma\s*)?[\d\w-]+)*", " ", corpo)
    fonte = " \n ".join(noti)
    fonte_compatta = _compatto(fonte)
    fonte_maiuscola = fonte.upper()
    numeri_fonte = _numeri(fonte)
    date_fonte = set()
    for g, m, a in _DATA_IT.findall(fonte):
        date_fonte.add((int(g), int(m), int(a)))
    for a, m, g in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", fonte):
        date_fonte.add((int(g), int(m), int(a)))
    for g, m, a in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", fonte):
        date_fonte.add((int(g), int(m), int(a)))
    estranei: list[str] = []

    def segna(valore: str) -> None:
        if valore not in estranei:
            estranei.append(valore)

    for cf in _CF.findall(corpo):
        if cf not in fonte_maiuscola:
            segna(cf)
    for piva in _PIVA.findall(corpo):
        if piva not in fonte:
            segna(piva)
    for mail in _EMAIL.findall(corpo):
        if mail.lower() not in fonte.lower():
            segna(mail)
    for g, m, a in _DATA_IT.findall(corpo):
        if (int(g), int(m), int(a)) not in date_fonte:
            segna(f"{g}/{m}/{a}")
    for cifra in _IMPORTO_EURO.findall(corpo):
        valore = Decimal(cifra.replace(".", "").replace(",", ".")).quantize(Decimal("0.01"))
        if valore not in numeri_fonte:
            segna(f"€ {cifra}")
    corpo_senza_date = _DATA_IT.sub(" ", corpo)
    for numero, anno in _RUOLO.findall(corpo_senza_date):
        if not re.search(rf"(?<!\d){int(numero)}\s?/\s?{anno}(?!\d)", fonte) and not (
                re.search(rf"(?<!\d){int(numero)}(?!\d)", fonte) and anno in fonte):
            segna(f"{numero}/{anno}")
    for societa in _SOCIETA.findall(corpo):
        # «Gentile Alfa S.r.l.», «Spett.le Beta S.p.A.»: vale se una coda della denominazione è nelle fonti.
        parole = societa.split()
        code = [" ".join(parole[i:]) for i in range(len(parole) - 1)]
        if not any(_compatto(c) in fonte_compatta for c in code):
            segna(re.sub(r"^(?:(?:la|il|di|a|da|e|per|contro|spett\.?le|gentile|egregio|società|ricorre)\s+)+", "",
                         societa.strip(), flags=re.I))
    return estranei


# ---------------------------------------------------------------- norme citate

_CODICI = {"c.p.c.": "R.D. 1443/1940", "c.c.": "R.D. 262/1942", "c.p.p.": "D.P.R. 447/1988", "c.p.": "R.D. 1398/1930",
           "disp. att. c.c.": "R.D. 318/1942", "disp. att. c.p.c.": "R.D. 1368/1941"}
_CITAZIONE = re.compile(
    r"\bart(?P<plurale>t)?\.\s*(?P<articoli>\d+(?:-[a-z]+)?(?:\s*(?:,|e)\s*\d+(?:-[a-z]+)?)*)(?:\s+e\s+ss\.)?"
    r"(?:,?\s*comma\s*(?P<comma>\d+)(?:,\s*n\.\s*[\w-]+)?)?,?\s*(?:del(?:la|l')?\s+)?"
    r"(?P<atto>disp\.\s*att\.\s*c\.p?\.?c\.|c\.p\.c\.|c\.p\.p\.|c\.c\.|c\.p\.|"
    r"(?:d\.?\s?p\.?\s?r\.?|d\.?\s?lgs\.?|d\.?\s?l\.?|r\.\s?d\.|l\.|legge)\s*(?:n\.\s*)?\d{1,5}/\d{4})",
    re.I,
)


def norme_citate(testo: str, verifica: Callable[[str], dict[str, str]]) -> list[dict[str, str]]:
    """Ogni articolo citato nell'atto, verificato sulla biblioteca vigente con ``verifica(estremi)``.

    ``verifica`` restituisce ``{"stato": "vigente"|"abrogata"|"non trovata", "url": ..., "titolo": ...}``."""
    out: list[dict[str, str]] = []
    viste = set()
    for m in _CITAZIONE.finditer(testo or ""):
        atto = re.sub(r"\s+", " ", m["atto"]).strip()
        chiave_atto = _CODICI.get(atto.lower().replace(" ", ""), _CODICI.get(atto.lower(), atto))
        for articolo in re.split(r"\s*(?:,|e)\s*", m["articoli"]):
            if not articolo:
                continue
            citazione = f"art. {articolo}" + (f", comma {m['comma']}" if m["comma"] and len(m["articoli"].split(",")) == 1
                                              and " e " not in m["articoli"] else "") + f" {atto}"
            if citazione in viste:
                continue
            viste.add(citazione)
            estremi = f"art. {articolo}" + (f", comma {m['comma']}" if m["comma"] else "") + f" {chiave_atto}"
            try:
                esito = verifica(estremi) or {}
            except Exception:  # noqa: BLE001 - una norma non verificabile si dichiara, non blocca la bozza
                esito = {}
            stato = esito.get("stato") or "non verificata"
            descr = {"vigente": "testo vigente verificato", "abrogata": "ABROGATA: da sostituire",
                     "non trovata": "non trovata nella biblioteca: da verificare"}.get(stato, "non verificata")
            out.append({"citazione": citazione, "stato": stato, "esito": descr, "url": esito.get("url", ""),
                        "titolo": esito.get("titolo", "")})
    return out
