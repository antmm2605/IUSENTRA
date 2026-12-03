from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from pct.postgres_runtime_support import PostgresRepositoryBackend
from pct.studio_site import (
    booking_slots_for_date,
    clean_text,
    default_article_seed,
    default_office_seed,
    default_page_seed,
    default_professional_seed,
    default_service_seed,
    normalize_page_slug,
    parse_blocks,
    slugify,
    truthy,
)
from pct.studio_site_blocks import normalize_blocks
from pct.studio_site_theme import (
    DEFAULT_THEME_TEMPLATE,
    list_theme_templates,
    sanitize_custom_css,
    theme_snapshot,
)


SCHEMA_STUDIO_SITE_SQL = Path(__file__).with_name("sql") / "20260422_studio_site.sql"
POSTGRES_SCHEMA_STUDIO_SITE_SQL = Path(__file__).with_name("sql") / "20260422_studio_site_postgres.sql"

SITE_BUILDER_COLUMNS_SQLITE: dict[str, str] = {
    "theme_template": "TEXT NOT NULL DEFAULT 'classic_legal'",
    "theme_variant": "TEXT NOT NULL DEFAULT 'default'",
    "design_tokens_json": "TEXT NOT NULL DEFAULT '{}'",
    "typography_json": "TEXT NOT NULL DEFAULT '{}'",
    "layout_json": "TEXT NOT NULL DEFAULT '{}'",
    "effects_json": "TEXT NOT NULL DEFAULT '{}'",
    "custom_css": "TEXT NOT NULL DEFAULT ''",
    "cookie_banner_enabled": "INTEGER NOT NULL DEFAULT 0",
    "analytics_enabled": "INTEGER NOT NULL DEFAULT 0",
    "analytics_provider": "TEXT NOT NULL DEFAULT ''",
    "analytics_id": "TEXT NOT NULL DEFAULT ''",
    "seo_json": "TEXT NOT NULL DEFAULT '{}'",
    "legal_disclaimer": "TEXT NOT NULL DEFAULT ''",
    "privacy_url": "TEXT NOT NULL DEFAULT ''",
    "cookie_policy_url": "TEXT NOT NULL DEFAULT ''",
    "accessibility_statement_url": "TEXT NOT NULL DEFAULT ''",
}

SITE_BUILDER_COLUMNS_POSTGRES: dict[str, str] = {
    "theme_template": "TEXT NOT NULL DEFAULT 'classic_legal'",
    "theme_variant": "TEXT NOT NULL DEFAULT 'default'",
    "design_tokens_json": "JSONB NOT NULL DEFAULT '{}'::jsonb",
    "typography_json": "JSONB NOT NULL DEFAULT '{}'::jsonb",
    "layout_json": "JSONB NOT NULL DEFAULT '{}'::jsonb",
    "effects_json": "JSONB NOT NULL DEFAULT '{}'::jsonb",
    "custom_css": "TEXT NOT NULL DEFAULT ''",
    "cookie_banner_enabled": "BOOLEAN NOT NULL DEFAULT FALSE",
    "analytics_enabled": "BOOLEAN NOT NULL DEFAULT FALSE",
    "analytics_provider": "TEXT NOT NULL DEFAULT ''",
    "analytics_id": "TEXT NOT NULL DEFAULT ''",
    "seo_json": "JSONB NOT NULL DEFAULT '{}'::jsonb",
    "legal_disclaimer": "TEXT NOT NULL DEFAULT ''",
    "privacy_url": "TEXT NOT NULL DEFAULT ''",
    "cookie_policy_url": "TEXT NOT NULL DEFAULT ''",
    "accessibility_statement_url": "TEXT NOT NULL DEFAULT ''",
}


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _json_load(value: Any, default: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    text = str(value or "").strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def _json_column_value(value: Any, default: Any) -> str:
    if value is None:
        return _json_dump(default)
    if isinstance(value, (dict, list)):
        return _json_dump(value)
    text = str(value or "").strip()
    if not text:
        return _json_dump(default)
    try:
        parsed = json.loads(text)
    except Exception:
        return _json_dump(default)
    return _json_dump(parsed)


class StudioSiteRepository:
    def __init__(
        self,
        db_path: str,
        *,
        postgres_dsn: str = "",
        postgres_schema_path: Path | None = None,
    ) -> None:
        self.db_path = str(db_path or "").strip()
        self.postgres_dsn = str(postgres_dsn or "").strip()
        self.postgres_schema_path = Path(postgres_schema_path or POSTGRES_SCHEMA_STUDIO_SITE_SQL)
        self.backend_kind = "postgresql" if self.postgres_dsn else "sqlite"
        self._postgres_backend = (
            PostgresRepositoryBackend(self.postgres_dsn, self.postgres_schema_path)
            if self.postgres_dsn
            else None
        )
        self._ensure_schema()

    def _connect(self):
        if self._postgres_backend is not None:
            return self._postgres_backend.connection()
        target = Path(self.db_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _ensure_schema(self) -> None:
        schema = (
            self.postgres_schema_path.read_text(encoding="utf-8")
            if self._postgres_backend is not None
            else SCHEMA_STUDIO_SITE_SQL.read_text(encoding="utf-8")
        )
        with self._connect() as conn:
            conn.executescript(schema)
            self._ensure_builder_schema(conn)
            conn.commit()

    def _ensure_builder_schema(self, conn: Any) -> None:
        if self._postgres_backend is not None:
            for column_name, ddl in SITE_BUILDER_COLUMNS_POSTGRES.items():
                conn.execute(f"ALTER TABLE site_studio ADD COLUMN IF NOT EXISTS {column_name} {ddl}")
            conn.execute(
                "ALTER TABLE site_contact_submission ADD COLUMN IF NOT EXISTS lead_cliente_id TEXT NOT NULL DEFAULT ''"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_theme_preset (
                    id BIGSERIAL PRIMARY KEY,
                    code TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    preview_image_url TEXT NOT NULL DEFAULT '',
                    tokens_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    blocks_seed_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    is_builtin BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_design_revision (
                    id BIGSERIAL PRIMARY KEY,
                    site_id BIGINT NOT NULL REFERENCES site_studio(id) ON DELETE CASCADE,
                    label TEXT NOT NULL DEFAULT '',
                    snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_asset (
                    id BIGSERIAL PRIMARY KEY,
                    site_id BIGINT NOT NULL REFERENCES site_studio(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    original_filename TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    alt_text TEXT NOT NULL DEFAULT '',
                    caption TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'generale',
                    size_bytes BIGINT NOT NULL DEFAULT 0,
                    mime_type TEXT NOT NULL DEFAULT '',
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_site_asset_site ON site_asset(site_id, created_at)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_ai_article_job (
                    id BIGSERIAL PRIMARY KEY,
                    site_id BIGINT NOT NULL REFERENCES site_studio(id) ON DELETE CASCADE,
                    topic TEXT NOT NULL DEFAULT '',
                    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    risk_checklist_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    status TEXT NOT NULL DEFAULT 'draft_generated',
                    article_id BIGINT NOT NULL DEFAULT 0,
                    image_prompt TEXT NOT NULL DEFAULT '',
                    image_asset_id BIGINT NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_site_ai_article_job_site ON site_ai_article_job(site_id, created_at)")
        else:
            existing = {row["name"] for row in conn.execute("PRAGMA table_info(site_studio)").fetchall()}
            for column_name, ddl in SITE_BUILDER_COLUMNS_SQLITE.items():
                if column_name not in existing:
                    conn.execute(f"ALTER TABLE site_studio ADD COLUMN {column_name} {ddl}")
            # Migrazione: colonna lead_cliente_id su installazioni esistenti
            existing_contact = {row["name"] for row in conn.execute("PRAGMA table_info(site_contact_submission)").fetchall()}
            if "lead_cliente_id" not in existing_contact:
                conn.execute("ALTER TABLE site_contact_submission ADD COLUMN lead_cliente_id TEXT NOT NULL DEFAULT ''")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_theme_preset (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    preview_image_url TEXT NOT NULL DEFAULT '',
                    tokens_json TEXT NOT NULL DEFAULT '{}',
                    blocks_seed_json TEXT NOT NULL DEFAULT '[]',
                    is_builtin INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_design_revision (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    site_id INTEGER NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    snapshot_json TEXT NOT NULL DEFAULT '{}',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (site_id) REFERENCES site_studio(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_asset (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    site_id INTEGER NOT NULL,
                    filename TEXT NOT NULL,
                    original_filename TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    alt_text TEXT NOT NULL DEFAULT '',
                    caption TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'generale',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    mime_type TEXT NOT NULL DEFAULT '',
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (site_id) REFERENCES site_studio(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_site_asset_site ON site_asset(site_id, created_at)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS site_ai_article_job (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    site_id INTEGER NOT NULL,
                    topic TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    risk_checklist_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'draft_generated',
                    article_id INTEGER NOT NULL DEFAULT 0,
                    image_prompt TEXT NOT NULL DEFAULT '',
                    image_asset_id INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (site_id) REFERENCES site_studio(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_site_ai_article_job_site ON site_ai_article_job(site_id, created_at)")
        self._seed_builtin_theme_presets(conn)

    def _seed_builtin_theme_presets(self, conn: Any) -> None:
        for preset in list_theme_templates():
            params = (
                str(preset.get("code") or ""),
                str(preset.get("name") or ""),
                str(preset.get("description") or ""),
                str(preset.get("category") or ""),
                str(preset.get("preview") or ""),
                _json_dump(preset.get("tokens") or {}),
                _json_dump(preset.get("home_blocks") or []),
                True,
            )
            conn.execute(
                """
                INSERT INTO site_theme_preset (
                    code, name, description, category, preview_image_url, tokens_json,
                    blocks_seed_json, is_builtin, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(code) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    category = excluded.category,
                    preview_image_url = excluded.preview_image_url,
                    tokens_json = excluded.tokens_json,
                    blocks_seed_json = excluded.blocks_seed_json,
                    is_builtin = excluded.is_builtin,
                    updated_at = CURRENT_TIMESTAMP
                """,
                params,
            )

    def _row_to_dict(self, row: Any, *, json_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
        if row is None:
            return None
        if isinstance(row, dict):
            payload = dict(row)
        elif hasattr(row, "keys"):
            payload = {key: row[key] for key in row.keys()}
        else:
            return None
        for field in json_fields:
            payload[field] = _json_load(payload.get(field), [])
        for key in (
            "show_in_menu",
            "is_home",
            "is_visible",
            "is_primary",
            "is_active",
            "privacy_accepted",
            "show_legal_tools",
            "show_applications",
            "show_legal_news",
            "is_published",
            "cookie_banner_enabled",
            "analytics_enabled",
        ):
            if key in payload:
                payload[key] = bool(payload[key])
        for field in (
            "design_tokens_json",
            "typography_json",
            "layout_json",
            "effects_json",
            "seo_json",
            "tokens_json",
            "blocks_seed_json",
            "snapshot_json",
            "payload_json",
            "result_json",
            "risk_checklist_json",
        ):
            if field in payload:
                default = [] if field in {"blocks_seed_json", "risk_checklist_json"} else {}
                payload[field] = _json_load(payload.get(field), default)
        return payload

    @staticmethod
    def _valore_aggiornato(payload: dict[str, Any], current: dict[str, Any] | None, campo: str) -> Any:
        """Il valore del campo dopo l'aggiornamento: quello inviato, anche vuoto; altrimenti l'attuale.

        Con `payload.get(campo) or current.get(campo)` un campo svuotato nel
        modulo tornava al valore precedente e non si poteva più cancellare
        (una descrizione, un profilo social, gli orari di una sede). Chi non
        invia il campo lo lascia com'è.
        """
        if campo in payload and payload.get(campo) is not None:
            return payload.get(campo)
        return (current or {}).get(campo)

    def _insert_returning_id(self, conn: Any, sql: str, params: tuple[Any, ...]) -> int:
        statement = str(sql or "").strip().rstrip(";")
        if self._postgres_backend is not None:
            row = conn.execute(f"{statement} RETURNING id", params).fetchone()
            if row is None:
                raise RuntimeError("Inserimento senza id restituito.")
            if isinstance(row, dict):
                return int(row.get("id") or next(iter(row.values()), 0) or 0)
            return int((row or [0])[0] or 0)
        cursor = conn.execute(statement, params)
        return int(cursor.lastrowid)

    def _unique_site_slug(self, requested_slug: str, *, exclude_site_id: int | None = None) -> str:
        base = slugify(requested_slug)
        with self._connect() as conn:
            candidate = base
            suffix = 2
            while True:
                if exclude_site_id:
                    row = conn.execute(
                        "SELECT id FROM site_studio WHERE public_slug = ? AND id <> ? LIMIT 1",
                        (candidate, int(exclude_site_id)),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT id FROM site_studio WHERE public_slug = ? LIMIT 1",
                        (candidate,),
                    ).fetchone()
                if not row:
                    return candidate
                candidate = f"{base}-{suffix}"
                suffix += 1

    def _unique_content_slug(
        self,
        table: str,
        site_id: int,
        requested_slug: str,
        *,
        exclude_id: int | None = None,
        is_page: bool = False,
        is_home: bool = False,
    ) -> str:
        base = normalize_page_slug(requested_slug, is_home=is_home) if is_page else slugify(requested_slug)
        with self._connect() as conn:
            candidate = base
            suffix = 2
            while True:
                if exclude_id:
                    row = conn.execute(
                        f"SELECT id FROM {table} WHERE site_id = ? AND slug = ? AND id <> ? LIMIT 1",
                        (int(site_id), candidate, int(exclude_id)),
                    ).fetchone()
                else:
                    row = conn.execute(
                        f"SELECT id FROM {table} WHERE site_id = ? AND slug = ? LIMIT 1",
                        (int(site_id), candidate),
                    ).fetchone()
                if not row:
                    return candidate
                candidate = f"{base}-{suffix}"
                suffix += 1

    def _seed_site_defaults(
        self,
        site_id: int,
        *,
        public_slug: str,
        page_seed: list[dict[str, Any]] | None = None,
        professional_seed: dict[str, Any] | None = None,
        office_seed: dict[str, Any] | None = None,
        article_seed: list[dict[str, Any]] | None = None,
    ) -> None:
        pages = self.list_pages(site_id)
        if not pages:
            for row in page_seed or []:
                self.save_page(site_id, row)
        if not self.list_services(site_id):
            for row in default_service_seed():
                self.save_service(site_id, row)
        if not self.list_articles(site_id):
            for row in article_seed or []:
                self.save_article(site_id, row)
        if professional_seed and not self.list_professionals(site_id):
            self.save_professional(site_id, professional_seed)
        if office_seed and not self.list_offices(site_id):
            office = self.save_office(site_id, office_seed)
            self.save_booking_rule(
                site_id,
                {
                    "office_id": office["id"],
                    "weekday": 1,
                    "start_time": "09:30",
                    "end_time": "12:30",
                    "slot_minutes": 30,
                    "max_requests_per_slot": 1,
                    "is_active": True,
                },
            )
            self.save_booking_rule(
                site_id,
                {
                    "office_id": office["id"],
                    "weekday": 3,
                    "start_time": "15:00",
                    "end_time": "18:00",
                    "slot_minutes": 30,
                    "max_requests_per_slot": 1,
                    "is_active": True,
                },
            )

    def get_site_by_id(self, site_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM site_studio WHERE id = ? LIMIT 1", (int(site_id),)).fetchone()
        return self._row_to_dict(row)

    def get_site_by_tenant_slug(self, tenant_slug: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM site_studio WHERE tenant_slug = ? LIMIT 1",
                (clean_text(tenant_slug).lower(),),
            ).fetchone()
        return self._row_to_dict(row)

    def get_site_by_public_slug(self, public_slug: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM site_studio WHERE public_slug = ? LIMIT 1",
                (slugify(public_slug),),
            ).fetchone()
        return self._row_to_dict(row)

    def list_sites(
        self,
        *,
        query: str = "",
        published_only: bool = False,
        active_only: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses = ["1 = 1"]
        params: list[Any] = []
        if published_only:
            clauses.append("is_published = TRUE")
        if active_only:
            clauses.append("is_active = TRUE")
        if query:
            token = f"%{clean_text(query).lower()}%"
            clauses.append(
                "("
                "LOWER(tenant_slug) LIKE ? OR LOWER(studio_nome) LIKE ? OR LOWER(site_name) LIKE ? OR LOWER(public_slug) LIKE ?"
                ")"
            )
            params.extend([token, token, token, token])
        params.append(int(limit or 200))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM site_studio
                WHERE {' AND '.join(clauses)}
                ORDER BY is_published DESC, updated_at DESC, site_name ASC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [self._row_to_dict(row) or {} for row in rows]

    def ensure_site(
        self,
        tenant_slug: str,
        *,
        defaults: dict[str, Any],
        page_seed: list[dict[str, Any]] | None = None,
        professional_seed: dict[str, Any] | None = None,
        office_seed: dict[str, Any] | None = None,
        article_seed: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        existing = self.get_site_by_tenant_slug(tenant_slug)
        if existing:
            self._seed_site_defaults(
                int(existing["id"]),
                public_slug=str(existing.get("public_slug") or ""),
                page_seed=page_seed,
                professional_seed=professional_seed,
                office_seed=office_seed,
                article_seed=article_seed,
            )
            return self.get_site_by_id(int(existing["id"])) or existing

        public_slug = self._unique_site_slug(str(defaults.get("public_slug") or tenant_slug))
        with self._connect() as conn:
            site_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_studio (
                    tenant_slug, studio_nome, site_name, public_slug, site_title, site_description,
                    hero_claim, logo_url, favicon_url, primary_color, secondary_color, accent_color,
                    contact_email, contact_phone, whatsapp_number, address, city, province, zip_code,
                    footer_text, facebook_url, instagram_url, linkedin_url,
                    show_legal_tools, show_applications, show_legal_news, is_published, is_active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    clean_text(defaults.get("tenant_slug") or tenant_slug).lower(),
                    clean_text(defaults.get("studio_nome")),
                    clean_text(defaults.get("site_name")),
                    public_slug,
                    clean_text(defaults.get("site_title")),
                    clean_text(defaults.get("site_description")),
                    clean_text(defaults.get("hero_claim")),
                    clean_text(defaults.get("logo_url")),
                    clean_text(defaults.get("favicon_url")),
                    clean_text(defaults.get("primary_color")),
                    clean_text(defaults.get("secondary_color")),
                    clean_text(defaults.get("accent_color")),
                    clean_text(defaults.get("contact_email")),
                    clean_text(defaults.get("contact_phone")),
                    clean_text(defaults.get("whatsapp_number")),
                    clean_text(defaults.get("address")),
                    clean_text(defaults.get("city")),
                    clean_text(defaults.get("province")),
                    clean_text(defaults.get("zip_code")),
                    clean_text(defaults.get("footer_text")),
                    clean_text(defaults.get("facebook_url")),
                    clean_text(defaults.get("instagram_url")),
                    clean_text(defaults.get("linkedin_url")),
                    truthy(defaults.get("show_legal_tools")),
                    truthy(defaults.get("show_applications")),
                    truthy(defaults.get("show_legal_news")),
                    truthy(defaults.get("is_published")),
                    defaults.get("is_active") is not False,
                ),
            )
            conn.commit()
        self._seed_site_defaults(
            site_id,
            public_slug=public_slug,
            page_seed=page_seed,
            professional_seed=professional_seed,
            office_seed=office_seed,
            article_seed=article_seed,
        )
        return self.get_site_by_id(site_id) or {}

    def save_site(self, site_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        current = self.get_site_by_id(site_id)
        if current is None:
            return None
        public_slug = self._unique_site_slug(
            str(payload.get("public_slug") or current.get("public_slug") or ""),
            exclude_site_id=site_id,
        )
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE site_studio
                SET studio_nome = ?, site_name = ?, public_slug = ?, site_title = ?, site_description = ?,
                    hero_claim = ?, logo_url = ?, favicon_url = ?, primary_color = ?, secondary_color = ?,
                    accent_color = ?, contact_email = ?, contact_phone = ?, whatsapp_number = ?, address = ?,
                    city = ?, province = ?, zip_code = ?, footer_text = ?, facebook_url = ?, instagram_url = ?,
                    linkedin_url = ?, show_legal_tools = ?, show_applications = ?, show_legal_news = ?,
                    is_published = ?, is_active = ?, theme_template = ?, theme_variant = ?,
                    design_tokens_json = ?, typography_json = ?, layout_json = ?, effects_json = ?,
                    custom_css = ?, cookie_banner_enabled = ?, analytics_enabled = ?,
                    analytics_provider = ?, analytics_id = ?, seo_json = ?, legal_disclaimer = ?,
                    privacy_url = ?, cookie_policy_url = ?, accessibility_statement_url = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    clean_text(payload.get("studio_nome") or current.get("studio_nome")),
                    clean_text(payload.get("site_name") or current.get("site_name")),
                    public_slug,
                    clean_text(self._valore_aggiornato(payload, current, "site_title")),
                    clean_text(self._valore_aggiornato(payload, current, "site_description")),
                    clean_text(self._valore_aggiornato(payload, current, "hero_claim")),
                    clean_text(payload.get("logo_url") or current.get("logo_url")),
                    clean_text(payload.get("favicon_url") or current.get("favicon_url")),
                    clean_text(payload.get("primary_color") or current.get("primary_color")),
                    clean_text(payload.get("secondary_color") or current.get("secondary_color")),
                    clean_text(payload.get("accent_color") or current.get("accent_color")),
                    clean_text(self._valore_aggiornato(payload, current, "contact_email")),
                    clean_text(self._valore_aggiornato(payload, current, "contact_phone")),
                    clean_text(self._valore_aggiornato(payload, current, "whatsapp_number")),
                    clean_text(self._valore_aggiornato(payload, current, "address")),
                    clean_text(self._valore_aggiornato(payload, current, "city")),
                    clean_text(self._valore_aggiornato(payload, current, "province")),
                    clean_text(self._valore_aggiornato(payload, current, "zip_code")),
                    clean_text(self._valore_aggiornato(payload, current, "footer_text")),
                    clean_text(self._valore_aggiornato(payload, current, "facebook_url")),
                    clean_text(self._valore_aggiornato(payload, current, "instagram_url")),
                    clean_text(self._valore_aggiornato(payload, current, "linkedin_url")),
                    truthy(payload.get("show_legal_tools", current.get("show_legal_tools"))),
                    truthy(payload.get("show_applications", current.get("show_applications"))),
                    truthy(payload.get("show_legal_news", current.get("show_legal_news"))),
                    truthy(payload.get("is_published", current.get("is_published"))),
                    payload.get("is_active", current.get("is_active")) is not False,
                    clean_text(payload.get("theme_template") or current.get("theme_template") or DEFAULT_THEME_TEMPLATE),
                    clean_text(payload.get("theme_variant") or current.get("theme_variant") or "default"),
                    _json_column_value(
                        payload.get("design_tokens_json", current.get("design_tokens_json")),
                        {},
                    ),
                    _json_column_value(
                        payload.get("typography_json", current.get("typography_json")),
                        {},
                    ),
                    _json_column_value(payload.get("layout_json", current.get("layout_json")), {}),
                    _json_column_value(payload.get("effects_json", current.get("effects_json")), {}),
                    sanitize_custom_css(payload.get("custom_css", current.get("custom_css"))),
                    truthy(payload.get("cookie_banner_enabled", current.get("cookie_banner_enabled"))),
                    truthy(payload.get("analytics_enabled", current.get("analytics_enabled"))),
                    clean_text(self._valore_aggiornato(payload, current, "analytics_provider")),
                    clean_text(self._valore_aggiornato(payload, current, "analytics_id")),
                    _json_column_value(payload.get("seo_json", current.get("seo_json")), {}),
                    clean_text(self._valore_aggiornato(payload, current, "legal_disclaimer")),
                    clean_text(self._valore_aggiornato(payload, current, "privacy_url")),
                    clean_text(self._valore_aggiornato(payload, current, "cookie_policy_url")),
                    clean_text(self._valore_aggiornato(payload, current, "accessibility_statement_url")),
                    int(site_id),
                ),
            )
            conn.commit()
        return self.get_site_by_id(site_id)

    def save_page_blocks(self, site_id: int, page_id: int, blocks: Any) -> dict[str, Any] | None:
        normalized = normalize_blocks(blocks)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE site_page
                SET body_json = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND site_id = ?
                """,
                (_json_dump(normalized), int(page_id), int(site_id)),
            )
            conn.commit()
        return self.get_page(site_id, page_id)

    def list_theme_presets(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM site_theme_preset ORDER BY is_builtin DESC, category ASC, name ASC"
            ).fetchall()
        return [self._row_to_dict(row) or {} for row in rows]

    def save_design_revision(
        self,
        site_id: int,
        *,
        label: str,
        snapshot: dict[str, Any],
        created_by: str = "",
    ) -> dict[str, Any]:
        with self._connect() as conn:
            revision_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_design_revision (site_id, label, snapshot_json, created_by)
                VALUES (?, ?, ?, ?)
                """,
                (int(site_id), clean_text(label), _json_dump(snapshot), clean_text(created_by)),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM site_design_revision WHERE id = ? AND site_id = ? LIMIT 1",
                (int(revision_id), int(site_id)),
            ).fetchone()
        return self._row_to_dict(row) or {}

    def list_design_revisions(self, site_id: int, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM site_design_revision
                WHERE site_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (int(site_id), int(limit or 20)),
            ).fetchall()
        return [self._row_to_dict(row) or {} for row in rows]

    def list_design_revision_headers(self, site_id: int, *, limit: int, offset: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, label, created_at, created_by FROM site_design_revision
                WHERE site_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (int(site_id), int(limit), int(offset)),
            ).fetchall()
        return [self._row_to_dict(row) or {} for row in rows]

    def get_design_revision(self, site_id: int, revision_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM site_design_revision WHERE site_id = ? AND id = ? LIMIT 1",
                (int(site_id), int(revision_id)),
            ).fetchone()
        return self._row_to_dict(row)

    def restore_design_revision(self, site_id: int, revision_id: int) -> dict[str, Any]:
        revision = self.get_design_revision(site_id, revision_id)
        if revision is None:
            raise ValueError("Revisione non trovata per lo studio corrente.")
        snapshot = revision.get("snapshot_json") or {}
        site_payload = dict((snapshot.get("site") or {}) if isinstance(snapshot, dict) else {})
        if site_payload:
            self.save_site(site_id, site_payload)
        pages = snapshot.get("pages") if isinstance(snapshot, dict) else []
        if isinstance(pages, list):
            for page in pages:
                if not isinstance(page, dict) or not page.get("id"):
                    continue
                current = self.get_page(site_id, int(page["id"]))
                if current is None:
                    continue
                self.save_page(site_id, page, page_id=int(page["id"]))
        return self.snapshot_site_design(site_id)

    def snapshot_site_design(self, site_id: int) -> dict[str, Any]:
        site = self.get_site_by_id(site_id) or {}
        return {
            "site_id": int(site_id),
            "theme": theme_snapshot(site),
            "site": {
                "theme_template": site.get("theme_template") or DEFAULT_THEME_TEMPLATE,
                "theme_variant": site.get("theme_variant") or "default",
                "design_tokens_json": site.get("design_tokens_json") or {},
                "typography_json": site.get("typography_json") or {},
                "layout_json": site.get("layout_json") or {},
                "effects_json": site.get("effects_json") or {},
                "custom_css": site.get("custom_css") or "",
            },
            "pages": self.list_pages(site_id),
        }

    def list_assets(self, site_id: int, *, limit: int | None = 120) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_asset",
            site_id=site_id,
            order_by="created_at DESC, id DESC",
            limit=limit,
        )

    def get_asset(self, site_id: int, asset_id: int) -> dict[str, Any] | None:
        return self._get_row("site_asset", site_id=site_id, row_id=asset_id)

    def create_asset(self, site_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            asset_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_asset (
                    site_id, filename, original_filename, url, title, alt_text, caption,
                    category, size_bytes, mime_type, width, height
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(site_id),
                    clean_text(payload.get("filename")),
                    clean_text(payload.get("original_filename")),
                    clean_text(payload.get("url")),
                    clean_text(payload.get("title")),
                    clean_text(payload.get("alt_text")),
                    clean_text(payload.get("caption")),
                    clean_text(payload.get("category") or "generale"),
                    int(payload.get("size_bytes") or 0),
                    clean_text(payload.get("mime_type")),
                    int(payload.get("width") or 0),
                    int(payload.get("height") or 0),
                ),
            )
            conn.commit()
        return self.get_asset(site_id, asset_id) or {}

    def delete_asset(self, site_id: int, asset_id: int) -> None:
        self._delete_row("site_asset", site_id=site_id, row_id=asset_id)

    def create_ai_article_job(self, site_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        result = payload.get("result_json") or {}
        risks = payload.get("risk_checklist_json") or []
        with self._connect() as conn:
            job_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_ai_article_job (
                    site_id, topic, payload_json, result_json, risk_checklist_json,
                    status, article_id, image_prompt, image_asset_id, created_by, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    int(site_id),
                    clean_text(payload.get("topic")),
                    _json_dump(payload.get("payload_json") or {}),
                    _json_dump(result),
                    _json_dump(risks),
                    clean_text(payload.get("status") or "draft_generated"),
                    int(payload.get("article_id") or 0),
                    clean_text(payload.get("image_prompt") or result.get("image_prompt")),
                    int(payload.get("image_asset_id") or 0),
                    clean_text(payload.get("created_by")),
                ),
            )
            conn.commit()
        return self.get_ai_article_job(site_id, job_id) or {}

    def list_ai_article_jobs(self, site_id: int, *, limit: int | None = 30, offset: int = 0) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_ai_article_job",
            site_id=site_id,
            order_by="created_at DESC, id DESC",
            json_fields=("payload_json", "result_json", "risk_checklist_json"),
            limit=limit,
            offset=offset,
        )

    def get_ai_article_job(self, site_id: int, job_id: int) -> dict[str, Any] | None:
        return self._get_row(
            "site_ai_article_job",
            site_id=site_id,
            row_id=job_id,
            json_fields=("payload_json", "result_json", "risk_checklist_json"),
        )

    def update_ai_article_job(self, site_id: int, job_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        current = self.get_ai_article_job(site_id, job_id)
        if current is None:
            return None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE site_ai_article_job
                SET result_json = ?, risk_checklist_json = ?, status = ?, article_id = ?,
                    image_prompt = ?, image_asset_id = ?, updated_at = CURRENT_TIMESTAMP
                WHERE site_id = ? AND id = ?
                """,
                (
                    _json_dump(payload.get("result_json", current.get("result_json") or {})),
                    _json_dump(payload.get("risk_checklist_json", current.get("risk_checklist_json") or [])),
                    clean_text(payload.get("status") or current.get("status")),
                    int(payload.get("article_id", current.get("article_id") or 0) or 0),
                    clean_text(self._valore_aggiornato(payload, current, "image_prompt")),
                    int(payload.get("image_asset_id", current.get("image_asset_id") or 0) or 0),
                    int(site_id),
                    int(job_id),
                ),
            )
            conn.commit()
        return self.get_ai_article_job(site_id, job_id)

    def _list_rows(
        self,
        table: str,
        *,
        site_id: int,
        where: str = "",
        params: tuple[Any, ...] = (),
        order_by: str = "id ASC",
        json_fields: tuple[str, ...] = (),
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {table} WHERE site_id = ?"
        query_params: list[Any] = [int(site_id)]
        if where:
            sql += f" AND {where}"
            query_params.extend(params)
        sql += f" ORDER BY {order_by}"
        if limit:
            sql += " LIMIT ?"
            query_params.append(int(limit))
            if offset:
                sql += " OFFSET ?"
                query_params.append(int(offset))
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(query_params)).fetchall()
        return [self._row_to_dict(row, json_fields=json_fields) or {} for row in rows]

    def _get_row(
        self,
        table: str,
        *,
        site_id: int,
        row_id: int | None = None,
        slug: str = "",
        published_only: bool = False,
        json_fields: tuple[str, ...] = (),
    ) -> dict[str, Any] | None:
        clauses = ["site_id = ?"]
        params: list[Any] = [int(site_id)]
        if row_id is not None:
            clauses.append("id = ?")
            params.append(int(row_id))
        if slug:
            clauses.append("slug = ?")
            params.append(clean_text(slug))
        if published_only:
            clauses.append("status = 'published'")
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT * FROM {table} WHERE {' AND '.join(clauses)} LIMIT 1",
                tuple(params),
            ).fetchone()
        return self._row_to_dict(row, json_fields=json_fields)

    def _delete_row(self, table: str, *, site_id: int, row_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM {table} WHERE site_id = ? AND id = ?",
                (int(site_id), int(row_id)),
            )
            conn.commit()

    def list_pages(self, site_id: int, *, published_only: bool = False) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_page",
            site_id=site_id,
            where="status = 'published'" if published_only else "",
            order_by="sort_order ASC, title ASC",
            json_fields=("body_json",),
        )

    def get_page(self, site_id: int, page_id: int) -> dict[str, Any] | None:
        return self._get_row("site_page", site_id=site_id, row_id=page_id, json_fields=("body_json",))

    def get_page_by_slug(self, site_id: int, slug: str, *, published_only: bool = False) -> dict[str, Any] | None:
        return self._get_row(
            "site_page",
            site_id=site_id,
            slug=slug,
            published_only=published_only,
            json_fields=("body_json",),
        )

    def save_page(self, site_id: int, payload: dict[str, Any], *, page_id: int | None = None) -> dict[str, Any]:
        current = self.get_page(site_id, page_id) if page_id else None
        is_home = truthy(payload.get("is_home", current.get("is_home") if current else False))
        slug = self._unique_content_slug(
            "site_page",
            site_id,
            str(payload.get("slug") or payload.get("title") or (current.get("slug") if current else "")),
            exclude_id=page_id,
            is_page=True,
            is_home=is_home,
        )
        body = parse_blocks(payload.get("body_json") if "body_json" in payload else (current.get("body_json") if current else []))
        with self._connect() as conn:
            if is_home:
                if page_id:
                    conn.execute(
                        "UPDATE site_page SET is_home = FALSE WHERE site_id = ? AND id <> ?",
                        (int(site_id), int(page_id)),
                    )
                else:
                    conn.execute("UPDATE site_page SET is_home = FALSE WHERE site_id = ?", (int(site_id),))
            if current:
                conn.execute(
                    """
                    UPDATE site_page
                    SET title = ?, slug = ?, excerpt = ?, body_json = ?, status = ?, show_in_menu = ?,
                        sort_order = ?, is_home = ?, seo_title = ?, seo_description = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        clean_text(payload.get("title") or current.get("title")),
                        slug,
                        clean_text(self._valore_aggiornato(payload, current, "excerpt")),
                        _json_dump(body),
                        clean_text(payload.get("status") or current.get("status") or "draft"),
                        truthy(payload.get("show_in_menu", current.get("show_in_menu"))),
                        int(self._valore_aggiornato(payload, current, "sort_order") or 0),
                        is_home,
                        clean_text(self._valore_aggiornato(payload, current, "seo_title")),
                        clean_text(self._valore_aggiornato(payload, current, "seo_description")),
                        int(page_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(page_id)
            else:
                target_id = self._insert_returning_id(
                    conn,
                    """
                    INSERT INTO site_page (
                        site_id, title, slug, excerpt, body_json, status, show_in_menu,
                        sort_order, is_home, seo_title, seo_description, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        int(site_id),
                        clean_text(payload.get("title")),
                        slug,
                        clean_text(payload.get("excerpt")),
                        _json_dump(body),
                        clean_text(payload.get("status") or "draft"),
                        truthy(payload.get("show_in_menu", True)),
                        int(payload.get("sort_order") or 0),
                        is_home,
                        clean_text(payload.get("seo_title")),
                        clean_text(payload.get("seo_description")),
                    ),
                )
                conn.commit()
        return self.get_page(site_id, target_id) or {}

    def delete_page(self, site_id: int, page_id: int) -> None:
        self._delete_row("site_page", site_id=site_id, row_id=page_id)

    def list_articles(self, site_id: int, *, published_only: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_article",
            site_id=site_id,
            where="status = 'published'" if published_only else "",
            order_by="COALESCE(NULLIF(published_at, ''), CAST(created_at AS TEXT)) DESC, id DESC",
            json_fields=("body_json",),
            limit=limit,
        )

    def get_article(self, site_id: int, article_id: int) -> dict[str, Any] | None:
        return self._get_row("site_article", site_id=site_id, row_id=article_id, json_fields=("body_json",))

    def get_article_by_slug(self, site_id: int, slug: str, *, published_only: bool = False) -> dict[str, Any] | None:
        return self._get_row(
            "site_article",
            site_id=site_id,
            slug=slug,
            published_only=published_only,
            json_fields=("body_json",),
        )

    def save_article(self, site_id: int, payload: dict[str, Any], *, article_id: int | None = None) -> dict[str, Any]:
        current = self.get_article(site_id, article_id) if article_id else None
        slug = self._unique_content_slug(
            "site_article",
            site_id,
            str(payload.get("slug") or payload.get("title") or (current.get("slug") if current else "")),
            exclude_id=article_id,
        )
        body = parse_blocks(payload.get("body_json") if "body_json" in payload else (current.get("body_json") if current else []))
        with self._connect() as conn:
            if current:
                conn.execute(
                    """
                    UPDATE site_article
                    SET title = ?, slug = ?, excerpt = ?, cover_url = ?, category = ?, tags_csv = ?,
                        author_name = ?, body_json = ?, status = ?, published_at = ?, seo_title = ?,
                        seo_description = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        clean_text(payload.get("title") or current.get("title")),
                        slug,
                        clean_text(self._valore_aggiornato(payload, current, "excerpt")),
                        clean_text(self._valore_aggiornato(payload, current, "cover_url")),
                        clean_text(self._valore_aggiornato(payload, current, "category")),
                        clean_text(self._valore_aggiornato(payload, current, "tags_csv")),
                        clean_text(self._valore_aggiornato(payload, current, "author_name")),
                        _json_dump(body),
                        clean_text(payload.get("status") or current.get("status") or "draft"),
                        clean_text(self._valore_aggiornato(payload, current, "published_at")),
                        clean_text(self._valore_aggiornato(payload, current, "seo_title")),
                        clean_text(self._valore_aggiornato(payload, current, "seo_description")),
                        int(article_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(article_id)
            else:
                target_id = self._insert_article(conn, site_id, payload, slug, body)
                conn.commit()
        return self.get_article(site_id, target_id) or {}

    def _insert_article(self, conn: Any, site_id: int, payload: dict[str, Any], slug: str, body: list) -> int:
        return self._insert_returning_id(
            conn,
            """
            INSERT INTO site_article (
                site_id, title, slug, excerpt, cover_url, category, tags_csv, author_name,
                body_json, status, published_at, seo_title, seo_description, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                int(site_id),
                clean_text(payload.get("title")),
                slug,
                clean_text(payload.get("excerpt")),
                clean_text(payload.get("cover_url")),
                clean_text(payload.get("category")),
                clean_text(payload.get("tags_csv")),
                clean_text(payload.get("author_name")),
                _json_dump(body),
                clean_text(payload.get("status") or "draft"),
                clean_text(payload.get("published_at")),
                clean_text(payload.get("seo_title")),
                clean_text(payload.get("seo_description")),
            ),
        )

    def save_article_for_job(
        self, site_id: int, job: dict[str, Any], payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Salva la bozza e il collegamento alla lavorazione nella stessa transazione."""
        job_id = int(job["id"])
        slug = self._unique_content_slug("site_article", site_id, str(payload.get("slug") or payload.get("title") or ""))
        body = parse_blocks(payload.get("body_json"))
        with self._connect() as conn:
            query = "SELECT * FROM site_ai_article_job WHERE site_id = ? AND id = ?"
            if self._postgres_backend is not None:
                query += " FOR UPDATE"
            else:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(query, (site_id, job_id)).fetchone()
            corrente = self._row_to_dict(row, json_fields=("payload_json", "result_json", "risk_checklist_json"))
            if corrente != job or corrente.get("article_id"):
                raise ValueError("La lavorazione è cambiata. Riapri la proposta.")
            articolo_id = self._insert_article(conn, site_id, payload, slug, body)
            conn.execute(
                """UPDATE site_ai_article_job SET status = ?, article_id = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE site_id = ? AND id = ?""",
                ("draft_created", articolo_id, site_id, job_id),
            )
            conn.commit()
        return self.get_article(site_id, articolo_id) or {}

    def delete_article(self, site_id: int, article_id: int) -> None:
        self._delete_row("site_article", site_id=site_id, row_id=article_id)

    def list_services(self, site_id: int) -> list[dict[str, Any]]:
        return self._list_rows("site_service", site_id=site_id, order_by="sort_order ASC, title ASC")

    def get_service(self, site_id: int, service_id: int) -> dict[str, Any] | None:
        return self._get_row("site_service", site_id=site_id, row_id=service_id)

    def save_service(self, site_id: int, payload: dict[str, Any], *, service_id: int | None = None) -> dict[str, Any]:
        current = self.get_service(site_id, service_id) if service_id else None
        slug = self._unique_content_slug(
            "site_service",
            site_id,
            str(payload.get("slug") or payload.get("title") or (current.get("slug") if current else "")),
            exclude_id=service_id,
        )
        with self._connect() as conn:
            if current:
                conn.execute(
                    """
                    UPDATE site_service
                    SET title = ?, slug = ?, short_description = ?, long_description = ?, icon = ?,
                        sort_order = ?, is_visible = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        clean_text(payload.get("title") or current.get("title")),
                        slug,
                        clean_text(self._valore_aggiornato(payload, current, "short_description")),
                        clean_text(self._valore_aggiornato(payload, current, "long_description")),
                        clean_text(self._valore_aggiornato(payload, current, "icon")),
                        int(self._valore_aggiornato(payload, current, "sort_order") or 0),
                        truthy(payload.get("is_visible", current.get("is_visible"))),
                        int(service_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(service_id)
            else:
                target_id = self._insert_returning_id(
                    conn,
                    """
                    INSERT INTO site_service (
                        site_id, title, slug, short_description, long_description, icon,
                        sort_order, is_visible, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        int(site_id),
                        clean_text(payload.get("title")),
                        slug,
                        clean_text(payload.get("short_description")),
                        clean_text(payload.get("long_description")),
                        clean_text(payload.get("icon")),
                        int(payload.get("sort_order") or 0),
                        truthy(payload.get("is_visible", True)),
                    ),
                )
                conn.commit()
        return self.get_service(site_id, target_id) or {}

    def delete_service(self, site_id: int, service_id: int) -> None:
        self._delete_row("site_service", site_id=site_id, row_id=service_id)

    def list_professionals(self, site_id: int) -> list[dict[str, Any]]:
        return self._list_rows("site_professional", site_id=site_id, order_by="sort_order ASC, full_name ASC")

    def get_professional(self, site_id: int, professional_id: int) -> dict[str, Any] | None:
        return self._get_row("site_professional", site_id=site_id, row_id=professional_id)

    def save_professional(
        self,
        site_id: int,
        payload: dict[str, Any],
        *,
        professional_id: int | None = None,
    ) -> dict[str, Any]:
        current = self.get_professional(site_id, professional_id) if professional_id else None
        with self._connect() as conn:
            if current:
                conn.execute(
                    """
                    UPDATE site_professional
                    SET full_name = ?, role_title = ?, bio = ?, photo_url = ?, email = ?, phone = ?,
                        sort_order = ?, is_visible = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        clean_text(payload.get("full_name") or current.get("full_name")),
                        clean_text(self._valore_aggiornato(payload, current, "role_title")),
                        clean_text(self._valore_aggiornato(payload, current, "bio")),
                        clean_text(self._valore_aggiornato(payload, current, "photo_url")),
                        clean_text(self._valore_aggiornato(payload, current, "email")),
                        clean_text(self._valore_aggiornato(payload, current, "phone")),
                        int(self._valore_aggiornato(payload, current, "sort_order") or 0),
                        truthy(payload.get("is_visible", current.get("is_visible"))),
                        int(professional_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(professional_id)
            else:
                target_id = self._insert_returning_id(
                    conn,
                    """
                    INSERT INTO site_professional (
                        site_id, full_name, role_title, bio, photo_url, email, phone,
                        sort_order, is_visible, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        int(site_id),
                        clean_text(payload.get("full_name")),
                        clean_text(payload.get("role_title")),
                        clean_text(payload.get("bio")),
                        clean_text(payload.get("photo_url")),
                        clean_text(payload.get("email")),
                        clean_text(payload.get("phone")),
                        int(payload.get("sort_order") or 0),
                        truthy(payload.get("is_visible", True)),
                    ),
                )
                conn.commit()
        return self.get_professional(site_id, target_id) or {}

    def delete_professional(self, site_id: int, professional_id: int) -> None:
        self._delete_row("site_professional", site_id=site_id, row_id=professional_id)

    def list_offices(self, site_id: int) -> list[dict[str, Any]]:
        return self._list_rows("site_office", site_id=site_id, order_by="is_primary DESC, name ASC")

    def get_office(self, site_id: int, office_id: int) -> dict[str, Any] | None:
        return self._get_row("site_office", site_id=site_id, row_id=office_id)

    def save_office(self, site_id: int, payload: dict[str, Any], *, office_id: int | None = None) -> dict[str, Any]:
        current = self.get_office(site_id, office_id) if office_id else None
        is_primary = truthy(payload.get("is_primary", current.get("is_primary") if current else False))
        with self._connect() as conn:
            if is_primary:
                if office_id:
                    conn.execute("UPDATE site_office SET is_primary = FALSE WHERE site_id = ? AND id <> ?", (int(site_id), int(office_id)))
                else:
                    conn.execute("UPDATE site_office SET is_primary = FALSE WHERE site_id = ?", (int(site_id),))
            if current:
                conn.execute(
                    """
                    UPDATE site_office
                    SET name = ?, address = ?, city = ?, province = ?, zip_code = ?, lat = ?, lng = ?,
                        phone = ?, email = ?, opening_hours = ?, map_url = ?, is_primary = ?, is_visible = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        clean_text(payload.get("name") or current.get("name")),
                        clean_text(self._valore_aggiornato(payload, current, "address")),
                        clean_text(self._valore_aggiornato(payload, current, "city")),
                        clean_text(self._valore_aggiornato(payload, current, "province")),
                        clean_text(self._valore_aggiornato(payload, current, "zip_code")),
                        clean_text(self._valore_aggiornato(payload, current, "lat")),
                        clean_text(self._valore_aggiornato(payload, current, "lng")),
                        clean_text(self._valore_aggiornato(payload, current, "phone")),
                        clean_text(self._valore_aggiornato(payload, current, "email")),
                        clean_text(self._valore_aggiornato(payload, current, "opening_hours")),
                        clean_text(self._valore_aggiornato(payload, current, "map_url")),
                        is_primary,
                        truthy(payload.get("is_visible", current.get("is_visible"))),
                        int(office_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(office_id)
            else:
                target_id = self._insert_returning_id(
                    conn,
                    """
                    INSERT INTO site_office (
                        site_id, name, address, city, province, zip_code, lat, lng, phone, email,
                        opening_hours, map_url, is_primary, is_visible, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        int(site_id),
                        clean_text(payload.get("name")),
                        clean_text(payload.get("address")),
                        clean_text(payload.get("city")),
                        clean_text(payload.get("province")),
                        clean_text(payload.get("zip_code")),
                        clean_text(payload.get("lat")),
                        clean_text(payload.get("lng")),
                        clean_text(payload.get("phone")),
                        clean_text(payload.get("email")),
                        clean_text(payload.get("opening_hours")),
                        clean_text(payload.get("map_url")),
                        is_primary,
                        truthy(payload.get("is_visible", True)),
                    ),
                )
                conn.commit()
        return self.get_office(site_id, target_id) or {}

    def delete_office(self, site_id: int, office_id: int) -> None:
        self._delete_row("site_office", site_id=site_id, row_id=office_id)

    def list_booking_rules(self, site_id: int, *, active_only: bool = False) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_booking_rule",
            site_id=site_id,
            where="is_active = TRUE" if active_only else "",
            order_by="weekday ASC, start_time ASC",
        )

    def get_booking_rule(self, site_id: int, rule_id: int) -> dict[str, Any] | None:
        return self._get_row("site_booking_rule", site_id=site_id, row_id=rule_id)

    def save_booking_rule(self, site_id: int, payload: dict[str, Any], *, rule_id: int | None = None) -> dict[str, Any]:
        current = self.get_booking_rule(site_id, rule_id) if rule_id else None
        with self._connect() as conn:
            if current:
                conn.execute(
                    """
                    UPDATE site_booking_rule
                    SET office_id = ?, weekday = ?, start_time = ?, end_time = ?, slot_minutes = ?,
                        max_requests_per_slot = ?, is_active = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND site_id = ?
                    """,
                    (
                        int(self._valore_aggiornato(payload, current, "office_id") or 0),
                        int(self._valore_aggiornato(payload, current, "weekday") or 0),
                        clean_text(self._valore_aggiornato(payload, current, "start_time")),
                        clean_text(self._valore_aggiornato(payload, current, "end_time")),
                        int(self._valore_aggiornato(payload, current, "slot_minutes") or 30),
                        int(self._valore_aggiornato(payload, current, "max_requests_per_slot") or 1),
                        truthy(payload.get("is_active", current.get("is_active"))),
                        int(rule_id),
                        int(site_id),
                    ),
                )
                conn.commit()
                target_id = int(rule_id)
            else:
                target_id = self._insert_returning_id(
                    conn,
                    """
                    INSERT INTO site_booking_rule (
                        site_id, office_id, weekday, start_time, end_time, slot_minutes,
                        max_requests_per_slot, is_active, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        int(site_id),
                        int(payload.get("office_id") or 0),
                        int(payload.get("weekday") or 0),
                        clean_text(payload.get("start_time")),
                        clean_text(payload.get("end_time")),
                        int(payload.get("slot_minutes") or 30),
                        int(payload.get("max_requests_per_slot") or 1),
                        truthy(payload.get("is_active", True)),
                    ),
                )
                conn.commit()
        return self.get_booking_rule(site_id, target_id) or {}

    def delete_booking_rule(self, site_id: int, rule_id: int) -> None:
        self._delete_row("site_booking_rule", site_id=site_id, row_id=rule_id)

    def list_booking_requests(
        self,
        site_id: int,
        *,
        status: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        where = "status = ?" if status else ""
        params = (clean_text(status).lower(),) if status else ()
        return self._list_rows(
            "site_booking_request",
            site_id=site_id,
            where=where,
            params=params,
            order_by="created_at DESC, id DESC",
            limit=limit,
        )

    def get_booking_request(self, site_id: int, booking_request_id: int) -> dict[str, Any] | None:
        return self._get_row("site_booking_request", site_id=site_id, row_id=booking_request_id)

    def available_slots(self, site_id: int, requested_date_iso: str, *, office_id: int | None = None) -> list[dict[str, Any]]:
        return booking_slots_for_date(
            self.list_booking_rules(site_id, active_only=True),
            self.list_booking_requests(site_id, limit=1000),
            requested_date_iso=requested_date_iso,
            office_id=office_id,
        )

    def create_booking_request(self, site_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            request_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_booking_request (
                    site_id, office_id, customer_name, customer_email, customer_phone,
                    requested_date, requested_time, subject, notes, privacy_accepted, status,
                    agenda_event_id, reviewed_by, reviewed_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    int(site_id),
                    int(payload.get("office_id")) if payload.get("office_id") not in (None, "") else None,
                    clean_text(payload.get("customer_name")),
                    clean_text(payload.get("customer_email")),
                    clean_text(payload.get("customer_phone")),
                    clean_text(payload.get("requested_date")),
                    clean_text(payload.get("requested_time")),
                    clean_text(payload.get("subject")),
                    clean_text(payload.get("notes")),
                    truthy(payload.get("privacy_accepted")),
                    clean_text(payload.get("status") or "pending"),
                    clean_text(payload.get("agenda_event_id")),
                    clean_text(payload.get("reviewed_by")),
                    clean_text(payload.get("reviewed_at")),
                ),
            )
            conn.commit()
        return self.get_booking_request(site_id, request_id) or {}

    def update_booking_request(self, site_id: int, booking_request_id: int, **updates: Any) -> dict[str, Any] | None:
        current = self.get_booking_request(site_id, booking_request_id)
        if current is None:
            return None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE site_booking_request
                SET office_id = ?, customer_name = ?, customer_email = ?, customer_phone = ?,
                    requested_date = ?, requested_time = ?, subject = ?, notes = ?, privacy_accepted = ?,
                    status = ?, agenda_event_id = ?, reviewed_by = ?, reviewed_at = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND site_id = ?
                """,
                (
                    int(updates.get("office_id")) if updates.get("office_id") not in (None, "") else (int(current.get("office_id")) if current.get("office_id") not in (None, "") else None),
                    clean_text(updates.get("customer_name") or current.get("customer_name")),
                    clean_text(updates.get("customer_email") or current.get("customer_email")),
                    clean_text(updates.get("customer_phone") or current.get("customer_phone")),
                    clean_text(updates.get("requested_date") or current.get("requested_date")),
                    clean_text(updates.get("requested_time") or current.get("requested_time")),
                    clean_text(updates.get("subject") or current.get("subject")),
                    clean_text(updates.get("notes") or current.get("notes")),
                    truthy(updates.get("privacy_accepted", current.get("privacy_accepted"))),
                    clean_text(updates.get("status") or current.get("status")),
                    clean_text(updates.get("agenda_event_id") or current.get("agenda_event_id")),
                    clean_text(updates.get("reviewed_by") or current.get("reviewed_by")),
                    clean_text(updates.get("reviewed_at") or current.get("reviewed_at")),
                    int(booking_request_id),
                    int(site_id),
                ),
            )
            conn.commit()
        return self.get_booking_request(site_id, booking_request_id)

    def list_contact_submissions(self, site_id: int, *, limit: int = 200) -> list[dict[str, Any]]:
        return self._list_rows(
            "site_contact_submission",
            site_id=site_id,
            order_by="created_at DESC, id DESC",
            limit=limit,
        )

    def get_contact_submission(self, site_id: int, submission_id: int) -> dict[str, Any] | None:
        return self._get_row("site_contact_submission", site_id=site_id, row_id=submission_id)

    def create_contact_submission(self, site_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        with self._connect() as conn:
            submission_id = self._insert_returning_id(
                conn,
                """
                INSERT INTO site_contact_submission (
                    site_id, full_name, email, phone, subject, message, privacy_accepted
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(site_id),
                    clean_text(payload.get("full_name")),
                    clean_text(payload.get("email")),
                    clean_text(payload.get("phone")),
                    clean_text(payload.get("subject")),
                    clean_text(payload.get("message")),
                    truthy(payload.get("privacy_accepted")),
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM site_contact_submission WHERE id = ? AND site_id = ? LIMIT 1",
                (int(submission_id), int(site_id)),
            ).fetchone()
        return self._row_to_dict(row)

    def update_contact_submission_lead(self, site_id: int, submission_id: int, lead_cliente_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE site_contact_submission SET lead_cliente_id = ? WHERE id = ? AND site_id = ?",
                (clean_text(lead_cliente_id), int(submission_id), int(site_id)),
            )
            conn.commit()

    def site_stats(self, site_id: int) -> dict[str, Any]:
        tables = {
            "pages": "site_page",
            "articles": "site_article",
            "services": "site_service",
            "professionals": "site_professional",
            "offices": "site_office",
            "booking_requests": "site_booking_request",
            "contact_submissions": "site_contact_submission",
        }
        counts: dict[str, Any] = {}
        with self._connect() as conn:
            for key, table in tables.items():
                row = conn.execute(f"SELECT COUNT(*) AS total FROM {table} WHERE site_id = ?", (int(site_id),)).fetchone()
                if isinstance(row, dict):
                    counts[key] = int(row.get("total") or 0)
                else:
                    counts[key] = int((row or [0])[0] or 0)
            pending = conn.execute(
                "SELECT COUNT(*) AS total FROM site_booking_request WHERE site_id = ? AND status = 'pending'",
                (int(site_id),),
            ).fetchone()
        counts["pending_booking_requests"] = int((pending.get("total") if isinstance(pending, dict) else (pending or [0])[0]) or 0)
        return counts

    def platform_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            site_count = conn.execute("SELECT COUNT(*) AS total FROM site_studio").fetchone()
            published_count = conn.execute("SELECT COUNT(*) AS total FROM site_studio WHERE is_published = TRUE").fetchone()
            booking_count = conn.execute("SELECT COUNT(*) AS total FROM site_booking_request WHERE status = 'pending'").fetchone()
            contact_count = conn.execute("SELECT COUNT(*) AS total FROM site_contact_submission").fetchone()
        return {
            "sites": int((site_count.get("total") if isinstance(site_count, dict) else (site_count or [0])[0]) or 0),
            "published": int((published_count.get("total") if isinstance(published_count, dict) else (published_count or [0])[0]) or 0),
            "pending_bookings": int((booking_count.get("total") if isinstance(booking_count, dict) else (booking_count or [0])[0]) or 0),
            "contacts": int((contact_count.get("total") if isinstance(contact_count, dict) else (contact_count or [0])[0]) or 0),
        }

    def bootstrap_site_from_profile(
        self,
        *,
        tenant_slug: str,
        defaults: dict[str, Any],
        profile: Any,
    ) -> dict[str, Any]:
        existing = self.get_site_by_tenant_slug(tenant_slug)
        if existing is not None:
            public_slug = clean_text(existing.get("public_slug")) or clean_text(defaults.get("public_slug")) or slugify(defaults.get("site_name"))
        else:
            requested_public_slug = clean_text(defaults.get("public_slug")) or slugify(defaults.get("site_name"))
            public_slug = self._unique_site_slug(requested_public_slug)
        seeded_defaults = dict(defaults)
        seeded_defaults["public_slug"] = public_slug
        return self.ensure_site(
            tenant_slug,
            defaults=seeded_defaults,
            page_seed=default_page_seed(profile, public_slug),
            professional_seed=default_professional_seed(profile),
            office_seed=default_office_seed(profile),
            article_seed=default_article_seed(profile),
        )
