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
let artists=[],tracks=[],events=[],labels=new Map(),artistYearPlays=new Map(),years=[...Array(9)].map((_,i)=>2018+i),annual=[],activeTab="annual";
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
 if(revenue!==null&&c.net)netFee=revenue*(c.netStep?c.net+(y-2018)*c.netStep:c.net);
 const shared=songCost+artistCost+weeklyCost+playCost+netFee, labelExpense=shared*.70,artistExpense=shared*.30;
 const artistRevenue=revenue===null||c.artistShare===null?null:revenue*c.artistShare,labelRevenue=artistRevenue===null?null:revenue-artistRevenue;
 annual.push({y,lab,plays:d.plays,songs:songCount,artists:artistCount,songCost,artistCost,weeklyCost,playCost,netFee,shared,labelExpense,artistExpense,revenue,labelRevenue,artistRevenue,profit:labelRevenue===null?null:labelRevenue-labelExpense});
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
function drawArtists(){const y=+$("year").value,lab=$("label").value,rows=[];for(const a of artists){const l=labels.get(a.id)||"Unassigned";if(lab!=="all"&&l!==lab)continue;const plays=artistYearPlays.get(y+"|"+a.id)||0;if(plays)rows.push({name:a.name,lab:l,plays})}rows.sort((a,b)=>b.plays-a.plays);table(["Artist","Label","Plays","Record equivalents (10k plays)","Gross revenue share"],rows.slice(0,250).map(a=>{const c=cfg[a.lab],r=c.rev===null?null:a.plays/10000*yearRate(c.rev,c.revGrowth||0,y),share=r===null||c.artistShare===null?null:r*c.artistShare;return "<tr><td>"+esc(a.name)+"</td><td>"+a.lab+"</td><td>"+num(a.plays)+"</td><td>"+(a.plays/10000).toFixed(2)+"</td><td>"+(share===null?"Rate needed":money(share))+"</td></tr>"}).join(""));$("main").querySelector("h2").textContent="Artist performance · top 250"};