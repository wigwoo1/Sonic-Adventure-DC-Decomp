#ifndef JP_NATIVE_VMU_TRANSFER_H
#define JP_NATIVE_VMU_TRANSFER_H

#include <sg_xpt.h>
#include <shinobi.h>
#include "jp_native_vmu_operation.h"

/* Queue one SDK executable-install command with a companion data file.
 * The owning thread must keep the card attached and both payloads available
 * through the SDK's BUD_OP_SAVEEXECFILE completion. One completion reports
 * the result for the pair. Names and timestamp are copied at queue time. */
JP_VMU_API Sint32 jp_vmu_queue_card_export(Sint32 drive, const char *exec_name,
    const void *exec_data, Uint32 exec_blocks, const char *data_name,
    const void *data, Uint32 data_blocks, BUS_TIME *time);

/* Queue a drive-A1 export and launch only after that exact pair commits.
 * Poll the handoff from the SDK owner fiber, outside SDK callbacks.
 * Nonzero return values are SDK results after queuing has been attempted. */
JP_VMU_API Sint32 jp_vmu_handoff_export(const wchar_t *window_exe, Uint32 flags,
    const char *exec_name, const void *exec_data, Uint32 exec_blocks,
    const char *data_name, const void *data, Uint32 data_blocks, BUS_TIME *time);

/* After a successful child exit and remount, load one complete named file.
 * Keep destination (blocks * 512 bytes) valid through the terminal poll.
 * Readback failure leaves the destination untouched. Read failures are
 * reported in filesystem_status without overwriting the child exit code. */
JP_VMU_API Sint32 jp_vmu_handoff_readback(const char *name, void *destination, Uint32 blocks);

#endif
