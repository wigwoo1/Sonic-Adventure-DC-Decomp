/* Host storage adapter for the existing asynchronous VMU save command. */
#include <sg_xpt.h>
#include <shinobi.h>
#include <vmsfs.h>
#include "jp_native_vmu_operation.h"

Sint32 jp_vmu_save_file_operation(Sint32 drive, const char *name, const void *data,
                                 Uint32 blocks, BUS_TIME *time, Sint32 flag)
{
    if (drive < 0 || drive >= VMSFS_DRIVES) return BUD_ERR_INVALID_PARAM;
    struct jp_vmu_store_info info;
    if (jp_vmu_store_snapshot(&info) || !(info.attached_mask & (1u << drive)))
        return BUD_ERR_NO_DISK;
    jp_vmu_store_clear_error();
    if (jp_vmu_operation_begin((uint32_t)drive)) return BUD_ERR_WRITE_ERROR;

    Sint32 result = vmsfs_save_file(drive, name, data, blocks, time, flag);
    if (result == BUD_ERR_OK && jp_vmu_operation_commit((uint32_t)drive) == JP_VMU_OK)
        return BUD_ERR_OK;

    jp_vmu_operation_abort((uint32_t)drive);
    jp_vmu_store_clear_error();
    /* Validation failures happen before the SDK changes its cache. For a
     * possibly modified cache, require a remount from the committed card. */
    if (result != (Sint32)BUD_ERR_DISK_FULL && result != (Sint32)BUD_ERR_UNFORMAT)
        vmsfs_unmount(drive);
    return result == BUD_ERR_OK ? (Sint32)BUD_ERR_WRITE_ERROR : result;
}
