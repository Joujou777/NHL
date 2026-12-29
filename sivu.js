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
 const luku=x=>/^\d+\.\d+\.\d{4}$/.test(x)?Date.parse(x.split(".").reverse().join("-")):parseFloat(x);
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
const tbl=(o,h,rivit)=>'<div><h3>'+o+'</h3><div class="vieri"><table><tr>'+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+rivit.map(r=>"<tr>"+r.map((x,i)=>"<td"+(i==0?' data-nimi="'+esc(x).replace(/"/g,"&quot;")+'" style="cursor:pointer"':"")+">"+esc(x)+"</td>").join("")+"</tr>").join("")+"</table></div></div>";
function lisatilastot(l){
 let h="";
 if(l.pelaajat) h+='<div class="rinnan">'+["Pistepörssi","Levypallopörssi","Syöttöpörssi"].map((o,i)=>tbl(o,["Pelaaja","Joukkue","O","P","LP","S"],l.pelaajat[i])).join("")+"</div>";
 if(l.joukkueet&&l.joukkueet.length) h+=tbl("Joukkueiden tilastot (vire: uusin oikealla)",["Joukkue","O","Vire","Tehdyt","Päästetyt","Kotona","Vieraissa",...(l.koris?[]:["Nollapelit"])],l.joukkueet);
 return h;
}
function liigaHtml(l){
 const otsikot=l.kiekko?["Joukkue","O","V","JV","JH","H","P"]:l.koris?["Joukkue","V","H","V-%"]:["Joukkue","O","V","T","H","ME","P"];
 const kortit=(o,lista)=>"<h3>"+o+"</h3>"+(lista.length?'<div class="kortit">'+lista.map(g=>ottelukortti(o=="Tulokset"?g:[g[0],g[1],g[2],"",g[4],g[5],""])).join("")+"</div>":"<p>Ei otteluita lähipäivinä.</p>");
 const joukkueet=(l.joukkueet||[]).map(r=>r[0]).sort();
 const oma=g=>[g[1],g[4]].some(n=>suosikit.includes(l.nimi+":"+n));
 const ensin=lista=>[...lista].sort((a,b)=>oma(b)-oma(a));
 const valinta=(id,i)=>'<select id="'+id+'">'+joukkueet.map((n,k)=>"<option"+(k==i?" selected":"")+">"+esc(n)+"</option>").join("")+"</select>";
 const suosikkiNapit='<details><summary>⭐ Omat suosikkijoukkueet</summary><div class="valitsin">'+joukkueet.map(n=>'<button data-tahti="'+esc(l.nimi+":"+n)+'" aria-pressed="'+suosikit.includes(l.nimi+":"+n)+'">'+esc(n)+"</button>").join("")+"</div></details>";
 const vertailu=joukkueet.length>1?"<h3>Vertaa joukkueita</h3>"+valinta("va",0)+" "+valinta("vb",1)+'<div id="lvert" class="vertailu"></div>':"";
 return "<h2>"+esc(l.nimi)+"</h2>"+suosikkiNapit+vertailu+kortit("Tulokset",ensin(l.tulokset))+kortit("Tulevat ottelut",ensin(l.tulevat))+'<div id="lpelaaja"></div>'
  +(l.porssi&&l.porssi.length?'<h3>Maalipörssi</h3><div class="vieri"><table><tr><th>Pelaaja</th><th>Joukkue</th><th>Maalit</th></tr>'+l.porssi.map(r=>'<tr><td data-nimi="'+esc(r[0]).replace(/"/g,"&quot;")+'" style="cursor:pointer">'+esc(r[0])+"</td><td>"+esc(r[1])+"</td><td>"+r[2]+"</td></tr>").join("")+"</table></div>":"")
  +lisatilastot(l)
  +'<div class="rinnan">'+l.taulukot.map(([nimi,rivit])=>"<div><h3>"+esc(nimi)+'</h3><div class="vieri"><table><tr>'+otsikot.map(o=>"<th>"+o+"</th>").join("")+"</tr>"
  +rivit.map(r=>"<tr><td>"+merkki(r[1])+esc(r[0])+"</td>"+r[3].map(x=>"<td>"+x+"</td>").join("")+"</tr>").join("")+"</table></div></div>").join("")+"</div>";
}
let valittuLiiga=0;
function naytaLiiga(){
 $("liigat").innerHTML=["NHL",...D.liigat.map(l=>l.nimi)].map((n,i)=>'<button data-liiga="'+i+'" aria-pressed="'+(i==valittuLiiga)+'">'+esc(n)+"</button>").join("");
 $("nhl").hidden=valittuLiiga!=0; $("muu").hidden=valittuLiiga==0;
 $("muu").innerHTML=valittuLiiga?liigaHtml(D.liigat[valittuLiiga-1]):"";
 if(valittuLiiga) vertaaLiigassa();
}
function vertaaLiigassa(){
 const l=D.liigat[valittuLiiga-1]; if(!$("lvert")) return;
 const x=l.joukkueet.find(r=>r[0]==$("va").value), y=l.joukkueet.find(r=>r[0]==$("vb").value);
 if(!x||!y) return;
 const voitot=r=>[...r[2]].filter(m=>m=="V").length;
 const rivi=(nimi,p,q,pieni)=>{const m=Math.max(p,q)||1, h=(a,b)=>a!=b&&(a>b)!=!!pieni?' class="paras"':"";
  return '<div class="mitta"><span>'+nimi+"</span><b"+h(p,q)+">"+p+'</b><u><i style="width:'+100*p/m+'%"></i></u><u><i style="width:'+100*q/m+'%"></i></u><b'+h(q,p)+">"+q+"</b></div>";};
 $("lvert").innerHTML=rivi("Voitot (5 viime)",voitot(x),voitot(y))+rivi("Tehdyt / ottelu",x[3],y[3])+rivi("Päästetyt / ottelu",x[4],y[4],1);
}
document.addEventListener("change",e=>{if(e.target.id=="va"||e.target.id=="vb") vertaaLiigassa();});
document.addEventListener("click",e=>{
 const t=e.target.closest("[data-tahti]");
 if(t){const k=t.dataset.tahti; suosikit=suosikit.includes(k)?suosikit.filter(x=>x!=k):[...suosikit,k];
  try{localStorage.setItem("nhl-suosikit",JSON.stringify(suosikit));}catch(x){}
  naytaLiiga(); return;}
 const p=e.target.closest("[data-nimi]"); if(!p) return;
 const l=D.liigat[valittuLiiga-1], n=p.dataset.nimi, loki=(l.lokit||{})[n]; if(!loki) return;
 $("lpelaaja").innerHTML=tbl(esc(n)+(l.koris?": viime pelit":": viimeisimmät maalit"),l.koris?["Päivä","Vastus","P","LP","S"]:["Päivä","Vastus","Aika"],[...loki].reverse());
 $("lpelaaja").scrollIntoView({behavior:"smooth"});
});
document.addEventListener("click",e=>{const b=e.target.closest("[data-liiga]"); if(b){valittuLiiga=+b.dataset.liiga; naytaLiiga();}});
naytaLiiga();
