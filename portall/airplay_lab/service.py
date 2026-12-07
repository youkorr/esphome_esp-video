"""Opt-in AirPlay discovery/pairing diagnostic service; no media ports."""
import hashlib
import ipaddress
import socket
import threading
from .control import handle, service_properties, SERVICE

PATH="/airplay-lab"
PAIR=PATH+"/pairing"
PORT=7260
PRIVATE_NETS=tuple(ipaddress.IPv4Network(n) for n in
                   ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))

def private_ip(value):
    ip=ipaddress.IPv4Address(value)
    if not any(ip in net for net in PRIVATE_NETS):
        raise ValueError("expected private LAN IPv4")
    return ip

def local_networks():
    # ifaddr is a dependency of the already shipped zeroconf library.
    import ifaddr
    for adapter in ifaddr.get_adapters():
        for entry in adapter.ips:
            if not isinstance(entry.ip,str):
                continue
            try:
                ip=private_ip(entry.ip)
                net=ipaddress.IPv4Network((ip,entry.network_prefix),strict=False)
            except ValueError:
                continue
            if (net.prefixlen<=30 and any(net.subnet_of(n) for n in PRIVATE_NETS)
                    and ip not in (net.network_address,net.broadcast_address)):
                yield ip,net

def route_source(target):
    # UDP connect is a route lookup; no application datagram is transmitted.
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
        probe.connect((str(target),9))
        return private_ip(probe.getsockname()[0])

def select_lan(config,route_host):
    """Use the route to the selected Portall panel, not the default VPN route.

    Only bind an actual interface inside an RFC1918 subnet. No wildcard
    listener, public address or inferred /24. Explicit legacy overrides may
    constrain the interface/peer but are never required for ordinary use.
    """
    interfaces=list(local_networks())
    requested=config.get("bind")
    if requested:
        source=private_ip(requested)
        targets=[]
    else:
        if not route_host:
            raise OSError("no target panel address for LAN detection")
        try:
            targets=list(dict.fromkeys(private_ip(item[4][0])
                for item in socket.getaddrinfo(route_host,None,socket.AF_INET,socket.SOCK_DGRAM)
                if any(ipaddress.IPv4Address(item[4][0]) in n for n in PRIVATE_NETS)))
        except (ValueError,OSError) as exc:
            raise OSError("cannot resolve selected panel's LAN IPv4") from exc
        candidates=set()
        for target in targets:
            try:
                ip=route_source(target)
            except (OSError,ValueError):
                continue
            candidates.update((local,net) for local,net in interfaces
                              if local==ip and target in net and target!=local)
        if len(candidates)!=1:
            raise OSError("no unique private interface on the panel's LAN")
        source,network=candidates.pop()
    if requested:
        matches={net for local,net in interfaces if local==source}
        if len(matches)!=1:
            raise OSError("configured LAN IPv4 is not on a unique local interface")
        network=matches.pop()
    peer=config.get("peer")
    if peer and (private_ip(peer) not in network or peer==str(source)):
        raise OSError("optional peer is outside the selected LAN")
    return str(source),network

def peer_allowed(address,local,network,restriction=""):
    try:
        ip=ipaddress.IPv4Address(address)
        return (ip in network and ip not in (network.network_address,
                network.broadcast_address,ipaddress.IPv4Address(local))
                and (not restriction or ip==ipaddress.IPv4Address(restriction)))
    except ValueError:
        return False

def options(value):
    value=value if isinstance(value,dict) else {}
    if value.get("enabled") is not True:
        return None
    try:
        bind=str(value.get("bind") or "").strip()
        peer=str(value.get("peer") or "").strip()
        bind=str(private_ip(bind)) if bind else ""
        peer=str(private_ip(peer)) if peer else ""
        if bind and bind==peer:
            return None
        name=str(value.get("name") or "Portall AirPlay Lab").strip()
        panel=str(value.get("panel") or "").strip()
        if not panel or not name or len(name.encode("utf-8"))>50 or "." in name or any(ord(c)<32 for c in name):
            return None
        return {"bind":str(bind),"peer":str(peer),"name":name,"panel":panel}
    except (ValueError,TypeError):
        return None

class Receiver:
    def __init__(self,config,path,*,port=PORT,advertise=True,route_host=None):
        from .enrollment import KeyStore,Enrollment
        self.config=config
        self.route_host=route_host
        self.bound_ip=None
        self.network=None
        self.store=KeyStore(path)
        self.enrollment=Enrollment(self.store,auto_prompt=True)
        ident=hashlib.sha256(self.store.identity).digest()[:5]
        self.identity="02:"+":".join(f"{n:02X}" for n in ident)
        self.port=port
        self.advertise=advertise
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.listener=None
        self.connection=None
        self.thread=None
        self.cleanup=None
        self.zc=None
        self.info=None

    def enabled(self):
        with self.lock:
            return self.listener is not None and not self.stop_event.is_set()

    def start(self):
        with self.lock:
            if self.enabled():
                return
            if self.cleanup is not None and self.cleanup.is_alive():
                raise OSError("AirPlay discovery is still stopping; retry shortly")
            if self.thread is not None and self.thread.is_alive():
                raise OSError("old AirPlay worker still stopping")
            listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            zc=None
            info=None
            try:
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                if not self.advertise and self.config.get("bind")=="127.0.0.1":
                    # Local test harness only; never reachable through the
                    # validated add-on options.
                    bind="127.0.0.1"
                    network=ipaddress.IPv4Network("127.0.0.0/8")
                else:
                    bind,network=select_lan(self.config,self.route_host)
                listener.bind((bind,self.port))
                listener.listen(2)
                listener.settimeout(.25)
                if self.advertise:
                    from zeroconf import Zeroconf,ServiceInfo,IPVersion
                    name=self.config["name"]
                    info=ServiceInfo(SERVICE,name+"."+SERVICE,
                        addresses=[ipaddress.IPv4Address(bind).packed],
                        port=listener.getsockname()[1],
                        properties=service_properties(name,self.identity),
                        server="portall-lab-"+self.identity.replace(":","").lower()+".local.")
                    zc=Zeroconf(interfaces=[bind],ip_version=IPVersion.V4Only)
                    zc.register_service(info)
                self.stop_event.clear()
                self.bound_ip,self.network=bind,network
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
                # Log the failure class and local routing/bind diagnostics,
                # never a PIN, private identity or authentication payload.
                print(f"AirPlay lab: cannot start ({type(exc).__name__}: {exc})",flush=True)
                raise OSError("AirPlay diagnostic listener unavailable") from exc
        print(f"AirPlay lab: Bonjour on {bind} ({network}); no playback advertised",flush=True)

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
                        restriction=self.config.get("peer","")
                        allowed=peer_allowed(addr[0],self.bound_ip,self.network,restriction)
                        if not self.advertise and self.bound_ip=="127.0.0.1":
                            allowed=addr[0]=="127.0.0.1" and restriction in ("","127.0.0.1")
                        if self.stop_event.is_set() or not allowed:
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

    @staticmethod
    def _finish_stop(zc,info,thread):
        # Multicast goodbye must never hold up the dashboard HTTP request.
        if zc is not None:
            try:
                if info is not None:
                    zc.unregister_service(info)
            except Exception as exc:
                print(f"AirPlay lab: Bonjour goodbye failed ({type(exc).__name__})",flush=True)
            finally:
                try:
                    zc.close()
                except Exception as exc:
                    print(f"AirPlay lab: Bonjour close failed ({type(exc).__name__})",flush=True)
        if thread is not None and thread is not threading.current_thread():
            thread.join(4)
        print("AirPlay lab: discovery disabled",flush=True)

    def stop(self):
        with self.lock:
            self.stop_event.set()
            self.enrollment.close()
            self._disconnect_locked()
            listener,self.listener=self.listener,None
            if listener is not None:
                try:
                    listener.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                listener.close()
            zc,info=self.zc,self.info
            self.zc,self.info=None,None
            thread=self.thread
            if self.cleanup is not None and self.cleanup.is_alive():
                return
            if listener is None and zc is None and (thread is None or not thread.is_alive()):
                return
            self.cleanup=threading.Thread(target=self._finish_stop,
                args=(zc,info,thread),daemon=True,name="airplay-lab-stop")
            self.cleanup.start()
        print("AirPlay lab: listener disabled; withdrawing Bonjour",flush=True)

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
