# SPDX-License-Identifier: MIT
import io
import json
import threading
import time
import unittest
import urllib.error
import urllib.request

from PIL import Image
from viewer import Simulator, Server


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.sim=Simulator(640,400,30)
        self.server=Server(self.sim)
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.base="http://127.0.0.1:%d" % self.server.server_port
        self.sim.start()
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.sim.close()
        self.worker.join()

    def get(self,path,headers=None):
        with urllib.request.urlopen(urllib.request.Request(self.base+path,headers=headers or {}),timeout=2) as r:
            return r.read()

    def post(self,phase,x,y,origin=None,generation=None):
        data={"phase":phase,"x":x,"y":y,"generation":self.sim.generation if generation is None else generation}
        req=urllib.request.Request(self.base+"/touch",data=json.dumps(data).encode(),headers={"Content-Type":"application/json","Origin":origin or self.base})
        with urllib.request.urlopen(req,timeout=2) as r:
            return r.status

    def until(self,fn):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            result=fn()
            if result:
                return result
            time.sleep(.025)
        self.fail("bench did not produce expected state")

    def test_video_touch_and_security(self):
        self.assertIn(b"SIMULATION",self.get("/"))
        self.until(lambda:self.sim.state()["frames"]>2)
        with Image.open(io.BytesIO(self.get("/frame"))) as image:
            self.assertEqual(image.size,(640,400))
            image.verify()
        state=json.loads(self.get("/state"))
        self.assertFalse(state["apple_authenticated"])
        self.assertEqual(state["mode"],"simulator")
        self.assertEqual(self.post("down",.15,.5),200)
        self.assertEqual(self.post("up",.15,.5),200)
        self.until(lambda:self.sim.state()["screen"]==1)
        self.assertEqual(self.sim.state()["touch_count"],2)
        for kwargs,code in [({"origin":"https://other.invalid"},403),({"generation":999},409),({"x":2},409)]:
            payload={"phase":"down","x":.2,"y":.3,**kwargs}
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.post(**payload)
            self.assertEqual(err.exception.code,code)
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.get("/state",{"Host":"evil.invalid"})
        self.assertEqual(err.exception.code,403)
        self.assertTrue(self.sim.session.stop(self.sim.generation))
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.get("/frame")
        self.assertEqual(err.exception.code,404)


if __name__=="__main__":
    unittest.main()
