"""EX-EV 1.2: daily inventory + overlapping status deltas, persistent state."""
import csv
import datetime as dt
import json
import os
from pathlib import Path
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from collect import decode, normalize, DataError, SIZE, VALID

UTC=dt.timezone.utc
KST=dt.timezone(dt.timedelta(hours=9))
API="https://apis.data.go.kr/B552584/EvCharger/"
SEED="https://stillhorizonleesangwook.github.io/ex-ev-monitor/data.json"
CAP=800 # conservative local per-KST-day guard; not a provider quota measurement
WINDOW=10
VERSION="1.2"

def now(): return dt.datetime.now(UTC)
def iso(t=None): return (t or now()).isoformat()
def date_kst(t=None): return (t or now()).astimezone(KST).date().isoformat()

def parse_iso(value):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.astimezone(UTC) if t.tzinfo else None
    except (ValueError,TypeError): return None

def event_time(x):
    try:
        return dt.datetime.strptime(str(x),"%Y%m%d%H%M%S").replace(tzinfo=KST).astimezone(UTC)
    except (ValueError,TypeError): return None

def write_json(path,value):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    tmp.replace(path)

class Budget:
    def __init__(self,path):
        self.path=path
        self.data={}
        if path.exists():
            self.data=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(self.data,dict): raise DataError("invalid quota ledger")
        self.reset_if_needed()
    def reset_if_needed(self):
        if self.data.get("date")!=date_kst():
            self.data={"date":date_kst(),"used":0}
    def use(self):
        self.reset_if_needed()
        if int(self.data["used"])>=CAP:
            raise DataError("local daily request guard reached")
        self.data["used"]+=1
        write_json(self.path,self.data)

def charger_key(x):
    return tuple(str(x.get(k) or "") for k in ("busiId","statId","chgerId"))

def fetch_pages(key,op,budget,request=urllib.request.urlopen,period=None):
    records=[]; page=1; size=SIZE; prior_total=None; volatile=False
    started=now()
    max_pages=120 if op=="getChargerInfo" else 30
    while True:
        budget.use()
        p=dict(serviceKey=key,pageNo=page,numOfRows=size,dataType="JSON")
        if period is not None: p["period"]=period
        with request(API+op+"?"+urllib.parse.urlencode(p),timeout=90) as res:
            total,rows,reported_size,reported_page,diag=decode(res.read())
        if reported_page is not None and reported_page!=page:
            raise DataError("page number mismatch")
        if page==1:
            if reported_size and reported_size<=size: size=reported_size
            if 0<len(rows)<size and total>len(rows): size=len(rows)
            print(f"{op}: {diag}; total={total}; page_size={size}",flush=True)
        if prior_total is not None and prior_total!=total: volatile=True
        prior_total=total
        if len(rows)>size: raise DataError("page larger than requested")
        records.extend(rows)
        if page*size>=total: break
        if not rows or len(rows)<size:
            raise DataError("incomplete intermediate page")
        if page>=max_pages: raise DataError("per-run page guard reached")
        page+=1
        if page%10==0: print(f"{op} page {page}; records={len(records)}",flush=True)
    return records,{"pages":page,"records":len(records),"startedAt":iso(started),
                    "completedAt":iso(),"volatileTotal":volatile}

def valid_seed(data):
    if not isinstance(data,dict) or data.get("version") not in {"1.1","1.2"}:
        raise DataError("invalid seed version")
    if not parse_iso(data.get("collectedAt")) or not isinstance(data.get("items"),list) or not data["items"]:
        raise DataError("invalid seed contents")
    if any(not isinstance(x,dict) or not all(charger_key(x)[1:]) or str(x.get("stat")) not in VALID for x in data["items"]):
        raise DataError("invalid seed charger records")
    if len({charger_key(x) for x in data["items"]})!=len(data["items"]):
        raise DataError("duplicate seed charger keys")
    return data

def migrate(data):
    out=valid_seed(data)
    if out["version"]=="1.1":
        out["version"]=VERSION
        out["baselineAt"]=out["collectedAt"]
        out["baselineStartedAt"]=None
        out["lastPollStartedAt"]=None
        out["lastPollCompletedAt"]=None
        out["coverageGap"]=True
        out["coverageNote"]="v1.1 기준 스냅샷에서 이어받음; 다음 전체 재수집 전까지 변경 누락 가능"
        for x in out["items"]:
            x["statusOrigin"]="baseline"
    return out

def baseline_due(data,t=None):
    if data is None: return True
    at=parse_iso(data.get("baselineAt"))
    return not at or date_kst(at)!=date_kst(t)

def load_seed(path):
    if path.exists():
        return migrate(json.loads(path.read_text(encoding="utf-8")))
    try:
        with urllib.request.urlopen(SEED,timeout=20) as r:
            buf=r.read(6_000_001)
        if len(buf)>6_000_000: raise DataError("seed too large")
        seed=migrate(json.loads(buf))
        print(f"Prior published verified snapshot reused: {len(seed['items'])} charger records",flush=True)
        return seed
    except Exception as exc:
        print(f"Published seed unavailable ({type(exc).__name__}); full inventory required",flush=True)
        return None

def build_baseline(rows,meta):
    candidates=normalize(rows)
    if not candidates: raise DataError("no rest-area candidates in full inventory")
    for x in candidates: x["statusOrigin"]="baseline"
    return {"version":VERSION,"baselineAt":meta["completedAt"],"baselineStartedAt":meta["startedAt"],
            "collectedAt":meta["completedAt"],"sourceRecordCount":len(rows),"fullPages":meta["pages"],
            "lastPollStartedAt":None,"lastPollCompletedAt":None,"items":candidates,
            "coverageGap":bool(meta["volatileTotal"]),"coverageNote":"전체 스냅샷 페이지별 조회시각 상이"}

def merge_status(data,rows,meta):
    matched=0; changed=0; ignoredOlder=0; unmatched=0; invalid=0
    bykey={charger_key(x):x for x in data["items"]}
    last=parse_iso(data.get("lastPollStartedAt")) or parse_iso(data.get("baselineAt"))
    started=parse_iso(meta["startedAt"])
    gap=not last or not started or (started-last).total_seconds()>WINDOW*60
    # A long full scan is not an instantaneous snapshot.
    fullstart=parse_iso(data.get("baselineStartedAt"))
    fullend=parse_iso(data.get("baselineAt"))
    if not data.get("lastPollStartedAt") and fullstart and fullend and (fullend-fullstart).total_seconds()>WINDOW*60:
        gap=True
    for row in rows:
        k=charger_key(row)
        if not all(k) or str(row.get("stat")) not in VALID:
            invalid+=1; continue
        old=bykey.get(k)
        if old is None:
            unmatched+=1; continue
        after=event_time(row.get("statUpdDt"))
        before=event_time(old.get("statUpdDt"))
        if after is None:
            invalid+=1; continue
        matched+=1
        if before and after<before:
            ignoredOlder+=1; continue
        if before and after==before and str(row["stat"])!=old["stat"]:
            invalid+=1; continue
        if old["stat"]!=str(row["stat"]): changed+=1
        old["stat"]=str(row["stat"])
        old["statUpdDt"]=str(row["statUpdDt"])
        old["statusOrigin"]="delta"
    data["coverageGap"]=bool(data.get("coverageGap") or gap or meta["volatileTotal"] or invalid)
    data["coverageNote"]=("10분 조회 공백·페이지 변동·잘못된 이벤트 가능; 미갱신 상태는 참고값"
                          if data["coverageGap"] else "최근 10분 변경정보 연속 수집; 공급자 지연 가능")
    data["lastPollStartedAt"]=meta["startedAt"]
    data["lastPollCompletedAt"]=meta["completedAt"]
    data["collectedAt"]=meta["completedAt"]
    data["delta"]={**meta,"matched":matched,"changed":changed,"ignoredOlder":ignoredOlder,
                   "unmatched":unmatched,"invalid":invalid,"windowMinutes":WINDOW}

def apply_mapping(items,path):
    fields=("restAreaCode","restAreaName","route","region","direction","source")
    maps={}
    with path.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            k=charger_key(row)
            if not all(k) or not row.get("restAreaCode") or not row.get("source"):
                raise DataError("mapping missing ID, code or evidence")
            if k in maps: raise DataError("duplicate mapping key")
            maps[k]=row
    for x in items:
        matched=maps.get(charger_key(x))
        x["mappingVerified"]=bool(matched)
        for k in fields:
            if k!="source": x[k]=matched.get(k,"") if matched else ""
        x["mappingSource"]=matched.get("source","") if matched else ""
    return sum(bool(x["mappingVerified"]) for x in items)

def summary(data,budget,mode,started):
    data["version"]=VERSION
    data["source"]="한국환경공단 API 15076352 / getChargerInfo + getChargerStatus"
    data["scope"]="휴게소 명칭 기반 후보; 별도 검증 매핑만 도로공사 관리대상"
    data["stationCount"]=len({(x["busiId"],x["statId"]) for x in data["items"]})
    data["statusCounts"]=dict(Counter(x["stat"] for x in data["items"]))
    data["collectionMode"]=mode
    data["durationSeconds"]=round(time.monotonic()-started,1)
    data["requestBudget"]={"date":budget.data["date"],"used":budget.data["used"],"limit":CAP}
    data["verifiedMappingCount"]=apply_mapping(data["items"],Path("config/rest_area_map.csv"))
    log={k:data.get(k) for k in ("version","baselineAt","lastPollCompletedAt","collectionMode","sourceRecordCount","stationCount","statusCounts","verifiedMappingCount","durationSeconds","coverageGap","delta","requestBudget")}
    log["chargerCount"]=len(data["items"])
    print("VERIFIED_MONITOR "+json.dumps(log,ensure_ascii=False),flush=True)
    return data

def run():
    key=os.environ.get("EV_API_KEY","").strip()
    if not key: raise DataError("EV_API_KEY missing")
    state=Path(".ev-state"); state.mkdir(exist_ok=True)
    path=state/"data.json"
    budget=Budget(state/"budget.json")
    started=time.monotonic()
    data=load_seed(path)
    mode="delta"
    if baseline_due(data) or os.environ.get("FORCE_FULL")=="true":
        rows,meta=fetch_pages(key,"getChargerInfo",budget)
        data=build_baseline(rows,meta)
        mode="full+delta"
    rows,meta=fetch_pages(key,"getChargerStatus",budget,period=WINDOW)
    merge_status(data,rows,meta)
    summary(data,budget,mode,started)
    if sum(data["statusCounts"].values())!=len(data["items"]): raise DataError("status counts mismatch")
    write_json(path,data)

def main():
    try:
        run(); return 0
    except DataError as exc:
        print("Monitor failed: "+str(exc),flush=True); return 1
    except Exception as exc:
        # No raw response, URL or exception values.
        print("Monitor failed ("+type(exc).__name__+")",flush=True); return 1

if __name__=="__main__": sys.exit(main())
