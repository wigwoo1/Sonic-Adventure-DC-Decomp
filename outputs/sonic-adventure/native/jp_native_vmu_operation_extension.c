#include "jp_native_vmu_operation.h"

static int operation_card(uint32_t drive)
{
    int e = ready();
    if (e) return e;
    if (drive >= JP_VMU_DRIVES) return fail(JP_VMU_ARGUMENT, 0);
    return media.images[drive] ? JP_VMU_OK : fail(JP_VMU_STATE, 0);
}

int jp_vmu_operation_begin(uint32_t drive)
{
    int e = operation_card(drive);
    if (e) return e;
    if (media.staged[drive]) return fail(JP_VMU_STATE, 0);
    unsigned char *image = malloc(IMAGE_BYTES);
    if (!image) return fail(JP_VMU_ALLOCATION, 0);
    memcpy(image, media.images[drive], IMAGE_BYTES);
    media.staged[drive] = image;
    return JP_VMU_OK;
}

int jp_vmu_operation_commit(uint32_t drive)
{
    int e = operation_card(drive);
    if (e) return e;
    if (!media.staged[drive]) return fail(JP_VMU_STATE, 0);
    e = commit_checkpoint(drive, media.images[drive], media.staged[drive], IMAGE_BYTES);
    if (!e) {
        media.info.block_writes += media.staged_writes[drive];
        discard_staged(drive);
    }
    return e;
}

int jp_vmu_operation_abort(uint32_t drive)
{
    int e = owner();
    if (e) return e;
    if (drive >= JP_VMU_DRIVES) return JP_VMU_ARGUMENT;
    if (!media.staged[drive]) return JP_VMU_STATE;
    discard_staged(drive);
    return JP_VMU_OK;
}

int jp_vmu_checkpoint_commit(uint32_t drive, const void *base, const void *desired, size_t bytes)
{
    int e = operation_card(drive);
    if (e) return e;
    if (media.staged[drive]) return fail(JP_VMU_STATE, 0);
    return commit_checkpoint(drive, base, desired, bytes);
}
