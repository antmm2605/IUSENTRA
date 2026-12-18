"""Il presidio notifiche che legge i documenti: che cosa va notificato, a chi, entro quando.

Il presidio PEC riconosce le notifiche ricevute e inviate. Qui si fa il passo
che mancava: dal **documento** presente nel fascicolo (voce del catalogo),
dalle **parti** lette negli atti e dalle **date** dell'archivio delle letture
nasce l'obbligo di notificare, con i destinatari e il termine. Nessuna lettura
nuova: tutto viene da catalogo e archivio.

Ogni regola dichiara la norma. Una regola si applica solo se l'atto è dello
studio (la parte assistita agisce nell'epigrafe) — un decreto ingiuntivo
ottenuto dalla controparte non si notifica: si valuta l'opposizione. Quando i
dati non bastano (lato non letto, data mancante) l'obbligo resta «da
verificare» con il motivo, mai un termine inventato.

Destinatari:

- controparte privata: all'indirizzo PEC dei pubblici elenchi (art. 3-bis L.
  53/1994; art. 16-ter D.L. 179/2012) o nelle forme degli artt. 137 ss. c.p.c.;
  dopo la costituzione, presso il difensore (artt. 170, 285, 330 c.p.c.);
- amministrazione dello Stato: presso l'Avvocatura dello Stato del distretto
  dell'ufficio giudiziario (art. 11 R.D. 1611/1933; art. 144 c.p.c.);
  nel pubblico impiego contrattualizzato, art. 415, settimo comma, c.p.c.;
- altre amministrazioni: presso la sede, in persona del legale rappresentante
  (art. 144, secondo comma, c.p.c.; art. 145 c.p.c.).

I termini «liberi» (art. 163-bis, 660 c.p.c.) escludono il giorno iniziale e
quello finale: l'ultima data utile è l'udienza meno i giorni meno uno.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Iterable

from pct.ora_italiana import oggi_roma

STATO_DA_NOTIFICARE = "da_notificare"
STATO_NOTIFICATO = "notificato"
STATO_DA_VERIFICARE = "da_verificare"
STATO_FACOLTATIVO = "facoltativo"

# Amministrazioni dello Stato (difese dall'Avvocatura dello Stato, R.D. 1611/1933).
_STATALE = re.compile(r"\b(?:ministero|ministro|presidenza\s+del\s+consiglio|prefettura|questura|ufficio\s+scolastico|agenzia\s+del\s+demanio|avvocatura)\b", re.IGNORECASE)
# Istituzioni scolastiche statali: amministrazioni dello Stato (art. 1, comma 2, D.Lgs. 165/2001,
# «ivi compresi gli istituti e scuole di ogni ordine e grado»), quindi notifica presso l'Avvocatura
# dello Stato del distretto (art. 11 R.D. 1611/1933; art. 415 c.p.c.). Testi in
# docs/specs/ministero/fonti_ufficiali/2026-11-03/notifiche_amministrazioni_statali/.
_SCOLASTICO = re.compile(r"\b(?:istitut[oi]\s+(?:scolastic[oi]|comprensiv[oi]|d['’]\s*istruzione|di\s+istruzione|tecnic[oi]|professional[ei]|magistrale)|istituzion[ei]\s+scolastic[ah]e?|scuol[ae]|lice[oi]|circolo\s+didattico|convitto\s+nazionale|educandat[oi]|ministero\s+dell['’]\s*istruzione|ufficio\s+scolastico)", re.IGNORECASE)
_PA = re.compile(r"\b(?:comune|regione|provincia|citt[aà]\s+metropolitana|inps|inail|azienda\s+sanitaria|asl|asp|universit[aà]|agenzia|istituto|autorit[aà])\b", re.IGNORECASE)


@dataclass(frozen=True)
class Termine:
    """Come si calcola il termine: da quale data, quanti giorni, in che verso."""

    base: str  # pronuncia | udienza | provvedimento_impugnato | pubblicazione
    giorni: int = 0
    mesi: int = 0
    prima: bool = False  # True: il termine scade «giorni prima» della base (udienza)
    liberi: bool = False
    natura: str = "perentorio"  # perentorio | a_difesa | ordinatorio
    formula: str = ""
    giorni_estero: int = 0
    sospensione_feriale: bool | None = None


@dataclass(frozen=True)
class RegolaNotifica:
    id: str
    etichette: tuple[str, ...]
    atti: str
    destinatari: str  # controparti | amministrazione_e_controinteressati | amministrazione_e_parti | controparti_presso_difensore
    fonti: tuple[str, ...]
    termini: tuple[Termine, ...] = ()
    solo_se_nostro: bool = True
    facoltativa: bool = False
    dopo: str = ""
    avvertenze: str = ""


REGOLE: tuple[RegolaNotifica, ...] = (
    RegolaNotifica(
        # Il decreto di fissazione riconosciuto dal contenuto (pct.decreto_fissazione_lavoro) porta lo stesso obbligo:
        # «il ricorso, unitamente al decreto di fissazione dell'udienza, deve essere notificato» (art. 415, c. 4).
        "lavoro_415", ("Ricorso in materia di lavoro (art. 414 c.p.c.)", "Decreto di fissazione udienza (art. 415 c.p.c.)"),
        "ricorso e decreto di fissazione dell'udienza", "controparti",
        ("art. 415, commi 4, 5 e 7, c.p.c.", "art. 417-bis c.p.c."),
        termini=(
            Termine("udienza", giorni=30, giorni_estero=40, prima=True, natura="a_difesa", sospensione_feriale=False,
                    formula="almeno 30 giorni prima dell'udienza di discussione; 40 se la notifica è all'estero (art. 415, commi 5 e 6, c.p.c.)"),
            Termine("pronuncia_decreto", giorni=10, natura="ordinatorio", sospensione_feriale=False,
                    formula="entro 10 giorni dalla pronuncia del decreto di fissazione dell'udienza (art. 415, quarto comma, c.p.c.)"),
        ),
        avvertenze="Entro 10 giorni dalla pronuncia del decreto (art. 415, quarto comma: termine ordinatorio). "
                   "Pubblico impiego: notifica presso l'amministrazione (art. 144, secondo comma) o, per le amministrazioni statali, "
                   "presso l'Avvocatura dello Stato competente (art. 415, settimo comma); in primo grado l'amministrazione può stare in giudizio avvalendosi direttamente di propri dipendenti (art. 417-bis).",
    ),
    RegolaNotifica(
        "semplificato_281undecies", ("Ricorso nel procedimento semplificato di cognizione", "Ricorso ex art. 281-undecies c.p.c.", "Ricorso ex art. 702-bis / rito semplificato"),
        "ricorso e decreto di fissazione dell'udienza", "controparti", ("art. 281-undecies c.p.c.",),
        termini=(Termine("udienza", giorni=40, giorni_estero=60, prima=True, liberi=True, natura="a_difesa",
                        formula="almeno 40 giorni liberi prima dell'udienza in Italia; 60 all'estero (art. 281-undecies c.p.c.)"),),
        avvertenze="Verifica il regime temporale: l'eventuale procedimento ex art. 702-bis introdotto nel regime precedente non va convertito automaticamente al rito semplificato vigente.",
    ),
    RegolaNotifica(
        "decreto_ingiuntivo_644", ("Decreto ingiuntivo",),
        "ricorso e decreto ingiuntivo", "controparti",
        ("art. 643 c.p.c.", "art. 644 c.p.c."),
        termini=(Termine("pronuncia", giorni=60, giorni_estero=90, natura="perentorio",
                         formula="entro 60 giorni dalla pronuncia, a pena di inefficacia del decreto (art. 644 c.p.c.; 90 giorni se la notifica è all'estero)"),),
        avvertenze="Il decreto va notificato con il ricorso (art. 643). Senza notifica nel termine il decreto perde efficacia.",
    ),
    RegolaNotifica(
        "citazione_163bis", ("Atto di citazione",),
        "atto di citazione", "controparti",
        ("art. 163-bis c.p.c.",),
        termini=(Termine("udienza", giorni=120, giorni_estero=150, prima=True, liberi=True, natura="a_difesa",
                         formula="almeno 120 giorni liberi prima dell'udienza indicata (150 se la notifica è all'estero, art. 163-bis c.p.c.)"),),
    ),
    RegolaNotifica(
        "opposizione_di_645", ("Opposizione a decreto ingiuntivo",),
        "atto di citazione in opposizione", "controparti_presso_difensore",
        ("art. 641 c.p.c.", "art. 645 c.p.c."),
        avvertenze="L'opposizione si propone entro 40 giorni dalla notificazione del decreto (art. 641), con citazione notificata al ricorrente presso il difensore del procedimento monitorio (art. 645).",
    ),
    RegolaNotifica(
        "sfratto_660", ("Intimazione di sfratto",),
        "intimazione di sfratto con citazione per la convalida", "controparti",
        ("art. 660 c.p.c.",),
        termini=(Termine("udienza", giorni=20, prima=True, liberi=True, natura="a_difesa",
                         formula="almeno 20 giorni liberi prima dell'udienza (art. 660, quarto comma, c.p.c.)"),),
    ),
    RegolaNotifica(
        "precetto_480", ("Atto di precetto",),
        "titolo esecutivo (se non già notificato) e atto di precetto", "controparti",
        ("art. 479 c.p.c.", "art. 480 c.p.c.", "art. 481 c.p.c.", "art. 482 c.p.c."),
        dopo="Pignoramento non prima di 10 giorni dalla notifica del precetto (art. 482) ed entro 90 giorni, poi il precetto perde efficacia (art. 481).",
    ),
    RegolaNotifica(
        "ricorso_tar_41", ("Ricorso al TAR",),
        "ricorso", "amministrazione_e_controinteressati",
        ("art. 41 c.p.a.", "art. 45 c.p.a.", "art. 11 R.D. 1611/1933"),
        termini=(Termine("provvedimento_impugnato", giorni=60, natura="perentorio",
                         formula="entro 60 giorni dalla notificazione, comunicazione o piena conoscenza del provvedimento impugnato (art. 41, secondo comma, c.p.a.)"),),
        dopo="Deposito del ricorso notificato entro 30 giorni dall'ultima notificazione (art. 45 c.p.a.).",
        avvertenze="Il ricorso va notificato all'amministrazione che ha emesso l'atto e ad almeno uno dei controinteressati (art. 41, secondo comma, c.p.a.).",
    ),
    RegolaNotifica(
        "ottemperanza_114", ("Ricorso per l'ottemperanza (art. 114 c.p.a.)",),
        "ricorso per l'ottemperanza", "amministrazione_e_parti",
        ("art. 114 c.p.a.", "art. 45 c.p.a.", "art. 11 R.D. 1611/1933"),
        dopo="Deposito del ricorso notificato entro 30 giorni dall'ultima notificazione (art. 45 c.p.a.).",
        avvertenze="Il ricorso si notifica alla pubblica amministrazione e a tutte le altre parti del giudizio definito dalla sentenza (art. 114, primo comma, c.p.a.).",
    ),
    RegolaNotifica(
        "appello_civile_325", ("Atto di appello",),
        "atto di appello", "controparti_presso_difensore",
        ("art. 325 c.p.c.", "art. 327 c.p.c.", "art. 330 c.p.c."),
        termini=(Termine("pubblicazione", mesi=6, natura="perentorio",
                         formula="entro 30 giorni dalla notificazione della sentenza (art. 325) e comunque entro 6 mesi dalla pubblicazione (art. 327)"),
                 Termine("notifica_sentenza", giorni=30, natura="perentorio",
                         formula="entro 30 giorni dalla notificazione della sentenza (art. 325 c.p.c.)")),
        avvertenze="Si notifica al procuratore costituito della controparte (art. 330 c.p.c.).",
    ),
    RegolaNotifica(
        "appello_cds_92", ("Appello al Consiglio di Stato",),
        "appello", "controparti_presso_difensore",
        ("art. 92 c.p.a.", "art. 94 c.p.a."),
        termini=(Termine("pubblicazione", mesi=6, natura="perentorio",
                         formula="entro 60 giorni dalla notificazione della sentenza e comunque entro 6 mesi dalla pubblicazione (art. 92 c.p.a.)"),
                 Termine("notifica_sentenza", giorni=60, natura="perentorio",
                         formula="entro 60 giorni dalla notificazione della sentenza (art. 92, primo comma, c.p.a.)")),
        dopo="Deposito entro 30 giorni dall'ultima notificazione (art. 94 c.p.a.).",
    ),
    RegolaNotifica(
        "sentenza_notifica_breve", ("Sentenza",),
        "sentenza (per far decorrere il termine breve di impugnazione)", "controparti_presso_difensore",
        ("art. 285 c.p.c.", "art. 292 c.p.c.", "art. 325 c.p.c.", "art. 326 c.p.c.", "art. 434 c.p.c.", "art. 14 D.L. 669/1996"),
        solo_se_nostro=False, facoltativa=True,
        avvertenze=("Scelta difensiva: la notifica fa decorrere il termine breve di impugnazione anche per chi notifica (30 "
                    "giorni per l'appello, art. 325 c.p.c.; nel rito del lavoro art. 434, secondo comma). Contro una "
                    "pubblica amministrazione condannata a pagare somme, dalla notifica del titolo esecutivo decorrono i "
                    "120 giorni prima dei quali non si notifica il precetto né si agisce in esecuzione (art. 14 D.L. 669/1996)."),
    ),
)
REGOLE_PER_ETICHETTA: dict[str, tuple[RegolaNotifica, ...]] = {}
for _regola in REGOLE:
    for _etichetta in _regola.etichette:
        REGOLE_PER_ETICHETTA[_etichetta.casefold()] = (*REGOLE_PER_ETICHETTA.get(_etichetta.casefold(), ()), _regola)

_NOTIFICA_SENTENZA_PAT = replace(
    REGOLE_PER_ETICHETTA["sentenza"][0],
    atti="sentenza amministrativa",
    fonti=("art. 92 c.p.a.", "art. 3-bis L. 53/1994"),
    avvertenze=("L’art. 92 c.p.a. prevede 60 giorni dalla notificazione della sentenza, "
                "salvo i termini abbreviati applicabili al rito. Fa fede la notificazione dell’atto preciso."),
)

@dataclass(frozen=True)
class DocumentoCatalogato:
    id: str
    nome: str
    etichetta: str
    data: str = ""  # data del provvedimento o dell'atto (ISO), dall'archivio
    nostro: bool | None = None  # la parte assistita agisce nell'atto?
    udienze: tuple[str, ...] = ()  # udienze lette nel documento (ISO)
    giurisdizione: str = ""


@dataclass(frozen=True)
class Parte:
    nome: str
    ruolo: str  # controparte | difensore_controparte | assistito | controinteressato
    difensore: str = ""
    posizione: str = ""
    documenti: tuple[str, ...] = ()  # documenti in cui la parte è nominata
    contumace: bool = False  # la parte non si è costituita (letto negli atti, es. «convenuto (contumace)»)


@dataclass
class ObbligoNotifica:
    regola: RegolaNotifica
    documento: DocumentoCatalogato
    stato: str
    motivo: str = ""
    scadenza: str = ""
    natura: str = ""
    formula: str = ""
    destinatari: list[dict[str, str]] = field(default_factory=list)
    calcoli: list[dict[str, Any]] = field(default_factory=list)
    dati_mancanti: list[dict[str, str]] = field(default_factory=list)
    prova_esecuzione: dict[str, Any] = field(default_factory=dict)

    @property
    def chiave(self) -> str:
        return f"{self.regola.id}:{self.documento.id}"

    def to_dict(self) -> dict[str, Any]:
        etichetta = "Sentenza amministrativa" if self.regola is _NOTIFICA_SENTENZA_PAT else self.documento.etichetta
        return {
            "chiave": self.chiave, "regola": self.regola.id, "documentoId": self.documento.id, "documento": self.documento.nome,
            "etichetta": etichetta, "dataAtto": self.documento.data, "atti": self.regola.atti, "stato": self.stato, "motivo": self.motivo,
            "scadenza": self.scadenza, "natura": self.natura, "formula": self.formula, "destinatari": list(self.destinatari),
            "fonti": list(self.regola.fonti), "dopo": self.regola.dopo, "avvertenze": self.regola.avvertenze,
            "facoltativa": self.regola.facoltativa,
            "calcoli": list(self.calcoli),
            "dati_mancanti": list(self.dati_mancanti),
            "prova_esecuzione": dict(self.prova_esecuzione),
        }


def _giorno(valore: str) -> date | None:
    try:
        return date.fromisoformat(str(valore or "")[:10])
    except ValueError:
        return None


def _aggiungi_mesi(giorno: date, mesi: int) -> date:
    mese = giorno.month - 1 + mesi
    anno, mese = giorno.year + mese // 12, mese % 12 + 1
    for ultimo in (31, 30, 29, 28):
        try:
            return date(anno, mese, min(giorno.day, ultimo))
        except ValueError:
            continue
    return giorno


def scadenza(termine: Termine, base: date) -> date:
    """L'ultima data utile per notificare."""
    if termine.mesi:
        return _aggiungi_mesi(base, termine.mesi)
    giorni = termine.giorni + (1 if termine.liberi else 0)
    return base - timedelta(days=giorni) if termine.prima else base + timedelta(days=giorni)


def avvocatura_distrettuale(ufficio: str) -> str:
    """L'Avvocatura dello Stato del distretto dell'ufficio (art. 11 R.D. 1611/1933)."""
    nome = str(ufficio or "").strip()
    if not nome:
        return "Avvocatura distrettuale dello Stato competente per territorio"
    try:
        from pct.uffici_giudiziari import _build_bundle_completo

        voce = next((u for u in _build_bundle_completo() if str(u.get("nome") or "").casefold() == nome.casefold()), None)
    except Exception:
        voce = None
    if voce and voce.get("tipo") != "TAR":
        distretto = str(voce.get("distretto_gl") or voce.get("distretto") or "").strip()
        if distretto:
            return f"Avvocatura distrettuale dello Stato di {distretto}"
    return f"Avvocatura distrettuale dello Stato competente per la sede di {nome}"


_CONTUMACE = ("Parte contumace: la sentenza si notifica alla parte personalmente (art. 292, ultimo comma, c.p.c.), non "
              "presso un difensore che non c'è.")


def _destinatario(parte: Parte, *, presso_difensore: bool, ufficio: str, difensori: dict[str, str], lavoro: bool,
                  sentenza: bool = False) -> dict[str, str]:
    difensore = "" if (sentenza and parte.contumace) else (parte.difensore or difensori.get(parte.nome, ""))
    scolastico = bool(_SCOLASTICO.search(parte.nome))
    if sentenza and parte.contumace and (scolastico or _STATALE.search(parte.nome)):
        # Le sentenze si notificano allo Stato presso l'Avvocatura del distretto in cui ha sede il giudice che le ha
        # pronunciate (art. 11 R.D. 1611/1933), anche quando l'amministrazione è rimasta contumace (art. 292 c.p.c.).
        return {"nome": parte.nome, "ruolo": parte.ruolo, "presso": f"presso {avvocatura_distrettuale(ufficio)}",
                "fonte": "art. 11 R.D. 1611/1933; art. 292 c.p.c.", "nota": _CONTUMACE}
    if sentenza and parte.contumace and not _PA.search(parte.nome):
        return {"nome": parte.nome, "ruolo": parte.ruolo,
                "presso": "alla parte personalmente: indirizzo PEC dei pubblici elenchi o nelle forme degli artt. 137 ss. c.p.c.",
                "fonte": "art. 292 c.p.c.; art. 3-bis L. 53/1994", "nota": _CONTUMACE}
    if scolastico or _STATALE.search(parte.nome):
        # Il distretto è quello dell'autorità davanti alla quale pende la
        # causa. Il difensore letto negli atti può appartenere a un altro giudizio.
        presso = f"presso {avvocatura_distrettuale(ufficio)}"
        fonte = "art. 11 R.D. 1611/1933; art. 144 c.p.c." + ("; art. 415, settimo comma, c.p.c." if lavoro else "")
        if scolastico:
            fonte += "; art. 1, comma 2, D.Lgs. 165/2001"
        if lavoro:
            # Art. 417-bis c.p.c.: in primo grado l'amministrazione può stare in giudizio con propri dipendenti,
            # ma la notifica resta presso l'Avvocatura, che trasmette gli atti all'amministrazione entro 7 giorni.
            fonte += "; art. 417-bis c.p.c."
        voce = {"nome": parte.nome, "ruolo": parte.ruolo, "presso": presso, "fonte": fonte}
        if scolastico:
            voce["nota"] = ("La norma richiede la notifica presso l'Avvocatura dello Stato a pena di nullità. "
                         "La copia al Ministero o all'Ufficio scolastico regionale presso la sede è prassi dello studio, "
                         "non richiesta dall'art. 11 R.D. 1611/1933.")
        return voce
    elif _PA.search(parte.nome):
        presso = "presso la sede, in persona del legale rappresentante" + (f" (difensore letto: {difensore})" if difensore else "")
        fonte = "art. 144, secondo comma, e art. 145 c.p.c."
    elif presso_difensore and difensore:
        presso = f"presso il difensore costituito {difensore}"
        fonte = "artt. 170, 285 e 330 c.p.c."
    else:
        presso = "all'indirizzo PEC dei pubblici elenchi o nelle forme degli artt. 137 ss. c.p.c."
        fonte = "art. 3-bis L. 53/1994; art. 16-ter D.L. 179/2012"
    return {"nome": parte.nome, "ruolo": parte.ruolo, "presso": presso, "fonte": fonte}


def _destinatari(regola: RegolaNotifica, parti: list[Parte], ufficio: str, documento_id: str = "") -> list[dict[str, str]]:
    difensori = {p.posizione.replace("difensore di ", "", 1): p.nome for p in parti if p.ruolo == "difensore_controparte"}
    presso_difensore = regola.destinatari == "controparti_presso_difensore"
    ruoli = {"controparte", "controinteressato"}
    lavoro = regola.id == "lavoro_415"
    sentenza = regola.id == "sentenza_notifica_breve"
    scelte = [p for p in parti if p.ruolo in ruoli]
    if sentenza and documento_id:
        # La sentenza si notifica alle parti del giudizio deciso: quelle nominate nella sentenza, se è già stata letta.
        nella_sentenza = [p for p in scelte if documento_id in p.documenti]
        scelte = nella_sentenza or scelte
    return [_destinatario(p, presso_difensore=presso_difensore, ufficio=ufficio, difensori=difensori, lavoro=lavoro,
                          sentenza=sentenza) for p in scelte]


def _base(termine: Termine, documento: DocumentoCatalogato, contesto: dict[str, Any]) -> date | None:
    if termine.base == "pronuncia_decreto":
        return _giorno((contesto.get("decreti_collegati") or {}).get(documento.id, ""))
    if termine.base == "udienza":
        udienze = [g for g in (_giorno(u) for u in documento.udienze) if g]
        return udienze[0] if len(set(udienze)) == 1 else None
    if termine.base in {"pronuncia", "pubblicazione"}:
        if termine.base == "pubblicazione":
            return _giorno((contesto.get("pubblicazioni_verificate") or {}).get(documento.id, ""))
        return _giorno(documento.data)
    if termine.base == "provvedimento_impugnato":
        return _giorno((contesto.get("conoscenze_verificate") or {}).get(documento.id, ""))
    if termine.base == "notifica_sentenza":
        return _giorno(contesto.get("notifica_sentenza", ""))
    return None


def _parole_nome(nome: str) -> frozenset[str]:
    # L'apostrofo tipografico («DELL’ISTRUZIONE») e quello dritto della relata sono la stessa parola.
    testo = str(nome or "").casefold().replace("’", "'").replace("`", "'")
    return frozenset(parola for parola in re.findall(r"[a-zàèéìòù']{3,}", testo) if parola not in {"s.r.l", "srl", "spa", "s.p.a"})


def _destinatari_completi(prova: dict[str, Any], destinatari: list[dict[str, str]]) -> bool:
    """Ogni destinatario dell'obbligo è nominato nella prova (stesse parole del nome, in qualsiasi ordine)."""
    if prova.get("destinatari_completi") is True:
        return True
    nominati = [_parole_nome(nome) for nome in prova.get("destinatari", ()) if _parole_nome(nome)]
    attesi = [_parole_nome(d.get("nome", "")) for d in destinatari]
    return bool(attesi) and all(atteso and atteso in nominati for atteso in attesi)


def _notificato(regola: RegolaNotifica, documento: DocumentoCatalogato, contesto: dict[str, Any],
                destinatari: list[dict[str, str]] | None = None) -> dict[str, Any] | None:
    """Solo una prova verificata dell'atto preciso e di tutti i destinatari: la prova, o None."""
    for prova in contesto.get("prove_notifica", ()):
        if (prova.get("atto_documento_id") == documento.id and prova.get("verificata") is True
                and _destinatari_completi(prova, list(destinatari or []))):
            return prova
    return None


def _data_it(iso: str) -> str:
    giorno = _giorno(iso)
    return giorno.strftime("%d/%m/%Y") if giorno else ""


def _contro_pa(destinatari: list[dict[str, str]]) -> bool:
    return any(_SCOLASTICO.search(d.get("nome", "")) or _STATALE.search(d.get("nome", "")) or _PA.search(d.get("nome", ""))
               for d in destinatari)


def _sentenza_notificata(obbligo: "ObbligoNotifica", prova: dict[str, Any], contesto: dict[str, Any], oggi: date) -> None:
    """Sentenza notificata: termine breve, passaggio in giudicato e, contro la P.A., i 120 giorni (pct.sentenza_notificata)."""
    from pct.sentenza_notificata import termini_dalla_notifica

    data = str(prova.get("data_consegna") or prova.get("data") or "")[:10]
    if prova.get("tipo_verifica") in {"ricevute_gestore", "correlazione_testuale"}:
        data = (str(prova.get("data_consegna") or "")[:10]
                if prova.get("idonea_calcolo_termini") and prova.get("data_consegna_univoca") else "")
    if not data:
        obbligo.motivo = (
            "Invio e consegna risultano dai riscontri archiviati. Le decorrenze processuali "
            "richiedono la verifica della specifica notifica e delle date dei destinatari."
        )
        return
    if contesto.get("termini_sentenza_nei_riscontri") or obbligo.documento.giurisdizione == "amministrativo":
        momento = f" del {_data_it(data)}" if _data_it(data) else ""
        obbligo.motivo = (
            f"Riscontro di notifica{momento} nei documenti archiviati. "
            "Per le decorrenze e la prova del titolo notificato consulta i Riscontri del fascicolo."
        )
        return
    condanna = (contesto.get("condanne_al_pagamento") or {}).get(obbligo.documento.id)
    calcoli = termini_dalla_notifica(data, lavoro=bool(contesto.get("rito_lavoro")), contro_pa=_contro_pa(obbligo.destinatari),
                                     condanna=bool(condanna), oggi=oggi)
    obbligo.calcoli.extend(calcoli)
    pezzi = [f"Sentenza notificata il {_data_it(data)}" + (f" ({prova.get('atto')})" if prova.get("atto") else "")
             + ": relata ex art. 3-bis L. 53/1994 e ricevute di avvenuta consegna per tutti i destinatari."]
    pezzi += [c["formula"] for c in calcoli]
    obbligo.motivo = " ".join(pezzi)


def _motivo_prova_incompleta(documento: DocumentoCatalogato, contesto: dict[str, Any]) -> str:
    for prova in contesto.get("prove_notifica", ()):
        if prova.get("atto_documento_id") != documento.id:
            continue
        if not prova.get("consegna"):
            return "La relata è nella copia notificata, ma manca la ricevuta di avvenuta consegna (art. 3-bis L. 53/1994)."
        if prova.get("verificata") is not True:
            return "La relata e la ricevuta di avvenuta consegna devono essere entrambe verificate."
        return "La relata non nomina tutti i destinatari dell'obbligo: verifica a chi è stato notificato l'atto."
    return ""


def obblighi_del_fascicolo(documenti: Iterable[DocumentoCatalogato], parti: Iterable[Parte], *, ufficio: str = "",
                           contesto: dict[str, Any] | None = None, oggi: date | None = None) -> list[ObbligoNotifica]:
    """Gli obblighi di notifica che nascono dai documenti del fascicolo."""
    contesto = dict(contesto or {})
    oggi = oggi or oggi_roma()
    parti = list(parti)
    esito: list[ObbligoNotifica] = []
    for documento in documenti:
        for regola in REGOLE_PER_ETICHETTA.get(documento.etichetta.casefold(), ()):
            if regola.id == "sentenza_notifica_breve" and documento.giurisdizione == "amministrativo":
                regola = _NOTIFICA_SENTENZA_PAT
            obbligo = ObbligoNotifica(regola=regola, documento=documento, stato=STATO_DA_NOTIFICARE)
            obbligo.destinatari = _destinatari(regola, parti, ufficio, documento.id)
            if regola.facoltativa:
                obbligo.stato, obbligo.motivo = STATO_FACOLTATIVO, "Notifica facoltativa: decisione del difensore."
            elif regola.solo_se_nostro and documento.nostro is False:
                continue
            elif regola.solo_se_nostro and documento.nostro is None:
                obbligo.stato, obbligo.motivo = STATO_DA_VERIFICARE, "Dagli atti non risulta se l'atto è dello studio: confermare prima di notificare."
                obbligo.dati_mancanti.append({"campo": "atto_studio", "documento_id": documento.id,
                    "descrizione": "La posizione della parte assistita in questo atto non è univoca: verifica l’epigrafe."})
            prova = _notificato(regola, documento, contesto, obbligo.destinatari)
            if prova:
                obbligo.stato, obbligo.motivo = STATO_NOTIFICATO, "Prova verificata per questo atto e per tutti i destinatari."
                obbligo.prova_esecuzione = dict(prova)
                if regola.id == "sentenza_notifica_breve":
                    _sentenza_notificata(obbligo, prova, contesto, oggi)
            elif obbligo.stato == STATO_DA_NOTIFICARE and (incompleta := _motivo_prova_incompleta(documento, contesto)):
                obbligo.motivo = incompleta
            candidati: list[tuple[str, Termine]] = []
            for termine in regola.termini:
                if not obbligo.formula:
                    obbligo.natura, obbligo.formula = termine.natura, termine.formula
                base = _base(termine, documento, contesto)
                if base is None and termine.base == "notifica_sentenza":
                    continue  # il termine breve decorre solo se la sentenza è stata notificata: senza notifica vale il lungo
                if base is None:
                    descrizioni = {
                        "udienza": "Manca un’udienza univoca riferita a questo atto: verifica il decreto di fissazione o di rinvio.",
                        "pronuncia": "Manca la data documentata della pronuncia: la data del file o del deposito non la sostituisce.",
                        "pronuncia_decreto": "Manca la pronuncia del decreto collegato a questo ricorso: verifica il provvedimento.",
                        "pubblicazione": "Manca la pubblicazione della sentenza impugnata collegata a questo atto.",
                        "provvedimento_impugnato": "Manca la data documentata di notificazione, comunicazione o piena conoscenza dell’atto impugnato.",
                    }
                    obbligo.dati_mancanti.append({"campo": termine.base, "documento_id": documento.id,
                        "descrizione": descrizioni.get(termine.base, "Manca la data documentata dell’evento da cui decorre questo termine.")})
                    if obbligo.stato == STATO_DA_NOTIFICARE:
                        obbligo.motivo = obbligo.motivo or "La decorrenza non è ancora documentata: verifica la fonte nella stessa pagina."
                    continue
                from pct.termini_processuali import LETTURA_PRUDENZIALE, ItalianDeadlineCalculator

                estero = contesto.get("notifica_estero")
                if estero is None and obbligo.destinatari and _contro_pa(obbligo.destinatari):
                    # Un'amministrazione pubblica italiana si notifica in Italia (presso l'Avvocatura dello Stato o la
                    # sede, art. 11 R.D. 1611/1933 e art. 144 c.p.c.): il termine per l'estero non può valere.
                    estero = False
                feriale = termine.sospensione_feriale
                if feriale is None:
                    feriale = contesto.get("sospensione_feriale")
                giorni = termine.giorni_estero if estero is True and termine.giorni_estero else termine.giorni
                calcolo = ItalianDeadlineCalculator().calculate(
                    base, termine.mesi or giorni, direction="backward" if termine.prima else "forward",
                    period_type="months" if termine.mesi else "days", free_term=termine.liberi,
                    suspend_august=feriale is True,
                    ferial_suspension_policy="manual_review" if feriale is None else "applies" if feriale else "not_applicable",
                    reference_law="; ".join(regola.fonti), template_code=regola.id + ":" + termine.base,
                    case_reference=documento.id,
                    # A ritroso lo studio rispetta la data a giorni liberi; quella a giorni pieni resta di legge.
                    metadata={LETTURA_PRUDENZIALE: True} if termine.prima and not termine.liberi and not termine.mesi else {},
                )
                calcolo["formula"] = termine.formula
                calcolo["evento_base"] = termine.base
                calcolo["destinazione_da_verificare"] = bool(termine.giorni_estero and estero is None)
                obbligo.calcoli.append(calcolo)
                if feriale is None and not any(d["campo"] == "sospensione_feriale" for d in obbligo.dati_mancanti):
                    obbligo.dati_mancanti.append({"campo": "sospensione_feriale", "documento_id": documento.id,
                        "descrizione": "La sospensione feriale va verificata per questo procedimento."})
                if calcolo["destinazione_da_verificare"] and not any(d["campo"] == "notifica_estero" for d in obbligo.dati_mancanti):
                    obbligo.dati_mancanti.append({"campo": "notifica_estero", "documento_id": documento.id,
                        "descrizione": "Verifica se la notificazione è in Italia o all’estero: la durata del termine cambia."})
                if feriale is not None and not calcolo["destinazione_da_verificare"]:
                    calcolo["natura"] = termine.natura
                    candidati.append((calcolo["deadline"], termine))
            # La scadenza è la prima ancora utile: un termine ordinatorio già decorso (art. 415, c. 4: dieci giorni dalla
            # pronuncia del decreto) non estingue l'obbligo, che resta quello del termine a difesa (art. 415, c. 5).
            futuri = [c for c in candidati if c[0] >= oggi.isoformat()]
            decorsi = [c for c in candidati if c[0] < oggi.isoformat() and c[1].natura == "ordinatorio"]
            scelta = min(futuri or candidati, key=lambda c: c[0]) if candidati else None
            if scelta:
                obbligo.scadenza, obbligo.formula, obbligo.natura = scelta[0], scelta[1].formula, scelta[1].natura
                if futuri and decorsi and obbligo.stato == STATO_DA_NOTIFICARE:
                    obbligo.motivo = (obbligo.motivo + " " if obbligo.motivo else "") + (
                        f"Il termine ordinatorio è decorso il {_data_it(decorsi[0][0])}: la notifica resta dovuta entro il "
                        f"{_data_it(scelta[0])} ({scelta[1].formula}).")
            if not obbligo.destinatari and obbligo.stato in {STATO_DA_NOTIFICARE, STATO_DA_VERIFICARE}:
                obbligo.motivo = (obbligo.motivo + " " if obbligo.motivo else "") + "Controparte non ancora letta negli atti: completare le parti del fascicolo."
                obbligo.dati_mancanti.append({"campo": "destinatari", "documento_id": documento.id,
                    "descrizione": "Mancano i destinatari da collegare a questo atto: verifica le parti del procedimento."})
            if obbligo.stato == STATO_NOTIFICATO:
                obbligo.dati_mancanti.clear()
            esito.append(obbligo)
    ordine = {STATO_DA_NOTIFICARE: 0, STATO_DA_VERIFICARE: 1, STATO_FACOLTATIVO: 2, STATO_NOTIFICATO: 3}
    return sorted(esito, key=lambda o: (ordine.get(o.stato, 9), o.scadenza or "9999"))


__all__ = [
    "REGOLE", "STATO_DA_NOTIFICARE", "STATO_DA_VERIFICARE", "STATO_FACOLTATIVO", "STATO_NOTIFICATO",
    "DocumentoCatalogato", "ObbligoNotifica", "Parte", "RegolaNotifica", "Termine",
    "avvocatura_distrettuale", "obblighi_del_fascicolo", "scadenza",
]
