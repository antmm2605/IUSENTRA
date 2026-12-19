"""Lettura cortese dei siti ufficiali: solo host dell'elenco, robots.txt, frequenza bassa, tempo massimo.

Regole (richiesta dell'avvocato del 19/12/2026):

- si interrogano soltanto i siti ufficiali di ``HOST_UFFICIALI`` (catalogo ``lex/research/official_sources.py``);
- il ``robots.txt`` di ogni sito si legge una volta e si rispetta: un indirizzo vietato non si scarica; se il
  ``robots.txt`` non si riesce a leggere per un errore del sito, non si scarica niente (prudenza);
- fra due richieste allo stesso sito passa almeno ``PAUSA`` secondi;
- il nome del client è generico: non contiene il nome dello studio, dell'avvocato o del software;
- tutta la ricerca sta dentro una scadenza: oltre, si smette e lo si dice.

Qui non entra mai la domanda dell'avvocato: i connettori costruiscono gli indirizzi dagli estremi pubblici di
``Richiesta``, che nasce dal testo già filtrato.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable
from urllib import robotparser
from urllib.parse import urlsplit

NOME_CLIENT = "ricerca-giuridica/1.0 (lettura di fonti ufficiali)"
PAUSA = 1.0
LIMITE_BYTE = 12 * 1024 * 1024
SECONDI_PREDEFINITI = 40.0

# Sito → fonte. Solo https, solo questi host.
HOST_UFFICIALI: dict[str, str] = {
    "www.normattiva.it": "Normattiva",
    "www.gazzettaufficiale.it": "Gazzetta Ufficiale",
    "publications.europa.eu": "Ufficio delle pubblicazioni dell'Unione europea",
    "eur-lex.europa.eu": "EUR-Lex",
    "dati.cortecostituzionale.it": "Corte costituzionale (dati aperti)",
    "www.cortecostituzionale.it": "Corte costituzionale",
    "www.italgiure.giustizia.it": "Corte di cassazione (SentenzeWeb)",
    "www.agenziaentrate.gov.it": "Agenzia delle Entrate",
    "www.inps.it": "INPS",
    "www.inail.it": "INAIL",
    "www.garanteprivacy.it": "Garante per la protezione dei dati personali",
}


class FonteNonRaggiungibile(RuntimeError):
    """Il sito ufficiale non ha risposto, ha risposto con un errore o vieta la lettura automatica."""


class TempoScaduto(FonteNonRaggiungibile):
    """La ricerca ha superato il tempo massimo."""


def secondi_massimi() -> float:
    try:
        return max(3.0, float(os.environ.get("LEX_RICERCA_UFFICIALE_SECONDI", SECONDI_PREDEFINITI)))
    except ValueError:
        return SECONDI_PREDEFINITI


def _sessione_predefinita():
    import requests

    sessione = requests.Session()
    sessione.headers["User-Agent"] = NOME_CLIENT
    return sessione


class ClienteCortese:
    """Una ricerca = un cliente: stessa sessione (i siti la richiedono), stessa scadenza, traccia di ciò che esce."""

    def __init__(self, *, sessione: Any = None, secondi: float | None = None, pausa: float = PAUSA,
                 adesso: Callable[[], float] = time.monotonic, dormi: Callable[[float], None] = time.sleep,
                 robots: dict[str, robotparser.RobotFileParser | None] | None = None):
        self._sessione = sessione if sessione is not None else _sessione_predefinita()
        self._adesso, self._dormi, self._pausa = adesso, dormi, max(0.0, pausa)
        self._scadenza = adesso() + (secondi if secondi is not None else secondi_massimi())
        self._ultima: dict[str, float] = {}
        self._robots = robots if robots is not None else _ROBOTS
        self.uscite: list[dict[str, Any]] = []     # tutto ciò che è partito verso l'esterno (test e misure)

    # -- tempo -------------------------------------------------------------
    def resta(self) -> float:
        return self._scadenza - self._adesso()

    def _tempo(self, massimo: float) -> float:
        resta = self.resta()
        if resta <= 0.5:
            raise TempoScaduto("tempo massimo della ricerca superato")
        return min(massimo, resta)

    # -- regole ------------------------------------------------------------
    @staticmethod
    def _host(url: str) -> str:
        parti = urlsplit(url)
        if parti.scheme != "https" or parti.hostname not in HOST_UFFICIALI or parti.username or parti.password \
                or parti.port not in (None, 443):
            raise FonteNonRaggiungibile("indirizzo fuori dall'elenco dei siti ufficiali: non letto")
        return str(parti.hostname)

    def _regole(self, host: str) -> robotparser.RobotFileParser | None:
        if host not in self._robots:
            regole: robotparser.RobotFileParser | None = robotparser.RobotFileParser()
            try:
                risposta = self._sessione.get(f"https://{host}/robots.txt", timeout=self._tempo(8),
                                              headers={"User-Agent": NOME_CLIENT}, allow_redirects=False)
                stato = int(getattr(risposta, "status_code", 0) or 0)
                if 200 <= stato < 300:
                    regole.parse(str(getattr(risposta, "text", "") or "").splitlines())
                elif 300 <= stato < 500:
                    regole.parse([])            # nessun robots.txt: nessun divieto (uso comune)
                else:
                    regole = None               # errore del sito: nel dubbio non si legge
            except TempoScaduto:
                raise
            except Exception:
                regole = None
            self.uscite.append({"metodo": "GET", "url": f"https://{host}/robots.txt", "dati": ""})
            self._ultima[host] = self._adesso()
            if regole is None:
                return None                     # un errore passeggero non si ricorda: alla prossima domanda si riprova
            self._robots[host] = regole
        return self._robots[host]

    def _prima(self, url: str) -> str:
        host = self._host(url)
        regole = self._regole(host)
        if regole is None:
            raise FonteNonRaggiungibile(f"il sito {host} non ha reso leggibili le sue regole di accesso (robots.txt)")
        if not regole.can_fetch(NOME_CLIENT, url):
            raise FonteNonRaggiungibile(f"il sito {host} vieta la lettura automatica di questa pagina (robots.txt)")
        attesa = self._pausa - (self._adesso() - self._ultima.get(host, -1e9))
        if attesa > 0:
            if attesa >= self.resta():
                raise TempoScaduto("tempo massimo della ricerca superato")
            self._dormi(attesa)
        return host

    def _dopo(self, host: str, risposta: Any, url: str, *, limite: int = LIMITE_BYTE,
              ammessi: tuple[int, ...] = (200,)) -> Any:
        self._ultima[host] = self._adesso()
        finale = str(getattr(risposta, "url", "") or url)
        if urlsplit(finale).hostname not in HOST_UFFICIALI and urlsplit(finale).hostname != "op.europa.eu":
            raise FonteNonRaggiungibile(f"il sito {host} ha rimandato a un indirizzo non ufficiale")
        stato = int(getattr(risposta, "status_code", 0) or 0)
        if stato == 404:
            return risposta
        if stato not in ammessi:
            raise FonteNonRaggiungibile(f"il sito {host} ha risposto con il codice {stato}")
        if len(getattr(risposta, "content", b"") or b"") > limite:
            raise FonteNonRaggiungibile(f"la pagina di {host} supera la dimensione massima di lettura")
        return risposta

    # -- richieste ---------------------------------------------------------
    def get(self, url: str, *, parametri: dict[str, str] | None = None, intestazioni: dict[str, str] | None = None,
            massimo: float = 20.0, limite: int = LIMITE_BYTE, ammessi: tuple[int, ...] = (200,)) -> Any:
        host = self._prima(url)
        self.uscite.append({"metodo": "GET", "url": url, "dati": dict(parametri or {})})
        try:
            risposta = self._sessione.get(url, params=parametri or None, timeout=self._tempo(massimo),
                                          headers={"User-Agent": NOME_CLIENT, **(intestazioni or {})})
        except FonteNonRaggiungibile:
            raise
        except Exception as exc:
            self._ultima[host] = self._adesso()
            raise FonteNonRaggiungibile(f"il sito {host} non risponde ({type(exc).__name__})") from exc
        return self._dopo(host, risposta, url, limite=limite, ammessi=ammessi)

    def post(self, url: str, *, dati: Any, massimo: float = 25.0) -> Any:
        host = self._prima(url)
        self.uscite.append({"metodo": "POST", "url": url, "dati": dati})
        try:
            risposta = self._sessione.post(url, data=dati, timeout=self._tempo(massimo),
                                           headers={"User-Agent": NOME_CLIENT})
        except FonteNonRaggiungibile:
            raise
        except Exception as exc:
            self._ultima[host] = self._adesso()
            raise FonteNonRaggiungibile(f"il sito {host} non risponde ({type(exc).__name__})") from exc
        return self._dopo(host, risposta, url)


# robots.txt letti in questo processo (uno per sito): non si richiedono a ogni domanda.
_ROBOTS: dict[str, robotparser.RobotFileParser | None] = {}


__all__ = ["ClienteCortese", "FonteNonRaggiungibile", "HOST_UFFICIALI", "NOME_CLIENT", "TempoScaduto",
           "secondi_massimi"]
