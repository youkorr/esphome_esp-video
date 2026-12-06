#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dxgi1_2.h>
#include <d3d11.h>
#include <wrl/client.h>
#include <string>
#include <sstream>
#include <vector>
#include <set>
#include <iomanip>
#include <cstring>
#include <algorithm>
#include <cwchar>
#include <initializer_list>
using Microsoft::WRL::ComPtr;

static HWND report=nullptr, refresh=nullptr, copy=nullptr;
static std::wstring Hex(HRESULT hr) {
    std::wostringstream s; s<<L"0x"<<std::hex<<std::uppercase<<std::setw(8)<<std::setfill(L'0')<<static_cast<unsigned long>(hr);
    return s.str();
}
static std::wstring Rect(const RECT& r) {
    return std::to_wstring(r.left)+L","+std::to_wstring(r.top)+L" "+
        std::to_wstring(r.right-r.left)+L"x"+std::to_wstring(r.bottom-r.top);
}
static bool PortallId(const wchar_t* id) {
    return _wcsnicmp(id,L"MONITOR\\PTL0001\\",wcslen(L"MONITOR\\PTL0001\\"))==0 ||
           _wcsnicmp(id,L"\\\\?\\DISPLAY#PTL0001#",wcslen(L"\\\\?\\DISPLAY#PTL0001#"))==0;
}
static std::set<std::wstring> portall;
static BOOL CALLBACK Monitors(HMONITOR monitor,HDC,LPRECT,LPARAM data) {
    auto& out=*reinterpret_cast<std::wostringstream*>(data);
    MONITORINFOEXW info={}; info.cbSize=sizeof(info);
    if(!GetMonitorInfoW(monitor,reinterpret_cast<MONITORINFO*>(&info)))return TRUE;
    out<<info.szDevice<<L" | "<<Rect(info.rcMonitor)<<L"\r\n";
    for(DWORD j=0;;j++) {
        DISPLAY_DEVICEW d={}; d.cb=sizeof(d);
        if(!EnumDisplayDevicesW(info.szDevice,j,&d,0))break;
        out<<L"  "<<d.DeviceID<<L" | "<<d.DeviceString<<L" | flags="<<Hex(static_cast<HRESULT>(d.StateFlags))<<L"\r\n";
        if((d.StateFlags&DISPLAY_DEVICE_ACTIVE)&&PortallId(d.DeviceID))portall.insert(info.szDevice);
    }
    return TRUE;
}
static void Config(std::wostringstream& out) {
    out<<L"\r\n=== QueryDisplayConfig (active paths) ===\r\n";
    for(int attempt=0;attempt<3;attempt++) {
        UINT32 paths=0,modes=0;
        LONG status=GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS,&paths,&modes);
        if(status!=ERROR_SUCCESS){out<<L"GetDisplayConfigBufferSizes: "<<status<<L"\r\n";return;}
        std::vector<DISPLAYCONFIG_PATH_INFO> p(paths);
        std::vector<DISPLAYCONFIG_MODE_INFO> m(modes);
        status=QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS,&paths,p.data(),&modes,m.data(),nullptr);
        if(status==ERROR_INSUFFICIENT_BUFFER)continue;
        if(status!=ERROR_SUCCESS){out<<L"QueryDisplayConfig: "<<status<<L"\r\n";return;}
        for(UINT32 i=0;i<paths;i++){
            const auto& path=p[i];
            DISPLAYCONFIG_SOURCE_DEVICE_NAME source={};
            source.header.type=DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME;source.header.size=sizeof(source);
            source.header.adapterId=path.sourceInfo.adapterId;source.header.id=path.sourceInfo.id;
            DISPLAYCONFIG_TARGET_DEVICE_NAME target={};
            target.header.type=DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME;target.header.size=sizeof(target);
            target.header.adapterId=path.targetInfo.adapterId;target.header.id=path.targetInfo.id;
            LONG sr=DisplayConfigGetDeviceInfo(&source.header),tr=DisplayConfigGetDeviceInfo(&target.header);
            out<<(sr==ERROR_SUCCESS?source.viewGdiDeviceName:L"(unknown source)")
                <<L" | "<<(tr==ERROR_SUCCESS?target.monitorFriendlyDeviceName:L"(unknown target)")
                <<L" | technology="<<static_cast<int>(path.targetInfo.outputTechnology)
                <<L" | available="<<path.targetInfo.targetAvailable
                <<L" | source LUID="<<path.sourceInfo.adapterId.HighPart<<L":"<<path.sourceInfo.adapterId.LowPart<<L"\r\n";
            if(tr==ERROR_SUCCESS)out<<L"  "<<target.monitorDevicePath<<L"\r\n";
        }
        return;
    }
    out<<L"Display topology changed repeatedly.\r\n";
}
static std::wstring Collect() {
    portall.clear();
    std::wostringstream out;
    out<<L"PORTALL GRAPHICS DIAGNOSTIC 1\r\nNo driver changes. No images captured or saved.\r\n"
       <<L"Keep the existing Portall Display connection active during this test.\r\n\r\n=== Win32 monitors ===\r\n";
    EnumDisplayMonitors(nullptr,nullptr,Monitors,reinterpret_cast<LPARAM>(&out));
    Config(out);
    out<<L"\r\n=== DXGI adapters and outputs ===\r\n";
    ComPtr<IDXGIFactory1> factory;
    HRESULT hr=CreateDXGIFactory1(IID_PPV_ARGS(&factory));
    if(FAILED(hr)){out<<L"CreateDXGIFactory1: "<<Hex(hr);return out.str();}
    unsigned matches=0, supported=0;
    for(UINT i=0;;i++) {
        ComPtr<IDXGIAdapter1> adapter;
        hr=factory->EnumAdapters1(i,&adapter);
        if(hr==DXGI_ERROR_NOT_FOUND)break;
        if(FAILED(hr)){out<<L"EnumAdapters1: "<<Hex(hr)<<L"\r\n";break;}
        DXGI_ADAPTER_DESC1 desc={};
        if(SUCCEEDED(adapter->GetDesc1(&desc)))
            out<<L"Adapter "<<i<<L": "<<desc.Description<<L" | LUID="<<desc.AdapterLuid.HighPart<<L":"<<desc.AdapterLuid.LowPart<<L"\r\n";
        for(UINT j=0;;j++) {
            ComPtr<IDXGIOutput> output;
            hr=adapter->EnumOutputs(j,&output);
            if(hr==DXGI_ERROR_NOT_FOUND)break;
            if(FAILED(hr)){out<<L"  EnumOutputs: "<<Hex(hr)<<L"\r\n";break;}
            DXGI_OUTPUT_DESC d={};
            if(FAILED(output->GetDesc(&d)))continue;
            out<<L"  Output "<<j<<L": "<<d.DeviceName<<L" | attached="<<d.AttachedToDesktop
               <<L" | "<<Rect(d.DesktopCoordinates)<<L"\r\n";
            if(!d.AttachedToDesktop||portall.count(d.DeviceName)==0)continue;
            matches++;
            ComPtr<IDXGIOutput1> output1;
            hr=output.As(&output1);
            out<<L"    IDXGIOutput1: "<<Hex(hr)<<L"\r\n";
            if(FAILED(hr))continue;
            ComPtr<ID3D11Device> device;
            D3D_FEATURE_LEVEL level{};
            hr=D3D11CreateDevice(adapter.Get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&device,&level,nullptr);
            out<<L"    D3D11CreateDevice: "<<Hex(hr)<<L"\r\n";
            if(FAILED(hr))continue;
            ComPtr<IDXGIOutputDuplication> duplication;
            hr=output1->DuplicateOutput(device.Get(),&duplication);
            out<<L"    DuplicateOutput: "<<Hex(hr)<<L"\r\n";
            if(SUCCEEDED(hr))supported++;
            // Release immediately. Never acquire or read a desktop frame.
        }
    }
    out<<L"\r\n=== Summary ===\r\nWin32 Portall monitors: "<<portall.size()
       <<L"\r\nDXGI Portall outputs: "<<matches<<L"\r\nDuplicateOutput sessions created: "<<supported
       <<L"\r\nWindows Graphics Capture: not tested by this probe.\r\n";
    if(portall.empty())out<<L"Portall is not active; connect it first and click Analyze again.\r\n";
    return out.str();
}
static void Analyze(){
    SetWindowTextW(report,Collect().c_str());
}
static void CopyReport(HWND window){
    int n=GetWindowTextLengthW(report);
    std::vector<wchar_t> text(static_cast<size_t>(n)+1);
    GetWindowTextW(report,text.data(),n+1);
    HGLOBAL mem=GlobalAlloc(GMEM_MOVEABLE,text.size()*sizeof(wchar_t));
    if(!mem)return;
    void* ptr=GlobalLock(mem);
    if(!ptr){GlobalFree(mem);return;}
    std::memcpy(ptr,text.data(),text.size()*sizeof(wchar_t));GlobalUnlock(mem);
    if(!OpenClipboard(window)){GlobalFree(mem);return;}
    EmptyClipboard();
    if(!SetClipboardData(CF_UNICODETEXT,mem))GlobalFree(mem);
    CloseClipboard();
}
static LRESULT CALLBACK WindowProc(HWND hwnd,UINT msg,WPARAM wp,LPARAM lp) {
    switch(msg) {
    case WM_CREATE: {
        HINSTANCE instance=GetModuleHandleW(nullptr);
        refresh=CreateWindowW(L"BUTTON",L"Analyser",WS_CHILD|WS_VISIBLE|BS_PUSHBUTTON,12,10,110,30,hwnd,reinterpret_cast<HMENU>(1),instance,nullptr);
        copy=CreateWindowW(L"BUTTON",L"Copier le rapport",WS_CHILD|WS_VISIBLE|BS_PUSHBUTTON,132,10,150,30,hwnd,reinterpret_cast<HMENU>(2),instance,nullptr);
        report=CreateWindowExW(WS_EX_CLIENTEDGE,L"EDIT",L"Connectez Portall Display, puis cliquez sur Analyser.",WS_CHILD|WS_VISIBLE|WS_VSCROLL|WS_HSCROLL|ES_MULTILINE|ES_READONLY|ES_AUTOHSCROLL|ES_AUTOVSCROLL,12,50,820,510,hwnd,nullptr,instance,nullptr);
        for(HWND control:{refresh,copy,report})SendMessageW(control,WM_SETFONT,reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)),TRUE);
        return 0;
    }
    case WM_SIZE:if(report)MoveWindow(report,12,50,std::max(1,static_cast<int>(LOWORD(lp))-24),std::max(1,static_cast<int>(HIWORD(lp))-62),TRUE);return 0;
    case WM_COMMAND:if(LOWORD(wp)==1)Analyze();else if(LOWORD(wp)==2)CopyReport(hwnd);return 0;
    case WM_DESTROY:PostQuitMessage(0);return 0;
    }
    return DefWindowProcW(hwnd,msg,wp,lp);
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR args,int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if(wcscmp(args,L"--self-test")==0){
        if(!PortallId(L"MONITOR\\PTL0001\\ABC")||PortallId(L"MONITOR\\DELA0F6\\ABC"))return 1;
        return Collect().empty()?1:0;
    }
    WNDCLASSW cls={};cls.lpfnWndProc=WindowProc;cls.hInstance=instance;cls.lpszClassName=L"PortallGraphicsDiagnostics";cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);cls.hbrBackground=reinterpret_cast<HBRUSH>(COLOR_WINDOW+1);
    if(!RegisterClassW(&cls))return 1;
    HWND hwnd=CreateWindowW(cls.lpszClassName,L"Portall - Compatibilite graphique",WS_OVERLAPPEDWINDOW,CW_USEDEFAULT,CW_USEDEFAULT,900,640,nullptr,nullptr,instance,nullptr);
    if(!hwnd)return 1;
    ShowWindow(hwnd,show);
    MSG msg={};while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}return 0;
}
