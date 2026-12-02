/* Host storage adapter for asynchronous VMU writes and handoff readback. */
#include <sg_xpt.h>
#include <shinobi.h>
#include <string.h>
#include <vmsfs.h>
#include "jp_native_vmu_transfer.h"
#include "jp_native_vmu_handoff_internal.h"

enum { VMU_FILENAME_BYTES = 12, VMU_READBACK_MAX_BLOCKS = 200 };

struct transfer_request {
    const void *executable;
    const void *data;
    Uint32 data_blocks;
    int launch_after_commit;
    char data_name[VMU_FILENAME_BYTES + 1];
};

static struct transfer_request transfers[VMSFS_DRIVES];
static void *readback_destination;
static _Alignas(32) unsigned char readback_stage[VMU_READBACK_MAX_BLOCKS * JP_VMU_BLOCK_BYTES];

static int valid_name(const char *name)
{
    if (!name || !name[0])
        return 0;
    for (unsigned i = 1; i <= VMU_FILENAME_BYTES; ++i)
        if (!name[i])
            return 1;
    return 0;
}

static Sint32 check_attached(Sint32 drive)
{
    struct jp_vmu_store_info info;
    if (drive < 0 || drive >= VMSFS_DRIVES)
        return BUD_ERR_INVALID_PARAM;
    if (jp_vmu_store_snapshot(&info) || !(info.attached_mask & (1u << drive)))
        return BUD_ERR_NO_DISK;
    return BUD_ERR_OK;
}

static Sint32 queue_export(Sint32 drive, const char *exec_name, const void *exec_data,
    Uint32 exec_blocks, const char *data_name, const void *data, Uint32 data_blocks,
    BUS_TIME *time, int launch_after_commit)
{
    const Sint32 attached = check_attached(drive);
    if (attached != BUD_ERR_OK)
        return attached;
    if (!valid_name(exec_name) || !valid_name(data_name) || !strcmp(exec_name, data_name) ||
        !exec_data || !data || !time || !exec_blocks || exec_blocks > 128 || !data_blocks || data_blocks > 200)
        return BUD_ERR_INVALID_PARAM;
    if (vmsfs_c_getstate(drive))
        return BUD_ERR_BUSY;
    if (!buIsReady(drive))
        return BUD_ERR_NO_DISK;

    struct transfer_request *request = &transfers[drive];
    request->executable = exec_data;
    request->data = data;
    request->data_blocks = data_blocks;
    request->launch_after_commit = launch_after_commit;
    strcpy(request->data_name, data_name);
    /* The SDK copies the name and date. The command-owned data pointer
     * identifies the companion without changing SDK flags or opcodes. */
    return buSaveExecFile(drive, exec_name, request, exec_blocks, time, BUD_FLAG_VERIFY);
}

Sint32 jp_vmu_queue_card_export(Sint32 drive, const char *exec_name, const void *exec_data,
    Uint32 exec_blocks, const char *data_name, const void *data, Uint32 data_blocks, BUS_TIME *time)
{
    return queue_export(drive, exec_name, exec_data, exec_blocks, data_name, data, data_blocks, time, 0);
}

Sint32 jp_vmu_handoff_export(const wchar_t *window_exe, Uint32 flags,
    const char *exec_name, const void *exec_data, Uint32 exec_blocks,
    const char *data_name, const void *data, Uint32 data_blocks, BUS_TIME *time)
{
    const int prepared = jp_vmu_handoff_prepare_export(window_exe, flags);
    if (prepared)
        return prepared == JP_VMU_BUSY ? (Sint32)BUD_ERR_BUSY : (Sint32)BUD_ERR_INVALID_PARAM;
    const Sint32 status = queue_export(0, exec_name, exec_data, exec_blocks, data_name, data, data_blocks, time, 1);
    if (status != BUD_ERR_OK)
        jp_vmu_handoff_export_result(status);
    return status;
}

Sint32 jp_vmu_handoff_readback(const char *name, void *destination, Uint32 blocks)
{
    if (!valid_name(name) || !destination || !blocks || blocks > VMU_READBACK_MAX_BLOCKS)
        return BUD_ERR_INVALID_PARAM;
    const int prepared = jp_vmu_handoff_prepare_readback();
    if (prepared)
        return prepared == JP_VMU_BUSY ? (Sint32)BUD_ERR_BUSY : (Sint32)BUD_ERR_ACCESS_DENIED;
    readback_destination = destination;
    const Sint32 result = buLoadFile(0, name, readback_stage, blocks);
    if (result != BUD_ERR_OK) {
        readback_destination = NULL;
        jp_vmu_handoff_readback_result(result);
    }
    return result;
}

Sint32 jp_vmu_load_file_operation(Sint32 drive, const char *name, void *destination, Uint32 blocks)
{
    if (drive || destination != readback_stage)
        return vmsfs_load_file(drive, name, destination, blocks);

    const Sint32 size = vmsfs_fgetsize(drive, name);
    Sint32 result = size;
    if (size >= 0) {
        if ((Uint32)size != blocks)
            result = BUD_ERR_INVALID_PARAM;
        else
            result = vmsfs_load_file(drive, name, readback_stage, blocks);
    }
    if (result == BUD_ERR_OK)
        memcpy(readback_destination, readback_stage, (size_t)blocks * JP_VMU_BLOCK_BYTES);
    readback_destination = NULL;
    jp_vmu_handoff_readback_result(result);
    return result;
}

static Sint32 begin_save(Sint32 drive)
{
    const Sint32 attached = check_attached(drive);
    if (attached != BUD_ERR_OK)
        return attached;
    jp_vmu_store_clear_error();
    return jp_vmu_operation_begin((uint32_t)drive) ? BUD_ERR_WRITE_ERROR : BUD_ERR_OK;
}

static Sint32 finish_save(Sint32 drive, Sint32 result, int cache_changed)
{
    if (result == BUD_ERR_OK && jp_vmu_operation_commit((uint32_t)drive) == JP_VMU_OK)
        return BUD_ERR_OK;

    jp_vmu_operation_abort((uint32_t)drive);
    jp_vmu_store_clear_error();
    /* Validation failures happen before the SDK changes its cache. For a
     * possibly modified cache, require a remount from the committed card. */
    if (cache_changed || (result != (Sint32)BUD_ERR_DISK_FULL && result != (Sint32)BUD_ERR_UNFORMAT))
        vmsfs_unmount(drive);
    return result == BUD_ERR_OK ? (Sint32)BUD_ERR_WRITE_ERROR : result;
}

Sint32 jp_vmu_save_file_operation(Sint32 drive, const char *name, const void *data,
                                 Uint32 blocks, BUS_TIME *time, Sint32 flag)
{
    Sint32 result = begin_save(drive);
    if (result != BUD_ERR_OK)
        return result;
    return finish_save(drive, vmsfs_save_file(drive, name, data, blocks, time, flag), 0);
}

static Sint32 save_executable(Sint32 drive, const char *name, const void *data, Uint32 blocks,
                              BUS_TIME *time, Sint32 flag, const struct transfer_request *request)
{
    Sint32 result = begin_save(drive);
    if (result != BUD_ERR_OK)
        return result;
    const void *executable = request ? request->executable : data;
    result = vmsfs_save_exec_file(drive, name, executable, blocks, time, flag);
    if (result == (Sint32)BUD_ERR_FILE_EXIST || result == (Sint32)BUD_ERR_EXECFILE_EXIST) {
        jp_vmu_operation_abort((uint32_t)drive);
        return result;
    }
    if (result == BUD_ERR_OK && request) {
        result = vmsfs_save_file(drive, request->data_name, request->data, request->data_blocks,
                                 time, BUD_FLAG_VERIFY);
        return finish_save(drive, result, 1);
    }
    return finish_save(drive, result, 0);
}

Sint32 jp_vmu_save_exec_operation(Sint32 drive, const char *name, const void *data,
                                 Uint32 blocks, BUS_TIME *time, Sint32 flag)
{
    const struct transfer_request *request =
        drive >= 0 && drive < VMSFS_DRIVES && data == &transfers[drive] ? data : NULL;
    const Sint32 result = save_executable(drive, name, data, blocks, time, flag, request);
    if (request && request->launch_after_commit)
        jp_vmu_handoff_export_result(result);
    return result;
}

Sint32 jp_vmu_rewrite_exec_operation(Sint32 drive, const char *name, const void *data,
                                    Uint32 start, Uint32 blocks)
{
    Sint32 result = begin_save(drive);
    if (result != BUD_ERR_OK)
        return result;
    result = vmsfs_rewrite_exec_file(drive, name, data, start, blocks);
    /* These exits are returned before the SDK writes any block. */
    if (result == (Sint32)BUD_ERR_INVALID_PARAM || result == (Sint32)BUD_ERR_ACCESS_DENIED) {
        jp_vmu_operation_abort((uint32_t)drive);
        return result;
    }
    return finish_save(drive, result, 0);
}
