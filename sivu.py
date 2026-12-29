import gzip
import json
import os
import ssl
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

API = "https://api-web.nhle.com/v1"
PAIVIA = 90
MIN_PELIT = 10
VALIMUISTI = "valimuisti"    # päättyneiden otteluiden tallennetut tiedot
SIVUSTO = "DataCorner"   # sivuston nimi, vaihda tähän

try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    print("Huom: certifi puuttuu, palvelimen aitoutta ei tarkisteta.")
    CTX = ssl._create_unverified_context()


def hae(polku):
    req = urllib.request.Request(API + polku, headers={"User-Agent": "nhl-tilastot"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return json.load(r)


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


LIIGAT = (("NBA", "basketball/nba"), ("Valioliiga", "soccer/eng.1"), ("La Liga", "soccer/esp.1"),
          ("Serie A", "soccer/ita.1"), ("Bundesliga", "soccer/ger.1"), ("Ligue 1", "soccer/fra.1"))


def espn(osoite):
    req = urllib.request.Request("https://site.api.espn.com/apis/" + osoite,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return json.load(r)


def maalit(ottelu):
    """Ottelun maalintekijät: (nimi, joukkueen id, minuutti). Omat maalit ja rankkarikisa pois."""
    for d in ottelu.get("details", []):
        pelaajat = d.get("athletesInvolved")
        if d.get("scoringPlay") and pelaajat and not d.get("ownGoal") and not d.get("shootout"):
            yield (pelaajat[0]["displayName"], d.get("team", {}).get("id"),
                   d.get("clock", {}).get("displayValue", ""))


def pistemiehet(ottelu):
    """Koripallo-ottelun molempien joukkueiden eniten pisteitä tehnyt."""
    for c in ottelu.get("competitors", []):
        for ryhma in c.get("leaders", []):
            if ryhma.get("name") == "points" and ryhma.get("leaders"):
                paras = ryhma["leaders"][0]
                yield f"{paras['athlete']['displayName']} {paras['displayValue']} p"


def kuukaudet(polku, alku, loppu):
    """Ottelut kuukausi kerrallaan: ESPN ei enää hyväksy päivämäärävälejä."""
    ottelut, kk = {}, alku.replace(day=1)
    while kk <= loppu:
        for t in espn(f"site/v2/sports/{polku}/scoreboard?dates={kk:%Y%m}&limit=500")["events"]:
            ottelut[t["id"]] = t
        kk = (kk + timedelta(days=32)).replace(day=1)
    return list(ottelut.values())


def kauden_ottelut(polku):
    """Kauden päättyneet ottelut aikajärjestyksessä."""
    vuosi = date.today().year - (date.today().month < 7)
    ottelut = kuukaudet(polku, date(vuosi, 7, 1), date.today())
    pelatut = [t for t in ottelut if t["status"]["type"].get("completed")
               and t.get("season", {}).get("slug") != "preseason"]
    print(f"  kaudelta {len(pelatut)} pelattua ottelua")
    return sorted(pelatut, key=lambda t: t["date"])


def maaliporssi(ottelut):
    tehdyt = defaultdict(int)
    for t in ottelut:
        o = t["competitions"][0]
        joukkueet = {c["team"].get("id"): c["team"]["displayName"] for c in o["competitors"]}
        for nimi, jid, _ in maalit(o):
            tehdyt[(nimi, joukkueet.get(jid, ""))] += 1
    return sorted(([n, j, m] for (n, j), m in tehdyt.items()), key=lambda r: -r[2])[:20]


def joukkuetilastot(ottelut, koris):
    pelit = defaultdict(list)  # joukkue -> (tehdyt, päästetyt, kotona)
    for t in ottelut:
        c = {x["homeAway"]: x for x in t["competitions"][0]["competitors"]}
        for oma, toinen in (("home", "away"), ("away", "home")):
            pelit[c[oma]["team"]["displayName"]].append(
                (int(c[oma]["score"]), int(c[toinen]["score"]), oma == "home"))
    merkki = lambda p: "V" if p[0] > p[1] else "H" if p[0] < p[1] else "T"

    def saldo(lista):
        m = [merkki(p) for p in lista]
        return "-".join(str(m.count(x)) for x in ("VH" if koris else "VTH"))

    rivit = []
    for nimi, o in pelit.items():
        rivi = [nimi, len(o), "".join(map(merkki, o[-5:])),
                round(sum(p[0] for p in o) / len(o), 1 if koris else 2),
                round(sum(p[1] for p in o) / len(o), 1 if koris else 2),
                saldo([p for p in o if p[2]]), saldo([p for p in o if not p[2]])]
        if not koris:
            rivi.append(sum(p[1] == 0 for p in o))
        rivit.append(rivi)
    return sorted(rivit, key=lambda r: r[3] - r[4], reverse=True)


def nba_porssit(ottelut):
    """Pisteet, levypallot ja syötöt per ottelu pelaajatilastoista."""
    summat = {}  # (nimi, joukkue) -> [pelit, pisteet, levypallot, syötöt]
    epaonnistui = 0
    for t in ottelut:
        try:
            tiedot = talletettu(f"nba-{t['id']}", lambda: {"boxscore": espn(
                f"site/v2/sports/basketball/nba/summary?event={t['id']}")["boxscore"]}, t["date"][:10])
            for joukkue in tiedot["boxscore"]["players"]:
                ryhma = joukkue["statistics"][0]
                paikat = [ryhma["names"].index(x) for x in ("PTS", "REB", "AST")]
                for a in ryhma["athletes"]:
                    if a.get("didNotPlay") or not a.get("stats"):
                        continue
                    r = summat.setdefault((a["athlete"]["displayName"],
                                           joukkue["team"]["displayName"]), [0, 0, 0, 0])
                    r[0] += 1
                    for k, paikka in enumerate(paikat, 1):
                        r[k] += int(a["stats"][paikka])
        except Exception:
            epaonnistui += 1
    print(f"  NBA-pelaajatilastot: {len(summat)} pelaajaa, {epaonnistui} ottelua epäonnistui")
    vahintaan = max((r[0] for r in summat.values()), default=0) // 2
    rivit = [[n, j, r[0]] + [round(x / r[0], 1) for x in r[1:]]
             for (n, j), r in summat.items() if r[0] >= vahintaan]
    return [sorted(rivit, key=lambda x: x[k], reverse=True)[:20] for k in (3, 4, 5)]


def muut_liigat():
    """Tulokset, tulevat ottelut ja sarjataulukot ESPN:n avoimesta rajapinnasta."""
    liigat = []
    alku, loppu = date.today() - timedelta(days=14), date.today() + timedelta(days=14)
    for nimi, polku in LIIGAT:
        liiga = {"nimi": nimi, "koris": polku.startswith("basketball"),
                 "tulokset": [], "tulevat": [], "taulukot": [], "porssi": []}
        try:
            tapahtumat = [t for t in kuukaudet(polku, alku, loppu)
                          if f"{alku}" <= t["date"][:10] <= f"{loppu}"]
            for t in sorted(tapahtumat, key=lambda t: t["date"]):
                osapuolet = {c["homeAway"]: c for c in t["competitions"][0]["competitors"]}
                tila = t["status"]["type"]
                peli = [t["date"]]
                for puoli in ("home", "away"):
                    c = osapuolet[puoli]
                    peli += [c["team"].get("shortDisplayName") or c["team"]["displayName"],
                             c["team"].get("logo", ""), c.get("score", "")]
                o = t["competitions"][0]
                peli.append(list(pistemiehet(o)) if liiga["koris"] else
                            [f"⚽ {n} {aika}" for n, _, aika in maalit(o)])
                if tila.get("completed"):
                    liiga["tulokset"].append(peli)
                elif tila.get("state") in ("pre", "in"):
                    liiga["tulevat"].append(peli)
            liiga["tulokset"] = liiga["tulokset"][::-1][:12]
            liiga["tulevat"] = liiga["tulevat"][:12]
        except Exception as e:
            print(f"{nimi}: otteluiden haku epäonnistui ({e})")
        try:
            kausi = kauden_ottelut(polku)
            liiga["joukkueet"] = joukkuetilastot(kausi, liiga["koris"])
            if liiga["koris"]:
                liiga["pelaajat"] = nba_porssit(kausi)
            else:
                liiga["porssi"] = maaliporssi(kausi)
        except Exception as e:
            print(f"{nimi}: kauden tilastojen haku epäonnistui ({e})")
        try:
            for lohko in espn(f"v2/sports/{polku}/standings")["children"]:
                rivit = []
                for r in lohko["standings"]["entries"]:
                    a = {x.get("name"): x.get("value", 0) for x in r["stats"]}
                    logot = r["team"].get("logos") or [{}]
                    luvut = ([int(a.get("wins", 0)), int(a.get("losses", 0)),
                              round(100 * a.get("winPercent", 0), 1)] if liiga["koris"] else
                             [int(a.get(k, 0)) for k in ("gamesPlayed", "wins", "ties", "losses",
                                                        "pointDifferential", "points")])
                    rivit.append([r["team"]["displayName"], logot[0].get("href", ""),
                                  a.get("rank") or 999, luvut])
                if liiga["koris"]:
                    rivit.sort(key=lambda r: r[3][2], reverse=True)
                else:
                    rivit.sort(key=lambda r: r[2])
                liiga["taulukot"].append([lohko.get("name", nimi), rivit])
        except Exception as e:
            print(f"{nimi}: sarjataulukon haku epäonnistui ({e})")
        print(f"{nimi}: {len(liiga['tulokset'])} tulosta, {len(liiga['tulevat'])} tulevaa, "
              f"{sum(len(t[1]) for t in liiga['taulukot'])} joukkuetta")
        liigat.append(liiga)
    return liigat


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
        f.write(SIVU.replace("__NIMI__", SIVUSTO).replace("__DATA__", js))
    print(f"Valmis: {len(nahdyt)} ottelua")


SIVU = """<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__NIMI__ | NHL</title><link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;--bg:#f2f6fa;--kortti:#fff;--teksti:#0d1b2a;--himmea:#5d6b7c;--viiva:#e3eaf2;--a:#1857d6;--b:#d62839}
@media(prefers-color-scheme:dark){:root{--bg:#0a111c;--kortti:#121c2c;--teksti:#e9f0fa;--himmea:#93a3b8;--viiva:#223047;--a:#5b8cff;--b:#ff5d6c}}
body{font:16px/1.4 Barlow,system-ui,sans-serif;max-width:1100px;margin:auto;padding:16px;background:var(--bg);color:var(--teksti)}
h1,h2,h3,.luku{font-family:'Barlow Condensed',system-ui,sans-serif;font-weight:700}
h1{display:flex;align-items:center;gap:18px;margin:0;padding:18px 24px;border-radius:16px;font-size:34px;letter-spacing:.5px;color:#fff;background:linear-gradient(110deg,#05070b 55%,#14233b);border-bottom:4px solid #c8102e}
h1 img{width:64px;height:64px;background:none;border-radius:0;padding:0;margin:0}
h1 span{padding-left:18px;border-left:1px solid #ffffff40}
.kortit{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:12px;margin-bottom:20px}
.kortti{background:var(--kortti);border-radius:16px;padding:14px;border-top:5px solid var(--a);text-align:left;font:inherit;color:inherit;border-inline:0;border-bottom:0}
button.kortti{cursor:pointer}.kortti[aria-pressed=true]{outline:3px solid var(--b)}
.tulos{display:flex;justify-content:space-between;align-items:center;font-size:34px}
.tulos img{width:58px;height:58px}
.pelaaja{display:flex;align-items:center;gap:10px;margin-top:10px}
.kasvo{width:44px;height:44px;border-radius:50%;background:#dbe8f5;object-fit:cover;padding:0;margin-right:8px;flex:none}
#ottelu{display:none}
[data-pelaaja]{cursor:pointer;border-radius:10px}[data-pelaaja]:hover{background:var(--viiva)}
.tulos img.havio{opacity:.3}
#suosikit button{border:2px solid transparent;background:none;border-radius:12px;padding:4px;cursor:pointer}
#suosikit button[aria-pressed=true]{border-color:var(--b);background:var(--kortti)}
#suosikit img{margin:0;width:34px;height:34px}
h2{font-size:24px;margin:20px 0 10px}h3{font-size:19px;margin:12px 0 8px}
p{color:var(--himmea)}
nav{display:flex;flex-wrap:wrap;gap:4px;margin:12px 0}
nav button{font:600 16px Barlow,system-ui,sans-serif;border:0;background:none;color:var(--himmea);padding:8px 14px;border-radius:99px;cursor:pointer}
nav button[aria-pressed=true]{background:var(--teksti);color:var(--bg)}
#ala button{font-size:14px;border:1px solid var(--viiva)}
.vieri{overflow-x:auto;background:var(--kortti);border-radius:14px;margin-bottom:20px;padding:4px 12px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:15px}
td,th{padding:9px 6px;text-align:right;border-bottom:1px solid var(--viiva)}
tr:last-child td{border:0}
th{cursor:pointer;color:var(--himmea);font-size:13px;font-weight:600}
td:first-child,th:first-child{text-align:left}
td i{display:block;height:4px;border-radius:2px;background:var(--a);margin-left:auto}
img{width:26px;height:26px;background:#fff;border-radius:50%;padding:2px;vertical-align:middle;margin-right:8px}
select,input{font:inherit;box-sizing:border-box;padding:10px;border-radius:10px;border:1px solid var(--viiva);background:var(--kortti);color:var(--teksti)}
select{width:49%}#ottelu,input{width:100%;margin-bottom:8px}
#vert{background:var(--kortti);border-radius:14px;padding:16px;margin:12px 0}
.paa{display:flex;justify-content:space-between;font-size:34px}
.paa img{width:52px;height:52px}
.mitta{display:grid;grid-template-columns:48px 1fr 1fr 48px;gap:2px 4px;align-items:center;margin-top:12px}
.mitta span{grid-column:1/-1;text-align:center;color:var(--himmea);font-size:13px}
.mitta b{font-size:19px;font-weight:400}.mitta b:last-child{text-align:right}.mitta b.paras{font-weight:700}
.mitta u{height:10px;background:var(--viiva);border-radius:99px;display:flex;overflow:hidden}
.mitta u i{background:var(--a)}.mitta u:first-of-type{justify-content:flex-end}.mitta u+u i{background:var(--b)}
.pylvaat{display:flex;gap:6px;align-items:flex-end;height:110px;margin:8px 0}
.pylvaat div{flex:1;max-width:44px;text-align:center;font-size:13px}
.pylvaat i{display:block;background:var(--a);border-radius:5px 5px 0 0}
summary{cursor:pointer;font-weight:600;background:var(--kortti);padding:12px;border-radius:12px;margin-bottom:8px}
.rinnan{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:0 20px;align-items:start}
.rinnan>*{min-width:0}
body{background:radial-gradient(1200px 500px at 50% -100px,#1857d62e,transparent),var(--bg)}
h1{position:relative;overflow:hidden;box-shadow:0 12px 30px #05070b40}
h1::after{content:"";position:absolute;inset:0;background:linear-gradient(105deg,transparent 40%,#ffffff2e 50%,transparent 60%);transform:translateX(-100%);animation:kiilto 6s 1s infinite}
h1::before{content:"";position:absolute;bottom:14px;left:-30px;width:26px;height:9px;border-radius:50%;background:#000;box-shadow:0 0 0 1px #ffffff80,-18px 0 14px -2px #5b8cff;animation:kiekko 7s ease-in infinite}
#paa{position:sticky;top:0;z-index:5;padding:8px;border-radius:99px;background:color-mix(in srgb,var(--kortti) 80%,transparent);backdrop-filter:blur(10px);box-shadow:0 4px 16px #0d1b2a1a}
nav button{transition:background .2s,color .2s,transform .15s}
nav button:hover{transform:translateY(-2px);color:var(--teksti)}
#paa button[aria-pressed=true]{background:linear-gradient(110deg,var(--a),#0b2f80);color:#fff}
.kortti{position:relative;overflow:hidden;border:0;box-shadow:0 4px 14px #0d1b2a14;transition:transform .2s,box-shadow .2s;animation:nousu .5s both}
.kortti::before{content:"";position:absolute;inset:0 0 auto;height:6px;background:linear-gradient(90deg,var(--v1,var(--a)) 50%,var(--v2,var(--b)) 50%)}
.kortti:hover{transform:translateY(-5px);box-shadow:0 14px 30px #0d1b2a2e}
.kortti:nth-child(2){animation-delay:.07s}.kortti:nth-child(3){animation-delay:.14s}.kortti:nth-child(4){animation-delay:.21s}.kortti:nth-child(5){animation-delay:.28s}.kortti:nth-child(n+6){animation-delay:.35s}
.tulos img,.kasvo{transition:transform .25s}
.kortti:hover .tulos img{transform:scale(1.15) rotate(-4deg)}
.pelaaja:hover .kasvo{transform:scale(1.2)}
section:not([hidden]){animation:nousu .35s both}
.vieri{box-shadow:0 4px 14px #0d1b2a10}
tbody tr{transition:background .15s}tr:hover td{background:#1857d614}
.mitta u i,td i{animation:kasva .9s cubic-bezier(.2,.8,.2,1) both;transform-origin:left}
.mitta u:first-of-type i{transform-origin:right}
.pylvaat i{animation:pysty .7s ease-out both;transform-origin:bottom}
@keyframes nousu{from{opacity:0;transform:translateY(14px)}}
@keyframes kasva{from{transform:scaleX(0)}}
@keyframes pysty{from{transform:scaleY(0)}}
@keyframes kiilto{0%{transform:translateX(-100%)}30%,100%{transform:translateX(100%)}}
@keyframes kiekko{0%{left:-30px}35%,100%{left:110%}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
.liigat{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.liigat button{border:0;font-family:inherit;font-size:16px;cursor:pointer;display:flex;align-items:center;gap:8px;padding:10px 16px;border-radius:12px;background:var(--kortti);color:var(--himmea);font-weight:600}
.liigat button[aria-pressed=true]{color:var(--teksti);box-shadow:inset 0 -4px 0 var(--b)}
.liigat img{margin:0;padding:2px;border-radius:6px}
</style></head><body>
<h1>__NIMI__</h1>
<div class="liigat" id="liigat"></div>
<div id="muu" hidden></div>
<div id="nhl">
<h2>NHL-tilastot</h2><p id="pvm"></p>
<nav id="paa"></nav><nav id="ala"></nav>
<section id="s-yo"><h2 id="yootsikko"></h2><div id="yo" class="kortit"></div><h2>🇫🇮 Suomalaiset</h2><div id="suomi" class="kortit"></div></section>
<section id="s-peliaika"><p>Keskimääräinen jääaika minuutteina: viimeiset 5 peliä verrattuna kauteen (väh. 10 peliä).</p><div class="rinnan"><div><h2>Rooli kasvaa</h2><div class="vieri"><table id="aikaylos"></table></div></div><div><h2>Rooli pienenee</h2><div class="vieri"><table id="aikaalas"></table></div></div></div></section>
<section id="s-ottelut">
<h2>Tulevat ottelut</h2><details><summary>⭐ Omat suosikkijoukkueet</summary><div id="suosikit"></div></details>
<select id="ottelu"></select><div id="kortit" class="kortit"></div>
<select id="a" aria-label="Kotijoukkue"></select> <select id="b" aria-label="Vierasjoukkue"></select>
<div id="vert"></div>
<div id="h2h"></div>
<div id="vertlisa" class="rinnan"></div>
</section>
<section id="s-vire"><h2>Vire ja puolustus (10 peliä)</h2><div class="vieri"><table id="joukkueet"></table></div></section>
<section id="s-mv"><h2>Maalivahdit (väh. 5 ottelua)</h2><div class="vieri"><table id="vahdit"></table></div></section>
<section id="s-porssi"><h2>Pistepörssi</h2><div class="vieri"><table id="porssi"></table></div></section>
<section id="s-sarja"><h2>Sarjataulukko</h2><div id="sarja" class="rinnan"></div></section>
<section id="s-kv"><div class="rinnan"><div><h2>Parhaat kotijoukkueet</h2><div class="vieri"><table id="koti"></table></div></div><div><h2>Parhaat vierasjoukkueet</h2><div class="vieri"><table id="vieras"></table></div></div></div></section>
<section id="s-yvav"><h2>Yli- ja alivoima (90 päivää)</h2><div class="vieri"><table id="yvav"></table></div></section>
<section id="s-haku"><h2>Pelaajahaku</h2><input id="haku" type="search" placeholder="Kirjoita sukunimi" aria-label="Pelaajan nimi"><div id="tulos"></div></section>
<section id="s-kuumat"><p>Viimeiset 5 peliä verrattuna omaan keskiarvoon (väh. 10 peliä).</p><div class="rinnan"><div><h2>Laukaukset</h2><div class="vieri"><table id="kuumalauk"></table></div></div><div><h2>Pisteet</h2><div class="vieri"><table id="kuumapist"></table></div></div></div></section>
</div>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const kasvo=u=>u?'<img class="kasvo" loading="lazy" alt="" src="'+esc(u).replace(/"/g,"&quot;")+'">':"";
const logo=j=>'<img loading="lazy" alt="'+esc(j)+'" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(j)+'_light.svg">';
const solu=c=>D.kuvat[c]?kasvo(D.kuvat[c])+esc(c):D.j[c]?'<img alt="" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(c)+'_light.svg">'+esc(c):esc(c===null?"-":c);
const rivitHtml=(rivit,s)=>{
 const max=s===undefined?0:Math.max(...rivit.slice(1).map(r=>+r[s]||0));
 return rivit.map((r,i)=>"<tr>"+r.map((c,k)=>(i?"<td>":"<th>")+solu(c)+(i&&k===s&&max>0?'<i style="width:'+Math.max(0,100*c/max)+'%"></i>':"")+(i?"</td>":"</th>")).join("")+"</tr>").join("");
};
const taulu=(id,rivit,s)=>$(id).innerHTML=rivitHtml(rivit,s);
const lohko=(otsikko,rivit)=>"<h3>"+esc(otsikko)+'</h3><div class="vieri"><table>'+rivitHtml(rivit)+"</table></div>";
const laukojat=j=>[["Pelaaja","Pelit","Lauk/ott"],...(D.top[j]||[])];
const nimet=Object.keys(D.j).sort();
$("pvm").textContent="Päivitetty "+D.pvm+". Tilastot viimeisiltä 90 päivältä.";
for(const id of ["a","b"]) $(id).innerHTML=nimet.map(n=>"<option>"+esc(n)+"</option>").join("");
$("b").selectedIndex=1;
function kokoonpanoHtml(j){
 const k=D.k[j];
 if(!k) return "";
 return lohko(j+": virallinen kokoonpano",[["Pelipaikka","Pelaaja"],
  ...[["Maalivahti",k.mv],["Puolustaja",k.p],["Hyökkääjä",k.h]].flatMap(([t,l])=>l.map(n=>[t,n]))]);
}
const pv=d=>d.split("-").reverse().join(".");
function h2h(a,b){
 const pelit=D.tulokset.filter(t=>(t[1]==a&&t[2]==b)||(t[1]==b&&t[2]==a));
 $("h2h").innerHTML=pelit.length
  ?lohko("Keskinäiset kohtaamiset",[["Päivä","Koti","Tulos","Vieras"],...pelit.map(t=>[pv(t[0]),t[1],t[3]+"-"+t[4],t[2]])])
  :"<p>Ei keskinäisiä pelejä viimeisen 90 päivän aikana.</p>";
}
function vertaa(){
 const a=$("a").value,b=$("b").value,x=D.j[a],y=D.j[b];
 const rivi=(nimi,p,q,pieni)=>{
  const m=Math.max(p,q)||1, parempi=(x,y)=>x!=y&&(x>y)!=!!pieni?' class="paras"':"";
  return '<div class="mitta"><span>'+nimi+"</span><b"+parempi(p,q)+">"+p+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+parempi(q,p)+">"+q+"</b></div>";
 };
 $("vert").innerHTML='<div class="paa luku"><div>'+solu(a)+"</div><div>"+solu(b)+"</div></div>"
  +rivi("Voitot (viim. 10)",x.v,y.v)+rivi("Maalit / ottelu",x.tm,y.tm)+rivi("Päästetyt / ottelu",x.pm,y.pm,1)
  +rivi("Laukaukset / ottelu",x.l,y.l)+rivi("Vastustajan laukaukset",x.vl,y.vl,1);
 const e=D.erikois.find(t=>t[0]==a), f=D.erikois.find(t=>t[0]==b);
 if(e&&f) $("vert").innerHTML+=rivi("Ylivoima-% (90 pv)",e[1],f[1])+rivi("Alivoima-% (90 pv)",e[2],f[2]);
 h2h(a,b);
 $("vertlisa").innerHTML=[a,b].map(j=>"<details><summary>"+esc(j)+": "+(D.k[j]?"laukojat, maalivahdit ja kokoonpano":"laukojat ja maalivahdit")+"</summary>"+
  lohko(j+": top 5 laukojat",laukojat(j))+
  lohko(j+": maalivahdit",[["Maalivahti","Ott","Torj-%","PM/ott","Viim. 5"],
   ...D.mv.filter(m=>m[1]==j).sort((p,q)=>q[2]-p[2]).map(m=>[m[0],m[2],m[4],m[5],m[7]])])+kokoonpanoHtml(j)+"</details>"
 ).join("");
}
const tulevat=D.tulevat.filter(o=>D.j[o[1]]&&D.j[o[2]]);
let suosikit=[];
try{suosikit=JSON.parse(localStorage.getItem("nhl-suosikit"))||[];}catch(e){}
const oma=o=>suosikit.includes(o[1])||suosikit.includes(o[2]);
const aika=t=>new Date(t).toLocaleString("fi-FI",{weekday:"short",day:"numeric",month:"numeric",hour:"2-digit",minute:"2-digit"});
function piirraOttelut(){
tulevat.sort((p,q)=>oma(q)-oma(p)||p[0].localeCompare(q[0]));
$("suosikit").innerHTML=nimet.map(n=>'<button data-suosikki="'+esc(n)+'" aria-pressed="'+suosikit.includes(n)+'">'+logo(n)+"</button>").join("");
$("ottelu").innerHTML=tulevat.length
 ?tulevat.map((o,i)=>'<option value="'+i+'">'+esc(aika(o[0])+"  "+o[1]+" - "+o[2]+(o[3]?" (käynnissä)":"")+(o[4]?", "+o[1]+" toinen ilta peräkkäin":"")+(o[5]?", "+o[2]+" toinen ilta peräkkäin":""))+"</option>").join("")
 :"<option>Ei tulevia otteluita, valitse joukkueet alta</option>";
$("ottelu").value="0";
$("kortit").innerHTML=tulevat.slice(0,12).map((o,i)=>'<button class="kortti" data-ottelu="'+i+'" aria-pressed="'+(i==0)+'"><div class="tulos luku">'+logo(o[1])+"<span>"+(oma(o)?"⭐ ":"")+"vs</span>"+logo(o[2])+"</div><p>"+esc(o[1]+" - "+o[2]+", "+(o[3]?"käynnissä":aika(o[0])))+(o[4]?"<br>"+esc(o[1])+" toinen ilta peräkkäin":"")+(o[5]?"<br>"+esc(o[2])+" toinen ilta peräkkäin":"")+"</p></button>").join("");
}
function valitseOttelu(){
 const o=tulevat[$("ottelu").value];
 if(o){$("a").value=o[1];$("b").value=o[2];}
 vertaa();
}
$("ottelu").onchange=valitseOttelu;
$("a").onchange=$("b").onchange=vertaa;
piirraOttelut();valitseOttelu();
document.addEventListener("click",e=>{
 const k=e.target.closest("[data-ottelu]"), f=e.target.closest("[data-suosikki]");
 if(k){$("ottelu").value=k.dataset.ottelu;valitseOttelu();for(const x of $("kortit").children) x.setAttribute("aria-pressed",x==k);}
 if(f){const j=f.dataset.suosikki;suosikit=suosikit.includes(j)?suosikit.filter(x=>x!=j):[...suosikit,j];
  try{localStorage.setItem("nhl-suosikit",JSON.stringify(suosikit));}catch(x){}
  piirraOttelut();valitseOttelu();}
});
taulu("joukkueet",[["Joukkue","Voitot","PM","Vast. lauk"],...[...nimet].sort((a,b)=>D.j[b].v-D.j[a].v).map(n=>[n,D.j[n].v+"/"+D.j[n].n,D.j[n].pm,D.j[n].vl])]);
taulu("vahdit",[["Maalivahti","Joukkue","Ott","V","Torj-%","PM/ott","NP"],...D.mv.filter(m=>m[2]>=5).map(m=>m.slice(0,7))]);
taulu("porssi",[["Pelaaja","Joukkue","O","M","S","P"],...D.porssi],5);
const liiga=(otsikko,lista)=>"<div>"+lohko(otsikko,[["Joukkue","O","V","H","JA","P"],...lista.map(t=>[t.j,t.gamesPlayed,t.wins,t.losses,t.otLosses,t.points])])+"</div>";
$("sarja").innerHTML=[...new Set(D.sarja.map(t=>t.conferenceName))].map(k=>liiga(k,D.sarja.filter(t=>t.conferenceName==k).sort((a,b)=>b.points-a.points||a.gamesPlayed-b.gamesPlayed))).join("")||"Sarjataulukkoa ei saatu haettua.";
function parhaat(id,e){
 const pros=t=>t[e+"GamesPlayed"]?t[e+"Points"]/(2*t[e+"GamesPlayed"]):0;
 taulu(id,[["Joukkue","O","V","H","JA","P","P-%"],...[...D.sarja].sort((a,b)=>pros(b)-pros(a)).map(t=>[t.j,t[e+"GamesPlayed"],t[e+"Wins"],t[e+"Losses"],t[e+"OtLosses"],t[e+"Points"],(100*pros(t)).toFixed(1)])]);
}
parhaat("koti","home"); parhaat("vieras","road");
const pelaajakortti=p=>'<div class="pelaaja">'+kasvo(D.kuva[p[8]])+"<h3>"+esc(p[0])+" ("+esc(p[1])+"), jääaika "+p[9]+" min / ottelu</h3></div>"+'<div class="pylvaat">'+p[5].map(x=>"<div>"+x[2]+'<i style="height:'+x[2]/Math.max(1,...p[5].map(y=>y[2]))*75+'px"></i></div>').join("")+"</div><p>Laukaukset, uusin oikealla</p>"+lohko(p[0]+" ("+p[1]+"): "+p[2]+" ottelua, "+p[3]+" laukausta ja "+p[4]+" pistettä / ottelu",
    [["Päivä","Vastus","Lauk","M","S"],...[...p[5]].reverse().map(x=>[pv(x[0]),x[1],x[2],x[3],x[4]])]);
$("haku").oninput=()=>{
 const q=$("haku").value.trim().toLowerCase();
 if(q.length<2){$("tulos").innerHTML="";return;}
 const osumat=D.pel.filter(p=>p[0].toLowerCase().includes(q));
 $("tulos").innerHTML=!osumat.length?"<p>Ei osumia. Kokeile pelkkää sukunimeä.</p>"
  :osumat.slice(0,5).map(pelaajakortti).join("")
   +(osumat.length>5?"<p>Osumia on "+osumat.length+", tarkenna hakua.</p>":"");
};
function kuumat(id,ka,viisi){
 const lista=D.pel.filter(p=>p[2]>=10).map(p=>[p[0],p[1],p[ka],p[viisi],+(p[viisi]-p[ka]).toFixed(2)]).sort((a,b)=>b[4]-a[4]).slice(0,15);
 taulu(id,[["Pelaaja","Joukkue","Ka","Viim. 5","Ero"],...lista],3);
}
taulu("yvav",[["Joukkue","YV-%","AV-%"],...[...D.erikois].sort((a,b)=>b[1]-a[1])]);
kuumat("kuumalauk",3,6); kuumat("kuumapist",4,7);
document.addEventListener("click",e=>{
 const th=e.target.closest("th"); if(!th) return;
 const t=th.closest("table");
 const i=th.cellIndex, suunta=th.dataset.s=="-1"?1:-1;
 th.dataset.s=suunta;
 const luku=x=>/^\\d+\\.\\d+\\.\\d{4}$/.test(x)?Date.parse(x.split(".").reverse().join("-")):parseFloat(x);
 [...t.rows].slice(1).sort((a,b)=>{
  const x=a.cells[i].textContent,y=b.cells[i].textContent,p=luku(x),q=luku(y);
  return suunta*(isNaN(p)||isNaN(q)?x.localeCompare(y,"fi"):p-q);
 }).forEach(r=>r.parentNode.appendChild(r));
});
$("yootsikko").textContent="Tulokset "+pv(D.yo.pvm);
const VARIT={ANA:"#f47a38",BOS:"#ffb81c",BUF:"#003087",CGY:"#c8102e",CAR:"#ce1126",CHI:"#cf0a2c",COL:"#6f263d",CBJ:"#002654",DAL:"#006847",DET:"#ce1126",EDM:"#ff4c00",FLA:"#c8102e",LAK:"#111111",MIN:"#154734",MTL:"#af1e2d",NSH:"#ffb81c",NJD:"#ce1126",NYI:"#00539b",NYR:"#0038a8",OTT:"#c52032",PHI:"#f74902",PIT:"#fcb514",SJS:"#006d75",SEA:"#001628",STL:"#002f87",TBL:"#002868",TOR:"#00205b",UTA:"#6cace4",VAN:"#00205b",VGK:"#b4975a",WSH:"#c8102e",WPG:"#041e42"};
const vari=j=>VARIT[j]||"#1857d6";
const klikattava=id=>D.pel.some(p=>p[8]==id)?' data-pelaaja="'+id+'"':"";
const tulosLogo=(j,havio)=>havio?logo(j).replace("<img ",'<img class="havio" '):logo(j);
$("yo").innerHTML=D.yo.pelit.map(g=>'<div class="kortti" style="--v1:'+vari(g[0])+";--v2:"+vari(g[1])+'"><div class="tulos luku">'+tulosLogo(g[0],g[2]<g[3])+"<span>"+g[2]+" - "+g[3]+"</span>"+tulosLogo(g[1],g[3]<g[2])+"</div>"+g[4].map(t=>'<div class="pelaaja"'+klikattava(t[0])+">"+kasvo(D.kuva[t[0]])+"<div><b>"+esc(t[1])+"</b><br>"+t[2]+"+"+t[3]+", "+t[4]+" laukausta</div></div>").join("")+"</div>").join("");
$("suomi").innerHTML=D.suomi.filter(f=>f[3]==D.yo.pvm).map(f=>'<div class="kortti"><div class="pelaaja"'+klikattava(f[0])+">"+kasvo(D.kuva[f[0]])+"<div><h3>"+esc(f[1])+"</h3>"+logo(f[2])+" vs "+esc(f[4])+"</div></div><p>"+esc(f[5])+"</p></div>").join("")||"<p>Ei suomalaisia viime yön peleissä.</p>";
document.addEventListener("click",e=>{
 const el=e.target.closest("[data-pelaaja]"); if(!el) return;
 const p=D.pel.find(x=>x[8]==el.dataset.pelaaja);
 $("haku").value=p[0]; $("tulos").innerHTML=pelaajakortti(p);
 location.hash="haku"; window.scrollTo(0,0);
});
const ajat=D.pel.filter(p=>p[2]>=10).map(p=>[p[0],p[1],p[9],p[10],+(p[10]-p[9]).toFixed(1)]).sort((a,b)=>b[4]-a[4]);
const aikaotsikko=["Pelaaja","Joukkue","Kausi","Viim. 5","Ero"];
taulu("aikaylos",[aikaotsikko,...ajat.slice(0,15)]); taulu("aikaalas",[aikaotsikko,...ajat.slice(-15).reverse()]);
const ryhmat={"Viime yö":["yo"],Ottelut:["ottelut"],Joukkueet:["sarja","kv","vire","yvav"],Pelaajat:["haku","kuumat","peliaika","porssi","mv"]};
const nimike={yo:"Viime yö",peliaika:"Peliaika",ottelut:"Ottelut",sarja:"Sarjataulukko",kv:"Koti ja vieras",vire:"Vire",yvav:"Yli- ja alivoima",haku:"Haku",kuumat:"Kuumat",porssi:"Pistepörssi",mv:"Maalivahdit"};
function nappi(k,teksti,valittu){return '<button data-o="'+k+'" aria-pressed="'+valittu+'">'+teksti+"</button>";}
function nayta(){
 const h=location.hash.slice(1), valittu=nimike[h]?h:"yo";
 const ryhma=Object.keys(ryhmat).find(r=>ryhmat[r].includes(valittu));
 $("paa").innerHTML=Object.keys(ryhmat).map(r=>nappi(ryhmat[r][0],r,r==ryhma)).join("");
 $("ala").innerHTML=ryhmat[ryhma].length>1?ryhmat[ryhma].map(o=>nappi(o,nimike[o],o==valittu)).join(""):"";
 for(const o in nimike) $("s-"+o).hidden=o!=valittu;
}
document.addEventListener("click",e=>{const n=e.target.closest("[data-o]"); if(n) location.hash=n.dataset.o;});
window.onhashchange=nayta; nayta();
function merkki(u){return u?'<img loading="lazy" alt="" src="'+esc(u).replace(/"/g,"&quot;")+'">':"";}
const ottelukortti=g=>'<div class="kortti">'+[[g[1],g[2],g[3],+g[3]<+g[6]],[g[4],g[5],g[6],+g[6]<+g[3]]].map(([n,l,p,h])=>'<div class="pelaaja" style="justify-content:space-between"><span>'+merkki(l)+(h?esc(n):"<b>"+esc(n)+"</b>")+'</span><b class="luku">'+esc(p)+"</b></div>").join("")+(g[7]||[]).map(x=>'<div style="font-size:14px">'+esc(x)+"</div>").join("")+"<p>"+esc(aika(g[0]))+"</p></div>";
const tbl=(o,h,rivit)=>'<div><h3>'+o+'</h3><div class="vieri"><table><tr>'+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+rivit.map(r=>"<tr>"+r.map(x=>"<td>"+esc(x)+"</td>").join("")+"</tr>").join("")+"</table></div></div>";
function lisatilastot(l){
 let h="";
 if(l.pelaajat) h+='<div class="rinnan">'+["Pistepörssi","Levypallopörssi","Syöttöpörssi"].map((o,i)=>tbl(o,["Pelaaja","Joukkue","O","P","LP","S"],l.pelaajat[i])).join("")+"</div>";
 if(l.joukkueet&&l.joukkueet.length) h+=tbl("Joukkueiden tilastot (vire: uusin oikealla)",["Joukkue","O","Vire","Tehdyt","Päästetyt","Kotona","Vieraissa",...(l.koris?[]:["Nollapelit"])],l.joukkueet);
 return h;
}
function liigaHtml(l){
 const otsikot=l.koris?["Joukkue","V","H","V-%"]:["Joukkue","O","V","T","H","ME","P"];
 const kortit=(o,lista)=>"<h3>"+o+"</h3>"+(lista.length?'<div class="kortit">'+lista.map(g=>ottelukortti(o=="Tulokset"?g:[g[0],g[1],g[2],"",g[4],g[5],""])).join("")+"</div>":"<p>Ei otteluita lähipäivinä.</p>");
 return "<h2>"+esc(l.nimi)+"</h2>"+kortit("Tulokset",l.tulokset)+kortit("Tulevat ottelut",l.tulevat)
  +(l.porssi&&l.porssi.length?'<h3>Maalipörssi</h3><div class="vieri"><table><tr><th>Pelaaja</th><th>Joukkue</th><th>Maalit</th></tr>'+l.porssi.map(r=>"<tr><td>"+esc(r[0])+"</td><td>"+esc(r[1])+"</td><td>"+r[2]+"</td></tr>").join("")+"</table></div>":"")
  +lisatilastot(l)
  +'<div class="rinnan">'+l.taulukot.map(([nimi,rivit])=>"<div><h3>"+esc(nimi)+'</h3><div class="vieri"><table><tr>'+otsikot.map(o=>"<th>"+o+"</th>").join("")+"</tr>"
  +rivit.map(r=>"<tr><td>"+merkki(r[1])+esc(r[0])+"</td>"+r[3].map(x=>"<td>"+x+"</td>").join("")+"</tr>").join("")+"</table></div></div>").join("")+"</div>";
}
let valittuLiiga=0;
function naytaLiiga(){
 $("liigat").innerHTML=["NHL",...D.liigat.map(l=>l.nimi)].map((n,i)=>'<button data-liiga="'+i+'" aria-pressed="'+(i==valittuLiiga)+'">'+esc(n)+"</button>").join("");
 $("nhl").hidden=valittuLiiga!=0; $("muu").hidden=valittuLiiga==0;
 $("muu").innerHTML=valittuLiiga?liigaHtml(D.liigat[valittuLiiga-1]):"";
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-liiga]"); if(b){valittuLiiga=+b.dataset.liiga; naytaLiiga();}});
naytaLiiga();
</script></body></html>"""

if __name__ == "__main__":
    main()
