"""Import nel fascicolo degli elenchi esportati dal PDP (procedimenti autorizzati, depositi, udienze).

Il PDP non espone un servizio per i gestionali: l'avvocato esporta l'elenco
con il tasto «Esporta» e lo carica qui. Si importano solo le righe che
appartengono a questo fascicolo (stesso numero/anno di registro); le altre
si contano e si ignorano. Le udienze future entrano in agenda.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from flask import current_app

from pct.deposito_documenti import ClassificazioneDepositoAggiornata, revisione_deposito
from pct.penale_pdp import catalogo, stati
from pct.penale_pdp.sede import sede_pdp
from pct.penale_pdp.export_pdp import leggi_export
from web.services import penale_pdp_contesto as contesto
from web.services.penale_pdp_depositi import dopo_cambio_stato

ROMA = ZoneInfo("Europe/Rome")


def _registri_associazione(fascicolo: Any, registri: list[dict[str, Any]]) -> dict[tuple[str, str], list[tuple[str, str]]]:
    attesi: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for r in registri:
        chiave = (str(r["register_number"]).lstrip("0"), str(r["register_year"]))
        attesi.setdefault(chiave, []).append((r["office_code"], r["office_name"]))
    if fascicolo.numero_rg and fascicolo.anno_rg:
        chiave = (str(fascicolo.numero_rg).lstrip("0"), str(fascicolo.anno_rg))
        attesi.setdefault(chiave, [(contesto.ufficio_da_nome(fascicolo.tribunale), fascicolo.tribunale)])
    return attesi


def _uffici_registro(riga: dict[str, Any], attesi: dict[tuple[str, str], list[tuple[str, str]]]) -> list[str]:
    return [nome for p in (riga.get("protocolli") or [])
            for codice, nome in attesi.get((p["numero"].lstrip("0"), p["anno"]), [])
            if not p["ufficio"] or not codice or p["ufficio"] == codice]


def _ufficio_compatibile(ufficio: str, nomi: list[str], uffici: list[dict[str, Any]]) -> bool:
    if not ufficio:
        return False
    if ufficio.strip().casefold() in {nome.strip().casefold() for nome in nomi if nome}:
        return True
    circondario = sede_pdp(ufficio, uffici)["circondario"]
    attesi = {sede_pdp(nome, uffici)["circondario"] for nome in nomi if nome} - {""}
    return bool(circondario and circondario in attesi)


def revisione_contesto_export(fid: str, fascicolo: Any, caso: dict[str, Any]) -> str:
    return revisione_deposito(fid, {
        "caso": [caso["id"], caso["office_name"], caso["register_number"], caso["register_year"]],
        "fascicolo": [fascicolo.tribunale, fascicolo.numero_rg, fascicolo.anno_rg],
    })


def _udienza_in_agenda(fascicolo: Any, udienza: dict[str, Any]) -> str:
    quando = udienza["quando"]
    ora_certa = "T" in quando
    if not ora_certa:
        quando += "T09:00"
    inizio = datetime.fromisoformat(quando).replace(tzinfo=ROMA)
    if inizio < datetime.now(ROMA):
        return ""
    from pct.agenda import TipoAppuntamento

    agenda = current_app.extensions["core_runtime"]["get_agenda"]()
    from pct.agenda_eventi_equivalenti import ORA_DA_CONFERMARE, riunisci_fonte, udienza_equivalente

    procedimento = f"{fascicolo.numero_rg}/{fascicolo.anno_rg}" if fascicolo.numero_rg else ""
    equivalente = udienza_equivalente(agenda.tutti(), id_fascicolo=str(getattr(fascicolo, "id", "") or ""),
                                      procedimento=procedimento, data_ora=quando, ora_certa=ora_certa)
    if equivalente is not None:
        return str(getattr(riunisci_fonte(agenda, equivalente, fonte="storico udienze del PDP", data_ora=quando,
                                          ora_certa=ora_certa), "id", "") or "")
    luogo = " · ".join(filter(None, (udienza.get("luogo"), f"aula {udienza['aula']}" if udienza.get("aula") else "")))
    appuntamento = agenda.aggiungi(
        f"Udienza penale – {fascicolo.titolo}", TipoAppuntamento.UDIENZA, quando, luogo=luogo, allow_overlap=True,
        procedimento=f"{fascicolo.numero_rg}/{fascicolo.anno_rg}" if fascicolo.numero_rg else "",
        tribunale=fascicolo.tribunale, cliente=fascicolo.nome_cliente, id_cliente=fascicolo.id_cliente,
        id_fascicolo=str(getattr(fascicolo, "id", "") or ""),
        note=(f"Dallo storico udienze del PDP. {udienza.get('causale') or ''}".strip()
              + ("" if ora_certa else f"\n{ORA_DA_CONFERMARE}")),
    )
    return str(getattr(appuntamento, "id", "") or "")


def importa(fid: str, contenuto: bytes, *, anteprima: bool = True, contesto_atteso: str | None = None,
            revisione_attesa: str | None = None, tipo_atteso: str = "", storico_confermato: bool = False) -> dict[str, Any]:
    fascicolo = contesto.fascicolo_penale(fid)
    guidato = contesto_atteso is not None
    caso = contesto.caso(fid, crea=not guidato)
    if caso is None:
        raise LookupError("Procedimento PDP non presente.")
    revisione_contesto = revisione_contesto_export(fid, fascicolo, caso)
    if guidato and revisione_contesto != contesto_atteso:
        raise ClassificazioneDepositoAggiornata("Il procedimento PDP è cambiato. Riapri la proposta.")
    arch = contesto.archivio()
    letto = leggi_export(contenuto)
    tipo, righe = letto["tipo"], letto["righe"]
    if tipo_atteso and tipo != tipo_atteso:
        raise ValueError("Il file caricato contiene un tipo di export diverso da quello richiesto.")
    registri = arch.registri(caso["id"])
    depositi = arch.depositi(caso["id"]) if guidato else []
    attesi = _registri_associazione(fascicolo, registri)
    nomi_uffici = [fascicolo.tribunale, caso["office_name"], *(r["office_name"] for r in registri)]
    from pct.uffici_giudiziari import get_gestore

    uffici = get_gestore().carica()
    invii_noti = {d["sending_id"] for d in depositi if d["sending_id"]}
    pertinenti = []
    per_ufficio = 0
    senza_ufficio = 0
    for riga in righe:
        sedi_registro = _uffici_registro(riga, attesi)
        if tipo != "udienze" and not sedi_registro:
            continue
        if riga.get("ufficio"):
            if not _ufficio_compatibile(riga["ufficio"], sedi_registro or nomi_uffici, uffici):
                per_ufficio += 1
                continue
        elif guidato and tipo != "udienze" and riga.get("identificativo") not in invii_noti:
            senza_ufficio += 1
            continue
        pertinenti.append(riga)
    esito: dict[str, Any] = {"tipo": tipo, "totale": len(righe), "pertinenti": len(pertinenti), "ignorate": len(righe) - len(pertinenti),
                             "ufficioDiscordante": per_ufficio, "ufficioNonVerificato": senza_ufficio,
                             "confermaStorico": guidato and tipo == "udienze" and any(not r.get("ufficio") for r in pertinenti),
                             "anteprima": pertinenti[:20], "importati": 0, "aggiornati": 0, "inAgenda": 0}
    if guidato:
        revisione = revisione_deposito(fid, {
            "contesto": revisione_contesto, "file": hashlib.sha256(contenuto).hexdigest(),
            "registri": registri, "depositi": depositi, "udienze": arch.udienze(caso["id"]) if tipo == "udienze" else [],
            "righe": pertinenti,
        })
        if not anteprima and revisione_attesa != revisione:
            raise ClassificazioneDepositoAggiornata("Il file o il procedimento è cambiato. Ricalcola l’anteprima.")
        if not anteprima and esito["confermaStorico"] and not storico_confermato:
            raise ValueError("Conferma che lo storico udienze appartiene al procedimento.")
        esito["revisione"] = revisione
    if anteprima or not pertinenti:
        return esito
    if tipo == "procedimenti":
        for riga in pertinenti:
            for protocollo in riga["protocolli"]:
                if protocollo["ufficio"]:
                    arch.salva_registro(caso["id"], office_code=protocollo["ufficio"], office_name=riga.get("ufficio") or "",
                                        register_type=protocollo["registro"] or "N", register_number=protocollo["numero"],
                                        register_year=protocollo["anno"], magistrate=riga.get("magistrato") or "",
                                        corrente=protocollo is riga["protocolli"][-1], source="export_pdp")
                    esito["importati"] += 1
        contesto.aggiorna_procedimento(fid, {"autorizzato": True, "fonte": "Elenco procedimenti autorizzati del PDP"})
    elif tipo == "depositi":
        for riga in pertinenti:
            identificativo = riga.get("identificativo") or ""
            protocollo = (riga.get("protocolli") or [{}])[0]
            voce = catalogo.per_nome(riga.get("tipoAtto") or "")
            campi = {"status": riga.get("stato") or "INVIATO", "sent_at": riga.get("dataInvio") or "",
                     "arrived_at": riga.get("dataArrivo") or ""}
            esistente = arch.per_identificativo(caso["id"], identificativo) if identificativo else None
            if esistente:
                aggiornato = arch.aggiorna_deposito(caso["id"], esistente["id"], **campi)
                esito["aggiornati"] += 1
                dopo_cambio_stato(fid, aggiornato)
                continue
            nuovo = arch.crea_deposito(
                caso["id"], source="export_pdp", act_name=voce.codice if voce else (riga.get("tipoAtto") or "Atto"),
                is_main_act=int(bool(voce and voce.principale)), office_code=protocollo.get("ufficio") or "",
                office_name=riga.get("ufficio") or "", register_label=riga.get("registroLetto") or "",
                subjects_json=[{"nome": riga.get("soggetti") or "", "ruolo": ""}], sending_id=identificativo, **campi,
            )
            dopo_cambio_stato(fid, nuovo)
            esito["importati"] += 1
    else:
        for riga in pertinenti:
            udienza, nuova = arch.registra_udienza(caso["id"], starts_at=riga["quando"], office_type=riga.get("tipoUfficio") or "",
                                                   room=riga.get("aula") or "", place=riga.get("luogo") or "", reason=riga.get("causale") or "")
            if not nuova:
                continue
            esito["importati"] += 1
            agenda_id = _udienza_in_agenda(fascicolo, riga)
            if agenda_id:
                arch.collega_agenda(udienza["id"], agenda_id)
                esito["inAgenda"] += 1
    esito["statiLetti"] = sorted({stati.etichetta(r.get("stato") or "") for r in pertinenti if r.get("stato")})
    return esito


__all__ = ["importa"]
