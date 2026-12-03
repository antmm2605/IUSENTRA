"""Consultazione e download dello storico di un documento del fascicolo."""
from __future__ import annotations

import re
from hashlib import sha256

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_NUMERO_VERSIONE = r'attuale|[1-9]\d{0,7}'
_RICHIESTA = re.compile(
    r'(?:(?P<azione>mostra(?:mi)?|consulta|leggi(?:mi)?|elenca|scarica|trascrivi(?:mi)?|riassumi(?:mi)?|sintetizza)'
    r' (?:(?:lo|la|le) )?(?:(?:storico(?: delle versioni)?|versioni)|versione (?P<versione>' + _NUMERO_VERSIONE + r'))'
    r'|confronta (?:(?P<binario>byte per byte) )?(?:le )?versioni (?P<da>' + _NUMERO_VERSIONE + r') (?:e|con) (?P<a>' + _NUMERO_VERSIONE + r'))'
    r' (?:del )?documento (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+)'
    r'(?: (?:del|nel) fascicolo (?P<fascicolo>.+?))?'
    r'(?:(?: pagina (?P<pagina>[1-9]\d{0,4})(?: parte (?P<parte>[1-9]\d{0,4}))?)'
    r'|(?: da pagina (?P<prima>[1-9]\d{0,4}) a pagina (?P<ultima>[1-9]\d{0,4})))?', re.I,
)
_PER_PAGINA = 8


def versioni_documento_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not match:
        return None

    from flask import g
    from pct.document_crypto import ChiaveDocumentiMancante, decrypt_doc
    from pct.formatting import format_datetime_it
    from web.helpers import get_fascicoli
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.document_tools import DocumentToolError
    from web.services.documento_versioni import leggi_versione_documento, versioni_documento

    from .http_documento_cliente import _sintesi_documento, _testo_documento, formatta_testo_documento

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="versioni_documento")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Storico del documento", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("fascicoli.leggi"):
        return risposta("Il profilo attivo non consente di consultare i documenti del fascicolo.")

    gestore = get_fascicoli()
    fascicoli = fascicoli_per_riferimento(gestore, (match["fascicolo"] or "").strip(' “„”«»"'), fascicolo_id)
    if len(fascicoli) != 1:
        return risposta("Indica un solo fascicolo visibile. Puoi usare l’ID oppure il RG con l’ufficio giudiziario.")
    fascicolo = fascicoli[0]
    nome = match["nome"].strip(' “„”«»"').casefold()
    if nome.startswith("id "):
        candidati = [d for d in fascicolo.documenti if d.id.casefold() == nome[3:].strip()]
    else:
        candidati = [d for d in fascicolo.documenti if nome in {
            d.nome.casefold(), str(d.nome_originale or "").casefold(), str(getattr(d, "nome_portale", "") or "").casefold(),
        }]
    if len(candidati) != 1:
        return risposta("Indica un solo documento presente nel fascicolo. Se il nome è ambiguo, usa l’ID.")
    doc = candidati[0]
    righe = versioni_documento(gestore, fascicolo.id, doc)
    riepilogo = _scheda(doc.nome, [("Fascicolo", fascicolo.titolo), ("Versioni precedenti", len(righe) - 1)])
    if match["da"]:
        if match["binario"] and (match["pagina"] or match["prima"]):
            return risposta("Il confronto binario riguarda i file completi. Ometti la pagina.", [riepilogo])
        if match["prima"] or match["parte"]:
            return risposta("Indica una sola pagina per il confronto.", [riepilogo])
        return _confronto_versioni(
            risposta, gestore, doc, righe, match["da"].casefold(), match["a"].casefold(), int(match["pagina"] or 1),
            binario=bool(match["binario"]),
        )
    corrente_disponibile = bool(righe[0]["href"])
    puo_ripristinare = corrente_disponibile and utente.ha_permesso("fascicoli.scrivi")
    versione = (match["versione"] or "").casefold()
    if versione:
        righe = [r for r in righe if r["numero"] == versione]
        if not righe:
            return risposta("La versione indicata non è nello storico.", [riepilogo])
    azione = match["azione"].casefold()
    sintesi = azione.startswith(("riassumi", "sintetizza"))
    lettura = azione.startswith(("leggi", "trascrivi"))
    if sintesi or (lettura and versione):
        if not versione:
            return risposta("Indica il numero della versione da sintetizzare oppure scrivi «versione attuale».", [riepilogo])
        voce = righe[0]
        if not voce["href"]:
            return risposta("Il file di questa versione non è disponibile nello storico.", [riepilogo])
        fonte = _scheda("Versione attuale" if versione == "attuale" else f"Versione {versione}", [
            ("File", voce["nome"]), ("Impronta archiviata", voce["impronta"]),
        ])
        fonte["actions"] = [{"label": "Scarica la versione letta", "kind": "download", "href": voce["href"]}]
        try:
            nome_file, dati = leggi_versione_documento(
                gestore, doc, versione, str(voce["impronta"]).casefold(), decrypt_doc, limite_bytes=MAX_DOCUMENTO_BYTES,
            )
            riferimento_esatto = f"versione {versione} del documento id {doc.id} nel fascicolo id {fascicolo.id}"
            if sintesi:
                prima = int(match["prima"] or match["pagina"] or 1)
                ultima = int(match["ultima"]) if match["ultima"] else prima if match["pagina"] else None
                messaggio, blocchi = _sintesi_documento(dati, nome_file, prima, ultima, comando=f"Sintetizza la {riferimento_esatto}")
            else:
                if match["prima"]:
                    return risposta("Per trascrivere il testo indica una pagina alla volta.", [fonte])
                pagina = int(match["pagina"] or 1)
                parte = int(match["parte"] or 1)
                testo, totale, origine, avvisi = _testo_documento(dati, nome_file, pagina)
                messaggio, blocchi = formatta_testo_documento(
                    testo, totale, origine, avvisi, nome_file, pagina, parte, comando=f"Leggi la {riferimento_esatto}",
                )
        except ChiaveDocumentiMancante:
            return risposta("La chiave dell’archivio cifrato non è disponibile.", [fonte])
        except (ValueError, FileNotFoundError, LookupError, DocumentToolError) as errore:
            return risposta(str(errore), [fonte])
        except Exception:
            return risposta("Il lettore non ha potuto estrarre il testo di questa versione.", [fonte])
        return risposta(messaggio, [*blocchi, fonte])
    pagina = int(match["pagina"] or 1)
    pagine = (len(righe) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Lo storico è disponibile in {pagine} pagine.", [riepilogo])
    inizio = (pagina - 1) * _PER_PAGINA
    blocchi = [riepilogo]
    for riga in righe[inizio:inizio + _PER_PAGINA]:
        attuale = riga["numero"] == "attuale"
        scheda = _scheda("Versione attuale" if attuale else f"Versione {riga['numero']}", [
            ("File", riga["nome"]), ("Caricata il" if attuale else "Sostituita il", format_datetime_it(riga["data"])),
            ("Operatore", riga["operatore"]), ("Dimensione archiviata in byte", riga["dimensione"]),
            ("Impronta archiviata", riga["impronta"]), ("File", "Non disponibile" if not riga["href"] else ""),
        ])
        if riga["href"]:
            scheda["actions"] = [{"label": "Scarica questa versione", "kind": "download", "href": riga["href"]}]
            if not attuale and corrente_disponibile:
                scheda["actions"].append({
                    "label": "Confronta con la versione attuale",
                    "prompt": (
                        f"Confronta le versioni {riga['numero']} e attuale del documento id {doc.id} "
                        f"nel fascicolo ID {fascicolo.id}"
                    ),
                })
                scheda["actions"].append({
                    "label": "Confronta byte per byte con la versione attuale",
                    "prompt": f"Confronta byte per byte le versioni {riga['numero']} e attuale "
                              f"del documento ID {doc.id} nel fascicolo ID {fascicolo.id}",
                })
            if not attuale and puo_ripristinare:
                scheda["actions"].append({
                    "label": "Proponi il ripristino di questa versione",
                    "prompt": (
                        f"Ripristina la versione {riga['numero']} del documento id {doc.id} "
                        f"nel fascicolo ID {fascicolo.id}"
                    ),
                })
        blocchi.append(scheda)
    if pagine > 1:
        comando = f"Mostra le versioni del documento ID {doc.id} nel fascicolo ID {fascicolo.id}"
        navigazione = []
        if pagina > 1:
            navigazione.append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
        if pagina < pagine:
            navigazione.append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
        blocchi.append({"type": "actions", "items": navigazione})
    return risposta(f"Storico del documento. Pagina {pagina} di {pagine}.", blocchi)


def _confronto_versioni(risposta, gestore, doc, righe, da: str, a: str, pagina: int, *, binario: bool = False) -> dict:
    from difflib import SequenceMatcher

    from pct.document_crypto import ChiaveDocumentiMancante, decrypt_doc
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES
    from web.services.document_tools import DocumentToolError
    from web.services.documento_versioni import leggi_versione_documento

    from .http_documento_cliente import _testo_documento

    if da == a:
        return risposta("Indica due versioni diverse.")
    indice = {riga["numero"]: riga for riga in righe}
    estratti, fonti, contenuti = [], [], []
    for numero in (da, a):
        voce = indice.get(numero)
        if not voce or not voce["href"]:
            return risposta(f"Il file della versione {numero} non è disponibile nello storico.")
        try:
            nome, dati = leggi_versione_documento(
                gestore, doc, numero, str(voce["impronta"]).casefold(), decrypt_doc, limite_bytes=MAX_DOCUMENTO_BYTES
            )
            if not binario:
                testo, totale, origine, avvisi = _testo_documento(dati, nome, pagina)
        except ChiaveDocumentiMancante:
            return risposta("La chiave dell’archivio cifrato non è disponibile.")
        except (ValueError, FileNotFoundError, LookupError, DocumentToolError) as errore:
            return risposta(str(errore))
        if binario:
            contenuti.append(dati)
            fonte = _scheda(f"Versione {numero}", [
                ("File", voce["nome"]), ("SHA-256 del contenuto", sha256(dati).hexdigest()),
                ("Dimensione in byte", len(dati)),
            ])
            fonte["actions"] = [{"label": "Scarica il file confrontato", "kind": "download", "href": voce["href"]}]
            fonti.append(fonte)
            continue
        if pagina > totale or not testo.strip():
            return risposta(f"La pagina {pagina} non contiene testo leggibile nella versione {numero}.")
        if len(testo) > 160_000:
            return risposta("La pagina supera il limite del confronto interattivo.")
        estratti.append([riga.strip() for riga in testo.splitlines() if riga.strip()])
        fonte = _scheda(f"Versione {numero}", [
            ("File", voce["nome"]), ("Impronta archiviata", voce["impronta"]), ("Origine del testo", origine),
            ("Avvisi", " ".join(avvisi)),
        ])
        fonte["actions"] = [{"label": "Scarica il file confrontato", "kind": "download", "href": voce["href"]}]
        fonti.append(fonte)

    if binario:
        return risposta(
            "Le versioni coincidono byte per byte." if contenuti[0] == contenuti[1]
            else "Le versioni hanno contenuti binari diversi.",
            fonti,
        )

    precedente, successiva = estratti
    if max(map(len, estratti)) > 2500:
        return risposta("La pagina supera il limite di righe del confronto interattivo.", fonti)
    cambi = []
    for tipo, inizio, fine, nuovo_inizio, nuovo_fine in SequenceMatcher(None, precedente, successiva).get_opcodes():
        if tipo != "equal":
            cambi.append((precedente[inizio:fine], successiva[nuovo_inizio:nuovo_fine]))
    if not cambi:
        return risposta(f"Le versioni hanno lo stesso testo estratto a pagina {pagina}.", fonti)

    blocchi = []
    for numero, cambio in enumerate(cambi[:12], 1):
        campi = []
        for etichetta, righe_modificate in zip(("Prima", "Dopo"), cambio):
            estratto = " · ".join(righe_modificate)
            campi.append((etichetta, estratto if len(estratto) <= 900 else estratto[:900] + "…"))
        blocchi.append(_scheda(f"Modifica {numero}", campi))
    limite = " La scheda mostra le prime 12 modifiche." if len(cambi) > 12 else ""
    return risposta(f"Confronto del testo estratto a pagina {pagina}. Modifiche rilevate: {len(cambi)}.{limite}", [*blocchi, *fonti])
