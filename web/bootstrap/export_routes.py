"""Export and reporting routes extracted from web.app."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Flask, Response, abort, flash, g, redirect, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from pct.clienti import StatoCliente, TipoCliente
from pct.fascicoli import StatoFascicolo, TipoFascicolo
from pct.reports import fascicolo_pdf, lista_clienti_pdf, lista_fascicoli_pdf, scadenze_pdf
from pct.scadenziario import PrioritaTermine, TipoTermine
from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili


def _enum_export(enum_cls, valore: str):
    """Valore di filtro dell'export: sconosciuto o vuoto = nessun filtro (mai un errore 500)."""
    chiave = str(valore or "").strip().upper()
    if not chiave or chiave == "TUTTI":
        return None
    try:
        return enum_cls(chiave)
    except ValueError:
        return None


def _stato_export(valore: str) -> tuple[StatoFascicolo | None, bool]:
    """«DA_ARCHIVIARE» è lo stato derivato dell'elenco: fascicolo DEFINITO pronto per l'archivio."""
    if str(valore or "").strip().upper() == "DA_ARCHIVIARE":
        return StatoFascicolo.DEFINITO, True
    return _enum_export(StatoFascicolo, valore), False


def register_export_routes(
    app: Flask,
    *,
    get_clienti: Callable[[], object],
    get_fascicoli: Callable[[], object],
    get_scadenziario: Callable[[], object],
    audit: Callable[..., None],
) -> None:
    """Register CSV and PDF export routes."""

    def _richiedi_lettura(permesso: str) -> None:
        utente = g.get("utente_corrente")
        if not utente or not utente.ha_permesso(permesso):
            abort(403)

    def _pdf_response(genera, dati, nome_file: str, **opzioni) -> Response:
        with TemporaryDirectory(prefix="iusentra-export-pdf-") as directory:
            out = Path(directory) / "export.pdf"
            genera(dati, str(out), **opzioni)
            payload = io.BytesIO(out.read_bytes())
        response = send_file(payload, as_attachment=True, download_name=nome_file, mimetype="application/pdf")
        response.headers["Cache-Control"] = "no-store"
        return response

    def _csv_response(righe: list[dict], nome_file: str) -> Response:
        if not righe:
            output = io.StringIO()
            output.write("# Nessun dato da esportare\n")
            csv_data = output.getvalue()
        else:
            output = io.StringIO()
            writer = csv.DictWriter(
                output,
                fieldnames=righe[0].keys(),
                extrasaction="ignore",
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(righe)
            csv_data = output.getvalue()
        return Response(
            csv_data,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{nome_file}"', "Cache-Control": "no-store"},
        )

    @app.route("/clienti/export.csv")
    def export_clienti_csv():
        _richiedi_lettura("clienti.leggi")
        gc = loader_clienti_visibili(get_clienti)()
        testo = request.args.get("q", "").strip()
        tipo_f = request.args.get("tipo")
        stato_f = request.args.get("stato", "")
        tipo = TipoCliente(tipo_f) if tipo_f else None
        stato = StatoCliente(stato_f) if stato_f else None
        clienti = gc.cerca(testo=testo, tipo=tipo, stato=stato) if testo else gc.tutti(stato=stato, tipo=tipo)
        # «Esporta selezione» della pagina React: solo i clienti scelti.
        scelti = {v.strip() for v in request.args.get("ids", "").split(",") if v.strip()}
        if scelti:
            clienti = [c for c in clienti if str(getattr(c, "id", "")) in scelti]
        righe = []
        for c in clienti:
            d = c.to_dict()
            ind = d.get("indirizzo") or {}
            righe.append(
                {
                    "id": d["id"],
                    "cognome": d.get("cognome", ""),
                    "nome": d.get("nome", ""),
                    "ragione_sociale": d.get("ragione_sociale", ""),
                    "tipo": d.get("tipo", ""),
                    "stato": d.get("stato", ""),
                    "codice_fiscale": d.get("codice_fiscale", ""),
                    "partita_iva": d.get("partita_iva", ""),
                    "email": d.get("email", ""),
                    "telefono": d.get("telefono", ""),
                    "citta": ind.get("citta", "") if isinstance(ind, dict) else "",
                }
            )
        audit("clienti.export_csv")
        return _csv_response(righe, f"clienti_{date.today().isoformat()}.csv")

    def _fascicoli_da_esportare() -> list:
        """Fascicoli filtrati come nell'elenco: «da archiviare» è un DEFINITO pronto per l'archivio."""
        if request.args.get("catalogo") == "1":
            from flask import current_app
            from pct.fascicoli_list_query import FascicoliListNotReady
            from web.blueprints.api_v1_react import _fascicoli_request_field_filters
            from web.services.clienti_visibilita import accesso_globale_clienti, clienti_condivisi_con_utente

            runtime = current_app.extensions.get("core_runtime") or {}
            provider = runtime.get("build_fascicoli_list_payload")
            if not callable(provider):
                abort(503, description="Catalogo fascicoli non disponibile.")
            criteri = {
                "query": request.args.get("q", "").strip(),
                "client": request.args.get("client", "").strip(),
                "court": request.args.get("court", "").strip(),
                "rg": request.args.get("rg", "").strip(),
                "type_filter": request.args.get("type", "").strip(),
                "status": request.args.get("status", "").strip(),
                "client_keys": None if accesso_globale_clienti() else clienti_condivisi_con_utente(),
                "sort": request.args.get("sort", "rg"),
                "secondary_sort": request.args.get("secondary_sort", ""),
                "group_by": request.args.get("group_by", ""),
                "field_filters": _fascicoli_request_field_filters(),
                "payment_filters": {
                    "contributo_unificato": request.args.get("cu", ""),
                    "fondo_spese": request.args.get("fondo_spese", ""),
                    "liquidazione_giudice": request.args.get("liquidazione", ""),
                    "parcella": request.args.get("parcella", ""),
                },
            }
            criteri.update({nome: request.args.get(nome) == "1" for nome in (
                "alerts_only", "communications_only", "payments_only", "missing_rg_only", "duplicates_only",
            )})
            try:
                ids = provider(elenco_export=True, **criteri)
            except FascicoliListNotReady:
                abort(503, description="Catalogo fascicoli in aggiornamento.")
            if "ids" in request.args:
                selezionati = {valore.strip() for valore in request.args["ids"].split(",") if valore.strip()}
                ids = [fid for fid in ids if fid in selezionati]
            gestore = (runtime.get("get_fascicoli_elenco") or get_fascicoli)()
            return [
                fascicolo for fid in ids
                if (fascicolo := gestore.get(fid)) is not None
                and fascicolo.stato != StatoFascicolo.ARCHIVIATO
                and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente))
            ]

        gf = get_fascicoli()
        testo = request.args.get("q", "").strip()
        stato, solo_pronti = _stato_export(request.args.get("stato", ""))
        tipo = _enum_export(TipoFascicolo, request.args.get("tipo", ""))
        archiviati = stato == StatoFascicolo.ARCHIVIATO or request.args.get("archiviati") == "1"
        criteri = {"stato": stato, "tipo": tipo}
        if archiviati:
            criteri["archiviati"] = True
        fascicoli = gf.cerca(testo=testo, **criteri) if testo else gf.tutti(**criteri)
        if stato == StatoFascicolo.ARCHIVIATO and request.args.get("archivio_filtrato") == "1":
            from web.services.react_fascicoli_bridge import filtro_archivio_fascicoli

            corrisponde = filtro_archivio_fascicoli(request.args, None)
            fascicoli = [fascicolo for fascicolo in fascicoli if corrisponde(fascicolo)]
        if solo_pronti:
            fascicoli = [f for f in fascicoli if bool(getattr(f, "archivio_pronto", False))]
        if "ids" in request.args:
            ids = {valore.strip() for valore in request.args["ids"].split(",") if valore.strip()}
            fascicoli = [f for f in fascicoli if str(f.id) in ids]
        return [f for f in fascicoli if not getattr(f, "id_cliente", "") or cliente_visibile(f.id_cliente)]

    @app.route("/fascicoli/export.csv")
    def export_fascicoli_csv():
        _richiedi_lettura("fascicoli.leggi")
        fascicoli = _fascicoli_da_esportare()
        righe = []
        for f in fascicoli:
            d = f.to_dict()
            righe.append(
                {
                    "numero": d.get("numero", ""),
                    "titolo": d.get("titolo", ""),
                    "tipo": d.get("tipo", ""),
                    "stato": d.get("stato", ""),
                    "tribunale": d.get("tribunale", ""),
                    "numero_rg": d.get("numero_rg", ""),
                    "anno_rg": d.get("anno_rg", ""),
                    "nome_cliente": d.get("nome_cliente", ""),
                    "controparte": d.get("controparte", ""),
                    "avvocato_referente": d.get("avvocato_referente", ""),
                    "data_apertura": d.get("data_apertura", ""),
                    "data_chiusura": d.get("data_chiusura", ""),
                }
            )
        audit("fascicoli.export_csv")
        return _csv_response(righe, f"fascicoli_{date.today().isoformat()}.csv")

    @app.route("/fascicoli/export.pdf")
    def export_fascicoli_pdf():
        _richiedi_lettura("fascicoli.leggi")
        try:
            fascicoli = _fascicoli_da_esportare()
            studio_nome = os.getenv("PCT_STUDIO_NOME", "Studio Legale")
            mesi_it = [
                "Gennaio",
                "Febbraio",
                "Marzo",
                "Aprile",
                "Maggio",
                "Giugno",
                "Luglio",
                "Agosto",
                "Settembre",
                "Ottobre",
                "Novembre",
                "Dicembre",
            ]
            oggi = date.today()
            mese_label = f"{mesi_it[oggi.month - 1]} {oggi.year}"
            titolo = f"Elenco Fascicoli — {mese_label}"
            nome_file = f"fascicoli_{date.today().isoformat()}.pdf"
            response = _pdf_response(lista_fascicoli_pdf, [f.to_dict() for f in fascicoli], nome_file, titolo=titolo, studio_nome=studio_nome)
            audit("fascicoli.export_pdf")
            return response
        except HTTPException:
            raise
        except Exception as e:
            app.logger.exception("Errore export_fascicoli_pdf: %s", e)
            flash(f"Impossibile generare il PDF: {e}", "danger")
            return redirect(url_for("lista_fascicoli"))

    @app.route("/clienti/export.pdf")
    def export_clienti_pdf():
        _richiedi_lettura("clienti.leggi")
        gc = loader_clienti_visibili(get_clienti)()
        testo = request.args.get("q", "").strip()
        tipo_f = request.args.get("tipo")
        stato_f = request.args.get("stato", "ATTIVO")
        try:
            tipo = TipoCliente(tipo_f) if tipo_f else None
            stato = StatoCliente(stato_f) if stato_f else None
            clienti = gc.cerca(testo=testo, tipo=tipo, stato=stato) if testo else gc.tutti(stato=stato, tipo=tipo)
            studio_nome = os.getenv("PCT_STUDIO_NOME", "Studio Legale")
            mesi_it = [
                "Gennaio",
                "Febbraio",
                "Marzo",
                "Aprile",
                "Maggio",
                "Giugno",
                "Luglio",
                "Agosto",
                "Settembre",
                "Ottobre",
                "Novembre",
                "Dicembre",
            ]
            oggi = date.today()
            mese_label = f"{mesi_it[oggi.month - 1]} {oggi.year}"
            titolo = f"Elenco Clienti — {mese_label}"
            nome_file = f"clienti_{date.today().isoformat()}.pdf"
            response = _pdf_response(lista_clienti_pdf, [c.to_dict() for c in clienti], nome_file, titolo=titolo, studio_nome=studio_nome)
            audit("clienti.export_pdf")
            return response
        except Exception as e:
            app.logger.exception("Errore export_clienti_pdf: %s", e)
            flash(f"Impossibile generare il PDF: {e}", "danger")
            return redirect(url_for("lista_clienti"))

    def _scadenze_da_esportare() -> list:
        if "vista" in request.args:
            from web.services.scadenziario_export_filtri import scadenze_visibili_filtrate

            risultati, _ = scadenze_visibili_filtrate(get_scadenziario(), get_fascicoli, g.get("utente_corrente"), request.args)
            return risultati
        gs = get_scadenziario()
        gf = get_fascicoli()
        id_fascicolo = request.args.get("id_fascicolo", "").strip()
        scadenze = gs.tutte(
            tipo=_enum_export(TipoTermine, request.args.get("tipo", "")),
            priorita=_enum_export(PrioritaTermine, request.args.get("priorita", "")),
            id_fascicolo=id_fascicolo,
            solo_aperte=request.args.get("stato", "aperte") != "tutte",
        )
        fascicoli_visibili = {"": True}
        for fid in {scadenza.id_fascicolo for scadenza in scadenze if scadenza.id_fascicolo}:
            fascicolo = gf.get(fid)
            fascicoli_visibili[fid] = bool(
                fascicolo and (not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente))
            )
        return [scadenza for scadenza in scadenze if fascicoli_visibili.get(scadenza.id_fascicolo or "")]

    @app.route("/scadenziario/export.csv")
    def export_scadenziario_csv():
        _richiedi_lettura("scadenziario.leggi")
        scadenze = _scadenze_da_esportare()
        righe = []
        for s in scadenze:
            d = s.to_dict() if hasattr(s, "to_dict") else vars(s)
            righe.append(
                {
                    "titolo": d.get("titolo", ""),
                    "tipo": d.get("tipo", ""),
                    "data_scadenza": d.get("data_scadenza", ""),
                    "priorita": d.get("priorita", ""),
                    "stato": d.get("stato", ""),
                    "perentorio": d.get("perentorio", ""),
                    "id_fascicolo": d.get("id_fascicolo", ""),
                    "giorni_preavviso": str(d.get("giorni_preavviso", "")),
                    "completata_il": d.get("completata_il", ""),
                    "note": d.get("note", ""),
                }
            )
        audit("scadenziario.export_csv")
        return _csv_response(righe, f"scadenziario_{date.today().isoformat()}.csv")

    @app.route("/fascicoli/<id_fasc>/pdf")
    def fascicolo_pdf_export(id_fasc):
        _richiedi_lettura("fascicoli.leggi")
        fasc = get_fascicoli().get(id_fasc)
        if not fasc:
            flash("Fascicolo non trovato.", "warning")
            return redirect(url_for("lista_fascicoli"))
        if fasc.id_cliente and not cliente_visibile(fasc.id_cliente):
            abort(404)
        studio_nome = os.getenv("PCT_STUDIO_NOME", "Studio Legale")
        nome_file = f"fascicolo_{fasc.numero or id_fasc}.pdf".replace("/", "-").replace(" ", "_")
        response = _pdf_response(fascicolo_pdf, fasc.to_dict(), nome_file, studio_nome=studio_nome)
        audit("fascicoli.esporta_pdf", risorsa_tipo="fascicolo", risorsa_id=id_fasc)
        return response

    @app.route("/scadenziario/pdf")
    def scadenziario_pdf_export():
        _richiedi_lettura("scadenziario.leggi")
        lista = _scadenze_da_esportare()
        studio_nome = os.getenv("PCT_STUDIO_NOME", "Studio Legale")
        mese_label = date.today().strftime("%B %Y").capitalize()
        titolo_pdf = f"Scadenziario — {mese_label}"
        dati = [
            {
                "scadenza": s.data_scadenza,
                "titolo": s.titolo,
                "tipo": s.tipo.value if hasattr(s.tipo, "value") else str(s.tipo),
                "fascicolo": s.id_fascicolo or "",
                "priorita": s.priorita.value if hasattr(s.priorita, "value") else str(s.priorita),
                "perentorio": s.perentorio,
            }
            for s in lista
        ]
        nome_file = f"scadenziario_{date.today().isoformat()}.pdf"
        response = _pdf_response(scadenze_pdf, dati, nome_file, titolo=titolo_pdf, studio_nome=studio_nome)
        audit("scadenziario.esporta_pdf")
        return response
