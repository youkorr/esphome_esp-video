// Process-loopback capture for the explicitly selected application tree.
#include <windows.h>
#include <mmdeviceapi.h>
#include <propsys.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <audiopolicy.h>
#include <wrl.h>
#include <algorithm>
#include <array>
#include <deque>
#include <map>
#include <cstdio>

#pragma comment(lib, "mmdevapi.lib")
#pragma comment(lib, "ole32.lib")
using namespace Microsoft::WRL;

class Activation final : public RuntimeClass<RuntimeClassFlags<ClassicCom>,
        IActivateAudioInterfaceCompletionHandler, FtmBase> {
public:
    HANDLE ready = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    HRESULT result = E_PENDING;
    ComPtr<IAudioClient> client;
    ~Activation() { if (ready) CloseHandle(ready); }
    HRESULT STDMETHODCALLTYPE ActivateCompleted(IActivateAudioInterfaceAsyncOperation* op) override {
        ComPtr<IUnknown> unknown;
        HRESULT status = E_FAIL;
        result = op->GetActivateResult(&status, &unknown);
        if (SUCCEEDED(result)) result = status;
        if (SUCCEEDED(result)) result = unknown.As(&client);
        SetEvent(ready);
        return S_OK;
    }
};

static HRESULT applicationClient(DWORD pid, ComPtr<IAudioClient>& client) {
    auto activation = Make<Activation>();
    if (!activation || !activation->ready) return E_OUTOFMEMORY;
    AUDIOCLIENT_ACTIVATION_PARAMS settings{};
    settings.ActivationType = AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
    settings.ProcessLoopbackParams.TargetProcessId = pid;
    settings.ProcessLoopbackParams.ProcessLoopbackMode = PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;
    PROPVARIANT args{};
    args.vt = VT_BLOB;
    args.blob = {sizeof(settings), reinterpret_cast<BYTE*>(&settings)};
    ComPtr<IActivateAudioInterfaceAsyncOperation> op;
    HRESULT hr = ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,
        __uuidof(IAudioClient), &args, activation.Get(), &op);
    if (FAILED(hr)) return hr;
    if (WaitForSingleObject(activation->ready, 5000) != WAIT_OBJECT_0) return HRESULT_FROM_WIN32(ERROR_TIMEOUT);
    if (FAILED(activation->result)) return activation->result;
    client = activation->client;
    return S_OK;
}

static HRESULT endpointClient(ComPtr<IAudioClient>& client) {
    HRESULT hr;
    ComPtr<IMMDeviceEnumerator> enumerator;
    hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&enumerator));
    if (FAILED(hr)) return hr;
    const PROPERTYKEY marker = {{0x9b7ea032,0xb4fb,0x48a6,{0x85,0x8a,0xb3,0xb6,0x3e,0x92,0xe1,0x20}},2};
    for (int attempt = 0; attempt < 50; ++attempt) {
        ComPtr<IMMDeviceCollection> devices;
        hr = enumerator->EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE, &devices);
        if (FAILED(hr)) return hr;
        UINT count = 0;
        hr = devices->GetCount(&count);
        if (FAILED(hr)) return hr;
        for (UINT i=0; i<count; ++i) {
            ComPtr<IMMDevice> item;
            ComPtr<IPropertyStore> props;
            if (FAILED(devices->Item(i, &item)) || FAILED(item->OpenPropertyStore(STGM_READ, &props))) continue;
            PROPVARIANT value{};
            bool match = SUCCEEDED(props->GetValue(marker, &value)) && value.vt == VT_UI4 && value.ulVal == 1;
            PropVariantClear(&value);
            if (match) return item->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                                            reinterpret_cast<void**>(client.GetAddressOf()));
        }
        Sleep(100);
    }
    return HRESULT_FROM_WIN32(ERROR_DEVICE_NOT_AVAILABLE);
}

static HRESULT stream(DWORD pid, HANDLE target, HANDLE owner) {
    ComPtr<IAudioClient> client;
    HRESULT hr = pid ? applicationClient(pid, client) : endpointClient(client);
    if (FAILED(hr)) return hr;
    WAVEFORMATEX format{WAVE_FORMAT_PCM, 2, 44100, 176400, 4, 16, 0};
    hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK |
        AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM, 0, 0, &format, nullptr);
    if (FAILED(hr)) return hr;
    ComPtr<IAudioCaptureClient> capture;
    hr = client->GetService(IID_PPV_ARGS(&capture));
    if (FAILED(hr)) return hr;
    hr = client->Start();
    if (FAILED(hr)) return hr;
    std::array<BYTE, 3528> block{};
    std::deque<BYTE> pending;
    ULONGLONG next = GetTickCount64() + 20;
    HANDLE handles[] = {target, owner};
    while (true) {
        auto now = GetTickCount64();
        DWORD wait = WaitForMultipleObjects(2, handles, FALSE, next > now ? DWORD(next - now) : 0);
        if (wait != WAIT_TIMEOUT) break;
        UINT32 frames;
        while (SUCCEEDED(hr = capture->GetNextPacketSize(&frames)) && frames) {
            BYTE* bytes;
            DWORD flags;
            hr = capture->GetBuffer(&bytes, &frames, &flags, nullptr, nullptr);
            if (FAILED(hr)) break;
            auto size = size_t(frames) * format.nBlockAlign;
            if (flags & AUDCLNT_BUFFERFLAGS_SILENT) pending.insert(pending.end(), size, 0);
            else pending.insert(pending.end(), bytes, bytes + size);
            hr = capture->ReleaseBuffer(frames);
            if (FAILED(hr)) break;
            // Keep at most three blocks after a scheduling or network stall.
            while (pending.size() > 3 * block.size()) pending.pop_front();
        }
        if (FAILED(hr)) break;
        block.fill(0);
        size_t used = (std::min)(pending.size(), block.size());
        for (size_t i = 0; i < used; ++i) { block[i] = pending.front(); pending.pop_front(); }
        DWORD written = 0;
        if (!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), block.data(), DWORD(block.size()), &written, nullptr)
                || written != block.size()) break;
        next += 20;
        now = GetTickCount64();
        if (next < now) next = now + 20;
    }
    client->Stop();
    return hr;
}

int captureAppAudio(DWORD pid, DWORD ownerPid) {
    HANDLE target = OpenProcess(SYNCHRONIZE, FALSE, pid ? pid : ownerPid);
    HANDLE owner = OpenProcess(SYNCHRONIZE, FALSE, ownerPid);
    HRESULT hr = HRESULT_FROM_WIN32(ERROR_INVALID_PARAMETER);
    if (target && owner) {
        hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        if (SUCCEEDED(hr)) { hr = stream(pid, target, owner); CoUninitialize(); }
    }
    if (target) CloseHandle(target);
    if (owner) CloseHandle(owner);
    if (FAILED(hr)) fprintf(stderr, "Capture audio Windows: HRESULT 0x%08lx\n", (unsigned long)hr);
    return FAILED(hr) ? 1 : 0;
}

// Which processes have a sound session open on any output, and whether one is
// playing now, one line each: "<pid>\tplaying" or "<pid>\topen". The window
// list cannot answer this, because the process that plays the sound often has
// no window of its own: Wallpaper Engine plays from wallpaper64.exe while its
// only window belongs to wallpaperui.exe, and a browser plays from an audio
// service process. Capturing a window's process then records silence.
int listAudioApps() {
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(hr)) {
        fprintf(stderr, "Sessions audio Windows: HRESULT 0x%08lx\n", (unsigned long)hr);
        return 1;
    }
    std::map<DWORD, bool> found;
    {
        ComPtr<IMMDeviceEnumerator> enumerator;
        ComPtr<IMMDeviceCollection> devices;
        UINT count = 0;
        hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&enumerator));
        if (SUCCEEDED(hr)) hr = enumerator->EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE, &devices);
        if (SUCCEEDED(hr)) hr = devices->GetCount(&count);
        for (UINT i = 0; SUCCEEDED(hr) && i < count; ++i) {
            ComPtr<IMMDevice> device;
            ComPtr<IAudioSessionManager2> manager;
            ComPtr<IAudioSessionEnumerator> sessions;
            int total = 0;
            // One output that cannot be asked (a device going away) does not
            // hide the sessions of the others.
            if (FAILED(devices->Item(i, &device)) ||
                    FAILED(device->Activate(__uuidof(IAudioSessionManager2), CLSCTX_ALL, nullptr,
                                            reinterpret_cast<void**>(manager.GetAddressOf()))) ||
                    FAILED(manager->GetSessionEnumerator(&sessions)) ||
                    FAILED(sessions->GetCount(&total))) continue;
            for (int s = 0; s < total; ++s) {
                ComPtr<IAudioSessionControl> control;
                ComPtr<IAudioSessionControl2> detail;
                DWORD pid = 0;
                AudioSessionState state = AudioSessionStateExpired;
                if (FAILED(sessions->GetSession(s, &control)) || FAILED(control.As(&detail))) continue;
                if (detail->IsSystemSoundsSession() == S_OK) continue;
                // AUDCLNT_S_NO_SINGLE_PROCESS is a success code whose pid
                // names nobody in particular: only S_OK is a process.
                if (detail->GetProcessId(&pid) != S_OK || !pid) continue;
                if (FAILED(detail->GetState(&state)) || state == AudioSessionStateExpired) continue;
                bool& playing = found[pid];
                playing = playing || state == AudioSessionStateActive;
            }
        }
    }
    CoUninitialize();
    if (FAILED(hr)) {
        fprintf(stderr, "Sessions audio Windows: HRESULT 0x%08lx\n", (unsigned long)hr);
        return 1;
    }
    for (auto it = found.begin(); it != found.end(); ++it)
        printf("%lu\t%s\n", (unsigned long)it->first, it->second ? "playing" : "open");
    return 0;
}
