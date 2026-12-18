"""Fixture condivisa: prove PEC sintetiche in SQL nativo, nessuna API sostituita.

La CA è soltanto di prova; la lettura della relata è il contratto sintetico già
usato dai test del verificatore. Non è una prova di fiducia PKI in produzione.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path
from types import SimpleNamespace


def crea_utente_qualificazione(app, *, username, permessi=None):
    """Scrive nell'owner nativo usato dal login, anche dopo la prima richiesta.

    Il solo archivio JSON non aggiorna la tabella utenti già inizializzata
    dall'autenticazione: il secondo profilo deve esistere nello stesso SQL.
    """
    from pct.auth import RuoloUtente, TUTTI_PERMESSI

    with app.test_request_context("/__fixture/utenti", method="POST"):
        manager = app.extensions["core_runtime"]["get_utenti"]()
        return manager.crea(
            username=username, password="Operatore123!",
            ruolo=RuoloUtente.AMMINISTRATORE if permessi is None else RuoloUtente.SEGRETERIA,
            permessi_extra=list(permessi or []),
            permessi_negati=[] if permessi is None else [
                key for _, key, _ in TUTTI_PERMESSI if key not in permessi
            ],
            must_change_password=False,
        )


def seed_qualification_case(app, root, *, label, actor, registry=None, shipment=None):
    from flask import g
    from pct.clienti import TipoCliente
    from pct.decorrenze_notifica import CAMPO
    from pct.fascicoli import Documento, TipoDocumento, TipoFascicolo
    from pct.registro_letture import Oggetto
    from pct.ricevute_pec_gestore import verifica_ricevuta_gestore
    from tests.pec_ricevute_ca_di_prova import STUDIO
    from tests.test_notifiche_pec_storiche_registro import (
        A, SENTENZA, _lettore, spedizione,
    )
    from tools.prepare_historic_notification_schema import prepare_historic_notification_schema
    from web.helpers import get_clienti, get_fascicoli
    from web.services import notifiche_pec_storiche_runtime as historic
    from web.services.notification_presidia_runtime import _tenant_id
    from web.services.registro_letture_runtime import registro_corrente, tenant_corrente
    from web.services.storage_runtime import get_request_studio_db

    shipment = shipment or spedizione.__wrapped__()
    bodies = {"INV": shipment.invio, "SEN": SENTENZA, **shipment.ricevute}
    opened, checked = Counter(), Counter()
    with app.test_request_context("/__fixture/decorrenze", method="POST"):
        g.utente_corrente = actor
        owner = app.extensions["core_runtime"]["get_config_studio"]()
        owner.aggiorna_sezione("pec", {"indirizzo": STUDIO})
        mailbox = Path(app.config["EMAIL_CASELLA_DB"])
        mailbox.parent.mkdir(parents=True, exist_ok=True)
        if not mailbox.exists():
            mailbox.write_text("{}", encoding="utf-8")
        core = get_request_studio_db(app.config["FASCICOLI_DB"])
        prepare_historic_notification_schema(core, Path(root) / "backup" / "decorrenze")
        registry = registry or registro_corrente()
        tenant, historic_tenant = tenant_corrente(), _tenant_id()
        clients, cases = get_clienti(), get_fascicoli()
        client = clients.nuovo(TipoCliente.PERSONA_FISICA, nome="Cliente", cognome="Decorrenza " + label)
        case = cases.nuovo("Decorrenza sintetica " + label, TipoFascicolo.CIVILE, id_cliente=client.id)
        documents, paths = [], []
        for ident, body in bodies.items():
            relative = f"{case.id}/{ident}.{'pdf' if ident == 'SEN' else 'eml'}"
            path = Path(app.config["FASCICOLI_DOCS"]) / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            paths.append(path.resolve())
            documents.append(Documento(
                id=ident, nome="Sentenza.PDF" if ident == "SEN" else ident + ".eml",
                tipo=TipoDocumento.ALTRO, percorso=relative, dimensione_bytes=len(body),
                hash_sha256=hashlib.sha256(body).hexdigest(),
            ))
        cases.aggiorna(case.id, documenti=documents)
        case = cases.get(case.id)
        inventory = [
            Oggetto("documento", d.id, nome=d.nome, sha256=d.hash_sha256, dimensione=d.dimensione_bytes)
            for d in case.documenti
        ]
        registry.registra_inventario(tenant, case.id, inventory)

        def read(_case, document):
            opened[document.id] += 1
            return bodies[document.id]

        def verify(raw, **kwargs):
            checked[kwargs["riferimento"]] += 1
            return verifica_ricevuta_gestore(
                raw, fiducia=shipment.p.fiducia, revoche=shipment.p.revoche(), **kwargs)

        proof = historic.esamina_fascicolo(
            case, conn=core.conn, tenant=historic_tenant, tenant_letture=tenant,
            casella=STUDIO, registro=registry, indice=historic.IndiceCasella(),
            leggi_bytes=read, verifica=verify, lettore_relata=_lettore())
        assert proof["provate"] == 1, proof
        facts = registry.fatti(tenant, case.id, campo=CAMPO, verifiche=None)
        selected = next(f for f in facts if f.prove[0]["destinatario_pec"] == A)
        assert all(not any(p.get("codice") == "decisione_avvocato" for p in f.prove) for f in facts)
        opened.clear()
        checked.clear()
        return SimpleNamespace(
            app=app, fid=case.id, client_id=client.id, tenant=tenant,
            historic_tenant=historic_tenant, registry=registry, selected=selected,
            files=paths, inventory=inventory, opened=opened, checked=checked,
            actor=actor, recipient=A,
        )


def browser_qualification_seed(app, root):
    """Tre fascicoli indipendenti: ciascun viewport esegue una decisione reale."""
    from tests.test_notifiche_pec_storiche_registro import spedizione

    actor = crea_utente_qualificazione(app, username="avvocato-decorrenze")
    shipment = spedizione.__wrapped__()
    cases = {}
    for label in ("desktop", "tablet", "mobile"):
        seeded = seed_qualification_case(app, root, label=label, actor=actor, shipment=shipment)
        cases[label] = {"id": seeded.fid, "fatto_id": seeded.selected.id,
                        "destinatario_pec": seeded.recipient, "atto_id": "SEN"}
    return {"user": actor.username, "password": "Operatore123!", "cases": cases}
