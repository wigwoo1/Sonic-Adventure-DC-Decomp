/* SDK byte copy, forward one byte at a time, including forward overlap.
 * The SDK requires a positive count. Native nonpositive counts are ignored
 * rather than reproducing the console's wraparound overrun. */
#include <ninja.h>
void njMemCopy(void *dst,const void *src,Sint32 num){
    unsigned char *out=dst;const unsigned char *in=src;
    for(Sint32 i=0;i<num;i++)out[i]=in[i];
}
