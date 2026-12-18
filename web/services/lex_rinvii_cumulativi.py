"""Separazione prudente dei gruppi di cause in un singolo provvedimento."""
import re
from datetime import datetime


_GROUP = re.compile(r"\b(?:i\s+)?procedimenti\b", re.I)
_ORDER = re.compile(r"\bsono\s+rinviati\b", re.I)
_RG = re.compile(r"(\d{1,8})\s*/\s*((?:19|20)?\d\d)\b")
_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{4}\b")


def _members(raw):
    numbers = set()
    raw = re.sub(r"^recanti\s+", "", raw.strip(), flags=re.I)
    for item in re.split(r"[;,]", raw):
        item = re.sub(r"\+\s*sub\s*\.?\s*\d{1,5}\s*$", "", item, flags=re.I)
        item = re.sub(r"^(?:r\.?\s*g\.?\s*)?(?:nn?\s*[.°º:]?\s*)?", "", item.strip(), flags=re.I)
        match = _RG.fullmatch(item)
        if not match:
            return set()
        numbers.add(f"{int(match[1])}/{match[2]}")
    return numbers


def _clause(raw):
    clause = " ".join(raw.split())
    # Fermarsi al primo punto di fine frase, senza spezzare le date.
    clause = re.split(r"(?<!\bart)\.(?=\s|$)", clause, maxsplit=1, flags=re.I)[0]
    if not re.match(r"^all[’']udienza del ", clause, re.I) or len(clause) > 450:
        return ""
    dates = _DATE.findall(clause)
    if not dates or not _DATE.match(clause.split(" ", 2)[-1]):
        return ""
    try:
        for date in dates:
            datetime.strptime(re.sub(r"[.-]", "/", date), "%d/%m/%Y")
    except ValueError:
        return ""
    if re.search(r"\b(?:non|revoca|rettifica|eccetto|salvo|tranne|esclus[oi]|rinvia|chiede|istanza)\b", clause, re.I):
        return ""
    if re.search(r"\bin presenza\b", clause, re.I) and len(dates) == 1 and not re.search(
            r"\b(?:deposito|note|termine|sostituisce)\b", clause, re.I):
        return clause
    if (len(dates) == 2 and re.search(r"\bsostituisce con il deposito di note scritte\b", clause, re.I)
            and re.search(r"\bentro il termine (?:perentorio )?del " + _DATE.pattern, clause, re.I)):
        return clause
    return ""


def gruppo_rinvio(body, expected):
    """None per atti ordinari, stringa vuota quando il gruppo non è verificabile."""
    orders = list(_ORDER.finditer(body))
    if len(orders) < 2:
        return None
    if not expected or not re.fullmatch(r"\d{1,8}/(?:19|20)\d\d", expected) or len(orders) > 50:
        return ""
    lead = body[:orders[0].start()]
    if not re.search(r"\b(?:giudice|tribunale|corte)\b", lead, re.I) or re.search(
            r"\b(?:chiede|richiede|domanda|voglia|istanza|conclusioni|propone|richiesta|"
            r"memoria|comparsa|ricorso|citazione|richiama|riferisce|riporta|qualora|se)\b", lead, re.I):
        return ""
    if lead.count("«") > lead.count("»") or lead.count("“") > lead.count("”") or lead.count('"') % 2:
        return ""
    # L'anno breve è utilizzabile solo dopo il confronto dell'intero RG in testata.
    abbreviated = expected.split("/")[0] + "/" + expected[-2:]
    before = 0
    selected = []
    for i, order in enumerate(orders):
        headers = list(_GROUP.finditer(body, before, order.start()))
        if not headers:
            return ""
        members = _members(body[headers[-1].end():order.start()])
        if not members:
            return ""
        if expected in members or abbreviated in members:
            end = orders[i+1].start() if i+1 < len(orders) else len(body)
            selected.append(_clause(body[order.end():end]))
        before = order.end()
    return selected[0] if len(selected) == 1 else ""
