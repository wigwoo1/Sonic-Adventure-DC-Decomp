"""Generate an opt-in timed CPU entry point from the pinned local libevmu source."""

import argparse
import hashlib
from pathlib import Path


CPU_SOURCE_SHA256 = '131ccddee1368d05817b3d60ece04cd1d6555437943f559cee00512b8acb59c6'


def replace_once(source, original, replacement):
    if source.count(original) != 1:
        raise ValueError(f'Unexpected libevmu timing structure: {original!r}')
    return source.replace(original, replacement, 1)


def generate(source_path, output):
    source = source_path.read_text(encoding='utf-8')
    if hashlib.sha256(source.encode('utf-8')).hexdigest() != CPU_SOURCE_SHA256:
        raise ValueError('libevmu CPU source does not match the pinned timing baseline')

    begin = source.index('static EVMU_RESULT EvmuCpu_IBehavior_update_(')
    end = source.index('static GBL_RESULT EvmuCpu_IBehavior_reset_(', begin)
    update = source[begin:end]
    update = replace_once(
        update, 'static EVMU_RESULT EvmuCpu_IBehavior_update_(EvmuIBehavior* pIBehav, EvmuTicks ticks)',
        'EVMU_RESULT host_vmu_cpu_advance_exact(EvmuCpu *pSelf, EvmuTicks ticks, EvmuTicks *debt_ns)')
    update = replace_once(update, '    EvmuCpu*     pSelf    = EVMU_CPU(pIBehav);\n', '')
    update = replace_once(update, 'EvmuPeripheral_device(EVMU_PERIPHERAL(pIBehav))',
                          'EvmuPeripheral_device(EVMU_PERIPHERAL(pSelf))')
    update = replace_once(
        update, '    double time = 0.0;\n    double deltaTime = (double)ticks / 1000000000.0;\n\n'
        '    EvmuIBehavior_update(EVMU_IBEHAVIOR(pDevice->pGamepad), ticks);\n\n'
        '    while(time < deltaTime) {',
        '''    GBL_CTX_VERIFY_ARG(debt_ns);
    GBL_CTX_VERIFY_CALL(EvmuIBehavior_update(EVMU_IBEHAVIOR(pDevice->pGamepad), ticks));
    if (ticks <= *debt_ns) {
        *debt_ns -= ticks;
        GBL_CTX_DONE();
    }
    ticks -= *debt_ns;
    *debt_ns = 0;

    while (ticks) {''')
    update = replace_once(update,
                          'const double cycleTime = EvmuClock_systemSecsPerCycle(pDevice->pClock);',
                          '''const EvmuTicks cycle_ns = EvmuClock_systemTicksPerCycle(pDevice->pClock);
        GBL_CTX_VERIFY(cycle_ns != 0, GBL_RESULT_ERROR_OUT_OF_RANGE, "VMU clock period is zero");''')
    update = replace_once(update,
                          '''        const double cpuTime = cycles * cycleTime;
        time += cpuTime;
        if(!hold)
            EvmuIBehavior_update(EVMU_IBEHAVIOR(pDevice->pLcd), cpuTime*1000000.0);''',
                          '''        const EvmuTicks spent_ns = cycles * cycle_ns;
        if (!hold)
            EvmuIBehavior_update(EVMU_IBEHAVIOR(pDevice->pLcd), spent_ns / 1000);
        if (spent_ns >= ticks) {
            *debt_ns = spent_ns - ticks;
            break;
        }
        ticks -= spent_ns;''')
    result = '#include "host_vmu_cpu_timing.h"\n' + source[:end] + update + source[end:]
    output.write_text(result, encoding='utf-8', newline='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cpu_source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    generate(args.cpu_source, args.output)
