#include "hdr_preview.hpp"
#include "hdr_shader.hpp"
#include "display_rotation.hpp"
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cmath>
#include <iostream>
#include <stdexcept>
using Microsoft::WRL::ComPtr;
using namespace probe::hdr;
void ok(HRESULT hr,const char* op){if(FAILED(hr))throw std::runtime_error(op);}
ComPtr<ID3DBlob> compile(const char* entry,const char* target){
    ComPtr<ID3DBlob> code,errors;
    const auto hr=D3DCompile(shader_source,sizeof(shader_source)-1,"hdr_preview",nullptr,nullptr,
        entry,target,D3DCOMPILE_ENABLE_STRICTNESS,0,&code,&errors);
    if(FAILED(hr)&&errors)std::cerr<<static_cast<const char*>(errors->GetBufferPointer());
    ok(hr,"shader compilation");return code;
}
int main(){
    ComPtr<ID3D11Device> device;ComPtr<ID3D11DeviceContext> ctx;
    const D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;
    ok(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_WARP,nullptr,0,&level,1,D3D11_SDK_VERSION,
                         &device,nullptr,&ctx),"WARP");
    const auto vc=compile("VS","vs_5_0"),pc=compile("PS","ps_5_0");
    ComPtr<ID3D11VertexShader> vs;ComPtr<ID3D11PixelShader> ps;
    ok(device->CreateVertexShader(vc->GetBufferPointer(),vc->GetBufferSize(),nullptr,&vs),"VS");
    ok(device->CreatePixelShader(pc->GetBufferPointer(),pc->GetBufferSize(),nullptr,&ps),"PS");
    D3D11_SAMPLER_DESC sd{};sd.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    sd.AddressU=sd.AddressV=sd.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
    sd.ComparisonFunc=D3D11_COMPARISON_NEVER;sd.MaxAnisotropy=1;sd.MaxLOD=D3D11_FLOAT32_MAX;
    ComPtr<ID3D11SamplerState> sampler;ok(device->CreateSamplerState(&sd,&sampler),"sampler");
    D3D11_RASTERIZER_DESC rd{};rd.FillMode=D3D11_FILL_SOLID;rd.CullMode=D3D11_CULL_NONE;rd.DepthClipEnable=TRUE;
    ComPtr<ID3D11RasterizerState> raster;ok(device->CreateRasterizerState(&rd,&raster),"raster");
    D3D11_BUFFER_DESC bd{};bd.ByteWidth=sizeof(ShaderParams);bd.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
    ComPtr<ID3D11Buffer> constants;ok(device->CreateBuffer(&bd,nullptr,&constants),"constants");
    D3D11_TEXTURE2D_DESC td{};td.Width=td.Height=td.ArraySize=td.MipLevels=1;td.SampleDesc.Count=1;
    td.Format=DXGI_FORMAT_R32G32B32A32_FLOAT;td.BindFlags=D3D11_BIND_RENDER_TARGET;
    ComPtr<ID3D11Texture2D> output,staging;ComPtr<ID3D11RenderTargetView> rtv;
    ok(device->CreateTexture2D(&td,nullptr,&output),"output");
    ok(device->CreateRenderTargetView(output.Get(),nullptr,&rtv),"RTV");
    td.Usage=D3D11_USAGE_STAGING;td.BindFlags=0;td.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    ok(device->CreateTexture2D(&td,nullptr,&staging),"staging");
    auto plane=[&](DXGI_FORMAT format,const void* data,UINT bytes,UINT width=1,UINT height=1){
        D3D11_TEXTURE2D_DESC desc{};desc.Width=width;desc.Height=height;desc.ArraySize=desc.MipLevels=1;
        desc.Format=format;desc.SampleDesc.Count=1;desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA init{};init.pSysMem=data;init.SysMemPitch=bytes;
        ComPtr<ID3D11Texture2D> texture;ComPtr<ID3D11ShaderResourceView> srv;
        ok(device->CreateTexture2D(&desc,&init,&texture),"plane");
        ok(device->CreateShaderResourceView(texture.Get(),nullptr,&srv),"SRV");return srv;
    };
    D3D11_VIEWPORT vp{};vp.Width=vp.Height=1;vp.MaxDepth=1;
    ctx->RSSetViewports(1,&vp);ctx->RSSetState(raster.Get());
    ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ctx->VSSetShader(vs.Get(),nullptr,0);ctx->PSSetShader(ps.Get(),nullptr,0);
    ctx->PSSetSamplers(0,1,sampler.GetAddressOf());ctx->PSSetConstantBuffers(0,1,constants.GetAddressOf());
    for(auto transfer:{Transfer::hlg,Transfer::pq})for(bool full:{false,true}){
        for(int y:{0,64,256,512,768,940,1023})for(int u:{64,512,960})for(int v:{64,512,960}){
            const auto yy=static_cast<std::uint16_t>(y<<6);
            const std::uint16_t uv[2]{static_cast<std::uint16_t>(u<<6),static_cast<std::uint16_t>(v<<6)};
            const auto ys=plane(DXGI_FORMAT_R16_UNORM,&yy,sizeof(yy));
            const auto cs=plane(DXGI_FORMAT_R16G16_UNORM,uv,sizeof(uv));
            ID3D11ShaderResourceView* inputs[2]{ys.Get(),cs.Get()};
            ShaderParams params;params.transfer=static_cast<std::uint32_t>(transfer);params.full_range=full?1u:0u;
            ctx->UpdateSubresource(constants.Get(),0,nullptr,&params,0,0);
            ctx->PSSetShaderResources(0,2,inputs);ctx->OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
            ctx->Draw(3,0);
            ID3D11ShaderResourceView* empty[2]{};ctx->PSSetShaderResources(0,2,empty);
            ctx->OMSetRenderTargets(0,nullptr,nullptr);ctx->CopyResource(staging.Get(),output.Get());
            D3D11_MAPPED_SUBRESOURCE mapped{};ok(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"map");
            const auto* p=static_cast<const float*>(mapped.pData);
            const auto ref=preview(y,u,v,transfer,full);
            const bool match=std::isfinite(p[0])&&std::isfinite(p[1])&&std::isfinite(p[2])&&
                std::abs(p[0]-ref.r)<.002&&std::abs(p[1]-ref.g)<.002&&std::abs(p[2]-ref.b)<.002&&p[3]==1;
            ctx->Unmap(staging.Get(),0);
            if(!match)throw std::runtime_error("CPU/HLSL preview mismatch");
        }
    }
    // The visible 2x2 area is neutral; padding is deliberately colored.
    // Force sample coordinates outside the crop and ensure the shader clamps
    // to the last visible luma/chroma texel, not the adjacent padding.
    std::uint16_t padded_y[16],padded_uv[8];
    for(unsigned i=0;i<16;++i)padded_y[i]=static_cast<std::uint16_t>((i/4<2&&i%4<2?512:940)<<6);
    for(unsigned i=0;i<8;++i)padded_uv[i]=static_cast<std::uint16_t>((i<2?512:960)<<6);
    const auto pys=plane(DXGI_FORMAT_R16_UNORM,padded_y,8,4,4);
    const auto pcs=plane(DXGI_FORMAT_R16G16_UNORM,padded_uv,8,2,2);
    auto padded=sampling(2,2,4,4,true,true);
    padded.luma_offset[0]=padded.luma_offset[1]=1;
    padded.chroma_offset[0]=padded.chroma_offset[1]=1;
    ctx->UpdateSubresource(constants.Get(),0,nullptr,&padded,0,0);
    ID3D11ShaderResourceView* padded_inputs[2]{pys.Get(),pcs.Get()};
    ctx->PSSetShaderResources(0,2,padded_inputs);ctx->OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);ctx->Draw(3,0);
    ID3D11ShaderResourceView* empty[2]{};ctx->PSSetShaderResources(0,2,empty);ctx->OMSetRenderTargets(0,nullptr,nullptr);
    ctx->CopyResource(staging.Get(),output.Get());
    D3D11_MAPPED_SUBRESOURCE mapped{};ok(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"map padded");
    const auto* sample=static_cast<const float*>(mapped.pData);
    const auto expected=preview(512,512,512,Transfer::hlg,false);
    const bool correct=std::abs(sample[0]-expected.r)<.002&&std::abs(sample[1]-expected.g)<.002&&std::abs(sample[2]-expected.b)<.002;
    ctx->Unmap(staging.Get(),0);if(!correct)throw std::runtime_error("padded shader sampling");
    // Nonuniform 2x2 samples exercise actual HLSL rotation directions.
    D3D11_TEXTURE2D_DESC rotated_desc{};rotated_desc.Width=rotated_desc.Height=2;
    rotated_desc.ArraySize=rotated_desc.MipLevels=1;rotated_desc.SampleDesc.Count=1;
    rotated_desc.Format=DXGI_FORMAT_R32G32B32A32_FLOAT;rotated_desc.BindFlags=D3D11_BIND_RENDER_TARGET;
    ComPtr<ID3D11Texture2D> rotated_output,rotated_staging;ComPtr<ID3D11RenderTargetView> rotated_rtv;
    ok(device->CreateTexture2D(&rotated_desc,nullptr,&rotated_output),"rotated output");
    ok(device->CreateRenderTargetView(rotated_output.Get(),nullptr,&rotated_rtv),"rotated RTV");
    rotated_desc.Usage=D3D11_USAGE_STAGING;rotated_desc.BindFlags=0;rotated_desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    ok(device->CreateTexture2D(&rotated_desc,nullptr,&rotated_staging),"rotated staging");
    const std::uint16_t yy2[4]{128u<<6,384u<<6,640u<<6,896u<<6},uv2[2]{512u<<6,512u<<6};
    const auto y2=plane(DXGI_FORMAT_R16_UNORM,yy2,4,2,2),c2=plane(DXGI_FORMAT_R16G16_UNORM,uv2,4);
    vp.Width=vp.Height=2;ctx->RSSetViewports(1,&vp);
    for(unsigned rotation=0;rotation<4;++rotation){
        auto params=sampling(2,2,2,2,false,false);params.rotation=rotation;
        ctx->UpdateSubresource(constants.Get(),0,nullptr,&params,0,0);
        ID3D11ShaderResourceView* inputs[2]{y2.Get(),c2.Get()};
        ctx->PSSetShaderResources(0,2,inputs);ctx->OMSetRenderTargets(1,rotated_rtv.GetAddressOf(),nullptr);ctx->Draw(3,0);
        ctx->PSSetShaderResources(0,2,empty);ctx->OMSetRenderTargets(0,nullptr,nullptr);
        ctx->CopyResource(rotated_staging.Get(),rotated_output.Get());
        ok(ctx->Map(rotated_staging.Get(),0,D3D11_MAP_READ,0,&mapped),"map rotated");
        bool matches=true;
        for(unsigned row=0;row<2;++row){
            const auto* pixels=reinterpret_cast<const float*>(static_cast<const char*>(mapped.pData)+row*mapped.RowPitch);
            for(unsigned col=0;col<2;++col){
                const auto uv=probe::display_sample((col+.5)/2,(row+.5)/2,rotation);
                const auto index=static_cast<unsigned>(uv[1]*2)*2+static_cast<unsigned>(uv[0]*2);
                const auto expected_rgb=preview(p010_code(yy2[index]),512,512,Transfer::hlg,false);
                matches=matches&&std::abs(pixels[col*4]-expected_rgb.r)<.002;
            }
        }
        ctx->Unmap(rotated_staging.Get(),0);if(!matches)throw std::runtime_error("rotated shader sampling");
    }
    std::cout<<"HDR WARP synthetic-plane shader parity PASS\n";
}
