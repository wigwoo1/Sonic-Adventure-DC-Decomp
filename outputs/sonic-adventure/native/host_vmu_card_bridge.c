#include "host_vmu_card_bridge.h"

#include <stdlib.h>
#include <string.h>

enum { CARD_BYTES = JP_VMU_BLOCK_BYTES * JP_VMU_BLOCKS };
_Static_assert(CARD_BYTES == EVMU_FLASH_SIZE, "VMU card and emulator flash sizes differ");

struct host_vmu_card {
    EvmuFlash *flash;
    uint32_t drive;
    uint8_t base[CARD_BYTES];
    uint8_t pending[CARD_BYTES];
};

int host_vmu_card_attach(EvmuFlash *flash, uint32_t drive, struct host_vmu_card **out)
{
    if (!flash || !out || drive >= JP_VMU_DRIVES)
        return JP_VMU_ARGUMENT;

    struct host_vmu_card *card = malloc(sizeof *card);
    if (!card)
        return JP_VMU_ALLOCATION;

    int status = jp_vmu_store_open(drive);
    if (status != JP_VMU_OK) {
        free(card);
        return status;
    }

    status = jp_vmu_checkpoint_read(drive, card->base, CARD_BYTES);
    if (status == JP_VMU_OK) {
        size_t bytes = CARD_BYTES;
        if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(flash, 0, card->base, &bytes)) ||
            bytes != CARD_BYTES)
            status = HOST_VMU_FLASH_ERROR;
    }
    if (status != JP_VMU_OK) {
        jp_vmu_store_close(drive);
        free(card);
        return status;
    }

    card->flash = flash;
    card->drive = drive;
    *out = card;
    return JP_VMU_OK;
}

int host_vmu_card_checkpoint_prefix(struct host_vmu_card *card, size_t writable_bytes)
{
    if (!card || !writable_bytes || writable_bytes > CARD_BYTES)
        return JP_VMU_ARGUMENT;

    int status = jp_vmu_store_status();
    if (status != JP_VMU_OK)
        return status;

    size_t bytes = CARD_BYTES;
    if (!GBL_RESULT_SUCCESS(EvmuFlash_readBytes(card->flash, 0, card->pending, &bytes)) ||
        bytes != CARD_BYTES)
        return HOST_VMU_FLASH_ERROR;
    if (writable_bytes < CARD_BYTES &&
        memcmp(card->base + writable_bytes, card->pending + writable_bytes, CARD_BYTES - writable_bytes))
        return JP_VMU_FORMAT;

    status = jp_vmu_checkpoint_commit(card->drive, card->base, card->pending, CARD_BYTES);
    if (status == JP_VMU_OK)
        memcpy(card->base, card->pending, CARD_BYTES);
    return status;
}

int host_vmu_card_checkpoint(struct host_vmu_card *card)
{
    return host_vmu_card_checkpoint_prefix(card, CARD_BYTES);
}

int host_vmu_card_detach(struct host_vmu_card *card)
{
    if (!card)
        return JP_VMU_ARGUMENT;

    int status = jp_vmu_store_close(card->drive);
    if (status == JP_VMU_OK)
        free(card);
    return status;
}
