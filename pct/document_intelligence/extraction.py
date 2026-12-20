"""Estrazione testo best-effort per documenti leggibili da Lex."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from shutil import which
from typing import Any
from xml.etree import ElementTree as ET

from .busta_cifrata import CODICE_BUSTA_CIFRATA, NOTA_BUSTA_CIFRATA, e_busta_cifrata
from .models import DocumentAIPageText
from .pdf_quality import has_only_signature_text, repair_pdf_cid_placeholders, score_extracted_text_quality
from pct.formatting import format_datetime_it


_TEXT_EXTENSIONS = {"txt", "xml", "json", "csv"}
_HTML_EXTENSIONS = {"html", "htm"}
_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp"}


def _format_email_datetime_visible(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return format_datetime_it(parsedate_to_datetime(raw), include_timezone=True)
    except (TypeError, ValueError, IndexError, OverflowError):
        return format_datetime_it(raw, include_timezone=True) or raw


@dataclass(slots=True)
class ExtractionResult:
    ok: bool
    text: str
    pages: list[DocumentAIPageText]
    extraction_engine: str
    warnings: list[str] = field(default_factory=list)
    error_code: str = ""
    error_message: str = ""
    identity_recoveries: list[DocumentAIPageText] = field(default_factory=list)
    identity_sources: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class DocumentAITextExtractionResult:
    text: str
    pages: list[DocumentAIPageText]
    extraction_engine: str
    page_count: int | None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def extract_document_text(file_path: str | Path, file_type: str) -> DocumentAITextExtractionResult:
    try:
        content = Path(file_path).read_bytes()
    except OSError as exc:
        return DocumentAITextExtractionResult(
            text="",
            pages=[],
            extraction_engine="read_failed",
            page_count=None,
            warnings=["File non leggibile per l'estrazione testo."],
            error=str(exc),
        )
    result = extract_text_from_document(content, Path(file_path).name, file_type)
    return DocumentAITextExtractionResult(
        text=result.text,
        pages=result.pages,
        extraction_engine=result.extraction_engine,
        page_count=len(result.pages) if result.pages else None,
        warnings=list(result.warnings),
        error=None if result.ok else result.error_message or result.error_code or "Estrazione non completata.",
    )


def extract_text_from_document(content: bytes, filename: str, file_type: str, *, identity_scan: bool = False) -> ExtractionResult:
    """Legge il documento; se il contenuto è difettoso prova a ripararne una copia di lettura e la rilegge.

    L'originale non cambia mai (art. 20 CAD): la riparazione lavora su una copia in memoria e il risultato
    dichiara lo strumento usato (``pct/document_intelligence/riparazione``).
    """
    result = _extract_text_from_document(content, filename, file_type, identity_scan=identity_scan)
    # Byte estranei prima dell'intestazione: il file «non sembra un PDF» e si leggerebbero byte, non il testo.
    pdf_sporco = "pdf-mismatch" in result.extraction_engine and b"%PDF-" in content[:4096]
    if result.ok and not pdf_sporco:
        return result
    from .riparazione.lettura import rileggi_da_copia_riparata

    if pdf_sporco:
        result = ExtractionResult(ok=False, text="", pages=[], extraction_engine=result.extraction_engine,
                                  warnings=list(result.warnings), error_code="pdf_header_displaced",
                                  error_message="Il PDF ha byte estranei prima dell'intestazione.")
    return rileggi_da_copia_riparata(
        content, filename, file_type, result,
        lambda copia, nome, tipo: extract_text_from_document(copia, nome, tipo, identity_scan=identity_scan))


def _extract_text_from_document(content: bytes, filename: str, file_type: str, *, identity_scan: bool = False) -> ExtractionResult:
    from pct.document_crypto import ENC_MAGIC, decrypt_doc

    if content.startswith(ENC_MAGIC):
        # File conservato cifrato (AES-256-GCM a riposo) passato senza decifrarlo:
        # leggerne i byte produceva «PCTENC…» come testo del documento, e per un
        # .pdf.p7m la busta firmata non si apriva mai. Si decifra qui; senza
        # chiave la lettura fallisce dichiarandolo, mai con testo spazzatura.
        try:
            content = decrypt_doc(content)
        except Exception as exc:
            return ExtractionResult(
                ok=False, text="", pages=[], extraction_engine="document-crypto",
                error_code="encrypted_document", error_message=f"Documento cifrato non decifrabile: {exc}",
            )
    if _is_cades_signature_name(filename):
        payload, payload_name, unwrap_warnings = _unwrap_p7m_payload(content, filename)
        payload_type = _file_type_from_payload(payload, payload_name, fallback=file_type)
        result = (extract_text_from_document(payload, payload_name, payload_type, identity_scan=True)
                  if identity_scan else extract_text_from_document(payload, payload_name, payload_type))
        if not result.ok and not _looks_like_pdf(payload):
            fallback = _extract_binary_best_effort(
                payload,
                payload_type or "cades",
                base_warnings=list(result.warnings),
            )
            if fallback.ok:
                result = fallback
        result.warnings[:0] = unwrap_warnings
        if result.extraction_engine and not result.extraction_engine.startswith("cades:"):
            result.extraction_engine = f"cades:{result.extraction_engine}"
        return result

    ext = str(file_type or "").lower().lstrip(".")
    if ext == "enc" or (ext == "bin" and e_busta_cifrata(filename)):
        return _busta_cifrata_non_applicabile()
    # Il nome storico può essere .pdf o .bin mentre il payload è una PEC EML.
    # Le intestazioni MIME prevalgono sull'estensione per evitare un recupero
    # binario che scambi il contenitore per il testo dell'atto.
    if ext != "eml":
        from email.parser import BytesHeaderParser
        headers = BytesHeaderParser(policy=policy.default).parsebytes(content[:65536])
        if headers.get("From") and headers.get("Subject") and headers.get("MIME-Version"):
            return _extract_eml(content)
    if ext == "p7s":
        from .container_metadata import extract_cms_metadata
        return extract_cms_metadata(content)
    if ext == "bin":
        # Le importazioni storiche possono conservare l'oggetto della PEC
        # come nome file. Il MIME si riconosce dalle intestazioni reali.
        from email.parser import BytesHeaderParser
        headers = BytesHeaderParser(policy=policy.default).parsebytes(content[:65536])
        if headers.get("From") and headers.get("Subject") and headers.get("MIME-Version"):
            return _extract_eml(content)
    if ext == "bin":
        # Sorgenti storiche: il nome originario conserva il formato prima di .bin.
        original = str(filename).lower().removesuffix(".bin")
        native_type = Path(original).suffix.lstrip(".")
        if native_type in {"ods", "odp", "pptx", "webp"}:
            ext = native_type
    if ext in {"ods", "odp", "pptx"}:
        from .office_native_text import extract_office_native_text
        return extract_office_native_text(content, ext)
    if ext == "pdf":
        if not _looks_like_pdf(content):
            # Gli archivi storici possono conservare una busta CAdES con
            # nome .pdf. Leggere il payload, mai le stringhe binarie della
            # firma come se fossero il testo dell'atto.
            if content.startswith(b"\x30"):
                payload, payload_name, warnings = _unwrap_p7m_payload(content, filename + ".p7m")
                if payload != content and _looks_like_pdf(payload):
                    result = extract_text_from_document(payload, payload_name, "pdf")
                    result.extraction_engine = "cades:" + result.extraction_engine
                    result.warnings[:0] = warnings
                    return result
                return ExtractionResult(
                    ok=False, text="", pages=[], extraction_engine="cades:pdf_payload_unavailable",
                    error_code="pdf_payload_unavailable",
                    error_message="Il contenuto PDF della busta firmata non è leggibile.",
                )
            return _extract_mislabeled_pdf(content, filename)
        from .pdf_inspector_engine import extract_pdf_inspected
        from .catalog_identita_personale import documento_identita_dal_nome
        return extract_pdf_inspected(content, identity_scan=identity_scan or bool(documento_identita_dal_nome(filename)))
    if ext == "docx":
        return _extract_docx(content)
    if ext == "doc":
        return _extract_doc(content)
    if ext in _TEXT_EXTENSIONS:
        return _extract_textual_document(content, ext)
    if ext in _HTML_EXTENSIONS:
        return _extract_html_document(content)
    if ext == "rtf":
        return _extract_rtf_document(content)
    if ext == "odt":
        return _extract_odt(content)
    if ext in {"xlsx", "xls"}:
        return _extract_spreadsheet(content, ext)
    if ext in _IMAGE_EXTENSIONS:
        from .catalog_identita_personale import documento_identita_dal_nome
        if identity_scan or documento_identita_dal_nome(filename):
            return _extract_identity_image(content)
        unlimited = _extract_with_unlimited_ocr_for_index(content, filename, ext)
        if unlimited is not None:
            return unlimited
        return _extract_image(content, ext)
    if ext == "eml":
        return _extract_eml(content)
    if ext == "msg":
        return _extract_msg(content)
    if ext == "zip":
        return _extract_zip(content)
    return _extract_binary_best_effort(content, ext or "bin")


def _identity_image_pdf(content: bytes) -> bytes:
    """Lossless, bounded adapter to the shared identity pipeline; original stays intact."""
    from PIL import Image, ImageOps
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, NumberObject, DecodedStreamObject

    with Image.open(BytesIO(content)) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("Immagine multipagina: usare il documento PDF completo.")
        if source.width * source.height > 35_000_000:
            raise ValueError("Immagine oltre il limite di elaborazione governata.")
        with ImageOps.exif_transpose(source) as oriented:
            rgba = oriented.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
            rgba.close()
            try:
                writer = PdfWriter()
                width, height = image.size
                # Match PDF decimal precision in both box and drawing matrix.
                # A slightly larger matrix would be correctly rejected as clipped.
                page_width, page_height = round(width / 3, 5), round(height / 3, 5)
                page = writer.add_blank_page(width=page_width, height=page_height)
                pixels = DecodedStreamObject()
                pixels.set_data(image.tobytes())
                pixels.update({NameObject("/Type"): NameObject("/XObject"),
                               NameObject("/Subtype"): NameObject("/Image"),
                               NameObject("/Width"): NumberObject(width),
                               NameObject("/Height"): NumberObject(height),
                               NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                               NameObject("/BitsPerComponent"): NumberObject(8)})
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/XObject"): DictionaryObject({
                        NameObject("/IdentitySource"): writer._add_object(pixels.flate_encode())})})
                commands = DecodedStreamObject()
                commands.set_data(f"q {page_width:.5f} 0 0 {page_height:.5f} 0 0 cm /IdentitySource Do Q".encode("ascii"))
                page[NameObject("/Contents")] = writer._add_object(commands)
                output = BytesIO()
                writer.write(output)
                return output.getvalue()
            finally:
                image.close()


def _extract_identity_image(content: bytes) -> ExtractionResult:
    from .pdf_inspector_engine import extract_pdf_inspected

    try:
        prepared = _identity_image_pdf(content)
    except Exception as exc:
        return ExtractionResult(ok=False, text="", pages=[], extraction_engine="identity.image",
                                error_code="identity_image_invalid", error_message=str(exc),
                                warnings=["Preparazione dell’immagine d’identità non completata."])
    return extract_pdf_inspected(prepared, identity_scan=True)


def _unwrap_p7m_payload(content: bytes, filename: str) -> tuple[bytes, str, list[str]]:
    from pct.firme_cades import der_da_base64

    content = der_da_base64(content)
    inner_name = str(filename or "").strip()
    if _is_cades_signature_name(inner_name):
        inner_name = inner_name[:-4]
    if _looks_like_pdf(content) and inner_name.lower().endswith(".pdf"):
        return content, inner_name, ["Documento con estensione .p7m: PDF firmato letto come PDF interno per l'indice Lex."]
    try:
        from pct.firme_cades import inspect_signed_document_bytes

        signed = inspect_signed_document_bytes(source_name=filename, source_path="", data=content)
        if signed.status.payload_available and signed.payload_bytes:
            payload_name = signed.status.payload_name or inner_name
            return signed.payload_bytes, payload_name, [signed.status.message]
    except Exception:
        pass
    try:
        from pct.firme_cades import (
            extract_signed_payload,
            payload_extension_from_mime,
            payload_mime_from_bytes,
            payload_name_from_source,
        )

        payload = extract_signed_payload(content)
        if payload:
            mime_type = payload_mime_from_bytes(payload, inner_name)
            payload_name = payload_name_from_source(filename, payload_extension_from_mime(mime_type, inner_name))
            return payload, payload_name, ["Contenuto del documento firmato estratto per l'indice Lex."]
    except Exception:
        pass
    return content, inner_name, ["Documento firmato letto tentando il formato del file interno dichiarato."]


def _is_cades_signature_name(filename: Any) -> bool:
    return str(filename or "").strip().lower().endswith((".p7m", ".pm7"))


def _file_type_from_payload(content: bytes, filename: str, *, fallback: str) -> str:
    lower_name = str(filename or "").strip().lower()
    for extension in (
        "pdf",
        "docx",
        "doc",
        "txt",
        "xml",
        "json",
        "csv",
        "html",
        "htm",
        "rtf",
        "odt",
        "ods",
        "odp",
        "pptx",
        "webp",
        "xlsx",
        "xls",
        "png",
        "jpg",
        "jpeg",
        "tif",
        "tiff",
        "bmp",
        "gif",
        "eml",
        "msg",
        "zip",
        "p7m",
        "pm7",
    ):
        if lower_name.endswith(f".{extension}"):
            return extension
    if _looks_like_pdf(content):
        return "pdf"
    if _looks_like_image(content):
        return _image_type_from_magic(content)
    if bytes(content[:256]).lstrip().startswith((b"<?xml", b"<")):
        return "xml"
    if content.startswith(b"PK\x03\x04"):
        return "zip"
    return str(fallback or "bin").lower().lstrip(".") or "bin"


def _looks_like_pdf(content: bytes) -> bool:
    return bytes(content[:16] if content else b"").lstrip().startswith(b"%PDF")


def _extract_mislabeled_pdf(content: bytes, filename: str) -> ExtractionResult:
    """Non invia payload non-PDF ai parser PDF; recupera ZIP/XML/testo se reali."""

    warning = "File indicato come PDF ma il contenuto non è un PDF valido: parser PDF saltato."
    if bytes(content[:8] if content else b"").startswith(b"PK\x03\x04"):
        result = _extract_zip(content)
        result.warnings.insert(0, warning)
        result.extraction_engine = f"pdf-mismatch:{result.extraction_engine}"
        return result
    stripped = bytes(content[:512] if content else b"").lstrip()
    if stripped.startswith((b"<?xml", b"<")):
        result = _extract_textual_document(content, "xml")
        result.warnings.insert(0, warning)
        result.extraction_engine = f"pdf-mismatch:{result.extraction_engine}"
        return result
    result = _extract_binary_best_effort(content, "pdf-mismatch", base_warnings=[warning])
    if result.ok:
        return result
    return ExtractionResult(
        ok=False,
        text="",
        pages=[],
        extraction_engine="pdf_magic_mismatch",
        warnings=_unique_warnings(result.warnings),
        error_code="pdf_magic_mismatch",
        error_message=f"{Path(filename or 'documento.pdf').name}: il contenuto non è un PDF leggibile.",
    )


def _looks_like_image(content: bytes) -> bool:
    return _image_type_from_magic(content) != ""


def _extract_with_unlimited_ocr_for_index(content: bytes, filename: str, ext: str) -> ExtractionResult | None:
    """Usa legal_ocr/Unlimited-OCR come sorgente integrale per l'indice fascicolo."""

    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        from legal_ocr.preprocessing import rasterize_document
        from legal_ocr.unlimited.client import UnlimitedOcrClient
        from legal_ocr.unlimited.config import UnlimitedOcrSettings
        from legal_ocr.unlimited_ocr import split_native_and_ocr_pages
    except Exception:
        return None

    settings = UnlimitedOcrSettings.from_env()
    readiness = settings.readiness()
    if not readiness.get("ok"):
        return None

    try:
        with tempfile.TemporaryDirectory(prefix="iusentra-document-ai-unlimited-") as tmpdir:
            pages = rasterize_document(content, filename or f"documento.{ext}", Path(tmpdir))
            if len(pages) > settings.max_pages:
                return None
            native_pages, ocr_pages, page_warnings = split_native_and_ocr_pages(
                pages,
                max_pages=settings.max_pages,
                max_image_bytes=settings.max_image_bytes,
            )
            text_by_page: dict[int, list[str]] = {}

            def _add_page_text(page, text: str) -> None:
                cleaned = _clean_text(text)
                if not cleaned:
                    return
                page_number = _source_page_number(page)
                bucket = text_by_page.setdefault(page_number, [])
                if cleaned not in bucket:
                    bucket.append(cleaned)

            for page in native_pages:
                _add_page_text(page, page.text_hint)
            errors: list[str] = []
            if ocr_pages:
                client = UnlimitedOcrClient(settings)

                def _read_page(page):
                    result = client.generate_for_pages([page])
                    return page, _clean_text(str(result.get("text") or "")), str(result.get("error") or "")

                with ThreadPoolExecutor(max_workers=settings.concurrency) as executor:
                    future_map = {executor.submit(_read_page, page): page for page in ocr_pages}
                    for future in as_completed(future_map):
                        page, text, error = future.result()
                        if text:
                            _add_page_text(page, text)
                        else:
                            errors.append(f"Pagina {_source_page_number(page)}: Unlimited-OCR non ha restituito testo ({error or 'risposta vuota'}).")
            source_pages = sorted({_source_page_number(page) for page in pages})
            page_texts = [DocumentAIPageText(page_number=page_number, text="\n\n".join(text_by_page.get(page_number, []))) for page_number in source_pages]
    except Exception:
        return None

    if errors:
        return None
    missing_pages = [page.page_number for page in page_texts if not str(page.text or "").strip()]
    if missing_pages:
        return None
    full_text = "\n\n".join(page.text for page in page_texts if str(page.text or "").strip())
    if not full_text.strip():
        return None
    warnings = [
        "Indice fascicolo alimentato da OCR integrale legal_ocr/Unlimited-OCR: testo completo e mappa pagine, nessun chunk OCR.",
        *list(readiness.get("warnings") or []),
        *page_warnings,
    ]
    return ExtractionResult(
        ok=True,
        text=full_text,
        pages=page_texts,
        extraction_engine="legal-ocr:unlimited-ocr:document-index",
        warnings=_unique_warnings(warnings),
    )


def _source_page_number(page: Any) -> int:
    page_number = int(getattr(page, "page", 1) or 1)
    preprocessing = list(getattr(page, "preprocessing", []) or [])
    if page_number >= 10 and "page-split" in preprocessing:
        return max(1, page_number // 10)
    return page_number


def _image_type_from_magic(content: bytes) -> str:
    sample = bytes(content[:16] if content else b"")
    if sample.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if sample.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if sample.startswith((b"II*\x00", b"MM\x00*")):
        return "tif"
    if sample.startswith(b"BM"):
        return "bmp"
    if sample.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    return ""


def _extract_txt(content: bytes) -> ExtractionResult:
    return _extract_textual_document(content, "txt")


def _extract_textual_document(content: bytes, kind: str) -> ExtractionResult:
    text, encoding, warnings = _decode_text_bytes(content)
    normalized_kind = str(kind or "txt").lower().lstrip(".")
    engine = f"{normalized_kind}:{encoding}"
    if normalized_kind == "json" and text.strip():
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
            engine = f"json:{encoding}"
        except Exception:
            warnings.append("JSON letto come testo perché non è stato possibile normalizzarlo.")
    elif normalized_kind == "xml":
        engine = f"xml:{encoding}"
    elif normalized_kind == "csv":
        engine = f"csv:{encoding}"
    if not text.strip():
        warnings.append("Il file non contiene contenuto testuale leggibile.")
    return ExtractionResult(
        ok=True,
        text=text,
        pages=[],
        extraction_engine=engine,
        warnings=warnings,
    )


def _extract_html_document(content: bytes) -> ExtractionResult:
    text, encoding, warnings = _decode_text_bytes(content)
    readable = _html_to_text(text)
    if not readable.strip():
        warnings.append("Il documento HTML non contiene testo leggibile.")
    return ExtractionResult(
        ok=True,
        text=readable or text,
        pages=[],
        extraction_engine=f"html:{encoding}",
        warnings=warnings,
    )


def _extract_rtf_document(content: bytes) -> ExtractionResult:
    text = _extract_rtf_text(content)
    warnings: list[str] = []
    if not text.strip():
        decoded, _encoding, decode_warnings = _decode_text_bytes(content)
        warnings.extend(decode_warnings)
        text = _clean_text(re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", decoded).replace("{", " ").replace("}", " "))
    if not text.strip():
        warnings.append("Il documento RTF non contiene testo leggibile.")
    return ExtractionResult(
        ok=True,
        text=text,
        pages=[],
        extraction_engine="rtf.best-effort",
        warnings=warnings,
    )


def _extract_odt(content: bytes) -> ExtractionResult:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            raw = archive.read("content.xml")
    except Exception as exc:
        return _extract_binary_best_effort(
            content,
            "odt",
            base_warnings=[f"ODT non aperto come archivio OpenDocument ({exc})."],
        )
    xml_text, encoding, warnings = _decode_text_bytes(raw)
    text = _xml_plain_text(xml_text)
    if not text.strip():
        warnings.append("Il documento ODT non contiene testo leggibile.")
    return ExtractionResult(
        ok=True,
        text=text,
        pages=[],
        extraction_engine=f"odt:{encoding}",
        warnings=warnings,
    )


def _extract_spreadsheet(content: bytes, ext: str) -> ExtractionResult:
    if str(ext or "").lower() == "xlsx" or bytes(content[:4]).startswith(b"PK\x03\x04"):
        result = _extract_xlsx_zip(content)
        if result is not None:
            return result
    if str(ext or "").lower() == "xls":
        import xlrd

        try:
            book = xlrd.open_workbook(file_contents=content, on_demand=True)
            rows = []
            try:
                for sheet in book.sheets():
                    rows.append("[Foglio: " + sheet.name + "]")
                    for row in sheet.get_rows():
                        cells = []
                        for cell in row:
                            value = cell.value
                            if cell.ctype == xlrd.XL_CELL_DATE:
                                date_value = xlrd.xldate_as_datetime(value, book.datemode)
                                date_format = "%d/%m/%Y %H:%M" if any((date_value.hour, date_value.minute, date_value.second)) else "%d/%m/%Y"
                                value = date_value.strftime(date_format)
                            elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                                value = "Vero" if value else "Falso"
                            elif cell.ctype == xlrd.XL_CELL_ERROR:
                                value = xlrd.error_text_from_code.get(value, "Errore cella")
                            cells.append(str(value) if value is not None else "")
                        rows.append(" | ".join(cells))
            finally:
                book.release_resources()
            text = "\n".join(rows)
            return ExtractionResult(ok=True, text=text, pages=[], extraction_engine="xlrd.biff", warnings=[])
        except Exception:
            return ExtractionResult(ok=False, text="", pages=[], extraction_engine="xlrd.biff",
                error_code="xls_unreadable", error_message="Foglio Excel non leggibile: recuperare l’originale integro.")
    return _extract_binary_best_effort(
        content,
        str(ext or "xls"),
        base_warnings=["Foglio di calcolo letto con recupero testuale compatibile."],
    )


def _extract_xlsx_zip(content: bytes) -> ExtractionResult | None:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            shared_strings = _xlsx_shared_strings(archive)
            sheet_names = sorted(
                name for name in archive.namelist() if name.startswith("xl/worksheets/") and name.endswith(".xml")
            )
            rows: list[str] = []
            for sheet_index, sheet_name in enumerate(sheet_names[:30], start=1):
                rows.extend(_xlsx_sheet_rows(archive, sheet_name, shared_strings, sheet_index=sheet_index))
    except Exception:
        return None
    text = "\n".join(row for row in rows if row.strip())
    warnings = [] if text.strip() else ["Il foglio di calcolo non contiene celle testuali leggibili."]
    return ExtractionResult(
        ok=True,
        text=text,
        pages=[],
        extraction_engine="xlsx.zip-xml",
        warnings=warnings,
    )


def _xlsx_shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except Exception:
        return []
    values: list[str] = []
    for item in root.iter():
        if _xml_local_name(item.tag) != "si":
            continue
        texts = [node.text or "" for node in item.iter() if _xml_local_name(node.tag) == "t" and node.text]
        values.append("".join(texts))
    return values


def _xlsx_sheet_rows(
    archive: zipfile.ZipFile,
    sheet_name: str,
    shared_strings: list[str],
    *,
    sheet_index: int,
) -> list[str]:
    try:
        root = ET.fromstring(archive.read(sheet_name))
    except Exception:
        return []
    rows: list[str] = [f"Foglio {sheet_index}"]
    for row in root.iter():
        if _xml_local_name(row.tag) != "row":
            continue
        cells: list[str] = []
        for cell in row:
            if _xml_local_name(cell.tag) != "c":
                continue
            cell_type = str(cell.attrib.get("t") or "")
            value = ""
            if cell_type == "inlineStr":
                value = " ".join(
                    node.text or "" for node in cell.iter() if _xml_local_name(node.tag) == "t" and node.text
                ).strip()
            else:
                raw = next((node.text or "" for node in cell if _xml_local_name(node.tag) == "v"), "")
                if cell_type == "s":
                    try:
                        value = shared_strings[int(raw)]
                    except Exception:
                        value = raw
                else:
                    value = raw
            if str(value).strip():
                cells.append(str(value).strip())
        if cells:
            rows.append(" | ".join(cells))
    return rows


def _image_failure(code: str, message: str, warning: str) -> ExtractionResult:
    """I byte di un'immagine non sono testo: senza OCR la lettura è un errore dichiarato, mai un recupero binario."""
    return ExtractionResult(ok=False, text="", pages=[], extraction_engine="image.ocr", warnings=[warning],
                            error_code=code, error_message=message)


def _extract_image(content: bytes, ext: str) -> ExtractionResult:
    warnings: list[str] = []
    try:
        from PIL import Image  # type: ignore
        import pytesseract  # type: ignore
    except Exception as exc:
        return _image_failure("image_ocr_failed", "OCR dell'immagine non disponibile.",
                              f"OCR immagine non disponibile ({exc}).")
    try:
        image = Image.open(BytesIO(content))
        image.load()
    except Exception as exc:
        return _image_failure("image_unreadable", "L'immagine non si apre: file danneggiato o incompleto.",
                              f"Immagine non decodificabile ({exc}).")
    try:
        tess_config = _configure_tesseract_runtime(pytesseract)
        lang = _resolve_tesseract_language(
            pytesseract,
            str(os.environ.get("IUSENTRA_DOCUMENT_AI_OCR_LANG") or "ita").strip() or "ita",
            tess_config,
        )
        text, ocr_warnings = _read_tesseract_text_best(
            pytesseract,
            image,
            lang=lang,
            base_config=tess_config,
            page_number=1,
        )
        warnings.extend(ocr_warnings)
    except Exception as exc:
        timeout = "timeout" in str(exc).lower()
        return _image_failure("reading_timeout" if timeout else "image_ocr_failed",
                              "OCR dell'immagine non completato.", f"OCR immagine non completato ({exc}).")
    if not text:
        warnings.append("OCR immagine eseguito ma senza testo leggibile.")
    return ExtractionResult(
        ok=bool(text),
        text=text,
        pages=[DocumentAIPageText(page_number=1, text=text)] if text else [],
        extraction_engine="image.ocr",
        warnings=warnings,
        error_code="" if text else "image_ocr_empty",
        error_message="" if text else "L'immagine non contiene testo recuperabile con OCR.",
    )


def _extract_msg(content: bytes) -> ExtractionResult:
    try:
        import extract_msg  # type: ignore
    except Exception:
        return _extract_binary_best_effort(
            content,
            "msg",
            base_warnings=["Messaggio Outlook letto con recupero testuale compatibile perché il parser MSG non è disponibile."],
        )
    try:
        with tempfile.TemporaryDirectory(prefix="iusentra-msg-") as tmpdir:
            msg_path = Path(tmpdir) / "messaggio.msg"
            msg_path.write_bytes(content)
            msg = extract_msg.Message(str(msg_path))
            chunks = [
                f"Oggetto: {str(getattr(msg, 'subject', '') or '').strip()}",
                f"Mittente: {str(getattr(msg, 'sender', '') or '').strip()}",
                f"Data: {_format_email_datetime_visible(getattr(msg, 'date', ''))}",
                str(getattr(msg, "body", "") or "").strip(),
            ]
            text = "\n".join(chunk for chunk in chunks if chunk.strip())
    except Exception as exc:
        return _extract_binary_best_effort(
            content,
            "msg",
            base_warnings=[f"Parser MSG non completato ({exc})."],
        )
    return ExtractionResult(
        ok=bool(text.strip()),
        text=text,
        pages=[],
        extraction_engine="extract_msg",
        warnings=[] if text.strip() else ["Il messaggio Outlook non contiene testo leggibile."],
    )


def _extract_zip(content: bytes) -> ExtractionResult:
    warnings: list[str] = []
    chunks: list[str] = []
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            chunks.append("File contenuti nell'archivio: " + ", ".join(entry.filename for entry in entries[:80]))
            for entry in entries[:20]:
                if e_busta_cifrata(entry.filename):
                    chunks.append(f"[{entry.filename}]\n{NOTA_BUSTA_CIFRATA}")
                    continue
                if entry.file_size > 5 * 1024 * 1024:
                    warnings.append(f"{entry.filename}: file interno troppo grande per estrazione immediata.")
                    continue
                try:
                    payload = archive.read(entry)
                except Exception as exc:
                    warnings.append(f"{entry.filename}: lettura non completata ({exc}).")
                    continue
                inner_type = _file_type_from_payload(payload, entry.filename, fallback=Path(entry.filename).suffix.lower().lstrip("."))
                if inner_type == "zip":
                    warnings.append(f"{entry.filename}: archivio interno non espanso per evitare ricorsione.")
                    continue
                result = extract_text_from_document(payload, Path(entry.filename).name, inner_type)
                warnings.extend(f"{entry.filename}: {warning}" for warning in result.warnings)
                if result.text.strip():
                    chunks.append(f"[{entry.filename}]\n{result.text.strip()[:4000]}")
    except Exception as exc:
        return _extract_binary_best_effort(content, "zip", base_warnings=[f"Archivio ZIP non aperto ({exc})."])
    text = "\n\n".join(chunk for chunk in chunks if chunk.strip())
    if not text.strip():
        warnings.append("Archivio ZIP senza contenuti testuali recuperabili.")
    return ExtractionResult(
        ok=bool(text.strip()),
        text=text,
        pages=[],
        extraction_engine="zip.recursive-best-effort",
        warnings=_unique_warnings(warnings),
        error_code="" if text.strip() else "zip_no_text",
        error_message="" if text.strip() else "Archivio senza testo recuperabile.",
    )


def _decode_text_bytes(content: bytes) -> tuple[str, str, list[str]]:
    warnings: list[str] = []
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            if "\ufffd" in text:
                continue
            if encoding not in {"utf-8-sig", "utf-16"}:
                warnings.append("Testo decodificato con codifica di compatibilità.")
            return _clean_text(text), encoding, warnings
        except UnicodeDecodeError:
            continue
    warnings.append("Testo decodificato sostituendo caratteri non leggibili.")
    return _clean_text(content.decode("utf-8", errors="replace")), "utf-8-replace", warnings


def _clean_text(value: str) -> str:
    return str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []

    def handle_data(self, data: str) -> None:
        clean = " ".join(str(data or "").split())
        if clean:
            self._chunks.append(clean)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"p", "br", "div", "li", "tr", "h1", "h2", "h3"}:
            self._chunks.append("\n")

    def text(self) -> str:
        return _clean_text(" ".join(self._chunks))


def _html_to_text(value: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(value)
    except Exception:
        return _clean_text(value)
    return parser.text()


def _extract_eml(content: bytes) -> ExtractionResult:
    try:
        message = BytesParser(policy=policy.default).parsebytes(content)
    except Exception as exc:
        return ExtractionResult(
            ok=False,
            text="",
            pages=[],
            extraction_engine="eml_failed",
            warnings=["L'email non è stata letta."],
            error_code="eml_extraction_failed",
            error_message=str(exc),
        )

    warnings: list[str] = []
    chunks: list[str] = []
    headers = _email_header_lines(message)
    if headers:
        chunks.append("\n".join(headers))

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachment_chunks: list[str] = []

    for part in message.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        content_type = str(part.get_content_type() or "").lower()
        disposition = str(part.get_content_disposition() or "").lower()
        payload = _email_part_bytes(part)
        if filename or disposition == "attachment":
            attachment_text, attachment_warnings = _extract_eml_attachment(filename or "allegato", payload)
            warnings.extend(attachment_warnings)
            if attachment_text:
                attachment_chunks.append(attachment_text)
            continue
        if content_type == "text/plain":
            text = _email_part_text(part, payload)
            if text.strip():
                plain_parts.append(text)
        elif content_type == "text/html":
            text = _html_to_text(_email_part_text(part, payload))
            if text.strip():
                html_parts.append(text)

    body_parts = plain_parts or html_parts
    if body_parts:
        chunks.append("Corpo email:\n" + "\n\n".join(body_parts))
    if attachment_chunks:
        chunks.append("Allegati leggibili:\n" + "\n\n".join(attachment_chunks))
    if not body_parts and not attachment_chunks:
        warnings.append("Email senza corpo testuale o allegati leggibili.")
    return ExtractionResult(
        ok=True,
        text="\n\n".join(chunk for chunk in chunks if chunk.strip()),
        pages=[],
        extraction_engine="email.message.v2",
        warnings=warnings,
    )


def _email_header_lines(message: Message | EmailMessage) -> list[str]:
    labels = [
        ("Subject", "Oggetto"),
        ("From", "Mittente"),
        ("To", "Destinatari"),
        ("Cc", "Cc"),
        ("Date", "Data"),
    ]
    lines: list[str] = []
    for key, label in labels:
        value = str(message.get(key, "") or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    return lines


def _email_part_bytes(part: Message | EmailMessage) -> bytes:
    payload = part.get_payload(decode=True)
    if isinstance(payload, bytes):
        return payload
    raw = part.get_payload()
    if isinstance(raw, str):
        charset = part.get_content_charset() or "utf-8"
        try:
            return raw.encode(charset, errors="replace")
        except LookupError:
            return raw.encode("utf-8", errors="replace")
    if isinstance(raw, list):
        nested: list[bytes] = []
        for item in raw:
            if isinstance(item, Message):
                try:
                    nested.append(item.as_bytes(policy=policy.default))
                except Exception:
                    nested.append(bytes(str(item), "utf-8", errors="replace"))
        return b"\n".join(nested)
    return b""


def _email_part_text(part: Message | EmailMessage, payload: bytes) -> str:
    charset = part.get_content_charset() or "utf-8"
    try:
        return _clean_text(payload.decode(charset))
    except Exception:
        text, _, _warnings = _decode_text_bytes(payload)
        return text


def _busta_cifrata_non_applicabile() -> ExtractionResult:
    """La busta Atto.enc è cifrata per l'ufficio (D.M. 44/2011 art. 14): non applicabile, mai decifrata."""
    return ExtractionResult(ok=False, text="", pages=[], extraction_engine="busta_cifrata.v1",
                            error_code=CODICE_BUSTA_CIFRATA, error_message=NOTA_BUSTA_CIFRATA)


def _extract_eml_attachment(filename: str, payload: bytes) -> tuple[str, list[str]]:
    clean_name = Path(str(filename or "allegato")).name
    if e_busta_cifrata(clean_name):
        # La busta non rende incompleta la lettura del messaggio: si annota, non si legge.
        return f"[Allegato: {clean_name}]\n{NOTA_BUSTA_CIFRATA}", []
    if not payload:
        return "", [f"{clean_name}: allegato vuoto o non leggibile."]
    file_type = _file_type_from_payload(payload, clean_name, fallback=Path(clean_name).suffix.lower().lstrip("."))
    result = extract_text_from_document(payload, clean_name, file_type)
    warnings = [f"{clean_name}: {warning}" for warning in result.warnings]
    if "binary-best-effort" in result.extraction_engine:
        return "", [f"{clean_name}: contenuto binario escluso dal testo; originale conservato."]
    if not result.ok:
        warnings.append(f"{clean_name}: allegato non letto per Lex.")
        return "", warnings
    if not result.text.strip():
        warnings.append(f"{clean_name}: allegato senza testo estraibile.")
        return "", warnings
    return f"[Allegato: {clean_name}]\n{result.text}", warnings


def _tabelle_disegnate(page: Any, numero: int, testo: str) -> list[Any]:
    """Le tabelle disegnate di una pagina con almeno tre importi o date (le altre non si cercano)."""
    try:
        from legal_ocr.tabelle import da_pdfplumber, pagina_con_numeri

        return da_pdfplumber(page, numero) if pagina_con_numeri(testo) else []
    except Exception:
        return []


def _con_tabelle(pages: list[DocumentAIPageText], tabelle_per_pagina: dict[int, list[Any]]) -> tuple[list[DocumentAIPageText], str]:
    from legal_ocr.tabelle import con_blocchi

    numerate: list[DocumentAIPageText] = []
    primo = 1
    for page in pages:
        tabelle = tabelle_per_pagina.get(int(page.page_number or 0)) or []
        numerate.append(DocumentAIPageText(page_number=page.page_number, text=con_blocchi(page.text, tabelle, primo=primo)))
        primo += len(tabelle)
    return numerate, "\n\n".join(page.text for page in numerate if page.text)


def _extract_pdf(content: bytes) -> ExtractionResult:
    warnings: list[str] = []
    try:
        import pdfplumber  # type: ignore

        pages: list[DocumentAIPageText] = []
        tabelle_per_pagina: dict[int, list[Any]] = {}
        with pdfplumber.open(BytesIO(content)) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                pages.append(DocumentAIPageText(page_number=index, text=text))
                tabelle_per_pagina[index] = _tabelle_disegnate(page, index, text)
        pages, full_text, repair_warnings = _repair_pdf_text(pages)
        warnings.extend(repair_warnings)
        quality = score_extracted_text_quality(full_text)
        signature_only = any(has_only_signature_text(page.text) for page in pages)
        if not full_text.strip() or quality.cid_placeholders or quality.score < 0.55 or signature_only:
            if full_text.strip() and quality.cid_placeholders:
                warnings.append("Testo PDF nativo non affidabile: rilevati segnaposto CID residui.")
            elif full_text.strip():
                warnings.append("Testo PDF nativo di qualità insufficiente: tentativo OCR.")
            warnings.append("Il PDF non fornisce testo nativo affidabile: OCR richiesto per l'indice Lex.")
            ocr_result = _extract_scanned_pdf_with_ocr(content, base_warnings=warnings, base_engine="pdfplumber")
            if ocr_result is not None:
                return ocr_result
            if signature_only:
                return ExtractionResult(ok=False, text=full_text, pages=pages, extraction_engine="pdfplumber", warnings=warnings,
                                        error_code="pdf_body_ocr_required", error_message="È leggibile soltanto il timbro di firma: OCR del corpo del documento non completato.")
        if any(tabelle_per_pagina.values()):
            # Doppia rappresentazione: il testo dell'autore resta com'è, e ogni
            # tabella disegnata segue la sua pagina come blocco di righe e celle
            # (la qualità del testo si è misurata prima, senza i blocchi).
            pages, full_text = _con_tabelle(pages, tabelle_per_pagina)
        return ExtractionResult(
            ok=True,
            text=full_text,
            pages=pages,
            extraction_engine="pdfplumber",
            warnings=warnings,
        )
    except Exception as first_exc:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(BytesIO(content))
            pages = [
                DocumentAIPageText(page_number=index, text=page.extract_text() or "")
                for index, page in enumerate(reader.pages, start=1)
            ]
            pages, full_text, repair_warnings = _repair_pdf_text(pages)
            warnings.append("Estrattore PDF primario non disponibile; usato parser alternativo.")
            warnings.extend(repair_warnings)
            quality = score_extracted_text_quality(full_text)
            signature_only = any(has_only_signature_text(page.text) for page in pages)
            if not full_text.strip() or quality.cid_placeholders or quality.score < 0.55 or signature_only:
                if full_text.strip() and quality.cid_placeholders:
                    warnings.append("Testo PDF nativo non affidabile: rilevati segnaposto CID residui.")
                elif full_text.strip():
                    warnings.append("Testo PDF nativo di qualità insufficiente: tentativo OCR.")
                warnings.append("Il PDF non fornisce testo nativo affidabile: OCR richiesto per l'indice Lex.")
                ocr_result = _extract_scanned_pdf_with_ocr(content, base_warnings=warnings, base_engine="pypdf")
                if ocr_result is not None:
                    return ocr_result
                if signature_only:
                    return ExtractionResult(ok=False, text=full_text, pages=pages, extraction_engine="pypdf", warnings=warnings,
                                            error_code="pdf_body_ocr_required", error_message="È leggibile soltanto il timbro di firma: OCR del corpo del documento non completato.")
            return ExtractionResult(
                ok=True,
                text=full_text,
                pages=pages,
                extraction_engine="pypdf",
                warnings=warnings,
            )
        except Exception as exc:
            return ExtractionResult(
                ok=False,
                text="",
                pages=[],
                extraction_engine="pdf_failed",
                warnings=["Estrazione PDF non completata."],
                error_code="pdf_extraction_failed",
                error_message=str(exc or first_exc),
            )


def _extract_scanned_pdf_with_ocr(
    content: bytes,
    *,
    base_warnings: list[str],
    base_engine: str,
) -> ExtractionResult | None:
    try:
        import pypdfium2 as pdfium  # type: ignore
        import pytesseract  # type: ignore
    except Exception as exc:
        base_warnings.append(f"OCR PDF non disponibile: {exc}")
        return None

    tess_config = _configure_tesseract_runtime(pytesseract)
    tesseract_probe = getattr(pytesseract, "get_tesseract_version", None)
    if callable(tesseract_probe):
        try:
            tesseract_probe()
        except Exception as exc:
            base_warnings.append(f"OCR PDF non disponibile: {exc}")
            return None

    lang = _resolve_tesseract_language(
        pytesseract,
        str(os.environ.get("IUSENTRA_DOCUMENT_AI_OCR_LANG") or "ita").strip() or "ita",
        tess_config,
    )
    max_pages = _int_from_env("IUSENTRA_DOCUMENT_AI_OCR_MAX_PAGES", default=0, minimum=0, maximum=1000)
    scale = _float_from_env("IUSENTRA_DOCUMENT_AI_OCR_SCALE", default=3.0, minimum=2.0, maximum=6.0)
    pdf = None
    pages: list[DocumentAIPageText] = []
    warnings = list(base_warnings)
    try:
        pdf = pdfium.PdfDocument(content)
        page_count = len(pdf)
        limit = min(page_count, max_pages) if max_pages else page_count
        if max_pages and page_count > max_pages:
            warnings.append(
                f"OCR limitato a {max_pages} pagine su {page_count}; aumentare "
                "IUSENTRA_DOCUMENT_AI_OCR_MAX_PAGES per indicizzare il documento completo."
            )
        for page_index in range(limit):
            page = None
            bitmap = None
            try:
                page = pdf[page_index]
                bitmap = page.render(scale=scale)
                image = bitmap.to_pil()
                text, ocr_warnings = _read_tesseract_text_best(
                    pytesseract,
                    image,
                    lang=lang,
                    base_config=tess_config,
                    page_number=page_index + 1,
                )
                warnings.extend(ocr_warnings)
            except Exception as exc:
                warnings.append(f"Pagina {page_index + 1}: OCR non completato ({exc}).")
                text = ""
            finally:
                for obj in (bitmap, page):
                    close = getattr(obj, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
            pages.append(DocumentAIPageText(page_number=page_index + 1, text=text))
    except Exception as exc:
        base_warnings.append(f"OCR PDF non completato: {exc}")
        return None
    finally:
        close = getattr(pdf, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    full_text = "\n\n".join(page.text for page in pages if page.text)
    if not full_text.strip():
        base_warnings.extend(warning for warning in warnings if warning not in base_warnings)
        base_warnings.append("OCR PDF eseguito ma senza testo leggibile.")
        return None
    warnings.append("PDF senza testo selezionabile: OCR applicato per l'indice Lex.")
    return ExtractionResult(
        ok=True,
        text=full_text,
        pages=pages,
        extraction_engine=f"{base_engine}+ocr",
        warnings=_unique_warnings(warnings),
    )


def _configure_tesseract_runtime(pytesseract: Any) -> str:
    """Compatibilita': il runtime e' quello unico in `legal_ocr.motore.runtime`."""
    from legal_ocr.motore import runtime

    return runtime.configura(pytesseract, comando=_resolve_tesseract_command())


def _resolve_tesseract_command() -> str:
    from legal_ocr.motore import runtime

    return runtime.comando_tesseract()


def _resolve_tessdata_dir(command: str) -> str:
    from legal_ocr.motore import runtime

    return runtime.cartella_tessdata(command)


def _resolve_tesseract_language(pytesseract: Any, preferred: str, config: str) -> str:
    from legal_ocr.motore import runtime

    return runtime.lingua_disponibile(pytesseract, preferred, config)


def _read_tesseract_text_best(
    pytesseract: Any,
    image: Any,
    *,
    lang: str,
    base_config: str,
    page_number: int,
) -> tuple[str, list[str]]:
    """La pagina letta dal motore unico (`legal_ocr.motore`), solo testo.

    Preparazione leggera (ritaglio del bordo, scala di grigi, contrasto),
    strategia di lettura del motore (prima passata sicura, altre
    configurazioni e binarizzazione solo se serve) e formulario legale.
    """
    from legal_ocr.formulario import applica_formulario
    from legal_ocr.motore.lettura import leggi_immagine

    prepared = _preprocess_ocr_image(image)
    from legal_ocr.motore.immagine import orienta_testo
    prepared, orientation = orienta_testo(prepared, pytesseract=pytesseract, lingua=lang or "ita")
    try:
        lettura = leggi_immagine(prepared, pytesseract=pytesseract, lingua=lang or "ita", con_pdf=False)
    except Exception as exc:
        return "", [f"Pagina {page_number}: OCR non completato ({exc})."]
    warnings = [f"Pagina {page_number}: {avviso}" for avviso in lettura.avvisi]
    warnings.append(f"Pagina {page_number}: orientamento-v1, rotazione di lettura {orientation}°.")
    return applica_formulario(lettura.testo).testo.strip(), warnings


def _preprocess_ocr_image(image: Any) -> Any:
    """Ritaglio del bordo, scala di grigi e contrasto: la preparazione veloce per l'indice."""
    try:
        from PIL import ImageEnhance, ImageOps  # type: ignore

        from legal_ocr.motore.immagine import ritaglia_bordo

        ritagliata, _ = ritaglia_bordo(image)
        gray = ImageOps.grayscale(ritagliata)
        gray = ImageOps.autocontrast(gray, cutoff=1)
        gray = ImageEnhance.Sharpness(gray).enhance(1.8)
        return ImageEnhance.Contrast(gray).enhance(1.08)
    except Exception:
        return image


def _extract_docx(content: bytes) -> ExtractionResult:
    try:
        from docx import Document  # type: ignore

        document = Document(BytesIO(content))
        chunks: list[str] = []
        for paragraph in document.paragraphs:
            if paragraph.text:
                chunks.append(paragraph.text)
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    chunks.append(" | ".join(cells))
        text = "\n".join(chunks)
        warnings = [] if text.strip() else ["Il DOCX non contiene testo estraibile."]
        return ExtractionResult(ok=True, text=text, pages=[], extraction_engine="python-docx", warnings=warnings)
    except Exception as first_exc:
        try:
            import mammoth  # type: ignore

            result: Any = mammoth.extract_raw_text(BytesIO(content))
            text = str(getattr(result, "value", "") or "")
            warnings = [str(message) for message in getattr(result, "messages", [])]
            return ExtractionResult(ok=True, text=text, pages=[], extraction_engine="mammoth", warnings=warnings)
        except Exception as exc:
            return ExtractionResult(
                ok=False,
                text="",
                pages=[],
                extraction_engine="docx_failed",
                warnings=["Estrazione DOCX non completata."],
                error_code="docx_extraction_failed",
                error_message=str(exc or first_exc),
            )


_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _extract_doc(content: bytes) -> ExtractionResult:
    if bytes(content[:4]).startswith(b"PK\x03\x04"):
        result = _extract_docx(content)
        if result.extraction_engine and not result.extraction_engine.startswith("doc-compat:"):
            result.extraction_engine = f"doc-compat:{result.extraction_engine}"
        return result

    rtf_text = _extract_rtf_text(content)
    if rtf_text.strip():
        return ExtractionResult(
            ok=True,
            text=rtf_text,
            pages=[],
            extraction_engine="doc.rtf",
            warnings=["File .doc letto come documento RTF compatibile."],
        )

    # Un .doc Word 97-2003 è un file composto OLE2: solo allora ha senso chiedere
    # la conversione a antiword/LibreOffice (che altrimenti leggerebbero come
    # testo semplice qualunque contenuto, anche un file non Word).
    if bytes(content[:8]) == _OLE2_MAGIC:
        external_result = _extract_doc_with_external_tool(content)
        if external_result is not None:
            return external_result

    fallback_text = _extract_legacy_doc_binary_text(content)
    if fallback_text.strip():
        return ExtractionResult(
            ok=True,
            text=fallback_text,
            pages=[],
            extraction_engine="doc.binary-text",
            warnings=[
                "DOC legacy letto con estrazione testuale compatibile; verifica l'impaginazione originale se il documento va depositato.",
            ],
        )

    return ExtractionResult(
        ok=False,
        text="",
        pages=[],
        extraction_engine="doc_legacy_unavailable",
        warnings=["Estrazione DOC non disponibile nel runtime corrente."],
        error_code="doc_legacy_extraction_unavailable",
        error_message="Formato DOC legacy ammesso in upload; estrazione testo non disponibile senza conversione locale.",
    )


def _extract_rtf_text(content: bytes) -> str:
    if not bytes(content[:12]).lstrip().startswith(b"{\\rtf"):
        return ""
    raw, _encoding, _warnings = _decode_text_bytes(content)
    raw = re.sub(r"\\'[0-9a-fA-F]{2}", " ", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", raw)
    raw = raw.replace("{", " ").replace("}", " ").replace("\\", " ")
    return _clean_text(re.sub(r"\s+", " ", raw))


def _extract_doc_with_external_tool(content: bytes) -> ExtractionResult | None:
    antiword = which("antiword")
    if antiword:
        text, _error = _run_doc_text_command([antiword, "{input}"], content)
        if text.strip():
            return ExtractionResult(
                ok=True,
                text=text,
                pages=[],
                extraction_engine="antiword",
                warnings=[],
            )

    office = which("soffice") or which("libreoffice")
    if office:
        text, error = _run_libreoffice_doc_conversion(office, content)
        if text.strip():
            return ExtractionResult(
                ok=True,
                text=text,
                pages=[],
                extraction_engine="libreoffice",
                warnings=[],
            )
    return None


def _run_doc_text_command(command: list[str], content: bytes) -> tuple[str, str]:
    timeout = _int_from_env("IUSENTRA_DOCUMENT_AI_DOC_TIMEOUT_SECONDS", default=20, minimum=3, maximum=120)
    with tempfile.TemporaryDirectory(prefix="iusentra-doc-") as tmpdir:
        input_path = Path(tmpdir) / "documento.doc"
        input_path.write_bytes(content)
        args = [str(input_path) if part == "{input}" else part for part in command]
        try:
            completed = subprocess.run(
                args,
                cwd=tmpdir,
                check=False,
                capture_output=True,
                timeout=timeout,
            )
        except Exception as exc:
            return "", str(exc)
        if completed.stdout:
            text, _encoding, _warnings = _decode_text_bytes(completed.stdout)
            return text, ""
        stderr = completed.stderr.decode("utf-8", errors="replace").strip()
        return "", stderr


def _run_libreoffice_doc_conversion(office: str, content: bytes) -> tuple[str, str]:
    timeout = _int_from_env("IUSENTRA_DOCUMENT_AI_DOC_TIMEOUT_SECONDS", default=20, minimum=3, maximum=120)
    with tempfile.TemporaryDirectory(prefix="iusentra-doc-") as tmpdir:
        input_path = Path(tmpdir) / "documento.doc"
        input_path.write_bytes(content)
        try:
            completed = subprocess.run(
                [
                    office,
                    "--headless",
                    "--convert-to",
                    "txt:Text",
                    "--outdir",
                    tmpdir,
                    str(input_path),
                ],
                cwd=tmpdir,
                check=False,
                capture_output=True,
                timeout=timeout,
            )
        except Exception as exc:
            return "", str(exc)
        for candidate in Path(tmpdir).glob("*.txt"):
            try:
                text, _encoding, _warnings = _decode_text_bytes(candidate.read_bytes())
                return text, ""
            except OSError:
                continue
        error = (completed.stderr or completed.stdout).decode("utf-8", errors="replace").strip()
        return "", error


def _extract_legacy_doc_binary_text(content: bytes) -> str:
    candidates: list[str] = []
    for encoding in ("utf-8", "utf-16le", "cp1252", "latin-1"):
        try:
            decoded = content.decode(encoding, errors="ignore")
        except LookupError:
            continue
        cleaned = _clean_text(decoded)
        printable = sum(1 for char in cleaned if char.isprintable() or char.isspace())
        ratio = printable / max(1, len(cleaned))
        if ratio >= 0.65:
            candidates.append(cleaned)
    byte_runs = re.findall(rb"[A-Za-z0-9\xc0-\xff][A-Za-z0-9\xc0-\xff \t\r\n.,;:!?/()'\-]{5,}", content)
    if byte_runs:
        chunks = []
        for run in byte_runs[:800]:
            text = run.decode("cp1252", errors="ignore").strip()
            if text:
                chunks.append(text)
        candidates.append(" ".join(chunks))
    candidates = [
        value
        for value in (re.sub(r"\s+", " ", candidate).strip() for candidate in candidates)
        if _legacy_doc_text_is_meaningful(value)
    ]
    if not candidates:
        return ""
    return max(candidates, key=len)


def _legacy_doc_text_is_meaningful(value: str) -> bool:
    clean = str(value or "").strip()
    if len(clean) < 24:
        return False
    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,}", clean)
    return len(words) >= 3


def _extract_binary_best_effort(
    content: bytes,
    label: str,
    *,
    base_warnings: list[str] | None = None,
) -> ExtractionResult:
    warnings = list(base_warnings or [])
    text = _extract_legacy_doc_binary_text(content)
    if not text.strip():
        decoded, encoding, decode_warnings = _decode_text_bytes(content)
        warnings.extend(decode_warnings)
        printable = sum(1 for char in decoded if char.isprintable() or char.isspace())
        ratio = printable / max(1, len(decoded))
        if ratio >= 0.80 and _legacy_doc_text_is_meaningful(decoded):
            text = decoded
            warnings.append(f"Formato {label} letto come testo {encoding}.")
    if text.strip():
        warnings.append(
            "Documento letto con recupero testuale best-effort; verifica manualmente se serve fedeltà di impaginazione."
        )
        return ExtractionResult(
            ok=True,
            text=text,
            pages=[],
            extraction_engine=f"{label}.binary-best-effort",
            warnings=_unique_warnings(warnings),
        )
    warnings.append("Documento senza testo recuperabile automaticamente nel runtime corrente.")
    return ExtractionResult(
        ok=False,
        text="",
        pages=[],
        extraction_engine=f"{label}.binary-best-effort",
        warnings=_unique_warnings(warnings),
        error_code="no_recoverable_text",
        error_message="Documento senza testo recuperabile automaticamente.",
    )


def _xml_local_name(tag: Any) -> str:
    value = str(tag or "")
    return value.rsplit("}", 1)[-1] if "}" in value else value


def _xml_plain_text(xml_text: str) -> str:
    raw = str(xml_text or "")
    try:
        root = ET.fromstring(raw.encode("utf-8"))
        parts = [node.text or "" for node in root.iter() if str(node.text or "").strip()]
        clean = _clean_text("\n".join(parts))
        if clean:
            return clean
    except Exception:
        pass
    return _clean_text(re.sub(r"<[^>]+>", " ", raw))


def _repair_pdf_text(pages: list[DocumentAIPageText]) -> tuple[list[DocumentAIPageText], str, list[str]]:
    repaired_pages: list[DocumentAIPageText] = []
    warnings: list[str] = []
    for page in pages:
        repaired, page_warnings = repair_pdf_cid_placeholders(page.text)
        repaired_pages.append(DocumentAIPageText(page_number=page.page_number, text=repaired))
        warnings.extend(page_warnings)
    full_text = "\n\n".join(page.text for page in repaired_pages if page.text)
    original_text = "\n\n".join(page.text for page in pages if page.text)
    original_score = score_extracted_text_quality(original_text)
    repaired_score = score_extracted_text_quality(full_text)
    if repaired_score.score >= original_score.score and warnings:
        return repaired_pages, full_text, _unique_warnings(warnings)
    return pages, original_text, []


def _unique_warnings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        clean = str(value or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
    return out


def _int_from_env(name: str, *, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


def _float_from_env(name: str, *, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(str(os.environ.get(name, default)).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))
