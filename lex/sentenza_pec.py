"""Verifica dei PDF di sentenza nelle comunicazioni del fascicolo e nella casella PEC."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from urllib.parse import quote


@dataclass
class SentenzaPec:
    nome: str
    href: str
    messaggio_href: str
    dati: bytes
    totale: int
    prima: object | None
    impronta: str
    riscontro_parte: str = "non_evidenziato"

    def metadati(self) -> SentenzaPec:
        return replace(self, dati=b"", prima=None)

    @property
    def download_href(self) -> str:
        separatore = "&" if "?" in self.href else "?"
        return f"{self.href}{separatore}download=1"


_TITOLO_SENTENZA = re.compile(
    r"^[ \t]*(?:la seguente[ \t]+)?s[ \t]*e[ \t]*n[ \t]*t[ \t]*e[ \t]*n[ \t]*z[ \t]*a"
    r"(?=[ \t]*(?:$|n\.|non definitiva\b|definitiva\b|parziale\b|[:.]))",
    re.I | re.M,
)
_FORMULA_SENTENZA = re.compile(
    r"\bha\s+(?:pronunciato|emesso)\s+(?:in pari data\s+)?(?:la\s+seguente\s+)?sentenza\b", re.I,
)


def _possibile_pdf(nome: str) -> bool:
    return nome.casefold().endswith((".pdf", ".p7m"))


def _righe_frontespizio(pagina) -> str:
    righe = []
    for blocco in getattr(pagina, "blocks", ()):
        testo = blocco.get("testo", "")
        if not testo:
            continue
        interruzioni = [0, *blocco.get("a_capo", ()), len(testo)]
        righe.extend(testo[inizio:fine].rstrip() for inizio, fine in zip(interruzioni, interruzioni[1:]))
    return "\n".join(righe) if righe else "\n".join(pagina.paragraphs)



def _intestazione_sentenza(testo: str, nome: str) -> bool:
    intestazione = re.split(
        r"\b(?:motivazione|motivi della decisione|ragioni della decisione|svolgimento del processo)\b"
        r"|\bP\.\s*Q\.\s*M\.(?=\s|$)",
        testo[:6000], maxsplit=1, flags=re.I,
    )[0]
    if _TITOLO_SENTENZA.search(intestazione) or _FORMULA_SENTENZA.search(intestazione):
        return True
    if not re.search(r"(?<![a-z])sentenz[ae]", nome, re.I):
        return False

    from pct.archivio_letture.natura_provvedimento import testo_di_sentenza

    return testo_di_sentenza(intestazione)



def _verifica_pdf(
    fascicolo, nome: str, dati: bytes, href: str, messaggio_href: str, impronta: str, *, cliente=None,
) -> SentenzaPec | None:
    from pct.pec_case_identity import document_case_identity_evidence
    from web.services.document_ocr_documento import conta_pagine, riconosci_pagina
    from web.services.document_tools import DocumentToolError
    from web.services.signed_attachment_preview import pdf_allegato_email
    from .sentenza_riscontro import riscontro_parte_sentenza

    anteprima = pdf_allegato_email(nome, dati)
    if anteprima is None:
        return None
    nome_pdf, dati_pdf = anteprima

    try:
        totale = conta_pagine(dati_pdf, nome_pdf)
        prima = riconosci_pagina(dati_pdf, nome_pdf, 1)
    except DocumentToolError:
        return None
    testo = "\n".join(prima.paragraphs)
    if not _intestazione_sentenza(_righe_frontespizio(prima), nome):
        return None
    prova = document_case_identity_evidence(testo, fascicolo)
    if not prova["complete_match"]:
        return None
    riscontro = riscontro_parte_sentenza(testo, fascicolo, cliente)
    if riscontro["conflitto"]:
        return None
    return SentenzaPec(nome, href, messaggio_href, dati_pdf, totale, prima, impronta, riscontro["stato"])


def iter_sentenze_eml_fascicolo_verificate(
    gestore, fascicolo, *, impronta_scelta: str = "", cliente=None,
) -> Iterator[SentenzaPec]:
    from pct.document_crypto import ChiaveDocumentiMancante, decrypt_doc
    from pct.email_client import GestioneEmailRicevute
    from web.bootstrap.fascicoli_document_helpers import percorso_documento_lettura
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.react_email_bridge import fascicolo_email_archiviate

    uniche: set[str] = set()
    for messaggio in fascicolo_email_archiviate(fascicolo):
        try:
            percorso = percorso_documento_lettura(gestore, fascicolo.id, messaggio["id"])
            if percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
                continue
            raw = decrypt_doc(percorso.read_bytes())
        except (ChiaveDocumentiMancante, OSError, LookupError, ValueError):
            continue
        if len(raw) > MAX_DOCUMENTO_BYTES:
            continue
        base = messaggio["href"].rsplit("/", 1)[0]
        for indice, allegato in enumerate(GestioneEmailRicevute._iter_allegati_da_eml(raw)):
            nome, dati, impronta = allegato["nome"], allegato["data"], allegato["sha256"]
            if impronta_scelta and impronta != impronta_scelta:
                continue
            if impronta in uniche or not _possibile_pdf(nome):
                continue
            href = f"{base}/allegati-eml/{indice}?impronta={impronta}"
            verificato = _verifica_pdf(fascicolo, nome, dati, href, messaggio["href"], impronta, cliente=cliente)
            if verificato:
                uniche.add(impronta)
                yield verificato
                if impronta_scelta:
                    return


def iter_sentenze_pec_verificate(
    fascicolo, anno: int, *, impronta_scelta: str = "", cliente=None,
) -> Iterator[SentenzaPec]:
    from pct.notifiche_legali import _email_is_from_office, _email_is_pct_deposit_receipt, _email_matches_fascicolo
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.email_mailbox_readonly import mailbox_reader
    from web.services.email_storage_runtime import create_email_mailbox
    from web.services.react_email_bridge import _attachment_rows
    from web.services.storage_runtime import get_request_storage_runtime
    from web.services.tenant_paths import tenant_data_path

    path = tenant_data_path("EMAIL_CASELLA_DB", "./email/casella.json", require_tenant=True)
    profile = get_request_storage_runtime(path)
    gestore = create_email_mailbox(db_path=path, load_catalog=False, allow_initialize=False)
    from pct.email_client import EmailRicevuta

    def messaggi_candidati():
        if profile.effective_mode == "JSON" and profile.selected_mode == "JSON":
            for mail in gestore._carica().values():
                if mail.cartella in {"INBOX", "ARCHIVIO"}:
                    yield mail.to_dict()
            return
        with mailbox_reader(path, expected_tenant=_tenant_runtime_label()) as repo:
            yield from repo.iter_candidates_for_judgment(anno, includi_generici=True)

    uniche: set[str] = set()
    for messaggio in messaggi_candidati():
        if not (_email_matches_fascicolo(messaggio, fascicolo) and _email_is_from_office(messaggio)):
            continue
        if _email_is_pct_deposit_receipt(messaggio):
            continue
        email = EmailRicevuta.from_dict(messaggio)
        for allegato in _attachment_rows(email, base_path="/email"):
            nome = allegato["name"]
            if not _possibile_pdf(nome):
                continue
            indice = allegato["index"]
            info = email.allegati[indice]
            if gestore._size_allegato_info(info) > MAX_DOCUMENTO_BYTES:
                continue
            try:
                percorso = gestore.percorso_allegato(email, indice)
                if percorso and percorso.stat().st_size > MAX_DOCUMENTO_BYTES:
                    continue
            except FileNotFoundError:
                # L'archiviazione della casella può spostare l'allegato nel frattempo.
                pass
            except OSError:
                continue
            try:
                dati = gestore.leggi_allegato(email, indice)
            except OSError:
                continue
            if not dati or len(dati) > MAX_DOCUMENTO_BYTES:
                continue
            impronta = hashlib.sha256(dati).hexdigest()
            if impronta in uniche or (impronta_scelta and impronta != impronta_scelta):
                continue
            href_messaggio = f"/email/messaggio/{quote(str(email.id), safe='')}"
            href = f"{allegato['viewHref']}?impronta={impronta}"
            verificato = _verifica_pdf(fascicolo, nome, dati, href, href_messaggio, impronta, cliente=cliente)
            if verificato:
                uniche.add(impronta)
                yield verificato
                if impronta_scelta:
                    return
