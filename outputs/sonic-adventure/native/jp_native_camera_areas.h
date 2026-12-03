#ifndef JP_NATIVE_CAMERA_AREAS_H
#define JP_NATIVE_CAMERA_AREAS_H
#include <stddef.h>
#undef NULL
#include "camera/camera.h"
/* Typed equivalents of the six original 16 KiB CAMERA_AREA destinations.
 * Loading/selecting/clearing belongs on the game thread between camera steps.
 * The original layout table is generated privately from the pinned input. */
enum { JP_CAMERA_AREAS = 6, JP_CAMERA_AREA_RECORDS = 256 };
extern struct camera_collision jp_camera_areas[JP_CAMERA_AREAS][JP_CAMERA_AREA_RECORDS];
__declspec(dllexport) int jp_camera_area_import(unsigned area, const void *data, size_t bytes);
__declspec(dllexport) int jp_camera_area_select(unsigned stage_act);
__declspec(dllexport) int jp_camera_area_view(unsigned area, const void **data, size_t *bytes);
__declspec(dllexport) void jp_camera_areas_clear(void);
#endif
