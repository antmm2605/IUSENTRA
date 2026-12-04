"""Shared helpers for fascicolo document bootstrap routes."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from html import escape
from pathlib import Path
from typing import Any

from flask import Response, abort, current_app, g, redirect, request, send_file, url_for

from pct.fascicoli import TipoDocumento
from pct.fascicolo_document_catalog import catalog_tipo_documento_per_nome

PREVIEW_EXTENSIONS = (
    ".xml.p7m",
    ".eml.p7m",
    ".txt.p7m",
    ".pdf.p7m",
    ".xml",
    ".eml",
    ".txt",
    ".pdf",
    ".p7m",
    ".tsd",
    ".m7m",
)


def contenuto_allegato_con_impronta(
    percorso: Path | None, contenuto: bytes | None, impronta: str | None,
) -> bytes | None:
    if impronta is None:
        return contenuto
    from web.services.document_ocr_documento import MAX_DOCUMENTO_BYTES

    if not re.fullmatch(r"[a-f0-9]{64}", impronta):
        abort(400)
    if percorso is not None:
        try:
            with Path(percorso).open("rb") as allegato:
                contenuto = allegato.read(MAX_DOCUMENTO_BYTES + 1)
        except OSError:
            abort(409, description="L’allegato non è più disponibile. Riaprilo in Lex.")
    if contenuto is None or len(contenuto) > MAX_DOCUMENTO_BYTES:
        abort(413)
    if sha256(contenuto).hexdigest() != impronta:
        abort(Response("L’allegato è cambiato. Riaprilo in Lex.", status=409, mimetype="text/plain"))
    return contenuto


def estrai_pdf_da_raw(data: bytes) -> bytes | None:
    idx = data.find(b"%PDF")
    if idx < 0:
        return None
    eof_idx = data.rfind(b"%%EOF")
    if eof_idx > idx:
        return data[idx : eof_idx + 5]
    return data[idx:]


def nome_documento_operativo(documento: Any, percorso: Path, data: bytes | None = None) -> str:
    """Mantiene il titolo leggibile e recupera l'estensione del file acquisito."""

    display_name = str(getattr(documento, "nome", "") or "").strip()
    candidates = (
        display_name,
        str(getattr(documento, "nome_originale", "") or "").strip(),
        str(getattr(documento, "nome_portale", "") or "").strip(),
        percorso.name,
    )
    for candidate in candidates:
        lower_candidate = candidate.casefold()
        for extension in PREVIEW_EXTENSIONS:
            if not lower_candidate.endswith(extension):
                continue
            if display_name.casefold().endswith(extension):
                return display_name
            return f"{display_name or Path(candidate).stem}{candidate[-len(extension):]}"

    if data:
        try:
            message = BytesParser(policy=policy.default).parsebytes(data, headersonly=True)
            is_eml = bool(message.get("subject")) and bool(message.get("from")) and bool(message.get("to"))
        except (TypeError, ValueError):
            is_eml = False
        if is_eml:
            return f"{display_name or percorso.name}.eml"
    return display_name or percorso.name


def redirect_to_documenti_section(id_fasc: str):
    section = str(request.form.get("next_section") or "sezione-documenti-fascicolo").strip().lstrip("#")
    if not section.startswith("sezione-"):
        section = "sezione-documenti-fascicolo"
    return redirect(url_for("dettaglio_fascicolo", id_fasc=id_fasc) + f"#{section}")


def contenuto_portale_bytes(item: dict) -> bytes:
    raw = item.get("contenuto") or b""
    if isinstance(raw, bytes):
        return raw
    if isinstance(raw, bytearray):
        return bytes(raw)
    if isinstance(raw, str):
        return raw.encode("utf-8")
    return b""


def percorso_documento_lettura(gestore_fascicoli: Any, id_fasc: str, id_doc: str) -> Path:
    resolver = getattr(gestore_fascicoli, "percorso_documento_lettura", None)
    if callable(resolver):
        return Path(resolver(id_fasc, id_doc))
    return Path(gestore_fascicoli.percorso_documento(id_fasc, id_doc))


def wants_json_response() -> bool:
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def _safe_preview_download_url(value: str) -> str:
    """Consente soltanto destinazioni interne e le rende sicure per un attributo HTML."""

    raw = str(value or "").strip()
    if not raw or raw.startswith("//") or not raw.startswith(("/", "#")):
        raw = "#"
    return escape(raw, quote=True)


def preview_unavailable_html(
    nome_documento: str,
    scarica_url: str,
    *,
    elenco_file: tuple[str, ...] | list[str] = (),
    titolo: str = "",
    messaggio: str = "",
) -> tuple[str, int, dict[str, str]]:
    """Pagina del lettore per i file che il browser non sa mostrare.

    Evita che il file venga scaricato dentro il lettore: spiega il motivo,
    elenca i file contenuti negli archivi leggibili e offre «Scarica».
    Senza ``scarica_url`` (documento cifrato senza chiave) il pulsante manca.
    """
    escaped_name = escape(str(titolo or nome_documento or "Documento"))
    elenco = ""
    if elenco_file:
        voci = "".join(f"<li>{escape(str(nome))}</li>" for nome in list(elenco_file)[:200])
        elenco = f'<p class="list-title">File contenuti nell\'archivio:</p><ul>{voci}</ul>'
    testo = (
        escape(messaggio)
        if messaggio
        else "Anteprima non disponibile per questo formato.<br>"
        "Scarica il file per visualizzarlo con il programma appropriato."
    )
    pulsante = (
        f'<a href="{_safe_preview_download_url(scarica_url)}" download>Scarica documento</a>'
        if scarica_url
        else ""
    )
    html = (
        '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>'
        '*{box-sizing:border-box}body{min-height:100vh;margin:0;display:grid;place-items:center;padding:20px;'
        "background:#f6f7f9;color:#111827;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}"
        '.card{width:min(520px,100%);padding:24px;border:1px solid #e2e8f0;border-radius:14px;background:#fff;'
        'box-shadow:0 12px 30px rgba(15,23,42,.08);text-align:center}.icon{font-size:34px;line-height:1;color:#64748b}'
        'h1{margin:14px 0 8px;font-size:18px;line-height:1.35;overflow-wrap:anywhere}p{margin:0;color:#64748b;'
        'font-size:14px;line-height:1.55}a{min-height:44px;margin-top:18px;display:inline-flex;align-items:center;justify-content:center;'
        'padding:0 16px;border-radius:10px;background:#1e3a8a;color:#fff;font-size:14px;font-weight:800;text-decoration:none}'
        'a:focus-visible{outline:3px solid rgba(37,99,235,.3);outline-offset:2px}'
        '.list-title{margin-top:16px;font-weight:700;color:#334155}ul{margin:8px 0 0;padding:0 0 0 18px;max-height:40vh;'
        'overflow:auto;text-align:left;font-size:13px;line-height:1.5;color:#1f2937;overflow-wrap:anywhere}'
        '</style></head><body><main class="card">'
        '<div class="icon" aria-hidden="true">&#128196;</div>'
        f'<h1>{escaped_name}</h1>'
        f"<p>{testo}</p>{elenco}{pulsante}"
        "</main></body></html>"
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


DOCUMENTO_CIFRATO_SENZA_CHIAVE = "Documento cifrato: chiave dei documenti dello studio non configurata"


def preview_cifrato_senza_chiave_html(nome_documento: str) -> tuple[str, int, dict[str, str]]:
    """Documento cifrato a riposo ma senza ``PCT_DOC_KEY``: non si può né leggere né scaricare."""
    return preview_unavailable_html(
        nome_documento,
        "",
        messaggio=f"{DOCUMENTO_CIFRATO_SENZA_CHIAVE}. Chiedi all'amministratore di impostarla sul server.",
    )


def preview_eml_html(
    *,
    nome_documento: str,
    html_body: str,
    meta: dict[str, Any],
    scarica_url: str,
    pdf_payload: bytes | None = None,
) -> tuple[str, int, dict[str, str]]:
    attachments = meta.get("allegati") if isinstance(meta, dict) else []
    from web.services.document_reader_links import activate_links

    html_body = activate_links(html_body)
    count = len(attachments) if isinstance(attachments, list) else 0
    html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f'<meta name="csrf-token" content="{escape(str(getattr(g, "csrf_token", "") or ""), quote=True)}">'
        "<style>"
        "body{font-family:Arial,Helvetica,sans-serif;margin:0;background:#f7f8fb;color:#172033}"
        ".wrap{max-width:980px;margin:24px auto;padding:0 18px}"
        ".toolbar{display:flex;justify-content:space-between;gap:12px;align-items:center;margin-bottom:14px}"
        ".toolbar a{background:#17324d;color:#fff;text-decoration:none;padding:9px 13px;border-radius:8px;font-size:14px}"
        ".card{background:#fff;border:1px solid #dde3ec;border-radius:8px;padding:22px;box-shadow:0 8px 22px rgba(23,50,77,.08)}"
        "h1{font-size:22px;margin:0 0 14px}h2{font-size:17px;margin:22px 0 10px}"
        "dl{display:grid;grid-template-columns:150px 1fr;gap:8px 14px;margin:0 0 18px}"
        "dt{font-weight:700;color:#42526b}dd{margin:0;word-break:break-word}"
        "p{line-height:1.55}.meta{color:#5d6b82;font-size:13px}"
        "ul{padding-left:22px}small{color:#667085}"
        "</style></head><body><main class=\"wrap\">"
        '<div class="toolbar">'
        f"<div><strong>{escape(nome_documento)}</strong><div class=\"meta\">Messaggio EML originale"
        f"{' - ' + str(count) + ' allegati' if count else ''}</div></div>"
        f'<a href="{escape(scarica_url, quote=True)}" download>Scarica EML</a>'
        "</div>"
        f'<section class="card">{html_body}</section>'
        "</main></body></html>"
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


def preview_text_html(
    *,
    nome_documento: str,
    text: str,
    scarica_url: str,
    pdf_payload: bytes | None = None,
) -> tuple[str, int, dict[str, str]]:
    paragraphs = []
    current: list[str] = []
    for line in str(text or "").splitlines():
        if line.strip():
            from web.services.document_reader_links import linkify_text

            current.append(linkify_text(line))
            continue
        if current:
            paragraphs.append("<p>" + "<br>".join(current) + "</p>")
            current = []
    if current:
        paragraphs.append("<p>" + "<br>".join(current) + "</p>")
    body = "\n".join(paragraphs) if paragraphs else "<p><em>Documento di testo vuoto.</em></p>"
    html = (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f'<meta name="csrf-token" content="{escape(str(getattr(g, "csrf_token", "") or ""), quote=True)}">'
        "<style>"
        "body{font-family:Arial,Helvetica,sans-serif;margin:0;background:#f7f8fb;color:#172033}"
        ".wrap{max-width:980px;margin:24px auto;padding:0 18px}"
        ".toolbar{display:flex;justify-content:space-between;gap:12px;align-items:center;margin-bottom:14px}"
        ".toolbar a{background:#17324d;color:#fff;text-decoration:none;padding:9px 13px;border-radius:8px;font-size:14px}"
        ".card{background:#fff;border:1px solid #dde3ec;border-radius:8px;padding:22px;box-shadow:0 8px 22px rgba(23,50,77,.08)}"
        "h1{font-size:22px;margin:0 0 14px}.meta{color:#5d6b82;font-size:13px}p{line-height:1.55;white-space:normal}"
        "</style></head><body><main class=\"wrap\">"
        '<div class="toolbar">'
        f"<div><strong>{escape(nome_documento)}</strong><div class=\"meta\">Documento TXT leggibile nel fascicolo</div></div>"
        f'<a href="{escape(scarica_url, quote=True)}" download>Scarica TXT</a>'
        "</div>"
        f'<section class="card"><h1>Documento di testo</h1>{body}</section>'
        "</main></body></html>"
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


def preview_error_html(scarica_url: str) -> tuple[str, int, dict[str, str]]:
    escaped_download = _safe_preview_download_url(scarica_url)
    html = (
        '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>'
        '*{box-sizing:border-box}body{min-height:100vh;margin:0;display:grid;place-items:center;padding:20px;'
        "background:#f6f7f9;color:#111827;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}"
        '.card{width:min(520px,100%);padding:24px;border:1px solid #e2e8f0;border-radius:14px;background:#fff;'
        'box-shadow:0 12px 30px rgba(15,23,42,.08);text-align:center}.icon{font-size:34px;line-height:1;color:#b45309}'
        'h1{margin:14px 0 8px;font-size:18px;line-height:1.35}p{margin:0;color:#64748b;font-size:14px;line-height:1.55}'
        'a{min-height:44px;margin-top:18px;display:inline-flex;align-items:center;justify-content:center;padding:0 16px;'
        'border-radius:10px;background:#1e3a8a;color:#fff;font-size:14px;font-weight:800;text-decoration:none}'
        'a:focus-visible{outline:3px solid rgba(37,99,235,.3);outline-offset:2px}'
        '</style></head><body><main class="card">'
        '<div class="icon" aria-hidden="true">&#9888;</div>'
        '<h1>Impossibile visualizzare il documento</h1>'
        '<p>Si è verificato un errore durante il caricamento.<br>'
        "Scarica il file per visualizzarlo con il programma appropriato.</p>"
        f'<a href="{escaped_download}" download>Scarica documento</a>'
        "</main></body></html>"
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


def pdf_page_count(data: bytes) -> int:
    """Quante pagine ha il PDF. Sola lettura: passa dal motore di rendering."""
    from pct.rendering_pdf import RenderingPdfError, dimensioni_pagine

    try:
        return max(0, len(dimensioni_pagine(data)))
    except RenderingPdfError as exc:
        raise RuntimeError(str(exc)) from exc


def render_pdf_page_png(data: bytes, page_number: int, *, scale: float = 1.85) -> bytes:
    """Anteprima di una pagina. Sola lettura: passa dal motore di rendering."""
    from pct.rendering_pdf import RenderingPdfError, pagina_png

    if page_number < 1:
        raise ValueError("Pagina PDF non valida.")
    try:
        return pagina_png(data, numero_pagina=page_number, scala=scale, predefinita=1.85)
    except RenderingPdfError as exc:
        raise ValueError(str(exc)) from exc


def pdf_mobile_preview_html(
    *,
    nome_documento: str,
    page_urls: list[str],
    scarica_url: str,
    rotation_save_url: str = "",
    pdf_payload: bytes | None = None,
    original_links: list | None = None,
    page_dimensions: list | None = None,
) -> tuple[str, int, dict[str, str]]:
    from web.services.pdf_reader_text import text_layers

    try:
        layers = text_layers(pdf_payload, original_links=original_links) if pdf_payload else []
    except (Exception, RecursionError):
        # Un PDF malformato (allegato PEC del 05/11/2026) non deve dare errore 500: si mostrano le pagine
        # senza il livello di testo selezionabile.
        layers = []
    # Reserve the original geometry before lazy images arrive. CSS dimensions
    # are not source dimensions and must never determine the pending ratio.
    dimensions = page_dimensions or []
    if pdf_payload and page_dimensions is None:
        from pct.rendering_pdf import RenderingPdfError, dimensioni_pagine
        try:
            dimensions = dimensioni_pagine(pdf_payload)
        except RenderingPdfError:
            pass  # Existing page endpoints still report the source failure.

    def image_dimensions(index: int) -> str:
        if index > len(dimensions):
            return ''
        size = dimensions[index - 1]
        return (
            f'width="{max(1, round(size.larghezza))}" height="{max(1, round(size.altezza))}" '
            f'data-page-width="{size.larghezza:g}" data-page-height="{size.altezza:g}" '
        )
    escaped_name = escape(nome_documento)
    escaped_download = escape(scarica_url, quote=True)
    escaped_rotation_save = escape(rotation_save_url, quote=True)
    from web.services.native_activity_assets import native_activity_assets

    reader_assets = native_activity_assets("mobile-pdf-viewer.js")
    if page_urls:
        pages = "".join(
            f'<figure class="page" id="reader-page-{index}">'
            f'<figcaption>Pagina {index}</figcaption>'
            '<div class="reader-page-surface">'
            '<div class="reader-page-rotator">'
            f'<img src="{escape(url, quote=True)}" alt="Pagina {index} di {escaped_name}" '
            f'{image_dimensions(index)}'
            f'loading="{"eager" if index == 1 else "lazy"}" decoding="async"'
            f'{" fetchpriority=\"high\"" if index == 1 else ""}>'
            f'{layers[index - 1] if index <= len(layers) else ""}</div></div></figure>'
            for index, url in enumerate(page_urls, start=1)
        )
    else:
        pages = (
            '<section class="empty">'
            "<strong>Anteprima non disponibile</strong>"
            "<span>Il documento non contiene pagine PDF leggibili.</span>"
            "</section>"
        )
    html = (
        '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=5,user-scalable=yes,viewport-fit=cover">'
        f"<title>{escaped_name}</title>"
        f'<meta name="csrf-token" content="{escape(str(getattr(g, "csrf_token", "") or ""), quote=True)}">'
        "<style>"
        ":root{color-scheme:light}"
        "*{box-sizing:border-box}"
        "html,body{width:100%;height:100%;max-width:100%;overflow:hidden}"
        "body{margin:0;background:#e5e7eb;color:#111827;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}"
        ".reader{min-width:0;width:100%;height:100dvh;max-width:100vw;display:grid;grid-template-rows:auto minmax(0,1fr);overflow:hidden}"
        "header{z-index:2;min-width:0;display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:6px 8px;padding:6px 8px;border-bottom:1px solid #e2e8f0;background:#fff}"
        "header strong{min-width:0;font-size:12px;line-height:1.16;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
        ".reader-controls{min-width:0;justify-self:end}.reader-controls>summary{min-width:34px;min-height:32px;display:inline-flex;align-items:center;justify-content:center;gap:4px;border:1px solid #d7dde8;border-radius:8px;background:#fff;color:#0f172a;padding:0 8px;font:850 11px/1 Inter,system-ui,sans-serif;cursor:pointer;list-style:none}.reader-controls>summary::-webkit-details-marker{display:none}.reader-controls__chevron{font-size:13px;line-height:1}.reader-controls[open]{grid-column:1/-1;justify-self:stretch}.reader-controls[open]>summary{margin-left:auto;margin-bottom:5px}.reader-controls:not([open])>.reader-toolbar{display:none}.reader-controls>summary:hover{background:#eff6ff;color:#1d4ed8}.reader-controls>summary:focus-visible{outline:3px solid rgba(37,99,235,.24);outline-offset:1px;border-color:#2563eb}"
        ".reader-toolbar{min-width:0;width:100%;display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:5px}"
        ".reader-toolbar__main{min-width:0;display:flex;align-items:center;justify-content:flex-end;gap:4px;overflow-x:auto;scrollbar-width:none;-webkit-overflow-scrolling:touch}"
        ".reader-toolbar__main::-webkit-scrollbar{display:none}"
        ".reader-toolbar a,.reader-toolbar button,.reader-toolbar__more>summary{flex:0 0 auto;min-width:32px;min-height:32px;display:inline-flex;align-items:center;justify-content:center;border:1px solid #d7dde8;border-radius:8px;background:#fff;color:#0f172a;padding:0 8px;font:850 11px/1 Inter,system-ui,sans-serif;text-decoration:none;cursor:pointer;white-space:nowrap}"
        ".reader-toolbar a{color:#1d4ed8}.reader-toolbar button:disabled{opacity:.42;cursor:not-allowed}"
        ".reader-toolbar a:focus-visible,.reader-toolbar button:focus-visible,.reader-toolbar__more>summary:focus-visible{outline:3px solid rgba(37,99,235,.24);outline-offset:1px;border-color:#2563eb}"
        ".reader-toolbar__zoom{min-width:42px;color:#334155;font-variant-numeric:tabular-nums;text-align:center;font-size:12px}"
        ".reader-toolbar__rotation{min-width:30px;color:#334155;font-variant-numeric:tabular-nums;text-align:center;font-size:12px}"
        ".reader-toolbar__more{position:relative;justify-self:end}.reader-toolbar__more>summary{list-style:none}.reader-toolbar__more>summary::-webkit-details-marker{display:none}"
        ".reader-toolbar__more-grid{display:none}.reader-toolbar__more[open]>.reader-toolbar__more-grid{position:absolute;right:0;top:calc(100% + 6px);z-index:7;display:grid;grid-template-columns:repeat(2,minmax(118px,1fr));gap:6px;width:min(312px,calc(100vw - 18px));padding:8px;border:1px solid #d7dde8;border-radius:10px;background:#fff;box-shadow:0 16px 34px rgba(15,23,42,.18)}"
        ".reader-toolbar__more-grid button{width:100%;justify-content:center;min-height:34px}"
        ".reader-download-status{grid-column:1/-1;min-height:13px;color:#475569;font-size:10px;font-weight:760;line-height:1.25;overflow-wrap:anywhere}.reader-download-status:empty{display:none}"
        ".pages{--zoom:1;--reader-rotation:0deg;min-width:0;width:100%;max-width:100%;display:grid;gap:12px;padding:12px;align-content:start;overflow:auto;overscroll-behavior:contain;touch-action:pan-x pan-y;scrollbar-gutter:stable}"
        ".page{width:calc(100% * var(--zoom));min-width:0;max-width:none;margin:0;display:grid;gap:6px;justify-self:start}"
        ".page figcaption{color:#475569;font-size:11px;font-weight:850;text-transform:uppercase;letter-spacing:.03em}"
        ".page img{width:100%;max-width:none;height:auto;display:block;background:#fff;user-select:none;-webkit-user-drag:none}"
        ".empty{min-height:70vh;display:grid;place-content:center;gap:6px;text-align:center;color:#475569}"
        ".empty strong{color:#111827;font-size:15px}"
        "@media(min-width:720px){.pages{max-width:900px;margin:0 auto;padding:18px}.reader-page-surface{border-radius:10px}}"
        "@media(max-width:520px){header{grid-template-columns:minmax(0,1fr) auto;align-items:center;padding:5px 6px}header strong{font-size:11px}.reader-controls[open]{grid-column:1/-1}.reader-toolbar{grid-template-columns:minmax(0,1fr) auto;align-items:start}.reader-toolbar__main{justify-content:flex-start;flex-wrap:wrap;overflow-x:visible}.reader-toolbar a,.reader-toolbar button,.reader-toolbar__more>summary{min-height:32px}.reader-toolbar__more[open]>.reader-toolbar__more-grid{right:0;grid-template-columns:1fr 1fr}}"
        "@media print{@page{margin:8mm}html,body,.reader,.pages{height:auto;max-height:none;overflow:visible;display:block;background:white;width:100%;max-width:none;padding:0;margin:0}header,.page figcaption{display:none}.page{display:block;width:100%;break-after:page;margin:0}.page:last-child{break-after:auto}.reader-page-surface{border:0;border-radius:0;box-shadow:none}.reader-page-rotator{transform:none!important}.page img{width:100%;height:auto;max-height:275mm;object-fit:contain;border:0;border-radius:0;box-shadow:none}}"
        ".reader-toolbar button:hover,.reader-toolbar a:hover,.reader-toolbar__more>summary:hover{background:#eff6ff;color:#1d4ed8}"
        ".reader-controls[open]{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:6px}.reader-controls::details-content{display:contents}.reader-controls[open]>summary{margin:0}.reader-controls[open]>.reader-toolbar{min-width:0}"
        "@media(min-width:720px){.reader-controls[open]{grid-column:auto;justify-self:end}}"
        ".reader-page-surface{position:relative;min-width:0;aspect-ratio:1/1.414;overflow:hidden;background:#fff;border:1px solid #d7dde8;border-radius:8px;box-shadow:0 10px 24px rgba(15,23,42,.12)}"
        ".reader-page-rotator{position:absolute;inset:0;transform:rotate(var(--reader-rotation));transform-origin:center center}"
        ".reader-text-layer{position:absolute;inset:0;overflow:hidden;user-select:text;-webkit-user-select:text;cursor:text}"
        ".reader-word{position:absolute;display:block;color:transparent;white-space:pre;line-height:1;transform-origin:0 0}.reader-word>span{display:inline-block;transform-origin:0 0}"
        ".reader-word ::selection{color:transparent;background:rgba(37,99,235,.32)}.reader-word.is-highlighted{background:rgba(250,204,21,.4);border-radius:2px}"
        ".reader-document-link{position:absolute;display:block;cursor:pointer;color:transparent;text-decoration:none}.reader-document-link:hover{background:rgba(37,99,235,.12);box-shadow:inset 0 -1px #2563eb}.reader-document-link:focus-visible{outline:2px solid #2563eb;outline-offset:2px}.reader-word.reader-document-link{color:transparent}.page{scroll-margin-top:12px}"
        ".reader-no-text{display:block;padding:6px;color:#475569;font-size:12px}.pages:focus-visible{outline:2px solid #2563eb;outline-offset:-3px}"
        ".reader-page-load-status{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;gap:12px;flex-direction:column;padding:16px;color:#475569;background:#f8fafc;font-size:14px;text-align:center}.reader-page-load-status[hidden]{display:none}.reader-page-load-status button{min-height:44px;padding:8px 14px;border:1px solid #94a3b8;border-radius:8px;background:white;color:#17324d;cursor:pointer}.reader-page-load-status button[hidden]{display:none}"
        "@media print{.reader-text-layer,.reader-no-text,.reader-page-load-status{display:none}}"
        "</style></head><body>"
        '<main class="reader">'
        f"<header><strong>{escaped_name}</strong>"
        '<details class="reader-controls" data-reader-controls open>'
        '<summary data-reader-controls-summary><span data-reader-controls-label>Comandi</span><span class="reader-controls__chevron" data-reader-controls-chevron aria-hidden="true">▴</span></summary>'
        '<nav class="reader-toolbar" aria-label="Controlli del documento">'
        '<div class="reader-toolbar__main" aria-label="Zoom, rotazione e download">'
        '<button type="button" data-zoom-out title="Riduci" aria-label="Riduci documento">&minus;</button>'
        '<output class="reader-toolbar__zoom" data-zoom-value aria-live="polite">100%</output>'
        '<button type="button" data-zoom-in title="Ingrandisci" aria-label="Ingrandisci documento">+</button>'
        '<button type="button" data-zoom-reset title="Adatta alla larghezza" aria-label="Adatta documento alla larghezza">Adatta</button>'
        '<button type="button" data-rotate-left title="Ruota a sinistra" aria-label="Ruota documento a sinistra">↺</button>'
        '<button type="button" data-rotate-right title="Ruota a destra" aria-label="Ruota documento a destra">↻</button>'
        '<output class="reader-toolbar__rotation" data-rotation-value aria-live="polite">0°</output>'
        f'<a href="{escaped_download}" download target="_top" data-document-download title="Scarica documento">Scarica</a>'
        "</div>"
        '<details class="reader-toolbar__more">'
        '<summary title="Mostra altri comandi">Altro</summary>'
        '<div class="reader-toolbar__more-grid">'
        f'<button type="button" data-document-save-rotation="{escaped_rotation_save}" disabled title="Salva una copia ruotata nel fascicolo">Salva rotazione</button>'
        '<button type="button" data-document-copy disabled title="Copia il testo selezionato">Copia</button>'
        '<button type="button" data-document-highlight disabled title="Evidenzia la selezione durante questa lettura">Evidenzia</button>'
        '<button type="button" data-document-clear disabled title="Rimuovi le evidenziazioni della sessione">Rimuovi evidenziazioni</button>'
        '<button type="button" data-document-print title="Stampa tutte le pagine del documento">Stampa</button>'
        "</div></details>"
        "</nav></details>"
        '<span class="reader-download-status" data-download-status aria-live="polite"></span>'
        "</header>"
        f'<section class="pages" data-document-pages tabindex="0" aria-label="Pagine del documento: seleziona il testo da copiare">{pages}</section>'
        f'</main>{reader_assets}</body></html>'
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8", "X-Iusentra-Pdf-Reader": "1"}


def mobile_pdf_preview_response(
    *,
    preview_payload: bytes,
    id_fasc: str,
    id_doc: str,
    documento: Any,
    nome_download: str,
    audit: Callable[..., None],
) -> Any | None:
    if request.args.get("viewer") != "mobile":
        return None
    scarica_url = url_for("scarica_documento", id_fasc=id_fasc, id_doc=id_doc, impronta=request.args.get("impronta"))
    raw_page = str(request.args.get("page") or "").strip()
    if raw_page:
        try:
            page_number = int(raw_page)
            if request.args.get("reader_text") == "1":
                from web.services.pdf_reader_text import page_text_response
                return page_text_response(preview_payload, page_number)
            png_payload = render_pdf_page_png(preview_payload, page_number)
        except Exception as exc:
            current_app.logger.warning(
                "Anteprima mobile PDF non disponibile id_fasc=%s id_doc=%s page=%s: %s",
                id_fasc,
                id_doc,
                raw_page,
                exc,
            )
            return preview_error_html(scarica_url)
        audit(
            "fascicoli.documento.visualizza.mobile",
            "fascicolo",
            id_fasc,
            dettagli=f"doc {id_doc} - {documento.nome} pagina {page_number}",
        )
        return send_file(
            io.BytesIO(png_payload),
            mimetype="image/png",
            as_attachment=False,
            download_name=f"{Path(nome_download).stem}-pagina-{page_number}.png",
        )
    try:
        from pct.rendering_pdf import dimensioni_pagine
        dimensions = dimensioni_pagine(preview_payload)
        total_pages = len(dimensions)
        page_urls = [
            url_for("visualizza_documento", id_fasc=id_fasc, id_doc=id_doc, viewer="mobile", page=page,
                    impronta=request.args.get("impronta"))
            for page in range(1, total_pages + 1)
        ]
    except Exception as exc:
        current_app.logger.warning(
            "Lettore mobile PDF non disponibile id_fasc=%s id_doc=%s: %s",
            id_fasc,
            id_doc,
            exc,
        )
        return preview_error_html(scarica_url)
    audit(
        "fascicoli.documento.visualizza.mobile",
        "fascicolo",
        id_fasc,
        dettagli=f"doc {id_doc} - {documento.nome}",
    )
    from web.services.document_reader_original_links import original_link_layers
    return pdf_mobile_preview_html(
        nome_documento=nome_download or documento.nome,
        page_urls=page_urls,
        scarica_url=scarica_url,
        rotation_save_url=url_for("salva_rotazione_documento", id_fasc=id_fasc, id_doc=id_doc),
        pdf_payload=preview_payload,
        original_links=original_link_layers(preview_payload, id_fasc, id_doc),
        page_dimensions=dimensions,
    )


def mobile_rich_preview_response(
    *,
    preview_payload: bytes,
    preview_name: str,
    mime_salvato: str,
    id_fasc: str,
    id_doc: str,
    documento: Any,
    audit: Callable[..., None],
) -> tuple[Any | None, bytes, str]:
    """Adatta al lettore mobile gli allegati firmati o non PDF."""

    if request.args.get("viewer") != "mobile":
        return None, preview_payload, preview_name

    from web.services.signed_attachment_preview import build_attachment_preview_payload

    rich_preview = build_attachment_preview_payload(
        nome_file=preview_name,
        data=preview_payload,
        mime_salvato=mime_salvato,
    )
    if rich_preview.unavailable_reason:
        scarica_url = url_for("scarica_documento", id_fasc=id_fasc, id_doc=id_doc, impronta=request.args.get("impronta"))
        return (
            preview_unavailable_html(
                rich_preview.download_name or preview_name,
                scarica_url,
                elenco_file=rich_preview.archive_entries,
            ),
            preview_payload,
            preview_name,
        )

    rich_mime = str(rich_preview.mimetype or "").split(";", 1)[0].strip().lower()
    if rich_mime and rich_mime != "application/pdf":
        audit(
            "fascicoli.documento.visualizza.reader",
            "fascicolo",
            id_fasc,
            dettagli=f"doc {id_doc} - {documento.nome}",
        )
        return (
            send_file(
                io.BytesIO(rich_preview.data),
                mimetype=rich_preview.mimetype,
                as_attachment=False,
                download_name=rich_preview.download_name,
            ),
            preview_payload,
            preview_name,
        )
    if rich_mime == "application/pdf":
        return None, rich_preview.data, rich_preview.download_name or preview_name
    return None, preview_payload, preview_name


def payload_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "si", "s", "on"}


def classifica_tipo_documento(nome_file: str) -> TipoDocumento:
    catalog_tipo = catalog_tipo_documento_per_nome(nome_file)
    if catalog_tipo != TipoDocumento.ALTRO:
        return catalog_tipo
    nome = str(nome_file or "").casefold()
    rules: list[tuple[tuple[str, ...], TipoDocumento]] = [
        (("procura", "mandato"), TipoDocumento.PROCURA),
        (("ricorso",), TipoDocumento.RICORSO),
        (("citazione",), TipoDocumento.CITAZIONE),
        (("comparsa",), TipoDocumento.COMPARSA),
        (("memoria", "note autorizzate", "conclusionale", "replica"), TipoDocumento.MEMORIA),
        (("sentenza",), TipoDocumento.SENTENZA),
        (("ordinanza",), TipoDocumento.ORDINANZA),
        (("decreto",), TipoDocumento.DECRETO),
        (("notifica", "relata"), TipoDocumento.NOTIFICA),
        (("verbale", "udienza"), TipoDocumento.VERBALE),
        (("parcella", "fattura", "proforma", "nota spese"), TipoDocumento.PARCELLA),
        (("contratto", "accordo", "scrittura privata"), TipoDocumento.CONTRATTO),
        (("deposito", "busta", "rdac", "rac", "esito"), TipoDocumento.DEPOSITO_PCT),
        (("pec", "comunicazione", "cancelleria"), TipoDocumento.COMUNICAZIONE),
        (("allegato", "doc", "documento", "immagine", "foto", "pdf"), TipoDocumento.ALLEGATO),
    ]
    for tokens, tipo in rules:
        if any(token in nome for token in tokens):
            return tipo
    return TipoDocumento.ALTRO


def applica_modalita_portale(items: list[dict[str, Any]], *, scarica_originale: bool) -> list[dict[str, Any]]:
    modalita = "originale" if scarica_originale else "copia"
    patched: list[dict[str, Any]] = []
    for item in items:
        row = dict(item)
        if not str(row.get("modalita_documento_portale") or "").strip():
            row["modalita_documento_portale"] = modalita
        if row.get("original_documento_portale") is None:
            row["original_documento_portale"] = bool(scarica_originale)
        patched.append(row)
    return patched
