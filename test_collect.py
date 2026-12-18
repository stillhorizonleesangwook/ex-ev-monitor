import json
import unittest
from collect import parse, normalize, collect, DataError
from io import BytesIO
class CollectorTests(unittest.TestCase):
    row = {"statNm":"테스트 휴게소","statId":"0001","chgerId":"01","busiId":"ME","stat":"3","privateField":"omit"}
    def test_xml(self):
        self.assertEqual(parse(b"<response><header><resultCode>00</resultCode></header><body><totalCount>1</totalCount><items><item><stat>2</stat></item></items></body></response>"), (1,[{"stat":"2"}]))
    def test_flat_xml(self):
        self.assertEqual(parse(b"<response><resultCode>00</resultCode><totalCount>1</totalCount><items><item><stat>2</stat></item></items></response>"), (1,[{"stat":"2"}]))
    def test_namespaced_xml(self):
        self.assertEqual(parse(b'<response xmlns="urn:test"><resultCode>00</resultCode><totalCount>0</totalCount><items/></response>'),(0,[]))
    def test_json(self):
        obj={"resultCode":"00","totalCount":1,"items":{"item":[self.row]}}
        result=collect("dummy",request=lambda *a,**kw: BytesIO(json.dumps(obj).encode()))
        self.assertEqual(result["statusCounts"],{"3":1})
        self.assertEqual(result["stationCount"],1)
        self.assertNotIn("privateField",result["items"][0])
    def test_nested_json_and_single_item(self):
        obj={"response":{"header":{"resultCode":0},"body":{"totalCount":"1","items":{"item":self.row}}}}
        self.assertEqual(parse(json.dumps(obj).encode()),(1,[self.row]))
    def test_flat_count_nested_items(self):
        obj={"resultCode":"00","totalCount":"1","body":{"items":[self.row]}}
        self.assertEqual(parse(json.dumps(obj).encode()),(1,[self.row]))
    def test_no_total(self):
        with self.assertRaisesRegex(DataError,"missing totalCount"):
            parse(b'{"resultCode":"00","items":[]}')
    def test_null_body(self):
        with self.assertRaises(DataError):
            parse(b'{"resultCode":"00","body":null,"items":[],"totalCount":null}')
    def test_filter_dedup(self):
        self.assertEqual(len(normalize([self.row,self.row,dict(self.row,statNm="도심"),dict(self.row,delYn="Y")])),1)
    def test_bad_response(self):
        with self.assertRaises(DataError): parse(b'{"resultCode":"30","totalCount":0}')
    def test_pagination_cap(self):
        other=dict(self.row,chgerId="02")
        pages=iter([{"resultCode":"00","totalCount":2,"numOfRows":1,"pageNo":1,"items":[self.row]},
                    {"resultCode":"00","totalCount":2,"numOfRows":1,"pageNo":2,"items":[other]}])
        out=collect("dummy",request=lambda *a,**kw: BytesIO(json.dumps(next(pages)).encode()))
        self.assertEqual(len(out["items"]),2)
if __name__=="__main__": unittest.main()
