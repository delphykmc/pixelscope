#pragma once
#include "probe_core.hpp"
#include "nstream_timing.hpp"
#include <array>

// One to four input surfaces, one native-width GPU-side composition and one Present.
// No CPU texture readback, no shared cross-device handles, no app frame queue.
class NRenderer {
    AVD3D11VADeviceContext* gpu_;
    ComPtr<ID3D11VideoDevice> video_;
    ComPtr<ID3D11VideoContext> vc_;
    ComPtr<IDXGISwapChain1> swap_;
    ComPtr<ID3D11VideoProcessorEnumerator> enumerator_;
    ComPtr<ID3D11VideoProcessor> processor_;
    ComPtr<ID3D11VideoProcessorOutputView> output_;
    UINT width_, height_, count_;
    unsigned rotation_=0;
    bool allow_rotation_=false;
    std::array<DXGI_FORMAT,4> formats_{};
public:
    UINT vendor = 0, adapter = 0, output_width = 0, output_height = 0;
    UINT max_input_streams = 0, max_stream_states = 0;
    NRenderer(AVD3D11VADeviceContext* gpu, HWND hwnd, UINT width, UINT height,
                 double fps, unsigned count, bool preview, UINT& reported_vendor, UINT& reported_adapter,
                 UINT& reported_streams, UINT& reported_states,unsigned rotation=0,bool allow_rotation=false) :
                 gpu_(gpu), width_(width), height_(height), count_(count),rotation_(rotation),allow_rotation_(allow_rotation) {
        require(!rotation_||(allow_rotation_&&count==1),"NSTREAM_ROTATION_UNSUPPORTED");
        const auto extent=probe::display_extent(width,height,rotation_);
        const auto grid=allow_rotation_&&count==1?probe::Grid{1,1,extent.width,extent.height}:
            probe::grid(count,width,height,preview);
        output_width=grid.width; output_height=grid.height;
        require(output_height > 0, "invalid output dimensions");
        ContextLock lock(gpu);
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&video_)), "nstream video device");
        hr(gpu->device_context->QueryInterface(IID_PPV_ARGS(&vc_)), "nstream video context");
        ComPtr<IDXGIDevice> dxgi;
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&dxgi)), "nstream DXGI device");
        ComPtr<IDXGIAdapter> a;
        hr(dxgi->GetAdapter(&a), "nstream DXGI adapter");
        DXGI_ADAPTER_DESC info{};
        hr(a->GetDesc(&info), "nstream adapter info");
        reported_vendor = vendor = info.VendorId; reported_adapter = adapter = info.DeviceId;
        ComPtr<IDXGIFactory2> factory;
        hr(a->GetParent(IID_PPV_ARGS(&factory)), "nstream DXGI factory");
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC content{};
        content.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        content.InputWidth = width; content.InputHeight = height;
        content.OutputWidth = output_width; content.OutputHeight = output_height;
        content.InputFrameRate = content.OutputFrameRate =
            (allow_rotation_&&std::abs(fps-30)>.001&&std::abs(fps-30000.0/1001)>.001)
            ? DXGI_RATIONAL{static_cast<UINT>(std::round(fps*1000)),1000}
            : fps < 29.99 ? DXGI_RATIONAL{30000,1001} : DXGI_RATIONAL{30,1};
        content.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        hr(video_->CreateVideoProcessorEnumerator(&content, &enumerator_), "nstream processor enumerator");
        D3D11_VIDEO_PROCESSOR_CAPS caps{};
        hr(enumerator_->GetVideoProcessorCaps(&caps), "nstream processor caps");
        reported_streams = max_input_streams = caps.MaxInputStreams; reported_states = max_stream_states = caps.MaxStreamStates;
        if(rotation_)require(caps.FeatureCaps&D3D11_VIDEO_PROCESSOR_FEATURE_CAPS_ROTATION,"GPU_ROTATION_UNSUPPORTED");
        require(max_input_streams >= count && max_stream_states >= count, "GPU_VIDEO_PROCESSOR_N_STREAMS_UNSUPPORTED");
        UINT output_caps = 0;
        hr(enumerator_->CheckVideoProcessorFormat(DXGI_FORMAT_B8G8R8A8_UNORM, &output_caps), "nstream output format check");
        require(output_caps & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT, "nstream BGRA output unsupported");
        hr(video_->CreateVideoProcessor(enumerator_.Get(), 0, &processor_), "nstream video processor");
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = output_width; desc.Height = output_height;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = 2;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;
        desc.Scaling = DXGI_SCALING_STRETCH;
        desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        hr(factory->CreateSwapChainForHwnd(gpu->device, hwnd, &desc, nullptr, nullptr, &swap_), "nstream swap chain");
        hr(factory->MakeWindowAssociation(hwnd, DXGI_MWA_NO_ALT_ENTER), "nstream window association");
        ComPtr<ID3D11Texture2D> back;
        hr(swap_->GetBuffer(0, IID_PPV_ARGS(&back)), "nstream back buffer");
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        hr(video_->CreateVideoProcessorOutputView(back.Get(), enumerator_.Get(), &out, &output_), "nstream output view");
        RECT src{0,0,static_cast<LONG>(width),static_cast<LONG>(height)};
        RECT target{0,0,static_cast<LONG>(output_width),static_cast<LONG>(output_height)};
        vc_->VideoProcessorSetOutputTargetRect(processor_.Get(), TRUE, &target);
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
        color.RGB_Range = 0; color.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
        vc_->VideoProcessorSetOutputColorSpace(processor_.Get(), &color);
        D3D11_VIDEO_COLOR black{};black.RGBA.A=1.0f;
        vc_->VideoProcessorSetOutputBackgroundColor(processor_.Get(), FALSE, &black);
        for (UINT i=0;i<count_;++i) {
            const UINT x=i%grid.columns,y=i/grid.columns;
            RECT dest{static_cast<LONG>(x*output_width/grid.columns),static_cast<LONG>(y*output_height/grid.rows),static_cast<LONG>((x+1)*output_width/grid.columns),static_cast<LONG>((y+1)*output_height/grid.rows)};
            vc_->VideoProcessorSetStreamFrameFormat(processor_.Get(), i, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
            vc_->VideoProcessorSetStreamSourceRect(processor_.Get(), i, TRUE, &src);
            vc_->VideoProcessorSetStreamDestRect(processor_.Get(), i, TRUE, &dest);
            vc_->VideoProcessorSetStreamAutoProcessingMode(processor_.Get(), i, FALSE);
            if(rotation_)vc_->VideoProcessorSetStreamRotation(processor_.Get(),i,TRUE,
                static_cast<D3D11_VIDEO_PROCESSOR_ROTATION>((4-rotation_)%4));
        }
    }
    void draw(const std::vector<AVFrame*>& frames, UINT ordinal) {
        ContextLock lock(gpu_);
        require(frames.size()==count_, "NSTREAM_FRAME_COUNT");
        std::array<ComPtr<ID3D11VideoProcessorInputView>,4> views;
        D3D11_VIDEO_PROCESSOR_STREAM streams[4]{};
        for (UINT i=0;i<count_;++i) {
            auto* f=frames[i];
            require(f->width == static_cast<int>(width_) && f->height == static_cast<int>(height_), "nstream dimensions changed");
            require(f->color_trc != AVCOL_TRC_SMPTE2084 && f->color_trc != AVCOL_TRC_ARIB_STD_B67, "nstream HDR unsupported");
            require(f->colorspace == AVCOL_SPC_BT709 || f->colorspace == AVCOL_SPC_UNSPECIFIED, "nstream SDR matrix unsupported");
            require(f->color_primaries == AVCOL_PRI_BT709 || f->color_primaries == AVCOL_PRI_UNSPECIFIED, "nstream SDR primaries unsupported");
            require(frame_rotation_matches(*f,rotation_,allow_rotation_), "nstream display matrix unsupported");
            auto* texture = reinterpret_cast<ID3D11Texture2D*>(f->data[0]);
            const auto slice = reinterpret_cast<uintptr_t>(f->data[1]);
            require(texture != nullptr, "nstream missing decoder texture");
            ComPtr<ID3D11Device> owner;
            texture->GetDevice(&owner);
            require(owner.Get() == gpu_->device, "nstream texture device mismatch");
            D3D11_TEXTURE2D_DESC tex{};
            texture->GetDesc(&tex);
            require(slice < tex.ArraySize, "nstream invalid decoder slice");
            require(tex.Format == DXGI_FORMAT_NV12 || tex.Format == DXGI_FORMAT_P010, "nstream unsupported surface format");
            if (formats_[i] == DXGI_FORMAT_UNKNOWN) {
                UINT flags=0;
                hr(enumerator_->CheckVideoProcessorFormat(tex.Format, &flags), "nstream input format check");
                require(flags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT, "nstream processor input unsupported");
                formats_[i] = tex.Format;
            }
            require(formats_[i] == tex.Format, "nstream surface format changed");
            D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
            color.YCbCr_Matrix = 1;
            color.Nominal_Range = f->color_range == AVCOL_RANGE_JPEG
                ? D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255 : D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
            vc_->VideoProcessorSetStreamColorSpace(processor_.Get(), i, &color);
            D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC view{};
            view.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
            view.Texture2D.ArraySlice = static_cast<UINT>(slice);
            hr(video_->CreateVideoProcessorInputView(texture, enumerator_.Get(), &view, &views[i]), "nstream input view");
            streams[i].Enable = TRUE;
            streams[i].InputFrameOrField = ordinal;
            streams[i].pInputSurface = views[i].Get();
        }
        hr(vc_->VideoProcessorBlt(processor_.Get(), output_.Get(), ordinal, count_, streams), "nstream processor blit");
    }
    void present(bool paced) {
        HRESULT result=swap_->Present(paced ? 1 : 0,0);
        require(result == S_OK || FAILED(result), "nstream present not accepted");
        hr(result,"nstream present");
    }
};
