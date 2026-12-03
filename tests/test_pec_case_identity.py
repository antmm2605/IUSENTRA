from types import SimpleNamespace

import pytest

from pct.pec_case_identity import case_identity_evidence, document_case_identity_evidence


@pytest.mark.parametrize('number,year', [('1548', 2023), ('00001548/2023', 2023), ('1548/2023', '')])
def test_rg_complete_or_split_preserves_joint_identity(number, year):
    case = SimpleNamespace(numero_rg=number, anno_rg=year, nome_cliente='Spagnolo Sara', tribunale='Tribunale di Palmi')
    source = dict(numero_ruolo_certificato='1548/2023', cliente='Sara Spagnolo', ufficio='Tribunale ordinario di Palmi')
    proof = case_identity_evidence(source, case)
    assert proof['rg_match'] and proof['client_name_match'] and proof['office_match']
    assert not proof['conflicts']
    for key, value in [('cliente', 'Altro Cliente'), ('ufficio', 'Tribunale di Roma'), ('numero_ruolo_certificato', '1548/2024')]:
        other = case_identity_evidence({**source, key: value}, case)
        assert not all(other[k] for k in ('rg_match', 'client_name_match', 'office_match'))


def test_year_conflict_inside_case_is_never_verified():
    case = SimpleNamespace(numero_rg='1548/2023', anno_rg=2024, nome_cliente='Spagnolo Sara', tribunale='Tribunale di Palmi')
    proof = case_identity_evidence(dict(numero_ruolo_certificato='1548/2023', cliente='Spagnolo Sara', ufficio='Tribunale di Palmi'), case)
    assert not proof['rg_match']


@pytest.mark.parametrize('office', ['Tribunale di Vicenza', 'TRIBUNALE ORDINARIO di VICENZA'])
def test_document_header_keeps_office_line_boundary(office):
    case = SimpleNamespace(numero_rg='1548', anno_rg=2023, nome_cliente='Spagnolo Sara', tribunale='Tribunale di Vicenza')
    text = f'{office}\nSentenza n. 230/2024 pubblicata il 07/05/2024\nRG n. 1548/2023\nSpagnolo Sara contro MIM\nP.Q.M.\n'
    proof = document_case_identity_evidence(text, case)
    assert proof['source_office'] == 'Tribunale di Vicenza'
    assert proof['complete_match']
    wrong = document_case_identity_evidence(text.replace('VICENZA', 'ROMA').replace('Vicenza', 'Roma'), case)
    assert not wrong['complete_match']


@pytest.mark.parametrize('date', ['17/02/2024', '03/04/2025'])
def test_registry_role_colon_is_not_replaced_by_registration_date(date):
    case = SimpleNamespace(numero_rg='493', anno_rg=2024, nome_cliente='Bianchi Anna', tribunale='Tribunale di Palmi')
    text = f'TRIBUNALE ORDINARIO DI PALMI\nIscritto il : {date}\nNum. R.G. : 493/2024\nAttori/Ricorrenti/Appellanti : BIANCHI ANNA\nContributo Unificato: Esente'
    proof = document_case_identity_evidence(text, case)
    assert proof['source_rg'] == '493/2024'
    assert proof['complete_match']
    assert not document_case_identity_evidence(text.replace('493/2024', '493/2025'), case)['complete_match']
    assert not document_case_identity_evidence(text + '\nRG 987/2024', case)['complete_match']


def test_archived_judgment_party_cross_check_rejects_same_court_and_rg_for_other_client():
    from lex.sentenza_riscontro import riscontro_parte_sentenza

    case = SimpleNamespace(nome_cliente="Mario Rossi")
    client = SimpleNamespace(nome_completo="Mario Rossi", codice_fiscale="RSSMRA80A01H501U", partita_iva="")
    header = "TRIBUNALE DI MILANO\nSENTENZA\nRG 345/2026\n"
    fonti = {
        "Causa promossa da Carlo Bianchi\ncontro Anna Verdi": "discordante",
        "Causa promossa da Mario Rossi (codice fiscale: RSSMRA80A01H501U)\ncontro Anna Verdi": "identificativo",
        "Causa promossa da Mario Rossi (codice fiscale: RSSMRA80A01H501Z)\ncontro Anna Verdi": "discordante",
        "Causa promossa da Mario Rossi\ncontro Anna Verdi": "nominativo",
        "Sentenza pubblicata": "non_evidenziato",
    }
    for testo, atteso in fonti.items():
        prova = riscontro_parte_sentenza(header + testo + "\nP.Q.M.\n", case, client)
        assert prova["stato"] == atteso
        assert bool(prova["conflitto"]) == (atteso == "discordante")
