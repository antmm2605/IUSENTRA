"""
pct/fattura_pa.py — Generazione XML FatturaPA 1.2 (FPR12/FPA12).

Produce il file XML conforme allo standard SDI dell'Agenzia delle Entrate
a partire da una Parcella esistente, pronto per l'invio manuale tramite:
  - Portale "Fatture e Corrispettivi" (fatture.entrate.gov.it)
  - Provider intermediari (Aruba, Teamsystem, Namirial, ecc.)

Riferimenti normativi:
  - DPR 633/1972 (IVA)
  - D.Lgs. 127/2015 (fatturazione elettronica)
  - Specifiche tecniche SdI/FatturaPA correnti per tracciato FPR12/FPA12
"""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from lxml import etree
from pct.economico_context import causale_documento_economico

if TYPE_CHECKING:
    from pct.fatturazione import Parcella
    from pct.clienti import Cliente

# Namespace FatturaPA
_NS = "http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2"
_NSMAP = {"p": _NS}

# Il tracciato ufficiale ammette Basic Latin e Latin-1, non la punteggiatura
# tipografica Unicode. Conserviamo il testo nel documento, adattando solo XML.
_XML_PUNCTUATION = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201c": '"', "\u201d": '"',
    "\u201e": '"', "\u2026": "...", "\u2022": "*", "\u202f": " ", "\u20ac": "EUR",
})

# Codice regime fiscale (RF01 = ordinario, RF19 = forfettario)
REGIME_ORDINARIO   = "RF01"
REGIME_FORFETTARIO = "RF19"
REGIME_MINIMO      = "RF02"

# Modalità di pagamento
MP_BONIFICO      = "MP05"
MP_CONTANTI      = "MP01"
MP_ASSEGNO       = "MP02"
MP_CARTA         = "MP08"
MP_PAYPAL        = "MP12"
MP_SATISPAY      = "MP23"

_METODO_MAP = {
    "Bonifico bancario": MP_BONIFICO,
    "Contanti":          MP_CONTANTI,
    "Assegno":           MP_ASSEGNO,
    "Carta di credito":  MP_CARTA,
    "PayPal":            MP_PAYPAL,
}

_TIPO_CASSA_MAP = {
    "": "TC01",
    "CAF": "TC01",  # Alias storico interno IUSENTRA: Cassa Forense avvocati.
    "AVVOCATI": "TC01",
}



class FatturaPAValidationError(ValueError):
    """Il tracciato non supera lo schema ufficiale installato localmente."""


class _FatturaPASchemaResolver(etree.Resolver):
    def resolve(self, url, public_id, context):
        if url.endswith("xmldsig-core-schema.xsd"):
            return self.resolve_filename(str(Path(__file__).parent / "data/fatturapa/xmldsig-core-schema.xsd"), context)
        raise OSError("Dipendenza dello schema FatturaPA non disponibile localmente.")


@lru_cache(maxsize=1)
def _fattura_pa_schema():
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    parser.resolvers.add(_FatturaPASchemaResolver())
    schema_path = Path(__file__).parent / "data/fatturapa/Schema_VFPR12_v1.2.3.xsd"
    # Il documento principale è letto direttamente; solo gli import sono risolti.
    with schema_path.open("rb") as stream:
        schema_document = etree.parse(stream, parser, base_url=str(schema_path))
    return etree.XMLSchema(schema_document)


def valida_xml_fattura_pa(payload: bytes) -> None:
    """Valida offline; non trasmette testo, documenti o dati dello studio."""
    parser = etree.XMLParser(no_network=True, resolve_entities=False)
    try:
        root = etree.fromstring(payload, parser)
        _fattura_pa_schema().assertValid(root)
    except etree.DocumentInvalid as exc:
        paths = list(dict.fromkeys(error.path or "Documento" for error in exc.error_log))
        raise FatturaPAValidationError(
            "XML FatturaPA non conforme: controlla i campi " + ", ".join(paths[:5]) + "."
        ) from exc
    except (etree.XMLSyntaxError, etree.XMLSchemaParseError, OSError) as exc:
        raise FatturaPAValidationError("Validazione XML FatturaPA non disponibile: documento non preparato per la firma o l’invio.") from exc


def _el(parent: etree._Element, tag: str, text: str = "") -> etree._Element:
    """Crea e aggiunge un sub-element, omette se text è vuoto."""
    # Lo schema FPR12 qualifica soltanto la radice; i figli sono senza namespace.
    e = etree.SubElement(parent, tag)
    if text:
        e.text = str(text).translate(_XML_PUNCTUATION)
    return e


def _progressivo(parcella_numero: str) -> str:
    """Deriva il ProgressivoInvio dal numero parcella (es. '2025/001' → '2025001')."""
    return parcella_numero.replace("/", "").replace("-", "")


def _snapshot(parcella: "Parcella") -> dict:
    raw = getattr(parcella, "dati_personalizzati", None)
    return raw if isinstance(raw, dict) else {}


def _section(data: dict, name: str) -> dict:
    raw = data.get(name)
    return raw if isinstance(raw, dict) else {}


def _clean(value: object, limit: int = 0) -> str:
    text = str(value or "").strip()
    if limit > 0:
        return text[:limit]
    return text


def _matches_person_label(value: object, nome: str, cognome: str) -> bool:
    normalized = " ".join(str(value or "").casefold().split())
    if not normalized or not (nome or cognome):
        return False
    forward = " ".join(part for part in (nome, cognome) if part).casefold()
    reverse = " ".join(part for part in (cognome, nome) if part).casefold()
    return normalized in {forward, reverse}


def _digits(value: object, limit: int = 0) -> str:
    digits = re.sub(r"\D+", "", _clean(value))
    if limit > 0:
        return digits[:limit]
    return digits


def _country_code(value: object) -> str:
    raw = _clean(value).upper()
    if not raw or raw in {"IT", "ITALIA"}:
        return "IT"
    return raw[:2] if len(raw) >= 2 else "IT"


def _tipo_cassa_forense(value: object) -> str:
    raw = _clean(value).upper()
    if raw.startswith("TC") and len(raw) == 4:
        return raw
    return _TIPO_CASSA_MAP.get(raw, "TC01")


def genera_xml_fattura_pa(
    parcella: "Parcella",
    cliente: "Cliente",
    studio_nome: str,
    studio_piva: str,
    studio_cf: str,
    studio_indirizzo: str = "",
    regime_fiscale: str = REGIME_ORDINARIO,
    codice_destinatario: str = "0000000",
    pec_destinatario: str = "",
) -> bytes:
    """
    Genera il file XML FatturaPA 1.2 (FPR12) per una parcella.

    Args:
        parcella:            Oggetto Parcella da convertire.
        cliente:             Oggetto Cliente destinatario.
        studio_nome:         Denominazione dello studio (cedente).
        studio_piva:         P.IVA dello studio (11 cifre).
        studio_cf:           Codice fiscale dello studio.
        studio_indirizzo:    Indirizzo completo dello studio.
        regime_fiscale:      Codice regime IVA (default RF01 = ordinario).
        codice_destinatario: Codice SDI a 7 char del destinatario
                             (usare '0000000' con PEC).
        pec_destinatario:    PEC del destinatario (se CodiceDestinatario='0000000').

    Returns:
        XML in bytes (UTF-8) pronto per il salvataggio come .xml.
    """
    snapshot = _snapshot(parcella)
    transmission = _section(snapshot, "transmission")
    studio_snapshot = _section(snapshot, "studio")
    recipient_snapshot = _section(snapshot, "recipient")
    document_snapshot = _section(snapshot, "document")
    payment_snapshot = _section(snapshot, "payment")

    regime_fiscale = _clean(document_snapshot.get("regime_fiscale") or regime_fiscale or REGIME_ORDINARIO, 4) or REGIME_ORDINARIO
    studio_piva = _digits(studio_snapshot.get("partita_iva") or studio_piva, 11)
    studio_cf = _clean(studio_snapshot.get("codice_fiscale") or studio_cf, 16)
    studio_indirizzo = _clean(studio_snapshot.get("indirizzo_completo") or studio_indirizzo, 240)
    studio_nome_pf = _clean(studio_snapshot.get("nome"), 60)
    studio_cognome_pf = _clean(studio_snapshot.get("cognome"), 60)
    studio_denominazione = _clean(studio_snapshot.get("denominazione"), 80)
    if _matches_person_label(studio_denominazione, studio_nome_pf, studio_cognome_pf):
        studio_denominazione = ""
    if not studio_denominazione and not (studio_nome_pf or studio_cognome_pf):
        studio_denominazione = _clean(studio_snapshot.get("nome_denominazione") or studio_nome, 80)
    recipient_country = _country_code(recipient_snapshot.get("nazione"))
    recipient_piva = _digits(recipient_snapshot.get("partita_iva") or getattr(cliente, "partita_iva", ""), 16)
    recipient_cf = _clean(recipient_snapshot.get("codice_fiscale") or getattr(cliente, "codice_fiscale", ""), 16)
    recipient_nome = _clean(recipient_snapshot.get("nome") or getattr(cliente, "nome", ""), 60)
    recipient_cognome = _clean(recipient_snapshot.get("cognome") or getattr(cliente, "cognome", ""), 60)
    recipient_denominazione = _clean(
        recipient_snapshot.get("denominazione") or getattr(cliente, "ragione_sociale", ""),
        80,
    )
    if _matches_person_label(recipient_denominazione, recipient_nome, recipient_cognome):
        recipient_denominazione = ""
    if not recipient_denominazione and not (recipient_nome or recipient_cognome):
        recipient_denominazione = _clean(
            recipient_snapshot.get("nome_denominazione") or getattr(cliente, "nome_completo", ""),
            80,
        )
    recipient_address = _clean(recipient_snapshot.get("indirizzo_completo"))
    if not recipient_address and cliente:
        indirizzo_cliente = getattr(cliente, "indirizzo_sede_legale", None) or getattr(cliente, "indirizzo_residenza", None)
        recipient_address = str(indirizzo_cliente or "")
    codice_destinatario = _clean(recipient_snapshot.get("codice_destinatario") or codice_destinatario or "0000000", 7) or "0000000"
    pec_destinatario = _clean(
        recipient_snapshot.get("pec")
        or pec_destinatario
        or (getattr(getattr(cliente, "recapiti", None), "pec", "") if cliente else ""),
        256,
    )
    progressivo_invio = _clean(transmission.get("codice_invio"), 10) or _progressivo(parcella.numero)
    trasmittente_fiscale = _clean(
        transmission.get("identificativo_fiscale")
        or studio_snapshot.get("codice_fiscale")
        or studio_snapshot.get("partita_iva")
        or studio_piva
        or studio_cf,
        16,
    )
    tipo_documento = _clean(document_snapshot.get("tipo_documento"), 4) or "TD01"
    tipo_cassa = _tipo_cassa_forense(document_snapshot.get("cassa_previdenziale"))
    modalita_pagamento_label = _clean(payment_snapshot.get("modalita_pagamento_label") or payment_snapshot.get("modalita_pagamento"))
    modalita_pagamento_codice = _clean(payment_snapshot.get("modalita_pagamento_codice"), 4)
    importo_pagamento_raw = _clean(payment_snapshot.get("importo_pagamento"))
    importo_pagamento = parcella.totale
    if importo_pagamento_raw:
        try:
            importo_pagamento = float(importo_pagamento_raw.replace(",", "."))
        except ValueError:
            importo_pagamento = parcella.totale

    root = etree.Element(f"{{{_NS}}}FatturaElettronica", nsmap=_NSMAP)
    root.set("versione", "FPR12")
    header = _el(root, "FatturaElettronicaHeader")

    dt = _el(header, "DatiTrasmissione")
    id_tx = _el(dt, "IdTrasmittente")
    _el(id_tx, "IdPaese", "IT")
    _el(id_tx, "IdCodice", trasmittente_fiscale[:16])
    _el(dt, "ProgressivoInvio", progressivo_invio)
    _el(dt, "FormatoTrasmissione", "FPR12")
    _el(dt, "CodiceDestinatario", codice_destinatario.upper().ljust(7, "0")[:7])
    if _clean(transmission.get("telefono")) or _clean(transmission.get("email")):
        contatti_tx = _el(dt, "ContattiTrasmittente")
        if _clean(transmission.get("telefono")):
            _el(contatti_tx, "Telefono", _digits(transmission.get("telefono"), 12))
        if _clean(transmission.get("email")):
            _el(contatti_tx, "Email", _clean(transmission.get("email"), 256))
    if pec_destinatario:
        _el(dt, "PECDestinatario", pec_destinatario)

    cp = _el(header, "CedentePrestatore")
    da_cp = _el(cp, "DatiAnagrafici")
    if studio_piva:
        ifiva = _el(da_cp, "IdFiscaleIVA")
        _el(ifiva, "IdPaese", "IT")
        _el(ifiva, "IdCodice", studio_piva[:11])
    if studio_cf:
        _el(da_cp, "CodiceFiscale", studio_cf[:16])
    ana_cp = _el(da_cp, "Anagrafica")
    if studio_denominazione:
        _el(ana_cp, "Denominazione", studio_denominazione)
    else:
        _el(ana_cp, "Nome", studio_nome_pf[:60])
        _el(ana_cp, "Cognome", studio_cognome_pf[:60])
    _el(da_cp, "RegimeFiscale", regime_fiscale)
    sede_cp = _el(cp, "Sede")
    _split_indirizzo(sede_cp, studio_indirizzo, nazione="IT")

    cc = _el(header, "CessionarioCommittente")
    da_cc = _el(cc, "DatiAnagrafici")
    if recipient_piva:
        ifiva_cl = _el(da_cc, "IdFiscaleIVA")
        _el(ifiva_cl, "IdPaese", recipient_country)
        _el(ifiva_cl, "IdCodice", recipient_piva[:16])
    if recipient_cf:
        _el(da_cc, "CodiceFiscale", recipient_cf[:16])
    ana_cc = _el(da_cc, "Anagrafica")
    if recipient_denominazione:
        _el(ana_cc, "Denominazione", recipient_denominazione)
    elif recipient_nome or recipient_cognome:
        _el(ana_cc, "Nome", recipient_nome[:60])
        _el(ana_cc, "Cognome", recipient_cognome[:60])
    else:
        _el(ana_cc, "Denominazione", "Cliente")
    sede_cc = _el(cc, "Sede")
    _split_indirizzo(sede_cc, recipient_address, nazione=recipient_country)

    body = _el(root, "FatturaElettronicaBody")
    dg = _el(body, "DatiGenerali")
    dgd = _el(dg, "DatiGeneraliDocumento")
    _el(dgd, "TipoDocumento", tipo_documento)
    _el(dgd, "Divisa", "EUR")
    _el(dgd, "Data", _clean(document_snapshot.get("data_documento") or parcella.data_emissione, 10))
    _el(dgd, "Numero", parcella.numero)

    iva_applicabile = bool(getattr(parcella, "iva_applicabile", getattr(parcella, "applica_iva", False)))
    aliquota_iva = float(getattr(parcella, "aliquota_iva", 22.0) or 22.0) if iva_applicabile else 0.0
    aliquota_iva_xml = f"{aliquota_iva:.2f}"

    if parcella.applica_ritenuta and parcella.ritenuta > 0:
        dr = _el(dgd, "DatiRitenuta")
        _el(dr, "TipoRitenuta", "RT01")
        _el(dr, "ImportoRitenuta", f"{parcella.ritenuta:.2f}")
        _el(dr, "AliquotaRitenuta", "20.00")
        # Codici del mod. CU (XSD FatturaPA, CausalePagamentoType): «A» = prestazioni di lavoro
        # autonomo rientranti nell'esercizio di arte o professione abituale (istruzioni CU 2026,
        # Agenzia delle Entrate); «P» riguarda i non residenti per l'uso di attrezzature.
        _el(dr, "CausalePagamento", "A")

    # Bollo virtuale (art. 6 D.M. 17/06/2014): dovuto per legge o per scelta salvata sul documento.
    if parcella.bollo > 0:
        db = _el(dgd, "DatiBollo")
        _el(db, "BolloVirtuale", "SI")
        _el(db, "ImportoBollo", f"{parcella.bollo:.2f}")

    if parcella.applica_cassa and parcella.cassa_forense > 0:
        dcp = _el(dgd, "DatiCassaPrevidenziale")
        _el(dcp, "TipoCassa", tipo_cassa)
        _el(dcp, "AlCassa", "4.00")
        _el(dcp, "ImportoContributoCassa", f"{parcella.cassa_forense:.2f}")
        _el(dcp, "ImponibileCassa", f"{parcella.imponibile:.2f}")
        _el(dcp, "AliquotaIVA", aliquota_iva_xml)
        if parcella.applica_ritenuta:
            _el(dcp, "Ritenuta", "SI")
        if not iva_applicabile:
            _el(dcp, "Natura", "N2.2")

    _el(dgd, "ImportoTotaleDocumento", f"{parcella.totale_documento:.2f}")
    causale = causale_documento_economico(
        _clean(document_snapshot.get("causale_oggetto") or parcella.note, 2000),
        getattr(parcella, "log_calcolo", None),
    )
    if causale:
        _el(dgd, "Causale", causale[:200])

    riferimento = document_snapshot.get("fattura_collegata")
    if tipo_documento == "TD04" and isinstance(riferimento, dict):
        numero_origine = _clean(riferimento.get("numero"))
        data_origine = _clean(riferimento.get("data"))
        if not 1 <= len(numero_origine) <= 20 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data_origine):
            raise FatturaPAValidationError("Riferimento della fattura collegata incompleto.")
        collegamento = _el(dg, "DatiFattureCollegate")
        _el(collegamento, "IdDocumento", numero_origine)
        _el(collegamento, "Data", data_origine)

    dbs = _el(body, "DatiBeniServizi")
    aliquota = aliquota_iva_xml
    natura = "" if iva_applicabile else "N2.2"
    line_number = 1
    for voce in parcella.voci:
        dl = _el(dbs, "DettaglioLinee")
        _el(dl, "NumeroLinea", str(line_number))
        _el(dl, "Descrizione", voce.descrizione[:1000])
        _el(dl, "Quantita", f"{voce.quantita:.2f}")
        _el(dl, "PrezzoUnitario", f"{voce.prezzo_unitario:.8f}")
        _el(dl, "PrezzoTotale", f"{voce.importo:.2f}")
        if str(getattr(voce, "tipo", "ONORARIO") or "ONORARIO").upper() == "ANTICIPO":
            _el(dl, "AliquotaIVA", "0.00")
            _el(dl, "Natura", "N1")
        else:
            _el(dl, "AliquotaIVA", aliquota)
            if natura:
                _el(dl, "Natura", natura)
        line_number += 1

    if getattr(parcella, "spese_generali", 0.0) > 0:
        dl_spese = _el(dbs, "DettaglioLinee")
        _el(dl_spese, "NumeroLinea", str(line_number))
        _el(dl_spese, "Descrizione", f"Spese generali {float(getattr(parcella, 'percentuale_spese_generali', 0.0) or 0.0):.0f}%")
        _el(dl_spese, "Quantita", "1.00")
        _el(dl_spese, "PrezzoUnitario", f"{parcella.spese_generali:.8f}")
        _el(dl_spese, "PrezzoTotale", f"{parcella.spese_generali:.2f}")
        _el(dl_spese, "AliquotaIVA", aliquota)
        if natura:
            _el(dl_spese, "Natura", natura)
        line_number += 1

    bollo_rivalsa = float(getattr(parcella, "bollo_addebitato", 0.0) or 0.0)
    if bollo_rivalsa > 0:
        # Rivalsa del bollo al cliente: somma esclusa dalla base IVA (art. 15 D.P.R. 633/1972).
        dl_bollo = _el(dbs, "DettaglioLinee")
        _el(dl_bollo, "NumeroLinea", str(line_number))
        _el(dl_bollo, "Descrizione", "Rimborso imposta di bollo (art. 15 D.P.R. 633/1972)")
        _el(dl_bollo, "Quantita", "1.00")
        _el(dl_bollo, "PrezzoUnitario", f"{bollo_rivalsa:.8f}")
        _el(dl_bollo, "PrezzoTotale", f"{bollo_rivalsa:.2f}")
        _el(dl_bollo, "AliquotaIVA", "0.00")
        _el(dl_bollo, "Natura", "N1")
        line_number += 1

    dr_rie = _el(dbs, "DatiRiepilogo")
    _el(dr_rie, "AliquotaIVA", aliquota)
    if natura:
        _el(dr_rie, "Natura", natura)
        riferimento_normativo = (
            "Operazione in franchigia IVA ex art. 1, co. 54-89, L. 190/2014"
            if regime_fiscale == REGIME_FORFETTARIO
            else "Operazione non soggetta ad IVA in base al regime fiscale applicato"
        )
    _el(dr_rie, "ImponibileImporto", f"{parcella.base_iva:.2f}")
    _el(dr_rie, "Imposta", f"{parcella.iva:.2f}")
    _el(dr_rie, "EsigibilitaIVA", _clean(document_snapshot.get("esigibilita_iva"), 1) or "I")
    if natura:
        _el(dr_rie, "RiferimentoNormativo", riferimento_normativo)
    escluse_art15 = round(parcella.totale_anticipazioni + bollo_rivalsa, 2)
    if escluse_art15 > 0:
        dr_art15 = _el(dbs, "DatiRiepilogo")
        _el(dr_art15, "AliquotaIVA", "0.00")
        _el(dr_art15, "Natura", "N1")
        _el(dr_art15, "ImponibileImporto", f"{escluse_art15:.2f}")
        _el(dr_art15, "Imposta", "0.00")
        _el(dr_art15, "RiferimentoNormativo", "Anticipazioni escluse ex art. 15 DPR 633/1972")

    dp = _el(body, "DatiPagamento")
    _el(dp, "CondizioniPagamento", "TP02")
    ddp = _el(dp, "DettaglioPagamento")
    codice_mp = modalita_pagamento_codice or _METODO_MAP.get(modalita_pagamento_label or parcella.metodo_pagamento or "", MP_BONIFICO)
    if _clean(payment_snapshot.get("beneficiario")):
        _el(ddp, "Beneficiario", _clean(payment_snapshot.get("beneficiario"), 200))
    _el(ddp, "ModalitaPagamento", codice_mp)
    giorni_termini = _digits(payment_snapshot.get("giorni_termini"), 3)
    if giorni_termini:
        _el(ddp, "GiorniTerminiPagamento", giorni_termini)
    data_scadenza_pagamento = _clean(payment_snapshot.get("data_decorrenza") or parcella.data_scadenza, 10)
    if data_scadenza_pagamento:
        _el(ddp, "DataScadenzaPagamento", data_scadenza_pagamento)
    _el(ddp, "ImportoPagamento", f"{importo_pagamento:.2f}")
    if _clean(payment_snapshot.get("istituto_finanziario")):
        _el(ddp, "IstitutoFinanziario", _clean(payment_snapshot.get("istituto_finanziario"), 80))
    if _clean(payment_snapshot.get("iban")):
        _el(ddp, "IBAN", _clean(payment_snapshot.get("iban"), 34))
    if _clean(payment_snapshot.get("bic_swift")):
        _el(ddp, "BIC", _clean(payment_snapshot.get("bic_swift"), 11))

    xml_bytes = etree.tostring(root, pretty_print=True,
                              xml_declaration=True, encoding="UTF-8", standalone=True)
    valida_xml_fattura_pa(xml_bytes)
    return xml_bytes


def progressivo_file_fattura_pa(number: str) -> str:
    """Codifica bijettiva della numerazione nativa, senza tagli o hash.

    Il dominio 2000–2100 coincide con la numerazione configurabile IUSENTRA.
    La fascia iniziale alfabetica separa i nuovi codici dai vecchi YYNNN.
    """
    raw = str(number or "").strip()
    match = re.fullmatch(r"(20[0-9]{2}|2100)/([0-9]+)", raw)
    if match:
        year, sequence = map(int, match.groups())
        if not 1 <= sequence < 400_000:
            raise FatturaPAValidationError("Numero fattura fuori dal dominio del progressivo XML: nessun nome file troncato.")
        value = 10 * 36**4 + (year - 2000) * 400_000 + sequence
        alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        encoded = ""
        while value:
            value, remainder = divmod(value, 36)
            encoded = alphabet[remainder] + encoded
        return encoded.rjust(5, "0")
    if re.fullmatch(r"[A-Za-z0-9]{1,5}", raw):
        return raw
    raise FatturaPAValidationError("Progressivo XML non valido: sono ammessi da uno a cinque caratteri alfanumerici, senza troncamento.")


def nome_file_fattura_pa(studio_piva: str, progressivo: str, *, paese: str = "IT") -> str:
    """Nome SdI: identificativo del trasmittente e progressivo alfanumerico."""
    codice = str(studio_piva or "").strip().upper()
    country = str(paese or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", country) or not re.fullmatch(r"[A-Z0-9]{1,28}", codice):
        raise FatturaPAValidationError("Identificativo fiscale del trasmittente XML non valido: controlla i dati dello studio.")
    return f"{country}{codice}_{progressivo_file_fattura_pa(progressivo)}.xml"


# ---------------------------------------------------------------- helpers

def _split_indirizzo(parent: etree._Element, indirizzo: str, *, nazione: str = "IT") -> None:
    """
    Parsa un indirizzo libero e popola i campi Sede FatturaPA.
    Formato atteso: "Via Roma 1, 20100 Milano (MI)"
    """
    if not indirizzo:
        _el(parent, "Indirizzo", "Via (non specificata)")
        _el(parent, "CAP", "00000")
        _el(parent, "Comune", "Non specificato")
        _el(parent, "Nazione", nazione or "IT")
        return

    parti = [p.strip() for p in indirizzo.split(",")]
    via = parti[0] if parti else indirizzo
    _el(parent, "Indirizzo", via[:60])

    cap = ""
    comune = ""
    provincia = ""
    if len(parti) > 1:
        resto = parti[1].strip()
        # Cerca CAP (5 cifre)
        import re
        m_cap = re.search(r"\b(\d{5})\b", resto)
        if m_cap:
            cap = m_cap.group(1)
            resto = resto[m_cap.end():].strip()
        # Cerca provincia (XX) o (XX)
        m_prov = re.search(r"\(([A-Z]{2})\)", resto)
        if m_prov:
            provincia = m_prov.group(1)
            comune = resto[:m_prov.start()].strip()
        else:
            comune = resto

    _el(parent, "CAP",      cap or "00000")
    _el(parent, "Comune",   comune[:60] or "Non specificato")
    if provincia:
        _el(parent, "Provincia", provincia[:2])
    _el(parent, "Nazione", nazione or "IT")
