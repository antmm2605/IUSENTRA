"""Questioni di diritto chieste in generale durante la chiamata (prova del 26/12/2026).

«Il mio cliente è stato querelato per diffamazione su Facebook, che facciamo?» cercava un cliente; «il datore non paga lo
stipendio, il lavoratore può dimettersi per giusta causa?» chiedeva RG e anno. Risponde la legge; i dati e i lavori dello
studio restano allo studio.
"""
from __future__ import annotations

import pytest

from lex.ambito_domande import questione_di_procedura, questione_in_generale
from tests.test_lex_colloquio_termini_di_legge import modello_che_sbaglia, scadenze  # noqa: F401
from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services.lex_voce_naturale import scelta_parlata

IN_GENERALE = [
    "Il mio cliente è stato querelato per diffamazione su Facebook, che facciamo?",
    "Il datore non paga lo stipendio da tre mesi, il lavoratore può dimettersi per giusta causa?",
    "Che differenza c'è tra separazione e divorzio?",
    "Il vicino ha costruito a un metro dal mio muro, che posso fare?",
    "Come si divide l'eredità tra moglie e due figli?",
    "Come faccio a mandare via un inquilino che non paga?",
    "Il condominio ha un debito con la mia cliente, come lo recupero? Posso pignorare il conto?",
    "Cosa rischia chi non paga il mantenimento ai figli?",
    "Si può licenziare un dipendente in malattia?",
    "Il venditore non mi restituisce la caparra, cosa posso fare?",
    "Cosa dice la legge sulla caparra, si può chiedere il doppio?",
    "Il mio cliente ha ricevuto una cartella esattoriale, che possiamo fare?",
    "Il mio cliente è stato arrestato, che succede adesso?",
    "Posso disdire un contratto di affitto prima della scadenza?",
    "Il cane del vicino mi ha morso, chi mi risarcisce?",
]
DELLO_STUDIO = [
    "Come sta andando la causa di separazione?",
    "A che punto è il ricorso?",
    "Che udienze ho per lo sfratto?",
    "Posso chiamare il cliente dell'incidente?",
    "Mi leggi il contratto di affitto?",
    "Mi trovi la pratica del divorzio?",
    "Prepara una lettera per l'inquilino che non paga",
    "Quanto mi deve ancora il cliente del condominio?",
    "Quando si deposita il ricorso di questa pratica?",
    "Qual è il telefono del cliente licenziato?",
    "Cosa devo fare oggi per la successione?",
    "Mi puoi segnare un appuntamento con l'inquilino?",
    "Quali documenti mancano per il risarcimento?",
    "Cosa rischio se domani non deposito la querela?",
    "Mi puoi mandare via email il contratto?",
]


@pytest.mark.parametrize("frase", [
    "La notifica via PEC consegnata alle ventitré quando si considera perfezionata?",
    "Il conduttore ha pagato i canoni in udienza: la convalida si può ancora ottenere?",
    "Il convenuto non ha contestato i fatti nella comparsa: il giudice può darli per provati?",
    "Il lavoratore ha lasciato passare il termine: possiamo ancora impugnare il licenziamento?",
    "La procura rilasciata prima della morte del cliente è ancora valida?",
    "Il ricorso tributario va notificato prima all'ente o depositato?",
    "Le dimissioni per giusta causa danno diritto alla NASpI?",
    "Il ricorso per Cassazione va depositato entro quanti giorni?",
])
def test_domanda_di_procedura_va_alla_legge(frase):
    """Nomina udienze, PEC e atti, ma chiede la regola (27/12/2026: finivano fra i dati dello studio)."""
    assert questione_di_procedura(frase)


@pytest.mark.parametrize("frase", [
    *DELLO_STUDIO,
    "Il giudice della pratica 12/2024 può rinviare l'udienza?",
    "Domani il testimone deve venire in tribunale?",
    "Mi legge la sentenza che è arrivata, chi paga le spese?",
    "Entro quando va depositata la memoria di Bianchi?",
    "Il ricorso contro Verdi va notificato entro quando?",
])
def test_domanda_sui_dati_dello_studio_non_e_di_procedura(frase):
    assert not questione_di_procedura(frase)


@pytest.mark.parametrize("frase", IN_GENERALE)
def test_questione_in_generale(frase):
    assert questione_in_generale(frase)


@pytest.mark.parametrize("frase", DELLO_STUDIO)
def test_lavoro_dello_studio(frase):
    assert not questione_in_generale(frase)


@pytest.mark.parametrize("frase", IN_GENERALE)
def test_risponde_lex_ai(chiamata, modello_che_sbaglia, scadenze, frase):  # noqa: F811
    risposta = chiamata.dico(frase)
    assert risposta["source"] == "Lex AI", risposta


@pytest.mark.parametrize("scritto,parlato", [
    ("La scelta del rimedio richiede la conferma della fattispecie. 1. Domanda (strumento: sfratto per morosità) "
     "2. Domanda (strumento: negoziazione assistita nella locazione)",
     "Per risponderle bene mi serve una precisazione: intende sfratto per morosità o negoziazione assistita nella locazione?"),
    ("Dai fatti descritti non riconosco con certezza lo strumento. 1. Domanda (strumento: ricorso al TAR) "
     "2. Domanda (strumento: ricorso straordinario)",
     "Per risponderle bene mi serve una precisazione: intende ricorso al TAR o ricorso straordinario?"),
    ("La domanda è troppo generica per scegliere lo strumento giusto, e non voglio indovinare: giudice, termine e rimedio "
     "cambiano da una materia all'altra. Può riguardare: 1. contratti e obbligazioni (inadempimento, vizi, recesso); "
     "2. processo civile (citazione, comparsa, appello); 3. lavoro e previdenza (licenziamento, INPS); oppure un'altra "
     "materia: indicala tu.",
     "Mi manca qualche elemento per risponderle bene. Di che materia parliamo: contratti e obbligazioni, processo civile, lavoro "
     "e previdenza o altro? Mi dica in due parole che cosa è successo."),
])
def test_la_precisazione_si_chiede_come_una_persona(scritto, parlato):
    assert scelta_parlata(scritto) == parlato
