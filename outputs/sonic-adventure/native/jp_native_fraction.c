/* SDK njFraction tail-calls modff and retains its integer part in FracInt. */
#include <mathf.h>
#include <ninja.h>
Float FracInt;
Float njFraction(Float value) { return modff(value,&FracInt); }
