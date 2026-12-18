"""Il motore documenti: da un testo ai fatti collaudati.

Non apre file e non sa nulla di Flask: riceve il testo (nativo, OCR o
dell'indice documentale), il nome del documento, l'origine e il contesto del
fascicolo; restituisce i fatti già collaudati, senza doppioni, i più solidi
per primi. La versione cambia quando cambiano le regole di estrazione o di
collaudo: il registro rimette allora da leggere tutto per questo motore.
"""

from __future__ import annotations

from typing import Iterable

from legal_ocr.formulario import VERSIONE_FORMULARIO
from pct.registro_letture.fatti_repository import Fatto

from .ancoraggio import VERSIONE_DATE_PROCESSUALI, VERSIONE_DATE_PROCESSUALI_PRE_FRASI
from .copie_atti import VERSIONE_COPIE_ATTI, fatto_identita
from .collaudo import Contesto, collauda_tutti
from .date_campi_modello import VERSIONE_DATE_CAMPI_MODELLI
from .estrazione_date import estrai_date
from .estrazione_importi import VERSIONE_ESTRAZIONE_IMPORTI, VERSIONE_ESTRAZIONE_IMPORTI_PRE_DISTINZIONE, estrai_importi
from .estrazione_istituti import VERSIONE_ESTRAZIONE_ISTITUTI
from .estrazione_notifiche import VERSIONE_PROVE_NOTIFICA, estrai_prove_notifica
from .estrazione_parti import VERSIONE_ESTRAZIONE_PARTI, VERSIONE_ESTRAZIONE_PARTI_PRE_ENTI
from .estrazione_ruolo import estrai_ruoli
from .estrazione_tabelle import VERSIONE_ESTRAZIONE_TABELLE
from .riletture_mirate import REGOLA_MERITO, REGOLA_MERITO_V1, REGOLA_RICEVUTA_XML
from .riletture_mirate import (
    REGOLA_ATTO_INTRODUTTIVO, REGOLA_IDENTITA_LIQUIDAZIONE, REGOLA_NOTE_ANTECEDENTI, REGOLA_PREMESSE_127_TER, REGOLA_RUOLO_ALLEGATO,
    REGOLE_TERMINE_SCRITTO,
)

VERSIONE_MOTORE_DOCUMENTI_V13 = f"2026.09.21.motore-documenti.v13+modalita-note-scritte+ciclo-fermo+fatti-obsoleti+importi:{VERSIONE_ESTRAZIONE_IMPORTI}+istituti:{VERSIONE_ESTRAZIONE_ISTITUTI}+{VERSIONE_FORMULARIO}"
VERSIONE_MOTORE_DOCUMENTI_V14 = f"2026.09.23.motore-documenti.v14+ufficio-rg+modalita-note-scritte+ciclo-fermo+fatti-obsoleti+importi:{VERSIONE_ESTRAZIONE_IMPORTI}+istituti:{VERSIONE_ESTRAZIONE_ISTITUTI}+{VERSIONE_FORMULARIO}"
# v15: le parti dell'epigrafe e il ruolo amministrativo (REG.RIC.). Le versioni
# precedenti non sono compatibili: ogni documento si rilegge una volta per
# alimentare le parti del fascicolo.
VERSIONE_MOTORE_DOCUMENTI_V15 = f"2026.09.26.motore-documenti.v15+parti:{VERSIONE_ESTRAZIONE_PARTI}+ruolo-amministrativo+ufficio-rg+modalita-note-scritte+ciclo-fermo+fatti-obsoleti+importi:{VERSIONE_ESTRAZIONE_IMPORTI}+istituti:{VERSIONE_ESTRAZIONE_ISTITUTI}+{VERSIONE_FORMULARIO}"
# v16: i prospetti a tabella (voci, importi, prova dei conti). Si rilegge una
# volta dal testo già indicizzato: nessuna nuova estrazione dai PDF.
VERSIONE_MOTORE_DOCUMENTI = f"2026.09.26.motore-documenti.v16+tabelle:{VERSIONE_ESTRAZIONE_TABELLE}+parti:{VERSIONE_ESTRAZIONE_PARTI}+ruolo-amministrativo+ufficio-rg+modalita-note-scritte+ciclo-fermo+fatti-obsoleti+importi:{VERSIONE_ESTRAZIONE_IMPORTI}+istituti:{VERSIONE_ESTRAZIONE_ISTITUTI}+{VERSIONE_FORMULARIO}+date:{VERSIONE_DATE_PROCESSUALI}+domanda-confini+ruolo-esteso"
VERSIONE_MOTORE_DOCUMENTI += f"+copie:{VERSIONE_COPIE_ATTI}"
VERSIONE_MOTORE_DOCUMENTI += f"+prove:{VERSIONE_PROVE_NOTIFICA}"
VERSIONE_MOTORE_DOCUMENTI += f"+date-modello:{VERSIONE_DATE_CAMPI_MODELLI}"
VERSIONE_MOTORE_DOCUMENTI_PRE_CONTRATTO_NUMERATO = VERSIONE_MOTORE_DOCUMENTI
VERSIONE_MOTORE_DOCUMENTI += "+contratto-titolo-numerato"
VERSIONE_MOTORE_DOCUMENTI_PRE_RUOLO_ESTESO = VERSIONE_MOTORE_DOCUMENTI
# 2.485.0: il ruolo scritto per esteso nell'epigrafe delle sentenze («iscritta al n. 2539, del Ruolo Generale … dell'anno
# 2025») non si leggeva, e la sentenza non era riconosciuta come pronunciata nella causa: le letture precedenti si rifanno.
VERSIONE_MOTORE_DOCUMENTI += "+ruolo-esteso+esito-dispositivo-v2"
# La correzione delle epigrafi non avvia una rilettura storica generalizzata.
# Le fonti nuove usano la regola corrente; le discordanze già archiviate
# vengono riconvalidate con un evento esplicito del fascicolo interessato.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI = (
    VERSIONE_MOTORE_DOCUMENTI,
    VERSIONE_MOTORE_DOCUMENTI_PRE_CONTRATTO_NUMERATO,
    VERSIONE_MOTORE_DOCUMENTI_PRE_CONTRATTO_NUMERATO.replace(VERSIONE_ESTRAZIONE_PARTI, "2026.10.02.parti-v4.2-cf-dichiarato"),
    VERSIONE_MOTORE_DOCUMENTI.replace(VERSIONE_ESTRAZIONE_PARTI, "2026.10.02.parti-v4.2-cf-dichiarato"),
)
# La regola vale per le fonti nuove/cambiate; il recupero di un esito storico
# richiede l'evento puntuale della fonte, senza riletture generali al deploy.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(versione.replace(VERSIONE_DATE_PROCESSUALI, VERSIONE_DATE_PROCESSUALI_PRE_FRASI) for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI)

# Le letture storiche non vengono riavviate dal rilascio. Le fonti nuove o
# un evento puntuale esplicito usano la distinzione economica corrente.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione.replace(VERSIONE_ESTRAZIONE_IMPORTI, VERSIONE_ESTRAZIONE_IMPORTI_PRE_DISTINZIONE)
    for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Parti v4.4 (enti senza codice di persona fisica, codice adiacente al nome, domanda
# dell'atto non è epigrafe): nessuna rilettura storica; le letture già archiviate
# sono corrette nell'aggregazione di `parti_fascicolo.parti_lette`.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione.replace(VERSIONE_ESTRAZIONE_PARTI, VERSIONE_ESTRAZIONE_PARTI_PRE_ENTI)
    for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI if VERSIONE_ESTRAZIONE_PARTI in versione
)
# Termine scritto e provvedimenti collettivi (10/11/2026, collaudo dell'avvocato, Tribunale di Palmi):
# nessuna rilettura generale. Le sole fonti toccate dalle regole nuove si rileggono una volta dal
# testo salvato (`riletture_mirate.oggetti_da_rileggere`); le altre restano compatibili.
VERSIONE_MOTORE_DOCUMENTI_PRE_TERMINE_SCRITTO = VERSIONE_MOTORE_DOCUMENTI
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLE_TERMINE_SCRITTO
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLE_TERMINE_SCRITTO for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# I documenti storici restano compatibili. Il presidio riapre solo le PEC
# che alimentano date giudiziali, usando il testo già estratto.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_RUOLO_ALLEGATO for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_RUOLO_ALLEGATO
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_NOTE_ANTECEDENTI
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_NOTE_ANTECEDENTI for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Premesse sull'art. 127-ter (18/11/2026): nessuna rilettura generale, solo le fonti con note qualificate.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_PREMESSE_127_TER
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_PREMESSE_127_TER for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Identità della liquidazione (versione locale dell'8080, 18/11/2026): le letture precedenti restano
# compatibili; i soli fascicoli con una liquidazione giudiziale si riallineano dal testo salvato
# (`archivio_letture_runtime._liquidazioni_da_riallineare`).
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_IDENTITA_LIQUIDAZIONE
# Ogni versione compatibile resta tale anche con il segno della nuova regola: comprende le letture fatte
# sull'8080 con l'identità della liquidazione ma prima delle premesse sull'art. 127-ter (le premesse si
# riapplicano con la rilettura mirata delle sole note qualificate) e l'archivio storico con le parti precedenti.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_IDENTITA_LIQUIDAZIONE for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Date dell'atto introduttivo (24/11/2026: iscrizione a ruolo, notifica della citazione, copie PolisWeb con il
# depositante, indice del deposito con la nota d'iscrizione): nessuna rilettura generale. Le fonti che le
# contengono si rileggono una volta dal testo salvato (`riletture_mirate`, regola «atto-introduttivo»).
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_ATTO_INTRODUTTIVO
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_ATTO_INTRODUTTIVO for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Rilettura delle sole certificazioni XML con date giudiziali; nessuna rilettura generale.
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_RICEVUTA_XML
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_RICEVUTA_XML for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
# Fatti di merito (contratti, lettere e diffide, provvedimenti, verbali, fatture): nessuna rilettura generale; le fonti
# che li contengono si rileggono una volta dal testo salvato (`riletture_mirate`, regola «merito»).
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += (VERSIONE_MOTORE_DOCUMENTI,)
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_MERITO_V1 for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
VERSIONE_MOTORE_DOCUMENTI += "+" + REGOLA_MERITO
VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI += tuple(
    versione + "+" + REGOLA_MERITO for versione in VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI
)
FATTI_MASSIMI = 80
ORDINE_VERIFICA = {"verificata": 0, "corretta": 0, "plausibile": 1, "respinta": 2, "ignorata": 3}


def _senza_doppioni(fatti: Iterable[Fatto]) -> list[Fatto]:
    visti: set[str] = set()
    esito: list[Fatto] = []
    for fatto in fatti:
        if fatto.chiave in visti:
            continue
        visti.add(fatto.chiave)
        esito.append(fatto)
    return esito


def _segna_depositante_dello_studio(fatti: list[Fatto], contesto: Contesto) -> None:
    """Il deposito PolisWeb dell'avvocato dello studio è della parte assistita; gli altri sono di altre parti."""
    from .date_campi_modello import _normale

    studio = [set(_normale(nome).split()) - {"avv", "avvocato"} for nome in contesto.avvocati_studio]
    for fatto in fatti:
        depositante = next((p.get("dettaglio") for p in fatto.prove if p.get("codice") == "depositante"), "")
        if fatto.categoria != "data" or not depositante or any(p.get("codice") == "depositante_dello_studio" for p in fatto.prove):
            continue
        nostro = any(len(nome) >= 2 and nome == set(_normale(depositante).split()) - {"avv", "avvocato"} for nome in studio)
        fatto.prove.append({"codice": "depositante_dello_studio", "esito": "ok" if nostro else "attenzione",
                            "dettaglio": "Atto depositato dall'avvocato dello studio (parte assistita)." if nostro
                            else "Atto depositato da un difensore diverso dall'avvocato dello studio."})


def leggi_testo(
    testo: str, *, origine: str, contesto: Contesto, nome: str = "",
    con_ruoli: bool = True, con_notifiche: bool = True, con_importi: bool = True,
    metadata: dict[str, object] | None = None,
) -> list[Fatto]:
    """I fatti del testo, collaudati: date ancorate, prove di notifica, ruoli, importi."""
    testo = str(testo or "")
    if not testo.strip():
        return []
    from .estrazione_domanda import estrai_domanda
    from .estrazione_istituti import qualifica_istituti
    # La data non basta: «termine del 10/09/2026» non dice all'avvocato che cosa
    # deve fare. Qui la data prende il nome del suo istituto — deposito di note
    # ex art. 127-ter c.p.c. — e da quello nascono i termini che il decreto
    # impone senza scriverne la data.
    from pct.provvedimenti.collettivi import testo_per_il_ruolo

    from .termini_scritti import respingi_altre_cause, segna_perentori
    # Un provvedimento collettivo si legge per il ruolo del fascicolo: le clausole delle altre cause
    # sono oscurate (stesse posizioni) per le regole che decidono istituto e modalità.
    testo_ruolo = testo_per_il_ruolo(testo, contesto.numero_rg, contesto.anno_rg) if contesto.numero_rg and contesto.anno_rg else testo
    fatti: list[Fatto] = qualifica_istituti(estrai_date(testo, origine=origine), testo, origine=origine,
                                            numero_rg=contesto.numero_rg, anno_rg=contesto.anno_rg)
    fatti.extend(estrai_domanda(testo, origine=origine, contesto=contesto))
    if con_notifiche:
        fatti.extend(estrai_prove_notifica(testo, origine=origine, nome=nome))
    if con_ruoli:
        fatti.extend(estrai_ruoli(testo, origine=origine))
    if con_importi:
        # Gli importi economici (contributo unificato, compenso liquidato, spese)
        # si leggono qui una volta sola: il presidio economico li consulta.
        fatti.extend(estrai_importi(testo, metadata={**(metadata or {}), "filename": nome, "testo_secondario": contesto.testo_secondario}, origine=origine))
        # I prospetti a tabella: ogni importo resta con la sua voce, e i conti si rifanno.
        from .estrazione_tabelle import fatti_prospetti

        fatti.extend(fatti_prospetti(testo, origine=origine))
    collaudati = collauda_tutti(_senza_doppioni(fatti), contesto)
    _segna_depositante_dello_studio(collaudati, contesto)
    from .pertinenza_documentale import applica_pertinenza, escludi_date_di_allegati_estranei

    collaudati = applica_pertinenza(collaudati, testo_ruolo, contesto=contesto, origine=origine)
    collaudati = segna_perentori(respingi_altre_cause(collaudati, testo, contesto.numero_rg, contesto.anno_rg), testo)
    identita = fatto_identita(testo, origine=origine, nome=nome)
    if identita:
        collaudati.append(identita)
    if not any(f.campo == "natura_documentale" and f.valore in {"precedente_giurisprudenziale", "messaggio_pec"} for f in collaudati):
        from .estrazione_giudice import estrai_giudice
        dati = metadata or {}
        from .date_campi_modello import estrai_date_modello
        collaudati.extend(estrai_date_modello(
            testo, fascicolo=dati.get("fascicolo"), origine=origine,
            codice_fiscale_cliente=str(dati.get("codice_fiscale_cliente") or ""),
        ))
        collaudati.extend(estrai_giudice(
            testo, fascicolo=dati.get("fascicolo"), origine=origine,
            codice_fiscale_cliente=str(dati.get("codice_fiscale_cliente") or ""),
        ))
        # Esito e spese della sentenza della causa, dal dispositivo (non dei precedenti allegati né delle PEC).
        from .estrazione_esito import estrai_esito
        collaudati.extend(estrai_esito(testo, origine=origine))
        from .estrazione_economica import estrai_controllo_economico
        from .estrazione_parti import fatti_parti
        collaudati.extend(estrai_controllo_economico(testo, origine=origine, metadata=metadata or {}))
        # Le parti si leggono solo negli atti di questa causa: un precedente
        # allegato porta le parti di un altro processo.
        # I contraenti del rapporto di lavoro e i campi di un documento
        # personale non costituiscono l'epigrafe delle parti processuali.
        # La natura è già dimostrata dal classificatore condiviso sopra.
        if not any(f.campo == "natura_documentale" and f.valore in {"contratto_lavoro", "contratto_prestazione_opera", "documento_identita"} for f in collaudati):
            collaudati.extend(collauda_tutti(fatti_parti(testo, origine=origine, avvocati_studio=list(contesto.avvocati_studio), cliente=contesto.cliente), contesto))
    if any(f.campo == "natura_documentale" and f.valore == "messaggio_pec" for f in collaudati):
        escludi_date_di_allegati_estranei(collaudati, testo, contesto=contesto)
        # La PEC di notifica o di deposito porta le copie PolisWeb attestate, l'indice del deposito e la relata:
        # se ne leggono solo le date dell'atto introduttivo, mai le date dei provvedimenti allegati.
        from .date_campi_modello import estrai_date_atti
        dati = metadata or {}
        collaudati.extend(estrai_date_atti(
            testo, fascicolo=dati.get("fascicolo"), origine=origine,
            codice_fiscale_cliente=str(dati.get("codice_fiscale_cliente") or ""),
        ))
    # I fatti di merito del documento (contratti, lettere e diffide, provvedimenti, verbali, fatture), ancorati al testo.
    from .estrazione_merito import estrai_merito

    nature = {str(f.valore) for f in collaudati if f.campo == "natura_documentale"}
    collaudati.extend(estrai_merito(testo, origine=origine, nome=nome, testo_secondario=contesto.testo_secondario,
                                    nature=nature, pagine=(metadata or {}).get("pagine") or (), cliente=contesto.cliente,
                                    oggi=contesto.oggi))
    collaudati.sort(key=lambda fatto: (ORDINE_VERIFICA.get(fatto.verifica, 9), fatto.posizione))
    return collaudati


__all__ = ["FATTI_MASSIMI", "VERSIONE_MOTORE_DOCUMENTI", "VERSIONI_MOTORE_DOCUMENTI_COMPATIBILI", "leggi_testo"]
