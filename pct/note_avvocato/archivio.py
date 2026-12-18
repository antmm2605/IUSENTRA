"""La raccolta delle note di ogni utente dello studio (SQLite accanto agli altri archivi «intelligence» del tenant).

Una nota è un appunto personale dell'avvocato («comprare le marche da bollo», «richiamare il collega»): non è un
atto, non è una scadenza e non entra nel fascicolo. Le note legate a una pratica restano nelle note operative del
fascicolo (``lex/http_modifica_note_fascicolo.py``); un impegno con data resta in Agenda.

Ogni nota appartiene a chi l'ha scritta e la vede solo lui: l'archivio filtra sempre per utente (minimizzazione
dei dati, art. 5 Reg. UE 2016/679). L'eliminazione è logica: la riga resta con la data di eliminazione, come nel
cestino dei documenti. Stesso schema dei registri dedicati dello studio (``pct/bozze_passi/archivio.py``): un file
per studio, creato alla prima apertura, colonne aggiunte in modo compatibile.
"""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

NOME_FILE = "note_avvocato.sqlite"
ROME_TZ = ZoneInfo("Europe/Rome")
LUNGHEZZA_MASSIMA = 2000
ORIGINI = ("voce", "chat", "pagina")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS note_avvocato (
    id TEXT PRIMARY KEY,
    utente_id TEXT NOT NULL,
    testo TEXT NOT NULL,
    origine TEXT NOT NULL DEFAULT 'pagina',
    creata_il TEXT NOT NULL,
    aggiornata_il TEXT NOT NULL,
    eliminata_il TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS note_avvocato_utente ON note_avvocato (utente_id, eliminata_il, creata_il);
"""


def adesso() -> str:
    return datetime.now(ROME_TZ).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class Nota:
    id: str
    utente_id: str
    testo: str
    origine: str
    creata_il: str
    aggiornata_il: str
    eliminata_il: str = ""


class ArchivioNote:
    def __init__(self, percorso: str | Path):
        self.percorso = Path(percorso)

    def _apri(self) -> sqlite3.Connection:
        self.percorso.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.percorso, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        return conn

    @staticmethod
    def _nota(riga: sqlite3.Row) -> Nota:
        return Nota(**{campo: riga[campo] for campo in riga.keys()})

    def aggiungi(self, utente_id: str, testo: str, *, origine: str = "pagina") -> Nota:
        testo = " ".join(str(testo or "").split())
        if not utente_id:
            raise ValueError("Utente non indicato.")
        if not testo:
            raise ValueError("La nota è vuota.")
        if len(testo) > LUNGHEZZA_MASSIMA:
            raise ValueError(f"La nota supera {LUNGHEZZA_MASSIMA} caratteri.")
        ora = adesso()
        nota = Nota(id=uuid.uuid4().hex[:12], utente_id=str(utente_id), testo=testo,
                    origine=origine if origine in ORIGINI else "pagina", creata_il=ora, aggiornata_il=ora)
        with closing(self._apri()) as conn, conn:
            conn.execute("INSERT INTO note_avvocato (id, utente_id, testo, origine, creata_il, aggiornata_il) VALUES (?,?,?,?,?,?)",
                         (nota.id, nota.utente_id, nota.testo, nota.origine, nota.creata_il, nota.aggiornata_il))
        return nota

    def elenco(self, utente_id: str, *, limite: int = 100, cerca: str = "") -> list[Nota]:
        """Le note non eliminate dell'utente, dalla più recente."""
        if not utente_id or not self.percorso.is_file():
            return []
        sql = "SELECT * FROM note_avvocato WHERE utente_id = ? AND eliminata_il = ''"
        parametri: list[Any] = [str(utente_id)]
        if cerca.strip():
            sql += " AND testo LIKE ? ESCAPE '\\'"
            parametri.append("%" + cerca.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        sql += " ORDER BY creata_il DESC, rowid DESC LIMIT ?"
        parametri.append(max(1, min(int(limite), 500)))
        with closing(self._apri()) as conn:
            return [self._nota(riga) for riga in conn.execute(sql, parametri)]

    def get(self, utente_id: str, nota_id: str) -> Nota | None:
        if not utente_id or not nota_id or not self.percorso.is_file():
            return None
        with closing(self._apri()) as conn:
            riga = conn.execute("SELECT * FROM note_avvocato WHERE id = ? AND utente_id = ? AND eliminata_il = ''",
                                (str(nota_id), str(utente_id))).fetchone()
        return self._nota(riga) if riga else None

    def elimina(self, utente_id: str, nota_id: str) -> bool:
        """Eliminazione logica della nota dell'utente; False se la nota non è sua o non c'è."""
        if not utente_id or not nota_id or not self.percorso.is_file():
            return False
        ora = adesso()
        with closing(self._apri()) as conn, conn:
            fatto = conn.execute("UPDATE note_avvocato SET eliminata_il = ?, aggiornata_il = ? WHERE id = ? AND utente_id = ? "
                                 "AND eliminata_il = ''", (ora, ora, str(nota_id), str(utente_id))).rowcount
        return bool(fatto)


def percorso_archivio(data_paths: dict[str, Any]) -> Path | None:
    studio_db = str((data_paths or {}).get("STUDIO_DB") or "")
    return Path(studio_db).parent / "intelligence" / NOME_FILE if studio_db else None


__all__ = ["LUNGHEZZA_MASSIMA", "ORIGINI", "ArchivioNote", "Nota", "adesso", "percorso_archivio"]
