"""Route per la preparazione e la firma dell’attestazione di conformità."""

from flask import Flask


def register_fascicoli_attestazione_routes(app: Flask, *, get_fascicoli, decrypt_doc, encrypt_doc, audit) -> None:
    @app.route("/fascicoli/<id_fasc>/documenti/<id_doc>/attestazione", methods=["GET", "POST"])
    def attestazione_conformita(id_fasc, id_doc, *, proposta=None):
        """Attestazione di conformità scritta sul PDF nei riquadri scelti, poi firma digitale del documento."""
        from web.services.attestazione_conformita_runtime import risposta_rotta

        return risposta_rotta(
            get_fascicoli(), id_fasc, id_doc, decrypt_doc=decrypt_doc, encrypt_doc=encrypt_doc, audit=audit, proposta=proposta,
        )
