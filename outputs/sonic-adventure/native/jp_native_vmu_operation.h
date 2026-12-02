#ifndef JP_NATIVE_VMU_OPERATION_H
#define JP_NATIVE_VMU_OPERATION_H

#include "jp_native_vmu_checkpoint.h"

/* One explicit operation per attached drive. Block reads and writes use
 * the staging image until commit. The committed checkpoint remains visible
 * through checkpoint_read. Close and shutdown discard uncommitted work. */
JP_VMU_API int jp_vmu_operation_begin(uint32_t drive);
JP_VMU_API int jp_vmu_operation_commit(uint32_t drive);
JP_VMU_API int jp_vmu_operation_abort(uint32_t drive);

#endif
