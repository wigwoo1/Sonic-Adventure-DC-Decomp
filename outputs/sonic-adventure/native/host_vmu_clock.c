#include "host_vmu_clock.h"

#ifdef HOST_VMU_EXACT_TIMING
#include "host_vmu_cpu_timing.h"
#endif

void host_vmu_clock_start(struct host_vmu_clock *clock, uint64_t now_ns)
{
    *clock = (struct host_vmu_clock){.last_ns = now_ns};
}

enum host_vmu_clock_status host_vmu_clock_advance(struct host_vmu_clock *clock,
                                                 EvmuDevice *device, uint64_t now_ns)
{
    if (clock->failed)
        return HOST_VMU_CLOCK_CORE_ERROR;
    if (now_ns < clock->last_ns)
        return HOST_VMU_CLOCK_REVERSED;

    clock->pending_ns += now_ns - clock->last_ns;
    clock->last_ns = now_ns;
    for (unsigned i = 0; i < HOST_VMU_MAX_QUANTA && clock->pending_ns >= HOST_VMU_QUANTUM_NS; ++i) {
        /* The pinned device CPU update consumes nanoseconds. */
#ifdef HOST_VMU_EXACT_TIMING
        const EVMU_RESULT result = host_vmu_cpu_advance_exact(device->pCpu, HOST_VMU_QUANTUM_NS,
                                                             &clock->instruction_debt_ns);
#else
        const EVMU_RESULT result = EvmuIBehavior_update(EVMU_IBEHAVIOR(device), HOST_VMU_QUANTUM_NS);
#endif
        if (!GBL_RESULT_SUCCESS(result)) {
            clock->failed = 1;
            return HOST_VMU_CLOCK_CORE_ERROR;
        }
        clock->pending_ns -= HOST_VMU_QUANTUM_NS;
        ++clock->completed_quanta;
        if (clock->after_quantum)
            clock->after_quantum(clock->quantum_context);
    }
    return HOST_VMU_CLOCK_OK;
}
