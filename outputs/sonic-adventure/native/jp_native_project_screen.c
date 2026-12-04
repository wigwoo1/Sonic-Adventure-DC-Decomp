/* Native SDK screen projection. The qualified point transform supplies the
 * original FTRV/FIPR behavior; scalar operations retain instruction order. */
#include <ninja.h>
#include "jp_native_sprite_numeric.h"
extern NJS_SCREEN _nj_screen_;
extern Float _nj_scr_aspect_x_,_nj_scr_aspect_y_;
void njProjectScreen(NJS_MATRIX *matrix,NJS_POINT3 *point,NJS_POINT2 *screen)
{
    NJS_POINT3 transformed;
    Float inverse,x,y;
    njCalcPoint(matrix,point,&transformed);
    inverse=jp_sprite_divide(1.0F,transformed.z);
    x=jp_sprite_add(jp_sprite_multiply(jp_sprite_multiply(jp_sprite_multiply(
        _nj_screen_.dist,transformed.x),inverse),_nj_scr_aspect_x_),_nj_screen_.cx);
    y=jp_sprite_add(jp_sprite_multiply(jp_sprite_multiply(jp_sprite_multiply(
        _nj_screen_.dist,transformed.y),inverse),_nj_scr_aspect_y_),_nj_screen_.cy);
    screen->x=x;
    screen->y=y;
}
