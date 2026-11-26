"""Quali atti della Gazzetta Ufficiale interessano uno studio legale (``pct/gazzetta/interesse.py``).

I titoli sono quelli reali dei sommari ufficiali in archivio (misura del 26/11/2026 su 182.439 atti): per ogni
categoria del criterio almeno un atto che entra o che resta fuori, più i casi limite trovati guardando il campione.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time

import pytest

from pct.gazzetta import interesse, storico
from pct.gazzetta.archivio import ArchivioGazzetta, Filtri
from pct.gazzetta.serie import PER_CODICE

SG = PER_CODICE["SG"]


def _atto(serie="SG", tipo="comunicato", emittente="", rubrica="", intestazione="", descrizione=""):
    return {"serie": serie, "tipo": tipo, "emittente": emittente, "rubrica": rubrica, "intestazione": intestazione,
            "descrizione": descrizione}


MEF = "MINISTERO DELL'ECONOMIA E DELLE FINANZE"
MIMIT = "MINISTERO DELLE IMPRESE E DEL MADE IN ITALY"
GIUSTIZIA = "MINISTERO DELLA GIUSTIZIA"
LAVORO = "MINISTERO DEL LAVORO E DELLE POLITICHE SOCIALI"
INTERNO = "MINISTERO DELL'INTERNO"
SALUTE = "MINISTERO DELLA SALUTE"
ESTERI = "MINISTERO DEGLI AFFARI ESTERI E DELLA COOPERAZIONE INTERNAZIONALE"
NORMATIVI = "LEGGI ED ALTRI ATTI NORMATIVI"

# (atto, categoria attesa): la categoria dice anche se l'atto entra (``interesse.CATEGORIE[categoria][1]``).
CASI = [
    # --- sempre ---
    (_atto(tipo="legge", rubrica=NORMATIVI, descrizione="Conversione in legge, con modificazioni, del decreto-legge 17 marzo 2023, n. 25."), "fonti_primarie"),
    (_atto(tipo="decreto_legge", rubrica=NORMATIVI, descrizione="Disposizioni urgenti in materia di procedure per il riconoscimento della protezione internazionale."), "fonti_primarie"),
    (_atto(tipo="decreto_legislativo", rubrica="SUPPLEMENTI ORDINARI", descrizione="Testo unico della giustizia tributaria."), "fonti_primarie"),
    (_atto(tipo="testo_coordinato", rubrica="TESTI COORDINATI E AGGIORNATI", descrizione="Testo del decreto-legge 29 maggio 2024, n. 69, coordinato con la legge di conversione."), "fonti_primarie"),
    # anche una legge su vini o farmaci è una legge: la fonte primaria prevale sulle esclusioni per materia
    (_atto(tipo="legge", rubrica=NORMATIVI, descrizione="Disposizioni per la tutela delle denominazioni di origine dei vini."), "fonti_primarie"),
    (_atto(tipo="dm", emittente=GIUSTIZIA, rubrica=NORMATIVI, descrizione="Regolamento recante modifiche al decreto 10 marzo 2014, n. 55, concernente la determinazione dei parametri per la liquidazione dei compensi per la professione forense."), "atti_normativi"),
    (_atto(tipo="dpr", rubrica=NORMATIVI, descrizione="Regolamento recante la tabella unica del valore pecuniario da attribuire a ogni singolo punto di invalidita'."), "atti_normativi"),
    (_atto(serie="S1", tipo="sentenza_corte", descrizione="Giudizio di legittimita' costituzionale in via incidentale. Edilizia e urbanistica."), "corte_costituzionale"),
    (_atto(serie="S1", tipo="atto_promovimento", descrizione="Ordinanza del 17 settembre 2026 del Consiglio di Stato."), "corte_costituzionale"),
    # --- rettifiche: seguono l'atto rettificato ---
    (_atto(tipo="rettifica", rubrica="RETTIFICHE", descrizione="Comunicato relativo al decreto-legge 25 febbraio 2022, n. 13, recante: «Misure urgenti per il contrasto alle frodi»."), "rettifiche"),
    (_atto(tipo="rettifica", rubrica="RETTIFICHE", descrizione="Comunicato relativo al decreto del Presidente della Corte dei conti 24 maggio 2022, recante: «Ulteriori regole tecniche e operative per lo svolgimento dei giudizi dinanzi alla Corte dei conti»."), "rettifiche"),
    (_atto(tipo="rettifica", rubrica="RETTIFICHE", descrizione="Comunicato relativo all'estratto della determina AAM/PPA n. 631 del 7 ottobre 2023, recante: «Modifica dell'autorizzazione all'immissione in commercio del medicinale per uso umano», dell'Agenzia italiana del farmaco."), "farmaci"),
    (_atto(tipo="rettifica", rubrica="RETTIFICHE", descrizione="Comunicato relativo al conferimento di onorificenze dell'Ordine «Al merito della Repubblica italiana»."), "nomine_onorificenze"),
    # --- atti minori utili ---
    (_atto(emittente=GIUSTIZIA, descrizione="Mancata conversione del decreto-legge 21 gennaio 2022, n. 2, recante: «Disposizioni urgenti per consentire l'esercizio del diritto di voto»."), "giustizia"),
    (_atto(tipo="dm", emittente=GIUSTIZIA, descrizione="Avvio delle comunicazioni e notificazioni di cancelleria per via telematica nel settore civile presso l'Ufficio del giudice di pace di Lecce."), "giustizia"),
    (_atto(tipo="dm", emittente=GIUSTIZIA, descrizione="Revoca del decreto 1° dicembre 2021, concernente l'esclusione dell'Ufficio del giudice di pace di Gravina di Puglia dall'elenco delle sedi mantenute."), "giustizia"),
    (_atto(tipo="dm", emittente=GIUSTIZIA, descrizione="Variazione della misura dell'indennita' di trasferta spettante agli ufficiali giudiziari."), "giustizia"),
    (_atto(tipo="dm", emittente=GIUSTIZIA, descrizione="Adeguamento dei limiti di reddito per l'ammissione al patrocinio a spese dello Stato."), "giustizia"),
    (_atto(tipo="decreto_altro", emittente="CONSIGLIO SUPERIORE DELLA MAGISTRATURA", descrizione="Modifiche del regolamento interno del Consiglio superiore della magistratura."), "giustizia"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Determinazione del saggio degli interessi legali."), "fisco_tassi"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Rilevazione dei tassi di interesse effettivi globali medi ai fini della legge sull'usura. Periodo di rilevazione 1° gennaio - 31 marzo 2024."), "fisco_tassi"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Classificazione delle operazioni creditizie per categorie omogenee ai fini della rilevazione dei tassi effettivi globali medi praticati dalle banche."), "fisco_tassi"),
    (_atto(emittente=MEF, descrizione="Saggio degli interessi da applicare a favore del creditore nei casi di ritardo nei pagamenti nelle transazioni commerciali."), "fisco_tassi"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Accertamento del periodo di mancato funzionamento della Corte di giustizia tributaria di primo grado di Benevento nella giornata del 5 aprile 2024."), "fisco_tassi"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Approvazione degli indici sintetici di affidabilita' fiscale relativi ad attivita' economiche dei comparti delle manifatture."), "fisco_tassi"),
    (_atto(tipo="determina", emittente="AGENZIA DELLE ENTRATE", descrizione="Attivazione delle sezioni stralcio della Conservatoria dei registri immobiliari di Verbania."), "fisco_tassi"),
    (_atto(emittente="ISTITUTO NAZIONALE DI STATISTICA", descrizione="Indici dei prezzi al consumo per le famiglie di operai e impiegati, relativi al mese di settembre 2023, che si pubblicano ai sensi dell'articolo 81 della legge 27 luglio 1978, n. 392."), "indici_istat"),
    (_atto(tipo="dm", emittente=LAVORO, descrizione="Determinazione delle retribuzioni convenzionali 2024 per i lavoratori all'estero."), "lavoro_previdenza"),
    (_atto(emittente=LAVORO, descrizione="Revisione biennale dei coefficienti di trasformazione del montante contributivo"), "lavoro_previdenza"),
    (_atto(emittente=LAVORO, descrizione="Approvazione della delibera n. 342 adottata dal consiglio di amministrazione della Cassa nazionale di previdenza ed assistenza forense in data 3 luglio 2026."), "lavoro_previdenza"),
    (_atto(tipo="dm", emittente=INTERNO, descrizione="Indicazione dell'importo e delle modalita' di prestazione della garanzia finanziaria a carico dello straniero durante lo svolgimento della procedura."), "immigrazione_cittadinanza"),
    (_atto(tipo="dpcm", descrizione="Programmazione dei flussi d'ingresso legale in Italia dei lavoratori non comunitari per il triennio 2023-2025."), "materie_studio"),
    (_atto(tipo="delibera", emittente="GARANTE PER LA PROTEZIONE DEI DATI PERSONALI", descrizione="Approvazione del codice di condotta in materia di telemarketing e teleselling. (Provvedimento n. 148)."), "autorita"),
    (_atto(tipo="delibera", emittente="AUTORITA' NAZIONALE ANTICORRUZIONE", descrizione="Linee guida n. 17 recanti «Indicazioni in materia di affidamenti di servizi sociali». (Delibera n. 382)."), "autorita"),
    (_atto(tipo="determina", emittente="BANCA D'ITALIA", descrizione="Modifiche al provvedimento 30 luglio 2019, recante «Disposizioni in materia di adeguata verifica della clientela per il contrasto del riciclaggio e del finanziamento del terrorismo»."), "autorita"),
    (_atto(tipo="dm", emittente=SALUTE, descrizione="Aggiornamento delle tabelle contenenti l'indicazione delle sostanze stupefacenti e psicotrope, di cui al decreto del Presidente della Repubblica 9 ottobre 1990, n. 309."), "materie_studio"),
    (_atto(tipo="dm", emittente=MIMIT, descrizione="Aggiornamento annuale degli importi per il risarcimento del danno biologico per lesioni di lieve entita', derivanti da sinistri."), "materie_studio"),
    (_atto(tipo="dm", emittente="MINISTERO DELLO SVILUPPO ECONOMICO", descrizione="Adeguamento dei massimali di garanzia RC auto e natanti."), "materie_studio"),
    # «compensi» prevale su «amministrazione straordinaria»: è la regola sui compensi, non una singola procedura (GU 04/03/2022)
    (_atto(tipo="dm", emittente="MINISTERO DELLO SVILUPPO ECONOMICO", rubrica="DECRETI, DELIBERE E ORDINANZE MINISTERIALI", intestazione="DECRETO 21 giugno 2021", descrizione="Modifiche al decreto 3 novembre 2016 in tema di determinazione e liquidazione dei compensi spettanti ai commissari giudiziali, ai commissari straordinari ed ai membri dei comitati di sorveglianza delle procedure di amministrazione straordinaria delle grandi imprese in stato di insolvenza."), "materie_studio"),
    # …ma la singola procedura resta fuori
    (_atto(tipo="dm", emittente=MIMIT, descrizione="Scioglimento degli organi con funzioni di amministrazione e di controllo e amministrazione straordinaria di Eurovita S.p.a. ed Eurovita Holding S.p.a., in Milano."), "cooperative_liquidazioni"),
    (_atto(emittente=ESTERI, descrizione="Entrata in vigore del trattato di estradizione tra la Repubblica italiana e la Repubblica dominicana, fatto a Roma il 13 febbraio 2019."), "trattati"),
    (_atto(tipo="delibera", rubrica="ATTI DEGLI ORGANI COSTITUZIONALI", emittente="CAMERA DEI DEPUTATI", descrizione="Modifiche al Regolamento relative ad adeguamenti conseguenti alla riduzione del numero dei deputati."), "organi_costituzionali"),
    (_atto(tipo="altro", rubrica="CIRCOLARI", emittente="MINISTERO DELLE INFRASTRUTTURE E DEI TRASPORTI", descrizione="Procedure per l'affidamento ex art. 50 del d.lgs. n. 36/2023 - Chiarimenti interpretativi."), "circolari"),
    (_atto(tipo="dpcm", rubrica="DECRETI PRESIDENZIALI", descrizione="Disposizioni attuative del fondo indennizzi per i risparmiatori vittime di frodi finanziarie."), "decreti_presidenziali"),
    # --- esclusi ---
    (_atto(emittente="AGENZIA ITALIANA DEL FARMACO", descrizione="Autorizzazione all'immissione in commercio del medicinale per uso umano «Lacosamide Aristo»."), "farmaci"),
    (_atto(tipo="dm", emittente=SALUTE, descrizione="Ripristino della validita' del decreto di riconoscimento dell'acqua minerale naturale «Acqua Reale di Cittareale»."), "farmaci"),
    (_atto(tipo="dm", emittente=MIMIT, descrizione="Scioglimento della «Terra amica - societa' cooperativa agricola», in Foggia, e nomina del commissario liquidatore."), "cooperative_liquidazioni"),
    (_atto(tipo="dm", emittente=MIMIT, descrizione="Liquidazione coatta amministrativa della «Aquavitae - societa' cooperativa sociale», in Sant'Elia Fiumerapido e nomina del commissario liquidatore."), "cooperative_liquidazioni"),
    (_atto(tipo="dm", emittente="MINISTERO DELL'AGRICOLTURA, DELLA SOVRANITA' ALIMENTARE E DELLE FORESTE", descrizione="Modifiche ordinarie al disciplinare di produzione della denominazione di origine controllata dei vini «Soave»."), "agricoltura"),
    (_atto(tipo="dm", emittente="MINISTERO DELL'AGRICOLTURA, DELLA SOVRANITA' ALIMENTARE E DELLE FORESTE", descrizione="Iscrizione di varieta' di mais al registro nazionale."), "agricoltura"),
    (_atto(tipo="dpr", rubrica="DECRETI PRESIDENZIALI", descrizione="Conferimento dell'onorificenza di Cavaliere di Gran Croce."), "nomine_onorificenze"),
    (_atto(tipo="dpcm", rubrica="DECRETI PRESIDENZIALI", descrizione="Nomina a Sottosegretario di Stato alla Presidenza del Consiglio dei ministri."), "nomine_onorificenze"),
    (_atto(emittente=GIUSTIZIA, descrizione="Approvazione della graduatoria relativa al concorso per l'assegnazione di posti notarili vacanti"), "nomine_onorificenze"),
    (_atto(tipo="dpr", rubrica="DECRETI PRESIDENZIALI", descrizione="Scioglimento del consiglio comunale di Castellaneta e nomina del commissario straordinario."), "enti_locali"),
    (_atto(emittente=INTERNO, descrizione="Riconoscimento della personalita' giuridica della Parrocchia San Dalmazzo, in Borgo San Dalmazzo"), "enti_culto_consolati"),
    (_atto(emittente=INTERNO, descrizione="Estinzione della Casa religiosa «Asilo Charitas» della Compagnia delle Figlie della Carita', in Trapani."), "enti_culto_consolati"),
    (_atto(emittente=ESTERI, descrizione="Rilascio di exequatur"), "enti_culto_consolati"),
    (_atto(emittente=MEF, descrizione="Cambi di riferimento rilevati a titolo indicativo del giorno 11 aprile 2025"), "titoli_cambi"),
    (_atto(tipo="dm", emittente=MEF, descrizione="Riapertura delle operazioni di sottoscrizione dei buoni del Tesoro poliennali 4,00%, settima e ottava tranche."), "titoli_cambi"),
    (_atto(tipo="delibera", rubrica="DECRETI PRESIDENZIALI", descrizione="Proroga dello stato di emergenza in conseguenza degli eccezionali eventi meteorologici verificatisi il giorno 18 agosto 2022."), "emergenze"),
    (_atto(tipo="ordinanza", emittente="PRESIDENZA DEL CONSIGLIO DEI MINISTRI DIPARTIMENTO DELLA PROTEZIONE CIVILE", descrizione="Disposizioni in materia di ricostruzione pubblica e contratti pubblici."), "emergenze"),
    (_atto(emittente=INTERNO, descrizione="Riparto tra i comuni del contributo di 300 milioni di euro, per l'anno 2025."), "contabilita"),
    (_atto(emittente="ISTITUTO NAZIONALE PER L'ASSICURAZIONE CONTRO GLI INFORTUNI SUL LAVORO", descrizione="Avviso pubblico ISI 2025 per il finanziamento di interventi in materia di salute e sicurezza nei luoghi di lavoro"), "contabilita"),
    (_atto(emittente=INTERNO, descrizione="Riconoscimento e classificazione di alcuni prodotti esplosivi"), "provvedimenti_singoli"),
    (_atto(emittente="CORTE SUPREMA DI CASSAZIONE", descrizione="Annuncio di una richiesta di referendum abrogativo"), "provvedimenti_singoli"),
    (_atto(tipo="dm", emittente="MINISTERO DELL'UNIVERSITA' E DELLA RICERCA", descrizione="Autorizzazione per la Scuola superiore per mediatori linguistici di Mantova ad istituire ed attivare corsi di studio."), "nomine_onorificenze"),
    (_atto(emittente="CAMERA DI COMMERCIO, INDUSTRIA, ARTIGIANATO E AGRICOLTURA DI BARI", descrizione="Nomina del conservatore del registro delle imprese"), "nomine_onorificenze"),
    (_atto(emittente="ISTITUTO NAZIONALE DI STATISTICA", descrizione="Classificazione delle professioni CP2021"), "provvedimenti_singoli"),
    (_atto(tipo="dm", emittente="MINISTERO DELL'UNIVERSITA' E DELLA RICERCA", descrizione="Incremento delle borse di dottorato."), "altro_non_utile"),
    (_atto(tipo="delibera", emittente="AUTORITA' DI REGOLAZIONE DEI TRASPORTI", descrizione="Misura e modalita' di versamento del contributo dovuto all'Autorita' di regolazione dei trasporti per l'anno 2023."), "altro_non_utile"),
    # --- serie speciali ---
    (_atto(serie="S4", tipo="concorso", descrizione="Concorso pubblico, per esami, a 400 posti di magistrato ordinario."), "concorsi"),
    (_atto(serie="S5", tipo="contratto", descrizione="Bando di gara - Procedura aperta per servizi legali."), "contratti_pubblici"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Regolamento (UE) 2024/1689 del Parlamento europeo e del Consiglio, del 13 giugno 2024, che stabilisce regole armonizzate sull'intelligenza artificiale"), "ue_legislativi"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Direttiva (UE) 2024/1226 del Parlamento europeo e del Consiglio, del 24 aprile 2024, relativa alla definizione dei reati"), "ue_legislativi"),
    (_atto(serie="S2", tipo="altro", descrizione="Rettifica del regolamento (UE) 2024/573 del Parlamento europeo e del Consiglio, del 7 febbraio 2024, sui gas fluorurati"), "ue_legislativi"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Decisione di esecuzione (UE) 2025/1460 del Consiglio, del 15 luglio 2025, che proroga la protezione temporanea introdotta dalla decisione di esecuzione (UE) 2022/382"), "ue_materie"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Decisione di esecuzione (UE) 2026/1728 del Consiglio, recante modifica della decisione di esecuzione (UE) 2017/784, che autorizza la Repubblica italiana ad applicare una misura speciale di deroga in materia di imposta sul valore aggiunto"), "ue_materie"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Decisione di esecuzione (UE) 2022/81 del Consiglio, che autorizza la Repubblica di Lettonia ad applicare una misura di deroga in materia di imposta sul valore aggiunto"), "ue_tecnici"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Decisione del Comitato misto SEE n. 57/2026, del 6 febbraio 2026, che modifica l'allegato XXI (Statistiche) dell'accordo SEE"), "ue_tecnici"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Regolamento di esecuzione (UE) 2025/1183 della Commissione, recante iscrizione dell'indicazione geografica Spišský šipkový lekvar (DOP)"), "ue_tecnici"),
    (_atto(serie="S2", tipo="atto_ue", descrizione="Regolamento (UE) 2022/2339 della Commissione, che stabilisce la chiusura delle attivita' di pesca dell'aringa"), "ue_tecnici"),
    (_atto(serie="S3", tipo="legge_regionale", descrizione="Modifiche alla legge regionale 8 luglio 1999, n. 19 (Norme in materia edilizia)."), "regioni"),
    (_atto(serie="S3", tipo="atto_regionale", descrizione="Regolamento di attuazione della legge regionale 27 febbraio 2015, n. 21."), "regioni"),
    (_atto(serie="S3", tipo="legge_regionale", descrizione="Bilancio di previsione finanziario della Regione Lazio 2026-2028."), "regioni_contabili"),
    (_atto(serie="S3", tipo="legge_regionale", descrizione="Riconoscimento della legittimita' dei debiti fuori bilancio ai sensi dell'articolo 73 del decreto legislativo 23 giugno 2011, n. 118."), "regioni_contabili"),
]


@pytest.mark.parametrize("atto, categoria", CASI, ids=[f"{c}:{a['descrizione'][:40]}" for a, c in CASI])
def test_il_criterio_sugli_atti_reali(atto, categoria):
    esito = interesse.valuta(atto)
    assert esito.categoria == categoria, esito.regola
    assert esito.utile is interesse.CATEGORIE[categoria][1]
    assert esito.regola  # ogni decisione dice quale regola l'ha presa


def test_ogni_categoria_del_criterio_ha_un_caso_reale():
    assert {categoria for _atto_, categoria in CASI} == set(interesse.CATEGORIE)


def test_gli_accenti_scritti_con_l_apostrofo_non_cambiano_la_decisione():
    con_apostrofo = _atto(tipo="dm", emittente=MEF, descrizione="Modalita' di determinazione del saggio degli interessi legali.")
    con_accento = _atto(tipo="dm", emittente=MEF.title(), descrizione="Modalità di determinazione del saggio degli interessi legali.")
    assert interesse.valuta(con_apostrofo) == interesse.valuta(con_accento)
    assert interesse.normalizza("Sovranita' ALIMENTARE dell’Unione") == "sovranita alimentare dell unione"


# --- archivio: il testo si scarica solo per gli atti utili, gli altri restano e si nascondono ---

def _riga(ident: str, posizione: int, *, tipo: str, emittente: str, rubrica: str, intestazione: str, descrizione: str,
          data: str = "2026-11-09", numero: str = "261") -> dict:
    return {"id": "gu_" + ident * 24, "serie": "SG", "numero_gu": numero, "data_gu": data, "rubrica": rubrica,
            "emittente": emittente, "intestazione": intestazione, "tipo": tipo, "numero_atto": "", "data_atto": "",
            "descrizione": descrizione, "codice_redazionale": "", "pagina": "1", "posizione": posizione,
            "url": f"https://www.gazzettaufficiale.it/atto/{ident}", "url_sommario": SG.url_sommario(data, numero),
            "acquisito_il": "2026-11-26T10:00:00Z"}


ATTI = [
    _riga("a", 0, tipo="legge", emittente="", rubrica=NORMATIVI, intestazione="LEGGE 29 ottobre 2026, n. 201",
          descrizione="Modifica al codice in materia di protezione dei dati personali."),
    _riga("b", 1, tipo="dm", emittente=MEF, rubrica="DECRETI, DELIBERE E ORDINANZE MINISTERIALI", intestazione="DECRETO 9 novembre 2026",
          descrizione="Determinazione del saggio degli interessi legali."),
    _riga("c", 2, tipo="comunicato", emittente="AGENZIA ITALIANA DEL FARMACO", rubrica="ESTRATTI, SUNTI E COMUNICATI", intestazione="COMUNICATO",
          descrizione="Autorizzazione all'immissione in commercio del medicinale per uso umano «Tachifene»."),
    _riga("d", 3, tipo="dm", emittente=MIMIT, rubrica="DECRETI, DELIBERE E ORDINANZE MINISTERIALI", intestazione="DECRETO 3 novembre 2026",
          descrizione="Scioglimento della «Alfa societa' cooperativa», in Roma e nomina del commissario liquidatore."),
]


def _archivio(tmp_path: Path) -> ArchivioGazzetta:
    archivio = ArchivioGazzetta(tmp_path / "gu.sqlite")
    archivio.salva_fascicolo({"serie": "SG", "numero": "261", "data": "2026-11-09", "url_sommario": "u", "letto_il": "x"}, ATTI)
    return archivio


def _testo(archivio: ArchivioGazzetta, ident: str, testo: str) -> None:
    archivio.salva_testo("gu_" + ident * 24, testo=testo, intestazione="", sha256="0" * 64, url_testo="https://www.gazzettaufficiale.it/t",
                         articoli=1, letto_il="2026-11-26T10:00:00Z")


def test_il_testo_si_scarica_solo_per_gli_atti_utili(tmp_path, monkeypatch):
    archivio = _archivio(tmp_path)
    assert [a["id"][3] for a in archivio.atti_senza_testo()] == ["a", "b"]
    scaricati: list[str] = []

    def finto_testo(url, *, sessione):
        scaricati.append(url.rsplit("/", 1)[1])
        from types import SimpleNamespace

        return SimpleNamespace(testo="Art. 1. Testo.", intestazione="I", sha256="1" * 64, url_testo=url, articoli=1)

    monkeypatch.setattr(storico, "leggi_testo", finto_testo)
    esito = storico.recupera_testi(archivio, adesso=datetime(2026, 11, 26, tzinfo=timezone.utc),
                                   scadenza=time.monotonic() + 30, pausa=0, sessione_nuova=lambda: None)
    # Farmaco e cooperativa non si scaricano e non tengono occupato il recupero: finiti i due utili, è completo.
    assert scaricati == ["a", "b"] and esito == {"testi_nuovi": 2, "errori": 0, "completo": True}
    assert archivio.atti_senza_testo() == []
    assert archivio.cerca(Filtri(tutti=True))["totale"] == 4  # il sommario di tutti gli atti resta


def test_i_testi_non_utili_restano_ma_non_compaiono_nei_risultati_predefiniti(tmp_path):
    archivio = _archivio(tmp_path)
    _testo(archivio, "b", "Il saggio degli interessi legali è fissato al 2 per cento in ragione d'anno.")
    _testo(archivio, "c", "Il medicinale Tachifene è autorizzato; la ditta risponde per gli interessi dei pazienti.")

    predefinita = archivio.cerca(Filtri(q="interessi"))
    assert [a["id"][3] for a in predefinita["atti"]] == ["b"] and predefinita["nascosti"] == 1
    con_tutti = archivio.cerca(Filtri(q="interessi", tutti=True))
    assert {a["id"][3] for a in con_tutti["atti"]} == {"b", "c"} and con_tutti["nascosti"] == 0
    assert {a["id"][3]: a["interesse"] for a in con_tutti["atti"]} == {"b": 1, "c": 0}
    # Niente è stato cancellato: il testo del comunicato AIFA si legge ancora per identificativo.
    assert "Tachifene" in archivio.testo("gu_" + "c" * 24)["testo"]
    # Conteggi e suggerimenti degli enti seguono la stessa regola.
    elenco = archivio.cerca(Filtri())
    assert elenco["totale"] == 2 and elenco["nascosti"] == 2 and elenco["in_archivio"] == 4
    assert elenco["conteggi"]["tipo"] == {"legge": 1, "dm": 1}
    assert [nome for nome, _ in archivio.enti(Filtri())] == [MEF]
    assert "AGENZIA ITALIANA DEL FARMACO" in [nome for nome, _ in archivio.enti(Filtri(tutti=True))]
    cifre = archivio.interesse_in_cifre()
    assert (cifre["atti_utili"], cifre["atti_non_utili"], cifre["testi_utili"], cifre["testi_non_utili"]) == (2, 2, 1, 1)
    assert cifre["categorie"]["farmaci"] == {"utile": False, "atti": 1, "testi": 1}


def test_archivio_nato_prima_del_criterio_si_aggiorna_senza_perdere_dati(tmp_path):
    archivio = _archivio(tmp_path)
    _testo(archivio, "c", "Testo del comunicato sul medicinale.")
    with closing(sqlite3.connect(archivio.percorso)) as conn:  # com'era prima: nessuna colonna, nessuna versione
        conn.execute("DROP INDEX atti_interesse")
        conn.execute("ALTER TABLE atti DROP COLUMN interesse")
        conn.execute("ALTER TABLE atti DROP COLUMN interesse_categoria")
        conn.execute("DROP TABLE criterio")
        conn.commit()
    # In sola lettura (la pagina, prima che il lavoro pianificato sia passato): tutto visibile come prima, senza errori.
    vecchio = ArchivioGazzetta.in_lettura(archivio.percorso)
    assert vecchio.cerca(Filtri())["totale"] == 4 and vecchio.interesse_in_cifre()["disponibile"] is False

    aggiornato = ArchivioGazzetta(archivio.percorso)  # il lavoro pianificato apre in scrittura: colonna e ricalcolo
    assert aggiornato.cerca(Filtri())["totale"] == 2 and aggiornato.cerca(Filtri(tutti=True))["totale"] == 4
    assert "medicinale" in aggiornato.testo("gu_" + "c" * 24)["testo"]


def test_cambiando_versione_il_criterio_si_ricalcola_su_tutti_gli_atti(tmp_path, monkeypatch):
    archivio = _archivio(tmp_path)
    with closing(sqlite3.connect(archivio.percorso)) as conn:  # un valore sbagliato rimasto da un criterio precedente
        conn.execute("UPDATE atti SET interesse = 1, interesse_categoria = 'vecchia' WHERE id = ?", ("gu_" + "c" * 24,))
        conn.commit()
    assert ArchivioGazzetta(archivio.percorso).cerca(Filtri())["totale"] == 3  # stessa versione: nessun ricalcolo
    monkeypatch.setattr(interesse, "VERSIONE", interesse.VERSIONE + 1)
    assert ArchivioGazzetta(archivio.percorso).cerca(Filtri())["totale"] == 2


# --- pagina, API e Lex ---

def test_la_pagina_dice_quanti_testi_utili_ci_sono_e_nasconde_gli_altri(tmp_path):
    from flask import Flask, g

    from web.blueprints.api_v1_gazzetta import api_v1_gazzetta

    archivio = _archivio(tmp_path)
    _testo(archivio, "a", "Art. 1. Modifica al codice.")
    _testo(archivio, "c", "Testo del comunicato sul medicinale.")
    app = Flask(__name__)
    app.config.update(TESTING=True, GAZZETTA_UFFICIALE_DB=str(archivio.percorso))
    app.before_request(lambda: setattr(g, "utente_corrente", {"username": "avvocato"}))
    app.register_blueprint(api_v1_gazzetta)
    client = app.test_client()

    dati = client.get("/api/v1/ui/gazzetta-ufficiale").get_json()
    assert dati["total"] == 2 and all(voce["ofInterest"] for voce in dati["items"])
    assert dati["interest"]["available"] and not dati["interest"]["showAll"]
    assert (dati["interest"]["usefulTexts"], dati["interest"]["usefulActs"], dati["interest"]["otherTexts"]) == (1, 2, 1)
    assert dati["interest"]["hidden"] == 2 and dati["archive"]["total"] == 4
    assert dati["interest"]["criteria"]["included"] and dati["interest"]["criteria"]["excluded"]

    tutti = client.get("/api/v1/ui/gazzetta-ufficiale?tutti=1").get_json()
    assert tutti["total"] == 4 and tutti["interest"]["showAll"] and tutti["interest"]["hidden"] == 0
    fuori = {voce["authority"]: voce for voce in tutti["items"] if not voce["ofInterest"]}
    assert fuori["AGENZIA ITALIANA DEL FARMACO"]["interestLabel"].startswith("Farmaci")
    assert fuori["AGENZIA ITALIANA DEL FARMACO"]["hasText"]  # il testo già scaricato resta leggibile

    evidenza = client.get("/api/v1/ui/gazzetta-ufficiale/ultime").get_json()
    assert [voce["kindLabel"] for voce in evidenza["items"]] == ["Legge", "Decreto ministeriale (D.M.)"]

    cooperativa = client.get(f"/api/v1/ui/gazzetta-ufficiale/atti/{'gu_' + 'd' * 24}/testo").get_json()
    assert not cooperativa["available"] and "solo il sommario" in cooperativa["message"]
    assert cooperativa["item"]["ofInterest"] is False


def test_lex_non_riceve_gli_atti_non_di_interesse(tmp_path):
    from lex.retrieval import archivi_pubblici as ap

    archivio = _archivio(tmp_path)
    _testo(archivio, "c", "Il medicinale Tachifene è autorizzato all'immissione in commercio.")
    assert ap.cerca_gazzetta("medicinale Tachifene", percorso=archivio.percorso) == []
    trovati = ap.cerca_gazzetta("medicinale Tachifene", percorso=archivio.percorso, anche_non_di_interesse=True)
    assert [a["emittente"] for a in trovati] == ["AGENZIA ITALIANA DEL FARMACO"]
    assert [a["id"][3] for a in ap.cerca_gazzetta("interessi legali", percorso=archivio.percorso)] == ["b"]
