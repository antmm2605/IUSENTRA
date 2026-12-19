"""
web/blueprints/fatturazione.py — Gestione parcelle / fatturazione.

URL base: /fatturazione/
Richiede autenticazione tramite g.utente_corrente (gestita da app.py).
"""
from __future__ import annotations

import io
import html
from datetime import date

from flask import (Blueprint, abort, flash, g, redirect,
                   request, send_file, url_for, current_app)

from web.helpers import get_clienti, get_fascicoli, get_fatturazione as _shared_get_fatturazione, get_pagamenti, get_preventivi as _shared_get_preventivi
from pct.economico_context import (
    dump_log_calcolo,
    riepilogo_contesto_economico,
    sincronizza_contesto_economico,
)
from pct.formatting import format_date_it, format_datetime_it, format_euro_it
from web.blueprints.react_shell import render_react_shell_response

fatturazione = Blueprint("fatturazione", __name__, url_prefix="/fatturazione")


# ---------------------------------------------------------------- helpers

def _get_gf():
    return _shared_get_fatturazione()


def _get_gp():
    return _shared_get_preventivi()


def _tenant_fatturazione_config() -> dict:
    """Restituisce identità e coordinate del solo studio autenticato."""

    core_runtime = current_app.extensions.get("core_runtime", {}) or {}
    config_getter = core_runtime.get("get_config_studio")
    if not callable(config_getter):
        raise RuntimeError("Configurazione dello studio non disponibile.")
    studio_config = config_getter().config
    pagamenti_config = get_pagamenti().config
    from web.services.react_fatturazione_bridge import build_fatturazione_runtime_config

    return build_fatturazione_runtime_config(studio_config, pagamenti_config)


def _richiedi_login(f):
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not g.get("utente_corrente"):
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def _scrittura_negata(id_cliente: str = "", id_fascicolo: str = ""):
    """Rifiuto delle scritture sulle parcelle.

    Creare, cambiare stato ed eliminare richiedono ``fatturazione.scrivi`` (non esiste un
    permesso di sola eliminazione nell'area); il cliente della parcella deve essere
    visibile all'utente. Base: art. 32 GDPR, art. 2-quaterdecies D.Lgs. 196/2003.
    """
    from web.services.permessi_route import cliente_non_visibile, fascicolo_non_visibile, permesso_negato

    negato = permesso_negato(
        "fatturazione.scrivi", "Non hai il permesso per creare, modificare o eliminare le parcelle.",
        url_for("fatturazione.lista"),
    )
    if negato is not None:
        return negato
    negato = cliente_non_visibile(id_cliente, "Parcella non disponibile.", url_for("fatturazione.lista"))
    if negato is not None:
        return negato
    return fascicolo_non_visibile(id_fascicolo, url_for("fatturazione.lista"))


def _float_prefill(value, default=0.0):
    try:
        return float(value or default)
    except (TypeError, ValueError):
        return default


def _voci_prefill_da_preventivo(preventivo) -> list[dict]:
    return [
        {
            "descrizione": voce.descrizione,
            "quantita": "1",
            "prezzo_unitario": f"{float(voce.importo):.2f}",
        }
        for voce in getattr(preventivo, "voci", []) or []
        if getattr(voce, "descrizione", "").strip()
    ]


def _contesto_parcella_da_preventivo(preventivo) -> str:
    data = sincronizza_contesto_economico(getattr(preventivo, "log_calcolo", None))
    data["source"] = "parcella_da_preventivo"
    data["source_label"] = "Parcella derivata da preventivo"
    data["documento_origine"] = {
        "tipo": "preventivo",
        "id": preventivo.id,
        "numero": preventivo.numero,
    }
    data.setdefault("oggetto", preventivo.oggetto)
    data.setdefault("id_pratica", preventivo.id_pratica)
    data.setdefault("area_pratica", preventivo.area_pratica)
    data.setdefault("tipo_compenso", preventivo.tipo_compenso)
    data.setdefault("tipo_procedimento", preventivo.tipo_procedimento)
    data.setdefault("valore_controversia", preventivo.valore_controversia)
    data.setdefault("complessita", preventivo.complessita)
    if not isinstance(data.get("compenso_a_tempo"), dict) or not data.get("compenso_a_tempo"):
        if str(getattr(preventivo, "tipo_compenso", "") or "").strip() == "COMPENSO_A_TEMPO_DM55_ART22BIS":
            data["compenso_a_tempo"] = {
                "source": "COMPENSO_A_TEMPO_DM55_ART22BIS",
                "source_label": "Compenso a tempo ex art. 22-bis D.M. 55/2014",
                "tariffa_oraria": float(getattr(preventivo, "tariffa_oraria", 0.0) or 0.0),
                "ore_fatturabili": float(getattr(preventivo, "ore_fatturabili_calcolate", 0.0) or 0.0),
                "criterio_arrotondamento": getattr(preventivo, "criterio_arrotondamento_orario", ""),
                "compenso_base": float(getattr(preventivo, "compenso_orario_base", 0.0) or 0.0),
                "warnings": list(getattr(preventivo, "warning_compenso_orario", []) or []),
            }
    return dump_log_calcolo(data)


def _prefill_base():
    return {
        "origine": request.args.get("origine", "").strip(),
        "descrizione": request.args.get("descrizione", "").strip(),
        "quantita": request.args.get("quantita", "1").strip() or "1",
        "importo": request.args.get("importo", "").strip(),
        "note": request.args.get("note", "").strip(),
        "applica_cassa": request.args.get("applica_cassa", "1") != "0",
        "applica_iva": request.args.get("applica_iva", "1") != "0",
        "applica_ritenuta": request.args.get("applica_ritenuta", "0") == "1",
        "applica_bollo": request.args.get("applica_bollo", "0") == "1",
        "id_preventivo": request.args.get("id_preventivo", "").strip(),
        "id_pratica": request.args.get("id_pratica", "").strip(),
        "area_pratica": request.args.get("area_pratica", "").strip(),
        "tipo_compenso": request.args.get("tipo_compenso", "").strip(),
        "tipo_procedimento": request.args.get("tipo_procedimento", "").strip(),
        "valore_controversia": request.args.get("valore_controversia", "").strip(),
        "complessita": request.args.get("complessita", "").strip(),
        "log_calcolo": request.args.get("log_calcolo", "").strip(),
    }


# ================================================================ LISTA

@fatturazione.route("/", methods=["GET"])
@_richiedi_login
def lista():
    gf = _get_gf()
    gf.aggiorna_scadute()
    # Archivio: pagina React (FatturazionePage); restano gli stati aggiornati come prima.
    return render_react_shell_response("fatturazione")


# ================================================================ NUOVA PARCELLA

@fatturazione.route("/nuova", methods=["GET", "POST"])
@fatturazione.route("/nuova/<id_cliente>", methods=["GET", "POST"])
@_richiedi_login
def nuova(id_cliente: str = ""):
    gf_parc = _get_gf()
    nuova_url = url_for("fatturazione.nuova", id_cliente=id_cliente) if id_cliente else url_for("fatturazione.nuova")
    gp_prev = _get_gp()

    if request.method == "POST":
        from pct.fatturazione import VoceParcella
        f = request.form

        if (negato := _scrittura_negata(f.get("id_cliente", "").strip(), f.get("id_fascicolo", "").strip())) is not None:
            return negato
        id_cliente = f.get("id_cliente", "").strip()
        if not id_cliente:
            flash("Seleziona un cliente.", "danger")
            return redirect(nuova_url)

        # Raccogli voci
        descrizioni = f.getlist("voce_descr[]")
        quantita    = f.getlist("voce_qty[]")
        prezzi      = f.getlist("voce_prezzo[]")
        voci = []
        for desc, qty, prezzo in zip(descrizioni, quantita, prezzi):
            desc = desc.strip()
            if not desc:
                continue
            try:
                voci.append(VoceParcella(
                    descrizione=desc,
                    quantita=float(qty or 1),
                    prezzo_unitario=float(prezzo or 0),
                ))
            except (ValueError, TypeError):
                pass

        if not voci:
            flash("Aggiungi almeno una voce.", "danger")
            return redirect(nuova_url)

        # Dati studio da config
        cfg = _tenant_fatturazione_config()
        scade_il = f.get("data_scadenza", "").strip() or None
        note = f.get("note", "").strip()
        origine = f.get("origine", "").strip()
        id_preventivo = f.get("id_preventivo", "").strip() or None
        log_calcolo = f.get("log_calcolo", "").strip() or None
        if id_preventivo and not log_calcolo:
            preventivo = gp_prev.get_preventivo(id_preventivo)
            if preventivo:
                log_calcolo = _contesto_parcella_da_preventivo(preventivo)
        p = gf_parc.crea(
            id_cliente=id_cliente,
            voci=voci,
            creato_da=g.utente_corrente.username if g.utente_corrente else "",
            id_fascicolo=f.get("id_fascicolo", "").strip() or None,
            data_emissione=f.get("data_emissione") or date.today().isoformat(),
            data_scadenza=scade_il,
            applica_iva=bool(f.get("applica_iva")),
            applica_cassa=bool(f.get("applica_cassa")),
            applica_ritenuta=bool(f.get("applica_ritenuta")),
            applica_bollo=True if f.get("applica_bollo") else None,
            note=note,
            origine=origine,
            id_preventivo=id_preventivo,
            id_pratica=f.get("id_pratica", "").strip(),
            area_pratica=f.get("area_pratica", "").strip(),
            tipo_compenso=f.get("tipo_compenso", "").strip(),
            tipo_procedimento=f.get("tipo_procedimento", "").strip(),
            valore_controversia=_float_prefill(f.get("valore_controversia"), 0.0),
            complessita=f.get("complessita", "").strip(),
            log_calcolo=log_calcolo,
            studio_piva=cfg.get("STUDIO_PIVA", ""),
            studio_cf=cfg.get("STUDIO_CF", ""),
            studio_indirizzo=cfg.get("STUDIO_INDIRIZZO", ""),
            studio_iban=cfg.get("STUDIO_IBAN", ""),
        )
        flash(f"Parcella {p.numero} creata.", "success")
        from_cliente = f.get("from_cliente", "")
        if from_cliente:
            from flask import url_for as _url_for
            return redirect(_url_for("cartella_cliente", id_cliente=from_cliente))
        return redirect(url_for("fatturazione.dettaglio", id_parcella=p.id))
    # Pagina React (FatturazionePage): la vista Jinja è stata tolta.
    return render_react_shell_response("fatturazione/nuova")


@fatturazione.route("/da-preventivo/<id_preventivo>", methods=["GET"])
@_richiedi_login
def da_preventivo(id_preventivo: str):
    preventivo = _get_gp().get_preventivo(id_preventivo)
    if not preventivo:
        abort(404)
    params = {"id_preventivo": preventivo.id, "origine": "preventivo"}
    if preventivo.id_cliente:
        params["id_cliente"] = preventivo.id_cliente
    if preventivo.id_fascicolo:
        params["id_fascicolo"] = preventivo.id_fascicolo
    return redirect(url_for("fatturazione.nuova", **params))


# ================================================================ DETTAGLIO

@fatturazione.route("/<id_parcella>", methods=["GET"])
@_richiedi_login
def dettaglio(id_parcella: str):
    gf = _get_gf()
    p = gf.get(id_parcella)
    if not p:
        abort(404)
    # Scheda della parcella: FatturazionePage React la apre da ?id_parcella=.
    return redirect(url_for("fatturazione.lista", id_parcella=id_parcella))


# ================================================================ CAMBIA STATO

@fatturazione.route("/<id_parcella>/stato", methods=["POST"])
@_richiedi_login
def cambia_stato(id_parcella: str):
    from pct.fatturazione import StatoParcella
    if (negato := _scrittura_negata()) is not None:
        return negato
    gf = _get_gf()
    p = gf.get(id_parcella)
    if not p:
        abort(404)
    if (negato := _scrittura_negata(p.id_cliente)) is not None:
        return negato
    stato_str = request.form.get("stato", "")
    try:
        nuovo_stato = StatoParcella(stato_str)
    except ValueError:
        flash("Stato non valido.", "danger")
        return redirect(url_for("fatturazione.dettaglio", id_parcella=id_parcella))
    metodo = request.form.get("metodo_pagamento", "").strip() or None
    data_pag = request.form.get("data_pagamento", "").strip() or None
    gf.cambia_stato(id_parcella, nuovo_stato, data_pagamento=data_pag, metodo_pagamento=metodo)
    flash(f"Stato aggiornato: {nuovo_stato.value}.", "success")
    return redirect(url_for("fatturazione.dettaglio", id_parcella=id_parcella))


# ================================================================ ELIMINA

@fatturazione.route("/<id_parcella>/elimina", methods=["POST"])
@_richiedi_login
def elimina(id_parcella: str):
    if (negato := _scrittura_negata()) is not None:
        return negato
    gf = _get_gf()
    p = gf.get(id_parcella)
    if not p:
        abort(404)
    if (negato := _scrittura_negata(p.id_cliente)) is not None:
        return negato
    gf.elimina(id_parcella)
    flash("Parcella eliminata.", "success")
    return redirect(url_for("fatturazione.lista"))


# ================================================================ PDF

def _documento_fatturazione_leggibile(id_parcella: str):
    from web.services.clienti_visibilita import cliente_visibile

    user = g.get("utente_corrente")
    if not user or not user.ha_permesso("fatturazione.leggi"):
        abort(403)
    documento = _get_gf().get(id_parcella)
    if not documento or (documento.id_cliente and not cliente_visibile(documento.id_cliente)):
        abort(404)
    fascicolo = None
    if documento.id_fascicolo:
        if not user.ha_permesso("fascicoli.leggi"):
            abort(404)
        fascicolo = get_fascicoli().get(documento.id_fascicolo)
        if not fascicolo or (fascicolo.id_cliente and fascicolo.id_cliente != documento.id_cliente):
            abort(404)
    return documento, fascicolo


@fatturazione.route("/<id_parcella>/pdf", methods=["GET"])
@_richiedi_login
def pdf(id_parcella: str):
    p, fascicolo = _documento_fatturazione_leggibile(id_parcella)
    cliente = get_clienti().get(p.id_cliente)
    tenant_config = _tenant_fatturazione_config()
    buf = _genera_pdf(p, cliente, fascicolo, tenant_config)
    personalized = p.dati_personalizzati if isinstance(getattr(p, "dati_personalizzati", None), dict) else {}
    document_snapshot = personalized.get("document") if isinstance(personalized.get("document"), dict) else {}
    is_proforma = str(document_snapshot.get("documento_operativo") or "").strip().upper() == "PROFORMA"
    # La consultazione del PDF non emette una fattura né una ricevuta di incasso.
    file_prefix = "proforma" if is_proforma else "parcella"
    nome_file = f"{file_prefix}_{p.numero.replace('/', '-')}.pdf"
    download = (request.args.get("download") or "").strip().lower() in {"1", "true", "yes", "download"}
    from web.services.react_fatturazione_pdf_preview import fatturazione_pdf_preview_response
    preview = fatturazione_pdf_preview_response(buf.getvalue(), nome_file)
    if preview is not None and not download:
        return preview
    return send_file(buf, mimetype="application/pdf",
                     as_attachment=download, download_name=nome_file)


# ================================================================ XML FatturaPA

@fatturazione.route("/<id_parcella>/xml", methods=["GET"])
@_richiedi_login
def xml_fattura_pa(id_parcella: str):
    """Genera e scarica il file XML FatturaPA 1.2 per la parcella."""
    from flask import jsonify
    from pct.fattura_pa import FatturaPAValidationError
    from web.services.react_fatturazione_archive_actions import _is_proforma, _xml_bytes
    p, _ = _documento_fatturazione_leggibile(id_parcella)
    if _is_proforma(p):
        return jsonify(ok=False, message="La proforma non è una fattura elettronica: conferma il documento prima di preparare l’XML."), 409
    cliente = get_clienti().get(p.id_cliente)
    cfg = _tenant_fatturazione_config()
    try:
        xml_bytes, nome = _xml_bytes(p, cliente, cfg)
    except FatturaPAValidationError as exc:
        return jsonify(ok=False, message=str(exc), errors={"xml": str(exc)}), 422
    return send_file(
        io.BytesIO(xml_bytes),
        mimetype="application/xml",
        as_attachment=True,
        download_name=nome,
    )


# ================================================================ FASCICOLI per cliente (AJAX)

@fatturazione.route("/ajax/fascicoli/<id_cliente>")
@_richiedi_login
def ajax_fascicoli(id_cliente: str):
    from flask import jsonify
    fascicoli = [f for f in get_fascicoli().tutti() if f.id_cliente == id_cliente]
    return jsonify([{"id": f.id, "titolo": f.titolo,
                     "numero_rg": f.numero_rg or ""} for f in fascicoli])


# ================================================================ Generazione PDF

def _genera_pdf(p, cliente, fascicolo, config, audit_proof: dict | None = None) -> io.BytesIO:
    """Genera PDF professionale con ReportLab."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib import colors
        from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                        Table, TableStyle, HRFlowable)
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_RIGHT, TA_CENTER, TA_LEFT
        from pct.pdf_style import pdf_table_header_style
    except ImportError:
        # Fallback: testo semplice
        buf = io.BytesIO()
        buf.write(f"Parcella {p.numero}\nTotale: {format_euro_it(p.totale)}".encode())
        buf.seek(0)
        return buf

    PRIMARY   = colors.HexColor("#1a3a5c")
    ACCENT    = colors.HexColor("#c8972b")
    LIGHT_BG  = colors.HexColor("#f4f6fa")
    GRAY_TEXT = colors.HexColor("#6b7280")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                             leftMargin=20*mm, rightMargin=20*mm,
                             topMargin=20*mm, bottomMargin=20*mm)

    styles = getSampleStyleSheet()
    style_body = ParagraphStyle("body", parent=styles["Normal"],
                                fontSize=9, leading=13, textColor=colors.black)
    style_small = ParagraphStyle("small", parent=styles["Normal"],
                                 fontSize=7.5, leading=11, textColor=GRAY_TEXT)
    style_h1 = ParagraphStyle("h1", parent=styles["Normal"],
                               fontSize=22, leading=26, textColor=PRIMARY,
                               fontName="Helvetica-Bold")
    style_h2 = ParagraphStyle("h2", parent=styles["Normal"],
                               fontSize=11, leading=14, textColor=PRIMARY,
                               fontName="Helvetica-Bold")
    style_right = ParagraphStyle("right", parent=style_body, alignment=TA_RIGHT)
    style_bold  = ParagraphStyle("bold", parent=style_body, fontName="Helvetica-Bold")

    personalized = p.dati_personalizzati if isinstance(getattr(p, "dati_personalizzati", None), dict) else {}
    studio_snapshot = personalized.get("studio") if isinstance(personalized.get("studio"), dict) else {}
    payment_snapshot = personalized.get("payment") if isinstance(personalized.get("payment"), dict) else {}
    document_snapshot = personalized.get("document") if isinstance(personalized.get("document"), dict) else {}
    studio_nome = studio_snapshot.get("nome_denominazione") or config.get("STUDIO_NOME", "Studio legale")
    studio_piva = studio_snapshot.get("partita_iva") or p.studio_piva or config.get("STUDIO_PIVA", "")
    studio_cf = studio_snapshot.get("codice_fiscale") or p.studio_cf or config.get("STUDIO_CF", "")
    studio_ind = studio_snapshot.get("indirizzo_completo") or studio_snapshot.get("indirizzo") or p.studio_indirizzo or config.get("STUDIO_INDIRIZZO", "")
    studio_iban = payment_snapshot.get("iban") or p.studio_iban or config.get("STUDIO_IBAN", "")
    studio_banca = payment_snapshot.get("istituto_finanziario") or config.get("STUDIO_BANCA", "")
    beneficiario = payment_snapshot.get("beneficiario") or studio_nome
    operation = str(document_snapshot.get("documento_operativo") or "FATTURA").strip().upper()
    document_title = {
        "PROFORMA": "PROFORMA",
        "NOTA_CREDITO": "NOTA DI CREDITO",
    }.get(operation, "FATTURA")
    if str(getattr(p.stato, "value", p.stato)).upper() == "BOZZA" and operation != "PROFORMA":
        document_title += " · BOZZA"

    def safe(value: object) -> str:
        return html.escape(str(value or ""), quote=True)

    nome_cliente = cliente.nome_completo if cliente else "Cliente sconosciuto"
    cf_piva_cliente = ""
    if cliente:
        if cliente.codice_fiscale:
            cf_piva_cliente += f"C.F. {cliente.codice_fiscale}"
        if hasattr(cliente, "partita_iva") and cliente.partita_iva:
            sep = " / " if cf_piva_cliente else ""
            cf_piva_cliente += f"{sep}P.IVA {cliente.partita_iva}"

    story = []

    # ---- Header: studio a sinistra, "PARCELLA" a destra
    header_data = [[
        Paragraph(f"<b>{safe(studio_nome)}</b>", style_h2),
        Paragraph(document_title, ParagraphStyle(
            "parctit", parent=style_h1, alignment=TA_RIGHT, fontSize=18)),
    ]]
    header_tbl = Table(header_data, colWidths=["60%", "40%"])
    header_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(header_tbl)

    # Studio info + Numero parcella
    info_left = []
    if studio_ind:
        info_left.append(Paragraph(studio_ind, style_small))
    if studio_piva:
        info_left.append(Paragraph(f"P.IVA {studio_piva}", style_small))
    if studio_cf:
        info_left.append(Paragraph(f"C.F. {studio_cf}", style_small))

    data_emissione_label = format_date_it(p.data_emissione) or str(p.data_emissione or "")
    data_scadenza_label = format_date_it(p.data_scadenza) if p.data_scadenza else ""
    n_str   = f"<b>N. {getattr(p, 'numero_visibile', '') or p.numero}</b>"
    dt_str  = f"Data: {data_emissione_label}"
    sc_str  = f"Scadenza: {data_scadenza_label}" if data_scadenza_label else ""

    info_right = [
        Paragraph(n_str, ParagraphStyle("nr", parent=style_body,
                                        alignment=TA_RIGHT, fontName="Helvetica-Bold", fontSize=11)),
        Paragraph(dt_str, ParagraphStyle("dt", parent=style_small, alignment=TA_RIGHT)),
    ]
    if sc_str:
        info_right.append(Paragraph(sc_str, ParagraphStyle("sc", parent=style_small, alignment=TA_RIGHT)))

    info_data = [[
        [x for x in info_left] or [Paragraph("", style_small)],
        info_right,
    ]]
    # Flatten: reportlab Table accetta Flowable nei contenuti se usiamo liste
    info_tbl = Table(
        [[Paragraph("\n".join([studio_ind, f"P.IVA {studio_piva}" if studio_piva else "",
                                f"C.F. {studio_cf}" if studio_cf else ""]).strip(), style_small),
          Paragraph(f"<b>N. {getattr(p, 'numero_visibile', '') or p.numero}</b><br/>{dt_str}<br/>{sc_str}", ParagraphStyle(
              "infori", parent=style_small, alignment=TA_RIGHT))]],
        colWidths=["60%", "40%"]
    )
    info_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(Spacer(1, 4*mm))
    story.append(info_tbl)
    story.append(Spacer(1, 4*mm))
    story.append(HRFlowable(width="100%", thickness=2, color=PRIMARY))
    story.append(Spacer(1, 4*mm))

    # ---- Destinatario
    story.append(Paragraph("Spettabile", style_small))
    story.append(Paragraph(f"<b>{nome_cliente}</b>", style_h2))
    if cf_piva_cliente:
        story.append(Paragraph(cf_piva_cliente, style_small))
    if fascicolo:
        story.append(Spacer(1, 2*mm))
        story.append(Paragraph(
            f"Rif. pratica: {fascicolo.titolo}" + (f" · RG {fascicolo.numero_rg}" if fascicolo.numero_rg else ""),
            style_small))
    story.append(Spacer(1, 6*mm))

    # ---- Voci
    story.append(Paragraph("Prestazioni professionali", style_h2))
    story.append(Spacer(1, 2*mm))

    voci_data = [
        [Paragraph("<b>Descrizione</b>", style_bold),
         Paragraph("<b>Q.tà</b>", ParagraphStyle("qb", parent=style_bold, alignment=TA_RIGHT)),
         Paragraph("<b>Prezzo unit.</b>", ParagraphStyle("pb", parent=style_bold, alignment=TA_RIGHT)),
         Paragraph("<b>Importo</b>", ParagraphStyle("ib", parent=style_bold, alignment=TA_RIGHT))],
    ]
    for v in p.voci:
        voci_data.append([
            Paragraph(v.descrizione, style_body),
            Paragraph(f"{v.quantita:g}", ParagraphStyle("qv", parent=style_body, alignment=TA_RIGHT)),
            Paragraph(format_euro_it(v.prezzo_unitario), ParagraphStyle("pv", parent=style_body, alignment=TA_RIGHT)),
            Paragraph(format_euro_it(v.importo), ParagraphStyle("iv", parent=style_body, alignment=TA_RIGHT)),
        ])

    voci_tbl = Table(voci_data, colWidths=["55%", "10%", "17.5%", "17.5%"])
    voci_tbl.setStyle(TableStyle([
        *pdf_table_header_style(),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e5e7eb")),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(voci_tbl)
    story.append(Spacer(1, 4*mm))

    # ---- Riepilogo importi
    rows = []
    if p.spese_generali:
        rows.append([f"Spese generali ({p.percentuale_spese_generali:g} %)", format_euro_it(p.spese_generali)])
    rows.append(["Imponibile", format_euro_it(p.imponibile)])
    if p.applica_cassa:
        rows.append(["Contributo Cassa Forense (4 %)", format_euro_it(p.cassa_forense)])
    if p.iva_applicabile:
        rows.append([f"IVA {p.aliquota_iva:g} % su {format_euro_it(p.base_iva)}", format_euro_it(p.iva)])
    if p.bollo > 0:
        label_bollo = p.bollo_etichetta + (" a carico dello studio (non addebitato)" if p.bollo_addebitato == 0 else " addebitato")
        rows.append([label_bollo, format_euro_it(p.bollo)])
    if p.applica_ritenuta:
        rows.append(["Ritenuta d'acconto (20 %)", f"- {format_euro_it(p.ritenuta)}"])
    rows.append(["TOTALE", format_euro_it(p.totale)])

    riepilogo_data = [
        [Paragraph(label, ParagraphStyle(
            "rlbl", parent=style_body,
            fontName="Helvetica-Bold" if label == "TOTALE" else "Helvetica",
            textColor=PRIMARY if label == "TOTALE" else colors.black,
            fontSize=11 if label == "TOTALE" else 9)),
         Paragraph(valore, ParagraphStyle(
            "rval", parent=style_body, alignment=TA_RIGHT,
            fontName="Helvetica-Bold" if label == "TOTALE" else "Helvetica",
            textColor=PRIMARY if label == "TOTALE" else colors.black,
            fontSize=11 if label == "TOTALE" else 9))]
        for label, valore in rows
    ]

    rie_tbl = Table(riepilogo_data, colWidths=["75%", "25%"])
    rie_tbl.setStyle(TableStyle([
        ("LINEABOVE", (0, -1), (-1, -1), 1.5, PRIMARY),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
    ]))
    story.append(rie_tbl)
    if p.regime_fiscale == "RF19":
        story.append(Spacer(1, 2*mm))
        story.append(Paragraph("Regime forfettario RF19 · Operazione non soggetta a IVA (N2.2).", style_small))
    elif p.regime_fiscale == "RF02":
        story.append(Spacer(1, 2*mm))
        story.append(Paragraph("Regime dei contribuenti minimi RF02 · Operazione non soggetta a IVA (N2.2).", style_small))
    story.append(Spacer(1, 6*mm))

    calc_summary = riepilogo_contesto_economico(p.log_calcolo)
    if calc_summary:
        story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_TEXT))
        story.append(Spacer(1, 3*mm))
        story.append(Paragraph("Tracciabilita del calcolo", style_h2))
        meta_rows = []
        if calc_summary.get("source_label"):
            meta_rows.append(f"<b>Origine:</b> {calc_summary['source_label']}")
        if calc_summary.get("pratica_label"):
            meta_rows.append(f"<b>Tipologia:</b> {calc_summary['pratica_label']}")
        regola_label = calc_summary.get("regola_tariffaria_label") or calc_summary.get("regola_tariffaria")
        if regola_label:
            meta_rows.append(f"<b>Regola:</b> {regola_label}")
        if calc_summary.get("grado_sede"):
            meta_rows.append(f"<b>Grado / sede:</b> {calc_summary['grado_sede']}")
        if calc_summary.get("scaglione"):
            meta_rows.append(f"<b>Scaglione:</b> {calc_summary['scaglione']}")
        if calc_summary.get("complessita"):
            meta_rows.append(f"<b>Complessita:</b> {calc_summary['complessita']}")
        audit = calc_summary.get("audit_tariffario") or {}
        if audit.get("compliance_label"):
            audit_parts = [f"<b>Conformita tariffaria:</b> {audit['compliance_label']}"]
            if audit.get("table_code"):
                table_label = str(audit.get("table_label") or "").strip()
                audit_parts.append(
                    f"Tabella {audit['table_code']}" + (f" - {table_label}" if table_label else "")
                )
            if audit.get("compliance_note"):
                audit_parts.append(str(audit["compliance_note"]))
            meta_rows.append(" - ".join(part for part in audit_parts if part))
        if calc_summary.get("adr_accordo"):
            meta_rows.append("<b>ADR:</b> accordo finale con maggiorazioni normative applicate")
        elif calc_summary.get("adr_enabled"):
            meta_rows.append("<b>ADR:</b> procedura con logica parametrica dedicata")
        if calc_summary.get("variazioni_fasi"):
            meta_rows.append(
                "<b>Variazioni:</b> "
                + " · ".join(row["label"] for row in calc_summary["variazioni_fasi"])
            )
        if calc_summary.get("riferimenti_normativi"):
            meta_rows.append(
                "<b>Riferimenti:</b> "
                + " · ".join(calc_summary["riferimenti_normativi"][:3])
            )
        for row in meta_rows:
            story.append(Paragraph(row, style_small))
        story.append(Spacer(1, 4*mm))

    if audit_proof:
        story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_TEXT))
        story.append(Spacer(1, 3*mm))
        story.append(Paragraph("Tracciabilità e prove", style_h2))
        story.append(Paragraph(f"<b>Evento:</b> {audit_proof.get('event_id', '')}", style_small))
        story.append(Paragraph(f"<b>Hash evento:</b> {audit_proof.get('event_hash', '')}", style_small))
        story.append(Paragraph(
            f"<b>Data e ora italiana:</b> {format_datetime_it(audit_proof.get('event_ts_utc', ''), include_timezone=True)}",
            style_small,
        ))
        story.append(Paragraph("<b>Tipo evento:</b> ricevuta cliente emessa", style_small))
        story.append(Paragraph(f"<b>Snapshot:</b> {audit_proof.get('snapshot_status', 'Inclusione snapshot in attesa')}", style_small))
        if audit_proof.get("proof_href"):
            story.append(Paragraph(f"<b>Scarica prova:</b> {audit_proof['proof_href']}", style_small))
        story.append(Spacer(1, 4*mm))

    # ---- Pagamento
    if studio_iban or p.note:
        story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_TEXT))
        story.append(Spacer(1, 3*mm))
        if studio_iban:
            story.append(Paragraph(
                f"<b>IBAN:</b> {safe(studio_iban)}", style_body))
            if beneficiario:
                story.append(Paragraph(f"<b>Intestatario:</b> {safe(beneficiario)}", style_body))
            if studio_banca:
                story.append(Paragraph(f"<b>Banca:</b> {safe(studio_banca)}", style_body))
        if p.data_scadenza:
            story.append(Paragraph(
                f"Si prega di effettuare il pagamento entro il <b>{data_scadenza_label}</b>.",
                style_body))
        if p.note:
            story.append(Spacer(1, 2*mm))
            story.append(Paragraph(p.note, style_small))

    # ---- Footer
    story.append(Spacer(1, 8*mm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=GRAY_TEXT))
    story.append(Spacer(1, 2*mm))
    footer_txt = studio_nome
    if studio_piva:
        footer_txt += f" — P.IVA {studio_piva}"
    story.append(Paragraph(footer_txt, ParagraphStyle(
        "footer", parent=style_small, alignment=TA_CENTER)))

    doc.build(story)
    buf.seek(0)
    return buf
