"""Regole di contratti, responsabilità civile, successioni e diritti reali: 5 frasi libere per regola."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import controlla

CASI = [
    ("Il fornitore di software non ha mai consegnato il programma: possiamo sciogliere il contratto?", "con_risoluzione"),
    ("Risoluzione per inadempimento: un ritardo di una settimana basta?", "con_risoluzione"),
    ("Prepara la citazione per la risoluzione del contratto di fornitura per inadempimento del venditore.", "con_risoluzione"),
    ("Dopo la risoluzione del contratto il venditore deve restituire gli acconti?", "con_risoluzione"),
    ("Abbiamo chiesto l'adempimento ma la controparte non paga: possiamo ora chiedere la risoluzione?", "con_risoluzione"),
    ("Il nonno ha venduto il podere a un terzo del suo valore perché aveva bisogno di soldi per le cure: si può rescindere?", "con_rescissione"),
    ("Entro quando si propone la rescissione per lesione ultra dimidium?", "con_rescissione"),
    ("Contratto firmato in stato di pericolo per pagare un riscatto: è rescindibile?", "con_rescissione"),
    ("Prepara la domanda di rescissione del contratto concluso approfittando dello stato di bisogno.", "con_rescissione"),
    ("Ho venduto l'auto d'epoca a metà prezzo perché ero in difficoltà: posso tornare indietro?", "con_rescissione"),
    ("La signora ha firmato la donazione mentre era incapace di intendere: possiamo chiedere l'annullamento?", "con_annullamento"),
    ("Il venditore mi ha raggirato sul chilometraggio dell'auto: annullamento del contratto per dolo?", "con_annullamento"),
    ("Entro quanto tempo si chiede l'annullamento di un contratto per errore?", "con_annullamento"),
    ("Prepara la citazione per l'annullamento della vendita firmata sotto minaccia.", "con_annullamento"),
    ("Chi può chiedere l'annullamento di un contratto firmato da un minore?", "con_annullamento"),
    ("La scrittura privata di vendita del terreno non rispetta la forma richiesta: è nulla?", "con_nullita"),
    ("Il contratto è contrario a una norma imperativa: chi può far valere la nullità?", "con_nullita"),
    ("Prepara la citazione per dichiarare la nullità del contratto e riavere i soldi.", "con_nullita"),
    ("L'azione di nullità del contratto si prescrive?", "con_nullita"),
    ("Una clausola nulla rende nullo tutto l'accordo?", "con_nullita"),
    ("Il corriere ha consegnato la merce con due mesi di ritardo e abbiamo perso un cliente: possiamo chiedere il mancato guadagno?", "con_risarcimento_inadempimento"),
    ("Come si quantifica il danno da inadempimento del fornitore se non è provabile esattamente?", "con_risarcimento_inadempimento"),
    ("Prepara la citazione per il risarcimento dei danni da inadempimento contrattuale dell'impresa di pulizie.", "con_risarcimento_inadempimento"),
    ("Il fornitore non ha consegnato i macchinari e la produzione si è fermata: quali danni chiediamo?", "con_risarcimento_inadempimento"),
    ("Se avessimo potuto evitare il danno con un minimo di diligenza il risarcimento si riduce?", "con_risarcimento_inadempimento"),
    ("Mio padre è morto dopo un intervento sbagliato in ospedale: come chiediamo i danni?", "rc_responsabilita_sanitaria"),
    ("Errore diagnostico del medico di base: prima della causa serve l'ATP?", "rc_responsabilita_sanitaria"),
    ("Prepara il ricorso ex 696-bis contro la clinica per il danno da intervento chirurgico.", "rc_responsabilita_sanitaria"),
    ("Possiamo citare direttamente l'assicurazione della struttura sanitaria?", "rc_responsabilita_sanitaria"),
    ("Il medico dipendente dell'ospedale risponde come contratto o come fatto illecito?", "rc_responsabilita_sanitaria"),
    ("Mia madre è caduta in una buca sul marciapiede e si è rotta il femore: il Comune paga?", "rc_cose_in_custodia"),
    ("Il cliente è scivolato sul pavimento bagnato del bar: chi è responsabile?", "rc_cose_in_custodia"),
    ("Prepara la richiesta di risarcimento al Comune per la caduta causata da un tombino sollevato.", "rc_cose_in_custodia"),
    ("Un ramo del parco comunale è caduto sull'auto del cliente: chi risarcisce i danni?", "rc_cose_in_custodia"),
    ("Responsabilità del custode: cosa deve provare chi si è fatto male?", "rc_cose_in_custodia"),
    ("Un concorrente ha pubblicato recensioni false e offensive sul ristorante del cliente: possiamo chiedere i danni?", "rc_diffamazione"),
    ("Diffamazione su un giornale online: risarcimento in sede civile?", "rc_diffamazione"),
    ("Prepara la citazione per il risarcimento del danno da diffamazione su Facebook.", "rc_diffamazione"),
    ("Per una diffamazione a mezzo stampa serve la mediazione prima della causa civile?", "rc_diffamazione"),
    ("Quanto si può chiedere di danno per un articolo diffamatorio?", "rc_diffamazione"),
    ("Mio zio si è preso tutti i beni dell'eredità di mia nonna dicendo di essere l'unico erede: come recupero la mia parte?", "suc_petizione_eredita"),
    ("La petizione di eredità si prescrive?", "suc_petizione_eredita"),
    ("Prepara la citazione per il riconoscimento della qualità di erede e la restituzione dei beni.", "suc_petizione_eredita"),
    ("L'erede apparente ha venduto la casa del defunto: l'acquirente è al sicuro?", "suc_petizione_eredita"),
    ("Il cugino occupa la casa del defunto padre senza alcun titolo: azione dell'erede?", "suc_petizione_eredita"),
    ("Siamo quattro fratelli coeredi e uno blocca la vendita: come si divide l'eredità?", "suc_divisione"),
    ("Voglio uscire dalla comproprietà dell'immobile con mia sorella: posso chiedere la divisione?", "suc_divisione"),
    ("Prepara la citazione per divisione giudiziale dei beni ereditari.", "suc_divisione"),
    ("Per lo scioglimento della comunione ereditaria serve la mediazione?", "suc_divisione"),
    ("La divisione va fatta in natura o il giudice può vendere la casa?", "suc_divisione"),
    ("Il padre ha lasciato tutto con testamento alla nuova compagna: i figli hanno diritto alla legittima?", "suc_riduzione"),
    ("Le donazioni fatte in vita al fratello ledono la mia quota di legittima: cosa faccio?", "suc_riduzione"),
    ("Prepara la citazione per l'azione di riduzione delle disposizioni testamentarie.", "suc_riduzione"),
    ("Il legittimario deve accettare con beneficio d'inventario per agire in riduzione?", "suc_riduzione"),
    ("Sono stato diseredato dal testamento di mia madre: posso impugnarlo?", "suc_riduzione"),
    ("L'amministratore di condominio non presenta il rendiconto da due anni: come lo facciamo revocare?", "dr_revoca_amministratore"),
    ("Revoca giudiziale dell'amministratore di condominio per gravi irregolarità: chi la chiede?", "dr_revoca_amministratore"),
    ("Prepara il ricorso per la revoca dell'amministratore del condominio.", "dr_revoca_amministratore"),
    ("Possiamo mandare via l'amministratore del condominio che non apre il conto corrente condominiale?", "dr_revoca_amministratore"),
    ("Contro il decreto di revoca dell'amministratore di condominio c'è reclamo?", "dr_revoca_amministratore"),
    ("Il vicino pretende una servitù di passaggio sul nostro cortile che non esiste: come ci tuteliamo?", "dr_negatoria"),
    ("Azione negatoria: cosa deve provare il proprietario?", "dr_negatoria"),
    ("Prepara la citazione per accertare l'inesistenza della servitù di veduta.", "dr_negatoria"),
    ("Il confinante usa il nostro viale come se avesse diritto: possiamo farlo smettere?", "dr_negatoria"),
    ("Negatoria servitutis e risarcimento del danno: si possono chiedere insieme?", "dr_negatoria"),
    ("Il proprietario del fondo servente ci impedisce il passaggio con un cancello: come facciamo valere la servitù?", "dr_confessoria"),
    ("Azione confessoria della servitù di acquedotto: presupposti?", "dr_confessoria"),
    ("Prepara la citazione per l'accertamento della servitù di passaggio.", "dr_confessoria"),
    ("La servitù di passaggio è contestata dal nuovo proprietario: chiediamo il riconoscimento?", "dr_confessoria"),
    ("Il vicino blocca la servitù di passaggio con dei vasi: oltre a farli togliere possiamo chiedere i danni?", "dr_confessoria"),
    ("Il cliente coltiva da trent'anni un terreno abbandonato: può diventarne proprietario per usucapione?", "dr_usucapione"),
    ("Usucapione abbreviata di dieci anni: quali requisiti?", "dr_usucapione"),
    ("Prepara la citazione per l'accertamento dell'usucapione ventennale del box.", "dr_usucapione"),
    ("Per l'usucapione serve prima la mediazione?", "dr_usucapione"),
    ("Mio nonno possiede da oltre venti anni la casa dei cugini: che azione?", "dr_usucapione"),
    ("Il confine tra il nostro uliveto e quello del vicino è incerto: come lo stabiliamo?", "dr_regolamento_confini"),
    ("Il vicino ha spostato i paletti di confine di un metro: cosa facciamo?", "dr_regolamento_confini"),
    ("Prepara la citazione per regolamento di confini.", "dr_regolamento_confini"),
    ("Nel regolamento di confini valgono le mappe catastali?", "dr_regolamento_confini"),
    ("Apposizione di termini tra fondi contigui: chi paga?", "dr_regolamento_confini"),
    # Prova a voce del 25/12/2026: Lex chiedeva di scegliere fra difesa del condominio e impugnazione della delibera.
    ("Il condominio può vietarmi di tenere il cane?", "dr_animali_condominio"),
    ("Il regolamento condominiale vieta di tenere gatti negli appartamenti: è valido?", "dr_animali_condominio"),
    ("L'amministratore mi ha scritto che nel condominio non si possono tenere cani: può farlo?", "dr_animali_condominio"),
    ("Posso tenere il mio cane in appartamento se il regolamento di condominio lo vieta?", "dr_animali_condominio"),
    ("Nel palazzo il regolamento proibisce gli animali domestici: la clausola vale ancora?", "dr_animali_condominio"),
]


@pytest.mark.parametrize("frase,regola", CASI)
def test_regole_civile_sostanziale(frase, regola):
    controlla(frase, regola)


def test_animali_in_condominio_risposta_con_l_articolo_1138():
    from tests.lex_materie_casi import risposta

    r = risposta("Il condominio può vietarmi di tenere il cane?")
    assert "art. 1138 c.c." in r.testo and "animali domestici" in r.testo, r.testo[:600]
    assert "cc:1138" in r.norme_verificate


@pytest.mark.parametrize("frase", [
    "Il cane del vicino di casa abbaia tutta la notte: cosa possiamo fare?",
    "L'inquilino tiene tre cani ma il contratto di locazione lo vieta: posso sfrattarlo?",
])
def test_altre_questioni_sugli_animali_non_sono_il_divieto_del_regolamento(frase):
    from tests.lex_materie_casi import risposta

    r = risposta(frase)
    assert r is None or r.regola != "dr_animali_condominio", r.regola
