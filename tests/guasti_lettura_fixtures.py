"""Documenti guasti sintetici per i collaudi dell'isolamento dei guasti di lettura.

Ogni fabbrica restituisce i byte di un file difettoso come quelli incontrati nei dati reali (PDF troncato o
protetto, immagine non decodificabile, messaggi e buste firmate malformati). Nessun dato reale di clienti.
"""
from __future__ import annotations

import io


def pdf_testo(righe: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pagina = canvas.Canvas(buffer, pagesize=A4)
    y = 780
    for riga in righe:
        pagina.drawString(60, y, riga)
        y -= 22
    pagina.save()
    return buffer.getvalue()


PDF_SANO = pdf_testo([
    "TRIBUNALE DI TORINO - Sezione Prima Civile - R.G. n. 777/2026",
    "Il Giudice rinvia la causa all'udienza del 20/01/2027 alle ore 10.00 per la discussione.",
    "Si comunichi alle parti costituite a cura della cancelleria.",
])


def pdf_troncato() -> bytes:
    """Un PDF vero tagliato a metà: senza tabella dei riferimenti né fine file."""
    return PDF_SANO[: len(PDF_SANO) // 3]


def pdf_con_password() -> bytes:
    import fitz

    with fitz.open(stream=PDF_SANO, filetype="pdf") as documento:
        return documento.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="proprietario", user_pw="segreta")


def pdf_solo_immagine(testo: str = "ORDINANZA DEL TRIBUNALE DI TORINO") -> bytes:
    """Un PDF la cui unica pagina è una scansione: il testo si ottiene solo con l'OCR."""
    import fitz
    from PIL import Image, ImageDraw, ImageFont

    immagine = Image.new("RGB", (1654, 600), "white")
    disegno = ImageDraw.Draw(immagine)
    try:
        carattere = ImageFont.truetype("DejaVuSans.ttf", 56)
    except OSError:
        carattere = ImageFont.load_default()
    disegno.text((80, 200), testo, fill="black", font=carattere)
    png = io.BytesIO()
    immagine.save(png, format="PNG")
    documento = fitz.open()
    pagina = documento.new_page(width=595, height=216)
    pagina.insert_image(pagina.rect, stream=png.getvalue())
    return documento.tobytes()


def immagine_non_decodificabile() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x01questo non e' un'immagine" * 20


def immagine_valida() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (200, 80), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def eml_malformato() -> bytes:
    return (b"From: \xff\xfe cancelleria\r\nSubject: =?utf-8?B?%%%non-base64%%%?=\r\n"
            b"Content-Type: multipart/mixed; boundary=\"confine\"\r\nMIME-Version: 1.0\r\n\r\n"
            b"--confine\r\nContent-Type: application/pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n"
            b"@@@@ non base64 @@@@\r\n--confine-mai-chiuso")


def msg_malformato() -> bytes:
    """Intestazione OLE2 valida seguita da settori casuali: Outlook .msg corrotto."""
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(range(256)) * 8


def p7m_malformato() -> bytes:
    """Inizia come una SEQUENCE DER ma la lunghezza dichiarata non corrisponde al contenuto."""
    return b"\x30\x82\xff\xff\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x07\x02" + b"\x00" * 64


def _certificato():
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    chiave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Firmatario Sintetico")])
    adesso = datetime.now(timezone.utc)
    certificato = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chiave.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(adesso - timedelta(days=1))
                   .not_valid_after(adesso + timedelta(days=30)).sign(chiave, hashes.SHA256()))
    return chiave, certificato


def p7m(contenuto: bytes) -> bytes:
    """Busta CAdES/PKCS#7 con il contenuto incluso, firmata da un certificato sintetico."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.serialization import pkcs7

    chiave, certificato = _certificato()
    return (pkcs7.PKCS7SignatureBuilder().set_data(contenuto).add_signer(certificato, chiave, hashes.SHA256())
            .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary]))


def p7m_annidato_firma_non_valida(contenuto: bytes = PDF_SANO) -> bytes:
    """Due buste una dentro l'altra; l'ultimo byte della firma esterna è alterato: la firma non verifica più."""
    busta = bytearray(p7m(p7m(contenuto)))
    busta[-1] ^= 0xFF
    return bytes(busta)
