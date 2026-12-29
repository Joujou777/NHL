import gzip
import json
import os
import ssl
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

from muut import muut_liigat
from yhteiset import CTX, talletettu

API = "https://api-web.nhle.com/v1"
PAIVIA = 90
MIN_PELIT = 10
KANSIO = os.path.dirname(os.path.abspath(__file__))
SIVUSTO = "DataCorner"   # sivuston nimi, vaihda tähän

def hae(polku):
    req = urllib.request.Request(API + polku, headers={"User-Agent": "nhl-tilastot"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return json.load(r)


def sekunnit(aika):
    m, s = aika.split(":")
    return int(m) * 60 + int(s)


def torjunta(pelit):
    """Torjuntaprosentti listasta (torjunnat, kohti tulleet laukaukset)."""
    laukaukset = sum(p[1] for p in pelit)
    return round(100 * sum(p[0] for p in pelit) / laukaukset, 1) if laukaukset else None


def kokoonpano(tiedot):
    """Hyökkääjät, puolustajat ja maalivahdit boxscoresta (aloittava vahti ensin)."""
    nimi = lambda p: f"{p.get('sweaterNumber', '')} {p['name']['default']}".strip()
    vahdit = sorted(tiedot.get("goalies", []), key=lambda g: not g.get("starter", False))
    return {"h": [nimi(p) for p in tiedot["forwards"]],
            "p": [nimi(p) for p in tiedot["defense"]],
            "mv": [nimi(g) + (" (aloitti)" if g.get("starter") else "") for g in vahdit]}


def tulevat_ottelut(kokoonpanot, pelipaivat):
    """Tulevat ja käynnissä olevat ottelut. Käynnissä olevista haetaan viralliset kokoonpanot."""
    ottelut = []
    try:
        # aloitetaan eilisestä, koska Pohjois-Amerikan peli-ilta jatkuu UTC-vuorokauden yli
        eilen = (date.today() - timedelta(days=1)).isoformat()
        viikko = hae(f"/schedule/{eilen}").get("gameWeek", [])
    except Exception as e:
        print(f"Tulevien otteluiden haku epäonnistui ({e})")
        return ottelut
    for paiva in viikko:
        for peli in paiva.get("games", []):
            for puoli in ("homeTeam", "awayTeam"):
                pelipaivat[peli[puoli]["abbrev"]].add(paiva.get("date", ""))
    for paiva in viikko:
        pvm = paiva.get("date")
        edellinen = (date.fromisoformat(pvm) - timedelta(days=1)).isoformat() if pvm else None
        for peli in paiva.get("games", []):
            tila = peli.get("gameState")
            if peli.get("gameType") not in (2, 3) or tila not in ("FUT", "PRE", "LIVE", "CRIT"):
                continue
            koti, vieras = peli["homeTeam"]["abbrev"], peli["awayTeam"]["abbrev"]
            kaynnissa = tila in ("LIVE", "CRIT")
            ottelut.append([peli["startTimeUTC"], koti, vieras, kaynnissa,
                            edellinen in pelipaivat[koti], edellinen in pelipaivat[vieras]])
            if not kaynnissa:
                continue
            try:
                box = hae(f"/gamecenter/{peli['id']}/boxscore")["playerByGameStats"]
                for puoli, j in (("homeTeam", koti), ("awayTeam", vieras)):
                    k = kokoonpano(box[puoli])
                    if k["h"]:
                        kokoonpanot[j] = k
            except Exception as e:
                print(f"Kokoonpanon haku epäonnistui ({e})")
    return sorted(ottelut)


def ylivoimat(ottelu_id, pvm):
    """Ottelun ylivoimat: ((kotimaalit, kotiyritykset), (vierasmaalit, vierasyritykset))."""
    tilastot = talletettu(f"rail-{ottelu_id}", lambda: {"teamGameStats": hae(
        f"/gamecenter/{ottelu_id}/right-rail").get("teamGameStats", [])}, pvm)
    for t in tilastot["teamGameStats"]:
        if t.get("category") == "powerPlay":
            return tuple(tuple(map(int, str(t[k]).split("/")))
                         for k in ("homeValue", "awayValue"))
    return None


def erikoistilanteet(yv, av):
    """[joukkue, ylivoima-%, alivoima-%] kerätyistä (maalit, yritykset) -summista."""
    tulos = [[j, round(100 * yv[j][0] / yv[j][1], 1),
              round(100 - 100 * av[j][0] / av[j][1], 1)]
             for j in yv if yv[j][1] and av[j][1]]
    print(f"Yli- ja alivoima: {len(tulos)} joukkuetta")
    return tulos


def pelaajatiedot(joukkueet):
    """Kuvat (id ja nimi -> osoite) ja suomalaiset pelaajat joukkueiden kokoonpanoista."""
    kuvat, nimikuvat, suomalaiset = {}, {}, {}
    for j in joukkueet:
        try:
            lista = hae(f"/roster/{j}/current")
            for p in lista.get("forwards", []) + lista.get("defensemen", []) + lista.get("goalies", []):
                etu, suku = p["firstName"]["default"], p["lastName"]["default"]
                kuva = p.get("headshot", "")
                kuvat[p["id"]] = kuva
                for nimi in (f"{etu} {suku}", f"{etu[0]}. {suku}"):
                    # sama nimi kahdella pelaajalla: ei kuvaa, ettei näytetä väärää
                    nimikuvat[nimi] = kuva if nimikuvat.get(nimi, kuva) == kuva else ""
                if p.get("birthCountry") == "FIN":
                    suomalaiset[p["id"]] = (f"{etu} {suku}", j)
        except Exception as e:
            print(f"{j}: pelaajatietojen haku epäonnistui ({e})")
        time.sleep(0.2)
    return kuvat, nimikuvat, suomalaiset


def sarjataulukko():
    try:
        rivit = hae("/standings/now")["standings"]
    except Exception as e:
        print(f"Sarjataulukon haku epäonnistui ({e})")
        return []
    avaimet = ("conferenceName", "gamesPlayed", "wins", "losses", "otLosses", "points",
               "homeGamesPlayed", "homeWins", "homeLosses", "homeOtLosses", "homePoints",
               "roadGamesPlayed", "roadWins", "roadLosses", "roadOtLosses", "roadPoints")
    return [dict({k: t.get(k, 0) for k in avaimet}, j=t["teamAbbrev"]["default"])
            for t in rivit]


def pisteporssi(joukkueet):
    pelaajat = []
    for j in joukkueet:
        try:
            for p in hae(f"/club-stats/{j}/now").get("skaters", []):
                nimi = p["firstName"]["default"] + " " + p["lastName"]["default"]
                pelaajat.append([nimi, j, p["gamesPlayed"], p["goals"],
                                 p["assists"], p["points"]])
        except Exception as e:
            print(f"{j}: pistetilastojen haku epäonnistui ({e})")
        time.sleep(0.2)
    return sorted(pelaajat, key=lambda r: (r[5], r[3]), reverse=True)[:30]


def main():
    joukkueet = defaultdict(list)  # (tehdyt, päästetyt, omat lauk., vast. lauk.)
    pelaajat = {}                  # id -> [nimi, joukkue, pelit, laukaukset]
    vahdit = {}                    # id -> maalivahdin tiedot
    kokoonpanot = {}               # joukkue -> virallinen kokoonpano (vain käynnissä olevat pelit)
    loki = defaultdict(list)       # id -> (pvm, vastustaja, laukaukset, maalit, syötöt)
    tulokset = []                  # (pvm, koti, vieras, kotimaalit, vierasmaalit)
    pelipaivat = defaultdict(set)  # joukkue -> päivät, joina on pelattu
    yv = defaultdict(lambda: [0, 0])  # joukkue -> [ylivoimamaalit, ylivoimat]
    av = defaultdict(lambda: [0, 0])  # joukkue -> [päästetyt alivoimalla, alivoimat]
    nahdyt, virheet = set(), 0

    for i in range(PAIVIA, -1, -1):
        pvm = (date.today() - timedelta(days=i)).isoformat()
        if i % 10 == 0:
            print(f"Haetaan... {pvm} ({len(nahdyt)} ottelua)", flush=True)
        try:
            pelit = hae(f"/score/{pvm}").get("games", [])
        except Exception as e:
            print(f"{pvm}: haku epäonnistui ({e})")
            virheet += 1
            continue
        for peli in pelit:
            if (peli.get("gameType") != 2 or peli.get("gameState") not in ("OFF", "FINAL")
                    or peli["id"] in nahdyt):
                continue
            try:
                box = talletettu(f"box-{peli['id']}",
                                 lambda: hae(f"/gamecenter/{peli['id']}/boxscore"), pvm)
                koti, vieras = box["homeTeam"], box["awayTeam"]
                tulokset.append((pvm, koti["abbrev"], vieras["abbrev"],
                                 koti["score"], vieras["score"]))
                for puoli, oma, toinen in (("homeTeam", koti, vieras),
                                           ("awayTeam", vieras, koti)):
                    joukkueet[oma["abbrev"]].append(
                        (oma["score"], toinen["score"], oma["sog"], toinen["sog"]))
                    tiedot = box["playerByGameStats"][puoli]
                    for p in tiedot["forwards"] + tiedot["defense"]:
                        r = pelaajat.setdefault(
                            p["playerId"], [p["name"]["default"], "", 0, 0])
                        r[1] = oma["abbrev"]
                        r[2] += 1
                        r[3] += p.get("sog", p.get("shots", 0))
                        loki[p["playerId"]].append(
                            (pvm, toinen["abbrev"], p.get("sog", p.get("shots", 0)),
                             p.get("goals", 0), p.get("assists", 0),
                             sekunnit(p.get("toi", "0:00"))))
                    pelipaivat[oma["abbrev"]].add(pvm)
                    pelanneet = [g for g in tiedot.get("goalies", [])
                                 if sekunnit(g.get("toi", "0:00")) > 0]
                    for g in pelanneet:
                        v = vahdit.setdefault(g["playerId"], {
                            "nimi": g["name"]["default"], "j": "", "voitot": 0,
                            "paastetyt": 0, "aika": 0, "nolla": 0, "pelit": [], "loki": []})
                        paastetyt = g.get("goalsAgainst", 0)
                        v["j"] = oma["abbrev"]
                        v["voitot"] += g.get("decision") == "W"
                        v["paastetyt"] += paastetyt
                        v["aika"] += sekunnit(g["toi"])
                        v["nolla"] += len(pelanneet) == 1 and paastetyt == 0
                        kohti = g.get("shotsAgainst", 0)
                        v["pelit"].append((kohti - paastetyt, kohti))
                        v["loki"].append((pvm, toinen["abbrev"], kohti - paastetyt, kohti, g["toi"]))
                nahdyt.add(peli["id"])
                try:
                    erikoiset = ylivoimat(peli["id"], pvm)
                    if erikoiset:
                        k, v = koti["abbrev"], vieras["abbrev"]
                        for oma, toinen, (maalit, yritykset) in ((k, v, erikoiset[0]),
                                                                 (v, k, erikoiset[1])):
                            yv[oma][0] += maalit
                            yv[oma][1] += yritykset
                            av[toinen][0] += maalit
                            av[toinen][1] += yritykset
                except Exception as e:
                    print(f"Ottelun {peli['id']} ylivoimatietojen haku epäonnistui ({e})")
            except Exception as e:
                print(f"Ottelu {peli['id']} epäonnistui ({e})")
                virheet += 1

    if not nahdyt or virheet > 20:
        raise SystemExit(f"Haku epäonnistui ({virheet} virhettä), vanha sivu säilyy.")

    ka = lambda o, k: round(sum(p[k] for p in o) / len(o), 2)
    data = {"pvm": date.today().strftime("%d.%m.%Y"), "j": {}, "top": {},
            "mv": [], "tulevat": tulevat_ottelut(kokoonpanot, pelipaivat),
            "k": kokoonpanot, "sarja": sarjataulukko(), "porssi": pisteporssi(joukkueet),
            "erikois": erikoistilanteet(yv, av)}
    for j, o in joukkueet.items():
        v = o[-10:]
        data["j"][j] = {"v": sum(p[0] > p[1] for p in v), "n": len(v),
                        "tm": ka(v, 0), "pm": ka(v, 1), "l": ka(v, 2), "vl": ka(v, 3)}
        omat = [[nimi, n, round(l / n, 2)] for nimi, jj, n, l in pelaajat.values()
                if jj == j and n >= MIN_PELIT]
        data["top"][j] = sorted(omat, key=lambda r: r[2], reverse=True)[:5]
    for v in vahdit.values():
        # nimi, joukkue, pelit, voitot, torj-%, päästetyt/60 min, nollapelit, torj-% 5 viime
        data["mv"].append([v["nimi"], v["j"], len(v["pelit"]), v["voitot"],
                           torjunta(v["pelit"]),
                           round(v["paastetyt"] * 3600 / v["aika"], 2), v["nolla"],
                           torjunta(v["pelit"][-5:])])
    # nimi, joukkue, pelit, lauk/ott, pisteet/ott, 10 viime peliä, 5 viime lauk., 5 viime pist.
    data["pel"] = []
    for pid, (nimi, j, n, l) in pelaajat.items():
        pelit, viisi = loki[pid], loki[pid][-5:]
        minuutit = lambda o: round(sum(x[5] for x in o) / len(o) / 60, 1)
        data["pel"].append([
            nimi, j, n, round(l / n, 2), round(sum(x[3] + x[4] for x in pelit) / n, 2),
            pelit[-10:], round(sum(x[2] for x in viisi) / len(viisi), 2),
            round(sum(x[3] + x[4] for x in viisi) / len(viisi), 2),
            pid, minuutit(pelit), minuutit(viisi)])
    data["tulokset"] = tulokset
    kuvat, data["kuvat"], suomalaiset = pelaajatiedot(joukkueet)
    data["kuva"] = kuvat
    # viimeisin pelipäivä: tulokset ja kunkin ottelun kolme tehokkainta
    viimeisin = max(t[0] for t in tulokset)
    data["liigat"] = muut_liigat()
    data["yo"] = {"pvm": viimeisin, "pelit": []}
    for pvm, koti, vieras, kg, vg in tulokset:
        if pvm != viimeisin:
            continue
        tahdet = [[pid, pelaajat[pid][0], x[3], x[4], x[2]]
                  for pid, o in loki.items() for x in o
                  if x[0] == pvm and pelaajat[pid][1] in (koti, vieras) and x[1] in (koti, vieras)]
        tahdet.sort(key=lambda t: (t[2] + t[3], t[2], t[4]), reverse=True)
        data["yo"]["pelit"].append([koti, vieras, kg, vg, tahdet[:3]])
    data["suomi"] = []
    for pid, (nimi, j) in suomalaiset.items():
        if pid in loki and loki[pid]:
            x = loki[pid][-1]
            data["suomi"].append([pid, nimi, j, x[0], x[1],
                                  f"{x[3]}+{x[4]}, {x[2]} lauk, {x[5] // 60}:{x[5] % 60:02d}", x[3] + x[4]])
        elif pid in vahdit:
            x = vahdit[pid]["loki"][-1]
            data["suomi"].append([pid, nimi, j, x[0], x[1], f"{x[2]}/{x[3]} torjuntaa, {x[4]}", 0])
    data["suomi"].sort(key=lambda t: (t[3], t[6]), reverse=True)
    data["mv"].sort(key=lambda r: r[4] or 0, reverse=True)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(rakenna(js))
    print(f"Valmis: {len(nahdyt)} ottelua")


def rakenna(data_js):
    """Yhdistää pohjan, tyylit ja skriptin yhdeksi index.html-sivuksi."""
    lue = lambda nimi: open(os.path.join(KANSIO, nimi), encoding="utf-8").read()
    return (lue("pohja.html").replace("__TYYLI__", lue("tyyli.css"))
            .replace("__SKRIPTI__", lue("sivu.js"))
            .replace("__NIMI__", SIVUSTO).replace("__DATA__", data_js))


if __name__ == "__main__":
    main()
