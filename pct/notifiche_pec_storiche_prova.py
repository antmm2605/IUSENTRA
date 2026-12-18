"""La prova di una notificazione PEC eseguita fuori dal registro, dalle ricevute verificate del gestore.

Una notificazione in proprio a mezzo PEC (art. 3-bis L. 53/1994) si perfeziona per il destinatario con la
ricevuta di avvenuta consegna (comma 3); le ricevute sono prova solo se firmate dal gestore e con i dati di
certificazione corrispondenti al messaggio spedito (D.P.R. 68/2005, artt. 6 e 9). Qui si decide, per ogni
spedizione, se le ricevute già verificate una per una (``pct/ricevute_pec_gestore.py``) provano la notifica
dell'atto elencato nella relata, oppure perché non la provano.

Regole, tutte obbligatorie (fail-closed):

1. **messaggio inviato**: il messaggio spedito dallo studio (cartella Inviati della casella o sua copia tra i
   documenti) con Message-ID uguale al ``msgid`` certificato, mittente la casella dello studio, oggetto di
   notificazione ex L. 53/1994 (comma 4), senza copie nascoste;
2. **accettazione**: una sola ricevuta di accettazione verificata per quel ``msgid``, con gli stessi
   destinatari del messaggio;
3. **consegna**: per **ogni** destinatario una ricevuta di avvenuta consegna completa verificata, della stessa
   spedizione (identificativo del gestore), non anteriore all'accettazione e con gli stessi allegati inviati;
4. **relata**: il file della relata è tra gli allegati consegnati, è firmato digitalmente (firma integra) dallo
   stesso avvocato indicato nella relata, e gli indirizzi dei destinatari della relata sono quelli consegnati;
5. **atto**: l'atto notificato è quello elencato nella relata («File: ...»), allegato al messaggio, ed è nel
   fascicolo con la **stessa impronta** SHA-256 del file consegnato.

Modulo puro: riceve contenuti già letti e restituisce la prova o il dubbio con il motivo. Non scrive nulla.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses
from typing import Callable, Iterable, Mapping
from zoneinfo import ZoneInfo

from pct.notifica_atto_l53 import NORMA as NORMA_L53
from pct.notifica_atto_l53 import chiave_nome, e_notificazione_l53, leggi_relata
from pct.destinatari_notifica_pa import ruolo_destinatario, voci_relata
from pct.ricevute_pec_gestore import EsitoRicevuta

_PARSER = BytesParser(policy=policy.default)
_ROMA = ZoneInfo("Europe/Rome")
_INDIRIZZO_RELATA = re.compile(r"indirizzo\s+(?:pec|di\s+posta\s+elettronica\s+certificata)\s*:?\s*([^\s;,<>()]+@[^\s;,<>()]+)", re.IGNORECASE)
_SOTTOSCRITTO = re.compile(r"\bsottoscritt[oa]\b.{0,160}?\bC\.?\s*F\.?\s*[:.]?\s*([A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z])", re.IGNORECASE | re.DOTALL)
_ATTESTAZIONE_COPIA = re.compile(r"\bconforme\s+(?:all[ao']\s*)?(?:copia|originale|atto)\b", re.IGNORECASE)


@dataclass(frozen=True)
class LetturaRelata:
    """Il file della relata letto: testo e firma (``pct/firma.analizza_firma_documento``)."""

    testo: str
    firma_integra: bool
    codice_fiscale_firmatario: str = ""


LettoreRelata = Callable[[bytes, str], LetturaRelata]


@dataclass(frozen=True)
class Invio:
    """Un messaggio inviato dallo studio: dalla cartella Inviati o copia tra i documenti del fascicolo."""

    riferimento: str
    raw: bytes
    fonte: str = "documento"  # «documento» o «casella»


@dataclass
class EsitoSpedizione:
    msgid: str
    provata: bool = False
    motivo: str = ""
    identificativo: str = ""
    invio: dict = field(default_factory=dict)
    accettazione: dict = field(default_factory=dict)
    consegne: list[dict] = field(default_factory=list)
    relata: dict = field(default_factory=dict)
    atti: list[dict] = field(default_factory=list)  # {"documento_id", "file", "titolo", "sha256", "copia_attestata"}
    destinatari: list[str] = field(default_factory=list)
    data_consegna: str = ""  # giorno (Europe/Rome) comune a tutte le consegne
    esiti_destinatari: list[dict] = field(default_factory=list)
    esiti_negativi: list[dict] = field(default_factory=list)

    def come_dizionario(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def _id(valore: object) -> str:
    return str(valore or "").strip().strip("<>")


def _indirizzi(valori: Iterable[str]) -> frozenset[str]:
    return frozenset(indirizzo.strip().casefold() for _, indirizzo in getaddresses(list(valori))
                     if re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", indirizzo.strip()))


def _allegati(messaggio: EmailMessage) -> list[tuple[str, bytes]]:
    out = []
    for parte in messaggio.iter_attachments():
        if parte.is_multipart():
            continue
        data = parte.get_payload(decode=True)
        if data:
            out.append((str(parte.get_filename() or ""), data))
    return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _giorno_roma(istante) -> str:
    """Giorno in cui la consegna perfeziona la notifica per il destinatario: dopo le 21 vale alle 7 del giorno
    successivo (art. 147, terzo comma, c.p.c., richiamato dall'art. 3-bis, comma 3, L. 53/1994)."""
    locale = istante.astimezone(_ROMA)
    giorno = locale.date() + timedelta(days=1) if locale.hour >= 21 else locale.date()
    return giorno.isoformat()


def _blocco_destinatari(testo: str) -> str:
    """Il passo «HO NOTIFICATO A ... I seguenti atti» della relata (art. 3-bis, comma 5, lett. c-d): non la
    dichiarazione finale sull'indirizzo del notificante."""
    inizio = re.search(r"\bHO\s+NOTIFICATO\s+A\b", testo, re.IGNORECASE)
    if not inizio:
        return ""
    fine = re.search(r"\bI\s+seguenti\s+atti\s*:|\bDICHIARO\b", testo[inizio.end():], re.IGNORECASE)
    return testo[inizio.end():inizio.end() + fine.start()] if fine else ""


def _blocco_atto(testo: str, nome_file: str) -> str:
    """Il passo della relata che descrive l'atto («A) - ... (File: x) Natura ... Attesto ...»)."""
    inizio = testo.find(nome_file)
    if inizio < 0:
        return ""
    seguito = testo[inizio:inizio + 1200]
    fine = re.search(r"(?m)^\s*[A-Z]\)\s*-|\bDICHIARO\b", seguito[len(nome_file):])
    return seguito[:len(nome_file) + fine.start()] if fine else seguito


def esamina_invio(invio: Invio, leggi_relata_file: LettoreRelata) -> dict:
    """Estrae una volta metadati, impronte e lettura firmata della relata dai byte inviati.

    Il risultato deriva soltanto da questi byte e dal verificatore della firma. Il
    runtime lo conserva nello studio e lo riusa solo con la stessa impronta fonte.
    Non contiene gli allegati né costituisce, da solo, prova di consegna.
    """
    messaggio = _PARSER.parsebytes(invio.raw)
    allegati = _allegati(messaggio)
    relate = []
    for nome, data in allegati:
        if "relata" not in nome.casefold():
            continue
        try:
            lettura = leggi_relata_file(data, nome)
            dati = {"testo": lettura.testo, "firma_integra": lettura.firma_integra,
                    "codice_fiscale_firmatario": lettura.codice_fiscale_firmatario}
            errore = False
        except Exception:
            dati, errore = {}, True
        relate.append({"file": nome, "sha256": _sha(data), "lettura": dati, "errore": errore})
    return {
        "riferimento": invio.riferimento, "fonte": invio.fonte, "sha256": _sha(invio.raw),
        "message_id": str(messaggio["Message-ID"] or "").strip(),
        "mittenti": sorted(_indirizzi(messaggio.get_all("From", []))),
        "destinatari": sorted(_indirizzi(messaggio.get_all("To", []) + messaggio.get_all("Cc", []))),
        "oggetto": " ".join(str(messaggio["Subject"] or "").split()),
        "bcc": bool(messaggio.get_all("Bcc")),
        "allegati": [{"file": nome, "sha256": _sha(data)} for nome, data in allegati],
        "impronta_allegati": _sha(b"".join(data for _, data in allegati)), "relate": relate,
    }


def prova_spedizioni(
    ricevute: Iterable[EsitoRicevuta],
    invii: Iterable[Invio],
    *,
    casella_studio: str,
    documenti: Mapping[str, str],
    leggi_relata_file: LettoreRelata,
    originali: Mapping[str, Invio] | None = None,
    invii_esaminati: Iterable[dict] = (),
) -> list[EsitoSpedizione]:
    """Una prova (o un dubbio motivato) per ogni spedizione L. 53/1994 di cui ci sono ricevute verificate.

    ``documenti``: documento del fascicolo → impronta SHA-256 del contenuto (dal registro delle letture).
    ``originali``: identificativo del messaggio → messaggio originale contenuto (``postacert.eml``) in una ricevuta
    di avvenuta consegna completa verificata. Vale come prova del contenuto spedito quando manca la copia in
    Inviati: la ricevuta completa è firmata dal gestore e lo contiene (D.P.R. 68/2005, art. 6, comma 3).
    """
    casella = casella_studio.strip().casefold()
    verificate = [r for r in ricevute if r.verificata and r.ricevuta is not None]
    per_msgid: dict[str, list[EsitoRicevuta]] = {}
    for esito in verificate:
        per_msgid.setdefault(_id(esito.ricevuta.message_id), []).append(esito)
    invii_per_msgid: dict[str, list[dict]] = {}
    preparati = list(invii_esaminati)
    for invio in [*invii, *(originali or {}).values()]:
        try:
            preparati.append(esamina_invio(invio, leggi_relata_file))
        except Exception:
            continue
    for invio in preparati:
        invii_per_msgid.setdefault(_id(invio.get("message_id")), []).append(invio)
    per_impronta: dict[str, list[str]] = {}
    for documento, impronta in documenti.items():
        if impronta:
            per_impronta.setdefault(str(impronta).lower(), []).append(documento)
    esiti = []
    for msgid, gruppo in sorted(per_msgid.items()):
        if not msgid or not any(r.ricevuta.notifica_l53 for r in gruppo):
            continue  # una ricevuta senza oggetto di notificazione non è una notifica (art. 3-bis, c. 4)
        esiti.append(_prova(msgid, gruppo, invii_per_msgid.get(msgid, []), casella, per_impronta))
    return esiti


def _riscontro_ricevuta(esito: EsitoRicevuta) -> dict:
    r = esito.ricevuta
    return {"riferimento": esito.riferimento, "sha256": esito.impronta, "data": r.data.isoformat(),
            "tipo": r.tipo, "message_id": r.message_id, "identificativo": r.identificativo,
            "ricevuta_message_id": esito.message_id_ricevuta,
            "destinatario": r.consegna, "destinatari": sorted(r.destinatari),
            "errore": r.errore, "descrizione_errore": r.descrizione_errore,
            "verifica_crittografica": True, "gestore": esito.firmatario.get("soggetto", "")}


def _consegna_destinatario(destinatario, gruppo, rac, impronte):
    """Esiti riferiti allo stesso destinatario: un negativo non si estende agli altri."""
    proprie = [r for r in gruppo if r.ricevuta.consegna == destinatario
               and r.ricevuta.tipo in {"avvenuta-consegna", "errore-consegna", "preavviso-errore-consegna"}]
    proprie = sorted(proprie, key=lambda r: r.riferimento)
    # Copie della stessa certificazione non sono nuove consegne.
    distinte = {}
    for r in proprie:
        chiave = (r.ricevuta.tipo, r.ricevuta.identificativo, r.ricevuta.data,
                  r.ricevuta.destinatari, r.ricevuta.impronte, r.ricevuta.errore)
        distinte.setdefault(chiave, r)
    proprie = list(distinte.values())
    esito = {"pec": destinatario, "stato": "mancante", "prova_completa": False,
             "ancore_verificate": False, "ricevute": [_riscontro_ricevuta(r) for r in proprie],
             "motivo": f"Manca la ricevuta di avvenuta consegna verificata per {destinatario}."}
    coerenti = all(r.ricevuta.identificativo == rac.ricevuta.identificativo
                   and r.ricevuta.data >= rac.ricevuta.data and r.ricevuta.destinatari == rac.ricevuta.destinatari
                   for r in proprie)
    positive = [r for r in proprie if r.ricevuta.tipo == "avvenuta-consegna"]
    negative = [r for r in proprie if r.ricevuta.tipo == "errore-consegna"]
    preavvisi = [r for r in proprie if r.ricevuta.tipo == "preavviso-errore-consegna"]
    discordi = not coerenti or len(positive) > 1 or bool(positive and negative)
    if positive and positive[0].ricevuta.impronte != impronte:
        discordi = True
    if discordi:
        esito.update(stato="discordante", motivo=f"Ricevute discordanti per {destinatario}.")
    elif negative:
        esito.update(stato="negativo", motivo=f"Mancata consegna verificata per {destinatario}.")
    elif positive:
        esito.update(stato="da_verificare", motivo="")
        rdac = positive[0]
        consegna = {**_riscontro_ricevuta(rdac), "destinatario": destinatario,
                    "data_perfezionamento": _giorno_roma(rdac.ricevuta.data), "prova_completa": False}
        return esito, consegna
    elif preavvisi:
        esito.update(stato="preavviso", motivo=f"Preavviso di ritardo, senza consegna verificata per {destinatario}.")
    return esito, None


def _prova(msgid, gruppo, candidati, casella, per_impronta) -> EsitoSpedizione:
    esito = EsitoSpedizione(msgid=msgid)
    esito.esiti_negativi = [_riscontro_ricevuta(r) for r in gruppo
                            if r.ricevuta.tipo in {"non-accettazione", "errore-consegna"}]

    def dubbio(motivo: str) -> EsitoSpedizione:
        esito.motivo = motivo
        return esito

    # 1. Il messaggio inviato dallo studio.
    propri = [i for i in candidati if set(i.get("mittenti") or ()) == {casella}]
    # Prima la copia di Inviati o dei documenti; senza, l'originale certificato.
    ordinati = sorted(propri, key=lambda i: (i["fonte"] != "casella", i["riferimento"]), reverse=True)
    distinti = {i["sha256"]: i for i in ordinati if i["fonte"] != "ricevuta_completa"} or \
        {i["sha256"]: i for i in ordinati if i["fonte"] == "ricevuta_completa"}
    if not distinti:
        return dubbio("Manca il messaggio inviato dallo studio (cartella Inviati, copia tra i documenti o originale "
                      "nella ricevuta completa del gestore) con lo stesso identificativo delle ricevute.")
    if len({(i["impronta_allegati"], tuple(i["destinatari"]), i["oggetto"], i["bcc"])
            for i in distinti.values()}) != 1:
        return dubbio("Il messaggio inviato con questo identificativo non è univoco: allegati diversi.")
    invio = sorted(distinti.values(), key=lambda i: (i["fonte"] != "casella", i["riferimento"]))[0]
    if not e_notificazione_l53(invio["oggetto"]):
        return dubbio("Il messaggio inviato non ha l'oggetto della notificazione ai sensi della L. 53/1994 (art. 3-bis, comma 4).")
    if invio["bcc"]:
        return dubbio("Il messaggio inviato ha destinatari in copia nascosta: la notifica non è ricostruibile.")
    indirizzati = frozenset(invio["destinatari"])
    allegati = invio["allegati"]
    impronte = frozenset(a["sha256"] for a in allegati)
    esito.invio = {k: invio[k] for k in ("riferimento", "fonte", "sha256", "message_id", "oggetto", "destinatari")}
    # 2. L'accettazione.
    if any(r.ricevuta.tipo == "non-accettazione" for r in gruppo):
        return dubbio("La spedizione contiene un avviso verificato di non accettazione; le ancore comuni non sono complete.")
    accettazioni = {}
    for r in sorted(gruppo, key=lambda r: r.riferimento):
        if r.ricevuta.tipo == "accettazione":
            accettazioni.setdefault((r.ricevuta.identificativo, r.ricevuta.data, r.ricevuta.destinatari), r)
    if not accettazioni:
        return dubbio("Manca la ricevuta di accettazione verificata del gestore per questa spedizione.")
    if len(accettazioni) != 1:
        return dubbio("Più ricevute di accettazione con identificativi diversi per lo stesso messaggio.")
    rac = next(iter(accettazioni.values()))
    # I destinatari della notifica sono le caselle certificate attestate dal gestore; un indirizzo ordinario in più nel
    # messaggio non riceve ricevuta di consegna e non è notificato: si dichiara, e la relata deve escluderlo.
    destinatari = rac.ricevuta.destinatari
    if not destinatari or not destinatari <= indirizzati:
        return dubbio("I destinatari certificati nell'accettazione non coincidono con quelli del messaggio inviato.")
    esito.invio["destinatari_non_certificati"] = sorted(indirizzati - destinatari)
    esito.identificativo = rac.ricevuta.identificativo
    esito.accettazione = _riscontro_ricevuta(rac)
    # 3. Ogni destinatario conserva il proprio esito; prima delle ancore comuni non è ancora prova completa.
    consegne = []
    for destinatario in sorted(destinatari):
        stato, consegna = _consegna_destinatario(destinatario, gruppo, rac, impronte)
        esito.esiti_destinatari.append(stato)
        if consegna:
            consegne.append(consegna)
    giorni = {c["data_perfezionamento"] for c in consegne}
    # 4. La relata, firmata e con gli stessi destinatari.
    relate = invio["relate"]
    if len(relate) != 1:
        return dubbio("Il messaggio inviato non contiene uno e un solo file di relata di notifica.")
    relata = relate[0]
    nome_relata, sha_relata = relata["file"], relata["sha256"]
    if relata["errore"]:
        return dubbio("La relata non è leggibile.")
    lettura = LetturaRelata(**relata["lettura"])
    sottoscritto = _SOTTOSCRITTO.search(lettura.testo or "")
    if not lettura.firma_integra:
        return dubbio("La relata non è firmata digitalmente o la firma non è integra.")
    if not sottoscritto or sottoscritto.group(1).upper() != str(lettura.codice_fiscale_firmatario or "").upper():
        return dubbio("La relata non è firmata dall'avvocato che la sottoscrive (codice fiscale diverso o assente).")
    indirizzi_relata = frozenset(a.strip(".;,").casefold() for a in _INDIRIZZO_RELATA.findall(_blocco_destinatari(lettura.testo or "")))
    # Ogni casella consegnata deve essere un destinatario della relata. Un destinatario della relata senza casella
    # certificata (indirizzo errato o non PEC: il gestore non lo certifica) non è notificato: la notifica agli altri si
    # perfeziona comunque destinatario per destinatario (art. 3-bis, comma 3), e il mancato recapito si dichiara.
    if not destinatari <= indirizzi_relata or not indirizzi_relata <= indirizzati:
        return dubbio("Gli indirizzi dei destinatari nella relata non coincidono con quelli della consegna.")
    # Il ruolo di ciascun destinatario (Avvocatura, difensore, amministrazione) decide gli effetti verso la P.A.
    blocco = _blocco_destinatari(lettura.testo or "")
    voci = voci_relata(blocco)
    per_indirizzo = {}
    for parte in re.split(r"(?m)^\s*\d+\)\s*-\s*", blocco)[1:]:
        for indirizzo in {a.strip(".;,").casefold() for a in _INDIRIZZO_RELATA.findall(parte)}:
            per_indirizzo.setdefault(indirizzo, []).append(" ".join(parte.split()))
    occorrenze = [a.strip(".;,").casefold() for a in _INDIRIZZO_RELATA.findall(blocco)]
    identita = {}
    for indirizzo in sorted(indirizzi_relata):
        parti = per_indirizzo.get(indirizzo) or [voci.get(indirizzo, "")]
        codici_voci = [{v.upper() for v in re.findall(
            r"\b(?:C\.?\s*F\.?|codice\s+fiscale)\s*[:.]?\s*([A-Z0-9]{16}|\d{11})\b", parte, re.I)} for parte in parti]
        codici = set().union(*codici_voci)
        univoca = occorrenze.count(indirizzo) == 1 or (len(codici) == 1 and all(len(c) == 1 for c in codici_voci))
        voce = " ".join(parti)
        ruoli = {ruolo_destinatario(indirizzo, p) for p in parti}
        identita[indirizzo] = {"ruolo": next(iter(ruoli)) if len(ruoli) == 1 else "altro",
                               "voce_relata": voce[:300], "identita_univoca": univoca,
                               "codice_fiscale": next(iter(codici)) if univoca and len(codici) == 1 else ""}
    for consegna in consegne:
        consegna.update(identita[consegna["destinatario"]])
    atti_relata, nomi_destinatari = leggi_relata(lettura.testo or "")
    esito.relata = {"file": nome_relata, "sha256": sha_relata, "codice_fiscale": sottoscritto.group(1).upper(),
                    "documento_id": next(iter(per_impronta.get(sha_relata, [])), ""), "destinatari": nomi_destinatari,
                    "destinatari_non_consegnati": sorted(indirizzi_relata - destinatari)}
    # 5. Gli atti della relata, nel fascicolo con la stessa impronta del file consegnato.
    per_nome = {}
    for allegato in allegati:
        per_nome.setdefault(chiave_nome(allegato["file"]), set()).add(allegato["sha256"])
    atti = []
    for voce in atti_relata:
        file_consegnati = per_nome.get(chiave_nome(voce["file"]), set())
        if len(file_consegnati) != 1:
            continue
        impronta = next(iter(file_consegnati))
        blocco = _blocco_atto(lettura.testo or "", voce["file"])
        for documento in per_impronta.get(impronta, []):
            atti.append({"documento_id": documento, "file": voce["file"], "titolo": voce["titolo"], "sha256": impronta,
                         "copia_attestata": bool(re.search(r"\bcopia\b", blocco, re.IGNORECASE) and _ATTESTAZIONE_COPIA.search(blocco))})
    if not atti:
        return dubbio("Nessun atto elencato nella relata è nel fascicolo con la stessa impronta del file consegnato.")
    esito.atti, esito.consegne, esito.destinatari = atti, consegne, sorted(indirizzi_relata)
    for consegna in consegne:
        consegna["prova_completa"] = bool(consegna["identita_univoca"])
    consegnati = {c["destinatario"] for c in consegne if c["prova_completa"]}
    for voce in esito.esiti_destinatari:
        voce.update(identita.get(voce["pec"], {}), ancore_verificate=True)
        if not voce.get("identita_univoca"):
            voce.update(stato="discordante", motivo="Identità del destinatario non univoca nella relata.")
        elif voce["pec"] in consegnati:
            voce.update(stato="consegnato", prova_completa=True)
    for indirizzo in sorted(indirizzi_relata - destinatari):
        esito.esiti_destinatari.append({"pec": indirizzo, "stato": "non_certificato", "prova_completa": False,
            "ancore_verificate": True, "ricevute": [], "motivo": "Destinatario della relata non certificato nell'accettazione.",
            **identita[indirizzo]})
    esito.provata = all(v["prova_completa"] for v in esito.esiti_destinatari)
    esito.data_consegna = next(iter(giorni)) if esito.provata and len(giorni) == 1 else ""
    esito.motivo = " ".join(v["motivo"] for v in esito.esiti_destinatari if not v["prova_completa"])
    return esito


NORMA = f"{NORMA_L53}, commi 3-5; D.P.R. 68/2005, artt. 6 e 9"

__all__ = ["EsitoSpedizione", "Invio", "LetturaRelata", "NORMA", "esamina_invio", "prova_spedizioni"]
