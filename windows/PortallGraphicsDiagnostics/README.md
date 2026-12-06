# Graphics compatibility probe

For SignalRGB compatibility investigation, connect the existing Portall
Display client and leave the monitor active. Run the standalone diagnostic
as the same ordinary Windows user, click Analyser, then Copier le rapport.
No installation, elevation, changes to the driver, registry or Windows
security settings. The probe enumerates Win32 monitors, active display paths,
DXGI adapters/outputs and attempts Desktop Duplication initialization only
on an active output identified as PTL0001. No frame is acquired or saved.
Windows Graphics Capture is not tested yet. Results do not establish which
API SignalRGB actually uses internally. The unsigned diagnostic is for a
dedicated test machine; do not bypass Windows security protections.
