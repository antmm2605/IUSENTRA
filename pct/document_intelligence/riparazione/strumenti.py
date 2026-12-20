"""Strumenti di riparazione sul contenuto: dai byte dell'originale a una copia di lettura derivata.

Nessuno strumento scrive su disco né tocca l'originale. Ciascuno restituisce ``None`` quando non è il suo caso
o quando non riesce: decide chi chiama, rileggendo la copia con l'estrattore ordinario (che per i PDF senza
testo usa già l'OCR dell'unico motore ``legal_ocr/motore/``). Strumenti usati: PyMuPDF e pypdf (già
dipendenze del software), Ghostscript se presente sul server, Pillow, la libreria standard per i messaggi.
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)
_TEMPO_GHOSTSCRIPT_S = 120
_ESTENSIONI_IMMAGINE = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "gif", "webp"}
CODICE_PDF_PROTETTO = "pdf_password_protected"


@dataclass(frozen=True, slots=True)
class CopiaLettura:
    """Copia derivata per la sola lettura: ``contenuto`` non sostituisce mai l'originale."""

    contenuto: bytes
    nome: str
    tipo: str
    codice: str
    strumento: str
    sha256_originale: str = ""
    nota: str = ""

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.contenuto).hexdigest()

    def collegamento(self) -> dict[str, str]:
        return {"strumento": self.strumento, "codice": self.codice, "sha256_originale": self.sha256_originale,
                "sha256_copia_lettura": self.sha256, "nota": self.nota}


class PdfProtetto(Exception):
    """Il PDF chiede una password di apertura: nessuno strumento può leggerlo senza."""

    codice = CODICE_PDF_PROTETTO


def _estensione(nome: str, tipo: str) -> str:
    return (Path(str(nome or "")).suffix.lstrip(".") or str(tipo or "")).lower()


def _pdf_con_pymupdf(data: bytes) -> bytes | None:
    import fitz

    with fitz.open(stream=data, filetype="pdf") as documento:  # MuPDF ricostruisce da sé la tabella degli oggetti
        if documento.needs_pass and not documento.authenticate(""):
            raise PdfProtetto()
        if documento.page_count < 1:
            return None
        return documento.tobytes(garbage=3, deflate=True, clean=True, encryption=fitz.PDF_ENCRYPT_NONE)


def _pdf_con_pypdf(data: bytes) -> bytes | None:
    from pypdf import PdfReader, PdfWriter

    lettore = PdfReader(io.BytesIO(data), strict=False)
    if lettore.is_encrypted and not lettore.decrypt(""):
        raise PdfProtetto()
    if not lettore.pages:
        return None
    scrittore = PdfWriter()
    for pagina in lettore.pages:
        scrittore.add_page(pagina)
    uscita = io.BytesIO()
    scrittore.write(uscita)
    return uscita.getvalue()


def _pdf_con_ghostscript(data: bytes) -> bytes | None:
    programma = shutil.which("gs")
    if not programma:
        return None
    with tempfile.TemporaryDirectory(prefix="iusentra-riparazione-") as cartella:
        ingresso, uscita = Path(cartella) / "originale.pdf", Path(cartella) / "copia.pdf"
        ingresso.write_bytes(data)
        subprocess.run([programma, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
                        f"-sOutputFile={uscita}", str(ingresso)], check=True, capture_output=True,
                       timeout=_TEMPO_GHOSTSCRIPT_S)
        return uscita.read_bytes() if uscita.exists() and uscita.stat().st_size else None


_STRUMENTI_PDF = (("pymupdf", "ricostruzione della struttura del PDF con PyMuPDF", _pdf_con_pymupdf),
                  ("pypdf", "ricostruzione della struttura del PDF con pypdf", _pdf_con_pypdf),
                  ("ghostscript", "riscrittura del PDF con Ghostscript", _pdf_con_ghostscript))


def ripara_pdf(data: bytes, nome: str, *, salta: frozenset[str] = frozenset()) -> CopiaLettura | None:
    """PDF corrotto, troncato o con byte estranei prima dell'intestazione: copia con la struttura ricostruita."""
    inizio = data.find(b"%PDF-")
    if inizio < 0:
        return None
    corpo = data[inizio:]
    for codice, descrizione, strumento in _STRUMENTI_PDF:
        if codice in salta:
            continue
        try:
            copia = strumento(corpo)
        except PdfProtetto:
            raise
        except Exception as exc:  # uno strumento che non riesce lascia il posto al successivo
            logger.info("Riparazione PDF con %s non riuscita per %s: %s", codice, nome, type(exc).__name__)
            continue
        if copia and copia != data:
            return CopiaLettura(copia, Path(nome).stem + ".pdf", "pdf", "pdf-" + codice, descrizione)
    return None


_CONTENUTI_IN_BUSTA = ((b"%PDF-", b"%%EOF", "pdf"), (b"<?xml", b">", "xml"))


def estrai_da_busta_firmata(data: bytes, nome: str) -> CopiaLettura | None:
    """Busta .p7m malformata o con firma non valida: il contenuto si legge comunque, la firma si giudica a parte."""
    candidati = [data]
    testo = data.strip()
    if testo[:5] == b"-----" or re.fullmatch(rb"[A-Za-z0-9+/=\s]+", testo[:4096] or b"!"):
        try:
            corpo = re.sub(rb"-----[^-]+-----", b"", testo)
            candidati.insert(0, base64.b64decode(corpo, validate=False))
        except Exception:
            pass
    interno = str(nome or "")
    while interno.lower().endswith(".p7m"):
        interno = interno[:-4]
    for candidato in candidati:
        for apertura, chiusura, tipo in _CONTENUTI_IN_BUSTA:
            inizio = candidato.find(apertura)
            fine = candidato.rfind(chiusura)
            if inizio < 0 or fine <= inizio:
                continue
            contenuto = candidato[inizio:fine + len(chiusura)]
            base = Path(interno).stem if Path(interno).suffix.lower().lstrip(".") != tipo else Path(interno).stem
            return CopiaLettura(contenuto, f"{base or 'contenuto'}.{tipo}", tipo, "p7m-contenuto",
                                "estrazione del contenuto dalla busta firmata",
                                nota="La validità della firma non è stata verificata: va controllata a parte.")
    return None


def _testo_di_parte(parte) -> str:
    carico = parte.get_payload(decode=True)
    if carico is None:
        carico = str(parte.get_payload() or "").encode("utf-8", "replace")
    for codifica in (parte.get_content_charset() or "", "utf-8", "cp1252", "latin-1"):
        if not codifica:
            continue
        try:
            testo = carico.decode(codifica)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    else:
        testo = carico.decode("latin-1", "replace")
    if parte.get_content_type() == "text/html":
        testo = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", testo)
        testo = re.sub(r"(?s)<[^>]+>", " ", testo)
    return testo


def testo_da_eml(data: bytes, nome: str) -> CopiaLettura | None:
    """Messaggio .eml malformato: lettura tollerante di intestazioni e parti di testo."""
    import email
    from email import policy

    messaggio = email.message_from_bytes(data, policy=policy.compat32)
    righe = [f"{etichetta}: {messaggio.get(campo)}" for etichetta, campo in
             (("Mittente", "From"), ("Destinatario", "To"), ("Oggetto", "Subject"), ("Data", "Date"))
             if messaggio.get(campo)]
    for parte in messaggio.walk():
        if parte.is_multipart() or parte.get_content_maintype() != "text":
            continue
        try:
            righe.append(_testo_di_parte(parte))
        except Exception:
            continue
    testo = "\n".join(riga.strip() for riga in righe if riga and riga.strip())
    if len(re.findall(r"[A-Za-zÀ-ÿ]", testo)) < 40:
        return None
    return CopiaLettura(testo.encode("utf-8"), Path(nome).stem + ".txt", "txt", "eml-tollerante",
                        "lettura tollerante del messaggio di posta")


def testo_da_msg(data: bytes, nome: str) -> CopiaLettura | None:
    """Messaggio Outlook .msg malformato: recupero delle stringhe di testo (UTF-16 e ASCII) dal contenitore."""
    brani = [b.decode("utf-16-le", "ignore") for b in re.findall(rb"(?:[\x20-\x7e\xa0-\xff]\x00){8,}", data)]
    brani += [b.decode("latin-1") for b in re.findall(rb"[\x20-\x7e\xc0-\xff]{12,}", data)]
    testo = "\n".join(dict.fromkeys(brano.strip() for brano in brani if brano.strip()))
    if len(re.findall(r"[A-Za-zÀ-ÿ]{3,}", testo)) < 8:
        return None
    return CopiaLettura(testo.encode("utf-8"), Path(nome).stem + ".txt", "txt", "msg-stringhe",
                        "recupero del testo dal messaggio Outlook danneggiato",
                        nota="Testo recuperato senza la struttura del messaggio: allegati e intestazioni possono mancare.")


def ripara_immagine(data: bytes, nome: str) -> CopiaLettura | None:
    """Immagine troncata o in un formato che l'OCR non apre: copia PNG completa delle righe disponibili."""
    from PIL import Image, ImageFile

    precedente = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        with Image.open(io.BytesIO(data)) as immagine:
            immagine.load()
            copia = io.BytesIO()
            immagine.convert("RGB").save(copia, format="PNG")
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = precedente
    return CopiaLettura(copia.getvalue(), Path(nome).stem + ".png", "png", "immagine-png",
                        "conversione dell'immagine in una copia PNG leggibile dall'OCR")


def copia_riparata(data: bytes, nome: str, tipo: str, *, salta: frozenset[str] = frozenset()) -> CopiaLettura | None:
    """Sceglie lo strumento dal tipo del file; ``None`` se nessuno strumento produce una copia diversa.

    ``PdfProtetto`` esce: è un motivo certo, che chi chiama dichiara all'avvocato.
    """
    estensione = _estensione(nome, tipo)
    originale = hashlib.sha256(data).hexdigest()
    try:
        if str(nome or "").lower().endswith(".p7m") or estensione == "p7m":
            copia = estrai_da_busta_firmata(data, nome)
        elif estensione == "pdf" or data.lstrip()[:5] == b"%PDF-":
            copia = ripara_pdf(data, nome, salta=salta)
        elif estensione == "eml":
            copia = testo_da_eml(data, nome)
        elif estensione == "msg":
            copia = testo_da_msg(data, nome)
        elif estensione in _ESTENSIONI_IMMAGINE:
            copia = ripara_immagine(data, nome)
        else:
            copia = None
    except PdfProtetto:
        raise
    except Exception as exc:
        logger.info("Riparazione non riuscita per %s: %s", nome, type(exc).__name__)
        return None
    if copia is None or copia.contenuto == data:
        return None
    return CopiaLettura(copia.contenuto, copia.nome, copia.tipo, copia.codice, copia.strumento, originale, copia.nota)
