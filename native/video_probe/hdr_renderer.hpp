#pragma once
#include "probe_core.hpp"
#include "hdr_preview.hpp"
#include "hdr_shader.hpp"
#include <d3dcompiler.h>

namespace probe::hdr {
struct InputColor {
    AVColorTransferCharacteristic transfer;
    AVColorRange range;
    AVChromaLocation chroma;
    unsigned rotation=0;
};
inline InputColor stream_color(const AVCodecParameters& p) {
    require(hdr_preview_compatible(p),"HDR_COLOR_METADATA_UNSUPPORTED");
    return {p.color_trc,p.color_range,p.chroma_location};
}
struct FrameInfo {
    UINT texture_width,texture_height,slice;
    ShaderParams sampling;
};
inline FrameInfo inspect_frame(const AVFrame& f,const InputColor& input,ID3D11Device* device) {
    require(f.format==AV_PIX_FMT_D3D11&&f.data[0],"HDR_HARDWARE_FRAME_REQUIRED");
    require(f.color_trc==AVCOL_TRC_UNSPECIFIED||f.color_trc==input.transfer,"HDR_TRANSFER_CHANGED");
    require(f.colorspace==AVCOL_SPC_UNSPECIFIED||f.colorspace==AVCOL_SPC_BT2020_NCL,"HDR_MATRIX_CHANGED");
    require(f.color_primaries==AVCOL_PRI_UNSPECIFIED||f.color_primaries==AVCOL_PRI_BT2020,"HDR_PRIMARIES_CHANGED");
    require(frame_rotation_matches(f,input.rotation,true),"HDR_ROTATION_CHANGED");
    require(!f.crop_top&&!f.crop_bottom&&!f.crop_left&&!f.crop_right,"HDR_CROP_UNSUPPORTED");
    require(f.width>0&&f.height>0&&f.width%2==0&&f.height%2==0,"HDR_VISIBLE_DIMENSIONS");
    require(input.range==AVCOL_RANGE_UNSPECIFIED||f.color_range==AVCOL_RANGE_UNSPECIFIED
        ||f.color_range==input.range,"HDR_RANGE_CONFLICT");
    const auto range=f.color_range==AVCOL_RANGE_UNSPECIFIED?input.range:f.color_range;
    require(range==AVCOL_RANGE_UNSPECIFIED||range==AVCOL_RANGE_MPEG||range==AVCOL_RANGE_JPEG,"HDR_RANGE_UNSUPPORTED");
    require(input.chroma==AVCHROMA_LOC_UNSPECIFIED||f.chroma_location==AVCHROMA_LOC_UNSPECIFIED
        ||f.chroma_location==input.chroma,"HDR_CHROMA_CONFLICT");
    const auto chroma=f.chroma_location==AVCHROMA_LOC_UNSPECIFIED?input.chroma:f.chroma_location;
    // HEVC default left siting when unspecified; other sitings are not silently guessed.
    require(chroma==AVCHROMA_LOC_UNSPECIFIED||chroma==AVCHROMA_LOC_LEFT
        ||chroma==AVCHROMA_LOC_TOPLEFT||chroma==AVCHROMA_LOC_CENTER,"HDR_CHROMA_UNSUPPORTED");
    auto* texture=reinterpret_cast<ID3D11Texture2D*>(f.data[0]);
    const auto slice=reinterpret_cast<uintptr_t>(f.data[1]);
    ComPtr<ID3D11Device> owner;texture->GetDevice(&owner);
    require(owner.Get()==device,"HDR_TEXTURE_DEVICE_MISMATCH");
    D3D11_TEXTURE2D_DESC d{};texture->GetDesc(&d);
    require(d.Format==DXGI_FORMAT_P010&&d.MipLevels==1&&d.SampleDesc.Count==1,"HDR_P010_REQUIRED");
    require(d.Width%2==0&&d.Height%2==0&&slice<d.ArraySize&&static_cast<unsigned>(f.width)<=d.Width
        &&static_cast<unsigned>(f.height)<=d.Height,"HDR_TEXTURE_BOUNDS");
    auto p=sampling(f.width,f.height,d.Width,d.Height,chroma!=AVCHROMA_LOC_CENTER,chroma==AVCHROMA_LOC_TOPLEFT);
    p.transfer=static_cast<std::uint32_t>(input.transfer==AVCOL_TRC_SMPTE2084?Transfer::pq:Transfer::hlg);
    p.full_range=range==AVCOL_RANGE_JPEG?1u:0u;
    p.rotation=input.rotation;
    return {d.Width,d.Height,static_cast<UINT>(slice),p};
}
inline ComPtr<ID3DBlob> compile_shader(const char* entry,const char* target) {
    ComPtr<ID3DBlob> code,errors;
    const auto result=D3DCompile(shader_source,sizeof(shader_source)-1,"hdr_preview",nullptr,nullptr,
        entry,target,D3DCOMPILE_ENABLE_STRICTNESS,0,&code,&errors);
    hr(result,"HDR_SHADER_COMPILE_FAILED");return code;
}
// Single source only. One reusable GPU-local P010 copy and one full-screen
// shader pass; decoder surfaces cannot be assumed SRV-bindable.
class Renderer {
    AVD3D11VADeviceContext* gpu_;
    InputColor input_;
    UINT width_,height_,output_width_,output_height_;
    ComPtr<IDXGISwapChain1> swap_;
    ComPtr<ID3D11RenderTargetView> output_;
    ComPtr<ID3D11VertexShader> vs_;
    ComPtr<ID3D11PixelShader> ps_;
    ComPtr<ID3D11SamplerState> sampler_;
    ComPtr<ID3D11RasterizerState> raster_;
    ComPtr<ID3D11Buffer> constants_;
    ComPtr<ID3D11Texture2D> scratch_;
    ComPtr<ID3D11ShaderResourceView> y_,uv_;
    UINT storage_width_=0,storage_height_=0;
public:
    Renderer(AVD3D11VADeviceContext* gpu,HWND hwnd,UINT width,UINT height,
             InputColor input,const FrameInfo& first):gpu_(gpu),input_(input),width_(width),height_(height){
        const auto extent=display_extent(width_,height_,input_.rotation);
        output_width_=extent.width;output_height_=extent.height;
        ContextLock lock(gpu_);
        auto* device=gpu_->device;
        const auto vs=compile_shader("VS","vs_5_0"),ps=compile_shader("PS","ps_5_0");
        hr(device->CreateVertexShader(vs->GetBufferPointer(),vs->GetBufferSize(),nullptr,&vs_),"HDR_VERTEX_SHADER");
        hr(device->CreatePixelShader(ps->GetBufferPointer(),ps->GetBufferSize(),nullptr,&ps_),"HDR_PIXEL_SHADER");
        D3D11_SAMPLER_DESC sd{};sd.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        sd.ComparisonFunc=D3D11_COMPARISON_NEVER;sd.MaxAnisotropy=1;sd.MaxLOD=D3D11_FLOAT32_MAX;
        hr(device->CreateSamplerState(&sd,&sampler_),"HDR_SAMPLER");
        D3D11_RASTERIZER_DESC rd{};rd.FillMode=D3D11_FILL_SOLID;rd.CullMode=D3D11_CULL_NONE;rd.DepthClipEnable=TRUE;
        hr(device->CreateRasterizerState(&rd,&raster_),"HDR_RASTERIZER");
        D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(ShaderParams);bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        hr(device->CreateBuffer(&bd,nullptr,&constants_),"HDR_CONSTANTS");
        D3D11_TEXTURE2D_DESC td{};td.Width=storage_width_=first.texture_width;td.Height=storage_height_=first.texture_height;
        td.ArraySize=td.MipLevels=1;td.Format=DXGI_FORMAT_P010;td.SampleDesc.Count=1;
        td.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        hr(device->CreateTexture2D(&td,nullptr,&scratch_),"HDR_P010_COPY_TEXTURE");
        D3D11_SHADER_RESOURCE_VIEW_DESC srv{};srv.ViewDimension=D3D11_SRV_DIMENSION_TEXTURE2D;
        srv.Texture2D.MipLevels=1;srv.Format=DXGI_FORMAT_R16_UNORM;
        hr(device->CreateShaderResourceView(scratch_.Get(),&srv,&y_),"HDR_P010_Y_SRV");
        srv.Format=DXGI_FORMAT_R16G16_UNORM;
        hr(device->CreateShaderResourceView(scratch_.Get(),&srv,&uv_),"HDR_P010_UV_SRV");
        ComPtr<IDXGIDevice> dxgi;ComPtr<IDXGIAdapter> adapter;ComPtr<IDXGIFactory2> factory;
        hr(device->QueryInterface(IID_PPV_ARGS(&dxgi)),"HDR_DXGI_DEVICE");
        hr(dxgi->GetAdapter(&adapter),"HDR_DXGI_ADAPTER");hr(adapter->GetParent(IID_PPV_ARGS(&factory)),"HDR_DXGI_FACTORY");
        DXGI_SWAP_CHAIN_DESC1 desc{};desc.Width=output_width_;desc.Height=output_height_;desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count=1;desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;desc.BufferCount=2;
        desc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;desc.Scaling=DXGI_SCALING_STRETCH;desc.AlphaMode=DXGI_ALPHA_MODE_IGNORE;
        hr(factory->CreateSwapChainForHwnd(device,hwnd,&desc,nullptr,nullptr,&swap_),"HDR_SWAP_CHAIN");
        hr(factory->MakeWindowAssociation(hwnd,DXGI_MWA_NO_ALT_ENTER),"HDR_WINDOW_ASSOCIATION");
        ComPtr<ID3D11Texture2D> back;hr(swap_->GetBuffer(0,IID_PPV_ARGS(&back)),"HDR_BACK_BUFFER");
        hr(device->CreateRenderTargetView(back.Get(),nullptr,&output_),"HDR_OUTPUT_VIEW");
    }
    void draw(const AVFrame& frame) {
        ContextLock lock(gpu_);
        const auto info=inspect_frame(frame,input_,gpu_->device);
        require(info.texture_width==storage_width_&&info.texture_height==storage_height_
            &&frame.width==static_cast<int>(width_)&&frame.height==static_cast<int>(height_),"HDR_TEXTURE_CHANGED");
        auto* ctx=gpu_->device_context;
        ID3D11ShaderResourceView* empty[2]{};
        ctx->PSSetShaderResources(0,2,empty);
        ctx->CopySubresourceRegion(scratch_.Get(),0,0,0,0,
            reinterpret_cast<ID3D11Texture2D*>(frame.data[0]),info.slice,nullptr);
        ctx->UpdateSubresource(constants_.Get(),0,nullptr,&info.sampling,0,0);
        D3D11_VIEWPORT vp{};vp.Width=static_cast<float>(output_width_);vp.Height=static_cast<float>(output_height_);vp.MaxDepth=1;
        ctx->RSSetViewports(1,&vp);ctx->RSSetState(raster_.Get());
        ctx->IASetInputLayout(nullptr);ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->VSSetShader(vs_.Get(),nullptr,0);ctx->PSSetShader(ps_.Get(),nullptr,0);
        ctx->PSSetSamplers(0,1,sampler_.GetAddressOf());ctx->PSSetConstantBuffers(0,1,constants_.GetAddressOf());
        ID3D11ShaderResourceView* views[2]{y_.Get(),uv_.Get()};ctx->PSSetShaderResources(0,2,views);
        ctx->OMSetBlendState(nullptr,nullptr,0xffffffff);ctx->OMSetDepthStencilState(nullptr,0);
        ctx->OMSetRenderTargets(1,output_.GetAddressOf(),nullptr);ctx->Draw(3,0);
        ctx->PSSetShaderResources(0,2,empty);ctx->OMSetRenderTargets(0,nullptr,nullptr);
    }
    void present(bool paced) {
        const auto result=swap_->Present(paced?1:0,0);
        require(result==S_OK||FAILED(result),"HDR_PRESENT_NOT_ACCEPTED");hr(result,"HDR_PRESENT_FAILED");
    }
};
}
