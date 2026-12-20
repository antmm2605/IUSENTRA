"""Riparazione automatica dei documenti difettosi, senza mai modificare l'originale.

Ogni strumento lavora sui byte già letti e produce una **copia di lettura derivata** in memoria, collegata
all'originale dalle due impronte SHA-256; l'originale conservato resta com'è (art. 20 CAD, art. 3 D.M.
44/2011). I moduli:

* ``strumenti``: uno strumento per tipo di difetto (PDF, busta firmata, messaggi, immagini);
* ``lettura``: riprova l'estrazione sulla copia riparata e annota il risultato;
* ``piano``: per ogni codice di guasto dice che cosa fa il giro notturno e che cosa deve fare la persona;
* ``tentativi``: tentativi limitati con attesa crescente.
"""
from .lettura import rileggi_da_copia_riparata, riparazioni_del_giro
from .strumenti import CopiaLettura, copia_riparata

__all__ = ["CopiaLettura", "copia_riparata", "rileggi_da_copia_riparata", "riparazioni_del_giro"]
