#include "host_vmu_boot.h"

#include <evmu/fs/evmu_fat.h>
#include <evmu/fs/evmu_file_manager.h>
#include <evmu/fs/evmu_vms.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_rom.h>
#include <string.h>

static int standard_directory(const EvmuFat *fat)
{
    const EvmuRootBlock *root = EvmuFat_root(fat);
    /* The SDK serializes the last block index, while libevmu's formatter
     * writes the block count. Either still leaves the FAT and directory in range. */
    if (!root || !EvmuFat_isFormatted(fat) ||
        (root->totalSize != EVMU_FAT_BLOCK_ROOT && root->totalSize != EVMU_FAT_BLOCK_COUNT_DEFAULT) ||
        root->partition != 0 || root->rootBlock != EVMU_FAT_BLOCK_ROOT ||
        root->fatBlock != EVMU_FAT_BLOCK_FAT_DEFAULT || root->fatSize != EVMU_FAT_BLOCK_FAT_SIZE_DEFAULT ||
        root->dirBlock != EVMU_FAT_BLOCK_DIRECTORY_DEFAULT ||
        root->dirSize != EVMU_FAT_BLOCK_DIRECTORY_SIZE_DEFAULT ||
        root->extraBlock != EVMU_FAT_BLOCK_EXTRA_DEFAULT)
        return 0;

    const EvmuBlock last = root->dirBlock - root->dirSize + 1;
    for (EvmuBlock block = root->dirBlock; block > last; --block)
        if (EvmuFat_blockNext(fat, block) != block - 1)
            return 0;
    return EvmuFat_blockNext(fat, last) == EVMU_FAT_BLOCK_FAT_LAST_IN_FILE &&
           EvmuFat_blockNext(fat, root->fatBlock) == EVMU_FAT_BLOCK_FAT_LAST_IN_FILE &&
           EvmuFat_blockNext(fat, root->rootBlock) == EVMU_FAT_BLOCK_FAT_LAST_IN_FILE;
}

enum host_vmu_boot_status host_vmu_boot_from_card(EvmuDevice *device, struct host_vmu_boot_program *program)
{
    if (EvmuRom_biosType(device->pRom) != EVMU_BIOS_TYPE_EMULATED)
        return HOST_VMU_BOOT_CORE;

    const EvmuFat *fat = EVMU_FAT(device->pFileMgr);
    if (!standard_directory(fat))
        return HOST_VMU_BOOT_VOLUME;

    const EvmuDirEntry *entry = EvmuFileManager_game(device->pFileMgr);
    if (!entry)
        return HOST_VMU_BOOT_NO_PROGRAM;
    const size_t count = EvmuFat_dirEntryCount(fat);
    for (size_t index = 0; index < count; ++index) {
        const EvmuDirEntry *other = EvmuFat_dirEntry(fat, index);
        if (other != entry && other->fileType == EVMU_FILE_TYPE_GAME)
            return HOST_VMU_BOOT_DIRECTORY;
    }

    if (entry->firstBlock != 0 || entry->headerOffset != 1 ||
        entry->fileSize < 2 || entry->fileSize > EVMU_FLASH_BANK_SIZE / EVMU_FAT_BLOCK_SIZE)
        return HOST_VMU_BOOT_DIRECTORY;
    for (EvmuBlock block = 0; block < entry->fileSize; ++block) {
        const EvmuBlock expected = block + 1 == entry->fileSize ? EVMU_FAT_BLOCK_FAT_LAST_IN_FILE : block + 1;
        if (EvmuFat_blockNext(fat, block) != expected)
            return HOST_VMU_BOOT_CHAIN;
    }

    const EvmuVms *vms = EvmuFileManager_vms(device->pFileMgr, entry);
    const size_t available = (entry->fileSize - entry->headerOffset) * EVMU_FAT_BLOCK_SIZE;
    if (!vms || !EvmuVms_isValid(vms) || EvmuVms_headerBytes(vms) > available)
        return HOST_VMU_BOOT_HEADER;

    if (!GBL_RESULT_SUCCESS(EvmuIBehavior_reset(EVMU_IBEHAVIOR(device))) ||
        !GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)))
        return HOST_VMU_BOOT_CORE;
    EvmuCpu_setPc(device->pCpu, 0);
    memcpy(program->name, entry->fileName, EVMU_DIRECTORY_FILE_NAME_SIZE);
    program->name[EVMU_DIRECTORY_FILE_NAME_SIZE] = '\0';
    program->blocks = entry->fileSize;
    return HOST_VMU_BOOT_OK;
}
