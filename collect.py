"""Secure EV charger snapshot collector; only safe schema diagnostics are logged."""
import datetime as dt
import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter

BASE = "https://apis.data.go.kr/B552584/EvCharger/getChargerInfo"
FIELDS = ("statNm","statId","chgerId","busiId","busiNm","addr","lat","lng",
          "output","powerType","stat","statUpdDt","chgerType","useTime","zcode")
SIZE = 9999
MAX_PAGES = 300
VALID = {"1","2","3","4","5","9"}
class DataError(ValueError): pass

def xml_value(el):
    children = list(el)
    if not children:
        return (el.text or "").strip()
    out = {}
    for child in children:
        k = child.tag.rsplit("}",1)[-1]
        v = xml_value(child)
        if k not in out:
            out[k] = v
        elif isinstance(out[k],list):
            out[k].append(v)
        else:
            out[k] = [out[k],v]
    return out

def mapping(x):
    return x if isinstance(x,dict) else {}

def first(key,*parts):
    for part in parts:
        if key in part and part[key] is not None and part[key] != "":
            return part[key]
    return None

def integer(value,field,required=True):
    if value is None or value == "":
        if required: raise DataError("missing "+field)
        return None
    try:
        if isinstance(value,bool): raise ValueError()
        n = int(str(value).strip().replace(",",""))
        if n < 0: raise ValueError()
        return n
    except (ValueError,TypeError):
        raise DataError("invalid "+field) from None

def rows_from(value):
    if value is None or value == "" or value == {}: return []
    if isinstance(value,list):
        return value
    if isinstance(value,dict):
        if "item" in value:
            item = value["item"]
            return [item] if isinstance(item,dict) else rows_from(item)
        if "statId" in value: return [value]
    raise DataError("unexpected items structure")

def decode(raw):
    raw = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    if raw.startswith(b"<"):
        root = ET.fromstring(raw)
        obj = xml_value(root)
        fmt = "XML"
    else:
        obj = json.loads(raw)
        fmt = "JSON"
    if not isinstance(obj,dict):
        raise DataError("unexpected root type")
    obj = mapping(obj.get("response",obj))
    head = mapping(obj.get("header"))
    body = mapping(obj.get("body"))
    common = mapping(obj.get("cmmMsgHeader"))
    code = first("resultCode",head,body,obj)
    if code is None:
        code = first("returnReasonCode",common,obj)
    # Print only fixed, known metadata field presence; no values from raw payload.
    diag = f"format={fmt}; header={bool(head)}; body={bool(body)}; resultCode_present={code is not None}; totalCount_present={first('totalCount',body,obj,head) is not None}"
    if str(code).strip() not in {"00","0"}:
        # Only numeric/canonical API codes, never raw arbitrary message or URL.
        safe = str(code).strip()
        safe = safe if safe.isascii() and safe.isdigit() and len(safe)<=4 else "unknown"
        raise DataError(f"API result code {safe}; {diag}")
    source = first("items",body,obj)
    if source is None: source = first("item",body,obj)
    if source is None:
        # A documented empty result is allowed only if total count is 0.
        if str(first("totalCount",body,obj,head)) != "0":
            raise DataError("missing items; "+diag)
    rows = rows_from(source)
    if any(not isinstance(row,dict) for row in rows):
        raise DataError("non-object charger record; "+diag)
    total_raw = first("totalCount",body,obj,head)
    try:
        total = integer(total_raw,"totalCount")
        size = integer(first("numOfRows",body,obj,head),"numOfRows",False)
        page = integer(first("pageNo",body,obj,head),"pageNo",False)
    except DataError as exc:
        raise DataError(str(exc)+"; "+diag) from None
    return total,rows,size,page,diag

def parse(raw):
    total,rows,*_ = decode(raw)
    return total,rows

def normalize(rows):
    unique = {}
    for row in rows:
        if "휴게소" not in str(row.get("statNm","")): continue
        if str(row.get("delYn","")).upper() == "Y": continue
        if row.get("statId") in ("",None) or row.get("chgerId") in ("",None): continue
        item = {k:str(row.get(k) if row.get(k) is not None else "") for k in FIELDS}
        item["stat"] = item["stat"] if item["stat"] in VALID else "9"
        unique[(item["busiId"],item["statId"],item["chgerId"])] = item
    return list(unique.values())

def collect(key,request=urllib.request.urlopen):
    all_rows = []
    page = 1
    size = SIZE
    while True:
        params = urllib.parse.urlencode(dict(serviceKey=key,pageNo=page,numOfRows=size,dataType="JSON"))
        with request(BASE+"?"+params,timeout=90) as response:
            total,batch,reported_size,reported_page,diag = decode(response.read())
        if reported_page is not None and reported_page != page:
            raise DataError("unexpected page number; "+diag)
        if page == 1 and reported_size and reported_size <= size:
            size = reported_size
        if page == 1 and 0 < len(batch) < size and total > len(batch):
            # Some servers silently cap the page size.
            size = len(batch)
        if page == 1: print("First response schema: "+diag+f"; total={total}; page_size={size}",flush=True)
        if len(batch) == 0 and len(all_rows)<total:
            raise DataError("empty page before reported total")
        if len(batch)>size:
            raise DataError("page larger than requested")
        all_rows.extend(batch)
        if len(all_rows)>=total:
            break
        if len(batch)<size:
            raise DataError("short intermediate page; refusing incomplete snapshot")
        page += 1
        if page>MAX_PAGES: raise DataError("page safety limit reached")
        if page%10==0: print(f"Pagination: page {page}, records received {len(all_rows)}",flush=True)
    candidates = normalize(all_rows)
    if not candidates:
        raise DataError("no rest-area candidates")
    counts = Counter(x["stat"] for x in candidates)
    return {"version":"1.1","collectedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
            "source":"한국환경공단 API 15076352 / getChargerInfo",
            "scope":"휴게소 명칭 기반 후보 (한국도로공사 관리대상 미검증)",
            "sourceRecordCount":len(all_rows),"pages":page,"statusCounts":dict(counts),
            "stationCount":len({x["statId"] for x in candidates}),"items":candidates}

def main():
    key = os.environ.get("EV_API_KEY","").strip()
    if not key:
        print("EV_API_KEY missing; register a rotated decoding key in GitHub Secrets.")
        return 2
    try:
        out = collect(key)
        path = pathlib.Path("data.json.tmp")
        path.write_text(json.dumps(out,ensure_ascii=False),encoding="utf-8")
        path.replace("data.json")
        summary = {k:out[k] for k in ("version","collectedAt","sourceRecordCount","pages","stationCount","statusCounts")}
        summary["chargerCount"]=len(out["items"])
        print("VERIFIED_SNAPSHOT "+json.dumps(summary,ensure_ascii=False),flush=True)
        return 0
    except DataError as exc:
        # DataError messages are composed solely from controlled diagnostic strings.
        print(f"Collection failed: {exc}")
        return 1
    except Exception as exc:
        # Never log raw exception messages, URLs, code locals or response bodies.
        import traceback
        last=traceback.extract_tb(exc.__traceback__)[-1]
        print(f"Collection failed ({type(exc).__name__}) in {last.name}:{last.lineno}")
        return 1

if __name__ == "__main__": sys.exit(main())
