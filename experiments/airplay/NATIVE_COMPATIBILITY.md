# Native AirPlay compatibility gate

The beta.19 dashboard works with the synthetic HAP controller. Its
_airplay._tcp announcement has features=0 and there is no _raop._tcp
announcement. It is not expected to appear as a usable iOS audio or mirror
destination. No amount of repeating the same dashboard tests establishes that
compatibility.

## Independent observation from the household LAN

With the existing Portall receiver enabled, run on a Windows/Linux/macOS
workstation on the same LAN (not through a VPN):

```sh
python -m pip install zeroconf
python experiments/airplay/native_discovery.py --name Portall
```

Record whether Portall's AirPlay service resolves and whether other receivers
such as the LG TV resolve. A Portall record with zero features and no RAOP
record confirms that the current laboratory advertises no media capabilities.
An absent record does not by itself establish the cause; compare the TV and
the HA journal. Do not send PINs, keys or controller identifiers.

## Native reference, not a Portall dependency

For a separate controlled LAN test, an independently installed UxPlay
(https://github.com/FDH2/UxPlay, GPLv3) is a known AirPlay mirror/audio receiver.
Use its documentation and native PIN option on a trusted LAN. Do not
redistribute or vendor its code in Portall. Run it on the same host/network
as the intended receiver if possible, with a different service name
(e.g. Portall-reference) and stop it after testing. No Internet forwarding.

Compare DNS-SD observations and actual iPhone selection in both Control Center
menus: audio output and Screen Mirroring. Do not claim compatibility based on
DNS-SD alone. A successful reference test is evidence for network reachability,
not evidence that the original Portall receiver implements AirPlay.

## Release gate for the original receiver

- Implement and test native iOS session establishment and local authorization.
- Announce only capabilities actually implemented; audio and mirror may be
  developed and validated independently.
- Verify actual iPhone discovery and connection on the selected panel, without
  a manual sender IP.
- Display the appropriate on-screen prompt automatically; close it only on
  confirmed authorization, failure or cancel. Preserve existing screen state.
- Route unprotected media through Portall's own JPEG/audio endpoint, then
  verify disconnect and recovery. No protected-media or DRM bypass.
- Do not publish another add-on beta for native compatibility until a genuine
  native negotiation milestone exists. The existing lab remains a diagnostic.
