#ifndef JP_NATIVE_EVENT_ASSETS_H
#define JP_NATIVE_EVENT_ASSETS_H
#include <stdint.h>
#ifndef JP_EVENT_ASSET_API
#define JP_EVENT_ASSET_API __declspec(dllexport)
#endif
enum jp_event_asset_error {JP_EVENT_ASSET_OK,JP_EVENT_ASSET_ARGUMENT,
    JP_EVENT_ASSET_STATE,JP_EVENT_ASSET_THREAD,JP_EVENT_ASSET_LIMIT,
    JP_EVENT_ASSET_MOTION,JP_EVENT_ASSET_TEXTURE,JP_EVENT_ASSET_CLEANUP};
#define JP_EVENT_ASSET_ACTORS 256
struct jp_event_asset_info {
    uint64_t enqueues,clears,failed;
    uint32_t status,native_error,actors,banks,textures,orphans;
};
/* Script action/motion helpers retain registered object/motion banks and
 * loaded character texture lists until the original motion queue is cleared.
 * Previous blend entries remain protected. Direct low-level enqueue callers
 * still own their own source lifetimes. Action descriptors are copied, so
 * script-local descriptors need not remain alive. Nested source-pointer and
 * animation/tree compatibility checks remain the caller's responsibility.
 * Only the existing owner thread may call these APIs. Sticky errors prevent
 * further script enqueue until explicitly cleared; cleanup remains available.
 * Failed provider releases remain owned as orphans. Recover the provider,
 * then collect and clear the error before continuing or closing the runtime.
 */
JP_EVENT_ASSET_API int jp_event_assets_snapshot(struct jp_event_asset_info *);
JP_EVENT_ASSET_API int jp_event_assets_collect(void);
JP_EVENT_ASSET_API int jp_event_assets_clear_error(void);
/* Internal same-DLL character-owner protection; not a mutable public token. */
uint32_t jp_event_assets_texture_floor(uint32_t character);
#endif
