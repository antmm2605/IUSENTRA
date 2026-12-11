"""Seed a disposable QA instance only; never run it on a live mount."""
import os
from pathlib import Path

from pct.auth import GestioneUtenti, RuoloUtente
from pct.config_studio import GestioneConfigStudio
from pct.storage import StudioDB
from pct.tenant import GestioneTenant
from web.app import create_app
from web.services.tenant_legacy_bootstrap import bootstrap_legacy_tenant_runtime_data


assert (os.geteuid(), os.getegid()) == (100, 101)
assert os.environ["IUSENTRA_ROOTLESS_QA_FIXTURE"] == "1"
base = Path("/data")
assert not any(base.iterdir()), "Synthetic mount must start empty"
pwd = os.environ["LEX_ROOTLESS_FIXTURE_PASSWORD"]
app = create_app()
manager = GestioneTenant(app.config["TENANTS_REGISTRY"])
studio = manager.get("lex-rootless-qa") or manager.crea(
    "Studio fittizio Lex", "lex-rootless-qa", db_config={"mode": "SQLITE"})
bootstrap_legacy_tenant_runtime_data(app, tenant_slug=studio.slug)
paths = manager.percorsi_dati(studio.slug)
root_config = Path(str(app.config.get("STUDIO_CONFIG") or app.config.get("CONFIG_STUDIO_DB") or ""))
if root_config.is_file():
    GestioneConfigStudio(config_path=paths["CONFIG_STUDIO_DB"]).aggiorna(
        GestioneConfigStudio(config_path=str(root_config)).config)
auth = GestioneUtenti(db_path=paths["AUTH_DB"], audit_path=paths["AUDIT_DB"],
                     secret_key=app.secret_key, crea_admin_se_vuoto=False,
                     studio_db=StudioDB.get(paths["STUDIO_DB"]))
user = auth.crea(username="lex-qa-owner", password=pwd, ruolo=RuoloUtente.AMMINISTRATORE,
                 tenant_slug=studio.slug, must_change_password=False)
assert not user.ultimo_accesso
resolved = Path(paths["AUTH_DB"]).resolve(strict=True)
assert resolved.is_relative_to(base / "tenants")
(base / ".lex-rootless-fixture-auth").write_text(str(resolved), encoding="utf-8")
