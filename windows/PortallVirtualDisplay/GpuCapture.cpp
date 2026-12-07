// SPDX-License-Identifier: MIT
// Portall: vendor-neutral Windows Graphics Capture / D3D11 backend.
// Only the independently verified Portall monitor is ever opened.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <roapi.h>
#include <d3d11.h>
#include <dxgi.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <atomic>
#include <memory>
#include <string>
#include <cstring>
#include <cwchar>
#include <cstdint>
#include <cstdlib>
#include <climits>
#include <cstddef>
#include <utility>

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;

namespace {
struct Target {
    std::wstring name;
    RECT rect{};
    HMONITOR monitor=nullptr;
    unsigned matches=0;
};
bool portall_id(const wchar_t* id) {
    return _wcsnicmp(id,L"MONITOR\\PTL0001\\",wcslen(L"MONITOR\\PTL0001\\"))==0 ||
           _wcsnicmp(id,L"\\\\?\\DISPLAY#PTL0001#",wcslen(L"\\\\?\\DISPLAY#PTL0001#"))==0;
}
bool portall_only(const wchar_t* name) {
    unsigned good=0,bad=0;
    for(DWORD i=0;;++i) {
        DISPLAY_DEVICEW d{};d.cb=sizeof(d);
        if(!EnumDisplayDevicesW(name,i,&d,0))break;
        if(!(d.StateFlags&DISPLAY_DEVICE_ACTIVE))continue;
        if(portall_id(d.DeviceID))++good;else ++bad;
    }
    return good==1&&bad==0;
}
BOOL CALLBACK find_monitor(HMONITOR monitor,HDC,LPRECT,LPARAM value) {
    auto& t=*reinterpret_cast<Target*>(value);
    MONITORINFOEXW info{};info.cbSize=sizeof(info);
    if(!GetMonitorInfoW(monitor,reinterpret_cast<MONITORINFO*>(&info)))return TRUE;
    if(_wcsicmp(info.szDevice,t.name.c_str())==0 &&
       !(info.dwFlags&MONITORINFOF_PRIMARY) && EqualRect(&info.rcMonitor,&t.rect) &&
       portall_only(info.szDevice)) {
        t.monitor=monitor;++t.matches;
    }
    return TRUE;
}
bool resolve(Target& target) {
    target.monitor=nullptr;target.matches=0;
    return EnumDisplayMonitors(nullptr,nullptr,find_monitor,reinterpret_cast<LPARAM>(&target)) &&
           target.matches==1;
}
struct Capture {
    Target target;
    int width=0,height=0;
    bool initialized=false,subscribed=false;
    winrt::com_ptr<ID3D11Device> device;
    winrt::com_ptr<ID3D11DeviceContext> context;
    winrt::com_ptr<ID3D11Texture2D> staging;
    GraphicsCaptureItem item{nullptr};
    Direct3D11CaptureFramePool pool{nullptr};
    GraphicsCaptureSession session{nullptr};
    winrt::event_token closed_token{};
    std::shared_ptr<std::atomic_bool> closed=std::make_shared<std::atomic_bool>(false);
    ~Capture() {
        try{if(subscribed)item.Closed(closed_token);}catch(...){}
        try{if(session)session.Close();}catch(...){}
        try{if(pool)pool.Close();}catch(...){}
        session=nullptr;pool=nullptr;item=nullptr;staging=nullptr;context=nullptr;device=nullptr;
        if(initialized)RoUninitialize();
    }
};
}
extern "C" __declspec(dllexport) int __stdcall PortallCaptureAbi() {return 1;}

// Return an HRESULT rather than throwing across the managed/native boundary.
extern "C" __declspec(dllexport) HRESULT __stdcall PortallCaptureOpen(
    const wchar_t* name,int left,int top,int width,int height,int cursor,
    void** handle,wchar_t* adapter,int adapter_chars,unsigned* vendor) {
    if(!handle||!adapter||adapter_chars<2||!vendor)return E_INVALIDARG;
    *handle=nullptr;adapter[0]=0;*vendor=0;
    if(!name||!name[0]||width<1||height<1||width>1920||height>1920||
       int64_t(width)*height>1920*1080)return E_INVALIDARG;
    try {
        auto c=std::make_unique<Capture>();
        c->target.name=name;c->target.rect={left,top,left+width,top+height};
        c->width=width;c->height=height;
        if(!resolve(c->target))return E_ACCESSDENIED;
        HRESULT hr=RoInitialize(RO_INIT_MULTITHREADED);
        if(FAILED(hr))return hr;
        c->initialized=true;
        if(!GraphicsCaptureSession::IsSupported())return E_NOTIMPL;
        // The system chooses a hardware D3D11 adapter. Do not select by
        // vendor, or quietly replace hardware with the WARP software GPU.
        check_hresult(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,
            c->device.put(),nullptr,c->context.put()));
        auto dxgi=c->device.as<IDXGIDevice>();
        winrt::com_ptr<IDXGIAdapter> dxgi_adapter;
        check_hresult(dxgi->GetAdapter(dxgi_adapter.put()));
        DXGI_ADAPTER_DESC desc{};
        check_hresult(dxgi_adapter->GetDesc(&desc));
        wcsncpy_s(adapter,static_cast<size_t>(adapter_chars),desc.Description,_TRUNCATE);
        *vendor=desc.VendorId;
        winrt::com_ptr<::IInspectable> inspectable;
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(),inspectable.put()));
        auto rt_device=inspectable.as<IDirect3DDevice>();
        auto factory=winrt::get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
        check_hresult(factory->CreateForMonitor(c->target.monitor,winrt::guid_of<GraphicsCaptureItem>(),winrt::put_abi(c->item)));
        auto size=c->item.Size();
        if(size.Width!=width||size.Height!=height)return E_INVALIDARG;
        auto closed=c->closed;
        c->closed_token=c->item.Closed([closed](auto const&,auto const&){closed->store(true);});
        c->subscribed=true;
        c->pool=Direct3D11CaptureFramePool::CreateFreeThreaded(rt_device,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
        c->session=c->pool.CreateCaptureSession(c->item);
        c->session.IsCursorCaptureEnabled(cursor!=0);
        // Keep the OS capture indicator and privacy protections intact.
        c->session.StartCapture();
        *handle=c.release();return S_OK;
    } catch(...) {return winrt::to_hresult();}
}

// 1 = fresh frame; 0 = no new frame; negative = failure (managed GDI fallback).
extern "C" __declspec(dllexport) int __stdcall PortallCaptureRead(void* handle,
    unsigned char* dest,int stride,int width,int height) {
    auto* c=static_cast<Capture*>(handle);
    if(!c||!dest||width!=c->width||height!=c->height||
       stride==INT_MIN||std::abs(stride)<width*3||std::abs(stride)>width*4+16)return -1;
    try {
        HMONITOR original=c->target.monitor;
        if(c->closed->load()||!resolve(c->target)||c->target.monitor!=original)return -2;
        auto frame=c->pool.TryGetNextFrame();
        if(!frame)return 0;
        // The two-slot pool is bounded. Prefer its newest available frame.
        auto newer=c->pool.TryGetNextFrame();
        if(newer){frame.Close();frame=std::move(newer);}
        auto size=frame.ContentSize();
        if(size.Width!=width||size.Height!=height)return -3;
        auto access=frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        winrt::com_ptr<ID3D11Texture2D> texture;
        check_hresult(access->GetInterface(__uuidof(ID3D11Texture2D),texture.put_void()));
        D3D11_TEXTURE2D_DESC td{};texture->GetDesc(&td);
        if(td.Width!=static_cast<UINT>(width)||td.Height!=static_cast<UINT>(height)||
           td.Format!=DXGI_FORMAT_B8G8R8A8_UNORM)return -4;
        if(!c->staging){
            td.Usage=D3D11_USAGE_STAGING;td.BindFlags=0;td.CPUAccessFlags=D3D11_CPU_ACCESS_READ;td.MiscFlags=0;
            check_hresult(c->device->CreateTexture2D(&td,nullptr,c->staging.put()));
        }
        c->context->CopyResource(c->staging.get(),texture.get());
        D3D11_MAPPED_SUBRESOURCE map{};
        check_hresult(c->context->Map(c->staging.get(),0,D3D11_MAP_READ,0,&map));
        // JPEG remains compatible with the P4 hardware decoder. Convert BGRA
        // to the existing BGR24 encoder input; this is not GPU zero-copy.
        for(int y=0;y<height;++y){
            const auto* src=static_cast<const unsigned char*>(map.pData)+size_t(y)*map.RowPitch;
            auto* out=dest+ptrdiff_t(y)*stride;
            for(int x=0;x<width;++x){out[3*x]=src[4*x];out[3*x+1]=src[4*x+1];out[3*x+2]=src[4*x+2];}
        }
        c->context->Unmap(c->staging.get(),0);
        frame.Close();
        return 1;
    } catch(...) {return -5;}
}
extern "C" __declspec(dllexport) void __stdcall PortallCaptureClose(void* handle) {
    delete static_cast<Capture*>(handle);
}
