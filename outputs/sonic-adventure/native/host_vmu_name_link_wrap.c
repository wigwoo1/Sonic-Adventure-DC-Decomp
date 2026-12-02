/* GNU linker wrapper for calls into the external GblObject name setter. */
#include <gimbal/meta/instances/gimbal_object.h>
#include <string.h>

void __real_GblObject_setName(GblObject *object, const char *name);

void __wrap_GblObject_setName(GblObject *object, const char *name)
{
    const GblStringRef *current = GblObject_name(object);
    if (current && name && strcmp(current, name) == 0) return;
    __real_GblObject_setName(object, name);
}
