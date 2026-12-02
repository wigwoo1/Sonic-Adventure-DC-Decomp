#ifndef HOST_VMU_BOOT_H
#define HOST_VMU_BOOT_H

#include <evmu/hw/evmu_device.h>
#include <evmu/fs/evmu_fs_utils.h>

enum host_vmu_boot_status {
    HOST_VMU_BOOT_OK,
    HOST_VMU_BOOT_VOLUME = 20,
    HOST_VMU_BOOT_NO_PROGRAM,
    HOST_VMU_BOOT_DIRECTORY,
    HOST_VMU_BOOT_CHAIN,
    HOST_VMU_BOOT_HEADER,
    HOST_VMU_BOOT_CORE
};

struct host_vmu_boot_program {
    char name[EVMU_DIRECTORY_FILE_NAME_SIZE + 1];
    uint16_t blocks;
};

/* Use a device with a complete card already attached and the emulated BIOS
 * selected. Validate metadata first, then reset and enter flash bank 0 at
 * address 0. This is direct launch without a firmware menu. */
enum host_vmu_boot_status host_vmu_boot_from_card(EvmuDevice *device, struct host_vmu_boot_program *program);

#endif
