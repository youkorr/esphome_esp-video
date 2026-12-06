// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
//
// The PC page's eyes and hands on Windows: what plays, the volumes, the load.
//
// PortallMonitor.exe --pc-status <owner pid> writes one JSON line a second on
// standard output ({"t":"status",...}) and, when the picture of what plays
// changes, one {"t":"cover",...} line before it. Once a minute, starting with
// the first line, it says what the PC is made of ({"t":"scan",...}): the
// processor, the graphics adapters and the network adapters by their names,
// which is what Portall Widgets' catalogue lists. It reads commands on standard
// input, one per line, from a fixed vocabulary it checks itself:
//   media playpause | media next | media previous
//   volume <pid> <0-100> | mute <pid> <0|1> | master <0-100> | mastermute <0|1>
// It ends with its owner. --pc-status-once prints one status and ends, which
// is what the Windows build runs to prove the helper starts and answers.
//
// Nothing here needs administrator rights: the media session, the audio
// sessions of the default output and the performance counters are all open to
// the signed-in user.
// winsock2 before windows.h, or windows.h brings the old winsock.h with it.
#include <winsock2.h>
#include <windows.h>
#include <unknwn.h>
#include <mmdeviceapi.h>
#include <audiopolicy.h>
#include <endpointvolume.h>
#include <tlhelp32.h>
#include <psapi.h>
#include <pdh.h>
#include <pdhmsg.h>
#include <dxgi.h>
#include <ws2ipdef.h>
#include <iphlpapi.h>
#include <wrl/client.h>
#include <winrt/base.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Media.Control.h>
#include <winrt/Windows.Storage.Streams.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "dxgi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "windowsapp.lib")

using Microsoft::WRL::ComPtr;
namespace media = winrt::Windows::Media::Control;
namespace streams = winrt::Windows::Storage::Streams;

namespace {

// ---------------------------------------------------------------- JSON out

std::string utf8(const std::wstring& text) {
    if (text.empty()) return {};
    int size = WideCharToMultiByte(CP_UTF8, 0, text.data(), int(text.size()), nullptr, 0, nullptr, nullptr);
    std::string out(size_t(size > 0 ? size : 0), '\0');
    if (size > 0) WideCharToMultiByte(CP_UTF8, 0, text.data(), int(text.size()), out.data(), size, nullptr, nullptr);
    return out;
}

// Not named quoted(): with a std::wstring argument, argument-dependent lookup
// finds std::quoted and prefers it, taking the length for its delimiter.
std::string jsonText(const std::wstring& text, size_t limit = 160) {
    std::string raw = utf8(text.size() > limit ? text.substr(0, limit) : text);
    std::string out = "\"";
    for (unsigned char c : raw) {
        if (c == '"' || c == '\\') { out += '\\'; out += char(c); }
        else if (c < 0x20) { char buf[8]; snprintf(buf, sizeof buf, "\\u%04x", c); out += buf; }
        else out += char(c);
    }
    return out + "\"";
}

std::string number(double value, int decimals = 1) {
    char buf[48];
    snprintf(buf, sizeof buf, "%.*f", decimals, value);
    return buf;
}

std::string base64(const std::vector<uint8_t>& data) {
    static const char table[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve((data.size() + 2) / 3 * 4);
    for (size_t i = 0; i < data.size(); i += 3) {
        uint32_t n = uint32_t(data[i]) << 16;
        if (i + 1 < data.size()) n |= uint32_t(data[i + 1]) << 8;
        if (i + 2 < data.size()) n |= data[i + 2];
        out += table[(n >> 18) & 63];
        out += table[(n >> 12) & 63];
        out += i + 1 < data.size() ? table[(n >> 6) & 63] : '=';
        out += i + 2 < data.size() ? table[n & 63] : '=';
    }
    return out;
}

void emit(const std::string& line) {
    std::string out = line + "\n";
    DWORD written = 0;
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), out.data(), DWORD(out.size()), &written, nullptr);
}

// ------------------------------------------------------- program names

// "Wallpaper Engine" rather than "wallpaper64": a program says what it is in
// its own file description. A process this one may not open keeps its name.
std::wstring describe(DWORD pid, const std::wstring& fallback) {
    static std::map<std::wstring, std::wstring> known;
    wchar_t path[MAX_PATH * 2];
    DWORD size = DWORD(std::size(path));
    HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    bool found = process && QueryFullProcessImageNameW(process, 0, path, &size);
    if (process) CloseHandle(process);
    std::wstring name = fallback;
    if (!found) return name;
    auto cached = known.find(path);
    if (cached != known.end()) return cached->second;
    const wchar_t* base = wcsrchr(path, L'\\');
    name = base ? base + 1 : path;
    if (name.size() > 4 && _wcsicmp(name.c_str() + name.size() - 4, L".exe") == 0) name.resize(name.size() - 4);
    DWORD handle = 0;
    DWORD bytes = GetFileVersionInfoSizeW(path, &handle);
    if (bytes) {
        std::vector<BYTE> info(bytes);
        struct Translation { WORD language, codepage; } *table = nullptr;
        UINT length = 0;
        if (GetFileVersionInfoW(path, 0, bytes, info.data()) &&
                VerQueryValueW(info.data(), L"\\VarFileInfo\\Translation", reinterpret_cast<void**>(&table), &length) &&
                length >= sizeof(Translation)) {
            wchar_t key[64];
            swprintf(key, std::size(key), L"\\StringFileInfo\\%04x%04x\\FileDescription", table->language, table->codepage);
            wchar_t* text = nullptr;
            if (VerQueryValueW(info.data(), key, reinterpret_cast<void**>(&text), &length) && text && length > 1 && *text)
                name = text;
        }
    }
    known[path] = name;
    return name;
}

// The media session names its program by an application id: a desktop
// program's executable, a packaged one's family, or a browser's short name.
std::wstring appName(const std::wstring& id) {
    static const std::map<std::wstring, std::wstring> names = {
        {L"MSEdge", L"Microsoft Edge"}, {L"Chrome", L"Google Chrome"},
        {L"308046B0AF4A39CB", L"Firefox"}, {L"6F193CCC56814779", L"Firefox"},
        {L"SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", L"Spotify"}};
    auto known = names.find(id);
    if (known != names.end()) return known->second;
    std::wstring name = id;
    auto bang = name.find(L'!');
    if (bang != std::wstring::npos) name = name.substr(bang + 1);
    auto slash = name.find_last_of(L"\\/");
    if (slash != std::wstring::npos) name = name.substr(slash + 1);
    if (name.size() > 4 && _wcsicmp(name.c_str() + name.size() - 4, L".exe") == 0) name.resize(name.size() - 4);
    return name;
}

// ------------------------------------------------------------ the load

ULONGLONG ticks(const FILETIME& t) { return (ULONGLONG(t.dwHighDateTime) << 32) | t.dwLowDateTime; }

struct Load {
    ULONGLONG idle = 0, total = 0;
    ULONG64 down = 0, up = 0;
    ULONGLONG netAt = 0;
    double cpu = -1, downRate = 0, upRate = 0;
    PDH_HQUERY query = nullptr;
    PDH_HCOUNTER gpuCounter = nullptr, vramCounter = nullptr;
    double gpu = -1, vramUsed = -1, vramTotal = 0;

    void open() {
        if (PdhOpenQueryW(nullptr, 0, &query) != ERROR_SUCCESS) { query = nullptr; return; }
        if (PdhAddEnglishCounterW(query, L"\\GPU Engine(*engtype_3D)\\Utilization Percentage", 0, &gpuCounter) != ERROR_SUCCESS)
            gpuCounter = nullptr;
        if (PdhAddEnglishCounterW(query, L"\\GPU Adapter Memory(*)\\Dedicated Usage", 0, &vramCounter) != ERROR_SUCCESS)
            vramCounter = nullptr;
        PdhCollectQueryData(query);
        ComPtr<IDXGIFactory1> factory;
        if (SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) {
            ComPtr<IDXGIAdapter1> adapter;
            for (UINT i = 0; factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i, adapter.Reset()) {
                DXGI_ADAPTER_DESC1 desc{};
                if (SUCCEEDED(adapter->GetDesc1(&desc)) && !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))
                    vramTotal = (std::max)(vramTotal, double(desc.DedicatedVideoMemory));
            }
        }
    }

    static double sum(PDH_HCOUNTER counter) {
        if (!counter) return -1;
        DWORD bytes = 0, count = 0;
        if (PdhGetFormattedCounterArrayW(counter, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, &bytes, &count, nullptr) != PDH_MORE_DATA)
            return -1;
        std::vector<BYTE> buffer(bytes);
        auto items = reinterpret_cast<PDH_FMT_COUNTERVALUE_ITEM_W*>(buffer.data());
        if (PdhGetFormattedCounterArrayW(counter, PDH_FMT_DOUBLE | PDH_FMT_NOCAP100, &bytes, &count, items) != ERROR_SUCCESS)
            return -1;
        double total = 0;
        for (DWORD i = 0; i < count; ++i)
            if (items[i].FmtValue.CStatus == PDH_CSTATUS_VALID_DATA || items[i].FmtValue.CStatus == PDH_CSTATUS_NEW_DATA)
                total += items[i].FmtValue.doubleValue;
        return total;
    }

    void sample() {
        FILETIME idleTime, kernelTime, userTime;
        if (GetSystemTimes(&idleTime, &kernelTime, &userTime)) {
            ULONGLONG idleNow = ticks(idleTime), totalNow = ticks(kernelTime) + ticks(userTime);
            if (total && totalNow > total)
                cpu = 100.0 * (1.0 - double(idleNow - idle) / double(totalNow - total));
            idle = idleNow;
            total = totalNow;
        }
        // Only the physical adapters that are up: a virtual switch carries the
        // same bytes again, and the loopback carries none from outside.
        PMIB_IF_TABLE2 table = nullptr;
        if (GetIfTable2(&table) == NO_ERROR) {
            ULONG64 in = 0, out = 0;
            for (ULONG i = 0; i < table->NumEntries; ++i) {
                const MIB_IF_ROW2& row = table->Table[i];
                if (row.Type == IF_TYPE_SOFTWARE_LOOPBACK || row.OperStatus != IfOperStatusUp ||
                        !row.InterfaceAndOperStatusFlags.HardwareInterface) continue;
                in += row.InOctets;
                out += row.OutOctets;
            }
            FreeMibTable(table);
            ULONGLONG now = GetTickCount64();
            if (netAt && now > netAt && in >= down && out >= up) {
                downRate = double(in - down) * 1000.0 / double(now - netAt);
                upRate = double(out - up) * 1000.0 / double(now - netAt);
            }
            down = in;
            up = out;
            netAt = now;
        }
        if (query && PdhCollectQueryData(query) == ERROR_SUCCESS) {
            double g = sum(gpuCounter);
            gpu = g < 0 ? -1 : (std::min)(100.0, g);
            vramUsed = sum(vramCounter);
        }
    }
};

// The programs using the processor most, over the last two seconds, grouped by
// executable so a browser's twenty processes count as one.
struct Busiest {
    std::map<DWORD, std::pair<ULONGLONG, ULONGLONG>> previous;   // pid -> (creation, cpu time)
    ULONGLONG at = 0;
    std::string json = "[]";

    void sample() {
        HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (snapshot == INVALID_HANDLE_VALUE) return;
        struct Group { double cpu = 0; double mem = 0; DWORD pid = 0; std::wstring exe; };
        std::map<std::wstring, Group> groups;
        std::map<DWORD, std::pair<ULONGLONG, ULONGLONG>> now;
        FILETIME stamp;
        GetSystemTimeAsFileTime(&stamp);
        ULONGLONG wall = ticks(stamp);
        SYSTEM_INFO system;
        GetSystemInfo(&system);
        double span = at && wall > at ? double(wall - at) * system.dwNumberOfProcessors : 0;
        PROCESSENTRY32W entry{};
        entry.dwSize = sizeof(entry);
        DWORD self = GetCurrentProcessId();
        for (BOOL more = Process32FirstW(snapshot, &entry); more; more = Process32NextW(snapshot, &entry)) {
            if (entry.th32ProcessID <= 4 || entry.th32ProcessID == self) continue;
            HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, entry.th32ProcessID);
            if (!process) continue;
            FILETIME created, exited, kernel, user;
            PROCESS_MEMORY_COUNTERS_EX memory{};
            memory.cb = sizeof(memory);
            if (GetProcessTimes(process, &created, &exited, &kernel, &user)) {
                ULONGLONG used = ticks(kernel) + ticks(user);
                now[entry.th32ProcessID] = {ticks(created), used};
                std::wstring exe = entry.szExeFile;
                for (auto& c : exe) c = wchar_t(towlower(c));
                Group& group = groups[exe];
                if (!group.pid) { group.pid = entry.th32ProcessID; group.exe = entry.szExeFile; }
                auto before = previous.find(entry.th32ProcessID);
                if (span > 0 && before != previous.end() && before->second.first == ticks(created) &&
                        used >= before->second.second)
                    group.cpu += 100.0 * double(used - before->second.second) / span;
                if (GetProcessMemoryInfo(process, reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&memory), sizeof(memory)))
                    group.mem += double(memory.PrivateUsage);
            }
            CloseHandle(process);
        }
        CloseHandle(snapshot);
        previous.swap(now);
        at = wall;
        std::vector<Group*> order;
        for (auto& item : groups) order.push_back(&item.second);
        std::sort(order.begin(), order.end(), [](Group* a, Group* b) { return a->cpu > b->cpu; });
        json = "[";
        for (size_t i = 0; i < order.size() && i < 3 && span > 0; ++i) {
            std::wstring fallback = order[i]->exe;
            if (fallback.size() > 4 && _wcsicmp(fallback.c_str() + fallback.size() - 4, L".exe") == 0)
                fallback.resize(fallback.size() - 4);
            if (i) json += ",";
            json += "{\"name\":" + jsonText(describe(order[i]->pid, fallback), 64) +
                    ",\"cpu\":" + number((std::min)(100.0, order[i]->cpu)) +
                    ",\"mem\":" + number(order[i]->mem, 0) + "}";
        }
        json += "]";
    }
};

// ------------------------------------------------------------ the sound

struct Sound {
    ComPtr<IMMDeviceEnumerator> enumerator;
    std::string json = "\"apps\":[]";

    bool defaultDevice(ComPtr<IMMDevice>& device) {
        if (!enumerator && FAILED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                                   IID_PPV_ARGS(&enumerator)))) return false;
        return SUCCEEDED(enumerator->GetDefaultAudioEndpoint(eRender, eMultimedia, &device));
    }

    // Every session of one program on the default output, which is what the
    // Windows volume mixer moves together.
    template <typename Visit> void sessions(Visit visit) {
        ComPtr<IMMDevice> device;
        ComPtr<IAudioSessionManager2> manager;
        ComPtr<IAudioSessionEnumerator> list;
        int count = 0;
        if (!defaultDevice(device) ||
                FAILED(device->Activate(__uuidof(IAudioSessionManager2), CLSCTX_ALL, nullptr,
                                        reinterpret_cast<void**>(manager.GetAddressOf()))) ||
                FAILED(manager->GetSessionEnumerator(&list)) || FAILED(list->GetCount(&count))) return;
        for (int i = 0; i < count; ++i) {
            ComPtr<IAudioSessionControl> control;
            ComPtr<IAudioSessionControl2> detail;
            ComPtr<ISimpleAudioVolume> volume;
            DWORD pid = 0;
            AudioSessionState state = AudioSessionStateExpired;
            if (FAILED(list->GetSession(i, &control)) || FAILED(control.As(&detail)) || FAILED(control.As(&volume)))
                continue;
            if (detail->IsSystemSoundsSession() == S_OK || detail->GetProcessId(&pid) != S_OK || !pid) continue;
            if (FAILED(detail->GetState(&state)) || state == AudioSessionStateExpired) continue;
            visit(pid, state == AudioSessionStateActive, volume.Get());
        }
    }

    void sample() {
        struct App { float level = 0; BOOL mute = FALSE; bool playing = false; };
        std::map<DWORD, App> apps;
        sessions([&](DWORD pid, bool playing, ISimpleAudioVolume* volume) {
            App& app = apps[pid];
            if (!app.playing || playing) {
                volume->GetMasterVolume(&app.level);
                volume->GetMute(&app.mute);
            }
            app.playing = app.playing || playing;
        });
        json = "\"apps\":[";
        bool first = true;
        for (auto& item : apps) {
            if (!first) json += ",";
            first = false;
            json += "{\"pid\":" + std::to_string(item.first) + ",\"name\":" + jsonText(describe(item.first, L"?"), 48) +
                    ",\"vol\":" + number(item.second.level, 3) + ",\"mute\":" + (item.second.mute ? "true" : "false") +
                    ",\"playing\":" + (item.second.playing ? "true" : "false") + "}";
        }
        json += "]";
        ComPtr<IMMDevice> device;
        ComPtr<IAudioEndpointVolume> endpoint;
        float level = 0;
        BOOL mute = FALSE;
        if (defaultDevice(device) &&
                SUCCEEDED(device->Activate(__uuidof(IAudioEndpointVolume), CLSCTX_ALL, nullptr,
                                           reinterpret_cast<void**>(endpoint.GetAddressOf()))) &&
                SUCCEEDED(endpoint->GetMasterVolumeLevelScalar(&level)) && SUCCEEDED(endpoint->GetMute(&mute)))
            json += ",\"master\":{\"vol\":" + number(level, 3) + ",\"mute\":" + (mute ? "true" : "false") + "}";
    }

    void setApp(DWORD pid, int level, int mute) {
        sessions([&](DWORD found, bool, ISimpleAudioVolume* volume) {
            if (found != pid) return;
            if (level >= 0) { volume->SetMasterVolume(level / 100.0f, nullptr); volume->SetMute(FALSE, nullptr); }
            if (mute >= 0) volume->SetMute(mute ? TRUE : FALSE, nullptr);
        });
    }

    void setMaster(int level, int mute) {
        ComPtr<IMMDevice> device;
        ComPtr<IAudioEndpointVolume> endpoint;
        if (!defaultDevice(device) ||
                FAILED(device->Activate(__uuidof(IAudioEndpointVolume), CLSCTX_ALL, nullptr,
                                        reinterpret_cast<void**>(endpoint.GetAddressOf())))) return;
        if (level >= 0) { endpoint->SetMasterVolumeLevelScalar(level / 100.0f, nullptr); endpoint->SetMute(FALSE, nullptr); }
        if (mute >= 0) endpoint->SetMute(mute ? TRUE : FALSE, nullptr);
    }
};

// ------------------------------------------------------- what plays

struct Playing {
    media::GlobalSystemMediaTransportControlsSessionManager manager{nullptr};
    bool tried = false;
    std::wstring identity;
    int cover = 0;
    std::string json = "null";

    media::GlobalSystemMediaTransportControlsSession current() {
        try {
            if (!manager && !tried) {
                tried = true;
                manager = media::GlobalSystemMediaTransportControlsSessionManager::RequestAsync().get();
            }
            if (manager) return manager.GetCurrentSession();
            return nullptr;
        } catch (...) {
            return nullptr;
        }
    }

    void sample() {
        json = "null";
        try {
            auto session = current();
            if (!session) { identity.clear(); return; }
            auto properties = session.TryGetMediaPropertiesAsync().get();
            auto info = session.GetPlaybackInfo();
            auto controls = info.Controls();
            std::wstring title = properties.Title().c_str();
            std::wstring artist = properties.Artist().c_str();
            std::wstring app = appName(session.SourceAppUserModelId().c_str());
            const char* status = "stopped";
            switch (info.PlaybackStatus()) {
                case media::GlobalSystemMediaTransportControlsSessionPlaybackStatus::Playing: status = "playing"; break;
                case media::GlobalSystemMediaTransportControlsSessionPlaybackStatus::Paused: status = "paused"; break;
                default: break;
            }
            // The picture is read only when the piece changes: it is the one
            // large thing here, and it is sent once.
            std::wstring now = app + L"\n" + title + L"\n" + artist;
            if (now != identity) {
                identity = now;
                std::vector<uint8_t> bytes;
                try {
                    auto thumbnail = properties.Thumbnail();
                    if (thumbnail) {
                        auto stream = thumbnail.OpenReadAsync().get();
                        uint64_t size = stream.Size();
                        if (size > 0 && size <= 512 * 1024) {
                            streams::DataReader reader(stream);
                            reader.LoadAsync(uint32_t(size)).get();
                            bytes.resize(size_t(size));
                            reader.ReadBytes(bytes);
                        }
                    }
                } catch (...) {
                    bytes.clear();
                }
                bool image = bytes.size() > 8 && ((bytes[0] == 0x89 && bytes[1] == 'P') ||
                                                  (bytes[0] == 0xFF && bytes[1] == 0xD8));
                if (image) {
                    ++cover;
                    emit("{\"t\":\"cover\",\"id\":" + std::to_string(cover) + ",\"data\":\"" + base64(bytes) + "\"}");
                } else {
                    cover = 0;
                }
            }
            // Position only for a piece with an end: a live stream or a page
            // that reports no timeline has nothing to draw a bar against.
            std::string position = "null", end = "0";
            auto timeline = session.GetTimelineProperties();
            double length = std::chrono::duration<double>(timeline.EndTime() - timeline.StartTime()).count();
            if (length > 1) {
                double at = std::chrono::duration<double>(timeline.Position() - timeline.StartTime()).count();
                if (info.PlaybackStatus() == media::GlobalSystemMediaTransportControlsSessionPlaybackStatus::Playing) {
                    auto since = winrt::clock::now() - timeline.LastUpdatedTime();
                    double extra = std::chrono::duration<double>(since).count();
                    if (extra > 0 && extra < 86400) at += extra;
                }
                position = number((std::max)(0.0, (std::min)(at, length)));
                end = number(length);
            }
            json = "{\"title\":" + jsonText(title) + ",\"artist\":" + jsonText(artist) + ",\"app\":" + jsonText(app, 48) +
                   ",\"status\":\"" + status + "\",\"pos\":" + position + ",\"end\":" + end +
                   ",\"cover\":" + std::to_string(cover) +
                   ",\"can\":{\"play\":" + (controls.IsPlayPauseToggleEnabled() ? "true" : "false") +
                   ",\"next\":" + (controls.IsNextEnabled() ? "true" : "false") +
                   ",\"previous\":" + (controls.IsPreviousEnabled() ? "true" : "false") + "}}";
        } catch (...) {
            json = "null";
        }
    }

    void press(const std::string& what) {
        try {
            auto session = current();
            if (!session) return;
            if (what == "playpause") session.TryTogglePlayPauseAsync().get();
            else if (what == "next") session.TrySkipNextAsync().get();
            else if (what == "previous") session.TrySkipPreviousAsync().get();
        } catch (...) {
        }
    }
};

// ------------------------------------------------------------ commands

std::mutex commandsLock;
std::deque<std::string> commands;
HANDLE commandsReady = nullptr;
bool inputClosed = false;

void readCommands() {
    std::string line;
    char buffer[256];
    DWORD got = 0;
    HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
    while (ReadFile(input, buffer, sizeof buffer, &got, nullptr) && got) {
        for (DWORD i = 0; i < got; ++i) {
            char c = buffer[i];
            if (c == '\n') {
                std::lock_guard<std::mutex> hold(commandsLock);
                if (commands.size() < 64) commands.push_back(line);
                line.clear();
                SetEvent(commandsReady);
            } else if (c != '\r' && line.size() < 96) {
                line += c;
            }
        }
    }
    std::lock_guard<std::mutex> hold(commandsLock);
    inputClosed = true;
    SetEvent(commandsReady);
}

// Strict: a word, then whole numbers in range, nothing else.
bool parse(const std::string& line, std::string& verb, long& a, long& b) {
    char word[16] = {};
    char extra = 0;
    a = b = -1;
    int n = sscanf_s(line.c_str(), "%15s %ld %ld %c", word, unsigned(sizeof word), &a, &b, &extra, 1u);
    verb = word;
    return n >= 1 && n <= 3;
}

bool apply(const std::string& line, Sound& sound, Playing& playing) {
    if (line == "media playpause" || line == "media next" || line == "media previous") {
        playing.press(line.substr(6));
        return true;
    }
    std::string verb;
    long a, b;
    if (!parse(line, verb, a, b)) return false;
    if (verb == "volume" && a > 0 && b >= 0 && b <= 100) sound.setApp(DWORD(a), int(b), -1);
    else if (verb == "mute" && a > 0 && (b == 0 || b == 1)) sound.setApp(DWORD(a), -1, int(b));
    else if (verb == "master" && a >= 0 && a <= 100 && b == -1) sound.setMaster(int(a), -1);
    else if (verb == "mastermute" && (a == 0 || a == 1) && b == -1) sound.setMaster(-1, int(a));
    else return false;
    return true;
}

std::string hostName() {
    wchar_t name[MAX_COMPUTERNAME_LENGTH + 1];
    DWORD size = DWORD(std::size(name));
    return GetComputerNameW(name, &size) ? jsonText(name, 64) : "\"PC\"";
}

std::string diskJson() {
    wchar_t windows[MAX_PATH];
    UINT length = GetSystemWindowsDirectoryW(windows, MAX_PATH);
    if (length < 3) return "null";
    std::wstring root(windows, 3);
    ULARGE_INTEGER total{}, free{};
    if (!GetDiskFreeSpaceExW(root.c_str(), nullptr, &total, &free) || !total.QuadPart) return "null";
    return "[" + number(double(total.QuadPart - free.QuadPart), 0) + "," + number(double(total.QuadPart), 0) + "," +
           jsonText(root.substr(0, 2), 4) + "]";
}

// ------------------------------------------------------ what the PC is

// For the widgets' catalogue: the parts by their own names, read once a
// minute rather than every second, since none of it changes while running.
std::string processorName() {
    wchar_t name[256] = {};
    DWORD size = sizeof(name);
    if (RegGetValueW(HKEY_LOCAL_MACHINE, L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0",
                     L"ProcessorNameString", RRF_RT_REG_SZ, nullptr, name, &size) != ERROR_SUCCESS) return "\"\"";
    std::wstring text = name;
    while (!text.empty() && text.back() == L' ') text.pop_back();
    while (!text.empty() && text.front() == L' ') text.erase(text.begin());
    return jsonText(text, 96);
}

int physicalCores() {
    DWORD bytes = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &bytes);
    if (!bytes) return 0;
    std::vector<BYTE> buffer(bytes);
    auto info = reinterpret_cast<SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX*>(buffer.data());
    if (!GetLogicalProcessorInformationEx(RelationProcessorCore, info, &bytes)) return 0;
    int cores = 0;
    for (DWORD offset = 0; offset < bytes;) {
        auto item = reinterpret_cast<SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX*>(buffer.data() + offset);
        if (item->Relationship == RelationProcessorCore) ++cores;
        if (!item->Size) break;
        offset += item->Size;
    }
    return cores;
}

// The graphics adapters, the one with the most memory of its own first: a
// discrete card ahead of the processor's graphics. Microsoft's own adapters
// (Basic Render Driver, Basic Display) and anything with no memory of its own
// (an indirect display such as Portall's) are not graphics cards: a PC
// without one lists none rather than "Microsoft Basic Render Driver".
std::string adaptersJson() {
    struct Adapter { std::wstring name; SIZE_T vram; };
    std::vector<Adapter> list;
    ComPtr<IDXGIFactory1> factory;
    if (SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) {
        ComPtr<IDXGIAdapter1> adapter;
        for (UINT i = 0; factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i, adapter.Reset()) {
            DXGI_ADAPTER_DESC1 desc{};
            if (FAILED(adapter->GetDesc1(&desc)) || (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) continue;
            if (desc.VendorId == 0x1414 || desc.DedicatedVideoMemory == 0) continue;
            bool seen = false;
            for (auto& a : list) seen = seen || a.name == desc.Description;
            if (!seen) list.push_back({desc.Description, desc.DedicatedVideoMemory});
        }
    }
    std::stable_sort(list.begin(), list.end(), [](const Adapter& a, const Adapter& b) { return a.vram > b.vram; });
    std::string json = "[";
    for (size_t i = 0; i < list.size() && i < 4; ++i) {
        if (i) json += ",";
        json += "{\"name\":" + jsonText(list[i].name, 96) + ",\"vram\":" + number(double(list[i].vram), 0) + "}";
    }
    return json + "]";
}

std::string nicsJson() {
    PMIB_IF_TABLE2 table = nullptr;
    std::string json = "[";
    if (GetIfTable2(&table) == NO_ERROR) {
        bool first = true;
        for (ULONG i = 0; i < table->NumEntries; ++i) {
            const MIB_IF_ROW2& row = table->Table[i];
            if (row.Type == IF_TYPE_SOFTWARE_LOOPBACK || row.OperStatus != IfOperStatusUp ||
                    !row.InterfaceAndOperStatusFlags.HardwareInterface) continue;
            if (!first) json += ",";
            first = false;
            json += "{\"name\":" + jsonText(row.Alias, 64) + ",\"speed\":" + number(double(row.ReceiveLinkSpeed), 0) + "}";
        }
        FreeMibTable(table);
    }
    return json + "]";
}

std::string scanJson() {
    SYSTEM_INFO system;
    GetNativeSystemInfo(&system);
    DWORD threads = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
    return "{\"t\":\"scan\",\"host\":" + hostName() + ",\"cpu\":{\"name\":" + processorName() +
           ",\"cores\":" + std::to_string(physicalCores()) + ",\"threads\":" + std::to_string(threads ? threads : system.dwNumberOfProcessors) +
           "},\"gpus\":" + adaptersJson() + ",\"nics\":" + nicsJson() + "}";
}

// Every fixed drive with a letter, read every thirty seconds: how full a disk
// is does not change by the second, and asking more often buys nothing.
std::string disksJson() {
    wchar_t roots[512] = {};
    DWORD length = GetLogicalDriveStringsW(DWORD(std::size(roots) - 1), roots);
    std::string json = "[";
    bool first = true;
    for (const wchar_t* root = roots; length && *root && root < roots + length; root += wcslen(root) + 1) {
        if (GetDriveTypeW(root) != DRIVE_FIXED) continue;
        ULARGE_INTEGER total{}, free{};
        if (!GetDiskFreeSpaceExW(root, nullptr, &total, &free) || !total.QuadPart) continue;
        wchar_t label[MAX_PATH + 1] = {};
        if (!GetVolumeInformationW(root, label, DWORD(std::size(label)), nullptr, nullptr, nullptr, nullptr, 0)) label[0] = 0;
        if (!first) json += ",";
        first = false;
        json += "{\"root\":" + jsonText(std::wstring(root, 2), 4) + ",\"label\":" + jsonText(label, 32) +
                ",\"used\":" + number(double(total.QuadPart - free.QuadPart), 0) + ",\"total\":" + number(double(total.QuadPart), 0) + "}";
    }
    return json + "]";
}

// ------------------------------------------------------- temperatures

// Windows has no standard way to read a processor's temperature: every tool
// that shows one brings a kernel driver of its own, and HWiNFO, which shares
// what it reads, forbids open-source programs from reading its shared memory.
// So nothing is installed and nothing is borrowed: the one temperature read
// here is an NVIDIA card's, from its own driver through nvml.dll, which the
// driver puts in System32. Anything else stays null and the page says nothing.
struct Temperatures {
    using NvmlInit = int (*)();
    using NvmlHandle = int (*)(unsigned int, void**);
    using NvmlTemp = int (*)(void*, int, unsigned int*);
    HMODULE nvml = nullptr;
    NvmlTemp nvmlTemp = nullptr;
    void* gpuDevice = nullptr;
    bool triedNvml = false;
    double cpu = -1, gpu = -1;

    void openNvml() {
        triedNvml = true;
        nvml = LoadLibraryExW(L"nvml.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!nvml) return;
        auto init = reinterpret_cast<NvmlInit>(GetProcAddress(nvml, "nvmlInit_v2"));
        auto handle = reinterpret_cast<NvmlHandle>(GetProcAddress(nvml, "nvmlDeviceGetHandleByIndex_v2"));
        nvmlTemp = reinterpret_cast<NvmlTemp>(GetProcAddress(nvml, "nvmlDeviceGetTemperature"));
        if (!init || !handle || !nvmlTemp || init() != 0 || handle(0, &gpuDevice) != 0) {
            nvmlTemp = nullptr;
            gpuDevice = nullptr;
        }
    }

    void sample() {
        cpu = gpu = -1;
        if (!triedNvml) openNvml();
        unsigned int t = 0;
        if (nvmlTemp && gpuDevice && nvmlTemp(gpuDevice, 0, &t) == 0 && t > 0 && t < 125) gpu = double(t);
    }

    std::string json() const {
        return "{\"cpu\":" + (cpu < 0 ? std::string("null") : number(cpu, 0)) +
               ",\"gpu\":" + (gpu < 0 ? std::string("null") : number(gpu, 0)) + "}";
    }
};

}  // namespace

int pcStatus(DWORD ownerPid, bool once) {
    try {
        winrt::init_apartment(winrt::apartment_type::multi_threaded);
    } catch (...) {
        fprintf(stderr, "PC: Windows Runtime unavailable\n");
        return 1;
    }
    HANDLE owner = once ? nullptr : OpenProcess(SYNCHRONIZE, FALSE, ownerPid);
    if (!once && !owner) return 1;
    commandsReady = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!once) std::thread(readCommands).detach();
    std::string host = hostName();
    Load load;
    load.open();
    Busiest busiest;
    Sound sound;
    Playing playing;
    Temperatures temperatures;
    load.sample();
    busiest.sample();
    if (once) Sleep(700);
    ULONGLONG nextStatus = 0, nextTop = GetTickCount64() + 2000, nextScan = 0, nextDisks = 0;
    std::string disks = "[]";
    while (true) {
        ULONGLONG now = GetTickCount64();
        if (now >= nextTop) { busiest.sample(); nextTop = now + 2000; }
        if (now >= nextScan) { emit(scanJson()); nextScan = now + 60000; }
        if (now >= nextDisks) { disks = disksJson(); nextDisks = now + 30000; }
        if (now >= nextStatus || once) {
            load.sample();
            sound.sample();
            playing.sample();
            temperatures.sample();
            MEMORYSTATUSEX memory{};
            memory.dwLength = sizeof(memory);
            std::string ram = GlobalMemoryStatusEx(&memory)
                ? "[" + number(double(memory.ullTotalPhys - memory.ullAvailPhys), 0) + "," +
                      number(double(memory.ullTotalPhys), 0) + "]"
                : "null";
            std::string vram = load.vramUsed >= 0 && load.vramTotal > 0
                ? "[" + number(load.vramUsed, 0) + "," + number(load.vramTotal, 0) + "]" : "null";
            emit("{\"t\":\"status\",\"host\":" + host +
                 ",\"cpu\":" + (load.cpu < 0 ? "null" : number(load.cpu)) +
                 ",\"gpu\":" + (load.gpu < 0 ? "null" : number(load.gpu)) +
                 ",\"ram\":" + ram + ",\"vram\":" + vram + ",\"disk\":" + diskJson() + ",\"disks\":" + disks +
                 ",\"temp\":" + temperatures.json() + ",\"uptime\":" + std::to_string(GetTickCount64() / 1000) +
                 ",\"net\":[" + number(load.downRate, 0) + "," + number(load.upRate, 0) + "]" +
                 ",\"top\":" + busiest.json + "," + sound.json + ",\"media\":" + playing.json + "}");
            if (once) return 0;
            nextStatus = GetTickCount64() + 1000;
        }
        HANDLE waits[] = {owner, commandsReady};
        ULONGLONG wake = (std::min)((std::min)(nextStatus, nextTop), (std::min)(nextScan, nextDisks));
        now = GetTickCount64();
        DWORD wait = WaitForMultipleObjects(2, waits, FALSE, wake > now ? DWORD(wake - now) : 0);
        if (wait == WAIT_OBJECT_0) break;                      // the owner ended
        std::deque<std::string> todo;
        bool closed;
        {
            std::lock_guard<std::mutex> hold(commandsLock);
            todo.swap(commands);
            closed = inputClosed;
        }
        bool acted = false;
        for (auto& line : todo) acted = apply(line, sound, playing) || acted;
        // What a press changed is shown at once, not at the next second: the
        // media session and the mixer take a moment to report it.
        if (acted) { Sleep(150); nextStatus = 0; }
        if (closed && todo.empty()) break;
    }
    if (owner) CloseHandle(owner);
    return 0;
}
