#include "mp4_sample_table.hpp"
#include <chrono>
#include <iostream>
#include <iomanip>

static int run(const std::filesystem::path& path){
    using namespace probe::mp4;
    const auto started=std::chrono::steady_clock::now();
    try{
        const auto map=read_map(path);
        const auto ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-started).count();
        std::cout<<std::fixed<<std::setprecision(3)
                 <<"{\"table_candidate\":true,\"reason\":null,\"table_ms\":"<<ms
                 <<",\"metadata_bytes\":"<<map.metadata_bytes<<",\"file_size\":"<<map.file_size
                 <<",\"codec\":\""<<map.codec<<"\",\"timescale\":"<<map.timescale
                 <<",\"duration_ts\":"<<map.duration<<",\"samples\":[";
        for(size_t i=0;i<map.samples.size();++i){
            const auto& s=map.samples[i];
            if(i)std::cout<<',';
            std::cout<<"{\"pts\":"<<s.pts<<",\"dts\":"<<s.dts<<",\"decode_delta\":"<<s.decode_delta
                     <<",\"pos\":"<<s.offset<<",\"size\":"<<s.size<<",\"key\":"<<(s.key?"true":"false")
                     <<",\"discard\":"<<(s.discard?"true":"false")<<"}";
        }
        std::cout<<"],\"presentation\":[";
        for(size_t i=0;i<map.presentation.size();++i){
            const auto& p=map.presentation[i];
            if(i)std::cout<<',';
            std::cout<<"{\"sample\":"<<p.sample<<",\"key_candidate\":"<<p.key_candidate<<"}";
        }
        std::cout<<"]}\n";
        return 0;
    }catch(const std::runtime_error& e){
        // Parser messages are fixed codes; do not echo a path or arbitrary text.
        const std::string reason=e.what();
        if(reason.compare(0,4,"MP4_")==0&&reason.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789")==std::string::npos)
            std::cout<<"{\"table_candidate\":false,\"reason\":\""<<reason<<"\"}\n";
        else std::cout<<"{\"table_candidate\":false,\"reason\":\"MP4_PARSE_ERROR\"}\n";
        return 0; // candidate fallback, not a fatal video rejection
    }catch(...){
        std::cout<<"{\"table_candidate\":false,\"reason\":\"MP4_PARSE_ERROR\"}\n";
        return 0;
    }
}
#ifdef _WIN32
int wmain(int argc,wchar_t** argv){if(argc!=2)return 2;return run(argv[1]);}
#else
int main(int argc,char** argv){if(argc!=2)return 2;return run(argv[1]);}
#endif
