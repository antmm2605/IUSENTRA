"""Compatibilita' HTTP legacy dell'orchestratore Lex."""

from __future__ import annotations

import json
import os
import re
from io import BytesIO
from time import monotonic
from typing import Any

from flask import Response, current_app, request, send_file, stream_with_context

from .formatting.ui_payloads import (
    direct_answer_payload,
    followup_resolution_payload,
    routing_payload,
    social_context_payload,
)
from .http_bounded_bridge import apply_manual_free_web_context, build_bounded_http_payload
from .telemetry.audit import audit_trace

_TRUE_VALUES = {"1", "true", "vero", "yes", "si", "on", "enabled", "abilitato"}
_STUDIO_DATA_GUARD_BYPASS_INTENTS = {"cliente_anagrafica"}
_STUDIO_DATA_GUARD_BYPASS_TOPICS = {
    "agenda",
    "clienti",
    "documenti",
    "economico",
    "fascicoli",
    "fatture",
    "pec_firma",
    "preventivi",
    "scadenze",
    "soggetti",
    "udienze",
}


def clean_spaces(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _structured_operational_http_payload(*, user, studio, data, question, attachments):
    """Percorso consultivo prima di contesti estesi, cataloghi e modello AI."""
    from .http_template_bridge import template_http_payload

    template = template_http_payload(user=user, studio=studio, data=data, question=question, attachments=attachments)
    if template is not None:
        return template
    from .http_bounded_bridge import _manual_free_web_enabled
    from .operational_knowledge.integration import build_operational_http_payload
    from .operational_knowledge.query_router import OperationalQueryRouter

    if attachments or _manual_free_web_enabled(data):
        return None
    route = OperationalQueryRouter().route(question, metadata=data)
    labels = {
        'pec_query_page': ('pec', 'PEC dello studio'),
        'notification_query_page': ('notifiche', 'Notificazioni legali'),
        'deposit_query_page': ('pec', 'Ricevute di deposito'),
        'receipt_archive_query_page': ('pec', 'Ricevute archiviate'),
        'latest_normative_updates': ('aggiornamenti_legali', 'Aggiornamenti normativi'),
        'tariffario_overview': ('tariffario', 'Tariffario forense'),
    }
    if route is not None and route.intent == 'calendar_query_page':
        focus, label = ('scadenze', 'Scadenziario dello studio') if route.source_ids == ('scadenziario',) else ('agenda', 'Agenda dello studio')
    elif route is not None and route.intent == "template_lookup" and route.source_ids == ("template_atti",):
        focus, label = "template_atti", "Catalogo modelli di atto"
    elif route is not None and route.intent in labels:
        focus, label = labels[route.intent]
    else:
        return None
    return build_operational_http_payload(
        user=user, studio=studio, data=data,
        current_user_message=question, resolved_effective_question=question,
        studio_context={
            'effective_question': question, 'focus_topic': focus, 'focus_label': label,
            'request_profile': {'intent': 'comunicazioni_lookup', 'needs_internal_retrieval': True,
                                'needs_external_validation': False},
        },
    )


def _con_fascicolo_controllato(data: dict[str, Any]) -> dict[str, Any]:
    """Il ``fascicolo_id`` del client vale solo se l'utente può vedere il fascicolo (lex/fascicolo_accesso).

    Si sostituisce nella richiesta stessa, così nessun percorso a valle (harness, operativo, workflow) riceve
    l'identificativo di un fascicolo non accessibile."""
    from .fascicolo_accesso import fascicolo_accessibile

    richiesto = clean_spaces((data or {}).get("fascicolo_id"))
    if not richiesto:
        return data
    ammesso = fascicolo_accessibile(richiesto)
    if ammesso:
        return data
    return {**data, "fascicolo_id": "", "_fascicolo_negato": True}


def _harness_http_payload(question: str, *, attachments, data: dict[str, Any], precedente: str = ""):
    """Domande giuridiche (redazione, parere, termine, norma): harness di Lex prima di ogni percorso operativo."""
    from .http_bounded_bridge import _manual_free_web_enabled

    if attachments or _manual_free_web_enabled(data) or not clean_spaces(question):
        return None
    from .harness.http import payload_del_dizionario

    if certa := payload_del_dizionario(question):
        return certa
    from .consultazione_pratica import scheda_http_payload

    if scheda := scheda_http_payload(question, data):
        return scheda
    from .sdi_fatturazione import ricevute_sdi_da_abbinare_http_payload

    if ricevute_sdi := ricevute_sdi_da_abbinare_http_payload(question):
        return ricevute_sdi

    from .http_antiriciclaggio import antiriciclaggio_http_payload, scrivi_antiriciclaggio_http_payload

    if scrittura_verifica := scrivi_antiriciclaggio_http_payload(question):
        return scrittura_verifica

    if antiriciclaggio := antiriciclaggio_http_payload(question):
        return antiriciclaggio

    from .http_editor_libero import editor_libero_http_payload, riapri_bozza_editor_http_payload

    if bozza_editor := riapri_bozza_editor_http_payload(question):
        return bozza_editor

    if editor_libero := editor_libero_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return editor_libero

    from .http_gazzetta_ufficiale import dettaglio_gazzetta_http_payload, gazzetta_ufficiale_http_payload

    if dettaglio_gu := dettaglio_gazzetta_http_payload(question):
        return dettaglio_gu

    if gazzetta := gazzetta_ufficiale_http_payload(question):
        return gazzetta

    from .http_ricerca_prassi import ricerca_prassi_http_payload

    if prassi := ricerca_prassi_http_payload(question):
        return prassi

    from .http_indice_normativa import (
        articolo_normativo_http_payload, cerca_atto_normativo_http_payload, indice_normativa_http_payload,
        sentenze_articolo_normativo_http_payload,
    )

    if sentenze_articolo := sentenze_articolo_normativo_http_payload(question):
        return sentenze_articolo

    if atto_normativo := cerca_atto_normativo_http_payload(question):
        return atto_normativo

    if articolo := articolo_normativo_http_payload(question):
        return articolo

    if indice := indice_normativa_http_payload(question):
        return indice

    from .http_apprendimento_lex import apprendimento_lex_http_payload

    if apprendimento := apprendimento_lex_http_payload(question):
        return apprendimento

    from .http_lavori_automatici import (
        anteprima_lavoro_automatico_http_payload, decisione_proposta_automatica_http_payload, lavori_automatici_http_payload,
    )

    if anteprima := anteprima_lavoro_automatico_http_payload(question):
        return anteprima

    if decisione := decisione_proposta_automatica_http_payload(question):
        return decisione

    if lavori := lavori_automatici_http_payload(question):
        return lavori

    from .http_libreria_richieste import libreria_richieste_http_payload

    if libreria := libreria_richieste_http_payload(question):
        return libreria

    from .http_revisioni_guidate import (
        percorsi_guidati_http_payload, revisioni_guidate_http_payload, stato_passo_guidato_http_payload,
    )

    if stato_passo := stato_passo_guidato_http_payload(question):
        return stato_passo

    if percorsi := percorsi_guidati_http_payload(question):
        return percorsi

    if revisioni := revisioni_guidate_http_payload(question):
        return revisioni

    from .http_template_bridge import scheda_compilazione_http_payload

    if scheda := scheda_compilazione_http_payload(question):
        return scheda

    from .http_notifiche_studio import (
        centro_notifiche_http_payload, invia_promemoria_studio_http_payload, notifiche_studio_http_payload,
    )

    if centro_notifiche := centro_notifiche_http_payload(question):
        return centro_notifiche

    if invia_promemoria := invia_promemoria_studio_http_payload(question):
        return invia_promemoria

    if notifiche_studio := notifiche_studio_http_payload(question):
        return notifiche_studio

    from .http_canali_studio import canali_studio_http_payload, modifica_canali_studio_http_payload

    if modifica_canali := modifica_canali_studio_http_payload(question):
        return modifica_canali

    if canali_studio := canali_studio_http_payload(question):
        return canali_studio

    from .http_amministrazione import amministrazione_http_payload

    if amministrazione := amministrazione_http_payload(question):
        return amministrazione

    from .http_database_studio import database_studio_http_payload

    if database_studio := database_studio_http_payload(question):
        return database_studio

    from .http_importa_pratiche import importa_pratiche_http_payload, preparazione_pratiche_http_payload

    if preparazione_pratiche := preparazione_pratiche_http_payload(question):
        return preparazione_pratiche

    if importa_pratiche := importa_pratiche_http_payload(question):
        return importa_pratiche

    from .http_accettazione_preventivo_studio import accettazione_preventivo_studio_http_payload

    if accettazione_preventivo := accettazione_preventivo_studio_http_payload(question):
        return accettazione_preventivo

    from .http_firma_conferimento_studio import firma_conferimento_studio_http_payload

    if firma_conferimento := firma_conferimento_studio_http_payload(question):
        return firma_conferimento

    from .http_salva_conferimento import salva_conferimento_http_payload

    if conferimento := salva_conferimento_http_payload(question):
        return conferimento

    from .http_registra_incasso import registra_incasso_http_payload

    if incasso := registra_incasso_http_payload(question):
        return incasso

    from .http_operazioni_multiple_posta import operazioni_multiple_posta_http_payload

    if operazioni_posta := operazioni_multiple_posta_http_payload(question):
        return operazioni_posta

    from .http_svuota_cestino_posta import svuota_cestino_posta_http_payload

    if svuotamento_posta := svuota_cestino_posta_http_payload(question):
        return svuotamento_posta

    from .http_sincronizza_posta import sincronizza_posta_http_payload

    if sincronizzazione_posta := sincronizza_posta_http_payload(question):
        return sincronizzazione_posta

    from .http_pulizia_condivisioni import pulizia_condivisioni_http_payload

    if pulizia_condivisioni := pulizia_condivisioni_http_payload(question):
        return pulizia_condivisioni

    from .http_revoca_link_cartella import revoca_link_cartella_http_payload

    if revoca_link := revoca_link_cartella_http_payload(question):
        return revoca_link

    from .http_collaboratori_fascicolo import collaboratori_fascicolo_http_payload

    if collaboratori := collaboratori_fascicolo_http_payload(question):
        return collaboratori

    from .http_redazione_sito_studio import redazione_sito_studio_http_payload

    if redazione_sito := redazione_sito_studio_http_payload(question):
        return redazione_sito

    from .http_tema_sito_studio import tema_sito_studio_http_payload

    if tema_sito := tema_sito_studio_http_payload(question):
        return tema_sito

    from .http_controlli_sito_studio import controlli_sito_studio_http_payload

    if controlli_sito := controlli_sito_studio_http_payload(question):
        return controlli_sito

    from .http_ripristina_revisione_sito import ripristina_revisione_sito_http_payload

    if ripristino_sito := ripristina_revisione_sito_http_payload(question):
        return ripristino_sito

    from .http_revisioni_sito_studio import revisioni_sito_studio_http_payload

    if revisioni_sito := revisioni_sito_studio_http_payload(question):
        return revisioni_sito

    from .http_modifica_contenuti_sito import modifica_contenuti_sito_http_payload

    if modifica_contenuti := modifica_contenuti_sito_http_payload(question):
        return modifica_contenuti

    from .http_contenuti_sito_studio import contenuti_sito_studio_http_payload

    if contenuti_sito := contenuti_sito_studio_http_payload(question):
        return contenuti_sito

    from .http_collega_contatto_sito import collega_contatto_sito_http_payload

    if collega_contatto := collega_contatto_sito_http_payload(question):
        return collega_contatto

    from .http_gestione_prenotazioni_sito import gestione_prenotazioni_sito_http_payload

    if gestione_prenotazioni := gestione_prenotazioni_sito_http_payload(question):
        return gestione_prenotazioni

    from .http_richieste_sito_studio import richieste_sito_studio_http_payload

    if richieste_sito := richieste_sito_studio_http_payload(question):
        return richieste_sito

    from .http_panoramica import panoramica_http_payload

    if panoramica := panoramica_http_payload(question):
        return panoramica

    from .http_piano_giorno import (
        aggiornamento_piano_giorno_http_payload, arretrato_piano_giorno_http_payload, azione_piano_giorno_http_payload,
        dettaglio_piano_giorno_http_payload, piano_giorno_http_payload,
    )

    if arretrato_oggi := arretrato_piano_giorno_http_payload(question):
        return arretrato_oggi

    if aggiornamento_oggi := aggiornamento_piano_giorno_http_payload(question):
        return aggiornamento_oggi

    if dettaglio_oggi := dettaglio_piano_giorno_http_payload(question):
        return dettaglio_oggi

    if azione_oggi := azione_piano_giorno_http_payload(question):
        return azione_oggi

    if piano_giorno := piano_giorno_http_payload(question):
        return piano_giorno

    from .http_discordanze_studio import discordanze_studio_http_payload

    if discordanze := discordanze_studio_http_payload(question):
        return discordanze

    from .http_importa_recupero_crediti import importa_recupero_crediti_http_payload

    if importazione_crediti := importa_recupero_crediti_http_payload(question):
        return importazione_crediti

    from .http_recupero_crediti import recupero_crediti_http_payload

    if recupero_crediti := recupero_crediti_http_payload(question):
        return recupero_crediti

    from .http_priorita_studio import priorita_studio_http_payload

    if priorita_studio := priorita_studio_http_payload(question):
        return priorita_studio

    from .http_salva_verifica_notifiche import salva_verifica_notifiche_http_payload

    if dati_notifiche := salva_verifica_notifiche_http_payload(question):
        return dati_notifiche

    from .http_verifica_notifiche import catalogo_notifiche_http_payload, verifica_notifiche_http_payload

    if catalogo_notifiche := catalogo_notifiche_http_payload(question):
        return catalogo_notifiche

    if verifica_notifiche := verifica_notifiche_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return verifica_notifiche

    from .http_notifiche_legali import notifiche_legali_http_payload

    if notifiche := notifiche_legali_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return notifiche

    from .http_modifica_recapito import modifica_recapito_http_payload

    if modifica_recapito := modifica_recapito_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return modifica_recapito

    from .http_invia_messaggio_telefono import conferma_invio_telefono_http_payload

    if invio_telefono := conferma_invio_telefono_http_payload(question):
        return invio_telefono

    from .http_bozza_messaggio import bozza_messaggio_http_payload

    if bozza_messaggio := bozza_messaggio_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return bozza_messaggio

    from .http_cartelle_condivise import cartelle_condivise_http_payload

    if cartelle_condivise := cartelle_condivise_http_payload(question):
        return cartelle_condivise

    from .http_collaboratori import collaboratori_http_payload

    if collaboratori := collaboratori_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return collaboratori

    from .http_backup import backup_http_payload, crea_backup_http_payload, elimina_backup_http_payload, ripristina_backup_http_payload

    if eliminazione_backup := elimina_backup_http_payload(question):
        return eliminazione_backup

    if ripristino_backup := ripristina_backup_http_payload(question):
        return ripristino_backup

    if creazione_backup := crea_backup_http_payload(question):
        return creazione_backup

    if backup := backup_http_payload(question):
        return backup

    from .http_pianificazioni import (
        crea_pianificazione_http_payload, esecuzione_pianificata_http_payload, modelli_pianificazioni_http_payload,
        modifica_pianificazioni_http_payload, pianificazioni_http_payload, stato_operativo_pianificazioni_http_payload,
    )

    from .http_osservabilita import osservabilita_http_payload

    if osservabilita := osservabilita_http_payload(question):
        return osservabilita

    if stato_pianificazioni := stato_operativo_pianificazioni_http_payload(question):
        return stato_pianificazioni

    if creazione_pianificazione := crea_pianificazione_http_payload(question):
        return creazione_pianificazione

    if modelli_pianificazioni := modelli_pianificazioni_http_payload(question):
        return modelli_pianificazioni

    if esecuzione_pianificata := esecuzione_pianificata_http_payload(question):
        return esecuzione_pianificata

    if modifica_pianificazioni := modifica_pianificazioni_http_payload(question):
        return modifica_pianificazioni

    if pianificazioni := pianificazioni_http_payload(question):
        return pianificazioni

    from .http_preferenze_automazioni import preferenze_automazioni_http_payload

    if preferenze_automazioni := preferenze_automazioni_http_payload(question):
        return preferenze_automazioni

    from .http_configurazione_firma import (
        configurazione_firma_http_payload, modifica_configurazione_firma_http_payload, modifica_firma_personale_http_payload,
    )

    if modifica_firma_personale := modifica_firma_personale_http_payload(question):
        return modifica_firma_personale

    if modifica_firma := modifica_configurazione_firma_http_payload(question):
        return modifica_firma

    if configurazione_firma := configurazione_firma_http_payload(question):
        return configurazione_firma

    from .http_configurazione_posta import configurazione_posta_http_payload, modifica_configurazione_posta_http_payload

    if modifica_posta := modifica_configurazione_posta_http_payload(question):
        return modifica_posta

    if configurazione_posta := configurazione_posta_http_payload(question):
        return configurazione_posta

    from .http_riallinea_proforme import riallinea_proforme_http_payload

    if riallineamento_proforme := riallinea_proforme_http_payload(question):
        return riallineamento_proforme

    from .http_impostazioni_fatturazione import impostazioni_fatturazione_http_payload, modifica_fatturazione_http_payload

    if modifica_fatturazione := modifica_fatturazione_http_payload(question):
        return modifica_fatturazione

    if impostazioni_fatturazione := impostazioni_fatturazione_http_payload(question):
        return impostazioni_fatturazione

    from .http_regole_studio import (
        bozze_passaggi_http_payload, correggi_passaggio_http_payload, modifica_regole_studio_http_payload,
        modifica_testo_bozza_passi_http_payload,
        passaggi_fascicolo_http_payload, regole_studio_http_payload,
    )

    if correzione := correggi_passaggio_http_payload(question):
        return correzione

    if modifica_bozza_passi := modifica_testo_bozza_passi_http_payload(question):
        return modifica_bozza_passi

    if bozze_passaggi := bozze_passaggi_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return bozze_passaggi

    if passaggi := passaggi_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return passaggi

    if modifica_regola := modifica_regole_studio_http_payload(question):
        return modifica_regola

    if regole_studio := regole_studio_http_payload(question):
        return regole_studio

    from .http_dati_studio import dati_studio_http_payload, modifica_dati_studio_http_payload, organizzazione_studio_http_payload

    if organizzazione := organizzazione_studio_http_payload(question):
        return organizzazione

    if modifica_studio := modifica_dati_studio_http_payload(question):
        return modifica_studio

    if dati_studio := dati_studio_http_payload(question):
        return dati_studio

    from .http_modifica_permessi_studio import modifica_permessi_studio_http_payload

    if modifica_permessi := modifica_permessi_studio_http_payload(question):
        return modifica_permessi

    from .http_incarichi_crm import incarichi_crm_http_payload

    if incarichi_crm := incarichi_crm_http_payload(question):
        return incarichi_crm

    from .http_contratti_studio import contratti_studio_http_payload

    if contratti := contratti_studio_http_payload(question):
        return contratti

    from .http_statistiche_studio import statistiche_studio_http_payload

    if statistiche := statistiche_studio_http_payload(question):
        return statistiche

    from .http_utenti_studio import (
        modifica_account_utente_http_payload, prepara_nuovo_utente_http_payload, utenti_studio_http_payload,
    )

    if nuovo_utente := prepara_nuovo_utente_http_payload(question):
        return nuovo_utente

    if modifica_account := modifica_account_utente_http_payload(question):
        return modifica_account

    if utenti := utenti_studio_http_payload(question):
        return utenti

    from .http_registro_trattamenti import registro_trattamenti_http_payload

    if registro_privacy := registro_trattamenti_http_payload(question):
        return registro_privacy

    from .http_registro_attivita import registro_attivita_http_payload

    if registro_studio := registro_attivita_http_payload(question):
        return registro_studio

    from .http_audit_fascicolo import audit_fascicolo_http_payload

    if audit := audit_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return audit

    from .http_soggetti_parti import soggetti_parti_http_payload

    if soggetti := soggetti_parti_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return soggetti

    from .http_anagrafica_cliente import elenco_clienti_http_payload, esporta_clienti_http_payload

    if esportazione_clienti := esporta_clienti_http_payload(question):
        return esportazione_clienti

    if elenco_clienti := elenco_clienti_http_payload(question):
        return elenco_clienti

    from .http_strumenti_legali import scadenza_strumenti_legali_http_payload, strumenti_legali_http_payload

    if scadenza_strumento := scadenza_strumenti_legali_http_payload(question):
        return scadenza_strumento

    if strumenti := strumenti_legali_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return strumenti

    from .http_elenco_fascicoli import elenco_fascicoli_http_payload, esporta_fascicoli_http_payload

    if esportazione_fascicoli := esporta_fascicoli_http_payload(question):
        return esportazione_fascicoli

    if elenco_fascicoli := elenco_fascicoli_http_payload(question):
        return elenco_fascicoli

    from .http_modifica_dati_fascicolo import modifica_dati_fascicolo_http_payload

    if modifica_dati := modifica_dati_fascicolo_http_payload(question):
        return modifica_dati

    from .http_controlli_conformita_fascicolo import controlli_conformita_fascicolo_http_payload

    if controlli_conformita := controlli_conformita_fascicolo_http_payload(question):
        return controlli_conformita

    from .http_archivio_fascicolo_confermato import archivio_fascicolo_confermato_http_payload

    if archivio_confermato := archivio_fascicolo_confermato_http_payload(question):
        return archivio_confermato

    from .http_archivio_fascicolo import archivio_fascicolo_http_payload

    if archivio_fascicolo := archivio_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return archivio_fascicolo

    from .http_modifica_note_fascicolo import modifica_note_fascicolo_http_payload

    if modifica_note := modifica_note_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return modifica_note

    from .http_quadro_fascicolo import quadro_fascicolo_http_payload

    if quadro := quadro_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return quadro

    from .http_profilo_fascicolo import profilo_fascicolo_http_payload

    if profilo := profilo_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return profilo

    from .http_salva_procura import bozze_atti_http_payload, salva_procura_http_payload

    if bozze_atti := bozze_atti_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return bozze_atti

    if salvataggio_procura := salva_procura_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return salvataggio_procura

    from .http_registro_cancelleria import (
        aggiorna_registro_http_payload, registro_cancelleria_http_payload, verifica_registro_http_payload,
        verifica_sentenza_corrente_http_payload,
    )

    if verifica_sentenza := verifica_sentenza_corrente_http_payload(
        question, data.get("riferimento_sentenza"), precedente,
    ):
        return verifica_sentenza

    if verifica_registro := verifica_registro_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return verifica_registro

    if aggiornamento_registro := aggiorna_registro_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return aggiornamento_registro

    if registro := registro_cancelleria_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return registro

    from .http_nuova_attivita import nuova_attivita_http_payload

    if attivita := nuova_attivita_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return attivita

    from .http_storico_messaggi import storico_messaggi_http_payload

    if storico_messaggi := storico_messaggi_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return storico_messaggi

    from .http_eml_archiviato import eml_archiviato_http_payload

    if eml := eml_archiviato_http_payload(question):
        return eml

    from .http_ricerca_email import ricerca_email_http_payload

    if ricerca_email := ricerca_email_http_payload(question):
        return ricerca_email

    from .http_lettura_email import lettura_email_http_payload

    if email := lettura_email_http_payload(question):
        return email

    from .http_comunicazioni_fascicolo import comunicazioni_fascicolo_http_payload

    if comunicazioni := comunicazioni_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return comunicazioni

    from .http_cronologia_fascicolo import cronologia_fascicolo_http_payload

    if cronologia := cronologia_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return cronologia

    from .http_questionari_portale_cliente import questionari_portale_cliente_http_payload

    if questionari_portale := questionari_portale_cliente_http_payload(question):
        return questionari_portale

    from .http_privacy_portale_cliente import privacy_portale_cliente_http_payload

    if privacy_portale := privacy_portale_cliente_http_payload(question):
        return privacy_portale

    from .http_firme_portale_cliente import firme_portale_cliente_http_payload

    if firme_portale := firme_portale_cliente_http_payload(question):
        return firme_portale

    from .http_riepiloghi_portale_cliente import riepiloghi_portale_cliente_http_payload

    if riepiloghi_portale := riepiloghi_portale_cliente_http_payload(question):
        return riepiloghi_portale

    from .http_impostazioni_portale_cliente import impostazioni_portale_cliente_http_payload

    if impostazioni_portale := impostazioni_portale_cliente_http_payload(question):
        return impostazioni_portale

    from .http_appuntamenti_portale_cliente import appuntamenti_portale_cliente_http_payload

    if appuntamenti_portale := appuntamenti_portale_cliente_http_payload(question):
        return appuntamenti_portale

    from .http_conversazione_portale_cliente import conversazione_portale_cliente_http_payload

    if conversazione_portale := conversazione_portale_cliente_http_payload(question):
        return conversazione_portale

    from .http_revisione_documento_portale import revisione_documento_portale_http_payload

    if revisione_portale := revisione_documento_portale_http_payload(question):
        return revisione_portale

    from .http_documenti_portale_cliente import documenti_portale_cliente_http_payload

    if documenti_portale := documenti_portale_cliente_http_payload(question):
        return documenti_portale

    from .http_inventario_documenti import inventario_documenti_http_payload

    if inventario := inventario_documenti_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return inventario

    from .http_classificazione_deposito import classificazione_deposito_http_payload

    if classificazione := classificazione_deposito_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return classificazione

    from .http_pacchetto_deposito import pacchetto_deposito_http_payload

    if pacchetto := pacchetto_deposito_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return pacchetto

    from .http_pdp_accesso import accesso_pdp_http_payload

    if accesso_pdp := accesso_pdp_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return accesso_pdp

    from .http_cestino_documenti import cestino_documenti_http_payload

    if cestino := cestino_documenti_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return cestino

    from .http_rigenera_link_calendario import rigenera_link_calendario_http_payload

    if rigenerazione_link := rigenera_link_calendario_http_payload(question):
        return rigenerazione_link

    from .http_scollega_calendario import scollega_calendario_http_payload

    if disconnessione_calendario := scollega_calendario_http_payload(question):
        return disconnessione_calendario

    from .http_collega_calendario import collega_calendario_http_payload

    if collega_calendario := collega_calendario_http_payload(question):
        return collega_calendario

    from .http_risolvi_conflitto_calendario import risolvi_conflitto_calendario_http_payload

    if conflitto_calendario := risolvi_conflitto_calendario_http_payload(question):
        return conflitto_calendario

    from .http_sincronizza_calendario import sincronizza_calendario_http_payload

    if sincronizzazione_calendario := sincronizza_calendario_http_payload(question):
        return sincronizzazione_calendario

    from .http_stato_calendario import stato_calendario_http_payload

    if stato_calendario := stato_calendario_http_payload(question):
        return stato_calendario

    from .http_profili_calendario import profili_calendario_http_payload

    if profili := profili_calendario_http_payload(question):
        return profili

    from .http_scadenze import esporta_scadenze_filtrate_http_payload

    if scadenze_filtrate := esporta_scadenze_filtrate_http_payload(question):
        return scadenze_filtrate

    from .http_export_calendario import export_calendario_http_payload, stampa_agenda_http_payload

    if stampa_agenda := stampa_agenda_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return stampa_agenda

    if calendario := export_calendario_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return calendario

    from .http_export_elenchi import export_elenchi_http_payload

    if esportazione := export_elenchi_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return esportazione

    from .http_zip_cartella_cliente import zip_cartella_cliente_http_payload

    if zip_cartella := zip_cartella_cliente_http_payload(question):
        return zip_cartella

    from .http_pdf_fascicolo_cliente import pdf_fascicolo_cliente_http_payload

    if pdf_fascicolo := pdf_fascicolo_cliente_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return pdf_fascicolo

    from .http_acquisizione_dispositivo import acquisizione_dispositivo_http_payload

    if acquisizione := acquisizione_dispositivo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return acquisizione

    from .http_impronta_documenti import impronta_documenti_http_payload

    if impronta_documenti := impronta_documenti_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return impronta_documenti

    from .http_riconoscimento_testo import riconoscimento_testo_http_payload

    if riconoscimento := riconoscimento_testo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return riconoscimento

    from .http_rotazione_documento import rotazione_documento_http_payload

    if rotazione := rotazione_documento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return rotazione

    from .http_note_avvocato import note_avvocato_http_payload

    if note_avvocato := note_avvocato_http_payload(
            question, "voce" if "colloquio" in str(data.get("page_context") or "") else "chat"):
        return note_avvocato

    from .http_correggi_documento import correggi_documento_http_payload

    if correzione_documento := correggi_documento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return correzione_documento

    from .http_metadati_documento import metadati_documento_http_payload

    if metadati := metadati_documento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return metadati

    from .http_rinomina_documento import rinomina_documento_http_payload

    if rinomina := rinomina_documento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return rinomina

    from .http_versioni_documento import versioni_documento_http_payload

    if versioni := versioni_documento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return versioni

    from .http_pdfa_fascicolo import pdfa_fascicolo_http_payload

    if pdfa := pdfa_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return pdfa

    from .http_attestazione_conformita import attestazione_conformita_http_payload

    if attestazione := attestazione_conformita_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return attestazione

    from .http_verifica_firma import verifica_firma_http_payload

    if verifica_firma := verifica_firma_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return verifica_firma

    from .http_local_signer import local_signer_http_payload

    if firma := local_signer_http_payload(question):
        return firma

    from .http_importa_ricevuta_regia import importa_ricevuta_regia_http_payload

    if ricevuta_regia := importa_ricevuta_regia_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return ricevuta_regia

    from .http_prepara_deposito_regia import prepara_deposito_regia_http_payload

    if preparazione := prepara_deposito_regia_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return preparazione

    from .http_depositi_regia import depositi_regia_http_payload

    if depositi_regia := depositi_regia_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return depositi_regia

    from .http_documenti_regia import documenti_regia_http_payload

    if documenti_regia := documenti_regia_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return documenti_regia

    from .http_profilo_regia import profilo_regia_http_payload

    if profilo_regia := profilo_regia_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return profilo_regia

    from .http_checklist_deposito import checklist_deposito_http_payload

    if checklist := checklist_deposito_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return checklist

    from .http_operazioni_uffici import operazioni_uffici_http_payload

    if operazioni_uffici := operazioni_uffici_http_payload(question):
        return operazioni_uffici

    from .http_uffici_giudiziari import uffici_giudiziari_http_payload

    if uffici := uffici_giudiziari_http_payload(question):
        return uffici

    from .http_catalogo_telematico import catalogo_telematico_http_payload

    if catalogo_telematico := catalogo_telematico_http_payload(question):
        return catalogo_telematico

    from .http_centro_telematico import centro_telematico_http_payload

    if centro_telematico := centro_telematico_http_payload(question):
        return centro_telematico

    from .http_panoramica_pdp import panoramica_pdp_http_payload
    from .http_panoramica_pat_ptt import panoramica_pat_ptt_http_payload

    if panoramica_pdp := panoramica_pdp_http_payload(question):
        return panoramica_pdp
    if panoramica_pat_ptt := panoramica_pat_ptt_http_payload(question):
        return panoramica_pat_ptt

    from .http_acquisizione_assistita import acquisizione_assistita_http_payload

    if acquisizione := acquisizione_assistita_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return acquisizione

    from .http_depositi_portale import depositi_portale_http_payload

    if portale := depositi_portale_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return portale

    from .http_ptt import ptt_http_payload

    if ptt := ptt_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return ptt

    from .http_depositi import buste_polisweb_http_payload, depositi_http_payload

    if buste := buste_polisweb_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return buste

    if depositi := depositi_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return depositi

    from .http_conto_economico import conto_economico_http_payload

    if conto := conto_economico_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return conto

    from .http_parcella_timesheet import parcella_timesheet_http_payload

    if parcella_timesheet := parcella_timesheet_http_payload(question):
        return parcella_timesheet

    from .http_nuova_parcella import nuova_parcella_http_payload

    if nuova_parcella := nuova_parcella_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return nuova_parcella

    from .http_parcella import parcella_http_payload

    if parcella := parcella_http_payload(question):
        return parcella

    from .http_compensi_forensi import compensi_forensi_http_payload

    if compensi := compensi_forensi_http_payload(question):
        return compensi

    from .http_tariffario import tariffario_http_payload

    if tariffario := tariffario_http_payload(question):
        return tariffario

    from .http_preventivo import nuovo_preventivo_http_payload, preventivo_http_payload

    if nuovo_preventivo := nuovo_preventivo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return nuovo_preventivo

    if preventivo := preventivo_http_payload(question):
        return preventivo

    from .http_mediazione_fascicolo import mediazione_fascicolo_http_payload

    if mediazione := mediazione_fascicolo_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return mediazione

    from .http_incarichi_ctu import incarichi_ctu_http_payload

    if incarichi_ctu := incarichi_ctu_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return incarichi_ctu

    from .http_richieste_documenti_portale import richieste_documenti_portale_http_payload

    if richieste_documenti_portale := richieste_documenti_portale_http_payload(question):
        return richieste_documenti_portale

    from .http_inviti_portale_cliente import inviti_portale_cliente_http_payload

    if inviti_portale := inviti_portale_cliente_http_payload(question):
        return inviti_portale

    from .http_note_faldone import note_faldone_http_payload

    if note_faldone := note_faldone_http_payload(question):
        return note_faldone

    from .http_procedimenti_cliente import procedimenti_cliente_http_payload

    if procedimenti_cliente := procedimenti_cliente_http_payload(question):
        return procedimenti_cliente

    from .http_elimina_cliente import elimina_cliente_http_payload

    if elimina_cliente := elimina_cliente_http_payload(question):
        return elimina_cliente

    from .http_consenso_cliente import consenso_cliente_http_payload

    if consenso := consenso_cliente_http_payload(question):
        return consenso

    from .http_modifica_cliente import modifica_cliente_http_payload

    if modifica_cliente := modifica_cliente_http_payload(question):
        return modifica_cliente

    from .http_crea_cliente import crea_cliente_http_payload

    if nuovo_cliente := crea_cliente_http_payload(question):
        return nuovo_cliente

    from .http_crea_soggetto import crea_soggetto_http_payload

    if nuovo_soggetto := crea_soggetto_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return nuovo_soggetto

    from .http_elimina_soggetti import elimina_soggetti_http_payload

    if elimina_soggetti := elimina_soggetti_http_payload(question):
        return elimina_soggetti

    from .http_elimina_soggetto import elimina_soggetto_http_payload

    if elimina_soggetto := elimina_soggetto_http_payload(question):
        return elimina_soggetto

    from .http_modifica_soggetto import modifica_soggetto_http_payload

    if modifica_soggetto := modifica_soggetto_http_payload(question):
        return modifica_soggetto

    from .bozza_atto_runtime import conferma_salvataggio_http_payload, narrativa_http_payload

    if salvataggio_bozza := conferma_salvataggio_http_payload(question):
        return salvataggio_bozza

    if narrativa_bozza := narrativa_http_payload(question):
        return narrativa_bozza

    from .http_elenco_soggetti import elenco_soggetti_http_payload

    if elenco_soggetti := elenco_soggetti_http_payload(question):
        return elenco_soggetti

    from .http_verbale_udienza import verbale_udienza_http_payload

    if verbale := verbale_udienza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return verbale

    from .http_avvia_udienza import avvia_udienza_http_payload

    if preparazione := avvia_udienza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return preparazione

    from .http_passi_udienza import elenco_preparazioni_udienza_http_payload, passi_udienza_http_payload

    if elenco_udienze := elenco_preparazioni_udienza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return elenco_udienze

    if passi_udienza := passi_udienza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return passi_udienza

    from .http_esito_udienza import esito_udienza_http_payload

    if esito_udienza := esito_udienza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return esito_udienza

    from .http_udienze_scadenze import udienze_scadenze_http_payload

    if udienze := udienze_scadenze_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return udienze

    from .http_proposte_scadenza import decidi_proposta_scadenza_http_payload, proposte_scadenza_http_payload

    if decisione_scadenza := decidi_proposta_scadenza_http_payload(question):
        return decisione_scadenza

    if proposte := proposte_scadenza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return proposte

    from .http_crea_appuntamento import crea_appuntamento_http_payload

    if nuovo_appuntamento := crea_appuntamento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return nuovo_appuntamento

    from .http_sposta_appuntamento import gestisci_appuntamento_http_payload

    if appuntamento := gestisci_appuntamento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return appuntamento

    from .http_crea_scadenza import calcola_scadenza_http_payload, crea_scadenza_http_payload

    if calcolo := calcola_scadenza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return calcolo

    if creazione := crea_scadenza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return creazione

    from .http_completa_scadenze import completa_scadenze_http_payload

    if completamenti := completa_scadenze_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return completamenti

    from .http_completa_scadenza import completa_scadenza_http_payload

    if completamento := completa_scadenza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return completamento

    from .http_modelli_termini import modelli_termini_http_payload

    if modelli_termini := modelli_termini_http_payload(question):
        return modelli_termini

    from .http_scadenze_pdf import scadenze_pdf_http_payload

    if scadenze_pdf := scadenze_pdf_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return scadenze_pdf

    from .http_scadenze import dettaglio_scadenza_http_payload, scadenze_http_payload

    if dettaglio := dettaglio_scadenza_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return dettaglio

    if scadenze := scadenze_http_payload(question):
        return scadenze

    from .http_lavorazione_agenda import lavorazione_agenda_http_payload

    if lavorazione := lavorazione_agenda_http_payload(question):
        return lavorazione

    from .http_appuntamenti import appuntamenti_http_payload, dettaglio_appuntamento_http_payload

    if dettaglio_appuntamento := dettaglio_appuntamento_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return dettaglio_appuntamento

    if appuntamenti := appuntamenti_http_payload(question):
        return appuntamenti

    from .http_movimento_prima_nota import movimento_prima_nota_http_payload

    if movimento_prima_nota := movimento_prima_nota_http_payload(question):
        return movimento_prima_nota

    from .http_riepilogo_prima_nota import riepilogo_prima_nota_http_payload

    if riepilogo_prima_nota := riepilogo_prima_nota_http_payload(question):
        return riepilogo_prima_nota

    from .http_riconciliazione_bancaria import riconciliazione_bancaria_http_payload

    if riconciliazione_bancaria := riconciliazione_bancaria_http_payload(question):
        return riconciliazione_bancaria

    from .http_riconcilia_parcelle import riconcilia_parcelle_http_payload

    if riconciliazione := riconcilia_parcelle_http_payload(question):
        return riconciliazione

    from .http_numerazione_fatture import numerazione_fatture_http_payload

    if numerazione_fatture := numerazione_fatture_http_payload(question):
        return numerazione_fatture

    from .http_link_pagamento import link_pagamento_http_payload

    if link_pagamento := link_pagamento_http_payload(question):
        return link_pagamento

    from .http_crediti_aperti import crediti_aperti_http_payload

    if crediti_aperti := crediti_aperti_http_payload(question):
        return crediti_aperti

    from .http_elenco_fatture import elenco_fatture_http_payload

    if elenco_fatture := elenco_fatture_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return elenco_fatture

    from .http_prima_nota import prima_nota_http_payload

    if registro_prima_nota := prima_nota_http_payload(question):
        return registro_prima_nota

    from .http_timer_timesheet import timer_timesheet_http_payload

    if timer := timer_timesheet_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return timer

    from .http_proposte_timesheet import proposte_timesheet_http_payload

    if proposte_timesheet := proposte_timesheet_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return proposte_timesheet

    from .http_stato_timesheet import stato_timesheet_http_payload

    if stato_timesheet := stato_timesheet_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return stato_timesheet

    from .http_ore_lavorate import ore_lavorate_http_payload, registra_ore_lavorate_http_payload

    if registrazione := registra_ore_lavorate_http_payload(question, clean_spaces(data.get("fascicolo_id"))):
        return registrazione

    if timesheet := ore_lavorate_http_payload(question):
        return timesheet

    from .http_nuovo_fascicolo import nuovo_fascicolo_http_payload

    if apertura := nuovo_fascicolo_http_payload(question):
        return apertura

    from .http_sentenza_cliente import (
        chiarisci_rg_sentenza, elenco_sentenze_fascicolo_http_payload, riferimento_elenco_sentenze_allegate,
        riferimento_sentenza_cliente, riferimento_sentenza_pec_selezionata,
        riferimento_sentenza_fascicolo, riferimento_sentenza_selezionata,
        richiesta_download_sentenza, richiesta_pagina_sentenza, richiesta_seguito_sentenza, richiesta_sezione_sentenza,
        richiesta_sentenza_del_fascicolo, richiesta_sentenze_allegate,
        sentenza_cliente_http_payload,
    )

    if chiarimento_rg := chiarisci_rg_sentenza(question):
        return chiarimento_rg

    if elenco_sentenza := elenco_sentenze_fascicolo_http_payload(question):
        return elenco_sentenza

    riferimento_pdf = ""
    memoria_pdf = data.get("riferimento_sentenza")
    if isinstance(memoria_pdf, str) and len(memoria_pdf) <= 300:
        candidato = f"Mostra la {memoria_pdf}"
        documento_memorizzato = riferimento_sentenza_selezionata(candidato)
        allegato_memorizzato = riferimento_sentenza_pec_selezionata(candidato)
        if (documento_memorizzato and documento_memorizzato[3]) or allegato_memorizzato:
            riferimento_pdf = candidato
            if seguito := richiesta_seguito_sentenza(question):
                sintesi, sezione = seguito
                if allegato_memorizzato:
                    id_fascicolo, impronta, _ = allegato_memorizzato
                    return sentenza_cliente_http_payload(
                        question, fascicolo_id=id_fascicolo, impronta_allegato=impronta, sintesi=sintesi, sezione=sezione,
                    )
                id_fascicolo, id_documento, _, impronta = documento_memorizzato
                return sentenza_cliente_http_payload(
                    question, fascicolo_id=id_fascicolo, documento_id=id_documento,
                    impronta_documento=impronta, sintesi=sintesi, sezione=sezione,
                )

    if elenco_allegati := riferimento_elenco_sentenze_allegate(question):
        fascicolo_allegati, pagina_elenco = elenco_allegati
        return sentenza_cliente_http_payload(
            question, fascicolo_id=fascicolo_allegati, solo_allegati=True, pagina_elenco=pagina_elenco,
        )

    if allegato_selezionato := riferimento_sentenza_pec_selezionata(question, precedente):
        id_fascicolo, impronta, sintesi = allegato_selezionato
        return sentenza_cliente_http_payload(
            question, fascicolo_id=id_fascicolo, impronta_allegato=impronta, sintesi=sintesi,
        )

    if sentenza_selezionata := riferimento_sentenza_selezionata(question, precedente):
        id_fascicolo, id_documento, sintesi, impronta = sentenza_selezionata
        return sentenza_cliente_http_payload(
            question, fascicolo_id=id_fascicolo, documento_id=id_documento, sintesi=sintesi, impronta_documento=impronta,
        )

    if richiesta_fascicolo := riferimento_sentenza_fascicolo(question, precedente):
        riferimento, sintesi, solo_allegati = richiesta_fascicolo
        return sentenza_cliente_http_payload(
            question, riferimento_fascicolo=riferimento, sintesi=sintesi, solo_allegati=solo_allegati,
        )

    fascicolo_sentenza = clean_spaces(data.get("fascicolo_id"))
    fascicolo_negato = bool(data.get("_fascicolo_negato"))
    if richiesta_sentenza_del_fascicolo(question, solo_esplicita=True):
        if not (fascicolo_sentenza or fascicolo_negato):
            from .formatting.ui_payloads import direct_answer_payload

            return direct_answer_payload(
                question, "Apri il fascicolo IUSENTRA e ripeti la richiesta.", query_type="sentenza_cliente",
            )
        return sentenza_cliente_http_payload(
            question, fascicolo_id=fascicolo_sentenza, fascicolo_negato=fascicolo_negato,
        )

    messaggi_sentenza = [
        clean_spaces(m["content"]) for m in (data.get("messages") or [])[-12:]
        if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)
    ]
    if messaggi_sentenza and messaggi_sentenza[-1] == clean_spaces(question):
        messaggi_sentenza.pop()
    anteprecedente = messaggi_sentenza[-2] if len(messaggi_sentenza) >= 2 and messaggi_sentenza[-1] == clean_spaces(precedente) else ""
    apri_pagina = richiesta_pagina_sentenza(question)
    pagina_precedente = richiesta_pagina_sentenza(precedente)
    seguito_pagina = richiesta_seguito_sentenza(question) if pagina_precedente else None
    if apri_pagina or seguito_pagina:
        pagina, riferimento = apri_pagina if apri_pagina else (0, pagina_precedente[1])
        riferimento = riferimento or riferimento_pdf
        sintesi, sezione = seguito_pagina or (False, "")
        opzioni_sentenza = {
            "pagina_richiesta": pagina,
            "sintesi": sintesi,
            "sezione": sezione,
            "scarica": bool(seguito_pagina and richiesta_download_sentenza(question)),
        }
        domanda_sentenza = riferimento or precedente
        domanda_anteriore = "" if riferimento else anteprecedente
        if not riferimento and richiesta_pagina_sentenza(domanda_sentenza):
            for indice in range(len(messaggi_sentenza) - 1, -1, -1):
                messaggio = messaggi_sentenza[indice]
                pagina_precedente = richiesta_pagina_sentenza(messaggio)
                if pagina_precedente and not pagina_precedente[1]:
                    continue
                domanda_sentenza = pagina_precedente[1] if pagina_precedente else messaggio
                domanda_anteriore = messaggi_sentenza[indice - 1] if indice and not pagina_precedente else ""
                break
        if selezionata := riferimento_sentenza_selezionata(domanda_sentenza, domanda_anteriore):
            id_fascicolo, id_documento, _, impronta = selezionata
            return sentenza_cliente_http_payload(
                question, fascicolo_id=id_fascicolo, documento_id=id_documento,
                impronta_documento=impronta, **opzioni_sentenza,
            )
        if allegata := riferimento_sentenza_pec_selezionata(domanda_sentenza, domanda_anteriore):
            id_fascicolo, impronta, _ = allegata
            return sentenza_cliente_http_payload(
                question, fascicolo_id=id_fascicolo, impronta_allegato=impronta, **opzioni_sentenza,
            )
        if pratica := riferimento_sentenza_fascicolo(domanda_sentenza, domanda_anteriore):
            riferimento_pratica, _, solo_allegati = pratica
            return sentenza_cliente_http_payload(
                question, riferimento_fascicolo=riferimento_pratica, solo_allegati=solo_allegati, **opzioni_sentenza,
            )
        if identificata := riferimento_sentenza_cliente(domanda_sentenza, domanda_anteriore):
            nome, numero, anno, _, ufficio, registro, subprocedimento = identificata
            return sentenza_cliente_http_payload(
                question, nome, numero, anno, ufficio=ufficio, registro=registro, subprocedimento=subprocedimento,
                solo_allegati=richiesta_sentenze_allegate(domanda_sentenza, domanda_anteriore), **opzioni_sentenza,
            )
        from .formatting.ui_payloads import direct_answer_payload

        return direct_answer_payload(
            question, "Indica la sentenza con cliente, R.G. e ufficio giudiziario, oppure con ID documento e fascicolo.",
            query_type="sentenza_cliente",
        )

    if richiesta_sentenza := riferimento_sentenza_cliente(question, precedente, anteprecedente):
        return sentenza_cliente_http_payload(
            question, *richiesta_sentenza,
            solo_allegati=richiesta_sentenze_allegate(question, precedente, anteprecedente),
            sezione=richiesta_sezione_sentenza(question, precedente),
            scarica=richiesta_download_sentenza(question, precedente),
        )
    if (fascicolo_sentenza or fascicolo_negato) and richiesta_sentenza_del_fascicolo(question, precedente):
        return sentenza_cliente_http_payload(
            question, fascicolo_id=fascicolo_sentenza, fascicolo_negato=fascicolo_negato,
        )

    from .http_ricerca_studio import (
        aggiorna_ricerca_studio_http_payload, ricerca_studio_http_payload, stato_indice_ricerca_http_payload,
    )

    if stato_indice := stato_indice_ricerca_http_payload(question):
        return stato_indice

    if aggiornamento_ricerca := aggiorna_ricerca_studio_http_payload(question):
        return aggiornamento_ricerca

    if ricerca_studio := ricerca_studio_http_payload(question):
        return ricerca_studio

    from .http_archivia_pec import (
        acquisizione_pec_http_payload, allegati_mancanti_pec_http_payload, archivia_pec_http_payload,
        fascicoli_pec_http_payload, rapporto_pec_http_payload,
        riesame_pec_http_payload, scadenze_pec_http_payload,
    )

    if acquisizione_pec := acquisizione_pec_http_payload(question):
        return acquisizione_pec

    if fascicoli_pec := fascicoli_pec_http_payload(question):
        return fascicoli_pec

    if rapporto_pec := rapporto_pec_http_payload(question):
        return rapporto_pec

    if riesame_pec := riesame_pec_http_payload(question):
        return riesame_pec

    if scadenze_pec := scadenze_pec_http_payload(question):
        return scadenze_pec

    if allegati_mancanti_pec := allegati_mancanti_pec_http_payload(question):
        return allegati_mancanti_pec

    if archiviazione_pec := archivia_pec_http_payload(question, precedente=precedente):
        return archiviazione_pec

    from .http_messaggio_casella import (
        messaggio_casella_http_payload, riferimento_allegato_casella, riferimento_messaggio_casella, riferimento_risposta_casella,
    )

    from .http_documento_cliente import (
        documento_cliente_http_payload, separa_pagina_corrispondenze,
        riferimento_documento_cliente, riferimento_documento_fascicolo,
        riferimento_informazioni_documento, riferimento_sintesi_documento,
    )

    domanda_senza_pagina, pagina_corrispondenze = separa_pagina_corrispondenze(question)

    if risposta_casella := riferimento_risposta_casella(domanda_senza_pagina):
        selezione, testo_risposta = risposta_casella
        return messaggio_casella_http_payload(
            question, *selezione, risposta_testo=testo_risposta, pagina_corrispondenze=pagina_corrispondenze,
        )

    if richiesta_messaggio := (
        riferimento_allegato_casella(domanda_senza_pagina) or riferimento_messaggio_casella(domanda_senza_pagina)
    ):
        return messaggio_casella_http_payload(
            question, *richiesta_messaggio, pagina_corrispondenze=pagina_corrispondenze,
        )

    if richiesta_info := riferimento_informazioni_documento(domanda_senza_pagina):
        nome, riferimento, cliente = richiesta_info
        if data.get("_fascicolo_negato") and not (riferimento or cliente):
            from .fascicolo_accesso import NEGATO

            return direct_answer_payload(question, NEGATO, query_type="documento_cliente")
        return documento_cliente_http_payload(
            question, nome, cliente, 1, 1, riferimento_fascicolo=riferimento,
            fascicolo_id=clean_spaces(data.get("fascicolo_id")), informazioni=True,
            pagina_corrispondenze=pagina_corrispondenze,
        )

    if richiesta_sintesi := riferimento_sintesi_documento(domanda_senza_pagina):
        nome, riferimento, cliente, prima, ultima = richiesta_sintesi
        if data.get("_fascicolo_negato") and not (riferimento or cliente):
            from .fascicolo_accesso import NEGATO

            return direct_answer_payload(question, NEGATO, query_type="documento_cliente")
        return documento_cliente_http_payload(
            question, nome, cliente, prima, 1, riferimento_fascicolo=riferimento,
            fascicolo_id=clean_spaces(data.get("fascicolo_id")), sintesi=True, ultima_pagina=ultima,
            pagina_corrispondenze=pagina_corrispondenze,
        )

    from .formatting.ui_payloads import direct_answer_payload

    if richiesta_fascicolo := riferimento_documento_fascicolo(domanda_senza_pagina):
        nome, riferimento, pagina, parte, modalita = richiesta_fascicolo
        if modalita == "scarica_parte":
            return direct_answer_payload(question, "Per scaricare il file originale, indica il documento senza pagina o parte.", query_type="documento_cliente")
        return documento_cliente_http_payload(
            question, nome, "", pagina, parte, riferimento_fascicolo=riferimento, anteprima=modalita == "anteprima", scarica=modalita == "scarica",
            pagina_corrispondenze=pagina_corrispondenze,
        )

    if richiesta_documento := riferimento_documento_cliente(domanda_senza_pagina):
        nome, cliente, pagina, parte, modalita = richiesta_documento
        if modalita == "scarica_parte":
            return direct_answer_payload(question, "Per scaricare il file originale, indica il documento senza pagina o parte.", query_type="documento_cliente")
        if data.get("_fascicolo_negato") and not cliente:
            from .fascicolo_accesso import NEGATO

            return direct_answer_payload(question, NEGATO, query_type="documento_cliente")
        return documento_cliente_http_payload(
            question, nome, cliente, pagina, parte, fascicolo_id=clean_spaces(data.get("fascicolo_id")),
            anteprima=modalita == "anteprima", scarica=modalita == "scarica", pagina_corrispondenze=pagina_corrispondenze,
        )

    from .http_rappresentante_cliente import rappresentante_cliente_http_payload

    if rappresentante := rappresentante_cliente_http_payload(question):
        return rappresentante

    from .http_anagrafica_cliente import (
        anagrafica_cliente_http_payload, cartella_cliente_http_payload,
        riferimento_anagrafica_cliente, riferimento_cartella_cliente, riferimento_sezione_anagrafica,
    )

    if richiesta_cartella := riferimento_cartella_cliente(question):
        return cartella_cliente_http_payload(question, *richiesta_cartella)

    if sezione_cliente := riferimento_sezione_anagrafica(question):
        return anagrafica_cliente_http_payload(question, *sezione_cliente)

    if riferimento_cliente := riferimento_anagrafica_cliente(question):
        return anagrafica_cliente_http_payload(question, riferimento_cliente)

    from .harness.http import _domanda_sul_fascicolo, _payload, payload_harness

    if data.get("_fascicolo_negato") and _domanda_sul_fascicolo(question):
        from .fascicolo_accesso import NEGATO

        return _payload(question, NEGATO, 0.0, "Fascicolo non accessibile all'utente.", [], "fascicolo_non_accessibile",
                        {"rule": "fascicolo_non_accessibile"})

    fascicolo_id = clean_spaces(data.get("fascicolo_id"))  # già controllato da _con_fascicolo_controllato
    # Il percorso documentale identifica il cliente e chiede quale pratica collegare prima di redigere.
    if not fascicolo_id and re.search(r"\b(?:per (?:il|la) cliente|per (?:il mio|la mia) assistit[oa])\b", question, re.I):
        from .harness.comprensione import comprendi

        if comprendi(question).tipo == "redazione":
            return None
    from .operational_knowledge.query_router import tema_catalogo_modelli
    from pct.template_atti_lex_service import procura_del_fascicolo, redazione_del_fascicolo, riferimenti_anagrafici_atto

    if (riferimenti_anagrafici_atto(question)[0] or tema_catalogo_modelli(question) or redazione_del_fascicolo(question)
            or procura_del_fascicolo(question, solo_esplicita=not (fascicolo_id or data.get("_fascicolo_negato")))):
        return None
    payload = payload_harness(question, risposta_certa=_risposta_certa_http, fascicolo_id=fascicolo_id)
    dettaglio = (payload or {}).get("lex_harness") or {}
    if payload is not None and (dettaglio.get("kind") == "redazione" or _richiesta_di_redazione(question)):
        # La bozza è il modello del catalogo compilato con i dati del software; nel fascicolo si salva solo
        # su conferma esplicita dell'avvocato (lex/bozza_atto_runtime.py).
        from .bozza_atto_runtime import aggiungi_bozza

        payload = aggiungi_bozza(payload, question, fascicolo_id=fascicolo_id,
                                 bozza_della_regola=str(dettaglio.get("draft") or ""))
    return payload


def _non_capita_in_chiamata(question: str, data: dict[str, Any], attachments) -> dict[str, Any] | None:
    """Al telefono una frase sentita male si chiede di ripeterla, invece di cercare per un minuto (27/12/2026)."""
    from .harness.in_chiamata import payload_non_capita

    return None if attachments else payload_non_capita(question, fascicolo=clean_spaces(data.get("fascicolo_id")))


def _richiesta_di_redazione(question: str) -> bool:
    """La domanda chiede di preparare un atto (anche quando l'harness chiede prima di scegliere lo strumento)."""
    try:
        from .harness.comprensione import comprendi

        return comprendi(question).tipo == "redazione"
    except Exception:  # noqa: BLE001 - nel dubbio la risposta resta quella dell'harness
        return False


def _structured_query_stream(payload):
    def generate():
        yield f"data: {json.dumps({'payload': payload})}\n\n"
        yield "data: [DONE]\n\n"
    return Response(stream_with_context(generate()), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no', 'Connection': 'keep-alive'})


def _should_bypass_documentary_source_guard(studio_context: dict[str, Any]) -> bool:
    """Le ricerche sui dati dello studio non sono ricerche da fonte pubblica."""
    if bool(studio_context.get("free_web_enabled")):
        return True
    request_profile = dict(studio_context.get("request_profile") or {})
    intent = clean_spaces(request_profile.get("intent")).lower()
    focus_topic = clean_spaces(studio_context.get("focus_topic")).lower()
    if intent in _STUDIO_DATA_GUARD_BYPASS_INTENTS:
        return True
    return focus_topic in _STUDIO_DATA_GUARD_BYPASS_TOPICS


def _raw_chat_enabled() -> bool:
    return clean_spaces(os.getenv("LEX_RAW_CHAT_ENABLED")).lower() in _TRUE_VALUES


def _allow_unbounded_generation(data: dict[str, Any]) -> bool:
    raw = data.get("allow_unbounded_generation")
    if raw is True:
        return True
    return clean_spaces(raw).lower() in _TRUE_VALUES


def _raw_chat_allowed(data: dict[str, Any]) -> bool:
    return _raw_chat_enabled() and _allow_unbounded_generation(data)


def _raw_chat_blocked_message() -> str:
    return (
        "Non posso rispondere in modalita' chat libera senza evidenze governate. "
        "Serve agganciare contesto, fonti o workflow prima di produrre una risposta affidabile."
    )


def _raw_chat_blocked_payload(
    *,
    question: str,
    effective_question: str,
    studio_context: dict[str, Any],
    allow_unbounded_generation: bool,
) -> dict[str, Any]:
    reply = _raw_chat_blocked_message()
    payload = direct_answer_payload(
        question,
        reply,
        query_type="governed_chat_blocked",
        sources=[],
        citations=[],
        legal_reference_guard_active=True,
    )
    payload.update(
        {
            "answer": reply,
            "effective_question": effective_question,
            "warnings": ["Chat libera disattivata: Lex richiede evidenze o workflow governato."],
            "next_actions": [
                "Seleziona un fascicolo, un documento, una fonte ufficiale o un flusso operativo prima di chiedere la risposta.",
            ],
            "risk_level": "medium",
            "confidence": 0.12,
            "confidence_label": "bassa",
            "confidence_reason": "La richiesta non ha prodotto un payload bounded e la generazione libera non e' abilitata.",
            "answer_mode": "needs_review",
            "disable_exports": True,
            "request_profile": studio_context.get("request_profile") or {},
            "source_policy_summary": studio_context.get("source_policy_summary") or {},
            "source_mode": clean_spaces(studio_context.get("source_mode")),
            "considered_sources": [],
            "compared_sources": [],
            "missing_evidence": ["Nessun payload bounded disponibile per questa richiesta."],
            "evidence_summary": {
                "evidence_count": 0,
                "evidence_sufficient": False,
                "raw_chat_enabled": _raw_chat_enabled(),
                "allow_unbounded_generation": allow_unbounded_generation,
            },
            "provider": "guardrail",
            "workflow": "governed_chat_blocked",
        }
    )
    return payload


def page_context_prompt_block(data: dict[str, Any]) -> str:
    label = clean_spaces(data.get("context_label"))
    page_context = clean_spaces(data.get("page_context"))
    page_path = clean_spaces(data.get("page_path"))
    if not (label or page_context or page_path):
        return ""
    parts: list[str] = []
    if label:
        parts.append(f"contesto dichiarato={label}")
    if page_context and page_context != label:
        parts.append(f"chiave pagina={page_context}")
    if page_path:
        parts.append(f"percorso={page_path}")
    return (
        "Contesto UI attivo: "
        + "; ".join(parts)
        + ". Usa questo contesto per dare priorita' alla pagina aperta dall'utente, senza inventare dati non presenti nelle fonti."
    )


def build_context_payload(
    orchestrator,
    *,
    effective_question: str,
    history_messages: list[dict[str, object]],
    routing,
    pratica_id: str = "",
    fascicolo_id: str = "",
    mode: str = "general",
) -> dict[str, Any]:
    return orchestrator.context_builder.build(
        question=effective_question,
        mode=mode,
        pratica_id=pratica_id,
        fascicolo_id=fascicolo_id,
        history_messages=history_messages,
        routing=routing,
        build_studio_context=orchestrator.dependencies.build_studio_context,
        build_today_summary=orchestrator.dependencies.build_today_summary,
    )


def followup_prompt_block(followup, *, free_web_enabled: bool = False) -> str:
    lines: list[str] = []
    if bool(getattr(followup, "reused_previous_topic", False)) and clean_spaces(getattr(followup, "previous_user_text", "")):
        lines.append(
            "Follow-up conversazionale: il tema utile e' gia' emerso nel turno precedente e va ereditato senza chiedere di nuovo l'argomento."
        )
    if bool(getattr(followup, "is_web_request", False)):
        if free_web_enabled:
            lines.append(
                "Ricerca web libera attiva: Lex deve cercare direttamente sul web pubblico senza allowlist ufficiale e senza blocchi da fonte autorizzata."
            )
        else:
            lines.append(
                "Richiesta web presa in carico: Lex deve controllare direttamente, usare fonti ufficiali pertinenti e riportare risultati concreti, non un elenco di siti da consultare."
            )
    if bool(getattr(followup, "needs_web_search", False)):
        lines.append(
            "In questa risposta il web va usato solo come supporto operativo mirato, dopo aver sfruttato il contesto interno utile."
        )
    return "\n".join(lines).strip()


def routing_prompt_block(routing, *, opening_line: str = "") -> str:
    lines: list[str] = []
    if bool(getattr(routing, "is_daily_overview", False)):
        lines.append(
            "Overview giornaliera: Lex deve costruire un quadro operativo di oggi ordinato per priorita', partendo da scadenze, udienze, agenda e fascicoli attivi."
        )
    if bool(getattr(routing, "is_followup", False)) and bool(getattr(routing, "reused_previous_topic", False)):
        lines.append("Follow-up breve: il contesto del turno precedente va riusato senza ripartire da zero.")
    clean_opening_line = clean_spaces(opening_line)
    if clean_opening_line:
        lines.append(
            "L'apertura iniziale e' gia' stata resa all'utente: dopo quel testo Lex deve continuare direttamente con il contenuto operativo senza ripetere il saluto."
        )
    return "\n".join(lines).strip()


# Il motore delle fonti certe (harness: norme vigenti dall'archivio Normattiva, regole del software, calcoli) non
# dipende dal modello linguistico: Lex risponde anche quando il modello è spento.
_FONTI_CERTE = {
    "fonti_certe": True,
    "motore_fonti_certe": "Norme vigenti dall'archivio Normattiva, regole processuali e calcoli del software.",
}


def _stato_riconoscimento() -> dict[str, Any]:
    """Indici del riconoscimento dello strumento: se mancano, lo stato di Lex lo dice (la modalità S è spenta)."""
    try:
        from .harness.stato_indici import segnala_se_manca

        return {"riconoscimento_strumento": segnala_se_manca()}
    except Exception:  # noqa: BLE001 - la diagnostica non blocca lo stato di Lex
        import logging

        logging.getLogger(__name__).exception("stato del riconoscimento dello strumento non leggibile")
        return {}


def status_payload(orchestrator) -> tuple[dict[str, Any], int]:
    payload, codice = _status_payload(orchestrator)
    return {**payload, **_stato_riconoscimento()}, codice


def _status_payload(orchestrator) -> tuple[dict[str, Any], int]:
    runtime = orchestrator.dependencies.resolved_runtime()
    api_base_url = str(runtime.get("api_base_url") or "").rstrip("/")
    base_url = str(runtime.get("base_url") or "").rstrip("/")
    chat_model = str(runtime.get("chat_model") or "mistral").strip() or "mistral"
    try:
        response = orchestrator.dependencies.requests_module.get(f"{api_base_url}/tags", timeout=3)
        models = [model["name"] for model in response.json().get("models", [])]
        return {
            "ok": True,
            "url": base_url,
            "modello_attivo": chat_model,
            "modelli": models,
            "modello_disponibile": True,
            **_FONTI_CERTE,
        }, 200
    except orchestrator.dependencies.requests_module.exceptions.ConnectionError:
        return {
            "ok": False,
            "errore": "Modello linguistico non raggiungibile",
            "modelli": [],
            "modello_disponibile": False,
            **_FONTI_CERTE,
        }, 200
    except Exception as exc:
        return {"ok": False, "errore": str(exc), "modelli": [], "modello_disponibile": False, **_FONTI_CERTE}, 200


def build_context_response(
    orchestrator,
    *,
    user,
    studio,
    data: dict[str, Any],
    resolve_messages,
) -> tuple[dict[str, Any], int]:
    orchestrator.auth_guard.ensure_can_access(
        user=user,
        studio=studio,
        pratica_id=str(data.get("pratica_id") or ""),
    )
    data = _con_fascicolo_controllato(data)
    messages = list(data.get("messages", []) or [])[-12:]
    attachments = list(data.get("attachments") or [])
    fascicolo_id = clean_spaces(data.get("fascicolo_id"))
    mode = clean_spaces(data.get("mode")) or "general"
    current_user_message, previous_user_message, history_messages = resolve_messages(
        explicit_question=clean_spaces(data.get("question")),
        messages=messages,
    )
    if not current_user_message:
        return {"ok": False, "errore": "Domanda mancante.", "prompt": "", "sources": [], "citations": []}, 200

    giuridica = _harness_http_payload(current_user_message, attachments=attachments, data=data, precedente=previous_user_message)
    if giuridica is not None:
        return giuridica, 200

    structured = _structured_operational_http_payload(user=user, studio=studio, data=data,
                                              question=current_user_message, attachments=attachments)
    if structured is not None:
        return structured, 200
    if franca := _non_capita_in_chiamata(current_user_message, data, attachments):
        return franca, 200

    routing = orchestrator.dependencies.resolve_social_and_operational_intent(
        current_user_message,
        previous_user_text=previous_user_message,
    )
    if routing.is_social_only:
        reply = orchestrator.dependencies.build_social_only_reply(routing.social_kind, routing.raw_text) or "Dimmi pure."
        payload = social_context_payload(current_user_message, reply)
        payload["routing"] = routing_payload(routing)
        payload["social_kind"] = routing.social_kind
        payload["social_prefix"] = routing.social_prefix
        return payload, 200

    base_question = str(routing.effective_query or current_user_message).strip() or current_user_message
    followup = orchestrator.dependencies.resolve_followup_query(
        base_question,
        previous_user_text=previous_user_message,
    )
    user_effective_question = str(followup.effective_query or base_question).strip() or base_question
    social_prefix = str(routing.social_prefix or "").strip() if routing.is_social_with_request else ""

    from .http_bounded_bridge import _free_web_direct_payload, _manual_free_web_enabled
    from .research.source_scope_policy import requests_explicit_public_pages

    automatic_public = (not _manual_free_web_enabled(data) and not attachments
                        and requests_explicit_public_pages(current_user_message))
    if automatic_public:
        data = {**data, "source_mode": "free_web", "free_web_enabled": True}
        user_effective_question = current_user_message
    if _manual_free_web_enabled(data):
        public_context = apply_manual_free_web_context(data, {"effective_question": user_effective_question})
        public_context["manual_free_web_enabled"] = not automatic_public
        public_context["public_web_activation"] = "explicit_url_request" if automatic_public else "manual_toggle"
        public_payload = _free_web_direct_payload(
            user=user, studio=studio,
            metadata={"session_id": data.get("session_id"), "source_mode": "free_web",
                      "free_web_enabled": True, "manual_free_web_enabled": not automatic_public,
                      "public_web_activation": public_context["public_web_activation"], "public_web_forced": True},
            current_user_message=current_user_message, resolved_effective_question=user_effective_question,
            studio_context=public_context,
            request_profile=dict(public_context.get("request_profile") or {}), workflow_hint="fonti",
        )
        public_payload["structured_context"] = {}
        return public_payload, 200

    runtime = orchestrator.dependencies.resolved_runtime()
    studio_context = build_context_payload(
        orchestrator,
        effective_question=user_effective_question,
        history_messages=history_messages,
        routing=routing,
        pratica_id=str(data.get("pratica_id") or ""),
        fascicolo_id=fascicolo_id,
        mode=mode,
    )
    studio_context = apply_manual_free_web_context(data, studio_context)
    resolved_effective_question = str(studio_context.get("effective_question") or user_effective_question).strip() or user_effective_question
    direct_guard_reply = ""
    if not _should_bypass_documentary_source_guard(studio_context):
        direct_guard_reply = orchestrator.dependencies.build_unverified_pdf_reply(
            resolved_effective_question,
            studio_context.get("verified_legal_references") or studio_context.get("sources") or [],
        )
        if not direct_guard_reply:
            direct_guard_reply = clean_spaces(studio_context.get("answer_guardrail_message"))
    if direct_guard_reply:
        guard_prompt = orchestrator.dependencies.build_prompt(
            question=resolved_effective_question,
            fascicolo_id=fascicolo_id,
            messages=history_messages,
            studio_context=str(studio_context.get("prompt_block") or "").strip(),
            include_conversation=True,
            social_prefix="",
            social_kind=routing.social_kind,
            opening_line="",
        )
        payload = direct_answer_payload(
            current_user_message,
            direct_guard_reply,
            sources=studio_context.get("sources") or [],
            citations=studio_context.get("citations") or [],
            legal_reference_guard_active=True,
        )
        payload["routing"] = routing_payload(routing)
        payload["followup_resolution"] = followup_resolution_payload(followup)
        payload["effective_question"] = resolved_effective_question
        payload["prompt"] = guard_prompt
        payload["request_profile"] = studio_context.get("request_profile") or {}
        payload["source_policy_summary"] = studio_context.get("source_policy_summary") or {}
        payload["source_mode"] = str(studio_context.get("source_mode") or "").strip()
        payload["confidence_label"] = "bassa"
        payload["confidence_reason"] = clean_spaces(
            (studio_context.get("source_policy_summary") or {}).get("reasoning")
            or "Lex si e' fermato per prudenza: le fonti disponibili non bastano a una risposta forte."
        )
        return payload, 200

    prompt_question = resolved_effective_question
    web_execution_requested = bool(studio_context.get("web_execution_requested")) or bool(followup.is_web_request)
    language_guidance = orchestrator.dependencies.build_language_guidance(
        question=prompt_question,
        social_prefix=social_prefix,
        research_strategy=str(studio_context.get("research_strategy") or "").strip(),
        focus_topic=str(studio_context.get("focus_topic") or "").strip(),
        web_execution_requested=web_execution_requested,
        is_daily_overview=bool(routing.is_daily_overview),
    )
    opening_line = str(language_guidance.opening_line or "").strip()
    prompt_social_prefix = "" if opening_line else social_prefix
    web_fallback_used = bool(studio_context.get("web_fallback_used")) or bool(
        followup.is_web_request and followup.needs_web_search
    )
    studio_prompt_block = str(studio_context.get("prompt_block", "") or "").strip()
    studio_prompt_block = "\n\n".join(
        block
        for block in [
            studio_prompt_block,
            page_context_prompt_block(data),
            routing_prompt_block(routing, opening_line=opening_line),
            followup_prompt_block(followup, free_web_enabled=bool(studio_context.get("free_web_enabled"))),
            str(language_guidance.prompt_block or "").strip(),
        ]
        if block
    )
    prompt = orchestrator.dependencies.build_prompt(
        question=prompt_question,
        fascicolo_id=fascicolo_id,
        messages=history_messages,
        studio_context=studio_prompt_block,
        include_conversation=True,
        social_prefix=prompt_social_prefix,
        social_kind=routing.social_kind,
        opening_line=opening_line,
    )

    bounded_payload = build_bounded_http_payload(
        user=user,
        studio=studio,
        data=data,
        current_user_message=current_user_message,
        resolved_effective_question=resolved_effective_question,
        studio_context=studio_context,
        attachments=attachments,
    )
    if bounded_payload:
        bounded_payload["routing"] = routing_payload(routing)
        bounded_payload["followup_resolution"] = followup_resolution_payload(followup)
        free_web_payload = bool(bounded_payload.get("free_web_enabled") or studio_context.get("free_web_enabled"))
        context_sources = [] if free_web_payload else [
            dict(item) for item in list(studio_context.get("sources") or []) if isinstance(item, dict)
        ]
        if context_sources:
            # Le citazioni documentali del retrieval portano il link al
            # documento del fascicolo (href): non vanno soppiantate dal
            # contesto studio — restano in testa, il contesto segue.
            linked_rows = [
                row
                for row in list(bounded_payload.get("sources") or [])
                if isinstance(row, dict) and clean_spaces(str(row.get("href") or ""))
            ]
            linked_titles = {clean_spaces(str(row.get("title") or "")).lower() for row in linked_rows}
            bounded_payload["sources"] = linked_rows + [
                row
                for row in context_sources
                if clean_spaces(str(row.get("title") or "")).lower() not in linked_titles
            ]
        context_citations = [] if free_web_payload else [
            clean_spaces(item) for item in list(studio_context.get("citations") or []) if clean_spaces(item)
        ]
        if context_citations:
            merged_citations = list(context_citations)
            for citation in list(bounded_payload.get("citations") or []):
                clean_citation = clean_spaces(citation)
                if clean_citation and clean_citation not in merged_citations:
                    merged_citations.append(clean_citation)
            bounded_payload["citations"] = merged_citations
        bounded_payload["prompt"] = clean_spaces(bounded_payload.get("prompt")) or prompt
        bounded_payload["language_mode"] = str(language_guidance.mode or "").strip()
        bounded_payload["opening_line"] = opening_line
        bounded_payload["web_execution_requested"] = web_execution_requested
        bounded_payload["web_fallback_used"] = bool(bounded_payload.get("web_fallback_used")) or web_fallback_used
        bounded_payload["social_kind"] = routing.social_kind
        bounded_payload["social_prefix"] = str(social_prefix or "").strip()
        bounded_payload["daily_overview_lead"] = opening_line
        bounded_payload["focus_label"] = str(studio_context.get("focus_label") or "").strip()
        bounded_payload["focus_topic"] = str(studio_context.get("focus_topic") or "").strip()
        bounded_payload["competence_labels"] = list(studio_context.get("competence_labels") or [])
        bounded_payload["execution_policy"] = studio_context.get("execution_policy") or {}
        bounded_payload["structured_context"] = {} if free_web_payload else (studio_context.get("structured_context") or {})
        bounded_payload["retrieval_sources"] = bounded_payload.get("retrieval_sources") or []
        return bounded_payload, 200

    if not _raw_chat_allowed(data):
        payload = _raw_chat_blocked_payload(
            question=current_user_message,
            effective_question=resolved_effective_question,
            studio_context=studio_context,
            allow_unbounded_generation=_allow_unbounded_generation(data),
        )
        payload["routing"] = routing_payload(routing)
        payload["followup_resolution"] = followup_resolution_payload(followup)
        payload["focus_label"] = str(studio_context.get("focus_label") or "").strip()
        payload["focus_topic"] = str(studio_context.get("focus_topic") or "").strip()
        payload["structured_context"] = studio_context.get("structured_context") or {}
        return payload, 200

    retrieval_sources = orchestrator.search_ranker.collect_and_rank(
        pratica_id=str(data.get("pratica_id") or ""),
        message=prompt_question,
        context=studio_context,
        mode=mode,
    )
    grounding = orchestrator.grounding_guard.evaluate(
        sources=studio_context.get("sources") or retrieval_sources
    )
    built = orchestrator.answer_builder.build_chat_payload(
        answer=orchestrator.output_guard.clean(answer="", grounding=grounding),
        sources=studio_context.get("sources") or retrieval_sources,
        grounding=grounding,
        mode=mode,
    )

    try:
        audit_trace(
            query=current_user_message,
            prompt_question=prompt_question,
            engine_ids=studio_context.get("engine_ids") or [],
            source_ids=studio_context.get("source_ids") or [],
            ai_model=runtime.get("chat_model") or "mistral",
            result_summary="Contesto assistente Lex preparato per il companion locale.",
            warning="La risposta finale viene generata sul dispositivo cliente tramite companion locale.",
        )
    except Exception:
        current_app.logger.exception("Errore audit assistente_context")

    built.update(
        {
            "query_type": "assistente_chat",
            "question": current_user_message,
            "effective_question": resolved_effective_question,
            "prompt": prompt,
            "attachments": attachments,
            "focus_label": str(studio_context.get("focus_label") or "").strip(),
            "focus_topic": str(studio_context.get("focus_topic") or "").strip(),
            "competence_labels": list(studio_context.get("competence_labels") or []),
            "web_fallback_used": web_fallback_used,
            "web_execution_requested": web_execution_requested,
            "social_kind": routing.social_kind,
            "social_prefix": str(social_prefix or "").strip(),
            "opening_line": opening_line,
            "daily_overview_lead": opening_line,
            "language_mode": str(language_guidance.mode or "").strip(),
            "legal_reference_guard_active": bool(studio_context.get("legal_reference_guard_active")),
            "verified_legal_references": studio_context.get("verified_legal_references") or [],
            "disable_exports": False,
            "execution_policy": studio_context.get("execution_policy") or {},
            "routing": routing_payload(routing),
            "followup_resolution": followup_resolution_payload(followup),
            "structured_context": studio_context.get("structured_context") or {},
            "retrieval_sources": retrieval_sources,
            "request_profile": studio_context.get("request_profile") or {},
            "source_policy_summary": studio_context.get("source_policy_summary") or {},
            "source_mode": str(studio_context.get("source_mode") or "").strip(),
            "confidence_label": grounding.confidence_label,
            "confidence_reason": grounding.reasoning,
        }
    )
    return built, 200


def warmup_response(orchestrator, *, question: str, context_label: str) -> tuple[dict[str, Any], int]:
    warmed = orchestrator.dependencies.warm_studio_context(question=question, context_label=context_label)
    runtime = orchestrator.dependencies.warm_runtime()
    return {
        "ok": True,
        "prewarmed": True,
        "sources_ready": len(warmed.get("sources") or []),
        "runtime": runtime,
    }, 200


def attachments_response(orchestrator, *, files: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    attachments, errors = orchestrator.dependencies.parse_attachment_payloads(files or [])
    return {
        "ok": True,
        "attachments": attachments,
        "errors": errors,
        "prompt_block": "",
        "evidence_mode": "attachment_evidence",
        "evidence_count": len([item for item in attachments if clean_spaces(item.get("text_excerpt"))]),
    }, 200


def document_response(orchestrator, *, data: dict[str, Any]):
    answer = str(data.get("answer") or "").strip()
    if not answer:
        return {"ok": False, "errore": "Contenuto del documento mancante."}, 400
    title = orchestrator.dependencies.infer_export_title(
        title=str(data.get("title") or ""),
        question=str(data.get("question") or ""),
        answer=answer,
    )
    citations = data.get("citations") or []
    context_label = str(data.get("context_label") or "").strip()
    docx_bytes = orchestrator.dependencies.build_docx_bytes(
        title=title,
        question=str(data.get("question") or ""),
        answer=answer,
        citations=citations if isinstance(citations, list) else [],
        context_label=context_label,
        source_origin=request.host_url,
    )
    file_name = orchestrator.dependencies.build_export_filename(title, "docx")
    return send_file(
        BytesIO(docx_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True,
        download_name=file_name,
    )


def _risposta_certa_http(domanda: str) -> str:
    """Termini, contributo unificato, testo di articoli e sentenze precise: motori e archivi di IUSENTRA, non il modello."""
    try:
        from lex.risposte_certe import risposta_certa

        def strumenti():
            from flask import current_app

            from pct.strumenti_legali import GestioneStrumentiLegali

            percorso = str(current_app.config.get("NORMATIVE_TABLES_DB") or "")
            return GestioneStrumentiLegali(normative_db_path=percorso) if percorso else GestioneStrumentiLegali()

        def sentenze():
            from web.helpers import get_giurisprudenza_readonly

            return get_giurisprudenza_readonly().cerca()

        from flask import current_app as _app

        esito = risposta_certa(
            domanda,
            strumenti=strumenti,
            normattiva_db=str(_app.config.get("NORMATTIVA_DB") or ""),
            sentenze=sentenze,
            runtime_catalog=True,
        )
    except Exception:
        return ""
    if esito is None:
        return ""
    fonti = "\n".join(f"- {f['title']}: {f['url']}" for f in esito.fonti)
    return esito.testo + (f"\n\nFonti:\n{fonti}" if fonti else "")


def chat_response(
    orchestrator,
    *,
    user,
    studio,
    data: dict[str, Any],
    resolve_messages,
    messages_with_effective_question,
):
    orchestrator.auth_guard.ensure_can_access(
        user=user,
        studio=studio,
        pratica_id=str(data.get("pratica_id") or ""),
    )
    data = _con_fascicolo_controllato(data)
    messages = list(data.get("messages", []) or [])[-12:]
    attachments = list(data.get("attachments") or [])
    fascicolo_id = str(data.get("fascicolo_id", "") or "")
    mode = clean_spaces(data.get("mode")) or "general"
    # Il widget manda «messages»; un client che manda solo «question» deve avere lo stesso percorso.
    ha_messaggio_utente = any(str((m or {}).get("role") or "") == "user" and clean_spaces((m or {}).get("content"))
                              for m in messages if isinstance(m, dict))
    current_user_message, previous_user_text, history_messages = resolve_messages(
        explicit_question="" if ha_messaggio_utente else clean_spaces(data.get("question")),
        messages=messages,
    )
    from .http_ripristina_versione import ripristina_versione_http_payload

    if ripristino := ripristina_versione_http_payload(current_user_message, fascicolo_id):
        return _structured_query_stream(ripristino)

    from .http_archivia_allegato_chat import archivia_allegato_chat_http_payload

    allegati_archivio = data.get("archive_attachments")
    if not isinstance(allegati_archivio, list):
        allegati_archivio = attachments
    from .http_importa_pratiche import carica_pacchetto_pratiche_http_payload

    if pacchetto_pratiche := carica_pacchetto_pratiche_http_payload(
        current_user_message, allegati_archivio[:4], data.get("archive_file"),
    ):
        return _structured_query_stream(pacchetto_pratiche)

    from .http_carica_immagine_sito import carica_immagine_sito_http_payload

    if immagine_sito := carica_immagine_sito_http_payload(
        current_user_message, allegati_archivio[:4], data.get("archive_file"),
    ):
        return _structured_query_stream(immagine_sito)

    from .http_importa_calendario import (
        eventi_ics_http_payload, importa_calendario_http_payload, importa_eventi_ics_http_payload,
    )

    if commit_ics := importa_eventi_ics_http_payload(current_user_message, allegati_archivio[:4], data.get("archive_file")):
        return _structured_query_stream(commit_ics)

    if eventi_ics := eventi_ics_http_payload(current_user_message, allegati_archivio[:4], data.get("archive_file")):
        return _structured_query_stream(eventi_ics)

    if importazione := importa_calendario_http_payload(current_user_message, allegati_archivio[:4]):
        return _structured_query_stream(importazione)

    if archiviazione := archivia_allegato_chat_http_payload(
        current_user_message, allegati_archivio[:4], fascicolo_id, data.get("archive_file"),
    ):
        return _structured_query_stream(archiviazione)

    # Domande sul menu e sulle pagine del software: risposta immediata con il collegamento, mai la ricerca generica
    # (collaudo in chat 07/12/2026: «Verifica la connessione a SIGIT», «Apri il registro di cancelleria» a 60 s).
    from .http_guida_software import guida_software_http_payload

    if not attachments and (guida := guida_software_http_payload(current_user_message)):
        return _structured_query_stream(guida)

    from .http_guida_software import fuori_ambito_http_payload

    if not attachments and (fuori := fuori_ambito_http_payload(current_user_message)):
        return _structured_query_stream(fuori)

    from .http_fonte_ufficiale import fonte_ufficiale_http_payload

    # Documento chiesto per estremi che manca negli archivi locali: si legge dal sito ufficiale e si riporta.
    if not attachments and (fonte_ufficiale := fonte_ufficiale_http_payload(current_user_message)):
        return _structured_query_stream(fonte_ufficiale)

    from .http_giurisprudenza_tema import giurisprudenza_tema_http_payload

    if not attachments and (giurisprudenza_tema := giurisprudenza_tema_http_payload(current_user_message)):
        return _structured_query_stream(giurisprudenza_tema)

    from .http_norma_per_rubrica import norma_per_rubrica_http_payload

    if not attachments and (norma_atto := norma_per_rubrica_http_payload(current_user_message)):
        return _structured_query_stream(norma_atto)

    giuridica = _harness_http_payload(current_user_message, attachments=attachments, data=data, precedente=previous_user_text)
    if giuridica is not None:
        return _structured_query_stream(giuridica)
    structured = _structured_operational_http_payload(user=user, studio=studio, data=data,
                                              question=current_user_message, attachments=attachments)
    if structured is not None:
        return _structured_query_stream(structured)
    if franca := _non_capita_in_chiamata(current_user_message, data, attachments):
        return _structured_query_stream(franca)
    routing = orchestrator.dependencies.resolve_social_and_operational_intent(
        current_user_message,
        previous_user_text=previous_user_text,
    )
    if routing.is_social_only:
        reply = orchestrator.dependencies.build_social_only_reply(routing.social_kind, routing.raw_text) or "Dimmi pure."

        def generate_social():
            yield f"data: {json.dumps({'token': reply})}\n\n"
            yield "data: [DONE]\n\n"

        return Response(
            stream_with_context(generate_social()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    base_question = str(routing.effective_query or current_user_message).strip() or "Richiesta operativa"
    followup = orchestrator.dependencies.resolve_followup_query(
        base_question,
        previous_user_text=previous_user_text,
    )
    user_effective_question = str(followup.effective_query or base_question).strip() or "Richiesta operativa"
    social_prefix = str(routing.social_prefix or "").strip() if routing.is_social_with_request else ""
    from .http_bounded_bridge import _free_web_payload_steps, _manual_free_web_enabled
    from .research.source_scope_policy import requests_explicit_public_pages

    automatic_public = (not _manual_free_web_enabled(data) and not attachments
                        and requests_explicit_public_pages(current_user_message))
    if automatic_public:
        data = {**data, "source_mode": "free_web", "free_web_enabled": True}
        user_effective_question = current_user_message
    if _manual_free_web_enabled(data):
        # Autorizzazione e interpretazione della richiesta sono già avvenute.
        # La consultazione pubblica non richiede il contesto privato del fascicolo.
        public_context = apply_manual_free_web_context(data, {"effective_question": user_effective_question})
        public_context["manual_free_web_enabled"] = not automatic_public
        public_context["public_web_activation"] = "explicit_url_request" if automatic_public else "manual_toggle"
        public_metadata = {
            "session_id": data.get("session_id"),
            "source_mode": "free_web", "free_web_enabled": True,
            "manual_free_web_enabled": not automatic_public,
            "public_web_activation": public_context["public_web_activation"], "public_web_forced": True,
        }

        def generate_public():
            for step in _free_web_payload_steps(
                user=user, studio=studio, metadata=public_metadata,
                current_user_message=current_user_message,
                resolved_effective_question=user_effective_question,
                studio_context=public_context,
                request_profile=dict(public_context.get("request_profile") or {}), workflow_hint="fonti",
            ):
                yield f"data: {json.dumps(step)}\n\n"
            yield "data: [DONE]\n\n"

        return Response(stream_with_context(generate_public()), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                 "Connection": "keep-alive"})
    certa = _risposta_certa_http(user_effective_question)
    if certa:
        def generate_certa():
            yield f"data: {json.dumps({'token': certa})}\n\n"
            yield "data: [DONE]\n\n"

        return Response(
            stream_with_context(generate_certa()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )
    runtime = orchestrator.dependencies.resolved_runtime()
    api_base_url = str(runtime.get("api_base_url") or "").rstrip("/")
    base_url = str(runtime.get("base_url") or "").rstrip("/")
    studio_context = build_context_payload(
        orchestrator,
        effective_question=user_effective_question,
        history_messages=history_messages,
        routing=routing,
        pratica_id=str(data.get("pratica_id") or ""),
        fascicolo_id=fascicolo_id,
        mode=mode,
    )
    studio_context = apply_manual_free_web_context(data, studio_context)
    resolved_effective_question = str(studio_context.get("effective_question") or user_effective_question).strip() or "Richiesta operativa"
    direct_guard_reply = ""
    if not _should_bypass_documentary_source_guard(studio_context):
        direct_guard_reply = orchestrator.dependencies.build_unverified_pdf_reply(
            resolved_effective_question,
            studio_context.get("verified_legal_references") or studio_context.get("sources") or [],
        )
        if not direct_guard_reply:
            direct_guard_reply = clean_spaces(studio_context.get("answer_guardrail_message"))
    if direct_guard_reply:
        def generate_direct():
            yield f"data: {json.dumps({'token': direct_guard_reply})}\n\n"
            yield "data: [DONE]\n\n"

        return Response(
            stream_with_context(generate_direct()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    bounded_payload = build_bounded_http_payload(
        user=user,
        studio=studio,
        data=data,
        current_user_message=current_user_message,
        resolved_effective_question=resolved_effective_question,
        studio_context=studio_context,
        attachments=attachments,
    )
    if bounded_payload:
        def generate_bounded():
            yield f"data: {json.dumps({'payload': bounded_payload})}\n\n"
            yield "data: [DONE]\n\n"

        return Response(
            stream_with_context(generate_bounded()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    if not _raw_chat_allowed(data):
        direct_answer = _raw_chat_blocked_message()

        def generate_blocked():
            yield f"data: {json.dumps({'token': direct_answer})}\n\n"
            yield "data: [DONE]\n\n"

        return Response(
            stream_with_context(generate_blocked()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    allow_web_search = bool(data.get("allow_web_search")) or bool(data.get("web_search"))
    language_guidance = orchestrator.dependencies.build_language_guidance(
        question=resolved_effective_question,
        social_prefix=social_prefix,
        research_strategy=str(studio_context.get("research_strategy") or "").strip(),
        focus_topic=str(studio_context.get("focus_topic") or "").strip(),
        web_execution_requested=bool(studio_context.get("web_execution_requested")) or bool(followup.is_web_request) or allow_web_search,
        is_daily_overview=bool(routing.is_daily_overview),
    )
    stream_opening_line = str(language_guidance.opening_line or "").strip() or social_prefix
    rewrite_last_user_message = bool(followup.reused_previous_topic or routing.reused_previous_topic)
    llm_messages = (
        messages_with_effective_question(
            messages,
            effective_question=resolved_effective_question,
            original_question=current_user_message,
        )
        if rewrite_last_user_message
        else [dict(item or {}) for item in messages]
    )
    studio_prompt_block = str(studio_context.get("prompt_block", "") or "").strip()
    studio_prompt_block = "\n\n".join(
        block
        for block in [
            studio_prompt_block,
            page_context_prompt_block(data),
            routing_prompt_block(routing, opening_line=stream_opening_line),
            followup_prompt_block(followup, free_web_enabled=bool(studio_context.get("free_web_enabled"))),
            str(language_guidance.prompt_block or "").strip(),
        ]
        if block
    )
    system_content = orchestrator.dependencies.build_prompt(
        question=resolved_effective_question,
        fascicolo_id=fascicolo_id,
        messages=history_messages,
        studio_context=studio_prompt_block,
        social_prefix="",
        social_kind=routing.social_kind,
        opening_line="",
    )

    payload = orchestrator.llm_provider.build_chat_payload(
        runtime=runtime,
        llm_messages=llm_messages,
        system_content=system_content,
    )

    try:
        audit_trace(
            query=current_user_message or "Richiesta assistente PCT",
            prompt_question=resolved_effective_question,
            engine_ids=studio_context.get("engine_ids") or [],
            source_ids=studio_context.get("source_ids") or [],
            ai_model=str(runtime.get("chat_model") or "mistral"),
            result_summary="Richiesta inviata all'assistente Lex.",
            warning="Risposta generativa locale: verificare sempre le fonti ufficiali prima dell'uso professionale.",
        )
    except Exception:
        current_app.logger.exception("Errore audit assistente_chat")

    metrics_registry = current_app.extensions.get("runtime_metrics")
    started_at = monotonic()
    generator = orchestrator.llm_provider.stream_chat(
        requests_module=orchestrator.dependencies.requests_module,
        api_base_url=api_base_url,
        payload=payload,
        base_url=base_url,
        opening_line=stream_opening_line,
        on_first_token=(
            (lambda elapsed_ms: metrics_registry.observe_lex_first_token(elapsed_ms))
            if metrics_registry is not None
            else None
        ),
        started_at=started_at,
    )
    return Response(
        stream_with_context(generator()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
