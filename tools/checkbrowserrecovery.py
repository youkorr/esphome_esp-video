"""Offline checks for ARM64 recovery decisions; real image launch is CI's job."""
import os
import pathlib
import sys
import tempfile
import time
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
import browser_recovery as recovery

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{},clear=True), patch.object(recovery.shutil,"disk_usage",return_value=type("Disk",(),{"free":2*recovery.MIN_FREE})()):
    root=os.path.join(tmp,"browser-recovery")
    profile=pathlib.Path(tmp)/"profiles"/"salon"
    profile.mkdir(parents=True)
    (profile/"Cookies").write_bytes(b"keep")
    logs=[]
    with patch.object(recovery,"probe",return_value="/usr/bin/chromium"), patch.object(recovery,"install") as install:
        assert recovery.prepare(logs.append,root=root)==("/usr/bin/chromium",None)
        install.assert_not_called()
        assert not os.path.exists(root)
    with patch.object(recovery,"probe",side_effect=[None,None,"/persistent/chrome"]), patch.object(recovery,"install",return_value=True) as install:
        assert recovery.prepare(logs.append,root=root)==(None,"/persistent/chrome")
        install.assert_called_once_with(root)
        assert os.environ["PLAYWRIGHT_BROWSERS_PATH"]==root
    with patch.object(recovery,"probe",side_effect=[None,None,"/persistent/chrome"]), patch.object(recovery,"install") as install:
        assert recovery.prepare(logs.append,root=root)==(None,"/persistent/chrome")
        install.assert_not_called()
    with patch.object(recovery,"probe",return_value=None), patch.object(recovery,"install") as install:
        assert recovery.prepare(logs.append,root=root)==(None,None)
        install.assert_not_called()
        assert "six hours" in logs[-1]
    os.utime(os.path.join(root,".last-attempt"),(time.time()-recovery.RETRY_SECONDS-1,)*2)
    with patch.object(recovery,"probe",return_value=None), patch.object(recovery,"install",return_value=False) as install:
        assert recovery.prepare(logs.append,root=root)==(None,None)
        install.assert_called_once_with(root)
    with patch.object(recovery,"probe",side_effect=["/usr/bin/chromium","/existing/chrome"]), patch.object(recovery,"install") as install:
        assert recovery.prepare(logs.append,root=root,force_playwright=True)==("/usr/bin/chromium","/existing/chrome")
        install.assert_not_called()
    assert (profile/"Cookies").read_bytes()==b"keep"
with patch.object(recovery,"probe",return_value="/usr/bin/chromium"), patch.object(recovery,"install") as install:
    assert recovery.build()==0
    install.assert_not_called()
with patch.object(recovery,"probe",side_effect=[None,None,"/bundled/chrome"]), patch.object(recovery,"install",return_value=True) as install:
    assert recovery.build()==0
    install.assert_called_once()
print("Browser recovery decisions passed")
