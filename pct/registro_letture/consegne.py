"""Le consegne ai presìdi: l'archivio tiene il conto di che cosa ha già dato.

La catena è a due gambe. La prima: i due motori leggono e scrivono i fatti
nell'archivio, l'archivio conferma, i motori si fermano. La seconda, qui: per
ogni fatto l'archivio sa **a quali presìdi serve** e glielo consegna una volta
sola. Il presidio lo scrive nel proprio registro — una scadenza nello
scadenziario, un appuntamento in agenda, un importo nei pagamenti, una prova
nel presidio notifiche — e **conferma**, indicando il riferimento della riga
che ha creato. Da quel momento l'archivio non ripropone più quel fatto a quel
presidio: niente doppioni, e tutto si ferma.

Se il presidio valuta il fatto e non lo usa, lo dichiara `non_pertinente`: non
torna più. Se non riesce a scriverlo, lo dichiara `rifiutato` con il motivo:
resta visibile e si riprova. In nessun caso un fatto esce dalla catena in
silenzio.

Base normativa della tracciabilità: art. 3 D.M. 44/2011 e art. 20 CAD.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

STATI_CONSEGNA = ("da_consegnare", "consegnato", "non_pertinente", "rifiutato")
COLONNE_CONSEGNE = (
    "id", "tenant_id", "fascicolo_id", "fatto_id", "presidio", "stato",
    "riferimento", "motivo", "versione_presidio", "consegnato_il", "aggiornato_il",
)


@dataclass(slots=True)
class Consegna:
    """Che cosa l'archivio ha dato a un presidio, e che cosa il presidio ne ha fatto."""

    id: str
    fatto_id: str
    presidio: str
    stato: str
    riferimento: str = ""
    motivo: str = ""
    versione_presidio: str = ""
    consegnato_il: str = ""
    aggiornato_il: str = ""
    impronta_fatto: str = ""

    @property
    def chiusa(self) -> bool:
        """Se il presidio ha già deciso: non va riproposta."""
        return self.stato in {"consegnato", "non_pertinente"}

    def to_dict(self) -> dict[str, Any]:
        dati = asdict(self)
        dati["chiusa"] = self.chiusa
        return dati


class ConsegneMixin:
    """Le consegne dei fatti ai presìdi, dentro il registro delle letture."""

    def _consegne_riga(self, riga: dict[str, Any]) -> Consegna:
        return Consegna(
            id=str(riga.get("id") or ""), fatto_id=str(riga.get("fatto_id") or ""),
            presidio=str(riga.get("presidio") or ""), stato=str(riga.get("stato") or ""),
            riferimento=str(riga.get("riferimento") or ""), motivo=str(riga.get("motivo") or ""),
            versione_presidio=str(riga.get("versione_presidio") or ""),
            consegnato_il=str(riga.get("consegnato_il") or ""), aggiornato_il=str(riga.get("aggiornato_il") or ""),
            impronta_fatto=str(riga.get("impronta_fatto") or ""),
        )

    def consegne(self, tenant_id: str, fascicolo_id: str, *, presidio: str = "") -> list[Consegna]:
        """Le consegne registrate per il fascicolo, eventualmente di un solo presidio."""
        from .repository import _testo

        righe = self._seleziona_consegne(_testo(tenant_id), _testo(fascicolo_id))
        consegne = [self._consegne_riga(riga) for riga in righe]
        presidio = _testo(presidio)
        return [voce for voce in consegne if not presidio or voce.presidio == presidio]

    def da_consegnare(self, tenant_id: str, fascicolo_id: str, presidio: str, fatti: Iterable[Any]) -> list[Any]:
        """I fatti che questo presidio non ha ancora preso in carico.

        Un fatto già consegnato o dichiarato non pertinente non torna. Un fatto
        rifiutato torna, perché il presidio deve poterci riprovare.
        """
        from .consegne_prenotazioni import impronta_fatto

        chiuse = {voce.fatto_id: voce for voce in self.consegne(tenant_id, fascicolo_id, presidio=presidio) if voce.chiusa}
        return [
            fatto for fatto in fatti if str(getattr(fatto, "id", "") or "")
            and (str(fatto.id) not in chiuse or (
                not chiuse[str(fatto.id)].impronta_fatto
                or chiuse[str(fatto.id)].impronta_fatto != impronta_fatto(fatto)
            ))
        ]

    def segna_consegna(
        self, tenant_id: str, fascicolo_id: str, fatto_id: str, presidio: str, *,
        stato: str = "consegnato", riferimento: str = "", motivo: str = "", versione_presidio: str = "",
        fatto: Any = None,
    ) -> Consegna:
        """Conferma atomica e circoscritta; una ripetizione identica non riscrive la ricevuta."""
        from .repository import RegistroLettureError, _nuovo_id, _testo
        from .consegne_prenotazioni import impronta_fatto, verifica_ambito_attivo

        if stato not in STATI_CONSEGNA:
            raise RegistroLettureError("Stato di consegna non valido.")
        tenant, fascicolo = _testo(tenant_id), _testo(fascicolo_id)
        fatto_id, nome = _testo(fatto_id), _testo(presidio)
        if not all((tenant, fascicolo, fatto_id, nome)):
            raise RegistroLettureError("Consegna senza ambito, fatto o presidio.")
        if fatto is not None and (fatto.id != fatto_id or fatto.fascicolo_id != fascicolo):
            raise RegistroLettureError("Il fatto non appartiene alla consegna.")
        adesso = self._adesso()
        valori = {
            "stato": stato, "riferimento": _testo(riferimento)[:300], "motivo": _testo(motivo)[:300],
            "versione_presidio": _testo(versione_presidio)[:120],
            "consegnato_il": adesso if stato == "consegnato" else "", "aggiornato_il": adesso,
        }
        fingerprint = impronta_fatto(fatto) if fatto is not None else ""
        with self.transazione_pubblicazione() as conn:
            self.verifica_evento_corrente(conn, tenant_id=tenant, fascicolo_id=fascicolo)
            verifica_ambito_attivo(self, conn, tenant, fascicolo, nome)
            row = conn.execute(
                "INSERT INTO letture_consegne "
                "(id,tenant_id,fascicolo_id,fatto_id,presidio,stato,riferimento,motivo,versione_presidio,consegnato_il,aggiornato_il) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant_id,fatto_id,presidio) DO UPDATE SET "
                "stato=excluded.stato,riferimento=excluded.riferimento,motivo=excluded.motivo,"
                "versione_presidio=excluded.versione_presidio,"
                "consegnato_il=CASE WHEN letture_consegne.stato='consegnato' AND excluded.stato='consegnato' "
                "AND letture_consegne.riferimento=excluded.riferimento THEN letture_consegne.consegnato_il "
                "ELSE excluded.consegnato_il END,aggiornato_il=excluded.aggiornato_il "
                "WHERE letture_consegne.fascicolo_id=excluded.fascicolo_id AND "
                "(letture_consegne.stato<>excluded.stato OR letture_consegne.riferimento<>excluded.riferimento "
                "OR letture_consegne.motivo<>excluded.motivo OR letture_consegne.versione_presidio<>excluded.versione_presidio) "
                "RETURNING *",
                (_nuovo_id("cns"), tenant, fascicolo, fatto_id, nome, *valori.values()),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT * FROM letture_consegne WHERE tenant_id=? AND fascicolo_id=? AND fatto_id=? AND presidio=?",
                    (tenant, fascicolo, fatto_id, nome),
                ).fetchone()
                if row is None:
                    raise RegistroLettureError("Identità della consegna appartenente a un altro fascicolo.")
            if fingerprint:
                conn.execute(
                    "INSERT INTO letture_consegne_versioni "
                    "(tenant_id,fascicolo_id,fatto_id,presidio,impronta_fatto,aggiornato_il) VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(tenant_id,fascicolo_id,fatto_id,presidio) DO UPDATE SET "
                    "impronta_fatto=excluded.impronta_fatto,aggiornato_il=excluded.aggiornato_il "
                    "WHERE letture_consegne_versioni.impronta_fatto<>excluded.impronta_fatto",
                    (tenant, fascicolo, fatto_id, nome, fingerprint, adesso),
                )
            return self._consegne_riga({**dict(row), "impronta_fatto": fingerprint})

    def _seleziona_consegne(self, tenant: str, fascicolo: str) -> list[dict[str, Any]]:
        from .repository import _riga

        with self.connection() as conn:  # type: ignore[attr-defined]
            righe = conn.execute(
                'SELECT c.*, v.impronta_fatto FROM letture_consegne c LEFT JOIN letture_consegne_versioni v '
                'ON v.tenant_id=c.tenant_id AND v.fascicolo_id=c.fascicolo_id AND v.fatto_id=c.fatto_id AND v.presidio=c.presidio '
                'WHERE c.tenant_id=? AND c.fascicolo_id=? ORDER BY c.aggiornato_il DESC',
                (tenant, fascicolo),
            ).fetchall()
        return [_riga(riga) for riga in righe]

    def riassunto_consegne(self, tenant_id: str, fascicolo_id: str) -> dict[str, dict[str, int]]:
        """Per ogni presidio quante consegne sono chiuse, rifiutate o in attesa."""
        esito: dict[str, dict[str, int]] = {}
        for voce in self.consegne(tenant_id, fascicolo_id):
            riga = esito.setdefault(voce.presidio, {"consegnato": 0, "non_pertinente": 0, "rifiutato": 0, "da_consegnare": 0})
            riga[voce.stato] = riga.get(voce.stato, 0) + 1
        return esito


__all__ = ["COLONNE_CONSEGNE", "Consegna", "ConsegneMixin", "STATI_CONSEGNA"]
