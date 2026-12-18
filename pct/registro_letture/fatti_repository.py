"""L'archivio di alimentazione dentro il registro: i fatti letti dai due motori.

Un fatto è un dato estratto da un oggetto del fascicolo (documento, PEC,
allegato PEC) con impronta nota: una data con il suo campo (udienza, termine,
notifica, deposito, accettazione, consegna, comunicazione), un numero di
ruolo, una prova di notifica, un importo, un evento. Ogni fatto porta la
prova del collaudo automatico e il verdetto: `verificata`, `plausibile`,
`respinta`; l'avvocato può renderlo `corretta` o `ignorata` e quella decisione
sopravvive alle riletture dello stesso contenuto. Un fatto che la rilettura
non trova più viene tolto dalla vista operativa, così non alimenta presìdi,
scadenze o avvisi con dati ormai assenti.

Il mixin non legge file e non estrae nulla: registra ciò che i motori hanno
letto e lo restituisce ai presìdi. Tabella `letture_fatti` (schema gemello
SQLite/PostgreSQL nei file del registro).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

MOTORI = ("documenti", "pec")
CATEGORIE = ("data", "ruolo", "prova_notifica", "importo", "evento", "parte", "metadato_fascicolo")
VERIFICHE = ("verificata", "plausibile", "respinta", "corretta", "ignorata")
VERIFICHE_UTILI = ("verificata", "plausibile", "corretta")
COLONNE_FATTI: tuple[str, ...] = (
    "id", "tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "motore", "versione_motore", "categoria", "campo",
    "valore_letto", "valore", "etichetta", "contesto", "posizione", "origine", "confidenza", "verifica", "prove_json",
    "chiave", "letto_il", "aggiornato_il", "risolta_da", "risolta_il",
)
_FILTRI_FATTI = {
    "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ? AND motore = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "tipo" = ? AND "oggetto_id" = ? AND "motore" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?": '"tenant_id" = ? AND "fascicolo_id" = ? AND "tipo" = ? AND "oggetto_id" = ?',
    "tenant_id = ? AND fascicolo_id = ?": '"tenant_id" = ? AND "fascicolo_id" = ?',
    "tenant_id = ? AND tipo = ? AND oggetto_id = ? AND sha256 = ? AND motore = ?": '"tenant_id" = ? AND "tipo" = ? AND "oggetto_id" = ? AND "sha256" = ? AND "motore" = ?',
    "tenant_id = ? AND tipo = ? AND oggetto_id = ? AND motore = ?": '"tenant_id" = ? AND "tipo" = ? AND "oggetto_id" = ? AND "motore" = ?',
    "tenant_id = ? AND tipo = ? AND oggetto_id = ?": '"tenant_id" = ? AND "tipo" = ? AND "oggetto_id" = ?',
    "tenant_id = ? AND id = ?": '"tenant_id" = ? AND "id" = ?',
    "tenant_id = ? AND id = ? AND fascicolo_id = ?": '"tenant_id" = ? AND "id" = ? AND "fascicolo_id" = ?',
    "tenant_id = ? AND fascicolo_id = ? AND categoria = ? AND verifica = ?":
        '"tenant_id" = ? AND "fascicolo_id" = ? AND "categoria" = ? AND "verifica" = ?',
}


_FONTE_CORRENTE = """EXISTS (
    SELECT 1 FROM letture_oggetti o WHERE o.tenant_id=letture_fatti.tenant_id
    AND o.fascicolo_id=letture_fatti.fascicolo_id AND o.tipo=letture_fatti.tipo
    AND o.oggetto_id=letture_fatti.oggetto_id AND o.presente=1
    AND letture_fatti.sha256=CASE WHEN o.sha256<>'' THEN o.sha256
        WHEN o.sha256_archivio<>'' THEN 'archivio:' || o.sha256_archivio
        ELSE 'dimensione:' || CAST(o.dimensione AS TEXT) END)"""


def _testo(valore: Any) -> str:
    return " ".join(str(valore or "").split()).strip()


def chiave_fatto(campo: str, valore: str, contesto: str) -> str:
    """La chiave con cui lo stesso fatto si riconosce fra due letture dello stesso contenuto."""
    base = "|".join((_testo(campo).casefold(), _testo(valore).casefold(), _testo(contesto).casefold()[:120]))
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]


_PERCORSO_PROCEDURA_STORICO = "docs/REGISTRO_LETTURE.md:"


def _prova_leggibile(prova: Any) -> Any:
    """Le prove registrate prima della 2.477 citavano il percorso del documento interno: si mostra il nome della procedura."""
    if isinstance(prova, dict) and str(prova.get("dettaglio") or "").startswith(_PERCORSO_PROCEDURA_STORICO):
        return {**prova, "dettaglio": "Registro delle letture:" + str(prova["dettaglio"])[len(_PERCORSO_PROCEDURA_STORICO):]}
    return prova


def ruolo_che_e_norma(fatto: Any) -> str:
    """Il riferimento normativo se il numero di ruolo registrato è in realtà il numero di una legge o di un decreto.

    Stessa regola dell'estrattore corrente (pct/archivio_letture/estrazione_ruolo.py): il numero letto dopo
    una sigla di atto normativo («L.», «legge n.», «D.Lgs.», «D.P.R.», «Reg. UE»…) non è un R.G.; il numero
    introdotto dalla propria sigla di ruolo («R.G.», «RG n.», «R.G.L.», «ruolo generale») resta valido.
    """
    import re

    from legal_ocr.formulario.riferimenti_normativi import atto_normativo_prima

    if getattr(fatto, "campo", "") not in {"numero_ruolo", "numero_ruolo_penale"}:
        return ""
    letto = _testo(getattr(fatto, "valore_letto", ""))
    contesto = _testo(getattr(fatto, "contesto", ""))
    if not letto:
        return ""
    if re.match(r"(?i)(?:r\.?\s*g|n\.?\s*r\.?\s*g|ruolo\s+generale)\b", letto):
        return ""
    # «n. 53/1994 R.G.», «53/1994»: vale la sigla che precede la lettura nel brano registrato.
    posizione = contesto.find(letto)
    sigla = atto_normativo_prima(contesto, posizione) if posizione >= 0 else ""
    return " ".join(f"{sigla} {letto}".split()) if sigla else ""


@dataclass(slots=True)
class Fatto:
    """Un fatto letto: che cosa, dove, come, con quale prova."""

    categoria: str
    campo: str
    valore: str
    valore_letto: str = ""
    etichetta: str = ""
    contesto: str = ""
    posizione: int = 0
    origine: str = ""
    confidenza: float = 0.0
    verifica: str = "plausibile"
    prove: list[dict[str, Any]] = field(default_factory=list)
    motore: str = ""
    tipo: str = ""
    oggetto_id: str = ""
    sha256: str = ""
    id: str = ""
    fascicolo_id: str = ""
    letto_il: str = ""

    @property
    def chiave(self) -> str:
        return chiave_fatto(self.campo, self.valore, self.contesto)

    def to_dict(self) -> dict[str, Any]:
        dati = asdict(self)
        dati["chiave"] = self.chiave
        return dati


class FattiMixin:
    """Le operazioni sull'archivio dei fatti; si innesta nel registro delle letture."""

    # Forniti dal registro: connection(), _inserisci, _aggiorna, _elimina, _tabella, _adesso, _nuovo_id
    def _filtro_fatti(self, filtro: str) -> str:
        sql = _FILTRI_FATTI.get(filtro)
        if sql is None:
            raise ValueError("Filtro non valido.")
        return sql

    def _seleziona_fatti(self, filtro: str, parametri: Iterable[Any]) -> list[dict[str, Any]]:
        sql = f'SELECT * FROM "letture_fatti" WHERE {self._filtro_fatti(filtro)} ORDER BY "posizione", "letto_il"'
        with self.connection() as conn:  # type: ignore[attr-defined]
            righe = conn.execute(sql, tuple(parametri)).fetchall()
        esito = []
        for riga in righe:
            try:
                esito.append(dict(riga))
            except Exception:
                continue
        return esito

    @staticmethod
    def _fatto(riga: dict[str, Any]) -> Fatto:
        try:
            prove = json.loads(str(riga.get("prove_json") or "[]"))
        except (TypeError, ValueError):
            prove = []
        prove = [_prova_leggibile(p) for p in prove] if isinstance(prove, list) else []
        return Fatto(
            categoria=str(riga.get("categoria") or ""), campo=str(riga.get("campo") or ""), valore=str(riga.get("valore") or ""),
            valore_letto=str(riga.get("valore_letto") or ""), etichetta=str(riga.get("etichetta") or ""), contesto=str(riga.get("contesto") or ""),
            posizione=int(riga.get("posizione") or 0), origine=str(riga.get("origine") or ""), confidenza=float(riga.get("confidenza") or 0),
            verifica=str(riga.get("verifica") or ""), prove=prove if isinstance(prove, list) else [], motore=str(riga.get("motore") or ""),
            tipo=str(riga.get("tipo") or ""), oggetto_id=str(riga.get("oggetto_id") or ""), sha256=str(riga.get("sha256") or ""),
            id=str(riga.get("id") or ""), fascicolo_id=str(riga.get("fascicolo_id") or ""), letto_il=str(riga.get("letto_il") or ""),
        )

    def registra_fatti(self, tenant_id: str, fascicolo_id: str, oggetto: Any, motore: str, fatti: Iterable[Fatto], *, versione: str = "", campo: str = "") -> dict[str, int]:
        """I fatti di una lettura sostituiscono quelli della lettura precedente dello stesso contenuto.

        Le decisioni dell'avvocato (`corretta`, `ignorata`) restano: un fatto
        con la stessa chiave non viene sovrascritto e un fatto deciso che la
        nuova lettura non trova più non viene cancellato.
        """
        if motore not in MOTORI:
            raise ValueError("Motore non censito nell'archivio.")
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        tipo, oggetto_id, sha = _testo(oggetto.tipo), _testo(oggetto.oggetto_id), _testo(oggetto.impronta)
        adesso = self._adesso()  # type: ignore[attr-defined]
        from . import pubblicazione
        claim = pubblicazione.fonte_corrente(self)
        guard = self.pubblicazione_lettura(claim) if claim else self.pubblicazione_evento()
        with guard as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            if claim and claim.chiave[:5] != (tenant, fascicolo, tipo, oggetto_id, sha):
                from .controller_modello import FonteSuperata
                raise FonteSuperata("Fatti riferiti a una fonte diversa dalla lettura")
            from .controller_modello import Prenotazione
            pubblicazione.verifica_fonte(self, conn, Prenotazione(
                tenant, fascicolo, tipo, oggetto_id, sha,
                "motore_documenti" if motore == "documenti" else "motore_pec", ""))
            righe_oggetto = self._seleziona_fatti(
                "tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ? AND motore = ?",
                (tenant, fascicolo, tipo, oggetto_id, motore),
            )
            if campo:
                righe_oggetto = [riga for riga in righe_oggetto if riga["campo"] == campo]
            esistenti = {riga["chiave"]: riga for riga in righe_oggetto if _testo(riga.get("sha256")) == sha}
            obsoleti = [riga for riga in righe_oggetto if _testo(riga.get("sha256")) != sha]
            conteggi = {"nuovi": 0, "aggiornati": 0, "conservati": 0, "rimossi": 0}
            visti: set[str] = set()
            for fatto in fatti:
                if campo and fatto.campo != campo:
                    raise ValueError("La lettura circoscritta contiene un campo diverso.")
                if fatto.categoria not in CATEGORIE or fatto.verifica not in VERIFICHE or not _testo(fatto.campo):
                    continue
                chiave = fatto.chiave
                if chiave in visti:
                    continue
                visti.add(chiave)
                valori = {
                    "fascicolo_id": fascicolo, "versione_motore": _testo(versione), "categoria": fatto.categoria, "campo": _testo(fatto.campo),
                    # La domanda dell'atto e i fatti di merito portano una frase intera: non si tronca a 120 caratteri.
                    "valore_letto": _testo(fatto.valore_letto)[:1200 if _frase_intera(fatto.campo) else 120], "valore": _testo(fatto.valore)[:1200 if _frase_intera(fatto.campo) else 120], "etichetta": _testo(fatto.etichetta)[:120],
                    "contesto": _testo(fatto.contesto)[:300], "posizione": int(fatto.posizione or 0), "origine": _testo(fatto.origine)[:40],
                    "confidenza": round(float(fatto.confidenza or 0), 3), "verifica": fatto.verifica,
                    "prove_json": json.dumps(list(fatto.prove or []), ensure_ascii=False, sort_keys=True, default=str), "aggiornato_il": adesso,
                }
                riga = esistenti.get(chiave)
                if riga is not None and not campo and riga.get("origine") == "ricevute_pec_gestore":
                    # La lettura testuale generale non sostituisce la verifica crittografica.
                    conteggi["conservati"] += 1
                    continue
                if riga is None:
                    conteggi["nuovi"] += 1
                    conn.execute(
                        'INSERT INTO "letture_fatti" ("id", "tenant_id", "tipo", "oggetto_id", "sha256", "motore", "chiave", "letto_il", '
                        + ", ".join(f'"{colonna}"' for colonna in valori) + ") VALUES (" + ", ".join("?" for _ in range(8 + len(valori))) + ")",
                        (self._nuovo_id("fat"), tenant, tipo, oggetto_id, sha, motore, chiave, adesso, *valori.values()),  # type: ignore[attr-defined]
                    )
                    continue
                if str(riga.get("verifica") or "") in {"corretta", "ignorata"} or riga.get("risolta_da"):
                    conteggi["conservati"] += 1
                    continue
                conteggi["aggiornati"] += 1
                conn.execute(
                    'UPDATE "letture_fatti" SET ' + ", ".join(f'"{colonna}" = ?' for colonna in valori) + ' WHERE "tenant_id" = ? AND "id" = ?',
                    (*valori.values(), tenant, riga["id"]),
                )
            for chiave, riga in esistenti.items():
                if not campo and riga.get("origine") == "ricevute_pec_gestore":
                    if chiave not in visti:
                        conteggi["conservati"] += 1
                    continue
                if chiave in visti or str(riga.get("verifica") or "") in {"corretta", "ignorata"} or riga.get("risolta_da"):
                    continue
                conteggi["rimossi"] += 1
                conn.execute('DELETE FROM "letture_fatti" WHERE "tenant_id" = ? AND "id" = ?', (tenant, riga["id"]))
            # Le revisioni precedenti restano consultabili nello storico.
            # Le viste operative le escludono con la fonte/impronta corrente.
            conteggi["conservati"] += len(obsoleti)
            return conteggi

    def fatti(self, tenant_id: str, fascicolo_id: str, *, categoria: str = "", campo: str = "", verifiche: Iterable[str] | None = VERIFICHE_UTILI, motore: str = "", tipo: str = "") -> list[Fatto]:
        """I fatti del fascicolo, di regola solo quelli utili (verificati, plausibili, corretti)."""
        ammesse = set(verifiche) if verifiche is not None else None
        # Filtrare prima di deserializzare evita di ricostruire tutto l'archivio
        # per ogni voce economica della lista. SQL identico su SQLite/PostgreSQL.
        with self.connection() as conn:  # type: ignore[attr-defined]
            righe = conn.execute(
                'SELECT * FROM "letture_fatti" WHERE "tenant_id" = ? AND "fascicolo_id" = ? AND '
                + _FONTE_CORRENTE + " AND (? = '' OR categoria = ?) AND (? = '' OR campo = ?) "
                "AND (? = '' OR motore = ?) AND (? = '' OR tipo = ?) "
                'ORDER BY "posizione", "letto_il"',
                (_testo(tenant_id), _testo(fascicolo_id), categoria, categoria,
                 campo, campo, motore, motore, tipo, tipo),
            ).fetchall()
        esito: list[Fatto] = []
        for riga in righe:
            dati = dict(riga)
            if ammesse is not None and str(dati.get("verifica") or "") not in ammesse:
                continue
            esito.append(self._fatto(dati))
        return esito

    def fatti_per_fascicoli(self, tenant_id: str, fascicolo_ids: Iterable[str], categorie: Iterable[str], *, verifiche: Iterable[str] | None = VERIFICHE_UTILI) -> dict[tuple[str, str], list[Fatto]]:
        """I fatti di molti fascicoli in una sola lettura, divisi per (fascicolo, categoria).

        L'elenco dei fascicoli chiedeva all'archivio due volte per fascicolo
        (importi ed esenzioni): centinaia di interrogazioni per una pagina.
        Qui la stessa selezione di `fatti()` con lo stesso ordine per fascicolo.
        """
        ids = list(dict.fromkeys(_testo(fid) for fid in fascicolo_ids if _testo(fid)))
        cats = [c for c in dict.fromkeys(_testo(c) for c in categorie) if c in CATEGORIE]
        ammesse = set(verifiche) if verifiche is not None else None
        esito: dict[tuple[str, str], list[Fatto]] = {(fid, cat): [] for fid in ids for cat in cats}
        if not ids or not cats:
            return esito
        segnaposto_cat = ", ".join("?" for _ in cats)
        with self.connection() as conn:  # type: ignore[attr-defined]
            for inizio in range(0, len(ids), 400):
                blocco = ids[inizio:inizio + 400]
                righe = conn.execute(
                    'SELECT * FROM "letture_fatti" WHERE "tenant_id" = ? AND "fascicolo_id" IN (' + ", ".join("?" for _ in blocco) + ") "
                    'AND "categoria" IN (' + segnaposto_cat + ') AND ' + _FONTE_CORRENTE
                    + ' ORDER BY "fascicolo_id", "posizione", "letto_il"',
                    (_testo(tenant_id), *blocco, *cats),
                ).fetchall()
                for riga in righe:
                    dati = dict(riga)
                    if ammesse is not None and str(dati.get("verifica") or "") not in ammesse:
                        continue
                    chiave = (str(dati.get("fascicolo_id") or ""), str(dati.get("categoria") or ""))
                    if chiave in esito:
                        esito[chiave].append(self._fatto(dati))
        return esito

    def fatti_storici(self, tenant_id: str, fascicolo_id: str) -> list[Fatto]:
        """Revisioni conservate per riconciliazione e audit, fuori dalla vista operativa."""
        rows = self._seleziona_fatti("tenant_id = ? AND fascicolo_id = ?",
                                    (_testo(tenant_id), _testo(fascicolo_id)))
        return [self._fatto(row) for row in rows]

    def fatti_oggetto(self, tenant_id: str, tipo: str, oggetto_id: str, *, fascicolo_id: str = "") -> list[Fatto]:
        if fascicolo_id:
            rows = self._seleziona_fatti("tenant_id = ? AND fascicolo_id = ? AND tipo = ? AND oggetto_id = ?",
                                        (_testo(tenant_id), _testo(fascicolo_id), _testo(tipo), _testo(oggetto_id)))
        else:
            rows = self._seleziona_fatti("tenant_id = ? AND tipo = ? AND oggetto_id = ?",
                                        (_testo(tenant_id), _testo(tipo), _testo(oggetto_id)))
            if len({row["fascicolo_id"] for row in rows}) > 1:
                raise ValueError("Fonte collegata a più fascicoli: specificare il fascicolo.")
        return [self._fatto(row) for row in rows]

    def decidi_fatto(self, tenant_id: str, fatto_id: str, *, verifica: str, valore: str = "", utente_id: str = "", fascicolo_id: str = "") -> Fatto:
        """L'avvocato conferma (verificata), corregge (corretta, con il valore giusto) o ignora un fatto.

        Con `fascicolo_id` il fatto deve appartenere a quel fascicolo: dalla pagina
        di un fascicolo non si decide un fatto di un altro.
        """
        if verifica not in {"verificata", "corretta", "ignorata"}:
            raise ValueError("Decisione non valida.")
        tenant = _testo(tenant_id)
        if _testo(fascicolo_id):
            righe = self._seleziona_fatti("tenant_id = ? AND id = ? AND fascicolo_id = ?", (tenant, _testo(fatto_id), _testo(fascicolo_id)))
        else:
            righe = self._seleziona_fatti("tenant_id = ? AND id = ?", (tenant, _testo(fatto_id)))
        if not righe:
            raise ValueError("Fatto non trovato.")
        riga = righe[0]
        nuovo_valore = _testo(valore) if verifica == "corretta" else str(riga.get("valore") or "")
        if verifica == "corretta" and not nuovo_valore:
            raise ValueError("Per correggere serve il valore giusto.")
        adesso = self._adesso()  # type: ignore[attr-defined]
        prove = riga.get("prove_json") or "[]"
        try:
            elenco = json.loads(prove)
        except (TypeError, ValueError):
            elenco = []
        elenco = (elenco if isinstance(elenco, list) else []) + [{"codice": "decisione_avvocato", "esito": verifica, "dettaglio": f"deciso da {utente_id or 'utente'}"}]
        with self.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                'UPDATE "letture_fatti" SET "verifica" = ?, "valore" = ?, "prove_json" = ?, "risolta_da" = ?, "risolta_il" = ?, "aggiornato_il" = ? WHERE "tenant_id" = ? AND "id" = ?',
                (verifica, nuovo_valore, json.dumps(elenco, ensure_ascii=False, sort_keys=True), _testo(utente_id), adesso, adesso, tenant, riga["id"]),
            )
        return self._fatto({**riga, "verifica": verifica, "valore": nuovo_valore, "prove_json": json.dumps(elenco), "risolta_da": utente_id, "risolta_il": adesso})

    def allinea_fatti_da_anomalia(self, tenant_id: str, anomalia: Any, *, utente_id: str = "") -> int:
        """Una decisione presa sul pannello delle anomalie vale anche per i fatti con lo stesso dato letto."""
        esito = str(getattr(anomalia, "stato", "") or "")
        verifica = {"confermata": "verificata", "corretta": "corretta", "ignorata": "ignorata"}.get(esito)
        if not verifica:
            return 0
        valore = str(getattr(anomalia, "valore_confermato", "") or "")
        allineati = 0
        for fatto in self.fatti_oggetto(tenant_id, getattr(anomalia, "tipo", ""), getattr(anomalia, "oggetto_id", "")):
            if fatto.campo != str(getattr(anomalia, "campo", "") or "") or fatto.valore_letto != str(getattr(anomalia, "valore_letto", "") or ""):
                continue
            if fatto.verifica in {"corretta", "ignorata"}:
                continue
            self.decidi_fatto(tenant_id, fatto.id, verifica=verifica, valore=valore if verifica == "corretta" else "", utente_id=utente_id)
            allineati += 1
        return allineati

    def riconvalida_fatti(self, tenant_id: str, fascicolo_id: str, *, esclusioni_oggetto: dict[str, str] | None = None, fatti_ids: Iterable[str] | None = None, impronte_attese: dict[str, str] | None = None) -> list[Fatto]:
        """Respinge i fatti che le regole correnti non estrarrebbero più.

        Un fatto registrato prima che una regola si stringesse resta
        nell'archivio e continua ad alimentare i presìdi: una data che oggi il
        lettore riconosce come riferimento normativo («l. 69/2023») va respinta,
        non lasciata a chiedere conferma. Le decisioni dell'avvocato
        (corretta, ignorata) non si toccano mai.
        """
        from legal_ocr.formulario.riferimenti_normativi import e_riferimento_normativo

        tenant = _testo(tenant_id)
        respinti: list[Fatto] = []
        adesso = self._adesso()  # type: ignore[attr-defined]
        selected = {_testo(identifier) for identifier in fatti_ids} if fatti_ids is not None else None
        for raw in self._seleziona_fatti("tenant_id = ? AND fascicolo_id = ?", (tenant, fascicolo_id)):
            if raw.get("verifica") not in {"plausibile", "verificata"} or (selected is not None and raw.get("id") not in selected):
                continue
            if raw.get("risolta_da") or raw.get("risolta_il"):
                continue
            fatto = self._fatto(raw)
            if impronte_attese is not None and impronte_attese.get(fatto.id) != fatto.sha256:
                raise RuntimeError("L’impronta della lettura è cambiata. Ricarica i dati prima di riprovare.")
            if any(isinstance(p, dict) and p.get("codice") == "decisione_avvocato" for p in fatto.prove):
                continue
            letto = _testo(fatto.valore_letto)
            if fatto.categoria == "ruolo":
                # «L. 53/1994», «D.P.R. 115/2002»: un numero di ruolo letto dove il testo cita un atto normativo.
                norma = ruolo_che_e_norma(fatto)
                if not norma:
                    continue
                motivo = (f"«{letto}» è il numero di un atto normativo ({norma}), non un numero di ruolo: "
                          "un R.G. richiede il contesto «R.G.», «RG n.», «ruolo generale» o il formato del portale")
            elif fatto.categoria != "data":
                continue
            else:
                riferimento = e_riferimento_normativo(letto, 0, len(letto)) if letto else ""
                from pct.archivio_letture.ancoraggio import esclusione_data_salvata
                esclusione = esclusione_data_salvata(fatto.contesto, fatto.valore) if fatto.campo in {"termine", "decorrenza", "udienza", "costituzione"} else ""
                if fatto.campo in {"termine", "udienza", "costituzione"}:
                    esclusione = (esclusioni_oggetto or {}).get(fatto.oggetto_id) or esclusione
                if not riferimento and not esclusione:
                    continue
                motivo = f"«{letto}» è un riferimento normativo ({riferimento}), non una data" if riferimento else f"«{letto}»: {esclusione}"
            prove = list(fatto.prove) + [{
                "codice": "riconvalida",
                "esito": "respinta",
                "dettaglio": motivo,
            }]
            # Compare-and-swap sull'intera riga: una decisione dell'avvocato o
            # una nuova lettura concorrente non può essere sovrascritta.
            conditions = ' AND '.join(f'("{column}" = ? OR ("{column}" IS NULL AND ? IS NULL))' for column in COLONNE_FATTI)
            expected = tuple(value for column in COLONNE_FATTI for value in (raw.get(column), raw.get(column)))
            with self.connection() as conn:  # type: ignore[attr-defined]
                source_condition = ""
                source_expected: tuple[Any, ...] = ()
                if impronte_attese is not None:
                    from .modello import impronta_oggetto
                    source = conn.execute(
                        'SELECT * FROM "letture_oggetti" WHERE "tenant_id" = ? AND "fascicolo_id" = ? AND "tipo" = ? AND "oggetto_id" = ?',
                        (tenant, fascicolo_id, fatto.tipo, fatto.oggetto_id),
                    ).fetchone()
                    if source is None or not source["presente"] or impronta_oggetto(dict(source)) != fatto.sha256:
                        raise RuntimeError("La fonte è cambiata o non è più presente. Ricarica i dati prima di riprovare.")
                    source_columns = ("tenant_id", "fascicolo_id", "tipo", "oggetto_id", "sha256", "sha256_archivio", "dimensione", "presente")
                    source_condition = ' AND EXISTS (SELECT 1 FROM "letture_oggetti" WHERE ' + ' AND '.join(
                        f'("{column}" = ? OR ("{column}" IS NULL AND ? IS NULL))' for column in source_columns
                    ) + ')'
                    source_expected = tuple(value for column in source_columns for value in (source[column], source[column]))
                cursor = conn.execute(
                    f'UPDATE "letture_fatti" SET "verifica" = ?, "prove_json" = ?, "aggiornato_il" = ? WHERE {conditions}{source_condition} RETURNING "id"',
                    ("respinta", json.dumps(prove, ensure_ascii=False, sort_keys=True), adesso, *expected, *source_expected),
                )
                if cursor.fetchone() is None:
                    raise RuntimeError("La lettura è cambiata durante la riconvalida. Ricarica i dati prima di riprovare.")
            fatto.verifica, fatto.prove = "respinta", prove
            respinti.append(fatto)
        return respinti

    def riammetti_ruoli(self, tenant_id: str, fascicolo_id: str, *, numero_rg: str, anno_rg: str) -> list[Fatto]:
        """Riammette i numeri di ruolo respinti da una regola superata (pct/archivio_letture/riammissione_ruolo).

        Solo SQL già registrato, nessun documento riletto. Compare-and-swap sull'intera riga: una decisione
        dell'avvocato o una lettura concorrente non si sovrascrive. Le decisioni dell'avvocato non si toccano.
        """
        from pct.archivio_letture.riammissione_ruolo import ruoli_da_riammettere

        tenant = _testo(tenant_id)
        # Lettura mirata (solo i ruoli respinti del fascicolo): gira anche a ciclo fermo, deve costare poco.
        righe = {r.get("id"): r for r in self._seleziona_fatti("tenant_id = ? AND fascicolo_id = ? AND categoria = ? AND verifica = ?",
                                                                (tenant, fascicolo_id, "ruolo", "respinta"))
                 if not (r.get("risolta_da") or r.get("risolta_il"))}
        if not righe:
            return []
        riammessi: list[Fatto] = []
        adesso = self._adesso()  # type: ignore[attr-defined]
        for nuovo in ruoli_da_riammettere([self._fatto(r) for r in righe.values()], numero_rg=numero_rg, anno_rg=anno_rg):
            raw = righe[nuovo.id]
            conditions = ' AND '.join(f'("{column}" = ? OR ("{column}" IS NULL AND ? IS NULL))' for column in COLONNE_FATTI)
            expected = tuple(value for column in COLONNE_FATTI for value in (raw.get(column), raw.get(column)))
            with self.connection() as conn:  # type: ignore[attr-defined]
                cursor = conn.execute(
                    f'UPDATE "letture_fatti" SET "verifica" = ?, "prove_json" = ?, "aggiornato_il" = ? WHERE {conditions} RETURNING "id"',
                    (nuovo.verifica, json.dumps(nuovo.prove, ensure_ascii=False, sort_keys=True), adesso, *expected),
                )
                if cursor.fetchone() is None:
                    continue  # la riga è cambiata nel frattempo: resta com'è, si riprova al giro successivo
            riammessi.append(nuovo)
        return riammessi

    def concorda_instaurazione(self, tenant_id: str, fascicolo_id: str, *, oggetti_correnti: Iterable[tuple[str, str, str]] | None = None) -> list[Fatto]:
        """Rende verificate le date dell'atto introduttivo lette con l'OCR che un'altra fonte conferma.

        Regola in pct/archivio_letture/instaurazione.py. Solo SQL già registrato, nessun documento riletto;
        compare-and-swap sull'intera riga come `riammetti_ruoli`: le decisioni dell'avvocato non si toccano.
        """
        from pct.archivio_letture.instaurazione import date_concordi

        tenant = _testo(tenant_id)
        # Lettura mirata sull'indice (tenant, fascicolo, categoria, verifica): gira anche a ciclo fermo.
        righe = {r.get("id"): r for verifica in ("verificata", "plausibile", "corretta")
                 for r in self._seleziona_fatti("tenant_id = ? AND fascicolo_id = ? AND categoria = ? AND verifica = ?",
                                                (tenant, fascicolo_id, "metadato_fascicolo", verifica))
                 if not (r.get("risolta_da") or r.get("risolta_il"))}
        correnti = set(oggetti_correnti) if oggetti_correnti is not None else None
        fatti = [self._fatto(r) for r in righe.values()]
        if correnti is not None:
            fatti = [f for f in fatti if (f.tipo, f.oggetto_id, f.sha256) in correnti]
        if not fatti:
            return []
        promossi: list[Fatto] = []
        adesso = self._adesso()  # type: ignore[attr-defined]
        for nuovo in date_concordi(fatti):
            raw = righe[nuovo.id]
            conditions = ' AND '.join(f'("{column}" = ? OR ("{column}" IS NULL AND ? IS NULL))' for column in COLONNE_FATTI)
            expected = tuple(value for column in COLONNE_FATTI for value in (raw.get(column), raw.get(column)))
            with self.connection() as conn:  # type: ignore[attr-defined]
                cursor = conn.execute(
                    f'UPDATE "letture_fatti" SET "verifica" = ?, "prove_json" = ?, "aggiornato_il" = ? WHERE {conditions} RETURNING "id"',
                    (nuovo.verifica, json.dumps(nuovo.prove, ensure_ascii=False, sort_keys=True), adesso, *expected),
                )
                if cursor.fetchone() is None:
                    continue
            promossi.append(nuovo)
        return promossi

    def riassunto_fatti(self, tenant_id: str, fascicolo_id: str) -> dict[str, Any]:
        """Quanti fatti, per verdetto e per categoria; per i presìdi e per il pannello."""
        per_verifica = {chiave: 0 for chiave in VERIFICHE}
        per_categoria: dict[str, int] = {chiave: 0 for chiave in CATEGORIE}
        per_campo: dict[str, int] = {}
        ultima = ""
        for fatto in self.fatti(tenant_id, fascicolo_id, verifiche=None):
            per_verifica[fatto.verifica] = per_verifica.get(fatto.verifica, 0) + 1
            if fatto.verifica in VERIFICHE_UTILI:
                per_categoria[fatto.categoria] = per_categoria.get(fatto.categoria, 0) + 1
                per_campo[fatto.campo] = per_campo.get(fatto.campo, 0) + 1
            ultima = max(ultima, fatto.letto_il)
        return {"per_verifica": per_verifica, "per_categoria": per_categoria, "per_campo": per_campo, "totale": sum(per_verifica.values()), "ultima_lettura": ultima}


def _frase_intera(campo: str) -> bool:
    return campo == "domanda_atto" or str(campo or "").startswith("merito_")


__all__ = ["CATEGORIE", "COLONNE_FATTI", "Fatto", "FattiMixin", "MOTORI", "VERIFICHE", "VERIFICHE_UTILI", "chiave_fatto", "ruolo_che_e_norma"]
