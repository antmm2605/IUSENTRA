"""Correzione di un passaggio in un documento caricato (Word o testo), salvata come nuova versione.

«Correggi nel documento id D del fascicolo id F il testo «dieci giorni» con «quindici giorni»» prepara la
proposta; nulla si scrive finché non arriva «Conferma correzione documento <codice>» (codice monouso con
scadenza, ``lex/conferme_operazioni.py``). Alla conferma il file corretto sostituisce quello corrente con
``sostituisci_documento``: la versione precedente resta nello storico delle versioni del documento e si può
ripristinare (``lex/http_ripristina_versione.py``).

Regole:

* si correggono solo i documenti modificabili: Word (``.docx``) e testo (``.txt``, ``.md``);
* il passaggio deve comparire una sola volta, così la correzione non tocca punti non voluti;
* un documento firmato digitalmente o imbustato (``.p7m``, ``.enc``, PDF con firma) **non si modifica mai**:
  la firma attesta quel contenuto (art. 20 e 24 CAD, D.Lgs. 82/2005; art. 12 D.M. 44/2011). Per i PDF, firmati o
  no, si propone di preparare una bozza corretta;
* se il file è cambiato fra la proposta e la conferma (impronta SHA-256 diversa), la conferma non vale.

Permessi: «fascicoli.leggi» e «fascicoli.scrivi», come la sezione Documenti del fascicolo.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import time
from hashlib import sha256

from flask import current_app, g, session

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r'(?:correggi|sostituisci) nel (?:documento|file) (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|id [a-z0-9_-]+)'
    r"(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))? il testo «(?P<prima>[^»]{1,1200})» con «(?P<dopo>[^»]{0,1200})»", re.I)
_CONFERMA = re.compile(r"conferma correzione documento ([a-f0-9]{24})", re.I)
_AMBITO = "correzione_documento"
WORD = (".docx",)
TESTO = (".txt", ".md")
NON_MODIFICABILE = ("Il documento è firmato digitalmente o imbustato: la firma attesta quel contenuto e non lo modifico. "
                    "Posso preparare una bozza corretta da rivedere e firmare di nuovo.")
SOLO_WORD_E_TESTO = ("Correggo solo documenti Word (.docx) e di testo. Un PDF non si modifica nel testo: posso preparare "
                     "una bozza corretta da rivedere.")


def e_firmato(documento, dati: bytes = b"") -> bool:
    """Firmato digitalmente o imbustato: dal dato del fascicolo, dall'estensione e dalla firma dentro il file."""
    nome = str(getattr(documento, "nome", "") or "").casefold()
    if getattr(documento, "firmato_digitalmente", False) or nome.endswith((".p7m", ".enc", ".p7s", ".tsd")):
        return True
    if dati:
        from pct.document_signature_state import document_bytes_have_real_digital_signature

        return bool(document_bytes_have_real_digital_signature(dati, getattr(documento, "nome", "")))
    return False


def _paragrafi(documento_word):
    yield from documento_word.paragraphs
    for tabella in documento_word.tables:
        for riga in tabella.rows:
            for cella in riga.cells:
                yield from cella.paragraphs


def testo_modificabile(dati: bytes, nome: str) -> str | None:
    """Il testo del documento, un paragrafo per riga, se è Word o testo; None se il formato non si corregge."""
    nome = str(nome or "").casefold()
    if nome.endswith(WORD):
        from docx import Document

        return "\n".join(p.text for p in _paragrafi(Document(io.BytesIO(dati))))
    if nome.endswith(TESTO):
        return dati.decode("utf-8-sig")
    return None


def _corretto(dati: bytes, nome: str, prima: str, dopo: str) -> bytes:
    """Il file con la sola occorrenza di ``prima`` sostituita; ValueError se non è esattamente una."""
    if str(nome).casefold().endswith(TESTO):
        testo = dati.decode("utf-8-sig")
        if testo.count(prima) != 1:
            raise ValueError("occorrenze")
        return testo.replace(prima, dopo, 1).encode("utf-8")
    from docx import Document

    documento_word = Document(io.BytesIO(dati))
    paragrafi = [p for p in _paragrafi(documento_word) if prima in p.text]
    if len(paragrafi) != 1 or paragrafi[0].text.count(prima) != 1:
        raise ValueError("occorrenze")
    paragrafo = paragrafi[0]
    tratto = next((r for r in paragrafo.runs if prima in r.text), None)
    if tratto is not None:  # il passaggio sta in un solo tratto: la formattazione resta com'è
        tratto.text = tratto.text.replace(prima, dopo, 1)
    else:  # il passaggio attraversa più tratti: il paragrafo prende la formattazione del primo tratto
        nuovo = paragrafo.text.replace(prima, dopo, 1)
        for indice, r in enumerate(paragrafo.runs):
            r.text = nuovo if indice == 0 else ""
    uscita = io.BytesIO()
    documento_word.save(uscita)
    return uscita.getvalue()


def correggi_documento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    conferma = _CONFERMA.fullmatch(testo)
    if not (richiesta or conferma):
        return None

    from web.helpers import get_fascicoli
    from web.services.archivio_letture_runtime import _bytes_documento

    from .http_depositi_portale import _scheda
    from .http_documento_cliente import _seleziona_documenti

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO)
        if scheda:
            payload["lex_unified_chat"] = {"engine": "Documenti e atti", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("fascicoli.leggi", "fascicoli.scrivi")):
        return risposta("Il profilo attivo non consente di correggere i documenti del fascicolo.")
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta.get("utente") != str(utente.id) or proposta.get("studio") != session.get("tenant_slug")
                    or time.time() - proposta.get("creato", 0) > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), "", proposta["fascicolo"])
            candidati = _seleziona_documenti(fascicoli, "id " + proposta["documento"]) if len(fascicoli) == 1 else []
            if len(candidati) != 1:
                return risposta("Il documento non è più disponibile nel fascicolo.")
            fascicolo, documento = candidati[0]
            dati = _bytes_documento(str(fascicolo.id), documento)
            if not dati or sha256(dati).hexdigest() != proposta["impronta"] or e_firmato(documento, dati):
                return risposta("Il documento è cambiato dopo la proposta: non ho applicato la correzione. Riapri la proposta.")
            nuovo = _corretto(dati, documento.nome, proposta["prima"], proposta["dopo"])
            from web.services.document_crypto import encrypt_doc

            get_fascicoli().sostituisci_documento(
                str(fascicolo.id), str(documento.id), nome_file=documento.nome, contenuto=encrypt_doc(nuovo),
                caricato_da=str(getattr(utente, "username", "") or utente.id),
                note=f"Correzione da Lex: «{proposta['prima'][:80]}» → «{proposta['dopo'][:80]}»",
                hash_contenuto_sha256=sha256(nuovo).hexdigest(), salvataggio_mirato=True)
            scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo), ("Testo sostituito", proposta["prima"]),
                                              ("Nuovo testo", proposta["dopo"] or "Rimosso")])
            scheda["actions"] = [{"label": "Mostra lo storico delle versioni",
                                  "prompt": f"Mostra lo storico delle versioni del documento id {documento.id} del fascicolo id {fascicolo.id}"}]
            return risposta("Correzione salvata come nuova versione. La versione precedente resta nello storico del documento.", scheda)

        prima, dopo = richiesta["prima"], richiesta["dopo"]
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), (richiesta["fascicolo"] or "").strip(' “”«»"'), fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
        candidati = _seleziona_documenti(fascicoli, richiesta["nome"].strip(' “”«»"'))
        if len(candidati) != 1:
            return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
        fascicolo, documento = candidati[0]
        if e_firmato(documento):
            return risposta(NON_MODIFICABILE)
        if not documento.nome.casefold().endswith(WORD + TESTO):
            return risposta(SOLO_WORD_E_TESTO)
        dati = _bytes_documento(str(fascicolo.id), documento)
        if not dati:
            return risposta("Non riesco a leggere il file del documento: non propongo correzioni.")
        if e_firmato(documento, dati):
            return risposta(NON_MODIFICABILE)
        if prima == dopo:
            return risposta("Il nuovo testo coincide con quello da sostituire.")
        try:
            _corretto(dati, documento.nome, prima, dopo)
        except ValueError:
            return risposta("Indica un passaggio di testo continuo che compaia una sola volta nel documento.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {"creato": time.time(), "utente": str(utente.id), "studio": session.get("tenant_slug"),
                                       "fascicolo": str(fascicolo.id), "documento": str(documento.id), "nome": documento.nome,
                                       "prima": prima, "dopo": dopo, "impronta": sha256(dati).hexdigest()})
        scheda = _scheda(documento.nome, [("Fascicolo", fascicolo.titolo), ("Testo attuale", prima),
                                          ("Testo proposto", dopo or "Da rimuovere")])
        scheda["actions"] = [{"label": "Conferma correzione documento", "kind": "mutation", "requires_confirmation": True,
                             "prompt": f"Conferma correzione documento {nonce}"}]
        return risposta("Controlla la correzione. Sarà salvata come nuova versione: l’originale resta nello storico del documento.",
                        scheda)
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except Exception:
        current_app.logger.exception("Correzione del documento da Lex non riuscita")
        return risposta("Il gestionale non ha applicato la correzione. Il documento non è stato modificato.")
