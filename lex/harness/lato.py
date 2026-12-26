"""Lato della parte assistita: chi agisce (creditore, locatore, attore, lavoratore, condomino, danneggiato, consumatore)
o chi subisce (debitore, esecutato, conduttore intimato, ingiunto, terzo, datore convenuto, condominio convenuto,
responsabile del sinistro, venditore, locatore a cui si chiede la restituzione).

Lo stesso oggetto (decreto ingiuntivo, precetto, pignoramento, sfratto) chiede strumenti opposti secondo il lato: il
creditore notifica il decreto, il debitore si oppone entro quaranta giorni; il creditore pignora, l'esecutato si oppone
(artt. 615, 617, 619 c.p.c.) o chiede la conversione (art. 495 c.p.c.). Qui si legge il lato dal testo e, per ogni famiglia
di strumenti, si sa quale regola risponde per ciascun lato.
"""
from __future__ import annotations

import re

from .norme import piano

ATTIVO, PASSIVO = "attivo", "passivo"

_PASSIVO = (r"(?:mi|ci|gli|le|lo|la) (?:hanno|ha|e stato|e stata|sono stati|sono state) (?:notificat|pignorat|citat|intimat|"
            r"sfrattat|ingiunt|chiest|bloccat|sequestrat)|notificato(?:mi|ci|gli)\b|ho ricevuto|abbiamo ricevuto|ha ricevuto|hanno ricevuto|"
            r"(?:mi|ci|gli|le) e (?:arrivat|stat[oa] notificat)|(?:mi|ci|gli|le) sono arrivat|siamo stati citati|sono stat[oa] citat|"
            r"contro di (?:me|noi|lui|lei)|debitor\w* esecutat|\besecutat[oa]\b|\bconvenut[oa]\b|\bintimat[oa]\b|\bingiunt[oa]\b|"
            r"opporc|oppormi|opporsi|vero proprietari|(?:fare|proporre|presentare|fatto|proposto) (?:l )?opposizion|difender|difenderci|difendermi|terzo proprietari|beni (?:miei|nostri|di mia proprieta)|"
            r"pignoramento subito|che si difende|assisto il debitore|assisto il conduttore|assisto l esecutato|di mia proprieta|"
            r"di nostra proprieta|sono (?:il|la) terz[oa]|(?:i beni|l auto|i mobili|la macchina) (?:sono|e) mi[eao]|sono miei|"
            r"pagare per evitare|evitare (?:la vendita|l asta|la vendita all asta)|conversione del pignoramento|"
            r"pignoramento (?:della|sulla|dello|sullo|del) (?:mia|mio) (?:casa|pensione|stipendio|conto|abitazione)|"
            r"(?:mi|ci|gli|le) (?:stanno|vogliono) pignorar|(?:al|alla) (?:mio |mia |nostro |nostra )?(?:cliente|assistit[oa]|societa) (?:e|sono) (?:arrivat|stat[oa] notificat)|"
            r"e arrivat\w* (?:un|una|il|la|lo) (?:decreto|precetto|pignorament|atto|intimazion|citazion|cartella|sfratt)")
_ATTIVO = (r"recuper\w* (?:il |un |del )?credit|recuper\w* (?:i soldi|le somme|il dovuto|quanto)|come (?:lo |li )?recuper|voglio (?:agire|fare causa|ottenere|chiedere|riavere|pignorare)|vogliamo (?:agire|pignorare|recuperare)|"
           r"possiamo pignorar|pignorargli|pignorarle|(?:non mi|non ci|non gli|non le) (?:paga|ha pagato|restituisce)|"
           r"il (?:mio |nostro )?debitore non|fattur\w* non pagat|non (?:ha|hanno) pagato|insolut|provvisori\w* esecuzion|"
           r"esecuzion\w* provvisori|devo (?:ricevere|incassare)|vant\w* un credito|creditor\w* (?:procedent|assistit)|"
           r"assisto il creditore|assisto il locatore|che agisce|far valere il credito|riavere (?:la casa|l immobile|i soldi)")

# Famiglie di strumenti con la regola di ripiego per ciascun lato (la prima regola dell'elenco che risponde per quel lato).
FAMIGLIE: dict[str, dict[str, tuple[str, ...]]] = {
    "monitorio": {ATTIVO: ("decreto_ingiuntivo", "notifica_decreto_ingiuntivo", "mon_ricorso_credito", "mon_provvisoria_esecuzione"),
                  PASSIVO: ("opposizione_decreto_ingiuntivo", "mon_opposizione_tardiva", "mon_opposizione_di")},
    "precetto": {ATTIVO: ("termini_precetto",),
                 PASSIVO: ("opposizione_precetto", "opposizione_atti_esecutivi", "es_opposizione_esecuzione")},
    "pignoramento": {ATTIVO: ("pignoramento_terzi", "es_pignoramento_terzi", "es_pignoramento_mobiliare",
                              "es_pignoramento_immobiliare", "ricerca_beni", "es_ricerca_beni"),
                     PASSIVO: ("es_opposizione_esecuzione", "opposizione_atti_esecutivi", "es_opposizione_terzo",
                               "es_conversione_pignoramento")},
    "sfratto": {ATTIVO: ("sfratto_morosita", "procedibilita_locazione", "negoziazione_locazione_inadatta", "rilascio",
                         "sfratto_finita_locazione"),
                PASSIVO: ("sanatoria_morosita", "opposizione_convalida", "opposizione_sfratto_commerciale")},
}
# Famiglie in cui il lato è un ruolo (lavoratore o datore, condomino o condominio, danneggiato o responsabile, consumatore
# o venditore, conduttore o locatore): lo strumento cambia solo dove cambia il rimedio, il termine o il giudice.
FAMIGLIE.update({
    # Lavoratore: impugnazione (60 + 180 giorni, art. 6 l. 604/1966), ricorso e crediti; datore: memoria dell'art. 416 c.p.c.
    "lavoro": {ATTIVO: ("impugnazione_licenziamento", "crediti_lavoro", "lav_crediti", "lav_tfr", "lav_ricorso_414",
                        "lav_mobbing_demansionamento"),
               PASSIVO: ("difesa_datore_lavoro",)},
    # Condomino: impugnazione della delibera (art. 1137 c.c.); condominio convenuto: art. 1131 c.c. e mediazione.
    "condominio": {ATTIVO: ("impugnazione_delibera", "dr_revoca_amministratore"), PASSIVO: ("difesa_condominio",)},
    # Danneggiato: richiesta all'assicuratore (artt. 145 e 148 d.lgs. 209/2005); responsabile: artt. 1913 e 1917 c.c.
    "sinistro": {ATTIVO: ("sinistro_stradale", "rc_sinistro", "rc_negoziazione_sinistri"), PASSIVO: ("sinistro_responsabile",)},
    # Consumatore: rimedi dell'art. 135-bis cod. consumo; venditore: regresso entro un anno (art. 134 cod. consumo).
    "garanzia": {ATTIVO: ("garanzia_conformita", "cons_garanzia"), PASSIVO: ("garanzia_venditore",)},
    # Conduttore: restituzione entro sei mesi dalla riconsegna (art. 13 l. 431/1998); locatore: eccezione di decadenza.
    "canone": {ATTIVO: ("restituzione_canone_non_registrato", "loc_canone_nero"), PASSIVO: ("locatore_canone_nero",)},
})
_FAMIGLIA_DI = {r: (fam, lato) for fam, lati in FAMIGLIE.items() for lato, regole in lati.items() for r in regole}

# Ruoli per famiglia (testo senza accenti e apostrofi, come da piano()): (chi agisce, chi subisce).
_CLIENTE = r"(?:il |la )?(?:mio |mia |nostro |nostra )?(?:client\w*|assistit\w*)"
RUOLI: dict[str, tuple[str, str]] = {
    "lavoro": (
        r"\b(?:sono|ero|e|era) (?:un[ao]? |una )?(?:lavorat|dipendent|operai|impiegat|commess|camerier|badante|colf|"
        r"apprendist|autista|magazzinier)|mi (?:hanno|ha) licenziat|sono stat[oa] licenziat|" + _CLIENTE + r" (?:e stat[oa] "
        r"licenziat|e (?:un[ao]? |una )?(?:lavorat|dipendent|operai|impiegat))|(?:il|la) (?:mio|mia) (?:ex )?(?:datore|"
        r"datrice|titolare|capo|azienda)|assisto (?:il|la|un|una) (?:lavorat|dipendent)|non mi (?:pagano|hanno pagato|paga|ha "
        r"pagato) (?:lo stipendio|gli (?:ultimi )?stipendi|il tfr|gli straordinari|la tredicesima)|(?:il|l) (?:ex )?datore"
        r"(?: di lavoro)? (?:non )?mi\b|mi (?:deve|devono) (?:lo stipendio|gli stipendi|il tfr)|(?:mi sono|sono) dimess",
        r"(?:assisto|rappresento|difendo) (?:il|la|l|una|un) (?:datore|datrice|azienda|societa|srl|s r l|ditta|impresa|"
        r"cooperativa)|(?:la|una) (?:societa|ditta|azienda|impresa) che (?:assisto|rappresento|difendo)|titolare,? "
        r"(?:mia|mio|nostra|nostro) client|ricorso (?:ex )?(?:art\.? ?)?414 (?:da parte|di|del|della|dell)|"
        r"(?:dipendent|lavorat|operai|commess|impiegat|camerier|apprendist|autista|magazzinier)\w*[^.]{0,80}(?:ha|hanno) "
        r"(?:mandato|inviato|notificato|depositato|proposto|fatto)[^.]{0,40}(?:impugnazion|ricorso|lettera|diffida|causa)|(?:sono|siamo) (?:il|la|i|l) "
        r"(?:datore|datrice|titolar|amministrator\w* unic|legale rappresentant)|(?:ho|abbiamo|ha) licenziato (?:un|una|il|la|l)|"
        r"(?:un|una|il|la|l|un mio|una mia|il mio|la mia|un nostro|una nostra) (?:ex )?(?:dipendent|lavorat|operai|commess|"
        r"impiegat|camerier|apprendist|autista|magazzinier)\w*[^.]{0,80}(?:mi|ci|gli|le) (?:ha|hanno) (?:impugnat|fatto "
        r"causa|notificat|citat|chiest|contestat|denunciat|mandat|inviat)|(?:ricorso|impugnazione|lettera)[^.]{0,30}(?:del|di "
        r"un|di una|della|dell) (?:mio |mia |nostro |nostra )?(?:ex )?(?:dipendent|lavorat|operai|camerier|commess)"),
    "condominio": (
        r"\b(?:sono|e) (?:un[ao]? |una )?condomin|assisto (?:un|una|il|la) condomin|" + _CLIENTE + r",? (?:e )?condomin|"
        r"(?:ho|ha|abbiamo) votato contro|(?:ero|era|eravamo) assent\w* all assemblea|(?:mi sono|si e) astenut",
        r"(?:sono|faccio) l amministrat|il condominio che (?:rappresento|assisto|amministro|difendo)|(?:chiamat|convocat)\w* "
        r"in mediazione da (?:un|una|alcuni) condomin|amministro (?:il|un|lo|questo) (?:condomin|stabile|palazzo)|assisto (?:il|l) "
        r"(?:condominio|amministrat)|(?:un|il|la|una|alcuni) condomin\w*[^.]{0,80}(?:ha|hanno) (?:impugnat|fatto causa|citat|"
        r"notificat|avviato la mediazione|chiesto la revoca|depositato)|citazione contro il condominio|contro il condominio|"
        r"(?:il|al) condominio (?:e stato citato|ha ricevuto|e convenuto)"),
    "sinistro": (
        r"(?:sono|e) stat[oa] (?:tamponat|investit|urtat)|mi (?:hanno|ha) (?:tamponat|investit|urtat)|" + _CLIENTE +
        r" (?:e stat[oa] (?:tamponat|investit|urtat)|ha subito)|ho subito (?:un|il) (?:sinistro|incidente|tamponamento|danno)|"
        r"assisto il danneggiat|(?:voglio|vogliamo|vuole) (?:chiedere|ottenere) (?:il )?risarciment|"
        # «A chi chiede i danni?», «chi mi paga i danni?», «come chiediamo i danni?»: chi chiede è il danneggiato
        # (prova a voce del 25/12/2026).
        r"a chi (?:chied\w*|domand\w*|(?:devo|deve|dobbiamo|possiamo|posso|puo) chiedere)[^.?]{0,20}"
        r"(?:i danni|danni|il risarciment|risarciment)|chi (?:mi|ci|gli|le) (?:paga|pagher\w*|risarcisc\w*|rimbors\w*)|"
        r"come (?:chied\w*|ottien\w*|otteng\w*|otteniamo|ottenere) (?:i |il )?(?:danni|risarciment)",
        r"\b(?:ho|abbiamo) (?:tamponat|investit|urtat)|(?:mio|mia) (?:padre|madre|figli\w*|marito|moglie|fratello|sorella) ha "
        r"(?:tamponat|investit|urtat|causato)|assisto (?:il|la) conducente che ha (?:causato|tamponat|investit|urtat)|"
        r"(?:chiede|chiedono|vuole|vogliono|pretende)[^.]{0,40}(?:danni|risarciment|soldi)[^.]{0,20}(?:a mio|a mia|al mio|"
        r"alla mia|da me|da noi)|(?:ho|abbiamo|ha) causato (?:un|l|il) (?:incidente|sinistro|"
        r"tamponamento)|per colpa mia|" + _CLIENTE + r" ha (?:tamponat|investit|urtat|causato)|assisto (?:il|la) "
        r"(?:responsabil|conducente responsabil|assicurat)|(?:mi|ci|gli|le) (?:chiede|chiedono|ha chiesto|hanno chiesto|"
        r"pretende) (?:il |un )?(?:risarciment|i danni|danni|\d)"),
    "garanzia": (
        r"\b(?:ho|abbiamo) (?:comprato|acquistato)|" + _CLIENTE + r" ha (?:comprato|acquistato)|(?:sono|e) (?:un[ao]? |una )?"
        r"consumator|assisto (?:il|un|la|una) consumator|\b(?:comprat|acquistat)[oaie] (?:da|dal|dalla|dallo|in|nel|nella|al|"
        r"alla|online|on line|su)\b",
        r"(?:il|nel|al|dal) (?:mio|nostro) (?:negozio|punto vendita|e.?commerce|sito|concessionari|shop)|(?:il|la) "
        r"(?:client\w*|acquirent\w*) (?:ci |mi )?(?:reclama|pretende|contesta)|(?:ho|abbiamo) (?:un|una) "
        r"(?:negozio|punto vendita|concessionari|ferramenta|rivendita)|(?:ho|abbiamo) vendut|(?:sono|siamo) (?:il|la|i) "
        r"(?:venditor|rivenditor)|assisto (?:il|la|un|una) (?:venditor|rivenditor|negozio|concessionari)|(?:un|una) "
        r"(?:cliente|acquirente|consumator\w*)[^.]{0,80}(?:\bpretende\b|\breclama\b|\bcontesta\b|(?:ci|mi|ce lo|me lo) "
        r"(?:chiede|ha chiesto)\b)"),
    "canone": (
        r"\b(?:sono|ero) (?:l |il |la |un |una )?(?:ex )?(?:inquilin|conduttor|affittuari)|" + _CLIENTE + r",? (?:ex )?"
        r"(?:inquilin|conduttor)|assisto (?:il|la|l) (?:ex )?(?:conduttor|inquilin)|(?:ho|abbiamo) pagato (?:in nero|oltre)|"
        r"pagavo|pagavamo",
        r"\b(?:sono|ero) (?:il|la) (?:proprietari|locator|padron)|assisto (?:il|la) (?:locator|proprietari)|(?:l|il|la|un|una) "
        r"(?:ex )?(?:inquilin|conduttor)\w*[^.]{0,80}(?:mi|ci|gli|le) (?:chiede|chiedono|ha chiesto|pretende|reclama|ha fatto "
        r"causa|ha citato|ha notificato)|(?:ho|abbiamo) affittat|(?:il )?(?:mio|nostro) (?:ex )?inquilin"),
}
# Ruoli di chi agisce o subisce nella locazione, usati per lo sfratto quando le formule generali non bastano.
_SFRATTO = (r"assisto (?:il|la) (?:locator|proprietari)|\b(?:sono|siamo) (?:il|la|i) (?:proprietari|locator)|(?:il )?(?:mio|"
            r"nostro) inquilin|(?:ho|abbiamo) affittat",
            r"\b(?:sono|siamo) (?:l |il |la |un |una |gli )?(?:inquilin|conduttor|affittuari)|assisto (?:il|la|l) "
            r"(?:conduttor|inquilin)|(?:il|la) (?:mio|mia) (?:proprietari|padron)\w* di casa|(?:il|la) (?:proprietari|"
            r"locator|padron)\w*[^.]{0,40}(?:mi|ci|gli|le) (?:ha|hanno) (?:intimat|notificat|citat|mandat)")


def _ruolo(t: str, attivo: str, passivo: str) -> str | None:
    p, a = re.search(passivo, t) is not None, re.search(attivo, t) is not None
    if p and not a:
        return PASSIVO
    if a and not p:
        return ATTIVO
    return None


# Il ruolo scritto dall'avvocato nell'intestazione della richiesta («Parte assistita: Mario Rossi (lavoratore licenziato)»,
# «assisto il debitore ingiunto»): per ogni famiglia, le parole di chi agisce e di chi subisce.
_RUOLI_DICHIARATI: dict[str, tuple[str, str]] = {
    "monitorio": (r"creditor|ricorrent|opposto\b|oppost[ao]\b", r"debitor|ingiunt|opponent|intimat"),
    "precetto": (r"creditor|procedent|intimante|opposto\b|oppost[ao]\b", r"debitor|intimat[oa]\b|opponent|esecutat|precettat"),
    "pignoramento": (r"creditor|procedent|opposto\b|oppost[ao]\b", r"debitor|esecutat|opponent|terz[oa]\b"),
    "sfratto": (r"locator|locatric|proprietari|intimante", r"conduttor|conduttric|inquilin|intimat[oa]\b|affittuari"),
    "lavoro": (r"lavorat|dipendent|operai|impiegat|licenziat", r"dator|datric|aziend|societa (?:convenuta|resistente)|resistent"),
    "condominio": (r"condomin[oaie]\b(?! convenut)|attor|attric", r"condominio|amministrat"),
    "sinistro": (r"danneggiat|trasportat|pedone", r"responsabil|assicurat[oa]\b|convenut"),
    "garanzia": (r"consumator|acquirent|comprator|compratric", r"venditor|venditric|rivenditor|negozi|concessionari"),
    "canone": (r"conduttor|conduttric|inquilin", r"locator|locatric|proprietari"),
}
_INTESTAZIONE = re.compile(r"parte assistita[^()\n]{0,120}\(([^)]{2,120})\)")


_ASSISTENZA_DICHIARATA = re.compile(
    r"(?<!non )\b(?:assisto|assistiamo|rappresento|rappresentiamo|difendo|difendiamo)"
    r" (?:(?:il|la|lo|l|i|gli|le|un|una) )?(?:(?:mio|mia|nostro|nostra) )?([a-z]+)"
)


def lato_dichiarato(testo: str, fam: str | None) -> str | None:
    """Legge prima l'intestazione, poi le dichiarazioni esplicite di assistenza."""
    if fam not in _RUOLI_DICHIARATI:
        return None
    t = piano(testo)
    m = _INTESTAZIONE.search(t)
    if m:
        lato = _ruolo(m.group(1), *_RUOLI_DICHIARATI[fam])
        if lato:
            return lato
    dichiarati = {
        ruolo for m in _ASSISTENZA_DICHIARATA.finditer(t)
        if (ruolo := _ruolo(m.group(1), *_RUOLI_DICHIARATI[fam])) is not None
    }
    return next(iter(dichiarati)) if len(dichiarati) == 1 else None


def lato_della_parte(testo: str, fam: str | None = None) -> str | None:
    """Lato della parte assistita. Nelle famiglie a ruoli (RUOLI) decidono solo le formule del ruolo: «ho ricevuto la
    lettera di licenziamento» è il lavoratore che agisce, non chi subisce la causa."""
    t = piano(testo)
    dichiarato = lato_dichiarato(testo, fam)
    if dichiarato:
        return dichiarato
    if fam == "garanzia":
        # Il reclamo può descrivere l'acquisto del cliente: conta chi è assistito.
        assistito = _ruolo(
            t,
            r"\bassisto (?:il|la|un|una) (?:consumator|acquirent)|\bsono (?:il|la|un|una) consumator",
            r"\bassisto (?:il|la|un|una) (?:venditor|rivenditor|negozi|concessionari)|"
            r"\b(?:sono|siamo) (?:il|la|i|un|una) (?:venditor|rivenditor)",
        )
        if assistito:
            return assistito
    if fam in RUOLI:
        return _ruolo(t, *RUOLI[fam])
    generale = _ruolo(t, _ATTIVO, _PASSIVO)
    if generale is None and fam == "sfratto":
        return _ruolo(t, *_SFRATTO)
    return generale


def famiglia(regola: str) -> tuple[str, str] | None:
    return _FAMIGLIA_DI.get(regola)


# ------------------------------------------------------------------------------------------------------------------
# Lato in ogni processo a due parti (collaudo in chat del 06/12/2026).
#
# Le nove famiglie di sopra coprono gli strumenti in cui lo stesso oggetto ha due rimedi. Ma ogni azione ha una parte che
# la propone e una che la subisce: il convenuto in un'azione di risoluzione, il coniuge a cui è chiesto l'assegno, il
# donatario convenuto in riduzione, il Comune resistente al TAR, l'imputato non devono ricevere lo strumento della
# controparte. Qui ogni regola «di chi agisce» sta in una famiglia processuale con la regola di difesa di quel rito; il
# lato si legge solo da formule scritte del processo (convenuto, resistente, imputato, «mi costituisco», «eccepisco»):
# «ho ricevuto il diniego» è ancora chi deve agire.
PROCESSI: dict[str, dict[str, tuple[str, ...]]] = {
    # Rito ordinario di cognizione: difesa con comparsa di risposta (artt. 166 e 167 c.p.c.).
    "civile": {ATTIVO: ("civ_citazione", "con_risoluzione", "con_risarcimento_inadempimento", "con_annullamento", "con_nullita",
                        "con_rescissione", "con_esecuzione_2932", "con_recesso", "caparra_confirmatoria", "recesso_contratto",
                        "diffida_1454", "vizi_appalto", "rc_responsabilita_sanitaria", "rc_cose_in_custodia", "rc_diffamazione",
                        "rc_attivita_pericolose", "suc_riduzione", "suc_petizione_eredita", "suc_divisione", "dr_negatoria",
                        "dr_confessoria", "dr_usucapione", "dr_regolamento_confini", "soc_impugnazione_delibere",
                        "soc_responsabilita_amministratori", "ban_usura", "ban_anatocismo", "pos_reintegrazione",
                        "pos_manutenzione", "pos_nuova_opera_danno_temuto", "cau_700", "cau_sequestro",
                        "sequestro_conservativo", "sequestro_ante_causam", "rito_semplificato", "lite_condominio",
                        "consumatore", "cons_clausole_vessatorie", "cons_pratiche_scorrette"),
               PASSIVO: ("con_difesa_inadempimento", "suc_difesa_riduzione", "comparsa_risposta")},
    # Rito unificato delle persone, dei minorenni e delle famiglie: comparsa del convenuto (art. 473-bis.16 c.p.c.).
    "famiglia": {ATTIVO: ("separazione_giudiziale", "fam_separazione", "fam_divorzio_immediato", "divorzio_tempi",
                          "fam_mantenimento", "modifica_condizioni", "fam_modifica_condizioni", "fam_affidamento_figli",
                          "figlio_maggiorenne"),
                 PASSIVO: ("fam_difesa_convenuto",)},
    # Rito del lavoro per il pubblico impiego e le altre azioni del lavoratore: memoria dell'art. 416 c.p.c.
    "lavoro_rito": {ATTIVO: ("ricorso_dipendente_pubblico", "pi_carta_docente", "pi_abuso_termine", "pi_ricostruzione_carriera",
                             "pi_differenze_retributive", "lav_decreto_ingiuntivo", "lav_conciliazione_rinunce"),
                    PASSIVO: ("difesa_datore_lavoro",)},
    # Processo amministrativo: costituzione delle parti intimate (art. 46 c.p.a.).
    "amministrativo": {ATTIVO: ("ricorso_tar", "appalti_120", "accesso_atti", "silenzio", "motivi_aggiunti", "amm_sospensiva",
                                "ottemperanza", "permesso_soggiorno", "ricorso_straordinario"),
                       PASSIVO: ("amm_costituzione_resistente",)},
    # Processo penale: gli strumenti della persona offesa non sono quelli dell'indagato o dell'imputato.
    "penale": {ATTIVO: ("pen_parte_civile", "pen_querela", "termine_querela", "pen_opposizione_archiviazione"),
               PASSIVO: ("pen_omicidio_stradale", "pen_difesa_querelato", "pen_riesame", "pen_messa_alla_prova",
                         "pen_patteggiamento", "pen_abbreviato", "pen_oblazione", "pen_tenuita", "pen_condotte_riparatorie",
                         "pen_opposizione_decreto_penale")},
    # Previdenza e tributario: chi agisce è il privato; l'ente resistente non ha una regola di difesa (si dichiara).
    "previdenza": {ATTIVO: ("prev_atp_obbligatorio", "prev_ricorso_amministrativo", "prev_ricorso_giudiziale"), PASSIVO: ()},
    "tributario": {ATTIVO: ("ricorso_tributario", "sospensione_tributaria", "reclamo_mediazione_tributaria"), PASSIVO: ()},
}
_PROCESSO_DI = {r: (fam, lato) for fam, lati in PROCESSI.items() for lato, regole in lati.items() for r in regole}
# Le famiglie a ruoli hanno già la loro difesa: valgono anche per il controllo finale del lato.
DIFESA_DEL_RITO = {"civile": "comparsa_risposta", "famiglia": "fam_difesa_convenuto", "lavoro_rito": "difesa_datore_lavoro",
                   "amministrativo": "amm_costituzione_resistente", "lavoro": "difesa_datore_lavoro",
                   "condominio": "difesa_condominio", "sinistro": "sinistro_responsabile", "garanzia": "garanzia_venditore",
                   "canone": "locatore_canone_nero"}

_ASSISTE = r"(?:assisto|assistiamo|rappresento|rappresentiamo|difendo|difendiamo|tutelo|seguo|patrocino)"
_ART = r"(?:il |la |lo |l |i |gli |le |un |una |uno )?(?:mio |mia |nostro |nostra |miei |nostri )?"
# Parole del processo che dicono, da sole, che la parte assistita è quella contro cui l'azione è proposta.
_SUBISCE_IL_PROCESSO = (
    _ASSISTE + r" " + _ART + r"(?:[a-z]+ ){0,3}?(?:convenut|resistent|intimat|appellat|controricorrent|controinteressat|"
    r"chiamat\w* in causa|chiamat\w* in giudizio)|"
    r"\b(?:sono|siamo|e|era|risulta) (?:il |la |i |stat[oaie] )?(?:convenut|resistent|citat\w* in giudizio|chiamat\w* in causa)|"
    r"\bcome (?:convenut|resistent|intimat|appellat)|\bparte (?:convenuta|resistente|intimata|appellata)|"
    r"(?:mi|ci|gli|le) (?:e stat[oa]|hanno|ha) notificat\w* (?:un |una |l |il |la )?(?:atto di citazione|citazione|ricorso)|"
    r"(?:citazione|ricorso)[^.]{0,40}notificat\w* (?:a me|a noi|al(?:la|lo|l)? (?:mi[oa] |nostr[oa] )?(?:client|assistit|societa|ente|"
    r"comune)\w*)|(?:per )?oppor(?:mi|ci|si) (?:alla domanda|alla richiesta|al ricorso) (?:dell |della |del |di )?(?:attor|attric|"
    r"ricorrent|controparte|legittimari|mogli|marit|ex )|come (?:mi|ci) (?:difendo|difendiamo) (?:in giudizio|dalla domanda|dal ricorso|"
    r"dalla citazione)|come (?:eccepisco|eccepiamo|resisto|resistiamo)|(?:quali|che) eccezioni (?:posso|possiamo|devo|"
    r"dobbiamo|sollev)|entro quando (?:mi|ci) (?:costituisco|costituiamo)(?! (?:come )?parte civile)|"
    r"(?:devo|dobbiamo|voglio) costituir(?:mi|ci)(?! (?:come )?parte civile)|"
    r"comparsa di (?:costituzione|risposta)|memoria difensiva|\bin (?:mia|nostra|sua) difesa\b|strategia difensiva")
_AGISCE_NEL_PROCESSO = (
    _ASSISTE + r" " + _ART + r"(?:[a-z]+ ){0,2}?(?:attor[ei]\b|attric|ricorrent|appellant|istant|legittimari\w* (?:les|pretermess)|"
    r"persona offesa|parte civile|danneggiat)|\b(?:sono|siamo) (?:l |il |la |i |gli )?(?:attor[ei]\b|attric|ricorrent|appellant)|"
    r"(?:voglio|vogliamo|vorrei|devo|dobbiamo|intendo|intendiamo) (?:fare causa|citare|agire in giudizio|proporre (?:ricorso|"
    r"la domanda|l azione)|impugnare|chiedere (?:la risoluzione|la riduzione|il divorzio|la separazione|l assegno))")
# Ruoli propri di ciascun processo: (chi agisce, chi subisce), dopo «assisto/rappresento/difendo» o in prima persona.
_RUOLI_PROCESSO: dict[str, tuple[str, str]] = {
    "civile": (r"legittimari|creditor|compratore che|acquirente che",
               r"donatari\w* convenut|beneficiari\w* convenut|ered\w* convenut|venditor\w* convenut|debitor\w* convenut"),
    "famiglia": (
        r"(?:la moglie|il marito|il coniuge|la madre|il padre) che (?:chiede|vuole chiedere|vuole ottenere)|"
        r"(?:voglio|vuole|vogliamo) (?:chiedere|ottenere) (?:l assegno|il mantenimento|il divorzio|la separazione|l affidamento)",
        r"\ba cui (?:la moglie|il marito|l ex|la ex|il coniuge|l altro genitore|la madre|il padre)[^.]{0,30}(?:chiede|ha chiesto|"
        r"pretende)|(?:la moglie|il marito|l ex moglie|l ex marito|il coniuge|l altro genitore|la madre|il padre|la controparte)"
        r"[^.]{0,40}(?:mi|ci|gli|le) (?:chiede|ha chiesto|pretende|ha notificato|ha depositato)|ha ricevuto il ricorso (?:per|di) "
        r"(?:separazione|divorzio|modifica)|(?:ricorso|domanda) (?:per|di) (?:separazione|divorzio|modifica)[^.]{0,40}"
        r"(?:della moglie|del marito|dell ex|della controparte|dell altro coniuge)"),
    "lavoro_rito": (r"lavorat|dipendent|docent|insegnant|impiegat",
                    r"dator|datric|aziend|amministrazione (?:convenuta|resistente|scolastica)|ministero|ente (?:convenuto|"
                    r"resistente)|societa (?:convenuta|resistente)"),
    "amministrativo": (r"ricorrent|privato che|impresa (?:esclusa|ricorrente)|cittadin\w* che",
                       r"(?:comune|provincia|regione|ministero|ente|amministrazione|asl|azienda sanitaria|universita|"
                       r"stazione appaltante|prefettura|questura|agenzia)(?: [a-z]+){0,3}? (?:resistent|intimat|convenut)|"
                       r"controinteressat|aggiudicatari\w* (?:controinteressat|intimat)"),
    "penale": (r"persona offesa|parte civile|vittima|querelant|danneggiat\w* dal reato",
               r"imputat|indagat|accusat|arrestat|querelat|condannat"),
    "previdenza": (r"assicurat|pensionat|invalid|lavorat", r"\binps\b|\binail\b|ente previdenziale"),
    "tributario": (r"contribuent", r"agenzia delle entrate|ufficio|ente impositore|comune"),
}
# «Parte assistita Mario Rossi (ricorrente)» e «Controparte Comune di X (amministrazione resistente)» nell'intestazione.
_RUOLO_INTESTAZIONE = re.compile(r"\bparte assistita:? [^()]{1,120}?\(([^()]{1,160})\)")
_CONTROPARTE_INTESTAZIONE = re.compile(r"\bcontroparte:? [^()]{1,120}?\([^()]{0,160}\)")
_AGISCE_DICHIARATO = r"ricorrent|attor[ei]\b|attric|appellant|istant"
_SUBISCE_DICHIARATO = r"convenut|resistent|intimat|appellat|controricorrent|controinteressat"
# L'amministrazione o l'ente assistito e detto resistente: «rappresento il Comune resistente», «difendo l'imputato».
_RUOLO_ASSISTITO = re.compile(_ASSISTE + r" " + _ART + r"((?:[a-z]+ ?){1,5})")


def processo(regola: str) -> tuple[str, str] | None:
    """La famiglia processuale della regola e il suo lato; le nove famiglie storiche valgono anche qui."""
    return _PROCESSO_DI.get(regola) or _FAMIGLIA_DI.get(regola)


def lato_nel_processo(testo: str, fam: str) -> str | None:
    """Lato scritto nel testo per una famiglia processuale: solo formule del processo e ruoli dichiarati; se il testo
    dice entrambe le cose, o nessuna, il lato non è scritto."""
    if fam in FAMIGLIE:
        return lato_della_parte(testo, fam)
    t = piano(testo)
    ruoli = _RUOLI_PROCESSO.get(fam, (r"$^", r"$^"))
    # Intestazione strutturata della richiesta: il ruolo scritto fra parentesi accanto alla parte assistita decide; quello
    # della controparte («Comune di Gravina (amministrazione resistente)») descrive l'altra parte e non va letto come nostro.
    intestata = _RUOLO_INTESTAZIONE.search(t)
    if intestata:
        lato = _ruolo(intestata.group(1), ruoli[0] + "|" + _AGISCE_DICHIARATO, ruoli[1] + "|" + _SUBISCE_DICHIARATO)
        if lato is not None:
            return lato
    t = _CONTROPARTE_INTESTAZIONE.sub(" ", t)
    dichiarati ={x for m in _RUOLO_ASSISTITO.finditer(t) if (x := _ruolo(m.group(1), *ruoli)) is not None}
    if len(dichiarati) == 1:
        return next(iter(dichiarati))
    attivo = re.search(_AGISCE_NEL_PROCESSO, t) is not None or re.search(ruoli[0], t) is not None and fam == "famiglia"
    passivo = re.search(_SUBISCE_IL_PROCESSO, t) is not None or (fam in {"famiglia", "civile", "amministrativo"}
                                                                and re.search(ruoli[1], t) is not None)
    if passivo and not attivo:
        return PASSIVO
    if attivo and not passivo:
        return ATTIVO
    return None


def strumento_della_controparte(regola: str, testo: str) -> bool:
    """La regola è lo strumento di un lato del processo e il testo scrive il lato opposto."""
    fam = processo(regola)
    if fam is None:
        return False
    lato = lato_nel_processo(testo, fam[0])
    return lato is not None and lato != fam[1]


def difese_del_processo(regola: str) -> tuple[str, ...]:
    """Le regole di chi subisce nella famiglia processuale della regola (prima le specifiche, poi quella del rito)."""
    fam = processo(regola)
    if fam is None:
        return ()
    nomi = (PROCESSI.get(fam[0]) or FAMIGLIE[fam[0]])[PASSIVO]
    rito = DIFESA_DEL_RITO.get(fam[0])
    return tuple(dict.fromkeys([*nomi, *([rito] if rito else [])]))


def subisce_il_processo(testo: str, fam: str) -> bool:
    return lato_nel_processo(testo, fam) == PASSIVO


_CALCOLO_ESPLICITO = re.compile(r"^\s*(?:calcola\w*|simula\w*|quanto fa|quanto fanno|fammi il (?:calcolo|conto))\b")


def difesa_dichiarata(testo: str) -> bool:
    """Chi scrive dichiara di assistere la parte che subisce (datore convenuto, amministrazione resistente, convenuto,
    imputato, condominio, venditore, responsabile) e non chiede un conteggio esplicito: i calcolatori dei termini di chi
    agisce (impugnazione del licenziamento, termine per ricorrere) non devono rispondere prima del controllo del lato."""
    if _CALCOLO_ESPLICITO.search(piano(testo)):
        return False
    return any(lato_nel_processo(testo, fam) == PASSIVO for fam in (*RUOLI, *PROCESSI))


def regole_del_lato(fam: str, lato: str) -> tuple[str, ...]:
    return FAMIGLIE[fam][lato]


_GENERICA = r"cosa (?:fare|faccio|facciamo|possiamo fare|posso fare|devo fare|dobbiamo fare)|come (?:procedere|procedo|procediamo|ci muoviamo|mi muovo|agire|agiamo)|che fare|rimedi|quali (?:strade|azioni)|che (?:possibilita|tutele)"
_SCELTA = {"monitorio": ("assisto il creditore che ha chiesto o vuole chiedere il decreto ingiuntivo",
                         "assisto il debitore che ha ricevuto il decreto ingiuntivo"),
           "precetto": ("assisto il creditore che ha notificato il precetto", "assisto il debitore che ha ricevuto il precetto"),
           "pignoramento": ("assisto il creditore che vuole pignorare", "assisto il debitore o il terzo che ha subito il pignoramento"),
           "sfratto": ("assisto il locatore che agisce", "assisto il conduttore che si difende"),
           "lavoro": ("assisto il lavoratore", "assisto il datore di lavoro"),
           "condominio": ("assisto un condomino", "assisto il condominio, cioè l'amministratore"),
           "sinistro": ("assisto il danneggiato", "assisto il conducente responsabile del sinistro"),
           "garanzia": ("assisto il consumatore che ha comprato il bene", "assisto il venditore del bene"),
           "canone": ("assisto il conduttore che ha pagato oltre il canone", "assisto il locatore a cui si chiede la restituzione")}


def scelte_sul_lato(domanda: str, regola: str) -> list[str] | None:
    """Due domande complete (lato attivo e lato passivo) se il lato non si capisce e la domanda è generica."""
    fam = famiglia(regola)
    # Le regole di difesa si riconoscono già da parole della difesa (opposizione tardiva, sanatoria): si chiede solo
    # quando ha vinto lo strumento di chi agisce senza che il testo dica chi si assiste.
    if fam is None or fam[1] == PASSIVO or lato_della_parte(domanda, fam[0]) is not None or not re.search(_GENERICA, piano(domanda)):
        return None
    attivo, passivo = _SCELTA[fam[0]]
    base = domanda.strip()
    return [f"{base} ({attivo})", f"{base} ({passivo})"]
