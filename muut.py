"""NBA ja jalkapallo (ESPN) sekä Liiga (liiga.fi)."""
import json
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

from yhteiset import CTX, talletettu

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
    tehdyt, lokit = defaultdict(int), defaultdict(list)
    for t in ottelut:
        o = t["competitions"][0]
        joukkueet = {c["team"].get("id"): c["team"]["displayName"] for c in o["competitors"]}
        for nimi, jid, aika in maalit(o):
            tehdyt[(nimi, joukkueet.get(jid, ""))] += 1
            vastus = next((v for k, v in joukkueet.items() if k != jid), "")
            lokit[nimi].append([t["date"][:10], vastus, aika])
    karki = sorted(([n, j, m] for (n, j), m in tehdyt.items()), key=lambda r: -r[2])[:20]
    return karki, {r[0]: lokit[r[0]][-10:] for r in karki}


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
    lokit = defaultdict(list)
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
                    luvut = [int(a["stats"][paikka]) for paikka in paikat]
                    for k, luku in enumerate(luvut, 1):
                        r[k] += luku
                    vastus = next((c["team"]["displayName"] for c in t["competitions"][0]["competitors"]
                                   if c["team"]["displayName"] != joukkue["team"]["displayName"]), "")
                    lokit[a["athlete"]["displayName"]].append([t["date"][:10], vastus] + luvut)
        except Exception:
            epaonnistui += 1
    print(f"  NBA-pelaajatilastot: {len(summat)} pelaajaa, {epaonnistui} ottelua epäonnistui")
    vahintaan = max((r[0] for r in summat.values()), default=0) // 2
    rivit = [[n, j, r[0]] + [round(x / r[0], 1) for x in r[1:]]
             for (n, j), r in summat.items() if r[0] >= vahintaan]
    karjet = [sorted(rivit, key=lambda x: x[k], reverse=True)[:20] for k in (3, 4, 5)]
    return karjet, {r[0]: lokit[r[0]][-10:] for k in karjet for r in k}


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
                    peli += [c["team"]["displayName"],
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
                liiga["pelaajat"], liiga["lokit"] = nba_porssit(kausi)
            else:
                liiga["porssi"], liiga["lokit"] = maaliporssi(kausi)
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
    try:
        liigat.append(sm_liiga())
    except Exception as e:
        print(f"Liiga: haku epäonnistui ({e})")
    return liigat


def sm_liiga():
    """Koko runkosarja yhdellä haulla. Sarjataulukko lasketaan otteluista."""
    kausi = date.today().year + (date.today().month >= 7)
    req = urllib.request.Request(
        f"https://liiga.fi/api/v2/games?tournament=runkosarja&season={kausi}",
        headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        ottelut = sorted(json.load(r), key=lambda o: o["start"])
    liiga = {"nimi": "Liiga", "koris": False, "kiekko": True, "tulokset": [], "tulevat": []}
    taulu = defaultdict(lambda: [0] * 6)  # ottelut, V, JV, JH, H, pisteet
    tehdyt, lokit, pelatut = defaultdict(int), defaultdict(list), []
    for o in ottelut:
        k, v = o["homeTeam"], o["awayTeam"]
        nimet = (k["teamName"], v["teamName"])
        peli = [o["start"], nimet[0], "", k.get("goals", ""), nimet[1], "", v.get("goals", ""), []]
        if not o.get("ended"):
            liiga["tulevat"].append(peli)
            continue
        jatko = "REGULAR" not in o.get("finishedType", "REGULAR")
        for oma, toinen, nimi, vastus in ((k, v, *nimet), (v, k, *nimet[::-1])):
            rivi = taulu[nimi]
            voitto = oma["goals"] > toinen["goals"]
            rivi[0] += 1
            rivi[(2 if jatko else 1) if voitto else (3 if jatko else 4)] += 1
            rivi[5] += (2 if jatko else 3) if voitto else (1 if jatko else 0)
            for m in oma.get("goalEvents", []):
                p = m.get("scorerPlayer") or {}
                if p.get("lastName") and "VT0" not in m.get("goalTypes", []):
                    pelaaja = f"{p.get('firstName', '')} {p['lastName']}".strip().title()
                    tehdyt[(pelaaja, nimi)] += 1
                    peli[7].append(f"🏒 {pelaaja}")
                    lokit[pelaaja].append([o["start"][:10], vastus, ""])
        liiga["tulokset"].append(peli)
        pelatut.append({"competitions": [{"competitors": [
            {"homeAway": puoli, "score": t["goals"], "team": {"displayName": t["teamName"]}}
            for puoli, t in (("home", k), ("away", v))]}]})
    liiga["tulokset"] = liiga["tulokset"][::-1][:12]
    liiga["tulevat"] = liiga["tulevat"][:12]
    liiga["taulukot"] = [["Sarjataulukko", [[n, "", 0, r] for n, r in
                          sorted(taulu.items(), key=lambda x: -x[1][5])]]]
    liiga["joukkueet"] = joukkuetilastot(pelatut, False)
    liiga["porssi"] = sorted(([n, j, m] for (n, j), m in tehdyt.items()), key=lambda r: -r[2])[:20]
    liiga["lokit"] = {r[0]: lokit[r[0]][-10:] for r in liiga["porssi"]}
    print(f"Liiga: {len(pelatut)} pelattua ottelua, {len(taulu)} joukkuetta")
    return liiga
