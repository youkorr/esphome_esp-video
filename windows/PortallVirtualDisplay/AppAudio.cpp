// Process-loopback capture for the explicitly selected application tree.
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <wrl.h>
#include <algorithm>
#include <array>
#include <deque>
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

static HRESULT stream(DWORD pid, HANDLE target, HANDLE owner) {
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
    auto client = activation->client;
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
    HANDLE target = OpenProcess(SYNCHRONIZE, FALSE, pid);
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
