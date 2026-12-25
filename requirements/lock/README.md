# Dependency locking strategy

IUSENTRA usa una strategia in due fasi:

1. file sorgente leggibili e manutenibili (`requirements/*.txt`);
2. vincoli globali condivisi (`requirements/constraints.txt`).

## Obiettivo

Garantire installazioni più riproducibili senza bloccare troppo presto tutte le dipendenze.

## Regola pratica

- per sviluppo ordinario: aggiornare i file sorgente;
- per stabilizzazione release: verificare compatibilità con `constraints.txt`;
- per ambienti critici: introdurre progressivamente lock più stretti dopo validazione completa.

## Evoluzione consigliata

Quando la pipeline sarà stabile, introdurre:

- `pip-compile`; oppure
- lockfile separati per runtime e dev.

## Runtime Docker Linux x64 / CPython 3.12

`runtime-linux-py312.txt` conserva le 119 dipendenze effettivamente verificate
della release accettata 2.437.50. Il package applicativo segue invece la versione
di `pct/__init__.py`. La build controlla anche assenze, package inattesi e versioni
discordanti mediante `tools/check_runtime_lock.py`, prima di creare la release.
Gli aggiornamenti delle librerie richiedono modifica esplicita del profilo e
collaudo: una nuova build non deve introdurli automaticamente.

Questo profilo non modifica i vincoli CI/dev di `requirements/constraints.txt`.
La produzione accettata contiene già versioni oltre alcuni suoi limiti storici
(cryptography, reportlab, stripe, redis e Flask-Limiter): non si effettua qui
un downgrade o un riallineamento silenzioso dei due ambienti. La loro convergenza
resta una verifica distinta. `runtime-pdf.txt` resta come riferimento storico;
le sue versioni accettate sono comprese nel nuovo profilo completo.

## Aggiornamenti di sicurezza del 25/12/2026

Su avviso Dependabot sono stati aggiornati nel profilo, nei vincoli della CI e nei minimi dichiarati:
pypdf 6.21.2 → 7.4.2 (CVE-2026-150312 e avvisi di ottobre; la 7.0 toglie solo API deprecate),
zeep 4.3.3 → 5.0.0 (CVE-2026-150361: la sola modifica incompatibile riguarda la verifica delle firme
WS-Security, che IUSENTRA non usa) e soupsieve 3.0.3 → 4.1.6 (CVE-2026-126190). Nessuna dipendenza
aggiunta o tolta: il profilo resta di 119 pacchetti. Pillow 13.0.0 resta finché non esce una versione
corretta per CVE-2026-137940; ImageMath non è usato (`tests/test_pillow_imagemath_non_usato.py`).

Prima di adottare pypdf 7 la lettura è stata confrontata con la 6.21.2 su 715 PDF reali dello studio,
sul PC e senza far uscire i testi: pagine identiche in tutti i file, testo diverso solo negli spazi
(1.308 parole spezzate tornano intere, 68 unioni di parole), date e numeri di ruolo letti uguali o più
completi. Le prove che toccano pypdf, zeep e bs4 sono state eseguite con le versioni nuove e sono verdi.
Una sola differenza di comportamento: pypdf 7 decodifica le immagini di una pagina solo quando si aprono
(`page.images[i].image`), non più quando si elencano; il rifiuto dei parser diversi da JPEG resta
all'apertura e il lettore del software apre comunque da sé i byte DCT con il solo parser JPEG
(`tests/test_pdf_image_parser_security.py`, `tests/test_identity_native_source.py`).
