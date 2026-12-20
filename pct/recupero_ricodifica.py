"""Recupero dei documenti cifrati riscritti come testo dalla vecchia «riparazione UTF-8».

Fino al 20/11/2026 il giro notturno di ``pct/utf8_integrity.py`` apriva come testo anche i documenti
cifrati a riposo (``PCTENC``) con estensione testuale (.eml, .xml, .html, .txt…): li decodificava byte per
byte (latin-1 o cp1252), sostituiva le coppie che sembravano accenti rovinati («Ã¨» → «è») e li risalvava in
UTF-8. Il file risultante è ×1,5 circa, ha ancora l'intestazione ``PCTENC`` ma non si decifra più
(``InvalidTag``).

Il danno è reversibile con certezza:

1. il passaggio byte → carattere → UTF-8 si inverte senza perdita;
2. le coppie sostituite (poche decine per file) si ritrovano una per una, perché AES-GCM cifra a flusso:
   decifrando senza verifica il testo resta leggibile fino al primo byte mancante, e solo rimettendo la
   coppia giusta torna leggibile;
3. il sigillo di autenticità di AES-GCM (16 byte) conferma che i byte ricostruiti sono **esattamente**
   quelli scritti in origine: o il sigillo torna, o il recupero è rifiutato. Nessun risultato approssimato.

Questo modulo non scrive nulla: restituisce i byte cifrati originali (e il contenuto in chiaro) a chi decide
se e come ripristinarli. Base normativa: art. 20 CAD e art. 3 D.M. 44/2011 (integrità degli originali).
"""

from __future__ import annotations

import codecs
import os
from dataclasses import dataclass
from itertools import combinations, product

from pct.document_crypto import ENC_MAGIC, doc_key

# Caratteri che la vecchia riparazione scriveva al posto di una sequenza «rovinata».
_BERSAGLI = "àèéìòùÀÈÉÌÒÙ—–€’‘“”…•"
_CODIFICHE = ("latin-1", "cp1252", "cp1250")
_FINESTRA = 32  # byte di testo in chiaro guardati per decidere una coppia
_CODA = 48  # ultimi byte (sigillo compreso) decisi provando tutte le combinazioni
_MAX_AMBIGUI_ENUMERATI = 14
_VICINI = 8  # coppie dubbie vicine valutate insieme
_MAX_COMBINAZIONI = 1 << 16
_LEGGIBILI = frozenset(b"\t\r\n") | frozenset(range(0x20, 0x7F))


@dataclass(frozen=True, slots=True)
class RecuperoRicodifica:
    cifrato_originale: bytes
    contenuto: bytes
    codifica: str
    coppie_ripristinate: int


def sembra_ricodificato_come_testo(data: bytes) -> bool:
    """Vero se un file ``PCTENC`` ha la forma tipica della riscrittura come testo (UTF-8 valido, ×1,5)."""
    if not data.startswith(ENC_MAGIC) or len(data) < len(ENC_MAGIC) + 40:
        return False
    corpo = data[len(ENC_MAGIC):]
    try:
        corpo.decode("utf-8")
    except UnicodeDecodeError:
        return False
    # Byte cifrati veri non sono mai UTF-8 valido oltre poche decine di byte.
    return True


def _alternative(codifica: str) -> dict[str, list[bytes]]:
    """Per ogni carattere bersaglio: le sequenze di byte originali da cui può derivare."""
    mappa: dict[str, list[bytes]] = {}
    for bersaglio in _BERSAGLI:
        opzioni: list[bytes] = []
        try:
            opzioni.append(bersaglio.encode(codifica))  # era già quel byte, nessuna sostituzione
        except UnicodeError:
            pass
        grezzo = bersaglio.encode("utf-8")  # la sequenza «rovinata» sostituita dalla riparazione
        if grezzo not in opzioni:
            try:
                # Era sostituita solo se, letta con la codifica usata, dava caratteri validi.
                grezzo.decode(codifica)
                opzioni.append(grezzo)
            except UnicodeError:
                pass
        if opzioni:
            mappa[bersaglio] = opzioni
    return mappa


def _segmenti(testo: str, codifica: str) -> list[list[bytes]] | None:
    """Il testo del file come sequenza di segmenti; un segmento con più opzioni è una coppia da decidere."""
    alternative = _alternative(codifica)
    segmenti: list[list[bytes]] = []
    certo = bytearray()
    for carattere in testo:
        opzioni = alternative.get(carattere)
        if opzioni is None:
            try:
                certo += carattere.encode(codifica)
            except UnicodeError:
                return None
            continue
        if len(opzioni) == 1:
            certo += opzioni[0]
            continue
        if certo:
            segmenti.append([bytes(certo)])
            certo = bytearray()
        segmenti.append(opzioni)
    if certo:
        segmenti.append([bytes(certo)])
    return segmenti


def _flusso(chiave: bytes, nonce: bytes, lunghezza: int) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    # AES-GCM con nonce di 96 bit: il primo blocco dei dati usa il contatore 2.
    cifrario = Cipher(algorithms.AES(chiave), modes.CTR(nonce + b"\x00\x00\x00\x02")).encryptor()
    return cifrario.update(bytes(lunghezza))


def _illeggibili(cifrato: bytes, flusso: bytes, posizione: int) -> int:
    """Quanti caratteri del testo in chiaro non sono testo (byte di controllo o UTF-8 non valido)."""
    chiaro = bytes(byte ^ flusso[posizione + indice] for indice, byte in enumerate(cifrato))
    if all(byte in _LEGGIBILI for byte in chiaro):
        return 0
    # Un carattere accentato tagliato dall'inizio o dalla fine della finestra non è un errore: i byte di
    # continuazione iniziali si saltano e la decodifica incrementale tiene in sospeso la coda incompleta.
    inizio = 0
    while inizio < min(3, len(chiaro)) and 0x80 <= chiaro[inizio] < 0xC0:
        inizio += 1
    testo = codecs.getincrementaldecoder("utf-8")(errors="replace").decode(chiaro[inizio:], final=False)
    return sum(1 for carattere in testo if carattere == "\ufffd" or (ord(carattere) < 32 and carattere not in "\t\r\n"))


def _decidi(segmenti: list[list[bytes]], inizi: list[int], indice: int, limite_indice: int, minimi: bytes,
            fine_dati: int, flusso: bytes, dati: int) -> tuple[list[bytes], int]:
    """Decide il segmento dubbio ``indice`` (e i dubbi attaccati) dal testo in chiaro che ne segue.

    Restituisce le forme originali possibili del tratto deciso e l'indice del primo segmento non deciso.
    Le coppie dubbie vicine si valutano insieme: scambiarne due lascia il testo allineato poco dopo, e se il
    testo resta leggibile in entrambi i modi le due forme (di pari lunghezza) restano entrambe candidate: le
    giudica alla fine il sigillo.
    """
    opzioni = segmenti[indice]
    inizio = inizi[indice]
    limite = min(inizio + _FINESTRA, fine_dati)
    if _illeggibili(minimi[inizio:limite], flusso, dati) == 0:
        return [opzioni[0]], indice + 1
    vicini: list[int] = []
    ultimo = indice
    while ultimo < len(segmenti) and inizi[ultimo] < limite:
        if len(segmenti[ultimo]) > 1:
            if len(vicini) == _VICINI:
                limite = inizi[ultimo]  # la finestra finisce prima del primo dubbio non valutato
                break
            vicini.append(ultimo)
        ultimo += 1
    coda_minima = minimi[inizi[ultimo]:] if ultimo < len(segmenti) else b""
    voti: list[tuple[tuple[int, int], set[int]]] = []
    for maschera in range(1 << len(vicini)):
        espansi = {vicini[bit] for bit in range(len(vicini)) if maschera >> bit & 1}
        corpo = b"".join(segmenti[i][1] if i in espansi else segmenti[i][0] for i in range(indice, ultimo))
        lunghezza = max(0, limite - inizio + len(espansi))
        candidato = (corpo + coda_minima[:lunghezza])[:lunghezza]
        voti.append(((_illeggibili(candidato, flusso, dati), len(espansi)), espansi))
    migliore = min(voto for voto, _ in voti)
    pari = [espansi for voto, espansi in voti if voto == migliore]
    # Tratto deciso ora: il solo segmento ``indice``, oppure fino all'ultimo punto in cui le letture pari differiscono.
    diversi = [i for i in vicini if any(i in espansi for espansi in pari) and not all(i in espansi for espansi in pari)]
    fine_tratto = max(indice + 1, min(limite_indice, max(diversi) + 1 if diversi else indice + 1))
    forme: list[bytes] = []
    for espansi in pari:
        forma = b"".join(segmenti[i][1] if i in espansi else segmenti[i][0] for i in range(indice, fine_tratto))
        if forma not in forme:
            forme.append(forma)
    return forme, fine_tratto


def _ricostruisci(segmenti: list[list[bytes]], chiave: bytes) -> tuple[bytes, int] | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    minimi = b"".join(opzioni[0] for opzioni in segmenti)
    if len(minimi) < 12 + 16:
        return None
    inizi: list[int] = []  # byte in cui inizia ogni segmento, nella forma più corta
    posizione = 0
    for opzioni in segmenti:
        inizi.append(posizione)
        posizione += len(opzioni[0])
    totale_minimo = posizione
    ambigui = [indice for indice, opzioni in enumerate(segmenti) if len(opzioni) > 1]
    testa = [indice for indice in ambigui if inizi[indice] < 12]
    coda = [indice for indice in ambigui if inizi[indice] >= totale_minimo - _CODA]
    if len(testa) > 6 or len(coda) > _MAX_AMBIGUI_ENUMERATI:
        return None
    aes = AESGCM(chiave)
    primo_di_coda = coda[0] if coda else len(segmenti)
    # 1. Nonce (12 byte): le rare coppie al suo interno si provano tutte.
    for quanti_testa in range(len(testa) + 1):
        for scelti_testa in combinations(testa, quanti_testa):
            scelta = {indice: segmenti[indice][1] for indice in scelti_testa}
            prefisso = b"".join(scelta.get(indice, opzioni[0]) for indice, opzioni in enumerate(segmenti)
                                if inizi[indice] < 12)
            if len(prefisso) < 12:
                continue
            flusso = _flusso(chiave, prefisso[:12], totale_minimo + 2 * len(ambigui) + _FINESTRA + 64)
            # 2. Corpo: ogni coppia dubbia si decide guardando se il testo in chiaro resta leggibile.
            pezzi: list[list[bytes]] = []
            lunghezza = 0
            indice = 0
            while indice < primo_di_coda:
                opzioni = segmenti[indice]
                if len(opzioni) == 1 or indice in testa:
                    forme, successivo = [scelta.get(indice, opzioni[0])], indice + 1
                else:
                    forme, successivo = _decidi(segmenti, inizi, indice, primo_di_coda, minimi,
                                                totale_minimo - 16, flusso, lunghezza - 12)
                pezzi.append(forme)
                lunghezza += len(forme[0])
                indice = successivo
            # 3. Coda, sigillo e tratti rimasti dubbi: tutte le combinazioni; giudice è il sigillo.
            pezzi.extend(segmenti[i] for i in range(primo_di_coda, len(segmenti)))
            dubbi = [i for i, forme in enumerate(pezzi) if len(forme) > 1]
            combinazioni = 1
            for i in dubbi:
                combinazioni *= len(pezzi[i])
            if combinazioni > _MAX_COMBINAZIONI:
                continue
            base = [forme[0] for forme in pezzi]
            for forme_scelte in product(*(pezzi[i] for i in dubbi)):
                for i, forma in zip(dubbi, forme_scelte):
                    base[i] = forma
                finale = b"".join(base)
                try:
                    aes.decrypt(finale[:12], finale[12:], None)
                except InvalidTag:
                    continue
                return finale, len(finale) - totale_minimo
    return None


def recupera_cifrato_ricodificato(data: bytes) -> RecuperoRicodifica | None:
    """Ricostruisce i byte cifrati originali di un ``PCTENC`` riscritto come testo; ``None`` se non è il caso.

    Il risultato è restituito solo se il sigillo AES-GCM conferma l'autenticità: è quindi identico, byte per
    byte, al file scritto in origine.
    """
    chiave = doc_key()
    if not chiave or not sembra_ricodificato_come_testo(data):
        return None
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        testo = data[len(ENC_MAGIC):].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if "\ufffd" in testo:
        return None  # byte sostituiti dal carattere di errore: informazione persa
    for codifica in _CODIFICHE:
        segmenti = _segmenti(testo, codifica)
        if segmenti is None:
            continue
        esito = _ricostruisci(segmenti, chiave)
        if esito is None:
            continue
        corpo, sostituzioni = esito
        contenuto = AESGCM(chiave).decrypt(corpo[:12], corpo[12:], None)
        return RecuperoRicodifica(ENC_MAGIC + corpo, contenuto, codifica, sostituzioni)
    return None


def ripristina_file_ricodificato(percorso: str | os.PathLike[str], *, impronta_attesa: str = "") -> RecuperoRicodifica | None:
    """Rimette sul disco i byte cifrati originali di un file riscritto come testo; ``None`` se non si può.

    Scrive solo se il sigillo AES-GCM conferma i byte ricostruiti e, quando l'inventario del fascicolo ne
    conosce l'impronta (``impronta_attesa``), solo se coincide. La scrittura è atomica: in ogni altro caso il
    file resta com'è.
    """
    import hashlib
    from pathlib import Path

    from pct.scrittura_sicura import scrivi_atomico

    file = Path(percorso)
    recupero = recupera_cifrato_ricodificato(file.read_bytes())
    if recupero is None:
        return None
    attesa = str(impronta_attesa or "").strip().lower()
    if attesa and hashlib.sha256(recupero.cifrato_originale).hexdigest() != attesa:
        return None
    scrivi_atomico(file, recupero.cifrato_originale)
    return recupero


__all__ = [
    "RecuperoRicodifica", "recupera_cifrato_ricodificato", "ripristina_file_ricodificato",
    "sembra_ricodificato_come_testo",
]
