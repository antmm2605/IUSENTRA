"""Al telefono con l'avvocato si dà del Lei: i testi scritti con il «tu» si dicono alla terza persona.

Le schede di legge parlano a chi legge («hai sessanta giorni», «scrivi subito»); una segretaria al telefono direbbe «ha
sessanta giorni», «scriva subito». Prima si convertivano poche forme e uscivano frasi miste («e tu non ha nascosto nulla»,
prova del 26/12/2026). Le regole sono verificate su tutti i testi delle schede (``tests/test_lex_voce_lei.py``).
"""
from __future__ import annotations

import re

from web.services import lex_voce_lei_parole as parole

#: Seconda persona → terza. Le parole che sono anche nomi («i rischi», «le leggi») stanno in ``_ANCHE_NOMI``.
_VERBI = {
    "accetti": "accetta", "accorgi": "accorge", "amministri": "amministra", "assisti": "assiste", "avevi": "aveva", "avrai": "avrà",
    "avresti": "avrebbe", "conosci": "conosce", "conoscevi": "conosceva", "decidi": "decide", "devi": "deve",
    "dimostri": "dimostra", "disconosci": "disconosce", "dovrai": "dovrà", "dovresti": "dovrebbe", "eri": "era", "fai": "fa",
    "guidavi": "guidava", "hai": "ha", "lavoravi": "lavorava", "occupi": "occupa", "paghi": "paga", "passavi": "passava",
    "perdi": "perde", "potevi": "poteva", "potrai": "potrà", "potresti": "potrebbe", "puoi": "può", "raccogli": "raccoglie",
    "ricevi": "riceve", "riprendi": "riprende", "sai": "sa", "sapevi": "sapeva", "sarai": "sarà", "scopri": "scopre", "smetti": "smette", "stai": "sta",
    "spendi": "spende", "tieni": "tiene", "togli": "toglie", "vai": "va", "vieni": "viene", "vivevi": "viveva",
    "vuoi": "vuole", "chiedi": "chiede", "scrivi": "scrive", "scegli": "sceglie", **parole.VERBI,
}
#: Anche nomi, aggettivi o congiuntivi («i rischi», «animali vivi», «prima che arrivi»): solo dopo «se», «non», «dove», «in cui» o i due punti.
_ANCHE_ALTRO = {"abiti": "abita", "causi": "causa", "chiami": "chiama", "conservi": "conserva", "entri": "entra", "mandi": "manda", "presenti": "presenta",
                "provi": "prova", "rifiuti": "rifiuta", "rischi": "rischia", "ritiri": "ritira", "trovi": "trova", "usi": "usa", "vivi": "vive"}
#: Un ordine o un consiglio, all'inizio della frase o dopo una virgola, i due punti o «e», «poi», «subito».
_ORDINI = {
    "aggiungi": "aggiunga", "apri": "apra", "attendi": "attenda", "chiedi": "chieda", "chiedine": "ne chieda", "compilali": "li compili",
    "dichiaralo": "lo dichiari", "dillo": "lo dica", "disconosci": "disconosca", "fai": "faccia", "falla": "la faccia",
    "fallo": "lo faccia", "leggi": "legga", "metti": "metta", "portala": "la porti", "portalo": "lo porti", "raccogli": "raccolga",
    "rispondi": "risponda", "scegli": "scelga", "scrivi": "scriva", "scrivili": "li scriva", "tieni": "tenga", "togli": "tolga",
    "vai": "vada",
    # Gli argomenti a lotti (27/12/2026).
    "chiedigli": "gli chieda", "chiedila": "la chieda", "confrontali": "li confronti", "dimettiti": "si dimetta", "iscriviti": "si iscriva",
    "mandagli": "gli mandi", "muoviti": "si muova", "parlane": "ne parli", "portaci": "ci porti", "prendi": "prenda", "proponi": "proponga",
    "restituisci": "restituisca", "rileggi": "rilegga", "rivolgiti": "si rivolga", "scrivilo": "lo scriva", "segui": "segua",
    **parole.ORDINI,
}
#: Ordini uguali alla terza persona («il giudice esamina gli atti, controlla le notifiche»): si convertono soltanto quando il
#: testo parla davvero a chi ascolta.
_ORDINI_INCERTI = {
    "accetta": "accetti", "allega": "alleghi", "aspetta": "aspetti", "avvisa": "avvisi", "cerca": "cerchi", "chiama": "chiami",
    "compila": "compili", "confronta": "confronti", "conserva": "conservi", "contesta": "contesti", "controlla": "controlli",
    "fotografa": "fotografi", "guarda": "guardi", "manda": "mandi", "porta": "porti", "prepara": "prepari", "presenta": "presenti",
    "riprova": "riprovi", "salva": "salvi", "segna": "segni", "segnala": "segnali", "usa": "usi", "verifica": "verifichi",
    "annota": "annoti", "collabora": "collabori", "comunica": "comunichi", "continua": "continui", "dimostra": "dimostri",
    "esporta": "esporti", "fermati": "si fermi", "impugna": "impugni", "misura": "misuri", "mostra": "mostri",
    "nomina": "nomini", "presentati": "si presenti", "racconta": "racconti", "recupera": "recuperi", "registra": "registri",
    "spiega": "spieghi", "stacca": "stacchi", "trova": "trovi", "valuta": "valuti",
}
_ORDINI_NEGATIVI = {
    "accettare": "accetti", "andare": "vada", "aspettare": "aspetti", "buttare": "butti", "cancellare": "cancelli", "dire": "dica",
    "fare": "faccia", "firmare": "firmi", "ignorare": "ignori", "lasciar": "lasci", "lasciare": "lasci", "pagare": "paghi", "prelevare": "prelevi", "vendere": "venda",
    "parlare": "parli", "rispondere": "risponda", "smettere": "smetta", "toccare": "tocchi", "usare": "usi",
}
#: Verbi che nelle schede quasi sempre raccontano («conta la data», «blocca i beni»): sono ordini solo in queste forme.
_ORDINI_IN_CONTESTO = {
    "blocca l": "blocchi l", "blocca carte": "blocchi carte", "blocca chi": "blocchi chi", "comincia con": "cominci con",
    "conta i giorni": "conti i giorni", "denuncia subito": "denunci subito", "denuncia il danno": "denunci il danno", "firma con riserva": "firmi con riserva",
    "firma il biglietto": "firmi il biglietto", "prova a trattare": "provi a trattare", "consegna subito": "consegni subito",
    "dai un termine": "dia un termine", "resta calmo": "resti calmo", "falli leggere": "li faccia leggere", "manda la pec": "mandi la PEC", "chiama la polizia": "chiami la polizia", "prova con": "provi con",
    **parole.ORDINI_IN_CONTESTO,
}
_CLITICI = {
    "autorizzar": "la", "avvertir": "la", "avvisar": "la", "chiamar": "la", "condannar": "la", "lasciar": "la", "costituir": "si", 
    "licenziar": "la", "oppor": "si", "protegger": "la", "risarcir": "la", "rivolger": "si", "trasferir": "le", "difender": "si",
    "tutelar": "si", "aiutar": "la", "presentar": "si", "accorger": "si", "chieder": "le", "dar": "le", "dir": "le", "pagar": "le",
    "cercar": "la", "dimetter": "si", "identificar": "la", "trattener": "la", "ritirar": "si", "ridar": "le", "rifiutar": "si", "scriver": "le", "versar": "le", "mandar": "le", "restituir": "le", "liberar": "si", "sentir": "la",
    "separar": "si", "assentar": "si", "multar": "la",
    "riservar": "si", "preparar": "si", "perquisir": "la", "impedir": "le", "fidar": "si",
    "appoggiar": "si", "avvicinar": "si", "muover": "si", "riprender": "si", "assister": "la", "ringraziar": "la", "seguir": "la",
    "donar": "le", "garantir": "le", **parole.CLITICI,
}
_INIZIO = r"(?:^|(?<=[.!?:;,»«*] )|(?<=«)|(?<=\be )|(?<=\bpoi )|(?<=\bdenaro )|(?<=prima di andare )|(?<=prima di comprare )|(?<=prima di lasciare il lavoro ))"
_TERZE = {**_VERBI, **_ANCHE_ALTRO, "tiri": "tira", "rivolgi": "rivolge", "opponi": "oppone"}
#: «Sei obbligato», «sei in pericolo», «sei erede»: il verbo. «Sei mesi», «sei minuti», «sei avvocati» restano numeri.
_SEI_VERBO = (r"\bsei\b(?= (?:d['’]accordo|in (?:pericolo|difficoltà|ritardo|attesa|affitto)|(?:curatore|erede|genitore|proprietario|proprietaria|"
              rf"socio|socia|dipendente|assente|{'|'.join(parole.SEI_DOPO)}|[a-zà]+(?:at|it|ut|ont)[oa])\b))"
              rf"|(?:{'|'.join(rf'(?<={chr(92)}b{x} )' for x in parole.SEI_PRIMA)})sei\b(?! (?:{parole.SEI_NUMERO})\b)")
_FISSE = (
    (r"\bmetterti in proprio\b", "mettersi in proprio"), (r"\bti sei ammalat", "si è ammalat"), (r"\bdi['’] (?=che\b|la verità\b)", "dica "),
    (r"\bnon fermarti\b", "non si fermi"), (r"\bnon ridurti\b", "non si riduca"), (r"\bnon fidarti\b", "non si fidi"),
    (r"\baccorgertene\b", "accorgersene"), (r"\bfarti rimborsare\b", "farsi rimborsare"), (r"\bsegnalarti difetti\b", "segnalarle difetti"),
    (rf"\bti ({'|'.join(parole.RIFLESSIVI)})\b", lambda m: f"si {parole.RIFLESSIVI[m[1].lower()]}"),
    (rf"\bti (?=(?:hanno|ha) (?:{parole.INGANNATO}))", "l’"),
    (r"\bmandarti via\b", "mandarla via"), (r"\bfatti (dare|fare|spiegare|dire|assistere|mandare|consegnare|aiutare|scrivere|refertare|visitare|certificare)\b", r"si faccia \1"), (r"\bfarti (assistere|interrogare|aiutare|sentire)\b", r"farsi \1"),
    (r"\bfarti (accompagnare|uscire|entrare)\b", r"farla \1"), (r"\bfarti\b", "farle"), (r"\bdimmi\b", "mi dica"), (r"\bindicami\b", "mi indichi"),
    (r"\bti sei\b", "si è"), (r"\bte ne\b", "se ne"), (r"\bte (l)", r"glie\1"), (r"\bda quando te la\b", "da quando gliela"),
    (r"\bte (l[oaie])\b", r"glie\1"), (r"\b(dir|ridar|toglier|dar|mandar|restituir)te(l[oaie]|ne)\b", r"\1glie\2"),
    (r"\bti (?=(?:hanno|ha) (?:ingannat|avvisat|truffat|licenziat|minacciat|costrett|assunt|avvertit|fermat|denunciat|convocat))", "l’"),
    (r"\bti (?=(?:protegg|sent|danneggi|lega\b|chiam|obblig|fanno cambiare|accus|convoc|avvis|licenzi))", "la "),
    (r"\bti (accorgi|occupi|tiri|rivolgi|presenti|trovi|opponi|ritiri)\b", lambda m: f"si {_TERZE[m[1].lower()]}"),
    (r"(?<!\bi )(?<!\bdei )(?<!\bai )\brischi (?=una?\b|lo\b|la\b|di\b|il\b)", "rischia "),
    (r"\bti\b", "le"), (r"\bte\b", "lei"), (r"\btu\b", "lei"),
    (r"\btuo\b", "Suo"), (r"\btua\b", "Sua"), (r"\btuoi\b", "Suoi"), (r"\btue\b", "Sue"),
)


def _alternative(parole) -> str:
    return "|".join(sorted(map(re.escape, parole), key=len, reverse=True))


# «Se vendi», «quando lo compri», «quello che versi»: qui il verbo è sempre di chi ascolta.
_DOPO_SE = "|".join(rf"(?<=\b{prima}{in_mezzo} )" for prima in ("se", "quando", "finché", "appena", "mentre", "quello che", "in cui", "che cosa")
                    for in_mezzo in ("", " non", " non li", " poi non", " lo", " la", " li", " le", " ne", " ci", " non lo", " non la"))
# Un solo passaggio: quello che è già stato detto con il Lei («non paghi») non si tocca di nuovo («non paga»).
_FORME = re.compile(
    rf"{_INIZIO}non (?P<divieto>{_alternative(_ORDINI_NEGATIVI)})\b(?! le tasse)"
    rf"|(?<!\bsi )(?<!\bse )(?<!\bnon )(?<!\bquando )\b(?P<contesto>{_alternative(_ORDINI_IN_CONTESTO)})\b"
    rf"|{_INIZIO}(?P<ordine>{_alternative(_ORDINI)})\b"
    rf"|{_INIZIO}(?P<consiglio>{_alternative(_ORDINI_INCERTI)})\b"
    rf"|(?:(?<=\bse )|(?<=\bnon )|(?<=\bdove )|(?<=\bin cui )|(?<=\bse la )|(?<=\bse lo )|(?<=: ))(?P<incerto>{_alternative(_ANCHE_ALTRO)})\b"
    rf"|(?:{_DOPO_SE})(?P<dopo_se>{_alternative(parole.DOPO_SE)})\b|\b(?P<con_lei>{_alternative(parole.DOPO_SE)})(?= lei\b)"
    rf"|\b(?P<verbo>{_alternative(_VERBI)})\b", re.IGNORECASE)
_TAVOLE = {"contesto": _ORDINI_IN_CONTESTO, "ordine": _ORDINI, "consiglio": _ORDINI_INCERTI, "incerto": _ANCHE_ALTRO, "verbo": _VERBI,
           "dopo_se": parole.DOPO_SE, "con_lei": parole.DOPO_SE}


#: Il testo parla a chi ascolta: un «tu» sicuro, un consiglio operativo, un ordine seguito da «subito».
_PARLA_A_CHI_ASCOLTA = re.compile(
    rf"consiglio operativo|\b(?:ti|te|tu|tuo|tua|tuoi|tue|{_alternative(_VERBI)})\b|{_INIZIO}(?:{_alternative(_ORDINI)}|{_alternative(_ORDINI_INCERTI)}) (?:subito|tutto|sempre)\b",
    re.IGNORECASE)


def _come(modello: str, testo: str) -> str:
    """La maiuscola iniziale resta dov'era («Puoi» → «Può»)."""
    return testo[:1].upper() + testo[1:] if modello[:1].isupper() else testo


def _forma(m: re.Match, rivolto: bool) -> str:
    if m["consiglio"] and not rivolto:
        return m[0]
    if m["verbo"] and m[0].lower() in parole.ORDINE_DOPO_COMPLEMENTO:
        prima = re.search(r"(\w{1,30}) $", m.string[max(0, m.start() - 32):m.start()])
        if prima and prima[1].lower() not in parole.RACCONTO_DOPO:
            return _come(m[0], _ORDINI.get(m[0].lower()) or parole.ORDINI[m[0].lower()])
    if m["divieto"]:
        return f"{m[0].split(' ', 1)[0]} {_ORDINI_NEGATIVI[m['divieto'].lower()]}"
    return _come(m[0], _TAVOLE[m.lastgroup][m[0].lower()])


def del_lei(testo: str) -> str:
    """Il testo detto all'avvocato, tutto alla terza persona."""
    # Le parole altrui fra virgolette (un oggetto di posta, una clausola) si leggono come sono scritte.
    intero = str(testo or "")
    rivolto = bool(_PARLA_A_CHI_ASCOLTA.search(intero))
    return "".join(pezzo if pezzo.startswith("«") else _al_lei(pezzo, rivolto) for pezzo in re.split(r"(«[^«»]*»)", intero))


def _al_lei(t: str, rivolto: bool) -> str:
    for schema, nuovo in _FISSE:
        t = re.sub(schema, lambda m, n=nuovo: _come(m[0], n(m) if callable(n) else m.expand(n)), t, flags=re.IGNORECASE)
    t = re.sub(rf"\b({_alternative(_CLITICI)})ti\b", lambda m: m[1] + _CLITICI[m[1].lower()], t, flags=re.IGNORECASE)
    t = re.sub(rf"\b(?:{_alternative(parole.CON_PRONOME)})\b", lambda m: _come(m[0], parole.CON_PRONOME[m[0].lower()]), t, flags=re.IGNORECASE)
    t = re.sub(_SEI_VERBO, lambda m: _come(m[0], "è"), t, flags=re.IGNORECASE)
    return _FORME.sub(lambda m: _forma(m, rivolto), t)
