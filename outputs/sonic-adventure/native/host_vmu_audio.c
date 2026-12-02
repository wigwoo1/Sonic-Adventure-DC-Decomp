#include "host_vmu_audio.h"

#include <string.h>

void host_vmu_audio_render(struct host_vmu_audio *audio, const EvmuBuzzer *buzzer,
                           int muted, float *output, uint32_t frames)
{
    const size_t count = EvmuBuzzer_pcmSamples(buzzer);
    const size_t rate = EvmuBuzzer_pcmFrequency(buzzer);
    if (!EvmuBuzzer_isActive(buzzer) || count == 0 || count > sizeof audio->source ||
        rate == 0 || rate > 384000) {
        audio->source_samples = 0;
        audio->phase = 0;
        memset(output, 0, (size_t)frames * HOST_VMU_AUDIO_CHANNELS * sizeof *output);
        return;
    }

    const uint8_t *source = EvmuBuzzer_pcmBuffer(buzzer);
    if (audio->source_samples != count || audio->source_rate != rate ||
        memcmp(audio->source, source, count)) {
        unsigned sum = 0;
        for (size_t i = 0; i < count; ++i)
            sum += source[i];
        audio->mean = (float)sum / (float)count;
        audio->source_samples = (uint32_t)count;
        audio->source_rate = (uint32_t)rate;
        audio->phase = 0;
        memcpy(audio->source, source, count);
    }

    const float gain = EvmuBuzzer_pcmGain(buzzer);
    const float amplitude = !muted && gain >= 0 && gain <= 1 ? gain * (0.20f / 128.0f) : 0.0f;
    const uint32_t period = audio->source_samples * HOST_VMU_AUDIO_RATE;
    uint32_t phase = audio->phase;
    for (uint32_t i = 0; i < frames; ++i) {
        const float sample = amplitude == 0.0f ? 0.0f :
            (audio->source[phase / HOST_VMU_AUDIO_RATE] - audio->mean) * amplitude;
        *output++ = sample;
        *output++ = sample;
        phase = (phase + audio->source_rate) % period;
    }
    audio->phase = phase;
}
