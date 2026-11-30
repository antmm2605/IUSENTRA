"""Il registro dei ricorsi TAR identifica la causa, distinto dal numero della decisione."""
import pytest

from pct.archivio_letture.pertinenza_documentale import natura_documentale
from pct.atto_della_causa import ruoli_in_intestazione
from pct.document_intelligence.catalog_resolver import _content_identity


def _sentenza(numero="04900"):
    return (f"N. 00042/2026 REG.PROV.COLL.\nN. {numero}/2025 REG.RIC.\n"
            "REPUBBLICA ITALIANA IN NOME DEL POPOLO ITALIANO\n"
            "Il Tribunale Amministrativo Regionale per il Lazio\n"
            "ha pronunciato la presente SENTENZA sul ricorso proposto da Maria Rossi.\n"
            "P.Q.M. Accoglie il ricorso.")


@pytest.mark.parametrize("numero", ["04900", "4900", "0004900"])
def test_stesso_ricorso_tar_con_zeri_non_diventa_precedente(numero):
    testo = _sentenza(numero)
    assert ruoli_in_intestazione(testo) == [("4900", "2025")]
    assert natura_documentale(testo, "4900", "2025", "Tar Lazio") == ("", "")
    identita = _content_identity(testo, numero_rg="4900", anno_rg="2025", ufficio="Tar Lazio")
    assert identita and identita.classification.label == "Sentenza"


def test_altro_ricorso_tar_resta_precedente_anche_nello_stesso_ufficio():
    natura, motivo = natura_documentale(_sentenza("04901"), "4900", "2025", "Tar Lazio")
    assert natura == "precedente_giurisprudenziale"
    assert "4901/2025" in motivo


def test_numero_della_decisione_non_e_numero_del_ricorso():
    assert ruoli_in_intestazione("N. 04900/2025 REG.PROV.COLL.") == []
