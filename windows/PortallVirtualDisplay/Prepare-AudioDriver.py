"""Customize the pinned Microsoft SimpleAudioSample checkout for a render-only device."""
from pathlib import Path
import sys


def read(path):
    """Text and the encoding to write it back in: Microsoft's .inx is UTF-16 LE, its sources UTF-8."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    return raw.decode("utf-8-sig"), "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"


root = Path(sys.argv[1]) / "Source" / "Main"
inf = root / "SimpleAudioSample.inx"
text, inf_encoding = read(inf)
text = text.replace(r"ROOT\SimpleAudioSample", "PortallAudio")
text = text.replace("TODO-Set-Provider", "Portall").replace("TODO-Set-Manufacturer", "Portall")
text = text.replace("Virtual Audio Device (WDM) - Simple Audio Sample Driver", "Portall Audio")
text = text.replace("Virtual Audio Device (WDM) - Simple Audio Sample", "Portall Audio")
text = text.replace("Simple Audio Sample Wave Speaker", "Portall Audio").replace("Simple Audio Sample Topology Speaker", "Portall Audio")
text = text.replace("SimpleAudioSample", "PortallAudio").replace("simpleaudiosample.sys", "portallaudio.sys")
text = "\n".join(line for line in text.split("\n") if not (line.startswith("AddInterface=") and "MicArray" in line))
start = text.index("[SIMPLEAUDIOSAMPLE.I.WaveMicArray1]")
end = text.index("[SIMPLEAUDIOSAMPLE.I.WaveSpeaker]", start)
text = text[:start] + text[end:]
association = r"HKR,EP\0,%PKEY_AudioEndpoint_Association%,,%KSNODETYPE_ANY%"
assert text.count(association) == 1
# A private endpoint property lets the client find only Portall's render device.
text = text.replace(association, association + '\n' + r'HKR,EP\0,"{9B7EA032-B4FB-48A6-858A-B3B63E92E120},2",0x00010001,1')
text = text.replace(association, association + '\n' + r'HKR,EP\0,"{F3E80BEF-1723-4FF2-BCC4-7F83DC5E46D4},3",0x00010001,0x00000307')
(root / "PortallAudio.inx").write_text(text, encoding=inf_encoding)
inf.unlink()
project = root / "Main.vcxproj"
project_text, project_encoding = read(project)
target = "<TargetName>SimpleAudioSample</TargetName>"
assert target in project_text
project.write_text(project_text.replace(target, "<TargetName>PortallAudio</TargetName>"), encoding=project_encoding)
adapter = root / "adapter.cpp"
source, adapter_encoding = read(adapter)
install = "ntStatus = InstallAllCaptureFilters(DeviceObject, Irp, pAdapterCommon);"
assert source.count(install) == 1
adapter.write_text(source.replace(install, "// Portall exposes only a render endpoint.").replace("    // Install wave+topology filters for capture devices", "    // Render endpoint registration is complete."), encoding=adapter_encoding)
