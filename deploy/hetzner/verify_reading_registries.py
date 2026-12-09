"""Riscontro SQL dei registri installati: contatori, nessun originale o motore."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

DIGEST = ("CASE WHEN o.sha256<>'' THEN o.sha256 WHEN o.sha256_archivio<>'' "
          "THEN 'archivio:'||o.sha256_archivio ELSE 'dimensione:'||CAST(o.dimensione AS TEXT) END")
CURRENT = ("r.tenant_id=o.tenant_id AND r.fascicolo_id=o.fascicolo_id AND r.tipo=o.tipo "
           "AND r.oggetto_id=o.oggetto_id AND r.sha256=" + DIGEST)
RECEIPT_STATES = {"letto": "positive", "in_corso": "pendenti", "da_leggere": "pendenti",
                  "errore": "errori", "non_leggibile": "non_leggibili"}


class RegistryProbeError(RuntimeError):
    pass


def _require(condition, code):
    if not condition:
        raise RegistryProbeError(code)


def _empty():
    return {"positive": 0, "pendenti": 0, "errori": 0, "non_leggibili": 0,
            "non_classificate": 0, "mai_richieste": 0}


def _number(conn, query, params=()):
    return int(conn.execute(query, params).fetchone()[0] or 0)


def _object_readers(conn, tenant, readers):
    from pct.registro_letture.lettori import applicabile_lettore, livello_lettore, su_richiesta_lettore, tipi_lettore

    result = {}
    for reader in readers:
        if livello_lettore(reader) != "oggetto":
            continue
        types = tuple(tipi_lettore(reader))
        totals = _empty()
        result[reader] = totals
        if not types:
            continue
        placeholders = ",".join("?" for _ in types)
        where = "o.tenant_id=? AND o.presente=1 AND o.tipo IN (" + placeholders + ")"
        optional = ""
        params = (reader, tenant, *types)
        if su_richiesta_lettore(reader):
            optional = (" AND (r.id IS NOT NULL OR EXISTS(SELECT 1 FROM letture p WHERE "
                        "p.tenant_id=o.tenant_id AND p.fascicolo_id=o.fascicolo_id AND p.tipo=o.tipo "
                        "AND p.oggetto_id=o.oggetto_id AND p.lettore=?) OR EXISTS("
                        "SELECT 1 FROM letture_lavori p WHERE p.tenant_id=o.tenant_id "
                        "AND p.fascicolo_id=o.fascicolo_id AND p.tipo=o.tipo "
                        "AND p.oggetto_id=o.oggetto_id AND p.lettore=?))")
            params += (reader, reader)
        rows = conn.execute(
            "SELECT COALESCE(r.stato,'da_leggere') AS stato,COALESCE(o.origine,'') AS origine,COUNT(*) AS n "
            "FROM letture_oggetti o "
            "LEFT JOIN letture r ON " + CURRENT + " AND r.lettore=? WHERE " + where + optional
            + " GROUP BY COALESCE(r.stato,'da_leggere'),COALESCE(o.origine,'')", params,
        ).fetchall()
        for row in rows:
            if applicabile_lettore(reader, row["origine"]):
                totals[RECEIPT_STATES.get(row["stato"], "non_classificate")] += int(row["n"])
        if optional:
            expected = sum(int(row["n"]) for row in conn.execute(
                "SELECT COALESCE(o.origine,'') AS origine,COUNT(*) AS n FROM letture_oggetti o WHERE "
                + where + " GROUP BY COALESCE(o.origine,'')", (tenant, *types)).fetchall()
                if applicabile_lettore(reader, row["origine"]))
            totals["mai_richieste"] = expected - sum(totals.values())
    return result


def _case_readers(conn, tenant, readers, page_size):
    from pct.registro_letture.lettori import applicabile_lettore, livello_lettore, su_richiesta_lettore, tipi_lettore
    from pct.registro_letture.modello import impronta_inventario

    names = tuple(reader for reader in readers if livello_lettore(reader) == "fascicolo")
    result = {reader: _empty() for reader in names}
    if not names:
        return result
    cursor = ""
    while True:
        ids = [row[0] for row in conn.execute(
            "SELECT DISTINCT fascicolo_id FROM letture_oggetti WHERE tenant_id=? AND presente=1 "
            "AND fascicolo_id>? ORDER BY fascicolo_id LIMIT ?", (tenant, cursor, page_size),
        ).fetchall()]
        if not ids:
            break
        marks = ",".join("?" for _ in ids)
        objects = defaultdict(list)
        # Soltanto identità e impronte; nessun nome file, testo, esito o JSON documentale.
        for row in conn.execute(
            "SELECT fascicolo_id,tipo,oggetto_id,sha256,sha256_archivio,dimensione,presente,origine "
            "FROM letture_oggetti WHERE tenant_id=? AND presente=1 AND fascicolo_id IN (" + marks + ")",
            (tenant, *ids),
        ).fetchall():
            objects[row["fascicolo_id"]].append(dict(row))
        receipts = {(row["fascicolo_id"], row["lettore"]): dict(row) for row in conn.execute(
            "SELECT fascicolo_id,lettore,impronta,stato FROM letture_fascicoli WHERE tenant_id=? "
            "AND fascicolo_id IN (" + marks + ") AND lettore IN (" + ",".join("?" for _ in names) + ")",
            (tenant, *ids, *names),
        ).fetchall()}
        for case in ids:
            all_hash = impronta_inventario(objects[case])
            for reader in names:
                own = [item for item in objects[case] if item["tipo"] in tipi_lettore(reader)
                       and applicabile_lettore(reader, item["origine"])]
                receipt = receipts.get((case, reader))
                counts = result[reader]
                if not receipt and su_richiesta_lettore(reader):
                    counts["mai_richieste"] += len(own)
                elif (receipt and receipt["stato"] == "completa"
                      and receipt["impronta"] in {all_hash, impronta_inventario(own)}):
                    counts["positive"] += len(own)
                else:
                    counts["errori" if receipt and receipt["stato"] == "errore" else "pendenti"] += len(own)
        cursor = ids[-1]
    return result


def _jobs(conn, tenant, readers, now):
    from pct.registro_letture.lettori import applicabile_lettore, tipi_lettore

    by_reader = {reader: {"pending": 0, "running": 0, "completed": 0, "failed": 0,
                         "lease_scadute": 0, "retry_differiti": 0, "non_classificati": 0}
                 for reader in readers}
    unknown, not_applicable = 0, 0
    for row in conn.execute(
        "SELECT r.lettore,r.stato,o.tipo,COALESCE(o.origine,'') AS origine,COUNT(*) AS n,"
        "SUM(CASE WHEN r.stato='running' AND r.lease_until<=? THEN 1 ELSE 0 END) AS expired,"
        "SUM(CASE WHEN r.stato='pending' AND r.disponibile_dal>? THEN 1 ELSE 0 END) AS delayed "
        "FROM letture_lavori r JOIN letture_oggetti o ON " + CURRENT
        + " WHERE o.tenant_id=? AND o.presente=1 GROUP BY r.lettore,r.stato,o.tipo,COALESCE(o.origine,'')",
        (now, now, tenant),
    ).fetchall():
        counts = by_reader.get(row["lettore"])
        if counts is None:
            unknown += int(row["n"])
            continue
        if row["tipo"] not in tipi_lettore(row["lettore"]) or not applicabile_lettore(row["lettore"], row["origine"]):
            not_applicable += int(row["n"])
            continue
        state = row["stato"] if row["stato"] in {"pending", "running", "completed", "failed"} else "non_classificati"
        counts[state] += int(row["n"])
        counts["lease_scadute"] += int(row["expired"] or 0)
        counts["retry_differiti"] += int(row["delayed"] or 0)
    return {"motori": by_reader, "lettore_non_censito": unknown, "non_applicabili": not_applicable}


def _events(conn, tenant, now):
    from pct.registro_letture.event_retry import MAX_ATTEMPTS

    result = {"pending": 0, "running": 0, "idle": 0, "failed": 0,
              "non_classificati": 0, "retry": 0, "retry_differiti": 0,
              "lease_scadute": 0, "pendenti_con_tentativi_esauriti": 0}
    state_sql = "CASE WHEN stato='idle' AND last_error<>'' THEN 'failed' ELSE stato END"
    for row in conn.execute(
        "SELECT " + state_sql + " AS esito,COUNT(*) AS n,"
        "SUM(CASE WHEN stato='pending' AND attempts>0 THEN 1 ELSE 0 END) AS retry,"
        "SUM(CASE WHEN stato='pending' AND available_at>? THEN 1 ELSE 0 END) AS delayed,"
        "SUM(CASE WHEN stato='running' AND lease_until<=? THEN 1 ELSE 0 END) AS expired,"
        "SUM(CASE WHEN stato='pending' AND attempts>=? THEN 1 ELSE 0 END) AS exhausted "
        "FROM letture_eventi WHERE tenant_id=? GROUP BY " + state_sql, (now, now, MAX_ATTEMPTS, tenant),
    ).fetchall():
        state = row["esito"] if row["esito"] in {"pending", "running", "idle", "failed"} else "non_classificati"
        result[state] += int(row["n"])
        result["retry"] += int(row["retry"] or 0)
        result["retry_differiti"] += int(row["delayed"] or 0)
        result["lease_scadute"] += int(row["expired"] or 0)
        result["pendenti_con_tentativi_esauriti"] += int(row["exhausted"] or 0)
    return result

def _deliveries(conn, tenant, now):
    from pct.archivio_letture.distribuzione import PRESIDI
    from pct.registro_letture.consegne import STATI_CONSEGNA

    names = {item.nome for item in PRESIDI}
    counts = {name: {state: 0 for state in STATI_CONSEGNA} for name in sorted(names)}
    unknown = 0
    for row in conn.execute(
        "SELECT presidio,stato,COUNT(*) AS n FROM letture_consegne WHERE tenant_id=? GROUP BY presidio,stato",
        (tenant,),
    ).fetchall():
        if row["presidio"] not in names or row["stato"] not in STATI_CONSEGNA:
            unknown += int(row["n"])
        else:
            counts[row["presidio"]][row["stato"]] += int(row["n"])
    active = _number(conn, "SELECT COUNT(*) FROM letture_consegne_lavori "
                    "WHERE tenant_id=? AND token<>'' AND lease_until>?", (tenant, now))
    expired = _number(conn, "SELECT COUNT(*) FROM letture_consegne_lavori "
                     "WHERE tenant_id=? AND token<>'' AND lease_until<=?", (tenant, now))
    missing_version = _number(conn,
        "SELECT COUNT(*) FROM letture_consegne c LEFT JOIN letture_consegne_versioni v "
        "ON v.tenant_id=c.tenant_id AND v.fascicolo_id=c.fascicolo_id "
        "AND v.fatto_id=c.fatto_id AND v.presidio=c.presidio "
        "WHERE c.tenant_id=? AND (v.impronta_fatto IS NULL OR v.impronta_fatto='')", (tenant,))
    # Gli ID canonici non sono righe di letture_fatti: un join diretto nasconderebbe rifiuti reali.
    return {"presidi": counts, "non_classificate": unknown, "prenotazioni_attive": active,
            "lease_scadute": expired, "senza_fingerprint": missing_version,
            "ambito": "ricevute_persistite_incluse_canoniche",
            "revisione_semantica_corrente_certificata": False}


def inspect_registry(registry, tenant, *, page_size=100):
    from pct.registro_letture import controller_schema, event_retry
    from pct.registro_letture.lettori import LETTORI
    from pct.registro_letture.proprieta_legacy import diagnosi_proprieta_legacy
    from web.services.registro_letture_runtime import connessione_registro

    _require(registry.read_only and bool(tenant) and 1 <= page_size <= 100, "invalid_readonly_scope")
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with connessione_registro(registry) as conn:
        postgres = registry.backend_kind == "postgres"
        if postgres:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            conn.execute("SET LOCAL statement_timeout = 10000")
        else:
            conn.execute("BEGIN")
        controller_schema.require_prepared(conn, postgres=postgres)
        event_retry.require_prepared(conn, postgres=postgres)
        # Richiedere entrambe le tabelle di consegna: nessun "vuoto" per uno schema incompleto.
        conn.execute("SELECT token,lease_until FROM letture_consegne_lavori WHERE tenant_id=? LIMIT 0", (tenant,))
        conn.execute("SELECT impronta_fatto FROM letture_consegne_versioni WHERE tenant_id=? LIMIT 0", (tenant,))
        objects = _number(conn, "SELECT COUNT(*) FROM letture_oggetti WHERE tenant_id=? AND presente=1", (tenant,))
        outside = _number(conn, "SELECT COUNT(*) FROM letture_oggetti WHERE tenant_id<>? AND presente=1", (tenant,))
        no_digest = _number(conn, "SELECT COUNT(*) FROM letture_oggetti WHERE tenant_id=? AND presente=1 "
                            "AND sha256='' AND sha256_archivio=''", (tenant,))
        no_case = _number(conn, "SELECT COUNT(*) FROM letture_oggetti WHERE tenant_id=? AND presente=1 "
                          "AND fascicolo_id=''", (tenant,))
        readers = {**_object_readers(conn, tenant, LETTORI), **_case_readers(conn, tenant, LETTORI, page_size)}
        events = _events(conn, tenant, now)
        deliveries = _deliveries(conn, tenant, now)
        jobs = _jobs(conn, tenant, LETTORI, now)
        legacy = diagnosi_proprieta_legacy(conn, tenant, postgres=postgres,
            proprietario_esplicito=getattr(registry, "_proprietario_legacy_esplicito", None))
    # Un inventario canonico vuoto non prova che gli archivi reali siano stati censiti.
    # Gli altri owner sono solo contati: mai adottati come alias o usati come fallback.
    complete = (objects > 0 and no_digest == 0 and no_case == 0
                and legacy["senza_positivo_canonico"] == 0) and all(
        not sum(counts[key] for key in ("pendenti", "errori", "non_leggibili", "non_classificate"))
        for counts in readers.values())
    return {"schema_pronto": True, "schema_versione": controller_schema.VERSIONE,
            "backend": registry.backend_kind, "fonti_presenti": objects, "inventario_censito": bool(objects),
            "fonti_fuori_scope": outside, "fonti_senza_impronta": no_digest, "fonti_senza_fascicolo": no_case,
            "lettori": readers, "letture_complete": complete,
            "lavori": jobs, "eventi": events, "consegne": deliveries,
            "proprieta_legacy": legacy, "pannelli_certificati": False,
            "osservato_il": now}


def configured_registries(path):
    """Usa parsing e percorsi nativi senza il recupero/salvataggio implicito del registry."""
    from pct.tenant import GestioneTenant, StudioLegale
    from web.services.registro_letture_context import database_del_tenant

    target = Path(path).resolve(strict=True)
    raw = json.loads(target.read_text(encoding="utf-8"))
    _require(isinstance(raw, dict) and bool(raw), "tenant_registry_empty_or_invalid")
    studios = {key: StudioLegale.from_dict(value) for key, value in raw.items()}
    _require(all(isinstance(key, str) and studio.slug for key, studio in studios.items()),
             "tenant_registry_scope_invalid")
    # Il costruttore ordinario crea directory e _carica può ricostruire/salvare il file.
    # Qui si installa soltanto la cache di DTO nativi validati nella sottoclasse consultiva.
    class ReadOnlyTenants(GestioneTenant):
        def __init__(self):
            self.registry_path, self._cache = target, studios
        def _salva(self, _):
            raise RegistryProbeError("tenant_registry_write_forbidden")
        def _recover_registry_from_storage_dirs(self):
            raise RegistryProbeError("tenant_registry_recovery_forbidden")
    manager = ReadOnlyTenants()
    for ordinal, studio in enumerate(sorted(studios.values(), key=lambda item: item.slug), 1):
        database = database_del_tenant(studio)
        paths = manager.percorsi_dati(studio.slug, reconcile_aliases=False, ensure_baseline=False)
        paths["_TENANT_DATABASE_CONFIG"] = database
        paths["_TENANTS_REGISTRY"] = str(target)
        yield ordinal, studio.slug, paths


def run_probe(path, *, expected_sha, expected_source_sha, page_size=100):
    from pct.registro_letture import controller_schema, event_retry
    from web.services.registro_letture_runtime import registro_per_percorsi

    report = {"schema_version": 1, "expected_sha": expected_sha, "ok": False,
              "read_only": True, "originali_aperti": 0, "motori_avviati": 0,
              "ambito": "registri_sql_di_produzione", "studi": [], "errors": []}
    try:
        _require(re.fullmatch(r"[0-9a-f]{40}", expected_sha) is not None, "invalid_expected_sha")
        actual = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        _require(actual == expected_source_sha, "installed_probe_source_mismatch")
        report["source_sha256"] = actual
        for ordinal, tenant, paths in configured_registries(path):
            registry = None
            try:
                registry = registro_per_percorsi(paths, sola_lettura=True)
                result = inspect_registry(registry, tenant, page_size=page_size)
            except FileNotFoundError:
                result = {"schema_pronto": False, "codice": "registro_non_provisionato"}
            except (controller_schema.ControllerSchemaNonPreparato, event_retry.ReadingEventSchemaNotPrepared):
                result = {"schema_pronto": False, "codice": "schema_non_preparato"}
            except Exception:
                result = {"schema_pronto": False, "codice": "registro_non_disponibile"}
            finally:
                if registry is not None:
                    registry.close()
            report["studi"].append({"studio_ordinal": ordinal, **result})
        report["ok"] = bool(report["studi"]) and all(item["schema_pronto"] for item in report["studi"])
        report["letture_complete"] = report["ok"] and all(item["letture_complete"] for item in report["studi"])
        report["pannelli_certificati"] = False
    except RegistryProbeError as error:
        report["errors"].append(str(error))
    except Exception:
        report["errors"].append("configurazione_non_disponibile")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-registry", required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--expected-source-sha", required=True)
    parser.add_argument("--page-size", type=int, default=100)
    args = parser.parse_args()
    print(json.dumps(report := run_probe(args.tenant_registry, expected_sha=args.expected_sha,
          expected_source_sha=args.expected_source_sha, page_size=args.page_size), sort_keys=True))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    raise SystemExit(main())
