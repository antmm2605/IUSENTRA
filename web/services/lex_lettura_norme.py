"""Lettura progressiva. Il contesto firmato conserva riferimento, impronta e posizione."""
import json
import re
from hashlib import sha256
from pathlib import Path

from lex.voce_giuridica.suffissi import ARTICOLO_DETTO
from web.services.lex_colloquio_studio import Clarify, norm, short

ARCHIVE = Path(__file__).resolve().parents[2] / "lex/normativa/integrazioni/biblioteca_20261019/atti"
ACTS = {
    "legge": "legge", "l": "legge", "decreto legislativo": "dlgs", "decreto legge": "dl",
    "decreto ministeriale": "dm", "decreto del presidente della repubblica": "dpr",
    "decreto del presidente del consiglio dei ministri": "dpcm",
    **{key: key for key in ("dlgs", "dl", "dm", "dpr", "dpcm")},
}


def reference(q):
    match = re.fullmatch(
        r"(?:(?:mi |puoi |puoi leggermi |mi puoi )?(?:leggi|leggimi|cerca|dimmi|cosa dice|"
        r"(?:che )?cosa (?:prevede|dispone|stabilisce)|che cosa dice|recita|come recita|riportami) )?"
        rf"(?:l )?((?:articolo|art) ({ARTICOLO_DETTO})) "
        r"(?:del |della |dello )?(.+)", re.sub(r"\b(bis|ter|quater) punto (?=\d)", r"\1 ", q))
    if not match:
        raise Clarify("Mi indichi un solo articolo e il codice o la legge di riferimento?")
    head, article, act = match.groups()
    if re.fullmatch(r"c ?c|c ?p|c ?p ?c|c ?p ?p|c ?p ?a|codice (?:civile|penale|di procedura "
                    r"civile|di procedura penale|del processo amministrativo)|costituzione|cost", act):
        if len(act) <= 5 and act != "cost":
            act = ".".join(act.replace(" ", "")) + "."
        return f"{head} {act}", None, article
    law = re.fullmatch(r"([a-z ]+?) (?:(?:numero|n) )?(\d{1,6}) (?:del |barra )?(\d{4})", act)
    if law:
        kind = ACTS.get(law[1]) or ACTS.get(law[1].replace(" ", ""))
        if kind:
            label = {"legge": "legge", "dlgs": "d.lgs.", "dl": "d.l.", "dm": "d.m.",
                     "dpr": "d.p.r.", "dpcm": "d.p.c.m."}[kind]
            return f"{head} {label} {law[2]}/{law[3]}", f"{kind}_{law[2]}_{law[3]}", article
    raise Clarify("Mi precisa il codice oppure il tipo di atto con numero e anno?")


def archived(key, article):
    path = ARCHIVE / f"{key}.jsonl"
    if not path.is_file():
        return None
    with path.open(encoding="utf-8") as stream:
        rows = [row for row in map(json.loads, stream) if row["chiave"] == key
                and norm(row["articolo"]) == article and row.get("testo", "").strip()
                and row.get("fonte_testo", "").startswith("Normattiva") and row.get("consolidato_al")]
    return rows[0] if len(rows) == 1 else None


def leggi(q, state, prefix):
    from lex.retrieval.normativa import search_normativa_sources

    query, key, article = reference(q)
    sources = search_normativa_sources(query, exact_reference_only=True)
    if len(sources) == 1:
        source = sources[0]
        meta = source.metadata
        full = meta.get("normative_full_text")
        body = full or source.excerpt
        citation = str(meta.get("authority") or "Archivio normativo") + " · " + short(source.title)
        intro = ("Le leggo " if full else "Le leggo un estratto di ") + short(source.title)
    elif key and (row := archived(key, article)):
        body = row["testo"]
        citation = f"Normattiva · {query} · {row['consolidato_al']}"
        notice = "L’indice restituisce più risultati. " if sources else ""
        intro = notice + f"Le leggo {query}, testo consolidato al {row['consolidato_al']}"
    else:
        raise Clarify("Non ho un riscontro univoco nell’archivio. Verifichiamo il riferimento in Lex Normativa.")
    body = " ".join((body or "").split())
    digest = sha256((citation + body).encode()).hexdigest()
    _, previous, start = state.get("lettura", (q, digest, 0))
    if previous != digest or not body:
        raise Clarify("Il testo non è disponibile o è cambiato. Ripartiamo dal riferimento completo?")
    end = min(start + 540, len(body))
    if end < len(body):
        cut = body.rfind(" ", start, end + 1)
        if cut > start:
            end = cut
    after = dict(state)
    after.pop("lettura", None)
    answer = prefix + ("Proseguo. " if start else intro + ". La vigenza alla data di interesse va verificata. ")
    answer += body[start:end].strip()
    if end < len(body):
        after["lettura"] = (q, digest, end)
        answer += " Mi dica continua per il seguito."
    return answer, citation, after
