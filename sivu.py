import json
import ssl
import timeimport json
import ssl
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta

API = "https://api-web.nhle.com/v1"
PAIVIA = 90
MIN_PELIT = 10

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


def main():
    joukkueet = defaultdict(list)  # (tehdyt, päästetyt, omat lauk., vast. lauk.)
    pelaajat = {}                  # id -> [nimi, joukkue, pelit, laukaukset]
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
                box = hae(f"/gamecenter/{peli['id']}/boxscore")
                koti, vieras = box["homeTeam"], box["awayTeam"]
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
                nahdyt.add(peli["id"])
            except Exception as e:
                print(f"Ottelu {peli['id']} epäonnistui ({e})")
                virheet += 1
            time.sleep(0.2)

    if not nahdyt or virheet > 20:
        raise SystemExit(f"Haku epäonnistui ({virheet} virhettä), vanha sivu säilyy.")

    ka = lambda o, k: round(sum(p[k] for p in o) / len(o), 2)
    data = {"pvm": date.today().strftime("%d.%m.%Y"), "j": {}, "p": []}
    for j, o in joukkueet.items():
        v = o[-10:]
        data["j"][j] = {"v": sum(p[0] > p[1] for p in v), "n": len(v),
                        "tm": ka(v, 0), "pm": ka(v, 1), "l": ka(v, 2), "vl": ka(v, 3)}
    for nimi, j, n, l in pelaajat.values():
        if n >= MIN_PELIT:
            data["p"].append([nimi, j, n, round(l / n, 2)])
    data["p"].sort(key=lambda r: r[3], reverse=True)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(SIVU.replace("__DATA__", js))
    print(f"Valmis: {len(nahdyt)} ottelua")


SIVU = """<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NHL-tilastot</title><style>
:root{color-scheme:light dark;--bg:#eef2f8;--kortti:#fff;--teksti:#14213d;--viiva:#dde3ee}
@media(prefers-color-scheme:dark){:root{--bg:#0b1220;--kortti:#17223a;--teksti:#e8eefc;--viiva:#2a3756}}
body{font-family:system-ui,sans-serif;max-width:600px;margin:auto;padding:12px;background:var(--bg);color:var(--teksti)}
h1{background:linear-gradient(120deg,#0a3d91,#c8102e);color:#fff;padding:18px;border-radius:14px;margin:0}
h2{font-size:18px;border-left:5px solid #c8102e;padding-left:8px}
table{width:100%;border-collapse:collapse;margin-bottom:24px;background:var(--kortti);border-radius:12px;overflow:hidden;font-size:15px}
td,th{padding:8px 6px;border-bottom:1px solid var(--viiva);text-align:right}
th{background:#0a3d91;color:#fff}
td:first-child,th:first-child{text-align:left}
img{width:28px;height:28px;background:#fff;border-radius:50%;padding:2px;vertical-align:middle;margin-right:6px}
.paras{background:#1f9d5533;font-weight:700}
select{font-size:18px;padding:8px;width:48%;border-radius:10px;border:2px solid #0a3d91}
</style></head><body>
<h1>NHL-tilastot</h1><p id="pvm"></p>
<h2>Vertailu</h2><select id="a"></select> <select id="b"></select><table id="vert"></table>
<h2>Vire ja puolustus (10 peliä)</h2><table id="joukkueet"></table>
<h2>Laukaukset per pelaaja</h2><table id="pelaajat"></table>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const solu=c=>D.j[c]?'<img alt="" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(c)+'_light.svg">'+esc(c):esc(c);
const taulu=(id,rivit)=>$(id).innerHTML=rivit.map((r,i)=>"<tr>"+r.map(c=>(i?"<td>":"<th>")+solu(c)+(i?"</td>":"</th>")).join("")+"</tr>").join("");
const nimet=Object.keys(D.j).sort();
$("pvm").textContent="Päivitetty "+D.pvm;
for(const id of ["a","b"]) $(id).innerHTML=nimet.map(n=>"<option>"+esc(n)+"</option>").join("");
$("b").selectedIndex=1;
function vertaa(){
 const a=$("a").value,b=$("b").value,x=D.j[a],y=D.j[b];
 taulu("vert",[["",a,b],["Voitot",x.v+"/"+x.n,y.v+"/"+y.n],["Maalit",x.tm,y.tm],["Päästetyt",x.pm,y.pm],["Laukaukset",x.l,y.l],["Vast. laukaukset",x.vl,y.vl]]);
 [...$("vert").rows].slice(1).forEach((tr,i)=>{
  const k=["v","tm","pm","l","vl"][i], pieni=k=="pm"||k=="vl";
  const p=k=="v"?x.v/x.n:x[k], q=k=="v"?y.v/y.n:y[k];
  if(p!=q) tr.cells[(p>q)!=pieni?1:2].className="paras";
 });
}
$("a").onchange=$("b").onchange=vertaa; vertaa();
taulu("joukkueet",[["Joukkue","Voitot","PM","Vast. lauk"],...nimet.sort((a,b)=>D.j[b].v-D.j[a].v).map(n=>[n,D.j[n].v+"/"+D.j[n].n,D.j[n].pm,D.j[n].vl])]);
taulu("pelaajat",[["Pelaaja","Joukkue","Pelit","Lauk/ott"],...D.p.slice(0,30)]);
</script></body></html>"""

main()

import urllib.request
from collections import defaultdict
from datetime import date, timedelta

API = "https://api-web.nhle.com/v1"
PAIVIA = 90
MIN_PELIT = 10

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


def main():
    joukkueet = defaultdict(list)  # (tehdyt, päästetyt, omat lauk., vast. lauk.)
    pelaajat = {}                  # id -> [nimi, joukkue, pelit, laukaukset]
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
                box = hae(f"/gamecenter/{peli['id']}/boxscore")
                koti, vieras = box["homeTeam"], box["awayTeam"]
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
                nahdyt.add(peli["id"])
            except Exception as e:
                print(f"Ottelu {peli['id']} epäonnistui ({e})")
                virheet += 1
            time.sleep(0.2)

    if not nahdyt or virheet > 20:
        raise SystemExit(f"Haku epäonnistui ({virheet} virhettä), vanha sivu säilyy.")

    ka = lambda o, k: round(sum(p[k] for p in o) / len(o), 2)
    data = {"pvm": date.today().strftime("%d.%m.%Y"), "j": {}, "p": []}
    for j, o in joukkueet.items():
        v = o[-10:]
        data["j"][j] = {"v": sum(p[0] > p[1] for p in v), "n": len(v),
                        "tm": ka(v, 0), "pm": ka(v, 1), "l": ka(v, 2), "vl": ka(v, 3)}
    for nimi, j, n, l in pelaajat.values():
        if n >= MIN_PELIT:
            data["p"].append([nimi, j, n, round(l / n, 2)])
    data["p"].sort(key=lambda r: r[3], reverse=True)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(SIVU.replace("__DATA__", js))
    print(f"Valmis: {len(nahdyt)} ottelua")


SIVU = """<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NHL-tilastot</title><style>
:root{color-scheme:light dark}
body{font-family:system-ui,sans-serif;max-width:600px;margin:auto;padding:16px}
table{width:100%;border-collapse:collapse;margin-bottom:24px}
td,th{padding:6px 4px;border-bottom:1px solid #8884;text-align:right}
td:first-child,th:first-child{text-align:left}
select{font-size:18px;padding:8px;width:48%}
</style></head><body>
<h1>NHL-tilastot</h1><p id="pvm"></p>
<h2>Vertailu</h2><select id="a"></select> <select id="b"></select><table id="vert"></table>
<h2>Vire ja puolustus (10 peliä)</h2><table id="joukkueet"></table>
<h2>Laukaukset per pelaaja</h2><table id="pelaajat"></table>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const taulu=(id,rivit)=>$(id).innerHTML=rivit.map((r,i)=>"<tr>"+r.map(c=>(i?"<td>":"<th>")+esc(c)+(i?"</td>":"</th>")).join("")+"</tr>").join("");
const nimet=Object.keys(D.j).sort();
$("pvm").textContent="Päivitetty "+D.pvm;
for(const id of ["a","b"]) $(id).innerHTML=nimet.map(n=>"<option>"+esc(n)+"</option>").join("");
$("b").selectedIndex=1;
function vertaa(){
 const a=$("a").value,b=$("b").value,x=D.j[a],y=D.j[b];
 taulu("vert",[["",a,b],["Voitot",x.v+"/"+x.n,y.v+"/"+y.n],["Maalit",x.tm,y.tm],["Päästetyt",x.pm,y.pm],["Laukaukset",x.l,y.l],["Vast. laukaukset",x.vl,y.vl]]);
}
$("a").onchange=$("b").onchange=vertaa; vertaa();
taulu("joukkueet",[["Joukkue","Voitot","PM","Vast. lauk"],...nimet.sort((a,b)=>D.j[b].v-D.j[a].v).map(n=>[n,D.j[n].v+"/"+D.j[n].n,D.j[n].pm,D.j[n].vl])]);
taulu("pelaajat",[["Pelaaja","Joukkue","Pelit","Lauk/ott"],...D.p.slice(0,30)]);
</script></body></html>"""

main()
