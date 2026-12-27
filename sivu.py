import json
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


def sekunnit(aika):
    m, s = aika.split(":")
    return int(m) * 60 + int(s)


def torjunta(pelit):
    """Torjuntaprosentti listasta (torjunnat, kohti tulleet laukaukset)."""
    laukaukset = sum(p[1] for p in pelit)
    return round(100 * sum(p[0] for p in pelit) / laukaukset, 1) if laukaukset else None


def tulevat_ottelut():
    ottelut = []
    try:
        viikko = hae(f"/schedule/{date.today().isoformat()}").get("gameWeek", [])
    except Exception as e:
        print(f"Tulevien otteluiden haku epäonnistui ({e})")
        return ottelut
    for paiva in viikko:
        for peli in paiva.get("games", []):
            if peli.get("gameType") in (2, 3) and peli.get("gameState") in ("FUT", "PRE"):
                ottelut.append([peli["startTimeUTC"],
                                peli["homeTeam"]["abbrev"], peli["awayTeam"]["abbrev"]])
    return sorted(ottelut)


def main():
    joukkueet = defaultdict(list)  # (tehdyt, päästetyt, omat lauk., vast. lauk.)
    pelaajat = {}                  # id -> [nimi, joukkue, pelit, laukaukset]
    vahdit = {}                    # id -> maalivahdin tiedot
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
                    pelanneet = [g for g in tiedot.get("goalies", [])
                                 if sekunnit(g.get("toi", "0:00")) > 0]
                    for g in pelanneet:
                        v = vahdit.setdefault(g["playerId"], {
                            "nimi": g["name"]["default"], "j": "", "voitot": 0,
                            "paastetyt": 0, "aika": 0, "nolla": 0, "pelit": []})
                        paastetyt = g.get("goalsAgainst", 0)
                        v["j"] = oma["abbrev"]
                        v["voitot"] += g.get("decision") == "W"
                        v["paastetyt"] += paastetyt
                        v["aika"] += sekunnit(g["toi"])
                        v["nolla"] += len(pelanneet) == 1 and paastetyt == 0
                        kohti = g.get("shotsAgainst", 0)
                        v["pelit"].append((kohti - paastetyt, kohti))
                nahdyt.add(peli["id"])
            except Exception as e:
                print(f"Ottelu {peli['id']} epäonnistui ({e})")
                virheet += 1
            time.sleep(0.2)

    if not nahdyt or virheet > 20:
        raise SystemExit(f"Haku epäonnistui ({virheet} virhettä), vanha sivu säilyy.")

    ka = lambda o, k: round(sum(p[k] for p in o) / len(o), 2)
    data = {"pvm": date.today().strftime("%d.%m.%Y"), "j": {}, "top": {},
            "mv": [], "tulevat": tulevat_ottelut()}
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
    data["mv"].sort(key=lambda r: r[4] or 0, reverse=True)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(SIVU.replace("__DATA__", js))
    print(f"Valmis: {len(nahdyt)} ottelua")


SIVU = """<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NHL-tilastot</title><style>
:root{color-scheme:light dark;--bg:#eef2f8;--kortti:#fff;--teksti:#14213d;--viiva:#dde3ee}
@media(prefers-color-scheme:dark){:root{--bg:#0b1220;--kortti:#17223a;--teksti:#e8eefc;--viiva:#2a3756}}
body{font-family:system-ui,sans-serif;max-width:1200px;margin:auto;padding:12px;background:var(--bg);color:var(--teksti)}
h1{background:linear-gradient(120deg,#0a3d91,#c8102e);color:#fff;padding:18px;border-radius:14px;margin:0}
h2{font-size:18px;border-left:5px solid #c8102e;padding-left:8px}
h3{font-size:15px;margin:8px 0}
.vieri{overflow-x:auto;margin-bottom:24px}
table{width:100%;border-collapse:collapse;background:var(--kortti);border-radius:12px;overflow:hidden;font-size:15px}
td,th{padding:8px 6px;border-bottom:1px solid var(--viiva);text-align:right}
th{background:#0a3d91;color:#fff}
td:first-child,th:first-child{text-align:left}
img{width:28px;height:28px;background:#fff;border-radius:50%;padding:2px;vertical-align:middle;margin-right:6px}
.paras{background:#1f9d5533;font-weight:700}
select{font-size:18px;padding:8px;width:48%;border-radius:10px;border:2px solid #0a3d91}
#ottelu{width:100%;margin-bottom:8px}
.rinnan{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:0 20px;align-items:start}
.rinnan>*{min-width:0}
#top{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,270px),1fr));gap:0 16px}
#top>*{min-width:0}
</style></head><body>
<h1>NHL-tilastot</h1><p id="pvm"></p>
<h2>Tulevien otteluiden vertailu</h2>
<select id="ottelu"></select>
<select id="a" aria-label="Kotijoukkue"></select> <select id="b" aria-label="Vierasjoukkue"></select>
<div class="vieri"><table id="vert"></table></div>
<div id="vertlisa" class="rinnan"></div>
<div class="rinnan"><section><h2>Vire ja puolustus (10 peliä)</h2><div class="vieri"><table id="joukkueet"></table></div></section>
<section><h2>Maalivahdit (väh. 5 ottelua)</h2><div class="vieri"><table id="vahdit"></table></div></section></div>
<h2>Joukkueiden top 5 laukojat</h2><div id="top"></div>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const solu=c=>D.j[c]?'<img alt="" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(c)+'_light.svg">'+esc(c):esc(c===null?"-":c);
const rivitHtml=rivit=>rivit.map((r,i)=>"<tr>"+r.map(c=>(i?"<td>":"<th>")+solu(c)+(i?"</td>":"</th>")).join("")+"</tr>").join("");
const taulu=(id,rivit)=>$(id).innerHTML=rivitHtml(rivit);
const lohko=(otsikko,rivit)=>"<h3>"+esc(otsikko)+'</h3><div class="vieri"><table>'+rivitHtml(rivit)+"</table></div>";
const laukojat=j=>[["Pelaaja","Pelit","Lauk/ott"],...(D.top[j]||[])];
const nimet=Object.keys(D.j).sort();
$("pvm").textContent="Päivitetty "+D.pvm+". Tilastot viimeisiltä 90 päivältä.";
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
 $("vertlisa").innerHTML=[a,b].map(j=>"<div>"+
  lohko(j+": top 5 laukojat",laukojat(j))+
  lohko(j+": maalivahdit",[["Maalivahti","Ott","Torj-%","PM/ott","Viim. 5"],
   ...D.mv.filter(m=>m[1]==j).sort((p,q)=>q[2]-p[2]).map(m=>[m[0],m[2],m[4],m[5],m[7]])])+"</div>"
 ).join("");
}
const tulevat=D.tulevat.filter(o=>D.j[o[1]]&&D.j[o[2]]);
const aika=t=>new Date(t).toLocaleString("fi-FI",{weekday:"short",day:"numeric",month:"numeric",hour:"2-digit",minute:"2-digit"});
$("ottelu").innerHTML=tulevat.length
 ?tulevat.map((o,i)=>'<option value="'+i+'">'+esc(aika(o[0])+"  "+o[1]+" - "+o[2])+"</option>").join("")
 :"<option>Ei tulevia otteluita, valitse joukkueet alta</option>";
function valitseOttelu(){
 const o=tulevat[$("ottelu").value];
 if(o){$("a").value=o[1];$("b").value=o[2];}
 vertaa();
}
$("ottelu").onchange=valitseOttelu;
$("a").onchange=$("b").onchange=vertaa;
valitseOttelu();
taulu("joukkueet",[["Joukkue","Voitot","PM","Vast. lauk"],...[...nimet].sort((a,b)=>D.j[b].v-D.j[a].v).map(n=>[n,D.j[n].v+"/"+D.j[n].n,D.j[n].pm,D.j[n].vl])]);
$("top").innerHTML=nimet.map(j=>"<div><h3>"+solu(j)+'</h3><div class="vieri"><table>'+rivitHtml(laukojat(j))+"</table></div></div>").join("");
taulu("vahdit",[["Maalivahti","Joukkue","Ott","V","Torj-%","PM/ott","NP"],...D.mv.filter(m=>m[2]>=5).map(m=>m.slice(0,7))]);
</script></body></html>"""

if __name__ == "__main__":
    main()
