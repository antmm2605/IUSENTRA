"""Blocca nuove letture quando il proprietario storico della fonte è irrisolto.

Il valore storico single-studio non è un alias di un tenant. Le query non
restituiscono contenuti né adottano ricevute; una coincidenza forte richiede
una verifica della proprietà prima di aprire nuovamente l'originale.
"""

from .controller_modello import ProprietaFonteLegacyNonRisolta

OWNER_LEGACY = "single-studio"
_TERMINALI = "'letto','errore','non_leggibile'"


def _sha(value):
    value = str(value or "").strip().lower()
    return value if len(value) == 64 and all(c in "0123456789abcdef" for c in value) else ""


def _impronta(alias):
    return (
        f"CASE WHEN {alias}.sha256<>'' THEN lower({alias}.sha256) "
        f"WHEN {alias}.sha256_archivio<>'' THEN 'archivio:'||lower({alias}.sha256_archivio) "
        f"ELSE 'dimensione:'||CAST({alias}.dimensione AS TEXT) END"
    )


def _ricevuta_corrente(alias, *, positiva=False):
    states = "= 'letto'" if positiva else f"IN ({_TERMINALI})"
    return (
        "EXISTS (SELECT 1 FROM letture AS ricevuta "
        f"WHERE ricevuta.tenant_id={alias}.tenant_id "
        f"AND ricevuta.fascicolo_id={alias}.fascicolo_id "
        f"AND ricevuta.tipo={alias}.tipo AND ricevuta.oggetto_id={alias}.oggetto_id "
        f"AND ricevuta.sha256={_impronta(alias)} AND ricevuta.stato {states})"
    )


def verifica_proprieta_legacy(conn, tenant_id, fascicolo_id, oggetto, *, proprietario_esplicito=None):
    """Sola SELECT puntuale prima del claim; altri tenant espliciti restano isolati.

    Il chiamante ha già verificato che la fonte canonica è corrente. Un suo
    positivo per lo stesso lettore va riusato prima di questa guardia: non
    apre byte e non dipende dalle ricevute del proprietario storico.
    """
    if str(tenant_id) == OWNER_LEGACY:
        return
    plain, archived = _sha(oggetto.sha256), _sha(oggetto.sha256_archivio)
    clauses, hashes = [], []
    if plain:
        clauses.append("lower(legacy.sha256)=?")
        hashes.append(plain)
    if archived:
        clauses.append("lower(legacy.sha256_archivio)=?")
        hashes.append(archived)
    if not clauses:
        return  # Nessuna identità dedotta da nome, dimensione o somiglianza.
    row = conn.execute(
        "SELECT 1 FROM letture_oggetti AS legacy "
        "WHERE legacy.tenant_id=? AND legacy.fascicolo_id=? "
        "AND legacy.tipo=? AND legacy.oggetto_id=? AND legacy.presente=1 "
        "AND (" + " OR ".join(clauses) + ") AND "
        + _ricevuta_corrente("legacy") + " LIMIT 1",
        (OWNER_LEGACY, str(fascicolo_id), oggetto.tipo, oggetto.oggetto_id, *hashes),
    ).fetchone()
    if row is not None:
        if proprietario_esplicito is not None and proprietario_esplicito() is True:
            return  # Un proprietario dichiarato e sullo stesso backend resta un altro tenant.
        raise ProprietaFonteLegacyNonRisolta(
            "Proprietà storica della fonte da verificare: lettura automatica sospesa; "
            "nessuna ricevuta trasferita e nessun originale riaperto."
        )


def _sha_sql(column, postgres):
    if postgres:
        return f"lower({column}) ~ '^[0-9a-f]{{64}}$'"
    return f"length({column})=64 AND lower({column}) NOT GLOB '*[^0-9a-f]*'"


def diagnosi_proprieta_legacy(conn, tenant_id, *, postgres=False, proprietario_esplicito=None):
    """Aggregati sul solo inventario già censito: zero non certifica il core.

    Nessuna enumerazione di identità, testo o prova. Il confronto non include
    altri owner: copie legittime in altri studi non diventano candidati.
    """
    result = {
        "copertura": "inventario_censito",
        "con_positivo_canonico": 0,
        "senza_positivo_canonico": 0,
        "adozione_eseguita": False,
        "proprietario_legacy_esplicito": False,
    }
    if str(tenant_id) == OWNER_LEGACY:
        return result
    matching = (
        f"(({_sha_sql('corrente.sha256', postgres)} "
        "AND lower(corrente.sha256)=lower(legacy.sha256)) OR "
        f"({_sha_sql('corrente.sha256_archivio', postgres)} "
        "AND lower(corrente.sha256_archivio)=lower(legacy.sha256_archivio)))"
    )
    rows = conn.execute(
        "SELECT CASE WHEN " + _ricevuta_corrente("corrente", positiva=True)
        + " THEN 1 ELSE 0 END AS positivo,COUNT(*) AS totale "
        "FROM letture_oggetti AS corrente JOIN letture_oggetti AS legacy "
        "ON legacy.tenant_id=? AND legacy.fascicolo_id=corrente.fascicolo_id "
        "AND legacy.tipo=corrente.tipo AND legacy.oggetto_id=corrente.oggetto_id "
        "WHERE corrente.tenant_id=? AND corrente.presente=1 AND legacy.presente=1 "
        "AND " + matching + " AND " + _ricevuta_corrente("legacy")
        + " GROUP BY 1",
        (OWNER_LEGACY, str(tenant_id)),
    ).fetchall()
    if rows and proprietario_esplicito is not None and proprietario_esplicito() is True:
        result["proprietario_legacy_esplicito"] = True
        return result
    for row in rows:
        key = "con_positivo_canonico" if int(row["positivo"]) else "senza_positivo_canonico"
        result[key] = int(row["totale"])
    return result
