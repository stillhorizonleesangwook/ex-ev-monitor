import json
import unittest
from collect import parse, normalize, collect
from io import BytesIO

class CollectorTests(unittest.TestCase):
    row = {"statNm":"테스트 휴게소","statId":"0001","chgerId":"01","busiId":"ME","stat":"3","privateField":"omit"}

    def test_xml(self):
        self.assertEqual(parse(b"<response><header><resultCode>00</resultCode></header><body><totalCount>1</totalCount><items><item><stat>2</stat></item></items></body></response>"), (1,[{"stat":"2"}]))

    def test_json(self):
        obj = {"resultCode":"00","totalCount":1,"items":{"item":[self.row]}}
        result = collect("dummy", request=lambda *a, **kw: BytesIO(json.dumps(obj).encode()))
        self.assertEqual(result["items"][0]["stat"], "3")
        self.assertNotIn("privateField",result["items"][0])

    def test_filter_dedup(self):
        self.assertEqual(len(normalize([self.row,self.row,dict(self.row,statNm="도심"),dict(self.row,delYn="Y")])),1)

    def test_bad_response(self):
        with self.assertRaises(ValueError):
            parse(b'{"resultCode":"30","totalCount":0}')

if __name__ == "__main__":
    unittest.main()
