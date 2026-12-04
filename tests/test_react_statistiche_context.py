"""Conteggi del contesto statistico; nessuna scrittura o accettazione UI simulata."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from web.services import react_statistiche_bridge as bridge


class StatisticsContext(unittest.TestCase):
    def payload(self, day, **options):
        rows = [SimpleNamespace(stato=state, data_scadenza=day, priorita='MEDIA')
                for state in ['ANNULLATO'] * 6 + ['APERTO'] * 5 + ['SCADUTO']]
        empty = SimpleNamespace(tutti=lambda **kwargs: [], statistiche=lambda: {},
                                crediti_aperti=lambda: {'importo': 0})
        deadlines = SimpleNamespace(tutte=lambda **kwargs: rows,
                                    statistiche=lambda: {'totale': 12, 'aperte': 5})
        return bridge.build_react_statistiche_payload(
            get_agenda=lambda: SimpleNamespace(tutti=lambda: [], per_giorno=lambda day: []),
            get_clienti=lambda: empty, get_fascicoli=lambda: empty,
            get_fatturazione=lambda: empty, get_scadenziario=lambda: deadlines, **options)

    def test_counts_preserve_payload_without_loading_mailboxes(self):
        day = '2026-10-14'
        baseline = self.payload(day, get_email=lambda: SimpleNamespace(tutte=lambda: [object()] * 3),
                                get_email_ordinaria=lambda: SimpleNamespace(tutte=lambda: [object()]))
        def unwanted():
            self.fail('I conteggi non richiedono messaggi, corpi o allegati')
        candidate = self.payload(day, get_email=unwanted, get_email_ordinaria=unwanted,
                                 get_email_counts=lambda: {'pec': 3, 'ordinary': 1})
        baseline.pop('generated_at'); candidate.pop('generated_at')
        self.assertEqual(candidate, baseline)

    def test_count_error_is_explicit_without_body_read_recovery(self):
        def failed():
            raise RuntimeError('Catalogo SQL non disponibile')
        candidate = self.payload('2026-10-14',
            get_email=lambda: self.fail('Lettura generale non richiesta'), get_email_counts=failed)
        self.assertEqual(candidate['warnings'][0]['code'], 'conteggi_caselle_non_disponibile')

    def test_note_and_filter_use_the_same_open_records(self):
        payload = self.payload(datetime.now(bridge.ZoneInfo('Europe/Rome')).date().isoformat())
        self.assertEqual(payload['warnings'], [])
        metric = next(item for item in payload['metrics'] if item['id'] == 'scadenze')
        self.assertEqual(metric['value'], 5)
        self.assertEqual(metric['note'], 'Oggi: 5 aperte, 1 scaduta')
        self.assertEqual(sum(item['value'] for item in payload['metricSections']['scadenze'][0]['items']), 5)
        history = next(item for item in payload['records'] if item['id'] == 'scadenze')
        self.assertEqual(history['value'], 12)

    def test_day_is_italian_when_utc_is_still_yesterday(self):
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 10, 5, 23, 30, tzinfo=timezone.utc).astimezone(tz)

        with patch.object(bridge, 'datetime', FrozenDatetime):
            payload = self.payload('2026-10-06')
        metric = next(item for item in payload['metrics'] if item['id'] == 'scadenze')
        self.assertEqual(metric['note'], 'Oggi: 5 aperte, 1 scaduta')


def test_lex_statistiche_limita_riepilogo_e_sezioni_ai_permessi(monkeypatch):
    from flask import Flask, g, jsonify

    from lex.http_statistiche_studio import statistiche_studio_http_payload
    from web.blueprints import api_v1_react

    app = Flask(__name__)
    chiamate = []
    permessi = {"admin.leggi", "fascicoli.leggi"}

    def pagina_nativa():
        chiamate.append(True)
        return jsonify(source="repository_reali", metrics=[
            {"id": "fascicoli", "label": "Fascicoli attivi", "value": 7, "note": "In corso"},
            {"id": "incassi", "label": "Incassi", "value": 90, "note": "Da incassare"},
        ], metricSections={"fascicoli": [{"title": "Fascicoli attivi per stato",
                                        "items": [{"label": "Aperti", "value": 7}]}]}, records=[
            {"id": "fascicoli_attivi", "label": "Fascicoli in corso", "value": 7},
            {"id": "parcelle", "label": "Parcelle", "value": 90},
        ], actions=[
            {"id": "clienti_csv", "label": "Clienti CSV", "href": "/clienti/export.csv"},
            {"id": "fascicoli_csv", "label": "Fascicoli CSV", "href": "/fascicoli/export.csv"},
        ], sections=[{
            "id": "fatturato_mensile", "title": "Fatturato mensile", "items": [
                {"label": "Gen", "value": 1234.56, "secondaryValue": 300},
            ],
        }])

    monkeypatch.setattr(api_v1_react, "statistiche_page", pagina_nativa)
    with app.test_request_context():
        g.utente_corrente = SimpleNamespace(ha_permesso=permessi.__contains__)
        richiesta = "Mostra le statistiche dello studio"
        indice = statistiche_studio_http_payload(richiesta)
        assert "fatturato mensile" not in repr(indice["lex_unified_chat"])
        negata = statistiche_studio_http_payload(f"{richiesta} fatturato mensile")
        assert "non è disponibile per il profilo attivo" in negata["answer"]
        assert chiamate == []
        riepilogo = statistiche_studio_http_payload(f"{richiesta} riepilogo")
        scheda, _fonte = riepilogo["lex_unified_chat"]["renderer_blocks"]
        assert scheda["fields"] == [{"label": "Fascicoli in corso", "value": "7"}]

        ricerca = statistiche_studio_http_payload(f"{richiesta} cerca in corso")
        scheda, _fonte = ricerca["lex_unified_chat"]["renderer_blocks"]
        assert scheda["fields"] == [{"label": "Fascicoli in corso", "value": "7"}]
        riservata = statistiche_studio_http_payload(f"{richiesta} cerca fatturato")
        assert "Nessun riepilogo" in riservata["answer"]

        indicatori = statistiche_studio_http_payload(f"{richiesta} indicatori")
        scheda = indicatori["lex_unified_chat"]["renderer_blocks"][0]
        dettaglio = statistiche_studio_http_payload(scheda["actions"][0]["prompt"])
        assert [blocco.get("title") for blocco in dettaglio["lex_unified_chat"]["renderer_blocks"][:-1]] == [
            "Fascicoli attivi", "Fascicoli attivi per stato", "Dati dell’indicatore",
        ]
        negato = statistiche_studio_http_payload(f"{richiesta} indicatore incassi")
        assert "non è disponibile per il profilo" in negato["answer"]

        esportazioni = f"{richiesta} esportazioni"
        assert "Nessuna esportazione" in statistiche_studio_http_payload(esportazioni)["answer"]
        permessi.add("clienti.leggi")
        azioni, _ = statistiche_studio_http_payload(esportazioni)["lex_unified_chat"]["renderer_blocks"]
        assert azioni["items"] == [{"label": "Clienti CSV", "href": "/clienti/export.csv"}]

        permessi.add("fatturazione.leggi")
        azioni, _ = statistiche_studio_http_payload(esportazioni)["lex_unified_chat"]["renderer_blocks"]
        assert azioni["items"] == [
            {"label": "Clienti CSV", "href": "/clienti/export.csv"},
            {"label": "Fascicoli CSV", "href": "/fascicoli/export.csv"},
        ]
        mensile = statistiche_studio_http_payload(f"{richiesta} fatturato mensile")
        scheda, _fonte = mensile["lex_unified_chat"]["renderer_blocks"]
        assert scheda["fields"] == [{
            "label": "Gen", "value": "Fatturato € 1.234,56 · Incassato € 300,00",
        }]

        trovata = statistiche_studio_http_payload(f'{richiesta} cerca "fatturato"')
        scheda, _fonte = trovata["lex_unified_chat"]["renderer_blocks"]
        assert scheda["title"] == "Fatturato mensile"


if __name__ == '__main__':
    unittest.main()
