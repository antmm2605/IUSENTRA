from __future__ import annotations

from pathlib import Path

import pytest

from pct.privacy import GestioneTrattamenti, TrattamentoModificato
from pct.storage import StudioDB
from web.services.react_privacy_bridge import build_react_privacy_registro_payload


def test_registro_gdpr_art30_usa_fonti_garante_e_presidi_extra_ue(tmp_path: Path) -> None:
    manager = GestioneTrattamenti(db_path=str(tmp_path / "registro.json"))
    manager.nuovo(
        nome="Trasferimento cloud fascicoli",
        finalita="",
        categoria_dati="Dati giudiziari e documenti di causa",
        base_giuridica="",
        soggetti_interessati="",
        destinatari="",
        trasferimento_extra_ue=True,
        paese_destinazione="",
        garanzie_trasferimento_extra_ue="",
        responsabile="Provider cloud esterno",
        registro_responsabile="",
    )

    payload = build_react_privacy_registro_payload(lambda: manager)
    sources = {source["id"]: source for source in payload["officialSources"]}
    treatment = next(item for item in payload["treatments"] if item["name"] == "Trasferimento cloud fascicoli")
    flag_codes = {flag["code"] for flag in treatment["riskFlags"]}

    assert "garante_registro_trattamenti" in sources
    assert "garante_gdpr_art30" in sources
    assert Path(sources["garante_registro_trattamenti"]["localPath"]).exists()
    assert payload["governance"]["title"] == "Presidio GDPR per studio legale"
    assert payload["registerChecklist"]
    assert treatment["sourceReference"].startswith("GDPR art. 30")
    assert "finalita_mancante" in flag_codes
    assert "base_giuridica_mancante" in flag_codes
    assert "destinatari_mancanti" in flag_codes
    assert "garanzie_extra_ue_mancanti" in flag_codes
    assert "registro_responsabile_mancante" in flag_codes
    assert payload["summary"]["missingTransferSafeguards"] >= 1

@pytest.mark.parametrize("usa_sqlite", [False, True], ids=["json", "sqlite"])
def test_modifica_trattamento_rifiuta_una_revisione_superata(tmp_path: Path, usa_sqlite: bool) -> None:
    db = StudioDB.get(str(tmp_path / "studio.db")) if usa_sqlite else None
    percorso = str(tmp_path / "registro.json")
    nativo = GestioneTrattamenti(percorso, studio_db=db)
    voce = nativo.nuovo(nome="Richieste", finalita="Contatti", base_giuridica="Contratto")
    lex = GestioneTrattamenti(percorso, studio_db=db)
    revisione = lex.get(voce.id).revisione

    aggiornata = nativo.aggiorna(voce.id, base_giuridica="Obbligo di legge")
    with pytest.raises(TrattamentoModificato, match="Il trattamento è cambiato"):
        lex.aggiorna(voce.id, revisione_attesa=revisione, finalita="Verifica documentale")

    assert GestioneTrattamenti(percorso, studio_db=db).get(voce.id).to_dict() == aggiornata.to_dict()
    confermata = lex.aggiorna(voce.id, revisione_attesa=aggiornata.revisione, finalita="Verifica documentale")
    assert confermata.finalita == "Verifica documentale"
    assert confermata.base_giuridica == "Obbligo di legge"


def test_lex_registro_privacy_condivide_filtri_e_operazioni_del_registro(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from flask import Flask, g, session

    from lex.http_registro_trattamenti import registro_trattamenti_http_payload as lex

    db = StudioDB(str(tmp_path / "studio.db"))
    app = Flask(__name__)
    app.secret_key = "solo-collaudo"
    audit = Mock()

    def registro():
        return GestioneTrattamenti(str(tmp_path / "registro.json"), studio_db=db)

    app.extensions["core_runtime"] = {"get_trattamenti": registro, "audit": audit}
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")

    def risposta(domanda):
        return lex(domanda)["answer"]

    def blocchi(domanda):
        return lex(domanda)["lex_unified_chat"]["renderer_blocks"]

    def conferma(domanda):
        return blocchi(domanda)[-1]["items"][0]["prompt"]

    def campi(domanda):
        return {riga["label"]: riga["value"] for riga in blocchi(domanda)[0]["fields"]}

    try:
        with app.test_request_context():
            permessi = {"utenti.leggi", "admin.configura"}
            g.utente_corrente = SimpleNamespace(id="titolare", ha_permesso=permessi.__contains__)
            session["tenant_slug"] = "studio-prova"
            assert lex("Apri l’agenda") is None
            iniziali = {voce.id for voce in registro().tutti()}
            assert f"Trattamenti registrati {len(iniziali)}" in risposta("Mostra il registro dei trattamenti")
            assert "almeno nome e finalità" in risposta("Crea un trattamento privacy; nome: Contatti")
            assert "campi distinti" in risposta("Crea un trattamento privacy; nome: Contatti; nome: Duplicato")
            assert "sì oppure no" in risposta("Crea un trattamento privacy; trasferimento extra UE: forse")

            comando = (
                "Crea un trattamento privacy; nome: Richieste; finalità: Gestire contatti; categorie di dati: Recapiti; "
                "trasferimento extra UE: sì; paese: Canada"
            )
            crea = conferma(comando)
            assert {voce.id for voce in registro().tutti()} == iniziali
            session["tenant_slug"] = "altro-studio"
            assert "non è più valida" in risposta(crea)
            session["tenant_slug"] = "studio-prova"
            permessi.remove("admin.configura")
            assert "Solo il titolare" in risposta(crea)
            permessi.add("admin.configura")
            assert "aggiunto al registro" in risposta(crea)
            assert "già registrato" in risposta(crea)
            assert audit.call_count == 1
            [voce] = [riga for riga in registro().tutti() if riga.id not in iniziali]
            rif = f"trattamento privacy id {voce.id}"
            assert risposta("Mostra il registro dei trattamenti inattivi").startswith("Il registro non contiene")
            assert campi("Mostra il riepilogo del registro dei trattamenti")["Trasferimenti extra UE"] == "1"
            assert blocchi("Mostra il registro dei trattamenti extra UE")[0]["title"] == "Richieste"
            assert any(riga.get("title") == "Richieste" for riga in blocchi("Mostra il registro dei trattamenti senza misure di sicurezza"))
            assert any(riga.get("title") == "Richieste" for riga in blocchi("Mostra il registro dei trattamenti da completare"))
            assert campi(f"Mostra il {rif}")["Paese di destinazione"] == "Canada"

            modifica = f"Modifica il {rif}; misure di sicurezza: Cifratura; attivo: no"
            superata = conferma(modifica)
            registro().aggiorna(voce.id, base_giuridica="Contratto")
            assert "è cambiato" in risposta(superata)
            valida = conferma(modifica)
            g.utente_corrente.id = "altro-titolare"
            assert "non è più valida" in risposta(valida)
            g.utente_corrente.id = "titolare"
            assert "Trattamento aggiornato" in risposta(valida)
            assert "è cambiato" in risposta(valida)
            assert campi(f"Mostra il {rif}")["Misure di sicurezza"] == "Cifratura"
            assert campi(f"Mostra il {rif}")["Base giuridica"] == "Contratto"
            assert campi("Mostra il registro dei trattamenti inattivi")["Stato"] == "Inattivo"
            assert "disponibile in 1 pagine" in risposta("Mostra il registro dei trattamenti pagina 2")
            assert "non è disponibile" in risposta("Modifica il trattamento privacy id ignoto; attivo: no")

            elimina = f"Elimina il {rif}"
            superata = conferma(elimina)
            registro().aggiorna(voce.id, note="Variazione registrata")
            assert "è cambiato" in risposta(superata)
            valida = conferma(elimina)
            assert registro().get(voce.id) is not None
            assert "eliminato dal registro" in risposta(valida)
            assert "non è più disponibile" in risposta(valida)
            assert "non è disponibile" in risposta(f"Mostra il {rif}")
            assert "non è più disponibile" in risposta(crea)
            assert registro().get(voce.id) is None
            assert "non è disponibile" in risposta("Elimina il trattamento privacy id ignoto")
            assert "non è più disponibile" in risposta("Conferma modifica trattamento " + "0" * 24)
            assert "non è più disponibile" in risposta("Conferma eliminazione trattamento " + "0" * 24)
            for indice in range(8):
                registro().nuovo(nome=f"Trattamento di prova {indice}", finalita="Contatti")
            prima = blocchi("Mostra il registro dei trattamenti attivi")
            prossima = prima[-1]["items"][-1]
            assert prossima["prompt"] == "Mostra il registro dei trattamenti attivi pagina 2"
            assert len(prima[:-1]) == 8
            assert "Pagina 2" in risposta(prossima["prompt"])

            app.extensions["core_runtime"].pop("get_trattamenti")
            assert "temporaneamente indisponibile" in risposta("Mostra il registro dei trattamenti")


            permessi.remove("utenti.leggi")
            assert "non consente di consultare" in risposta("Mostra il registro dei trattamenti")
    finally:
        db.chiudi()
