"""Date PEC derivate da prove SQL: istanti osservati e perfezionamento restano distinti."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from pct.registro_letture import Fatto
from pct.registro_letture.controller_modello import FonteSuperata
from pct.registro_letture.modello import impronta_oggetto
from pct.registro_notifiche_storiche import impronta_fonti
from pct.ricevute_pec_gestore import VERSIONE

ORIGINE = "ricevute_pec_gestore"
CAMPO_PERFEZIONAMENTO = "perfezionamento_notifica_pec_gestore"
_CAMPI = {
    "accettazione": "accettazione_pec_gestore",
    "avvenuta-consegna": "consegna_pec_gestore",
    "non-accettazione": "non_accettazione_pec_gestore",
    "errore-consegna": "mancata_consegna_pec_gestore",
    "preavviso-errore-consegna": "preavviso_consegna_pec_gestore",
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _contesto(msgid, destinatario, atto=""):
    chiave = hashlib.sha256(_json([msgid, destinatario, atto]).encode()).hexdigest()
    return f"{chiave} | {destinatario} | {msgid}"[:300]


def _salva(registro, tenant, fid, oggetto, campo, fatti):
    """Nessuna riscrittura dei fatti invariati; le decisioni manuali restano al repository."""
    with registro.connection() as conn:
        righe = conn.execute(
            "SELECT chiave,sha256,valore,valore_letto,origine,verifica,prove_json,risolta_da "
            "FROM letture_fatti WHERE tenant_id=? AND fascicolo_id=? AND tipo=? AND oggetto_id=? "
            "AND motore='pec' AND campo=?",
            (tenant, fid, oggetto.tipo, oggetto.oggetto_id, campo)).fetchall()
    desiderati = {f.chiave: f for f in fatti}
    correnti = {r["chiave"]: r for r in righe}
    uguali = True
    for chiave, riga in correnti.items():
        if riga["risolta_da"] or riga["verifica"] in {"corretta", "ignorata"}:
            continue
        fatto = desiderati.get(chiave)
        if (fatto is None or riga["sha256"] != oggetto.impronta
                or any(str(riga[c]) != str(getattr(fatto, c)) for c in ("valore", "valore_letto", "origine", "verifica"))
                or _json(json.loads(riga["prove_json"] or "[]")) != _json(fatto.prove)):
            uguali = False
            break
    if uguali and set(desiderati) <= set(correnti):
        return
    registro.registra_fatti(tenant, fid, oggetto, "pec", fatti, versione=VERSIONE, campo=campo)


def registra_date_ricevuta(registro, tenant, fid, oggetto, voce):
    """Solo dati certificati del singolo file, dentro la sua pubblicazione controllata."""
    per_campo = {campo: [] for campo in _CAMPI.values()}
    campo = _CAMPI.get(voce.get("tipo"))
    if voce.get("verificata") and campo:
        istante = datetime.fromisoformat(voce["data"])
        if istante.tzinfo is None:
            raise ValueError("Istante della ricevuta privo di fuso orario.")
        destinatari = [voce["consegna"]] if voce.get("consegna") else voce.get("destinatari") or []
        for destinatario in sorted(set(destinatari)):
            prova = {
                "codice": "ricevuta_gestore_verificata", "esito": "verificata",
                "tipo_ricevuta": voce["tipo"], "esito_positivo": bool(voce.get("esito_positivo")),
                "istante_osservato": voce["data"], "message_id": voce["msgid"],
                "ricevuta_message_id": voce.get("ricevuta_message_id") or "",
                "identificativo": voce.get("identificativo") or "", "destinatario_pec": destinatario,
                "mittenti_pec": voce.get("mittenti") or [], "riferimento": voce["riferimento"],
                "sha256_ricevuta": voce["impronta"], "verifica_crittografica": True,
            }
            per_campo[campo].append(Fatto(
                categoria="data", campo=campo, valore=istante.astimezone(ZoneInfo("Europe/Rome")).date().isoformat(),
                valore_letto=voce["data"], etichetta=campo.replace("_", " "),
                contesto=_contesto(voce["msgid"], destinatario), origine=ORIGINE,
                confidenza=1, verifica="verificata", prove=[prova]))
    for campo, fatti in per_campo.items():
        _salva(registro, tenant, fid, oggetto, campo, fatti)


def verifica_inventario(registro, conn, tenant, fid, oggetti):
    """Blocca le fonti nello stesso ordine dell'inventario prima di pubblicare le derivazioni."""
    lock = " FOR UPDATE" if registro.backend_kind == "postgres" else ""
    righe = conn.execute(
        "SELECT tipo,oggetto_id,sha256,sha256_archivio,dimensione,presente FROM letture_oggetti "
        "WHERE tenant_id=? AND fascicolo_id=?" + lock, (tenant, fid)).fetchall()
    correnti = {(r["tipo"], r["oggetto_id"]): impronta_oggetto(dict(r)) for r in righe if r["presente"]}
    attese = {(o.tipo, o.oggetto_id): o.impronta for o in oggetti if o.presente}
    if correnti != attese:
        raise FonteSuperata("Inventario cambiato prima della pubblicazione delle date PEC.")


def registra_perfezionamenti(registro, tenant, fid, per_fonte, spedizioni, fonti, casella):
    """Proiezione da SQL: nessun originale; il chiamante tiene bloccato l'inventario.

    Campo distinto da 'notifica': un consumatore deve ricontrollare le dipendenze
    comuni prima di usare il giorno giuridico. Una sola RDAC non basta.
    """
    gruppi = {(o.tipo, o.oggetto_id): (o, []) for o in per_fonte.values()}
    impronta = impronta_fonti(fonti, casella)
    for spedizione in spedizioni:
        for consegna in spedizione.consegne:
            oggetto = per_fonte.get(consegna["riferimento"])
            if not oggetto or not consegna.get("prova_completa"):
                continue
            for atto in spedizione.atti:
                prova = {
                    "codice": "notifica_pec_prova_completa", "esito": "verificata",
                    "message_id": spedizione.msgid, "identificativo": spedizione.identificativo,
                    "ricevuta_message_id": consegna.get("ricevuta_message_id") or "",
                    "atto_documento_id": atto["documento_id"], "atto_sha256": atto["sha256"],
                    "destinatario_pec": consegna["destinatario"],
                    "destinatario_codice_fiscale": consegna.get("codice_fiscale") or "",
                    "istante_osservato": consegna["data"], "giorno_efficace": consegna["data_perfezionamento"],
                    "riferimento": consegna["riferimento"], "sha256_ricevuta": consegna["sha256"],
                    "accettazione": spedizione.accettazione, "relata": spedizione.relata,
                    "fonti": dict(fonti), "impronta_fonti": impronta, "casella": casella.strip().casefold(),
                    "prova_completa": True, "verifica_crittografica": True,
                }
                gruppi[(oggetto.tipo, oggetto.oggetto_id)][1].append(Fatto(
                    categoria="data", campo=CAMPO_PERFEZIONAMENTO, valore=consegna["data_perfezionamento"],
                    valore_letto=consegna["data"], etichetta="Perfezionamento notifica PEC per destinatario",
                    contesto=_contesto(spedizione.msgid, consegna["destinatario"], atto["documento_id"]),
                    origine=ORIGINE, confidenza=1, verifica="verificata", prove=[prova]))
    for oggetto, fatti in gruppi.values():
        _salva(registro, tenant, fid, oggetto, CAMPO_PERFEZIONAMENTO, fatti)
