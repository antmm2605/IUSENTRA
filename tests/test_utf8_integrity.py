from __future__ import annotations

import json
from pathlib import Path


def _chars(*codes: int) -> str:
    return "".join(chr(code) for code in codes)


def test_repair_text_encoding_corregge_mojibake_e_caratteri_sostitutivi():
    from pct.utf8_integrity import contains_encoding_artifacts, repair_text_encoding

    testo = (
        "pi\u00c3\u00b9 qualit\u00e0 \u00e2\u20ac\u201d importo \u00e2\u201a\u00ac 10, "
        "perch\u0102\u00a9 la possibilit\ufffd esiste e la Societ\ufffd pu\u0102\u02db agire"
    )
    riparato = repair_text_encoding(testo, drop_unresolved=True)

    assert (
        "pi\u00f9 qualit\u00e0 \u2014 importo \u20ac 10, perch\u00e9 la possibilit\u00e0 "
        "esiste e la Societ\u00e0 pu\u00f2 agire"
    ) == riparato
    assert contains_encoding_artifacts(riparato) is False
    assert "\ufffd" not in riparato


def test_scan_utf8_integrity_ripara_json_e_scrive_report(tmp_path):
    from pct.utf8_integrity import scan_utf8_integrity

    root = tmp_path / "tenant" / "email"
    root.mkdir(parents=True)
    mailbox = root / "ordinaria.json"
    mailbox.write_text(
        json.dumps(
            {
                "msg-1": {
                    "oggetto": "possibilit\ufffd di accordo",
                    "corpo_testo": (
                        "Il cliente pu\u0102\u02db confermare pi\u00c3\u00b9 tardi "
                        "\u00e2\u20ac\u201d importo \u00e2\u201a\u00ac 10."
                    ),
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "intelligence" / "utf8-report.json"

    report = scan_utf8_integrity([root], repair=True, report_path=report_path)

    assert report["checked_files"] == 1
    assert report["repaired_files"] == 1
    assert report["error_files"] == 0
    repaired = json.loads(mailbox.read_text(encoding="utf-8"))
    assert repaired["msg-1"]["oggetto"] == "possibilit\u00e0 di accordo"
    assert repaired["msg-1"]["corpo_testo"] == (
        "Il cliente pu\u00f2 confermare pi\u00f9 tardi \u2014 importo \u20ac 10."
    )
    assert report_path.exists()


def test_lex_output_guards_non_lasciano_mojibake_in_risposta():
    from lex.guards.italian_response_guard import rewrite_or_reject_non_italian_response
    from lex.guards.user_facing_output_guard import check_output_safety

    risposta = rewrite_or_reject_non_italian_response(
        "La possibilit\ufffd c'\u00c3\u00a8 \u00e2\u20ac\u201d importo \u00e2\u201a\u00ac 10."
    )
    _, sicura = check_output_safety(risposta, workflow="studio_data_lookup", question="cliente")

    assert sicura == "La possibilit\u00e0 c'\u00e8 \u2014 importo \u20ac 10."
    assert "\ufffd" not in sicura
    assert _chars(0x00C3) not in sicura
    assert _chars(0x00E2) not in sicura


def test_template_scheduler_include_servizio_utf8():
    from pct.scheduler_registry import default_scheduler_templates

    keys = {template.key for template in default_scheduler_templates({})}

    assert "utf8_integrity_nightly" in keys


def _albero_di_testi(root, quanti=6):
    for indice in range(quanti):
        cartella = root / f"c{indice % 2}"
        cartella.mkdir(parents=True, exist_ok=True)
        (cartella / f"f{indice}.txt").write_text(f"testo {indice}", encoding="utf-8")
    escluso = root / "lex_dataset"
    escluso.mkdir()
    (escluso / "enorme.json").write_text("{}", encoding="utf-8")


def test_giro_notturno_si_ferma_al_tempo_massimo_e_riprende_dal_punto_raggiunto(tmp_path):
    """Verifica del 19/11/2026: il passo partito alle 03:06 non si chiudeva più e ripartiva sempre dall'inizio."""
    import json

    from pct.utf8_integrity import CARTELLE_ESCLUSE, scan_utf8_integrity

    root = tmp_path / "data"
    _albero_di_testi(root)
    stato = tmp_path / "ripresa.json"
    tempo = {"t": 0.0}

    def orologio():  # ogni lettura dell'orologio fa passare un secondo
        tempo["t"] += 1.0
        return tempo["t"]

    primo = scan_utf8_integrity([root], repair=False, durata_massima_s=6, stato_path=stato,
                                esclusi=CARTELLE_ESCLUSE, orologio=orologio)
    assert primo["completed"] is False and 0 < primo["checked_files"] < 6
    assert json.loads(stato.read_text())["ultimo_file"] == primo["resume_from"]
    visti = primo["checked_files"]
    secondo = scan_utf8_integrity([root], repair=False, stato_path=stato, esclusi=CARTELLE_ESCLUSE)
    assert secondo["resumed_from"] == primo["resume_from"]
    assert secondo["completed"] is True
    assert visti + secondo["checked_files"] == 6, "nessun file saltato o letto due volte; lex_dataset escluso"
    assert json.loads(stato.read_text())["ultimo_file"] == ""


def test_giro_notturno_del_servizio_ha_tempo_massimo_e_ripresa(tmp_path, monkeypatch):
    from pct.utf8_integrity import run_utf8_integrity_service

    root = tmp_path / "data"
    _albero_di_testi(root, quanti=2)
    report = run_utf8_integrity_service({}, repair=False, roots=[root], report_path=tmp_path / "r.json", notturno=True)
    assert report["completed"] is True and report["checked_files"] == 2
    assert (tmp_path / "utf8_integrity_ripresa.json").exists()


def test_la_riparazione_non_riscrive_mai_gli_originali(tmp_path):
    """Caso reale del 09/11/2026: documenti cifrati .eml/.xml/.txt dei fascicoli risalvati come testo."""
    from pct.document_crypto import ENC_MAGIC
    from pct.utf8_integrity import scan_utf8_integrity

    root = tmp_path / "data"
    documenti = root / "tenants" / "studio" / "fascicoli" / "documenti" / "F1"
    documenti.mkdir(parents=True)
    cifrato = documenti / "ricevuta.txt"
    cifrato.write_bytes(ENC_MAGIC + bytes(range(256)) * 4 + "perch\u00c3\u00a9".encode("utf-8"))
    eml = root / "tenants" / "studio" / "posta.eml"
    eml.write_bytes("Oggetto: perch\u00c3\u00a9 la notifica\n".encode("utf-8"))
    testo_documento = documenti / "nota.txt"
    testo_documento.write_bytes("Il perch\u00c3\u00a9 della notifica\n".encode("utf-8"))
    binario = root / "dati.txt"
    binario.write_bytes(b"\xff\xfe\x00\x81testo")
    config = root / "config.json"
    config.write_bytes('{"nota": "Il perch\u00c3\u00a9 della notifica"}'.encode("utf-8"))
    # Un testo qualsiasi fuori dalle cartelle note può essere un documento: si segnala, non si riscrive.
    testo_libero = root / "tenants" / "studio" / "portale" / "lettera.html"
    testo_libero.parent.mkdir(parents=True)
    testo_libero.write_bytes("<p>Il perch\u00c3\u00a9 della notifica</p>".encode("utf-8"))
    copia_ai = root / "tenants" / "studio" / "fascicoli" / "documenti_ai" / "F1" / "nota.json"
    copia_ai.parent.mkdir(parents=True)
    copia_ai.write_bytes('{"testo": "perch\u00c3\u00a9"}'.encode("utf-8"))
    prima = {p: p.read_bytes() for p in (cifrato, eml, testo_documento, binario, testo_libero, copia_ai)}

    report = scan_utf8_integrity([root], repair=True, report_path=tmp_path / "r.json")

    for percorso, contenuto in prima.items():
        assert percorso.read_bytes() == contenuto, percorso
    stati = {Path(f["path"]).name: f["status"] for f in report["files"]}
    assert stati.get("ricevuta.txt", "ok") in {"ok", "protetto_cifrato", "protetto_non_testo"}
    from pct.utf8_integrity import motivo_protezione
    assert motivo_protezione(cifrato, prima[cifrato], errore_di_decodifica=False) == "protetto_cifrato"
    assert stati["posta.eml"] == "protetto_originale"
    assert stati["nota.txt"] == "protetto_originale"
    assert stati.get("dati.txt", "ok") in {"ok", "protetto_non_testo"}
    assert motivo_protezione(binario, prima[binario], errore_di_decodifica=False) == "protetto_non_testo"
    assert stati["lettera.html"] == "protetto_originale"
    assert stati["nota.json"] == "protetto_originale"
    # I dati JSON dell'applicazione si riparano ancora.
    assert json.loads(config.read_text(encoding="utf-8")) == {"nota": "Il perché della notifica"}


def test_il_servizio_per_default_non_ripara():
    import inspect

    from pct.utf8_integrity import run_utf8_integrity_service

    assert inspect.signature(run_utf8_integrity_service).parameters["repair"].default is False
