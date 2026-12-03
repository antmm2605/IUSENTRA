"""Sincronizzazione on-demand di un fascicolo dai registri di cancelleria (PST).

Base normativa: consultazione dei registri tramite i servizi ufficiali del
Portale Servizi Telematici (D.M. 44/2011; specifiche DGSIA). Doppio canale
conforme, deciso dalla configurazione dello studio:

- certificato P12/PEM configurato sul server (``_polis_auth_mode() == "reale"``)
  → interrogazione diretta QBuilder e aggiornamento del fascicolo;
- solo token PKCS#11 → nessuna interrogazione autonoma: si restituisce una
  indicazione operativa per il percorso assistito (Local Signer / import),
  senza mai usare il ramo demo su superfici reali.

Il download dei documenti resta presidiato: qui si aggiornano solo metadati,
eventi e catalogo (vista a buste), mai i file.
"""

from __future__ import annotations

from typing import Any, Callable

from pct.pec_case_identity import _case_role, chiave_ufficio_giudiziario
from pct.polisWeb import ClientPolisWebDemo, chiave_registro_polisweb, crea_client
from pct.scadenziario import StatoTermine, TipoTermine
from pct.scadenze_proposte_polisweb import (
    bozza_marker,
    bozza_scadenza_fields,
    select_event_candidates,
)
from pct.ora_italiana import oggi_roma


def _leggi_eventi_registro(
    client: Any,
    fascicolo: Any,
    *,
    ufficio: str,
    numero_rg: str,
    anno_rg: int,
) -> list[Any]:
    """Una sola lettura di udienze/scadenze, condivisa da proposte e diff."""

    try:
        return list(
            client.consulta_scadenze(
                ufficio,
                numero_rg,
                anno_rg,
                registro=str(getattr(fascicolo, "tipo_registro", "") or ""),
                ruolo_polisweb=str(getattr(fascicolo, "ruolo_polisweb", "") or "AVV"),
                sub_procedimento=str(getattr(fascicolo, "sub_procedimento", "") or ""),
                id_dfa=str(getattr(fascicolo, "id_dfa", "") or ""),
                servizio_pst_preferito=str(getattr(fascicolo, "servizio_pst", "") or ""),
            )
            or []
        )
    except Exception:
        return []


def _diff_repository(gestione_fascicoli: Any) -> Any:
    """Repository differenze accanto al database fascicoli del tenant."""

    from pathlib import Path

    from pct.polisweb_diff import GestioneDiffRegistro

    base = Path(str(getattr(gestione_fascicoli, "db_path", "./fascicoli/fascicoli.json")))
    return GestioneDiffRegistro(db_path=str(base.parent / "polisweb_diff.json"))


def stato_registro_cancelleria(gestore: Any, fascicolo: Any, *, limite: int | None = 20, includi_eventi: bool = False) -> dict[str, Any]:
    """Ultimo allineamento e variazioni conservate per il fascicolo."""
    diff_repo = _diff_repository(gestore)
    stato = {
        "ok": True,
        "lastSyncAt": str(getattr(fascicolo, "last_sync_at", "") or ""),
        "syncStatus": str(getattr(fascicolo, "sync_status", "") or ""),
        "monitorato": diff_repo.ha_snapshot(fascicolo.id),
        "differenze": diff_repo.storico(fascicolo.id, limite=limite),
    }
    if includi_eventi:
        stato["eventi"] = diff_repo.eventi_ultima_lettura(fascicolo.id)
    return stato



def _proponi_scadenze_da_eventi(
    client: Any,
    fascicolo: Any,
    *,
    ufficio: str,
    numero_rg: str,
    anno_rg: int,
    get_scadenziario: Callable[[], Any] | None,
    attore: str,
    eventi: list[Any] | None = None,
) -> int:
    """Crea proposte in BOZZA dagli eventi/scadenze futuri letti dal registro.

    Fail-closed: nessuna scadenza operativa senza conferma. Idempotente per
    (fascicolo, evento) via marcatore nelle note; deduplica contro le date gia'
    presenti nello scadinziario del fascicolo (incluse quelle create dalla PEC).
    """

    if get_scadenziario is None:
        return 0
    if eventi is None:
        eventi = _leggi_eventi_registro(client, fascicolo, ufficio=ufficio, numero_rg=numero_rg, anno_rg=anno_rg)
    if not eventi:
        return 0
    manager = get_scadenziario()
    fascicolo_id = str(getattr(fascicolo, "id", "") or "")
    esistenti = [
        item for item in manager.tutte(solo_aperte=False)
        if str(getattr(item, "id_fascicolo", "") or "") == fascicolo_id
    ]
    date_gia_presenti = {
        str(getattr(item, "data_scadenza", "") or "")[:10]
        for item in esistenti
        if str(getattr(item, "stato", "")) not in {StatoTermine.ANNULLATO.value, StatoTermine.ANNULLATO}
    }
    date_gia_presenti.discard("")
    note_esistenti = " \n ".join(str(getattr(item, "note", "") or "") for item in esistenti)
    candidati = select_event_candidates(
        eventi,
        today=oggi_roma(),
        date_gia_presenti=date_gia_presenti,
    )
    creati = 0
    for evento in candidati:
        marker = bozza_marker(fascicolo_id, ufficio, f"{numero_rg}/{anno_rg}", evento.chiave())
        if marker in note_esistenti:
            continue
        fields = bozza_scadenza_fields(evento, fascicolo_id=fascicolo_id, ufficio=ufficio, rg=f"{numero_rg}/{anno_rg}")
        try:
            manager.nuova(
                titolo=fields.pop("titolo"),
                tipo=TipoTermine.UDIENZA if getattr(evento, "tipo", "") == "udienza" else TipoTermine.ADEMPIMENTO,
                data_scadenza=fields.pop("data_scadenza"),
                id_fascicolo=fields.pop("id_fascicolo"),
                descrizione=fields.pop("descrizione"),
                note=fields.pop("note"),
                id_utente_responsabile=attore,
                stato=StatoTermine.BOZZA,
                **fields,
            )
            creati += 1
        except Exception:
            continue
    return creati


def cerca_rg_nel_registro(
    fascicolo_id: str,
    *,
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    auth_mode: str = "",
) -> dict[str, Any]:
    """Cerca nel registro i fascicoli per parte + ufficio per agganciare l'RG mancante.

    Non modifica nulla: restituisce i candidati (RG, ufficio, parti, oggetto) che
    l'avvocato conferma prima dell'aggancio. Doppio canale come il sync.
    """

    gestione_fascicoli = get_fascicoli()
    fascicolo = gestione_fascicoli.get(fascicolo_id)
    if fascicolo is None:
        return {"ok": False, "message": "Fascicolo non trovato."}
    ufficio = str(
        getattr(fascicolo, "codice_ufficio_portale", "")
        or getattr(fascicolo, "tribunale", "")
        or ""
    ).strip()
    nome_parte = str(getattr(fascicolo, "nome_cliente", "") or "").strip()
    cf_parte = str(getattr(fascicolo, "cf_cliente", "") or "").strip()
    if not ufficio or not (nome_parte or cf_parte):
        return {
            "ok": False,
            "message": (
                "Per cercare nel registro servono l'ufficio giudiziario e almeno il "
                "nome o il codice fiscale del cliente sul fascicolo."
            ),
        }
    if auth_mode != "reale":
        return {
            "ok": False,
            "requires_local_signer": True,
            "message": (
                "La ricerca nel registro richiede il certificato dello studio sul server "
                "oppure il percorso assistito con smart card (Portali telematici → PolisWeb)."
            ),
        }
    client = crea_client(demo=False)
    if isinstance(client, ClientPolisWebDemo):
        return {"ok": False, "message": "Client PST non configurato: ricerca annullata."}
    try:
        trovati = client.ricerca_fascicoli(
            ufficio,
            nome_parte=nome_parte or None,
            codice_fiscale_parte=cf_parte or None,
            tipo_registro=str(getattr(fascicolo, "tipo_registro", "") or ""),
            max_risultati=10,
        )
    except Exception as exc:
        return {"ok": False, "message": f"Ricerca nel registro non riuscita: {exc}"}
    candidati = [
        {
            "numeroRg": str(getattr(f, "numero_rg", "") or ""),
            "annoRg": int(getattr(f, "anno_rg", 0) or 0),
            "ufficio": str(getattr(f, "nome_ufficio", "") or ufficio),
            "oggetto": str(getattr(f, "oggetto", "") or ""),
            "parti": str(getattr(f, "parti", "") or ""),
            "attachHref": f"/fascicoli/{fascicolo_id}/aggancia-rg",
        }
        for f in (trovati or [])
        if str(getattr(f, "numero_rg", "") or "").strip()
    ]
    return {
        "ok": True,
        "candidati": candidati,
        "message": (
            f"{len(candidati)} fascicoli trovati nel registro per {nome_parte or cf_parte}."
            if candidati
            else "Nessun fascicolo trovato nel registro per questa parte e ufficio."
        ),
    }


def _corrispondenza_registro(fascicolo: Any, *, auth_mode: str) -> tuple[dict[str, Any], tuple | None]:
    ruolo = _case_role(fascicolo)
    numero_rg, anno_rg = (ruolo[0], int(ruolo[1])) if ruolo else ("", 0)
    ufficio = str(
        getattr(fascicolo, "codice_ufficio_portale", "")
        or getattr(fascicolo, "tribunale", "")
        or ""
    ).strip()
    if not numero_rg or not anno_rg or not ufficio:
        return {
            "ok": False,
            "rg_mancante": True,
            "message": (
                "Per allinearsi al registro servono numero di ruolo, anno e ufficio: "
                "completa l'RG dal portale o da un provvedimento."
            ),
        }, None
    if auth_mode != "reale":
        return {
            "ok": False,
            "requires_local_signer": True,
            "message": (
                "Nessun certificato dello studio configurato sul server: la consultazione "
                "del registro avviene con smart card tramite il percorso assistito "
                "(Portali telematici → PolisWeb) oppure configurando il certificato "
                "P12/PEM in Impostazioni → Firma digitale per il sync automatico."
            ),
        }, None

    client = crea_client(demo=False)
    if isinstance(client, ClientPolisWebDemo):  # difesa in profondita': mai demo qui
        return {"ok": False, "message": "Client PST non configurato per la consultazione."}, None

    registro_portale_locale = str(getattr(fascicolo, "registro_portale", "") or "").strip()
    tipo_registro_locale = str(getattr(fascicolo, "tipo_registro", "") or "").strip()
    registro_locale = chiave_registro_polisweb(registro_portale_locale or tipo_registro_locale)
    sub_procedimento = str(getattr(fascicolo, "sub_procedimento", "") or "").strip()
    id_dfa = str(getattr(fascicolo, "id_dfa", "") or "").strip()
    id_portale = str(getattr(fascicolo, "id_fascicolo_portale", "") or "").strip()
    fascicoli_pw = client.ricerca_fascicoli(
        ufficio,
        numero_rg=numero_rg,
        anno_rg=anno_rg,
        tipo_registro=tipo_registro_locale,
        registro_portale=registro_portale_locale,
        registro=registro_portale_locale,
        sub_procedimento=sub_procedimento,
        id_dfa=id_dfa,
        servizio_pst_preferito=str(getattr(fascicolo, "servizio_pst", "") or ""),
        ruolo_polisweb=str(getattr(fascicolo, "ruolo_polisweb", "") or "AVV"),
        max_risultati=5,
    )
    codice_locale = str(getattr(fascicolo, "codice_ufficio_portale", "") or "").strip().casefold()
    nome_locale = chiave_ufficio_giudiziario(getattr(fascicolo, "tribunale", ""))
    identificativi = (("sub_procedimento", sub_procedimento), ("id_dfa", id_dfa), ("id_fascicolo", id_portale))
    corrispondenti = []
    for pratica in fascicoli_pw or ():
        codice_portale = str(pratica.codice_ufficio or "").strip().casefold()
        ufficio_esatto = codice_locale == codice_portale if codice_locale else (
            bool(nome_locale) and nome_locale == chiave_ufficio_giudiziario(pratica.nome_ufficio)
        )
        registro = chiave_registro_polisweb(
            getattr(pratica, "registro_risposta", "") or getattr(pratica, "registro_portale", "")
            or getattr(pratica, "tipo_registro", "")
        )
        if (
            ufficio_esatto
            and (not registro_locale or registro_locale == registro)
            and _case_role(pratica) == ruolo
            and all(not valore or str(getattr(pratica, campo, "") or "").strip() == valore
                    for campo, valore in identificativi)
        ):
            corrispondenti.append(pratica)
    if len(corrispondenti) != 1:
        return {
            "ok": False,
            "message": (
                f"Il registro non ha restituito una corrispondenza univoca per RG {numero_rg}/{anno_rg} "
                "e ufficio indicato. Verifica anche il registro e la visibilità del ruolo."
            ),
        }, None
    return {"ok": True}, (client, corrispondenti[0], ufficio, numero_rg, anno_rg)


def _riscontro_cliente_registro(pratica: Any, fascicolo: Any, cliente: Any) -> str:
    """Confronta solo nominativi interi e identificativi della parte del registro."""
    from pct.pec_case_identity import _tokens

    nomi = {_tokens(n) for n in (getattr(fascicolo, "nome_cliente", ""), getattr(cliente, "nome_completo", "")) if n}
    if not nomi:
        return "non_disponibile"
    stato = "non_disponibile"
    identificativi = {str(c).replace(" ", "").upper() for c in (
        getattr(cliente, "codice_fiscale", ""), getattr(cliente, "partita_iva", ""),
    ) if c}
    parti = getattr(pratica, "parti_dettaglio", None) or []
    codici_letti = set()
    for parte in parti:
        if _tokens(parte.get("nome")) not in nomi:
            continue
        stato = "nominativo"
        codici_letti.update(str(c).replace(" ", "").upper()
                            for c in (parte.get("codice_fiscale"), parte.get("partita_iva")) if c)
    if identificativi and codici_letti - identificativi:
        return "discordante"
    if codici_letti & identificativi:
        return "identificativo"
    if any(_tokens(nome) in nomi for nome in (getattr(pratica, "parti", None) or [])):
        return "nominativo"
    return stato


def metadati_documento_pst_discordanti(documento: dict, *, numero, anno, registro, sub_procedimento) -> bool:
    """Confronta i riferimenti dichiarati dal catalogo senza dedurre i campi assenti."""
    numero_doc = str(documento.get("numero_fascicolo") or documento.get("numeroFascicolo") or "").strip()
    anno_doc = str(documento.get("anno_fascicolo") or documento.get("annoFascicolo") or "").strip()
    registro_doc = chiave_registro_polisweb(documento.get("registro_portale"))
    sub_doc = str(documento.get("sub_procedimento") or "").strip()
    return bool(
        (numero_doc and numero_doc.lstrip("0") != str(numero).lstrip("0"))
        or (anno_doc and anno_doc != str(anno))
        or (registro_doc and registro and registro_doc != chiave_registro_polisweb(registro))
        or (sub_doc and sub_doc != str(sub_procedimento or "").strip())
    )


def deposito_documento_pst_discordante(fascicolo: Any, id_documento: str, documento: dict) -> bool:
    """Confronta solo gli identificativi e le date presenti in entrambe le fonti."""
    from datetime import date

    def id_busta(valore):
        identificativo = str(valore or "").strip()
        return identificativo if not identificativo.startswith("__") else ""

    def giorno(valore):
        grezzo = str(valore or "").strip()
        if len(grezzo) > 10 and grezzo[10] not in {"T", " "}:
            return ""
        try:
            return date.fromisoformat(grezzo[:10]).isoformat()
        except ValueError:
            return ""

    busta_remota = id_busta(documento.get("id_deposito") or documento.get("id_deposito_esterno"))
    data_remota = giorno(documento.get("data_deposito") or documento.get("dataDeposito"))
    for deposito in getattr(fascicolo, "depositi_pct", []) or []:
        if deposito.fonte_portale != "PolisWeb / PST":
            continue
        for riga in deposito.documenti_portale or []:
            if not isinstance(riga, dict) or str(riga.get("id_documento") or "").strip() != id_documento:
                continue
            busta = id_busta(riga.get("id_deposito") or deposito.id_deposito_esterno)
            data = giorno(riga.get("data_deposito"))
            if (busta and busta_remota and busta != busta_remota) or (data and data_remota and data != data_remota):
                return True
    return False


def verifica_fascicolo_nel_registro(
    fascicolo: Any, *, auth_mode: str, documento_portale: str = "", cliente: Any = None,
) -> dict[str, Any]:
    """Consulta l'identità della pratica e, se richiesto, il catalogo dei documenti."""
    from datetime import datetime
    from pct.ora_italiana import ROME_TZ

    esito, corrispondenza = _corrispondenza_registro(fascicolo, auth_mode=auth_mode)
    if corrispondenza is None:
        return esito
    client, pratica, ufficio, numero, anno = corrispondenza
    nome_locale = chiave_ufficio_giudiziario(getattr(fascicolo, "tribunale", ""))
    nome_remoto = chiave_ufficio_giudiziario(pratica.nome_ufficio)
    tipi_ufficio = {"tribunale", "corte", "giudice", "procura", "tar"}
    if tipi_ufficio.intersection(nome_locale) and tipi_ufficio.intersection(nome_remoto) and nome_locale != nome_remoto:
        return {"ok": False, "message": "Il nome dell’ufficio restituito dal registro è discordante con quello del fascicolo."}
    riscontro_cliente = _riscontro_cliente_registro(pratica, fascicolo, cliente)
    if riscontro_cliente == "discordante":
        return {"ok": False, "message": "L’identificativo della parte restituito dal registro è discordante dall’anagrafica del cliente."}
    esito.update(
        riscontro_cliente=riscontro_cliente,
        consultato_il=datetime.now(ROME_TZ).isoformat(),
        ufficio=pratica.nome_ufficio or ufficio, codice_ufficio=pratica.codice_ufficio,
        numero=numero, anno=anno, registro=getattr(pratica, "registro_portale", "") or getattr(pratica, "tipo_registro", ""),
        id_fascicolo=getattr(pratica, "id_fascicolo", ""),
        sub_procedimento=str(getattr(pratica, "sub_procedimento", "") or "").strip(),
    )
    if documento_portale:
        try:
            documenti = client.consulta_documenti(
                pratica.codice_ufficio or ufficio, numero, anno,
                registro=esito["registro"], id_fascicolo=esito["id_fascicolo"],
                ruolo_polisweb=getattr(fascicolo, "ruolo_polisweb", "") or "AVV",
                sub_procedimento=getattr(pratica, "sub_procedimento", ""),
                id_dfa=getattr(pratica, "id_dfa", ""),
                servizio_pst_preferito=getattr(pratica, "servizio_pst", ""),
                richiedi_catalogo=True,
            )
        except (OSError, ValueError):
            esito.update(riscontro_documento="catalogo_non_disponibile", id_documento=documento_portale)
            return esito
        coincidono = [doc for doc in documenti or [] if str(doc.id_documento or "").strip() == documento_portale]
        esito["occorrenze_documento"] = len(coincidono)
        esito["id_documento"] = documento_portale
        if len(coincidono) == 1:
            documento = coincidono[0]
            numero_doc = str(getattr(documento, "numero_fascicolo", "") or "").strip()
            anno_doc = str(getattr(documento, "anno_fascicolo", "") or "").strip()
            esito["metadati_documento"] = {
                "nome": str(getattr(documento, "nome", "") or ""),
                "tipo": str(getattr(documento, "tipo_atto", "") or getattr(documento, "tipo", "") or ""),
                "deposito": str(getattr(documento, "data_deposito", "") or ""),
                "id_deposito": str(getattr(documento, "id_deposito", "") or ""),
            }
            if metadati_documento_pst_discordanti({
                "numero_fascicolo": numero_doc, "anno_fascicolo": anno_doc,
                "registro_portale": getattr(documento, "registro_portale", ""),
                "sub_procedimento": getattr(documento, "sub_procedimento", ""),
            }, numero=numero, anno=anno, registro=esito["registro"],
                    sub_procedimento=getattr(pratica, "sub_procedimento", "")):
                esito["riscontro_documento"] = "discordante"
            elif deposito_documento_pst_discordante(fascicolo, documento_portale, {
                "data_deposito": esito["metadati_documento"]["deposito"],
                "id_deposito": esito["metadati_documento"]["id_deposito"],
            }):
                esito["riscontro_documento"] = "deposito_discordante"
            else:
                esito["riscontro_documento"] = "metadati" if numero_doc and anno_doc else "identificativo"
    return esito


def sincronizza_fascicolo_da_registro(
    fascicolo_id: str,
    *,
    get_fascicoli: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_soggetti: Callable[[], Any] | None = None,
    get_scadenziario: Callable[[], Any] | None = None,
    auth_mode: str = "",
    avvocato_referente: str = "",
) -> dict[str, Any]:
    """Aggiorna un fascicolo dal registro. Ritorna esito con messaggi operativi."""

    gestione_fascicoli = get_fascicoli()
    fascicolo = gestione_fascicoli.get(fascicolo_id)
    if fascicolo is None:
        return {"ok": False, "message": "Fascicolo non trovato."}
    esito, corrispondenza = _corrispondenza_registro(fascicolo, auth_mode=auth_mode)
    if corrispondenza is None:
        return esito
    client, fascicolo_pw, ufficio, numero_rg, anno_rg = corrispondenza
    sub_procedimento = str(getattr(fascicolo_pw, "sub_procedimento", "") or "").strip()
    risultato = client.sincronizza_fascicolo_esistente(
        fascicolo_pw,
        fascicolo,
        gestione_fascicoli,
        get_clienti(),
        avvocato_referente=avvocato_referente,
        gestione_soggetti=get_soggetti() if get_soggetti else None,
    )
    aggiornato = gestione_fascicoli.get(fascicolo_id)
    eventi = _leggi_eventi_registro(
        client, aggiornato or fascicolo, ufficio=ufficio, numero_rg=numero_rg, anno_rg=anno_rg
    )
    # Comunicazioni di cancelleria e notifiche da ritirare: presidio
    # informativo per il pannello variazioni (la PEC resta fonte primaria);
    # NON alimentano le proposte di scadenza.
    try:
        comunicazioni = list(
            client.consulta_comunicazioni(
                ufficio,
                numero_rg,
                anno_rg,
                registro=str(getattr(aggiornato or fascicolo, "tipo_registro", "") or ""),
                ruolo_polisweb=str(getattr(aggiornato or fascicolo, "ruolo_polisweb", "") or "AVV"),
                sub_procedimento=sub_procedimento,
                servizio_pst_preferito=str(getattr(aggiornato or fascicolo, "servizio_pst", "") or ""),
            )
            or []
        )
    except Exception:
        comunicazioni = []
    proposte_create = _proponi_scadenze_da_eventi(
        client,
        aggiornato or fascicolo,
        ufficio=ufficio,
        numero_rg=numero_rg,
        anno_rg=anno_rg,
        get_scadenziario=get_scadenziario,
        attore=avvocato_referente,
        eventi=eventi,
    )
    # Motore differenze: confronto con la lettura precedente, storico per il
    # pannello "Registro di cancelleria". Informativo, mai bloccante.
    differenze: list[dict[str, Any]] = []
    try:
        registrate = _diff_repository(gestione_fascicoli).registra_lettura(
            fascicolo_id,
            eventi + comunicazioni,
            depositi_importati=int(risultato.depositi_importati or 0),
            origine=avvocato_referente or "sync",
        )
        differenze = [d.to_dict() for d in registrate]
    except Exception:
        differenze = []
    messaggio = risultato.messaggio
    if proposte_create:
        messaggio += (
            f" Rilevate {proposte_create} nuove date dal registro: "
            "in attesa di conferma nello scadenziario."
        )
    if differenze:
        messaggio += f" {len(differenze)} variazioni rispetto alla lettura precedente."
    return {
        "ok": bool(risultato.successo),
        "message": messaggio,
        "avvisi": list(risultato.avvisi or []),
        "depositi_importati": risultato.depositi_importati,
        "documenti_importati": risultato.documenti_importati,
        "proposte_scadenze": proposte_create,
        "differenze": differenze,
        "last_sync_at": str(getattr(aggiornato, "last_sync_at", "") or ""),
        "sync_status": str(getattr(aggiornato, "sync_status", "") or ""),
    }
