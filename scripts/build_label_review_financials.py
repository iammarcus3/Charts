"""Precompute all Label & Artist Financial Review figures for instant browser rendering."""
import json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE = Path("vault")
SOURCE = BASE / "label-review-data.json"
OUT = BASE / "label-review-annual.json"
ARTIST_OUT = BASE / "label-review-artists.json"
LABELS = ["Columbia", "Republic", "Sony", "Parkwood", "Epic", "Atlantic"]
YEARS = list(range(2018, 2027))
LICENSING_BASE, LICENSING_GROWTH = 2_000_000_000, .02
ATLANTIC_LICENSING_FROM_2023 = 1_000_000_000
ATLANTIC_ACQUISITION_SHARES = {"Sony": .30, "Republic": .20, "Parkwood": .10, "Columbia": .20, "Epic": .05}
LABEL_ARREARS_INTEREST, ARTIST_ARREARS_INTEREST = .10, .10
ARTIST_ANNUAL_PAYMENT_MIN_UNITS = 1_000_000

RULES = {
 "Columbia": dict(artistAnnualFee=10_000_000, song=7500, songGrowth=.13, artist=5000, artistStep=1000, artistEvery=2, netPct=.06, netStep=.02, sale=18, saleGrowth=.10, artistShare=.30, artistSaleCost=2.5, artistSaleGrowth=.05),
 "Republic": dict(artistAnnualFee=24_000_000, song=6000, songGrowth=.12, artist=3500, artistGrowth=.02, weeklySong=2, sale=9, saleGrowth=.15, artistShare=.30, artistSaleCost=3, artistSaleGrowth=.06),
 # Sony has no annual artist fee; each artist pays $10m annually to the label.
 "Sony": dict(artistAnnualFee=0, artistLabelPayment=10_000_000, song=10000, songGrowth=.25, netPct=.05, sale=21, saleGrowth=.20, saleEvery=2, artistShare=.50, artistChartCost=100, artistNetWorthPct=.02),
 "Parkwood": dict(artistAnnualFee=30_000_000, song=12500, songGrowth=.50, songEvery=3, weeklySong=5, weeklyGrowth=.10, sale=25, saleGrowth=.35, saleEvery=3, artistShare=.40, artistSalesPct=.05, artistSalesGrowth=.015),
 "Epic": dict(artistAnnualFee=20_000_000, song=4850, songGrowth=.08, netPct=.20, sale=10, saleGrowth=.04, saleEvery=.5, artistShare=.20, saleGrowthFrom2024=.15),
 # Atlantic switches from play-based revenue to $30 per sales unit in 2021; unit rate compounds 20% every two years from 2021.
 "Atlantic": dict(artistAnnualFee=10_000_000, song=1800, songGrowth=.20, sale=10000, saleGrowth=.20, saleEvery=2, unitSale=30, unitSaleGrowth=.20, unitSaleEvery=2, artistShare=.50, artistSaleCost=2, artistSaleGrowth=.10),
}

def rate(base, growth, year, every=1):
    return base * ((1 + growth) ** math.floor((year - 2018) / every))

def main():
    d = json.loads(SOURCE.read_text(encoding="utf-8"))
    tracks, artist_meta = d.get("track_meta", {}), d.get("artist_meta", {})
    album_meta = d.get("album_meta", {})
    annual_plays = {(int(x["year"]), str(x["track_id"])): int(x.get("plays", 0)) for x in d.get("annual_track_plays", [])}
    weekly = defaultdict(list)
    for row in d.get("weekly_track_plays", []):
        weekly[(int(row["year"]), str(row["week"]))].append(row)
    def points(rank):
        if rank == 1: return 100
        if rank == 2: return 98
        return max(1, math.floor(98 - ((rank - 2) * 97 / 98) + .5))
    song_rank_points = defaultdict(int)
    for (year, week), rows in weekly.items():
        rows.sort(key=lambda x: (-int(x.get("plays", 0)), str(x["track_id"])))
        for rank, row in enumerate(rows[:100], 1):
            song_rank_points[(year, str(row["track_id"]))] += points(rank) * 500
    song_units = {k: plays * 50000 + song_rank_points.get(k, 0) for k, plays in annual_plays.items()}

    releases = defaultdict(int)
    for tid, track in tracks.items():
        try: year = int(track.get("hot100_debut_year"))
        except (TypeError, ValueError): continue
        label = track.get("label_by_year", {}).get(str(year), track.get("label"))
        if label in LABELS and year in YEARS: releases[(year, label)] += 1

    label_agg = {}
    artist_agg = {}
    for year in YEARS:
        for label in LABELS:
            label_agg[(year, label)] = dict(year=year, label=label, plays=0, units=0, tracks=set(), artists=set(), releases=releases[(year,label)], chartEntries=0, chartTracks=set())
    for aid, meta in artist_meta.items():
        for year in YEARS:
            label = meta.get("label_by_year", {}).get(str(year), meta.get("label"))
            if label not in LABELS: continue
            label_agg[(year,label)]["artists"].add(str(aid))
            artist_agg[(year,str(aid))] = dict(year=year,id=str(aid),label=label,plays=0,units=0,tracks=set(),chartTracks=set())

    for (year, tid), plays in annual_plays.items():
        if year not in YEARS: continue
        track = tracks.get(tid)
        if not track: continue
        label = track.get("label_by_year", {}).get(str(year), track.get("label"))
        if label not in LABELS: continue
        L = label_agg[(year,label)]
        units = song_units.get((year,tid), plays * 50000)
        L["plays"] += plays; L["units"] += units; L["tracks"].add(tid)
        for aid in set(map(str, track.get("artist_ids") or [])):
            L["artists"].add(aid)
            key = (year, aid)
            if key not in artist_agg:
                artist_agg[key] = dict(year=year,id=aid,label=label,plays=0,units=0,tracks=set(),chartTracks=set())
            a = artist_agg[key]
            a["plays"] += plays; a["units"] += units; a["tracks"].add(tid)

    for row in d.get("annual_album_units", []):
        year, aid, units = int(row["year"]), str(row["album_id"]), int(row.get("units",0))
        if year not in YEARS or units <= 0: continue
        meta = album_meta.get(aid, {})
        label = meta.get("label_by_year", {}).get(str(year), meta.get("label"))
        if label not in LABELS: continue
        L = label_agg[(year,label)]; L["units"] += units
        artist_id = str(meta.get("artist_id") or "")
        if artist_id:
            L["artists"].add(artist_id)
            key=(year,artist_id)
            if key not in artist_agg:
                artist_agg[key]=dict(year=year,id=artist_id,label=label,plays=0,units=0,tracks=set(),chartTracks=set())
            artist_agg[key]["units"] += units

    for (year, week), rows in weekly.items():
        if year not in YEARS: continue
        rows.sort(key=lambda x: (-int(x.get("plays",0)), str(x["track_id"])))
        for row in rows[:100]:
            tid=str(row["track_id"]); track=tracks.get(tid)
            if not track: continue
            label=track.get("label_by_year", {}).get(str(year), track.get("label"))
            if label not in LABELS: continue
            L=label_agg[(year,label)]; L["chartEntries"] += 1; L["chartTracks"].add(tid)
            for aid in set(map(str,track.get("artist_ids") or [])):
                key=(year,aid)
                if key not in artist_agg:
                    artist_agg[key]=dict(year=year,id=aid,label=label,plays=0,units=0,tracks=set(),chartTracks=set())
                artist_agg[key]["tracks"].add(tid); artist_agg[key]["chartTracks"].add(tid)

    annual=[]
    label_balances={}
    acquisition_expenses=None
    for L in sorted(label_agg.values(), key=lambda x:(x["year"],x["label"])):
        y, label=L["year"],L["label"]; r=RULES[label]
        # All 2022 label closes are complete before the first 2023 label row.
        if y == 2023 and acquisition_expenses is None:
            atlantic_2022_debt = min(0.0, label_balances.get("Atlantic", 0.0))
            acquisition_expenses = {buyer: abs(atlantic_2022_debt) * share
                                    for buyer, share in ATLANTIC_ACQUISITION_SHARES.items()}
        sale_rate=(rate(r["sale"],r["saleGrowth"],2023,r.get("saleEvery",1)) * (1+r["saleGrowthFrom2024"])**(y-2023) if label=="Epic" and y>=2024 else rate(r["sale"],r["saleGrowth"],y,r.get("saleEvery",1)))
        use_unit_revenue = label=="Atlantic" and y>=2023
        revenue_basis="sales_units" if label!="Atlantic" or use_unit_revenue else "plays"
        if use_unit_revenue:
            sale_rate=30.0
        gross=(L["units"] if revenue_basis=="sales_units" else L["plays"])*sale_rate
        licensing=(ATLANTIC_LICENSING_FROM_2023 if label=="Atlantic" and y>=2023 else LICENSING_BASE*((1+LICENSING_GROWTH)**(y-2018)))
        song_exp=L["releases"]*rate(r["song"],r["songGrowth"],y,r.get("songEvery",1))
        if "artistStep" in r:
            artist_fixed=len(L["artists"])*(r["artist"]+math.floor((y-2018)/r["artistEvery"])*r["artistStep"])
        elif "artist" in r:
            artist_fixed=len(L["artists"])*rate(r["artist"],r.get("artistGrowth",0),y)
        else: artist_fixed=0
        weekly_exp=L["chartEntries"]*r.get("weeklySong",0)*(rate(1,r["weeklyGrowth"],y) if label=="Parkwood" else 1)
        opening_before_restructuring=label_balances.get(label,0)
        # In 2023, buyers assume 85% of Atlantic's closing-2022 debt.
        # Record the same amount as debt relief against Atlantic itself;
        # only the retained 15% continues accruing Atlantic's interest.
        atlantic_debt_relief=(abs(opening_before_restructuring)*sum(ATLANTIC_ACQUISITION_SHARES.values())
                              if label=="Atlantic" and y==2023 and opening_before_restructuring<0 else 0.0)
        opening=opening_before_restructuring+atlantic_debt_relief
        interest=abs(opening)*LABEL_ARREARS_INTEREST if opening<0 else 0
        net_base=max(0,gross-licensing-interest-song_exp-artist_fixed-weekly_exp)
        net_fee=net_base*(r["netPct"]+(y-2018)*r.get("netStep",0)) if r.get("netPct") else 0
        acquisition_expense=acquisition_expenses.get(label,0.0) if y==2023 else 0.0
        total_exp=licensing+song_exp+artist_fixed+weekly_exp+net_fee+acquisition_expense
        shared_exp=licensing+song_exp+artist_fixed+weekly_exp+net_fee
        share=.35 if label=="Epic" and y>=2024 else (.45 if label=="Columbia" and y>=2022 else (.50 if label=="Republic" and y>=2022 else r["artistShare"]))
        artist_revenue=gross*share
        eligible_artist_count=sum(1 for a in artist_agg.values() if a["year"]==y and a["label"]==label and a["units"]>=ARTIST_ANNUAL_PAYMENT_MIN_UNITS)
        artist_label_payments=eligible_artist_count*r.get("artistLabelPayment",0)
        label_revenue=gross-artist_revenue+artist_label_payments
        label_cost=(shared_exp+acquisition_expense) if label=="Republic" or (label=="Epic" and y>=2024) else shared_exp*.70+acquisition_expense
        artist_cost=0.0 if label=="Republic" or (label=="Epic" and y>=2024) else shared_exp*.30
        net=label_revenue-label_cost-interest; closing=opening+net
        annual.append(dict(year=y,label=label,plays=L["plays"],units=L["units"],trackCount=len(L["tracks"]),artistCount=len(L["artists"]),eligibleArtistCount=eligible_artist_count,releases=L["releases"],chartEntries=L["chartEntries"],grossRevenue=gross,revenueBasis=revenue_basis,licensingExpense=licensing,labelRevenue=label_revenue,artistRevenue=artist_revenue,artistLabelPayments=artist_label_payments,songExpense=song_exp,artistFixedExpense=artist_fixed,weeklyExpense=weekly_exp,netFee=net_fee,atlanticAcquisitionExpense=acquisition_expense,atlanticDebtRelief=atlantic_debt_relief,totalExpense=total_exp,labelCost=label_cost,artistCost=artist_cost,labelProfit=label_revenue-label_cost,openingNetRevenue=opening,arrearsInterest=interest,annualNetRevenue=net,closingNetRevenue=closing,saleRate=sale_rate))
        label_balances[label]=closing
    # Acquisition amounts are calculated once, at the start of the 2023 rows,
    # from Atlantic's fully closed 2022 debt balance.

    label_lookup={(x["year"],x["label"]):x for x in annual}
    by_year=defaultdict(list)
    for a in artist_agg.values(): by_year[a["year"]].append(a)
    artist_balances={}; artist_rows=[]
    for year in YEARS:
        rows=by_year[year]; denominators=defaultdict(float)
        for a in rows: denominators[(year,a["label"])] += a["units"]
        for a in rows:
            meta=artist_meta.get(a["id"],{}); label=meta.get("label_by_year", {}).get(str(year), meta.get("label")) or a["label"]
            if label not in RULES: continue
            r=RULES[label]; L=label_lookup[(year,label)]
            weight=a["units"]/max(1,denominators[(year,label)])
            revenue=L["artistRevenue"]*weight; shared=L["artistCost"]*weight
            opening=artist_balances.get(a["id"],0); interest=abs(opening)*ARTIST_ARREARS_INTEREST if opening<0 else 0
            contract=0; details=[]
            if r.get("artistSaleCost"):
                contract += a["units"]*rate(r["artistSaleCost"],r["artistSaleGrowth"],year)
                details.append("Per-record artist cost")
            if r.get("artistChartCost"):
                contract += len(a["chartTracks"])*r["artistChartCost"]
                contract += max(0,opening)*r["artistNetWorthPct"]
                details.append("Charted-song fees + 2% opening net worth")
            if r.get("artistSalesPct"):
                sales_pct=rate(r["artistSalesPct"],r.get("artistSalesGrowth",0),year)
                contract += revenue*sales_pct; details.append(f"{sales_pct:.2%} of individual artist annual revenue")
            if a["units"] >= ARTIST_ANNUAL_PAYMENT_MIN_UNITS and r.get("artistAnnualFee"):
                contract += r["artistAnnualFee"]; details.append(f'${r["artistAnnualFee"]:,.0f} annual artist fee')
            if a["units"] >= ARTIST_ANNUAL_PAYMENT_MIN_UNITS and r.get("artistLabelPayment"):
                contract += r["artistLabelPayment"]; details.append(f'${r["artistLabelPayment"]:,.0f} additional annual label payment')
            net=revenue-shared-contract-interest; closing=opening+net
            artist_balances[a["id"]]=closing
            artist_rows.append(dict(year=year,id=a["id"],name=meta.get("name") or "Unknown artist",label=label,plays=a["plays"],units=a["units"],tracks=len(a["tracks"]),chartedSongs=len(a["chartTracks"]),revenue=revenue,sharedExpense=shared,contractExpense=contract,arrearsInterest=interest,expenseDetail=" + ".join(details),expenses=shared+contract+interest,openingNetRevenue=opening,annualNetRevenue=net,net=net,closingNetRevenue=closing,closingWorth=closing))
    artist_rows.sort(key=lambda x:(-x["revenue"], -x["units"], -x["net"], x["year"], x["name"].casefold()))
    top_rankings={}
    for year_filter in ["all"] + YEARS:
        for label_filter in ["all"] + LABELS:
            subset=[a for a in artist_rows if (year_filter=="all" or a["year"]==year_filter) and (label_filter=="all" or a["label"]==label_filter)]
            totals={}
            for a in subset:
                key=(a["id"],a["label"])
                if key not in totals:
                    totals[key]={"name":a["name"],"net":0}
                totals[key]["net"] += a["net"]
            top_rankings[f"{year_filter}|{label_filter}"]=sorted(totals.values(),key=lambda x:-x["net"])[:8]
    stamp=datetime.now(timezone.utc).isoformat()
    annual_payload=dict(schema_version=1,generated_at=stamp,formula_version="2018-2026-v1",source_events=d.get("source_events",0),debutCoverage={"total":len(tracks),"missing":sum(1 for t in tracks.values() if t.get("hot100_debut_year") in (None,"")),"fallbackBilling":sum(1 for t in tracks.values() if t.get("debut_year_fallback"))},annual=annual,topArtistRankings=top_rankings)
    artist_payload=dict(schema_version=1,generated_at=stamp,artistAnnual=[[a["year"],a["id"],a["name"],a["label"],a["plays"],a["units"],a["tracks"],a["chartedSongs"],a["revenue"],a["sharedExpense"],a["contractExpense"],a["arrearsInterest"],a["expenses"],a["openingNetRevenue"],a["annualNetRevenue"],a["closingNetRevenue"]] for a in artist_rows])
    OUT.write_text(json.dumps(annual_payload,separators=(",",":"),ensure_ascii=False)+"\n",encoding="utf-8")
    ARTIST_OUT.write_text(json.dumps(artist_payload,separators=(",",":"),ensure_ascii=False)+"\n",encoding="utf-8")
    print(f"Built {OUT}: {len(annual)} annual label rows; {ARTIST_OUT}: {len(artist_rows)} artist-year rows")

if __name__=="__main__": main()
