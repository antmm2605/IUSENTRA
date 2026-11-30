"""Il deploy conserva hotfix, file non tracciati e commit esclusivi del server."""

from __future__ import annotations

import subprocess
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "deploy" / "hetzner" / "deploy.sh"


def _blocco_sincronizzazione() -> str:
    """Il ramo "repository gia' presente" dello script, senza riscriverlo qui."""

    sorgente = SCRIPT.read_text(encoding="utf-8")
    inizio = sorgente.index("# 3. Sincronizza repository")
    fine = sorgente.index("DEPLOYED_COMMIT=", inizio)
    sezione = sorgente[inizio:fine]
    corpo = sezione[sezione.index("else\n") + len("else\n") :]
    return corpo[: corpo.rindex("fi\n")]


def _git(*argomenti: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *argomenti],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> tuple[Path, Path, str, str]:
    """Un remoto con due commit e una copia locale ferma sul branch gemello.

    Riproduce la situazione del server: i due branch gemelli si alternano, e il
    deploy di uno parte mentre la copia e' ancora sull'altro. Il cambio di ramo
    e' proprio il momento in cui git rifiuta di procedere se l'albero e'
    sporco.
    """

    origine = tmp_path / "origine"
    origine.mkdir()
    _git("init", "--initial-branch", "main", "-q", cwd=origine)
    _git("config", "user.email", "deploy@iusentra.test", cwd=origine)
    _git("config", "user.name", "Deploy", cwd=origine)

    (origine / "deploy/hetzner").mkdir(parents=True)
    (origine / "deploy/hetzner/check_runtime_sources.py").write_text("print(\"guard eseguito\")\n")
    (origine / "app.py").write_text("versione uno\n", encoding="utf-8")
    _git("add", ".", cwd=origine)
    _git("commit", "-qm", "primo", cwd=origine)
    primo = _git("rev-parse", "HEAD", cwd=origine)

    (origine / "app.py").write_text("versione due\n", encoding="utf-8")
    _git("add", ".", cwd=origine)
    _git("commit", "-qm", "secondo", cwd=origine)
    secondo = _git("rev-parse", "HEAD", cwd=origine)

    copia = tmp_path / "repo"
    _git("clone", "-q", str(origine), str(copia), cwd=tmp_path)
    _git("config", "user.email", "deploy@iusentra.test", cwd=copia)
    _git("config", "user.name", "Deploy", cwd=copia)
    _git("checkout", "-q", "-B", "gemello", primo, cwd=copia)

    return origine, copia, primo, secondo


def _sincronizza(copia: Path, commit_atteso: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(Path("C:/Program Files/Git/bin/bash.exe")) if os.name == "nt" else "bash", "-euo", "pipefail", "-c", _blocco_sincronizzazione().replace("python3 ", "python ") if os.name == "nt" else _blocco_sincronizzazione()],
        cwd=copia.parent,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "HOME": str(copia.parent),
            "REPO_DIR": str(copia),
            "BRANCH": "main",
            "EXPECTED_SHA": commit_atteso,
        },
    )


def test_un_albero_sporco_blocca_il_deploy_senza_perdere_hotfix(repository):
    """Il caso reale dell'11/09/2026: file modificati sul server."""

    _origine, copia, _primo, secondo = repository
    (copia / "app.py").write_text("modifica arrivata sul server\n", encoding="utf-8")

    esito = _sincronizza(copia, secondo)

    assert esito.returncode != 0
    assert _git("rev-parse", "HEAD", cwd=copia) == _primo
    assert (copia / "app.py").read_text(encoding="utf-8") == "modifica arrivata sul server\n"
    assert "modifiche locali da preservare" in esito.stderr


def test_un_file_non_tracciato_viene_preservato(repository):
    """Residuo di una build interrotta con lo stesso nome di un file del commit."""

    _origine, copia, _primo, secondo = repository
    (copia / "nuovo.py").write_text("residuo\n", encoding="utf-8")

    esito = _sincronizza(copia, secondo)

    assert esito.returncode != 0
    assert _git("rev-parse", "HEAD", cwd=copia) == _primo
    assert (copia / "nuovo.py").read_text() == "residuo\n"


def _release_senza(origine: Path, nome: str) -> str:
    """Un terzo commit che toglie dal repository un file di runtime tracciato per errore."""

    _git("rm", "-q", nome, cwd=origine)
    _git("commit", "-qm", f"tolto {nome}", cwd=origine)
    return _git("rev-parse", "HEAD", cwd=origine)


def test_un_file_cancellato_sul_server_e_tolto_dalla_release_non_blocca(repository):
    """Il caso reale del 25/09/2026: backup/config.json cancellato sul server e tolto dalla release."""

    origine, copia, _primo, _secondo = repository
    (origine / "runtime.json").write_text("{}\n", encoding="utf-8")
    _git("add", ".", cwd=origine)
    _git("commit", "-qm", "runtime tracciato per errore", cwd=origine)
    _git("fetch", "-q", "origin", cwd=copia)
    _git("checkout", "-q", "-B", "gemello", "origin/main", cwd=copia)
    atteso = _release_senza(origine, "runtime.json")
    (copia / "runtime.json").unlink()

    esito = _sincronizza(copia, atteso)

    assert esito.returncode == 0, esito.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == atteso
    assert _git("status", "--porcelain", cwd=copia) == ""


def test_una_modifica_gia_uguale_alla_release_non_blocca(repository):
    _origine, copia, _primo, secondo = repository
    (copia / "app.py").write_text("versione due\n", encoding="utf-8")

    esito = _sincronizza(copia, secondo)

    assert esito.returncode == 0, esito.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == secondo


def test_un_file_cancellato_sul_server_ma_ancora_nella_release_blocca(repository):
    _origine, copia, primo, secondo = repository
    (copia / "app.py").unlink()

    esito = _sincronizza(copia, secondo)

    assert esito.returncode != 0
    assert "modifiche locali da preservare" in esito.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == primo


def test_un_albero_pulito_arriva_al_commit_verificato(repository):
    _origine, copia, _primo, secondo = repository

    esito = _sincronizza(copia, secondo)

    assert esito.returncode == 0, esito.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == secondo
    assert _git("rev-parse", "main", cwd=copia) == secondo
    assert "Albero di lavoro non pulito" not in esito.stdout


def test_il_branch_locale_resta_sul_commit_verificato(repository):
    """Il ramo deve puntare al commit, non restare indietro in HEAD staccato.

    Il controllo successivo dello script confronta ``git rev-parse HEAD`` con
    EXPECTED_SHA e si ferma se non coincidono.
    """

    _origine, copia, _primo, secondo = repository

    esito = _sincronizza(copia, secondo)

    assert esito.returncode == 0, esito.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == secondo
    assert _git("symbolic-ref", "--short", "HEAD", cwd=copia) == "main"


def test_un_commit_solo_sul_server_non_viene_scartato(repository):
    _, copia, _, secondo = repository
    (copia / "hotfix.py").write_text("hotfix\n")
    _git("add", ".", cwd=copia)
    _git("commit", "-qm", "hotfix server", cwd=copia)
    before = _git("rev-parse", "HEAD", cwd=copia)
    result = _sincronizza(copia, secondo)
    assert result.returncode != 0
    assert "tutti i commit del server" in result.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == before
    assert (copia / "hotfix.py").read_text() == "hotfix\n"


def test_una_release_superata_non_parte(repository):
    _, copia, primo, _ = repository
    result = _sincronizza(copia, primo)
    assert result.returncode != 0
    assert "testa del branch" in result.stderr
    assert _git("rev-parse", "HEAD", cwd=copia) == primo


def test_caddy_non_segna_l_app_giu_per_un_worker_impegnato():
    """Con un solo upstream il controllo attivo trasformava qualche secondo di
    lavoro in 503 per tutti: Caddy aspetta e riprova invece di arrendersi."""
    caddyfile = (SCRIPT.parent / "Caddyfile").read_text(encoding="utf-8")
    righe = [riga.strip() for riga in caddyfile.splitlines() if not riga.strip().startswith("#")]
    assert not any(riga.startswith("health_uri") for riga in righe)
    assert "lb_try_duration 30s" in righe


def test_il_deploy_porta_in_uso_il_caddyfile_della_release():
    script = SCRIPT.read_text(encoding="utf-8")
    assert "sync_caddyfile" in script
    assert "up -d --no-deps --force-recreate caddy" in script


@pytest.mark.skipif(os.name == "nt", reason="Lo step SSH di rilascio viene eseguito su runner Linux.")
@pytest.mark.parametrize("fail_count,error_code,remote_sha,expected_code,expected_calls", [
    (2, 255, "a" * 40, 0, 3),
    (2, 1, "a" * 40, 1, 1),
    (0, 255, "b" * 40, 1, 1),
])
def test_commit_remoto_ritenta_solo_connessioni_interrotte(
    tmp_path, fail_count, error_code, remote_sha, expected_code, expected_calls,
):
    import yaml

    root = Path(__file__).parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/deploy-hetzner.yml").read_text())
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", [])]
    script = next(step["run"] for step in steps if step.get("name") == "Recupera commit deployato")
    commands = tmp_path / "bin"
    commands.mkdir()
    counter = tmp_path / "ssh-count"
    ssh = commands / "ssh"
    ssh.write_text(
        "#!/bin/sh\ncount=0\n"
        'if [ -f "$COUNTER" ]; then count=$(cat "$COUNTER"); fi\n'
        'count=$((count + 1))\nprintf "%s" "$count" > "$COUNTER"\n'
        'if [ "$count" -le "$FAIL_COUNT" ]; then exit "$ERROR_CODE"; fi\n'
        'printf "%s\\n" "$REMOTE_SHA"\n'
    )
    ssh.chmod(0o755)
    sleep = commands / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n")
    sleep.chmod(0o755)
    result = subprocess.run(["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, env={
        **os.environ, "PATH": str(commands) + os.pathsep + os.environ["PATH"],
        "COUNTER": str(counter), "FAIL_COUNT": str(fail_count), "ERROR_CODE": str(error_code),
        "REMOTE_SHA": remote_sha, "GITHUB_SHA": "a" * 40, "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "HETZNER_USER": "controlled-test", "HETZNER_HOST": "unused.invalid",
    })
    assert result.returncode == expected_code, result.stdout + result.stderr
    assert int(counter.read_text()) == expected_calls
