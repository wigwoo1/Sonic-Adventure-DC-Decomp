#ifndef JP_NATIVE_VMU_HANDOFF_INTERNAL_H
#define JP_NATIVE_VMU_HANDOFF_INTERNAL_H

#include "jp_native_vmu_handoff.h"

int jp_vmu_handoff_prepare_export(const wchar_t *window_exe, uint32_t flags);
void jp_vmu_handoff_export_result(int32_t status);
int jp_vmu_handoff_prepare_readback(void);
void jp_vmu_handoff_readback_result(int32_t status);

#endif
