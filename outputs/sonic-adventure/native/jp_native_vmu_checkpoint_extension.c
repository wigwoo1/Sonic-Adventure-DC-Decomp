/* Compiled with the authored store so the same owner, lock and persistence
 * path remain authoritative for block writes and whole-card commits. */
#include "jp_native_vmu_checkpoint.h"

static int checkpoint_span(const void *image, size_t bytes)
{
    return image && bytes == IMAGE_BYTES && (uintptr_t)image <= UINTPTR_MAX - IMAGE_BYTES;
}

static int checkpoint_card(uint32_t drive, const void *image, size_t bytes)
{
    int e = ready();
    if (e) return e;
    if (drive >= JP_VMU_DRIVES || !checkpoint_span(image, bytes))
        return fail(JP_VMU_ARGUMENT, 0);
    return media.images[drive] ? JP_VMU_OK : fail(JP_VMU_STATE, 0);
}

int jp_vmu_checkpoint_read(uint32_t drive, void *image, size_t bytes)
{
    int e = checkpoint_card(drive, image, bytes);
    if (e) return e;
    memcpy(image, media.images[drive], IMAGE_BYTES);
    return JP_VMU_OK;
}

int jp_vmu_checkpoint_commit(uint32_t drive, const void *base, const void *desired, size_t bytes)
{
    int e = checkpoint_card(drive, base, bytes);
    if (e) return e;
    if (!checkpoint_span(desired, bytes)) return fail(JP_VMU_ARGUMENT, 0);
    if (memcmp(base, media.images[drive], IMAGE_BYTES)) return fail(JP_VMU_STATE, 0);

    unsigned char *disk = malloc(IMAGE_BYTES);
    if (!disk) return fail(JP_VMU_ALLOCATION, 0);
    e = load(drive, disk);
    if (!e && memcmp(disk, base, IMAGE_BYTES)) e = fail(JP_VMU_STATE, 0);
    if (!e && memcmp(disk, desired, IMAGE_BYTES)) {
        memcpy(disk, desired, IMAGE_BYTES);
        e = persist(drive, disk, 1);
        if (!e) memcpy(media.images[drive], disk, IMAGE_BYTES);
    }
    free(disk);
    return e;
}
