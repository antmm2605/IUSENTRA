"""Harness di Lex: la domanda dell'avvocato passa sempre dai passi che consultano norme e regole.

1. comprensione — tipo di richiesta (redazione, parere, termine, norma, operativa), atto, racconto di fatti;
2. fatti — date, importi qualificati, parti e ruoli, luoghi, segnali giuridici, solo dal testo;
3. norme — testo vigente dall'archivio Normattiva del software (istantanea + lettura dal vivo);
4. regole — fattispecie e regole processuali deterministiche (valore, giudice, foro, procedibilità, rito, termini);
5. composizione — schema fisso: cosa ho capito, conclusione, come e perché, termini, cosa fare, dubbi, norme, bozza;
6. controllo — ogni affermazione confrontata con le parole della norma; ogni articolo citato deve esistere.

Le domande operative (scadenze, PEC, agenda, clienti dello studio) non passano di qui.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from .comprensione import Comprensione, comprendi, e_richiesta_giuridica
from .composizione import componi
from .controllo import EsitoControllo, verifica_analisi, verifica_citazioni
from .fatti import leggi_fatti
from .fattispecie import scegli_scelta
from .modello import Punto
from .norme import NORME, piano, testo_norma

__all__ = ["RispostaHarness", "comprendi", "e_richiesta_giuridica", "rispondi"]


@dataclass
class RispostaHarness:
    testo: str
    tipo: str
    regola: str
    affidabilita: float
    fonti: list[dict[str, str]] = field(default_factory=list)
    norme_verificate: list[str] = field(default_factory=list)
    affermazioni_tolte: list[str] = field(default_factory=list)
    citazioni_non_verificate: list[str] = field(default_factory=list)
    bozza: str = ""
    registro: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"answer": self.testo, "kind": self.tipo, "rule": self.regola, "confidence": self.affidabilita,
                "sources": self.fonti, "verified_norms": self.norme_verificate,
                "removed_claims": self.affermazioni_tolte, "unverified_citations": self.citazioni_non_verificate,
                "draft": self.bozza, "deterministic": True, "registro": self.registro,
                **({"choices": self.registro["scelte"]} if self.registro.get("scelte") else {})}


def _affidabilita(esito: EsitoControllo, punti: int) -> float:
    if punti == 0 or not esito.norme_verificate:
        return 0.3
    base = 0.92 - 0.12 * len(esito.affermazioni_tolte) - 0.08 * len(esito.citazioni_non_verificate)
    return round(max(0.3, min(0.95, base)), 2)


def risposta_norma(domanda: str) -> RispostaHarness | None:
    """Testo di un articolo del catalogo dall'istantanea dell'archivio: risposta immediata, senza ricerche."""
    from lex.testi_ufficiali import riconosci_articolo
    from lex.voce_giuridica.suffissi import nomi_articolo

    richiesta = riconosci_articolo(domanda)
    if richiesta is None:
        return None
    sigla = {"codice civile": "cc", "codice di procedura civile": "cpc", "codice penale": "cp",
             "codice di procedura penale": "cpp"}.get(richiesta.etichetta_atto)
    if not sigla:
        return None
    # Nell'harness «473-bis.12» è «cpc:473bis12».
    nomi = [f"{sigla}:{n}" for n in nomi_articolo(richiesta.chiave.replace(".", ""))]
    chiave = next((n for n in nomi if n in NORME), nomi[0])
    t = testo_norma(chiave)
    if chiave not in NORME or t is None:
        return None
    agg = f" (aggiornamento dell'archivio {t.aggiornamento})" if t.aggiornamento else ""
    testo = "\n".join([f"**{NORME[chiave].citazione} — {NORME[chiave].rubrica}**: testo vigente dall'archivio Normattiva "
                       f"di IUSENTRA{agg}.", "", "> " + " ".join(t.testo.split()), "", f"Fonte ufficiale: {t.url}"])
    return RispostaHarness(testo, "norma", "testo_articolo", 0.95,
                           [{"title": f"Normattiva — {NORME[chiave].citazione}", "url": t.url}], [chiave])


_SERVE_IMPORTO = frozenset({"consumatore", "competenza_pagamento", "negoziazione_obbligatoria"})


def _nome_regola(regola: str) -> str:
    from .significato import voci

    from .fattispecie.materia_base import NOMI as nomi_di_base

    from . import argomenti, voce_istituto

    return (next((v.nome for v in voci() if v.regola == regola), nomi_di_base.get(regola))
            or argomenti.nome(regola) or voce_istituto.nome(regola) or regola.replace("_", " "))


AFFIDABILITA_STRUMENTO_PROPOSTO = 0.7   # risposta pronta su uno strumento non certo: al più «media» (alta da 0,8)
DISTACCO_MASSIMO = 0.12     # una proposta resta solo se non è più lontana di così dal primo strumento
SOGLIA_SIGNIFICATO = 0.22   # somiglianza minima per proporre uno strumento: fuori materia <= 0,16, in materia >= 0,26 (24/11)


def domanda_generale(domanda: str, c: Comprensione, *, per_significato: bool = True) -> tuple[Comprensione, str | None]:
    """Domanda di diritto fatta in generale: (comprensione, regola della scheda di base che risponde, se c'è).

    - una sola scheda di base («il vicino fa rumore di notte, che posso fare?»): la regola è quella, senza ricerche per
      vicinanza di parole né scelte da proporre;
    - una questione raccontata con parole non previste: la riconosce il significato, e Lex propone le voci vicine.

    La usa anche ``http.payload_harness``, che prima di chiamare il motore scarta le domande non giuridiche: senza, 230
    domande comuni su 1.091 non arrivavano mai alla loro risposta (prova sulla strada completa della voce, 26/12/2026).
    """
    if c.tipo in {"redazione", "norma"}:
        return c, None
    from . import argomenti, decisione, voce_istituto, voci_vicine
    from .fattispecie.materia_base import scheda_di_base
    from .fattispecie.materia_domande_frequenti import piu_completa

    if "(strumento:" in domanda:
        # La voce è già scelta (a voce, con un clic o dal modello): la domanda è di legge, senza rileggerla da capo. Prima
        # 306 voci su 1.299 restavano senza risposta se la frase da sola non sembrava una domanda di diritto (27/12/2026).
        c = replace(c, tipo="parere" if c.tipo not in {"parere", "termine"} else c.tipo, giuridica=True)
    di_base = argomenti.chiesto(domanda) or piu_completa(domanda, scheda_di_base(domanda)) or voce_istituto.regola_chiesta(domanda)
    if decisione.scartata(di_base):  # l'avvocato ha detto «nessuna di queste»: decide il modello fra le altre voci
        di_base = None
    if di_base or (per_significato and not c.per_harness and voci_vicine.questione_di_legge(domanda)):
        c = replace(c, tipo="parere", giuridica=True)
    return c, di_base


def rispondi(domanda: str, *, oggi: date | None = None, comprensione: Comprensione | None = None) -> RispostaHarness | None:
    from . import glossario_latino, partizioni

    if scritta := glossario_latino.rispondi(domanda) or partizioni.rispondi(domanda):
        return scritta
    esito = _rispondi(domanda, oggi=oggi, comprensione=comprensione)
    if esito is not None and esito.regola in {"chiarimento_strumento", "fuori_materia"} and (latino := glossario_latino.al_posto_della_scelta(domanda)):
        return latino
    return esito


def _rispondi(domanda: str, *, oggi: date | None = None, comprensione: Comprensione | None = None) -> RispostaHarness | None:
    c = comprensione or comprendi(domanda)
    from .fattispecie.monitorio import opposizione_gia_introdotta, testo_giudizio_opposizione

    if c.tipo != "norma" and opposizione_gia_introdotta(domanda):
        fonte = testo_norma("cpc:645")
        if fonte and fonte.url and fonte.vigente:
            return RispostaHarness(
                testo_giudizio_opposizione(domanda), "chiarimento", "giudizio_opposizione_pendente", 0.9,
                fonti=[{"title": "Normattiva — art. 645 c.p.c.", "url": fonte.url}],
                norme_verificate=["cpc:645"],
                registro={"rule": "giudizio_opposizione_pendente"},
            )
    from . import argomenti, conferma, decisione, generica, voce_avvocato, voce_istituto, voci_vicine
    from .fattispecie.materia_base import scheda_di_base

    c, di_base = domanda_generale(domanda, c)
    if not c.per_harness:
        return None
    if c.tipo == "norma":
        return risposta_norma(domanda)
    if generica.senza_oggetto(domanda):
        from .chiarimenti import testo_chiedi_fatti

        return RispostaHarness(testo_chiedi_fatti(), "chiarimento", "chiedi_fatti", 1.0, registro={"rule": "chiedi_fatti"})
    dell_avvocato = scheda_di_base(domanda) == di_base and voce_avvocato.strumento(domanda, c, di_base, oggi) if di_base else None
    if dell_avvocato:
        di_base = None
    if di_base and scheda_di_base(domanda) == di_base and (dubbia := conferma.scheda_di_base(domanda, di_base, oggi)):
        return dubbia
    from .chiarimenti import (impugnazione_generica, materia_da_chiarire, testo_chiarimento, testo_chiarimento_lato, testo_chiarimento_strumento,
                              testo_chiedi_fatti, testo_dati_mancanti, testo_di_che_si_tratta, testo_fuori_materia,
                              testo_risposta_pronta)
    from . import querela

    if not di_base and impugnazione_generica(domanda):
        return RispostaHarness(
            "**Serve una precisazione**\n"
            "Che tipo di decisione hai ricevuto (civile, penale, amministrativa, tributaria o di altra materia)? "
            "Indica anche chi l'ha emessa e la data della notifica o comunicazione, se c'è stata. "
            "Il rimedio e il termine dipendono da questi dati.",
            "chiarimento", "chiarimento_impugnazione", 1.0,
            registro={"rule": "chiarimento_impugnazione"},
        )
    scelte = None if di_base else materia_da_chiarire(domanda)
    if scelte:
        return RispostaHarness(testo_chiarimento(scelte), "chiarimento", "chiarimento_materia", 1.0,
                               registro={"rule": "chiarimento_materia", "scelte": scelte})
    from .normalizzazione import normalizza_richiesta

    f = leggi_fatti(normalizza_richiesta(domanda), oggi=oggi)
    from .fattispecie import REGOLE
    from .significato import area, cerca, strumento_indicato

    indicata = di_base or strumento_indicato(domanda)
    dal_classificatore, scelta = False, None
    if not indicata and c.tipo == "parere":
        # Nessuna importazione di «re» o «piano» qui dentro: renderebbe locali i due nomi in tutta la funzione e chi li usa
        # più sotto senza passare da questo ramo (le bozze) si fermerebbe con UnboundLocalError (collaudo 06/12/2026).
        # «piano» è quello di ``norme``, importato in testa al modulo: ``significato.piano`` è lo stesso oggetto.
        quesito = piano(domanda)
        if re.search(r"\be (?:obbligatori[ao]|necessari[ao]) (?:la )?mediazione\b|"
                     r"\bla mediazione e (?:obbligatoria|necessaria)\b|"
                     r"^(?:quando|(?:per|in) (?:quali|che) (?:cause|materie|liti|casi)) (?:serve|occorre|ci vuole|bisogna fare|si fa) "
                     r"(?:la )?mediazione(?: obbligatoria)?\W*$", quesito):
            indicata = "mediazione_obbligatoria"
    if indicata:
        regola = (next((r for r in REGOLE if r[0] == indicata), None) or argomenti.regola_harness(indicata)
                  or voce_istituto.regola_harness(indicata, domanda))
    else:
        scelta = scegli_scelta(c, f)
        regola, dal_classificatore = scelta.regola, scelta.fonte != "regole"
        if regola is not None and scelta.fonte == "vicini" and c.tipo not in {"parere", "redazione"}:
            # Domande di termine e di calcolo che le regole non riconoscono restano ai motori certi (calcolatori): i soli
            # vicini non bastano a togliere la domanda al calcolo.
            regola = None
        if regola is not None and not dell_avvocato and c.tipo == "parere" and (dubbia := conferma.strumento(domanda, regola[0], f.oggi)):
            return dubbia
        if regola is not None and (dell_avvocato or c.tipo == "termine") and (precisa := conferma.punto_preciso(domanda, regola[0], f.oggi)):
            return precisa
        nomi_scelte = [_nome_regola(x) for x in scelta.precisazione]
        if regola is None and c.tipo == "parere" and not dell_avvocato and (
                certa := voci_vicine.pronta(domanda, f.oggi, anche_con_fatti=True)):
            return certa  # nessuno strumento è sicuro, il modello di decisione sì (o abbastanza da dire che cosa ha capito)
        if regola is None and c.tipo == "parere" and not dell_avvocato and (
                chiesta := conferma.strumenti_incerti(domanda, scelta.precisazione)):
            return chiesta
        if regola is None and len(nomi_scelte) >= 2 and c.tipo in {"parere", "redazione", "termine"}:
            # Riconoscimento incerto (classificatore, vicini, schede o voto): Lex chiede di scegliere fra le prime 2-3 scelte.
            base = domanda.strip()
            scelte = [f"{base} (strumento: {n})" for n in nomi_scelte]
            chiarimento = testo_chiarimento_strumento(scelte, nomi_scelte, scelta.motivo, querela.nota(f.testo))
            anteprima = None
            from . import scelte_sicure

            esclusa = scelte_sicure.risposta_pronta_esclusa(scelta, c, f)
            if (c.tipo == "parere" or not esclusa) and strumento_indicato(scelte[0]) == scelta.precisazione[0]:
                # Usa lo stesso flusso verificato della scelta manuale. Il suffisso riconosciuto evita
                # di avviare una seconda ricerca di candidati; la risposta resta condizionata all'ipotesi.
                proposta = rispondi(scelte[0], oggi=f.oggi, comprensione=c)
                if (proposta is not None and proposta.regola == scelta.precisazione[0]
                        and proposta.norme_verificate and proposta.fonti and not proposta.affermazioni_tolte
                        and not proposta.citazioni_non_verificate):
                    anteprima = proposta
                elif not esclusa:
                    esclusa = "la risposta sulla prima scelta non supera la verifica delle fonti o chiede altri dati"
            elif not esclusa:
                esclusa = "la prima scelta non ha un nome univoco nel catalogo"
            riconoscimento = {"fonte": scelta.fonte, "candidati": list(scelta.precisazione),
                              "confidenza": scelta.confidenza, "motivo": scelta.motivo}
            if anteprima is not None and not esclusa:
                # Risposta pronta + alternative (decisione dell'avvocato del 30/11/2026): la risposta completa della
                # prima scelta, con il dubbio in testa e nel registro; le alternative restano a un clic.
                alternative = [{"regola": x, "nome": n, "domanda": d} for x, n, d in
                               zip(scelta.precisazione[1:3], nomi_scelte[1:3], scelte[1:3])]
                anteprima.testo = (testo_risposta_pronta(nomi_scelte[0], [a["nome"] for a in alternative], scelta.motivo,
                                                         querela.nota(f.testo)) + "\n\n" + anteprima.testo)
                # Le norme sono verificate, ma lo strumento non è certo: l'affidabilità non può risultare «alta».
                anteprima.affidabilita = min(anteprima.affidabilita, AFFIDABILITA_STRUMENTO_PROPOSTO)
                anteprima.registro = {**anteprima.registro, "scelta": "proposta",
                                      "strumento_proposto": {"regola": scelta.precisazione[0], "nome": nomi_scelte[0]},
                                      "alternative": alternative, "riconoscimento": riconoscimento}
                return anteprima
            if c.tipo == "parere" and (vicina := voci_vicine.pronta(domanda, f.oggi)
                                       or voci_vicine.risposta(domanda, decisione.CONTESA)):
                return vicina
            if anteprima is not None:
                riferimenti = "\n".join(f"- {fonte['title']}: {fonte['url']}" for fonte in anteprima.fonti)
                chiarimento = (f"**Se il caso riguarda {nomi_scelte[0]}**\n\n"
                               "Questi riferimenti sono pertinenti all'ipotesi. La scelta del rimedio "
                               "richiede la conferma della fattispecie.\n" + riferimenti
                               + f"\n\n**Alternative da verificare**\n\n{chiarimento}")
            return RispostaHarness(chiarimento, "chiarimento", "chiarimento_strumento",
                                   anteprima.affidabilita if anteprima else 1.0,
                                   fonti=anteprima.fonti if anteprima else [],
                                   norme_verificate=anteprima.norme_verificate if anteprima else [],
                                   registro={"rule": "chiarimento_strumento", "scelte": scelte,
                                             "nomi_scelte": nomi_scelte, "risposta_pronta_esclusa": esclusa,
                                             "riconoscimento": riconoscimento})
        if regola is None and c.tipo in {"parere", "termine"} and (
                proposta := voci_vicine.pronta(domanda, f.oggi) or voci_vicine.risposta(domanda)):
            # Domanda di diritto in generale detta con altre parole: le voci più simili per significato, a scelta.
            return proposta
        if regola is None and scelta.materie and (c.tipo in {"parere", "redazione"}
                                                  or (c.tipo == "termine" and len(domanda.split()) <= 13)):
            # Domanda vaga: Lex chiede di che cosa si tratta, con le materie possibili (non tace e non propone regole
            # prese per vicinanza di parole). Le domande di termine con dei fatti restano ai motori certi. Prima, se il
            # modello ha qualche lettura («mi deve quindicimila euro e rimanda»), chiede fra quelle.
            if c.tipo == "parere" and (chiesta := voci_vicine.risposta(domanda, anche_con_fatti=True)):
                return chiesta
            return RispostaHarness(testo_di_che_si_tratta(list(scelta.materie)), "chiarimento", "chiarimento_materie", 1.0,
                                   registro={"rule": "chiarimento_materie", "materie": list(scelta.materie),
                                             "riconoscimento": {"fonte": scelta.fonte, "confidenza": scelta.confidenza,
                                                                "motivo": scelta.motivo}})
        if regola is None and scelta.chiedi_fatti and c.tipo in {"parere", "redazione"}:
            # Domanda vaga per i vicini e nessuna scelta da proporre: Lex chiede i fatti, non sceglie per vicinanza di parole.
            return RispostaHarness(testo_chiedi_fatti(), "chiarimento", "chiedi_fatti", 1.0,
                                   registro={"rule": "chiedi_fatti", "riconoscimento": {"fonte": scelta.fonte,
                                                                                         "confidenza": scelta.confidenza}})
    if regola is None:
        # Nessuna regola riconosce la fattispecie: la ricerca per significato propone gli strumenti più vicini, e
        # l'avvocato sceglie. Sotto la soglia la domanda non è materia delle regole di Lex.
        # Le domande di termine e di calcolo restano ai motori certi (calcolatori dei termini), che rispondono senza regola.
        if c.tipo not in {"parere", "redazione"}:
            return None
        vicine = cerca(domanda, 8)
        proposte: list = []
        if vicine and vicine[0][1] >= SOGLIA_SIGNIFICATO:
            # Solo strumenti della stessa area del più vicino e non troppo distanti da esso: mai proposte assurde.
            primo_area, primo_punteggio = area(vicine[0][0].regola), vicine[0][1]
            proposte = [v for v, s in vicine if area(v.regola) == primo_area and s >= max(SOGLIA_SIGNIFICATO,
                                                                                       primo_punteggio - DISTACCO_MASSIMO)][:4]
        racconto = c.racconto or f.importi or f.eventi or re.search(
            r"\b(?:mio|mia|miei|mie|nostr[oaie]|mi|ci|ho|abbiamo|hanno|e morto|e morta|il cliente|la cliente)\b", piano(domanda))
        sola = len(proposte) == 1
        if sola and not racconto:
            # Domanda di diritto senza fatti con un solo strumento vicino: rispondono i motori certi o la rubrica ufficiale.
            return None
        # Richiesta di aiuto vaga, senza fatti (nessuna data, importo o evento, poche parole): non si sceglie una regola
        # «a caso» per vicinanza di parole, si chiedono i fatti essenziali.
        vaga = (not (c.racconto or f.importi or f.eventi) and len(piano(domanda).split()) < 12
                and re.search(r"mi serve|ho bisogno|aiut|consiglio|cosa (?:posso|devo|faccio|rischio)|come (?:posso|faccio)|"
                              r"rischio|problema|urgent", piano(domanda)))
        if len(proposte) == 1:
            # Una scelta sola non è una scelta: si aggiunge lo strumento della stessa area subito dopo.
            proposte = [v for v, _ in vicine if area(v.regola) == primo_area][:2]
        if len(proposte) == 1 and not vaga and (chiesta := conferma.strumenti_incerti(domanda, (proposte[0].regola,))):
            return chiesta  # il modello legge altro («trecento euro per dieci minuti, senza ricevuta»): si chiede fra le voci
        if len(proposte) == 1 and not vaga and (unica := voci_vicine.con_il_dubbio(domanda, proposte[0].regola, [], vicine[0][1], f.oggi)):
            return unica
        if sola and vaga:
            return RispostaHarness(testo_fuori_materia(), "chiarimento", "fuori_materia", 1.0,
                                   registro={"rule": "fuori_materia", "vicine": [proposte[0].regola]})
        if (not proposte or vaga) and (vicina := voci_vicine.risposta(domanda, anche_con_fatti=True)):
            return vicina
        if not proposte:
            return RispostaHarness(testo_fuori_materia(), "chiarimento", "fuori_materia", 1.0,
                                   registro={"rule": "fuori_materia"})
    if regola is None:
        base = domanda.strip()
        scelte = [f"{base} (strumento: {v.nome})" for v in proposte[:4]]
        return RispostaHarness(testo_chiarimento_strumento(scelte, [v.nome for v in proposte[:4]]), "chiarimento",
                               "chiarimento_strumento", 1.0, registro={"rule": "chiarimento_strumento", "scelte": scelte})
    if not indicata:
        # Controllo finale del lato, per qualunque strada sia stata scelta la regola: lo strumento di chi agisce non va
        # a chi subisce (convenuto, resistente, datore, amministrazione, donatario, imputato) e viceversa.
        regola, lato_opposto = _regola_del_lato_scritto(regola, c, f)
        if regola is None:
            return RispostaHarness(testo_lato_opposto(_nome_regola(lato_opposto)), "chiarimento", "chiarimento_lato_opposto",
                                   1.0, registro={"rule": "chiarimento_lato_opposto", "strumento_escluso": lato_opposto})
    from .lato import scelte_sul_lato

    scelte_lato = (scelte_sul_lato(domanda, regola[0]) if c.tipo in {"parere", "termine"} and not indicata else None)
    if scelte_lato:
        return RispostaHarness(testo_chiarimento_lato(scelte_lato), "chiarimento", "chiarimento_lato", 1.0,
                               registro={"rule": "chiarimento_lato", "scelte": scelte_lato})
    # Regole che calcolano sul valore della causa: senza un importo nei fatti si chiede il dato invece di fallire.
    if regola[0] in _SERVE_IMPORTO and f.valore_domanda() is None:
        return RispostaHarness(testo_dati_mancanti(_nome_regola(regola[0]), ["valore della causa (l'importo chiesto o "
                               "contestato)"]), "chiarimento", "chiarimento_dati", 1.0,
                               registro={"rule": "chiarimento_dati", "regola_scelta": regola[0]})
    # Prima la scheda di istituto (conoscenza già verificata dalle stesse fonti), poi la verifica delle fonti.
    scheda = _scheda_istituto(regola[0])
    from .fatti import DatoIncerto

    try:
        analisi = regola[2](c, f)
    except DatoIncerto as incerto:
        # Un importo, una data o una durata senza il segnale che li lega alla grandezza: si chiede, non si sceglie.
        return RispostaHarness(testo_dati_mancanti(_nome_regola(regola[0]), [incerto.domanda]), "chiarimento",
                               "chiarimento_dati", 1.0, registro={"rule": "chiarimento_dati", "regola_scelta": regola[0],
                                                                  "dato_incerto": incerto.domanda})
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        if not indicata and not dal_classificatore:
            raise
        # Strumento scelto dall'avvocato fra le proposte, ma i fatti non bastano alla regola: si chiedono i dati.
        return RispostaHarness(testo_dati_mancanti(_nome_regola(regola[0]), ["fatti essenziali: parti, date, importi e atti "
                               "ricevuti o da proporre"]), "chiarimento", "chiarimento_dati", 1.0,
                               registro={"rule": "chiarimento_dati", "regola_scelta": regola[0]})
    analisi.scheda_istituto = scheda
    if scheda and scheda["stato"] == "da_riesaminare":
        analisi.dubbi.append("La scheda di istituto «" + scheda["titolo"] + "» è da riesaminare (" + "; ".join(scheda["motivi"])[:300]
                             + "): la risposta usa comunque solo norme verificate oggi sul testo vigente.")
    # Fatto che è anche un reato procedibile a querela: la querela e il suo termine accanto all'azione civile.
    querela.accanto(analisi, f.testo)
    from .coerenza import verifica as _coerenza

    analisi.dubbi += [d for d in _coerenza(analisi, f) if d not in analisi.dubbi]
    _requisiti_bozza(analisi)
    from .vigenza_tributaria import applica as _vigenza_tributaria

    _vigenza_tributaria(analisi, f.oggi)
    from .vigenza_differita import applica as _vigenza_differita

    _vigenza_differita(analisi, f.oggi)
    esito = verifica_analisi(analisi)
    if c.tipo == "parere" and analisi.rimedio and not any(
        p.rif for p in [*analisi.conclusione, *analisi.inquadramento]
    ):
        analisi.rimedio = ""
        analisi.dubbi.append("Per indicare un rimedio servono fatti sufficienti e una base normativa verificata.")
    _vigenza_alla_data_dei_fatti(analisi, f, esito)
    analisi.giurisprudenza = _giurisprudenza(c, analisi, domanda)
    testo = componi(c.tipo, analisi, esito, domanda)
    verifica_citazioni(testo, esito)
    if esito.citazioni_non_verificate:
        testo = componi(c.tipo, analisi, esito, domanda)
    fonti = []
    for chiave in esito.norme_verificate:
        t = testo_norma(chiave)
        if t and t.url:
            editore = "EUR-Lex" if t.url.startswith("https://eur-lex.europa.eu/") else "Normattiva"
            fonti.append({"title": f"{editore} — {NORME[chiave].citazione}", "url": t.url})
    return RispostaHarness(testo, c.tipo, analisi.regola, _affidabilita(esito, len(analisi.punti())), fonti,
                           esito.norme_verificate, esito.affermazioni_tolte, esito.citazioni_non_verificate, analisi.bozza,
                           {**registro(c, f, analisi, esito),
                            **({"0_scelta_strumento": {"fonte": scelta.fonte, "confidenza": scelta.confidenza}}
                               if dal_classificatore else {})})


def testo_lato_opposto(nome: str) -> str:
    return ("**Serve una precisazione**\n"
            f"- Lo strumento che riconosco dai fatti («{nome}») è quello della parte che propone l'azione, ma dalla domanda "
            "risulta che assisti la parte contro cui è proposta. Non ti do lo strumento della controparte.\n"
            "- Per la difesa mi servono: l'atto ricevuto (citazione, ricorso, decreto, avviso), la data di notificazione, il "
            "giudice e la data dell'udienza, e che cosa la controparte chiede. Con questi dati indico come e entro quando "
            "costituirsi e quali eccezioni valutare, con le norme vigenti.")


def _regola_del_lato_scritto(regola, c: Comprensione, f):
    """Se la regola scelta è lo strumento del lato opposto a quello scritto nel testo, la regola di difesa della stessa
    famiglia processuale: quella che si riconosce dai fatti, altrimenti quella del rito. Senza una regola di difesa
    restituisce (None, nome dello strumento escluso): Lex lo dichiara e chiede i dati, non risponde con lo strumento
    della controparte."""
    from .fattispecie import REGOLE
    from .lato import DIFESA_DEL_RITO, FAMIGLIE, PASSIVO, RUOLI, difese_del_processo, processo, strumento_della_controparte

    if not strumento_della_controparte(regola[0], f.testo):
        return regola, ""
    fam = processo(regola[0])
    if fam is not None and fam[0] in FAMIGLIE and fam[0] not in RUOLI:
        # Decreto ingiuntivo, precetto, pignoramento, sfratto: il lato è già deciso dalle regole, con le loro eccezioni
        # (il debitore che chiede i limiti del pignoramento di stipendio o pensione riceve l'art. 545 c.p.c.).
        return regola, ""
    if fam is None or fam[1] == PASSIVO:
        # Regola di difesa riconosciuta per chi dichiara di agire: resta alla scelta delle regole (i segnali della difesa
        # sono già scritti nel testo); il controllo protegge il verso pericoloso, chi subisce.
        return regola, ""
    per_nome = {r[0]: r for r in REGOLE}
    candidate = [(per_nome[n], per_nome[n][1](c, f)) for n in difese_del_processo(regola[0]) if n in per_nome]
    riconosciute = [(r, punti) for r, punti in candidate if punti > 0]
    if riconosciute:
        return max(riconosciute, key=lambda rp: rp[1])[0], regola[0]
    del_rito = per_nome.get(DIFESA_DEL_RITO.get(fam[0], ""))
    if del_rito is not None and fam[0] in {"civile", "lavoro_rito", "lavoro"}:
        # La difesa del rito vale per ogni domanda di quel rito (comparsa di risposta, memoria dell'art. 416 c.p.c.).
        return del_rito, regola[0]
    return None, regola[0]


def _scheda_istituto(regola: str) -> dict[str, Any] | None:
    """La scheda di istituto della regola (lex/conoscenza), con lo stato di oggi. Nessuna scheda: si prosegue."""
    import os

    if os.environ.get("LEX_HARNESS_SCHEDE", "1") == "0":
        return None
    try:
        from lex.conoscenza.consultazione import scheda_per_regola, stato_attuale

        s = scheda_per_regola(regola)
        if s is None:
            return None
        st = stato_attuale(s)
        return {"id": s["id"], "titolo": s["titolo"], "materia": s["materia"], "revisione": s.get("revisione"),
                "stato": st["stato"], "motivi": st["motivi"], "sezioni_mancanti": s.get("sezioni_mancanti", []),
                "orientamenti": [v["fonti"][0]["citazione"] for v in s["sezioni"]["orientamenti"]["voci"]][:4],
                "collegamento": f"/ricerca-legale/conoscenza?scheda={s['id']}"}
    except Exception:  # noqa: BLE001 - la scheda è un aiuto: la sua assenza non blocca la risposta verificata
        import logging

        logging.getLogger(__name__).warning("harness: scheda di istituto non leggibile", exc_info=True)
        return None


def _giurisprudenza(c: Comprensione, a, domanda: str = ""):
    """Fase 5: pronunce negli archivi (Cassazione SentenzeWeb e archivio dello studio) per le norme della conclusione,
    ordinate per pertinenza al tema della domanda (giurisprudenza.per_norme)."""
    import os

    if os.environ.get("LEX_HARNESS_GIURISPRUDENZA", "1") == "0" or c.tipo not in {"parere", "redazione"}:
        return None
    from .giurisprudenza import cerca

    chiavi = list(dict.fromkeys(r.chiave for p in a.conclusione for r in p.rif))[:2]
    if not chiavi:
        return None
    # Prima le pronunce precalcolate per norma (nessuna lettura dell'archivio nella richiesta); la ricerca dal vivo,
    # con il suo tempo massimo, solo se la norma non è nell'indice precalcolato.
    from .giurisprudenza import per_norme

    esito = per_norme(chiavi, tema=domanda)
    if esito is not None:
        return esito
    domanda = " ".join(NORME[k].citazione for k in chiavi)
    return cerca(domanda)


def _vigenza_alla_data_dei_fatti(a, f, esito) -> None:
    """Il testo letto è quello vigente oggi: se una norma sostanziale citata è stata modificata con effetto dopo la
    data dei fatti, la risposta lo dichiara (la nota di aggiornamento è nel testo Normattiva)."""
    from .norme import modifiche_dopo

    date_fatti = sorted(e.data for e in getattr(f, "eventi", []) if getattr(e, "data", None))
    if not date_fatti:
        return
    primo = date_fatti[0]
    a.vigenza = {"data_fatti": primo.isoformat(), "modifiche_successive": {}}
    for chiave in esito.norme_verificate:
        dopo = modifiche_dopo(chiave, primo)
        if dopo:
            d, nota = dopo[-1]
            a.vigenza["modifiche_successive"][chiave] = [x.isoformat() for x, _ in dopo]
            a.dubbi.append(f"Vigenza: {NORME[chiave].citazione} è citato nel testo vigente, ma una modifica ha effetto dal "
                           f"{d.strftime('%d/%m/%Y')} e i fatti cominciano il {primo.strftime('%d/%m/%Y')}: verificare quale "
                           f"testo si applica (nota Normattiva: «{nota[:160]}…»).")


def requisiti_della_bozza(bozza: str) -> tuple[str, list[dict[str, str]]]:
    """Requisiti obbligatori dell'atto (lex/procedura_atti/requisiti_atti) non rilevati nella bozza.

    Il tipo d'atto si legge dal titolo della bozza con la stessa scelta della procedura atti."""
    from lex.procedura_atti.requisiti_atti import CATALOGO, COMUNI_RICORSO, SCELTA

    titolo = " ".join((bozza or "").strip().splitlines()[:3])  # ufficio, nome dell'atto, norme
    # Vince il nome d'atto che compare per primo («COMPARSA … OPPOSIZIONE ALLA CONVALIDA DI SFRATTO» è una comparsa).
    trovati = [(m.start(), nome) for nome, rx in SCELTA if (m := re.search(rx, titolo, re.I))]
    modello = min(trovati)[1] if trovati else "ricorso_generico"
    requisiti = CATALOGO.get(modello, COMUNI_RICORSO)
    mancanti = [{k: r[k] for k in ("id", "descrizione", "norma")} for r in requisiti
                if not any(re.search(sg, bozza, re.I) for sg in r["segnali"])]
    return modello, mancanti


def _requisiti_bozza(a) -> None:
    if not a.bozza:
        return
    modello, mancanti = requisiti_della_bozza(a.bozza)
    a.requisiti_bozza = {"modello": modello, "mancanti": mancanti}
    if mancanti:
        a.dubbi.append("Requisiti dell'atto non rilevati nella bozza (controllo della procedura atti): "
                       + "; ".join(f"{m['descrizione']}" + (f" ({m['norma']})" if m["norma"] else "") for m in mancanti) + ".")


def _punti(lista) -> list[dict[str, Any]]:
    return [{"testo": p.testo, "fonti": [{"norma": NORME[r.chiave].citazione, "comma": r.comma, "ancora": r.ancora}
                                          for r in p.rif]} for p in lista]


def registro(c: Comprensione, f, a, esito: EsitoControllo) -> dict[str, Any]:
    """Il registro della risposta: il risultato strutturato di ogni fase, con le fonti di ogni affermazione."""
    from pathlib import Path

    norme = []
    for chiave in esito.norme_verificate:
        t = testo_norma(chiave)
        norme.append({"chiave": chiave, "citazione": NORME[chiave].citazione, "url": t.url if t else "",
                      "aggiornamento_archivio": t.aggiornamento if t else "", "origine": t.origine if t else "",
                      "vigente": bool(t and t.vigente)})
    scheda = Path(__file__).resolve().parents[2] / "pct" / "template_atti_schede" / f"{a.modello}.json" if a.modello else None
    return {
        "1_comprensione": {"tipo": c.tipo, "atto": c.atto, "racconto_di_fatti": c.racconto, "motivi": c.motivi},
        "2_fatti": {"data_di_oggi": f.oggi.strftime("%d/%m/%Y"), "parte_assistita": vars(f.assistita),
                    "controparte": vars(f.controparte), "residenza_o_sede_controparte": f.residenza_convenuto,
                    "luogo_immobile": f.luogo_immobile, "luogo_lavoro": f.luogo_lavoro,
                    "importi": [{"valore": i.valore, "qualifica": i.qualifica, "misura": i.misura} for i in f.importi],
                    "eventi": [{"data": e.data.strftime("%d/%m/%Y"), "testo": e.testo[:200]} for e in f.eventi],
                    "segnali": sorted(f.segnali), "fonte": "testo della richiesta"},
        "3_qualificazione": {"regola": a.regola, "materia": a.materia},
        "4_norme": norme,
        "5_giurisprudenza": (a.giurisprudenza.to_dict() if getattr(a, "giurisprudenza", None) is not None else
                             {"stato": "non consultata per questo tipo di domanda"}),
        "6_rimedio": {"forma": a.forma, "rimedio": a.rimedio, "conclusione": _punti(a.conclusione)},
        "7_competenza": {"giudice": a.giudice, "valore": a.valore, "punti": _punti(a.competenza)},
        "8_rito": _punti(a.rito),
        "9_procedibilita": _punti(a.procedibilita),
        "10_termini": _punti(a.termini),
        "11_inquadramento": _punti(a.inquadramento),
        "12_tranelli_e_avvertenze": [_punti([x])[0] if isinstance(x, Punto) else x for x in a.avvertenze],
        "13_dati_mancanti": list(a.dati_mancanti),
        "14_modello_atto": {"scheda": a.modello, "presente_nel_catalogo": bool(scheda and scheda.is_file()),
                            "bozza": bool(a.bozza), "requisiti": getattr(a, "requisiti_bozza", None)},
        "4b_vigenza_alla_data_dei_fatti": getattr(a, "vigenza", None),
        "0_scheda_istituto": getattr(a, "scheda_istituto", None),
        "15_controlli": {"affermazioni_non_verificate_escluse": esito.affermazioni_tolte,
                         "citazioni_non_verificate": esito.citazioni_non_verificate, "dubbi": list(a.dubbi)},
    }
