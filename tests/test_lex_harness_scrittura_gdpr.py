from lex.harness.scrittura import controlla

SCHEMA = (
    "Il titolare notifica all'autorità senza ingiustificato ritardo e, ove possibile, entro 72 ore "
    "dalla conoscenza della violazione, salvo che sia improbabile un rischio per le persone "
    "(art. 33 Reg. UE 2016/679)."
)

def test_rifiuta_articolo_ue_inventato():
    assert "83" in controlla(SCHEMA, SCHEMA + " La sanzione è disciplinata dall'art. 83 Reg. UE 2016/679.")

def test_rifiuta_soglia_gdpr_alterata():
    nuova = "Il titolare notifica al Garante entro 72 ore solo con rischio elevato (art. 33 Reg. UE 2016/679)."
    assert controlla(SCHEMA, nuova)

def test_accetta_testo_coerente():
    assert not controlla(SCHEMA, SCHEMA)
