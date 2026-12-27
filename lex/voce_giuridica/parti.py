"""Parti del processo e sigle puntate lette a voce (richiesta dell'avvocato del 27/12/2026).

«Rossi c/ Bianchi» → «Rossi contro Bianchi»; «Rossi M. c. Bianchi L.»; «causa Rossi / Bianchi»; «p.c. Verdi» → «parte
civile Verdi» (art. 76 c.p.p.), ma «p.c. Avv. Neri» è «per conoscenza»; «minore A.B.» → «minore a bi». Le abbreviazioni
delle qualità (ricorrente, resistente, convenuto…) sono voci del dizionario.
"""
from __future__ import annotations

import re

from lex.voce_giuridica import dizionario

_CONTRO_BARRA = re.compile(r"(?<=[\wÀ-ÿ.)])\s{0,4}\b[cC]\s?/\s?(?=[A-ZÀ-Ý])")
_INIZIALE_CONTRO = re.compile(r"(?<=\b[A-ZÀ-Ý]\.) (?:c\.|vs\.?) (?=[A-ZÀ-Ý])")
_C_SENZA_PUNTO = re.compile(r"(\b[A-ZÀ-Ý][\wÀ-ÿ'’]+) c (?=[A-ZÀ-Ý][a-zà-ÿ])")
_NOME = r"[A-ZÀ-Ý][\wÀ-ÿ'’.]*(?: [A-ZÀ-Ý][\wÀ-ÿ'’.]*){0,4}"
_CAUSA_CON_BARRA = re.compile(
    r"\b((?i:caus[ae]|giudizi[oi]|procediment[oi]|procedura|lite|vertenza|controversia|separazione|divorzio|pratica|fascicolo)\s{1,4}"
    + _NOME + r")\s?/\s?(?=[A-ZÀ-Ý])")
# Titoli dei registri di cancelleria: «ROSSI MARIO+ 1 / MINISTERO…+ 2» è attore e altri contro convenuto e altri.
_REGISTRO = re.compile(r"(\+\s?\d{1,3})\s{0,4}(?:/\s{0,4}){1,4}(?=[A-ZÀ-Ý])")
_SOLO_CONVENUTO = re.compile(r"^\s{0,4}(?:/\s{0,4}){1,4}(?=[A-ZÀ-Ý])")
_ALTRE_PARTI = re.compile(r"(?<=[\wÀ-ÿ.])\s{0,4}\+\s?(\d{1,3})(?=\s{0,4}(?:$|[/),;–-]|contro\b|c\.|[cC]/|vs\b))")
_IN_PERSONA = re.compile(r"(?<=[A-Z]\.) IN (?=P\.|PERS)")
_BARRA_FRA_NOMI = re.compile(r"(?<=[A-Za-zÀ-ÿ]) / (?=[A-ZÀ-Ý])|(?<=[a-zà-ÿ])/(?=[A-ZÀ-Ý][a-zà-ÿ])")
_PER_CONOSCENZA = re.compile(r"(?<![\w.])[pP]\.\s?c\.(?=\s*:?\s+(?:all?[’']?\b|agli\b|alla\b|Avv|Dott|Spett|Ill|Egr|Gent|Sig))")
_PARTE_CIVILE = re.compile(r"(?<![\w.])[pP]\.\s?c\.(?=\s+[A-ZÀ-Ý])")
_SIGLA_PUNTATA = re.compile(r"(?<![\wÀ-ÿ.'’])((?:[A-Za-z]\.\s?){1,7}[A-Za-z]\.)(?![\wÀ-ÿ])")


def leggi_parti(testo: str) -> str:
    """Chi è contro chi, prima che il dizionario sciolga le sigle."""
    testo = _IN_PERSONA.sub(" in ", testo)
    testo = _REGISTRO.sub(r"\1 contro ", testo)
    testo = _SOLO_CONVENUTO.sub("contro ", testo)
    testo = _ALTRE_PARTI.sub(lambda m: " più un altro" if m[1] == "1" else f" più altri {m[1]}", testo)
    testo = _CONTRO_BARRA.sub(" contro ", testo)
    testo = _INIZIALE_CONTRO.sub(" contro ", testo)
    testo = _C_SENZA_PUNTO.sub(r"\1 contro ", testo)
    testo = _CAUSA_CON_BARRA.sub(r"\1 contro ", testo)
    testo = _BARRA_FRA_NOMI.sub(", ", testo)
    testo = _PER_CONOSCENZA.sub("per conoscenza", testo)
    testo = _PARTE_CIVILE.sub("parte civile", testo)
    return re.sub(r"(?<=[\wÀ-ÿ.])\s?\+\s?(?=[A-ZÀ-Ý][a-zà-ÿ])", " e ", testo)


def leggi_sigle_puntate(testo: str) -> str:
    """Le sigle puntate che il dizionario non conosce e le iniziali di un nome: lettera per lettera, senza pause."""
    nomi = dizionario.lettere()

    def sigla(m: re.Match) -> str:
        lettere = re.findall(r"[A-Za-z]", m[1])
        if len(lettere) < 2 or (" " in m[1] and not m[1].isupper()):
            return m[0]
        seguito = m.string[m.end():]
        chiude = not seguito.strip() or re.match(r"\s+[A-ZÀ-Ý«“]", seguito) and len(lettere) > 3
        return " ".join(nomi[c.lower()] for c in lettere) + ("." if chiude else "")

    return _SIGLA_PUNTATA.sub(sigla, testo)


def nomi_in_maiuscolo(testo: str) -> str:
    """«ROSSI MARIO» → «Rossi Mario»: una parola tutta maiuscola la voce può leggerla come una sigla."""
    def parola(m: re.Match) -> str:
        if _accanto_a_un_nome(m) and len(re.findall(r"[AEIOUÀÈÉÌÒÙ]", m[0])) >= 2:
            return m[0].capitalize()
        return m[0].lower() if len(m[0]) >= 6 else m[0]

    return re.sub(r"\b[A-ZÀ-Ý]{4,}\b", parola, _INTESTAZIONE.sub(_intestazione, testo))


# Nelle intestazioni tutte maiuscole («TRIBUNALE DI NAPOLI», «IN NOME DEL POPOLO») le parole brevi non sono sigle.
_BREVI = frozenset("DI DEL DELLA DELL DEI DEGLI DELLE DELLO IN NEL NELLA NELL IL LA LE LO L GLI E ED PER CON SU SUL DA DAL DALLA "
                   "AL ALLA ALL NOME CHE NON UN UNA SI CONTRO".split())
_NOMI_CORTI = frozenset("ADA IDA EVA LEO UGO ALDO LIA MIA ZOE NOE LEA ISA PIO TEO DE LO DI".split())
_MAIUSCOLA = r"[A-ZÀ-Ý]+(?:['’][A-ZÀ-Ý]+)?"
_INTESTAZIONE = re.compile(r"(?<![\wÀ-ÿ.])" + _MAIUSCOLA + "(?: " + _MAIUSCOLA + r")+(?![\wÀ-ÿ.])")


def _intestazione(m: re.Match) -> str:
    """Una riga tutta maiuscola: nomi con l'iniziale, parole brevi minuscole, sigle («INPS», «MIM») come sono."""
    parole = m[0].split(" ")
    if not any(len(p) >= 4 and p not in _BREVI for p in parole):
        return m[0]

    def una(p: str, primo: bool) -> str:
        pezzi = re.split(r"(['’])", p)
        if len(pezzi) > 1:
            testa = pezzi[0].lower() if pezzi[0] in _BREVI else pezzi[0].capitalize()
            return testa + pezzi[1] + una(pezzi[2], False)
        if p in _BREVI and not (primo and p in _NOMI_CORTI):
            return p.lower()
        vocali = len(re.findall(r"[AEIOUÀÈÉÌÒÙ]", p))
        return p.capitalize() if p in _NOMI_CORTI or len(p) >= 4 and (vocali >= 2 or len(p) >= 6) else p

    return " ".join(una(p, i == 0) for i, p in enumerate(parole))


def _accanto_a_un_nome(m: re.Match) -> bool:
    """Prima o dopo c'è «contro» o un'altra parola tutta maiuscola già capitalizzabile: è il nome di una parte."""
    return bool(re.search(r"(?:\bcontro|\b[A-ZÀ-Ý]{4,})\s$", m.string[max(0, m.start() - 40):m.start()])
                or re.match(r"\s(?:contro\b|[A-ZÀ-Ý]{4,}\b)", m.string[m.end():m.end() + 40]))
