/* Included once in the existing motion owner translation unit. No second
 * registry, default snapshot, token allocator or lifetime is introduced. */
int jp_motions_acquire_span(const void *address,size_t bytes,uint32_t kind,
    struct jp_motion_view *out)
{
    int rc=access_owner();if(rc)return rc;
    uintptr_t at=(uintptr_t)address;
    if(!at||!bytes||bytes>UINTPTR_MAX-at||kind>JP_MOTION_TEXLIST||
       !output_valid(out,sizeof *out))return result(JP_MOTION_ARGUMENT);
    struct motion_item *found=NULL;uint32_t bank_found=0;
    for(uint32_t bank=0;bank<JP_MOTION_BANK_COUNT;bank++){
        for(uint32_t i=0;i<store.count[bank];i++){
            struct motion_item *e=&store.items[store.first[bank]+i].item;
            uintptr_t start=(uintptr_t)e->data;
            if(e->kind!=kind||!e->host_element||at<start)continue;
            size_t offset=at-start;
            if(offset>=e->host_bytes||bytes>e->host_bytes-offset||
               offset%e->host_element||bytes%e->host_element)continue;
            /* Refuse ambiguous provenance even if one bank is not ready. */
            if(found)return result(JP_MOTION_IDENTITY);
            found=e;bank_found=bank;
        }
    }
    if(!found)return result(JP_MOTION_NOT_FOUND);
    return jp_motions_acquire(bank_found,found->name,out);
}
