#pragma once
#include <array>
#include <cstdint>
#include <optional>

namespace probe {
struct SourceFileId128 {
    uint64_t volume=0;
    std::array<uint8_t,16> id{};
    bool operator==(const SourceFileId128& other)const{return volume==other.volume&&id==other.id;}
};
struct SourceFileId64 {
    uint32_t volume=0;
    uint64_t id=0;
    bool operator==(const SourceFileId64& other)const{return volume==other.volume&&id==other.id;}
};
struct SourceFileIdentity {
    std::optional<SourceFileId128> extended;
    std::optional<SourceFileId64> legacy;
};
enum class SourceIdentityMatch { same,changed,unavailable };
inline SourceIdentityMatch compare_source_identity(const SourceFileIdentity& a,const SourceFileIdentity& b){
    // Prefer the full identifier when both handles support it. A proven
    // mismatch is never downgraded to the shorter identifier.
    if(a.extended&&b.extended)
        return *a.extended==*b.extended?SourceIdentityMatch::same:SourceIdentityMatch::changed;
    if(a.legacy&&b.legacy)
        return *a.legacy==*b.legacy?SourceIdentityMatch::same:SourceIdentityMatch::changed;
    return SourceIdentityMatch::unavailable;
}
}
