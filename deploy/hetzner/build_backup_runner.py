"""Crea il runner autonomo del backup usando solo sorgenti del checkout verificato."""
from pathlib import Path
import argparse
import zipfile

FILES = ("backup_structured.py", "backup_runtime.py", "backup_recovery.py", "backup_publication.py")


def build_runner(destination):
    root = Path(__file__).resolve().parent
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("__main__.py", "from backup_structured import main\nraise SystemExit(main())\n")
        for name in FILES:
            archive.writestr(name, (root / name).read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build_runner(parser.parse_args().destination)
