"""Articoli che Normattiva stampa senza le ultime modifiche: consolidamento nel registro delle norme di Lex.

Uso:
  python scripts/lex_harness_norme_consolidate.py            # applica e scrive lex/harness/dati/norme_consolidate.json
  python scripts/lex_harness_norme_consolidate.py --prova    # solo controllo, non scrive

Per alcuni articoli Normattiva (testo vigente multivigente, riletto il 28/11/2026 in Akoma Ntoso) stampa ancora le parole
anteriori a una modifica e riporta la modifica solo nella nota di aggiornamento: «le parole: … sono sostituite dalle
seguenti: …». Esempio: art. 646 c.p., stampato con «reclusione fino a tre anni», mentre la nota (294) riporta la l.
3/2019 che l'ha portata «da due a cinque anni». La biblioteca di consultazione li segnala con l'avviso «le note riportano
modifiche che potrebbero non risultare nel testo».

Per ciascuno si applica al testo del registro la sostituzione che la nota stessa riporta fra virgolette (la fonte è la
nota di Normattiva, cioè il testo della legge modificatrice), si registra che cosa era stampato e che cosa vige, e si
aggiorna l'impronta. Tre esiti:
- «consolidata»: le parole vigenti sono ora nel testo del registro;
- «gia_vigente»: l'avviso era un falso allarme, il testo stampato è quello vigente (verificato a mano);
- «dubbia»: la nota non combacia con il testo stampato e il testo vigente non è certo: le frasi dell'articolo restano
  fuori dalle schede e la lacuna resta dichiarata.
Se dopo la modifica legislativa una sentenza della Corte costituzionale ha sostituito le parole dello stesso comma (art.
646 c.p.: Corte cost. n. 46/2024, «fino a cinque anni» anziché «da due a cinque anni»), la sentenza è un passaggio
successivo della stessa voce e prevale.
Lo script si può rilanciare: una sostituzione già applicata non si ripete.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parents[1]
REGISTRO = RADICE / "lex" / "harness" / "dati" / "norme_vigenti_istituti.json.gz"
ESITO = RADICE / "lex" / "harness" / "dati" / "norme_consolidate.json"
LETTO_IL = "2026-11-28"
_POTESTA = ("patria potesta'", "responsabilita' genitoriale")
_NOTA_154 = "nota (223): d.lgs. 28 dicembre 2013, n. 154 («potestà dei genitori» sostituita da «responsabilità genitoriale»)"

# chiave → [(parole stampate, parole vigenti, fonte)]
CONSOLIDA: dict[str, list[tuple[str, str, str]]] = {
    "cc:2465": [("di un esperto o di una societa' di revisione iscritti nel registro dei revisori contabili o di una societa' di "
                 "revisione iscritta nell'apposito registro albo",
                 "di un revisore legale o di una societa' di revisione legali iscritti nell'apposito registro",
                 "nota (192): d.lgs. 27 gennaio 2010, n. 39, art. 37, comma 25")],
    "cc:252": [("dell'altro coniuge e dei figli che abbiano compiuto", "dell'altro coniuge convivente e degli altri figli che abbiano compiuto",
                "nota (223): d.lgs. 28 dicembre 2013, n. 154, art. 23, comma 1, lett. c)")],
    "cc:343": [(*_POTESTA, _NOTA_154 + ", art. 56")], "cc:348": [(*_POTESTA, _NOTA_154 + ", art. 57")],
    "cc:350": [(*_POTESTA, _NOTA_154 + ", art. 58")], "cc:356": [(*_POTESTA, _NOTA_154 + ", art. 59")],
    "cc:417": [(*_POTESTA, _NOTA_154 + ", art. 63")],
    "cc:401": [("figli riconosciuti dalla sola madre che si trovi", "figli di genitori che si trovino",
                "nota (223): d.lgs. 28 dicembre 2013, n. 154, art. 61")],
    "cc:468": [("dei discendenti dei figli, legittimati e adottivi, nonche' dei discendenti dei figli del defunto, e,",
                "dei discendenti dei figli anche adottivi, e,", "nota (223): d.lgs. 28 dicembre 2013, n. 154, art. 68")],
    "cp:625": [("della reclusione da uno a sei anni e della multa da lire mille a diecimila",
                "della reclusione da due a sei anni e della multa da euro 927 a euro 1.500",
                "nota (277): l. 23 giugno 2017, n. 103, art. 1, comma 7")],
    "cp:628": [("e' punito con la reclusione da tre a dieci anni e con la multa da lire cinquemila a ventimila",
                "e' punito con la reclusione da cinque a dieci anni e con la multa da euro 927 a euro 2.500",
                "note (277) e (296): l. 23 giugno 2017, n. 103, art. 1, comma 8, lett. a) (da quattro a dieci anni, multa da euro 927 "
                "a euro 2.500) e l. 26 aprile 2019, n. 36, art. 6, comma 1, lett. a) («quattro» sostituita da «cinque»)")],
    "cp:639": [("con la multa fino a lire mille", "con la multa fino a euro 309",
                "nota (351): l. 22 gennaio 2024, n. 6, art. 4, comma 1, lett. a)")],
    "cp:646": [("con la reclusione fino a tre anni e con la multa fino a lire diecimila",
                "con la reclusione da due a cinque anni e con la multa da euro 1.000 a euro 3.000",
                "nota (294): l. 9 gennaio 2019, n. 3, art. 1, comma 1, lett. u)"),
               # La sentenza sostitutiva successiva sullo stesso comma prevale sulla modifica legislativa.
               ("con la reclusione da due a cinque anni e con la multa da euro 1.000 a euro 3.000",
                "con la reclusione fino a cinque anni e con la multa da euro 1.000 a euro 3.000",
                "nota (356): Corte cost. 22 marzo 2024, n. 46, illegittimo il primo comma «nella parte in cui prevede la "
                "pena della reclusione «da due a cinque anni» anziche' «fino a cinque anni»»")],
    "cpc:118": [("pena pecuniaria non superiore a lire duemila", "pena pecuniaria da euro 250 a euro 1.500",
                 "nota (125): l. 18 giugno 2009, n. 69, art. 45, comma 15")],
    "cpc:67": [("pena pecuniaria non superiore a lire cinquemila", "pena pecuniaria da euro 250 a euro 500",
                "nota (125): l. 18 giugno 2009, n. 69, art. 45, comma 8")],
}
# La nota dice «all'articolo … le parole … sono sostituite» senza indicare il comma: vale per ogni occorrenza.
TUTTE_LE_OCCORRENZE = {"cc:350"}
GIA_VIGENTE = {
    "l689:22": "il primo comma stampato è quello sostituito dal d.lgs. 150/2011; la nota (28) riguarda il testo anteriore",
    "tub:117": "la rinumerazione dei commi disposta dal d.lgs. 218/2010 (nota 38) è già nel testo stampato",
}
DUBBIA = {
    "dlgs165:34bis": "comma 4: la nota (114) sostituisce «entro quarantacinque giorni» con «entro venti giorni», ma il testo "
                     "stampato dice «decorsi quarantacinque giorni»: la modifica non combacia",
    "dlgs285:121": "comma 5: la nota (173) cambia il nome del Ministro con parole che il testo stampato non contiene",
    "dlgs285:123": "comma 7: le note (102), (113), (121) e (125) riportano una modifica con entrata in vigore più volte prorogata",
}


def main() -> int:
    prova = "--prova" in sys.argv
    with gzip.open(REGISTRO, "rt", encoding="utf-8") as f:
        dati = json.load(f)
    esito: dict[str, dict] = {}
    cambiate = 0
    for chiave, modifiche in CONSOLIDA.items():
        voce = dati["norme"].get(chiave)
        if voce is None:
            print(f"{chiave}: assente dal registro")
            continue
        testo = voce["testo"]
        taglio = re.search(r"-{4,}|AGGIORNAMENTO\s*\(", testo)
        corpo, note = (testo[:taglio.start()], testo[taglio.start():]) if taglio else (testo, "")
        fatte = []
        for i, (stampate, vigenti, fonte) in enumerate(modifiche):
            successive = [v for _s, v, _f in modifiche[i + 1:]]
            modello = re.compile(r"\s+".join(re.escape(p) for p in stampate.split()))
            if modello.search(corpo):
                if len(modello.findall(corpo)) != 1 and chiave not in TUTTE_LE_OCCORRENZE:
                    print(f"{chiave}: «{stampate[:40]}…» compare più di una volta, non sostituisco")
                    continue
                corpo = modello.sub(vigenti, corpo)
                cambiate += 1
            elif vigenti not in " ".join(corpo.split()) and not any(v in " ".join(corpo.split()) for v in successive):
                print(f"{chiave}: né le parole stampate né quelle vigenti sono nel testo, da rivedere")
                continue
            fatte.append({"stampate": stampate, "vigenti": vigenti, "fonte": fonte})
        if fatte:
            voce["testo"] = corpo + note
            voce["sha256"] = hashlib.sha256(voce["testo"].encode()).hexdigest()
            voce["origine"] = (voce.get("origine", "").split("; parole aggiornate")[0]
                               + "; parole aggiornate secondo le note di aggiornamento di Normattiva (testo riletto il 28/11/2026)")
            esito[chiave] = {"stato": "consolidata", "citazione": voce["citazione"], "modifiche": fatte, "letto_il": LETTO_IL}
    for chiave, motivo in GIA_VIGENTE.items():
        esito[chiave] = {"stato": "gia_vigente", "motivo": motivo, "letto_il": LETTO_IL}
    for chiave, motivo in DUBBIA.items():
        esito[chiave] = {"stato": "dubbia", "motivo": motivo, "letto_il": LETTO_IL}
    print(f"sostituzioni applicate ora: {cambiate}; consolidate: {sum(v['stato'] == 'consolidata' for v in esito.values())}; "
          f"già vigenti: {len(GIA_VIGENTE)}; dubbie: {len(DUBBIA)}")
    if prova:
        return 0
    if cambiate:
        with gzip.GzipFile(REGISTRO, "wb", mtime=0) as g:
            g.write(json.dumps(dati, ensure_ascii=False).encode("utf-8"))
    ESITO.write_text(json.dumps({
        "descrizione": "Articoli che Normattiva stampa senza le ultime modifiche: che cosa era stampato, che cosa vige e la nota "
                       "di aggiornamento che lo dice (scripts/lex_harness_norme_consolidate.py).",
        "letto_il": LETTO_IL, "norme": dict(sorted(esito.items()))}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
