"""Resolver deterministico per la catalogazione documentale del fascicolo.

Il resolver non naviga in rete e non deduce una materia da prefissi storici:
usa il profilo semantico del fascicolo, metadati del canale e testo già estratto
nel repository SQL. Quando mancano prove sufficienti apre una revisione.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any

from pct.fascicoli import TipoDocumento
from pct.fascicolo_document_catalog import (
    EVIDENZE_SOLO_TITOLO_O_STRUTTURA,
    PREFISSO_EVIDENZA_INTESTAZIONE,
    PREFISSO_EVIDENZA_TITOLO,
    DocumentCatalogClassification,
    _verbale_con_sentenza_contestuale,
    classify_fascicolo_document,
    normalizza_ocr_titoli,
)
from pct.presidio_processuale_ruleset import presidio_rule_hits
from pct.template_atti_legal_sources import REGISTRY_VERSION, TEMPLATE_ATTI_LEGAL_SOURCES

from .catalog_context import enrich_official_context
from .catalog_fields import document_fields
from .catalog_identita_personale import documento_identita_dal_nome, documento_identita_personale
from .catalog_identity import structural_identity
from .catalog_sources import CATALOG_SOURCES, catalog_source_row, document_source_ids
from .catalog_titoli import identita_dal_titolo
from .models import (
    DocumentCatalogCandidate,
    DocumentCatalogEvidence,
    DocumentCatalogReview,
    new_id,
    utc_now,
)

# Incrementato quando cambia l'evidenza persistita: il refresh deve sostituire
# le prove automatiche precedenti senza toccare le correzioni manuali.
# v33 (10/11/2026): le regole del 01-06/11 non erano mai arrivate al catalogo salvato perché la versione era ferma
# alla v32; con la v33 il giro automatico ricataloga dai testi salvati, a lotti (catalogo_archivio_runtime).
RESOLVER_VERSION = "2026.11.30.catalogo-fascicolo.v40-registro-ricorsi"

# Triadi versionate nell'audit del 24/08/2026. I riferimenti ``snapshot:`` e
# ``browser:`` sono prove archiviate/manuali, mai chiamate HTTP dal runtime.
PROFILE_SOURCES: dict[str, tuple[str, ...]] = {
    "PST": ("catalog_pst_xsd", "catalog_agid_metadati"),
    "DOCUMENTALE": tuple(CATALOG_SOURCES),
    "CIV-PCT": ("normattiva_codice_civile", "normattiva_cpc", "pst_specifiche_tecniche_pct", "corte_cassazione_sentenzeweb"),
    "CIV-MON-CAU": ("normattiva_cpc", "cpc_procedimento_monitorio", "cpc_procedimenti_cautelari_uniformi", "pst_specifiche_tecniche_pct"),
    "CIV-ESE": ("normattiva_cpc", "pst_specifiche_tecniche_pct", "pst_portale_vendite_pubbliche_specifiche_concorsuali", "corte_cassazione_sentenzeweb"),
    "CIV-IMP": ("normattiva_cpc", "pst_specifiche_tecniche_pct", "corte_cassazione_sentenzeweb"),
    "CIV-NOT": ("normattiva_legge_53_1994_notifiche", "normattiva_dpr_68_2005_pec", "pst_dgsia_2024_art_27_attestazione_conformita", "normattiva_cad_art_48"),
    "CIV-PROC": ("normattiva_cpc", "normattiva_l_247_2012_ordinamento_forense", "cnf_codice_deontologico_forense", "pst_specifiche_tecniche_pct"),
    "CIV-GDP": ("normattiva_cpc", "normattiva_d_lgs_150_2011_riti", "pst_specifiche_tecniche_pct", "corte_cassazione_sentenzeweb"),
    "LOC": ("normattiva_legge_392_1978_locazioni", "normattiva_legge_431_1998_locazioni_abitative", "agenzia_entrate_rli_locazioni"),
    "RCD": ("normattiva_codice_civile", "normattiva_cpc", "normattiva_codice_strada_285_1992", "normattiva_codice_assicurazioni_209_2005", "normattiva_dl_132_2014_negoziazione"),
    "ADR": ("normattiva_d_lgs_28_2010_mediazione", "normattiva_dm_150_2023_mediazione", "giustizia_registro_mediazione_dm_150_2023", "normattiva_dl_132_2014_negoziazione"),
    "PAT": ("normattiva_cpa", "giustizia_amministrativa_pat", "giustizia_amministrativa_dpcs_2025_pat", "giustizia_amministrativa_ricerche_decisioni"),
    "CONC": ("normattiva_codice_crisi_14_2019", "normattiva_d_lgs_136_2024_correttivo_crisi", "pst_portale_vendite_pubbliche_specifiche_concorsuali", "snapshot:pvp-specifiche-2024-v1.2"),
    "BAN": ("normattiva_tub_385_1993", "abf_normativa", "bancaditalia_abf_disposizioni_2025", "browser:acf-normativa-2026"),
    "SOC": ("normattiva_codice_civile", "normattiva_tuf_58_1998", "snapshot:registro-imprese-bilanci-2026", "snapshot:registro-imprese-specifiche-2026"),
    "LAV": ("normattiva_l_300_1970_statuto_lavoratori", "normattiva_l_604_1966_licenziamenti", "inl_contestazione_licenziamento_gmo", "snapshot:inps-ricorso-previdenziale-2026"),
    "VGS": ("normattiva_codice_civile", "normattiva_cpc", "snapshot:vg-dm-2024", "snapshot:vg-specifiche-2023", "snapshot:successione-certificato-giustizia-2026"),
    "FAM": ("normattiva_codice_civile", "normattiva_cpc", "normattiva_d_lgs_149_2022_cartabia_civile", "corte_cassazione_sentenzeweb"),
    "PEN": ("normattiva_cpp", "normattiva_d_lgs_150_2022_cartabia_penale", "pst_pdp_penale", "pst_specifiche_penale_2024", "corte_cassazione_sentenzeweb"),
    "TRIB": ("normattiva_d_lgs_175_2024_tu_giustizia_tributaria", "normattiva_d_lgs_546_1992_tributario", "normattiva_dm_163_2013_ptt", "snapshot:ptt-specifiche-2015-gu", "snapshot:ptt-modifica-2017-gu", "snapshot:ptt-modifica-2023-gu", "snapshot:ptt-circolare-2019", "giustizia_tributaria_def_giurisprudenza"),
    "STD": ("normattiva_l_247_2012_ordinamento_forense", "cnf_codice_deontologico_forense", "normattiva_dm_55_2014_parametri_forensi", "snapshot:agid-gestione-documentale-2026"),
    "IPD": ("normattiva_cpi_30_2005", "uibm_deposito_telematico_proprieta_industriale", "normattiva_diritto_autore_633_1941", "snapshot:uibm-marchi-disegni-2026"),
    "IMM": ("normattiva_tu_immigrazione_286_1998", "normattiva_d_lgs_25_2008_protezione_internazionale", "interno_protezione_internazionale_commissioni", "snapshot:protezione-internazionale-guida-2024"),
    "PRI": ("normattiva_privacy_196_2003", "garante_gdpr", "snapshot:garante-privacy-regolamento-reclami-2019"),
    "STR": ("normattiva_codice_civile", "normattiva_d_lgs_28_2010_mediazione", "normattiva_dm_150_2023_mediazione", "cnf_codice_deontologico_forense"),
    "CON": ("normattiva_codice_consumo_206_2005", "agcom_conciliaweb", "agcom_delibera_203_18_conciliaweb", "snapshot:arera-tico-209-2016"),
}

# Le 47 righe sono la mappa completa area/branca/sottofamiglia del corpus
# effettivo da 708 modelli. Il confronto è semantico normalizzato ed esatto.
FAMILY_PROFILE_ROWS: tuple[tuple[str, str, str, str], ...] = (
    ("ADR", "ADR, mediazione, negoziazione, arbitrato", "Mediazione e arbitrato", "ADR"),
    ("Amministrativo", "Amministrativo", "Ricorsi, memorie e cautelare", "PAT"),
    ("Amministrativo", "Giustizia amministrativa", "Ricorsi e appelli", "PAT"),
    ("Civile", "Civile ordinario", "Introduttivi e difensivi", "CIV-PCT"),
    ("Civile", "Civile ordinario", "Introduttivi, difensivi e istanze", "CIV-PCT"),
    ("Civile", "Esecuzioni", "Precetti, pignoramenti e opposizioni", "CIV-ESE"),
    ("Civile", "Esecuzioni civili", "Espropriazione e opposizioni", "CIV-ESE"),
    ("Civile", "Impugnazioni", "Appello, cassazione e rimedi", "CIV-IMP"),
    ("Civile", "Impugnazioni civili", "Appelli, reclami e rimedi impugnatori", "CIV-IMP"),
    ("Civile", "Monitorio e cautelare", "Ricorsi d'urgenza, monitori e sfratti", "CIV-MON-CAU"),
    ("Civile", "Monitorio, cautelare e possessorio", "Ricorsi speciali", "CIV-MON-CAU"),
    ("Civile", "Notifiche e adempimenti", "UNEP, notifica in proprio e allegati", "CIV-NOT"),
    ("Civile", "Procure e deleghe", "Mandati e domiciliazioni", "CIV-PROC"),
    ("Civile", "UNEP e notificazioni", "Notifiche, depositi e fascicolo telematico", "CIV-NOT"),
    ("Crisi d'impresa e insolvenza", "Procedure concorsuali e crisi", "Concorsuale", "CONC"),
    ("Diritto amministrativo", "Amministrativo", "PAT e contenzioso amministrativo", "PAT"),
    ("Diritto bancario", "Bancario e finanziario", "Bancario e finanziario", "BAN"),
    ("Diritto civile", "Core civile", "Contenzioso ordinario", "CIV-PCT"),
    ("Diritto civile", "Giudice di Pace", "Giudice di Pace", "CIV-GDP"),
    ("Diritto civile", "Locazioni, condominio e immobili", "Locazioni, condominio e immobili", "LOC"),
    ("Diritto civile", "Procedimento monitorio", "Procedimento monitorio", "CIV-MON-CAU"),
    ("Diritto civile", "Recupero crediti e stragiudiziale", "Recupero crediti e diffide", "STR"),
    ("Diritto civile", "Responsabilità civile e danni", "Responsabilità civile", "RCD"),
    ("Diritto commerciale", "Commerciale e societario", "Societario", "SOC"),
    ("Diritto del lavoro", "Lavoro e previdenza", "Lavoro e previdenza", "LAV"),
    ("Diritto delle persone e successioni", "Volontaria giurisdizione e successioni", "Volontaria giurisdizione", "VGS"),
    ("Diritto di famiglia", "Famiglia, minori e persone", "Famiglia e minori", "FAM"),
    ("Diritto penale", "Penale", "Difesa penale e persona offesa", "PEN"),
    ("Diritto processuale civile", "Cautelari e urgenza", "Cautelari e urgenza", "CIV-MON-CAU"),
    ("Diritto processuale civile", "Esecuzioni", "Esecuzioni", "CIV-ESE"),
    ("Diritto tributario", "Tributario", "Contenzioso tributario", "TRIB"),
    ("Famiglia e Persone", "Famiglia e persone", "Separazione, divorzio e volontaria giurisdizione", "FAM"),
    ("Famiglia e Persone", "Famiglia, persone e volontaria giurisdizione", "Separazione, divorzio e tutele", "FAM"),
    ("Gestione studio", "Atti interni di studio", "Operatività interna", "STD"),
    ("IP, media e digitale", "Proprietà intellettuale e digitale", "Proprietà intellettuale e web", "IPD"),
    ("Immigrazione", "Immigrazione e cittadinanza", "Ricorsi, permessi e protezione", "IMM"),
    ("Lavoro e Previdenza", "Lavoro e previdenza", "Ricorsi e impugnazioni", "LAV"),
    ("Lavoro e Previdenza", "Lavoro e previdenza", "Ricorsi, memorie e previdenza", "LAV"),
    ("Penale", "Difesa penale", "Atti difensivi e richieste", "PEN"),
    ("Penale", "Penale", "Difesa, istanze e impugnazioni", "PEN"),
    ("Privacy e protezione dati", "Privacy e compliance", "GDPR e compliance", "PRI"),
    ("Societario", "Societario", "Pareri, contratti e contenzioso", "SOC"),
    ("Stragiudiziale", "Diffide e atti stragiudiziali", "Richieste, intimazioni e lettere", "STR"),
    ("Stragiudiziale", "Stragiudiziale", "Comunicazioni, accordi e pareri", "STR"),
    ("Tributario", "Contenzioso tributario", "Ricorso e difese", "TRIB"),
    ("Tributario", "Tributario", "Ricorsi, controdeduzioni e appelli", "TRIB"),
    ("Tutela del consumatore", "Consumatori e utenze", "Consumo e utenze", "CON"),
)


# L'oggetto di un messaggio PEC dice che cosa trasporta: il deposito
# telematico, la sua copia in chiaro o una notificazione in proprio.
_OGGETTI_MESSAGGIO = (
    (r"copia\s+non\s+crittografata\s+deposito\s+telematico", "Copia non crittografata del deposito telematico"),
    (r"deposito\s+telematico\s*:", "PEC di deposito telematico"),
    (r"notificazione\s+ai\s+sensi\s+della\s+legge\s+n\.?\s*53", "Notificazione a mezzo PEC (L. 53/1994)"),
)
# Comunicazione di cancelleria via PEC (art. 136 c.p.c.; art. 16, comma 4, D.L. 179/2012): l'oggetto è
# «COMUNICAZIONE <numero>/<anno>/<ruolo>» e il messaggio parte dal sistema della giustizia (giustiziacert.it),
# anche quando il gestore lo inoltra «per conto di» (revisione del 10/11/2026: 94 su 94 lette come «Messaggio PEC»).
_COMUNICAZIONE_CANCELLERIA = re.compile(r"\s*(?:posta\s+certificata:\s*)?comunicazione\s+\d+\s*/\s*\d{4}(?:\s*/\s*[a-z]+)?\b", re.I)
_MITTENTE_GIUSTIZIA = re.compile(r"(?im)^\s*(?:mittente|from|da)\s*:.*\bgiustiziacert\.it\b")
ETICHETTA_COMUNICAZIONE_CANCELLERIA = "Comunicazione di cancelleria"
ETICHETTA_COPIA_DEPOSITO = "Copia non crittografata del deposito telematico"
ETICHETTA_MESSAGGIO_DEPOSITO = "Messaggio di deposito telematico (busta PCT)"
PROVA_BUSTA_PCT = "Nel messaggio MIME concordano l’oggetto «Deposito telematico», il destinatario dell’ufficio giudiziario e l’allegato cifrato Atto.enc."


def _copia_in_chiaro_del_deposito(raw: str) -> bool:
    """La copia in chiaro che il redattore conserva non è la PEC inviata all'ufficio.

    Porta l'oggetto del deposito, ma non la data di invio, e contiene in chiaro DatiAtto.xml, che nella PEC vera
    sta dentro la busta Atto.enc cifrata per l'ufficio (D.M. 44/2011, art. 14; specifiche tecniche DGSIA).
    Revisione del 10/11/2026: 1.065 copie su 1.065 con queste caratteristiche, nessuna PEC inviata.
    """
    testa = raw[:1500]
    return not re.search(r"(?im)^\s*(?:data|date)\s*:", testa) and "[Allegato: DatiAtto.xml" in raw


def _busta_pct_allegata(raw: str) -> bool:
    """Riconosce l'invio da intestazioni e allegato, anche nell'indice MIME appiattito."""
    testa = raw[:1500]
    if testa.casefold().startswith("mime-version:"):
        oggetto = re.search(r"(?i)(?:^|\s)subject:\s*(?:posta certificata:\s*)?deposito telematico\s*:", testa)
        destinatario = re.search(r"(?i)(?:^|\s)to:\s*[^\r\n]{0,230}?@[^\s>]+\.giustiziacert\.it\b", testa)
    elif testa.casefold().startswith("oggetto:"):
        oggetto = re.match(r"(?i)oggetto:\s*(?:posta certificata:\s*)?deposito telematico\s*:", testa)
        destinatario = re.search(r"(?im)^destinatari?:\s*[^\r\n]{0,230}?@[^\s>]+\.giustiziacert\.it\b", testa)
    else:
        return False
    allegato = re.search(r"""(?i)\[allegato:\s*atto\.enc\b|\b(?:filename|name)\s*=\s*["']?atto\.enc\b""", raw[:12000])
    return bool(oggetto and destinatario and allegato)


def _etichetta_messaggio(raw: str, predefinita: str) -> str:
    """L'etichetta del messaggio letta dal suo oggetto, se ne dichiara la funzione."""
    if _busta_pct_allegata(raw):
        return ETICHETTA_MESSAGGIO_DEPOSITO
    oggetto = re.search(r"(?im)^\s*(?:oggetto|subject):\s*(.+)$", raw[:2500])
    if not oggetto:
        return predefinita
    testo = oggetto.group(1)
    if _COMUNICAZIONE_CANCELLERIA.match(testo) and _MITTENTE_GIUSTIZIA.search(raw[:1500]):
        return ETICHETTA_COMUNICAZIONE_CANCELLERIA
    for formula, etichetta in _OGGETTI_MESSAGGIO:
        if re.match(r"\s*(?:posta\s+certificata:\s*)?" + formula, testo, re.I):
            if etichetta == "PEC di deposito telematico" and _copia_in_chiaro_del_deposito(raw):
                return ETICHETTA_COPIA_DEPOSITO
            return etichetta
    return predefinita


def _messaggio(raw: str, predefinita: str) -> dict[str, str]:
    """Etichetta e sezione del messaggio: la notificazione in proprio e' una notifica."""
    etichetta = _etichetta_messaggio(raw, predefinita)
    return {"label": etichetta, "section": "notifiche" if etichetta.startswith("Notificazione") else "comunicazioni"}


def _fonte_messaggio(etichetta: str) -> str:
    if etichetta == ETICHETTA_COMUNICAZIONE_CANCELLERIA:
        return "normattiva_cpc_art_136_comunicazioni"
    if etichetta in {"PEC di deposito telematico", ETICHETTA_COPIA_DEPOSITO, ETICHETTA_MESSAGGIO_DEPOSITO}:
        return "normattiva_dm_44_2011_art_13_busta"
    return ""


def _con_fonte_messaggio(identita: ContentIdentity) -> ContentIdentity:
    """Il messaggio riconosciuto dall'oggetto porta la norma che lo definisce."""
    fonte = _fonte_messaggio(identita.classification.label)
    if identita.classification.label == ETICHETTA_MESSAGGIO_DEPOSITO:
        return replace(identita, fonte=fonte, excerpt=PROVA_BUSTA_PCT,
                       classification=replace(identita.classification, evidence=PROVA_BUSTA_PCT))
    return replace(identita, fonte=fonte) if fonte else identita


def _normalise(value: Any) -> str:
    raw = unicodedata.normalize("NFD", str(value or "").casefold())
    raw = "".join(char for char in raw if unicodedata.category(char) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", raw).strip()


FAMILY_PROFILE_BY_CONTEXT = {
    (_normalise(area), _normalise(branch), _normalise(subfamily)): profile
    for area, branch, subfamily, profile in FAMILY_PROFILE_ROWS
}
# I profili inferiti dal corpus non alterano la matrice dei modelli: la
# matrice resta il contratto completo delle 47 famiglie, mentre queste sono
# sottofamiglie documentali più specifiche, usate solo dopo due evidenze
# indipendenti nel fascicolo e mai al posto di dati strutturati dell'avvocato.
INFERRED_PROFILE_CONTEXT_ALIASES = {
    (
        _normalise("Diritto civile"),
        _normalise("Responsabilità civile e danni"),
        _normalise("Risarcimento danni da circolazione stradale"),
    ): "RCD",
}
_SOURCE_INDEX = {str(row.get("id") or ""): dict(row) for row in TEMPLATE_ATTI_LEGAL_SOURCES}


@dataclass(slots=True)
class CatalogResolution:
    profile_id: str | None
    legal_area: str
    legal_branch: str
    legal_subfamily: str
    jurisdiction: str
    rite: str
    proceeding_phase: str
    document_nature: str
    document_label: str
    document_section: str
    deposit_role: str
    deposit_candidate: bool
    confidence: int
    status: str
    source_state: str
    reason: str
    candidates: list[DocumentCatalogCandidate]
    evidence: list[DocumentCatalogEvidence]
    review: DocumentCatalogReview | None


# Identità strutturali di ripiego: valgono solo se nessun titolo dice di più.
_IDENTITA_STRUTTURALI_GENERICHE = frozenset({
    "Provvedimento dell’ufficio giudiziario",
    "Decreto dell’ufficio giudiziario",
    "Ordinanza dell’ufficio giudiziario",
    "Intimazione a comparire",
    "Intimazione a comparire con documentazione di notifica",
})


@dataclass(frozen=True, slots=True)
class ContentIdentity:
    """Identità forte ricavata dal documento, distinta dal presidio.

    L'estratto è deliberatamente breve: serve a rendere comprensibile la
    proposta nell'interfaccia, mentre il contenuto completo resta nel lettore
    interno tenant-aware.
    """

    classification: DocumentCatalogClassification
    excerpt: str
    # Fonte normativa dichiarata dalla regola d'identità, quando c'è.
    fonte: str = ""


def _unindexed_content_classification(current: DocumentCatalogClassification) -> DocumentCatalogClassification:
    """Non attribuisce natura o deposito dal solo nome del file.

    Il tipo storico resta consultabile, ma senza testo SQL il documento deve
    passare dalla revisione: il nome è un metadato, non una prova di contenuto.
    """

    return DocumentCatalogClassification(
        role="da_verificare",
        label="Contenuto da indicizzare",
        section="da-verificare",
        confidence=0,
        evidence="contenuto non disponibile nel repository SQL; il nome del file non è usato per catalogare",
        tipo_documento=current.tipo_documento,
        deposit_role="allegato",
        deposit_candidate=False,
    )


def _insufficient_content_classification(current: DocumentCatalogClassification) -> DocumentCatalogClassification:
    """Conserva il testo indicizzato, ma non trasforma il nome in una prova.

    Un PDF può contenere intestazione dell'ufficio o formule comuni senza
    rivelare la propria natura processuale. In quel caso la classificazione
    originata dal solo nome file non è un esito automatico utilizzabile né
    può renderlo candidato alla busta.
    """

    return DocumentCatalogClassification(
        role="da_verificare",
        label="Contenuto da verificare",
        section="da-verificare",
        confidence=50,
        evidence="testo indicizzato privo di riferimenti sufficienti; il nome del file non è usato per catalogare",
        tipo_documento=current.tipo_documento,
        deposit_role="fuori_busta",
        deposit_candidate=False,
    )


def _procedural_only_content_classification(current: DocumentCatalogClassification) -> DocumentCatalogClassification:
    """Blocca l'equivoco fra un presidio rilevato e il tipo del file.

    Il ruleset processuale può leggere una CTU, un rinvio o un riferimento a
    un rito nel corpo di qualsiasi atto. Senza una formula che identifichi il
    documento, quel segnale diventa una prova separata e il catalogo apre una
    revisione: non è lecito promuoverlo a natura documentale.
    """

    return DocumentCatalogClassification(
        role="da_verificare",
        label="Contenuto da verificare",
        section="da-verificare",
        confidence=50,
        evidence=(
            "segnalazione processuale rilevata nel testo, ma senza una formula "
            "identificativa del documento; è richiesta verifica"
        ),
        tipo_documento=current.tipo_documento,
        deposit_role="fuori_busta",
        deposit_candidate=False,
    )


def _content_excerpt(text: str, pattern: str) -> str:
    """Restituisce una prova breve, leggibile e minimizzata del contenuto."""

    compact = re.sub(r"\s+", " ", str(text or "").replace("\ufffd", "")).strip()
    if not compact:
        return "Contenuto indicizzato disponibile nel repository SQL."
    match = re.search(pattern, compact, flags=re.IGNORECASE)
    if match is None:
        return "Formula identificativa non disponibile nell'estratto indicizzato."
    # La prova visibile deve essere sufficiente a spiegare l'inferenza ma non
    # replicare un brano dell'atto: la fonte completa resta apribile nel nostro
    # lettore, mentre qui esponiamo solo la formula classificante. In questo
    # modo non anticipiamo nominativi, codici fiscali, indirizzi o altri dati
    # personali presenti nelle righe successive dell'OCR.
    formula = re.sub(r"\s+", " ", match.group(0)).strip(" .;:-")
    return f"Formula rilevata nel testo indicizzato: {formula}."


def _sentenza_contestuale(result: Any) -> ContentIdentity:
    """Il verbale in cui il giudice pronuncia sentenza (artt. 281-sexies e 429
    c.p.c.) contiene la decisione: si cataloga come sentenza."""

    return result(
        role="provvedimento",
        label="Sentenza contestuale a verbale d'udienza",
        section="provvedimenti",
        confidence=97,
        evidence="verbale d'udienza con sentenza pronunciata contestualmente (artt. 281-sexies, 429 c.p.c.)",
        tipo_documento=TipoDocumento.SENTENZA,
        deposit_role="allegato",
        deposit_candidate=True,
        excerpt_pattern=r"\bsentenza\b",
    )


_UFFICIO_IN_TESTA = re.compile(r"\b(?:tribunale|corte d appello|corte di appello|giudice di pace)\b")
_VISTO_IL_RICORSO_FISSA = re.compile(
    r"\b(?:visto|vista|visti|letto|letti|esaminato|esaminati|lett[oi] e esaminat[oi])\s+(?:il|i)\s+ricors[oi]\b.{0,600}?\bfissa\b")
_FORMULE_DELLA_PARTE = re.compile(
    r"\brappresentat\w*\s+e\s+difes\w*\b|\bil sottoscritto\b|\bla sottoscritta\b|\bcon procura\b|\bnell interesse d\w+\b")


_RICEVUTA_PAGAMENTO = re.compile(
    r"\bricevuta di pagamento\b|\bpagamento cbill numero\b|\btotale addebitato\b|\bda te disposto\b|\besito\W+(?:pagato|eseguito)\b|\bquietanza\b")


def _pagamento_spese_di_giustizia(raw: str, head: str) -> tuple[dict[str, Any], str] | None:
    """Modelli F23/F24, ricevute pagoPA e avvisi di Equitalia Giustizia, dal contenuto.

    Il contributo unificato si paga oggi con la piattaforma pagoPA (art. 192, comma 1, D.P.R. 115/2002); i
    fascicoli più vecchi conservano i modelli F23 e F24. L'omesso o insufficiente versamento si recupera con
    l'invito al pagamento dell'ufficio o di Equitalia Giustizia (art. 248, comma 3-bis). Il documento è del
    contributo solo se lo dice («contributo unificato» nel testo): gli avvisi di Equitalia Giustizia che non lo
    dicono restano un recupero di crediti di giustizia, senza attribuire la natura del credito. I codici tributo
    non sono usati: non sono verificabili sull'archivio normativo.
    """
    # Solo la ricevuta o l'avviso stessi: un ricorso che «allega la ricevuta di pagamento pagoPA del contributo
    # unificato» resta il ricorso (formule della parte e zona iniziale).
    if _FORMULE_DELLA_PARTE.search(head[:4000]):
        return None
    testa = head[:400]
    head = head[:2500]
    cu = bool(re.search(r"\bcontributo unificato\b", head))
    pagato = bool(_RICEVUTA_PAGAMENTO.search(head))
    modello = re.search(r"^\W*(?:\w{0,8}\s)?\w{0,8}?mod(?:ello)?\s*f\s*(23|24)\b", testa)
    if modello and cu:
        return {"role": "contributo_unificato", "label": "Contributo unificato / pagamento", "section": "pagamenti",
                "confidence": 96, "evidence": f"modello F{modello.group(1)} con la descrizione «contributo unificato» del versamento",
                "tipo_documento": TipoDocumento.DEPOSITO_PCT, "deposit_role": "contributo_unificato", "deposit_candidate": True,
                "excerpt_pattern": r"contributo\s+unificato"}, "normattiva_dpr_115_2002_art192_pagamento_cu"
    equitalia = bool(re.search(r"\bequitalia giustizia\b", head))
    pagopa = bool(re.search(r"\bpago\s?pa\b|\bcbill\b|\bcodice avviso\b|\biuv\b", head))
    if pagopa and pagato and (cu or equitalia or re.search(r"\bministero della giustizia\b", head)):
        if cu or not equitalia:
            return {"role": "contributo_unificato", "label": "Contributo unificato / pagamento", "section": "pagamenti",
                    "confidence": 96, "evidence": "ricevuta del pagamento pagoPA del contributo unificato (art. 192, comma 1, D.P.R. 115/2002)",
                    "tipo_documento": TipoDocumento.DEPOSITO_PCT, "deposit_role": "contributo_unificato", "deposit_candidate": True,
                    "excerpt_pattern": r"ricevuta\s+di\s+pagamento|pago\s?pa"}, "normattiva_dpr_115_2002_art192_pagamento_cu"
        return {"role": "recupero_crediti_giustizia", "label": "Pagamento a Equitalia Giustizia (recupero crediti di giustizia)",
                "section": "pagamenti", "confidence": 95,
                "evidence": "ricevuta del pagamento dell'avviso di Equitalia Giustizia (art. 248, comma 3-bis, D.P.R. 115/2002); il testo non indica la natura del credito",
                "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "allegato", "deposit_candidate": False,
                "excerpt_pattern": r"equitalia\s+giustizia"}, "normattiva_dpr_115_2002_art248_invito_pagamento"
    # L'avviso pagoPA di Equitalia Giustizia («Rec.Cred.», «QUANTO E QUANDO PAGARE?»); l'invito che si intitola
    # tale resta alla regola del titolo «Invito al pagamento delle spese di giustizia» (art. 212 D.P.R. 115/2002).
    if equitalia and re.search(r"\brec\s*cred\b", head) and re.search(r"\bquanto e quando pagare\b|\bcodice avviso\b|\bpago\s?pa\b", head) and not pagato:
        if cu:
            return {"role": "contributo_unificato", "label": "Contributo unificato / invito pagamento", "section": "pagamenti",
                    "confidence": 95, "evidence": "invito al pagamento del contributo unificato di Equitalia Giustizia (art. 248, comma 3-bis, D.P.R. 115/2002)",
                    "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "fuori_busta", "deposit_candidate": False,
                    "excerpt_pattern": r"equitalia\s+giustizia"}, "normattiva_dpr_115_2002_art248_invito_pagamento"
        return {"role": "recupero_crediti_giustizia", "label": "Avviso di pagamento Equitalia Giustizia (recupero crediti di giustizia)",
                "section": "pagamenti", "confidence": 95,
                "evidence": "avviso pagoPA di Equitalia Giustizia per il recupero di un credito di giustizia (art. 248, comma 3-bis, D.P.R. 115/2002); il testo non indica la natura del credito",
                "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "fuori_busta", "deposit_candidate": False,
                "excerpt_pattern": r"equitalia\s+giustizia"}, "normattiva_dpr_115_2002_art248_invito_pagamento"
    return None


_GIUDICE_IN_PRIMA_PERSONA = re.compile(
    r"\bil (?:giudice|g i|g e|presidente|collegio)\b[^.;]{0,90}?\b(?:nella persona d\w*|visto|vista|visti|letto|letta|letti|"
    r"richiamato|richiamata|rilevato|rilevata|esaminat\w*|a scioglimento)\b")
_FIRMA_DEL_GIUDICE = re.compile(r"\bil\s+(?:giudice|g\.?\s?i\.?|g\.?\s?e\.?|presidente)\b", re.I)
_TITOLO_DI_PARTE = re.compile(r"\b(?:comparsa|memoria|note (?:scritte|difensive|autorizzate) (?:per|nell)|ricorso (?:ex|per)|"
                              r"atto di citazione|istanza (?:di|per))\b")


def _provvedimento_del_giudice(raw: str, head: str) -> tuple[dict[str, Any], str] | None:
    """Decreto od ordinanza fuori udienza: ufficio in testa, il giudice che parla in prima persona, sua firma in calce.

    Artt. 134 e 135 c.p.c.: l'ordinanza fuori udienza e il decreto portano data e sottoscrizione del giudice; il
    decreto ex art. 127-ter c.p.c. sostituisce l'udienza con le note scritte. Non passa ciò che porta le formule della
    parte («rappresentata e difesa», «il sottoscritto», «nell'interesse di»), un titolo di atto di parte in testa o la
    firma dell'avvocato in calce: le note di parte che trascrivono il decreto restano atti di parte.
    """
    testa = head[:1500]
    coda = " ".join(str(raw or "")[-450:].split())
    if not (_UFFICIO_IN_TESTA.search(head[:350]) and _GIUDICE_IN_PRIMA_PERSONA.search(testa)
            and _FIRMA_DEL_GIUDICE.search(coda) and not re.search(r"\bAvv\.|\bavvocat", coda, re.I)
            and not _FORMULE_DELLA_PARTE.search(head[:4000]) and not re.search(r"\bavv\b|\bavvocat", testa)
            and not _TITOLO_DI_PARTE.search(head[:600])):
        return None
    comune = {"section": "provvedimenti", "deposit_role": "fuori_busta", "deposit_candidate": False}
    if re.search(r"\b127 ?ter\b", testa):
        return {**comune, "role": "provvedimento", "label": "Decreto di trattazione scritta (art. 127-ter c.p.c.)", "confidence": 97,
                "evidence": "ufficio e giudice in intestazione, sostituzione dell'udienza con note scritte (art. 127-ter c.p.c.) e firma del giudice in calce",
                "tipo_documento": TipoDocumento.DECRETO, "excerpt_pattern": r"127\W*ter"}, "normattiva_cpc_art_127ter_note_scritte"
    ordinanza = bool(re.search(r"\bordinanza\b", head[:500]))
    return {**comune, "role": "provvedimento", "label": "Ordinanza dell'ufficio giudiziario" if ordinanza else "Provvedimento dell'ufficio",
            "confidence": 95,
            "evidence": "ufficio e giudice in intestazione e sottoscrizione del giudice in calce (artt. 134 e 135 c.p.c.)",
            "tipo_documento": TipoDocumento.ORDINANZA if ordinanza else TipoDocumento.DECRETO,
            "excerpt_pattern": r"\bil\s+giudice\b"}, "normattiva_cpc_artt_134_135_sottoscrizione_giudice"


def _documento_d_ufficio(raw: str, head: str) -> tuple[dict[str, Any], str] | None:
    """Istanze POLIS del Ministero dell'istruzione, decreti di variazione tabellare e certificati della cancelleria."""
    zona = head[:900]
    if (
        re.search(r"(?im)^[ \t]*avviso\s+di\s+pubblicazione\s+(?:della|di)\s+sentenza[ \t]*$", raw[:1600])
        and re.search(r"\btribunale amministrativo regionale\b|\bconsiglio di stato\b", head[:350])
        and re.search(r"\bsi comunica che la sentenza\b.{0,180}\bpubblicata\b", zona)
        and re.search(r"\bart 89\b|\bnumero registro generale\b", zona)
    ):
        return {
            "role": "comunicazione_pubblicazione_sentenza",
            "label": "Avviso di pubblicazione della sentenza (segreteria amministrativa)",
            "section": "comunicazioni", "confidence": 98,
            "evidence": "intestazione dell'ufficio giudiziario amministrativo e avviso della segreteria sulla pubblicazione della sentenza (art. 89, comma 3, c.p.a.)",
            "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "fuori_busta", "deposit_candidate": False,
            "excerpt_pattern": r"avviso\s+di\s+pubblicazione\s+(?:della|di)\s+sentenza",
        }, "normattiva_cpa_art89_comunicazione_sentenza"
    if (
        re.match(r"(?:m (?:pi|im) aoo\w+ registro ufficiale u \d{4,}(?: \d{1,2} \d{1,2} \d{4}(?: h \d{1,2} \d{2})?)? )?ministero (?:dell istruzione|dell educazione)\b", zona)
        and re.search(r"\bufficio scolastico regionale\b|\bambito territoriale\b", head[:450])
        and re.search(r"\boggetto\b.{0,280}\besecuzione (?:di )?provvedimenti giurisdizionali\b", head[:2100])
        and re.search(r"\bsi trasmette\b.{0,70}\b(?:la|copia della) sentenza\b", head[:3600])
    ):
        return {
            "role": "nota_amministrativa_trasmissione_sentenza",
            "label": "Nota dell'Ufficio scolastico di trasmissione della sentenza per l'esecuzione",
            "section": "comunicazioni", "confidence": 97,
            "evidence": "intestazione dell'Ufficio scolastico e formula di trasmissione della sentenza per l'esecuzione",
            "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "allegato", "deposit_candidate": False,
            "excerpt_pattern": r"esecuzione\s+(?:di\s+)?provvedimenti\s+giurisdizionali",
        }, "catalog_agid_metadati"
    if (
        re.search(r"\bavvocatura (?:distrettuale |generale )?dello stato\b|\bavvocato (?:distrettuale |generale )?dello stato\b", head[:2900])
        and re.search(r"\bart 417 bis c p c\b", head[:2100])
        and re.search(r"\bquesta avvocatura ritiene che il giudizio possa essere trattato direttamente\b", head[:2100])
        and re.search(r"\btrasmette l allegato foglio di istruzione\b|\bsi trasmette l unito ricorso\b", head[:2100])
    ):
        return {
            "role": "nota_avvocatura_difesa_pa",
            "label": "Nota dell’Avvocatura per la difesa diretta della PA e il deposito della memoria",
            "section": "comunicazioni", "confidence": 98,
            "evidence": "indicazioni dell’Avvocatura per la difesa diretta dell’amministrazione (art. 417-bis c.p.c.) e istruzioni relative alla memoria difensiva",
            "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "allegato", "deposit_candidate": False,
            "excerpt_pattern": r"questa\s+avvocatura\s+ritiene|art\.\s*417[\s-]*bis",
        }, "normattiva_cpc_art417bis_difesa_pa"
    if (
        re.search(r"\btribunale (?:ordinario )?di\b", zona[:180])
        and re.search(r"\b(?:il|la) presidente (?:di|della) sezione\b.{0,180}\b(?:ha pronunciato il seguente decreto|decreta)\b", zona)
        and re.search(r"\bassegna (?:il presente|il) ricorso al giudice\b", zona)
    ):
        return {
            "role": "provvedimento",
            "label": "Decreto di assegnazione del ricorso al giudice",
            "section": "provvedimenti", "confidence": 98,
            "evidence": "intestazione del tribunale e decreto del presidente di sezione che assegna il ricorso al giudice",
            "tipo_documento": TipoDocumento.DECRETO, "deposit_role": "fuori_busta", "deposit_candidate": False,
            "excerpt_pattern": r"assegna\s+(?:il\s+presente|il)\s+ricorso\s+al\s+giudice",
        }, "normattiva_cpc_art168bis_designazione_giudice"
    if (
        re.search(r"^tribunale (?:ordinario )?di\b", zona)
        and re.search(r"\bsi invita a (?:ridepositare|depositare nuovamente) l autocertificazione\b", zona)
        and re.search(r"\besenzion\w*\b.{0,80}\bcontributo unificato\b", zona)
    ):
        anni = re.search(r"\bredditi percepiti nel (20\d{2}) e non nel (20\d{2})\b", zona)
        dettaglio = f" Il tribunale indica redditi del {anni[1]} e chiede la dichiarazione per il {anni[2]}." if anni else ""
        return {
            "role": "invito_rettifica_esenzione_contributo",
            "label": "Invito del Tribunale a correggere l’autocertificazione del contributo unificato",
            "section": "comunicazioni", "confidence": 98,
            "evidence": "Il tribunale chiede di depositare di nuovo l’autocertificazione per l’esenzione." + dettaglio,
            "tipo_documento": TipoDocumento.COMUNICAZIONE, "deposit_role": "fuori_busta", "deposit_candidate": False,
            "excerpt_pattern": r"si\s+invita\s+a\s+(?:ridepositare|depositare\s+nuovamente)",
        }, "normattiva_dpr_115_2002_art9_contributo_unificato"
    # Ricevuta protocollata dell'istanza online POLIS (graduatorie, supplenze): dichiarazioni rese ai sensi del
    # D.P.R. 445/2000 e prodotte in causa come prova del servizio, non un atto del processo.
    if re.match(r"\W*numero protocollo\W+m pi aoopolis\b", zona) and re.search(r"\bistanza\b", head[:1500]):
        return {"role": "istanza_amministrativa", "label": "Istanza online al Ministero dell'istruzione (POLIS)", "section": "allegati",
                "confidence": 96, "evidence": "protocollo del registro ufficiale POLIS del Ministero dell'istruzione e istanza compilata ai sensi del D.P.R. 445/2000",
                "tipo_documento": TipoDocumento.ALLEGATO, "deposit_role": "allegato", "deposit_candidate": True,
                "excerpt_pattern": r"m_pi\.AOOPOLIS"}, "normattiva_dpr_445_2000_documentazione_amministrativa"
    # Decreto del capo dell'ufficio che varia le tabelle (assegnazione dei magistrati, art. 7-bis ord. giud.).
    if re.search(r"\bvariazione tabellare\b", zona) and re.search(r"\bdecreto\b", zona) and re.search(r"\btribunale\b|\bcorte\b", zona):
        return {"role": "provvedimento_organizzativo", "label": "Decreto di variazione tabellare dell'ufficio giudiziario", "section": "provvedimenti",
                "confidence": 96, "evidence": "decreto organizzativo dell'ufficio sulla variazione delle tabelle (art. 7-bis R.D. 12/1941)",
                "tipo_documento": TipoDocumento.DECRETO, "deposit_role": "fuori_busta", "deposit_candidate": False,
                "excerpt_pattern": r"variazione\s+tabellare"}, "normattiva_ord_giud_art7bis_tabelle"
    # Certificato del cancelliere sul passaggio in giudicato o sulla mancata impugnazione (art. 124 disp. att. c.p.c.).
    if (re.search(r"\b(?:tribunale|corte d appello|corte di appello)\b", head[:300])
            and re.search(r"\bil sottoscritto (?:funzionario|cancelliere)\b.{0,200}\b(?:esaminati gli atti|certifica)\b|\bsi certifica\b", head[:1200])
            and re.search(r"\bpassat\w* in giudicato\b|\bpassaggio in giudicato\b|\bnon (?:e|risulta) stat\w* propost\w*\b|\bavverso la sentenza\b|\bimpugnazion\w*\b|\bappello\b", head[:3000])):
        return {"role": "certificato_cancelleria", "label": "Certificato della cancelleria sull'impugnazione della sentenza", "section": "provvedimenti",
                "confidence": 96, "evidence": "certificazione del cancelliere sull'impugnazione della sentenza (art. 124 disp. att. c.p.c.)",
                "tipo_documento": TipoDocumento.ALLEGATO, "deposit_role": "allegato", "deposit_candidate": True,
                "excerpt_pattern": r"certifica"}, "normattiva_disp_att_cpc_art124_giudicato"
    return None


def _decreto_fissazione_udienza(raw: str) -> bool:
    """Il giudice, visto il ricorso, fissa l'udienza: è il decreto dell'art. 415 c.p.c., non un atto di parte."""
    zona = _normalise(raw[:1500])
    return bool(
        _UFFICIO_IN_TESTA.search(zona[:600])
        and re.search(r"\bil giudice\b", zona[:900])
        and _VISTO_IL_RICORSO_FISSA.search(zona)
        and not _FORMULE_DELLA_PARTE.search(_normalise(raw[:4000]))
    )


def _content_identity(
    extracted_text: str,
    *,
    cliente: str = "",
    numero_rg: str = "",
    anno_rg: str = "",
    ufficio: str = "",
) -> ContentIdentity | None:
    """Riconosce solo identità documentali espresse dal singolo contenuto.

    Le regole di presidio possono indicare una scadenza, un rito o un richiamo
    alla CTU. Non sono, però, una prova dell'identità del file: una memoria che
    cita una CTU resta una memoria e una sentenza che liquida spese resta una
    sentenza. Questo strato precede l'adattatore storico, senza modificarne i
    comportamenti nelle altre superfici applicative.
    """

    raw = str(extracted_text or "").strip()
    if not raw:
        return None
    # Titoli e formule si confrontano sul testo corretto dalle confusioni OCR
    # tipiche delle intestazioni («ATTO Dl PRECETTO», «TRlBUNALE»).
    raw = normalizza_ocr_titoli(raw)
    head = _normalise(raw[:12000])

    def result(
        *,
        role: str,
        label: str,
        section: str,
        confidence: int,
        evidence: str,
        tipo_documento: TipoDocumento,
        deposit_role: str,
        deposit_candidate: bool,
        excerpt_pattern: str,
    ) -> ContentIdentity:
        return ContentIdentity(
            classification=DocumentCatalogClassification(
                role=role,
                label=label,
                section=section,
                confidence=confidence,
                evidence=evidence,
                tipo_documento=tipo_documento,
                deposit_role=deposit_role,
                deposit_candidate=deposit_candidate,
            ),
            excerpt=_content_excerpt(raw, excerpt_pattern),
        )

    # Una ricevuta può incorporare l'atto consegnato: l'involucro resta una
    # ricevuta, non la sentenza o la procura citata nel messaggio originale.
    receipt_head = _normalise(raw[:2200])
    receipt_matches = []
    for formula, label in (
        (r"\bricevuta di avvenuta consegna\b", "Ricevuta PEC di avvenuta consegna"),
        (r"\bricevuta di accettazione\b", "Ricevuta PEC di accettazione"),
        (r"\bavviso di mancata consegna\b", "Avviso PEC di mancata consegna"),
        (r"\bavviso di non accettazione\b", "Avviso PEC di non accettazione"),
        (r"\bricevuta di presa in carico\b", "Ricevuta PEC di presa in carico"),
    ):
        match = re.search(r"^\s*(?:--\s*)?(?:(?:subject|oggetto):\s*)?" + formula, raw[:600], re.I | re.M)
        if match:
            receipt_matches.append((match.start(), formula, label))
    if receipt_matches and re.search(r"\b(?:posta certificata|identificativo messaggio|gestore|pec)\b", receipt_head):
        _, formula, label = min(receipt_matches)
        return result(
            role="comunicazione", label=label, section="comunicazioni", confidence=99,
            evidence="contenuto: intestazione della ricevuta e identificativi del sistema PEC",
            tipo_documento=TipoDocumento.COMUNICAZIONE, deposit_role="fuori_busta",
            deposit_candidate=False, excerpt_pattern=formula,
        )

    if re.match(r"Oggetto:", raw, re.I) and re.search(r"(?m)^Mittente:", raw[:1200]) and re.search(r"(?m)^Destinatari:", raw[:1200]) and "Corpo email:" in raw[:1800]:
        return _con_fonte_messaggio(result(role="comunicazione", **_messaggio(raw, "Messaggio PEC" if re.search(r"posta certificata|messaggio di posta certificata", raw[:1200], re.I) else "Messaggio email"), confidence=99, evidence="Intestazioni e corpo del messaggio; gli allegati restano documenti distinti.", tipo_documento=TipoDocumento.COMUNICAZIONE, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"Oggetto:"))

    from pct.archivio_letture.pertinenza_documentale import natura_documentale
    nature, reason = natura_documentale(raw, numero_rg, anno_rg, ufficio)
    if nature == "contratto_lavoro":
        return result(role="contratto", label="Contratto di lavoro", section="contratti", confidence=98, evidence=reason, tipo_documento=TipoDocumento.CONTRATTO, deposit_role="allegato", deposit_candidate=True, excerpt_pattern=r"contratto (?:individuale di lavoro|di lavoro)")
    if nature == "procura":
        return result(role="procura", label="Procura alle liti", section="procure", confidence=98, evidence=reason, tipo_documento=TipoDocumento.PROCURA, deposit_role="procura", deposit_candidate=True, excerpt_pattern=r"io sottoscritt|procura alle liti")
    if nature == "precedente_giurisprudenziale":
        return result(role="precedente_giurisprudenziale", label="Sentenza di altro procedimento — precedente", section="allegati", confidence=98, evidence=reason, tipo_documento=TipoDocumento.SENTENZA, deposit_role="allegato", deposit_candidate=True, excerpt_pattern=r"repubblica italiana|sentenza")
    if re.search(r"(?im)^tipo contenuto: messaggio (?:pec|email)", raw[:400]):
        return _con_fonte_messaggio(result(role="comunicazione", **_messaggio(raw, "Messaggio PEC" if "messaggio pec" in raw[:100].lower() else "Messaggio email"), confidence=99, evidence="Messaggio MIME originale: intestazioni e corpo separati dagli allegati.", tipo_documento=TipoDocumento.COMUNICAZIONE, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"(?im)^oggetto:.*"))
    if re.search(r"^MIME-Version:", raw, re.I) and all(re.search(rf"\b{h}:", raw[:1500], re.I) for h in ("From", "To", "Subject", "Content-Type")):
        return _con_fonte_messaggio(result(role="comunicazione", **_messaggio(raw, "Messaggio email"), confidence=99, evidence="Intestazioni MIME complete del messaggio originale; gli allegati non cambiano la natura della busta email.", tipo_documento=TipoDocumento.COMUNICAZIONE, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"Subject:"))
    if (re.search(r"(?im)^[ \t*]*sentenza[ \t*]*$", raw[:1600])
            and re.search(r"\brepubblica italiana\b", head[:1200])
            and re.search(r"\bha (?:emesso|pronunciato) la seguente sentenza\b", head[:1600])):
        return result(
            role="provvedimento", label="Sentenza", section="provvedimenti", confidence=99,
            evidence="intestazione dell’ufficio e formula che introduce la sentenza del giudice",
            tipo_documento=TipoDocumento.SENTENZA, deposit_role="allegato", deposit_candidate=True,
            excerpt_pattern=r"ha\s+(?:emesso|pronunciato)\s+la\s+seguente",
        )
    # Il decreto ingiuntivo come lo consegna il portale («Decreto ingiuntivo n. … RG n. …», ufficio, «INGIUNGE a …»),
    # anche quando l'estrazione del PDF unisce le righe e il titolo non sta su una riga propria: titolo in testa e
    # ingiunzione del giudice al debitore (art. 641 c.p.c.). Il ricorso chiede «che il Giudice ingiunga», l'atto di
    # opposizione cita il decreto: nessuno dei due si apre con il titolo del decreto (revisione del 20/11/2026: il
    # decreto caricato dalla pagina restava «Contenuto da verificare»).
    if (re.match(r"(?:n \d+ \d{4} )?decreto ingiuntivo\b|(?:(?:tribunale|ufficio del giudice di pace|giudice di pace|corte d appello)\b"
                 r"[a-z ]{0,80}?)decreto ingiuntivo\b", head[:220])
            and re.search(r"\bingiunge\s+(?:a|al|alla|allo|ai|agli|alle)\b", head[:6000])
            and not re.match(r"(?:\S+ ){0,12}?(?:ricorso|atto di citazione|citazione|opposizione)\b", head[:160])):
        return replace(result(role="provvedimento", label="Decreto ingiuntivo", section="provvedimenti", confidence=97,
                              evidence="titolo del decreto in testa e ingiunzione del giudice al debitore (art. 641 c.p.c.)",
                              tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False,
                              excerpt_pattern=r"\bingiunge\b"),
                       fonte="cpc_procedimento_monitorio")
    if re.search(r"^fissazione udienza", head[:120]) and re.search(r"tribunale", head[:400]) and re.search(r"letto il ricorso.{0,180}fissa", head[:900]):
        return result(role="provvedimento", label="Decreto di fissazione udienza", section="provvedimenti", confidence=99, evidence="Intestazione Fissazione udienza e disposizione FISSA del giudice dopo la lettura del ricorso.", tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"Fissazione udienza")
    # Il decreto con cui il giudice, letto o visto il ricorso, fissa l'udienza (art. 415 c.p.c.; con la sostituzione
    # dell'udienza con note scritte, art. 127-ter c.p.c.), anche senza l'intestazione «Fissazione udienza»: ufficio e
    # giudice in testa, la formula «visto/letto il ricorso … fissa» nella zona del titolo e nessuna formula della
    # parte («rappresentata e difesa», «il sottoscritto», «con procura»), che distingue le note di parte che
    # riportano il decreto (revisione del 10/11/2026).
    if _decreto_fissazione_udienza(raw):
        return replace(result(role="provvedimento", label="Decreto di fissazione udienza", section="provvedimenti", confidence=98,
                              evidence="ufficio e giudice in intestazione; il giudice, visto il ricorso, fissa l'udienza (art. 415 c.p.c.)",
                              tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False,
                              excerpt_pattern=r"\bfissa\b"),
                       fonte="normattiva_cpc_art_415_decreto_fissazione")
    if re.search(r"^tribunale", head) and re.search(r"successivamente oggi.{0,120}avanti al giudice", head[:700]) and re.search(r"il giudice.{0,70}(?:rinvia|dispone|assegna)", head[:1500]):
        if _verbale_con_sentenza_contestuale(raw[:12000]):
            return _sentenza_contestuale(result)
        return result(role="provvedimento", label="Verbale di udienza", section="provvedimenti", confidence=99, evidence="Ufficio, data della comparizione davanti al giudice e sua disposizione nel verbale.", tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"Successivamente oggi")
    # Documenti d'ufficio che non sono atti di parte (revisione del 10/11/2026: 41 casi letti come «Atto difensivo»).
    ufficio = _documento_d_ufficio(raw, head)
    if ufficio is not None:
        return replace(result(**ufficio[0]), fonte=ufficio[1])
    # Il cedolino (prospetto di paga, art. 1 L. 4/1953) prodotto in causa: anagrafica del dipendente, rata o
    # periodo di paga e voci della retribuzione. Prima finiva fra gli «Allegati di prova» generici.
    if (re.search(r"\bid cedolino\b|\bcedolino\b|\bprospetto (?:di )?paga\b|\bbusta paga\b", head[:600])
            and re.search(r"\banagrafica del dipendente\b|\bdipendente\b|\bmatricola\b", head[:1500])
            and re.search(r"\brata\b|\bperiodo di paga\b|\bnetto\b|\bcompetenze\b|\britenute\b|\bretribuzion\w*\b", head[:3000])
            and not _FORMULE_DELLA_PARTE.search(head[:4000])):
        return replace(result(role="documento_economico", label="Prospetto di paga", section="allegati", confidence=96,
                              evidence="prospetto di paga con anagrafica del dipendente, periodo e voci della retribuzione (art. 1 L. 4/1953)",
                              tipo_documento=TipoDocumento.ALLEGATO, deposit_role="allegato", deposit_candidate=True,
                              excerpt_pattern=r"cedolino|prospetto\s+(?:di\s+)?paga|busta\s+paga"),
                       fonte="normattiva_legge_4_1953_prospetto_paga")
    if (
        re.search(r"(?im)^[ \t*|]*(?:\d+/\d+\s+)?memoria\s+di\s+costituzione\s+ex\s+art\.?\s*417[\s-]*bis\b", raw[:3800])
        and re.search(r"\bsezione lavoro\b", head[:1500])
        and re.search(r"\bamministrazione resistente\b|\bministero dell istruzione\b|\bpubblica amministrazione\b", head[:3000])
    ):
        return replace(result(
            role="atto_difensivo", label="Memoria di costituzione della PA ex art. 417-bis c.p.c.",
            section="atti", confidence=98,
            evidence="titolo della memoria ex art. 417-bis c.p.c., sezione lavoro e amministrazione indicata in epigrafe",
            tipo_documento=TipoDocumento.MEMORIA, deposit_role="atto_principale", deposit_candidate=True,
            excerpt_pattern=r"memoria\s+di\s+costituzione\s+ex\s+art\.?\s*417[\s-]*bis",
        ), fonte="normattiva_cpc_art417bis_difesa_pa")
    pagamento = _pagamento_spese_di_giustizia(raw, head)
    if pagamento is not None:
        return replace(result(**pagamento[0]), fonte=pagamento[1])
    dichiarazione_cu = re.search(
        r"esenzione dal(?:l)? (?:pagamento del )?contributo unificato"
        r"|contributo unificato non (?:[eè] )?dovuto"
        r"|non (?:[eè] )?tenut\w* al pagamento del contributo unificato",
        head[:2000],
    )
    riferimento_spese = re.search(
        r"\bart\w*\s*152\s*(?:d\s*a|disp\w*\s*att\w*)\s*(?:del\s*)?c\s*p\s*c\b", head[:2500],
    )
    # La dichiarazione del reddito nelle conclusioni dei giudizi previdenziali e assistenziali (art. 152 disp. att.
    # c.p.c.) esonera dalle spese di lite: non è l'esenzione dal contributo unificato (art. 9, comma 1-bis, D.P.R.
    # 115/2002), che ha presupposti e soglia diversi (revisione del 10/11/2026: 173 dichiarazioni lette come
    # «Dichiarazione sostitutiva» generica).
    if (re.search(r"\b(?:autocertificazione|dichiarazione sostitutiva|dichiara)\b", head[:1500])
            and riferimento_spese
            and not re.search(r"\brappresentat\w*\s+e\s+difes\w*\b|\bnote scritte\b|\btrattazione scritta\b", head[:4000])
            and not dichiarazione_cu):
        return replace(result(role="dichiarazione_reddito_spese", label="Dichiarazione di reddito ex art. 152 disp. att. c.p.c.",
                              section="allegati", confidence=97,
                              evidence="dichiarazione sostitutiva del reddito per l'esonero dalle spese nei giudizi previdenziali e assistenziali (art. 152 disp. att. c.p.c.)",
                              tipo_documento=TipoDocumento.ALLEGATO, deposit_role="allegato", deposit_candidate=True,
                              excerpt_pattern=r"art\.?\s*152"),
                       fonte="normattiva_disp_att_cpc_art152_dichiarazione_reddito")
    # Autocertificazione reddituale per l'esenzione dal contributo unificato (art. 9, comma 1-bis, D.P.R. 115/2002):
    # è il documento dell'esenzione, non una dichiarazione sostitutiva qualsiasi (revisione del 04/11/2026: 80 casi).
    # L'OCR delle tabelle sposta il titolo dopo le righe del modulo: titolo ed esenzione si cercano nella prima
    # pagina, e il ricorso che richiama l'esenzione (scritto dal difensore, «rappresentata e difesa») resta il ricorso
    # (revisione del 10/11/2026: 25 autocertificazioni lasciate «da verificare» con affidabilità 60). La barra della
    # tabella OCR prima del titolo diventa una «I» («|AUTOCERTIFICAZIONE» → «iautocertificazione»).
    if (re.search(r"(?:\b|\bi)(?:autocertificazione|autodichiarazione|dichiarazione sostitutiva)\b", head[:1500])
            and dichiarazione_cu
            and re.search(r"\breddit\w*\b", head[:3000])
            and not re.search(r"\brappresentat\w*\s+e\s+difes\w*\b|\bnell interesse d\w+\b", head[:4000])
            and not re.search(r"\bricorso\b.*\b(?:autocertificazione|autodichiarazione|dichiarazione sostitutiva)\b", head[:500])):
        from pct.document_intelligence.sezioni import NATURA_AUTOCERTIFICAZIONE_CU

        natura = NATURA_AUTOCERTIFICAZIONE_CU if riferimento_spese else "contributo_unificato"
        return replace(result(role=natura, label="Contributo unificato / esenzione", section="pagamenti", confidence=97,
                              evidence="autocertificazione della situazione reddituale (art. 46 D.P.R. 445/2000) per l'esenzione dal contributo unificato (art. 9, comma 1-bis, e art. 76 D.P.R. 115/2002)",
                              tipo_documento=TipoDocumento.DEPOSITO_PCT, deposit_role="contributo_unificato", deposit_candidate=True,
                              excerpt_pattern=r"esenzione\s+dal\s+contributo\s+unificato|contributo\s+unificato"),
                       fonte="normattiva_dpr_115_2002_art9_contributo_unificato")
    if re.search(r"studio legale", head[:250]) and re.search(r"oggetto\W*richiesta\s*(?:di\s*)?pagamento", head[:1300]) and not re.search(r"^tribunale", head):
        return result(role="comunicazione", label="Richiesta stragiudiziale di pagamento", section="comunicazioni", confidence=97, evidence="Carta intestata dello studio, destinatari e oggetto Richiesta pagamento espressi nella lettera.", tipo_documento=TipoDocumento.COMUNICAZIONE, deposit_role="allegato", deposit_candidate=True, excerpt_pattern=r"Oggetto: Richiesta pagamento")
    # Solo il verbale che si intitola tale: «come da verbale d'udienza» nel
    # corpo di una comparsa è un richiamo.
    if re.search(r"(?im)^[\W\d_]*verbale\s+(?:della\s+causa|d[’']?\s*udienza|di\s+udienza)\b", raw[:2400]) and re.search(r"\b(?:giudice|tribunale)\b", head[:1200]):
        if _verbale_con_sentenza_contestuale(raw[:12000]):
            return _sentenza_contestuale(result)
        return result(role="provvedimento", label="Verbale di udienza", section="provvedimenti", confidence=98, evidence="Intestazione del verbale e ufficio giudiziario nel contenuto.", tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"verbale")

    # Il giudice che, fuori udienza, rinvia d'ufficio la causa: e' un decreto,
    # non il verbale dell'udienza che non si e' tenuta.
    zona_titolo = _normalise(raw[:2400])
    if (
        re.search(r"\bil giudice\b", zona_titolo)
        and re.search(r"\brinvia d ufficio\b", zona_titolo)
        and re.search(r"\ball udienza del\b", zona_titolo)
        and not re.search(r"\bsuccessivamente oggi\b|\bsono comparsi\b|\be presente\b", zona_titolo)
    ):
        return result(role="provvedimento", label="Decreto di rinvio d'ufficio dell'udienza", section="provvedimenti", confidence=97, evidence="Il giudice rinvia d'ufficio la causa ad altra udienza, senza comparizione delle parti.", tipo_documento=TipoDocumento.DECRETO, deposit_role="fuori_busta", deposit_candidate=False, excerpt_pattern=r"rinvia d.ufficio")

    # La formula con cui ogni giudice apre la decisione («… ha pronunciato la
    # presente SENTENZA sul ricorso …», art. 132 c.p.c. e art. 88 c.p.a.): vale
    # più di un «verbale» o di un'«ordinanza» citati nella motivazione.
    pronuncia = re.search(r"\bha\s+pronunciato\s+la\s+presente\s+(sentenza|ordinanza|decreto)\b", _normalise(raw[:4000]))
    if pronuncia:
        tipo_pronuncia = pronuncia.group(1)
        return result(
            role="provvedimento", label={"sentenza": "Sentenza", "ordinanza": "Ordinanza dell'ufficio giudiziario", "decreto": "Provvedimento dell'ufficio"}[tipo_pronuncia],
            section="provvedimenti", confidence=99,
            evidence=f"formula di apertura della decisione: «ha pronunciato la presente {tipo_pronuncia}»",
            tipo_documento={"sentenza": TipoDocumento.SENTENZA, "ordinanza": TipoDocumento.ORDINANZA, "decreto": TipoDocumento.DECRETO}[tipo_pronuncia],
            deposit_role="allegato", deposit_candidate=True, excerpt_pattern=r"ha\s+pronunciato\s+la\s+presente",
        )
    # La procura preceduta dall'attestazione di conformità della sua copia
    # informatica resta una procura: l'attestazione ne certifica la copia.
    if re.search(r"(?im)^\s*procura\s+(?:alle\s+liti|speciale)\b", raw[:3000]) and re.search(r"\b(?:deleg[oa]|conferisc[oe]|rappresent\w* e difend\w*)\b", head):
        titolo_procura = _normalise(raw[:3000])
        return result(
            role="procura", label="Procura alle liti" if "procura alle liti" in titolo_procura else "Procura speciale",
            section="procure", confidence=97, evidence="titolo della procura e conferimento dei poteri (art. 83 c.p.c.)",
            tipo_documento=TipoDocumento.PROCURA, deposit_role="procura", deposit_candidate=True,
            excerpt_pattern=r"\bprocura\s+(?:alle\s+liti|speciale)\b",
        )
    # Il foliario del deposito PAT elenca atto principale e atti secondari:
    # le parole «sentenza» o «procura» sono i nomi degli atti depositati.
    if re.search(r"\bfoliario\b", _normalise(raw[:600])):
        return result(
            role="deposito", label="Nota di deposito", section="atti", confidence=96,
            evidence="foliario del deposito: indice di atto principale e atti secondari depositati",
            tipo_documento=TipoDocumento.DEPOSITO_PCT, deposit_role="fuori_busta", deposit_candidate=False,
            excerpt_pattern=r"foliario",
        )

    structural = structural_identity(raw)
    if structural is not None and str(structural.get("label") or "") not in _IDENTITA_STRUTTURALI_GENERICHE:
        return result(**structural)

    # Il titolo dell'atto con un segnale di conferma: precede la ricerca di
    # parole nel corpo, che scambia le citazioni per l'identità del documento,
    # e batte le identità strutturali generiche («Provvedimento dell'ufficio»,
    # «Intimazione a comparire») quando l'atto dichiara di essere qualcosa di
    # più preciso.
    # La scansione di un documento di riconoscimento non ha un titolo su una
    # riga: si riconosce dai suoi campi e, quando c'è, dal cliente del fascicolo.
    personale = documento_identita_personale(raw, cliente=cliente)
    if personale is not None:
        fonte = str(personale.pop("fonte", "") or "")
        personale.pop("tipo_identita", None)
        personale.pop("titolare", None)
        return replace(result(**personale), fonte=fonte)
    dal_titolo = identita_dal_titolo(raw)
    if dal_titolo is not None:
        fonte = str(dal_titolo.pop("fonte", "") or "")
        # L'etichetta ricavata dal titolo in minuscolo («istanza di rinvio …»)
        # resta un'etichetta di catalogo: iniziale maiuscola.
        etichetta = str(dal_titolo.get("label") or "")
        dal_titolo["label"] = etichetta[:1].upper() + etichetta[1:]
        return replace(result(**dal_titolo), fonte=fonte)
    if structural is not None:
        return result(**structural)

    # Identità esplicite con due segnali concordanti, non menzioni isolate.
    title_head = _normalise(raw[:1600])
    if re.search(r"(?im)^\s*procura\s+(?:alle\s+liti|speciale)\b", raw[:1600]) and re.search(r"\b(?:deleg[oa]|conferisc[oe]|rappresent\w* e difend\w*)\b", head):
        return result(
            role="procura", label="Procura alle liti" if "procura alle liti" in title_head else "Procura speciale",
            section="procure", confidence=97, evidence="contenuto: procura e conferimento dei poteri",
            tipo_documento=TipoDocumento.PROCURA, deposit_role="procura", deposit_candidate=True,
            excerpt_pattern=r"\bprocura\s+(?:alle\s+liti|speciale)\b",
        )
    if re.search(r"\b(?:contratto preliminare|preliminare di (?:vendita|compravendita))\b", title_head) and re.search(r"\b(?:promittente|promissari\w*|promett\w* di vendere)\b", head):
        return result(
            role="contratto", label="Contratto preliminare di compravendita", section="contratti", confidence=97,
            evidence="contenuto: contratto preliminare e parti promittenti", tipo_documento=TipoDocumento.CONTRATTO,
            deposit_role="allegato", deposit_candidate=True,
            excerpt_pattern=r"\bcontratto\s+preliminare\b|\bpreliminare\s+di\s+(?:vendita|compravendita)\b",
        )

    # Il dispositivo della sentenza è prova più forte di qualunque riferimento
    # economico o tecnico contenuto nella motivazione.
    if "in nome del popolo italiano" in head and re.search(r"\bsentenza\b", head):
        return result(
            role="provvedimento",
            label="Sentenza",
            section="provvedimenti",
            confidence=99,
            evidence="testo iniziale: dispositivo di sentenza",
            tipo_documento=TipoDocumento.SENTENZA,
            deposit_role="allegato",
            deposit_candidate=True,
            excerpt_pattern=r"\bin\s+nome\s+del\s+popolo\s+italiano\b|\bsentenza\b",
        )

    # L'intestazione identifica il provvedimento dell'ufficio; i richiami a
    # CTU, note scritte o termini nel dispositivo restano segnali separati.
    # Solo nell'intestazione: nel corpo di note e memorie «il ricorso e il
    # pedissequo decreto di fissazione udienza» e' una citazione.
    # La parte che dichiara di costituirsi («l'Amministrazione resistente si costituisce depositando
    # l'odierna MEMORIA DIFENSIVA ex art. 416 c.p.c.») scrive un atto difensivo: il decreto citato poco
    # prima è quello notificato con il ricorso (artt. 415-416 c.p.c.; art. 167 c.p.c.).
    # Vale solo quando l'intestazione cita il decreto: la dichiarazione di costituzione sta di solito dopo
    # epigrafe e parti, quindi si cerca nelle prime pagine (6.000 caratteri).
    cita_decreto = re.search(r"\bdecreto\s+di\s+fissazione\s+(?:dell(?:['\u2019]|\s+)?)?udienza\b", zona_titolo)
    zona_costituzione = _normalise(raw[:6000]) if cita_decreto else ""
    costituzione = re.search(
        r"\bsi costituisc\w*\b.{0,120}?\b(memoria difensiva|comparsa di costituzione|comparsa di risposta)\b",
        zona_costituzione,
    )
    if costituzione:
        memoria = costituzione.group(1) == "memoria difensiva"
        rito_lavoro = bool(memoria and re.search(r"\bart \d*\s*416\b|\b416 c p c\b", zona_costituzione))
        if memoria:
            etichetta = "Memoria difensiva ex art. 416 c.p.c." if rito_lavoro else "Memoria difensiva"
        else:
            etichetta = "Comparsa di costituzione e risposta"
        return replace(
            result(
                role="atto_difensivo",
                label=etichetta,
                section="atti",
                confidence=97,
                evidence="testo iniziale: la parte dichiara di costituirsi con l'atto"
                + (" (art. 416 c.p.c.)" if rito_lavoro else "" if memoria else " (art. 167 c.p.c.)"),
                tipo_documento=TipoDocumento.MEMORIA if memoria else TipoDocumento.COMPARSA,
                deposit_role="atto_principale",
                deposit_candidate=True,
                excerpt_pattern=r"\bsi\s+costituisc\w*\b",
            ),
            fonte="normattiva_cpc_art416_memoria_difensiva" if rito_lavoro else ("normattiva_cpc" if memoria else "cpc_art_167_comparsa"),
        )
    if cita_decreto and not re.search(
        r"\bpedissequ\w*\s+decreto\s+di\s+fissazione\b|\bunitamente\s+al\s+decreto\s+di\s+fissazione\b",
        zona_titolo,
    ):
        return result(
            role="provvedimento",
            label="Decreto di fissazione udienza",
            section="provvedimenti",
            confidence=98,
            evidence="testo iniziale: decreto di fissazione udienza",
            tipo_documento=TipoDocumento.DECRETO,
            deposit_role="fuori_busta",
            deposit_candidate=False,
            excerpt_pattern=r"\bdecreto\s+di\s+fissazione\s+(?:dell(?:['\u2019]|\s+)?)?udienza\b",
        )

    if re.search(r"\bmemoria\s+(?:conclusion\w*|conclusiv\w*)\b", head):
        return result(
            role="atto_difensivo",
            label="Memoria conclusionale",
            section="atti",
            confidence=98,
            evidence="testo iniziale: memoria conclusionale",
            tipo_documento=TipoDocumento.MEMORIA,
            deposit_role="atto_principale",
            deposit_candidate=True,
            excerpt_pattern=r"\bmemoria\s+(?:conclusion\w*|conclusiv\w*)\b",
        )

    # Nei modelli giudiziari è comune anche la formulazione «note per la
    # trattazione scritta». La particella non può far ricadere l'atto nelle
    # sole segnalazioni CTU eventualmente richiamate nel merito.
    # Solo nella zona del titolo: il decreto che sostituisce l'udienza chiede nel corpo le «note di trattazione
    # scritta» delle parti, e quella citazione non fa del decreto un atto di parte (revisione del 10/11/2026).
    if re.search(r"\bnote\s+(?:di\s+|per\s+(?:la\s+)?)?trattazione\s+scritt\w*\b", zona_titolo):
        return result(
            role="atto_difensivo",
            label="Note di trattazione scritta",
            section="atti",
            confidence=97,
            evidence="testo iniziale: note di trattazione scritta",
            tipo_documento=TipoDocumento.MEMORIA,
            deposit_role="atto_principale",
            deposit_candidate=True,
            excerpt_pattern=r"\bnote\s+(?:di\s+|per\s+(?:la\s+)?)?trattazione\s+scritt\w*\b",
        )

    # L'OCR restituisce spesso l'intestazione al plurale ("conclusionali")
    # oppure un refuso di scansione ("cocnlusive"). La seconda formula
    # ricorre anche nel corpo delle note: entrambe sono prove del documento,
    # non del presidio CTU che può esservi richiamato.
    if re.search(r"\bnote\s+(?:conclusiv\w*|conclusional\w*|cocnlusiv\w*)\b", head):
        return result(
            role="atto_difensivo",
            label="Note conclusionali",
            section="atti",
            confidence=96,
            evidence="testo iniziale: note conclusionali",
            tipo_documento=TipoDocumento.MEMORIA,
            deposit_role="atto_principale",
            deposit_candidate=True,
            excerpt_pattern=r"\bnote\s+(?:conclusiv\w*|conclusional\w*|cocnlusiv\w*)\b",
        )

    # Le istanze di sostituzione dell'udienza e le note di deposito sono atti
    # autonomi: la menzione di CTU, CTP o di una scadenza nel loro corpo non
    # ne altera l'identità documentale.
    if re.search(
        r"\bistanza\s+per\s+la\s+sostituzione\s+dell(?:['\u2019]|\s+)?udienza\b|"
        r"\brichiesta\s+sostituzione\s+dell(?:['\u2019]|\s+)?udienza\b",
        head,
    ):
        return result(
            role="atto_difensivo",
            label="Istanza di trattazione scritta",
            section="atti",
            confidence=97,
            evidence="testo iniziale: istanza di sostituzione dell'udienza con note scritte",
            tipo_documento=TipoDocumento.ATTO_GIUDIZIARIO,
            deposit_role="atto_principale",
            deposit_candidate=True,
            excerpt_pattern=(
                r"\bistanza\s+per\s+la\s+sostituzione\s+dell(?:['\u2019]|\s+)?udienza\b|"
                r"\brichiesta\s+sostituzione\s+dell(?:['\u2019]|\s+)?udienza\b"
            ),
        )

    if re.search(r"\bnota\s+di\s+deposito\b", head):
        return result(
            role="deposito",
            label="Nota di deposito",
            section="atti",
            confidence=97,
            evidence="testo iniziale: nota di deposito",
            tipo_documento=TipoDocumento.DEPOSITO_PCT,
            deposit_role="fuori_busta",
            deposit_candidate=False,
            excerpt_pattern=r"\bnota\s+di\s+deposito\b",
        )

    # Il provvedimento in cui il giudice parla in prima persona in intestazione e firma in calce (decreto ex art.
    # 127-ter c.p.c., ordinanza, decreto di rinvio) chiede «note contenenti le sole istanze e conclusioni»: non è
    # l'atto di parte (revisione del 20/11/2026, A8B49265: due decreti 127-ter letti come «Istanze e conclusioni»).
    giudice = _provvedimento_del_giudice(raw, head)
    if giudice is not None:
        return replace(result(**giudice[0]), fonte=giudice[1])

    # Anche il decreto del giudice chiede note «contenenti le sole istanze e
    # conclusioni»: la formula identifica l'atto solo nell'intestazione.
    if re.search(r"\bistanze\s+e\s+conclusioni\b", zona_titolo):
        return result(
            role="atto_difensivo",
            label="Istanze e conclusioni",
            section="atti",
            confidence=92,
            evidence="testo iniziale: istanze e conclusioni",
            tipo_documento=TipoDocumento.ATTO_GIUDIZIARIO,
            deposit_role="atto_principale",
            deposit_candidate=True,
            excerpt_pattern=r"\bistanze\s+e\s+conclusioni\b",
        )

    if re.search(r"\bnotificazion[ei]\s+di\s+cancelleria\b|\bcomunicazione\s+di\s+cancelleria\b", head):
        return result(
            role="comunicazione",
            label="Comunicazione di cancelleria",
            section="comunicazioni",
            confidence=97,
            evidence="testo iniziale: notificazione/comunicazione di cancelleria",
            tipo_documento=TipoDocumento.COMUNICAZIONE,
            deposit_role="fuori_busta",
            deposit_candidate=False,
            excerpt_pattern=r"\b(?:notificazion[ei]|comunicazione)\s+di\s+cancelleria\b",
        )

    if (
        re.search(r"\baccett\w*\s+(?:l\s+)?incarico\b", head)
        and re.search(r"\bgiur\w*\b", head)
        and re.search(r"\b(?:ctu|consulente\s+tecnico)\b", head)
    ):
        return result(
            role="atto_ufficio",
            label="Accettazione incarico e giuramento CTU",
            section="allegati",
            confidence=96,
            evidence="testo iniziale: accettazione incarico e giuramento del CTU",
            tipo_documento=TipoDocumento.ALLEGATO,
            deposit_role="fuori_busta",
            deposit_candidate=False,
            excerpt_pattern=r"\baccett\w*\s+(?:l\s+)?incarico\b|\bgiur\w*\b",
        )

    if re.search(r"\b(?:bozza\s+di\s+)?perizia\s+tecnic\w*\b", head) and re.search(r"\b(?:ctu|consulenza\s+tecnica)\b", head):
        return result(
            role="relazione_peritale_ctu",
            label="Bozza di perizia tecnica CTU" if "bozza" in head else "Perizia tecnica CTU",
            section="allegati",
            confidence=95,
            evidence="testo iniziale: perizia tecnica CTU",
            tipo_documento=TipoDocumento.ALLEGATO,
            deposit_role="allegato",
            deposit_candidate=True,
            excerpt_pattern=r"\b(?:bozza\s+di\s+)?perizia\s+tecnic\w*\b",
        )

    # Il verbale si dichiara in testa: «verbale» e «udienza» nel corpo di un
    # atto di parte sono richiami, non l'identità del documento.
    if re.search(r"(?im)^[\W\d_]*verbale\b", raw[:2400]) and re.search(r"\budienza\b", head):
        if _verbale_con_sentenza_contestuale(raw[:12000]):
            return _sentenza_contestuale(result)
        return result(
            role="verbale_ufficio",
            label="Verbale d'udienza",
            section="provvedimenti",
            confidence=97,
            evidence="testo iniziale: verbale d'udienza",
            tipo_documento=TipoDocumento.VERBALE,
            deposit_role="fuori_busta",
            deposit_candidate=False,
            excerpt_pattern=r"\bverbale\b",
        )

    return None


def _procedural_signal_evidence(extracted_text: str) -> list[DocumentCatalogEvidence]:
    """Traduce il presidio in segnali separati, senza alterare l'identità."""

    evidence: list[DocumentCatalogEvidence] = []
    seen: set[str] = set()
    for hit in presidio_rule_hits(extracted_text):
        code = str(hit.get("code") or "").strip()
        if not code or code in seen:
            continue
        seen.add(code)
        legal_basis = [str(item) for item in list(hit.get("legalBasis") or []) if str(item).strip()]
        detail = str(hit.get("label") or "Segnalazione processuale").strip()
        if legal_basis:
            detail = f"{detail}. Riferimento: {', '.join(legal_basis[:3])}"
        evidence.append(DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id="", fascicolo_id="", assignment_id="",
            evidence_type="procedural_signal", locator=code, excerpt=detail[:240], weight=30,
            content_sha256=None, created_at="",
        ))
        if len(evidence) == 6:
            break
    return evidence


def _solo_parola_nel_corpo(classification: DocumentCatalogClassification) -> bool:
    """L'esito storico nasce da parole chiave del corpo, senza titolo dell'atto."""

    evidence = str(classification.evidence or "")
    if classification.role == "da_verificare":
        return False
    return not (
        evidence in EVIDENZE_SOLO_TITOLO_O_STRUTTURA
        or evidence.startswith(PREFISSO_EVIDENZA_TITOLO)
        or evidence.startswith(PREFISSO_EVIDENZA_INTESTAZIONE)
    )


def _keyword_only_content_classification(current: DocumentCatalogClassification) -> DocumentCatalogClassification:
    """Una parola chiave nel corpo resta un candidato da rivedere (audit 29/10/2026).

    «Sentenza», «ordinanza», «compenso» o «contratto» compaiono come citazioni
    in qualunque atto, e una sola lettera letta male dall'OCR nel titolo basta
    a far cadere la regola del titolo: il catalogo propone l'etichetta come
    ipotesi, ma non la rende mai automatica né candidata alla busta.
    """

    return replace(
        current,
        confidence=min(int(current.confidence), 60),
        evidence=f"{current.evidence}; parola chiave nel corpo senza titolo dell'atto: richiede verifica",
        deposit_candidate=False,
    )


def _classify_indexed_content(extracted_text: str) -> DocumentCatalogClassification:
    """Esegue la classificazione senza nome, tipo o metadati del portale.

    Il catalogo SQL deve dimostrare che la proposta deriva dal testo estratto:
    questo oggetto vuoto impedisce al classificatore storico di usare
    accidentalmente file name, tipo dichiarato o altri metadati come prova.
    """

    identity = _content_identity(extracted_text)
    if identity is not None:
        return identity.classification
    return classify_fascicolo_document(
        SimpleNamespace(
            nome="", nome_originale="", nome_portale="", percorso="", tipo="",
            classificazione_portale="", tipo_atto_portale="", servizio_portale="",
            mittente_portale="", note="", tags=[],
        ),
        filename="",
        extracted_text=extracted_text,
        tipo="",
    )


def profile_source_rows(profile_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source_id in PROFILE_SOURCES.get(profile_id, ()):
        if source_id in CATALOG_SOURCES:
            rows.append(catalog_source_row(source_id))
        elif source_id.startswith("snapshot:"):
            rows.append({
                "id": source_id,
                "official_url": source_id,
                "verification_status": "snapshot ufficiale acquisito e verificato",
                "last_verified_at": "2026-08-24",
                "snapshot_sha256": "",
                "source_type": "snapshot",
                "label": "Snapshot ufficiale versionato",
            })
        elif source_id.startswith("browser:"):
            rows.append({
                "id": source_id,
                "official_url": "https://www.acf.consob.it/normativa/normativa-acf/-/asset_publisher/3ZtmdCgqd1re/content/aggiornamento-area-riservata?inheritRedirect=false",
                "verification_status": "evidenza browser istituzionale verificata il 24/08/2026",
                "last_verified_at": "2026-08-24",
                "snapshot_sha256": "",
                "source_type": "browser_evidence",
                "label": "Evidenza istituzionale ACF Consob",
            })
        else:
            source = _SOURCE_INDEX.get(source_id, {})
            source_label = " — ".join(
                item for item in (
                    str(source.get("title") or "").strip(),
                    str(source.get("source_title") or "").strip(),
                    str(source.get("article") or "").strip(),
                )
                if item
            )
            rows.append({
                "id": source_id,
                "official_url": str(source.get("official_url") or ""),
                "verification_status": str(source.get("verification_status") or "fonte da verificare"),
                "last_verified_at": str(source.get("last_verified_at") or ""),
                "snapshot_sha256": "",
                "source_type": str(source.get("source_type") or "normativa"),
                "label": source_label or "Fonte normativa ufficiale",
            })
    return rows


def resolve_profile(context: dict[str, Any]) -> tuple[str | None, str]:
    if context.get("_official_profile_id") in PROFILE_SOURCES and context.get("_official_catalog_sha256"):
        return str(context["_official_profile_id"]), str(context["_official_profile_reason"])
    area = str(context.get("area") or context.get("area_pratica") or "")
    branch = str(context.get("branca") or context.get("branch") or "")
    subfamily = str(context.get("sottobranca") or context.get("subfamily") or "")
    exact = FAMILY_PROFILE_BY_CONTEXT.get((_normalise(area), _normalise(branch), _normalise(subfamily)))
    if exact:
        reason = str(context.get("_profile_inference_reason") or "").strip()
        return exact, reason or "profilo del fascicolo corrisponde alla matrice area/branca/sottofamiglia"

    inferred = INFERRED_PROFILE_CONTEXT_ALIASES.get((_normalise(area), _normalise(branch), _normalise(subfamily)))
    if inferred:
        reason = str(context.get("_profile_inference_reason") or "").strip()
        return inferred, reason or "sottofamiglia documentale verificabile del fascicolo"

    # Il tipo dichiarato del fascicolo è un dato strutturato: basta a scegliere il
    # profilo delle fonti quando area e materia non sono compilate. Prima i
    # fascicoli amministrativi restavano tutti «da verificare» (confidenza 55).
    tipo = _normalise(context.get("tipo_fascicolo"))
    per_tipo = {"amministrativo": "PAT", "tributario": "TRIB", "penale": "PEN", "lavoro": "LAV", "famiglia": "FAM",
                "stragiudiziale": "STR", "civile": "CIV-PCT"}
    if tipo in per_tipo:
        return per_tipo[tipo], f"tipo del fascicolo: {tipo}"
    channel = _normalise(context.get("canale") or context.get("canale_operativo") or context.get("source"))
    if channel in {"pat", "siga"}:
        return "PAT", "canale amministrativo del fascicolo"
    if channel in {"ptt", "sigit"}:
        return "TRIB", "canale tributario del fascicolo"
    if channel in {"pdp", "ppt", "penale"}:
        return "PEN", "canale penale del fascicolo"
    return None, "mancano area, branca e sottofamiglia verificabili del fascicolo"


def infer_fascicolo_context_from_document_corpus(
    context: dict[str, Any] | None,
    documents: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Integra un profilo assente soltanto quando il corpus è concordante.

    L'inferenza non legge file o nomi locali: riceve esclusivamente il testo
    già estratto nel repository SQL per i documenti esplicitamente associati
    al fascicolo. Non sovrascrive mai area, branca o sottofamiglia compilate.
    """

    inferred = dict(context or {})
    profile_id, _ = resolve_profile(inferred)
    if profile_id:
        return inferred
    structured_values = (
        inferred.get("area") or inferred.get("area_pratica"),
        inferred.get("branca") or inferred.get("branch"),
        inferred.get("sottobranca") or inferred.get("subfamily"),
    )
    if any(str(value or "").strip() for value in structured_values):
        return inferred

    matches: list[tuple[str, str]] = []
    seen_documents: set[str] = set()
    for position, document in enumerate(documents, start=1):
        text = _normalise(document.get("text"))
        if not text:
            continue
        has_damage_claim = bool(re.search(r"\brisarcimento (?:dei )?danni?\b", text))
        has_road_claim = bool(
            re.search(
                r"\b(sinistro stradale|circolazione stradale|rc auto|responsabilita civile auto)\b",
                text,
            )
        )
        if not (has_damage_claim and has_road_claim):
            continue
        document_id = str(document.get("document_id") or document.get("id") or "").strip()
        filename = str(document.get("filename") or document.get("name") or "Documento indicizzato").strip()
        dedupe_key = document_id or f"{filename}:{position}"
        if dedupe_key in seen_documents:
            continue
        seen_documents.add(dedupe_key)
        matches.append((document_id, filename))

    # Un solo documento può essere mal classficato o estratto in modo
    # incompleto: la materia viene proposta solo con conferma indipendente.
    if len(matches) < 2:
        return inferred

    evidence_names = [filename for _, filename in matches[:5]]
    inferred.update({
        "area": "Diritto civile",
        "branca": "Responsabilità civile e danni",
        "sottobranca": "Risarcimento danni da circolazione stradale",
        "_profile_inference_reason": (
            "profilo inferito dal contenuto concordante di "
            f"{len(matches)} documenti indicizzati: risarcimento danni da sinistro stradale"
        ),
        "_profile_evidence_documents": evidence_names,
    })
    return inferred


# Norme che una fonte di regola richiama sempre insieme.
_FONTI_COLLEGATE: dict[str, tuple[str, ...]] = {
    "normattiva_cpc_art_136_comunicazioni": ("normattiva_dl_179_2012_art16_comunicazioni_telematiche",),
}


def resolve_document_catalog(
    *,
    tenant_id: str,
    fascicolo_id: str,
    document_id: str,
    document_sha256: str,
    filename: str,
    extracted_text: str,
    document_metadata: dict[str, Any] | None,
    fascicolo_context: dict[str, Any] | None,
) -> CatalogResolution:
    metadata = dict(document_metadata or {})
    context = enrich_official_context(dict(fascicolo_context or {}))
    profile_id, profile_reason = resolve_profile(context)
    synthetic_document = SimpleNamespace(
        nome=filename,
        nome_originale=metadata.get("nome_originale", ""),
        nome_portale=metadata.get("nome_portale", ""),
        percorso="",
        tipo=metadata.get("tipo_documento", ""),
        classificazione_portale=metadata.get("classificazione_portale", ""),
        tipo_atto_portale=metadata.get("tipo_atto_portale", ""),
        servizio_portale=metadata.get("servizio_portale", ""),
        mittente_portale=metadata.get("mittente_portale", ""),
        note=metadata.get("note", ""),
        tags=metadata.get("tags", []),
    )
    metadata_classification = classify_fascicolo_document(
        synthetic_document,
        filename=filename,
        extracted_text=extracted_text,
        tipo=metadata.get("tipo_documento", ""),
    )
    has_extracted_text = bool(str(extracted_text or "").strip())
    cliente = str(context.get("cliente") or metadata.get("cliente") or "").strip()
    identity = _content_identity(extracted_text, cliente=cliente, numero_rg=str(context.get("numero_rg") or ""), anno_rg=str(context.get("anno_rg") or ""), ufficio=str(context.get("tribunale") or "")) if has_extracted_text else None
    # Il nome del file non cataloga; l'unica eccezione dichiarata è il documento di
    # riconoscimento, che è una scansione per natura e il cui nome («Carta
    # d'identità.PDF») non può dire altro: si propone come tale finché il
    # contenuto letto non lo conferma o lo smentisce.
    identita_dal_nome = documento_identita_dal_nome(filename) or documento_identita_dal_nome(str(metadata.get("nome_originale") or ""))
    if identity is None and identita_dal_nome and (not has_extracted_text or len(str(extracted_text or "").strip()) < 400):
        identity = ContentIdentity(
            classification=DocumentCatalogClassification(
                role="documento_identita", label=identita_dal_nome, section="identita", confidence=78,
                evidence=("nome del file inequivoco di un documento di riconoscimento (scansione): il contenuto non è ancora leggibile" if not has_extracted_text else "nome del file inequivoco di un documento di riconoscimento (scansione): il testo letto è troppo breve per confermarlo") + " (art. 35 D.P.R. 445/2000)",
                tipo_documento=TipoDocumento.ALLEGATO, deposit_role="allegato", deposit_candidate=True,
            ),
            excerpt=filename[:240],
        )
        has_extracted_text = True  # l'esito nasce dal nome dichiarato, non dal testo: lo dice l'evidenza
    if not has_extracted_text:
        classification = _unindexed_content_classification(metadata_classification)
    else:
        content_classification = identity.classification if identity is not None else _classify_indexed_content(extracted_text)
        procedural_only = identity is None and str(content_classification.evidence or "").startswith("nome o OCR: regola presidio ")
        if procedural_only:
            content_classification = _procedural_only_content_classification(content_classification)
        classification = (
            content_classification
            if procedural_only or (content_classification.role != "da_verificare" and content_classification.confidence >= 75)
            else _insufficient_content_classification(metadata_classification)
        )
        if identity is None and not procedural_only and classification is content_classification and _solo_parola_nel_corpo(classification):
            classification = _keyword_only_content_classification(classification)
    busta_pct = classification.label == ETICHETTA_MESSAGGIO_DEPOSITO
    fonte_regola = identity.fonte if identity is not None and classification is identity.classification else ""
    # Le fonti della materia descrivono il profilo del fascicolo. Se il titolo
    # ha una norma identificativa, le prove della classe seguono quella regola.
    source_rows = profile_source_rows(profile_id) if profile_id and not busta_pct and not fonte_regola else []
    linked_ids = {row["id"] for row in source_rows}
    extra_ids = () if busta_pct else document_source_ids(classification.role, classification.section, profile_id)
    if fonte_regola:
        extra_ids = (fonte_regola, *_FONTI_COLLEGATE.get(fonte_regola, ()), *extra_ids)
    if context.get("_official_object_code") and not busta_pct:
        extra_ids += ("catalog_pst_xsd",)
    for source_id in extra_ids:
        if source_id in linked_ids:
            continue
        extra = catalog_source_row(source_id)
        if extra is None and source_id in _SOURCE_INDEX:
            source = _SOURCE_INDEX[source_id]
            extra = {"id": source_id, "label": source.get("title"), **source}
        if extra:
            source_rows.append(extra)
            linked_ids.add(source_id)
    has_manual_browser_evidence = any(row.get("source_type") == "browser_evidence" for row in source_rows)
    source_state = "manual_browser_evidence" if has_manual_browser_evidence else "verified_snapshot"
    confidence = int(classification.confidence)
    status = "proposed"
    review_reason = ""
    if not has_extracted_text:
        status = "review_required"
        source_state = "review_required"
        confidence = 0
        review_reason = "Il contenuto del documento non è ancora indicizzato nel repository SQL: non viene catalogato dal nome del file."
    elif not profile_id:
        status = "review_required"
        source_state = "review_required"
        confidence = min(confidence, 55)
        review_reason = "Profilo giuridico del fascicolo non determinabile dai dati strutturati."
    elif confidence < 75 or classification.role == "da_verificare":
        status = "review_required"
        source_state = "review_required"
        confidence = min(confidence, 69)
        review_reason = "Le evidenze del documento non consentono una catalogazione automatica affidabile."

    now = utc_now()
    candidate = DocumentCatalogCandidate(
        id=new_id("catalog-candidate"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
        assignment_id="", rank_number=1, profile_id=profile_id,
        document_nature=classification.role, document_label=classification.label,
        document_section=classification.section, deposit_role=classification.deposit_role,
        confidence=confidence, reason=f"{profile_reason}; {classification.evidence}", created_at=now,
    )
    evidence = [
        DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="document_metadata", locator="nome/metadati documento",
            excerpt=filename[:240], weight=35, content_sha256=document_sha256 or None, created_at=now,
        ),
        DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="fascicolo_context", locator="profilo fascicolo",
            excerpt=" · ".join(item for item in (str(context.get("area") or context.get("area_pratica") or ""), str(context.get("branca") or ""), str(context.get("sottobranca") or "")) if item)[:240],
            weight=45 if profile_id else 0, content_sha256=None, created_at=now,
        ),
    ]
    inferred_reason = str(context.get("_profile_inference_reason") or "").strip()
    if context.get("_official_object_code"):
        evidence.append(DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="fascicolo_context", locator="catalog_pst_xsd",
            excerpt=f"{context['_official_profile_reason']}. Schema: {context['_official_object_file']}"[:240],
            weight=90, content_sha256=context['_official_catalog_sha256'], created_at=now,
        ))
    inferred_documents = context.get("_profile_evidence_documents")
    if inferred_reason:
        names = inferred_documents if isinstance(inferred_documents, list) else []
        evidence.append(DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="extracted_text", locator="contenuto indicizzato concordante del fascicolo",
            excerpt=f"{inferred_reason}. Documenti: {', '.join(str(name) for name in names[:5])}"[:240],
            weight=70, content_sha256=None, created_at=now,
        ))
    if has_extracted_text:
        evidence.append(DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="document_identity" if identity is not None else "extracted_text",
            locator="intestazione e contenuto indicizzato" if identity is not None else "testo estratto SQL",
            excerpt=identity.excerpt if identity is not None else "Testo estratto disponibile e valutato dal resolver; il contenuto resta nel lettore interno.",
            weight=100 if identity is not None else 40, content_sha256=document_sha256 or None, created_at=now,
        ))
        for signal in ([] if metadata.get("archive_reading") else _procedural_signal_evidence(extracted_text)):
            signal.tenant_id = tenant_id
            signal.fascicolo_id = fascicolo_id
            signal.content_sha256 = document_sha256 or None
            signal.created_at = now
            evidence.append(signal)
        for locator, value in document_fields(extracted_text, classification.role):
            evidence.append(DocumentCatalogEvidence(
                id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
                assignment_id="", evidence_type="document_metadata", locator=f"campo:{locator}",
                excerpt=value, weight=0, content_sha256=document_sha256 or None, created_at=now,
            ))
    for row in source_rows:
        source_label = str(row.get("label") or "Fonte ufficiale").strip()
        source_status = str(row.get("verification_status") or "fonte da verificare").strip()
        evidence.append(DocumentCatalogEvidence(
            id=new_id("catalog-evidence"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", evidence_type="legal_source", locator=row["id"],
            excerpt=f"{source_label} — {source_status}"[:240], weight=20,
            content_sha256=str(row.get("snapshot_sha256") or "") or None, created_at=now,
        ))
    review = None
    if status == "review_required":
        review = DocumentCatalogReview(
            id=new_id("catalog-review"), tenant_id=tenant_id, fascicolo_id=fascicolo_id,
            assignment_id="", state="open", reason_code="insufficient_evidence" if profile_id else "missing_fascicolo_profile",
            reason=review_reason, resolved_by=None, resolution_note=None, created_at=now, resolved_at=None,
        )
    return CatalogResolution(
        profile_id=profile_id,
        legal_area=str(context.get("area") or context.get("area_pratica") or ""),
        legal_branch=str(context.get("branca") or context.get("branch") or ""),
        legal_subfamily=str(context.get("sottobranca") or context.get("subfamily") or ""),
        jurisdiction=str(context.get("giurisdizione") or context.get("tribunale") or ""),
        rite=str(context.get("rito") or context.get("tipo_procedimento") or ""),
        proceeding_phase=str(context.get("fase") or ""),
        document_nature=classification.role, document_label=classification.label,
        document_section=classification.section, deposit_role=classification.deposit_role,
        deposit_candidate=bool(classification.deposit_candidate), confidence=confidence,
        status=status, source_state=source_state,
        reason=f"{profile_reason}; {classification.evidence}", candidates=[candidate], evidence=evidence, review=review,
    )


def assert_full_family_matrix(rows: Iterable[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Restituisce eventuali contesti del corpus non risolti dal resolver."""

    missing: list[tuple[str, str, str]] = []
    for row in rows:
        key = (_normalise(row.get("area")), _normalise(row.get("branca")), _normalise(row.get("sottobranca")))
        if key not in FAMILY_PROFILE_BY_CONTEXT:
            missing.append((str(row.get("area") or ""), str(row.get("branca") or ""), str(row.get("sottobranca") or "")))
    return missing


__all__ = [
    "CatalogResolution", "FAMILY_PROFILE_BY_CONTEXT", "FAMILY_PROFILE_ROWS", "PROFILE_SOURCES",
    "INFERRED_PROFILE_CONTEXT_ALIASES", "REGISTRY_VERSION", "RESOLVER_VERSION", "assert_full_family_matrix",
    "infer_fascicolo_context_from_document_corpus", "profile_source_rows",
    "resolve_document_catalog", "resolve_profile",
]
