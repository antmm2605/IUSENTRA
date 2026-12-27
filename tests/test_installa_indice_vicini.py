"""Installazione degli indici del riconoscimento di Lex: controlli, impronta, versione, idempotenza (cartelle di prova)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "installa_indice_vicini.py"


@pytest.fixture
def installa():
    spec = importlib.util.spec_from_file_location("installa_indice_vicini", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def sorgenti(tmp_path):
    vicini, schede, dati = tmp_path / "vicini", tmp_path / "schede", tmp_path / "data"
    for c in (vicini, schede, dati):
        c.mkdir()
    np.save(vicini / "vettori.npy", np.eye(3, dtype=np.float16))
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria", "recesso_contratto", None], "lati": {}}))
    np.save(schede / "vettori.npy", np.eye(2, dtype=np.float16))
    (schede / "schede.json").write_text(json.dumps([{"id": "a"}, {"id": "b"}]))
    return vicini, schede, dati


def _lancia(installa, sorgenti, *altro):
    vicini, schede, dati = sorgenti
    return installa.main(["--dati", str(dati), "--vicini", str(vicini), "--schede", str(schede), *altro])


def test_installa_controlla_ed_e_idempotente(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti, "--controlla") == 1 and not dest.exists()      # il controllo non copia
    assert _lancia(installa, sorgenti) == 0
    versione = json.loads((dest / "versione.json").read_text())
    assert versione["esempi"] == 3 and versione["senza_regola"] == 1 and versione["formato"] == installa.FORMATO
    assert versione["file"]["vettori.npy"] == installa.impronta(vicini / "vettori.npy")
    assert json.loads((dati / "lex" / "indice_schede" / "versione.json").read_text())["schede"] == 2
    prima = (dest / "versione.json").stat().st_mtime_ns
    assert _lancia(installa, sorgenti) == 0 and (dest / "versione.json").stat().st_mtime_ns == prima   # nulla da fare
    assert _lancia(installa, sorgenti, "--controlla") == 0
    assert not list((dati / "lex").glob("*.nuovo")) and not list((dati / "lex").glob("*.vecchio"))


def test_indice_rovinato_o_cambiato_si_reinstalla(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti) == 0
    (dest / "etichette.json").write_text("rovinato")
    assert _lancia(installa, sorgenti, "--controlla") == 1
    assert _lancia(installa, sorgenti) == 0 and json.loads((dest / "etichette.json").read_text())["regole"][0] == "caparra_confirmatoria"
    vecchia = json.loads((dest / "versione.json").read_text())["impronta"]
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria", "caparra_confirmatoria", None], "lati": {}}))
    assert _lancia(installa, sorgenti, "--controlla") == 1
    assert _lancia(installa, sorgenti) == 0 and json.loads((dest / "versione.json").read_text())["impronta"] != vecchia


def test_sorgente_non_valida_non_tocca_l_installato(installa, sorgenti):
    vicini, _schede, dati = sorgenti
    dest = dati / "lex" / "indice_vicini"
    assert _lancia(installa, sorgenti) == 0
    buona = (dest / "versione.json").read_text()
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["caparra_confirmatoria"], "lati": {}}))   # 1 etichetta, 3 vettori
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    (vicini / "etichette.json").write_text(json.dumps({"regole": ["regola_che_non_esiste"] * 3, "lati": {}}))
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    (vicini / "vettori.npy").unlink()
    assert _lancia(installa, sorgenti) == 1 and (dest / "versione.json").read_text() == buona
    assert installa.main(["--dati", str(dati / "non_esiste")]) == 1


def test_lex_legge_l_indice_installato(installa, sorgenti, monkeypatch):
    from lex.harness import vicini as v

    _vicini, _schede, dati = sorgenti
    assert _lancia(installa, sorgenti) == 0
    monkeypatch.delenv("LEX_VICINI_INDICE", raising=False)
    monkeypatch.setattr(v, "CARTELLE_PREDEFINITE", (dati / "lex" / "indice_vicini",))
    assert v.attivo() and v.cartella_indice() == str(dati / "lex" / "indice_vicini")


def test_stato_dice_se_gli_indici_installati_sono_integri(installa, sorgenti, capsys):
    """--stato non usa la sorgente: prima dell'installazione segnala che la modalità S è spenta (uscita 1)."""
    _vicini, _schede, dati = sorgenti
    assert installa.main(["--dati", str(dati), "--stato"]) == 1
    assert "la modalità S di Lex è spenta" in capsys.readouterr().out
    assert _lancia(installa, sorgenti) == 0
    capsys.readouterr()
    assert installa.main(["--dati", str(dati), "--stato"]) == 0
    assert "indice «vicini»: integro" in capsys.readouterr().out
    # un file cambiato dopo l'installazione non corrisponde più alla versione dichiarata
    (dati / "lex" / "indice_vicini" / "etichette.json").write_text("{}")
    assert installa.main(["--dati", str(dati), "--stato"]) == 1


def test_lo_stato_di_lex_dichiara_l_indice_mancante(installa, sorgenti, monkeypatch):
    from lex.harness.stato_indici import stato_riconoscimento

    _vicini, _schede, dati = sorgenti
    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.setenv("LEX_VICINI_INDICE", "")
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    senza = stato_riconoscimento()
    assert senza["pronto"] is False and senza["modalita_richiesta"] == "S" and senza["modalita_effettiva"] == "R"
    assert "Indice dei vicini non installato" in senza["messaggio"] and not senza["indice_vicini"]["presente"]
    assert _lancia(installa, sorgenti) == 0
    monkeypatch.setenv("LEX_VICINI_INDICE", str(dati / "lex" / "indice_vicini"))
    monkeypatch.setenv("LEX_WIKI_INDICE", str(dati / "lex" / "indice_schede"))
    con = stato_riconoscimento()
    assert con["pronto"] is True and con["modalita_effettiva"] == "S"
    assert con["indice_vicini"]["presente"] and con["indice_vicini"]["vettori"] == 3 and con["indice_vicini"]["impronta"]


def test_lo_stato_di_lex_dichiara_il_modello_di_decisione(monkeypatch, tmp_path):
    from lex.harness import decisione
    from lex.harness.stato_indici import stato_riconoscimento

    monkeypatch.delenv("LEX_RICONOSCIMENTO", raising=False)
    monkeypatch.setenv("LEX_VICINI_INDICE", "")
    con = stato_riconoscimento()
    assert con["pronto"] is True and con["modalita_effettiva"] == "R" and con["modello_decisione"] is True
    assert "modello di decisione" in con["messaggio"]
    monkeypatch.setattr(decisione, "PESI", tmp_path / "assente.npz")
    senza = stato_riconoscimento()
    assert senza["pronto"] is False and "Modello di decisione non installato" in senza["messaggio"]


def test_senza_git_l_installazione_prosegue_e_dichiara_il_commit(installa, sorgenti, monkeypatch):
    """Nel container git non c'è: il commit viene da IUSENTRA_COMMIT, altrimenti «sconosciuto»; l'indice si installa."""
    _vicini, _schede, dati = sorgenti

    def senza_git(*_a, **_k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(installa.subprocess, "run", senza_git)
    monkeypatch.delenv("IUSENTRA_COMMIT", raising=False)
    assert installa.commit_del_codice() == "sconosciuto"
    monkeypatch.setenv("IUSENTRA_COMMIT", "abc1234")
    assert installa.commit_del_codice() == "abc1234"
    assert _lancia(installa, sorgenti) == 0
    versione = json.loads((dati / "lex" / "indice_vicini" / "versione.json").read_text(encoding="utf-8"))
    assert versione["codice"] == "abc1234"
    assert installa.main(["--dati", str(dati), "--stato"]) == 0


# --- Indici distribuiti con la versione e passaggio del deploy di produzione (difetto 32, 18/12/2026) ---

RADICE = Path(__file__).resolve().parents[1]


def test_indici_della_versione_hanno_le_impronte_del_manifesto_e_regole_del_catalogo(installa):
    """Gli indici che il deploy installa sono nel repository, integri e coerenti con il catalogo di questo codice."""
    manifesto = json.loads((installa.RILASCIO / "manifesto.json").read_text(encoding="utf-8"))
    installa.controlla_manifesto(installa.RILASCIO)
    for nome, _predefinita, _destinazione, file in installa.INDICI:
        dati = installa.controlla_sorgente(nome, installa.RILASCIO / nome, file)
        assert dati["vettori"] == manifesto["indici"][nome]["vettori"] > 1000
        assert set(manifesto["indici"][nome]["file"]) == set(file)


def test_rilascio_installa_gli_indici_della_versione_e_rifiuta_un_file_alterato(installa, tmp_path, monkeypatch, capsys):
    dati = tmp_path / "data"
    dati.mkdir()
    assert installa.main(["--rilascio", "--dati", str(dati)]) == 0
    assert installa.main(["--stato", "--tutti", "--dati", str(dati)]) == 0
    assert installa.main(["--rilascio", "--controlla", "--dati", str(dati)]) == 0
    # una copia della cartella della versione con un file cambiato: il manifesto ferma l'installazione
    import shutil
    copia = tmp_path / "lex_indici"
    shutil.copytree(installa.RILASCIO, copia)
    (copia / "schede" / "schede.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(installa, "RILASCIO", copia)
    altra = tmp_path / "altra"
    altra.mkdir()
    capsys.readouterr()
    assert installa.main(["--rilascio", "--dati", str(altra)]) == 1 and not (altra / "lex").exists()
    assert "non ha l'impronta dichiarata" in capsys.readouterr().err


def test_stato_tutti_fallisce_se_manca_l_indice_delle_schede(installa, sorgenti):
    _vicini, _schede, dati = sorgenti
    assert _lancia(installa, sorgenti) == 0
    import shutil
    shutil.rmtree(dati / "lex" / "indice_schede")
    assert installa.main(["--dati", str(dati), "--stato"]) == 0            # il PC: la sola wiki spenta non è un errore
    assert installa.main(["--dati", str(dati), "--stato", "--tutti"]) == 1  # il deploy: deve fallire in modo visibile


def test_collegamento_simbolico_nel_percorso_ferma_l_installazione(installa, sorgenti, tmp_path, capsys):
    """La cartella dati è scrivibile dall'applicazione: un collegamento al posto di lex, dell'indice o di un suo file
    porterebbe cancellazioni e copie fuori dalla cartella dati. L'installatore si rifiuta e non tocca il bersaglio."""
    _vicini, _schede, dati = sorgenti
    bersaglio = tmp_path / "bersaglio"
    bersaglio.mkdir()
    (bersaglio / "prezioso.txt").write_text("non toccare")

    (dati / "lex").symlink_to(bersaglio, target_is_directory=True)
    assert _lancia(installa, sorgenti) == 1
    assert "collegamento simbolico" in capsys.readouterr().err
    assert sorted(p.name for p in bersaglio.iterdir()) == ["prezioso.txt"]
    (dati / "lex").unlink()

    (dati / "lex").mkdir()
    for nome in ("indice_vicini", "indice_vicini.nuovo", "indice_vicini.vecchio"):
        (dati / "lex" / nome).symlink_to(bersaglio, target_is_directory=True)
        assert _lancia(installa, sorgenti) == 1
        assert sorted(p.name for p in bersaglio.iterdir()) == ["prezioso.txt"]
        (dati / "lex" / nome).unlink()

    assert _lancia(installa, sorgenti) == 0
    file_indice = dati / "lex" / "indice_vicini" / "etichette.json"
    file_indice.unlink()
    file_indice.symlink_to(bersaglio / "prezioso.txt")
    assert _lancia(installa, sorgenti) == 1 and (bersaglio / "prezioso.txt").read_text() == "non toccare"


def test_il_deploy_installa_gli_indici_prima_dell_avvio_e_li_verifica_dopo():
    testo = (RADICE / "deploy" / "hetzner" / "deploy.sh").read_text(encoding="utf-8")
    corpo = testo.split("install_lex_indexes_before_start() {", 1)[1].split("\n}\n", 1)[0]
    # come root si prepara soltanto la cartella, senza seguire collegamenti; l'installatore gira con l'utente dell'applicazione
    riga_root = next(r for r in corpo.splitlines() if "--user 0:0" in r)
    assert "--entrypoint sh" in riga_root and "installa_indice_vicini" not in riga_root and corpo.count("--user 0:0") == 1
    assert '[ -L "$d" ]' in corpo and "chown -h iusentra" in corpo and "chown -R" not in corpo
    riga_installa = next(i for i, r in enumerate(corpo.splitlines()) if "installa_indice_vicini.py --rilascio --dati /data" in r)
    assert "--user" not in corpo.splitlines()[riga_installa] and "--user" not in corpo.splitlines()[riga_installa - 1]
    assert "--proprietario" not in testo
    assert "installa_indice_vicini.py --stato --tutti --dati /data" in corpo
    # in entrambi i percorsi del deploy, dopo le preparazioni e prima dell'avvio dei servizi
    righe = [r.strip() for r in testo.splitlines()]
    chiamate = [i for i, r in enumerate(righe) if r == "install_lex_indexes_before_start"]
    assert len(chiamate) == 2
    assert chiamate[0] < righe.index("python3 deploy/hetzner/portainer_deploy.py")
    avvio = next(i for i, r in enumerate(righe) if r.startswith('compose_up_with_cleanup -d --no-build --remove-orphans "${CORE_BOOT_SERVICES[@]}"'))
    assert chiamate[1] < avvio
    # la verifica dopo l'avvio non è facoltativa: nessun «|| echo» che la renda non bloccante
    verifica = next(i for i, r in enumerate(righe) if r == "verify_lex_indexes_after_start")
    assert verifica > avvio and "set -euo pipefail" in testo
    dopo = testo.split("verify_lex_indexes_after_start() {", 1)[1].split("\n}\n", 1)[0]
    assert "--stato --tutti --dati /data" in dopo and "--rilascio --controlla --dati /data" in dopo and "return 1" in dopo
    # gli indici entrano nell'immagine: la cartella non è esclusa dal contesto di build
    assert "lex_indici" not in (RADICE / ".dockerignore").read_text(encoding="utf-8")
