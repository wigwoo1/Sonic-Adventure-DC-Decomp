#ifndef HOST_VMU_CLOCK_H
#define HOST_VMU_CLOCK_H

#include <evmu/hw/evmu_device.h>
#include <stdint.h>

enum {
    HOST_VMU_QUANTUM_NS = 4000000,
    HOST_VMU_MAX_QUANTA = 16
};

enum host_vmu_clock_status {
    HOST_VMU_CLOCK_OK,
    HOST_VMU_CLOCK_REVERSED,
    HOST_VMU_CLOCK_CORE_ERROR
};

typedef void (*host_vmu_quantum_fn)(void *context);

struct host_vmu_clock {
    uint64_t last_ns;
    uint64_t pending_ns;
    uint64_t completed_quanta;
    uint64_t instruction_debt_ns;
    host_vmu_quantum_fn after_quantum;
    void *quantum_context;
    int failed;
};

/* Initialize with a current monotonic timestamp using the caller's timebase. */
void host_vmu_clock_start(struct host_vmu_clock *clock, uint64_t now_ns);

/* On the device owner thread, advance in fixed quanta independent of render
 * rate. Long interruptions may require repeated calls to drain the backlog.
 * A core error is terminal for this clock/device pair because an update may
 * have advanced the device partially. A backward reading can be retried. */
enum host_vmu_clock_status host_vmu_clock_advance(struct host_vmu_clock *clock,
                                                 EvmuDevice *device, uint64_t now_ns);

#endif
