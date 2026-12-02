#ifndef HOST_DISPLAY_SETTINGS_WIN32_H
#define HOST_DISPLAY_SETTINGS_WIN32_H

#include <stdint.h>
#include <stddef.h>

struct host_display_settings {
    uint32_t output_width, output_height;
    uint32_t render_percent, fps;
    uint32_t aspect_width, aspect_height;
    uint32_t texture_percent, hd_textures;
};

enum host_display_settings_status {
    HOST_DISPLAY_SETTINGS_OK,
    HOST_DISPLAY_SETTINGS_ARGUMENT,
    HOST_DISPLAY_SETTINGS_MISSING,
    HOST_DISPLAY_SETTINGS_FORMAT,
    HOST_DISPLAY_SETTINGS_IO,
};

/* A zero aspect pair fills the output. Texture percent zero is Texture Off. */
void host_display_settings_defaults(struct host_display_settings *settings);
/* Supply the full or relative settings filename. Read failures preserve the
 * output structure. Writes validate before creating a sibling temporary file. */
int host_display_settings_read(const wchar_t *path, struct host_display_settings *settings);
int host_display_settings_write(const wchar_t *path, const struct host_display_settings *settings);

#endif
