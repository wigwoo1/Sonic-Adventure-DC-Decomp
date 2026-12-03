/* Include only in the original bitmap queue translation unit.
 * Drop every pending occurrence before its borrowed bitmap storage is freed.
 * Preserve the order and ownership of every other queued window. */
void jp_bitmap_cancel_pending(struct bitmap *bitmap)
{
    int kept=0;
    for(int i=0;i<texture_queue_count;i++)
        if(texture_queue[i]!=bitmap)texture_queue[kept++]=texture_queue[i];
    for(int i=kept;i<texture_queue_count;i++)texture_queue[i]=0;
    texture_queue_count=kept;
}
