"""La notifica a mezzo PEC riferita all'atto notificato: quale atto, a chi, quando, con quali ricevute.

Una notifica in proprio dell'avvocato (art. 3-bis L. 53/1994) è un messaggio PEC con oggetto
«notificazione ai sensi della legge n. 53 del 1994» (comma 4) e con la relata nel corpo o in un file
firmato (comma 5), che elenca gli atti notificati (lett. b) e i destinatari con l'indirizzo dei
pubblici elenchi (lett. c-d). La notifica si perfeziona per il destinatario con la ricevuta di
avvenuta consegna (comma 3); le ricevute di accettazione e consegna portano lo stesso oggetto.
Il riferimento al Message-ID originale distingue i tentativi; ogni consegna riguarda la PEC indicata
nella ricevuta. Questo modulo correla testi già estratti: non verifica firme o integrità degli EML.

Regole (collaudo dei fascicoli reali del 10/11/2026, difetti G-3 e G-5):

1. **La prova è dell'atto elencato nella relata**, non di qualunque atto del fascicolo: la relata dice
   «I seguenti atti: A) - Sentenza (File: Sentenza.PDF)». Il file si collega al documento del
   fascicolo con lo stesso nome (o la sua copia «(originale notificato)»).
2. **Le ricevute si raggruppano per tentativo** (Message-ID originale): il solo «Notifica_ID»
   non basta quando un invio è stato ripetuto. Dati incompleti restano da verificare.
3. **Una ricevuta PEC senza oggetto di notificazione non è una notifica** (una diffida, una richiesta
   di pagamento, una comunicazione): art. 3-bis, comma 4, L. 53/1994.
4. **La notifica non precede l'atto**: una spedizione datata prima della data dell'atto non può
   riguardarlo.

Modulo puro: riceve i testi già letti (indice documentale) e non scrive nulla.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePath
from typing import Any, Iterable, Mapping

NORMA = "art. 3-bis L. 53/1994"

# Oggetto della notificazione in proprio (art. 3-bis, comma 4, L. 53/1994).
NOTIFICAZIONE_L53 = re.compile(
    r"notificazion\w*\s+ai\s+sensi\s+della\s+l(?:egge|\.)\s*(?:n\.?\s*)?53|\bl(?:egge|\.)\s*(?:n\.?\s*)?53\s*(?:/|del|-|_)\s*(?:19)?94",
    re.IGNORECASE,
)
_ID_SPEDIZIONE = re.compile(r"Notifica[_ ]?ID\s*[:_]\s*([A-Za-z0-9][A-Za-z0-9._-]{3,})", re.IGNORECASE)
_OGGETTO = re.compile(r"(?im)^[ \t]*(?:Oggetto|Subject):[ \t]*(.+)$")
_DATA_INTESTAZIONE = re.compile(r"(?im)^[ \t]*(?:Data|Date):[ \t]*(.+)$")
_DATA_IT = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_DATA_RFC = re.compile(r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(\d{4})\b", re.IGNORECASE)
_MESI = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_GIORNO_CONSEGNA = re.compile(r"Il\s+giorno\s+(\d{1,2}/\d{1,2}/\d{4})", re.IGNORECASE)
_HO_NOTIFICATO = re.compile(r"\bHO\s+NOTIFICATO\s+A\b", re.IGNORECASE)
_SEGUENTI_ATTI = re.compile(r"\bI\s+seguenti\s+atti\s*:", re.IGNORECASE)
_FINE_ATTI = re.compile(r"\b(?:DICHIARO|ATTESTO)\b")
_VOCE_ATTO = re.compile(r"(?m)^\s*[A-Z]\)\s*-\s*(?P<titolo>.+?)\s*\(\s*File\s*:\s*(?P<file>[^)]+?)\s*\)")
_VOCE_DESTINATARIO = re.compile(r"(?m)^\s*\d+\)\s*-\s*(?P<nome>.+?)(?=\s+C\.?\s*F\.?\s*[:.]|\s+in\s+persona|\s+mediante|\s*$)")
_COPIA_NOTIFICATA = re.compile(r"\s*\((?:originale|copia)\s+notificat[ao]\)\s*", re.IGNORECASE)


def _piano(testo: str) -> str:
    testo = unicodedata.normalize("NFKD", str(testo or ""))
    return "".join(c for c in testo if not unicodedata.combining(c))


def _data_iso(testo: str) -> str:
    testo = str(testo or "")
    trovata = _DATA_IT.search(testo)
    if trovata:
        giorno, mese, anno = (int(x) for x in trovata.groups())
    else:
        trovata = _DATA_RFC.search(testo)
        if not trovata:
            return ""
        giorno, mese, anno = int(trovata.group(1)), _MESI[trovata.group(2)[:3].lower()], int(trovata.group(3))
    try:
        return date(anno, mese, giorno).isoformat()
    except ValueError:
        return ""


def chiave_nome(nome: str) -> str:
    """Il nome del file senza estensione, senza «(originale notificato)», minuscolo e senza segni."""
    stelo = PurePath(str(nome or "").strip()).name
    for _ in range(2):  # «x.pdf.p7m»
        if re.search(r"\.(pdf|p7m|doc|docx|eml|xml|tsd|odt|rtf|txt|jpe?g|png|tiff?)$", stelo, re.IGNORECASE):
            stelo = stelo.rsplit(".", 1)[0]
    stelo = _COPIA_NOTIFICATA.sub(" ", stelo)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _piano(stelo).lower()).split())


def e_notificazione_l53(testo: str) -> bool:
    """Vero se il testo (oggetto, nome o corpo del messaggio) è quello di una notificazione ex L. 53/1994."""
    return bool(NOTIFICAZIONE_L53.search(_piano(testo)))


@dataclass
class NotificaPec:
    """Un tentativo di invio e i riscontri testuali dei singoli destinatari."""

    spedizione: str
    messaggio: str = ""
    data: str = ""  # giorno dell'invio, mai ricavato da una consegna
    atti: list[dict[str, str]] = field(default_factory=list)
    destinatari: list[str] = field(default_factory=list)
    accettazioni: list[str] = field(default_factory=list)
    consegne: list[dict[str, str]] = field(default_factory=list)
    documenti: list[str] = field(default_factory=list)
    message_id: str = ""
    tentativo_id: str = ""
    destinatari_pec: list[str] = field(default_factory=list)
    esiti_negativi: list[dict[str, str]] = field(default_factory=list)
    motivi_ambiguita: list[dict[str, str]] = field(default_factory=list)

    @property
    def esiti_destinatari(self) -> list[dict[str, Any]]:
        esiti = []
        for pec in self.destinatari_pec:
            positive = [c for c in self.consegne if c.get("pec") == pec and c.get("data")]
            negative = [c for c in self.esiti_negativi if c.get("pec") == pec]
            incerte = [c for c in self.esiti_negativi if not c.get("pec")]
            stato = ("discordante" if positive else "negativo") if negative else (
                "consegnato" if positive else "ricevuta_mancante")
            esiti.append({"pec": pec, "stato": "da_verificare" if incerte else stato,
                          "date": sorted({c["data"] for c in positive}),
                          "ricevute": sorted({c["documento"] for c in positive + negative + incerte})})
        return esiti

    @property
    def perfezionata(self) -> bool:
        """Compatibilità del campo storico: correlazione completa, non verifica crittografica."""
        return bool(self.atti and self.message_id and self.destinatari_pec and not self.motivi_ambiguita
                    and all(e["stato"] == "consegnato" for e in self.esiti_destinatari))

    @property
    def data_consegna(self) -> str:
        giorni = {c["data"] for c in self.consegne if c.get("data") and c.get("pec") in self.destinatari_pec}
        return next(iter(giorni)) if self.perfezionata and len(giorni) == 1 else ""

    @property
    def stato_prova(self) -> str:
        if self.motivi_ambiguita or not self.message_id or not self.destinatari_pec:
            return "da_verificare"
        if self.perfezionata:
            return "consegna_completa"
        if self.consegne:
            return "consegna_parziale"
        return "esito_negativo" if self.esiti_negativi else "ricevute_mancanti"


def leggi_relata(testo: str) -> tuple[list[dict[str, str]], list[str]]:
    """Gli atti notificati e i destinatari elencati nella relata (art. 3-bis, comma 5, lett. b-d)."""
    testo = str(testo or "")
    atti: list[dict[str, str]] = []
    destinatari: list[str] = []
    inizio = _SEGUENTI_ATTI.search(testo)
    if inizio:
        fine = _FINE_ATTI.search(testo, inizio.end())
        blocco = testo[inizio.end():fine.start() if fine else inizio.end() + 4000]
        for voce in _VOCE_ATTO.finditer(blocco):
            titolo, nome = " ".join(voce.group("titolo").split()), voce.group("file").strip()
            if "relata" in titolo.casefold():
                continue
            if not any(a["file"] == nome for a in atti):
                atti.append({"titolo": titolo, "file": nome})
    notificato = _HO_NOTIFICATO.search(testo)
    if notificato:
        fine = inizio.start() if inizio and inizio.start() > notificato.end() else notificato.end() + 4000
        for voce in _VOCE_DESTINATARIO.finditer(testo[notificato.end():fine]):
            nome = " ".join(voce.group("nome").split()).strip(" ,;")
            if nome and nome not in destinatari:
                destinatari.append(nome)
    return atti, destinatari


def _intestazione(testo: str) -> str:
    return re.split(r"\r?\n[ \t]*\r?\n", testo.lstrip(), maxsplit=1)[0][:6000]


def _campi(testo: str, nome: str) -> list[str]:
    return re.findall(r"(?im)^[ \t]*" + re.escape(nome) + r":[ \t]*(.+)$", _intestazione(testo))


def _id_originale(testo: str, tipo: str) -> tuple[str, str]:
    # Il Message-ID esterno di una ricevuta identifica la ricevuta, non l'invio.
    campo = "Message-ID" if tipo == "messaggio" else "X-Riferimento-Message-ID"
    valori = {v.strip().removeprefix("<").removesuffix(">") for v in _campi(testo, campo)}
    if len(valori) == 1:
        valore = next(iter(valori))
        if re.fullmatch(r"[^\s<>@]+@[^\s<>@]+", valore):
            return valore, ""
    return "", "message_id_originale_ambiguo" if valori else "message_id_originale_assente"


def _pec(testo: str) -> set[str]:
    indirizzi = set()
    for valore in re.findall(
        r"[A-Za-z0-9.!#$%&'*+/=?^_{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}", testo,
    ):
        locale, dominio = valore.split("@")
        if (locale.startswith(".") or locale.endswith(".") or ".." in locale
                or any(not parte or parte.startswith("-") or parte.endswith("-") for parte in dominio.split("."))):
            continue
        indirizzi.add(valore.casefold())
    return indirizzi


def _pec_relata(testo: str) -> tuple[set[str], bool]:
    inizio = _HO_NOTIFICATO.search(testo)
    fine = _SEGUENTI_ATTI.search(testo, inizio.end()) if inizio else None
    if inizio is None or fine is None:
        return set(), False
    blocchi = re.split(r"(?m)^\s*\d+\)\s*-\s*", testo[inizio.end():fine.start()])[1:]
    indirizzi = [_pec(blocco) for blocco in blocchi]
    return set().union(*indirizzi), bool(indirizzi) and all(len(p) == 1 for p in indirizzi)


def _corpo_ricevuta(testo: str) -> str:
    prefisso = testo[:6000]
    allegato = re.search(r"(?im)^\s*(?:-{2,}\s*)?(?:Messaggio originale|RELATA DI NOTIFICA|HO NOTIFICATO A)\b", prefisso)
    return prefisso[:allegato.start()] if allegato else prefisso


def _pec_ricevuta(testo: str) -> str:
    # To/A della ricevuta è il mittente originale: non è il destinatario consegnato.
    corpo = _corpo_ricevuta(testo)
    righe = re.findall(r"(?im)^[ \t]*Destinatar(?:io|i)(?:[ \t]+PEC)?[ \t]*:[ \t]*(.+)$", corpo)
    righe += re.findall(r"(?i)\bindirizzat[oa]\s+a[ \t]+([^\r\n]{1,300})", corpo)
    indirizzi = _pec("\n".join(righe))
    return next(iter(indirizzi)) if len(indirizzi) == 1 else ""


def _motivo(voce: NotificaPec, codice: str, documento: str = "", pec: str = "") -> None:
    motivo = {"codice": codice, "documento": documento, "pec": pec}
    if motivo not in voce.motivi_ambiguita:
        voce.motivi_ambiguita.append(motivo)


def _tipo_messaggio(testo: str) -> str:
    oggetto = _OGGETTO.search(_intestazione(testo))
    riga = _piano(oggetto.group(1) if oggetto else testo[:300].splitlines()[0] if testo else "").upper()
    certificazione = " ".join(_campi(testo, "X-Ricevuta")).upper().replace("-", " ")
    negativo = r"(?:MANCATA|NON)\s+(?:CONSEGNA|ACCETTAZIONE)|ERRORE|ANOMALIA|VIRUS"
    if re.search(negativo, certificazione) or re.match(r"^(?:(?:AVVISO|RICEVUTA)\s+DI\s+)?(?:" + negativo + r")\b", riga):
        return "anomalia"
    if certificazione == "ACCETTAZIONE" or re.match(r"^(?:RICEVUTA\s+DI\s+)?ACCETTAZIONE\b", riga):
        return "accettazione"
    if certificazione == "AVVENUTA CONSEGNA" or re.match(r"^(?:RICEVUTA\s+DI\s+)?(?:AVVENUTA\s+)?CONSEGNA\b", riga):
        return "consegna"
    return "messaggio"


def notifiche_pec(testi: Mapping[str, str], nomi: Mapping[str, str] | None = None) -> list[NotificaPec]:
    """Correla testi per Message-ID originale e PEC; un Notifica_ID da solo resta indizio."""
    nomi = dict(nomi or {})
    spedizioni: dict[str, NotificaPec] = {}
    identificativi: dict[str, set[str]] = {}
    invii: dict[str, tuple[Any, ...]] = {}
    ricevute: set[tuple[str, ...]] = set()
    ricevute_per_id: dict[str, tuple[str, tuple[str, ...], str]] = {}
    for documento, raw in sorted(testi.items(), key=lambda item: (
            _tipo_messaggio(str(item[1] or "")) != "messaggio", item[0])):
        testo = str(raw or "")
        testata = _intestazione(testo)
        oggetto = _OGGETTO.search(testata)
        titolo = oggetto.group(1) if oggetto else nomi.get(documento, "") + "\n" + testata
        if not e_notificazione_l53(titolo):
            continue
        trovato = _ID_SPEDIZIONE.search(titolo)
        notifica_id = trovato.group(1) if trovato else ""
        tipo = _tipo_messaggio(testo)
        message_id, dubbio = _id_originale(testo, tipo)
        chiave = "message:" + message_id if message_id else "legacy:" + (notifica_id or documento)
        voce = spedizioni.setdefault(chiave, NotificaPec(
            spedizione=notifica_id or f"documento:{documento}", message_id=message_id, tentativo_id=chiave))
        voce.documenti.append(documento)
        if notifica_id:
            identificativi.setdefault(chiave, set()).add(notifica_id)
        if dubbio:
            _motivo(voce, dubbio, documento)
        atti, destinatari = leggi_relata(testo)
        if atti:
            pec_relata, completa = _pec_relata(testo)
            if pec_relata and not completa:
                _motivo(voce, "destinatari_relata_non_univoci", documento)
            if voce.atti and (voce.atti != atti or (
                    pec_relata and voce.destinatari_pec and set(voce.destinatari_pec) != pec_relata)):
                _motivo(voce, "relate_discordanti", documento)
            if not voce.atti or tipo == "messaggio":
                voce.atti, voce.destinatari, voce.messaggio = atti, destinatari, documento
            if completa:
                voce.destinatari_pec = sorted(pec_relata)
        if tipo == "messaggio":
            data = _DATA_INTESTAZIONE.search(testata)
            giorno = _data_iso(data.group(1)) if data else ""
            indirizzi = _pec("\n".join(_campi(testo, "To") + _campi(testo, "A") + _campi(testo, "Cc")))
            firma = (tuple((a["titolo"], a["file"]) for a in atti), tuple(sorted(indirizzi)), data.group(1) if data else "")
            if chiave in invii and invii[chiave] != firma:
                _motivo(voce, "invii_discordanti", documento)
            invii[chiave] = firma
            if giorno:
                voce.data = giorno
            continue
        if tipo == "accettazione":
            voce.accettazioni.append(documento)
            continue
        pec = _pec_ricevuta(testo)
        giorno = _GIORNO_CONSEGNA.search(_corpo_ricevuta(testo))
        data = _DATA_INTESTAZIONE.search(testata)
        giorno_iso = _data_iso(giorno.group(1) if giorno else data.group(1) if data else "")
        ricevuta_id, _ = _id_originale(testo, "messaggio")
        firma_ricevuta = (chiave, tipo, pec, giorno_iso, ricevuta_id)
        if ricevuta_id and ricevuta_id in ricevute_per_id:
            precedente, firma, fonte = ricevute_per_id[ricevuta_id]
            if firma != firma_ricevuta:
                _motivo(voce, "ricevuta_id_discordante", documento)
                _motivo(spedizioni[precedente], "ricevuta_id_discordante", fonte)
        elif ricevuta_id:
            ricevute_per_id[ricevuta_id] = (chiave, firma_ricevuta, documento)
        if firma_ricevuta not in ricevute:
            ricevute.add(firma_ricevuta)
            riga = {"documento": documento, "data": giorno_iso, "pec": pec,
                    "message_id": message_id, "ricevuta_id": ricevuta_id, "tipo": tipo}
            (voce.consegne if tipo == "consegna" else voce.esiti_negativi).append(riga)
        if not pec:
            _motivo(voce, "destinatario_ricevuta_non_univoco", documento)
        if tipo == "consegna" and not giorno_iso:
            _motivo(voce, "data_consegna_assente", documento)
    negative_non_correlate: dict[str, list[dict[str, str]]] = {}
    for voce in spedizioni.values():
        if not voce.message_id:
            negative_non_correlate.setdefault(voce.spedizione, []).extend(voce.esiti_negativi)
    for chiave, voce in spedizioni.items():
        ids = identificativi.get(chiave, set())
        if ids:
            voce.spedizione = sorted(ids)[0]
        if len(ids) > 1:
            _motivo(voce, "notifica_id_discordanti")
        if not voce.atti:
            _motivo(voce, "relata_assente")
        if not voce.destinatari_pec:
            _motivo(voce, "destinatari_relata_non_univoci", voce.messaggio)
        indirizzi = set(invii.get(chiave, ((), (), ""))[1])
        if indirizzi and indirizzi != set(voce.destinatari_pec):
            _motivo(voce, "destinatari_invio_discordanti", voce.messaggio)
        for riga in voce.consegne + voce.esiti_negativi:
            if riga["pec"] and riga["pec"] not in voce.destinatari_pec:
                _motivo(voce, "destinatario_non_previsto", riga["documento"], riga["pec"])
            if voce.data and riga["data"] and riga["data"] < voce.data:
                _motivo(voce, "ricevuta_anteriore_all_invio", riga["documento"], riga["pec"])
        for esito in voce.esiti_destinatari:
            if esito["stato"] == "discordante":
                _motivo(voce, "esiti_discordanti", pec=esito["pec"])
        for negativa in negative_non_correlate.get(voce.spedizione, ()):
            if voce.data and negativa["data"] and negativa["data"] < voce.data:
                continue  # una ricevuta precedente non riguarda il nuovo invio documentato
            if not negativa["pec"] or negativa["pec"] in voce.destinatari_pec:
                _motivo(voce, "negativa_senza_tentativo", negativa["documento"], negativa["pec"])
    return sorted(spedizioni.values(), key=lambda v: (v.data, v.spedizione, v.tentativo_id))


def documenti_dell_atto(nome_file: str, documenti: Mapping[str, str]) -> list[str]:
    """I documenti del fascicolo che sono il file elencato nella relata (stesso nome o sua copia notificata)."""
    chiave = chiave_nome(nome_file)
    if not chiave:
        return []
    return [documento for documento, nome in documenti.items() if chiave_nome(nome) == chiave]


def prove_per_atto(notifiche: Iterable[NotificaPec], documenti: Mapping[str, str],
                   date_atti: Mapping[str, str] | None = None) -> list[dict[str, object]]:
    """Una prova per ogni documento-atto elencato nella relata di una spedizione.

    ``documenti``: documento → nome dei documenti del fascicolo; ``date_atti``: documento → data dell'atto, se letta.
    «verificata» conserva il contratto storico della correlazione testuale completa per tutti i
    destinatari. Firme, hash degli EML e deposito della prova appartengono ai validatori proprietari.
    """
    date_atti = dict(date_atti or {})
    prove: list[dict[str, object]] = []
    for notifica in notifiche:
        for atto in notifica.atti:
            for documento in documenti_dell_atto(atto["file"], documenti):
                data_atto = str(date_atti.get(documento) or "")[:10]
                if data_atto and notifica.data and notifica.data < data_atto:
                    continue  # la notifica non può precedere l'atto (regola 4)
                prove.append({
                    "documento_id": notifica.messaggio or (notifica.documenti[0] if notifica.documenti else ""),
                    "atto_documento_id": documento,
                    "spedizione": notifica.spedizione,
                    "data": notifica.data,
                    "data_consegna": notifica.data_consegna,
                    "atto": f"{atto['titolo']} (File: {atto['file']})",
                    "relata": True,
                    "consegna": bool(notifica.consegne),
                    "verificata": notifica.perfezionata,
                    "destinatari": list(notifica.destinatari),
                    "ricevute": [c["documento"] for c in notifica.consegne] + list(notifica.accettazioni),
                    "fonte": NORMA,
                    "tipo_verifica": "correlazione_testuale",
                    "verifica_crittografica": False,
                    "message_id": notifica.message_id,
                    "tentativo_id": notifica.tentativo_id,
                    "destinatari_pec": list(notifica.destinatari_pec),
                    "esiti_destinatari": notifica.esiti_destinatari,
                    "data_consegna_univoca": bool(notifica.data_consegna),
                    "esiti_negativi": list(notifica.esiti_negativi),
                    "motivi_ambiguita": list(notifica.motivi_ambiguita),
                    "stato_prova": notifica.stato_prova,
                })
    return prove


__all__ = ["NORMA", "NOTIFICAZIONE_L53", "NotificaPec", "chiave_nome", "documenti_dell_atto", "e_notificazione_l53",
           "leggi_relata", "notifiche_pec", "prove_per_atto"]
