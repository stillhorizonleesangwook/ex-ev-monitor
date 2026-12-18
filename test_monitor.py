import datetime as dt
import json
import tempfile
import unittest
from unittest.mock import patch
from io import BytesIO
from pathlib import Path
from monitor import (Budget, CAP, DataError, fetch_pages, build_baseline, merge_status,
                     migrate, apply_mapping, baseline_due, iso, status_update)
T="2026-12-18T04:20:00+00:00"
T2="2026-12-18T04:25:00+00:00"
ROW={"busiId":"ME","statId":"0001","chgerId":"01","statNm":"테스트 휴게소","stat":"2","statUpdDt":"20261218132000"}
META={"startedAt":T,"completedAt":T,"pages":1,"records":1,"volatileTotal":False}
POLL={"startedAt":T2,"completedAt":T2,"pages":1,"records":1,"volatileTotal":False}
class Tests(unittest.TestCase):
    def test_update(self):
        s=build_baseline([ROW],META)
        merge_status(s,[dict(ROW,stat="3",statUpdDt="20261218132400")],POLL)
        self.assertEqual(s["items"][0]["stat"],"3")
        self.assertEqual(s["delta"]["changed"],1)
        self.assertFalse(s["coverageGap"])
    def test_older_ignored(self):
        s=build_baseline([ROW],META)
        merge_status(s,[dict(ROW,stat="3",statUpdDt="20261218131900")],POLL)
        self.assertEqual(s["items"][0]["stat"],"2")
        self.assertEqual(s["delta"]["ignoredOlder"],1)
    def test_missing_row_preserved(self):
        s=build_baseline([ROW],META)
        merge_status(s,[],POLL)
        self.assertEqual(s["items"][0]["stat"],"2")
    def test_unknown_not_added(self):
        s=build_baseline([ROW],META)
        merge_status(s,[dict(ROW,statId="0002")],POLL)
        self.assertEqual(len(s["items"]),1)
        self.assertEqual(s["delta"]["unmatched"],1)
    def test_gap_warning(self):
        s=build_baseline([ROW],META)
        merge_status(s,[],dict(POLL,startedAt="2026-12-18T04:35:00+00:00"))
        self.assertTrue(s["coverageGap"])
    def test_conflicting_equal_time(self):
        s=build_baseline([ROW],META)
        merge_status(s,[dict(ROW,stat="3")],POLL)
        self.assertEqual(s["items"][0]["stat"],"2")
        self.assertTrue(s["coverageGap"])
    def test_seed(self):
        s=migrate({"version":"1.1","collectedAt":T,"items":[ROW.copy()]})
        self.assertEqual(s["version"],"1.2")
        self.assertTrue(s["coverageGap"])
    def test_kst_daily_refresh(self):
        s=build_baseline([ROW],META)
        self.assertFalse(baseline_due(s,dt.datetime.fromisoformat(T2)))
        self.assertTrue(baseline_due(s,dt.datetime.fromisoformat("2026-12-18T15:01:00+00:00")))
    def test_quota(self):
        with tempfile.TemporaryDirectory() as d:
            b=Budget(Path(d)/"budget.json")
            b.data["used"]=CAP-1
            b.use()
            with self.assertRaises(DataError): b.use()
    def test_status_pages(self):
        with tempfile.TemporaryDirectory() as d:
            b=Budget(Path(d)/"budget.json")
            def request(url,**kw):
                self.assertIn("getChargerStatus",url)
                self.assertIn("period=10",url)
                return BytesIO(json.dumps({"resultCode":"00","totalCount":1,"items":[ROW]}).encode())
            rows,m=fetch_pages("dummy","getChargerStatus",b,request,10)
            self.assertEqual(rows,[ROW]); self.assertEqual(m["pages"],1)
            self.assertEqual(b.data["used"],1)
    def test_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"map.csv"
            p.write_text("busiId,statId,chgerId,restAreaCode,restAreaName,route,region,direction,source\nME,0001,01,R1,테스트,노선,권역,방향,공식자료 검증\n",encoding="utf-8")
            rows=[ROW.copy(),dict(ROW,chgerId="02")]
            self.assertEqual(apply_mapping(rows,p),1)
            self.assertFalse(rows[1]["mappingVerified"])
    def test_regional_fallback(self):
        data=build_baseline([dict(ROW,zcode="47")],META)
        with patch("monitor.fetch_pages",side_effect=[DataError("API timeout"),([dict(ROW,stat="3",statUpdDt="20261218132400")],POLL)]) as call:
            self.assertEqual(status_update(data,"dummy",None),"regional-delta")
            self.assertEqual(call.call_args.kwargs["zcode"],"47")
        self.assertEqual(data["lastDeltaStatus"],"regional")
        self.assertTrue(data["coverageGap"])
    def test_failure_preserves_inventory(self):
        data=build_baseline([dict(ROW,zcode="47")],META)
        with patch("monitor.fetch_pages",side_effect=TimeoutError("never log raw message")):
            self.assertEqual(status_update(data,"dummy",None),"cached")
        self.assertEqual(data["items"][0]["stat"],"2")
        self.assertEqual(data["lastDeltaStatus"],"failed")
        self.assertTrue(data["coverageGap"])
if __name__=="__main__": unittest.main()
