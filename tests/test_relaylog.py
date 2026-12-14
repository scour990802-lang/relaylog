import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
from relaylog import append_many, snapshot

ROOT = Path(__file__).resolve().parents[1]
def event(i, kind, **kw):
    return dict(v=1, event_id=str(i), task_id="test-01", type=kind, actor="Worker", **kw)

class RelayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name)/"test.sqlite"
        self.first = event(1,"created",title="Test",assignee="Planner")

    def cmd(self,*kw,**opts):
        return subprocess.run([sys.executable,str(ROOT/"relaylog.py"),"--db",str(self.db),*kw],
                              check=True,capture_output=True,text=True,**opts)

    def test_workflow(self):
        self.assertEqual(append_many(self.db,[self.first,event(2,"started"),event(3,"blocked",note="Waiting"),
                         event(4,"handed_off",assignee="Reviewer"),event(5,"started"),event(6,"completed")]),6)
        t = snapshot(self.db)[0]
        self.assertEqual((t["state"],t["assignee"],len(t["events"])),("done","Reviewer",6))
        self.assertEqual(append_many(self.db,[self.first]),0)
        with self.assertRaisesRegex(ValueError,"different content"):
            append_many(self.db,[dict(self.first,title="changed")])

    def test_atomic_import(self):
        with self.assertRaisesRegex(ValueError,"Cannot apply"):
            append_many(self.db,[self.first,event(2,"completed")])
        self.assertEqual(snapshot(self.db),[])

    def test_validate(self):
        for malformed in [dict(self.first,v=True),dict(self.first,actor=" "),dict(self.first,unknown=True),
                          dict(self.first,event_id="bad id"),dict(self.first,type=[]),dict(self.first,note=None)]:
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                append_many(self.db,[malformed])

    def test_retry_across_workers(self):
        snapshot(self.db)
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(lambda _: append_many(self.db,[self.first]),range(8))),1)

    def test_user_entry_points(self):
        self.assertEqual(json.loads(self.cmd("import",str(ROOT/"examples/demo.ndjson")).stdout)["added"],11)
        self.assertEqual(json.loads(self.cmd("append",input=json.dumps(self.first)).stdout)["added"],1)
        tasks = json.loads(self.cmd("list").stdout)
        self.assertEqual({t["state"] for t in tasks},{"done","running","queued","blocked"})
        with subprocess.Popen([sys.executable,str(ROOT/"relaylog.py"),"--db",str(self.db),
                               "serve","--port","0"],stdout=subprocess.PIPE,text=True) as p:
            try:
                url = p.stdout.readline().strip()
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                with urlopen(url,timeout=4) as page:
                    self.assertIn(b"RelayLog",page.read())
                with urlopen(url+"/api/tasks",timeout=4) as response:
                    self.assertEqual(json.load(response),tasks)
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(url,headers={"Host":"example.org"}),timeout=4)
                self.assertEqual(err.exception.code,403)
            finally:
                p.terminate()
                p.wait(timeout=5)

