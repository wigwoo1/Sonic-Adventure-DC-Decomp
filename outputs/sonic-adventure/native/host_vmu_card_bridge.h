#ifndef HOST_VMU_CARD_BRIDGE_H
#define HOST_VMU_CARD_BRIDGE_H

#include <evmu/hw/evmu_flash.h>
#include "jp_native_vmu_checkpoint.h"

struct host_vmu_card;
enum { HOST_VMU_FLASH_ERROR = 100 };

/* Initialize the store first. Use its owner thread for every call. Borrow one
 * live, idle flash device per card until detach. The store must remain
 * initialized, and the caller must leave the drive lease to this session.
 * Attach fills flash from the card and assigns out only on success. */
int host_vmu_card_attach(EvmuFlash *flash, uint32_t drive, struct host_vmu_card **out);

/* Persist all of flash using the last committed image as the expected base.
 * On failure, guest edits remain in flash. Clear sticky store errors before
 * retrying. A stale card needs reconciliation by the caller. */
int host_vmu_card_checkpoint(struct host_vmu_card *card);

/* Checkpoint only when all bytes beyond the writable prefix match the last
 * committed image. A mismatch rejects the entire transaction. */
int host_vmu_card_checkpoint_prefix(struct host_vmu_card *card, size_t writable_bytes);

/* Release the drive and consume the handle on success. Uncommitted edits
 * remain in flash and are discarded on the next successful attach. */
int host_vmu_card_detach(struct host_vmu_card *card);

#endif
