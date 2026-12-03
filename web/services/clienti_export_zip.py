"""Esportazione nativa dei dati e dei documenti della cartella cliente."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from cryptography.exceptions import InvalidTag

from pct.document_crypto import ENC_MAGIC, decrypt_doc
from pct.fascicoli import StatoFascicolo
from pct.ora_italiana import oggi_roma


def _nome_zip(valore: str, riserva: str) -> str:
    nome = str(valore or "").replace("\\", "/").rsplit("/", 1)[-1]
    nome = re.sub(r'[\x00-\x1f<>:"|?*]', "_", nome).strip(" .")
    return nome or riserva


def _unico_zip(nome: str, identificativo: str, usati: set[str]) -> str:
    candidato = nome
    if candidato.casefold() in usati:
        base = f"{identificativo}_{nome}"
        candidato = base
        contatore = 1
        while candidato.casefold() in usati:
            contatore += 1
            candidato = f"{contatore}_{base}"
    usati.add(candidato.casefold())
    return candidato


def _percorso_interno(percorso: Path, radice: Path) -> Path:
    esatto = percorso.resolve(strict=True)
    if not esatto.is_relative_to(radice.resolve()) or not esatto.is_file():
        raise FileNotFoundError("Documento fuori dall'archivio dello studio.")
    return esatto


def _scrivi_documento(zip_out: ZipFile, gestore, fascicolo, documento, destinazione: str) -> None:
    try:
        percorso = _percorso_interno(
            gestore.percorso_documento_lettura(fascicolo.id, documento.id), gestore.documents_dir,
        )
    except FileNotFoundError:
        archivio = getattr(fascicolo, "archivio", None)
        if fascicolo.stato != StatoFascicolo.ARCHIVIATO or not archivio or not archivio.percorso_zip:
            raise
        sorgente = _percorso_interno(Path(archivio.percorso_zip), gestore.archive_dir)
        basename = str(documento.percorso).replace("\\", "/").rsplit("/", 1)[-1]
        with ZipFile(sorgente) as zip_case:
            membro = f"documenti/{basename}"
            if zip_case.namelist().count(membro) != 1:
                raise FileNotFoundError("Documento non identificabile nell'archivio del fascicolo.")
            zip_out.writestr(destinazione, decrypt_doc(zip_case.read(membro)))
        return

    with percorso.open("rb") as file:
        cifrato = file.read(len(ENC_MAGIC)) == ENC_MAGIC
    if cifrato:
        zip_out.writestr(destinazione, decrypt_doc(percorso.read_bytes()))
    else:
        zip_out.write(percorso, destinazione)


def esporta_cartella_cliente_zip(cliente, gestore, utente: str, *, archiviati: bool = False) -> io.BytesIO:
    fascicoli = gestore.tutti(id_cliente=cliente.id, archiviati=archiviati)
    data = io.BytesIO()
    indice = {
        "cliente": cliente.nome_completo,
        "fascicoli": [],
        "esportato_il": oggi_roma().isoformat(),
        "esportato_da": utente,
        "inclusi_fascicoli_archiviati": archiviati,
    }
    prefissi: set[str] = set()
    with ZipFile(data, "w", ZIP_DEFLATED) as archivio:
        archivio.writestr("anagrafica.json", json.dumps(cliente.to_dict(), ensure_ascii=False, indent=2))
        for fascicolo in fascicoli:
            cartella = _nome_zip(str(fascicolo.numero).replace("/", "_"), str(fascicolo.id))
            cartella = _unico_zip(cartella, str(fascicolo.id), prefissi)
            prefix = f"fascicoli/{cartella}"
            archivio.writestr(f"{prefix}/fascicolo.json", json.dumps(fascicolo.to_dict(), ensure_ascii=False, indent=2))
            riga = {"id": fascicolo.id, "numero": fascicolo.numero, "titolo": fascicolo.titolo, "documenti": []}
            indice["fascicoli"].append(riga)
            nomi_documenti: set[str] = set()
            for documento in fascicolo.documenti:
                if documento.eliminato_il:
                    continue
                nome = _nome_zip(documento.nome, str(documento.id))
                nome = _unico_zip(nome, str(documento.id), nomi_documenti)
                membro = f"{prefix}/documenti/{nome}"
                try:
                    _scrivi_documento(archivio, gestore, fascicolo, documento, membro)
                except (KeyError, OSError, ValueError, InvalidTag, BadZipFile):
                    riga["documenti"].append({"id": documento.id, "nome": documento.nome, "stato": "non_disponibile"})
                    continue
                riga["documenti"].append({"id": documento.id, "nome": documento.nome, "percorso": membro})
        archivio.writestr("indice.json", json.dumps(indice, ensure_ascii=False, indent=2))
    data.seek(0)
    return data
