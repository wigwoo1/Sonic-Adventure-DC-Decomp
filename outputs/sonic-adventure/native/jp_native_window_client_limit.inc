static BOOL resize_client(struct jp_window *window, unsigned width, unsigned height,
                          unsigned max_width, unsigned max_height)
{
    if (max_width && (width > max_width || height > max_height)) {
        const unsigned original_width = width;
        width = max_width;
        if (width * height > max_height * original_width) {
            width = original_width * max_height / height;
            height = max_height;
        } else {
            height = height * width / original_width;
        }
        if (!width) width = 1;
        if (!height) height = 1;
    }
    RECT rect = {0, 0, (LONG)width, (LONG)height};
    if (!AdjustWindowRect(&rect, WS_OVERLAPPEDWINDOW, FALSE)) return FALSE;
    return SetWindowPos(window->handle, NULL, 0, 0,
        rect.right - rect.left, rect.bottom - rect.top, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
}

JP_PACKET_API int jp_window_set_client_limit(struct jp_window *window, unsigned max_width,
                                           unsigned max_height, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !max_width || !max_height || max_width > 8192 || max_height > 8192)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    if (!resize_client(window, window->width, window->height, max_width, max_height))
        return fail(failure, JP_GPU_API, 0, HRESULT_FROM_WIN32(GetLastError()));
    window->max_client_width = max_width;
    window->max_client_height = max_height;
    return fail(failure, JP_GPU_OK, 0, S_OK);
}

JP_PACKET_API int jp_window_client_size(struct jp_window *window, unsigned *width, unsigned *height)
{
    if (!valid_window(window) || !width || !height) return JP_GPU_ARGUMENT;
    RECT client;
    if (!GetClientRect(window->handle, &client)) return JP_GPU_API;
    *width = (unsigned)(client.right - client.left);
    *height = (unsigned)(client.bottom - client.top);
    return JP_GPU_OK;
}
