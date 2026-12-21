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


# PDF_SANO cifrato AES-256 con chiave di apertura, generato una volta con PyMuPDF e salvato così com'è: la
# cifratura costruita nel test faceva scambiare a CodeQL i byte del documento per una password (21/12/2026).
_PDF_PROTETTO_B64 = (
    "JVBERi0xLjMKJcK1wrYKJSBXcml0dGVuIGJ5IE11UERGIDEuMjguMgoKMSAwIG9iago8PC9GMSAyIDAgUj4+CmVuZG9iagoKMiAw"
    "IG9iago8PC9UeXBlL0ZvbnQvU3VidHlwZS9UeXBlMS9CYXNlRm9udC9IZWx2ZXRpY2EvRW5jb2RpbmcvV2luQW5zaUVuY29kaW5n"
    "L05hbWUvRjE+PgplbmRvYmoKCjMgMCBvYmoKPDwvVHlwZS9QYWdlL0NvbnRlbnRzIDcgMCBSL01lZGlhQm94WzAgMCA1OTUuMjc1"
    "NiA4NDEuODg5OF0vUGFyZW50IDYgMCBSL1Jlc291cmNlczw8L0ZvbnQgMSAwIFIvUHJvY1NldFsvUERGL1RleHQvSW1hZ2VCL0lt"
    "YWdlQy9JbWFnZUldPj4vUm90YXRlIDAvVHJhbnM8PD4+Pj4KZW5kb2JqCgo0IDAgb2JqCjw8L1R5cGUvQ2F0YWxvZy9QYWdlTW9k"
    "ZS9Vc2VOb25lL1BhZ2VzIDYgMCBSPj4KZW5kb2JqCgo1IDAgb2JqCjw8L0F1dGhvcjw5MzkwMDY3NjBDRDlBMzJFNEU2M0YyQTc0"
    "NDAzMDk2Q0E4RTMwRkU3MUE1NjFEQjYzOUE0RjZGMUJFNjVEMzYxPi9DcmVhdGlvbkRhdGU8NEJGNjExRkRFMjQyMDUwMEVEM0Iw"
    "ODk1QTYyMTYzQzcxMTUyNUNBMUM3ODA0RDFCMkRBRTU4NkYyRTA0QUJCNUQ0QUFENjZBOTZEODE5OTFFNEIxRjhFQjM3MkEzOTM1"
    "Pi9DcmVhdG9yPDIxRTcxQjFFNzkwRjJCNTE5Q0IwNjMxOEIwOTlERDIwMkJGNzEwQjM4QkU4MzgxMEZFMzZBNEMwRDI0Qjc2QkM+"
    "L0tleXdvcmRzPD4vTW9kRGF0ZTwyMTkwMTcxODQ5QjNCMkU4QkEwMEM2MDIyQkYwRTBEMDQ2QzNBNDRCNUYyNzI3NUJFQ0ZBNzdG"
    "RDUwNTQ1QzQ1OTRGOERGQkQ4NkMwQzUzOTJCMjI3QzJCRThDQjI2N0M+L1Byb2R1Y2VyPEZDM0Q5OTRENjdDNUQ0QjA0NTg3OTM0"
    "MjdBQ0E3NjUxOTI0MEY0NDQwODM3RTAyM0Q4NURBRDRDRkJEN0UwMDdFODg3NzYyNzc3Qzc2QzMxNzEzQ0IyNUY5OTNDNDNDRUFG"
    "NjEzMTFFMkU5MTUzQjZDRDBEQzkxNDU4RkEyRjNFPi9TdWJqZWN0PEZGNUNEMjNEOEFGODZBQUZEQ0MxQ0RFQUE3RUI0QzM5Q0JF"
    "NEM0QTU1QkEyNDMwQUE4QjE2M0YwMDdFQkREMkE+L1RpdGxlPDE5Nzk5NTg4MDkyMEYwMEZCRDRCMTYyOTU2MzhBOTQzQjI3OTQy"
    "MDA5M0EwQjZDNUUwNEZEMURGRjU1MkVGNDA+L1RyYXBwZWQvRmFsc2U+PgplbmRvYmoKCjYgMCBvYmoKPDwvVHlwZS9QYWdlcy9D"
    "b3VudCAxL0tpZHNbMyAwIFJdPj4KZW5kb2JqCgo3IDAgb2JqCjw8L0ZpbHRlclsvQVNDSUk4NURlY29kZS9GbGF0ZURlY29kZV0v"
    "TGVuZ3RoIDMyMD4+CnN0cmVhbQrZP1Xv2jOBGMfhsVDOtntGKK2N7ac9nffl2QVf6zwSTrk5QON8W/lFLWmS6V6k84qhltrkk3kH"
    "b4AkcT8Zz+LUtm5uIbHmdf9OcwgNQPWltth63jmy88H8LDxIa19wwTFUDQRkWeJoKRTnzOf0DjGU44XpYAv3i/rJ2xcNFcK+583K"
    "xiEDjycaPATd2RXoBTmutS9BXWWqDB/cV35auvFLX2WABpd3YOUIjaV49AVRCF1Wi5KUToqK7HTAP4BkHL7eOgbwSpUKUucSJfRD"
    "bxxDNfw4N1s5EYYq9M+fwQBBgzPjVemwFSXkYlJ9WCHtUQR5E0GV/VTwCQGGA58CjhwlJuU8WkXz1RhVKD92YihxVEEm82akVc3f"
    "Zken+op9IX9QBUk5GkBSZ9d7zr50wW7pgAN34r9X/msBIaBxAGiZUQplbmRzdHJlYW0KZW5kb2JqCgp4cmVmCjAgOAowMDAwMDAw"
    "MDAwIDY1NTM1IGYgCjAwMDAwMDAwNDIgMDAwMDAgbiAKMDAwMDAwMDA3MiAwMDAwMCBuIAowMDAwMDAwMTY5IDAwMDAwIG4gCjAw"
    "MDAwMDAzNDQgMDAwMDAgbiAKMDAwMDAwMDQwNyAwMDAwMCBuIAowMDAwMDAxMTAyIDAwMDAwIG4gCjAwMDAwMDExNTQgMDAwMDAg"
    "biAKCnRyYWlsZXIKPDwvU2l6ZSA4L0luZm8gNSAwIFIvUm9vdCA0IDAgUi9JRFs8OTQwRjBBMjE5M0E3N0NGRUY0MjZFQjNERjgx"
    "N0JBMUY+PDI0NzVFNTk5NkY2RjZDQkZDMTc4RjJENEZBRThCQzA2Pl0vRW5jcnlwdDw8L0ZpbHRlci9TdGFuZGFyZC9SIDYvViA1"
    "L0xlbmd0aCAyNTYvUCAtNC9FbmNyeXB0TWV0YWRhdGEgdHJ1ZS9TdG1GL1N0ZENGL1N0ckYvU3RkQ0YvQ0Y8PC9TdGRDRjw8L0F1"
    "dGhFdmVudC9Eb2NPcGVuL0NGTS9BRVNWMy9MZW5ndGggMzI+Pj4+L088ODBDQTQ3NTJBMTQ3RjE3ODhDMUNDMUVCM0Q5QzEzRUUx"
    "MTQ3NDVCRTYyQ0I0RDA5RkY5RkJFNDA3M0IzMDNGNzgwNjMyNkYyODlBQUFBNjgyMTgwMEQzMjAxMERGRjlFPi9VPDBEREY4MTg3"
    "QkJDNDUzREM5MDA4OUYzQ0I4OEM2NkREQ0Y3N0U2QTcyRTJFMkY2QTI5MDY0N0ZDQURBRUMyRjJCMTc4RTlDMTVGNTc0OEQyRUEw"
    "MUU4ODNFNjNDQUNFQj4vT0U8ODBDOEUzODg3MTBGQjMzNkJGOUQ4NkNDN0Q2NkM3NzYxM0I4RUIzNDRDRDUxNkU4RUIyNzM1Qzgz"
    "OTAzREEzOD4vVUU8OThEQTIyNzdDNzUxOUE0OTUzNzA0MUIxRDNGNzE4QUNFM0Q0MDMzNzkxQUY5MTcxQzVGMzlFQUQyQkRDQ0I5"
    "Mj4vUGVybXM8REVCMUNERTg2MkMwMEVEODg2QUNCQTA3NzNDRkUwQzA+Pj4+PgpzdGFydHhyZWYKMTU1OQolJUVPRgo="
)


def pdf_protetto() -> bytes:
    import base64

    return base64.b64decode(_PDF_PROTETTO_B64)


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
