#ifndef HOST_VMU_AUDIO_H
#define HOST_VMU_AUDIO_H

#include <evmu/hw/evmu_buzzer.h>
#include <stdint.h>

enum { HOST_VMU_AUDIO_RATE = 48000, HOST_VMU_AUDIO_CHANNELS = 2 };

struct host_vmu_audio {
    uint32_t phase;
    uint32_t source_rate;
    uint32_t source_samples;
    float mean;
    uint8_t source[EVMU_BUZZER_PCM_BUFFER_SIZE];
};

/* One zero-initialized state per audio stream. Sample the emulated buzzer on
 * its owner thread and emit frames of stereo float PCM. Muting preserves
 * playback phase. Inactive and flat signals produce digital silence. */
void host_vmu_audio_render(struct host_vmu_audio *audio, const EvmuBuzzer *buzzer,
                           int muted, float *output, uint32_t frames);

#endif
