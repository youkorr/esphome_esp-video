"""Opt-in AirPlay discovery/pairing diagnostic service; no media ports."""
import hashlib
import ipaddress
import socket
import threading
from .control import handle, service_properties, SERVICE

PATH="/airplay-lab"
PAIR=PATH+"/pairing"
PORT=7260

def options(value):
    value=value if isinstance(value,dict) else {}
    if value.get("enabled") is not True:
        return None
    try:
        bind=ipaddress.IPv4Address(str(value.get("bind") or ""))
        peer=ipaddress.IPv4Address(str(value.get("peer") or ""))
        nets=tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
        if not all(any(ip in net for net in nets) for ip in (bind,peer)) or bind==peer:
            return None
        name=str(value.get("name") or "Portall AirPlay Lab").strip()
        panel=str(value.get("panel") or "").strip()
        if not panel or not name or len(name.encode("utf-8"))>50 or "." in name or any(ord(c)<32 for c in name):
            return None
        return {"bind":str(bind),"peer":str(peer),"name":name,"panel":panel}
    except (ValueError,TypeError):
        return None

class Receiver:
    def __init__(self,config,path,*,port=PORT,advertise=True):
        from .enrollment import KeyStore,Enrollment
        self.config=config
        self.store=KeyStore(path)
        self.enrollment=Enrollment(self.store)
        ident=hashlib.sha256(self.store.identity).digest()[:5]
        self.identity="02:"+":".join(f"{n:02X}" for n in ident)
        self.port=port
        self.advertise=advertise
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.listener=None
        self.connection=None
        self.thread=None
        self.zc=None
        self.info=None

    def enabled(self):
        with self.lock:
            return self.listener is not None and not self.stop_event.is_set()

    def start(self):
        with self.lock:
            if self.enabled():
                return
            if self.thread is not None and self.thread.is_alive():
                raise OSError("old AirPlay worker still stopping")
            listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            zc=None
            info=None
            try:
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                listener.bind((self.config["bind"],self.port))
                listener.listen(2)
                listener.settimeout(.25)
                if self.advertise:
                    from zeroconf import Zeroconf,ServiceInfo,IPVersion
                    name=self.config["name"]
                    info=ServiceInfo(SERVICE,name+"."+SERVICE,
                        addresses=[ipaddress.IPv4Address(self.config["bind"]).packed],
                        port=listener.getsockname()[1],
                        properties=service_properties(name,self.identity),
                        server="portall-lab-"+self.identity.replace(":","").lower()+".local.")
                    zc=Zeroconf(interfaces=[self.config["bind"]],ip_version=IPVersion.V4Only)
                    zc.register_service(info)
                self.stop_event.clear()
                self.listener=listener
                self.zc,self.info=zc,info
                self.thread=threading.Thread(target=self._serve,args=(listener,),
                                             daemon=True,name="airplay-lab")
                self.thread.start()
            except Exception as exc:
                self.listener=None
                listener.close()
                if zc is not None:
                    zc.close()
                raise OSError("AirPlay diagnostic listener unavailable") from exc
        print("AirPlay lab: discovery enabled; no playback advertised",flush=True)

    def _serve(self,listener):
        try:
            while not self.stop_event.is_set():
                try:
                    conn,addr=listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    with self.lock:
                        if self.stop_event.is_set() or addr[0]!=self.config["peer"]:
                            continue
                        self.connection=conn
                        verifier=self.store.verifier()
                    try:
                        handle(conn,self.config["name"],self.identity,verifier,self.enrollment)
                    finally:
                        with self.lock:
                            if self.connection is conn:
                                self.connection=None
        finally:
            with self.lock:
                if self.listener is listener:
                    self.listener=None
                    self.stop_event.set()
                    self.enrollment.close()
                    listener.close()
                    zc=self.zc
                    self.zc,self.info=None,None
                else:
                    zc=None
            if zc is not None:
                zc.close()

    def _disconnect_locked(self):
        if self.connection is not None:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def stop(self):
        with self.lock:
            self.stop_event.set()
            self.enrollment.close()
            self._disconnect_locked()
            listener,self.listener=self.listener,None
            if listener is not None:
                listener.close()
            zc,info=self.zc,self.info
            self.zc,self.info=None,None
            thread=self.thread
        if zc is not None:
            try:
                if info is not None:
                    zc.unregister_service(info)
            finally:
                zc.close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(4)
        print("AirPlay lab: discovery disabled",flush=True)

    def state(self):
        with self.lock:
            if not self.enabled():
                raise ValueError("AirPlay is off")
            return self.enrollment.status()

    def action(self,action):
        with self.lock:
            if not self.enabled():
                raise ValueError("AirPlay is off")
            if action=="open":
                self.enrollment.open()
            elif action=="close":
                self.enrollment.close()
                self._disconnect_locked()
            elif action=="forget":
                self.enrollment.forget()
                self._disconnect_locked()
            else:
                raise ValueError("invalid action")
            return self.enrollment.status()
