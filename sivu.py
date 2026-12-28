import json
import ssl
import time
import urllib.error
import urllib.parse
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


def erikoistilanteet():
    """Yli- ja alivoimaprosentit koko runkosarjalta: [joukkue, YV-%, AV-%]."""
    vuosi = date.today().year - (date.today().month < 9)
    ehto = {"cayenneExp": f"seasonId={vuosi}{vuosi + 1} and gameTypeId=2"}
    jarjestys = dict(ehto, isAggregate="false", isGame="false", start=0, limit=50,
                     sort='[{"property":"teamId","direction":"ASC"}]')
    try:
        lyhenteet = {t["teamName"]["default"]: t["teamAbbrev"]["default"]
                     for t in hae("/standings/now")["standings"]}
    except Exception as e:
        print(f"Yli- ja alivoima: joukkuelyhenteiden haku epäonnistui ({e})")
        return []
    for haku in (ehto, jarjestys):
        url = ("https://api.nhle.com/stats/rest/en/team/summary?"
               + urllib.parse.urlencode(haku, quote_via=urllib.parse.quote))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20, context=CTX) as vastaus:
                rivit = json.load(vastaus)["data"]
            tulos = [[lyhenteet[t["teamFullName"]], round(100 * t["powerPlayPct"], 1),
                      round(100 * t["penaltyKillPct"], 1)]
                     for t in rivit if t["teamFullName"] in lyhenteet]
            print(f"Yli- ja alivoima: {len(tulos)} joukkuetta")
            if tulos:
                return tulos
        except urllib.error.HTTPError as e:
            viesti = e.read().decode("utf-8", "replace")[:300]
            print(f"Yli- ja alivoimatilastojen haku epäonnistui ({e}): {viesti}")
        except Exception as e:
            print(f"Yli- ja alivoimatilastojen haku epäonnistui ({e})")
    return []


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
                             p.get("goals", 0), p.get("assists", 0)))
                    pelipaivat[oma["abbrev"]].add(pvm)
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
            "mv": [], "tulevat": tulevat_ottelut(kokoonpanot, pelipaivat),
            "k": kokoonpanot, "sarja": sarjataulukko(), "porssi": pisteporssi(joukkueet),
            "erikois": erikoistilanteet()}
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
        data["pel"].append([
            nimi, j, n, round(l / n, 2), round(sum(x[3] + x[4] for x in pelit) / n, 2),
            pelit[-10:], round(sum(x[2] for x in viisi) / len(viisi), 2),
            round(sum(x[3] + x[4] for x in viisi) / len(viisi), 2)])
    data["tulokset"] = tulokset
    data["mv"].sort(key=lambda r: r[4] or 0, reverse=True)
    js = json.dumps(data).replace("<", "\\u003c")
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(SIVU.replace("__DATA__", js))
    print(f"Valmis: {len(nahdyt)} ottelua")


SIVU = """<!doctype html><html lang="fi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NHL-tilastot</title><link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;--bg:#f2f6fa;--kortti:#fff;--teksti:#0d1b2a;--himmea:#5d6b7c;--viiva:#e3eaf2;--a:#1857d6;--b:#d62839}
@media(prefers-color-scheme:dark){:root{--bg:#0a111c;--kortti:#121c2c;--teksti:#e9f0fa;--himmea:#93a3b8;--viiva:#223047;--a:#5b8cff;--b:#ff5d6c}}
body{font:16px/1.4 Barlow,system-ui,sans-serif;max-width:1100px;margin:auto;padding:16px;background:var(--bg);color:var(--teksti)}
h1,h2,h3,.luku{font-family:'Barlow Condensed',system-ui,sans-serif;font-weight:700}
h1{font-size:40px;margin:0;border-bottom:6px solid var(--b);box-shadow:0 3px 0 var(--a);padding-bottom:6px}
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
#top{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,270px),1fr));gap:0 16px}
.rinnan>*,#top>*{min-width:0}
</style></head><body>
<h1>NHL-tilastot</h1><p id="pvm"></p>
<nav id="paa"></nav><nav id="ala"></nav>
<section id="s-ottelut">
<h2>Tulevien otteluiden vertailu</h2>
<select id="ottelu"></select>
<select id="a" aria-label="Kotijoukkue"></select> <select id="b" aria-label="Vierasjoukkue"></select>
<div id="vert"></div>
<div id="h2h"></div>
<div id="vertlisa" class="rinnan"></div>
</section>
<section id="s-vire"><h2>Vire ja puolustus (10 peliä)</h2><div class="vieri"><table id="joukkueet"></table></div></section>
<section id="s-laukojat"><h2>Joukkueiden top 5 laukojat</h2><div id="top"></div></section>
<section id="s-mv"><h2>Maalivahdit (väh. 5 ottelua)</h2><div class="vieri"><table id="vahdit"></table></div></section>
<section id="s-porssi"><h2>Pistepörssi</h2><div class="vieri"><table id="porssi"></table></div></section>
<section id="s-sarja"><h2>Sarjataulukko</h2><div id="sarja" class="rinnan"></div></section>
<section id="s-kv"><div class="rinnan"><div><h2>Parhaat kotijoukkueet</h2><div class="vieri"><table id="koti"></table></div></div><div><h2>Parhaat vierasjoukkueet</h2><div class="vieri"><table id="vieras"></table></div></div></div></section>
<section id="s-yvav"><h2>Yli- ja alivoima (koko kausi)</h2><div class="vieri"><table id="yvav"></table></div></section>
<section id="s-haku"><h2>Pelaajahaku</h2><input id="haku" type="search" placeholder="Kirjoita sukunimi" aria-label="Pelaajan nimi"><div id="tulos"></div></section>
<section id="s-kuumat"><p>Viimeiset 5 peliä verrattuna omaan keskiarvoon (väh. 10 peliä).</p><div class="rinnan"><div><h2>Laukaukset</h2><div class="vieri"><table id="kuumalauk"></table></div></div><div><h2>Pisteet</h2><div class="vieri"><table id="kuumapist"></table></div></div></div></section>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;");
const solu=c=>D.j[c]?'<img alt="" src="https://assets.nhle.com/logos/nhl/svg/'+encodeURIComponent(c)+'_light.svg">'+esc(c):esc(c===null?"-":c);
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
 if(e&&f) $("vert").innerHTML+=rivi("Ylivoima-% (kausi)",e[1],f[1])+rivi("Alivoima-% (kausi)",e[2],f[2]);
 h2h(a,b);
 $("vertlisa").innerHTML=[a,b].map(j=>"<details><summary>"+esc(j)+": "+(D.k[j]?"laukojat, maalivahdit ja kokoonpano":"laukojat ja maalivahdit")+"</summary>"+
  lohko(j+": top 5 laukojat",laukojat(j))+
  lohko(j+": maalivahdit",[["Maalivahti","Ott","Torj-%","PM/ott","Viim. 5"],
   ...D.mv.filter(m=>m[1]==j).sort((p,q)=>q[2]-p[2]).map(m=>[m[0],m[2],m[4],m[5],m[7]])])+kokoonpanoHtml(j)+"</details>"
 ).join("");
}
const tulevat=D.tulevat.filter(o=>D.j[o[1]]&&D.j[o[2]]);
const aika=t=>new Date(t).toLocaleString("fi-FI",{weekday:"short",day:"numeric",month:"numeric",hour:"2-digit",minute:"2-digit"});
$("ottelu").innerHTML=tulevat.length
 ?tulevat.map((o,i)=>'<option value="'+i+'">'+esc(aika(o[0])+"  "+o[1]+" - "+o[2]+(o[3]?" (käynnissä)":"")+(o[4]?", "+o[1]+" toinen ilta peräkkäin":"")+(o[5]?", "+o[2]+" toinen ilta peräkkäin":""))+"</option>").join("")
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
$("top").innerHTML=nimet.map(j=>"<div><h3>"+solu(j)+'</h3><div class="vieri"><table>'+rivitHtml(laukojat(j),2)+"</table></div></div>").join("");
taulu("vahdit",[["Maalivahti","Joukkue","Ott","V","Torj-%","PM/ott","NP"],...D.mv.filter(m=>m[2]>=5).map(m=>m.slice(0,7))]);
taulu("porssi",[["Pelaaja","Joukkue","O","M","S","P"],...D.porssi],5);
const liiga=(otsikko,lista)=>"<div>"+lohko(otsikko,[["Joukkue","O","V","H","JA","P"],...lista.map(t=>[t.j,t.gamesPlayed,t.wins,t.losses,t.otLosses,t.points])])+"</div>";
$("sarja").innerHTML=[...new Set(D.sarja.map(t=>t.conferenceName))].map(k=>liiga(k,D.sarja.filter(t=>t.conferenceName==k).sort((a,b)=>b.points-a.points||a.gamesPlayed-b.gamesPlayed))).join("")||"Sarjataulukkoa ei saatu haettua.";
function parhaat(id,e){
 const pros=t=>t[e+"GamesPlayed"]?t[e+"Points"]/(2*t[e+"GamesPlayed"]):0;
 taulu(id,[["Joukkue","O","V","H","JA","P","P-%"],...[...D.sarja].sort((a,b)=>pros(b)-pros(a)).map(t=>[t.j,t[e+"GamesPlayed"],t[e+"Wins"],t[e+"Losses"],t[e+"OtLosses"],t[e+"Points"],(100*pros(t)).toFixed(1)])]);
}
parhaat("koti","home"); parhaat("vieras","road");
$("haku").oninput=()=>{
 const q=$("haku").value.trim().toLowerCase();
 if(q.length<2){$("tulos").innerHTML="";return;}
 const osumat=D.pel.filter(p=>p[0].toLowerCase().includes(q));
 $("tulos").innerHTML=!osumat.length?"<p>Ei osumia. Kokeile pelkkää sukunimeä.</p>"
  :osumat.slice(0,5).map(p=>'<div class="pylvaat">'+p[5].map(x=>"<div>"+x[2]+'<i style="height:'+x[2]/Math.max(1,...p[5].map(y=>y[2]))*75+'px"></i></div>').join("")+"</div><p>Laukaukset, uusin oikealla</p>"+lohko(p[0]+" ("+p[1]+"): "+p[2]+" ottelua, "+p[3]+" laukausta ja "+p[4]+" pistettä / ottelu",
    [["Päivä","Vastus","Lauk","M","S"],...[...p[5]].reverse().map(x=>[pv(x[0]),x[1],x[2],x[3],x[4]])])).join("")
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
const ryhmat={Ottelut:["ottelut"],Joukkueet:["sarja","kv","vire","yvav"],Pelaajat:["haku","kuumat","porssi","laukojat","mv"]};
const nimike={ottelut:"Ottelut",sarja:"Sarjataulukko",kv:"Koti ja vieras",vire:"Vire",yvav:"Yli- ja alivoima",haku:"Haku",kuumat:"Kuumat",porssi:"Pistepörssi",laukojat:"Top 5 laukojat",mv:"Maalivahdit"};
function nappi(k,teksti,valittu){return '<button data-o="'+k+'" aria-pressed="'+valittu+'">'+teksti+"</button>";}
function nayta(){
 const h=location.hash.slice(1), valittu=nimike[h]?h:"ottelut";
 const ryhma=Object.keys(ryhmat).find(r=>ryhmat[r].includes(valittu));
 $("paa").innerHTML=Object.keys(ryhmat).map(r=>nappi(ryhmat[r][0],r,r==ryhma)).join("");
 $("ala").innerHTML=ryhmat[ryhma].length>1?ryhmat[ryhma].map(o=>nappi(o,nimike[o],o==valittu)).join(""):"";
 for(const o in nimike) $("s-"+o).hidden=o!=valittu;
}
document.addEventListener("click",e=>{const n=e.target.closest("[data-o]"); if(n) location.hash=n.dataset.o;});
window.onhashchange=nayta; nayta();
</script></body></html>"""

if __name__ == "__main__":
    main()
