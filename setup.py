# version: 2.502.25
from pathlib import Path
import sys

from setuptools import find_packages, setup

sys.path.insert(0, str(Path(__file__).resolve().parent))

from packaging_manifest import extras_requirements, read_version, runtime_requirements


setup(
    name="pct-studio-legale",
    # Release 2.322.6, letta dalla source of truth pct.__init__.
    version=read_version(),
    description="IUSENTRA: gestionale web modulare per studi legali con PCT, Lex locale e servizi telematici",
    packages=find_packages(),
    include_package_data=True,
    package_data={
        "pct": [
            "data/*.json",
            "data/fatturapa/*.xsd",
            "data/fatturapa/*.md",
            "data/*.sqlite",
            "data/cataloghi/*.json",
            "data/tabelle_danno/*.json",
            "data/legal_knowledge_base_modules/*.json",
            "data/fonts/firma/*.ttf",
            "data/fonts/firma/*.txt",
            "sql/*.sql",
            "template_atti_catalogo_data/*.json",
            "contratti/dati/*.json",
            "legal_rules/*.yml",
            "legal_rules/*.md",
        ],
        "lex": [
            "harness/dati/*.json",
            "harness/dati/*.jsonl",
            "strumenti/mappa.json",
            "voce_giuridica/*.json",
            "normativa/integrazioni/biblioteca_20261130/LEGGIMI.md",
            "normativa/integrazioni/biblioteca_20261130/atti/*.jsonl",
            "normativa/integrazioni/biblioteca_20261130/prove/*.xml",
            "research/source_policy/*.yaml",
            "legal_skills/seed_packs/*/*.json",
            "legal_skills/seed_packs/*/*.md",
            "legal_skills/seed_packs/*/skills/*/*.md",
        ],
    },
    python_requires=">=3.12",
    install_requires=runtime_requirements(),
    extras_require=extras_requirements(),
    entry_points={
        "console_scripts": [
            "pct=pct.cli:main",
            "iusentra=pct.cli:main",
            "pct-web=web.__main__:app.run",
        ],
    },
)
