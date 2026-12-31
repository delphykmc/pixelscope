#ifndef PIXELSCOPE_VIDEO_BRIDGE_H
#define PIXELSCOPE_VIDEO_BRIDGE_H
#include <stdint.h>
#include <stddef.h>

#ifdef _WIN32
# ifdef PIXELSCOPE_VIDEO_BRIDGE_EXPORTS
#  define PV_API __declspec(dllexport)
# else
#  define PV_API __declspec(dllimport)
# endif
# define PV_CALL __cdecl
#else
# define PV_API
# define PV_CALL
#endif
#ifdef __cplusplus
extern "C" {
#endif

#define PV_ABI_VERSION 1u
#define PV_MAX_STREAMS 4u
#define PV_COMMAND_CAPACITY 8u
#define PV_OUTSTANDING_CAPACITY 16u
#define PV_ERROR_CAPACITY 128u

typedef struct pv_session pv_session;
typedef uint32_t pv_result;
enum {
    PV_OK=0, PV_INVALID_ARGUMENT=1, PV_BUSY=2, PV_NOT_READY=3,
    PV_INTERNAL=4, PV_EMPTY=5, PV_SHUTTING_DOWN=6, PV_ABI_MISMATCH=7
};
enum { PV_MODE_SW=0, PV_MODE_HW=1, PV_MODE_RENDER=2 };
enum { PV_CMD_OPEN=1, PV_CMD_PLAY=2, PV_CMD_PAUSE=3, PV_CMD_SEEK=4, PV_CMD_STOP=5, PV_CMD_CLOSE=6 };
enum { PV_DONE_OK=0, PV_DONE_REJECTED=1, PV_DONE_FAILED=2, PV_DONE_SUPERSEDED=3, PV_DONE_CANCELLED=4 };
enum {
    PV_STATE_CLOSED=0, PV_STATE_READY=1, PV_STATE_SEEKING=2, PV_STATE_PLAYING=3,
    PV_STATE_PAUSED=4, PV_STATE_ENDED=5, PV_STATE_FAULTED=6,
    PV_STATE_OPENING=7, PV_STATE_CLOSING=8, PV_STATE_SHUTTING_DOWN=9, PV_STATE_STOPPED=10
};

/* CRT boundary: pv_create allocates and pv_destroy frees the opaque handle
 * within this DLL. All other output storage is supplied by the caller and
 * written synchronously; no returned allocation, FILE*, STL object, exception,
 * or allocator crosses the ABI. The HWND is borrowed, not owned.
 * Windows x64 ABI v1. Initialize struct_size and abi_version to the exact
 * declared values. Paths are valid NUL-terminated UTF-16 until submit returns;
 * the bridge copies them. Borrowed HWND must remain alive and its host must
 * pump messages through CLOSE completion or final STOPPED. */
typedef struct pv_open_options {
    uint32_t struct_size, abi_version;
    uint32_t mode, stream_count, index_seconds, cache_mib, preview, reserved;
    uintptr_t hwnd;
    const wchar_t* paths[PV_MAX_STREAMS];
} pv_open_options;

typedef struct pv_status {
    uint32_t struct_size, abi_version, state, renderer_attached;
    uint32_t has_position, has_target, width, height;
    uint32_t pending_commands, pending_completions, outstanding_commands, reserved;
    uint64_t position, target, indexed_sets, generation;
    uint64_t accepted, play_sets, play_accepted, play_presented, play_dropped, queue_peak_sets;
    uint64_t active_request_id, last_completed_id;
    double fps, play_wall_s;
    char error[PV_ERROR_CAPACITY];
} pv_status;

typedef struct pv_completion {
    uint32_t struct_size, abi_version, command, outcome;
    uint64_t request_id;
    char error[PV_ERROR_CAPACITY];
} pv_completion;

/* Calls return without waiting for engine I/O or GPU work. Acceptance and
 * dispatch completion are distinct; a successful SEEK completion means
 * dispatched, not displayed. Poll status for exact accepted position.
 * For every accepted request, poll exactly one completion. Completion
 * order may differ from request order when a pending seek is superseded.
 * Do not destroy an opaque handle while another caller may access it. */
PV_API uint32_t PV_CALL pv_abi_version(void);
PV_API pv_result PV_CALL pv_create(pv_session** out_session);
PV_API pv_result PV_CALL pv_submit_open(pv_session* session,const pv_open_options* options,uint64_t* out_request_id);
/* Opt-in progressive open: indexed_sets is the proven contiguous prefix,
 * not the estimated requested total. Existing pv_submit_open remains eager.
 * index_seconds=0 is a bounded full clip (single source; verified decoded
 * EOF determines playable count, with bounded shortfall from container count). Positive seconds retain CFR. */
PV_API pv_result PV_CALL pv_submit_open_progressive(pv_session* session,const pv_open_options* options,uint64_t* out_request_id);
/* Additive opt-in single-source full-clip provisional navigation.
 * A candidate may be displayed before the contiguous index verifies it.
 * Existing status.position remains the last verified accepted position.
 * Call pv_get_status_with_preview for the displayed candidate atomically.
 * Play revalidates from the candidate ordinal; fallback is normal decode.
 * No existing ABI struct or default OPEN behavior changes. */
// Additive: 2–4 progressive ordinal sources; zero means common full range.
PV_API pv_result PV_CALL pv_submit_open_phone_compare(pv_session* session,const pv_open_options* options,uint64_t* out_request_id);
/* Local proof: single full clip or 2–4 ordinal comparison sources.
 * Existing v1 open/status exports retain their original semantics. */
PV_API pv_result PV_CALL pv_submit_open_local_proof(pv_session* session,const pv_open_options* options,uint64_t* out_request_id);
PV_API pv_result PV_CALL pv_submit_open_fast_preview(pv_session* session,const pv_open_options* options,uint64_t* out_request_id);
/* Additive aligned progressive OPEN. offsets[i] is a signed frame offset
 * relative to source 0; source 0 must be zero. Copy count offsets during
 * admission, then verify the decoded seed and every common CFR row.
 * Positive Range is capped by the estimated common overlap. Existing ABI
 * structs, old OPEN symbols and zero-offset legacy behavior are unchanged. */
PV_API pv_result PV_CALL pv_submit_open_aligned(pv_session* session,const pv_open_options* options,
    const int32_t* offsets,uint32_t count,uint64_t* out_request_id);
/* Actual selected seed PTS (seconds in that source's stream time base) and
 * zero-based source ordinal. Available only after successful aligned OPEN. */
PV_API pv_result PV_CALL pv_get_alignment_seed(pv_session* session,uint32_t stream,uint64_t* out_source_ordinal,double* out_pts_seconds);
PV_API pv_result PV_CALL pv_get_expected_sets(pv_session* session,uint64_t* out_expected_sets);
/* Full clip only: original container sample-table upper bound; zero otherwise. */
PV_API pv_result PV_CALL pv_get_container_sets(pv_session* session,uint64_t* out_container_sets);
PV_API pv_result PV_CALL pv_submit(pv_session* session,uint32_t command,uint64_t ordinal,uint64_t* out_request_id);
PV_API pv_result PV_CALL pv_get_status(pv_session* session,pv_status* out_status);
/* Same atomic owner snapshot as pv_get_status, with a separate provisional
 * position. All three outputs are required. When has_preview is zero,
 * preview_ordinal is zero. Never treat preview_ordinal as verified. */
PV_API pv_result PV_CALL pv_get_status_with_preview(pv_session* session,pv_status* out_status,
    uint32_t* out_has_preview,uint64_t* out_preview_ordinal);
/* Atomic position status with distinct local evidence, never a provisional position. */
PV_API pv_result PV_CALL pv_get_status_with_local_proof(pv_session* session,pv_status* out_status,
    uint32_t* locally_verified_position,uint64_t* locally_verified_sets);
/* Additive numeric recovery diagnostics, cumulative within one OPEN epoch. */
PV_API pv_result PV_CALL pv_get_recovery_counts(pv_session* session,uint64_t* indexed_gap_reads,
    uint64_t* origin_reopens,uint64_t* origin_seals);
PV_API pv_result PV_CALL pv_poll_completion(pv_session* session,pv_completion* out_completion);
/* Also requests cooperative cancellation of an active OPEN between safe
 * decode/index checkpoints. Blocking driver/demux calls may still finish first. */
PV_API pv_result PV_CALL pv_request_shutdown(pv_session* session);
/* Returns PV_BUSY until the owner thread has completed engine destruction.
 * On success frees the handle. Do not call any function on it afterward. */
PV_API pv_result PV_CALL pv_destroy(pv_session* session);
#ifdef __cplusplus
}
#endif
#endif
