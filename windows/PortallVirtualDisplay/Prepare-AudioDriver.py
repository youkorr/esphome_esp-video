"""Customize the pinned Microsoft SimpleAudioSample checkout for a render-only device."""
from pathlib import Path
import sys

root = Path(sys.argv[1]) / "Source" / "Main"
inf = root / "SimpleAudioSample.inx"
text = inf.read_text(encoding="utf-8-sig")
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
(root / "PortallAudio.inx").write_text(text, encoding="utf-8")
inf.unlink()
project = root / "Main.vcxproj"
project.write_text(project.read_text(encoding="utf-8-sig").replace("<TargetName>SimpleAudioSample</TargetName>", "<TargetName>PortallAudio</TargetName>"), encoding="utf-8")
adapter = root / "adapter.cpp"
source = adapter.read_text(encoding="utf-8-sig")
install = "ntStatus = InstallAllCaptureFilters(DeviceObject, Irp, pAdapterCommon);"
assert source.count(install) == 1
adapter.write_text(source.replace(install, "// Portall exposes only a render endpoint.").replace("    // Install wave+topology filters for capture devices", "    // Render endpoint registration is complete."), encoding="utf-8")
