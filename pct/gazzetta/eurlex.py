"""Atti della 2ª Serie speciale (Unione europea) collegati al loro testo su EUR-Lex.

La 2ª Serie speciale della Gazzetta Ufficiale riporta gli atti dell'Unione pubblicati nella Gazzetta ufficiale
dell'Unione europea: la pagina dell'atto sul sito della Gazzetta non pubblica il testo completo, che è su EUR-Lex.
Dagli estremi scritti nella descrizione ufficiale del sommario («Regolamento delegato (UE) 2026/1560 della
Commissione», «Direttiva 2013/34/UE», «Regolamento (CE) n. 1896/2006») si ricava il numero CELEX secondo le regole
dell'Ufficio delle pubblicazioni (settore 3 = atti di diritto derivato; R regolamento, L direttiva, D decisione, H
raccomandazione; anno e numero a quattro cifre). Si collega solo quando gli estremi si leggono senza ambiguità: una
descrizione senza estremi UE resta senza collegamento. Per una rettifica il collegamento porta all'atto rettificato,
la cui pagina EUR-Lex elenca anche le rettifiche.

Fonte: Ufficio delle pubblicazioni dell'UE, «CELEX number» (eur-lex.europa.eu/content/help/eurlex-content/celex-number.html).
"""
from __future__ import annotations

import re

URL_EURLEX = "https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX:{celex}"
_LETTERA = {"regolamento": "R", "direttiva": "L", "decisione": "D", "raccomandazione": "H"}
_ISTITUZIONI = r"(?:UE|EU|CE|CEE|Euratom|PESC|UE,\s*Euratom|CE,\s*Euratom)"
# «Regolamento delegato (UE) 2026/1560», «Decisione di esecuzione (UE) 2026/12», «Regolamento (CE) n. 1896/2006»
# L'atto della voce è nominato in testa alla descrizione («Rettifica della direttiva …» per le rettifiche): gli atti
# citati dopo («che modifica il regolamento (UE) 2022/2065») non contano.
_TESTA = r"^(?:rettifica\s+(?:del|della|dell')\s*)?"
_ESTREMI_PRIMA = re.compile(
    rf"{_TESTA}(?P<tipo>regolamento|direttiva|decisione|raccomandazione)(?:\s+(?:delegat[oa]|di\s+esecuzione))?\s+"
    rf"\((?P<ist>{_ISTITUZIONI})\)\s+(?:n\.\s*)?(?P<a>\d{{1,4}})/(?P<b>\d{{1,4}})(?![\d/])", re.IGNORECASE)
# «Direttiva 2013/34/UE», «Decisione 2010/405/UE»
_ESTREMI_DOPO = re.compile(
    rf"{_TESTA}(?P<tipo>regolamento|direttiva|decisione|raccomandazione)(?:\s+(?:delegat[oa]|di\s+esecuzione))?\s+"
    rf"(?P<a>\d{{4}})/(?P<b>\d{{1,4}})/(?P<ist>{_ISTITUZIONI})\b", re.IGNORECASE)


def celex_da_descrizione(descrizione: str) -> str:
    """CELEX dell'atto UE nominato per primo nella descrizione ufficiale; "" se gli estremi non si leggono."""
    testo = " ".join(str(descrizione or "").split())
    m = _ESTREMI_PRIMA.search(testo) or _ESTREMI_DOPO.search(testo)
    if not m:
        return ""
    lettera = _LETTERA[m.group("tipo").lower()]
    a, b = m.group("a"), m.group("b")
    # Dal 2015 gli atti si citano «anno/numero»; prima i regolamenti «numero/anno», le direttive «anno/numero».
    anno_a, anno_b = (bool(re.fullmatch(r"(?:19[5-9]\d|20\d\d)", x)) for x in (a, b))
    if anno_a and (int(a) >= 2015 or not anno_b):
        anno, numero = a, b      # dal 2015 sempre «anno/numero» («2022/2065»); direttive e decisioni anche prima
    elif anno_b:
        anno, numero = b, a      # regolamenti fino al 2014: «numero/anno» («1215/2012», «n. 1896/2006»)
    else:
        return ""
    return f"3{anno}{lettera}{int(numero):04d}"


def url_eurlex(celex: str) -> str:
    return URL_EURLEX.format(celex=celex) if re.fullmatch(r"3\d{4}[RLDH]\d{4}", celex or "") else ""


__all__ = ["celex_da_descrizione", "url_eurlex"]
