#pragma once
namespace probe::hdr {
// Compiled with vs_5_0/ps_5_0. No CPU readback in the intended render path.
// Separate plane views use R16_UNORM / R16G16_UNORM over P010 storage.
inline constexpr char shader_source[] = R"hlsl(
cbuffer Params : register(b0) {
    uint transfer;
    uint full_range;
    uint rotation;
    float reserved;
    float2 luma_scale;
    float2 chroma_scale;
    float2 chroma_offset;
    float2 luma_offset;
    float2 luma_min;
    float2 luma_max;
    float2 chroma_min;
    float2 chroma_max;
};
Texture2D<float> YPlane : register(t0);
Texture2D<float2> UVPlane : register(t1);
SamplerState LinearClamp : register(s0);
struct Vertex { float4 pos : SV_Position; float2 uv : TEXCOORD0; };
Vertex VS(uint id : SV_VertexID) {
    Vertex v;
    v.uv=float2((id<<1)&2,id&2);
    v.pos=float4(v.uv*float2(2,-2)+float2(-1,1),0,1);
    return v;
}
float hlg_scene(float x) {
    x=saturate(x);
    return x<=.5 ? x*x/3 : (exp((x-.55991073)/.17883277)+.28466892)/12;
}
float pq_nits(float x) {
    float p=pow(saturate(x),32.0/2523.0);
    return 10000*pow(max(p-3424.0/4096.0,0)/(2413.0/128.0-2392.0/128.0*p),16384.0/2610.0);
}
float3 display_nits(float3 signal) {
    if(transfer==1) return float3(pq_nits(signal.r),pq_nits(signal.g),pq_nits(signal.b));
    float3 x=float3(hlg_scene(signal.r),hlg_scene(signal.g),hlg_scene(signal.b));
    return 1000*pow(max(dot(x,float3(.2627,.6780,.0593)),0),.2)*x;
}
float shoulder(float nits) {
    return nits<=203 ? .75*max(nits,0)/203 : 1-.25*exp(-(nits-203)/300);
}
float srgb(float v) {
    v=saturate(v);
    return v<=.0031308 ? 12.92*v : 1.055*pow(v,1.0/2.4)-.055;
}
float4 PS(Vertex v) : SV_Target {
    float2 source_uv=v.uv;
    if(rotation==1)source_uv=float2(1-v.uv.y,v.uv.x);
    else if(rotation==2)source_uv=1-v.uv;
    else if(rotation==3)source_uv=float2(v.uv.y,1-v.uv.x);
    float code_scale=reserved>0 ? reserved : 65535.0/64.0;
    float y_code=YPlane.Sample(LinearClamp,clamp(source_uv*luma_scale+luma_offset,luma_min,luma_max))*code_scale;
    float2 uv_code=UVPlane.Sample(LinearClamp,clamp(source_uv*chroma_scale+chroma_offset,chroma_min,chroma_max))*code_scale;
    if(transfer==2) {
        float scale=reserved>0 ? 1 : 4;
        float y=full_range ? y_code/(255*scale+(scale-1)) : (y_code-16*scale)/(219*scale);
        float2 uv=(uv_code-128*scale)/(full_range ? 255*scale+(scale-1) : 224*scale);
        return float4(saturate(float3(y+1.5748*uv.y,y-.187324*uv.x-.468124*uv.y,y+1.8556*uv.x)),1);
    }
    float y=full_range ? y_code/1023 : (y_code-64)/876;
    float2 uv=(uv_code-512)/(full_range ? 1023 : 896);
    float3 nits=display_nits(float3(y+1.4746*uv.y,y-.1645531268*uv.x-.5713531268*uv.y,y+1.8814*uv.x));
    float l=dot(nits,float3(.2627,.6780,.0593));
    float3 x=l>0 ? nits*(shoulder(l)/l) : float3(0,0,0);
    float3 rgb=float3(dot(x,float3(1.660491,-.587641,-.072850)),
                      dot(x,float3(-.124550,1.132900,-.008350)),
                      dot(x,float3(-.018151,-.100579,1.118730)));
    return float4(srgb(rgb.r),srgb(rgb.g),srgb(rgb.b),1);
}
)hlsl";
}
