import hashlib
import unicodedata
import urllib.parse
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


"""NBA ja jalkapallo (ESPN) sekä Liiga (liiga.fi)."""
import json
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta


LIIGAT = (("NBA", "basketball/nba"), ("Valioliiga", "soccer/eng.1"), ("La Liga", "soccer/esp.1"),
          ("Serie A", "soccer/ita.1"), ("Bundesliga", "soccer/ger.1"), ("Ligue 1", "soccer/fra.1"))


def espn(osoite):
    req = urllib.request.Request("https://site.api.espn.com/apis/" + osoite,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return json.load(r)


KUVAT = {}  # pelaajan nimi -> kuvan osoite (tyhjennetään sarjojen välillä)


def liigan_logo(polku):
    try:
        return espn(f"site/v2/sports/{polku}/scoreboard")["leagues"][0]["logos"][0]["href"]
    except Exception as e:
        print(f"{polku}: liigan logoa ei saatu ({e})")
        return ""


def maalit(ottelu):
    """Ottelun maalintekijät: (nimi, joukkueen id, minuutti). Omat maalit ja rankkarikisa pois."""
    for d in ottelu.get("details", []):
        pelaajat = d.get("athletesInvolved")
        if d.get("scoringPlay") and pelaajat and not d.get("ownGoal") and not d.get("shootout"):
            p = pelaajat[0]
            if p.get("id"):
                KUVAT[p["displayName"]] = p.get("headshot") or (
                    f"https://a.espncdn.com/i/headshots/soccer/players/full/{p['id']}.png")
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
               and t.get("season", {}).get("slug") != "preseason"
               # NBA Cupin finaali ei kuulu runkosarjan tilastoihin
               and not any(n.get("headline") == "NBA Cup Championship"
                           for n in t["competitions"][0].get("notes", []))]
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
                (int(c[oma]["score"]), int(c[toinen]["score"]), oma == "home",
                 bool(t.get("jatko") or (koris and t.get("status", {}).get("period", 0) > 4))))
    merkki = lambda p: "V" if p[0] > p[1] else "H" if p[0] < p[1] else "T"

    def saldo(lista):
        m = [merkki(p) for p in lista]
        return "-".join(str(m.count(x)) for x in ("VH" if koris else "VTH"))

    rivit = []
    for nimi, o in pelit.items():
        rivi = [nimi, len(o), "".join(merkki(p).lower() if p[3] else merkki(p) for p in o[-5:]),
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
    virheet_j, virheet_p = defaultdict(lambda: [0, 0]), defaultdict(int)
    epaonnistui = 0
    for t in ottelut:
        try:
            tiedot = talletettu(f"nba-{t['id']}", lambda: {"boxscore": espn(
                f"site/v2/sports/basketball/nba/summary?event={t['id']}")["boxscore"]}, t["date"][:10])
            for joukkue in tiedot["boxscore"]["players"]:
                ryhma = joukkue["statistics"][0]
                paikat = [ryhma["names"].index(x) for x in ("PTS", "REB", "AST")]
                jnimi = joukkue["team"]["displayName"]
                virheet_j[jnimi][0] += 1
                pf = ryhma["names"].index("PF") if "PF" in ryhma["names"] else None
                for a in ryhma["athletes"]:
                    if pf is not None and a.get("stats") and not a.get("didNotPlay"):
                        maara = int(a["stats"][pf])
                        virheet_j[jnimi][1] += maara
                        virheet_p[(a["athlete"]["displayName"], jnimi)] += maara
                    if a.get("didNotPlay") or not a.get("stats"):
                        continue
                    r = summat.setdefault((a["athlete"]["displayName"],
                                           joukkue["team"]["displayName"]), [0, 0, 0, 0])
                    r[0] += 1
                    kuva = (a["athlete"].get("headshot") or {}).get("href")
                    if kuva:
                        KUVAT[a["athlete"]["displayName"]] = kuva
                    luvut = [int(a["stats"][paikka]) for paikka in paikat]
                    for k, luku in enumerate(luvut, 1):
                        r[k] += luku
                    vastus = next((c["team"]["displayName"] for c in t["competitions"][0]["competitors"]
                                   if c["team"]["displayName"] != joukkue["team"]["displayName"]), "")
                    tilasto = dict(zip(ryhma["names"], a["stats"]))
                    lokit[a["athlete"]["displayName"]].append([t["date"][:10], vastus] + [
                        tilasto.get(k, "-") for k in ("MIN", "PTS", "REB", "AST", "STL", "BLK",
                                                      "TO", "FG", "3PT", "FT", "PF", "+/-")])
        except Exception:
            epaonnistui += 1
    print(f"  NBA-pelaajatilastot: {len(summat)} pelaajaa, {epaonnistui} ottelua epäonnistui")
    vahintaan = max((r[0] for r in summat.values()), default=0) // 2
    rivit = [[n, j, r[0]] + [round(x / r[0], 1) for x in r[1:]]
             for (n, j), r in summat.items() if r[0] >= vahintaan]
    karjet = [sorted(rivit, key=lambda x: x[k], reverse=True)[:20] for k in (3, 4, 5)]
    kuri = {"jh": ["Joukkue", "O", "Virheet"],
            "j": sorted([[n, o, round(v / o, 1)] for n, (o, v) in virheet_j.items() if o], key=lambda x: -x[2]),
            "ph": ["Pelaaja", "Joukkue", "O", "Virheet", "Virheet / ott"],
            "p": sorted([[r[0], r[1], r[2], virheet_p[(r[0], r[1])], round(virheet_p[(r[0], r[1])] / r[2], 1)]
                         for r in rivit], key=lambda x: (x[4], x[3]), reverse=True)[:40]}
    liigan_pj = {n: j for n, j in summat}
    return karjet, {n: o[-10:] for n, o in lokit.items()}, kuri, liigan_pj


def wikikuva(nimi, laji):
    """Pelaajan kuva Wikipediasta, vain jos artikkeli selvästi on oikean lajin pelaajasta."""
    osoite = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{nimi} {laji}",
        "gsrlimit": 3, "prop": "pageimages|description", "pithumbsize": 120})

    def haku():
        req = urllib.request.Request(osoite, headers={
            "User-Agent": "DataCorner/1.0 (https://github.com/Joujou777/NHL)"})
        with urllib.request.urlopen(req, timeout=20, context=CTX) as vastaus:
            sivut = json.load(vastaus).get("query", {}).get("pages", {}).values()
        ascii_ = lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
        for s in sorted(sivut, key=lambda s: s.get("index", 9)):
            kuvaus = s.get("description", "").lower()
            if ascii_(nimi.split()[-1]) in ascii_(s["title"]) and laji.split()[-1][:6] in kuvaus:
                return {"kuva": s.get("thumbnail", {}).get("source", "")}
        return {"kuva": ""}

    tunnus = "wiki-" + hashlib.md5(f"{nimi}|{laji}".encode()).hexdigest()
    return talletettu(tunnus, haku, "2000-01-01")["kuva"]


def lisaa_kuvat(liiga, laji):
    loydetyt = 0
    for rivi in liiga.get("porssi", []):
        try:
            kuva = wikikuva(rivi[0], laji)
            if kuva:
                liiga["kuvat"][rivi[0]] = kuva
                loydetyt += 1
        except Exception as e:
            print(f"{rivi[0]}: kuvan haku epäonnistui ({e})")
    print(f"{liiga['nimi']}: {loydetyt} pelaajakuvaa Wikipediasta")


def jalkapallolokit(polku, ottelut, porssi):
    """Pörssin pelaajien ottelukohtaiset tilastot ESPN:n otteluraporteista."""
    nimet, joukkueet = {x[0] for x in porssi}, {x[1] for x in porssi}
    avaimet = ("totalGoals", "goalAssists", "totalShots", "shotsOnTarget",
               "foulsCommitted", "yellowCards", "redCards")
    lokit, virheet = defaultdict(list), 0
    jsum = defaultdict(lambda: [0, 0, 0, 0])  # ottelut, rikkeet, keltaiset, punaiset
    psum = defaultdict(lambda: [0, 0, 0, 0])
    for t in ottelut:
        osapuolet = [c["team"]["displayName"] for c in t["competitions"][0]["competitors"]]
        try:
            tiedot = talletettu(f"futis-{t['id']}", lambda: {"rosters": espn(
                f"site/v2/sports/{polku}/summary?event={t['id']}").get("rosters", [])}, t["date"][:10])
            for j in tiedot["rosters"]:
                vastus = next((n for n in osapuolet if n != j["team"]["displayName"]), "")
                if j.get("roster"):
                    jsum[j["team"]["displayName"]][0] += 1
                for x in j.get("roster", []):
                    tilasto = {k.get("name"): int(k.get("value", 0)) for k in x.get("stats", [])}
                    pelasi = x.get("starter") or x.get("subbedIn")
                    kuka = x.get("athlete", {}).get("displayName")
                    for i, k in enumerate(("foulsCommitted", "yellowCards", "redCards"), 1):
                        jsum[j["team"]["displayName"]][i] += tilasto.get(k, 0)
                        if kuka and pelasi:
                            psum[(kuka, j["team"]["displayName"])][i] += tilasto.get(k, 0)
                    if kuka and pelasi:
                        psum[(kuka, j["team"]["displayName"])][0] += 1
                    nimi = x.get("athlete", {}).get("displayName")
                    if nimi and (x.get("starter") or x.get("subbedIn")):
                        a = {k.get("name"): k.get("value", 0) for k in x.get("stats", [])}
                        lokit[nimi].append([t["date"][:10], vastus, "kyllä" if x.get("starter") else "ei"]
                                           + [int(a.get(k, 0)) for k in avaimet])
        except Exception:
            virheet += 1
    print(f"  pelaajakortit: {len(lokit)} pelaajaa, {virheet} raporttia epäonnistui")
    kuri = {"jh": ["Joukkue", "O", "Rikk", "Kelt", "Pun", "Kortit"],
            "j": sorted([[n, o, round(f / o, 1), round(k / o, 2), round(pu / o, 2), round((k + pu) / o, 2)]
                         for n, (o, f, k, pu) in jsum.items() if o], key=lambda x: -x[5]),
            "ph": ["Pelaaja", "Joukkue", "O", "Rikk", "Kelt", "Pun"],
            "p": sorted([[n, j, *v] for (n, j), v in psum.items()],
                        key=lambda x: (x[4] + 2 * x[5], x[3]), reverse=True)[:40]}
    return dict(lokit), kuri, {n: j for n, j in psum}


TILASTOT = {
    "possessionPct": "Pallonhallinta %", "totalShots": "Laukaukset", "shotsOnTarget": "Laukaukset kohti",
    "wonCorners": "Kulmapotkut", "foulsCommitted": "Rikkeet", "offsides": "Paitsiot", "saves": "Torjunnat",
    "yellowCards": "Keltaiset kortit", "redCards": "Punaiset kortit",
    "fieldGoalPct": "Heitto-%", "threePointFieldGoalPct": "3 p -%", "freeThrowPct": "Vapaaheitto-%",
    "totalRebounds": "Levypallot", "assists": "Syötöt", "steals": "Riistot", "blocks": "Torjunnat",
    "turnovers": "Menetykset", "fouls": "Virheet"}


def pelin_tiedot(polku, ottelu_id, pvm):
    """Yhden ottelun joukkuetilastot ja pelaajat ESPN:n otteluraportista."""
    def haku():
        d = espn(f"site/v2/sports/{polku}/summary?event={ottelu_id}")
        return {"boxscore": d.get("boxscore", {}), "rosters": d.get("rosters", []),
                "header": d.get("header", {})}
    d = talletettu(f"peli-{ottelu_id}", haku, pvm)
    puolet = {c["id"]: c["homeAway"] for c in d["header"]["competitions"][0]["competitors"]}
    joukkueet = d["boxscore"].get("teams", [])
    arvot = {puolet.get(t["team"]["id"], ""): {x["name"]: x.get("displayValue", "") for x in t.get("statistics", [])}
             for t in joukkueet}
    koti, vieras = arvot.get("home", {}), arvot.get("away", {})
    tiedot = {"j": [[n, koti[k], vieras.get(k, "")] for k, n in TILASTOT.items() if k in koti], "t": []}
    for ryhma in d["boxscore"].get("players", []):
        t = ryhma["statistics"][0]
        paikat = [t["names"].index(k) for k in ("MIN", "PTS", "REB", "AST") if k in t["names"]]
        rivit = [[a["athlete"]["displayName"]] + [a["stats"][i] for i in paikat]
                 for a in t["athletes"] if a.get("stats") and not a.get("didNotPlay")]
        tiedot["t"].append([ryhma["team"]["displayName"], ["Pelaaja", "Min", "P", "LP", "S"], rivit])
    for ryhma in d["rosters"]:
        rivit = []
        for x in ryhma.get("roster", []):
            if x.get("starter") or x.get("subbedIn"):
                a = {k.get("name"): int(k.get("value", 0)) for k in x.get("stats", [])}
                rivit.append([x["athlete"]["displayName"], "avaus" if x.get("starter") else "vaihto"]
                             + [a.get(k, 0) for k in ("totalGoals", "goalAssists", "totalShots", "yellowCards")])
        if rivit:
            tiedot["t"].append([ryhma["team"]["displayName"],
                                ["Pelaaja", "Rooli", "Maalit", "Syötöt", "Lauk.", "Kelt."], rivit])
    return tiedot


def espn_rosterit(polku, idt):
    """Joukkueiden kokoonpanot. Tallennetaan viikoksi kerrallaan."""
    viikko, rosterit, virheet = "{}-{}".format(*date.today().isocalendar()[:2]), {}, 0
    for nimi, tid in idt.items():
        try:
            d = talletettu(f"roster-{polku.replace('/', '-')}-{tid}-{viikko}", lambda: {"a": espn(
                f"site/v2/sports/{polku}/teams/{tid}/roster").get("athletes", [])}, "2000-01-01")
            lista = [p for x in d["a"] for p in x.get("items", [x])]
            rosterit[nimi] = [[p.get("jersey", ""), p.get("displayName", ""),
                               (p.get("position") or {}).get("abbreviation", ""), p.get("age", "-")]
                              for p in lista]
        except Exception:
            virheet += 1
    print(f"  kokoonpanot: {len(rosterit)} joukkuetta, {virheet} epäonnistui")
    return rosterit


# Sarjan määräämät pistevähennykset, joita ESPN ei huomioi. Koskee vain mainittua kautta.
PISTEVAHENNYKSET = {("Ligue 1", "Marseille", 2026): 1}


def viime_paivat(pelit, koris):
    """Kolmen viimeisimmän pelipäivän ottelut (uusin ensin), kuitenkin vähintään 12 viimeisintä
    (joukkuesivut näyttävät samasta listasta viime ottelut)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    def paiva(peli):
        t = datetime.fromisoformat(peli[0].replace("Z", "+00:00"))
        # NBA:n peli-ilta on Amerikan päivä, muissa Suomen päivä
        return (t - timedelta(hours=5)).date() if koris else t.astimezone(ZoneInfo("Europe/Helsinki")).date()
    uusimmat = sorted({paiva(g) for g in pelit}, reverse=True)[:3]
    return pelit[:max(12, sum(paiva(g) in uusimmat for g in pelit))]


def muut_liigat():
    """Tulokset, tulevat ottelut ja sarjataulukot ESPN:n avoimesta rajapinnasta."""
    liigat = []
    # 35 päivää taaksepäin, jotta talvitauon aikanakin näkyy viimeisin kierros
    alku, loppu = date.today() - timedelta(days=35), date.today() + timedelta(days=14)
    for nimi, polku in LIIGAT:
        KUVAT.clear()
        liiga = {"nimi": nimi, "koris": polku.startswith("basketball"),
                 "tulokset": [], "tulevat": [], "taulukot": [], "porssi": [], "polku": polku}
        tunnukset = {}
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
                puolet = []
                for puoli in ("home", "away"):
                    c = osapuolet[puoli]
                    puolet.append(list(pistemiehet({"competitors": [c]})) if liiga["koris"] else
                                  [f"{n} {aika}" for n, jid, aika in maalit(o)
                                   if jid == c["team"].get("id")])
                peli.append(puolet)
                tunnukset[id(peli)] = t["id"]
                kentta = o.get("venue", {}).get("fullName")
                if kentta:
                    liiga.setdefault("paikat", {})[peli[0] + "|" + peli[1]] = kentta
                if tila.get("completed"):
                    liiga["tulokset"].append(peli)
                elif tila.get("state") in ("pre", "in"):
                    liiga["tulevat"].append(peli)
            liiga["tulokset"] = viime_paivat(liiga["tulokset"][::-1], liiga["koris"])
            # etusivua varten kaikki lähipäivien ottelut (pelilista alla rajataan 12:een)
            liiga["paiva"] = [[g[0], g[1], g[2], g[4], g[5]] for g in liiga["tulevat"]
                              if g[0][:10] <= f"{date.today() + timedelta(days=2)}"]
            liiga["tulevat"] = liiga["tulevat"][:12]
            for peli in liiga["tulokset"]:
                try:
                    peli.append(pelin_tiedot(polku, tunnukset[id(peli)], peli[0][:10]))
                except Exception as e:
                    print(f"{nimi}: ottelun tilastojen haku epäonnistui ({e})")
        except Exception as e:
            print(f"{nimi}: otteluiden haku epäonnistui ({e})")
        liiga["logo"], liiga["logot"] = liigan_logo(polku), {}
        liiga["kentat"], liiga["varit"] = {}, {}
        try:
            kausi = kauden_ottelut(polku)
            for t in kausi:
                paikka = t["competitions"][0].get("venue", {})
                for c in t["competitions"][0]["competitors"]:
                    if c.get("homeAway") == "home" and paikka.get("fullName"):
                        liiga["kentat"][c["team"]["displayName"]] = ", ".join(
                            x for x in (paikka["fullName"], paikka.get("address", {}).get("city")) if x)
                    liiga["logot"][c["team"]["displayName"]] = c["team"].get("logo", "")
                    if c["team"].get("color"):
                        liiga["varit"][c["team"]["displayName"]] = "#" + c["team"]["color"]
            liiga["rosterit"] = espn_rosterit(polku, {
                c["team"]["displayName"]: c["team"]["id"] for t in kausi
                for c in t["competitions"][0]["competitors"] if c["team"].get("id")})
            liiga["joukkueet"] = joukkuetilastot(kausi, liiga["koris"])
            if liiga["koris"]:
                liiga["pelaajat"], liiga["lokit"], liiga["kuri"], liiga["pj"] = nba_porssit(kausi)
            else:
                liiga["porssi"], liiga["lokit"] = maaliporssi(kausi)
                liiga["lokit"], liiga["kuri"], liiga["pj"] = jalkapallolokit(polku, kausi, liiga["porssi"])
        except Exception as e:
            print(f"{nimi}: kauden tilastojen haku epäonnistui ({e})")
        try:
            for lohko in espn(f"v2/sports/{polku}/standings")["children"]:
                rivit, vyohykkeet = [], {}
                for r in lohko["standings"]["entries"]:
                    n = r.get("note") or {}
                    if n.get("rank") and n.get("description"):
                        vyohykkeet[n["rank"]] = n["description"]
                    a = {x.get("name"): x.get("value", 0) for x in r["stats"]}
                    logot = r["team"].get("logos") or [{}]
                    luvut = ([int(a.get("wins", 0)), int(a.get("losses", 0)),
                              round(100 * a.get("winPercent", 0), 1)] if liiga["koris"] else
                             [int(a.get(k, 0)) for k in ("gamesPlayed", "wins", "ties", "losses",
                                                        "pointDifferential", "points")])
                    rivit.append([r["team"]["displayName"], logot[0].get("href", ""),
                                  a.get("rank") or 999, luvut])
                vahennetty = False
                kausi_alkoi = date.today().year - (date.today().month < 7)
                for r in rivit:
                    pisteet = PISTEVAHENNYKSET.get((nimi, r[0], kausi_alkoi))
                    # vähennetään vain, jos lähteen pisteet ovat yhä 3*voitot + tasapelit
                    if pisteet and r[3][5] == 3 * r[3][1] + r[3][2]:
                        r[3][5] -= pisteet
                        vahennetty = True
                if vahennetty:
                    rivit.sort(key=lambda r: (-r[3][5], -r[3][4]))
                    for sija, r in enumerate(rivit, 1):
                        r[2] = sija
                if liiga["koris"]:
                    rivit.sort(key=lambda r: r[3][2], reverse=True)
                else:
                    rivit.sort(key=lambda r: r[2])
                # jatko- ja putoamispaikat: jalkapallossa lähteen mukaan, NBA:ssa sijat 1-6 ja 7-10
                for sija, r in enumerate(rivit, 1):
                    r.append(("Pudotuspelit" if sija <= 6 else "Play-in" if sija <= 10 else "")
                             if liiga["koris"] else vyohykkeet.get(sija, ""))
                liiga["taulukot"].append([lohko.get("name", nimi), rivit])
        except Exception as e:
            print(f"{nimi}: sarjataulukon haku epäonnistui ({e})")
        print(f"{nimi}: {len(liiga['tulokset'])} tulosta, {len(liiga['tulevat'])} tulevaa, "
              f"{sum(len(t[1]) for t in liiga['taulukot'])} joukkuetta")
        liiga["kuvat"] = dict(KUVAT)
        if not liiga["koris"]:
            liiga["kuvat"] = {}
        liigat.append(liiga)
    try:
        liigat.append(sm_liiga())
    except Exception as e:
        print(f"Liiga: haku epäonnistui ({e})")
    return liigat


def liigan_jaahyt(ottelut, kausi):
    """Jäähyt ovat vain ottelukohtaisissa raporteissa, joten ne haetaan ottelu kerrallaan."""
    def hae_raportti(tunnus):
        req = urllib.request.Request(f"https://liiga.fi/api/v2/games/{kausi}/{tunnus}",
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
            d = json.load(r)
        tulos = {"joukkueet": [], "nimet": {}}
        for puoli in ("homeTeam", "awayTeam"):
            t = d["game"][puoli]
            tulos["joukkueet"].append([t["teamName"], [[e.get("playerId"), e.get("penaltyMinutes") or 0]
                                                      for e in t["penaltyEvents"]]])
            for p in d.get(puoli + "Players", []):
                tulos["nimet"][str(p.get("id"))] = f"{p.get('firstName', '')} {p.get('lastName', '')}".strip().title()
        return tulos

    joukkueet = defaultdict(lambda: [0, 0])
    pelaajat = defaultdict(lambda: [0, 0])
    virheet = 0
    for o in ottelut:
        if not o.get("ended"):
            continue
        try:
            r = talletettu(f"liiga-{kausi}-{o['id']}", lambda: hae_raportti(o["id"]), o["start"][:10])
        except Exception:
            virheet += 1
            continue
        for joukkue, jaahyt in r["joukkueet"]:
            joukkueet[joukkue][0] += 1
            for pid, minuutit in jaahyt:
                joukkueet[joukkue][1] += minuutit
                nimi = r["nimet"].get(str(pid))
                if nimi:
                    pelaajat[(nimi, joukkue)][0] += 1
                    pelaajat[(nimi, joukkue)][1] += minuutit
    print(f"Liiga: jäähyt {len(joukkueet)} joukkueelta, {virheet} raporttia epäonnistui")
    if not joukkueet:
        return None
    return {"jh": ["Joukkue", "O", "Jäähymin. / ott"],
            "j": sorted([[n, o, round(v / o, 1)] for n, (o, v) in joukkueet.items()], key=lambda x: -x[2]),
            "ph": ["Pelaaja", "Joukkue", "Jäähyt", "Minuutit"],
            "p": sorted([[n, j, k, m] for (n, j), (k, m) in pelaajat.items()],
                        key=lambda x: (-x[3], -x[2]))[:20]}


def sm_liiga():
    """Koko runkosarja yhdellä haulla. Sarjataulukko lasketaan otteluista."""
    kausi = date.today().year + (date.today().month >= 7)
    req = urllib.request.Request(
        f"https://liiga.fi/api/v2/games?tournament=runkosarja&season={kausi}",
        headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        ottelut = sorted(json.load(r), key=lambda o: o["start"])
    liiga = {"nimi": "Liiga", "koris": False, "kiekko": True, "tulokset": [], "tulevat": [],
             "logo": "https://liiga.fi/favicon.ico"}
    taulu = defaultdict(lambda: [0] * 6)  # ottelut, V, JV, JH, H, pisteet
    tehdyt, lokit, pelatut = defaultdict(int), defaultdict(list), []
    syotot = defaultdict(int)
    for o in ottelut:
        k, v = o["homeTeam"], o["awayTeam"]
        nimet = (k["teamName"], v["teamName"])
        peli = [o["start"], nimet[0], "", k.get("goals", ""), nimet[1], "", v.get("goals", ""), [[], []]]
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
                # RL0 = epäonnistunut rangaistuslaukaus, VL = voittolaukaus: eivät ole pelaajan maaleja
                if p.get("lastName") and not {"VT0", "RL0", "VL"} & set(m.get("goalTypes", [])):
                    pelaaja = f"{p.get('firstName', '')} {p['lastName']}".strip().title()
                    tehdyt[(pelaaja, nimi)] += 1
                    peli[7][0 if oma is k else 1].append(pelaaja)
                    lokit[pelaaja].append([o["start"][:10], vastus, ""])
                    for a in m.get("assistantPlayers") or []:
                        if a.get("lastName"):
                            syotot[(f"{a.get('firstName', '')} {a['lastName']}".strip().title(), nimi)] += 1
        maalit_ = []
        for puoli, t in ((nimet[0], k), (nimet[1], v)):
            for m in t.get("goalEvents", []):
                pl = m.get("scorerPlayer") or {}
                if pl.get("lastName") and "RL0" not in m.get("goalTypes", []):
                    aika_ = int(m.get("gameTime", 0))
                    maalit_.append([aika_, f"{aika_ // 60}:{aika_ % 60:02d}", puoli,
                                    f"{pl.get('firstName', '')} {pl['lastName']}".title()
                                    + (" (voittolaukaus)" if "VL" in m.get("goalTypes", []) else "")])
        yleiso = [["Yleisö", o["spectators"], ""]] if o.get("spectators") else []
        peli.append({"j": [["Maalit", k.get("goals", 0), v.get("goals", 0)]] + yleiso,
                     "t": [["Maalit", ["Aika", "Joukkue", "Tekijä"], [x[1:] for x in sorted(maalit_)]]]})
        liiga["tulokset"].append(peli)
        pelatut.append({"jatko": jatko, "competitions": [{"competitors": [
            {"homeAway": puoli, "score": t["goals"], "team": {"displayName": t["teamName"]}}
            for puoli, t in (("home", k), ("away", v))]}]})
    liiga["tulokset"] = viime_paivat(liiga["tulokset"][::-1], False)
    liiga["tulevat"] = liiga["tulevat"][:12]
    jaahyt = liigan_jaahyt(ottelut, kausi)
    if jaahyt:
        liiga["kuri"] = jaahyt
    else:
        print("Liiga: jäähytietoja ei löytynyt")
    liiga["taulukot"] = [["Sarjataulukko", [[n, "", 0, r] for n, r in
                          sorted(taulu.items(),
                          key=lambda x: (-x[1][5], -x[1][5] / x[1][0]))]]]
    liiga["joukkueet"] = joukkuetilastot(pelatut, False)
    liiga["porssi"] = sorted(([n, j, m] for (n, j), m in tehdyt.items()), key=lambda r: -r[2])[:20]
    # pistepörssi: pelaaja, joukkue, maalit, syötöt, pisteet (tasapisteissä maalit ratkaisevat)
    liiga["pisteet"] = sorted(([n, j, tehdyt.get((n, j), 0), syotot.get((n, j), 0),
                                tehdyt.get((n, j), 0) + syotot.get((n, j), 0)]
                               for n, j in set(tehdyt) | set(syotot)),
                              key=lambda r: (-r[4], -r[2], r[0]))[:20]
    liiga["lokit"] = {r[0]: lokit[r[0]][-10:] for r in liiga["porssi"] + liiga["pisteet"] if lokit.get(r[0])}
    liiga["logot"], liiga["kuvat"] = {}, {}
    for o in ottelut:
        for t in (o["homeTeam"], o["awayTeam"]):
            logot = t.get("logos") or {}
            logo = logot.get("darkBg") or logot.get("lightBg")
            if logo:
                liiga["logot"][t["teamName"]] = logo
    print(f"Liiga: {len(liiga['logot'])} logoa, {len(liiga['kuvat'])} pelaajakuvaa")
    print(f"Liiga: {len(pelatut)} pelattua ottelua, {len(taulu)} joukkuetta")
    return liiga


# ---------- NHL ja sivun rakentaminen ----------

import gzip
import json
import os
import shutil
import ssl
import subprocess
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta


API = "https://api-web.nhle.com/v1"
PAIVIA = 250  # varalla, jos kauden alkupäivää ei saada
MIN_PELIT = 10
KANSIO = os.path.dirname(os.path.abspath(__file__))
SIVUSTO = "DataCorner"   # sivuston nimi, vaihda tähän

def hae(polku):
    req = urllib.request.Request(API + polku, headers={"User-Agent": "nhl-tilastot"})
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return json.load(r)


def laukaukset_ottelusta(ottelu_id, pvm):
    """Laukaukset sijainteineen: [pelaajan id, x, y, maali]. Hyökkäys käännetään samaan suuntaan."""
    def haku():
        tulos = []
        for e in hae(f"/gamecenter/{ottelu_id}/play-by-play").get("plays", []):
            tyyppi, d = e.get("typeDescKey"), e.get("details", {})
            pid = d.get("shootingPlayerId") or d.get("scoringPlayerId")
            if (tyyppi in ("shot-on-goal", "goal") and pid and "xCoord" in d
                    and e.get("periodDescriptor", {}).get("periodType") != "SO"):
                suunta = -1 if d["xCoord"] < 0 else 1
                tulos.append([pid, d["xCoord"] * suunta, d.get("yCoord", 0) * suunta, int(tyyppi == "goal")])
        return {"l": tulos}
    return talletettu(f"pbp-{ottelu_id}", haku, pvm)["l"]


def nhl_raportti(koti, ottelu_id, pelaajat_, vieras):
    nimet = {"sog": "Laukaukset", "faceoffWinningPctg": "Aloitus-%", "powerPlay": "Ylivoimat",
             "pim": "Jäähyminuutit", "hits": "Taklaukset", "blockedShots": "Blokit",
             "giveaways": "Menetykset", "takeaways": "Riistot"}
    tiedot = {"j": [], "t": []}
    try:
        for t in hae(f"/gamecenter/{ottelu_id}/right-rail").get("teamGameStats", []):
            a, b = t.get("homeValue", ""), t.get("awayValue", "")
            if t.get("category") == "faceoffWinningPctg":
                a, b = round(100 * float(a), 1), round(100 * float(b), 1)
            if t.get("category") in nimet:
                tiedot["j"].append([nimet[t["category"]], a, b])
    except Exception as e:
        print(f"Ottelun {ottelu_id} joukkuetilastojen haku epäonnistui ({e})")
    for puoli, joukkue in (("homeTeam", koti), ("awayTeam", vieras)):
        d = pelaajat_[puoli]
        rivit = [[p["name"]["default"], p.get("goals", 0), p.get("assists", 0), p.get("sog", 0),
                  p.get("plusMinus", 0), p.get("toi", "")] for p in d["forwards"] + d["defense"]]
        rivit.sort(key=lambda x: (x[1] + x[2], x[1], x[3]), reverse=True)
        tiedot["t"].append([joukkue, ["Pelaaja", "M", "S", "Lauk.", "+/-", "Peliaika"], rivit])
        tiedot["t"].append([joukkue + ": maalivahdit", ["Maalivahti", "Torjunnat", "Peliaika"],
                            [[g["name"]["default"], f"{g.get('saves', 0)}/{g.get('shotsAgainst', 0)}", g.get("toi", "")]
                             for g in d.get("goalies", []) if g.get("toi", "00:00") != "00:00"]])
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


def tulevat_ottelut(kokoonpanot, pelipaivat, paikat):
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
            if peli.get("venue", {}).get("default"):
                paikat[f"{peli['startTimeUTC']}|{koti}"] = peli["venue"]["default"]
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
    kuvat, nimikuvat, suomalaiset, perus = {}, {}, {}, {}
    for j in joukkueet:
        try:
            lista = hae(f"/roster/{j}/current")
            for p in lista.get("forwards", []) + lista.get("defensemen", []) + lista.get("goalies", []):
                etu, suku = p["firstName"]["default"], p["lastName"]["default"]
                kuva = p.get("headshot", "")
                kuvat[p["id"]] = kuva
                ROSTERIT.setdefault(j, []).append([p.get("sweaterNumber", ""), f"{etu} {suku}",
                                                   p.get("positionCode", ""), ika(p.get("birthDate"))])
                perus[p["id"]] = [p.get("birthDate", ""), p.get("heightInCentimeters", ""),
                                  p.get("weightInKilograms", ""), p.get("positionCode", "")]
                for nimi in (f"{etu} {suku}", f"{etu[0]}. {suku}"):
                    # sama nimi kahdella pelaajalla: ei kuvaa, ettei näytetä väärää
                    nimikuvat[nimi] = kuva if nimikuvat.get(nimi, kuva) == kuva else ""
                if p.get("birthCountry") == "FIN":
                    suomalaiset[p["id"]] = (f"{etu} {suku}", j)
        except Exception as e:
            print(f"{j}: pelaajatietojen haku epäonnistui ({e})")
        time.sleep(0.2)
    return kuvat, nimikuvat, suomalaiset, perus


ROSTERIT = {}  # NHL-joukkue -> [numero, nimi, pelipaikka, ikä]


def ika(syntynyt):
    if not syntynyt:
        return "-"
    s, t = date.fromisoformat(syntynyt), date.today()
    return t.year - s.year - ((t.month, t.day) < (s.month, s.day))


def sarjataulukko():
    try:
        rivit = hae("/standings/now")["standings"]
    except Exception as e:
        print(f"Sarjataulukon haku epäonnistui ({e})")
        return []
    avaimet = ("conferenceName", "gamesPlayed", "wins", "losses", "otLosses", "points",
               "homeGamesPlayed", "homeWins", "homeLosses", "homeOtLosses", "homePoints",
               "roadGamesPlayed", "roadWins", "roadLosses", "roadOtLosses", "roadPoints")
    return [dict({k: t.get(k, 0) for k in avaimet}, j=t["teamAbbrev"]["default"],
                 villi=t.get("wildcardSequence"))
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


def kauden_paivat():
    """Montako päivää NHL-kauden alusta on kulunut, jotta yhtään ottelua ei jää pois."""
    try:
        alku = hae("/standings-season")["seasons"][-1]["standingsStart"]
        return max((date.today() - date.fromisoformat(alku)).days, 0)
    except Exception as e:
        print(f"Kauden alkupäivän haku epäonnistui ({e})")
        return PAIVIA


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
    kentat, paikat = {}, {}        # kotihallit ja ottelukohtaiset pelipaikat
    raportit = {}                  # (pvm, koti) -> (ottelun id, pelaajatilastot)
    jaahyt = defaultdict(int)      # joukkueen jäähyminuutit
    jatkot = []                    # jatkoajalla tai voittolaukauksilla ratkenneet: "pvm|koti"
    lisa = defaultdict(lambda: [0] * 9)  # +/-, jäähyt, taklaukset, blokit, riistot, menetykset, vaihdot, aloitus-%, pelit joissa aloituksia
    kartta = defaultdict(list)

    for i in range(kauden_paivat(), -1, -1):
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
                        if not sekunnit(p.get("toi", "0:00")):
                            continue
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
                    jaahyt[oma["abbrev"]] += sum(p.get("pim", 0) for k in ("forwards", "defense", "goalies")
                                                 for p in tiedot.get(k, []))
                    for p in tiedot["forwards"] + tiedot["defense"]:
                        x = lisa[p["playerId"]]
                        for i, k in enumerate(("plusMinus", "pim", "hits", "blockedShots",
                                               "takeaways", "giveaways", "shifts")):
                            x[i] += p.get(k, 0)
                        if p.get("faceoffWinningPctg", 0) > 0:
                            x[7] += p["faceoffWinningPctg"]
                            x[8] += 1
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
                if peli.get("venue", {}).get("default"):
                    kentat[koti["abbrev"]] = paikat[f"{pvm}|{koti['abbrev']}"] = peli["venue"]["default"]
                raportit[(pvm, koti["abbrev"])] = (peli["id"], box["playerByGameStats"],
                                                   vieras["abbrev"])
                if peli.get("gameOutcome", {}).get("lastPeriodType") in ("OT", "SO"):
                    jatkot.append(f"{pvm}|{koti['abbrev']}")
                try:
                    for pid, x, y, maali in laukaukset_ottelusta(peli["id"], pvm):
                        kartta[pid].append([x, y, maali])
                except Exception as e:
                    print(f"Ottelun {peli['id']} laukaisukartan haku epäonnistui ({e})")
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
            "mv": [], "tulevat": tulevat_ottelut(kokoonpanot, pelipaivat, paikat),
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
    data["jatkot"] = jatkot
    data["rosterit"] = ROSTERIT
    data["kentat"], data["paikat"] = kentat, paikat
    data["jaahyt"] = sorted([[j, len(o), round(jaahyt[j] / len(o), 1)] for j, o in joukkueet.items()],
                            key=lambda x: -x[2])
    kuvat, data["kuvat"], suomalaiset, data["perus"] = pelaajatiedot(joukkueet)
    data["lisa"] = dict(lisa)
    data["kartta"] = {pid: o[-80:] for pid, o in kartta.items()}
    data["kuva"] = kuvat
    # viimeisin pelipäivä: tulokset ja kunkin ottelun kolme tehokkainta
    viimeisin = max(t[0] for t in tulokset)
    data["liigat"] = lyhenna(muut_liigat())
    data["lyhyet"] = LYHYET  # selain lyhentää live-tulosten joukkuenimet samalla tavalla
    data["yo"] = {"pvm": viimeisin, "pelit": []}
    illat = sorted({t[0] for t in tulokset}, reverse=True)[:3]
    for pvm, koti, vieras, kg, vg in sorted(tulokset, key=lambda t: t[0], reverse=True):
        if pvm not in illat:
            continue
        tahdet = [[pid, pelaajat[pid][0], x[3], x[4], x[2]]
                  for pid, o in loki.items() for x in o
                  if x[0] == pvm and pelaajat[pid][1] in (koti, vieras) and x[1] in (koti, vieras)]
        tahdet.sort(key=lambda t: (t[2] + t[3], t[2], t[4]), reverse=True)
        data["yo"]["pelit"].append([koti, vieras, kg, vg, tahdet[:3], nhl_raportti(koti, *raportit[(pvm, koti)]), pvm])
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
    viat = tarkista_tiedot(data)
    if viat:
        raise SystemExit("Tiedot puutteellisia, vanha sivu säilyy:\n- " + "\n- ".join(viat))
    jaa_tiedostoihin(data)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(rakenna(js))
    tarkista_sivu("index.html")
    print(f"Valmis: {len(nahdyt)} ottelua")


POHJA = r"""<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__NIMI__</title><link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>__TYYLI__</style></head><body>
<div class="ylapalkki"><h1>__NIMI__</h1><div class="sivunapit"><button data-paneeli="tietoa" aria-expanded="false" aria-controls="tietoa" aria-label="Tietoa"><span aria-hidden="true">ⓘ</span><em>Tietoa</em></button><button data-paneeli="asetukset" aria-expanded="false" aria-controls="asetukset" aria-label="Asetukset"><span aria-hidden="true">⚙</span><em>Asetukset</em></button></div></div>
<section id="tietoa" class="sivupaneeli" hidden>
<h3>Mikä DataCorner on?</h3><p>Urheilutilastosivu: tulokset, tulevat ottelut, sarjataulukot ja pelaajatilastot yhdessä paikassa.</p>
<h3>Mistä tiedot tulevat?</h3><p>NHL:n avoimesta rajapinnasta, ESPN:stä ja liiga.fi-sivustolta. Sivu päivittyy automaattisesti useita kertoja päivässä, ja Tänään-sivun tulokset haetaan suoraan pelien aikana. Viimeisin päivitys: <b id="paivitetty"></b>.</p>
<h3>Näin käytät</h3><ul><li>Klikkaa Tänään-sivulla ottelua: tulevasta avautuu vertailu, käynnissä olevasta ja päättyneestä ottelun tiedot.</li><li>Avaa joukkueen sivu ja paina tähteä, niin sen ottelut näkyvät ylimpänä.</li><li>Puhelimella: pyyhkäise sarjan nimipalkkia vaihtaaksesi sarjaa, ja sen alapuolelta vaihtaaksesi välilehteä.</li><li>Kopioi linkki -painikkeella voit jakaa näkymän kaverille.</li></ul>
<p class="vihje">DataCorner on harrastusprojekti, eikä se ole sarjojen tai seurojen virallinen palvelu.</p>
</section>
<section id="asetukset" class="sivupaneeli" hidden>
<h3>Teema</h3><div id="teemat"></div>
<h3>Aloitussivu</h3><select id="alkusivu" aria-label="Aloitussivu"></select>
<h3>Näytettävät sarjat</h3><div id="sarjavalinnat" class="valinnat"></div>
<h3>Suosikkijoukkueet</h3><div id="omatsuosikit" class="valinnat"></div>
<p class="vihje">Asetukset tallentuvat vain tälle laitteelle.</p>
</section>
<div class="liigat" id="liigat"></div>
<div class="banneri" id="banneri"></div>
<div id="seura"></div>
<div id="muu" hidden></div>
<div id="nhl">
<nav id="paa"></nav><nav id="ala"></nav>
<section id="s-yo"><div id="yoavattu"></div><div id="yo"></div><h2>Suomalaiset</h2><div id="suomi"></div></section>
<section id="s-peliaika"><p>Keskimääräinen jääaika minuutteina: viimeiset 5 peliä verrattuna kauteen (väh. 10 peliä).</p><div class="rinnan"><div><h2>Rooli kasvaa</h2><div class="vieri"><table id="aikaylos"></table></div></div><div><h2>Rooli pienenee</h2><div class="vieri"><table id="aikaalas"></table></div></div></div></section>
<section id="s-ottelut">
<div id="nhlselite"></div><div id="kortit" class="kortit"></div>
</section>
<section id="s-vertailu">
<select id="ottelu"></select>
<select id="a" aria-label="Kotijoukkue"></select> <select id="b" aria-label="Vierasjoukkue"></select>
<div id="vert"></div>
<div id="h2h"></div>
<div id="vertlisa" class="rinnan"></div>
</section>
<section id="s-vire"><p>Viimeiset 10 peliä.</p><div class="vieri"><table id="joukkueet"></table></div></section>
<section id="s-mv"><p>Vähintään 5 ottelua pelanneet.</p><div class="vieri"><table id="vahdit"></table></div></section>
<section id="s-porssi"><div id="porssi"></div></section>
<section id="s-suosikit"><p>Valittujen joukkueiden ottelut näytetään ensimmäisinä.</p><div id="suosikit" class="valitsin"></div></section>
<section id="s-sarja"><p class="vihje">Pudotuspeleihin pääsee kummankin divisioonan kolme parasta ja lisäksi kaksi villiä korttia konferenssia kohti. Siksi merkityt joukkueet eivät aina ole peräkkäin.</p><div id="sarja" class="rinnan"></div></section>
<section id="s-kv"><div class="rinnan"><div><h2>Parhaat kotijoukkueet</h2><div class="vieri"><table id="koti"></table></div></div><div><h2>Parhaat vierasjoukkueet</h2><div class="vieri"><table id="vieras"></table></div></div></div></section>
<section id="s-yvav"><div class="vieri"><table id="yvav"></table></div></section>
<section id="s-jaahyt"><div class="rinnan"><div><h3>Joukkueet</h3><div class="vieri"><table id="jjaahyt"></table></div></div><div><h3>Pelaajat</h3><div class="vieri"><table id="pjaahyt"></table></div></div></div></section>
<section id="s-haku"><input id="haku" type="search" placeholder="Kirjoita sukunimi" aria-label="Pelaajan nimi"><div id="tulos"></div></section>
<section id="s-kuumat"><p>Pelaajat, jotka ovat viime aikoina ylittäneet oman tasonsa. Viim. 5 = keskiarvo viidessä viime pelissä, Ka = keskiarvo kauden alusta, Ero = näiden erotus. Mukana vähintään 10 peliä pelanneet.</p><div class="rinnan"><div><h2>Laukaukset</h2><div class="vieri"><table id="kuumalauk"></table></div></div><div><h2>Pisteet</h2><div class="vieri"><table id="kuumapist"></table></div></div></div></section>
</div>
<script>
const D=__DATA__;
__SKRIPTI__</script></body></html>
"""

TYYLI = r""".sulje-seura{cursor:pointer}td[data-joukkue],#nhl td{cursor:pointer}
.avattava{cursor:pointer}.sulje-peli{float:right;background:none;border:1px solid var(--viiva);border-radius:6px;padding:8px 14px}
.raportti{margin-bottom:24px}
.merkki{width:30px;height:30px;border-radius:4px;background:#fff;color:#0b0d10;display:inline-flex;align-items:center;justify-content:center;font-weight:700}
.sulje{background:none;border:1px solid var(--viiva);border-radius:6px;padding:8px 14px;margin-bottom:16px}
.vire .j{background:#f59e0b;color:#0b0d10;box-shadow:inset 0 -5px 0 #16a34a}.vire .jh{box-shadow:inset 0 -5px 0 #dc2626}td .vire{margin:0;justify-content:flex-end}
.tauko{background:var(--kortti);border:1px solid var(--viiva);border-radius:10px;padding:10px 12px;margin:10px 0;font-size:14px}
.lyhenteet{margin:-12px 0 18px;font-size:11px;line-height:1.6;color:var(--himmea)}
.paiva{margin:10px 0}.paiva>summary{display:flex;justify-content:space-between;align-items:center;gap:10px;list-style:none;cursor:pointer;padding:13px 16px;border:1px solid var(--viiva);border-radius:12px;background:var(--kortti)}
.paiva>summary::-webkit-details-marker{display:none}.paiva>summary b{font-size:16px}.paiva>summary small{color:var(--himmea);font-size:13px}.paiva>summary small::after{content:" ▾"}.paiva[open]>summary small::after{content:" ▴"}
.paiva[open]>summary{margin-bottom:10px;border-color:transparent;background:none;border-left:3px solid var(--a);border-radius:0;padding:3px 10px}
.duo .puoli b{white-space:nowrap}
.selite{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;font-size:12px;color:var(--himmea);margin:0 0 12px}.selite .vire{margin:0}.selite .pari{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.vs{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);gap:10px;align-items:center}
.vs-puoli{display:flex;align-items:center;gap:12px;min-width:0;text-align:left}.vs-puoli.oikea{flex-direction:row-reverse;text-align:right}
.vs-logo{position:relative;flex:none;width:72px;height:72px;background:#fff;border-radius:10px;display:flex;align-items:center;justify-content:center}
.vs-logo img{width:52px;height:52px;margin:0}.vs-logo span{position:absolute;bottom:0;left:0;background:#e8eaed;color:#0b0d10;font-size:12px;font-weight:600;padding:1px 6px;border-radius:0 6px 0 10px}
.oikea .vs-logo span{left:auto;right:0;border-radius:6px 0 10px 0}
.vs-puoli b{font-size:16px}.vs-puoli small{display:block;font-size:12px;color:var(--himmea)}.vire{display:flex;gap:4px;margin-top:6px}.oikea .vire{justify-content:flex-end}
.vire i{width:22px;height:22px;border-radius:4px;font:600 12px/22px Barlow,sans-serif;text-align:center;color:#fff}
.vire .v{background:#16a34a}.vire .t{background:#f59e0b}.vire .h{background:#dc2626}
.vs-keski{font-weight:700;background:var(--viiva);border-radius:6px;padding:8px 10px}.vs-aika{text-align:center;margin:10px 0 0;font-size:13px}
#kortit,.kortit.vs-lista{grid-template-columns:repeat(auto-fill,minmax(min(100%,540px),1fr))}
.vs-lista .kortti{cursor:pointer}
@media(max-width:600px){.vs{gap:6px}.vs-puoli,.vs-puoli.oikea{flex-direction:column;text-align:center}.oikea .vire{justify-content:center}.vs-logo{width:56px;height:56px}.vs-logo img{width:40px;height:40px}.vire i{width:18px;height:18px;line-height:18px;font-size:10px}.vire{gap:2px}}
.laatat{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:8px;margin:10px 0}
.laatat div{background:var(--kortti);border:1px solid var(--viiva);border-radius:6px;padding:10px}.laatat b{display:block;font-size:24px}
.laatat span{color:var(--himmea);font-size:11px;text-transform:uppercase;letter-spacing:.8px}
.kaukalo{width:100%;max-width:560px;background:var(--kortti);border-radius:6px;padding:8px}#nhl td:first-child{cursor:pointer}
.peli{display:grid;grid-template-columns:1fr auto 1fr;gap:6px 10px;align-items:center;text-align:center}
.puoli img{display:block;width:40px;height:40px;margin:0 auto 6px}.puoli b{font-weight:600;font-size:14px}.puoli.hav{opacity:.55}
.lukema{font-size:30px;white-space:nowrap}
.peli ul{list-style:none;margin:6px 0 0;padding:8px 0 0;border-top:1px solid var(--viiva);align-self:start;font-size:13px;color:var(--himmea)}
.peli ul:first-of-type{text-align:left}.peli ul:last-of-type{text-align:right}
.av,.kasvo{width:44px!important;height:44px!important;object-position:top}
:root{color-scheme:dark;--bg:#0b0d10;--kortti:#13161b;--teksti:#e8eaed;--himmea:#8b939f;--viiva:#232830;--a:#3b82f6;--b:#e5484d}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1180px;padding:0 16px 48px;background:var(--bg);color:var(--teksti);font:15px/1.45 Barlow,system-ui,sans-serif}
h1,h2,h3,.luku{font-family:'Barlow Condensed',system-ui,sans-serif;font-weight:700}
h1{margin:0;padding:22px 0 14px;font-size:30px;letter-spacing:2px;text-transform:uppercase}
h2{font-size:22px;margin:22px 0 10px;text-transform:uppercase;letter-spacing:.5px}
h3{font-size:14px;margin:18px 0 8px;color:var(--himmea);text-transform:uppercase;letter-spacing:1px}
p{color:var(--himmea)}
button,select,input{font:inherit;color:inherit}button{cursor:pointer}
.liigat{display:flex;overflow-x:auto;border-block:1px solid var(--viiva)}
.liigat button{display:flex;align-items:center;gap:10px;white-space:nowrap;padding:14px 16px;background:none;border:0;border-bottom:3px solid transparent;color:var(--himmea);font-weight:600}
.liigat button[aria-pressed=true]{color:var(--teksti);border-color:var(--a);background:var(--kortti)}
.liigat img{width:30px;height:30px;background:#fff;border-radius:4px;padding:3px;margin:0}
nav,.valilehdet{position:sticky;top:0;z-index:5;display:flex;overflow-x:auto;background:var(--bg);border-bottom:1px solid var(--viiva);margin:12px 0}
nav:empty{display:none}
nav button,.valilehdet button{white-space:nowrap;background:none;border:0;border-bottom:2px solid transparent;padding:10px 14px;color:var(--himmea);font-size:13px;font-weight:600;text-transform:uppercase;letter-spacing:.8px}
nav button[aria-pressed=true],.valilehdet button[aria-pressed=true]{color:var(--teksti);border-color:var(--teksti)}
.vieri{overflow-x:auto;background:var(--kortti);border:1px solid var(--viiva);border-radius:6px;margin-bottom:18px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:14px}
td,th{padding:8px 10px;text-align:right;border-bottom:1px solid var(--viiva);white-space:nowrap}
th{cursor:pointer;color:var(--himmea);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:1px}
td:first-child,th:first-child{text-align:left}
tr:last-child td{border:0}tr:hover td{background:#ffffff08}
td i{display:block;height:2px;margin-left:auto;background:var(--a)}
img{width:24px;height:24px;object-fit:contain;vertical-align:middle;margin-right:8px}
.kasvo,.av{width:36px;height:36px;border-radius:4px;background:#222833;object-fit:cover;margin-right:10px;flex:none}
.av{display:inline-flex;align-items:center;justify-content:center;position:relative;overflow:hidden;vertical-align:middle;font-size:12px;font-weight:600;color:var(--himmea)}
.av img{position:absolute;inset:0;width:100%;height:100%;margin:0;object-fit:cover;background:#222833}
select,input{padding:9px 10px;background:var(--kortti);border:1px solid var(--viiva);border-radius:6px}
select{width:49%}#ottelu{display:none}input{width:100%;margin-bottom:12px}
#vert,.vertailu{background:var(--kortti);border:1px solid var(--viiva);border-radius:6px;padding:16px;margin:12px 0}
.parivaljakko{display:grid;grid-template-columns:1fr 1fr;gap:12px;text-align:center}.parivaljakko img{display:block;width:72px;height:72px;margin:0 auto 8px;padding:8px;box-sizing:border-box;object-fit:contain;background:#fff;border-radius:10px}.parivaljakko b{font-size:16px}
.paa{display:flex;justify-content:space-between;font-size:28px}.paa img{width:48px;height:48px}
.mitta{display:grid;grid-template-columns:52px 1fr 1fr 52px;gap:4px 3px;align-items:center;margin-top:12px}
.mitta span{grid-column:1/-1;text-align:center;color:var(--himmea);font-size:11px;text-transform:uppercase;letter-spacing:1px}
.mitta b{font-weight:400;font-size:17px}.mitta b:last-child{text-align:right}.mitta b.paras{font-weight:700}
.mitta u{display:flex;height:5px;background:var(--viiva)}.mitta u i{background:var(--a)}.mitta u:first-of-type{justify-content:flex-end}.mitta u+u i{background:var(--b)}
.pylvaat{display:flex;gap:4px;align-items:flex-end;height:110px;margin:8px 0}
.pylvaat div{flex:1;max-width:36px;text-align:center;font-size:12px}.pylvaat i{display:block;background:var(--a)}
summary{cursor:pointer;padding:10px 12px;background:var(--kortti);border:1px solid var(--viiva);border-radius:6px;margin-bottom:8px;font-size:13px;font-weight:600}
.rinnan{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,570px),1fr));gap:0 18px;align-items:start}.rinnan>*{min-width:0}
.kortit{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,290px),1fr));gap:10px;margin-bottom:18px}
.kortti{background:var(--kortti);border:1px solid var(--viiva);border-radius:6px;padding:12px;text-align:left}
button.kortti[aria-pressed=true],.kortti:hover{border-color:#4a5363}button.kortti[aria-pressed=true]{border-color:var(--a)}
.tulos{display:flex;justify-content:space-between;align-items:center;font-size:30px}
.tulos img{width:44px;height:44px;margin:0}.tulos img.havio{opacity:.35}
.pelaaja{display:flex;align-items:center;margin-top:8px}.pelaaja h3{margin:0}
[data-pelaaja],[data-nimi]{cursor:pointer}[data-pelaaja]:hover{background:#ffffff0a}
#suosikit button,.valitsin button{background:none;border:1px solid var(--viiva);border-radius:4px;padding:5px 10px;margin:0 4px 4px 0}
#suosikit button[aria-pressed=true],.valitsin button[aria-pressed=true]{border-color:var(--a);background:#3b82f622}
#suosikit img{margin:0;width:30px;height:30px}
body::before{content:"";position:fixed;inset:0;z-index:-1;opacity:.07;background:var(--kentta) center 62%/min(1500px,150vw) no-repeat}
body[data-laji=jaa]{--kentta:url("data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A//www.w3.org/2000/svg%27%20viewBox%3D%270%200%20200%2085%27%20fill%3D%27none%27%20stroke%3D%27white%27%20stroke-width%3D%27.8%27%3E%3Crect%20x%3D%271%27%20y%3D%271%27%20width%3D%27198%27%20height%3D%2783%27%20rx%3D%2728%27/%3E%3Cpath%20d%3D%27M100%201V84%27%20stroke%3D%27%23e5484d%27%20stroke-width%3D%272%27/%3E%3Cpath%20d%3D%27M75%201V84M125%201V84%27%20stroke%3D%27%233b82f6%27%20stroke-width%3D%272%27/%3E%3Cpath%20d%3D%27M11%209V76M189%209V76%27%20stroke%3D%27%23e5484d%27/%3E%3Ccircle%20cx%3D%27100%27%20cy%3D%2742.5%27%20r%3D%2715%27/%3E%3Cg%20stroke%3D%27%23e5484d%27%3E%3Ccircle%20cx%3D%2731%27%20cy%3D%2720%27%20r%3D%2713%27/%3E%3Ccircle%20cx%3D%2731%27%20cy%3D%2765%27%20r%3D%2713%27/%3E%3Ccircle%20cx%3D%27169%27%20cy%3D%2720%27%20r%3D%2713%27/%3E%3Ccircle%20cx%3D%27169%27%20cy%3D%2765%27%20r%3D%2713%27/%3E%3C/g%3E%3C/svg%3E");--vari:#1d4ed8}
body[data-laji=kori]{--kentta:url("data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A//www.w3.org/2000/svg%27%20viewBox%3D%270%200%20188%20100%27%20fill%3D%27none%27%20stroke%3D%27white%27%20stroke-width%3D%27.8%27%3E%3Crect%20x%3D%271%27%20y%3D%271%27%20width%3D%27186%27%20height%3D%2798%27/%3E%3Cpath%20d%3D%27M94%201V99%27/%3E%3Ccircle%20cx%3D%2794%27%20cy%3D%2750%27%20r%3D%2712%27/%3E%3Cpath%20d%3D%27M1%2034H38V66H1M187%2034H150V66H187M1%206H28C78%2014%2078%2086%2028%2094H1M187%206H160C110%2014%20110%2086%20160%2094H187%27/%3E%3Ccircle%20cx%3D%2738%27%20cy%3D%2750%27%20r%3D%2712%27/%3E%3Ccircle%20cx%3D%27150%27%20cy%3D%2750%27%20r%3D%2712%27/%3E%3C/svg%3E");--vari:#c2560c}
body[data-laji=futis]{--kentta:url("data:image/svg+xml,%3Csvg%20xmlns%3D%27http%3A//www.w3.org/2000/svg%27%20viewBox%3D%270%200%20210%20136%27%20fill%3D%27none%27%20stroke%3D%27white%27%20stroke-width%3D%27.8%27%3E%3Crect%20x%3D%271%27%20y%3D%271%27%20width%3D%27208%27%20height%3D%27134%27/%3E%3Cpath%20d%3D%27M105%201V135%27/%3E%3Ccircle%20cx%3D%27105%27%20cy%3D%2768%27%20r%3D%2718%27/%3E%3Cpath%20d%3D%27M1%2028H33V108H1M209%2028H177V108H209M1%2050H11V86H1M209%2050H199V86H209M33%2053Q48%2068%2033%2083M177%2053Q162%2068%20177%2083%27/%3E%3C/svg%3E");--vari:#15803d}
.kortti{transition:border-color .2s,transform .2s,box-shadow .2s}.kortti:hover{transform:translateY(-2px);box-shadow:0 8px 24px #0008}
th{background:#181c23}h3{border-left:3px solid var(--vari,var(--a));padding-left:8px}
.liigat button[aria-pressed=true],nav button[aria-pressed=true],.valilehdet button[aria-pressed=true]{border-color:var(--vari,var(--a))}
nav,.valilehdet{flex-wrap:wrap;overflow:visible}
.pelaaja h3{border:0;padding:0;margin:0;color:var(--teksti);text-transform:none;letter-spacing:0;font-size:17px}
.tulos img.havio{opacity:.45}
@media(max-width:600px){nav,.valilehdet{position:static}}
@media(max-width:600px){
body{padding:0 8px 32px}
.vieri{padding:0;-webkit-overflow-scrolling:touch}
table{font-size:12px}
td,th{padding:7px 3px}
th{font-size:9px;letter-spacing:0}
td:first-child,th:first-child{padding-left:8px;position:sticky;left:0;background:var(--kortti);z-index:1}
th:first-child{background:#181c23}
td:last-child,th:last-child{padding-right:8px}
td img{width:18px;height:18px;margin-right:4px}
td .av,td .kasvo{width:28px!important;height:28px!important;margin-right:6px}
td i.kasvo{display:inline-block;vertical-align:middle}
td .av img{width:100%;height:100%}
td i{display:none}
td .vire{gap:2px}
td .vire i{display:block;width:15px;height:18px;line-height:18px;font-size:9px}
}
/* --- Pörssikisa ja liikkeet --- */
body[data-laji=jaa]{--laji:#3b82f6}body[data-laji=kori]{--laji:#f97316}body[data-laji=futis]{--laji:#22c55e}
.kisa{list-style:none;margin:6px 0 26px;padding:0;max-width:820px}
.kisa li{display:grid;grid-template-columns:22px 44px minmax(0,1fr) auto;column-gap:12px;align-items:center;padding:8px 0;border-bottom:1px solid var(--viiva)}
.kisa .sija{font:700 18px 'Barlow Condensed',system-ui,sans-serif;color:var(--himmea);text-align:right}
.kisa .nuppi{grid-row:span 1;width:44px;height:44px;border-radius:50%;background:#232830;box-shadow:0 0 0 2px var(--vari);overflow:hidden;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;position:relative}
.kisa .nuppi img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;margin:0;background:#232830}
.kisa .nuppi.seura{background:#fff;color:#0b0d10}.kisa .nuppi.seura img{inset:6px;width:32px;height:32px;object-fit:contain;background:#fff}
.kisa .kuka{min-width:0}.kisa .kuka b,.kisa .kuka small{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kisa .kuka b{display:block;font-size:15px}.kisa .kuka small{display:block;color:var(--himmea);font-size:12px}
.kisa .rata{display:flex;gap:2px;height:8px;margin-top:6px}
.kisa .rata i{height:100%;border-radius:2px;background:color-mix(in srgb,var(--vari) 80%,#fff);transform-origin:left;animation:kasva .9s cubic-bezier(.2,.8,.2,1) both;animation-delay:calc(var(--i)*70ms)}
.kisa .rata i+i{background:color-mix(in srgb,var(--vari) 45%,#3a414d)}
.kisa .luku{font-size:28px;min-width:52px;text-align:right}
.kisa li:first-child .nuppi{box-shadow:0 0 0 2px var(--vari),0 0 18px color-mix(in srgb,var(--vari) 70%,transparent)}
.kisa li:first-child .luku{font-size:38px}
.mitta u i{transform-origin:left;animation:kasva .7s ease-out both}
.kaukalo circle{animation:ilmesty .35s ease-out both;animation-delay:calc(var(--i)*18ms);transform-box:fill-box;transform-origin:center}
@keyframes kasva{from{transform:scaleX(0)}}
@keyframes ilmesty{from{opacity:0;transform:scale(3)}}
@media(prefers-reduced-motion:reduce){.kisa .rata i,.mitta u i,.kaukalo circle{animation:none}}
:is(#paa,.paa){margin-bottom:0;flex-wrap:nowrap}:is(#paa,.paa) button{font-size:13px;padding:12px 14px}@media(max-width:600px){:is(#paa,.paa) button{flex:1;padding:12px 2px;letter-spacing:.3px}}
:is(#ala,.ala){position:static;border:0;gap:6px;flex-wrap:wrap;overflow:visible;margin:10px 0 14px}:is(#ala,.ala)[hidden]{display:none}
:is(#ala,.ala) button{border:1px solid var(--viiva);border-radius:99px;padding:6px 12px;font-size:12px;text-transform:none;letter-spacing:0}
:is(#ala,.ala) button[aria-pressed=true]{background:var(--teksti);color:var(--bg);border-color:var(--teksti)}
/* --- Ottelukortit joukkueiden väreillä --- */
.kortti.duo{position:relative;overflow:hidden;padding:18px 14px 14px;border-radius:12px;background:linear-gradient(105deg,color-mix(in srgb,var(--v1) 34%,transparent),transparent 44%,transparent 56%,color-mix(in srgb,var(--v2) 34%,transparent)),var(--kortti)}
.kortti.duo::before{content:"";position:absolute;inset:0 0 auto;height:5px;background:linear-gradient(90deg,color-mix(in srgb,var(--v1) 85%,#fff) 50%,color-mix(in srgb,var(--v2) 85%,#fff) 50%)}
.duo>p:first-child{margin:0 0 10px;text-align:center;font-size:12px}
.duo .tulos{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:48px;line-height:1;margin:4px 0 14px}
.duo .tulos span{white-space:nowrap;animation:pompsahda .5s .15s cubic-bezier(.2,1.6,.4,1) both}
.duo .tulos img,.duo .puoli img{width:62px;height:62px;padding:8px;margin:0;border-radius:50%;background:#10131a;box-shadow:0 0 0 2px #ffffff26}
.duo .puoli img{display:block;margin:0 auto 8px;background:#fff}
.duo .tulos img.havio{opacity:.45}
.duo .lukema{font-size:44px;line-height:1;animation:pompsahda .5s .15s cubic-bezier(.2,1.6,.4,1) both}
.duo .tulos img:first-child,.duo .peli>.puoli:first-child img{animation:vasemmalta .45s ease-out both}
.duo .tulos img:last-child,.duo .peli>.puoli:nth-child(3) img{animation:oikealta .45s ease-out both}
.duo .vs-keski{font:700 22px 'Barlow Condensed',system-ui,sans-serif;background:var(--teksti);color:var(--bg);border-radius:50%;width:46px;height:46px;display:flex;align-items:center;justify-content:center;padding:0}
@keyframes pompsahda{from{opacity:0;transform:scale(.5)}}
@keyframes vasemmalta{from{opacity:0;transform:translateX(-24px)}}
@keyframes oikealta{from{opacity:0;transform:translateX(24px)}}
@media(prefers-reduced-motion:reduce){.duo *{animation:none!important}}
/* --- Teemat ja teemanappi --- */
.ylapalkki{display:flex;align-items:center;justify-content:space-between;gap:12px}
/* --- Sarjan nimi kapeassa nauhassa --- */
.banneri[hidden]{display:none!important}
.banneri{position:relative;overflow:hidden;display:flex;align-items:center;gap:12px;height:60px;margin:12px 0 4px;padding:0 14px;border-radius:10px;color:#fff;background:linear-gradient(90deg,var(--vari),color-mix(in srgb,var(--vari) 18%,#14161c))}
.banneri .tunnus{position:relative;flex:none;width:40px;height:40px}.banneri .tunnus img,.banneri .tunnus>b{display:flex;align-items:center;justify-content:center;width:40px;height:40px;margin:0;padding:3px;box-sizing:border-box;object-fit:contain;background:#fff;color:#0b0d10;border-radius:8px;font-size:20px}
.banneri .tunnus svg{position:absolute;left:-6px;top:-6px;width:52px;height:52px;fill:none;stroke:#fff;stroke-width:2.5;stroke-linecap:round}
.banneri h2{flex:1;display:flex;min-width:0;margin:0;font:800 32px/1 'Barlow Condensed',system-ui,sans-serif;text-transform:uppercase;letter-spacing:1px;color:#fff}.banneri h2 b{display:inline-block;font-weight:800;text-align:center}
.banneri>small{font-size:12px;line-height:1.5;text-align:right;color:#fffc}
.banneri.vaihtui h2 b{animation:laatta .36s linear both;animation-delay:calc(var(--i)*55ms + .1s)}
@keyframes laatta{0%{opacity:0;transform:scaleY(.1)}1%{opacity:1}34%{transform:scaleY(.1)}50%{transform:scaleY(1)}67%{transform:scaleY(.1)}100%{transform:none}}
.banneri.vaihtui .tunnus svg{animation:kulmat .6s .35s cubic-bezier(.2,.7,.3,1) both}.banneri.vaihtui .tunnus path{stroke-dasharray:28;animation:piirry .6s .35s ease-out both}
@keyframes kulmat{from{opacity:0;transform:scale(1.35)}}@keyframes piirry{from{stroke-dashoffset:28}}
@media(max-width:400px){.banneri{gap:10px;padding:0 12px}.banneri h2{font-size:28px;letter-spacing:.5px}.banneri>small{font-size:11px}}
@media(prefers-reduced-motion:reduce){.banneri.vaihtui h2 b,.banneri.vaihtui .tunnus svg,.banneri.vaihtui .tunnus path{animation:none}}

.sivunapit{display:flex;gap:8px}.sivunapit button{display:flex;align-items:center;gap:6px;background:var(--kortti);color:var(--teksti);border:1px solid var(--viiva);border-radius:99px;padding:8px 12px;font-size:13px;font-weight:600;cursor:pointer}
.sivunapit button[aria-expanded=true]{border-color:var(--teksti)}
.sivunapit em{font-style:normal}@media(max-width:600px){.sivunapit button{width:40px;height:40px;padding:0;justify-content:center;font-size:18px}.sivunapit em{display:none}}
.sivupaneeli{background:var(--kortti);border:1px solid var(--viiva);border-radius:10px;padding:4px 16px 12px;margin:0 0 14px;font-size:14px;line-height:1.5}.sivupaneeli[hidden]{display:none}.sivupaneeli h3{margin:14px 0 8px}.sivupaneeli ul{padding-left:18px;margin:0}
.valinnat{display:flex;flex-wrap:wrap;gap:8px}.valinnat button{white-space:nowrap;display:flex;align-items:center;gap:6px;border:1px solid var(--viiva);border-radius:99px;padding:7px 12px;background:none;color:var(--teksti);font-size:13px;cursor:pointer}
.valinnat button[aria-pressed=true]{border-color:var(--teksti);font-weight:600}.valinnat button[aria-pressed=false]{color:var(--himmea)}
body{touch-action:pan-y pinch-zoom;overflow-x:clip}
*{-webkit-tap-highlight-color:transparent}
#teemat i{width:14px;height:14px;border-radius:50%;box-shadow:0 0 0 1px #8888}
#teemat{display:flex;flex-wrap:wrap;gap:8px}
#teemat button{display:flex;align-items:center;gap:8px;background:var(--kortti);border:1px solid var(--viiva);border-radius:99px;padding:8px 12px;font-size:13px}
#teemat button[aria-pressed=true]{border-color:var(--teksti);font-weight:600}
:root[data-teema=jaa]{color-scheme:light;--bg:#eef3f8;--kortti:#ffffff;--teksti:#0f1b2d;--himmea:#55657d;--viiva:#d3deea;--a:#1d4ed8}
:root[data-teema=jaa] th,:root[data-teema=jaa] th:first-child{background:#e3ebf5}
:root[data-teema=jaa] .kisa .nuppi{background:#dbe4f0}:root[data-teema=jaa] .kisa .rata i+i{background:color-mix(in srgb,var(--vari) 45%,#cfd8e6)}
:root[data-teema=jaa] .duo .tulos img{background:#0f1b2d}:root[data-teema=jaa] .duo .puoli img{box-shadow:0 0 0 2px #0f1b2d26}
:root[data-teema=areena]{--bg:#0b1736;--kortti:#14244d;--teksti:#f3f6ff;--himmea:#a3b3da;--viiva:#27407a;--a:#ffc233}
:root[data-teema=areena] th,:root[data-teema=areena] th:first-child{background:#1a2d5e}
:root[data-teema=areena] .liigat button[aria-pressed=true],:root[data-teema=areena] nav button[aria-pressed=true],:root[data-teema=areena] .valilehdet button[aria-pressed=true]{border-color:#ffc233}
:root[data-teema=areena] :is(#ala,.ala) button[aria-pressed=true]{background:#ffc233;border-color:#ffc233;color:#0b1736}
:root[data-teema=areena] .kisa .nuppi{background:#27407a}
:root[data-teema=nurmi]{--bg:#0b261d;--kortti:#12372a;--teksti:#f1f8f3;--himmea:#9fc4b1;--viiva:#20503e;--a:#d6f249}
:root[data-teema=nurmi] th,:root[data-teema=nurmi] th:first-child{background:#174334}
:root[data-teema=nurmi] .liigat button[aria-pressed=true],:root[data-teema=nurmi] nav button[aria-pressed=true],:root[data-teema=nurmi] .valilehdet button[aria-pressed=true]{border-color:#d6f249}
:root[data-teema=nurmi] :is(#ala,.ala) button[aria-pressed=true]{background:#d6f249;border-color:#d6f249;color:#0b261d}
:root[data-teema=nurmi] .kisa .nuppi{background:#20503e}
/* --- Joukkuesivu --- */
body:has(#seura:not(:empty)) #muu,body:has(#seura:not(:empty)) #nhl{display:none}
#seura h4{margin:16px 0 8px;font:700 18px 'Barlow Condensed',system-ui,sans-serif}#seura h4 span{color:var(--himmea);font-size:14px;margin-left:4px}
.ryhma{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr));gap:8px}
.pelikortti{display:flex;align-items:center;gap:12px;padding:10px;background:var(--kortti);border:1px solid var(--viiva);border-radius:10px;min-width:0}
.pelikortti[data-nimi],.pelikortti[data-pelaaja]{cursor:pointer}.pelikortti[data-nimi]:hover,.pelikortti[data-pelaaja]:hover{border-color:var(--a)}
.pelikortti .numero{flex:none;width:48px;text-align:center;font:700 30px 'Barlow Condensed',system-ui,sans-serif;color:var(--laji,var(--a))}
.pelikortti .naama{flex:none;position:relative;width:48px;height:48px}
.pelikortti .naama img{width:48px;height:48px;margin:0;border-radius:50%;object-fit:cover;object-position:top;background:var(--viiva)}
.pelikortti .naama em{position:absolute;right:-6px;bottom:-4px;font:700 13px 'Barlow Condensed',system-ui,sans-serif;background:var(--teksti);color:var(--bg);border-radius:99px;padding:0 6px}
.pelikortti .tieto{min-width:0}.pelikortti b,.pelikortti small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.pelikortti small{color:var(--himmea);font-size:12px}
.pelit{list-style:none;margin:0 0 18px;padding:0;background:var(--kortti);border:1px solid var(--viiva);border-radius:10px}
.pelit li{display:grid;grid-template-columns:auto minmax(0,1fr) auto minmax(0,1fr) 20px;gap:4px 8px;align-items:center;padding:10px;font-size:13px}
.pelit li+li{border-top:1px solid var(--viiva)}.pelit time{grid-column:1/-1;color:var(--himmea);font-size:11px;text-align:center}
.pelit li span{display:flex;align-items:center;gap:6px;white-space:nowrap;overflow:hidden;grid-column:auto}.pelit .koti{justify-content:flex-end;grid-column:1/3}
.pelit span.oma{font-weight:700}.pelit img{width:20px;height:20px;margin:0}.pelit strong{font:700 20px 'Barlow Condensed',system-ui,sans-serif;min-width:44px;text-align:center}
.pelit i{width:20px;height:20px;border-radius:4px;font:700 11px/20px system-ui;font-style:normal;text-align:center;color:#fff}
.pelit i.v{background:#16a34a}.pelit i.h{background:#dc2626}.pelit i.t{background:#f59e0b}
/* --- Kapeat ruudut ja vaalean teeman kontrastit --- */
.peli{grid-template-columns:minmax(0,1fr) auto minmax(0,1fr)}.peli>*{min-width:0;overflow-wrap:anywhere}
@media(max-width:400px){.duo .tulos{font-size:38px;gap:4px}.duo .tulos img,.duo .puoli img{width:48px;height:48px;padding:6px}.duo .puoli img{width:54px;height:54px}}
/* isommat logot tuloskorteissa; häviäjä vain hieman haaleampi, voittajalla kirkas rengas */
.duo .tulos img,.duo .puoli img{width:78px;height:78px}
.duo .tulos img[src*="/nhl/svg/"],.duo .puoli img[src*="/nhl/svg/"]{padding:2px;object-fit:contain}
.duo .tulos img.havio{opacity:.8}.duo .tulos img:not(.havio){box-shadow:0 0 0 3px #ffffff80}
@media(max-width:400px){.duo .tulos img,.duo .puoli img{width:68px;height:68px}}
.pelit i.t,.vire .t{color:#1c1400}
.pelikortti b{white-space:normal;overflow:visible;line-height:1.25}
:root[data-teema] .kisa .nuppi.seura{background:#fff;color:#0b0d10}
:root[data-teema=jaa] body[data-laji=futis]{--laji:#15803d}:root[data-teema=jaa] body[data-laji=kori]{--laji:#c2410c}:root[data-teema=jaa] body[data-laji=jaa]{--laji:#1d4ed8}
:root[data-teema=jaa] .kasvo,:root[data-teema=jaa] .av,:root[data-teema=jaa] .av img{background:#dbe4f0}:root[data-teema=jaa] .av{color:#1e293b}
/* --- Tuloskortit: pistemiehet avautuvat painamalla --- */
#yo,#muu .kortit{align-items:start}
.laajeneva .avaa,.laajeneva .koko{display:block;margin:0 auto;background:none;border:1px solid var(--viiva);border-radius:99px;padding:7px 16px;color:var(--teksti);font-size:13px;font-weight:600;cursor:pointer}
.laajeneva .avaa::after{content:" ▾"}.laajeneva.auki .avaa::after{content:" ▴"}
.laajeneva .lisat{display:grid;grid-template-rows:0fr;visibility:hidden;transition:grid-template-rows .3s ease,visibility .3s}
.laajeneva .lisat>div{overflow:hidden;min-height:0}.laajeneva.auki .lisat{grid-template-rows:1fr;visibility:visible}
.laajeneva .koko{margin-top:14px}
@media(prefers-reduced-motion:reduce){.laajeneva .lisat{transition:none}}
/* --- Suomalaiset --- */
.suomilista{list-style:none;margin:0;padding:0;background:var(--kortti);border:1px solid var(--viiva);border-radius:10px;max-width:640px}
.suomilista li{display:flex;align-items:center;gap:10px;padding:8px 10px}.suomilista li+li{border-top:1px solid var(--viiva)}.suomilista li[data-pelaaja]{cursor:pointer}
.suomilista .kasvo{width:36px!important;height:36px!important;margin:0;border-radius:50%}
.suomilista .kuka{flex:1;min-width:0}.suomilista b,.suomilista small{display:block}.suomilista small{color:var(--himmea);font-size:12px;white-space:nowrap}
.suomilista .kuka small img{width:16px;height:16px;margin:0;vertical-align:middle}
.suomilista .saldo{text-align:right}.suomilista .saldo>b{font:700 20px 'Barlow Condensed',system-ui,sans-serif;color:var(--himmea)}.suomilista .saldo.pisteilla>b{color:var(--teksti)}
.loput{max-width:640px;margin-top:8px}.loput summary{cursor:pointer;padding:8px 0;font-size:13px;font-weight:600}
/* --- Tänään, vyöhykkeet, suosikkitähti --- */
.paaottelu{display:block;width:100%;position:relative;margin:0 0 12px;padding:16px 16px 14px;border:0;border-radius:16px;color:#fff;font:inherit;text-align:center;cursor:pointer;text-shadow:0 1px 4px #000a;background:linear-gradient(105deg,var(--v1),#11141b 44%,#11141b 56%,var(--v2))}
.paaottelu>small{display:block;font-size:13px;color:#ffffffd0}.paaottelu>small .pallo{margin-right:6px}
.paa-rivi{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:8px;margin:12px 0}
.paa-joukkue{display:flex;flex-direction:column;align-items:center;gap:8px;min-width:0}.paaottelu .paa-joukkue img{width:96px;height:96px;margin:0;padding:12px;box-sizing:border-box;border-radius:50%;background:#0b0d10cc;object-fit:contain}
.paa-joukkue b{font:800 32px/1 'Barlow Condensed',system-ui,sans-serif;max-width:100%}
.paa-keski strong{display:block;font:800 68px/1 'Barlow Condensed',system-ui,sans-serif;white-space:nowrap}.paa-keski em{display:block;margin-top:4px;font-style:normal;font-size:13px;color:#ffffffc0}
.paa-nappi{display:inline-block;border:1px solid #ffffff66;border-radius:99px;padding:8px 18px;font-size:13px;font-weight:600}
@media(max-width:600px){.paaottelu{padding:12px 8px}.paaottelu .paa-joukkue img{width:64px;height:64px;padding:8px}.paa-joukkue b{font-size:21px}.paa-keski strong{font-size:46px}.paa-keski em{font-size:11px}}
.nostot{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:10px;margin:0 0 14px;align-items:start}
.nosto{background:var(--kortti);border:1px solid var(--viiva);border-radius:12px;padding:10px 4px 4px}.nosto h3{margin:0 0 2px;padding:0 8px;font-size:13px;border:0}
.tanaan-sarjat{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:0 16px;align-items:start}
.tanaan{list-style:none;margin:0 0 16px;padding:0;background:var(--kortti);border:1px solid var(--viiva);border-radius:10px}
.tanaan li{display:grid;grid-template-columns:46px minmax(0,1fr) 12px minmax(0,1fr);gap:0 8px;align-items:center;padding:10px;font-size:14px;cursor:pointer}
.tanaan li+li{border-top:1px solid var(--viiva)}.tanaan time{font:700 17px 'Barlow Condensed',system-ui,sans-serif}.tanaan time small{display:block;font:600 10px system-ui;color:#ef4444}
.tanaan span{display:flex;align-items:center;gap:6px;white-space:nowrap;overflow:hidden}.tanaan .koti{justify-content:flex-end}.tanaan em{font-style:normal;text-align:center;color:var(--himmea)}
.tanaan img{width:22px;height:22px;margin:0;flex:none}.tanaan li>small{grid-column:2/-1;text-align:center;color:var(--himmea);font-size:11px}
.vihje{color:var(--himmea);font-size:13px}
.selitteet{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;color:var(--himmea);margin:8px 0}.selitteet span{display:flex;align-items:center;gap:6px}.selitteet i{width:10px;height:10px;border-radius:2px}
.tahti{background:none;border:1px solid var(--viiva);border-radius:99px;padding:6px 12px;color:var(--teksti);font-size:13px;font-weight:600;cursor:pointer}.tahti[aria-pressed=true]{border-color:#f59e0b;color:#f59e0b}
:root[data-teema=jaa] .tahti[aria-pressed=true]{color:#92400e}
/* --- Live-tulokset --- */
.tanaan li{grid-template-columns:46px minmax(0,1fr) minmax(34px,max-content) minmax(0,1fr)}@media(max-width:400px){.tanaan li{gap:0 5px;font-size:13px}.tanaan span{gap:4px}.tanaan img{width:18px;height:18px}}.tanaan em{font:700 17px 'Barlow Condensed',system-ui,sans-serif;white-space:nowrap}
.tanaan li.pre em{font-weight:400}.tanaan li.in{cursor:default}.tanaan li.in em{color:var(--teksti);font-size:20px}
.tanaan time.live{color:#ef4444}.tanaan li.post time{font-size:13px;color:var(--himmea)}.tanaan li.post time small{color:var(--himmea)}
.tanaan li.avattava,.tanaan li.in.avattava{cursor:pointer}.tanaan li.avattava time::after{content:" ▾";font-size:11px;color:var(--himmea)}.tanaan li.avattava.auki time::after{content:" ▴"}
.tanaan li.ottelutiedot{display:block;cursor:default;padding:4px 12px 14px}.ottelutiedot h4{margin:14px 0 6px;font:700 15px 'Barlow Condensed',system-ui,sans-serif;color:var(--himmea)}
.ottelutiedot .joukkueet-nimet{display:flex;justify-content:space-between;margin:6px 0 0;font:700 18px 'Barlow Condensed',system-ui,sans-serif}.ottelutiedot .erat{text-align:center;white-space:pre-wrap;color:var(--himmea);margin:2px 0}
.tapahtumat{list-style:none;margin:0;padding:0}.tanaan .tapahtumat li{display:flex;gap:8px;align-items:baseline;padding:5px 0;border:0;cursor:default}
.tanaan .tapahtumat li.v{flex-direction:row-reverse;text-align:right}.tapahtumat b{flex:none;min-width:52px;font-size:12px;color:var(--himmea)}
.tanaan .tapahtumat span{display:block;white-space:normal}.tapahtumat small{display:block;font-size:11px;color:var(--himmea)}
.tapahtumat i{display:inline-block;width:9px;height:12px;border-radius:2px;margin-right:5px}.tapahtumat i.maali{height:9px;border-radius:50%;background:var(--teksti)}.tapahtumat i.kortti-keltainen{background:#facc15}.tapahtumat i.kortti-punainen{background:#ef4444}
.ottelutilastot{width:100%;border-collapse:collapse;font-size:13px}.ottelutilastot td{width:52px;padding:4px 0;font-weight:700}.ottelutilastot td:last-child{text-align:right}.ottelutilastot th{text-align:center;font-weight:400;font-size:12px;text-transform:none;letter-spacing:0;background:none;color:var(--himmea);position:static;cursor:default}
.vertaa-nappi{display:block;margin:14px auto 0;padding:8px 16px;border:1px solid var(--viiva);border-radius:999px;background:none;color:var(--teksti);font:600 13px system-ui;cursor:pointer}
.tanaan img[src*="/nhl/svg/"]{width:37px;height:25px;margin:-2px -3px}@media(max-width:400px){.tanaan img[src*="/nhl/svg/"]{width:31px;height:21px;margin:-2px -2px}}
.pallo{display:inline-block;width:8px;height:8px;border-radius:50%;background:#ef4444;margin-right:8px;animation:syke 1.4s infinite}@keyframes syke{50%{opacity:.25}}
.paattyneet summary{cursor:pointer;padding:10px 0;font-weight:600;font-size:14px}
@media(prefers-reduced-motion:reduce){.pallo{animation:none}}
.kopioi{background:none;border:1px solid var(--viiva);border-radius:99px;padding:6px 12px;color:var(--himmea);font-size:12px;font-weight:600;cursor:pointer;margin:0 6px 6px 0}
"""

SKRIPTI = r"""// Jatko- ja putoamispaikat värillisenä reunana ja selitteenä
const VYOHYKKEET={"Pudotuspelit":["Pudotuspelit","#22c55e"],"Villi kortti":["Villi kortti","#38bdf8"],"Play-in":["Play-in-karsinta","#f59e0b"],
 "Champions League":["Mestarien liiga","#3b82f6"],"Champions League qualifying":["Mestarien liigan karsinta","#38bdf8"],"Europa League":["Eurooppa-liiga","#f59e0b"],
 "Conference League qualifying":["Konferenssiliigan karsinta","#a855f7"],"Relegation playoff":["Putoamiskarsinta","#fb923c"],"Relegation":["Putoaa","#ef4444"],"Relegated":["Putoaa","#ef4444"]};
function vyohykkeet(juuri,kartta){
 if(!juuri) return;
 const kaytetyt=new Map();
 for(const r of juuri.querySelectorAll("tr")){
  const td=r.cells[0], z=td&&td.tagName=="TD"&&VYOHYKKEET[kartta[td.textContent.trim()]];
  if(z){td.style.boxShadow="inset 4px 0 0 "+z[1]; kaytetyt.set(z[0],z[1]);}
 }
 if(kaytetyt.size) juuri.insertAdjacentHTML("beforeend",'<p class="selitteet">'+[...kaytetyt].map(([n,v])=>'<span><i style="background:'+v+'"></i>'+n+"</span>").join("")+"</p>");
}
const VARIT={ANA:"#f47a38",BOS:"#ffb81c",BUF:"#003087",CGY:"#c8102e",CAR:"#ce1126",CHI:"#cf0a2c",COL:"#6f263d",CBJ:"#002654",DAL:"#006847",DET:"#ce1126",EDM:"#ff4c00",FLA:"#c8102e",LAK:"#111111",MIN:"#154734",MTL:"#af1e2d",NSH:"#ffb81c",NJD:"#ce1126",NYI:"#00539b",NYR:"#0038a8",OTT:"#c52032",PHI:"#f74902",PIT:"#fcb514",SJS:"#006d75",SEA:"#001628",STL:"#002f87",TBL:"#002868",TOR:"#00205b",UTA:"#6cace4",VAN:"#00205b",VGK:"#b4975a",WSH:"#c8102e",WPG:"#041e42"};
const vari=j=>VARIT[j]||"#1857d6";
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const kasvo=u=>u?'<img class="kasvo" loading="lazy" alt="" src="'+esc(u).replace(/"/g,"&quot;")+'">':"";
const logo=j=>'<img loading="lazy" alt="'+esc(j)+'" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(j)+'_dark.svg">';
function ruudut(vire){
 return [...vire].map(m=>{
  const jatko=m=="v"||m=="h", M=m.toUpperCase();
  return '<i class="'+(jatko?"j j"+m:m=="V"?"v":m=="T"?"t":"h")+'" title="'+(jatko?(M=="V"?"Jatkoaikavoitto":"Jatkoaikatappio"):"")+'">'+M+"</i>";
 }).join("");
}
function selite(sarja){
 const osa=(m,t)=>'<span class="pari"><span class="vire">'+ruudut(m)+"</span>"+t+"</span>";
 const jalka=!["NBA","Liiga","NHL"].includes(sarja);
 return '<div class="selite">'+osa("V","voitto")+osa("H","tappio")+(jalka?osa("T","tasapeli"):osa("v","JA-voitto")+osa("h","JA-tappio"))+"<span>Uusin oikealla</span></div>";
}
document.addEventListener("click",e=>{if(e.target.closest(".sulje")) document.getElementById("lpelaaja").innerHTML="";});
function peliNakyma(koti,vieras,tulos,t){
 const rivi=([n,a,b])=>{const p=parseFloat(a)||0,q=parseFloat(b)||0,m=Math.max(p,q)||1;
  return '<div class="mitta"><span>'+esc(n)+"</span><b"+(p>q?' class="paras"':"")+">"+esc(a)+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+(q>p?' class="paras"':"")+">"+esc(b)+"</b></div>";};
 const taulukko=([o,h,r])=>"<div><h3>"+esc(o)+'</h3><div class="vieri"><table><tr>'+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+r.map(x=>"<tr>"+x.map(c=>"<td>"+esc(c)+"</td>").join("")+"</tr>").join("")+"</table></div></div>";
 return '<div class="raportti"><button class="sulje-peli">Sulje ottelu</button>'+KOPIOI+'<h2>'+esc(koti)+" "+esc(tulos)+" "+esc(vieras)+"</h2>"
  +(t.j.length?'<div class="vertailu">'+t.j.map(rivi).join("")+"</div>":"")+'<div class="rinnan">'+t.t.map(taulukko).join("")+"</div></div>";
}
let liigaTulos="";
const KOPIOI='<button class="kopioi">Kopioi linkki</button>';
function nhlRaportti(g){
 const k=document.getElementById("yoavattu");
 k.innerHTML=peliNakyma(g[0],g[1],g[2]+" - "+g[3],g[5]);
 k.firstElementChild.dataset.linkki="ottelu/"+g[0];
 k.scrollIntoView({behavior:"smooth"});
}
document.addEventListener("click",e=>{
 const k=e.target.closest("[data-tulos]"), n=e.target.closest("[data-nhlpeli]");
 if(e.target.closest(".sulje-peli")){liigaTulos=""; document.getElementById("yoavattu").innerHTML=""; naytaLiiga(); return;}
 if(k){liigaTulos=k.dataset.tulos; naytaLiiga(); window.scrollTo(0,0);}
 if(n){const g=D.yo.pelit[n.dataset.nhlpeli]; nhlRaportti(g);}
});
const tietotaulu=(o,h,r)=>r.length?"<div><h3>"+o+'</h3><div class="vieri"><table><tr>'+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+r.map(x=>"<tr>"+x.map(c=>"<td>"+esc(c)+"</td>").join("")+"</tr>").join("")+"</table></div></div>":"";
function avaaSeura(nimi,logo,kentta,laatta,ottelut,pelaajat,avain){
 const k=document.getElementById("seura");
 k.innerHTML='<div class="raportti" data-linkki="joukkue/'+encodeURIComponent(avain.split(":").pop())+'"><button class="sulje-peli sulje-seura">Sulje</button><div class="pelaaja">'+(logo?'<img alt="" style="width:64px;height:64px" src="'+esc(logo).replace(/"/g,"&quot;")+'">':"")+"<div><h2>"+esc(nimi)+"</h2><p>"+(kentta?"Kotikenttä: "+esc(kentta):"")+"</p>"+tahtiNappi(avain)+KOPIOI+"</div></div>"+laatat(laatta)+'<div class="rinnan">'+ottelut+"</div>"+pelaajat+"</div>";
 k.scrollIntoView({behavior:"smooth"});
}
// Joukkuesivu: kokoonpano pelipaikoittain pelaajakortteina, ottelut riveinä.
const PAIKAT={kiekko:[["Maalivahdit",p=>p=="G"],["Puolustajat",p=>p=="D"],["Hyökkääjät",p=>true]],
 futis:[["Maalivahdit",p=>p=="G"],["Puolustajat",p=>p=="D"],["Keskikenttä",p=>p=="M"],["Hyökkääjät",p=>p=="F"],["Muut",p=>true]],
 kori:[["Takamiehet",p=>p.endsWith("G")],["Laiturit",p=>p.endsWith("F")],["Sentterit",p=>p=="C"],["Muut",p=>true]]};
// tiedot(nimi) palauttaa {kuva, lisa, attr}
function kokoonpano(r,laji,tiedot){
 if(!(r||[]).length) return "";
 let jaljella=[...r].sort((a,b)=>(+a[0]||999)-(+b[0]||999)), h='<h3>Kokoonpano, kausi 2026–27</h3>';
 for(const [otsikko,kuuluu] of PAIKAT[laji]){
  const ryhma=jaljella.filter(p=>kuuluu(p[2]||"")); jaljella=jaljella.filter(p=>!ryhma.includes(p));
  if(!ryhma.length) continue;
  h+='<h4>'+otsikko+" <span>"+ryhma.length+'</span></h4><div class="ryhma">'+ryhma.map(([nro,nimi,paikka,ika])=>{
   const t=tiedot(nimi), ala=[ika>0?ika+" v":"",t.lisa||""].filter(x=>x).join(" · ");
   return '<div class="pelikortti"'+(t.attr||"")+">"+(t.kuva?'<span class="naama"><img loading="lazy" alt="" src="'+att(t.kuva)+'" onerror="this.parentNode.remove()"><em>'+esc(nro)+"</em></span>":'<span class="numero">'+esc(nro||"–")+"</span>")
    +'<span class="tieto"><b>'+esc(nimi)+"</b><small>"+esc(ala)+"</small></span></div>";}).join("")+"</div>";
 }
 return h;
}
// rivit: [aika, koti, kotilogo, tulos, vieras, vieraslogo]
function ottelulista(otsikko,rivit,oma){
 if(!rivit.length) return "";
 const logoKuva=u=>u?'<img loading="lazy" alt="" src="'+att(u)+'">':"";
 return "<div><h3>"+otsikko+'</h3><ul class="pelit">'+rivit.map(([aika_,koti,kl,tulos,vieras,vl])=>{
  let merkki_="";
  if(tulos){const [k,v]=tulos.split("-").map(Number), m=k==v?"t":(k>v)==(koti==oma)?"v":"h"; merkki_='<i class="'+m+'">'+m.toUpperCase()+"</i>";}
  return "<li><time>"+esc(aika_)+'</time><span class="koti'+(koti==oma?" oma":"")+'">'+esc(koti)+logoKuva(kl)+"</span><strong>"+esc(tulos||"–")+'</strong><span class="'+(vieras==oma?"oma":"")+'">'+logoKuva(vl)+esc(vieras)+"</span>"+(merkki_||"<i></i>")+"</li>";}).join("")+"</ul></div>";
}
function nhlSeura(j){
 const t=D.sarja.find(x=>x.j==j)||{}, v=D.j[j], e=D.erikois.find(x=>x[0]==j)||[], p=D.jaahyt.find(x=>x[0]==j)||[];
 const lg=n=>"https://assets.nhle.com/logos/nhl/svg/"+n+"_dark.svg";
 const tiedot=nimi=>{
  const lyhyt=nimi[0]+". "+nimi.slice(nimi.indexOf(" ")+1);
  const k=D.pel.find(x=>x[1]==j&&x[0]==lyhyt), m=D.mv.find(x=>x[1]==j&&x[0]==lyhyt);
  return {kuva:D.kuvat[nimi]||D.kuvat[lyhyt],lisa:m?m[2]+" ott · "+(+m[4]).toFixed(1)+" %":k?k[2]+" ott · "+Math.round(k[4]*k[2])+" p":"",attr:k?' data-pelaaja="'+k[8]+'"':""};
 };
 avaaSeura(j,lg(j),D.kentat[j],
  [["Pisteet",t.points],["V-H-JA",t.wins+"-"+t.losses+"-"+t.otLosses],["Koti",t.homeWins+"-"+t.homeLosses+"-"+t.homeOtLosses],["Vieras",t.roadWins+"-"+t.roadLosses+"-"+t.roadOtLosses],["Maalit / ott (10)",v.tm],["Päästetyt / ott",v.pm],["Laukaukset / ott",v.l],["Ylivoima-%",e[1]??"-"],["Alivoima-%",e[2]??"-"],["Jäähymin. / ott",p[2]??"-"]],
  ottelulista("Viime ottelut",D.tulokset.filter(x=>x[1]==j||x[2]==j).slice(-5).reverse().map(x=>[x[0].split("-").reverse().slice(0,2).map(Number).join(".")+".",x[1],lg(x[1]),x[3]+"-"+x[4],x[2],lg(x[2])]),j),
  kokoonpano(D.rosterit[j],"kiekko",tiedot),j);
}
function liigaSeura(l,n){
 const x=(l.joukkueet||[]).find(r=>r[0]==n)||[], k=((l.kuri||{}).j||[]).find(r=>r[0]==n), lg=m=>(l.logot||{})[m]||"";
 const tiedot=nimi=>{
  const loki=(l.lokit||{})[nimi];
  return {kuva:l.koris?pieni((l.kuvat||{})[nimi]):"",lisa:!l.koris&&loki&&(l.pj||{})[nimi]==n?loki.length+" ott":"",attr:loki?' data-nimi="'+att(nimi)+'"':""};
 };
 const pelit=(lista,pelattu)=>lista.filter(g=>g[1]==n||g[4]==n).map(g=>[aika(g[0]),g[1],lg(g[1])||g[2],pelattu?g[3]+"-"+g[6]:"",g[4],lg(g[4])||g[5]]);
 avaaSeura(n,lg(n),(l.kentat||{})[n],
  [["Ottelut",x[1]??"-"],["Tehdyt / ott",x[3]??"-"],["Päästetyt / ott",x[4]??"-"],["Kotisaldo",x[5]??"-"],["Vierassaldo",x[6]??"-"],...(x[7]!==undefined?[["Nollapelit",x[7]]]:[]),...(k?[[l.koris?"Virheet / ott":l.kiekko?"Jäähymin. / ott":"Kortit / ott",k[k.length-1]]]:[])],
  ottelulista("Viime ottelut",pelit(l.tulokset,true),n)+ottelulista("Tulevat ottelut",pelit(l.tulevat),n),
  kokoonpano((l.rosterit||{})[n],l.koris?"kori":l.kiekko?"kiekko":"futis",tiedot),l.nimi+":"+n);
}
// Kun joukkuesivulta avataan pelaaja, joukkuesivu suljetaan.
document.addEventListener("click",e=>{if(e.target.closest("#seura [data-pelaaja],#seura [data-nimi]")) setTimeout(()=>$("seura").innerHTML="",0);});
document.addEventListener("click",e=>{
 if(e.target.closest(".sulje-seura")){document.getElementById("seura").innerHTML="";return;}
 const l=e.target.closest("[data-joukkue]");
 if(l&&valittuLiiga>0){liigaSeura(D.liigat[valittuLiiga-1],l.dataset.joukkue);return;}
 const td=e.target.closest("#nhl td");
 if(td&&D.j[td.textContent.trim()]) nhlSeura(td.textContent.trim());
});
function vsKortti(koti,vieras,keski){
 const puoli=(t,oikea)=>'<div class="vs-puoli'+(oikea?" oikea":"")+'"><div class="vs-logo">'+(t.logo?'<img alt="" loading="lazy" src="'+esc(t.logo).replace(/"/g,"&quot;")+'">':"")+'</div><div><b>'+esc(t.nimi)+"</b>"+(t.sija?"<small>Sijalla "+t.sija+".</small>":"")+'<div class="vire">'
  +ruudut(t.vire)+"</div></div></div>";
 return '<div class="vs">'+puoli(koti)+'<div class="vs-keski">VS</div>'+puoli(vieras,true)+'</div><p class="vs-aika">'+esc(keski)+"</p>";
}
function nhlJoukkue(j){
 const pelit=D.tulokset.filter(t=>t[1]==j||t[2]==j).slice(-5);
 const sija=[...D.sarja].sort((a,b)=>b.points-a.points||a.gamesPlayed-b.gamesPlayed).findIndex(t=>t.j==j)+1;
 return {nimi:j,logo:"https://assets.nhle.com/logos/nhl/svg/"+encodeURIComponent(j)+"_light.svg",sija:sija,
  vire:pelit.map(t=>{const m=(t[1]==j?t[3]>t[4]:t[4]>t[3])?"V":"H";return D.jatkot.includes(t[0]+"|"+t[1])?m.toLowerCase():m;}).join("")};
}
const solu=c=>D.kuvat[c]?kasvo(D.kuvat[c])+esc(c):/^\p{Lu}\. /u.test(c)?'<i class="kasvo"></i>'+esc(c):D.j[c]?'<img alt="" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(c)+'_dark.svg">'+esc(c):esc(c===null?"-":c);
const rivitHtml=(rivit,s)=>{
 const max=s===undefined?0:Math.max(...rivit.slice(1).map(r=>+r[s]||0));
 return rivit.map((r,i)=>"<tr>"+r.map((c,k)=>(i?"<td>":"<th>")+solu(c)+(i&&k===s&&max>0?'<i style="width:'+Math.max(0,100*c/max)+'%"></i>':"")+(i?"</td>":"</th>")).join("")+"</tr>").join("");
};
const taulu=(id,rivit,s)=>$(id).innerHTML=rivitHtml(rivit,s);
const lohko=(otsikko,rivit)=>"<h3>"+esc(otsikko)+'</h3><div class="vieri"><table>'+rivitHtml(rivit)+"</table></div>";
const laukojat=j=>[["Pelaaja","Pelit","Lauk/ott"],...(D.top[j]||[])];
const nimet=Object.keys(D.j).sort();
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
  :"<p>Ei keskinäisiä pelejä tällä kaudella.</p>";
}
function vertaa(){
 const a=$("a").value,b=$("b").value,x=D.j[a],y=D.j[b];
 const rivi=(nimi,p,q,pieni)=>{
  const m=Math.max(p,q)||1, parempi=(x,y)=>x!=y&&(x>y)!=!!pieni?' class="paras"':"";
  return '<div class="mitta"><span>'+nimi+(pieni?" (pienempi parempi)":"")+"</span><b"+parempi(p,q)+">"+p+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+parempi(q,p)+">"+q+"</b></div>";
 };
 $("vert").innerHTML='<div class="paa luku"><div>'+solu(a)+"</div><div>"+solu(b)+"</div></div>"
  +rivi("Voitot (viim. 10)",x.v,y.v)+rivi("Maalit / ottelu",x.tm,y.tm)+rivi("Päästetyt / ottelu",x.pm,y.pm,1)
  +rivi("Laukaukset / ottelu",x.l,y.l)+rivi("Vastustajan laukaukset",x.vl,y.vl,1);
 const e=D.erikois.find(t=>t[0]==a), f=D.erikois.find(t=>t[0]==b);
 if(e&&f) $("vert").innerHTML+=rivi("Ylivoima-%",e[1],f[1])+rivi("Alivoima-%",e[2],f[2]);
 h2h(a,b);
 $("vertlisa").innerHTML=[a,b].map(j=>"<details open><summary>"+esc(j)+": "+(D.k[j]?"laukojat, maalivahdit ja kokoonpano":"laukojat ja maalivahdit")+"</summary>"+
  lohko(j+": 5 ahkerinta laukojaa",laukojat(j))+
  lohko(j+": maalivahdit",[["Maalivahti","Ott","Torj-%","PM/60 min","Viim. 5"],
   ...D.mv.filter(m=>m[1]==j).sort((p,q)=>q[2]-p[2]).map(m=>[m[0],m[2],m[4],m[5],m[7]])])+kokoonpanoHtml(j)+"</details>"
 ).join("");
 setTimeout(()=>selitaLyhenteet($("vertlisa")));
}
const tulevat=D.tulevat.filter(o=>D.j[o[1]]&&D.j[o[2]]);
let suosikit=[];
try{suosikit=JSON.parse(localStorage.getItem("nhl-suosikit"))||[];}catch(e){}
const oma=o=>suosikit.includes(o[1])||suosikit.includes(o[2]);
const aika=t=>new Date(t).toLocaleString("fi-FI",{weekday:"short",day:"numeric",month:"numeric",hour:"2-digit",minute:"2-digit"});
function piirraOttelut(){
tulevat.sort((p,q)=>oma(q)-oma(p)||p[0].localeCompare(q[0]));
$("suosikit").innerHTML=nimet.map(n=>'<button data-suosikki="'+esc(n)+'" aria-pressed="'+suosikit.includes(n)+'">'+logo(n)+esc(n)+"</button>").join("");
$("ottelu").innerHTML=tulevat.length
 ?tulevat.map((o,i)=>'<option value="'+i+'">'+esc(aika(o[0])+"  "+o[1]+" - "+o[2]+(o[3]?" (käynnissä)":"")+(o[4]?", "+o[1]+" toinen ilta peräkkäin":"")+(o[5]?", "+o[2]+" toinen ilta peräkkäin":""))+"</option>").join("")
 :"<option>Ei tulevia otteluita, valitse joukkueet alta</option>";
$("ottelu").value="0";
$("nhlselite").innerHTML=selite("NHL");
$("kortit").innerHTML=tulevat.slice(0,12).map((o,i)=>'<button class="kortti duo" style="--v1:'+vari(o[1])+";--v2:"+vari(o[2])+'" data-ottelu="'+i+'" aria-pressed="'+(i==0)+'">'
 +vsKortti(nhlJoukkue(o[1]),nhlJoukkue(o[2]),(oma(o)?"★ ":"")+(o[3]?"Käynnissä":aika(o[0]))+(D.paikat[o[0]+"|"+o[1]]?" · "+D.paikat[o[0]+"|"+o[1]]:"")+(o[4]?" · "+o[1]+" toinen ilta peräkkäin":"")+(o[5]?" · "+o[2]+" toinen ilta peräkkäin":"")+" · avaa vertailu")+"</button>").join("");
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
 if(k){$("ottelu").value=k.dataset.ottelu;valitseOttelu();for(const x of $("kortit").children) x.setAttribute("aria-pressed",x==k);location.hash="vertailu";window.scrollTo(0,0);}
 if(f){const j=f.dataset.suosikki;suosikit=suosikit.includes(j)?suosikit.filter(x=>x!=j):[...suosikit,j];
  try{localStorage.setItem("nhl-suosikit",JSON.stringify(suosikit));}catch(x){}
  piirraOttelut();valitseOttelu();}
});
taulu("joukkueet",[["Joukkue","Voitot","PM","Vast. lauk"],...[...nimet].sort((a,b)=>D.j[b].v-D.j[a].v).map(n=>[n,D.j[n].v+"/"+D.j[n].n,D.j[n].pm,D.j[n].vl])]);
taulu("vahdit",[["Maalivahti","Joukkue","Ott","V","Torj-%","PM/60 min","NP"],...D.mv.filter(m=>m[2]>=5).map(m=>m.slice(0,7))]);
const liiga=(otsikko,lista)=>"<div>"+lohko(otsikko,[["Joukkue","O","V","H","JA","P"],...lista.map(t=>[t.j,t.gamesPlayed,t.wins,t.losses,t.otLosses,t.points])])+"</div>";
$("sarja").innerHTML=[...new Set(D.sarja.map(t=>t.conferenceName))].map(k=>liiga({Eastern:"Itäinen konferenssi",Western:"Läntinen konferenssi"}[k]||k,D.sarja.filter(t=>t.conferenceName==k).sort((a,b)=>b.points-a.points||a.gamesPlayed-b.gamesPlayed))).join("")||"Sarjataulukkoa ei saatu haettua.";
function parhaat(id,e){
 const pros=t=>t[e+"GamesPlayed"]?t[e+"Points"]/(2*t[e+"GamesPlayed"]):0;
 taulu(id,[["Joukkue","O","V","H","JA","P","P-%"],...[...D.sarja].sort((a,b)=>pros(b)-pros(a)).map(t=>[t.j,t[e+"GamesPlayed"],t[e+"Wins"],t[e+"Losses"],t[e+"OtLosses"],t[e+"Points"],(100*pros(t)).toFixed(1)])]);
}
parhaat("koti","home"); parhaat("vieras","road");
vyohykkeet($("sarja"),Object.fromEntries(D.sarja.map(t=>[t.j,t.villi==null?"":t.villi>2?"":t.villi?"Villi kortti":"Pudotuspelit"])));
const pelaajakortti=p=>perusKortti(p)+nhlLisat(p);
// yksittäisen pelaajan kortti, jolla on oma osoite
const nhlPelaaja=p=>{$("tulos").innerHTML='<div data-linkki="pelaaja/'+p[8]+'">'+KOPIOI+pelaajakortti(p)+"</div>";};
const perusKortti=p=>'<div class="pelaaja">'+kasvo(D.kuva[p[8]])+"<h3>"+esc(p[0])+" ("+esc(p[1])+"), jääaika "+p[9]+" min / ottelu</h3></div>"+'<div class="pylvaat">'+p[5].map(x=>"<div>"+x[2]+'<i style="height:'+x[2]/Math.max(1,...p[5].map(y=>y[2]))*75+'px"></i></div>').join("")+"</div><p>Laukaukset, uusin oikealla</p>"+lohko(p[0]+" ("+p[1]+"): "+p[2]+" ottelua, "+p[3]+" laukausta ja "+p[4]+" pistettä / ottelu",
    [["Päivä","Vastus","Lauk","M","S"],...[...p[5]].reverse().map(x=>[pv(x[0]),x[1],x[2],x[3],x[4]])]);
const laatat=l=>'<div class="laatat">'+l.map(([n,a])=>"<div><b class=\'luku\'>"+esc(a)+"</b><span>"+n+"</span></div>").join("")+"</div>";
function nhlLisat(p){
 const id=p[8], x=D.lisa[id], b=D.perus[id], l=D.kartta[id]||[]; let h="";
 if(b) h+=laatat([["Ikä",b[0]?Math.floor((Date.now()-Date.parse(b[0]))/31557600000):"-"],["Pituus cm",b[1]],["Paino kg",b[2]],["Pelipaikka",b[3]]]);
 if(x) h+="<h3>Tämä kausi</h3>"+laatat([["+/-",x[0]],["Jäähymin.",x[1]],["Taklaukset",x[2]],["Blokit",x[3]],["Riistot",x[4]],["Menetykset",x[5]],["Vaihdot / ott",(x[6]/p[2]).toFixed(1)],["Aloitus-%",x[8]?(100*x[7]/x[8]).toFixed(1):"-"]]);
 if(l.length) h+="<h3>Laukaisukartta: "+l.length+" viime laukausta kohti maalia (punainen = maali)</h3>"
  +'<svg viewBox="0 -43 101 86" class="kaukalo"><path d="M0-42.5H72Q100-42.5 100-15V15Q100 42.5 72 42.5H0Z" fill="none" stroke="#5a6372"/><path d="M25-42.5V42.5" stroke="#3b82f6" stroke-width="1"/><path d="M89-39V39" stroke="#e5484d" stroke-width=".4"/><path d="M89-4Q82 0 89 4" fill="#3b82f633" stroke="#e5484d" stroke-width=".3"/><circle cx="69" cy="-22" r="15" fill="none" stroke="#e5484d55"/><circle cx="69" cy="22" r="15" fill="none" stroke="#e5484d55"/>'
  +l.map((v,i)=>'<circle style="--i:'+i+'" cx="'+(+v[0])+'" cy="'+(-v[1])+'" r="1.3" fill="'+(v[2]?"#e5484d":"#8ab4ff99")+'"/>').join("")+"</svg>";
 return h;
}
document.addEventListener("click",e=>{
 const td=e.target.closest("#nhl td"); if(!td||td.cellIndex!=0) return;
 const n=td.textContent.trim(), j=td.parentNode.cells[1]&&td.parentNode.cells[1].textContent.trim();
 const lyhyt=n.replace(/^(\S)\S+\s/,"$1. ");
 const p=D.pel.find(x=>(x[0]==n||x[0]==lyhyt)&&(!D.j[j]||x[1]==j));
 if(!p) return;
 $("haku").value=p[0]; nhlPelaaja(p); location.hash="haku"; window.scrollTo(0,0);
});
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
taulu("jjaahyt",[["Joukkue","O","Min / ott"],...D.jaahyt]);
taulu("pjaahyt",[["Pelaaja","Joukkue","O","Min","Min / ott"],...D.pel.map(p=>[p[0],p[1],p[2],(D.lisa[p[8]]||[0,0])[1]]).map(x=>[...x,+(x[3]/x[2]).toFixed(1)]).sort((a,b)=>b[3]-a[3]).slice(0,40)]);
kuumat("kuumalauk",3,6); kuumat("kuumapist",4,7);
document.addEventListener("click",e=>{
 const th=e.target.closest("th"); if(!th) return;
 const t=th.closest("table");
 const i=th.cellIndex, suunta=th.dataset.s=="-1"?1:-1;
 th.dataset.s=suunta;
 const luku=x=>/^\d+\.\d+\.\d{4}$/.test(x)?Date.parse(x.split(".").reverse().join("-")):parseFloat(x);
 [...t.rows].slice(1).sort((a,b)=>{
  const x=a.cells[i].textContent,y=b.cells[i].textContent,p=luku(x),q=luku(y);
  return suunta*(isNaN(p)||isNaN(q)?x.localeCompare(y,"fi"):p-q);
 }).forEach(r=>r.parentNode.appendChild(r));
});
// ottelupäivä on Pohjois-Amerikan aikaa, Suomessa pelit pelataan seuraavaa päivää vastaisena yönä
$("porssi").innerHTML=(kisa(D.porssi.slice(0,20).map(r=>({nimi:r[0],ala:r[1]+", "+r[2]+" ott, "+r[3]+"+"+r[4],kuva:D.kuvat[r[0]],osat:[r[3],r[4]],summa:r[5],vari:vari(r[1]),attr:nhlNimi(r[0],r[1])}))));
const klikattava=id=>D.pel.some(p=>p[8]==id)?' data-pelaaja="'+id+'"':"";
const tulosLogo=(j,havio)=>havio?logo(j).replace("<img ",'<img class="havio" '):logo(j);
const yoKortit=D.yo.pelit.map((g,i)=>'<div class="kortti avattava duo laajeneva" style="--v1:'+vari(g[0])+";--v2:"+vari(g[1])+'"><p>'+esc(D.paikat[g[6]+"|"+g[0]]||"")+'</p><div class="tulos luku">'+tulosLogo(g[0],g[2]<g[3])+"<span>"+g[2]+" - "+g[3]+"</span>"+tulosLogo(g[1],g[3]<g[2])+'</div><button class="avaa" aria-expanded="false">Pistemiehet</button><div class="lisat"><div>'+g[4].map(t=>'<div class="pelaaja"'+klikattava(t[0])+">"+kasvo(D.kuva[t[0]])+"<div><b>"+esc(t[1])+"</b><br>"+t[2]+"+"+t[3]+", "+t[4]+(t[4]==1?" laukaus":" laukausta")+"</div></div>").join("")+'<button class="koko" data-nhlpeli="'+i+'">Koko ottelun tilastot</button></div></div></div>');
$("yo").innerHTML=paivittain(D.yo.pelit.map((g,i)=>[seuraavaPaiva(g[6]),yoKortit[i]]),true,0);
// Kortin painallus avaa ja sulkee pistemiehet.
document.addEventListener("click",e=>{
 const k=e.target.closest(".laajeneva");
 if(!k||e.target.closest("[data-pelaaja],[data-nhlpeli],[data-tulos]")) return;
 k.querySelector(".avaa").setAttribute("aria-expanded",k.classList.toggle("auki"));
});
// Suomalaiset tiiviinä listana: viisi parasta näkyy, loput saa auki.
(()=>{
 const rivit=D.suomi.filter(f=>f[3]==D.yo.pvm).map(f=>{
  const i=f[5].indexOf(", "), paa=f[5].slice(0,i).replace(" torjuntaa",""), loput=(f[5].includes("torjuntaa")?"torjuntaa · ":"")+f[5].slice(i+2).replace(" lauk,"," lauk. ·");
  return "<li"+klikattava(f[0])+">"+kasvo(D.kuva[f[0]])+'<span class="kuka"><b>'+esc(f[1])+"</b><small>"+logo(f[2])+" vs "+esc(f[4])+'</small></span><span class="saldo'+(f[6]?" pisteilla":"")+'"><b>'+esc(paa)+"</b><small>"+esc(loput)+"</small></span></li>";});
 const lista=r=>'<ul class="suomilista">'+r.join("")+"</ul>", loput=rivit.slice(5);
 $("suomi").innerHTML=rivit.length?lista(rivit.slice(0,5))+(loput.length?'<details class="loput"><summary>Näytä loput '+loput.length+"</summary>"+lista(loput)+"</details>":""):"<p>Ei suomalaisia viime yön peleissä.</p>";
})();
document.addEventListener("click",e=>{
 const el=e.target.closest("[data-pelaaja]"); if(!el) return;
 const p=D.pel.find(x=>x[8]==el.dataset.pelaaja);
 if(valittuLiiga!=0){valittuLiiga=0; history.pushState(null,"","#haku"); nayta(); naytaLiiga();} // Tänään-sivun nostoista
 $("haku").value=p[0]; nhlPelaaja(p);
 location.hash="haku"; window.scrollTo(0,0);
});
const ajat=D.pel.filter(p=>p[2]>=10).map(p=>[p[0],p[1],p[9],p[10],+(p[10]-p[9]).toFixed(1)]).sort((a,b)=>b[4]-a[4]);
const aikaotsikko=["Pelaaja","Joukkue","Kausi","Viim. 5","Ero"];
taulu("aikaylos",[aikaotsikko,...ajat.slice(0,15)]); taulu("aikaalas",[aikaotsikko,...ajat.slice(-15).reverse()]);
const nimike={yo:"Tulokset",ottelut:"Ottelut",vertailu:"Vertailu",sarja:"Sarjataulukko",porssi:"Pistepörssi",haku:"Pelaajahaku",kuumat:"Kuumat pelaajat",peliaika:"Peliaika",mv:"Maalivahdit",vire:"Vire",kv:"Koti ja vieras",yvav:"Yli- ja alivoima",jaahyt:"Jäähyt",suosikit:"Suosikit"};
// Neljä päävälilehteä, joiden alla tarkemmat näkymät.
const RYHMAT={"Tulokset":["yo"],"Ottelut":["ottelut","vertailu"],"Joukkueet":["sarja","kv","vire","yvav","jaahyt","suosikit"],"Pelaajat":["porssi","mv","kuumat","peliaika","haku"]};
const LYHYT={sarja:"Sarjataulukko",porssi:"Pistepörssi",haku:"Haku",kuumat:"Kuumat"};
let nhlSivu="yo";
function nayta(){
 const h=location.hash.slice(1).split("/")[0], valittu=nimike[h]?h:nhlSivu;
 nhlSivu=valittu;
 const ryhma=Object.values(RYHMAT).find(r=>r.includes(valittu));
 const nappi=(o,teksti,on)=>'<button data-o="'+o+'" aria-pressed="'+on+'">'+teksti+"</button>";
 $("paa").innerHTML=Object.entries(RYHMAT).map(([n,r])=>nappi(r[0],n,r==ryhma)).join("");
 $("ala").innerHTML=ryhma.length>1?ryhma.map(o=>nappi(o,LYHYT[o]||nimike[o],o==valittu)).join(""):"";
 $("ala").hidden=ryhma.length<2;
 for(const o in nimike) $("s-"+o).hidden=o!=valittu;
}
document.addEventListener("click",e=>{const n=e.target.closest("[data-o]"); if(n) location.hash=n.dataset.o;});
window.onhashchange=nayta; nayta();
const LYHENTEET={O:"ottelut",Ott:"ottelut",V:"voitot",H:"tappiot",T:"tasapelit",JA:"jatkoaika- ja voittolaukaustappiot",JV:"jatkoaikavoitot",JH:"jatkoaikatappiot",ME:"maaliero",M:"maalit",S:"syötöt",P:"pisteet",LP:"levypallot",PM:"päästetyt maalit ottelua kohti","PM/60 min":"päästetyt maalit 60 minuuttia kohti",NP:"nollapelit","P-%":"pisteprosentti","V-%":"voittoprosentti","YV-%":"ylivoimaprosentti","AV-%":"alivoimaprosentti","Torj-%":"torjuntaprosentti","Vast. lauk":"vastustajan laukaukset ottelua kohti",Teh:"tehdyt ottelua kohti","Pääs":"päästetyt ottelua kohti",Rikk:"rikkeet",Kelt:"keltaiset kortit",Pun:"punaiset kortit"};
// lyhenteiden selitys jokaisen taulukon alle; joukkuetaulukoissa virhe- ja korttiluvut ovat ottelua kohti
function selitaLyhenteet(juuri){
 for(const v of juuri.querySelectorAll(".vieri")){
  if(v.nextElementSibling?.classList.contains("lyhenteet")) v.nextElementSibling.remove();
  const h=[...v.querySelectorAll("th")].map(x=>x.textContent.trim()), os=h.filter(x=>LYHENTEET.hasOwnProperty(x)).map(x=>x+" = "+LYHENTEET[x]);
  if(h[0]=="Joukkue"&&["Virheet","Kortit","Rikk"].some(x=>h.includes(x))) os.push("virhe- ja korttiluvut ottelua kohti");
  if(os.length) v.insertAdjacentHTML("afterend",'<p class="lyhenteet">'+esc(os.join(" · "))+"</p>");
 }
}
function merkki(u){return u?'<img loading="lazy" alt="" src="'+esc(u).replace(/"/g,"&quot;")+'">':"";}
const duovarit=(a,b)=>{const v=(valittuLiiga>0&&D.liigat[valittuLiiga-1].varit)||{}; return ' style="--v1:'+(v[a]||"var(--laji)")+";--v2:"+(v[b]||"var(--laji)")+'"';};
const ottelukortti=g=>{
 const nimi=(n,l,havio)=>'<div class="puoli'+(havio?" hav":"")+'">'+merkki(l)+"<b>"+esc(n)+"</b></div>";
 const tekijat=i=>"<ul>"+((g[7]||[])[i]||[]).map(x=>"<li>"+esc(x)+"</li>").join("")+"</ul>";
 const maaleja=(g[7]||[]).some(x=>x&&x.length), avautuu=maaleja||!!g[8];
 const sana=liigaNyt&&liigaNyt.koris?"Pistemiehet":"Maalintekijät";
 return '<div'+duovarit(g[1],g[4])+' class="kortti duo'+(avautuu?' avattava laajeneva':"")+'"><p>'+esc(aika(g[0])+(liigaNyt&&valittuLiiga>0&&(liigaNyt.paikat||{})[g[0]+"|"+g[1]]?" · "+liigaNyt.paikat[g[0]+"|"+g[1]]:""))+'</p><div class="peli">'+nimi(g[1],g[2],+g[3]<+g[6])
  +'<div class="luku lukema">'+(g[3]===""?"–":esc(g[3])+" - "+esc(g[6]))+"</div>"+nimi(g[4],g[5],+g[6]<+g[3])
  +"</div>"+(avautuu?'<button class="avaa" aria-expanded="false">'+(maaleja?sana:"Lisätiedot")+'</button><div class="lisat"><div>'
   +(maaleja?'<div class="peli">'+tekijat(0)+"<span></span>"+tekijat(1)+"</div>":"")
   +(g[8]?'<button class="koko" data-tulos="'+att(g[0]+"|"+g[1])+'">Koko ottelun tilastot</button>':"")+"</div></div>":"")+"</div>";
};
const att=x=>esc(x).replace(/"/g,"&quot;");
// Pörssikisa: palkki kasvaa tuloksen mukaan, pituus suhteessa kärkeen.
// pörssikortin painallus avaa NHL-pelaajan tiedot
// Tulokset päivittäin: uusin auki, kaksi edellistä napin takana. rivit = [päivä, sisältö]
function seuraavaPaiva(p){return new Date(Date.parse(p)+864e5).toISOString().slice(0,10);}
function paivanNimi(p,yo){
 const t=new Date(), tanaan=t.toLocaleDateString("sv-SE"), eilen=new Date(t-864e5).toLocaleDateString("sv-SE");
 const pvm=new Date(p+"T12:00").toLocaleDateString("fi-FI",{weekday:"short",day:"numeric",month:"numeric"});
 return (p==tanaan?(yo?"Viime yö, ":"Tänään, "):p==eilen&&!yo?"Eilen, ":"")+pvm;
}
var paivaAuki={};
document.addEventListener("toggle",e=>{if(e.target.dataset&&e.target.dataset.p) paivaAuki[e.target.dataset.p]=e.target.open;},true);
function paivaOsiot(ryhmat,yo,sarja){
 return [...ryhmat].slice(0,3).map(([p,lista],i)=>'<details class="paiva" data-p="'+sarja+"|"+p+'"'+(((paivaAuki||{})[sarja+"|"+p]??!i)?" open":"")+"><summary><b>"+paivanNimi(p,yo)+"</b><small>"+lista.length+(lista.length==1?" ottelu":" ottelua")+"</small></summary>"+lista.sisalto+"</details>").join("");
}
function ryhmittele(lista,avain){
 const m=new Map();
 for(const x of lista){const k=avain(x); if(!m.has(k)) m.set(k,[]); m.get(k).push(x);}
 return m;
}
function paivittain(rivit,yo,sarja){
 const m=ryhmittele(rivit,r=>r[0]);
 for(const l of m.values()) l.sisalto='<div class="kortit">'+l.map(r=>r[1]).join("")+"</div>";
 return paivaOsiot(m,yo,sarja);
}
function nhlNimi(n,j){
 const lyhyt=n.replace(/^(\S)\S+\s/,"$1. "), p=D.pel.find(x=>(x[0]==n||x[0]==lyhyt)&&x[1]==j);
 return p?' data-pelaaja="'+p[8]+'"':"";
}
function kisa(rivit){
 const m=Math.max(...rivit.map(r=>r.summa))||1;
 return '<ol class="kisa">'+rivit.map((r,i)=>'<li'+(r.attr||"")+' style="--vari:'+r.vari+';--i:'+i+'"><span class="sija">'+(i+1)+'</span><span class="nuppi'+(r.seura?" seura":"")+'">'+esc(r.nimi.split(" ").map(o=>o[0]).slice(0,2).join(""))
  +(r.kuva?'<img loading="lazy" alt="" src="'+String(r.kuva).replace(/"/g,"&quot;")+'" onerror="this.remove()">':"")+'</span><span class="kuka"><b>'+esc(r.nimi)+"</b><small>"+esc(r.ala)+'</small><span class="rata">'
  +r.osat.map(o=>'<i style="width:'+100*o/m+'%"></i>').join("")+'</span></span><span class="luku">'+r.summa+"</span></li>").join("")+"</ol>";
}
function liigaKisa(l){
 const vari=l.koris?"#f97316":l.kiekko?"#3b82f6":"#22c55e";
 if(l.pelaajat){ // pisteet, levypallot ja syötöt samanlaisina listoina
  return [["Pisteet",0,3],["Levypallot",1,4],["Syötöt",2,5]].map(([otsikko,k,s])=>"<h3>"+otsikko+" per ottelu, kärki</h3>"+kisa(l.pelaajat[k].slice(0,20).map(r=>({nimi:r[0],ala:r[1]+", "+r[2]+" ottelua",kuva:pieni((l.kuvat||{})[r[0]]),osat:[r[s]],summa:r[s],vari,attr:' data-nimi="'+att(r[0])+'"'})))).join("");
 }
 if(l.porssi&&l.porssi.length) return "<h3>Maalikuninkuuden kärki</h3>"+kisa(l.porssi.map(r=>({nimi:r[0],ala:r[1],kuva:(l.logot||{})[r[1]],seura:true,osat:[r[2]],summa:r[2],vari})));
 return "";
}
let liigaNyt=null, liigaSivu="tulokset";
const pieni=u=>u&&u.startsWith("https://a.espncdn.com/i/")?"https://a.espncdn.com/combiner/i?img="+u.slice(u.indexOf("/i/"))+"&w=128&h=93&scale=crop":u;
const av=n=>{const u=pieni((liigaNyt.kuvat||{})[n]);return '<span class="av">'+esc(n.split(" ").map(o=>o[0]).slice(0,2).join(""))+(u?'<img loading="lazy" alt="" src="'+att(u)+'" onerror="this.remove()">':"")+"</span>";};
const tlogo=n=>merkki((liigaNyt.logot||{})[n]);
function tbl(o,h,rivit){
 const solu=(x,i)=>i==0&&h[0]=="Pelaaja"?'<td data-nimi="'+att(x)+'">'+(liigaNyt.koris?av(x):"")+esc(x)+"</td>":(h[i]=="Joukkue"?'<td data-joukkue="'+att(x)+'">'+tlogo(x)+esc(x)+"</td>":h[i]=="Vire"?'<td><div class="vire">'+ruudut(x)+"</div></td>":"<td>"+esc(x)+"</td>");
 return "<div><h3>"+o+'</h3><div class="vieri"><table><tr>'+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+rivit.map(r=>"<tr>"+r.map(solu).join("")+"</tr>").join("")+"</table></div></div>";
}
let liigaPeli="";
function palkki(nimi,p,q,pieni){
 const m=Math.max(p,q)||1, h=(a,b)=>a!=b&&(a>b)!=!!pieni?' class="paras"':"";
 return '<div class="mitta"><span>'+nimi+(pieni?" (pienempi parempi)":"")+"</span><b"+h(p,q)+">"+p+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+h(q,p)+">"+q+"</b></div>";
}
function joukkueenPelaajat(l,j){
 const sum=(o,i)=>o.reduce((a,x)=>a+(parseFloat(x[i])||0),0);
 if(l.kiekko) return tbl(esc(j)+": maalintekijät",["Pelaaja","Maalit"],l.porssi.filter(x=>x[1]==j).map(x=>[x[0],x[2]]));
 const omat=Object.entries(l.pj||{}).filter(([n,t])=>t==j&&(l.lokit||{})[n]).map(([n])=>[n,l.lokit[n]]);
 if(l.koris) return tbl(esc(j)+": parhaat (viime pelit)",["Pelaaja","P","LP","S"],omat.map(([n,o])=>[n,...[3,4,5].map(i=>+(sum(o,i)/o.length).toFixed(1))]).sort((a,b)=>b[1]-a[1]).slice(0,8));
 return tbl(esc(j)+": tehokkaimmat",["Pelaaja","O","M","S","Kelt."],omat.map(([n,o])=>[n,o.length,sum(o,3),sum(o,4),sum(o,8)]).sort((a,b)=>b[2]+b[3]-a[2]-a[3]||b[1]-a[1]).slice(0,8));
}
function otteluNakyma(l,g){
 const a=g[1], b=g[4], rivi=j=>(l.joukkueet||[]).find(x=>x[0]==j), x=rivi(a), y=rivi(b);
 let h=KOPIOI+"<h2>"+esc(a)+" – "+esc(b)+'</h2><div class="vertailu">';
 if(x&&y){
  const voitot=r=>[...r[2]].filter(m=>m.toUpperCase()=="V").length;
  const taulu=j=>{for(const t of l.taulukot){const r=t[1].find(r=>r[0]==j); if(r) return r[3];} return null;};
  const p=taulu(a), q=taulu(b);
  if(p&&q) h+=l.koris?palkki("Voitto-%",p[2],q[2]):palkki("Sarjapisteet",p[p.length-1],q[q.length-1]);
  h+=palkki("Voitot, 5 viime",voitot(x),voitot(y))+palkki("Tehdyt / ottelu",x[3],y[3])+palkki("Päästetyt / ottelu",x[4],y[4],1);
  const k=j=>((l.kuri||{}).j||[]).find(r=>r[0]==j), c=k(a), d=k(b);
  if(c&&d) h+=palkki(l.koris?"Virheet / ottelu":l.kiekko?"Jäähymin. / ottelu":"Kortit / ottelu",c[c.length-1],d[d.length-1],1);
  h+='<div class="mitta"><span>Saldo: kotona (vas.) ja vieraissa (oik.)</span><b>'+esc(x[5])+"</b><i></i><i></i><b>"+esc(y[6])+"</b></div>";
 } else h+="<p>Joukkueiden tilastoja ei ole saatavilla.</p>";
 return h+'</div><p>Avaa pelaajan tilastot klikkaamalla nimeä.</p><div class="rinnan">'+joukkueenPelaajat(l,a)+joukkueenPelaajat(l,b)+"</div><h3>Muut tulevat ottelut</h3>";
}
document.addEventListener("click",e=>{const k=e.target.closest("[data-peli]"); if(k){liigaPeli=k.dataset.peli; naytaLiiga(); window.scrollTo(0,0);}});
function liigaHtml(l){
 liigaNyt=l;
 const joukkueet=(l.joukkueet||[]).map(r=>r[0]).sort();
 const oma=g=>[g[1],g[4]].some(n=>suosikit.includes(l.nimi+":"+n));
 const kortit=(lista,pelattu)=>lista.length?'<div class="kortit">'+[...lista].sort((a,b)=>oma(b)-oma(a)).map(g=>{const k=[g[0],g[1],(l.logot||{})[g[1]]||g[2],pelattu?g[3]:"",g[4],(l.logot||{})[g[4]]||g[5],pelattu?g[6]:"",g[7],g[8]];return ottelukortti(k);}).join("")+"</div>":"<p>Ei otteluita lähipäivinä.</p>";
 const paivat=l=>{
  if(!l.tulokset.length) return kortit(l.tulokset,true);
  const m=ryhmittele(l.tulokset,g=>l.koris?seuraavaPaiva(new Date(Date.parse(g[0])-5*36e5).toISOString().slice(0,10)):new Date(g[0]).toLocaleDateString("sv-SE"));
  for(const x of m.values()) x.sisalto=kortit(x,true);
  return paivaOsiot(m,l.koris,l.nimi);
 };
 const valinta=(id,i)=>'<select id="'+id+'">'+joukkueet.map((n,k)=>"<option"+(k==i?" selected":"")+">"+esc(n)+"</option>").join("")+"</select>";
 const otsikot=l.kiekko?["Joukkue","O","V","JV","JH","H","P"]:l.koris?["Joukkue","V","H","V-%"]:["Joukkue","O","V","T","H","ME","P"];
 const sivut={tulokset:["Tulokset",()=>{const g=l.tulokset.find(g=>g[0]+"|"+g[1]==liigaTulos&&g[8]);
    const paiva=t=>new Date(t).toLocaleDateString("fi-FI",{weekday:"short",day:"numeric",month:"numeric"});
    const edel=l.tulokset[0], seur=[...l.tulevat].sort((a,b)=>a[0].localeCompare(b[0])).find(x=>Date.parse(x[0])>Date.now());
    const tauko=edel&&seur&&Date.now()-Date.parse(edel[0])>5*864e5?'<p class="tauko">Edellinen kierros pelattiin '+paiva(edel[0])+" Seuraava ottelu "+paiva(seur[0])+"</p>":"";
    return (g?peliNakyma(g[1],g[4],g[3]+" - "+g[6],g[8]):"")+tauko+paivat(l);}],
  ottelut:["Ottelut",()=>{
    const joukkue=(n,logo)=>{
     const rivi=(l.joukkueet||[]).find(x=>x[0]==n), lohko=l.taulukot.find(t=>t[1].some(x=>x[0]==n));
     return {nimi:n,logo:(l.logot||{})[n]||logo,vire:rivi?rivi[2]:"",sija:lohko?lohko[1].findIndex(x=>x[0]==n)+1:0};
    };
    const valittu=l.tulevat.find(g=>g[1]+"|"+g[4]==liigaPeli);
    return l.tulevat.length?(valittu?otteluNakyma(l,valittu):"")+selite(l.nimi)+'<div class="kortit vs-lista">'+[...l.tulevat].sort((a,b)=>oma(b)-oma(a)).map(g=>'<div class="kortti duo"'+duovarit(g[1],g[4])+' data-peli="'+att(g[1]+"|"+g[4])+'">'+vsKortti(joukkue(g[1],g[2]),joukkue(g[4],g[5]),aika(g[0])+((l.paikat||{})[g[0]+"|"+g[1]]?" · "+l.paikat[g[0]+"|"+g[1]]:"")+" · avaa vertailu")+"</div>").join("")+"</div>":"<p>Ei otteluita lähipäivinä.</p>";
  }],
  vertailu:["Vertailu",()=>joukkueet.length>1?valinta("va",0)+" "+valinta("vb",1)+'<div id="lvert" class="vertailu"></div>':"<p>Ei vertailutietoja.</p>"],
  sarja:["Sarjataulukko",()=>'<div class="rinnan">'+l.taulukot.map(([n,rivit])=>tbl(l.taulukot.length==1?"Sarjataulukko":esc(n.replace("Eastern Conference","Itäinen konferenssi").replace("Western Conference","Läntinen konferenssi")),otsikot,rivit.map(r=>[r[0],...r[3]]))).join("")+"</div>"],
  pelaajat:["Pelaajatilastot",()=>{let h="";
    if(l.pisteet&&l.pisteet.length) h=tbl("Pistepörssi",["Pelaaja","Joukkue","M","S","P"],l.pisteet);
    return liigaKisa(l)+h||"<p>Ei pelaajatilastoja.</p>";}],
  joukkueet:["Joukkuetilastot",()=>l.joukkueet&&l.joukkueet.length?tbl("Kausi (vire: uusin oikealla)",["Joukkue","O","Vire","Teh","Pääs","Koti","Vieras",...(l.koris?[]:["NP"])],l.joukkueet):"<p>Ei tietoja.</p>"],
  kuri:[l.kiekko?"Jäähyt":l.koris?"Virheet":"Kortit ja rikkeet",()=>l.kuri?'<div class="rinnan">'+tbl("Joukkueet",l.kuri.jh,l.kuri.j)+(l.kuri.p.length?tbl("Pelaajat",l.kuri.ph,l.kuri.p):"")+"</div>":"<p>Tietoja ei ole saatavilla.</p>"],
  suosikit:["Suosikit",()=>'<p>Valittujen joukkueiden ottelut näytetään ensimmäisinä.</p><div class="valitsin">'+joukkueet.map(n=>'<button data-tahti="'+att(l.nimi+":"+n)+'" aria-pressed="'+suosikit.includes(l.nimi+":"+n)+'">'+tlogo(n)+esc(n)+"</button>").join("")+"</div>"]};
 // samat neljä päävälilehteä kuin NHL:ssä
 const ryhmat={"Tulokset":["tulokset"],"Ottelut":["ottelut","vertailu"],"Joukkueet":["sarja","joukkueet","kuri","suosikit"],"Pelaajat":["pelaajat"]};
 const ryhma=Object.values(ryhmat).find(r=>r.includes(liigaSivu));
 const nappi=(k,teksti,on)=>'<button data-sivu="'+k+'" aria-pressed="'+on+'">'+teksti+"</button>";
 const lyhyt={joukkueet:"Tilastot",kuri:l.kiekko?"Jäähyt":l.koris?"Virheet":"Kortit"};
 return '<div id="lpelaaja"></div><nav class="paa">'+Object.entries(ryhmat).map(([n,r])=>nappi(r[0],n,r==ryhma)).join("")+"</nav>"
  +(ryhma.length>1?'<nav class="ala">'+ryhma.map(k=>nappi(k,lyhyt[k]||sivut[k][0],k==liigaSivu)).join("")+"</nav>":"")+sivut[liigaSivu][1]();
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-sivu]"); if(b){liigaSivu=b.dataset.sivu; naytaLiiga();}});
// -1 = Tänään-etusivu, 0 = NHL, muut sarjat 1...
// Suosikkitähti joukkuesivulla
const tahtiTeksti=a=>suosikit.includes(a)?"★ Suosikki":"☆ Lisää suosikiksi";
const tahtiNappi=a=>'<button class="tahti" data-seuratahti="'+att(a)+'" aria-pressed="'+suosikit.includes(a)+'">'+tahtiTeksti(a)+"</button>";
document.addEventListener("click",e=>{
 const t=e.target.closest("[data-seuratahti]"); if(!t) return;
 const a=t.dataset.seuratahti; suosikit=suosikit.includes(a)?suosikit.filter(x=>x!=a):[...suosikit,a];
 try{localStorage.setItem("nhl-suosikit",JSON.stringify(suosikit));}catch(x){}
 t.setAttribute("aria-pressed",suosikit.includes(a)); t.textContent=tahtiTeksti(a);
 piirraOttelut(); valitseOttelu();
});
// Tänään-etusivu ja live-tulokset. Ottelut tulevat ensisijaisesti suoraan ESPN:ltä,
// ja jos haku ei onnistu, käytetään sivun rakennushetken tietoja.
const LIVE={}; // sarjan numero -> {"pvm": ESPN:n ottelut}
let liveHaettu=0, liveVirhe=false, liveAjastin=0, liveKesken=false;
const ESPN_NHL={LA:"LAK",NJ:"NJD",SJ:"SJS",TB:"TBL",UTAH:"UTA"};
const polku=i=>i?D.liigat[i-1].polku:"hockey/nhl";
const nhlLogo=j=>"https://assets.nhle.com/logos/nhl/svg/"+j+"_dark.svg";
const lahteet=()=>[0,...D.liigat.map((l,i)=>l.polku?i+1:0).filter(i=>i)].filter(nakyy);
const usaPaiva=siirto=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York"}).format(Date.now()+siirto*864e5).replaceAll("-","");
function erakello(i,s){
 const n=s.type.name||"", era=s.period, kello=s.displayClock||"", laji=polku(i).split("/")[0];
 if(laji=="soccer") return n=="STATUS_HALFTIME"?"Puoliaika":n.includes("SHOOTOUT")?"Rankkarit":kello;
 if(n=="STATUS_HALFTIME") return "Puoliaika";
 if(laji=="hockey"&&(n.includes("SHOOTOUT")||era>4)) return "Voittolaukaukset";
 const nimi=laji=="hockey"?(era>3?"Jatkoaika":era+". erä"):(era>4?"Jatkoaika":era+". neljännes");
 return n=="STATUS_END_PERIOD"?nimi+" päättyi":nimi+" "+kello;
}
function espnPeli(i,e){
 const c=e.competitions[0].competitors, puoli=h=>c.find(x=>x.homeAway==h), h=puoli("home"), v=puoli("away");
 const nimi=x=>i?(D.lyhyet[x.team.displayName]||x.team.displayName):(ESPN_NHL[x.team.abbreviation]||x.team.abbreviation);
 const s=e.status, koti=nimi(h), vieras=nimi(v), l=i?D.liigat[i-1]:null;
 const logo_=(n,x)=>i?((l.logot||{})[n]||x.team.logo):nhlLogo(n);
 let tila=s.type.state, lisa="";
 if(tila=="in") lisa=erakello(i,s);
 else if(tila=="post"){
  if(!s.type.completed){tila="muu"; lisa="Siirretty";}
  else if(polku(i).startsWith("hockey")&&s.period>3) lisa=s.period>4?"VL":"JA";
  else if(polku(i).startsWith("basketball")&&s.period>4) lisa="JA";
 } else if(/POSTPONED|CANCEL/.test(s.type.name||"")){tila="muu"; lisa="Siirretty";}
 const avain=n=>i?l.nimi+":"+n:n;
 const savy=(n,x)=>i?(x.team.color?"#"+x.team.color:""):vari(n);
 return {id:e.id,t:e.date,koti,vieras,kl:logo_(koti,h),vl:logo_(vieras,v),kv:savy(koti,h),vv:savy(vieras,v),tila,lisa,tulos:tila=="pre"?"":h.score+"–"+v.score,
  oma:[koti,vieras].some(n=>suosikit.includes(avain(n)))};
}
function varaPelit(i){
 const nyt=Date.now(), l=i?D.liigat[i-1]:null;
 const rivit=i?(l.paiva||l.tulevat.map(g=>[g[0],g[1],g[2],g[4],g[5]])).map(g=>[g[0],g[1],(l.logot||{})[g[1]]||g[2],g[3],(l.logot||{})[g[3]]||g[4]])
  :D.tulevat.map(o=>[o[0],o[1],nhlLogo(o[1]),o[2],nhlLogo(o[2])]);
 return rivit.filter(g=>new Date(g[0]).getTime()>nyt-3*3600e3).map(g=>({t:g[0],koti:g[1],kl:g[2],vieras:g[3],vl:g[4],kv:i?(l.varit||{})[g[1]]:vari(g[1]),vv:i?(l.varit||{})[g[3]]:vari(g[3]),tila:"pre",tulos:"",
  lisa:new Date(g[0]).getTime()<nyt?"alkanut":"",oma:[g[1],g[3]].some(n=>suosikit.includes(i?l.nimi+":"+n:n))}));
}
function tanaanSarjat(){
 const nyt=Date.now(), raja=new Date(nyt-9*3600e3); raja.setDate(raja.getDate()+1); raja.setHours(12,0,0,0);
 return [0,...D.liigat.map((l,i)=>i+1)].filter(nakyy).map(i=>{
  const haetut=LIVE[i], kaikki=haetut?Object.values(haetut).flat().map(e=>espnPeli(i,e)):varaPelit(i);
  const pelit=kaikki.filter(p=>{const h=new Date(p.t).getTime(); return p.tila=="in"||(h>nyt-16*3600e3&&h<raja.getTime());})
   .sort((a,b)=>new Date(a.t)-new Date(b.t));
  return {i,nimi:i?D.liigat[i-1].nimi:"NHL",pelit};
 });
}
// Käynnissä olevan tai päättyneen ottelun tiedot avautuvat rivin alle.
let auki=""; // "sarjan numero:ottelun tunnus"
const TIEDOT={}; // avain -> {data, loppu, virhe, kesken}
const TILASTOT={
 hockey:[["Laukaukset","shotsTotal"],["Ylivoimamaalit","powerPlayGoals","powerPlayOpportunities"],["Aloitukset-%","faceoffPercent"],["Taklaukset","hits"],["Blokatut laukaukset","blockedShots"],["Jäähyminuutit","penaltyMinutes"]],
 basketball:[["Pelitilanneheitot-%","fieldGoalPct"],["Kolmen pisteen heitot-%","threePointFieldGoalPct"],["Vapaaheitot-%","freeThrowPct"],["Levypallot","totalRebounds"],["Koriin johtaneet syötöt","assists"],["Menetykset","totalTurnovers"]],
 soccer:[["Pallonhallinta-%","possessionPct"],["Laukaukset","totalShots"],["Laukaukset maalia kohti","shotsOnTarget"],["Kulmapotkut","wonCorners"],["Rikkeet","foulsCommitted"],["Torjunnat","saves"]]};
async function haeOttelu(avain){
 const [i,id]=avain.split(":"), x=TIEDOT[avain]=TIEDOT[avain]||{};
 if(x.kesken) return;
 x.kesken=true;
 const katko=new AbortController(), aikaraja=setTimeout(()=>katko.abort(),15000);
 try{
  const r=await fetch("https://site.api.espn.com/apis/site/v2/sports/"+polku(+i)+"/summary?event="+id,{signal:katko.signal});
  if(!r.ok) throw new Error(r.status);
  x.data=await r.json(); x.virhe=false;
  x.loppu=x.data.header?.competitions?.[0]?.status?.type?.state=="post";
 } catch(e){x.virhe=true;}
 finally{clearTimeout(aikaraja); x.kesken=false;}
 piirraTanaan();
}
const lyhytNimi=a=>a?(a.shortName||a.displayName||""):"";
// maalit (NHL, jalkapallo) tai parhaat pistemiehet (NBA), kotijoukkue vasemmalla
function ottelunTapahtumat(laji,d,idt){
 const rivi=(puoli,aika,teksti,lisa)=>'<li class="'+(puoli?"v":"k")+'"><b>'+esc(aika)+"</b><span>"+teksti+(lisa?"<small>"+esc(lisa)+"</small>":"")+"</span></li>";
 const lista=(otsikko,rivit,tyhja)=>"<h4>"+otsikko+"</h4>"+(rivit.length?'<ul class="tapahtumat">'+rivit.join("")+"</ul>":'<p class="vihje">'+tyhja+"</p>");
 if(laji=="hockey"){
  const maalit=(d.plays||[]).filter(p=>p.scoringPlay).map(p=>{
   const osa=t=>(p.participants||[]).filter(o=>o.type==t).map(o=>lyhytNimi(o.athlete)), era=p.period?.number||0;
   const maalari=osa("scorer")[0]||lyhytNimi(p.participants?.[0]?.athlete)||p.text||"Maali";
   const vahvuus={"power-play":"ylivoima","shorthanded":"alivoima"}[p.strength?.abbreviation]||"";
   return rivi(p.team?.id==idt[1],era>4?"VL":(era>3?"JA ":era+". erä ")+(p.clock?.displayValue||""),esc(maalari),[osa("assister").join(", "),vahvuus].filter(t=>t).join(" · "));});
  return lista("Maalit",maalit,"Ei vielä maaleja.");
 }
 if(laji=="soccer"){
  const tapahtumat=(d.keyEvents||[]).map(k=>{
   const t=k.type?.type||"", kortti=t.includes("red-card")?"punainen":t.includes("yellow-card")?"keltainen":"";
   if(!k.scoringPlay&&!kortti) return "";
   const nimet_=(k.participants||[]).map(o=>lyhytNimi(o.athlete));
   const oma=t.includes("own-goal"), pilkku=t.startsWith("penalty");
   return rivi(k.team?.id==idt[1],k.clock?.displayValue||"",'<i class="'+(kortti?"kortti-"+kortti:"maali")+'"></i>'+esc(nimet_[0]||k.shortText||""),
    kortti?"":oma?"oma maali":pilkku?"rangaistuspotku":nimet_[1]?"syöttö: "+nimet_[1]:"");}).filter(t=>t);
  return lista("Maalit ja kortit",tapahtumat,"Ei vielä maaleja tai kortteja.");
 }
 const puoli=j=>{
  const joukkue=(d.boxscore?.players||[]).find(p=>p.team?.id==idt[j]), st=joukkue?.statistics?.[0];
  if(!st) return [];
  const n=k=>st.keys.indexOf(k);
  return st.athletes.filter(a=>a.stats?.length).sort((a,b)=>b.stats[n("points")]-a.stats[n("points")]).slice(0,3)
   .map(a=>rivi(j,a.stats[n("points")]+" p",esc(lyhytNimi(a.athlete)),a.stats[n("rebounds")]+" levypalloa · "+a.stats[n("assists")]+" syöttöä"));
 };
 return lista("Parhaat pistemiehet",[...puoli(0),...puoli(1)],"Pelaajatietoja ei vielä ole.");
}
function ottelutiedot(s,p){
 const x=TIEDOT[auki]||{}, d=x.data, laji=polku(s.i).split("/")[0];
 const kuori=t=>'<li class="ottelutiedot">'+t+"</li>";
 if(!d) return kuori('<p class="vihje">'+(x.virhe?"Ottelun tietoja ei saatu haettua. Avaa ottelu uudelleen hetken päästä.":"Haetaan ottelun tietoja…")+"</p>");
 const joukkueet=d.header?.competitions?.[0]?.competitors||[];
 const [h,v]=["home","away"].map(k=>joukkueet.find(c=>c.homeAway==k)||{}), idt=[h.id||h.team?.id,v.id||v.team?.id];
 const erat=(h.linescores||[]).map((e,i)=>e.displayValue+"–"+(v.linescores?.[i]?.displayValue??"")).join("   ");
 const arvot=j=>Object.fromEntries(((d.boxscore?.teams||[]).find(t=>t.team?.id==idt[j])?.statistics||[]).map(t=>[t.name,t.displayValue]));
 const a=arvot(0), b=arvot(1);
 const tilastot=TILASTOT[laji].filter(([,k])=>a[k]!=null&&b[k]!=null).map(([nimi,k,yr])=>
  "<tr><td>"+esc(a[k]+(yr?"/"+a[yr]:""))+"</td><th>"+nimi+"</th><td>"+esc(b[k]+(yr?"/"+b[yr]:""))+"</td></tr>").join("");
 return kuori('<p class="joukkueet-nimet"><b>'+esc(p.koti)+"</b><b>"+esc(p.vieras)+"</b></p>"
  +(erat&&laji!="soccer"?'<p class="erat">'+esc(erat)+"</p>":"")
  +ottelunTapahtumat(laji,d,idt)
  +(tilastot?'<h4>Tilastot</h4><table class="ottelutilastot">'+tilastot+"</table>":"")
  +'<button class="vertaa-nappi" data-siirry="'+att(s.i+"|"+p.koti+"|"+p.vieras+"|"+p.t+"|pre")+'">Joukkueiden vertailu</button>'
  +(x.virhe?'<p class="vihje">Päivitys epäonnistui, näytetään viimeksi haetut tiedot.</p>':""));
}
document.addEventListener("keydown",e=>{if((e.key=="Enter"||e.key==" ")&&e.target.matches("li[data-auki]")){e.preventDefault(); const a=e.target.dataset.auki; e.target.click(); document.querySelector('li[data-auki="'+a+'"]')?.focus();}});
document.addEventListener("click",e=>{
 const r=e.target.closest("[data-auki]"); if(!r) return;
 auki=auki==r.dataset.auki?"":r.dataset.auki;
 piirraTanaan();
 if(auki&&!TIEDOT[auki]?.loppu) haeOttelu(auki);
});
const klo=t=>new Date(t).toLocaleTimeString("fi-FI",{hour:"2-digit",minute:"2-digit"});
function alkaa(t){
 const min=Math.round((new Date(t)-Date.now())/6e4);
 return min<-2?"alkanut":min<1?"alkamassa":min<60?"alkaa "+min+" min kuluttua":"alkaa "+Math.floor(min/60)+" h"+(min%60?" "+min%60+" min":"")+" kuluttua";
}
// Etusivun pääottelu: käynnissä oleva, muuten seuraavaksi alkava. Omat joukkueet ensin.
function paaottelu(kaikki){
 const jarjestys=(a,b)=>b[1].oma-a[1].oma||new Date(a[1].t)-new Date(b[1].t);
 const live=kaikki.filter(([s,p])=>p.tila=="in").sort(jarjestys)[0];
 const tulevat_=kaikki.filter(([s,p])=>p.tila=="pre").sort((a,b)=>new Date(a[1].t)-new Date(b[1].t));
 const oma=tulevat_.find(([s,p])=>p.oma&&new Date(p.t)-Date.now()<12*3600e3);
 const valittu=live||oma||tulevat_[0];
 if(!valittu) return {html:"",peli:null};
 const [s,p]=valittu, kaynnissa=p.tila=="in";
 const joukkue=(n,logo)=>'<span class="paa-joukkue">'+(logo?'<img alt="" src="'+att(logo)+'" onerror="this.remove()">':"")+"<b>"+esc(n)+"</b></span>";
 const linkki=kaynnissa&&p.id?'data-nayta="'+s.i+":"+p.id+'"':'data-siirry="'+att(s.i+"|"+p.koti+"|"+p.vieras+"|"+p.t+"|"+p.tila)+'"';
 const html='<button class="paaottelu" style="--v1:'+att(p.kv||"#1d4ed8")+";--v2:"+att(p.vv||"#1e3a8a")+'" '+linkki+'>'
  +'<small>'+(kaynnissa?'<i class="pallo"></i>Käynnissä nyt':(p.oma?"★ Oma joukkue":"Seuraava ottelu"))+", "+esc(s.nimi)+"</small>"
  +'<span class="paa-rivi">'+joukkue(p.koti,p.kl)+'<span class="paa-keski"><strong>'+(kaynnissa?esc(p.tulos):klo(p.t))+"</strong><em"+(kaynnissa?"":' data-alkaa="'+att(p.t)+'"')+">"+esc(kaynnissa?p.lisa:alkaa(p.t))+"</em></span>"+joukkue(p.vieras,p.vl)+"</span>"
  +'<span class="paa-nappi">'+(kaynnissa&&p.id?"Ottelun tiedot":"Avaa vertailu")+"</span></button>";
 // käynnissä olevan pääottelun tiedot avautuvat suoraan kortin alle
 return {html:html+(kaynnissa&&p.id&&auki==s.i+":"+p.id?'<ul class="tanaan">'+ottelutiedot(s,p)+"</ul>":""),peli:kaynnissa?p:null};
}
// Suomalaiset ja yön tehokkain NHL-pelaaja, kun viime yön tiedot ovat tuoreet.
function nostot(){
 if(!nakyy(0)||Date.now()-Date.parse(D.yo.pvm)>3*864e5) return {suomi:"",tahti:""};
 const avaa=id=>D.pel.some(p=>p[8]==id)?' data-pelaaja="'+id+'"':"";
 const rivi=(id,nimi,ala,saldo)=>"<li"+avaa(id)+">"+kasvo(D.kuva[id])+'<span class="kuka"><b>'+esc(nimi)+"</b><small>"+ala+"</small></span>"+saldo+"</li>";
 const kortti=(otsikko,rivit)=>'<section class="nosto"><h3>'+otsikko+'</h3><ul class="suomilista">'+rivit+"</ul></section>";
 const suomi=D.suomi.filter(f=>f[3]==D.yo.pvm).slice(0,3).map(f=>{
  const i=f[5].indexOf(", ");
  return rivi(f[0],f[1],logo(f[2])+" vs "+esc(f[4]),'<span class="saldo'+(f[6]?" pisteilla":"")+'"><b>'+esc(f[5].slice(0,i).replace(" torjuntaa",""))+"</b><small>"+(f[5].includes("torjuntaa")?"torjuntaa":"maalit+syötöt")+"</small></span>");}).join("");
 // [tunnus, nimi, maalit, syötöt, laukaukset]
 const paras=D.yo.pelit.filter(g=>g[6]==D.yo.pvm).flatMap(g=>g[4].map(t=>({t,j:[g[0],g[1]]}))).sort((a,b)=>b.t[2]+b.t[3]-a.t[2]-a.t[3]||b.t[2]-a.t[2]||b.t[4]-a.t[4])[0];
 let tahti="";
 if(paras){const t=paras.t;
  tahti=rivi(t[0],t[1],t[2]+" maalia, "+t[3]+" syöttöä · "+esc(paras.j.join("–")),'<span class="saldo pisteilla"><b>'+(t[2]+t[3])+"</b><small>pistettä</small></span>");}
 const osio_=(otsikko,rivit)=>rivit?'<div class="nostot">'+kortti(otsikko,rivit)+"</div>":"";
 return {suomi:osio_("Suomalaiset viime yönä",suomi),tahti:osio_("Yön tehokkain pelaaja",tahti)};
}
setInterval(()=>document.querySelectorAll("[data-alkaa]").forEach(e=>e.textContent=alkaa(e.dataset.alkaa)),15e3);
document.addEventListener("click",e=>{
 const r=e.target.closest("[data-nayta]"); if(!r) return;
 auki=auki==r.dataset.nayta?"":r.dataset.nayta; piirraTanaan();
 if(auki&&!TIEDOT[auki]?.loppu) haeOttelu(auki);
});
function tanaanHtml(){
 const sarjat=tanaanSarjat();
 const kello=t=>new Date(t).toLocaleTimeString("fi-FI",{hour:"2-digit",minute:"2-digit"});
 const kuva=u=>u?'<img loading="lazy" alt="" src="'+att(u)+'" onerror="this.remove()">':"";
 const rivi=(s,p,sarjaNimi)=>{
  const aikaSolu=p.tila=="in"?'<time class="live">LIVE</time>':p.tila=="post"?"<time>Loppu"+(p.lisa?"<small>"+p.lisa+"</small>":"")+"</time>"
   :"<time>"+kello(p.t)+(p.lisa?"<small>"+esc(p.lisa)+"</small>":"")+"</time>";
  const ala=[sarjaNimi?s.nimi:"",p.tila=="in"?p.lisa:""].filter(x=>x).join(" · ");
  const tiedot=p.id&&(p.tila=="in"||p.tila=="post")?s.i+":"+p.id:""; // muut rivit vievät vertailuun
  return '<li class="'+p.tila+(tiedot?" avattava":"")+(tiedot&&tiedot==auki?" auki":"")+'" '+(tiedot?'data-auki="'+tiedot+'" tabindex="0" aria-expanded="'+(tiedot==auki)+'"':'data-siirry="'+att(s.i+"|"+p.koti+"|"+p.vieras+"|"+p.t+"|"+p.tila)+'"')+'>'+aikaSolu+'<span class="koti">'+esc(p.koti)+kuva(p.kl)+"</span><em>"+(p.tulos||"–")+"</em><span>"+kuva(p.vl)+esc(p.vieras)+"</span>"+(ala?"<small>"+esc(ala)+"</small>":"")+"</li>"+(tiedot&&tiedot==auki?ottelutiedot(s,p):"");};
 const kaikki=sarjat.flatMap(s=>s.pelit.map(p=>[s,p]));
 const aikaan=(a,b)=>new Date(a[1].t)-new Date(b[1].t);
 const osio=(otsikko,rivit)=>"<div><h3>"+otsikko+'</h3><ul class="tanaan">'+rivit+"</ul></div>";
 const ryhmat=(ehto,sarjaNimi)=>sarjat.map(s=>{const p=s.pelit.filter(ehto); return p.length?osio(esc(s.nimi),p.map(x=>rivi(s,x,sarjaNimi)).join("")):"";}).join("");
 const live=kaikki.filter(([s,p])=>p.tila=="in").sort((a,b)=>b[1].oma-a[1].oma||aikaan(a,b)); // suosikit ylimmäksi
 const omat=kaikki.filter(([s,p])=>p.oma&&p.tila!="in").sort(aikaan);
 const tulevat_=ryhmat(p=>p.tila=="pre"||p.tila=="muu"), paattyneet=kaikki.filter(([s,p])=>p.tila=="post").length;
 const tieto=liveHaettu?"Tulokset päivitetty "+new Date(liveHaettu).toLocaleTimeString("fi-FI",{hour:"2-digit",minute:"2-digit",second:"2-digit"})+(liveVirhe?" · osa hauista epäonnistui":"")
  :liveVirhe?"Live-tuloksia ei saatu haettua. Näytetään otteluohjelma.":"Haetaan live-tuloksia…";
 const nosto=nostot(), paa=paaottelu(kaikki), muutLive=live.filter(([s,p])=>p!==paa.peli);
 const vihjeet='<p class="vihje">'+tieto+"</p>"+(suosikit.length?"":'<p class="vihje">Avaa joukkueen sivu ja paina tähteä, niin sen ottelut näkyvät tässä ylimpänä.</p>');
 const hairio=liveVirhe&&!liveHaettu; // virheilmoitus pysyy ylhäällä
 return paa.html+(hairio?vihjeet:"")
  +(muutLive.length?osio('<i class="pallo"></i>Käynnissä nyt',muutLive.map(([s,p])=>rivi(s,p,true)).join("")):"")
  +(omat.length?osio("★ Omat joukkueet",omat.map(([s,p])=>rivi(s,p,true)).join("")):"")
  +(tulevat_?'<div class="tanaan-sarjat">'+tulevat_+"</div>":live.length?"":"<p>Ei tulevia otteluita lähituntien aikana.</p>")
  +(paattyneet?'<details class="paattyneet"><summary>Päättyneet ottelut ('+paattyneet+')</summary><div class="tanaan-sarjat">'+ryhmat(p=>p.tila=="post")+"</div></details>":"")+nosto.tahti+nosto.suomi+(hairio?"":vihjeet);
}
function piirraTanaan(){
 if(valittuLiiga>=0) return;
 const auki=!!document.querySelector("#muu .paattyneet[open]");
 $("muu").innerHTML=tanaanHtml();
 if(auki) $("muu").querySelector(".paattyneet")?.setAttribute("open","");
}
async function haeScoreboard(i,pvm){
 const katko=new AbortController(), aikaraja=setTimeout(()=>katko.abort(),10000);
 try{
  const r=await fetch("https://site.api.espn.com/apis/site/v2/sports/"+polku(i)+"/scoreboard?dates="+pvm,{signal:katko.signal});
  if(!r.ok) throw new Error(r.status);
  const ottelut=(await r.json()).events||[]; // ensin vastaus, ettei epäonnistunut haku jätä tyhjää listaa
  (LIVE[i]=LIVE[i]||{})[pvm]=ottelut;
 } finally{clearTimeout(aikaraja);}
}
async function haeLive(){
 clearTimeout(liveAjastin);
 if(liveKesken) return;
 if(document.hidden||valittuLiiga>=0) return; // jatkuu, kun Tänään-näkymään palataan
 liveKesken=true;
 const paivat=[usaPaiva(-1),usaPaiva(0)], haut=[];
 for(const i of lahteet()){
  for(const vanha of Object.keys(LIVE[i]||{})) if(!paivat.includes(vanha)) delete LIVE[i][vanha];
  // eilinen haetaan kerran, ja uudelleen vain jos siinä on vielä käynnissä oleva ottelu
  const eilinen=(LIVE[i]||{})[paivat[0]];
  if(!eilinen||eilinen.some(e=>e.status.type.state=="in")) haut.push(haeScoreboard(i,paivat[0]));
  haut.push(haeScoreboard(i,paivat[1]));
 }
 const tulokset=await Promise.allSettled(haut);
 liveKesken=false;
 liveVirhe=tulokset.some(t=>t.status=="rejected");
 if(tulokset.some(t=>t.status=="fulfilled")) liveHaettu=Date.now();
 piirraTanaan();
 // avattu ottelu päivittyy samassa tahdissa, kunnes se on kertaalleen haettu päättyneenä
 if(auki&&!TIEDOT[auki]?.loppu) haeOttelu(auki);
 // 30 s välein, jos jokin peli on käynnissä tai alkamassa, muuten 5 min välein
 const kiire=tanaanSarjat().some(s=>s.pelit.some(p=>p.tila=="in"||(p.tila=="pre"&&new Date(p.t)-Date.now()<5*60e3)));
 liveAjastin=setTimeout(haeLive,kiire?30e3:300e3);
}
document.addEventListener("visibilitychange",()=>{if(!document.hidden) haeLive();});
document.addEventListener("click",e=>{
 const r=e.target.closest("[data-siirry]"); if(!r) return;
 const [i,koti,vieras,t,ottelunTila]=r.dataset.siirry.split("|");
 if(ottelunTila=="in") return;
 const loppu=ottelunTila=="post";
 valittuLiiga=+i;
 if(+i){liigaSivu=loppu?"tulokset":"ottelut"; liigaPeli=koti+"|"+vieras; naytaLiiga();}
 else{history.pushState(null,"",loppu?"#yo":"#vertailu"); nayta(); naytaLiiga();
  if(!loppu){ // näytetään suoraan tämän ottelun vertailu
   const pari=o=>o[1]==koti&&o[2]==vieras;
   let k=tulevat.findIndex(o=>pari(o)&&Date.parse(o[0])==Date.parse(t)); if(k<0) k=tulevat.findIndex(pari);
   if(k>=0){$("ottelu").value=k; valitseOttelu(); for(const x of $("kortit").children) x.setAttribute("aria-pressed",x.dataset.ottelu==k);}
   else if(D.j[koti]&&D.j[vieras]){$("a").value=koti; $("b").value=vieras; vertaa();}
   $("vert").scrollIntoView(); return;
  }}
 window.scrollTo(0,0);
});
// Sivun omat asetukset. Muistetaan vain tässä selaimessa.
const lue=(k,o)=>{try{return JSON.parse(localStorage.getItem(k))??o;}catch(x){return o;}};
const tallenna=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v));}catch(x){}};
const SARJANIMET=["NHL",...D.liigat.map(l=>l.nimi)];
let piilossa=lue("dc-piilossa",[]), alkusivu=lue("dc-alku","");
const nakyy=i=>!piilossa.includes(SARJANIMET[i]);
const alku=()=>{const i=SARJANIMET.indexOf(alkusivu); return i>=0&&nakyy(i)?i:-1;};
let valittuLiiga=location.hash?0:alku();
const haut={};
function lataa(i){
 if(!haut[i]) haut[i]=fetch("data/liiga"+i+".json?v="+D.versio).then(r=>{if(!r.ok) throw new Error(r.status); return r.json();})
  .then(t=>{Object.assign(D.liigat[i-1],t,{ladattu:true});}).catch(e=>{delete haut[i]; throw e;});
 return haut[i];
}
// Sarjan nimi: kirjaimet kääntyvät paikalleen kuin tulostaululla ja kulmamerkit piirtyvät logon ympärille.
// Nauha rakennetaan uudelleen vain sarjan vaihtuessa, ettei animaatio toistu turhaan.
const LAATAT="ABCDEFGHIJKLMNOPRSTUVY";
let nauhanNimi="", nauhaAjastimet=[];
function piirraNauha(sarja){
 if(sarja.nimi==nauhanNimi) return;
 nauhanNimi=sarja.nimi;
 nauhaAjastimet.forEach(clearTimeout); nauhaAjastimet=[];
 const el=$("banneri"), tanaan=valittuLiiga<0;
 el.innerHTML='<span class="tunnus">'+(sarja.logo?'<img alt="" src="'+att(sarja.logo)+'">':"<b>"+(tanaan?"★":esc(sarja.nimi[0]))+"</b>")
  +'<svg viewBox="0 0 52 52" aria-hidden="true"><path d="M2 16V2H16"/><path d="M50 36V50H36"/></svg></span><h2 aria-label="'+att(sarja.nimi)+'">'
  +[...sarja.nimi].map((k,i)=>'<b aria-hidden="true" style="--i:'+i+'">'+(k==" "?"&nbsp;":esc(k))+"</b>").join("")+"</h2>"
  +(tanaan?"":"<small>Päivitetty<br>"+esc(D.pvm.slice(0,6))+"</small>");
 el.classList.remove("vaihtui");
 if(matchMedia("(prefers-reduced-motion:reduce)").matches) return;
 void el.offsetWidth; el.classList.add("vaihtui");
 el.querySelectorAll("h2 b").forEach((b,i)=>{
  const oikea=b.textContent; if(!oikea.trim()) return;
  const vaihda=(ms,m)=>nauhaAjastimet.push(setTimeout(()=>{b.textContent=m;},100+i*55+ms));
  b.style.width=b.getBoundingClientRect().width+"px"; // leveys pysyy, ettei nimi nytkähtele
  b.textContent=LAATAT[(i*7+3)%LAATAT.length];
  vaihda(122,LAATAT[(i*7+8)%LAATAT.length]); vaihda(245,oikea);
  nauhaAjastimet.push(setTimeout(()=>{b.style.width="";},600+i*55));
 });
}
function naytaLiiga(){
 $("liigat").innerHTML='<button data-liiga="-1" aria-pressed="'+(valittuLiiga<0)+'"><span class="merkki">★</span>Tänään</button>'+[{nimi:"NHL",logo:"https://assets.nhle.com/logos/nhl/svg/NHL_light.svg"},...D.liigat].map((l,i)=>'<button data-liiga="'+i+'" aria-pressed="'+(i==valittuLiiga)+'">'+(l.logo?'<img alt="" src="'+esc(l.logo).replace(/"/g,"&quot;")+'" onerror="this.remove()">':'<span class="merkki">'+esc(l.nimi[0])+"</span>")+esc(l.nimi)+"</button>").filter((h,i)=>nakyy(i)||i==valittuLiiga).join("");
 const sarja=valittuLiiga<0?{nimi:"Tänään",kiekko:true}:valittuLiiga?D.liigat[valittuLiiga-1]:{nimi:"NHL",kiekko:true,logo:"https://assets.nhle.com/logos/nhl/svg/NHL_light.svg"};
 document.body.dataset.laji=sarja.kiekko?"jaa":sarja.koris?"kori":"futis";
 piirraNauha(sarja);
 $("banneri").hidden=valittuLiiga<0; // Tänään-sivulla ei ole nimipalkkia
 $("nhl").hidden=valittuLiiga!=0; $("muu").hidden=valittuLiiga==0;
 const odottaa=valittuLiiga>0&&!D.liigat[valittuLiiga-1].ladattu;
 if(odottaa){
  const i=valittuLiiga;
  $("muu").innerHTML='<p class="vihje">Ladataan…</p>';
  lataa(i).then(()=>{if(valittuLiiga==i) naytaLiiga();})
   .catch(()=>{if(valittuLiiga==i) $("muu").innerHTML='<p class="vihje">Tietojen haku epäonnistui. Päivitä sivu.</p>';});
 } else $("muu").innerHTML=valittuLiiga<0?tanaanHtml():valittuLiiga?liigaHtml(D.liigat[valittuLiiga-1]):"";
 selitaLyhenteet(valittuLiiga?$("muu"):$("nhl"));
 if(valittuLiiga>0&&!odottaa) vertaaLiigassa();
 if(valittuLiiga<0&&Date.now()-liveHaettu>25e3) setTimeout(haeLive,0);
 if(valittuLiiga>0&&!odottaa&&liigaSivu=="sarja"){
  vyohykkeet($("muu").querySelector(".rinnan"),Object.fromEntries(D.liigat[valittuLiiga-1].taulukot.flatMap(t=>t[1].map(r=>[r[0],r[4]]))));}
}
function vertaaLiigassa(){
 const l=D.liigat[valittuLiiga-1]; if(!$("lvert")) return;
 const x=l.joukkueet.find(r=>r[0]==$("va").value), y=l.joukkueet.find(r=>r[0]==$("vb").value);
 if(!x||!y) return;
 const voitot=r=>[...r[2]].filter(m=>m.toUpperCase()=="V").length;
 const rivi=(nimi,p,q,pieni)=>{const m=Math.max(p,q)||1, h=(a,b)=>a!=b&&(a>b)!=!!pieni?' class="paras"':"";
  return '<div class="mitta"><span>'+nimi+"</span><b"+h(p,q)+">"+p+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+h(q,p)+">"+q+"</b></div>";};
 const puoli=r=>"<div>"+merkki((l.logot||{})[r[0]])+"<b>"+esc(r[0])+"</b></div>";
 $("lvert").innerHTML='<div class="parivaljakko">'+puoli(x)+puoli(y)+"</div>"+rivi("Voitot (5 viime)",voitot(x),voitot(y))+rivi("Tehdyt / ottelu",x[3],y[3])+rivi("Päästetyt / ottelu",x[4],y[4],1);
}
document.addEventListener("change",e=>{if(e.target.id=="va"||e.target.id=="vb") vertaaLiigassa();});
document.addEventListener("click",e=>{
 const t=e.target.closest("[data-tahti]");
 if(t){const k=t.dataset.tahti; suosikit=suosikit.includes(k)?suosikit.filter(x=>x!=k):[...suosikit,k];
  try{localStorage.setItem("nhl-suosikit",JSON.stringify(suosikit));}catch(x){}
  naytaLiiga(); return;}
 const p=e.target.closest("[data-nimi]"); if(p) avaaLiigaPelaaja(p.dataset.nimi);
});
function avaaLiigaPelaaja(n){
 const l=D.liigat[valittuLiiga-1], loki=(l.lokit||{})[n]; if(!loki) return;
 const rivit=[...loki].reverse(), sum=i=>rivit.reduce((a,x)=>a+(parseFloat(x[i])||0),0), ka=i=>(sum(i)/rivit.length).toFixed(1);
 let h='<div class="pelaaja">'+(l.koris?av(n):"")+"<h2>"+esc(n)+"</h2></div>";
 if(l.koris) h+=laatat([["Minuutit",ka(2)],["Pisteet",ka(3)],["Levypallot",ka(4)],["Syötöt",ka(5)],["Riistot",ka(6)],["Torjunnat",ka(7)],["Menetykset",ka(8)],["Virheet",ka(12)]])
   +tbl("Viime pelit",["Päivä","Vastus","Min","Pisteet","Levyp.","Syötöt","Riistot","Torj.","Menet.","Heitot","3 p","Vapaah.","Virheet","+/-"],rivit);
 else if(l.kiekko) h+=tbl("Viimeisimmät maalit",["Päivä","Vastus",""],rivit);
 else h+=laatat([["Ottelut",rivit.length],["Maalit",sum(3)],["Syötöt",sum(4)],["Laukaukset",sum(5)],["Maalia kohti",sum(6)],["Rikkeet",sum(7)],["Keltaiset",sum(8)],["Punaiset",sum(9)]])
   +tbl("Ottelut",["Päivä","Vastus","Avaus","Maalit","Syötöt","Lauk.","Kohti","Rikkeet","Kelt.","Pun."],rivit);
 $("lpelaaja").innerHTML='<div data-linkki="pelaaja/'+encodeURIComponent(n)+'">'+KOPIOI+h+'<button class="sulje">Sulje pelaajakortti</button></div>';
 $("lpelaaja").scrollIntoView({behavior:"smooth"});
}
document.addEventListener("click",e=>{const b=e.target.closest("[data-liiga]"); if(b){valittuLiiga=+b.dataset.liiga; document.getElementById("seura").innerHTML=""; naytaLiiga();}});
naytaLiiga();
// Tietoa- ja Asetukset-painikkeet
function piirraAsetukset(){
 $("alkusivu").innerHTML=["Tänään",...SARJANIMET].map((n,i)=>'<option value="'+(i?att(n):"")+'"'+((i?n:"")==alkusivu?" selected":"")+">"+esc(n)+"</option>").join("");
 $("sarjavalinnat").innerHTML=SARJANIMET.map((n,i)=>'<button data-sarja="'+att(n)+'" aria-pressed="'+nakyy(i)+'">'+(nakyy(i)?"✓ ":"")+esc(n)+"</button>").join("");
 $("omatsuosikit").innerHTML=suosikit.length?suosikit.map(k=>'<button data-poista="'+att(k)+'" aria-label="Poista suosikki '+att(k)+'">'+esc(k.includes(":")?k.replace(":"," · "):"NHL · "+k)+" ✕</button>").join(""):'<p class="vihje">Ei vielä suosikkeja. Lisää tähdellä joukkueen sivulta.</p>';
}
document.querySelector(".sivunapit").addEventListener("click",e=>{
 const b=e.target.closest("[data-paneeli]"); if(!b) return;
 const auki_=$(b.dataset.paneeli).hidden;
 for(const x of document.querySelectorAll("[data-paneeli]")){const a=x==b&&auki_; x.setAttribute("aria-expanded",a); $(x.dataset.paneeli).hidden=!a;}
 $("paivitetty").textContent=D.pvm; piirraAsetukset();
});
$("alkusivu").onchange=e=>{alkusivu=e.target.value; tallenna("dc-alku",alkusivu);};
$("sarjavalinnat").addEventListener("click",e=>{
 const b=e.target.closest("[data-sarja]"); if(!b) return;
 const n=b.dataset.sarja; piilossa=piilossa.includes(n)?piilossa.filter(x=>x!=n):[...piilossa,n];
 tallenna("dc-piilossa",piilossa); naytaLiiga(); piirraAsetukset();
});
$("omatsuosikit").addEventListener("click",e=>{
 const b=e.target.closest("[data-poista]"); if(!b) return;
 suosikit=suosikit.filter(x=>x!=b.dataset.poista); tallenna("nhl-suosikit",suosikit);
 piirraOttelut(); valitseOttelu(); naytaLiiga(); piirraAsetukset();
});

// Puhelimella pyyhkäisy sarjan nimipalkin päältä vaihtaa sarjaa, muualta sarjan välilehteä.
// Tänään-sivulla välilehtiä ei ole, joten siellä pyyhkäisy vaihtaa aina sarjaa.
const paavalilehdet=()=>{const n=[...document.querySelectorAll("#paa,nav.paa")].find(x=>x.offsetParent); return n?[...n.querySelectorAll("button")]:[];};
const valittuNro=napit=>napit.findIndex(b=>b.getAttribute("aria-pressed")=="true");
function siirrySivu(suunta,liiga){
 const lehdet=paavalilehdet(), nyt=valittuNro(lehdet);
 if(!liiga){
  if(!lehdet[nyt+suunta]) return;
  lehdet[nyt+suunta].click();
 } else {
  const sarjat=[...$("liigat").querySelectorAll("button")], i=valittuNro(sarjat);
  if(!sarjat[i+suunta]) return;
  sarjat[i+suunta].click();
  // sama välilehti pysyy auki myös uudessa sarjassa
  const avaa=yritys=>{const l=paavalilehdet();
   if(l.length){if(l[nyt]) l[nyt].click();}
   else if(yritys<20&&valittuLiiga>=0) setTimeout(()=>avaa(yritys+1),100); // sarjan tiedot latautuvat vielä
  };
  if(nyt>=0) avaa(0);
  const valittu=$("liigat").querySelector('[aria-pressed="true"]');
  if(valittu) $("liigat").scrollTo({left:valittu.offsetLeft-$("liigat").offsetLeft-($("liigat").clientWidth-valittu.clientWidth)/2,behavior:"smooth"});
 }
 if(!liiga&&$("liigat").getBoundingClientRect().top<0) $("liigat").scrollIntoView();
 if(!matchMedia("(prefers-reduced-motion:reduce)").matches) sisalto().animate?.([{transform:"translateX("+suunta*48+"px)"},{transform:"none"}],{duration:180,easing:"ease-out"});
}
// sivulle vieritettävien kohtien (esim. leveät taulukot) päällä pyyhkäisy vierittää niitä, ei vaihda sivua
function vierittyySivulle(el){
 for(;el&&el!=document.body;el=el.parentElement)
  if(el.scrollWidth>el.clientWidth+2&&/(auto|scroll)/.test(getComputedStyle(el).overflowX)) return true;
 return false;
}
let veto=null;
const sisalto=()=>valittuLiiga==0?$("nhl"):$("muu");
function voiSiirtya(suunta,liiga){
 const napit=liiga?[...$("liigat").querySelectorAll("button")]:paavalilehdet();
 return !!napit[valittuNro(napit)+suunta];
}
function palauta(v){
 if(!v||!v.alue) return;
 v.alue.style.transition="transform .18s ease-out"; v.alue.style.transform="";
 setTimeout(()=>{v.alue.style.transition="";},200);
}
document.addEventListener("touchstart",e=>{
 const t=e.touches[0];
 // ruudun reunat jätetään selaimen omalle takaisin-eleelle
 veto=e.touches.length==1&&t.clientX>20&&t.clientX<innerWidth-20&&!e.target.closest("input,select,textarea,#liigat,.sivupaneeli")&&!vierittyySivulle(e.target)&&!(window.visualViewport?.scale>1.05)
  ?{x:t.clientX,y:t.clientY,aika:Date.now(),dx:0,alue:null,liiga:!!e.target.closest("#banneri")||!paavalilehdet().length}:null;
},{passive:true});
document.addEventListener("touchmove",e=>{
 if(!veto) return;
 if(e.touches.length>1){palauta(veto); veto=null; return;}
 const t=e.touches[0], dx=t.clientX-veto.x, dy=t.clientY-veto.y;
 if(!veto.alue){ // suunta päätetään heti ensimmäisistä pikseleistä; lievästi vino vetokin kelpaa
  const vaaka=Math.abs(dx)>=Math.abs(dy)*.8;
  if(Math.abs(dx)<10&&Math.abs(dy)<10){if(vaaka&&Math.abs(dx)>3&&e.cancelable) e.preventDefault(); return;}
  if(!vaaka){veto=null; return;}
  veto.alue=veto.liiga&&e.target.closest("#banneri")?$("banneri"):sisalto();
 }
 if(e.cancelable) e.preventDefault();
 veto.dx=dx;
 veto.alue.style.transform="translate3d("+(voiSiirtya(dx<0?1:-1,veto.liiga)?dx:dx/5)+"px,0,0)";
},{passive:false});
document.addEventListener("touchcancel",()=>{palauta(veto); veto=null;},{passive:true});
document.addEventListener("touchend",()=>{
 const v=veto; veto=null;
 if(!v||!v.alue) return;
 const matka=Math.abs(v.dx), suunta=v.dx<0?1:-1;
 // riittää joko selvä veto tai lyhyt nopea näpäytys
 if((matka>50||(matka>20&&matka/(Date.now()-v.aika)>.25))&&voiSiirtya(suunta,v.liiga)){v.alue.style.transform=""; siirrySivu(suunta,v.liiga);}
 else palauta(v);
},{passive:true});

// Teeman valinta. Muistetaan tässä selaimessa.
const TEEMAT=[["musta","Musta","#0b0d10"],["jaa","Jää","#eef3f8"],["areena","Areena","#14244d"],["nurmi","Nurmi","#12372a"]];
let teema="musta";
try{teema=localStorage.getItem("dc-teema")||"musta";}catch(x){}
// NHL:n logoista on omat versiot vaalealle ja tummalle taustalle.
function sovitaLogot(){
 const v=teema=="jaa";
 for(const k of document.querySelectorAll('img[src*="nhle.com/logos/nhl/svg/"]')){
  if(k.closest(".duo .tulos,.liigat,.banneri")) continue;
  const u=k.getAttribute("src"), uusi=u.replace(v?"_dark.svg":"_light.svg",v?"_light.svg":"_dark.svg");
  if(uusi!=u) k.src=uusi;
 }
}
function asetaTeema(t){
 teema=TEEMAT.some(x=>x[0]==t)?t:"musta";
 document.documentElement.dataset.teema=teema;
 $("teemat").innerHTML=TEEMAT.map(([k,n,v])=>'<button data-vari="'+k+'" aria-pressed="'+(k==teema)+'"><i style="background:'+v+'"></i>'+n+"</button>").join("");
 sovitaLogot();
}
$("teemat").addEventListener("click",e=>{const b=e.target.closest("[data-vari]"); if(!b) return;
 asetaTeema(b.dataset.vari); try{localStorage.setItem("dc-teema",teema);}catch(x){}});
asetaTeema(teema);
new MutationObserver(sovitaLogot).observe(document.body,{childList:true,subtree:true});
// Selaimen Takaisin-nappi: jokainen avattu näkymä jää historiaan.
const PANEELIT=["seura","yoavattu","tulos","lpelaaja"];
const tila=()=>({l:valittuLiiga,s:liigaSivu,p:liigaPeli,t:liigaTulos,h:location.hash,o:$("ottelu").value,
 k:PANEELIT.map(i=>$(i)?$(i).innerHTML:""),y:scrollY});
const sama=(a,b)=>!!a&&JSON.stringify({...a,y:0})==JSON.stringify({...b,y:0});
// ---- Jokaisella näkymällä on oma osoite, jonka voi lähettää eteenpäin ----
const slug=n=>n.toLowerCase().replaceAll(" ","-");
const SIVUT=["tulokset","ottelut","vertailu","suosikit","sarja","joukkueet","kuri","pelaajat"];
function osoite(){
 const paneeli=v=>document.querySelector(v+" [data-linkki]")?.dataset.linkki, enc=encodeURIComponent;
 if(valittuLiiga<0) return location.pathname+location.search;
 let loppu=paneeli("#seura");
 if(!valittuLiiga){
  loppu=loppu||(nhlSivu=="yo"&&paneeli("#yoavattu"))||(nhlSivu=="haku"&&paneeli("#tulos"));
  const o=tulevat[$("ottelu").value];
  if(!loppu&&nhlSivu=="vertailu"&&o) loppu="vs/"+enc(o[1]+"|"+o[2]);
  return "#"+nhlSivu+(loppu?"/"+loppu:"");
 }
 loppu=loppu||paneeli("#lpelaaja")||(liigaSivu=="tulokset"&&liigaTulos?"ottelu/"+enc(liigaTulos):"")||(liigaSivu=="ottelut"&&liigaPeli?"vs/"+enc(liigaPeli):"");
 return "#"+slug(D.liigat[valittuLiiga-1].nimi)+"/"+liigaSivu+(loppu?"/"+loppu:"");
}
async function avaaOsoite(){
 const hash=location.hash; let osat;
 try{osat=hash.slice(1).split("/").map(decodeURIComponent);}catch(e){osat=[];}
 const i=D.liigat.findIndex(l=>slug(l.nimi)==osat[0])+1;
 $("seura").innerHTML="";
 if(i){
  const [,sivu,laji,avain]=osat;
  valittuLiiga=i; liigaSivu=SIVUT.includes(sivu)?sivu:"tulokset";
  liigaTulos=laji=="ottelu"?avain:""; liigaPeli=laji=="vs"?avain:"";
  try{await lataa(i);}catch(e){}
  if(valittuLiiga!=i) return;
  naytaLiiga();
  if(D.liigat[i-1].ladattu){
   if(laji=="joukkue") liigaSeura(D.liigat[i-1],avain);
   if(laji=="pelaaja") avaaLiigaPelaaja(avain);
  }
 } else if(nimike[osat[0]]){
  const [,laji,avain]=osat;
  valittuLiiga=0; naytaLiiga(); nayta();
  if(laji=="joukkue"&&D.j[avain]) nhlSeura(avain);
  if(laji=="ottelu"){const g=D.yo.pelit.find(g=>g[0]==avain); if(g) nhlRaportti(g);}
  if(laji=="vs"){history.replaceState(history.state,"","#vertailu"); nayta(); const k=tulevat.findIndex(o=>o[1]+"|"+o[2]==avain); if(k>=0){$("ottelu").value=k; valitseOttelu();}}
  if(laji=="pelaaja"){
   const p=D.pel.find(x=>x[8]==avain);
   if(p){await karttaHaku; $("haku").value=p[0]; nhlPelaaja(p);}
  }
 } else {valittuLiiga=-1; naytaLiiga();}
 history.replaceState(tila(),"",hash.replace(/^#ottelut\/vs/,"#vertailu/vs")||location.pathname+location.search);
}
// laukaisukartat haetaan taustalla, jotta etusivu aukeaa ilman niitä
D.kartta={};
const karttaHaku=fetch("data/kartta.json?v="+D.versio).then(r=>r.ok?r.json():{}).then(k=>{D.kartta=k;}).catch(()=>{});
document.addEventListener("click",e=>{
 const k=e.target.closest(".kopioi"); if(!k) return;
 navigator.clipboard.writeText(location.href).then(()=>k.textContent="Linkki kopioitu ✓",()=>k.textContent="Kopioi osoite osoiteriviltä");
});
history.scrollRestoration="manual";
if(!location.hash) history.replaceState(tila(),"");
document.addEventListener("click",()=>{
 const ennen=tila();
 if(history.state) history.replaceState({...history.state,y:ennen.y},"");
 setTimeout(()=>{
  const nyt=tila();
  if(!history.state) history.replaceState(nyt,"",osoite());  // välilehti teki jo uuden merkinnän
  else if(!sama(ennen,nyt)) history.pushState(nyt,"",osoite());
 },60);
},true);
window.addEventListener("popstate",async e=>{
 const t=e.state;
 // osoite vaihtui käsin tai linkistä: odotetaan hetki, ettei kyse ole sivun omasta painalluksesta
 if(!t){setTimeout(()=>{if(!history.state) avaaOsoite();},150); return;}
 if(t.l>0) try{await lataa(t.l);}catch(x){}
 valittuLiiga=t.l; liigaSivu=t.s; liigaPeli=t.p; liigaTulos=t.t;
 naytaLiiga(); nayta();
 if(t.o!==""){$("ottelu").value=t.o; valitseOttelu();}
 PANEELIT.forEach((i,n)=>{if($(i)) $(i).innerHTML=t.k[n];});
 requestAnimationFrame(()=>scrollTo({top:t.y,behavior:"instant"}));
});
if(location.hash) avaaOsoite();
// merkki turvatarkistukselle: koko ohjelma ajettiin virheittä
document.body.dataset.valmis="1";
"""

# Pitkät seuranimet lyhennetään, jotta ne mahtuvat yhdelle riville puhelimellakin.
LYHYET = {
    # NBA
    **{n: n.split()[-1] for n in (
        "Atlanta Hawks", "Boston Celtics", "Brooklyn Nets", "Charlotte Hornets", "Chicago Bulls",
        "Cleveland Cavaliers", "Dallas Mavericks", "Denver Nuggets", "Detroit Pistons",
        "Golden State Warriors", "Houston Rockets", "Indiana Pacers", "LA Clippers",
        "Los Angeles Lakers", "Memphis Grizzlies", "Miami Heat", "Milwaukee Bucks",
        "Minnesota Timberwolves", "New Orleans Pelicans", "New York Knicks", "Oklahoma City Thunder",
        "Orlando Magic", "Philadelphia 76ers", "Phoenix Suns", "Sacramento Kings",
        "San Antonio Spurs", "Toronto Raptors", "Utah Jazz", "Washington Wizards")},
    "Portland Trail Blazers": "Blazers", "Minnesota Timberwolves": "Wolves",
    # Valioliiga
    "AFC Bournemouth": "Bournemouth", "Brighton & Hove Albion": "Brighton", "Coventry City": "Coventry",
    "Crystal Palace": "C. Palace", "Hull City": "Hull", "Ipswich Town": "Ipswich", "Leeds United": "Leeds",
    "Manchester City": "Man City", "Manchester United": "Man United", "Newcastle United": "Newcastle",
    "Nottingham Forest": "Nottingham", "Tottenham Hotspur": "Tottenham",
    # La Liga, Serie A
    "Athletic Club": "Athletic", "Atlético Madrid": "Atlético", "Racing Santander": "Racing",
    "Rayo Vallecano": "Rayo", "AC Milan": "Milan", "AS Roma": "Roma", "Internazionale": "Inter",
    # Bundesliga
    "1. FC Union Berlin": "Union Berlin", "Bayer Leverkusen": "Leverkusen", "Bayern Munich": "Bayern",
    "Borussia Dortmund": "Dortmund", "Borussia Mönchengladbach": "Gladbach",
    "Eintracht Frankfurt": "Frankfurt", "FC Augsburg": "Augsburg", "FC Cologne": "Köln",
    "Hamburg SV": "Hamburg", "RB Leipzig": "Leipzig", "SC Freiburg": "Freiburg",
    "SC Paderborn 07": "Paderborn", "SV Elversberg": "Elversberg", "Schalke 04": "Schalke",
    "TSG Hoffenheim": "Hoffenheim", "VfB Stuttgart": "Stuttgart", "Werder Bremen": "Bremen",
    # ESPN:n kirjoitusvirhe stadionin nimessä
    "El Sardineros": "El Sardinero",
    # Ligue 1
    "AJ Auxerre": "Auxerre", "AS Monaco": "Monaco", "Le Havre AC": "Le Havre",
    "Paris Saint-Germain": "PSG", "Stade Rennais": "Rennes",
}


# nämä ovat etusivun mukana, muu sarjan tieto haetaan vasta kun sarja avataan
KEVYET = ("nimi", "koris", "kiekko", "polku", "logo", "logot", "paiva", "tulevat")


def jaa_tiedostoihin(data):
    """Raskaat tiedot omiin tiedostoihinsa data-kansioon."""
    os.makedirs("data", exist_ok=True)

    def kirjoita(nimi, sisalto):
        with open(os.path.join("data", nimi), "w", encoding="utf-8") as f:
            json.dump(sisalto, f)

    for i, liiga in enumerate(data["liigat"], 1):
        kirjoita(f"liiga{i}.json", {k: v for k, v in liiga.items() if k not in KEVYET})
    data["liigat"] = [{k: liiga[k] for k in KEVYET if k in liiga} for liiga in data["liigat"]]
    kirjoita("kartta.json", data.pop("kartta"))
    data["versio"] = int(time.time())  # estää selainta käyttämästä vanhoja tiedostoja


def tarkista_tiedot(data):
    """Turvatarkistus: palauttaa listan puutteista, joiden takia sivua ei pidä julkaista."""
    viat = []
    if len(data["sarja"]) < 32:
        viat.append(f"NHL: sarjataulukossa vain {len(data['sarja'])} joukkuetta")
    if len(data["rosterit"]) < 30:
        viat.append(f"NHL: kokoonpano vain {len(data['rosterit'])} joukkueelta")
    if not data["pel"] or not data["mv"]:
        viat.append("NHL: pelaaja- tai maalivahtitilastot puuttuvat")
    liigat = {l["nimi"]: l for l in data["liigat"]}
    for nimi, _ in LIIGAT:  # Liigaa ei tarkisteta, sen tiedot ovat muutenkin vajaat
        l = liigat.get(nimi, {})
        rivit = [r for _, lohko in l.get("taulukot", []) for r in lohko]
        if len(rivit) < 18:
            viat.append(f"{nimi}: sarjataulukko puuttuu tai on vajaa")
            continue
        # kauden alussa ja tauolla pelaajatietoja ei vielä ole
        pelattu = max(r[3][0] + r[3][1] if l["koris"] else r[3][0] for r in rivit)
        if pelattu >= 3:
            if len(l.get("joukkueet", [])) < 0.8 * len(rivit):
                viat.append(f"{nimi}: kauden tilastot puuttuvat")
            if sum(1 for r in l.get("rosterit", {}).values() if r) < 0.8 * len(rivit):
                viat.append(f"{nimi}: kokoonpanoja puuttuu")
    return viat


def tarkista_sivu(polku):
    """Avaa sivun näkymättömässä selaimessa. Jos sivun ohjelma kaatuu, sitä ei julkaista."""
    selain = next((x for x in map(shutil.which, ("google-chrome", "chromium", "chromium-browser")) if x), None)
    if not selain:
        print("Selainta ei löytynyt, sivun avaustesti ohitettiin")
        return
    try:
        dom = subprocess.run(
            [selain, "--headless=new", "--no-sandbox", "--disable-gpu", "--dump-dom",
             "--host-resolver-rules=MAP * ~NOTFOUND",  # kuvia ei tarvitse ladata testissä
             "file://" + os.path.abspath(polku)],
            capture_output=True, text=True, timeout=90).stdout
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Sivun avaustesti ei käynnistynyt ({e})")
        return
    if "<body" not in dom:
        print("Sivun avaustesti ei antanut tulosta, ohitettiin")
    elif 'data-valmis="1"' not in dom:
        os.remove(polku)
        raise SystemExit("Sivun ohjelma kaatui testissä, vanha sivu säilyy.")
    else:
        print("Sivun avaustesti OK")


def lyhenna(x):
    """Vaihtaa lyhyet nimet koko tietorakenteeseen, myös avaimiin (myös muotoon pvm|joukkue)."""
    if isinstance(x, dict):
        return {lyhenna(k): lyhenna(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [lyhenna(v) for v in x]
    if isinstance(x, str):
        alku, viiva, loppu = x.rpartition("|")
        return alku + viiva + LYHYET.get(loppu, loppu)
    return x


def rakenna(data_js):
    """Yhdistää pohjan, tyylit ja skriptin yhdeksi index.html-sivuksi."""
    return (POHJA.replace("__TYYLI__", TYYLI).replace("__SKRIPTI__", SKRIPTI)
            .replace("__NIMI__", SIVUSTO).replace("__DATA__", data_js))


if __name__ == "__main__":
    main()
