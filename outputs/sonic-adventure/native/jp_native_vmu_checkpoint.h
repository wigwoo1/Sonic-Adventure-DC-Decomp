#ifndef JP_NATIVE_VMU_CHECKPOINT_H
#define JP_NATIVE_VMU_CHECKPOINT_H

#include "jp_native_vmu_store.h"

/* Both operations require an attached card and its existing writer lock.
 * Buffers must hold exactly one whole card. A commit succeeds only when
 * the owned and on-disk image still match the supplied base image. */
JP_VMU_API int jp_vmu_checkpoint_read(uint32_t drive, void *image, size_t bytes);
JP_VMU_API int jp_vmu_checkpoint_commit(uint32_t drive, const void *base_image,
                                        const void *new_image, size_t bytes);

#endif
