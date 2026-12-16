(()=>{"use strict";
const LABELS=["Columbia","Republic","Sony","Parkwood","Epic","Atlantic"],$=s=>document.querySelector(s),money=n=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0}).format(n||0),num=n=>new Intl.NumberFormat("en-US",{maximumFractionDigits:0}).format(n||0),pct=n=>(n*100).toFixed(1)+"%";
const cfg={
Columbia:{song:350,songGrowth:.10,artist:5000,artistStep:1000,artistEvery:2,net:.06,netStep:.02,rev:18,revGrowth:.03,artistShare:.30},
Republic:{song:267,songGrowth:.05,artist:3500,artistGrowth:.02,weeklySong:2,rev:9,revGrowth:.10,artistShare:.30},
Sony:{song:500,songGrowth:.10,artist:0,net:.05,rev:21,revGrowth:.02,artistShare:.50},
Parkwood:{song:200,songGrowth:.15,weeklySong:5,weeklyGrowth:.10,rev:25,artistShare:null},
Epic:{song:100,songGrowth:.05,artist:0,net:.20,rev:null,artistShare:null},
Atlantic:{play:1.5,playGrowth:.04,rev:null,artistShare:null}
};
let artists=[],tracks=[],events=[],labels=new Map(),years=[...Array(9)].map((_,i)=>2018+i),annual=[],activeTab="annual";
const yearRate=(base,growth,y)=>base*Math.pow(1+(growth||0),y-2018);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function yearOf(ts){return new Date(ts*1000).getUTCFullYear()}
function calc(){
 const amap=new Map(artists.map(a=>[a.id,a])),tmap=new Map(tracks.map(t=>[t.id,t])),counts=new Map(),perArtist=new Map(),perLabel=new Map();
 for(const e of events){const y=yearOf(e.timestamp);if(y<2018||y>2026)continue;const t=tmap.get(e.track_id);if(!t)continue;const a=t.primary_artist_id,lab=labels.get(a)||"Unassigned",k=y+"|"+lab;counts.set(k,(counts.get(k)||0)+1);let ak=y+"|"+a;perArtist.set(ak,(perArtist.get(ak)||0)+1);let x=perLabel.get(k)||{plays:0,songs:new Set(),artists:new Set()};x.plays++;x.songs.add(t.id);x.artists.add(a);perLabel.set(k,x)}
 annual=[];
 for(const y of years)for(const lab of LABELS){const d=perLabel.get(y+"|"+lab)||{plays:0,songs:new Set(),artists:new Set()},c=cfg[lab];const songCount=d.songs.size,artistCount=d.artists.size;
 let songCost=0,artistCost=0,weeklyCost=0,playCost=0,netFee=0;
 if(c.song)songCost=songCount*yearRate(c.song,c.songGrowth,y);
 if(c.artist){const rate=c.artistStep?c.artist+Math.floor((y-2018)/c.artistEvery)*c.artistStep:yearRate(c.artist,c.artistGrowth,y);artistCost=artistCount*rate}
 if(c.weeklySong)weeklyCost=songCount*c.weeklySong*(lab==="Parkwood"?yearRate(1,c.weeklyGrowth,y):1)*52;
 if(c.play)playCost=d.plays*yearRate(c.play,c.playGrowth,y);
 // Net-revenue percentage is applied after gross revenue is calculated.
 const recordEquiv=d.plays/10000; // working assumption requested as 10,000 plays per record-equivalent
 const revenue=c.rev===null?null:recordEquiv*yearRate(c.rev,c.revGrowth||0,y);
 if(revenue!==null&&c.net)netFee=revenue*yearRate(c.net,c.netStep||0,y);
 const shared=songCost+artistCost+weeklyCost+playCost+netFee, labelExpense=shared*.70,artistExpense=shared*.30;
 const artistRevenue=revenue===null?null:revenue*(c.artistShare??0),labelRevenue=revenue===null?null:revenue-artistRevenue;
 annual.push({y,lab,plays:d.plays,songs:songCount,artists:artistCount,songCost,artistCost,weeklyCost,playCost,netFee,shared,labelExpense,artistExpense,revenue,labelRevenue,artistRevenue,profit:revenue===null?null:labelRevenue-labelExpense});
 }
}
function selected(){const y=+$("year").value,lab=$("label").value;return annual.filter(x=>x.y===y&&(lab==="all"||x.lab===lab))}
function draw(){
 const rows=selected(),all=rows.length===6?rows:annual.filter(x=>x.y===+$("year").value),plays=rows.reduce((s,x)=>s+x.plays,0),rev=rows.every(x=>x.revenue!==null)?rows.reduce((s,x)=>s+x.revenue,0):null,exp=rows.reduce((s,x)=>s+x.shared,0),profit=rows.every(x=>x.profit!==null)?rows.reduce((s,x)=>s+x.profit,0):null;
 $("summary").innerHTML=[["Plays",num(plays),"Listening events in selected scope"],["Gross revenue",rev===null?"Incomplete":money(rev),"Revenue model where rates are defined"],["Total expenses",money(exp),"100% shared costs before split"],["Label profit",profit===null?"Incomplete":money(profit),"After artist revenue share and label 70% costs"]].map(x=>'<div class="stat"><small>'+x[0]+'</small><div class="value">'+x[1]+'</div><div class="status">'+x[2]+'</div></div>').join("");
 const view=$("view").value;
 if(view==="rules"){drawRules();return}
 if(view==="artists"||activeTab==="artists"){drawArtists();return}
 if(activeTab==="expenses"){drawExpenses(rows);return}
 if(activeTab==="method"){drawMethod();return}
 drawAnnual(rows);
}
function table(headers,body){$("table").innerHTML="<thead><tr>"+headers.map(h=>"<th>"+h+"</th>").join("")+"</tr></thead><tbody>"+body+"</tbody>"}
function drawAnnual(rows){table(["Label","Plays","Artists","Songs","Gross revenue","Label expenses","Artist expenses","Label profit"],rows.map(x=>"<tr><td>"+x.lab+"</td><td>"+num(x.plays)+"</td><td>"+num(x.artists)+"</td><td>"+num(x.songs)+"</td><td>"+(x.revenue===null?'<span class="warn">Rate needed</span>':money(x.revenue))+"</td><td>"+money(x.labelExpense)+"</td><td>"+money(x.artistExpense)+"</td><td class='"+(x.profit===null?"warn":x.profit>=0?"good":"bad")+"'>"+(x.profit===null?"—":money(x.profit))+"</td></tr>").join(""));$("main").querySelector("h2").textContent="Annual performance · "+$("year").value}
function drawExpenses(rows){table(["Label","Song costs","Artist fees","Weekly song fees","Per-play costs","Net revenue fee","Total costs"],rows.map(x=>"<tr><td>"+x.lab+"</td><td>"+money(x.songCost)+"</td><td>"+money(x.artistCost)+"</td><td>"+money(x.weeklyCost)+"</td><td>"+money(x.playCost)+"</td><td>"+money(x.netFee)+"</td><td><b>"+money(x.shared)+"</b></td></tr>").join(""))}
function drawArtists(){const y=+$("year").value,lab=$("label").value,rows=[];for(const [id,a] of new Map(artists.map(a=>[a.id,a]))){const l=labels.get(id)||"Unassigned";if(lab!=="all"&&l!==lab)continue;let plays=0;for(const e of events){if(yearOf(e.timestamp)!==y)continue;const t=tracks.find(t=>t.id===e.track_id);if(t&&t.primary_artist_id===id)plays++}if(plays)rows.push({name:a.name,lab,plays})}rows.sort((a,b)=>b.plays-a.plays);table(["Artist","Label","Plays","Record equivalents (10k plays)","Gross revenue share"],rows.slice(0,250).map(a=>{const c=cfg[a.lab],r=c.rev===null?null:a.plays/10000*yearRate(c.rev,c.revGrowth||0,y),share=r===null?null:r*(c.artistShare??0);return "<tr><td>"+esc(a.name)+"</td><td>"+a.lab+"</td><td>"+num(a.plays)+"</td><td>"+(a.plays/10000).toFixed(2)+"</td><td>"+(share===null?"Rate needed":money(share))+"</td></tr>"}).join(""));$("main").querySelector("h2").textContent="Artist performance · top 250"}
function drawRules(){table(["Label","Annual song fee","Artist fee","Other expense","Revenue / record","Artist share"],LABELS.map(l=>{const c=cfg[l];return "<tr><td>"+l+"</td><td>"+(c.song?money(c.song)+" · "+pct(c.songGrowth):"—")+"</td><td>"+(c.artist?money(c.artist):"—")+"</td><td>"+(c.play?money(c.play)+"/play · "+pct(c.playGrowth):c.weeklySong?money(c.weeklySong)+"/song/week":"Net revenue "+(c.net?pct(c.net):"—"))+"</td><td>"+(c.rev===null?'<span class="warn">Not specified</span>':money(c.rev))+"</td><td>"+(c.artistShare===null?"Not specified":pct(c.artistShare))+"</td></tr>"}).join(""));$("main").querySelector("h2").textContent="Contract rules · as supplied"}
function drawMethod(){$("table").innerHTML="";$("main").innerHTML='<h2>Model methodology</h2><div class="note">Working assumption: 10,000 listening plays = 1 record-equivalent for applying per-record revenue rates. Plays are not sales units. This conversion is exposed here so it can be changed if your intended definition differs.</div><p>Shared operating costs are split 70% to the label and 30% to the artist. Revenue is split using each label’s stated artist share; the remainder is label revenue. Net-revenue fees are calculated on gross revenue, then deducted from shared costs.</p><p>Annual song costs compound from 2018. Columbia’s artist fee rises by $1,000 every two years. Republic artist fees compound at 2% annually. Atlantic’s per-play charge compounds at 4%. Parkwood weekly song fees rise 10% annually.</p><p>Current vault does not contain chart sales units or rank points in a directly usable annual ledger, so this first pass uses listening events and record-equivalents for revenue. It does not relabel plays as sales.</p>'}
function drawMethodNotes(){$("notes").innerHTML="Financial years are calendar years, 2018–2026. Song counts and artist counts are unique primary-artist catalogue activity observed in each year. The vault contains 268,193 listening events. Epic and Atlantic revenue-per-record rates and some artist payout shares were not present in the recovered contract instructions; their revenue/profit is therefore marked incomplete rather than fabricated."}
function drawExpensesNotes(){$("notes").innerHTML="Expenses are calculated at 100% first, then allocated 70% label / 30% artist. Label profit uses only the label's post-revenue-share income minus its 70% expense allocation."}
function drawNotes(){drawMethodNotes()}
function drawMethod(){const el=$("main");el.innerHTML='<h2>Method & assumptions</h2><div class="note">Working assumption: 10,000 plays = 1 record-equivalent for applying per-record revenue rates. Plays are activity; sales are a separate metric and are not inferred to equal plays.</div><p>Costs are calculated at 100%, then split 70% to label and 30% to artist. Revenue is split using the supplied artist share, and net-revenue fees are deducted as expenses.</p><p>Yearly costs escalate from the 2018 base. Missing revenue rates and artist shares remain unfilled; they are not invented.</p><p>The current vault contains listening history and label assignments, but no complete annual sales-unit ledger. A sales-unit calculation must be sourced from weekly chart ranks/points, not treated as plays.</p>'; }
function load(){
 $("year").innerHTML=years.map(y=>'<option>'+y+'</option>').join("");$("year").value="2026";
 Promise.all(["vault/artists.json","vault/tracks.json","vault/artist_labels.json","vault/listening_history.jsonl"].map(p=>fetch(p).then(r=>{if(!r.ok)throw Error("Could not load "+p);return r.text()}))).then(([a,t,l,e])=>{artists=JSON.parse(a);tracks=JSON.parse(t);const lj=JSON.parse(l);labels=new Map(lj.artists.map(x=>[x.id,x.record_label]));events=e.trim().split(/\n/).map(x=>JSON.parse(x));calc();$("status").textContent="Vault loaded · "+num(events.length)+" plays · "+num(artists.length)+" artists · 2018–2026";draw();drawNotes();}).catch(err=>{$("status").textContent="Data load failed: "+err.message;$("notes").textContent="Check that this page is hosted beside the vault/ directory."});
}
$("year").addEventListener("change",draw);$("label").addEventListener("change",draw);$("view").addEventListener("change",draw);document.querySelectorAll("[data-tab]").forEach(b=>b.addEventListener("click",()=>{document.querySelectorAll("[data-tab]").forEach(x=>x.classList.toggle("active",x===b));activeTab=b.dataset.tab;draw()}));load();
})();