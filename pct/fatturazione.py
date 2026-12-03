"""
pct/fatturazione.py — Fatturazione e parcelle professionali.

Gestisce la generazione, numerazione e archiviazione di parcelle
per uno studio legale italiano, con:
  - Cassa Forense (CNPAF) 4 % sull'imponibile
  - IVA 22 % su (imponibile + cassa forense)
  - Ritenuta d'acconto 20 % (opzionale, per clienti PF/aziende)
  - Marca da bollo € 2,00 (se dovuta)
  - Numerazione progressiva per anno (es. 2024/001) riservata ai documenti
    fiscali (fatture e note di credito); le proforma hanno una numerazione
    propria non fiscale (es. PF-2024/001).

Numerazione e conversione proforma → fattura (art. 21, comma 2, lett. a-b,
D.P.R. 633/1972): la fattura porta la data di emissione e un numero
progressivo che la identifica in modo univoco. La proforma non è una fattura
(non è trasmessa allo SdI né annotata nel registro IVA): per questo non entra
nella serie fiscale. Quando la proforma diventa fattura (emissione o
pagamento, art. 6, terzo comma, D.P.R. 633/1972) riceve il numero fiscale
successivo e la data del giorno (fuso Europe/Rome); il riferimento alla
proforma resta nei dati del documento (``dati_personalizzati.proforma``).

Regola per le proforma storiche: quelle create prima di questa regola hanno un
numero nel formato fiscale (es. 2026/050). Restano proforma, non si
rinumerano sul disco e non contano nella serie fiscale (nessun blocco e nessun
buco); sono mostrate come «PF-2026/050» (``numero_visibile``) e la serie delle
nuove proforma riparte dopo il loro numero più alto, così nessun numero
visibile si ripete.
"""
from __future__ import annotations

import json
import hashlib
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
import re

from pct.legal_platform_catalog import build_operational_fields
from pct.compensi_a_tempo import calcola_compenso_a_tempo_art22bis

_REGIMI_SENZA_IVA = {"RF19", "RF02"}
_NUMBERING_SECTION = "fatturazione_numerazione"
_PROFORMA_OPERATIVA = "PROFORMA"
_PROFORMA_PREFIX = "PF-"
_ROME_TZ = ZoneInfo("Europe/Rome")


def _oggi_rome() -> date:
    return datetime.now(_ROME_TZ).date()


def _e_proforma(dati_personalizzati: Any) -> bool:
    data = dati_personalizzati if isinstance(dati_personalizzati, dict) else {}
    document = data.get("document") if isinstance(data.get("document"), dict) else {}
    return str(document.get("documento_operativo") or "").strip().upper() == _PROFORMA_OPERATIVA


class ParcellaConcurrentUpdate(ValueError):
    """La fonte SQL è cambiata dopo l'apertura della bozza."""


def parcella_revision(parcella: Any) -> str:
    payload = Parcella.from_dict(parcella.to_dict()).to_dict()
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


# ================================================================ Enumerazioni

class StatoParcella(str, Enum):
    BOZZA   = "BOZZA"
    EMESSA  = "EMESSA"
    PAGATA  = "PAGATA"
    SCADUTA = "SCADUTA"
    ANNULLATA = "ANNULLATA"


class MetodoPagamento(str, Enum):
    BONIFICO   = "Bonifico bancario"
    CONTANTI   = "Contanti"
    ASSEGNO    = "Assegno"
    PAYPAL     = "PayPal"
    CARTA      = "Carta di credito"
    ALTRO      = "Altro"


# ================================================================ Voce parcella

@dataclass
class VoceParcella:
    """Singola voce della parcella (prestazione professionale)."""
    descrizione:      str
    quantita:         float = 1.0
    prezzo_unitario:  float = 0.0
    tipo:             str = "ONORARIO"

    @property
    def importo(self) -> float:
        return round(self.quantita * self.prezzo_unitario, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "descrizione":     self.descrizione,
            "quantita":        self.quantita,
            "prezzo_unitario": self.prezzo_unitario,
            "tipo":            self.tipo or "ONORARIO",
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "VoceParcella":
        return VoceParcella(
            descrizione=d.get("descrizione", ""),
            quantita=float(d.get("quantita", 1.0)),
            prezzo_unitario=float(d.get("prezzo_unitario", 0.0)),
            tipo=str(d.get("tipo", "ONORARIO") or "ONORARIO").upper(),
        )


def crea_voce_parcella_da_attivita_tempo(
    *,
    descrizione_attivita: str,
    minuti: int,
    tariffa_oraria: float,
    criterio_arrotondamento: str = "ora_frazione_oltre_30",
    massimale_ore: float = 0.0,
    soglia_preapprovazione_ore: float = 0.0,
) -> dict[str, Any]:
    """Prepara una voce parcella da timesheet validato senza sovrascrivere voci manuali."""
    payload = calcola_compenso_a_tempo_art22bis(
        tariffa_oraria=tariffa_oraria,
        ore_stimate=0,
        minuti_stimati=minuti,
        criterio_arrotondamento=criterio_arrotondamento,
        massimale_ore=massimale_ore,
        soglia_preapprovazione_ore=soglia_preapprovazione_ore,
    )
    ore = float(payload.get("ore_fatturabili") or 0.0)
    voce = VoceParcella(
        descrizione=(
            f"{descrizione_attivita.strip() or 'Attivita professionale'} - "
            f"compenso a tempo art. 22-bis D.M. 55/2014, {minuti} minuti, "
            f"{ore:g} ore fatturabili"
        ),
        quantita=ore,
        prezzo_unitario=float(payload.get("tariffa_oraria") or 0.0),
    )
    return {
        "voce": voce,
        "calcolo": payload,
        "warnings": list(payload.get("warnings") or []),
        "errors": list(payload.get("errors") or []),
        "richiede_conferma": bool(payload.get("warnings")),
    }


# ================================================================ Parcella

@dataclass
class Parcella:
    """Record completo di una parcella professionale."""
    id:               str
    numero:           str           # es. "2025/001"
    id_cliente:       str
    id_fascicolo:     Optional[str]
    data_emissione:   str           # ISO date
    data_scadenza:    Optional[str] # ISO date
    voci:             List[VoceParcella]
    stato:            StatoParcella = StatoParcella.BOZZA

    # Opzioni fiscali
    applica_iva:       bool  = True    # 22 %
    applica_cassa:     bool  = True    # Cassa Forense 4 %
    applica_ritenuta:  bool  = False   # Ritenuta d'acconto 20 %
    # Bollo € 2,00: None = secondo la legge (art. 13 Tariffa all. A D.P.R. 642/1972, vedi
    # pct.fatturazione_regime); True/False = scelta esplicita salvata sul documento.
    applica_bollo:     Optional[bool] = None

    note:              str   = ""
    creato_da:         str   = ""
    creato_il:         str   = field(default_factory=lambda: datetime.now().isoformat())
    data_pagamento:    Optional[str] = None
    metodo_pagamento:  Optional[str] = None
    percentuale_spese_generali: float = 0.0

    # Provenienza e contesto economico
    origine:           str   = ""
    id_preventivo:     Optional[str] = None
    id_pratica:        str   = ""
    area_pratica:      str   = ""
    procedura_operativa_codice: str = ""
    procedura_operativa_nome: str = ""
    subbranch_operativa_codice: str = ""
    workflow_operativo_codice: str = ""
    copertura_operativa: str = ""
    canale_operativo: str = ""
    registro_operativo: str = ""
    tipo_compenso:     str   = ""
    tipo_procedimento: str   = ""
    valore_controversia: float = 0.0
    complessita:       str   = ""
    log_calcolo:       Optional[str] = None

    # Dati studio (per il PDF — sovrascrivono config globale se impostati)
    studio_piva:       str = ""
    studio_cf:         str = ""
    studio_indirizzo:  str = ""
    studio_iban:       str = ""

    # Tracciamento FatturaPA / Sistema di Interscambio.
    # L'invio automatico richiede canale SdI accreditato o intermediario esterno.
    sdi_identificativo: str = ""
    sdi_stato:          str = ""
    sdi_canale:         str = ""
    sdi_data_invio:     str = ""
    sdi_data_esito:     str = ""
    sdi_ricevuta:       str = ""
    sdi_note:           str = ""

    dati_personalizzati: Dict[str, Any] = field(default_factory=dict)

    @property
    def totale_competenze(self) -> float:
        return round(
            sum(v.importo for v in self.voci if (v.tipo or "ONORARIO").upper() in {"ONORARIO", "ALTRO"}),
            2,
        )

    @property
    def totale_spese_imponibili(self) -> float:
        return round(sum(v.importo for v in self.voci if (v.tipo or "").upper() == "SPESE"), 2)

    @property
    def totale_anticipazioni(self) -> float:
        return round(sum(v.importo for v in self.voci if (v.tipo or "").upper() == "ANTICIPO"), 2)

    @property
    def spese_generali(self) -> float:
        aliquota = max(float(self.percentuale_spese_generali or 0.0), 0.0)
        if aliquota <= 0:
            return 0.0
        return round(self.totale_competenze * (aliquota / 100.0), 2)

    # ---------------------------------------------------------------- Calcoli

    @property
    def imponibile(self) -> float:
        return round(self.totale_competenze + self.totale_spese_imponibili + self.spese_generali, 2)

    @property
    def cassa_forense(self) -> float:
        return round(self.imponibile * self._aliquota_cassa(), 2) if self.applica_cassa else 0.0

    def _aliquota_cassa(self) -> float:
        """Aliquota contributo integrativo Cassa Forense letta dalla tabella normativa.
        Fallback: 0.04 (4%) se la tabella non è disponibile."""
        try:
            from pct.normative_tables import GestioneTabelleNormative
            year = None
            if self.data_emissione:
                try:
                    from datetime import datetime as _dt
                    year = _dt.fromisoformat(self.data_emissione).year
                except Exception:
                    pass
            # Una lettura coerente delle tabelle per richiesta, senza cache
            # tra richieste o tenant: i calcoli mantengono la procedura nativa.
            try:
                from flask import g, has_request_context
                request_context = has_request_context()
            except ImportError:
                request_context = False
            if request_context:
                nt = getattr(g, "_fatturazione_tabelle_normative", None)
                if nt is None:
                    nt = GestioneTabelleNormative()
                    g._fatturazione_tabelle_normative = nt
            else:
                nt = GestioneTabelleNormative()
            return nt.cassa_forense_aliquota_integrativa(year) / 100.0
        except Exception:
            return 0.04

    @property
    def base_iva(self) -> float:
        return round(self.imponibile + self.cassa_forense, 2)

    @property
    def regime_fiscale(self) -> str:
        raw = self.dati_personalizzati.get("document", {}) if isinstance(self.dati_personalizzati, dict) else {}
        if not isinstance(raw, dict):
            return ""
        return str(raw.get("regime_fiscale", "") or "").strip().upper()

    @property
    def iva_applicabile(self) -> bool:
        if self.regime_fiscale in _REGIMI_SENZA_IVA:
            return False
        return self.applica_iva

    @property
    def aliquota_iva(self) -> float:
        raw = self.dati_personalizzati.get("document", {}) if isinstance(self.dati_personalizzati, dict) else {}
        if not isinstance(raw, dict):
            return 22.0
        try:
            aliquota = float(str(raw.get("aliquota_iva", "22") or "22").replace(",", "."))
        except (TypeError, ValueError):
            return 22.0
        return aliquota if aliquota in {4.0, 5.0, 10.0, 22.0} else 22.0

    @property
    def iva(self) -> float:
        return round(self.base_iva * (self.aliquota_iva / 100.0), 2) if self.iva_applicabile else 0.0

    @property
    def ritenuta(self) -> float:
        base_ritenuta = round(self.totale_competenze + self.spese_generali, 2)
        return round(base_ritenuta * 0.20, 2) if self.applica_ritenuta else 0.0

    @property
    def importo_non_soggetto_iva(self) -> float:
        """Parte senza IVA (natura N2-N4 e anticipazioni art. 15) su cui si misura la soglia del bollo."""
        from pct.fatturazione_regime import importo_non_soggetto_iva
        return importo_non_soggetto_iva(iva_applicabile=self.iva_applicabile, base_iva=self.base_iva,
                                        anticipazioni=self.totale_anticipazioni)

    @property
    def bollo_dovuto(self) -> bool:
        """Bollo di € 2 dovuto per legge (art. 13 Tariffa all. A D.P.R. 642/1972; art. 6 D.M. 17/06/2014)."""
        from pct.fatturazione_regime import bollo_dovuto, esclusione_bollo
        document = self.dati_personalizzati.get("document", {}) if isinstance(self.dati_personalizzati, dict) else {}
        return bollo_dovuto(iva_applicabile=self.iva_applicabile, importo_non_soggetto=self.importo_non_soggetto_iva,
                            esclusione=esclusione_bollo(document))

    @property
    def bollo_applicato(self) -> bool:
        """Scelta esplicita salvata sul documento; senza scelta (None) vale la regola di legge."""
        if self.applica_bollo is None:
            return self.bollo_dovuto
        return bool(self.applica_bollo)

    @property
    def bollo(self) -> float:
        return 2.00 if self.bollo_applicato else 0.0

    @property
    def bollo_etichetta(self) -> str:
        """La proforma non è un documento fiscale: il bollo si applica sulla fattura."""
        if _e_proforma(self.dati_personalizzati):
            return "Imposta di bollo (da applicare in fattura)"
        return "Imposta di bollo"

    @property
    def bollo_addebitato(self) -> float:
        document = self.dati_personalizzati.get("document", {}) if isinstance(self.dati_personalizzati, dict) else {}
        studio_pays = isinstance(document, dict) and document.get("bollo_a_carico_studio") is True
        return 0.0 if studio_pays else self.bollo

    @property
    def totale_documento(self) -> float:
        return round(self.base_iva + self.iva + self.bollo_addebitato + self.totale_anticipazioni, 2)

    @property
    def totale(self) -> float:
        return round(self.totale_documento - self.ritenuta, 2)

    @property
    def numero_visibile(self) -> str:
        """Numero da mostrare: le proforma storiche col numero in formato fiscale
        si mostrano con il prefisso PF- perché non appartengono alla serie fiscale."""
        numero = str(self.numero or "")
        if _e_proforma(self.dati_personalizzati) and numero and not numero.startswith(_PROFORMA_PREFIX):
            return _PROFORMA_PREFIX + numero
        return numero

    @property
    def netto_a_pagare(self) -> float:
        """Importo effettivo da versare (dopo ritenuta)."""
        return self.totale

    # ---------------------------------------------------------------- Serde

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["stato"] = self.stato.value
        d["voci"]  = [v.to_dict() for v in self.voci]
        return d

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Parcella":
        d = dict(d)
        d["stato"] = StatoParcella(d.get("stato", "BOZZA"))
        d["voci"]  = [VoceParcella.from_dict(v) for v in d.get("voci", [])]
        if not isinstance(d.get("dati_personalizzati"), dict):
            d["dati_personalizzati"] = {}
        campi = set(Parcella.__dataclass_fields__)
        return Parcella(**{k: v for k, v in d.items() if k in campi})


# ================================================================ Gestore

def _write_parcella_row(conn, item: Parcella, *, expected_revision: str | None = None, postgres: bool = False) -> None:
    """Primitiva nativa senza commit, per scritture atomiche coordinate.

    Il chiamante mantiene la transazione e conserva revisione, identità e audit.
    Il percorso ordinario passa dalla medesima primitiva tramite salva_tabella.
    """
    payload = item.to_dict()
    expected_json = None
    if expected_revision is not None:
        # SQLite holds the write transaction; PostgreSQL needs a row
        # lock so deletion between the check and upsert cannot recreate it.
        lock = ' FOR UPDATE' if postgres else ''
        row = conn.execute('SELECT dati_json FROM parcelle WHERE id=?' + lock, (item.id,)).fetchone()
        if row is None:
            raise ParcellaConcurrentUpdate('La bozza non è più disponibile.')
        expected_json = row['dati_json']
        persisted = Parcella.from_dict(json.loads(expected_json))
        if parcella_revision(persisted) != expected_revision:
            raise ParcellaConcurrentUpdate('Il documento è stato aggiornato da un’altra finestra o utente. La tua bozza è conservata.')
    result = conn.execute(
        """
        INSERT INTO parcelle
        (id, numero, id_cliente, id_fascicolo, data_emissione, data_scadenza,
         stato, totale, imponibile, origine, id_preventivo, id_pratica,
         area_pratica, procedura_operativa_codice, procedura_operativa_nome,
         canale_operativo, registro_operativo, tipo_compenso,
         tipo_procedimento, valore_controversia, complessita,
         data_pagamento, metodo_pagamento, creato_da, creato_il, dati_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET
            numero=excluded.numero,
            id_cliente=excluded.id_cliente,
            id_fascicolo=excluded.id_fascicolo,
            data_emissione=excluded.data_emissione,
            data_scadenza=excluded.data_scadenza,
            stato=excluded.stato,
            totale=excluded.totale,
            imponibile=excluded.imponibile,
            origine=excluded.origine,
            id_preventivo=excluded.id_preventivo,
            id_pratica=excluded.id_pratica,
            area_pratica=excluded.area_pratica,
            procedura_operativa_codice=excluded.procedura_operativa_codice,
            procedura_operativa_nome=excluded.procedura_operativa_nome,
            canale_operativo=excluded.canale_operativo,
            registro_operativo=excluded.registro_operativo,
            tipo_compenso=excluded.tipo_compenso,
            tipo_procedimento=excluded.tipo_procedimento,
            valore_controversia=excluded.valore_controversia,
            complessita=excluded.complessita,
            data_pagamento=excluded.data_pagamento,
            metodo_pagamento=excluded.metodo_pagamento,
            creato_da=excluded.creato_da,
            creato_il=excluded.creato_il,
            dati_json=excluded.dati_json
        """ + (' WHERE parcelle.dati_json=? RETURNING id' if expected_revision is not None else ''),
        (
            item.id,
            item.numero,
            item.id_cliente,
            item.id_fascicolo or None,
            item.data_emissione,
            item.data_scadenza or "",
            item.stato.value,
            float(item.totale or 0.0),
            float(item.imponibile or 0.0),
            item.origine,
            item.id_preventivo or "",
            item.id_pratica,
            item.area_pratica,
            item.procedura_operativa_codice,
            item.procedura_operativa_nome,
            item.canale_operativo,
            item.registro_operativo,
            item.tipo_compenso,
            item.tipo_procedimento,
            float(item.valore_controversia or 0.0),
            item.complessita,
            item.data_pagamento or "",
            item.metodo_pagamento or "",
            item.creato_da,
            item.creato_il,
            json.dumps(payload, ensure_ascii=False),
        ) + ((expected_json,) if expected_revision is not None else ()),
    )
    if expected_revision is not None and result.fetchone() is None:
        raise ParcellaConcurrentUpdate('Il documento è cambiato durante il salvataggio. La tua bozza è conservata.')



class GestioneFatturazione:
    """Gestisce creazione, aggiornamento e ricerca delle parcelle."""

    def __init__(self, db_path: str = "./fatturazione/parcelle.json", studio_db=None):
        self.db_path = db_path
        self._studio_db = studio_db
        self._parcelle: Dict[str, Parcella] = {}
        self._carica()

    # ---------------------------------------------------------------- I/O

    def _carica(self):
        if self._studio_db is not None:
            rows = self._studio_db.carica_tabella("parcelle")
            self._parcelle = {}
            for row in rows:
                try:
                    parcella = Parcella.from_dict(row)
                except Exception:
                    continue
                self._parcelle[parcella.id] = parcella
            return
        if os.path.exists(self.db_path):
            with open(self.db_path, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                payloads = raw.values()
            elif isinstance(raw, list):
                payloads = raw
            else:
                payloads = []
            self._parcelle = {}
            for payload in payloads:
                try:
                    parcella = Parcella.from_dict(payload)
                except Exception:
                    continue
                self._parcelle[parcella.id] = parcella

    def _salva(self):
        if self._studio_db is not None:
            def _insert(conn, parcella: Parcella):
                payload = parcella.to_dict()
                conn.execute(
                    """
                    INSERT INTO parcelle
                    (id, numero, id_cliente, id_fascicolo, data_emissione, data_scadenza,
                     stato, totale, imponibile, origine, id_preventivo, id_pratica,
                     area_pratica, procedura_operativa_codice, procedura_operativa_nome,
                     canale_operativo, registro_operativo, tipo_compenso,
                     tipo_procedimento, valore_controversia, complessita,
                     data_pagamento, metodo_pagamento, creato_da, creato_il, dati_json)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        parcella.id,
                        parcella.numero,
                        parcella.id_cliente,
                        parcella.id_fascicolo or None,
                        parcella.data_emissione,
                        parcella.data_scadenza or "",
                        parcella.stato.value,
                        float(parcella.totale or 0.0),
                        float(parcella.imponibile or 0.0),
                        parcella.origine,
                        parcella.id_preventivo or "",
                        parcella.id_pratica,
                        parcella.area_pratica,
                        parcella.procedura_operativa_codice,
                        parcella.procedura_operativa_nome,
                        parcella.canale_operativo,
                        parcella.registro_operativo,
                        parcella.tipo_compenso,
                        parcella.tipo_procedimento,
                        float(parcella.valore_controversia or 0.0),
                        parcella.complessita,
                        parcella.data_pagamento or "",
                        parcella.metodo_pagamento or "",
                        parcella.creato_da,
                        parcella.creato_il,
                        json.dumps(payload, ensure_ascii=False),
                    ),
                )

            self._studio_db.salva_tabella("parcelle", list(self._parcelle.values()), _insert)
            return
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        with open(self.db_path, "w", encoding="utf-8") as f:
            json.dump(
                {k: v.to_dict() for k, v in self._parcelle.items()},
                f, ensure_ascii=False, indent=2
            )

    def _salva_parcella(
        self, parcella: Parcella, *, expected_revision: str | None = None, prima_del_commit=None,
    ) -> None:
        if self._studio_db is None:
            if prima_del_commit is not None:
                raise RuntimeError("La scrittura coordinata richiede l’archivio SQL dello studio.")
            self._salva()
            return

        def _insert(conn, item: Parcella) -> None:
            _write_parcella_row(conn, item, expected_revision=expected_revision,
                                postgres=getattr(self._studio_db, 'backend_kind', '') == 'postgresql')

        if prima_del_commit is None:
            self._studio_db.salva_tabella("parcelle", [parcella], _insert, delete_all=False)
        else:
            self._studio_db.salva_tabella(
                "parcelle", [parcella], _insert, delete_all=False, before_commit=prima_del_commit,
            )

    # ---------------------------------------------------------------- Numerazione

    def _numbering_fallback_path(self) -> str:
        base = os.path.dirname(self.db_path) or "."
        return os.path.join(base, "fatturazione_numerazione.json")

    def _load_numbering_payload(self) -> Dict[str, Any]:
        if self._studio_db is not None:
            try:
                from pct.impostazioni_config_repository import ensure_settings_config_schema

                ensure_settings_config_schema(self._studio_db)
                row = self._studio_db.conn.execute(
                    "SELECT dati_json FROM settings_config WHERE section = ?",
                    (_NUMBERING_SECTION,),
                ).fetchone()
                if row:
                    return json.loads(row["dati_json"] or "{}")
            except Exception:
                return {}
            return {}
        path = self._numbering_fallback_path()
        if not os.path.exists(path):
            return {}
        try:
            with open(path, encoding="utf-8") as f:
                payload = json.load(f)
            return payload if isinstance(payload, dict) else {}
        except Exception:
            return {}

    def _save_numbering_payload(self, payload: Dict[str, Any]) -> None:
        clean = dict(payload or {})
        if self._studio_db is not None:
            from pct.impostazioni_config_repository import ensure_settings_config_schema

            ensure_settings_config_schema(self._studio_db)
            now = datetime.now().replace(microsecond=0).isoformat()
            row = {
                "section": _NUMBERING_SECTION,
                "updated_at": now,
                "source": "fatturazione",
                "secret_fields_json": "[]",
                "dati_json": json.dumps(clean, ensure_ascii=False, separators=(",", ":")),
            }

            def _insert(conn, item: Dict[str, Any]) -> None:
                conn.execute(
                    """
                    INSERT INTO settings_config
                    (section, updated_at, source, secret_fields_json, dati_json)
                    VALUES (?,?,?,?,?)
                    ON CONFLICT(section) DO UPDATE SET
                        updated_at = excluded.updated_at,
                        source = excluded.source,
                        secret_fields_json = excluded.secret_fields_json,
                        dati_json = excluded.dati_json
                    """,
                    (
                        item["section"],
                        item["updated_at"],
                        item["source"],
                        item["secret_fields_json"],
                        item["dati_json"],
                    ),
                )

            self._studio_db.salva_tabella("settings_config", [row], _insert, delete_all=False)
            return
        path = self._numbering_fallback_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)

    def carica_numerazione(self, anno: Optional[int] = None) -> Dict[str, Any]:
        anno = anno or date.today().year
        payload = self._load_numbering_payload()
        by_year = payload.get("by_year") if isinstance(payload.get("by_year"), dict) else {}
        raw_year = by_year.get(str(anno)) if isinstance(by_year, dict) else {}
        configured_last = 0
        if isinstance(raw_year, dict):
            try:
                configured_last = max(0, int(raw_year.get("ultimo_numero_usato") or 0))
            except (TypeError, ValueError):
                configured_last = 0
        used_numbers = self._numeri_usati(anno, proforma=False)
        max_existing = max(used_numbers) if used_numbers else 0
        next_number = max(max_existing, configured_last) + 1
        numerazione = {
            "anno": int(anno),
            "ultimoNumeroConfigurato": configured_last,
            "ultimoNumeroEsistente": max_existing,
            "prossimoNumero": f"{anno}/{next_number:03d}",
            "prossimoNumeroProforma": self._prossimo_numero_proforma(anno),
            "updatedAt": str(raw_year.get("updated_at") or "") if isinstance(raw_year, dict) else "",
            "updatedBy": str(raw_year.get("updated_by") or "") if isinstance(raw_year, dict) else "",
        }
        numerazione["revision"] = hashlib.sha256(
            json.dumps(numerazione, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return numerazione

    def configura_numerazione(
        self,
        anno: int,
        ultimo_numero_usato: int,
        *,
        updated_by: str = "",
        expected_revision: str = "",
    ) -> Dict[str, Any]:
        year = int(anno or date.today().year)
        if year < 2000 or year > 2100:
            raise ValueError("Anno numerazione non valido.")
        last_number = int(ultimo_numero_usato or 0)
        if last_number < 0:
            raise ValueError("Ultimo numero usato non valido.")
        if expected_revision and self.carica_numerazione(year)["revision"] != expected_revision:
            raise ParcellaConcurrentUpdate("La numerazione è cambiata. Verifica una nuova proposta.")
        payload = self._load_numbering_payload()
        by_year = payload.get("by_year") if isinstance(payload.get("by_year"), dict) else {}
        by_year[str(year)] = {
            "ultimo_numero_usato": last_number,
            "updated_at": datetime.now().replace(microsecond=0).isoformat(),
            "updated_by": str(updated_by or "").strip(),
        }
        payload["by_year"] = by_year
        self._save_numbering_payload(payload)
        return self.carica_numerazione(year)

    def _numeri_usati(self, anno: int, *, proforma: bool) -> List[int]:
        """Progressivi già usati nell'anno.

        Serie fiscale (``proforma=False``): solo fatture e note di credito,
        in qualsiasi stato (anche annullate: il numero resta consumato).
        Serie proforma (``proforma=True``): numeri «PF-anno/n» e numeri delle
        proforma storiche in formato fiscale, così i numeri visibili non si ripetono.
        """
        fiscale = re.compile(rf"^{int(anno)}/(\d+)$")
        serie_pf = re.compile(rf"^{re.escape(_PROFORMA_PREFIX)}{int(anno)}/(\d+)$")
        numeri: List[int] = []
        for parcella in self._parcelle.values():
            numero = str(parcella.numero or "").strip()
            is_proforma = _e_proforma(parcella.dati_personalizzati)
            if proforma:
                match = (serie_pf.match(numero) or fiscale.match(numero)) if is_proforma else None
            else:
                match = fiscale.match(numero) if not is_proforma else None
            if match:
                numeri.append(int(match.group(1)))
        return numeri

    def _prossimo_numero(self, anno: Optional[int] = None) -> str:
        """Prossimo numero della serie fiscale (art. 21, c. 2, lett. b, D.P.R. 633/1972)."""
        anno = anno or _oggi_rome().year
        numeri = self._numeri_usati(anno, proforma=False)
        configured = int(self.carica_numerazione(anno).get("ultimoNumeroConfigurato") or 0)
        max_number = max(max(numeri) if numeri else 0, configured)
        n = max_number + 1
        return f"{anno}/{n:03d}"

    def _prossimo_numero_proforma(self, anno: Optional[int] = None) -> str:
        """Prossimo numero non fiscale delle proforma (es. «PF-2026/001»)."""
        anno = anno or _oggi_rome().year
        numeri = self._numeri_usati(anno, proforma=True)
        return f"{_PROFORMA_PREFIX}{anno}/{(max(numeri) if numeri else 0) + 1:03d}"

    @staticmethod
    def _year_from_iso(value: Optional[str]) -> int:
        raw = str(value or "").strip()
        if raw:
            try:
                return date.fromisoformat(raw[:10]).year
            except ValueError:
                pass
        return date.today().year

    @staticmethod
    def _document_payload(parcella: Parcella) -> Dict[str, Any]:
        data = parcella.dati_personalizzati if isinstance(parcella.dati_personalizzati, dict) else {}
        document = data.get("document") if isinstance(data, dict) else {}
        return document if isinstance(document, dict) else {}

    @classmethod
    def _is_proforma(cls, parcella: Parcella) -> bool:
        document = cls._document_payload(parcella)
        return str(document.get("documento_operativo") or "").strip().upper() == _PROFORMA_OPERATIVA

    def _converti_proforma_se_fiscale(self, parcella: Parcella, stato: StatoParcella) -> bool:
        """Trasforma la proforma in fattura quando è emessa o pagata.

        Art. 21, comma 2, lett. a-b, D.P.R. 633/1972: la fattura reca la data di
        emissione e il numero progressivo successivo della serie fiscale; il
        servizio si considera effettuato al pagamento (art. 6, terzo comma).
        Il numero e la data della proforma restano come riferimento in
        ``dati_personalizzati.proforma`` (numero_proforma, data_proforma).
        """
        if stato not in {StatoParcella.EMESSA, StatoParcella.PAGATA} or not self._is_proforma(parcella):
            return False
        oggi = _oggi_rome()
        numero_proforma = parcella.numero
        data_proforma = parcella.data_emissione
        numero_fiscale = self._prossimo_numero(oggi.year)
        if parcella.data_scadenza and parcella.data_emissione:
            try:
                giorni = (date.fromisoformat(parcella.data_scadenza[:10]) - date.fromisoformat(parcella.data_emissione[:10])).days
            except ValueError:
                giorni = None
            if giorni is not None and parcella.data_scadenza[:10] < oggi.isoformat():
                parcella.data_scadenza = date.fromordinal(oggi.toordinal() + max(giorni, 0)).isoformat()
        parcella.numero = numero_fiscale
        parcella.data_emissione = oggi.isoformat()
        data = dict(parcella.dati_personalizzati or {})
        document = dict(data.get("document") or {})
        document["documento_operativo"] = "FATTURA"
        document["tipo_documento_label"] = "Fattura"
        document["numero_documento"] = numero_fiscale
        document["data_documento"] = oggi.isoformat()
        document["data_conversione_proforma"] = datetime.now(_ROME_TZ).replace(microsecond=0).isoformat()
        data["document"] = document
        data.setdefault("proforma", {})
        if isinstance(data["proforma"], dict):
            data["proforma"].update(
                {
                    "convertita": True,
                    "convertita_il": document["data_conversione_proforma"],
                    "stato_destinazione": stato.value,
                    "numero_proforma": numero_proforma,
                    "data_proforma": data_proforma,
                }
            )
        parcella.dati_personalizzati = data
        return True

    # ---------------------------------------------------------------- CRUD

    def crea(self,
             id_cliente:      str,
             voci:            List[VoceParcella],
             creato_da:       str = "",
             id_fascicolo:    Optional[str] = None,
             data_emissione:  Optional[str] = None,
             data_scadenza:   Optional[str] = None,
             applica_iva:     bool = True,
             applica_cassa:   bool = True,
             applica_ritenuta: bool = False,
             applica_bollo:   Optional[bool] = None,
             percentuale_spese_generali: float = 0.0,
             note:            str = "",
             origine:         str = "",
             id_preventivo:   Optional[str] = None,
             id_pratica:      str = "",
             area_pratica:    str = "",
             procedura_operativa_codice: str = "",
             tipo_compenso:   str = "",
             tipo_procedimento: str = "",
             valore_controversia: float = 0.0,
             complessita:     str = "",
             log_calcolo:     Optional[str] = None,
             studio_piva:     str = "",
             studio_cf:       str = "",
             studio_indirizzo: str = "",
             studio_iban:     str = "",
             sdi_identificativo: str = "",
             sdi_stato:       str = "",
             sdi_canale:      str = "",
             sdi_data_invio:  str = "",
             sdi_data_esito:  str = "",
             sdi_ricevuta:    str = "",
             sdi_note:        str = "",
             metodo_pagamento: str = "",
             dati_personalizzati: Optional[Dict[str, Any]] = None,
             *,
             prima_del_commit=None) -> Parcella:
        oggi = date.today().isoformat()
        data_emissione_effettiva = data_emissione or oggi
        operational_fields = build_operational_fields(
            procedure_code=procedura_operativa_codice,
            practice_id=id_pratica,
            area_pratica=area_pratica,
            tipo_procedimento=tipo_procedimento,
            oggetto=note or origine,
        )
        dati = dict(dati_personalizzati or {})
        anno_numero = self._year_from_iso(data_emissione_effettiva)
        if _e_proforma(dati):
            # La proforma non consuma la serie fiscale (art. 21 D.P.R. 633/1972).
            numero = self._prossimo_numero_proforma(anno_numero)
            document = dict(dati.get("document") or {})
            document["numero_documento"] = numero
            dati["document"] = document
        else:
            numero = self._prossimo_numero(anno_numero)
        p = Parcella(
            id=str(uuid.uuid4()),
            numero=numero,
            id_cliente=id_cliente,
            id_fascicolo=id_fascicolo,
            data_emissione=data_emissione_effettiva,
            data_scadenza=data_scadenza,
            voci=voci,
            stato=StatoParcella.BOZZA,
            applica_iva=applica_iva,
            applica_cassa=applica_cassa,
            applica_ritenuta=applica_ritenuta,
            applica_bollo=None if applica_bollo is None else bool(applica_bollo),
            percentuale_spese_generali=max(float(percentuale_spese_generali or 0.0), 0.0),
            note=note,
            origine=origine,
            id_preventivo=id_preventivo,
            id_pratica=id_pratica,
            area_pratica=area_pratica,
            procedura_operativa_codice=operational_fields.get("procedura_operativa_codice", ""),
            procedura_operativa_nome=operational_fields.get("procedura_operativa_nome", ""),
            subbranch_operativa_codice=operational_fields.get("subbranch_operativa_codice", ""),
            workflow_operativo_codice=operational_fields.get("workflow_operativo_codice", ""),
            copertura_operativa=operational_fields.get("copertura_operativa", ""),
            canale_operativo=operational_fields.get("canale_operativo", ""),
            registro_operativo=operational_fields.get("registro_operativo", ""),
            tipo_compenso=tipo_compenso,
            tipo_procedimento=tipo_procedimento,
            valore_controversia=valore_controversia,
            complessita=complessita,
            log_calcolo=log_calcolo,
            creato_da=creato_da,
            metodo_pagamento=metodo_pagamento or None,
            studio_piva=studio_piva,
            studio_cf=studio_cf,
            studio_indirizzo=studio_indirizzo,
            studio_iban=studio_iban,
            sdi_identificativo=sdi_identificativo,
            sdi_stato=sdi_stato,
            sdi_canale=sdi_canale,
            sdi_data_invio=sdi_data_invio,
            sdi_data_esito=sdi_data_esito,
            sdi_ricevuta=sdi_ricevuta,
            sdi_note=sdi_note,
            dati_personalizzati=dati,
        )
        self._parcelle[p.id] = p
        try:
            self._salva_parcella(p, prima_del_commit=prima_del_commit)
        except Exception:
            self._parcelle.pop(p.id, None)
            raise
        return p

    def get(self, id_parcella: str) -> Optional[Parcella]:
        return self._parcelle.get(id_parcella)

    def tutte(self) -> List[Parcella]:
        return sorted(self._parcelle.values(), key=lambda p: p.data_emissione, reverse=True)

    def per_cliente(self, id_cliente: str) -> List[Parcella]:
        return [p for p in self.tutte() if p.id_cliente == id_cliente]

    def per_fascicolo(self, id_fascicolo: str) -> List[Parcella]:
        return [p for p in self.tutte() if p.id_fascicolo == id_fascicolo]

    def aggiorna(self, id_parcella: str, *, expected_revision: str | None = None, **kwargs) -> Parcella:
        if self._studio_db is not None and kwargs.get('stato') in {StatoParcella.PAGATA, StatoParcella.BOZZA}:
            from pct.fatturazione_sql_commands import guard_managed_payment
            guard_managed_payment(self._studio_db, id_parcella, target=kwargs['stato'])
            expected_revision = expected_revision or parcella_revision(self._parcelle[id_parcella])
        p = self._parcelle[id_parcella]
        if expected_revision is not None:
            if self._studio_db is None:
                raise ValueError('Il salvataggio concorrente richiede il repository SQL dello studio.')
            p = Parcella.from_dict(p.to_dict())
        for k, v in kwargs.items():
            if hasattr(p, k):
                setattr(p, k, v)
        self._salva_parcella(p, expected_revision=expected_revision)
        self._parcelle[id_parcella] = p
        return p

    def cambia_stato(self, id_parcella: str, stato: StatoParcella,
                     data_pagamento: Optional[str] = None,
                     metodo_pagamento: Optional[str] = None,
                     *, expected_revision: str | None = None):
        cash_balance = None
        if self._studio_db is not None:
            expected_revision = expected_revision or parcella_revision(self._parcelle[id_parcella])
            if stato == StatoParcella.EMESSA:
                from pct.parcella_incassi_views import balances_for_invoices
                cash_balance = balances_for_invoices(self._studio_db, {id_parcella: self._parcelle[id_parcella]}).get(id_parcella)
        if self._studio_db is not None and stato in {StatoParcella.PAGATA, StatoParcella.BOZZA}:
            from pct.fatturazione_sql_commands import guard_managed_payment
            guard_managed_payment(self._studio_db, id_parcella, target=stato)
            expected_revision = expected_revision or parcella_revision(self._parcelle[id_parcella])
        p = self._parcelle[id_parcella]
        if expected_revision is not None:
            p = Parcella.from_dict(p.to_dict())
        p.stato = stato
        if stato == StatoParcella.PAGATA:
            p.data_pagamento = data_pagamento or date.today().isoformat()
            if metodo_pagamento:
                p.metodo_pagamento = metodo_pagamento
        self._converti_proforma_se_fiscale(p, stato)
        if cash_balance and cash_balance['status'] == 'PAID':
            p.stato = StatoParcella.PAGATA
        self._salva_parcella(p, expected_revision=expected_revision)
        self._parcelle[id_parcella] = p

    def elimina(self, id_parcella: str):
        if id_parcella in self._parcelle:
            if self._studio_db is not None:
                from pct.fatturazione_sql_commands import delete_draft
                delete_draft(self._studio_db, id_parcella, parcella_revision(self._parcelle[id_parcella]))
                del self._parcelle[id_parcella]
                return
            del self._parcelle[id_parcella]
            self._salva()

    def saldo_cliente(self, id_cliente: str) -> Dict[str, float]:
        from pct.parcella_incassi_views import balances_for_invoices, balance_amount
        parcelle = self.per_cliente(id_cliente)
        balances = balances_for_invoices(self._studio_db, {p.id: p for p in parcelle})
        fatturato = round(
            sum(
                parcella.totale
                for parcella in parcelle
                if parcella.stato not in {StatoParcella.BOZZA, StatoParcella.ANNULLATA}
            ),
            2,
        )
        incassato = round(
            sum(balance_amount(p, balances, 'paid_cents', p.totale if p.stato == StatoParcella.PAGATA else 0) for p in parcelle),
            2,
        )
        insoluto = round(
            sum(
                balance_amount(parcella, balances, 'residual_cents', parcella.totale)
                for parcella in parcelle
                if parcella.stato in {StatoParcella.EMESSA, StatoParcella.SCADUTA}
            ),
            2,
        )
        return {
            "fatturato": fatturato,
            "incassato": incassato,
            "insoluto": insoluto,
            "saldo_aperto": round(fatturato - incassato, 2),
        }

    # ---------------------------------------------------------------- Statistiche

    def incassi_periodo(self, dal: str, al: str) -> Dict[str, Any]:
        from pct.parcella_incassi_period import period_totals
        return period_totals(self._studio_db, self._parcelle, dal, al)

    def crediti_aperti(self) -> Dict[str, Any]:
        """Le parcelle emesse e non ancora pagate, di qualsiasi anno: l'unico «da incassare».

        Le bozze non sono crediti (la parcella non è stata emessa) e le annullate
        non sono più dovute. Una parcella del 2025 non pagata resta da incassare
        anche nel 2026: il credito non si azzera con il cambio d'anno.
        """
        from pct.parcella_incassi_views import balances_for_invoices, balance_amount
        in_scadenza = [p for p in self._parcelle.values() if p.stato == StatoParcella.EMESSA]
        scadute = [p for p in self._parcelle.values() if p.stato == StatoParcella.SCADUTA]
        balances = balances_for_invoices(self._studio_db, {p.id: p for p in in_scadenza + scadute})
        def residual(p):
            return balance_amount(p, balances, 'residual_cents', p.netto_a_pagare)
        return {
            "importo": round(sum(residual(p) for p in in_scadenza + scadute), 2),
            "parcelle": len(in_scadenza) + len(scadute),
            "non_scaduto": round(sum(residual(p) for p in in_scadenza), 2),
            "parcelle_non_scadute": len(in_scadenza),
            "scaduto": round(sum(residual(p) for p in scadute), 2),
            "parcelle_scadute": len(scadute),
        }

    def statistiche(self, anno: Optional[int] = None) -> Dict[str, Any]:
        from pct.parcella_incassi_views import balances_for_invoices, balance_amount, receipts_in_period
        anno = anno or date.today().year
        parcelle_anno = [p for p in self._parcelle.values()
                         if p.data_emissione.startswith(str(anno))]
        emesse   = [p for p in parcelle_anno if p.stato != StatoParcella.BOZZA and p.stato != StatoParcella.ANNULLATA]
        pagate   = [p for p in emesse if p.stato == StatoParcella.PAGATA]
        scadute  = [p for p in emesse if p.stato == StatoParcella.SCADUTA]
        in_attesa = [p for p in emesse if p.stato == StatoParcella.EMESSA]
        balances = balances_for_invoices(self._studio_db, self._parcelle)
        received = receipts_in_period(self._parcelle, balances, f'{anno:04d}-01-01', f'{anno + 1:04d}-01-01')
        return {
            "anno":              anno,
            "totale_emesse":     len(emesse),
            "totale_pagate":     len(pagate),
            "totale_scadute":    len(scadute),
            "totale_in_attesa":  len(in_attesa),
            "fatturato_lordo":   round(sum(p.totale for p in emesse), 2),
            "incassato":         received['importo'],
            "da_incassare":      round(sum(balance_amount(p, balances, 'residual_cents', p.totale) for p in in_attesa), 2),
            "scaduto":           round(sum(balance_amount(p, balances, 'residual_cents', p.totale) for p in scadute), 2),
        }

    def aggiorna_scadute(self) -> int:
        """Marca come SCADUTA le parcelle EMESSE con data_scadenza passata."""
        oggi = date.today().isoformat()
        aggiornate = 0
        for cached in list(self._parcelle.values()):
            p = cached
            if p.stato == StatoParcella.EMESSA and p.data_scadenza and p.data_scadenza < oggi:
                if self._studio_db is not None:
                    revision = parcella_revision(p)
                    p = Parcella.from_dict(p.to_dict())
                    p.stato = StatoParcella.SCADUTA
                    self._salva_parcella(p, expected_revision=revision)
                    self._parcelle[p.id] = p
                    aggiornate += 1
                    continue
                p.stato = StatoParcella.SCADUTA
                aggiornate += 1
        if aggiornate and self._studio_db is None:
            self._salva()
        return aggiornate
