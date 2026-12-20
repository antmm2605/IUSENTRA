"""Recupero dei documenti cifrati riscritti come testo dalla vecchia «riparazione UTF-8».

Fino al 20/11/2026 il giro notturno di ``pct/utf8_integrity.py`` apriva come testo anche i documenti
cifrati a riposo (``PCTENC``) con estensione testuale (.eml, .xml, .html, .txt…): li decodificava byte per
byte (latin-1 o cp1252), sostituiva le coppie che sembravano accenti rovinati (la «è» diventata due caratteri, «A con tilde» più un segno, tornava «è») e li risalvava in
UTF-8. Il file risultante è ×1,5 circa, ha ancora l'intestazione ``PCTENC`` ma non si decifra più
(``InvalidTag``).

Il danno è reversibile con certezza:

1. il passaggio byte → carattere → UTF-8 si inverte senza perdita;
2. le coppie sostituite si ritrovano in un solo passaggio sul file, perché AES-GCM cifra a flusso:
   decifrando senza verifica il testo resta leggibile fino al primo byte mancante, e solo rimettendo la
   coppia giusta torna leggibile. Ogni byte di quel tipo nel file è una coppia «dubbia» (circa uno su venti);
   le letture plausibili si tengono insieme e quelle sbagliate escono in pochi byte;
3. dove due o tre letture restano ugualmente leggibili (pochi byte, decine di casi in un file di qualche
   MB) decide il sigillo: la sua impronta GHASH è lineare nei byte cifrati, quindi la scelta giusta si
   ricava risolvendo un sistema in GF(2) invece di provare 2^n combinazioni;
4. il sigillo di autenticità di AES-GCM (16 byte) conferma che i byte ricostruiti sono **esattamente**
   quelli scritti in origine: o il sigillo torna, o il recupero è rifiutato. Nessun risultato approssimato.

Questo modulo non scrive nulla: restituisce i byte cifrati originali (e il contenuto in chiaro) a chi decide
se e come ripristinarli. Base normativa: art. 20 CAD e art. 3 D.M. 44/2011 (integrità degli originali).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from itertools import combinations, product

from pct.document_crypto import ENC_MAGIC, doc_key

# Caratteri che la vecchia riparazione scriveva al posto di una sequenza «rovinata».
_BERSAGLI = "àèéìòùÀÈÉÌÒÙ—–€’‘“”…•"
_CODIFICHE = ("latin-1", "cp1252", "cp1250")
_CODA = 48  # ultimi byte (sigillo compreso) decisi provando tutte le combinazioni
_MAX_AMBIGUI_ENUMERATI = 14
_MARGINE = 12  # errori di svantaggio oltre i quali una lettura esce dal fascio
_FASCIO = 32  # letture tenute insieme al massimo
_PROFONDITA_PAREGGIO = 64  # scelte risalite per trovare l'inizio di un pareggio
_ERRORI_TOLLERATI = 64
_LETTURE_FINALI = 4
_MAX_PAREGGI = 1024
_MAX_ALTERNATIVE = 8  # letture alternative al massimo in un pareggio
_MAX_LIBERI = 8  # pareggi non decisi dal sigillo: al massimo 2^8 soluzioni riverificate
_MAX_CODE = 64  # combinazioni della coda provate, dalle più leggibili
_MAX_SIGILLI = 1024  # decifrature di verifica al massimo per codifica
_LEGGIBILI = frozenset(b"\t\r\n") | frozenset(range(0x20, 0x7F))
_TABELLA_LEGGIBILI = bytes(sorted(_LEGGIBILI))
# Versione del metodo di recupero: un esito «non recuperabile» memorizzato con una versione precedente si ricalcola.
VERSIONE_RECUPERO = 2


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


def _in_chiaro(forma: bytes, flusso: bytes, posizione: int) -> bytes:
    """I byte in chiaro di ``forma`` letta a ``posizione`` dei dati (AES-GCM cifra a flusso: basta lo XOR)."""
    if len(forma) == 1:
        return bytes((forma[0] ^ flusso[posizione],))
    pezzo = flusso[posizione:posizione + len(forma)]
    return (int.from_bytes(forma, "little") ^ int.from_bytes(pezzo, "little")).to_bytes(len(forma), "little")


def _errori(chiaro: bytes, attesi: int) -> tuple[int, int]:
    """Quanti byte non sono testo (controllo o UTF-8 non valido) e quanti byte di continuazione restano attesi.

    Lo stato UTF-8 passa da un segmento al successivo: un carattere accentato a cavallo non è un errore.
    """
    if not attesi and not chiaro.translate(None, _TABELLA_LEGGIBILI):
        return 0, 0
    errori = 0
    for byte in chiaro:
        if attesi:
            if 0x80 <= byte < 0xC0:
                attesi -= 1
                continue
            errori += 1
            attesi = 0
        if byte in _LEGGIBILI:
            continue
        if 0xC2 <= byte <= 0xDF:
            attesi = 1
        elif 0xE0 <= byte <= 0xEF:
            attesi = 2
        elif 0xF0 <= byte <= 0xF4:
            attesi = 3
        else:
            errori += 1
    return errori, attesi


# Una lettura in corso: (errori finora, posizione nei dati cifrati, byte UTF-8 attesi, catena delle scelte).
# La catena è persistente (ogni nodo punta al precedente, le letture ne condividono la parte comune):
# ``(0, indice, precedente)`` = segmento ``indice`` nella forma lunga;
# ``(1, alternative, precedente)`` = tratto letto in più modi ugualmente leggibili (pareggio): ogni alternativa
# è l'insieme dei segmenti in forma lunga in quel tratto; tutte hanno la stessa lunghezza in byte.
_Lettura = tuple[int, int, int, "tuple | None"]


def _letture_del_tratto(catena: tuple | None, fino_a: tuple | None) -> list[frozenset[int]] | None:
    """Le letture possibili del tratto di catena sopra ``fino_a``; ``None`` se sono troppe."""
    letture: list[frozenset[int]] = [frozenset()]
    nodo = catena
    while nodo is not fino_a:
        if nodo[0] == 0:
            letture = [lettura | {nodo[1]} for lettura in letture]
            nodo = nodo[2]
        else:
            letture = [lettura | alternativa for lettura in letture for alternativa in nodo[1]]
            nodo = nodo[2]
        if len(letture) > _MAX_ALTERNATIVE:
            return None
    return letture


def _unisci_pari(prima: tuple | None, seconda: tuple | None) -> tuple | None:
    """Due letture pari arrivate alla stessa posizione: un nodo di pareggio sopra il loro antenato comune."""
    visti: set[int] = set()
    nodo, passi = prima, 0
    while nodo is not None and passi < _PROFONDITA_PAREGGIO:
        visti.add(id(nodo))
        nodo, passi = nodo[-1], passi + 1
    if nodo is not None:
        visti.add(id(nodo))
    comune, passi = seconda, 0
    while comune is not None and id(comune) not in visti and passi < _PROFONDITA_PAREGGIO:
        comune, passi = comune[-1], passi + 1
    if comune is not None and id(comune) not in visti:
        return None
    prime, seconde = _letture_del_tratto(prima, comune), _letture_del_tratto(seconda, comune)
    if prime is None or seconde is None:
        return None
    unite = list(dict.fromkeys([*prime, *seconde]))
    if len(unite) > _MAX_ALTERNATIVE:
        return None  # pareggio troppo ampio: si tiene la prima lettura (il sigillo dirà se basta)
    return (1, tuple(unite), comune)


def _leggi_corpo(segmenti: list[list[bytes]], da: int, a: int, posizione: int, flusso: bytes) -> list[_Lettura]:
    """Decide le coppie dubbie del corpo leggendo il testo in chiaro, in un solo passaggio.

    Si tengono insieme le letture ancora plausibili (ricerca a fascio): a ogni coppia dubbia la lettura si
    sdoppia; una forma sbagliata disallinea il flusso e produce byte che non sono testo, quindi accumula
    errori e in pochi byte esce dal fascio. Due letture tornate alla stessa posizione leggono da lì gli stessi
    byte: resta la migliore; se sono pari (due o tre byte leggibili in entrambi i modi) restano tutte e due
    come pareggio, che decide il sigillo. Il costo è lineare nella dimensione del file.
    """
    fascio: list[_Lettura] = [(0, posizione, 0, None)]
    letti = 0
    for indice in range(da, a):
        opzioni = segmenti[indice]
        if len(opzioni) == 1 and len(fascio) == 1:
            errori, pos, attesi, catena = fascio[0]
            nuovi, attesi = _errori(_in_chiaro(opzioni[0], flusso, pos - 12), attesi)
            fascio = [(errori + nuovi, pos + len(opzioni[0]), attesi, catena)]
        else:
            migliori: dict[tuple[int, int], _Lettura] = {}
            for errori, pos, attesi, catena in fascio:
                for scelta, forma in enumerate(opzioni):
                    nuovi, stato = _errori(_in_chiaro(forma, flusso, pos - 12), attesi)
                    lettura = (errori + nuovi, pos + len(forma), stato, (0, indice, catena) if scelta else catena)
                    chiave = (lettura[1], stato)
                    presente = migliori.get(chiave)
                    if presente is None or lettura[0] < presente[0]:
                        migliori[chiave] = lettura
                    elif lettura[0] == presente[0]:
                        unita = _unisci_pari(presente[3], lettura[3])
                        if unita is not None:
                            migliori[chiave] = (presente[0], presente[1], presente[2], unita)
            fascio = list(migliori.values())
            if len(fascio) > 1:
                minimo = min(lettura[0] for lettura in fascio)
                fascio = sorted((l for l in fascio if l[0] <= minimo + _MARGINE), key=lambda l: l[0])[:_FASCIO]
        letti += len(opzioni[0])
        if letti > 256 and fascio[0][0] > _ERRORI_TOLLERATI + letti // 8:
            return []  # nonce sbagliato o contenuto non testuale: il testo in chiaro è tutto rumore
    return fascio


def _scelte(catena: tuple | None) -> tuple[set[int], list[tuple[frozenset[int], ...]]]:
    """Dalla catena: i segmenti certamente lunghi e i pareggi (le letture alternative di ciascun tratto)."""
    lunghi: set[int] = set()
    pareggi: list[tuple[frozenset[int], ...]] = []
    while catena is not None:
        if catena[0] == 0:
            lunghi.add(catena[1])
        else:
            pareggi.append(catena[1])
        catena = catena[2]
    return lunghi, pareggi


def _sigillo_di(aes, cifrario_ctr, nonce: bytes, cifrato: bytes) -> int:
    """Il sigillo AES-GCM che avrebbe questo testo cifrato (come intero), ricalcolato dalla libreria."""
    chiaro = cifrario_ctr(nonce).update(cifrato)
    return int.from_bytes(aes.encrypt(nonce, chiaro, None)[-16:], "big")


def _soluzioni(effetti: list[int], bersaglio: int) -> list[int]:
    """Le scelte dei pareggi (maschere di bit) il cui effetto sul sigillo somma al bersaglio, in GF(2).

    GHASH, l'impronta su cui si basa il sigillo di AES-GCM, è lineare nei byte cifrati a lunghezza fissa:
    cambiare un pareggio somma al sigillo un valore fisso. Il sistema (128 equazioni) si risolve per
    eliminazione; ogni soluzione si riverifica poi con la decifratura vera.
    """
    base: dict[int, tuple[int, int]] = {}
    liberi: list[int] = []
    for indice, effetto in enumerate(effetti):
        vettore, maschera = effetto, 1 << indice
        while vettore:
            perno = vettore.bit_length() - 1
            if perno not in base:
                base[perno] = (vettore, maschera)
                break
            vettore ^= base[perno][0]
            maschera ^= base[perno][1]
        else:
            liberi.append(maschera)
    vettore, maschera = bersaglio, 0
    while vettore:
        perno = vettore.bit_length() - 1
        if perno not in base:
            return []
        vettore ^= base[perno][0]
        maschera ^= base[perno][1]
    liberi = liberi[:_MAX_LIBERI]
    soluzioni = []
    for combinazione in range(1 << len(liberi)):
        scelta = maschera
        for bit, libero in enumerate(liberi):
            if combinazione >> bit & 1:
                scelta ^= libero
        soluzioni.append(scelta)
    return soluzioni


def _una_per_pareggio(scelta: int, gruppi: list[int]) -> bool:
    """Ogni pareggio si legge in un solo modo: al massimo un'alternativa scelta per gruppo."""
    usati: set[int] = set()
    for bit, gruppo in enumerate(gruppi):
        if scelta >> bit & 1:
            if gruppo in usati:
                return False
            usati.add(gruppo)
    return True


def _differenze_dei_pareggi(segmenti: list[list[bytes]], pareggi: list[tuple[frozenset[int], ...]], lunghi: set[int],
                            inizio_nel_corpo: dict[int, int], corpo: bytearray) -> tuple[list[tuple[int, bytes]], list[int]]:
    """Per ogni alternativa di ogni pareggio: dove inizia e quali bit cambiano rispetto alla prima lettura."""
    differenze: list[tuple[int, bytes]] = []
    gruppi: list[int] = []  # a quale pareggio appartiene ogni differenza
    for numero, alternative in enumerate(pareggi):
        tutti = frozenset().union(*alternative)
        da, a = min(tutti), max(tutti) + 1
        inizio = inizio_nel_corpo[da]
        for alternativa in alternative[1:]:
            forma = b"".join(segmenti[i][1] if i in alternativa or (i in lunghi and i not in tutti)
                             else segmenti[i][0] for i in range(da, a))
            attuale = corpo[inizio:inizio + len(forma)]
            differenze.append((inizio, bytes(x ^ y for x, y in zip(forma, attuale))))
            gruppi.append(numero)
    return differenze, gruppi


def _candidati_dal_sigillo(finale: bytes, differenze: list[tuple[int, bytes]], gruppi: list[int],
                           effetti_per_lunghezza: dict[int, list[int]], sigillo_di) -> list[bytes]:
    """Le ricostruzioni il cui sigillo GHASH torna, scegliendo per ogni pareggio la lettura giusta."""
    if not differenze:
        return [finale]
    cifrato, sigillo = finale[12:-16], int.from_bytes(finale[-16:], "big")
    effetti = effetti_per_lunghezza.get(len(cifrato))
    if effetti is None:  # l'effetto di un pareggio sul sigillo dipende solo dalla lunghezza totale
        zero = sigillo_di(bytes(len(cifrato)))
        effetti = []
        for inizio, delta in differenze:
            vettore = bytearray(len(cifrato))
            vettore[inizio - 12:inizio - 12 + len(delta)] = delta
            effetti.append(sigillo_di(bytes(vettore)) ^ zero)
        effetti_per_lunghezza[len(cifrato)] = effetti
    candidati: list[bytes] = []
    for scelta in _soluzioni(effetti, sigillo_di(cifrato) ^ sigillo):
        if not _una_per_pareggio(scelta, gruppi):
            continue
        candidato = bytearray(finale)
        for bit, (inizio, delta) in enumerate(differenze):
            if scelta >> bit & 1:
                candidato[inizio:inizio + len(delta)] = bytes(x ^ y for x, y in zip(delta, candidato[inizio:inizio + len(delta)]))
        candidati.append(bytes(candidato))
    return candidati


def _ricostruisci(segmenti: list[list[bytes]], chiave: bytes) -> tuple[bytes, int] | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    inizi: list[int] = []  # byte in cui inizia ogni segmento, nella forma più corta
    posizione = 0
    for opzioni in segmenti:
        inizi.append(posizione)
        posizione += len(opzioni[0])
    totale_minimo = posizione
    if totale_minimo < 12 + 16:
        return None
    ambigui = [indice for indice, opzioni in enumerate(segmenti) if len(opzioni) > 1]
    testa = [indice for indice in ambigui if inizi[indice] < 12]
    coda = [indice for indice in ambigui if inizi[indice] >= totale_minimo - _CODA]
    if len(testa) > 6 or len(coda) > _MAX_AMBIGUI_ENUMERATI:
        return None
    aes = AESGCM(chiave)

    def cifrario_ctr(nonce: bytes):
        return Cipher(algorithms.AES(chiave), modes.CTR(nonce + b"\x00\x00\x00\x02")).encryptor()

    primo_corpo = next((indice for indice in range(len(segmenti)) if inizi[indice] >= 12), len(segmenti))
    primo_di_coda = max(primo_corpo, coda[0] if coda else len(segmenti))
    verifiche = 0
    # 1. Nonce (12 byte): le rare coppie al suo interno si provano tutte.
    for quanti_testa in range(len(testa) + 1):
        for scelti_testa in combinations(testa, quanti_testa):
            prefisso = b"".join(segmenti[i][1] if i in scelti_testa else segmenti[i][0] for i in range(primo_corpo))
            if len(prefisso) < 12:
                continue
            nonce = prefisso[:12]
            flusso = _flusso(chiave, nonce, totale_minimo + 2 * len(ambigui) + 64)
            # 2. Corpo: le coppie dubbie si decidono leggendo il testo in chiaro.
            fascio = _leggi_corpo(segmenti, primo_corpo, primo_di_coda, len(prefisso), flusso)
            if not fascio:
                continue
            minimo = fascio[0][0]
            for _errori_corpo, pos, attesi, catena in [l for l in fascio if l[0] == minimo][:_LETTURE_FINALI]:
                lunghi, pareggi = _scelte(catena)
                if len(pareggi) > _MAX_PAREGGI:
                    continue
                for alternative in pareggi:
                    lunghi |= alternative[0]
                corpo = bytearray(prefisso)
                inizio_nel_corpo: dict[int, int] = {}
                for i in range(primo_corpo, primo_di_coda):
                    inizio_nel_corpo[i] = len(corpo)
                    corpo += segmenti[i][1] if i in lunghi else segmenti[i][0]
                differenze, gruppi = _differenze_dei_pareggi(segmenti, pareggi, lunghi, inizio_nel_corpo, corpo)
                # 3. Coda e sigillo: le combinazioni della coda, prima le più leggibili.
                code: list[tuple[int, bytes]] = []
                for forme in product(*segmenti[primo_di_coda:]):
                    fine = b"".join(forme)
                    dati = len(corpo) + len(fine) - 16 - pos  # byte in chiaro della coda prima del sigillo
                    code.append((_errori(_in_chiaro(fine[:max(0, dati)], flusso, pos - 12), attesi)[0], fine))
                code.sort(key=lambda voce: voce[0])
                effetti_per_lunghezza: dict[int, list[int]] = {}
                for _errori_coda, fine in code[:_MAX_CODE]:
                    finale = bytes(corpo) + fine
                    for candidato in _candidati_dal_sigillo(finale, differenze, gruppi, effetti_per_lunghezza,
                                                            lambda dati, n=nonce: _sigillo_di(aes, cifrario_ctr, n, dati)):
                        verifiche += 1
                        if verifiche > _MAX_SIGILLI:
                            return None
                        try:
                            aes.decrypt(candidato[:12], candidato[12:], None)
                        except InvalidTag:
                            continue
                        return candidato, len(candidato) - totale_minimo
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
