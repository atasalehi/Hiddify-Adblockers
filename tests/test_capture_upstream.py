import importlib.util
import pathlib
import tempfile
import unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location("capture_upstream",ROOT/"scripts"/"capture_upstream.py")
capture_upstream=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(capture_upstream)
class CaptureUpstreamTests(unittest.TestCase):
    def test_archives_exact_response_and_returns_same_bytes(self):
        class FakeResponse:
            status=200; headers={"Content-Type":"text/plain"}
            def read(self): return b"||ads.example.com^\n"
            def getcode(self): return 200
            def geturl(self): return "https://example.com/list.txt"
            def close(self): pass
        with tempfile.TemporaryDirectory() as temp:
            records=[]
            wrapped=capture_upstream.make_capture_urlopen(lambda *a,**k:FakeResponse(),pathlib.Path(temp),records)
            response=wrapped("https://example.com/list.txt")
            self.assertEqual(response.read(),b"||ads.example.com^\n")
            self.assertEqual(response.status,200); self.assertEqual(len(records),1)
            archived=pathlib.Path(temp)/records[0]["file"]
            self.assertEqual(archived.read_bytes(),b"||ads.example.com^\n")
            self.assertEqual(records[0]["sha256"],__import__("hashlib").sha256(archived.read_bytes()).hexdigest())
    def test_non_200_is_not_archived(self):
        class FakeResponse:
            status=404; headers={}
            def read(self): return b"not found"
            def getcode(self): return 404
            def geturl(self): return "https://example.com/missing"
            def close(self): pass
        with tempfile.TemporaryDirectory() as temp:
            records=[]
            wrapped=capture_upstream.make_capture_urlopen(lambda *a,**k:FakeResponse(),pathlib.Path(temp),records)
            response=wrapped("https://example.com/missing")
            self.assertEqual(response.status,404); self.assertEqual(response.read(),b"not found")
            self.assertEqual(records,[])
if __name__=="__main__": unittest.main()
