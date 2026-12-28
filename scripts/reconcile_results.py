#!/usr/bin/env python3
"""Reconcile immutable GoalScope predictions and publish calibration metrics."""
import json, math, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

HISTORY = Path("data/prediction-history.jsonl")
SETTLEMENTS = Path("data/prediction-settlements.json")
ANALYTICS = Path("data/analytics.json")
RETENTION_DAYS = 14
SELECTION_RULE = "p80-lift5-v1"  # must match update_fixtures.py
MAX_WINDOW_DAYS = 10
RECHECK_DAYS = 3
MAX_ID_LOOKUPS = 5
REQUEST_INTERVAL = 6.5
BANDS = [(0,60),(60,70),(70,80),(80,85),(85,90),(90,95),(95,100.000001)]

def load_history():
    if not HISTORY.exists(): return []
    records=[]
    for n,line in enumerate(HISTORY.read_text(encoding="utf-8").splitlines(),1):
        if not line.strip(): continue
        try: record=json.loads(line)
        except json.JSONDecodeError as exc: raise RuntimeError(f"Invalid prediction history line {n}: {exc}") from exc
        if not isinstance(record,dict) or record.get("fixture_id") is None:
            raise RuntimeError(f"Invalid prediction history record on line {n}")
        records.append(record)
    return records

def kickoff_date(record):
    try:
        value=record["kickoff_utc"].replace(" ","T").replace("Z","+00:00")
        parsed=datetime.fromisoformat(value)
        if parsed.tzinfo is None: parsed=parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).date()
    except (ValueError,KeyError,AttributeError,TypeError):
        return None

def records_to_check(records, settlements, today):
    """Check every due unsettled record and recheck recent terminal results for corrections."""
    due=[]
    for rec in records:
        day=kickoff_date(rec)
        if day is None or day>today: continue
        state=settlements.get(str(rec["fixture_id"]),{}).get("settlement_status")
        if state not in {"settled","void"} or (today-day).days<=RECHECK_DAYS:
            due.append(rec)
    return due

def date_windows(days):
    """Group requested dates into contiguous windows no longer than ten days (end exclusive)."""
    windows=[]
    for day in sorted(set(days)):
        end=day+timedelta(days=1)
        if windows and (end-windows[-1][0]).days<=MAX_WINDOW_DAYS:
            windows[-1][1]=end
        else:
            windows.append([day,end])
    return [tuple(window) for window in windows]

def request_json(token, path):
    time.sleep(REQUEST_INTERVAL)
    req=urllib.request.Request("https://api.football-data.org/v4/"+path,
        headers={"X-Auth-Token":token,"Accept":"application/json"})
    try:
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req,timeout=35) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or attempt == 2:
                    raise
                time.sleep(10*(attempt+1))
    except urllib.error.HTTPError as exc:
        # Do not expose provider response bodies in workflow logs.
        raise RuntimeError(f"RESULT_RECONCILIATION_HTTP_{exc.code}") from exc

def fetch_results(token, records, settlements, today):
    due=records_to_check(records,settlements,today)
    matches=[]
    for start,end in date_windows(kickoff_date(record) for record in due if kickoff_date(record)):
        query=urllib.parse.urlencode({"dateFrom":start.isoformat(),"dateTo":end.isoformat()})
        matches.extend(request_json(token,"matches?"+query).get("matches",[]))
    found={str(match.get("id")) for match in matches if match.get("id") is not None}
    missing={str(record["fixture_id"]):kickoff_date(record) for record in due
             if str(record["fixture_id"]) not in found and kickoff_date(record)<today}
    ids=sorted(missing,key=lambda fid:(missing[fid],fid))
    if len(ids)>MAX_ID_LOOKUPS:
        offset=(today.toordinal()*MAX_ID_LOOKUPS)%len(ids)
        ids=ids[offset:]+ids[:offset]
    for fixture_id in ids[:MAX_ID_LOOKUPS]:
        try:
            result=request_json(token,"matches/"+urllib.parse.quote(fixture_id))
            if isinstance(result,dict) and result.get("id") is not None:
                matches.append(result)
            elif isinstance(result,dict) and isinstance(result.get("match"),dict):
                matches.append(result["match"])
        except RuntimeError as exc:
            print(f"Warning: {exc} fixture_id={fixture_id}")
    return matches

def score_90(match):
    score=match.get("score") or {}
    node=score.get("regularTime") or score.get("fullTime") or {}
    home,away=node.get("home"),node.get("away")
    if not isinstance(home,int) or not isinstance(away,int) or home<0 or away<0:
        return None
    return home,away

def outcomes(home,away):
    total = home + away
    outcomes = {
        "Home win": home > away,
        "Draw": home == away,
        "Away win": away > home,
        "Home or draw": home >= away,
        "Draw or away": away >= home,
        "Home or away": home != away,
        "Both teams to score": home > 0 and away > 0,
        "Both teams not to score": home == 0 or away == 0,
    }
    for line in (0, 1, 2, 3):
        threshold = line + 1
        outcomes[f"Over {line + 0.5:g} goals"] = total >= threshold
        outcomes[f"Under {line + 0.5:g} goals"] = total < threshold
        outcomes[f"Home over {line + 0.5:g} goals"] = home >= threshold
        outcomes[f"Home under {line + 0.5:g} goals"] = home < threshold
        outcomes[f"Away over {line + 0.5:g} goals"] = away >= threshold
        outcomes[f"Away under {line + 0.5:g} goals"] = away < threshold
    return outcomes

def half_time_outcomes(match):
    node=(match.get("score") or {}).get("halfTime") or {}
    home,away=node.get("home"),node.get("away")
    if not isinstance(home,int) or not isinstance(away,int) or home<0 or away<0:
        return {}
    total=home+away
    return {"1H Over 0.5 goals":total>=1,"1H Over 1.5 goals":total>=2,
            "1H Home win":home>away,"1H Draw":home==away,"1H Away win":away>home}

def reconcile(records,matches,previous=None,now=None):
    now=now or datetime.now(timezone.utc)
    previous=previous or {}
    by_id={str(m.get("id")):m for m in matches if m.get("id") is not None}
    updated=dict(previous)
    for record in records:
        fid=str(record["fixture_id"])
        match=by_id.get(fid)
        old=updated.get(fid,{})
        if match is None: continue
        status=match.get("status")
        entry={"fixture_id":record["fixture_id"],"status":status or "UNKNOWN",
               "home_team":record.get("home_team"),"away_team":record.get("away_team"),
               "competition":record.get("competition"),"updated_at":now.isoformat(timespec="seconds")}
        if status=="FINISHED":
            result=score_90(match)
            if result is None:
                entry.update({"settlement_status":"pending_review","reason":"Missing valid 90-minute score"})
            else:
                home,away=result
                entry.update({"settlement_status":"settled","home_goals":home,"away_goals":away,
                    "outcomes":{**outcomes(home,away),**half_time_outcomes(match)},"settled_at":old.get("settled_at") or now.isoformat(timespec="seconds"),
                    "correction_count":old.get("correction_count",0)+(1 if old.get("home_goals") is not None and (old.get("home_goals"),old.get("away_goals"))!=(home,away) else 0)})
        elif status=="CANCELLED":
            entry.update({"settlement_status":"void","reason":"Fixture cancelled"})
        elif status=="AWARDED":
            entry.update({"settlement_status":"manual_review","reason":"Awarded result excluded pending manual review"})
        elif status in {"POSTPONED","SUSPENDED"}:
            day=kickoff_date(record)
            age=(now.astimezone(timezone.utc).date()-day).days if day else 0
            if age>=RETENTION_DAYS:
                entry.update({"settlement_status":"void","reason":f"Postponed/suspended for at least {RETENTION_DAYS} days"})
            else:
                entry.update({"settlement_status":"pending","reason":"Fixture postponed or suspended"})
        else:
            entry.update({"settlement_status":"pending","reason":"Awaiting final result"})
        # A stale provider response must not undo a result already settled.
        if old.get("settlement_status")=="settled" and entry["settlement_status"] in {"pending","pending_review"}:
            continue
        updated[fid]=entry
    return updated

def metric_block(rows):
    n=len(rows)
    if not n: return {"sample_size":0,"accuracy_percent":None,"brier_score":None,"log_loss":None}
    hits=sum(1 for p,y in rows if (p>=50)==y)
    brier=sum((p-y)**2 for p,y in rows)/n
    eps=1e-15
    ll=-sum(y*math.log(max(eps,min(1-eps,p)))+(1-y)*math.log(max(eps,min(1-eps,1-p))) for p,y in rows)/n
    return {"sample_size":n,"accuracy_percent":round(hits/n*100,2),"brier_score":round(brier,5),"log_loss":round(ll,5)}

def build_analytics(records,settlements,generated_at=None):
    groups={}
    for rec in records:
        settlement=settlements.get(str(rec["fixture_id"]),{})
        if settlement.get("settlement_status")!="settled": continue
        outcomes_map=settlement.get("outcomes") or {}
        version=rec.get("model_version","unknown")
        for selection in rec.get("selections",[]):
            market=selection.get("market")
            if market not in outcomes_map: continue
            try: p=float(selection["probability"])/100
            except (TypeError,ValueError,KeyError): continue
            if not 0<=p<=1: continue
            groups.setdefault((version,market),[]).append((p,bool(outcomes_map[market]),bool(selection.get("qualifies")) and rec.get("selection_rule")==SELECTION_RULE))
    models={}
    for (version,market),rows in sorted(groups.items()):
        all_rows=[(p,y) for p,y,q in rows]
        qualified=[(p,y) for p,y,q in rows if q]
        bins=[]
        for low,high in BANDS:
            sample=[(p,y) for p,y,q in rows if low/100<=p<high/100]
            block=metric_block(sample)
            block.update({"band":f"{low}-{int(high) if high<100 else 100}%","mean_predicted_percent":round(sum(p for p,y in sample)/len(sample)*100,2) if sample else None})
            bins.append(block)
        models.setdefault(version,{})[market]={"all_predictions":metric_block(all_rows),
            "qualifying_picks":metric_block(qualified),"calibration_bands":bins}
    fixture_ids={str(r["fixture_id"]) for r in records}
    settled_ids={k for k,v in settlements.items() if v.get("settlement_status")=="settled"}
    void_ids={k for k,v in settlements.items() if v.get("settlement_status")=="void"}
    return {"generated_at":generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method":"90-minute outcomes; Brier/log loss use probabilities from 0 to 1; all archived estimates included in calibration.",
        "history_records":len(records),"settled_fixtures":len(settled_ids),
        "pending_fixtures":len(fixture_ids-settled_ids-void_ids),
        "void_fixtures":sum(1 for v in settlements.values() if v.get("settlement_status")=="void"),
        "selection_rule":SELECTION_RULE,"models":models,"limitations":["Pick results count only predictions recorded under the current selection rule.","No ROI is calculated because pre-match odds were not archived.",
        "Small samples are descriptive, not proof of predictive skill.","Model versions are kept separate."]}

def main():
    token=os.environ.get("FOOTBALL_DATA_API_KEY","").strip()
    if not token:
        print("Missing FOOTBALL_DATA_API_KEY; reconciliation requires the football-data.org fixture IDs.")
        return 2
    records=load_history()
    now=datetime.now(timezone.utc)
    previous=json.loads(SETTLEMENTS.read_text(encoding="utf-8")) if SETTLEMENTS.exists() else {"fixtures":{}}
    matches=fetch_results(token,records,previous.get("fixtures",{}),now.date())
    settled=reconcile(records,matches,previous.get("fixtures",{}),now)
    payload={"updated_at":now.isoformat(timespec="seconds"),"retention_days":RETENTION_DAYS,"fixtures":settled}
    SETTLEMENTS.parent.mkdir(parents=True,exist_ok=True)
    SETTLEMENTS.write_text(json.dumps(payload,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    analytics=build_analytics(records,settled,now.isoformat(timespec="seconds"))
    ANALYTICS.write_text(json.dumps(analytics,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(f"History: {len(records)} | Settled fixtures: {analytics['settled_fixtures']} | Pending: {analytics['pending_fixtures']} | Model versions: {len(analytics['models'])}")
    return 0

if __name__=="__main__": sys.exit(main())
