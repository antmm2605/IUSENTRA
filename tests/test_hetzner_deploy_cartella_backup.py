"""23/12/2026: /data/backup di root impediva alle migrazioni del deploy (incassi) di creare la copia di sicurezza:
il deploy fermava l'app e falliva. Prima delle preparazioni la cartella si assegna all'utente dell'applicazione."""
from pathlib import Path

SCRIPT = (Path(__file__).parents[1] / "deploy/hetzner/deploy.sh").read_text(encoding="utf-8")


def test_cartella_backup_preparata_prima_di_ogni_migrazione_in_entrambi_i_percorsi():
    assert SCRIPT.count("  prepare_backup_dir_before_start\n  prepare_scadenziario_before_start agenda\n") == 2


def test_preparazione_solo_della_cartella_senza_seguire_collegamenti():
    corpo = SCRIPT[SCRIPT.index("prepare_backup_dir_before_start() {"):]
    corpo = corpo[:corpo.index("\n}\n")]
    assert "--user 0:0" in corpo and "chown -h iusentra" in corpo
    assert '[ -L "$d" ]' in corpo and "chown -R" not in corpo
