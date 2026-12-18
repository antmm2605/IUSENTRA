#!/usr/bin/env python3
"""Installa gli indici del riconoscimento di Lex (modalità S) nella cartella dati dell'applicazione.

Copia:
- l'indice dei vicini (vettori.npy, etichette.json)   → <dati>/lex/indice_vicini   (nel container /data/lex/indice_vicini)
- l'indice delle schede (vettori.npy, schede.json)    → <dati>/lex/indice_schede   (nel container /data/lex/indice_schede)
Sono le cartelle che lex/harness/vicini.py e lex/harness/wiki.py cercano quando LEX_VICINI_INDICE e LEX_WIKI_INDICE non
sono indicate. Senza indice Lex resta alle sole regole.

Prima di copiare controlla la sorgente (file presenti, tante etichette quanti vettori, regole che esistono nel catalogo
di questo codice). In ogni cartella scrive versione.json: impronta SHA-256 di ogni file, numero di esempi, dimensione dei
vettori, modello di embedding, commit del codice, data. È idempotente: se l'impronta installata è già quella della
sorgente non tocca nulla. La copia è atomica (cartella provvisoria, poi scambio): Lex non vede mai un indice a metà.

Uso:
  python scripts/installa_indice_vicini.py                      installa in ~/iusentra-local-2440/data (l'8080 del PC)
  python scripts/installa_indice_vicini.py --dati /percorso/data
  python scripts/installa_indice_vicini.py --controlla           non copia: dice se l'installato coincide con la sorgente
  python scripts/installa_indice_vicini.py --stato [--dati …]    non serve la sorgente: indici installati integri? (uscita 1
                                                                 se manca l'indice dei vicini). Produzione, dopo aver copiato
                                                                 le due cartelle sorgente sul server:
                                                                 --dati /opt/iusentra/data --vicini <cartella> --schede <cartella>
  python scripts/installa_indice_vicini.py --rilascio            sorgente = gli indici distribuiti con la versione
                                                                 (deploy/hetzner/lex_indici, con manifesto.json delle
                                                                 impronte): è il passaggio del deploy di produzione
                                                                 (gira con l'utente dell'applicazione, mai come root)
  --stato --tutti                                                uscita 1 anche se manca l'indice delle schede
Uscita 0 = installato o già aggiornato; 1 = sorgente non valida o, con --controlla, indice assente o diverso.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
CLASSIFICATORE = Path.home() / "iusentra-controlli" / "lex" / "classificatore"
DATI = Path.home() / "iusentra-local-2440" / "data"
RILASCIO = RADICE / "deploy" / "hetzner" / "lex_indici"
FORMATO = 1
INDICI = (  # (nome, sorgente predefinita, cartella di destinazione sotto <dati>/lex, file)
    ("vicini", CLASSIFICATORE / "vicini" / "completo", "indice_vicini", ("vettori.npy", "etichette.json")),
    ("schede", CLASSIFICATORE / "wiki" / "indice", "indice_schede", ("vettori.npy", "schede.json")),
)


def impronta(percorso: Path) -> str:
    h = hashlib.sha256()
    with percorso.open("rb") as f:
        for blocco in iter(lambda: f.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


def _regole_del_catalogo() -> set[str]:
    sys.path.insert(0, str(RADICE))
    from lex.harness.fattispecie import REGOLE

    return {r[0] for r in REGOLE}


def controlla_sorgente(nome: str, cartella: Path, file: tuple[str, ...]) -> dict:
    """Controlli di coerenza; solleva ValueError con il motivo. Restituisce i dati per versione.json."""
    import numpy as np

    mancanti = [f for f in file if not (cartella / f).is_file()]
    if mancanti:
        raise ValueError(f"indice «{nome}»: in {cartella} mancano {', '.join(mancanti)}")
    vettori = np.load(cartella / "vettori.npy", mmap_mode="r")
    if vettori.ndim != 2 or not len(vettori):
        raise ValueError(f"indice «{nome}»: vettori.npy non è una tabella di vettori")
    catalogo = _regole_del_catalogo()
    dati = {"vettori": int(vettori.shape[0]), "dimensione": int(vettori.shape[1])}
    if nome == "vicini":
        etichette = json.loads((cartella / "etichette.json").read_text(encoding="utf-8"))
        regole = etichette["regole"]
        if len(regole) != vettori.shape[0]:
            raise ValueError(f"indice «vicini»: {len(regole)} etichette per {vettori.shape[0]} vettori")
        usate = {r for r in regole if r}
        dati.update(esempi=len(regole), regole=len(usate), senza_regola=sum(1 for r in regole if not r),
                    regole_fuori_catalogo=sorted(usate - catalogo))
        if len(usate & catalogo) < 0.9 * len(usate):
            raise ValueError(f"indice «vicini»: {len(usate - catalogo)} regole su {len(usate)} non sono nel catalogo di questo codice")
    else:
        schede = json.loads((cartella / "schede.json").read_text(encoding="utf-8"))
        elenco = schede["schede"] if isinstance(schede, dict) and "schede" in schede else schede
        dati.update(schede=len(elenco))
    return dati


def commit_del_codice() -> str:
    """Il commit del codice per versione.json: da git se c'è, altrimenti da IUSENTRA_COMMIT, altrimenti «sconosciuto».
    Nel container git non è installato: l'installazione non deve fermarsi per questo."""
    try:
        esito = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=RADICE, capture_output=True, text=True, timeout=10)
        commit = esito.stdout.strip() if esito.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        commit = ""
    return commit or os.environ.get("IUSENTRA_COMMIT", "").strip() or "sconosciuto"


def versione_della_sorgente(nome: str, cartella: Path, file: tuple[str, ...]) -> dict:
    dati = controlla_sorgente(nome, cartella, file)
    impronte = {f: impronta(cartella / f) for f in file}
    totale = hashlib.sha256("".join(f"{f}:{impronte[f]}\n" for f in sorted(impronte)).encode()).hexdigest()
    commit = commit_del_codice()
    return {"formato": FORMATO, "indice": nome, "impronta": totale, "file": impronte, **dati,
            "modello_embedding": os.environ.get("LEX_VICINI_MODELLO", "embeddinggemma:300m"),
            "sorgente": str(cartella), "sorgente_del": datetime.fromtimestamp(max((cartella / f).stat().st_mtime for f in file)).strftime("%d/%m/%Y %H:%M"),
            "codice": commit}


def installata(destinazione: Path, file: tuple[str, ...]) -> dict | None:
    """La versione installata, solo se i file ci sono e le loro impronte sono quelle dichiarate."""
    try:
        versione = json.loads((destinazione / "versione.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for f in file:
        if not (destinazione / f).is_file() or impronta(destinazione / f) != versione.get("file", {}).get(f):
            return None
    return versione


def installa(nome: str, sorgente: Path, destinazione: Path, file: tuple[str, ...], *, solo_controllo: bool) -> bool:
    nuova = versione_della_sorgente(nome, sorgente, file)
    presente = installata(destinazione, file)
    descrizione = f"{nuova['vettori']} vettori, impronta {nuova['impronta'][:12]}"
    if presente and presente.get("impronta") == nuova["impronta"] and presente.get("formato") == FORMATO:
        print(f"indice «{nome}»: già aggiornato in {destinazione} ({descrizione}; installato il {presente.get('installato_il', '?')})")
        return True
    if solo_controllo:
        stato = "assente o rovinato" if presente is None else f"diverso (installata {str(presente.get('impronta'))[:12]})"
        print(f"indice «{nome}»: {stato} in {destinazione}; sorgente {descrizione}")
        return False
    destinazione.parent.mkdir(parents=True, exist_ok=True)
    provvisoria = destinazione.with_name(destinazione.name + ".nuovo")
    vecchia = destinazione.with_name(destinazione.name + ".vecchio")
    for cartella in (provvisoria, vecchia):
        if cartella.exists():
            shutil.rmtree(cartella)
    provvisoria.mkdir()
    for f in file:
        shutil.copy2(sorgente / f, provvisoria / f, follow_symlinks=False)
        if impronta(provvisoria / f) != nuova["file"][f]:
            shutil.rmtree(provvisoria)
            raise ValueError(f"indice «{nome}»: la copia di {f} non coincide con la sorgente")
    nuova["installato_il"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    (provvisoria / "versione.json").write_text(json.dumps(nuova, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if destinazione.exists():
        destinazione.rename(vecchia)
    provvisoria.rename(destinazione)
    if vecchia.exists():
        shutil.rmtree(vecchia)
    print(f"indice «{nome}»: installato in {destinazione} ({descrizione})")
    return True


def controlla_manifesto(cartella: Path) -> None:
    """Gli indici distribuiti con la versione devono essere quelli dichiarati in manifesto.json (impronta di ogni file):
    un file mancante, troncato o sostituito ferma l'installazione. Solleva ValueError con il motivo."""
    try:
        manifesto = json.loads((cartella / "manifesto.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"indici della versione: manifesto.json assente o illeggibile in {cartella}") from exc
    for nome, _predefinita, _destinazione, file in INDICI:
        dichiarati = (manifesto.get("indici") or {}).get(nome, {}).get("file") or {}
        for f in file:
            percorso = cartella / nome / f
            if not percorso.is_file():
                raise ValueError(f"indici della versione: manca {percorso}")
            if impronta(percorso) != dichiarati.get(f):
                raise ValueError(f"indici della versione: {percorso} non ha l'impronta dichiarata in manifesto.json")


def rifiuta_collegamenti(dati: Path, destinazione: Path) -> None:
    """La cartella dati è scrivibile dall'applicazione: nessun pezzo del percorso su cui si cancella, si copia e si
    rinomina può essere un collegamento simbolico (finirebbe fuori dalla cartella dati). Solleva ValueError."""
    for percorso in (dati, dati / "lex", destinazione, destinazione.with_name(destinazione.name + ".nuovo"),
                     destinazione.with_name(destinazione.name + ".vecchio")):
        if percorso.is_symlink():
            raise ValueError(f"{percorso} è un collegamento simbolico: installazione rifiutata")
    if destinazione.is_dir():
        for percorso in destinazione.iterdir():
            if percorso.is_symlink():
                raise ValueError(f"{percorso} è un collegamento simbolico: installazione rifiutata")


def stato(dati: Path, *, tutti: bool = False) -> int:
    """Controllo dopo l'installazione o il rilascio, senza la sorgente: file presenti e impronte uguali a versione.json.
    Con ``tutti`` (deploy di produzione) anche l'indice delle schede è obbligatorio: senza, la wiki di Lex è spenta."""
    esito = 0
    for nome, _predefinita, cartella, file in INDICI:
        destinazione = dati / "lex" / cartella
        versione = installata(destinazione, file)
        if versione is None:
            print(f"indice «{nome}»: ASSENTE o rovinato in {destinazione}"
                  + (" — la modalità S di Lex è spenta (sole regole)" if nome == "vicini" else ""))
            esito = 1 if nome == "vicini" or tutti else esito
        else:
            print(f"indice «{nome}»: integro in {destinazione} ({versione.get('vettori')} vettori, impronta "
                  f"{str(versione.get('impronta'))[:12]}, installato il {versione.get('installato_il', '?')})")
    return esito


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Installa gli indici del riconoscimento di Lex nella cartella dati.")
    p.add_argument("--dati", type=Path, default=DATI, help=f"cartella dati dell'applicazione (predefinita {DATI})")
    p.add_argument("--vicini", type=Path, default=INDICI[0][1], help="sorgente dell'indice dei vicini")
    p.add_argument("--schede", type=Path, default=INDICI[1][1], help="sorgente dell'indice delle schede")
    p.add_argument("--controlla", action="store_true", help="non copia: confronta l'installato con la sorgente")
    p.add_argument("--stato", action="store_true", help="non copia e non serve la sorgente: dice se gli indici installati "
                   "sono integri (uscita 1 se manca l'indice dei vicini: la modalità S è spenta)")
    p.add_argument("--tutti", action="store_true", help="con --stato: uscita 1 anche se manca l'indice delle schede")
    p.add_argument("--rilascio", action="store_true", help=f"sorgente = gli indici distribuiti con la versione ({RILASCIO}), "
                   "controllati con il loro manifesto delle impronte")
    a = p.parse_args(argv)
    if a.stato:
        return stato(a.dati, tutti=a.tutti)
    if a.rilascio:
        try:
            controlla_manifesto(RILASCIO)
        except ValueError as exc:
            print(f"ERRORE: {exc}", file=sys.stderr)
            return 1
        a.vicini, a.schede = RILASCIO / "vicini", RILASCIO / "schede"
    if not a.dati.is_dir():
        print(f"la cartella dati {a.dati} non esiste", file=sys.stderr)
        return 1
    sorgenti = {"vicini": a.vicini, "schede": a.schede}
    esito = True
    for nome, _predefinita, cartella, file in INDICI:
        try:
            rifiuta_collegamenti(a.dati, a.dati / "lex" / cartella)
            esito = installa(nome, sorgenti[nome], a.dati / "lex" / cartella, file, solo_controllo=a.controlla) and esito
        except (ValueError, OSError, KeyError) as exc:
            print(f"ERRORE: {exc}", file=sys.stderr)
            esito = False
    return 0 if esito else 1


if __name__ == "__main__":
    raise SystemExit(main())
