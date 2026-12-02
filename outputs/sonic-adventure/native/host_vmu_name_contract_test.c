#include <gimbal/meta/instances/gimbal_object.h>
#include <stdio.h>
#include <string.h>

void __real_GblObject_setName(GblObject *object, const char *name);

static int verify_names(GblObject *object, GblObject *baseline)
{
    GblObject_setName(object, "test lcd");
    const GblStringRef *first = GblObject_name(object);
    if (!first || strcmp(first, "test lcd")) return 0;

    const char duplicate[] = "test lcd";
    GblObject_setName(object, duplicate);
    if (GblObject_name(object) != first) return 0;

    GblObject_setName(object, "renamed lcd");
    const GblStringRef *changed = GblObject_name(object);
    if (!changed || strcmp(changed, "renamed lcd")) return 0;

    __real_GblObject_setName(baseline, "renamed lcd");
    __real_GblObject_setName(baseline, NULL);
    GblObject_setName(object, NULL);
    const GblStringRef *original = GblObject_name(baseline);
    const GblStringRef *wrapped = GblObject_name(object);
    if (!original || !wrapped) return original == wrapped;
    return strcmp(original, wrapped) == 0;
}

int main(void)
{
    GblObject *object = GBL_OBJECT_NEW(GblObject);
    GblObject *baseline = GBL_OBJECT_NEW(GblObject);
    int passed = object && baseline && verify_names(object, baseline);
    GBL_UNREF(object);
    GBL_UNREF(baseline);
    if (passed) puts("Initial name, duplicate name, rename and null-name parity passed.");
    return passed ? 0 : 1;
}
