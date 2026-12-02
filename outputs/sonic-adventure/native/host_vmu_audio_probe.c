/* Program original Timer 1 tones from the emulated CPU and verify the native PCM sink. */
#include "host_vmu_audio.h"
#include "host_vmu_clock.h"
#include "jp_native_audio.h"

#include <evmu/hw/evmu_address_space.h>
#include <evmu/hw/evmu_cpu.h>
#include <evmu/hw/evmu_flash.h>
#include <evmu/hw/evmu_isa.h>
#include <evmu/hw/evmu_ram.h>
#include <evmu/hw/evmu_sfr.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#define MOVE(address, value) (EVMU_OPCODE_MOV | ((address) >> 8)), ((address) & 255), (value)
#define START_TONE(reload, compare) \
    MOVE(EVMU_ADDRESS_SFR_T1CNT, 0), \
    MOVE(EVMU_ADDRESS_SFR_P1, 0), \
    MOVE(EVMU_ADDRESS_SFR_P1DDR, EVMU_SFR_P1DDR_P17DDR_MASK), \
    MOVE(EVMU_ADDRESS_SFR_P1FCR, EVMU_SFR_P1FCR_P17FCR_MASK), \
    MOVE(EVMU_ADDRESS_SFR_T1LR, reload), MOVE(EVMU_ADDRESS_SFR_T1LC, compare), \
    MOVE(EVMU_ADDRESS_SFR_T1CNT, EVMU_SFR_T1CNT_T1LRUN_MASK | EVMU_SFR_T1CNT_ELDT1C_MASK)

enum { START = 0x400, FRAMES = HOST_VMU_AUDIO_RATE / 250, TIMEOUT_MS = 5000 };
_Static_assert(HOST_VMU_QUANTUM_NS == 4000000, "PCM block duration must match the VMU quantum");
static const uint8_t tone_a[] = {START_TONE(244, 250), EVMU_OPCODE_BR, (uint8_t)-2};
static const uint8_t tone_b[] = {START_TONE(238, 247), EVMU_OPCODE_BR, (uint8_t)-2};
static const uint8_t stop[] = {MOVE(EVMU_ADDRESS_SFR_T1CNT, 0), EVMU_OPCODE_BR, (uint8_t)-2};

static int load_guest(EvmuDevice *device, const uint8_t *program, size_t size)
{
    size_t length = size;
    if (!GBL_RESULT_SUCCESS(EvmuFlash_writeBytes(device->pFlash, START, program, &length)) || length != size)
        return 0;
    EvmuCpu_setPc(device->pCpu, START);
    return 1;
}

static int verify_tone(EvmuBuzzer *buzzer, unsigned expected)
{
    uint16_t period;
    uint8_t split;
    EvmuBuzzer_tone(buzzer, &period, &split);
    if (!expected)
        return !EvmuBuzzer_isActive(buzzer);
    return EvmuBuzzer_isActive(buzzer) && period == expected && split == expected / 2 &&
           EvmuBuzzer_pcmSamples(buzzer) == expected && EvmuBuzzer_pcmFrequency(buzzer) == 5464;
}

static uint64_t hash_pcm(uint64_t hash, const float *data, size_t bytes)
{
    const uint8_t *raw = (const uint8_t *)data;
    for (size_t i = 0; i < bytes; ++i)
        hash = (hash ^ raw[i]) * UINT64_C(1099511628211);
    return hash;
}

static int verify_phase(const struct host_vmu_audio *audio, const EvmuBuzzer *buzzer)
{
    struct host_vmu_audio whole = *audio, blocks = *audio, mute = *audio;
    float a[2 * FRAMES], b[2 * FRAMES], silent[2 * FRAMES];
    host_vmu_audio_render(&whole, buzzer, 0, a, FRAMES);
    host_vmu_audio_render(&blocks, buzzer, 0, b, 21);
    host_vmu_audio_render(&blocks, buzzer, 0, b + 42, FRAMES - 21);
    host_vmu_audio_render(&mute, buzzer, 1, silent, FRAMES);
    for (unsigned i = 0; i < 2 * FRAMES; ++i)
        if (silent[i] != 0.0f)
            return 0;
    return !memcmp(a, b, sizeof a) && whole.phase == blocks.phase && mute.phase == whole.phase;
}

static int render_tones(EvmuDevice *device, FILE *pcm)
{
    const struct {
        const uint8_t *program;
        size_t size;
        unsigned quanta;
        unsigned period;
    } segments[] = {{tone_a, sizeof tone_a, 50, 12}, {stop, sizeof stop, 25, 0},
                    {tone_b, sizeof tone_b, 50, 18}, {stop, sizeof stop, 25, 0}};
    uint64_t timestamp = 0;
    uint64_t hash = UINT64_C(14695981039346656037);
    unsigned submitted = 0;
    struct host_vmu_clock clock;
    struct host_vmu_audio audio = {0};
    host_vmu_clock_start(&clock, timestamp);

    for (unsigned i = 0; i < sizeof segments / sizeof *segments; ++i) {
        if (!load_guest(device, segments[i].program, segments[i].size))
            return 0;
        for (unsigned block = 0; block < segments[i].quanta; ++block) {
            timestamp += HOST_VMU_QUANTUM_NS;
            if (host_vmu_clock_advance(&clock, device, timestamp) != HOST_VMU_CLOCK_OK ||
                !verify_tone(device->pBuzzer, segments[i].period)) {
                fprintf(stderr, "Guest tone or clock failed in segment %u block %u\n", i, block);
                return 0;
            }
            if (block == 0 && segments[i].period && !verify_phase(&audio, device->pBuzzer))
                return 0;
            float samples[2 * FRAMES];
            host_vmu_audio_render(&audio, device->pBuzzer, 0, samples, FRAMES);
            if (fwrite(samples, sizeof samples, 1, pcm) != 1 ||
                jp_audio_submit(samples, FRAMES) != JP_AUDIO_OK)
                return 0;
            hash = hash_pcm(hash, samples, sizeof samples);
            submitted += FRAMES;
        }
        printf("segment period=%u frames=%u\n", segments[i].period, segments[i].quanta * FRAMES);
    }

    struct jp_audio_info info;
    if (jp_audio_drain(TIMEOUT_MS) != JP_AUDIO_OK || jp_audio_snapshot(&info) != JP_AUDIO_OK ||
        info.rate != HOST_VMU_AUDIO_RATE || info.session_muted != 1 ||
        info.submitted != submitted || info.consumed != submitted || info.queued_frames != 0 ||
        info.discarded != 0 || info.clipped_samples != 0 || !info.events ||
        info.clock_position < info.last_user_frame || info.source_hash != hash)
        return 0;
    printf("WASAPI consumed=%" PRIu64 " hash=%016" PRIx64 " events=%" PRIu64 " muted=%u\n",
           info.consumed, info.source_hash, info.events, (unsigned)info.session_muted);
    return 1;
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 2)
        return 2;
    FILE *pcm = _wfopen(argv[1], L"wb");
    if (!pcm)
        return 1;
    EvmuDevice *device = GBL_OBJECT_NEW(EvmuDevice);
    const struct jp_audio_config config = {
        .bytes = sizeof config, .rate = HOST_VMU_AUDIO_RATE, .capacity_frames = 65536,
        .latency_ms = 40, .timeout_ms = TIMEOUT_MS, .muted = 1, .gain = 1.0f
    };
    int passed = 0;
    if (device &&
        GBL_RESULT_SUCCESS(EvmuRam_setProgramSrc(device->pRam, EVMU_PROGRAM_SRC_FLASH_BANK_0)) &&
        GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_OCR, 0)) &&
        GBL_RESULT_SUCCESS(EvmuRam_writeData(device->pRam, EVMU_ADDRESS_SFR_IE, 0))) {
        const int result = jp_audio_open(&config);
        if (result == JP_AUDIO_OK)
            passed = render_tones(device, pcm);
        else
            fprintf(stderr, "WASAPI open status %d\n", result);
        if (jp_audio_close(TIMEOUT_MS) != JP_AUDIO_OK)
            passed = 0;
    }
    if (device)
        GBL_UNREF(device);
    if (fclose(pcm))
        passed = 0;
    return passed ? 0 : 1;
}
