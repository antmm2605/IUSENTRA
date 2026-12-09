"""Servizi riusabili per Lex e Template Atti.

Il modulo collega Lex al catalogo/compilatore esistente senza passare dalle
route Flask. Le route possono comunque riusare queste funzioni iniettando le
dipendenze web necessarie per scrivere nell'editor professionale.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache
import html
import re
import unicodedata
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import quote, urlencode


_CODICE_MODELLO_SCONOSCIUTO = "Il codice indicato non è presente nel catalogo atti."


def clean_spaces(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", clean_spaces(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _tokens(value: Any) -> list[str]:
    return [token for token in normalize_text(value).split() if len(token) >= 2]


def _value(row: Any, *keys: str) -> Any:
    if row is None:
        return ""
    if isinstance(row, dict):
        for key in keys:
            if key in row and not _is_empty(row.get(key)):
                return row.get(key)
        return ""
    for key in keys:
        value = getattr(row, key, None)
        if not _is_empty(value):
            return value
    return ""


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _label(row: Any) -> str:
    return clean_spaces(
        _value(row, "nome_completo", "nome", "title", "titolo", "ragione_sociale", "label")
    )


def _id(row: Any) -> str:
    return clean_spaces(_value(row, "id", "value", "codice", "code"))


def _as_object(value: Any) -> Any:
    if isinstance(value, dict):
        return SimpleNamespace(**{key: _as_object(item) for key, item in value.items()})
    if isinstance(value, list):
        return [_as_object(item) for item in value]
    return value


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    result: dict[str, Any] = {}
    for key in ("id", "nome", "cognome", "nome_completo", "titolo", "numero", "numero_rg", "anno_rg", "rg_completo", "controparte", "tribunale", "oggetto", "id_cliente", "email", "pec"):
        raw = getattr(value, key, None)
        if not _is_empty(raw):
            result[key] = raw
    return result


def _list_context_values(context: dict[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        value = context.get(key)
        if isinstance(value, list):
            return list(value)
        if isinstance(value, dict):
            return list(value.values())
    structured = context.get("structured_context") if isinstance(context.get("structured_context"), dict) else {}
    for key in keys:
        value = structured.get(key)
        if isinstance(value, list):
            return list(value)
        if isinstance(value, dict):
            return list(value.values())
    anagrafica = structured.get("anagrafica") if isinstance(structured.get("anagrafica"), dict) else context.get("anagrafica")
    if isinstance(anagrafica, dict):
        for key in keys:
            value = anagrafica.get(key)
            if isinstance(value, list):
                return list(value)
    return []


def _find_record_by_id(records: list[Any], record_id: str) -> Any | None:
    needle = clean_spaces(record_id)
    if not needle:
        return None
    for row in records:
        if _id(row) == needle:
            return row
    return None


def _matches_query(row: Any, query: str) -> bool:
    """Riferimenti identificativi, mai coincidenze su oggetto o tipo dell'atto."""
    query_norm = normalize_text(query)
    query_tokens = set(_tokens(query_norm))
    rg = re.search(r"\b(?:rg|r g)\s+(?:n\s+)?(\d{1,8})(?:\s+(\d{4}))?\b", query_norm)
    if rg:
        numero, anno = rg.groups()
        estremi = normalize_text(_value(row, "rg_completo", "numero_rg", "numero")).split()
        numeri = [v for v in estremi if v.isdigit()]
        anno_record = clean_spaces(_value(row, "anno_rg", "anno"))
        return (bool(numeri) and int(numeri[0]) == int(numero)
                and (not anno or anno in numeri[1:] or anno_record == anno))
    generiche = {"ricorso", "ricorsi", "atto", "atti", "citazione", "decreto", "ingiuntivo", "monitorio", "credito", "recupero", "opposizione", "procura", "memoria", "comparsa", "diffida", "precetto", "contratto", "lavoro", "tributario", "civile", "penale", "fascicolo", "pratica", "cliente", "contro", "per", "del", "della", "con", "una", "uno", "ii", "iii"}
    # I nomi, gli identificativi e gli estremi possono identificare una pratica;
    # «ricorso» presente nel titolo non identifica alcun cliente o fascicolo.
    for key in ("nome_completo", "nome", "cognome", "ragione_sociale", "titolo", "numero", "numero_rg", "rg_completo", "email", "pec"):
        tokens = set(_tokens(normalize_text(_value(row, key)))) - generiche
        identificativi = {t for t in tokens if len(t) >= 4 and not t.isdigit()}
        if identificativi.intersection(query_tokens):
            return True
    return False


_FASCICOLO_NOMINATO = re.compile(r"\s+(?:(?:nel|del|per il) fascicolo\s+|(?=(?:r g|rg)\s+(?:n\s+)?\d))")
_CLIENTE_NOMINATO = re.compile(r"\b(?:per (?:il |la )?|del |della |di )cliente\s+(.+)$")
_CLIENTE_PROCURA = re.compile(r"\bprocura alle liti (?:per (?:il |la )?|del |della |di )(?:cliente )?(.+)$")

_COMANDO_REDAZIONE = (
    r"(?:(?:ciao|buongiorno|per favore|gentilmente) )*"
    r"(?:(?:genera|crea|prepara|redigi|compila|predisponi|stendi|produci|fammi|preparami|compilami)"
    r"|(?:vorrei|voglio|puoi|potresti) (?:generare|creare|preparare|redigere|compilare)"
    r"|mi serve|mi occorre) "
)
_FASCICOLO_CORRENTE = (
    r"(?: (?:di|per|in) (?:questo|quel) fascicolo"
    r"| (?:del|nel|per il) fascicolo (?:aperto|attivo|corrente))"
)
_REDAZIONE_FASCICOLO = re.compile(r"(?P<comando>" + _COMANDO_REDAZIONE + r".+?)" + _FASCICOLO_CORRENTE)
_PROCURA_FASCICOLO = re.compile(
    _COMANDO_REDAZIONE + r"(?:una |la )?procura alle liti(?P<relativo>" + _FASCICOLO_CORRENTE + r")?"
)


def redazione_del_fascicolo(query: str) -> str:
    richiesta = _REDAZIONE_FASCICOLO.fullmatch(normalize_text(query))
    return richiesta["comando"] if richiesta else ""


def procura_del_fascicolo(query: str, *, solo_esplicita: bool = False) -> bool:
    richiesta = _PROCURA_FASCICOLO.fullmatch(normalize_text(query))
    return bool(richiesta and (richiesta["relativo"] or not solo_esplicita))



_PAGINA_OPZIONI_ATTO = re.compile(r"\s*;\s*pagina alternative ([1-9]\d{0,4})[.!?]?\s*$", re.I)
_OPZIONI_ATTO_PER_PAGINA = 6


def _separa_pagina_opzioni(query: str) -> tuple[str, int]:
    pagina = _PAGINA_OPZIONI_ATTO.search(query)
    return (query[:pagina.start()].rstrip(), int(pagina[1])) if pagina else (query, 1)


def riferimenti_anagrafici_atto(query: str) -> tuple[str, str]:
    """Legge il cliente nominato e l'eventuale fascicolo senza usare le altre parole della domanda."""
    query, _ = _separa_pagina_opzioni(query)
    testo = redazione_del_fascicolo(query) or normalize_text(query)
    trovato = _CLIENTE_NOMINATO.search(testo) or _CLIENTE_PROCURA.search(testo)
    if not trovato:
        return "", ""
    cliente, *fascicoli = _FASCICOLO_NOMINATO.split(trovato[1], maxsplit=1)
    if not fascicoli:
        _, *fascicoli = _FASCICOLO_NOMINATO.split(testo[:trovato.start()], maxsplit=1)
    riferimento = re.split(r"\s+contro\s+", cliente, maxsplit=1)[0].strip()
    if riferimento.startswith(("fascicolo ", "rg ", "r g ")):
        return "", ""
    cliente = re.sub(r"^(?:codice fiscale|c f|cf|partita iva|p iva)\s+", "", riferimento)
    if cliente in {"cliente", "il cliente", "la cliente", "assistito", "assistita", "mio cliente", "mia cliente"}:
        # «la procura alle liti per il cliente di questo fascicolo»: nessun nominativo, vale il cliente del fascicolo.
        return "", ""
    fascicolo = re.split(r"\s+contro\s+", fascicoli[0], maxsplit=1)[0].strip() if fascicoli else ""
    return cliente, fascicolo


def fascicolo_nominato_corrisponde(row: Any, riferimento: str) -> bool:
    if riferimento.startswith("id "):
        return riferimento[3:].strip() == normalize_text(_id(row))
    if re.match(r"(?:r g|rg)\s+", riferimento):
        rg = re.fullmatch(
            r"(?:r g|rg)\s+(?:n\s+)?(\d{1,9})"
            r"(?:\s+(?:(?:del |(?:ed? )?anno ))?(\d{4}))?"
            r"(?:\s+(?:presso (?:il |la |l )?|(?:con )?ufficio(?: giudiziario)? |(?:del|della) (?=tribunale|corte|giudice|procura|tar))(.+))?",
            riferimento,
        )
        if rg is None:
            return False
        numero, anno, ufficio = rg.groups()
        estremi = normalize_text(_value(row, "rg_completo", "numero_rg")).split()
        numeri = [v for v in estremi if v.isdigit()]
        anno_registrato = clean_spaces(_value(row, "anno_rg", "anno"))
        if not numeri or int(numeri[0]) != int(numero):
            return False
        if anno and (anno_registrato or (numeri[1] if len(numeri) > 1 else "")) != anno:
            return False
        if ufficio:
            from pct.pec_case_identity import ufficio_giudiziario_corrisponde

            codice = normalize_text(_value(row, "codice_ufficio_portale"))
            return ufficio == codice or ufficio_giudiziario_corrisponde(ufficio, _value(row, "tribunale"))
        return True
    return riferimento in {
        normalize_text(_id(row)), normalize_text(_label(row)), normalize_text(_value(row, "numero", "rg_completo")),
    }


_CLIENTE_CON_IDENTIFICATIVO_FISCALE = re.compile(
    r"(?:(?P<nome>.+?)\s+(?:con\s+)?)?(?P<tipo>codice fiscale|c f|cf|partita iva|p iva)\s+(?P<valore>[a-z0-9]+)",
)


def clienti_per_riferimento(clienti: list[Any], riferimento: str) -> list[Any]:
    if riferimento.startswith("id "):
        id_cliente = riferimento[3:].strip()
        return [cliente for cliente in clienti if id_cliente == normalize_text(_id(cliente))]
    esatti = []
    per_cognome = []
    fiscale = _CLIENTE_CON_IDENTIFICATIVO_FISCALE.fullmatch(riferimento)
    for cliente in clienti:
        nome = normalize_text(_value(cliente, "nome"))
        cognome = normalize_text(_value(cliente, "cognome"))
        nominativi = {normalize_text(_label(cliente)), normalize_text(_value(cliente, "ragione_sociale"))}
        if nome and cognome:
            nominativi.update((f"{nome} {cognome}", f"{cognome} {nome}"))
        codice_fiscale = normalize_text(_value(cliente, "codice_fiscale", "cf"))
        partita_iva = normalize_text(_value(cliente, "partita_iva"))
        if fiscale:
            campo = partita_iva if fiscale["tipo"] in {"partita iva", "p iva"} else codice_fiscale
            if (fiscale["nome"] is None or fiscale["nome"] in nominativi) and fiscale["valore"] == campo:
                esatti.append(cliente)
            continue
        identificativi = {*nominativi, normalize_text(_id(cliente)), codice_fiscale, partita_iva}
        if riferimento in identificativi:
            esatti.append(cliente)
        elif riferimento == cognome:
            per_cognome.append(cliente)
    return esatti or per_cognome


def _field_list(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for field_item in fields:
        if not isinstance(field_item, dict):
            continue
        name = clean_spaces(field_item.get("name"))
        if not name:
            continue
        result.append(
            {
                "name": name,
                "label": clean_spaces(field_item.get("label")) or name,
                "type": clean_spaces(field_item.get("type")) or "text",
            }
        )
    return result


def _model_source_urls(model_code: str) -> dict[str, str]:
    code = clean_spaces(model_code)
    return {
        "compile_url": f"/template-atti/compila/{code}",
        "catalog_url": f"/template-atti/catalogo?scheda={code}",
        "source_url": f"/template-atti/compila/{code}",
    }


def _studio_timbro_payload_from_config(config: dict[str, Any] | None) -> dict[str, Any]:
    cfg = dict(config or {})
    payload = {
        "studio_nome": clean_spaces(cfg.get("STUDIO_NOME") or cfg.get("PCT_STUDIO_NOME")),
        "professionista_nome": clean_spaces(cfg.get("STUDIO_AVVOCATO") or cfg.get("AVVOCATO_NOME")),
        "pec": clean_spaces(cfg.get("PCT_STUDIO_PEC") or cfg.get("SMTP_FROM")),
        "codice_fiscale": clean_spaces(cfg.get("STUDIO_CF")),
        "partita_iva": clean_spaces(cfg.get("STUDIO_PIVA")),
        "indirizzo_riga": clean_spaces(cfg.get("STUDIO_INDIRIZZO")),
        "applica_tutte_le_pagine": True,
        "applica_solo_prima_pagina": False,
    }
    return {key: value for key, value in payload.items() if value not in ("", None)}


def template_metadata_for_model(model_code: str) -> dict[str, Any]:
    from pct.compilatore_atti import wizard_schema_modello

    schema = wizard_schema_modello(model_code)
    model = dict(schema.get("model") or {})
    urls = _model_source_urls(model_code)
    required_fields = list(schema.get("base_required_fields") or []) + list(model.get("required_extra_fields") or [])
    return {
        "model_code": clean_spaces(model.get("code") or model_code),
        "area": clean_spaces(model.get("area")),
        "name": clean_spaces(model.get("name")) or clean_spaces(model_code),
        "required_fields": required_fields,
        "base_fields": _field_list(list(schema.get("base_fields") or [])),
        "extra_fields": _field_list(list(schema.get("extra_fields") or [])),
        "suggested_attachments": list(schema.get("suggested_attachments") or []),
        "suggested_clauses": list(schema.get("suggested_clauses") or []),
        "validation_rules": list(schema.get("validation_rules") or []),
        "sections": list(schema.get("sections") or []),
        "renderer": clean_spaces(schema.get("renderer")),
        "compile_url": urls["compile_url"],
        "catalog_url": urls["catalog_url"],
        "prefill_capable": True,
        "source_url": urls["source_url"],
    }


@dataclass(slots=True)
class TemplateMatch:
    model_code: str = ""
    name: str = ""
    area: str = ""
    score: float = 0.0
    found: bool = False
    ambiguous: bool = False
    reason: str = ""
    options: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ActContext:
    tenant_id: str = ""
    user_id: str = ""
    client_id: str = ""
    fascicolo_id: str = ""
    cliente: Any = None
    fascicolo: Any = None
    utente: Any = None
    config: dict[str, Any] = field(default_factory=dict)
    parti: list[Any] = field(default_factory=list)
    # Le parti del fascicolo per ruolo, nella forma che il compilatore legge
    # (assistito_principale, controparte_principale, …).
    parti_ruoli: dict[str, Any] = field(default_factory=dict)
    documents: list[Any] = field(default_factory=list)
    client_options: list[dict[str, Any]] = field(default_factory=list)
    case_options: list[dict[str, Any]] = field(default_factory=list)
    options_page: int = 1
    missing: list[str] = field(default_factory=list)
    forbidden: bool = False
    permissions_scope: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)

    def pagina_opzioni(self, opzioni: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
        pagine = max(1, (len(opzioni) + _OPZIONI_ATTO_PER_PAGINA - 1) // _OPZIONI_ATTO_PER_PAGINA)
        pagina = min(self.options_page, pagine)
        inizio = (pagina - 1) * _OPZIONI_ATTO_PER_PAGINA
        return opzioni[inizio:inizio + _OPZIONI_ATTO_PER_PAGINA], pagina, pagine

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "client_id": self.client_id,
            "fascicolo_id": self.fascicolo_id,
            "cliente": _as_dict(self.cliente),
            "fascicolo": _as_dict(self.fascicolo),
            "utente": _as_dict(self.utente),
            # La configurazione interna resta nel compilatore: al browser
            # vanno soltanto i dati pubblici dello studio effettivamente usati.
            "config": {key: self.config[key] for key in (
                "STUDIO_NOME", "STUDIO_AVVOCATO", "STUDIO_INDIRIZZO", "STUDIO_CF", "STUDIO_PIVA",
                "STUDIO_CITTA", "PCT_STUDIO_PEC",
            ) if isinstance(self.config.get(key), (str, int, float, bool))},
            "parti": [_as_dict(item) for item in self.parti],
            "documents": [_as_dict(item) for item in self.documents],
            "client_options": self.pagina_opzioni(self.client_options)[0],
            "case_options": self.pagina_opzioni(self.case_options)[0],
            "missing": list(self.missing),
            "forbidden": bool(self.forbidden),
            "permissions_scope": list(self.permissions_scope),
            "sources": list(self.sources),
        }


@dataclass(slots=True)
class PrefillResult:
    model_code: str
    payload: dict[str, Any]
    filled_fields: list[dict[str, Any]] = field(default_factory=list)
    missing_fields: list[dict[str, Any]] = field(default_factory=list)
    required_fields: list[str] = field(default_factory=list)
    base_fields: list[dict[str, Any]] = field(default_factory=list)
    extra_fields: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ValidationResult:
    ok: bool
    errors: dict[str, str] = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RenderResult:
    ok: bool
    text: str = ""
    title: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CreatedDocumentResult:
    ok: bool
    document_id: str = ""
    open_url: str = ""
    editor_url: str = ""
    filename: str = ""
    message: str = ""
    errors: list[str] = field(default_factory=list)
    created_as: str = ""
    compliance_state: str = ""
    requires_confirmation: bool = False
    compliance: dict[str, Any] = field(default_factory=dict)
    audit: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if not payload.get("editor_url") and payload.get("open_url"):
            payload["editor_url"] = payload["open_url"]
        if not payload.get("open_url") and payload.get("editor_url"):
            payload["open_url"] = payload["editor_url"]
        return payload


_DIRECT_HINTS: tuple[tuple[tuple[str, ...], tuple[str, ...], float], ...] = (
    (("atto di citazione", "citazione"), ("CIV_CIT_001",), 0.55),
    (("crea diffida", "template diffida", "diffida", "diffida e messa in mora", "diffida messa in mora"), ("STR_DIFF_001",), 0.52),
    (("risposta a diffida", "replica a diffida"), ("STR_RISDIFF_001",), 0.56),
    (("opposizione a decreto ingiuntivo", "opposizione decreto ingiuntivo"), ("CIV_OPPDI_001",), 0.62),
    (("ricorso decreto ingiuntivo", "ricorso per decreto ingiuntivo"), ("CIV_RDI_001",), 0.62),
    (("decreto ingiuntivo",), ("CIV_RDI_001", "CIV_OPPDI_001"), 0.35),
    (("procura alle liti", "procura", "mandato difensivo"), ("CIV_PROCBASE_001",), 0.48),
    (("nomina difensore", "nomina del difensore", "penale nomina"), ("PEN_NOM_001",), 0.54),
    (("separazione",), ("FAM_SEPC_001", "FAM_SEPG_001"), 0.34),
)


def _model_search_text(model: dict[str, Any], metadata: dict[str, Any]) -> str:
    field_parts = []
    for field_item in list(metadata.get("base_fields") or []) + list(metadata.get("extra_fields") or []):
        if isinstance(field_item, dict):
            field_parts.append(clean_spaces(field_item.get("name")))
            field_parts.append(clean_spaces(field_item.get("label")))
    guidance = model.get("guidance") if isinstance(model.get("guidance"), dict) else {}
    return " ".join(
        [
            clean_spaces(model.get("code")),
            clean_spaces(model.get("name")),
            clean_spaces(model.get("area")),
            clean_spaces(model.get("summary")),
            clean_spaces(guidance.get("summary") if isinstance(guidance, dict) else ""),
            " ".join(clean_spaces(item) for item in list(model.get("tags") or [])),
            " ".join(clean_spaces(item) for item in list(metadata.get("suggested_attachments") or [])),
            " ".join(clean_spaces(item) for item in list(metadata.get("suggested_clauses") or [])),
            " ".join(field_parts),
        ]
    )


def errore_battitura_minimo(a: str, b: str) -> bool:
    """Un solo refuso (anche trasposizione), non somiglianza semantica giuridica."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diversi = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diversi) == 1 or (len(diversi) == 2 and diversi[1] == diversi[0] + 1
                                   and a[diversi[0]] == b[diversi[1]] and a[diversi[1]] == b[diversi[0]])
    corta, lunga = (a, b) if len(a) < len(b) else (b, a)
    return any(lunga[:i] + lunga[i + 1:] == corta for i in range(len(lunga)))


_PAROLE_FUNZIONALI_NOME = frozenset({
    "a", "ad", "al", "allo", "alla", "agli", "alle", "da", "dal", "dallo", "dalla",
    "di", "del", "dello", "della", "dei", "degli", "delle", "il", "lo", "la", "i", "gli", "le",
    "un", "uno", "una", "per", "in", "con",
})


def _posizioni_frase_identita(query_norm: str, phrase: str) -> list[tuple[str, int, int]]:
    words = [word for word in normalize_text(phrase).split() if word not in _PAROLE_FUNZIONALI_NOME]
    if not words:
        return []
    functional = "|".join(sorted(_PAROLE_FUNZIONALI_NOME, key=len, reverse=True))
    between = r"\s+(?:(?:" + functional + r")\s+)*"
    pattern = r"(?<!\w)" + between.join(re.escape(word) for word in words) + r"(?!\w)"
    return [(" ".join(words), match.start(), match.end()) for match in re.finditer(pattern, query_norm)]


def _posizioni_identita(query_norm: str, name: str, code: str) -> list[tuple[str, int, int]]:
    """Nomi e sinonimi governati: articoli/preposizioni facoltativi, fatti intatti."""
    phrases = {normalize_text(name)}
    for hints, codes, _boost in _DIRECT_HINTS:
        if code in codes:
            for phrase in hints:
                normalized = normalize_text(phrase)
                first, _, rest = normalized.partition(" ")
                phrases.add(rest if first in {"crea", "prepara", "redigi", "compila", "scrivi", "template", "modello"} and rest else normalized)
    return [position for phrase in phrases for position in _posizioni_frase_identita(query_norm, phrase)]


def _specificita_nome_catalogo(query_norm: str, name: str) -> int:
    return max((len(phrase.split()) for phrase, _, _ in _posizioni_frase_identita(query_norm, name)), default=0)


def _specificita_nome(query_norm: str, name: str, code: str) -> int:
    return max((len(phrase.split()) for phrase, _, _ in _posizioni_identita(query_norm, name, code)), default=0)


def _famiglie_modelli() -> dict[str, str]:
    from pct.template_atti_compiler_bindings import compiler_alias_specs, catalog_core_compiler_alias_specs

    families = {}
    for row in compiler_alias_specs() + catalog_core_compiler_alias_specs():
        families.setdefault(row["compiler_code"], row["base_code"])
    return families


def _modelli_ricercabili() -> list[dict[str, Any]]:
    from pct.compilatore_atti import elenco_modelli, get_modello

    models = elenco_modelli()
    seen = {model["code"] for model in models}
    for code in _famiglie_modelli():
        if code not in seen:
            model = get_modello(code)
            if model is not None:
                models.append(model)
                seen.add(code)
    return models


@lru_cache(maxsize=1)
def _indice_ricerca_modelli() -> tuple[tuple[str, dict[str, Any], dict[str, Any], str], ...]:
    """Indice del catalogo per la ricerca, costruito una sola volta.

    Il catalogo del compilatore è fisso dall'import del modulo: rileggere la
    scheda completa di ogni modello a ogni richiesta costava secondi senza
    cambiare il risultato. Le schede tornano al chiamante sempre in copia.
    """
    voci = []
    for model in _modelli_ricercabili():
        code = clean_spaces(model.get("code")).upper()
        try:
            metadata = template_metadata_for_model(code)
        except Exception:
            metadata = {**_model_source_urls(code), "model_code": code, "name": clean_spaces(model.get("name")), "area": clean_spaces(model.get("area"))}
        voci.append((code, model, metadata, normalize_text(_model_search_text(model, metadata))))
    return tuple(voci)


def search_template_models(query: str, *, limit: int = 8, model_code: str = "") -> list[TemplateMatch]:
    # Il testo descrittivo del catalogo non è la richiesta dell'avvocato.
    query = re.split(r"modello catalogo atti:", query, maxsplit=1, flags=re.IGNORECASE)[0] or query
    query_norm = normalize_text(query)
    indice = _indice_ricerca_modelli()
    models = [model for _code, model, _metadata, _haystack in indice]
    virtual_aliases = {model["code"] for model in models if model.get("catalog_template_alias")}
    vocabolario = {word for model in models for word in normalize_text(model.get("name")).split() if len(word) >= 5}
    parole = query_norm.split()
    # Solo la ricerca nel catalogo: fatti, nomi e messaggio originale restano intatti.
    for i, word in enumerate(parole):
        if 5 <= len(word) <= 32 and word not in vocabolario:
            candidati = [v for v in vocabolario if errore_battitura_minimo(word, v)]
            if len(candidati) == 1:
                parole[i] = candidati[0]
    query_norm = " ".join(parole)
    parole_generiche = {"atto", "atti", "modello", "template", "prepara", "scrivi", "crea", "bozza", "per", "alle", "alla", "delle", "della", "del", "gli", "una", "uno", "con", "che", "dei", "dal", "come", "nel", "nella", "non", "sono", "il", "la", "le", "di", "in", "al", "lo"}
    query_tokens = set(_tokens(query_norm)) - parole_generiche
    requested_code = clean_spaces(model_code).upper()
    identita_pertinenti = set()
    matches: list[TemplateMatch] = []
    for code, model, metadata, haystack in indice:
        score = 0.0
        if requested_code and code == requested_code:
            score = max(score, 1.0)
        if normalize_text(code) and normalize_text(code) in query_norm:
            score = max(score, 0.98)
        name_norm = normalize_text(model.get("name"))
        if query_tokens.intersection(set(_tokens(name_norm)) - parole_generiche):
            identita_pertinenti.add(code)
        if name_norm and name_norm == query_norm:
            score = max(score, 1.0)
        elif name_norm and name_norm in query_norm:
            score += 0.45
        if query_tokens:
            overlap = len(query_tokens.intersection(set(haystack.split())))
            score += min(0.32, overlap * 0.045)
            if overlap >= len(query_tokens):
                score += 0.12
        for phrases, codes, boost in _DIRECT_HINTS:
            if any(normalize_text(phrase) in query_norm for phrase in phrases) and code in codes:
                score += boost
                identita_pertinenti.add(code)
        if requested_code == code or (normalize_text(code) and normalize_text(code) in query_norm):
            identita_pertinenti.add(code)
        if score <= 0:
            continue
        score = min(round(score, 4), 0.99)
        matches.append(
            TemplateMatch(
                model_code=code,
                name=clean_spaces(model.get("name")),
                area=clean_spaces(model.get("area")),
                score=score,
                found=True,
                metadata=copy.deepcopy(metadata),
            )
        )
    if identita_pertinenti:
        matches = [match for match in matches if match.model_code in identita_pertinenti]
    families = _famiglie_modelli()
    matches.sort(key=lambda item: (bool(requested_code and item.model_code != requested_code),
                                   -_specificita_nome(query_norm, item.name, item.model_code),
                                   -_specificita_nome_catalogo(query_norm, item.name),
                                   item.model_code != families.get(item.model_code, item.model_code),
                                   item.model_code in virtual_aliases,
                                   -item.score, item.model_code))
    return matches[: max(1, int(limit or 8))]


def codice_modello_esplicito(query: str) -> str:
    scelta_esplicita = re.search(
        r"\bmodello\s+([a-z0-9]+(?:_[a-z0-9]+)+)\b", query, flags=re.IGNORECASE,
    )
    return scelta_esplicita.group(1).upper() if scelta_esplicita else ""


def resolve_template_for_query(query: str, context: dict[str, Any] | None = None) -> TemplateMatch:
    context = dict(context or {})
    active = context.get("active_context") if isinstance(context.get("active_context"), dict) else {}
    requested_code = clean_spaces(
        context.get("model_code")
        or active.get("model_code")
        or active.get("modelCode")
        or context.get("template_model_code")
    )
    codice_scelto = codice_modello_esplicito(query)
    matches = search_template_models(query, limit=8, model_code=codice_scelto or requested_code)
    if codice_scelto:
        return next(
            (match for match in matches if match.model_code == codice_scelto),
            TemplateMatch(found=False, reason=_CODICE_MODELLO_SCONOSCIUTO),
        )
    if not matches:
        return TemplateMatch(found=False, reason="Nessun modello reale del catalogo atti corrisponde alla richiesta.")
    top = matches[0]
    query_norm = normalize_text(query)
    identities = [(match, phrase, start, end) for match in matches
                  for phrase, start, end in _posizioni_identita(query_norm, match.name, match.model_code)]
    # «Riscontro a diffida» assorbe «diffida»; due nomi separati restano due scelte.
    maximal = [(match, phrase) for match, phrase, start, end in identities
               if not any(other_start <= start and other_end >= end and other_end - other_start > end - start
                          for _, _, other_start, other_end in identities)]
    if maximal:
        families = _famiglie_modelli()
        identities_by_code = {}
        for match, phrase in maximal:
            previous = identities_by_code.get(match.model_code)
            if previous is None or len(phrase.split()) > len(previous[1].split()):
                identities_by_code[match.model_code] = (match, phrase)
        identity_keys = {(families.get(match.model_code, match.model_code), phrase)
                         for match, phrase in identities_by_code.values()}
        options_by_code = {match.model_code: match.to_dict() for match, _ in identities_by_code.values()}
        options = list(options_by_code.values())[:5]
        ambiguous = len(identity_keys) > 1
    else:
        options = [match.to_dict() for match in matches[:5]]
        ambiguous = len(matches) > 1 and matches[1].score >= top.score - 0.06
    if ambiguous and not requested_code:
        return TemplateMatch(
            model_code=top.model_code,
            name=top.name,
            area=top.area,
            score=top.score,
            found=True,
            ambiguous=True,
            reason="Più modelli del catalogo sono compatibili con la richiesta.",
            options=options,
            metadata=top.metadata,
        )
    top.options = options
    return top


def _live_records(context: dict[str, Any], key: str) -> list[Any]:
    records = _list_context_values(context, key, f"{key}_rows")
    if records:
        return records
    try:
        from web.helpers import get_clienti, get_fascicoli, get_soggetti, get_utenti

        if key in {"clienti", "clients"}:
            return list(get_clienti().tutti())
        if key in {"fascicoli", "cases"}:
            return list(get_fascicoli().tutti())
        if key in {"parti", "soggetti", "parties"}:
            return list(get_soggetti().tutti())
        if key in {"utenti", "users"}:
            return list(get_utenti().tutti(solo_attivi=True))
    except Exception:
        return []
    return []


_RUOLI_ASSISTITO = {"assistito", "cliente", "ricorrente", "attore"}
_RUOLI_CONTROPARTE = {"controparte", "creditore", "debitore", "convenuto", "resistente"}


def _parti_collegate(fascicolo_id: str) -> list[dict[str, Any]]:
    """Le parti collegate al fascicolo nell'anagrafica dei soggetti, con il ruolo."""
    try:
        from web.helpers import get_soggetti

        coppie = get_soggetti().parti_fascicolo(fascicolo_id)
    except Exception:
        return []
    parti: list[dict[str, Any]] = []
    for parte, soggetto in coppie:
        ruolo = getattr(getattr(parte, "ruolo", None), "value", getattr(parte, "ruolo", "")) or ""
        dati = _as_dict(soggetto)
        dati.setdefault("nome_completo", _label(soggetto))
        dati["ruolo"] = str(ruolo).lower()
        parti.append(dati)
    return parti


def _parti_per_ruolo(parti: list[Any]) -> dict[str, Any]:
    elenco = [p for p in parti if _label(p)]
    ruolo = lambda p: clean_spaces(_value(p, "ruolo")).lower()  # noqa: E731
    assistiti = [p for p in elenco if ruolo(p) in _RUOLI_ASSISTITO]
    controparti = [p for p in elenco if ruolo(p) in _RUOLI_CONTROPARTE]
    difensori = [p for p in elenco if ruolo(p) == "difensore_controparte"]
    return {
        "elenco": elenco, "assistiti": assistiti, "controparti": controparti, "difensori_controparte": difensori,
        "altri": [p for p in elenco if p not in assistiti and p not in controparti and p not in difensori],
        "assistito_principale": assistiti[0] if assistiti else None,
        "controparte_principale": controparti[0] if controparti else None,
        "difensore_controparte_principale": difensori[0] if difensori else None,
    }


def _config_studio() -> dict[str, Any]:
    """I dati dello studio salvati in Impostazioni (nome, avvocato, indirizzo, PEC, CF)."""
    try:
        from web.blueprints.template_atti import _studio_config_for_prefill

        return dict(_studio_config_for_prefill() or {})
    except Exception:
        return {}


def _case_belongs_to_client(fascicolo: Any, cliente: Any) -> bool:
    client_id = _id(cliente)
    if not client_id:
        return False
    return clean_spaces(_value(fascicolo, "id_cliente", "client_id", "cliente_id")) == client_id


def _option(row: Any, kind: str) -> dict[str, Any]:
    label = _label(row) or _id(row)
    if kind == "fascicolo":
        rg = re.sub(r"^R\.?\s*G\.?\s+", "", clean_spaces(_value(row, "rg_completo")), flags=re.I)
        if not rg:
            rg = "/".join(filter(None, (clean_spaces(_value(row, "numero_rg")), clean_spaces(_value(row, "anno_rg")))))
        ufficio = clean_spaces(_value(row, "tribunale") or _value(row, "codice_ufficio_portale"))
        registro = clean_spaces(_value(row, "registro_portale"))
        sub_procedimento = clean_spaces(_value(row, "sub_procedimento"))
        label = " · ".join(filter(None, (
            label, f"R.G. {rg}" if rg else "", ufficio, registro,
            f"Subprocedimento {sub_procedimento}" if sub_procedimento else "",
        )))
    if kind == "cliente":
        partita_iva = clean_spaces(_value(row, "partita_iva"))
        codice_fiscale = clean_spaces(_value(row, "codice_fiscale", "cf"))
        if partita_iva:
            label += f" · P. IVA …{partita_iva[-4:]}"
        elif codice_fiscale:
            label += f" · C.F. …{codice_fiscale[-4:]}"
    return {
        "id": _id(row),
        "label": label,
        "kind": kind,
        "href": f"/clienti/{_id(row)}" if kind == "cliente" else f"/fascicoli/{_id(row)}",
    }


def _scope_allows(scope: list[str], required: str) -> bool:
    if not scope:
        return True
    normalized = {clean_spaces(item).lower() for item in scope}
    return required in normalized or "*" in normalized or "superadmin" in normalized or "admin" in normalized


def resolve_act_context(
    tenant_id: str,
    user_id: str,
    client_id: str | None,
    fascicolo_id: str | None,
    query: str,
    *,
    context: dict[str, Any] | None = None,
    permissions_scope: list[str] | None = None,
) -> ActContext:
    context = dict(context or {})
    scope = list(permissions_scope or [])
    query, options_page = _separa_pagina_opzioni(query)
    result = ActContext(
        tenant_id=clean_spaces(tenant_id),
        user_id=clean_spaces(user_id),
        client_id=clean_spaces(client_id),
        fascicolo_id=clean_spaces(fascicolo_id),
        permissions_scope=scope,
        options_page=options_page,
    )
    if not result.tenant_id or not result.user_id:
        result.forbidden = True
        result.missing.append("tenant o utente non risolto")
        return result

    can_read_clients = _scope_allows(scope, "clienti.leggi")
    can_read_cases = _scope_allows(scope, "fascicoli.leggi")
    if not can_read_clients or not can_read_cases:
        result.forbidden = True
        if not can_read_clients:
            result.missing.append("permesso clienti.leggi")
        if not can_read_cases:
            result.missing.append("permesso fascicoli.leggi")
        return result

    clients = _live_records(context, "clienti") or _live_records(context, "clients")
    cases = _live_records(context, "fascicoli") or _live_records(context, "cases")
    documents = _list_context_values(context, "documenti", "documents")
    users = _live_records(context, "utenti") or _live_records(context, "users")

    structured = context.get("structured_context") if isinstance(context.get("structured_context"), dict) else {}
    active_case = structured.get("fascicolo") if isinstance(structured.get("fascicolo"), dict) else context.get("fascicolo")
    if isinstance(active_case, dict) and not _find_record_by_id(cases, _id(active_case)):
        cases.insert(0, active_case)
    anagrafica = structured.get("anagrafica") if isinstance(structured.get("anagrafica"), dict) else {}
    if isinstance(anagrafica, dict):
        for cliente in list(anagrafica.get("clienti") or []):
            if _id(cliente) and not _find_record_by_id(clients, _id(cliente)):
                clients.insert(0, cliente)

    riferimento_cliente, riferimento_fascicolo = riferimenti_anagrafici_atto(query)
    if riferimento_cliente:
        corrispondenze = clienti_per_riferimento(clients, riferimento_cliente)
        if len(corrispondenze) != 1:
            result.client_id = result.fascicolo_id = ""
            result.client_options = [_option(row, "cliente") for row in corrispondenze]
            result.missing.append("cliente")
            return result
        result.client_id = _id(corrispondenze[0])
        fascicolo_attivo = _find_record_by_id(cases, result.fascicolo_id)
        if not _case_belongs_to_client(fascicolo_attivo, corrispondenze[0]) or riferimento_fascicolo:
            result.fascicolo_id = ""

    result.cliente = _find_record_by_id(clients, result.client_id)
    result.fascicolo = _find_record_by_id(cases, result.fascicolo_id)
    if result.fascicolo and not result.cliente:
        linked_client_id = clean_spaces(_value(result.fascicolo, "id_cliente", "cliente_id", "client_id"))
        result.cliente = _find_record_by_id(clients, linked_client_id)
        result.client_id = _id(result.cliente) or linked_client_id
    if result.cliente and not result.fascicolo:
        linked_cases = [row for row in cases if _case_belongs_to_client(row, result.cliente)]
        if riferimento_fascicolo:
            linked_cases = [row for row in linked_cases if fascicolo_nominato_corrisponde(row, riferimento_fascicolo)]
        if len(linked_cases) == 1:
            result.fascicolo = linked_cases[0]
            result.fascicolo_id = _id(result.fascicolo)
        elif len(linked_cases) > 1:
            result.case_options = [_option(row, "fascicolo") for row in linked_cases]

    if not result.cliente:
        client_matches = [row for row in clients if _matches_query(row, query)]
        if len(client_matches) == 1:
            result.cliente = client_matches[0]
            result.client_id = _id(result.cliente)
        elif len(client_matches) > 1:
            result.client_options = [_option(row, "cliente") for row in client_matches]
    if not result.fascicolo and not riferimento_cliente:
        case_matches = [row for row in cases if _matches_query(row, query)]
        if result.cliente:
            case_matches = [row for row in case_matches if _case_belongs_to_client(row, result.cliente)]
        if len(case_matches) == 1:
            result.fascicolo = case_matches[0]
            result.fascicolo_id = _id(result.fascicolo)
        elif len(case_matches) > 1:
            result.case_options = [_option(row, "fascicolo") for row in case_matches]

    if not result.cliente:
        result.missing.append("cliente")
    if not result.fascicolo:
        result.missing.append("fascicolo")

    # Le parti sono quelle collegate a QUESTO fascicolo, con il loro ruolo: non
    # tutti i soggetti dello studio (un atto non può pescare una controparte
    # di un'altra causa).
    collegate = _parti_collegate(result.fascicolo_id) if result.fascicolo_id else []
    if collegate:
        result.parti = collegate
    elif result.fascicolo:
        result.parti = [p for p in _list_context_values(context, "parti", "soggetti", "parties")
                        if clean_spaces(_value(p, "id_fascicolo", "fascicolo_id", "case_id")) == result.fascicolo_id]
    else:
        result.parti = []
    controparte = clean_spaces(_value(result.fascicolo, "controparte"))
    if controparte and not any(normalize_text(_label(row)) == normalize_text(controparte) for row in result.parti):
        result.parti.insert(0, {"id": "controparte", "nome_completo": controparte, "ruolo": "controparte"})
    result.parti_ruoli = _parti_per_ruolo(result.parti)
    result.documents = documents
    # Chi firma è l'utente che sta lavorando, non il primo utente attivo.
    result.utente = (
        _find_record_by_id(users, result.user_id)
        or next((u for u in users if clean_spaces(_value(u, "username")) == result.user_id), None)
        or context.get("utente") or context.get("user")
        or (users[0] if users else None)
    )
    result.config = dict(context.get("config") or context.get("studio_config") or {}) or _config_studio()
    result.sources = [
        {"id": result.client_id, "title": _label(result.cliente), "kind": "cliente", "href": f"/clienti/{result.client_id}"}
        if result.cliente else {},
        {"id": result.fascicolo_id, "title": _label(result.fascicolo), "kind": "fascicolo", "href": f"/fascicoli/{result.fascicolo_id}"}
        if result.fascicolo else {},
    ]
    result.sources = [item for item in result.sources if item.get("id") or item.get("title")]
    return result


def build_prefill(
    model_code: str,
    fascicolo: Any,
    cliente: Any,
    utente: Any,
    config: dict[str, Any] | None,
    parti: list[Any] | None,
) -> PrefillResult:
    from pct.compilatore_atti import prefill_payload

    metadata = template_metadata_for_model(model_code)
    studio_timbro_payload = _studio_timbro_payload_from_config(config)
    payload = prefill_payload(
        model_code,
        fascicolo=_as_object(fascicolo),
        cliente=_as_object(cliente),
        utente=_as_object(utente),
        config=dict(config or {}),
        studio_timbro=studio_timbro_payload or None,
        parti=parti or [],
    )
    if studio_timbro_payload and "_studio_timbro" not in payload:
        payload["_studio_timbro"] = studio_timbro_payload
    required = list(metadata.get("required_fields") or [])
    missing: list[dict[str, Any]] = []
    filled: list[dict[str, Any]] = []
    field_labels = {
        field_item["name"]: field_item.get("label") or field_item["name"]
        for field_item in list(metadata.get("base_fields") or []) + list(metadata.get("extra_fields") or [])
        if isinstance(field_item, dict) and field_item.get("name")
    }
    for field_name in required:
        value = payload.get(field_name)
        row = {"name": field_name, "label": field_labels.get(field_name, field_name), "value": value}
        if _is_empty(value):
            missing.append({key: row[key] for key in ("name", "label")})
        else:
            filled.append(row)
    if payload.get("_client_legal_entity") and not payload.get("_client_representative"):
        missing.append({"name": "_client_representative", "label": "Nome del legale rappresentante"})
    return PrefillResult(
        model_code=clean_spaces(model_code),
        payload=payload,
        filled_fields=filled,
        missing_fields=missing,
        required_fields=required,
        base_fields=list(metadata.get("base_fields") or []),
        extra_fields=list(metadata.get("extra_fields") or []),
        sources=[],
        metadata=metadata,
    )


def validate_template_payload(model_code: str, payload: dict[str, Any]) -> ValidationResult:
    from pct.compilatore_atti import validate_payload

    errors = dict(validate_payload(model_code, dict(payload or {})) or {})
    missing_fields = [field for field, message in errors.items() if "obbligatorio" in clean_spaces(message).lower()]
    return ValidationResult(ok=not errors, errors=errors, missing_fields=missing_fields, warnings=[])


def render_template_act(model_code: str, payload: dict[str, Any]) -> RenderResult:
    from pct.compilatore_atti import render_compiled_act

    try:
        text = render_compiled_act(model_code, dict(payload or {}))
        title = clean_spaces((payload or {}).get("title")) or clean_spaces(model_code)
        return RenderResult(ok=True, text=text, title=title)
    except Exception as exc:
        return RenderResult(ok=False, warnings=[str(exc)])


def _safe_editor_filename(title: str, model_code: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", clean_spaces(title).lower()).strip("._-")
    if not stem:
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", clean_spaces(model_code).lower()).strip("._-") or "atto"
    return f"{stem[:70]}_{date.today().strftime('%Y%m%d')}.docx"


def _to_editor_html(text: str) -> str:
    paragraphs = [clean_spaces(part) for part in str(text or "").splitlines() if clean_spaces(part)]
    if not paragraphs:
        return "<p></p>"
    return "\n".join(f"<p>{html.escape(part)}</p>" for part in paragraphs)


def create_editor_draft(
    model_code: str,
    payload: dict[str, Any],
    fascicolo_id: str | None,
    user_id: str | None,
    *,
    rendered_text: str = "",
    model: dict[str, Any] | None = None,
    fascicoli_repo: Any = None,
    encrypt_func: Callable[[bytes], Any] | None = None,
    editor_html_builder: Callable[[str], str] | None = None,
    audit_callback: Callable[[str, str, str, str], None] | None = None,
    document_writer: Callable[..., Any] | None = None,
    compliance_result: Any = None,
    requested_draft: str = "final_draft",
    confirmed_warning: bool = False,
    tenant_id: str = "",
    cliente_id: str = "",
) -> CreatedDocumentResult:
    case_id = clean_spaces(fascicolo_id or (payload or {}).get("case_id"))
    if not case_id:
        return CreatedDocumentResult(ok=False, errors=["fascicolo mancante"], message="Seleziona prima il fascicolo.")
    try:
        from pct.template_normative_compliance import (
            analyze_template_compliance,
            build_template_generation_audit,
            enforce_generation_gate,
        )

        compliance = compliance_result or analyze_template_compliance(
            model_code,
            payload=payload,
            fascicolo={"id": case_id},
            cliente={"id": cliente_id} if cliente_id else None,
            studio_timbro_payload=(payload or {}).get("_studio_timbro") if isinstance(payload, dict) else None,
        )
        allowed, final_state, gate_message = enforce_generation_gate(
            compliance,
            requested_draft=requested_draft,
            confirmed_warning=confirmed_warning,
        )
        audit_payload = build_template_generation_audit(
            event_type="template_atti.generation_gate",
            model_code=model_code,
            compliance=compliance,
            user_id=clean_spaces(user_id),
            tenant_id=clean_spaces(tenant_id),
            fascicolo_id=case_id,
            cliente_id=clean_spaces(cliente_id or (payload or {}).get("id_cliente")),
            final_state=final_state,
        )
        if not allowed:
            return CreatedDocumentResult(
                ok=False,
                message=gate_message,
                errors=[gate_message],
                created_as=final_state,
                compliance_state=getattr(compliance, "overall_state", ""),
                requires_confirmation=final_state == "warning_requires_confirmation",
                compliance=compliance.to_dict(),
                audit=audit_payload,
            )
    except Exception as exc:
        message = "Controllo normativo non disponibile: la bozza non viene creata."
        return CreatedDocumentResult(
            ok=False,
            message=message,
            errors=[message, clean_spaces(exc)],
            created_as="blocked",
            compliance_state="unavailable",
            requires_confirmation=False,
            audit={
                "event_type": "template_atti.generation_gate",
                "model_code": model_code,
                "final_state": "blocked",
                "gate_error": clean_spaces(exc),
            },
        )
    model = dict(model or {})
    if not model:
        try:
            from pct.compilatore_atti import get_modello

            model = dict(get_modello(model_code) or {})
        except Exception:
            model = {}
    if not rendered_text:
        rendered = render_template_act(model_code, payload)
        if not rendered.ok:
            return CreatedDocumentResult(ok=False, errors=rendered.warnings, message="Non ho potuto renderizzare la bozza.")
        rendered_text = rendered.text
    if final_state == "working_draft":
        rendered_text = (
            "DA REVISIONARE - bozza di lavoro generata con controlli normativi in stato di avviso.\n\n"
            + rendered_text
        )
    title = clean_spaces((payload or {}).get("title") or model.get("name") or model_code or "Atto")
    filename_hint = clean_spaces((payload or {}).get("_editor_filename_hint"))
    filename = _safe_editor_filename(filename_hint or title, model_code)
    if document_writer is not None:
        try:
            result = document_writer(
                model_code=model_code,
                payload=payload,
                fascicolo_id=case_id,
                user_id=clean_spaces(user_id),
                rendered_text=rendered_text,
                filename=filename,
                title=title,
            )
            if isinstance(result, CreatedDocumentResult):
                return result
            result_dict = dict(result or {})
            editor_url = clean_spaces(result_dict.get("editor_url") or result_dict.get("open_url"))
            if compliance is not None:
                audit_payload = build_template_generation_audit(
                    event_type="template_atti.document_created",
                    model_code=model_code,
                    compliance=compliance,
                    user_id=clean_spaces(user_id),
                    tenant_id=clean_spaces(tenant_id),
                    fascicolo_id=case_id,
                    cliente_id=clean_spaces(cliente_id or (payload or {}).get("id_cliente")),
                    document_id=clean_spaces(result_dict.get("document_id")),
                    final_state=final_state,
                )
            return CreatedDocumentResult(
                ok=bool(result_dict.get("ok", True)),
                document_id=clean_spaces(result_dict.get("document_id")),
                open_url=editor_url,
                editor_url=editor_url,
                filename=clean_spaces(result_dict.get("filename") or filename),
                message=clean_spaces(result_dict.get("message")) or "Bozza creata nell'editor.",
                errors=list(result_dict.get("errors") or []),
                created_as=final_state,
                compliance_state=getattr(compliance, "overall_state", "") if compliance is not None else "",
                compliance=compliance.to_dict() if compliance is not None else {},
                audit=audit_payload,
            )
        except Exception as exc:
            return CreatedDocumentResult(ok=False, errors=[str(exc)], message="Creazione bozza non riuscita.")
    try:
        if fascicoli_repo is None:
            from web.helpers import get_fascicoli

            fascicoli_repo = get_fascicoli()
        if encrypt_func is None:
            from web.services.document_crypto import encrypt_doc

            encrypt_func = encrypt_doc
        from pct.fascicoli import TipoDocumento
    except Exception as exc:
        return CreatedDocumentResult(ok=False, errors=[str(exc)], message="Servizi editor non disponibili.")

    editor_html = (editor_html_builder or _to_editor_html)(rendered_text)
    try:
        from pct.legal_layout_profiles import css_for_stamp_repeated
        from pct.studio_timbro import StudioTimbro

        stamp_payload = (payload or {}).get("_studio_timbro") if isinstance(payload, dict) else None
        stamp = StudioTimbro.from_payload(stamp_payload) if isinstance(stamp_payload, dict) else None
        if stamp and stamp.enabled:
            css = css_for_stamp_repeated(stamp)
            print_css = (
                "<style data-iusentra-studio-timbro=\"true\">"
                f"{css}"
                "@media print{.iusentra-studio-timbro{position:fixed;top:18mm;left:18mm;width:82mm;z-index:1;}}"
                "</style>"
            )
            if "data-iusentra-studio-timbro=\"true\"" not in editor_html:
                editor_html = print_css + editor_html
    except Exception:
        pass
    try:
        from pct.editor import html_to_docx
        from lxml import html as document_html

        # Usa lo stesso writer dell'editor: il file archiviato è un vero DOCX,
        # con il layout e gli stili della bozza, non HTML con estensione Word.
        fragment = document_html.fragment_fromstring(editor_html, create_parent="div")
        # Le regole CSS di stampa non sono contenuto dell'atto. Gli stili dei
        # singoli elementi restano invece disponibili al writer condiviso.
        for technical in fragment.xpath(".//style | .//script"):
            technical.drop_tree()
        word_html = document_html.tostring(fragment, encoding="unicode")
        document_bytes = html_to_docx(word_html, titolo=title)
        documento = fascicoli_repo.aggiungi_documento(
            case_id,
            filename,
            TipoDocumento.ATTO_GIUDIZIARIO,
            encrypt_func(document_bytes),
            note=f"Bozza creata da Template Atti: {title}",
            tags=["template-atti", "bozza-editor", clean_spaces(model_code).lower()],
            caricato_da=clean_spaces(user_id),
            fonte_documento="TEMPLATE_ATTI_COMPILATORE",
            nome_originale=filename,
        )
    except Exception as exc:
        return CreatedDocumentResult(ok=False, errors=[str(exc)], message="Scrittura nel fascicolo non riuscita.")

    document_id = clean_spaces(getattr(documento, "id", ""))
    open_url = f"/fascicoli/{case_id}/documenti/{document_id}/editor"
    if compliance is not None:
        audit_payload = build_template_generation_audit(
            event_type="template_atti.document_created",
            model_code=model_code,
            compliance=compliance,
            user_id=clean_spaces(user_id),
            tenant_id=clean_spaces(tenant_id),
            fascicolo_id=case_id,
            cliente_id=clean_spaces(cliente_id or (payload or {}).get("id_cliente")),
            document_id=document_id,
            final_state=final_state,
        )
    if audit_callback is not None:
        try:
            audit_callback(
                "template_atti.compilazione.importa_editor",
                "fascicolo",
                case_id,
                f"modello={model_code}; documento={document_id}; stato={final_state}; audit={audit_payload}",
            )
        except Exception:
            pass
    return CreatedDocumentResult(
        ok=True,
        document_id=document_id,
        open_url=open_url,
        editor_url=open_url,
        filename=clean_spaces(getattr(documento, "nome", "")) or filename,
        message="Bozza creata nell'editor professionale.",
        created_as=final_state,
        compliance_state=getattr(compliance, "overall_state", "") if compliance is not None else "",
        compliance=compliance.to_dict() if compliance is not None else {},
        audit=audit_payload,
    )


def _is_explicit_editor_creation(query: str, metadata: dict[str, Any]) -> bool:
    text = normalize_text(query)
    if metadata.get("confirmed_action") in {"create_editor_draft", "create_final_draft", "create_working_draft"} or metadata.get("confirm_create_editor_draft") is True:
        return True
    return any(
        phrase in text
        for phrase in (
            "crea ora la bozza nell editor",
            "crea la bozza nell editor",
            "crea bozza nell editor",
            "genera ora nell editor",
        )
    )


def _is_lookup_only(query: str) -> bool:
    text = normalize_text(query)
    return any(token in text for token in ("quali atti", "mostrami template", "mostra template", "elenco template", "posso creare")) and not any(
        token in text for token in ("crea bozza", "compila", "prepara atto")
    )


def _field_names(rows: list[dict[str, Any]], *, limit: int = 12) -> list[str]:
    names: list[str] = []
    for row in rows[:limit]:
        label = clean_spaces(row.get("label") or row.get("name"))
        if label:
            names.append(label)
    return names


def _action(
    action_id: str,
    label: str,
    kind: str,
    *,
    href: str = "",
    endpoint: str = "",
    method: str = "GET",
    requires_confirmation: bool = False,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": action_id,
        "label": label,
        "kind": kind,
        "href": href,
        "endpoint": endpoint,
        "method": method,
        "requires_confirmation": requires_confirmation,
        "payload": dict(payload or {}),
    }


def build_template_actions(
    *,
    template: TemplateMatch,
    act_context: ActContext,
    prefill: PrefillResult | None,
    created: CreatedDocumentResult | None = None,
    explicit_create: bool = False,
    compliance: Any = None,
) -> list[dict[str, Any]]:
    metadata = dict(template.metadata or {})
    code = clean_spaces(template.model_code or metadata.get("model_code"))
    payload = dict((prefill.payload if prefill else {}) or {})
    if act_context.client_id:
        payload.setdefault("id_cliente", act_context.client_id)
    if act_context.fascicolo_id:
        payload.setdefault("id_fascicolo", act_context.fascicolo_id)
        payload.setdefault("case_id", act_context.fascicolo_id)
    query = []
    if act_context.client_id:
        query.append(f"id_cliente={act_context.client_id}")
    if act_context.fascicolo_id:
        query.append(f"id_fascicolo={act_context.fascicolo_id}")
    suffix = ("?" + "&".join(query)) if query else ""
    actions = [
        _action("open_template_catalog", "Apri catalogo", "open", href=metadata.get("catalog_url") or f"/template-atti/catalogo?scheda={code}"),
        _action("open_template_compiler", "Apri compilatore", "open", href=(metadata.get("compile_url") or f"/template-atti/compila/{code}") + suffix),
    ]
    if (re.fullmatch(r"[a-z0-9_]{1,60}", code, re.I) and prefill and act_context.cliente
            and act_context.client_id and not act_context.forbidden):
        parametri = {"id_cliente": act_context.client_id}
        if act_context.fascicolo_id:
            parametri["id_fascicolo"] = act_context.fascicolo_id
        titolo_download = "Scarica bozza RTF della procura" if code == "CIV_PROC_001" else "Scarica bozza RTF"
        actions.append(_action(
            "download_bozza_rtf", titolo_download, "download",
            href=f"/template-atti/compila/{code}/bozza-rtf?{urlencode(parametri)}",
        ))
        if act_context.fascicolo_id:
            comando = (f"Salva la bozza di procura nel fascicolo id {act_context.fascicolo_id}"
                       if code == "CIV_PROC_001"
                       else f"Salva la bozza del modello {code} nel fascicolo id {act_context.fascicolo_id}")
            actions.append({
                "id": "save_template_in_case", "label": "Salva bozza nel fascicolo",
                "prompt": f"{comando} per il cliente id {act_context.client_id}",
            })
    if prefill and prefill.missing_fields:
        if (act_context.client_id and act_context.cliente and not act_context.forbidden
                and any(campo["name"] == "_client_representative" for campo in prefill.missing_fields)):
            if _scope_allows(act_context.permissions_scope, "clienti.scrivi"):
                actions.append(_action(
                    "complete_company_representative", "Completa il rappresentante in anagrafica", "open",
                    href=f"/clienti/{quote(act_context.client_id, safe='')}/modifica",
                ))
            riferimento = f"per il cliente id {act_context.client_id}"
            if act_context.fascicolo_id:
                riferimento += f" nel fascicolo id {act_context.fascicolo_id}"
            actions.append({
                "id": "refresh_draft_from_client", "label": "Aggiorna l’anteprima dall’anagrafica",
                "prompt": f"Genera l’atto modello {code} {riferimento}",
            })
        actions.append(
            _action(
                "complete_missing_fields",
                "Completa dati mancanti",
                "open",
                href=(metadata.get("compile_url") or f"/template-atti/compila/{code}") + (suffix + ("&" if suffix else "?") + "intent=complete_missing"),
            )
        )
    if act_context.fascicolo_id:
        actions.append(_action("open_case", "Apri fascicolo", "open", href=f"/fascicoli/{act_context.fascicolo_id}"))
    if act_context.client_id:
        actions.append(_action("open_client", "Apri cliente", "open", href=f"/clienti/{act_context.client_id}"))
    compliance_state = clean_spaces(getattr(compliance, "overall_state", "") if compliance is not None else "")
    can_final = bool(compliance is not None and getattr(compliance, "can_generate_final_draft", False))
    can_working = bool(compliance is not None and getattr(compliance, "can_generate_working_draft", False))
    if code and act_context.fascicolo_id and can_working:
        actions.append(
            _action(
                "create_working_draft" if compliance_state == "warning" else "create_final_draft",
                "Crea bozza da revisionare" if compliance_state == "warning" else "Crea bozza finale nell'editor",
                "mutation",
                endpoint=f"/template-atti/compila/{code}",
                method="POST",
                requires_confirmation=not explicit_create or compliance_state == "warning",
                payload={
                    **payload,
                    "requested_draft": "working_draft" if compliance_state == "warning" else "final_draft",
                    "confirmed_warning": "1" if explicit_create and compliance_state == "warning" else "",
                },
            )
        )
    if code and act_context.fascicolo_id and not can_final and compliance_state == "block":
        actions.append(
            _action(
                "complete_blocking_checks",
                "Completa controlli bloccanti",
                "open",
                href=(metadata.get("compile_url") or f"/template-atti/compila/{code}") + (suffix + ("&" if suffix else "?") + "intent=complete_missing"),
            )
        )
    if created and created.ok and (created.editor_url or created.open_url):
        actions.append(_action("open_created_document", "Apri documento creato", "open", href=created.editor_url or created.open_url))
    return actions


def _azioni_varianti(template: TemplateMatch, act_context: ActContext | None = None) -> list[dict[str, Any]]:
    from pct.template_atti_compiler_bindings import compiler_alias_specs, catalog_core_compiler_alias_specs
    from pct.compilatore_atti import get_modello

    parametri = {}
    if act_context and not act_context.forbidden:
        if act_context.cliente and act_context.client_id:
            parametri["id_cliente"] = act_context.client_id
        if act_context.fascicolo and act_context.fascicolo_id:
            parametri["id_fascicolo"] = act_context.fascicolo_id
    suffisso = "?" + urlencode(parametri) if parametri else ""

    bindings = compiler_alias_specs() + catalog_core_compiler_alias_specs()
    binding = next((b for b in bindings if b["compiler_code"] == template.model_code), None)
    base = binding["base_code"] if binding else template.model_code
    prima_parola = normalize_text(template.name).split()[0] if template.name else ""
    risultati, visti = [], set()
    if template.ambiguous:
        for option in template.options:
            code = clean_spaces(option.get("model_code"))
            if code in visti or get_modello(code) is None:
                continue
            title = clean_spaces(option.get("name")) or code
            if sum(normalize_text(row.get("name")) == normalize_text(title) for row in template.options) > 1:
                area = clean_spaces(option.get("area"))
                if area:
                    title += " — " + area.capitalize()
            visti.add(code)
            risultati.append(_action("choose_model_" + code, title, "open", href="/template-atti/compila/" + code + suffisso))
    if template.ambiguous:
        return risultati[:6]
    base_model = get_modello(base) or {}
    generic_base = bool({"generico", "generica", "generici", "generiche"}.intersection(normalize_text(base_model.get("name")).split()))
    specific_generic_model = generic_base and template.model_code != base
    selected_name = " ".join(word for word in normalize_text(template.name).split() if word not in _PAROLE_FUNZIONALI_NOME)
    candidates = []
    for voce in bindings:
        code, title = voce["compiler_code"], voce["title"]
        if voce["base_code"] != base or code in visti or not normalize_text(title).startswith(prima_parola + " "):
            continue
        name = " ".join(word for word in normalize_text(title).split() if word not in _PAROLE_FUNZIONALI_NOME)
        if specific_generic_model and name != selected_name:
            continue
        model = get_modello(code)
        if model is not None:
            candidates.append((voce, model))
    if specific_generic_model:
        catalog_candidates = [(voce, model) for voce, model in candidates if model.get("catalog_template_alias")]
        candidates = catalog_candidates or candidates
    for voce, _model in candidates:
        code, title = voce["compiler_code"], voce["title"]
        if code in visti:
            continue
        visti.add(code)
        risultati.append(_action("choose_model_" + code, title, "open", href="/template-atti/compila/" + code + suffisso))
        if len(risultati) >= 6:
            break
    return risultati[:6]


def _source_rows(template: TemplateMatch, act_context: ActContext) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if template.found:
        meta = dict(template.metadata or {})
        rows.append(
            {
                "id": template.model_code,
                "title": template.name,
                "excerpt": "Modello reale del catalogo atti IUSENTRA.",
                "url": meta.get("source_url") or meta.get("compile_url") or "",
                "authority": "iusentra_template_atti",
                "verified_reference": True,
                "trust_class": "B",
            }
        )
    for source in act_context.sources:
        rows.append(
            {
                "id": source.get("id"),
                "title": source.get("title"),
                "excerpt": "Dato interno dello studio.",
                "url": source.get("href"),
                "authority": "iusentra_studio_db",
                "verified_reference": True,
                "trust_class": "B",
            }
        )
    return rows


def build_template_message_blocks(
    *,
    template: TemplateMatch,
    act_context: ActContext,
    prefill: PrefillResult | None,
    validation: ValidationResult | None,
    actions: list[dict[str, Any]],
    source_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if template.found:
        blocks.append(
            {
                "type": "template_act_card",
                "title": template.name,
                "subtitle": "Modello del catalogo atti",
                "url": template.metadata.get("source_url") or template.metadata.get("compile_url"),
                "fields": [
                    {"label": "Area", "value": template.area},
                    {"label": "Precompilabile", "value": "Sì" if template.metadata.get("prefill_capable") else "No"},
                    {"label": "Dati ancora da completare", "value": len(prefill.missing_fields)} if prefill else {"label": "Passo successivo", "value": "Seleziona cliente e fascicolo"},
                ],
            }
        )
    if act_context.cliente:
        blocks.append(
            {
                "type": "client_card",
                "title": _label(act_context.cliente),
                "subtitle": "Cliente risolto dai dati studio",
                "url": f"/clienti/{act_context.client_id}" if act_context.client_id else "",
            }
        )
    if act_context.fascicolo:
        blocks.append(
            {
                "type": "case_card",
                "title": _label(act_context.fascicolo),
                "subtitle": clean_spaces(_value(act_context.fascicolo, "rg_completo", "numero_rg", "oggetto")),
                "url": f"/fascicoli/{act_context.fascicolo_id}" if act_context.fascicolo_id else "",
                "fields": [{"label": "Controparte", "value": clean_spaces(_value(act_context.fascicolo, "controparte"))}],
            }
        )
    for party in act_context.parti[:3]:
        if _label(party):
            blocks.append(
                {
                    "type": "party_card",
                    "title": _label(party),
                    "subtitle": clean_spaces(getattr(_value(party, "ruolo", "tipo"), "value", _value(party, "ruolo", "tipo"))).split(".")[-1].replace("_", " ").capitalize() or "Parte collegata",
                }
            )
    missing_labels = _field_names(prefill.missing_fields if prefill else [], limit=14)
    if validation and validation.errors:
        missing_labels.extend([clean_spaces(message) for message in validation.errors.values()])
    missing_labels.extend(act_context.missing)
    if missing_labels:
        blocks.append({"type": "missing_fields_card", "title": "Dati mancanti", "items": missing_labels[:16]})
    if source_rows:
        blocks.append({"type": "source_card", "title": "Dati utilizzati e catalogo", "items": source_rows})
    if actions:
        blocks.append({"type": "actions", "title": "Azioni operative", "items": actions})
    return blocks


def run_template_act_workflow(request: Any, context: dict[str, Any], evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    metadata = dict(getattr(request, "metadata", {}) or {})
    active_context = metadata.get("active_context") if isinstance(metadata.get("active_context"), dict) else {}
    if not active_context and isinstance(metadata.get("lex_active_context"), dict):
        active_context = metadata.get("lex_active_context")
    query = clean_spaces(getattr(request, "query", ""))
    template_context = {**metadata, "active_context": active_context}
    template = resolve_template_for_query(query, template_context)
    items = list((evidence or {}).get("items") or [])
    template_items = [item for item in items if clean_spaces(getattr(item, "source_type", "")).lower() == "template_atto"]
    selected_item = next((item for item in template_items
                          if clean_spaces((getattr(item, "metadata", {}) or {}).get("model_code") or getattr(item, "source_id", "")) == template.model_code), None)
    if (selected_item is None and not template.found and template_items
            and template.reason != _CODICE_MODELLO_SCONOSCIUTO):
        selected_item = template_items[0]
    if selected_item is not None:
        item = selected_item
        item_meta = dict(getattr(item, "metadata", {}) or {})
        template = TemplateMatch(
            model_code=clean_spaces(item_meta.get("model_code") or getattr(item, "source_id", "")),
            name=clean_spaces(item_meta.get("name") or getattr(item, "title", "")),
            area=clean_spaces(item_meta.get("area")),
            score=float(getattr(item, "score", 0.0) or 0.0),
            found=True,
            ambiguous=template.ambiguous,
            reason=template.reason,
            options=template.options,
            metadata=item_meta,
        )
    comando_originale, _ = _separa_pagina_opzioni(query)
    explicit_create = query == comando_originale and _is_explicit_editor_creation(query, metadata)
    lookup_only = _is_lookup_only(query)
    case_id = clean_spaces(
        getattr(request, "fascicolo_id", "")
        or active_context.get("case_id")
        or active_context.get("caseId")
        or active_context.get("linked_case_id")
        or active_context.get("linkedCaseId")
    )
    client_id = clean_spaces(
        active_context.get("client_id")
        or active_context.get("clientId")
        or active_context.get("linked_client_id")
        or active_context.get("linkedClientId")
    )
    permissions_scope = active_context.get("permissions_scope") or active_context.get("permissionsScope") or metadata.get("permissionsScope")
    if not isinstance(permissions_scope, list):
        permissions_scope = []
    act_context = resolve_act_context(
        clean_spaces(getattr(request, "tenant_id", "")),
        clean_spaces(getattr(request, "user_id", "")),
        client_id,
        case_id,
        query,
        context=context,
        permissions_scope=permissions_scope,
    )
    prefill: PrefillResult | None = None
    validation: ValidationResult | None = None
    created: CreatedDocumentResult | None = None
    compliance: Any = None
    riferimento_cliente, riferimento_fascicolo = riferimenti_anagrafici_atto(query)
    prefill_da_anagrafica = bool(riferimento_cliente and not riferimento_fascicolo)
    procura_senza_fascicolo = bool(
        template.model_code == "CIV_PROC_001" and prefill_da_anagrafica and act_context.case_options
        and not act_context.fascicolo and not act_context.fascicolo_id
    )
    if (template.found and not lookup_only and not act_context.forbidden and not act_context.client_options
            and (not act_context.case_options or procura_senza_fascicolo) and act_context.cliente
            and (act_context.fascicolo or prefill_da_anagrafica) and not template.ambiguous):
        parti = [] if procura_senza_fascicolo else act_context.parti_ruoli or act_context.parti
        prefill = build_prefill(
            template.model_code, act_context.fascicolo, act_context.cliente, act_context.utente, act_context.config, parti,
        )
        manual_payload = metadata.get("template_payload") if isinstance(metadata.get("template_payload"), dict) else {}
        if manual_payload and not procura_senza_fascicolo:
            prefill.payload.update(manual_payload)
            refreshed_missing = []
            for row in prefill.missing_fields:
                if _is_empty(prefill.payload.get(row.get("name"))):
                    refreshed_missing.append(row)
            prefill.missing_fields = refreshed_missing
        validation = validate_template_payload(template.model_code, prefill.payload)
        try:
            from pct.template_normative_compliance import analyze_template_compliance

            compliance = analyze_template_compliance(
                template.model_code,
                prefill.payload,
                template_name=template.name,
                fascicolo=act_context.fascicolo,
                cliente=act_context.cliente,
                documents=act_context.documents,
                studio_timbro_payload=prefill.payload.get("_studio_timbro") if isinstance(prefill.payload, dict) else None,
            )
        except Exception:
            compliance = None
        if explicit_create and act_context.fascicolo_id and validation.ok:
            writer = context.get("template_act_document_writer")
            requested_draft = "working_draft" if metadata.get("confirmed_warning") or metadata.get("confirm_create_working_draft") else "final_draft"
            created = create_editor_draft(
                template.model_code,
                prefill.payload,
                act_context.fascicolo_id,
                act_context.user_id,
                document_writer=writer if callable(writer) else None,
                compliance_result=compliance,
                requested_draft=requested_draft,
                confirmed_warning=bool(metadata.get("confirmed_warning") or metadata.get("confirm_create_working_draft")),
                tenant_id=act_context.tenant_id,
                cliente_id=act_context.client_id,
            )
    elif template.found:
        validation = ValidationResult(ok=False, errors={}, missing_fields=list(act_context.missing), warnings=[])
    actions = build_template_actions(
        template=template,
        act_context=act_context,
        prefill=prefill,
        created=created,
        explicit_create=explicit_create,
        compliance=compliance,
    ) if template.found else []
    varianti = _azioni_varianti(template, act_context) if template.found and not act_context.forbidden else []
    source_rows = _source_rows(template, act_context)
    blocks = build_template_message_blocks(
        template=template,
        act_context=act_context,
        prefill=prefill,
        validation=validation,
        actions=actions,
        source_rows=source_rows,
    )

    if len(varianti) > 1 or (varianti and varianti[0]["href"].partition("?")[0] != "/template-atti/compila/" + template.model_code):
        blocks.insert(0, {"type":"actions", "title":"Scegli il modello da produrre", "items":varianti})
    if not template.found:
        motivo = (
            _CODICE_MODELLO_SCONOSCIUTO if template.reason == _CODICE_MODELLO_SCONOSCIUTO
            else "Non ho trovato un modello reale del catalogo atti compatibile con la richiesta."
        )
        answer = (
            f"{motivo} "
            "Non genero un atto libero: apri il catalogo o indica il modello da usare."
        )
        confidence = 0.34
        answer_mode = "needs_review"
    elif lookup_only:
        options = template.options or [template.to_dict()]
        lines = ["Ho cercato nel catalogo atti. Modelli pertinenti:"]
        for option in options[:5]:
            lines.append(f"- {option.get('model_code')}: {option.get('name')}")
        lines.append("Nessuna bozza è stata creata.")
        answer = "\n".join(lines)
        confidence = 0.82
        answer_mode = "lookup"
    elif act_context.forbidden:
        answer = "Non posso usare il fascicolo o il cliente collegato con i permessi disponibili. Non creo alcuna bozza."
        confidence = 0.2
        answer_mode = "needs_review"
    elif template.ambiguous:
        answer = ("Ho trovato più modelli pertinenti. Scegli quello da produrre fra le alternative proposte; "
                  "poi collegheremo cliente e fascicolo e completeremo soltanto i dati mancanti. Nessuna bozza è stata creata.")
        confidence = 0.5
        answer_mode = "needs_review"
    elif act_context.client_options or act_context.case_options:
        alternative = act_context.client_options or act_context.case_options
        choices, pagina, pagine = act_context.pagina_opzioni(alternative)
        lines = ["Ho trovato più dati compatibili e non scelgo al posto tuo."]
        base = f"Genera l’atto modello {template.model_code} per il cliente id"
        scelte = []
        for option in choices:
            identificativo = option["id"]
            etichetta = option["label"]
            lines.append(f"- {etichetta}")
            if not identificativo:
                continue
            if act_context.client_options:
                prompt = f"{base} {identificativo}"
                if riferimento_fascicolo:
                    prompt += f" nel fascicolo {riferimento_fascicolo}"
            else:
                prompt = f"{base} {act_context.client_id} nel fascicolo id {identificativo}"
            if act_context.client_options or act_context.client_id:
                scelte.append({"label": f"{etichetta} · ID {identificativo}", "prompt": prompt})
        if pagine > 1:
            lines.insert(1, f"Alternative {len(alternative)}. Pagina {pagina} di {pagine}.")
            for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
                if 1 <= numero <= pagine:
                    scelte.append({"label": etichetta, "prompt": f"{comando_originale}; pagina alternative {numero}"})
        if scelte:
            blocco_scelte = {
                "type": "actions",
                "title": "Scegli il cliente" if act_context.client_options else "Scegli il fascicolo",
                "items": scelte,
            }
            blocks.insert(1, blocco_scelte)
        if procura_senza_fascicolo and prefill is not None:
            lines.append("Ho precompilato i dati anagrafici del cliente. Scegli il fascicolo per completare la procura.")
        else:
            lines.append("Scegli il cliente o il fascicolo corretto prima della precompilazione.")
        answer = "\n".join(lines)
        confidence = 0.58
        answer_mode = "needs_review"
    elif prefill is not None and prefill_da_anagrafica and not act_context.fascicolo:
        missing_labels = _field_names(prefill.missing_fields, limit=8)
        lines = [
            f"Ho precompilato i campi anagrafici di {_label(act_context.cliente)} nel modello {template.name} ({template.model_code}).",
            "Quale fascicolo o procedimento vuoi collegare? Puoi completare i dati della controversia nel compilatore.",
            "Nessuna bozza è stata creata.",
        ]
        if missing_labels:
            lines.append("Campi da completare: " + ", ".join(missing_labels) + ".")
        answer = "\n".join(lines)
        confidence = 0.7
        answer_mode = "needs_review"
    elif not act_context.cliente or not act_context.fascicolo:
        if not act_context.cliente and riferimento_cliente:
            answer = ("Non ho trovato un cliente visibile in anagrafica con i riferimenti indicati. "
                      "Controlla il nominativo oppure indica il codice fiscale, la partita IVA o l’ID del cliente. "
                      "Nessuna bozza è stata creata.")
        elif not act_context.cliente:
            answer = (f"Posso aiutarti a preparare {template.name.lower()}. Per quale cliente la vuoi preparare? "
                      "Seleziona il cliente e il fascicolo nella redazione guidata: recupererò i dati già presenti "
                      "e ti chiederò soltanto quelli mancanti. Nessuna bozza è stata creata.")
        elif riferimento_fascicolo:
            answer = (f"Non ho trovato un fascicolo visibile di {_label(act_context.cliente)} che corrisponda "
                      "ai riferimenti indicati. Controlla il numero, l’anno e l’ufficio giudiziario.")
        else:
            answer = (f"Posso preparare {template.name.lower()} per {_label(act_context.cliente)}. "
                      "Quale fascicolo o procedimento vuoi collegare? Dopo la selezione recupererò i dati "
                      "già presenti, senza inventare quelli mancanti. Nessuna bozza è stata creata.")
        actions.insert(0, _action("select_drafting_context", "Scegli cliente e fascicolo", "open", href="/redazione-atti"))
        confidence = 0.5
        answer_mode = "needs_review"
    else:
        filled_count = len(prefill.filled_fields if prefill else [])
        missing_labels = _field_names(prefill.missing_fields if prefill else [], limit=8)
        missing_labels.extend(act_context.missing)
        compliance_state = clean_spaces(getattr(compliance, "overall_state", "") if compliance is not None else "")
        reliability = getattr(getattr(compliance, "reliability_score", None), "value", 0.0) if compliance is not None else 0.0
        counterparty = clean_spaces(_value(act_context.fascicolo, "controparte"))
        lines = [
            f"Template individuato: {template.name} ({template.model_code}).",
            f"Cliente: {_label(act_context.cliente) or 'da indicare'}.",
            f"Fascicolo: {_label(act_context.fascicolo) or 'da indicare'}.",
            f"Controparte: {counterparty or 'da indicare'}.",
            f"Dati precompilati: {filled_count}.",
        ]
        if compliance_state:
            lines.append(f"Conformità: {compliance_state}, affidabilità {float(reliability or 0.0):.2f}.")
        else:
            lines.append("Conformità: controllo normativo non disponibile, nessuna creazione automatica ammessa.")
        if missing_labels:
            lines.append("Dati mancanti: " + ", ".join(missing_labels[:10]) + ".")
        else:
            lines.append("Controlli: i campi obbligatori risultano compilati.")
        if created and created.ok:
            lines.append("Bozza creata nell'editor professionale.")
        elif created and not created.ok:
            lines.append(created.message or "La creazione è stata fermata dal gate di conformità.")
        elif compliance_state == "block":
            lines.append("Nessuna bozza finale è stata creata: il gate bloccante richiede correzioni.")
        elif compliance_state == "warning":
            lines.append("Nessuna bozza è stata creata senza conferma della bozza di lavoro da revisionare.")
        else:
            lines.append("Nessuna bozza è stata creata senza conferma esplicita.")
        if compliance is not None and getattr(compliance, "normative_references", None):
            refs = [ref.title for ref in compliance.normative_references[:3]]
            lines.append("Riferimenti applicati: " + ", ".join(refs) + ".")
        lines.append("Fonti: catalogo atti IUSENTRA, dati interni dello studio e fonti ufficiali verificate o marcate come da verificare.")
        answer = "\n".join(lines)
        confidence = float(reliability or (0.78 if missing_labels else 0.88))
        answer_mode = "grounded" if not missing_labels else "needs_review"

    if (prefill is not None and template.model_code == "CIV_PROC_001"
            and (riferimento_cliente or (act_context.fascicolo and procura_del_fascicolo(query)))
            and not (created and created.ok)):
        dati_anteprima = dict(prefill.payload)
        if not act_context.fascicolo and dati_anteprima.get("subject") == template.name:
            dati_anteprima["subject"] = ""
        anteprima = render_template_act(template.model_code, dati_anteprima)
        if anteprima.ok and anteprima.text:
            titolo = "Anteprima della procura da verificare" if validation and validation.ok else "Anteprima della procura da completare"
            answer = f"{answer}\n\n**{titolo}**\n\n{anteprima.text}"

    deadline_result = {}
    if (prefill is not None and act_context.fascicolo and not lookup_only
            and not act_context.forbidden and not act_context.client_options and not act_context.case_options):
        from pct.template_atti_lex_deadlines import completa_scadenze

        answer, deadline_result = completa_scadenze(
            answer, template.model_code, prefill.payload, _as_object(act_context.fascicolo), messaggio=query,
        )
        if deadline_result and (deadline_result["stato"] != "calcolato"
                                or any(s["verifica_avvocato"] for s in deadline_result["scadenze"])):
            answer_mode = "needs_review"
            confidence = min(confidence, 0.55)

    return {
        "answer": answer,
        "calculated_deadlines": deadline_result,
        "template": template.to_dict(),
        "act_context": act_context.to_dict(),
        "prefill": prefill.to_dict() if prefill else {},
        "validation": validation.to_dict() if validation else {},
        "compliance": compliance.to_dict() if compliance is not None else {},
        "created_document": created.to_dict() if created else {},
        "lex_actions": actions,
        "message_blocks": blocks,
        "source_rows": source_rows,
        "confidence": confidence,
        "answer_mode": answer_mode,
        "lookup_only": lookup_only,
        "explicit_create": explicit_create,
        "missing_fields": _field_names(prefill.missing_fields if prefill else [], limit=20) + list(act_context.missing),
        "evidence_sufficient": bool(template.found and not act_context.forbidden),
    }
