"""Dati professionali dello studio in uso, anche per il codice che legge ``app.config``.

Con più studi nella stessa installazione ``app.config`` è una sola memoria per tutti. I dati
professionali (denominazione, partita IVA, albo, IBAN) e le credenziali di invio sono invece di
ciascuno studio: qui la lettura di quelle chiavi, dentro il contesto di uno studio, risponde con la
sua configurazione. Un dato mancante resta vuoto: mai quello di un altro studio.

Base normativa: art. 5, par. 1, lett. f), e art. 32 GDPR (riservatezza e separazione dei dati);
art. 21 D.P.R. 633/1972 (dati di chi emette la fattura).
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Config, Flask, g, has_app_context

logger = logging.getLogger(__name__)

_IN_USO = "_dati_studio_in_uso"
_SMTP = ("SMTP_HOST", "SMTP_PORT", "SMTP_IMAP_HOST", "SMTP_IMAP_PORT", "SMTP_IMAP_USE_SSL", "SMTP_USER",
         "SMTP_PASS", "SMTP_FROM", "SMTP_FROM_NAME", "SMTP_USE_TLS")
_TWILIO = ("TWILIO_SID", "TWILIO_TOKEN", "TWILIO_NUMERO")
_STUDIO = ("STUDIO_NOME", "STUDIO_AVVOCATO", "PCT_STUDIO_AVVOCATO", "STUDIO_NUMERO_ISCRIZIONE_ALBO",
           "STUDIO_ORDINE_AVVOCATI", "STUDIO_PIVA", "STUDIO_CF", "STUDIO_INDIRIZZO_VIA", "STUDIO_CAP", "STUDIO_CITY",
           "STUDIO_PROVINCE", "STUDIO_INDIRIZZO", "STUDIO_IBAN", "STUDIO_BANCA", "STUDIO_BIC_SWIFT", "PCT_STUDIO_PEC")
CHIAVI_DELLO_STUDIO = frozenset((*_STUDIO, *_SMTP, *_TWILIO, "CALLMEBOT_KEY"))


def dati_dello_studio(cfg: Any) -> dict[str, Any]:
    """Chiavi di ``app.config`` ricavate dalla configurazione salvata in Impostazioni."""
    from pct.studio_address import compose_studio_address

    s, smtp, wa = cfg.studio, cfg.smtp, cfg.whatsapp
    cap = getattr(s, "cap", "")
    return {
        "STUDIO_NOME": s.nome,
        "STUDIO_AVVOCATO": s.avvocato,
        "STUDIO_NUMERO_ISCRIZIONE_ALBO": getattr(s, "numero_iscrizione_albo", ""),
        "STUDIO_ORDINE_AVVOCATI": getattr(s, "ordine_avvocati", ""),
        "STUDIO_PIVA": s.piva,
        "STUDIO_CF": s.cf,
        "STUDIO_INDIRIZZO_VIA": s.indirizzo,
        "STUDIO_CAP": cap,
        "STUDIO_CITY": s.city,
        "STUDIO_PROVINCE": s.province,
        "STUDIO_INDIRIZZO": compose_studio_address(indirizzo=s.indirizzo, cap=cap, city=s.city, province=s.province),
        "STUDIO_IBAN": s.iban,
        "STUDIO_BANCA": s.banca,
        "STUDIO_BIC_SWIFT": getattr(s, "bic_swift", ""),
        "SMTP_HOST": smtp.host,
        "SMTP_PORT": smtp.port,
        "SMTP_IMAP_HOST": getattr(smtp, "imap_host", ""),
        "SMTP_IMAP_PORT": getattr(smtp, "imap_port", 993),
        "SMTP_IMAP_USE_SSL": getattr(smtp, "imap_use_ssl", True),
        "SMTP_USER": smtp.username,
        "SMTP_PASS": smtp.password,
        "SMTP_FROM": smtp.from_address,
        "SMTP_FROM_NAME": smtp.from_name or s.nome,
        "SMTP_USE_TLS": smtp.use_tls,
        "TWILIO_SID": wa.twilio_sid,
        "TWILIO_TOKEN": wa.twilio_token,
        "TWILIO_NUMERO": wa.twilio_numero,
        "CALLMEBOT_KEY": wa.callmebot_key,
    }


def _carica(percorso: str) -> Any:
    from pct.config_studio import GestioneConfigStudio

    return GestioneConfigStudio(config_path=percorso).config


def _proprie(cfg: Any) -> dict[str, Any]:
    """Chiavi che valgono al posto di quelle dell'installazione."""
    dati = dati_dello_studio(cfg)
    dati["PCT_STUDIO_AVVOCATO"] = dati["STUDIO_AVVOCATO"]
    dati["PCT_STUDIO_PEC"] = getattr(getattr(cfg, "pec", None), "indirizzo", "") or ""
    # Posta e messaggi: chi non ha un proprio servizio usa per intero quello dell'installazione, mai metà e metà.
    escluse = (*(() if dati["SMTP_HOST"] else _SMTP), *(() if dati["TWILIO_SID"] else _TWILIO),
               *(() if dati["CALLMEBOT_KEY"] else ("CALLMEBOT_KEY",)))
    return {chiave: valore for chiave, valore in dati.items() if chiave not in escluse}


def dimentica() -> None:
    """Dopo un salvataggio la stessa richiesta rilegge i dati nuovi."""
    if has_app_context():
        g.pop(_IN_USO, None)


def studio_in_uso(config: dict[str, Any]) -> str:
    """Percorso della configurazione dello studio della richiesta; vuoto fuori da uno studio."""
    if not has_app_context() or not dict.get(config, "MULTI_TENANT"):
        return ""
    percorsi = g.get("data_paths") or {}
    return str(percorsi.get("CONFIG_STUDIO_DB") or percorsi.get("STUDIO_CONFIG") or "")


class ConfigPerStudio(Config):
    """Configurazione Flask che risponde con i dati dello studio in uso per le chiavi professionali."""

    def _proprie(self) -> dict[str, Any] | None:
        percorso = studio_in_uso(self)
        if not percorso:
            return None
        letto = g.get(_IN_USO)
        if letto is None or letto[0] != percorso:
            try:
                dati = _proprie(_carica(percorso))
            except Exception:  # noqa: BLE001 - archivio illeggibile: dati vuoti, mai quelli di un altro studio
                logger.warning("Configurazione dello studio non leggibile", exc_info=True)
                dati = dict.fromkeys(_STUDIO, "")
            letto = (percorso, dati)
            setattr(g, _IN_USO, letto)
        return letto[1]

    def _propria(self, chiave: Any) -> tuple[bool, Any]:
        """(vale il dato dello studio, valore): i dati mancanti sono testo vuoto."""
        proprie = self._proprie() if chiave in CHIAVI_DELLO_STUDIO else None
        if proprie is None or chiave not in proprie:
            return False, None
        return True, "" if proprie[chiave] is None else proprie[chiave]

    def get(self, chiave: Any, predefinito: Any = None) -> Any:
        propria, valore = self._propria(chiave)
        if not propria:
            return super().get(chiave, predefinito)
        return predefinito if valore == "" and predefinito is not None else valore

    def __getitem__(self, chiave: Any) -> Any:
        propria, valore = self._propria(chiave)
        return valore if propria else super().__getitem__(chiave)

    def __iter__(self):
        # Con questo metodo ``dict(app.config)`` e ``{**app.config}`` passano da ``__getitem__``:
        # anche le copie intere portano i dati dello studio in uso e non quelli della memoria comune.
        return super().__iter__()

    def items(self):
        return [(chiave, self[chiave]) for chiave in self]


class AppIusentra(Flask):
    """App Flask con la configurazione separata per studio."""

    config_class = ConfigPerStudio
