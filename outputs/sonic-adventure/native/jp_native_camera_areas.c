#include <stdint.h>
#include <string.h>
#include "jp_native_camera_areas.h"
#include "camera/layouts.h"
/* The existing minimal SDK string header does not declare memmove. */
void *memmove(void *dest, const void *source, size_t bytes);
_Static_assert(sizeof(struct camera_collision) == 64, "Pointer-free camera file ABI");
struct camera_collision jp_camera_areas[JP_CAMERA_AREAS][JP_CAMERA_AREA_RECORDS];
static size_t loaded_bytes[JP_CAMERA_AREAS];

int jp_camera_area_import(unsigned area, const void *data, size_t bytes)
{
    int32_t count;
    if (area >= JP_CAMERA_AREAS || !data || bytes < 64 ||
        bytes > sizeof jp_camera_areas[0]) return -1;
    memcpy(&count, data, sizeof count);
    if (count < 0 || count >= JP_CAMERA_AREA_RECORDS ||
        ((size_t)count + 1) * 64 > bytes) return -1;
    /* Check every mode before mutating an existing area. Signed negative
     * modes would index before the real mode table in camera_push_out. */
    for (int32_t i = 0; i < count; ++i) {
        int8_t mode;
        memcpy(&mode, (const unsigned char *)data + ((size_t)i + 1) * 64, 1);
        if (mode < 0 || mode >= CAMERA_MODES) return -1;
    }
    /* memmove permits reimporting a view of this same stable area. */
    memmove(jp_camera_areas[area], data, bytes);
    memset((unsigned char *)jp_camera_areas[area] + bytes, 0,
           sizeof jp_camera_areas[area] - bytes);
    loaded_bytes[area] = bytes;
    return 0;
}

int jp_camera_area_select(unsigned stage_act)
{
    unsigned stage = stage_act >> 8, act = stage_act & 255;
    if (stage >= STAGE_COUNT || act >= STAGE_ACTS) return -1;
    struct camera_collision *layout = camera_layouts[stage][act];
    for (unsigned i = 0; i < JP_CAMERA_AREAS; ++i) {
        int32_t count;
        if (layout != jp_camera_areas[i] || !loaded_bytes[i]) continue;
        memcpy(&count, layout, sizeof count);
        if (count < 1) return -1; /* no default camera record */
        camera_collision_count = (Sint32 *)layout;
        camera_collisions = layout + 1;
        return 0;
    }
    return -1;
}

int jp_camera_area_view(unsigned area, const void **data, size_t *bytes)
{
    if (area >= JP_CAMERA_AREAS || !data || !bytes || !loaded_bytes[area]) return -1;
    *data = jp_camera_areas[area];
    *bytes = loaded_bytes[area];
    return 0;
}

void jp_camera_areas_clear(void)
{
    for (unsigned i = 0; i < JP_CAMERA_AREAS; ++i) {
        if (camera_collision_count == (Sint32 *)jp_camera_areas[i]) {
            camera_collision_count = NULL;
            camera_collisions = NULL;
        }
    }
    memset(jp_camera_areas, 0, sizeof jp_camera_areas);
    memset(loaded_bytes, 0, sizeof loaded_bytes);
}
