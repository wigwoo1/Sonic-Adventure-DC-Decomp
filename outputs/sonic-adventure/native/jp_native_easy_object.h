#ifndef JP_NATIVE_EASY_OBJECT_H
#define JP_NATIVE_EASY_OBJECT_H
#include "jp_native_easy_sdk.h"
/* Both sorted registries borrow live caller-owned memory. One game thread owns
 * the scope; it owns a model scope until end. Do not mutate registered objects
 * during a draw. The complete reachable graph is checked before traversal.
 * limit caps expanded visits (shared subtrees count each time), up to 65536.
 * Errors: 100 arguments, 102 allocation, 103 unknown pointer, 104 scope,
 * 105 cycle, 106 visit/recursion/matrix capacity. Model errors pass through.
 * Geometry already committed before a model/transport error is caller-owned. */
__declspec(dllexport) int jp_easy_object_scope_begin(NJS_OBJECT *const *,size_t,
    const struct jp_easy_model_span *,size_t,size_t,size_t);
__declspec(dllexport) int jp_easy_object_scope_status(void);
__declspec(dllexport) int jp_easy_object_scope_end(void);
#endif
