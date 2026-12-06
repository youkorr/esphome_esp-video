// Portall software device lifetime helper. No automatic driver installation.
#include <windows.h>
#include <swdevice.h>
#include <conio.h>
#include <cstdio>
#include <cwchar>
#pragma comment(lib, "swdevice.lib")

struct Creation {
    HANDLE event;
    HRESULT result;
};
static VOID WINAPI Created(HSWDEVICE, HRESULT hr, PVOID context, PCWSTR) {
    auto state = static_cast<Creation*>(context);
    state->result = hr;
    SetEvent(state->event);
}
int captureAppAudio(DWORD pid, DWORD ownerPid);
int listAudioApps();
int pcStatus(DWORD ownerPid, bool once);

int wmain(int argc, wchar_t** argv) {
    if (argc == 2 && wcscmp(argv[1], L"--audio-apps") == 0) return listAudioApps();
    if (argc == 2 && wcscmp(argv[1], L"--pc-status-once") == 0) return pcStatus(0, true);
    if (argc == 3 && wcscmp(argv[1], L"--pc-status") == 0) {
        wchar_t* end = nullptr;
        unsigned long owner = wcstoul(argv[2], &end, 10);
        if (!owner || !end || *end) return 2;
        return pcStatus(owner, false);
    }
    if (argc == 4 && wcscmp(argv[1], L"--app-audio") == 0) {
        return captureAppAudio(wcstoul(argv[2], nullptr, 10), wcstoul(argv[3], nullptr, 10));
    }
    bool audio = argc == 3 && wcscmp(argv[1], L"--audio-parent") == 0;
    HANDLE parent = nullptr;
    if (argc == 3 && (audio || wcscmp(argv[1], L"--parent") == 0)) {
        wchar_t* end = nullptr;
        unsigned long pid = wcstoul(argv[2], &end, 10);
        if (!pid || !end || *end) return 2;
        parent = OpenProcess(SYNCHRONIZE, FALSE, pid);
        if (!parent) return 3;
    } else if (argc != 1) {
        return 2;
    }
    Creation state = {CreateEventW(nullptr, TRUE, FALSE, nullptr), E_FAIL};
    if (!state.event) { if (parent) CloseHandle(parent); return 4; }
    SW_DEVICE_CREATE_INFO info = {};
    info.cbSize = sizeof(info);
    info.pszInstanceId = audio ? L"PortallAudio" : L"PortallVirtualDisplay";
    info.pszzHardwareIds = audio ? L"PortallAudio\0" : L"PortallVirtualDisplay\0";
    info.pszzCompatibleIds = audio ? nullptr : L"PortallVirtualDisplay\0";
    info.pszDeviceDescription = audio ? L"Portall Audio" : L"Portall Virtual Display";
    info.CapabilityFlags = SWDeviceCapabilitiesRemovable |
                           SWDeviceCapabilitiesSilentInstall |
                           SWDeviceCapabilitiesDriverRequired;
    HSWDEVICE device = nullptr;
    HRESULT hr = SwDeviceCreate(audio ? L"PortallAudio" : L"PortallVirtualDisplay", L"HTREE\\ROOT\\0",
                                &info, 0, nullptr, Created, &state, &device);
    if (SUCCEEDED(hr)) {
        DWORD wait = WaitForSingleObject(state.event, 15000);
        hr = wait == WAIT_OBJECT_0 ? state.result : HRESULT_FROM_WIN32(ERROR_TIMEOUT);
    }
    if (SUCCEEDED(hr)) {
        puts("Portall device created. Waiting for Windows display activation.");
        if (parent) WaitForSingleObject(parent, INFINITE);
        else { puts("Press X to disconnect."); int key; do { key = _getch(); } while (key != 'x' && key != 'X'); }
    } else {
        printf("Portall software device failed: 0x%08lx\n", static_cast<unsigned long>(hr));
    }
    if (device) SwDeviceClose(device);
    CloseHandle(state.event);
    if (parent) CloseHandle(parent);
    // Preserve the actual HRESULT for the graphical client and diagnostics.
    return FAILED(hr) ? static_cast<int>(hr) : 0;
}
