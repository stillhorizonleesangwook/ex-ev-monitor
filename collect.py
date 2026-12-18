"""Collect public EV charger snapshots; never log the key or raw API response."""
import datetime as dt
import json
import os
import pathlib
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = "https://apis.data.go.kr/B552584/EvCharger/getChargerInfo"
FIELDS = ("statNm","statId","chgerId","busiId","busiNm","addr","lat","lng",
          "output","powerType","stat","statUpdDt","chgerType","useTime","zcode")
SIZE = 9999

def parse(raw):
    if raw.lstrip().startswith(b"<"):
        root = ET.fromstring(raw)
        head = root.find("./header")
        body = root.find("./body")
        if head is None or body is None:
            raise ValueError("Unexpected XML response")
        result = head.findtext("resultCode")
        total = body.findtext("totalCount")
        rows = [{child.tag: child.text or "" for child in item}
                for item in body.findall("./items/item")]
    else:
        obj = json.loads(raw)
        if "response" in obj:
            obj = obj["response"]
        head = obj.get("header", obj)
        body = obj.get("body", obj)
        result = head.get("resultCode")
        total = body.get("totalCount")
        items = body.get("items") or {}
        rows = items.get("item", []) if isinstance(items, dict) else items
        if isinstance(rows, dict):
            rows = [rows]
    if str(result) != "00" or not isinstance(rows, list):
        raise ValueError("API returned failure or invalid structure")
    return int(total), rows

def normalize(rows):
    unique = {}
    for row in rows:
        if "휴게소" not in str(row.get("statNm", "")):
            continue
        if str(row.get("delYn", "")).upper() == "Y":
            continue
        if not row.get("statId") or not row.get("chgerId"):
            continue
        item = {k: str(row.get(k) or "") for k in FIELDS}
        item["stat"] = item["stat"] if item["stat"] in {"1","2","3","4","5","9"} else "9"
        unique[(item["busiId"], item["statId"], item["chgerId"])] = item
    return list(unique.values())

def collect(key, request=urllib.request.urlopen):
    rows = []
    page = 1
    while True:
        params = urllib.parse.urlencode(dict(serviceKey=key,pageNo=page,numOfRows=SIZE))
        with request(BASE+"?"+params, timeout=90) as response:
            total, batch = parse(response.read())
        if len(batch) != min(SIZE, max(total-(page-1)*SIZE, 0)):
            raise ValueError("Incomplete pagination")
        rows.extend(batch)
        if page * SIZE >= total:
            break
        page += 1
        if page > 200:
            raise ValueError("Page limit reached")
    candidates = normalize(rows)
    if not candidates:
        raise ValueError("No candidates returned; verify API and scope")
    return {"collectedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
            "source":"한국환경공단 API 15076352 / getChargerInfo",
            "scope":"휴게소 명칭 기반 후보 (한국도로공사 관리대상 미검증)",
            "sourceRecordCount":len(rows), "items":candidates}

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
        print(f"Snapshot collected: {len(out['items'])} candidate chargers")
        return 0
    except Exception as exc:
        # Exception URLs and response bodies may contain credentials.
        print("Collection failed (" + type(exc).__name__ + "). Check approval for API 15076352, quota and response schema.")
        return 1

if __name__ == "__main__":
    sys.exit(main())
