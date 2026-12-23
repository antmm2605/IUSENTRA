"""Documenti al telefono: nomi detti in modo umano, riassunto da avvocato, materia della pratica.

* **Nomi.** Al telefono un documento non si chiama «COPIA NON CRITTOGRAFATA DEPOSITO TELEMATICO: Ricorso.pdf
  RG: 1134 - 2025 [JQ261-L01] [RefID_001_x]» ma «copia del deposito telematico, Ricorso»: via estensioni, codici
  del deposito e numero di ruolo già detto con la pratica. Il nome scritto resta quello della sezione Documenti.
* **Riassunto.** Lo compone il codice, senza modello linguistico, da ciò che è verificabile: i dati del fascicolo
  (parti, ufficio, oggetto), i fatti di merito ancorati al testo (``pct/archivio_letture/estrazione_merito.py``, con
  la pagina quando il motore l'ha salvata) e i passaggi letterali su richieste, decisione, udienza, termini e importi
  che la lettura degli atti già individua (``web/services/lex_lettura_atti.py``). Ogni passaggio è citato fra
  virgolette; se una parte manca nel testo lo si dice. Nessuna frase nasce senza un'ancora nel documento
  (regola del registro delle letture, ``CLAUDE.md``).
* **Materia.** In una chiamata dentro una pratica la materia è quella della pratica: serve a non chiedere
  «civile o penale?» quando il fascicolo lo dice già.

Base normativa: nessuna funzione giuridica nuova; integrità dei documenti letti, art. 20 CAD e art. 3 D.M. 44/2011.
"""
from __future__ import annotations

import re

_ESTENSIONI = r"pdf|p7m|eml|msg|docx?|xlsx?|odt|rtf|txt|xml|zip|tsd|jpe?g|png|tiff?|html?"
_CODICI = re.compile(r"(?<!\s)\s*\[(?:[A-Z]{2}\d{2,4}-[A-Z]\d{2}|RefID_[^\]\s]+|Notifica_ID:[^\]\s]+|[A-Za-z]+_?ID[_:][^\]\s]+)\]")
_PREFISSI = [
    (re.compile(r"\bCOPIA NON CRITTOGRAFATA DEPOSITO TELEMATICO:\s*", re.I), "copia del deposito telematico, "),
    (re.compile(r"\bDEPOSITO TELEMATICO:\s*", re.I), "deposito telematico, "),
    (re.compile(r"\bACCETTAZIONE:\s*"), "ricevuta di accettazione, "),
    (re.compile(r"\bCONSEGNA:\s*"), "ricevuta di consegna, "),
    (re.compile(r"\bPOSTA CERTIFICATA[_:]\s*", re.I), "posta certificata, "),
]
# Senza «\s*» iniziale (tempo quadratico su molti spazi, CodeQL 21/12/2026): gli spazi rimasti si tolgono in fondo.
_RUOLO_NEL_NOME = re.compile(r"\bRG:\s*\d{1,8}\s*[-,/]\s*(?:19|20)\d\d\b")
_PASSAGGI = (("domande", "Richieste"), ("motivazione", "Motivi"), ("decisione", "Decisione"), ("udienza", "Udienza"),
             ("termini", "Termini"), ("importi", "Importi"))
_RICHIESTA_DI_PARTE = re.compile(r"\b(?:chiede|chiedono|voglia|conclude per|ricorre affinch[eé]|domanda che|insta affinch[eé])\b", re.I)
_CAMPI = {"merito_decisione": "Decisione", "merito_decreto_ingiuntivo": "Decreto ingiuntivo", "merito_diffida": "Diffida",
          "merito_risposta": "Risposta", "merito_contratto": "Contratto", "merito_fattura": "Fattura", "merito_verbale": "Verbale"}


def nome_umano(nome: str) -> str:
    """Il nome del documento come lo direbbe una persona: senza estensione, codici del deposito e numero di ruolo."""
    testo = str(nome or "")
    testo = _CODICI.sub("", testo)
    testo = _RUOLO_NEL_NOME.sub("", testo)
    testo = re.sub(rf"(?:\.(?:{_ESTENSIONI}))+(?=$|[\s,;:)\]])", "", testo, flags=re.I)
    for regola, detto in _PREFISSI:
        testo = regola.sub(detto, testo)
    testo = testo.replace("_", " ")
    testo = re.sub(r"\s+([,;.])", r"\1", " ".join(testo.split())).strip(" ,;:-")
    return testo or str(nome or "").strip()


def _senza_spazi_prima_dei_segni(testo: str) -> str:
    """«atto , caricato» → «atto, caricato», in un solo passaggio sul testo."""
    uscita: list[str] = []
    for carattere in testo:
        if carattere in ",;.":
            while uscita and uscita[-1].isspace():
                uscita.pop()
        uscita.append(carattere)
    return "".join(uscita)


def voce_documenti(voce: str) -> str:
    """Toglie da una risposta parlata estensioni e codici dei nomi dei documenti e dice «caricato» invece di «caricamento:»."""
    if not voce or not re.search(rf"\.(?:{_ESTENSIONI})\b|\[RefID_|\[Notifica_ID|TELEMATICO:|caricamento:", voce, re.I):
        return voce
    detto = _CODICI.sub("", voce)
    detto = _RUOLO_NEL_NOME.sub("", detto)
    detto = re.sub(rf"(?<=[\w)])(?:\.(?:{_ESTENSIONI}))+(?=$|[\s,;:)\]»]|\.(?:\s|$))", "", detto, flags=re.I)
    for regola, sostituto in _PREFISSI:
        detto = regola.sub(sostituto, detto)
    detto = re.sub(r"(?:,\s*)?caricamento:\s*", ", caricato ", detto)
    detto = re.sub(r"(?<=\w)_(?=\w)", " ", detto)
    detto = re.sub(r"(?:(?<=\. )|^)([a-zàèéìòù])", lambda m: m[1].upper(), _senza_spazi_prima_dei_segni(detto))
    return " ".join(detto.split())


def materia_del_fascicolo(pratica) -> str:
    """«civile», «penale», «amministrativo» o «tributario» se il fascicolo lo dice con sicurezza; altrimenti vuoto."""
    if pratica is None:
        return ""
    dati = " ".join(str(getattr(pratica, c, "") or "") for c in ("tipo_procedimento", "area_pratica", "tribunale", "oggetto",
                                                                  "materia", "rito")).lower()
    if re.search(r"\bpenal\w*|\bprocura della repubblica|\bg\.?i\.?p\b|\bg\.?u\.?p\b|\bsorveglianza|\bassise|\bindagat\w*|\bimputat\w*", dati):
        return "penale"
    if re.search(r"\btar\b|consiglio di stato|\bamministrativ\w*", dati):
        return "amministrativo"
    if re.search(r"\btributar\w*|\bcgt\b|commissione tributaria", dati):
        return "tributario"
    if re.search(r"\blavoro\b|retribuz\w*|previdenz\w*|\bcivil\w*|giudice di pace|\btribunale\b|corte d.appello|locazion\w*|"
                 r"\bfamiglia\b|esecuzion\w*|decreto ingiuntivo|monitorio", dati):
        return "civile"
    return ""


def _data_it(valore) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(valore or ""))
    return f"{m[3]}/{m[2]}/{m[1]}" if m else ""


def _pagina(prove) -> str:
    return next((str(p.get("dettaglio")) for p in prove or [] if isinstance(p, dict) and p.get("codice") == "pagina"
                 and p.get("dettaglio")), "")


def riassunto(pratica, documento, nome: str, testo: str, origine: str, estrai) -> str:
    """Riassunto del documento composto dai dati del fascicolo, dai fatti ancorati e dai passaggi letterali.

    ``estrai(tema)`` è l'estrattore dei passaggi della lettura degli atti. Se dal testo non si ricava nulla di
    verificabile oltre ai dati del fascicolo, il riassunto lo dice e propone la lettura.
    """
    from pct.archivio_letture.estrazione_merito import _pagina as pagina_del_passaggio
    from pct.archivio_letture.estrazione_merito import estrai_merito, frase_intera

    try:
        from web.services.archivio_letture_runtime import pagine_documento

        pagine = pagine_documento(pratica, documento)
    except Exception:  # le pagine sono un aiuto: senza, il riassunto resta senza numero di pagina
        pagine = []
    righe: list[str] = []
    quando = _data_it(getattr(documento, "data_caricamento", ""))
    righe.append(f"Riassunto di {nome_umano(nome)}" + (f", caricato il {quando}" if quando else "") + ".")
    cliente, controparte = str(getattr(pratica, "nome_cliente", "") or "").strip(), str(getattr(pratica, "controparte", "") or "").strip()
    if cliente or controparte:
        ufficio = str(getattr(pratica, "tribunale", "") or "").strip()
        righe.append("Parti, dal fascicolo: " + (f"assistiamo {cliente}" if cliente else "") +
                     (f"{' contro ' if cliente else 'controparte '}{controparte}" if controparte else "") +
                     (f", davanti a {ufficio}" if ufficio else "") + ".")
    if oggetto := str(getattr(pratica, "oggetto", "") or "").strip():
        righe.append(f"Oggetto, dal fascicolo: {oggetto}.")
    trovati = 0
    visti: list[str] = []
    try:
        fatti = estrai_merito(testo, origine="nativo" if origine == "pdf" else "ocr", nome=str(getattr(documento, "nome", "") or nome),
                              pagine=pagine, cliente=cliente)
    except Exception:  # un documento che l'estrazione non sa leggere si riassume dai soli passaggi letterali
        fatti = []
    for fatto in fatti[:4]:
        frase = str(fatto.valore_letto or "").strip()
        if not frase:
            continue
        pagina = _pagina(fatto.prove)
        nota = (f" (pagina {pagina})" if pagina else "") + ("" if fatto.verifica == "verificata" else " — lettura da confrontare con l’originale")
        righe.append(f"{_CAMPI.get(fatto.campo, 'Fatto')}: {frase.rstrip('.')}{nota}.")
        visti.append(frase)
        trovati += 1
    for tema, titolo in _PASSAGGI:
        try:
            passaggio = str(estrai(tema) or "").strip()
        except Exception:
            passaggio = ""
        if not passaggio and tema == "domande" and (richiesta := _RICHIESTA_DI_PARTE.search(testo)):
            # Atto di parte: la frase intera in cui la parte chiede, presa alla lettera dal testo.
            passaggio = frase_intera(testo, richiesta.start()).strip()
        nucleo = passaggio.lstrip("… ").rstrip(" …")
        if not nucleo or any(nucleo[:60] in v or v.lstrip("… ")[:60] in nucleo for v in visti):
            continue
        posizione = testo.find(passaggio[:50].rstrip(" …"))
        pagina = pagina_del_passaggio(testo, max(posizione, 0), passaggio, pagine) if posizione >= 0 and pagine else ""
        righe.append(f"{titolo}: «{passaggio}»" + (f" (pagina {pagina})" if pagina else "") + ".")
        visti.append(passaggio)
        trovati += 1
    if not trovati:
        # Nulla di verificabile nel testo: si dice, invece di riempire il riassunto con frammenti.
        righe.append("Nel testo letto non trovo passaggi certi su richieste, decisione, udienza o termini: non li ricostruisco. "
                     "Posso leggerle il documento dall’inizio.")
        return " ".join(righe)
    if origine == "ocr":
        righe.append("Il testo viene dal riconoscimento ottico: le citazioni vanno confrontate con l’originale.")
    righe.append("Se vuole, le leggo un punto per intero.")
    return " ".join(righe)
