"""Customize the pinned Microsoft SimpleAudioSample checkout for a render-only device."""
from pathlib import Path
import sys


def read(path):
    """Text with "\n" line ends, and the encoding to write it back in.

    Microsoft's .inx is UTF-16 LE and its sources UTF-8. Bytes are decoded
    and encoded here rather than through Path's text methods: on Windows
    those turn every "\n" written into "\r\n", so a "\r\n" kept from the
    file came out "\r\r\n" and MSVC refused adapter.cpp (C4335, Mac line
    ends, an error under /WX)."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text, encoding = raw.decode("utf-16"), "utf-16"
    else:
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        text = raw.decode(encoding)
    return text.replace("\r\n", "\n"), encoding


def write(path, text, encoding):
    """Windows line ends whatever the host, as the build tools expect."""
    path.write_bytes(text.replace("\n", "\r\n").encode(encoding))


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
write(root / "PortallAudio.inx", text, inf_encoding)
inf.unlink()
project = root / "Main.vcxproj"
project_text, project_encoding = read(project)
target = "<TargetName>SimpleAudioSample</TargetName>"
assert target in project_text
write(project, project_text.replace(target, "<TargetName>PortallAudio</TargetName>"), project_encoding)
adapter = root / "adapter.cpp"
source, adapter_encoding = read(adapter)
install = "ntStatus = InstallAllCaptureFilters(DeviceObject, Irp, pAdapterCommon);"
assert source.count(install) == 1
write(adapter, source.replace(install, "// Portall exposes only a render endpoint.").replace("    // Install wave+topology filters for capture devices", "    // Render endpoint registration is complete."), adapter_encoding)
