# SPDX-License-Identifier: MIT
"""Standalone loopback browser bench; no Apple receiver or radio access."""
import argparse
import http.server
import io
import json
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from session import Session

PAGE = Path(__file__).with_name("viewer.html").read_bytes()
MAX_BODY = 512


class Simulator:
    def __init__(self, width=1280, height=800, fps=30):
        if not (320 <= width <= 1920 and 240 <= height <= 1280 and 1 <= fps <= 60):
            raise ValueError("unsupported bench dimensions or frame rate")
        self.width, self.height, self.fps = width, height, fps
        self.session = Session()
        self.generation = self.session.start_simulator()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.screen = 0
        self.touch_count = 0
        self.frames = 0
        self.last = None
        self.began = time.monotonic()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread.ident is not None:
            self.thread.join()
        self.session.stop(self.generation)

    def state(self):
        with self.lock:
            return {**self.session.state(), "width": self.width,
                    "height": self.height, "target_fps": self.fps,
                    "frames": self.frames, "screen": self.screen,
                    "touch_count": self.touch_count,
                    "render_fps": round(self.frames / max(.001, time.monotonic()-self.began), 2)}

    def render(self, screen, point):
        w,h=self.width,self.height
        im=Image.new("RGB",(w,h),"#142334")
        d=ImageDraw.Draw(im)
        def rect(x0,y0,x1,y1,color):
            d.rounded_rectangle((int(x0*w),int(y0*h),int(x1*w),int(y1*h)),radius=max(4,w//80),fill=color)
        def label(x,y,message,size=24,color="white"):
            font=ImageFont.load_default(size=max(12,round(size*w/1280)))
            d.text((int(x*w),int(y*h)),message,fill=color,font=font)
        label(.04,.04,"PORTALL | SIMULATEUR - PAS CARPLAY",32)
        colors=["#227f74","#3568a2","#81529a"]
        names=["Navigation test","Audio test","Accueil test"]
        for i in range(3):
            y=.18+i*.245
            rect(.04,y,.29,y+.20,colors[i] if screen==i else "#33485a")
            label(.055,y+.065,names[i],25)
        rect(.33,.18,.96,.91,"#26394e")
        label(.38,.25,names[screen],40)
        label(.38,.40,"Toucher les trois zones a gauche",28)
        label(.38,.49,"Flux JPEG | %d x %d" % (w,h),24)
        if point:
            x,y=int(point[0]*w),int(point[1]*h)
            radius=max(4,w//85)
            d.ellipse((x-radius,y-radius,x+radius,y+radius),fill="#f7b84c")
        out=io.BytesIO()
        im.save(out,format="JPEG",quality=75)
        return out.getvalue()

    def run(self):
        interval=1/self.fps
        while not self.stop_event.is_set():
            began=time.monotonic()
            events=self.session.take_touch(self.generation)
            with self.lock:
                for phase,x,y in events:
                    self.touch_count+=1
                    self.last=(x,y) if phase in ("down","move") else None
                    if phase=="up" and .04 <= x <= .29:
                        for i in range(3):
                            if .18+i*.245 <= y <= .38+i*.245:
                                self.screen=i
                screen,point=self.screen,self.last
            frame=self.render(screen,point)
            if self.session.publish(self.generation,frame):
                with self.lock:
                    self.frames+=1
            self.stop_event.wait(max(0,interval-(time.monotonic()-began)))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads=True

    def __init__(self, simulator, port=0):
        self.simulator=simulator
        super().__init__(("127.0.0.1",port),Handler)


class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def log_message(self,*args):
        pass

    def allowed(self,post=False):
        expected="127.0.0.1:%d" % self.server.server_port
        origin=self.headers.get("Origin")
        return (self.headers.get("Host")==expected
                and self.headers.get("Sec-Fetch-Site") in (None,"same-origin","none")
                and (origin=="http://"+expected if post else origin in (None,"http://"+expected)))

    def reply(self,status,body,mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            self.reply(403,b"{}")
            return
        sim=self.server.simulator
        if self.path=="/":
            self.reply(200,PAGE,"text/html; charset=utf-8")
        elif self.path=="/state":
            self.reply(200,json.dumps(sim.state()).encode())
        elif self.path=="/frame":
            frame=sim.session.latest(sim.generation)
            self.reply(200,frame,"image/jpeg") if frame else self.reply(404,b"{}")
        else:
            self.reply(404,b"{}")

    def do_POST(self):
        if (self.path!="/touch" or not self.allowed(True)
                or self.headers.get_content_type()!="application/json"
                or self.headers.get("Transfer-Encoding")
                or len(self.headers.get_all("Content-Length",[]))!=1):
            self.reply(403,b"{}")
            return
        try:
            n=int(self.headers["Content-Length"])
            if not 0<n<=MAX_BODY:
                raise ValueError("size")
            body=json.loads(self.rfile.read(n))
            if not isinstance(body,dict) or set(body)!={"generation","phase","x","y"}:
                raise ValueError("shape")
            sim=self.server.simulator
            accepted=sim.session.touch(body["generation"],body["phase"],body["x"],body["y"])
        except (ValueError,TypeError,UnicodeError,OSError):
            self.reply(400,b"{}")
            return
        self.reply(200 if accepted else 409,b"{}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width",type=int,default=1280)
    parser.add_argument("--height",type=int,default=800)
    parser.add_argument("--fps",type=int,default=30)
    parser.add_argument("--port",type=int,default=7270)
    args=parser.parse_args()
    sim=Simulator(args.width,args.height,args.fps)
    with Server(sim,args.port) as server:
        sim.start()
        print("SIMULATOR ONLY: http://127.0.0.1:%d" % server.server_port,flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            sim.close()


if __name__=="__main__":
    main()
