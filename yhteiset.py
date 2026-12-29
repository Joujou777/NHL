"""Yhteiset apufunktiot: salattu yhteys ja päättyneiden otteluiden välimuisti."""
import gzip
import json
import os
import ssl
import time
from datetime import date, timedelta

VALIMUISTI = "valimuisti"

try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    print("Huom: certifi puuttuu, palvelimen aitoutta ei tarkisteta.")
    CTX = ssl._create_unverified_context()


def talletettu(nimi, haku, pvm):
    """Palauttaa tallennetun vastauksen. Alle 2 päivää vanhoja ei tallenneta (korjaukset)."""
    polku = os.path.join(VALIMUISTI, f"{nimi}.json.gz")
    try:
        with gzip.open(polku, "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, EOFError):
        pass
    tiedot = haku()
    time.sleep(0.1)
    if pvm < (date.today() - timedelta(days=2)).isoformat():
        os.makedirs(VALIMUISTI, exist_ok=True)
        with gzip.open(polku, "wt", encoding="utf-8") as f:
            json.dump(tiedot, f)
    return tiedot
