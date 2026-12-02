#ifndef HOST_VMU_CPU_TIMING_H
#define HOST_VMU_CPU_TIMING_H

#include <evmu/hw/evmu_cpu.h>

/* One running device owns the initially zero debt. Reset it when the
 * emulated session is reset. Time already spent on an instruction is repaid
 * before starting another one, including across oscillator changes. */
EVMU_RESULT host_vmu_cpu_advance_exact(EvmuCpu *cpu, EvmuTicks ns, EvmuTicks *debt_ns);

#endif
