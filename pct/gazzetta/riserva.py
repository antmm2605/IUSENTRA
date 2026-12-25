"""Acquisizione di riserva dei soli sommari pubblici della Gazzetta Ufficiale."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time

from pct.gazzetta.acquisizione import esegui_giro
from pct.gazzetta.archivio import ArchivioGazzetta
from pct.gazzetta.serie import SERIE


def percorso_archivio() -> Path:
    if esplicito := os.environ.get("PCT_GAZZETTA_UFFICIALE_DB"):
        return Path(esplicito)
    return Path(os.environ.get("PCT_LEGAL_INTELLIGENCE_DB", "intelligence/motori.json")).parent / "gazzetta_ufficiale.sqlite"


def stato(percorso: Path) -> dict:
    archivio = ArchivioGazzetta.in_lettura(percorso)
    if archivio is None:
        return {"da_verificare": [serie.codice for serie in SERIE], "letti": {}}
    stati = archivio.stato_serie()
    limite = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat(timespec="seconds").replace("+00:00", "Z")
    da_verificare = [
        serie.codice for serie in SERIE
        if stati.get(serie.codice, {}).get("ultimo_successo", "") < limite
    ]
    return {"da_verificare": da_verificare, "letti": {codice: sorted(archivio.fascicoli_letti(codice)) for codice in da_verificare}}


class ArchivioAcquisizione(ArchivioGazzetta):
    def __init__(self, percorso: Path, letti: dict[str, list[str]]):
        super().__init__(percorso)
        self.letti = letti

    def fascicoli_letti(self, serie: str) -> set[str]:
        return super().fascicoli_letti(serie).union(self.letti.get(serie, ()))


def acquisisci(checkpoint: dict, destinazione: Path) -> bool:
    serie = [voce for voce in SERIE if voce.codice in checkpoint["da_verificare"]]
    if not serie:
        return False
    with TemporaryDirectory() as directory:
        percorso = Path(directory) / "gazzetta.sqlite"
        esiti = esegui_giro(ArchivioAcquisizione(percorso, checkpoint["letti"]), serie=serie)
        with closing(sqlite3.connect(percorso)) as conn:
            conn.row_factory = sqlite3.Row
            fascicoli = [dict(riga) for riga in conn.execute("SELECT * FROM fascicoli")]
            atti = [dict(riga) for riga in conn.execute("SELECT * FROM atti")]
        # I fascicoli completi restano utili anche se un'altra serie ha fallito.
        verifiche = [
            codice for codice, esito in esiti["esiti"].items()
            if esito["ok"] and not esito["rimasti"]
        ]
        if not verifiche and not fascicoli:
            raise RuntimeError("La rete di riserva non ha acquisito alcuna serie o fascicolo ufficiale.")
        destinazione.write_text(json.dumps({
            "verifiche": verifiche, "acquisito_il": esiti["eseguito_il"],
            "fascicoli": fascicoli, "atti": atti,
        }, ensure_ascii=False), encoding="utf-8")
        print(f"Verifiche complete: {len(verifiche)}/{len(serie)}, fascicoli: {len(fascicoli)}")
    return True


# Attese fra i tentativi quando l'archivio del server risulta per poco in sola lettura (secondi).
ATTESE_SOLA_LETTURA = (15, 30, 45)


def _file_dell_archivio(percorso: Path) -> str:
    """Proprietario e permessi del database e dei suoi file WAL: dicono chi lo ha reso non scrivibile."""
    parti = []
    for suffisso in ("", "-wal", "-shm"):
        file = Path(f"{percorso}{suffisso}")
        try:
            info = file.stat()
        except FileNotFoundError:
            parti.append(f"{file.name} assente")
            continue
        parti.append(f"{file.name} {info.st_uid}:{info.st_gid} {info.st_mode & 0o777:o}")
    return f"File: {', '.join(parti)}; processo {os.getuid()}:{os.getgid()}."


def _con_ripresa(percorso: Path, scrivi) -> None:
    """Esegue ``scrivi`` e lo ripete se SQLite risponde «readonly database» (esecuzioni del 18-23/12/2026).

    Le scritture dell'importazione sono idempotenti (fascicoli solo se nuovi, esiti con il più recente), quindi
    ripeterle non duplica nulla. Gli altri errori del database non si ripetono.
    """
    for attesa in (*ATTESE_SOLA_LETTURA, None):
        try:
            scrivi()
            return
        except sqlite3.OperationalError as errore:
            if "readonly" not in str(errore).lower():
                raise
            codice = getattr(errore, "sqlite_errorname", "SQLITE_READONLY")
            if attesa is None:
                raise RuntimeError(
                    f"L'archivio della Gazzetta sul server è rimasto in sola lettura ({codice}): importazione non "
                    f"riuscita, si ripete al prossimo giro. {_file_dell_archivio(percorso)}") from errore
            print(f"Archivio della Gazzetta in sola lettura ({codice}): nuovo tentativo fra {attesa} s. "
                  f"{_file_dell_archivio(percorso)}", file=sys.stderr)
            time.sleep(attesa)


def importa(percorso: Path, dati: dict) -> None:
    quando = dati["acquisito_il"]
    istante = datetime.fromisoformat(quando.replace("Z", "+00:00"))
    if abs(datetime.now(timezone.utc) - istante) > timedelta(minutes=30):
        raise ValueError("Acquisizione di riserva fuori dalla finestra di importazione.")
    _con_ripresa(percorso, lambda: _scrivi(percorso, dati, quando))


def _scrivi(percorso: Path, dati: dict, quando: str) -> None:
    archivio = ArchivioGazzetta(percorso)
    serie = {voce.codice: voce for voce in SERIE}
    atti: dict[tuple[str, str, str], list[dict]] = {}
    for atto in dati["atti"]:
        chiave = (atto["serie"], atto["data_gu"], atto["numero_gu"])
        atti.setdefault(chiave, []).append(atto)
    for fascicolo in dati["fascicoli"]:
        codice, giorno, numero = fascicolo["serie"], fascicolo["data"], fascicolo["numero"]
        righe = atti[(codice, giorno, numero)]
        if (
            len(righe) != fascicolo["atti"]
            or fascicolo["url_sommario"] != serie[codice].url_sommario(giorno, numero)
        ):
            raise ValueError("Fascicolo della Gazzetta non coerente con i suoi atti.")
        archivio.salva_fascicolo(fascicolo, righe, solo_se_nuovo=True)
    for codice in dati["verifiche"]:
        if codice not in serie:
            raise ValueError("Serie sconosciuta.")
        archivio.registra_esito(codice, ok=True, quando=quando)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("azione", choices=("stato", "acquisisci", "importa"))
    parser.add_argument("--output", type=Path)
    argomenti = parser.parse_args()
    if argomenti.azione == "stato":
        print(json.dumps(stato(percorso_archivio())))
    elif argomenti.azione == "acquisisci":
        if argomenti.output is None:
            parser.error("--output richiesto per acquisisci")
        acquisisci(json.load(sys.stdin), argomenti.output)
    else:
        importa(percorso_archivio(), json.load(sys.stdin))


if __name__ == "__main__":
    main()
