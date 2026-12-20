"""Scrittura sicura dei file dello studio: atomica, solo byte, leggibile dall'app, proprietà senza scorciatoie."""
from __future__ import annotations

import os
import stat

import pytest

from pct import scrittura_sicura
from pct.scrittura_sicura import copia_atomica, crea_cartella, leggi_file_proprio, scrivi_atomico


def _provvisori(cartella):
    return [voce.name for voce in cartella.iterdir() if voce.name.endswith(".tmp")]


def test_il_file_nuovo_e_leggibile_dagli_altri_utenti_dello_studio(tmp_path, monkeypatch):
    """mkstemp crea 0600: senza permessi coerenti l'app non legge ciò che scrive lo scheduler."""
    monkeypatch.setattr(scrittura_sicura, "_MASCHERA", 0o022)
    destinazione = scrivi_atomico(tmp_path / "atto.pdf", b"%PDF-1.7 contenuto")
    assert destinazione.read_bytes() == b"%PDF-1.7 contenuto"
    assert stat.S_IMODE(destinazione.stat().st_mode) == 0o644
    assert _provvisori(tmp_path) == []


def test_la_sostituzione_conserva_i_permessi_del_file_precedente(tmp_path):
    destinazione = tmp_path / "riservato.json"
    destinazione.write_bytes(b"{}")
    destinazione.chmod(0o600)
    scrivi_atomico(destinazione, b'{"a": 1}')
    assert stat.S_IMODE(destinazione.stat().st_mode) == 0o600
    assert destinazione.read_bytes() == b'{"a": 1}'


def test_una_scrittura_interrotta_lascia_il_documento_di_prima(tmp_path, monkeypatch):
    destinazione = tmp_path / "ricorso.pdf"
    destinazione.write_bytes(b"originale integro")

    def interrompi(*_args, **_kwargs):
        raise OSError("disco pieno")

    monkeypatch.setattr(scrittura_sicura.os, "replace", interrompi)
    with pytest.raises(OSError):
        scrivi_atomico(destinazione, b"nuovo contenuto a meta'")
    assert destinazione.read_bytes() == b"originale integro"
    assert _provvisori(tmp_path) == []


def test_solo_byte_mai_testo(tmp_path):
    with pytest.raises(TypeError):
        scrivi_atomico(tmp_path / "nota.txt", "testo")  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []


def test_la_copia_e_identica_byte_per_byte(tmp_path):
    origine = tmp_path / "origine.bin"
    origine.write_bytes(bytes(range(256)) * 10)
    copia_atomica(origine, tmp_path / "copia.bin")
    assert (tmp_path / "copia.bin").read_bytes() == origine.read_bytes()


# ── Proprietà: solo sul descrittore di ciò che il processo ha appena creato ───────────────────────────


@pytest.fixture
def come_amministratore(monkeypatch):
    """Simula il processo amministratore e registra ogni cambio di proprietario richiesto."""
    cambi: list[tuple[int, int]] = []  # (inode, uid)
    monkeypatch.setattr(scrittura_sicura, "_amministratore", lambda: True)

    def fchown(descrittore, uid, _gid):
        cambi.append((os.fstat(descrittore).st_ino, uid))

    def per_nome(*_args, **_kwargs):
        raise AssertionError("cambio di proprietario per nome: vietato")

    monkeypatch.setattr(scrittura_sicura.os, "fchown", fchown)
    monkeypatch.setattr(scrittura_sicura.os, "chown", per_nome)
    monkeypatch.setattr(scrittura_sicura.os, "lchown", per_nome)
    return cambi


def _finta_cartella_dello_studio(monkeypatch, uid=4242):
    """La cartella madre risulta di un altro utente; i file creati risultano dell'amministratore."""
    vero_stat, vero_fstat = os.stat, os.fstat

    class Stato:
        def __init__(self, base, uid):
            self._base, self.st_uid, self.st_gid = base, uid, uid

        def __getattr__(self, nome):
            return getattr(self._base, nome)

    def stato(vero):
        def wrapper(voce, *args, **kwargs):
            base = vero(voce, *args, **kwargs)
            return Stato(base, uid if stat.S_ISDIR(base.st_mode) and not getattr(wrapper, "nuove", set()) & {base.st_ino} else 0)
        wrapper.nuove = set()
        return wrapper

    finto_stat, finto_fstat = stato(vero_stat), stato(vero_fstat)
    finto_fstat.nuove = finto_stat.nuove
    monkeypatch.setattr(scrittura_sicura.os, "stat", finto_stat)
    monkeypatch.setattr(scrittura_sicura.os, "fstat", finto_fstat)
    return finto_stat.nuove


def test_il_file_scritto_dall_amministratore_prende_il_proprietario_della_cartella(tmp_path, monkeypatch, come_amministratore):
    _finta_cartella_dello_studio(monkeypatch)
    destinazione = scrivi_atomico(tmp_path / "pec.eml", b"contenuto")
    assert come_amministratore == [(destinazione.stat().st_ino, 4242)]


def test_un_collegamento_al_posto_della_cartella_nuova_non_cambia_proprietario_al_bersaglio(tmp_path, monkeypatch, come_amministratore):
    """Scambio fra creazione e cambio di proprietario: il bersaglio del collegamento non si tocca."""
    _finta_cartella_dello_studio(monkeypatch)
    bersaglio = tmp_path / "bersaglio_altrui"
    bersaglio.mkdir()
    vero_mkdir = os.mkdir

    def mkdir_scambiato(percorso, *args, **kwargs):
        os.symlink(bersaglio, percorso)  # l'utente dell'app ha sostituito la cartella con un collegamento

    monkeypatch.setattr(scrittura_sicura.os, "mkdir", mkdir_scambiato)
    crea_cartella(tmp_path / "nuova")
    monkeypatch.setattr(scrittura_sicura.os, "mkdir", vero_mkdir)
    assert come_amministratore == []


def test_un_collegamento_fisico_al_posto_della_cartella_nuova_non_cambia_proprietario(tmp_path, monkeypatch, come_amministratore):
    _finta_cartella_dello_studio(monkeypatch)
    bersaglio = tmp_path / "file_altrui"
    bersaglio.write_bytes(b"segreto")

    def mkdir_scambiato(percorso, *args, **kwargs):
        os.link(bersaglio, percorso)

    monkeypatch.setattr(scrittura_sicura.os, "mkdir", mkdir_scambiato)
    crea_cartella(tmp_path / "nuova")
    assert come_amministratore == []


def test_la_cartella_creata_dall_amministratore_viene_affidata_solo_se_ancora_sua(tmp_path, monkeypatch, come_amministratore):
    nuove = _finta_cartella_dello_studio(monkeypatch)
    vero_mkdir = os.mkdir

    def mkdir(percorso, *args, **kwargs):
        vero_mkdir(percorso, *args, **kwargs)
        nuove.add(os.lstat(percorso).st_ino)  # creata ora dall'amministratore

    monkeypatch.setattr(scrittura_sicura.os, "mkdir", mkdir)
    cartella = crea_cartella(tmp_path / "F1" / "allegati")
    assert cartella.is_dir()
    # Nella simulazione la prima resta «dell'amministratore», quindi la seconda non ha una madre dello studio.
    assert come_amministratore == [((tmp_path / "F1").stat().st_ino, 4242)]


def test_una_cartella_gia_esistente_non_si_tocca(tmp_path, monkeypatch, come_amministratore):
    _finta_cartella_dello_studio(monkeypatch)
    esistente = tmp_path / "esistente"
    esistente.mkdir()
    crea_cartella(esistente)
    assert come_amministratore == []


def test_nessuna_funzione_cambia_proprietario_in_modo_ricorsivo():
    import inspect

    sorgente = inspect.getsource(scrittura_sicura)
    assert "os.walk" not in sorgente and "lchown" not in sorgente and "os.chown" not in sorgente
    assert not hasattr(scrittura_sicura, "allinea_proprieta")


def test_il_provvisorio_sostituito_con_un_collegamento_non_viene_letto(tmp_path):
    segreto = tmp_path / "segreto"
    segreto.write_bytes(b"dato altrui")
    collegamento = tmp_path / "provvisorio.pdf"
    os.symlink(segreto, collegamento)
    with pytest.raises(OSError):
        leggi_file_proprio(collegamento)
    doppio = tmp_path / "doppio.pdf"
    os.link(segreto, doppio)
    with pytest.raises(PermissionError):
        leggi_file_proprio(doppio)
    proprio = tmp_path / "proprio.pdf"
    proprio.write_bytes(b"%PDF")
    assert leggi_file_proprio(proprio) == b"%PDF"


# ── Maschera dei permessi, file dell'amministratore in cartella sua, collegamenti come destinazione ─────


def test_la_maschera_si_legge_una_volta_sola_e_non_si_cambia_durante_le_scritture(tmp_path, monkeypatch):
    def umask_vietata(_valore):
        raise AssertionError("os.umask cambiata durante una scrittura: corsa con gli altri thread")

    monkeypatch.setattr(scrittura_sicura.os, "umask", umask_vietata)
    scrivi_atomico(tmp_path / "a.pdf", b"%PDF")
    assert (tmp_path / "a.pdf").read_bytes() == b"%PDF"


@pytest.mark.parametrize("dichiarato, gruppo_atteso, modo_atteso", [
    ("", None, 0o600),            # gruppo dell'app ignoto: mai leggibile da tutti (dati riservati)
    ("100:101", 101, 0o640),      # gruppo dell'app noto: leggibile dal gruppo
    ("0:0", None, 0o600),         # app amministratore: legge comunque, nessun allargamento
])
def test_il_file_nuovo_dell_amministratore_in_cartella_sua_si_apre_solo_al_gruppo_dell_app(
        tmp_path, monkeypatch, come_amministratore, dichiarato, gruppo_atteso, modo_atteso):
    _finta_cartella_dello_studio(monkeypatch, uid=0)
    monkeypatch.setattr(scrittura_sicura, "_MASCHERA", 0o077)  # processo con maschera restrittiva
    monkeypatch.setenv("IUSENTRA_WEB_UID_GID", dichiarato)
    gruppi: list[int] = []
    monkeypatch.setattr(scrittura_sicura.os, "fchown", lambda _fd, uid, gid: gruppi.append((uid, gid)))
    destinazione = scrivi_atomico(tmp_path / "pec.eml", b"contenuto")
    assert stat.S_IMODE(os.lstat(destinazione).st_mode) == modo_atteso
    assert gruppi == ([(-1, gruppo_atteso)] if gruppo_atteso is not None else [])


def test_senza_amministratore_la_maschera_del_processo_vale_ancora(tmp_path, monkeypatch):
    monkeypatch.setattr(scrittura_sicura, "_MASCHERA", 0o077)
    destinazione = scrivi_atomico(tmp_path / "privato.json", b"{}")
    assert stat.S_IMODE(os.lstat(destinazione).st_mode) == 0o600  # lo scrive e lo legge l'app stessa


def test_una_destinazione_che_e_un_collegamento_simbolico_e_rifiutata(tmp_path):
    bersaglio = tmp_path / "altrove" / "documento_altrui.pdf"
    bersaglio.parent.mkdir()
    bersaglio.write_bytes(b"originale altrui")
    collegamento = tmp_path / "atto.pdf"
    os.symlink(bersaglio, collegamento)
    with pytest.raises(scrittura_sicura.DestinazioneNonAmmessa):
        scrivi_atomico(collegamento, b"nuovo")
    assert os.path.islink(collegamento) and os.readlink(collegamento) == str(bersaglio)
    assert bersaglio.read_bytes() == b"originale altrui"
    assert _provvisori(tmp_path) == []


def test_un_collegamento_comparso_durante_la_scrittura_non_viene_sostituito(tmp_path, monkeypatch):
    bersaglio = tmp_path / "altrui.pdf"
    bersaglio.write_bytes(b"altrui")
    destinazione = tmp_path / "atto.pdf"
    vero_fsync = os.fsync

    def fsync_e_scambio(descrittore):
        vero_fsync(descrittore)
        if not os.path.lexists(destinazione):
            os.symlink(bersaglio, destinazione)  # l'utente dell'app mette un collegamento al posto del nome

    monkeypatch.setattr(scrittura_sicura.os, "fsync", fsync_e_scambio)
    with pytest.raises(scrittura_sicura.DestinazioneNonAmmessa):
        scrivi_atomico(destinazione, b"nuovo")
    assert os.path.islink(destinazione) and bersaglio.read_bytes() == b"altrui"
    assert _provvisori(tmp_path) == []
