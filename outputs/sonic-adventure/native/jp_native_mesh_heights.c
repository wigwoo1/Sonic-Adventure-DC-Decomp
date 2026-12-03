/* Native translation of mesh.src polygon_find_heights and its helpers.
 * Uses native-width mesh links. Constants and comparison order follow the
 * pinned assembly; libm normalization is not claimed bit-identical to FSRRA.
 */
#include <mathf.h>
#include "collision/mesh.h"
#include "collision/polygon.h"

struct collision_mesh *collision_mesh_list;

static float edge(const NJS_POINT3 *a, const NJS_POINT3 *b, float x, float z) {
    return (x-a->x)*(b->z-a->z) - (z-a->z)*(b->x-a->x);
}

static int test_height(struct height_query *q, struct polygon *p, int flags) {
    const NJS_POINT3 *a=&p->vertex[0], *b=&p->vertex[1], *c=&p->vertex[2];
    float first=edge(a,b,q->pos.x,q->pos.z);
    float second=edge(b,c,q->pos.x,q->pos.z);
    float third=edge(c,a,q->pos.x,q->pos.z);
    float bx,by,bz,cx,cy,cz,nx,ny,nz,plane,y,inv;
    struct surface *s;
    if (!(first*second>0.0f) || !(second*third>0.0f)) return 0;
    bx=b->x-a->x; by=b->y-a->y; bz=b->z-a->z;
    cx=c->x-a->x; cy=c->y-a->y; cz=c->z-a->z;
    nx=by*cz-bz*cy; ny=bz*cx-bx*cz; nz=bx*cy-by*cx;
    if (!(ny*ny>0.0001f)) return 0;
    plane=-(a->x*nx+a->y*ny+a->z*nz);
    y=-((q->pos.x*nx+q->pos.z*nz)+plane)/ny;
    if (y>q->pos.y) {
        s=&q->above;
        if (s->found && y>s->level) return 0;
    } else {
        s=&q->below;
        if (s->found && !(y>s->level)) return 0;
    }
    s->found=TRUE; s->flags=flags; s->level=y;
    inv=1.0f/sqrtf((nx*nx+ny*ny)+nz*nz);
    s->normal.x=nx*inv; s->normal.y=ny*inv; s->normal.z=nz*inv;
    s->ang_z=(Angle)(-atan2f(s->normal.x,s->normal.y)*10430.0f);
    s->ang_x=(Angle)(asinf(s->normal.z)*10430.0f);
    return 1;
}

Bool polygon_find_heights(struct height_query *q, NJS_OBJECT *object, Uint32 flags) {
    struct collision_mesh *m=collision_mesh_list;
    struct polygon *p;
    float lo,hi,dx,dy,dz,reach,distance;
    int backwards=0, found=0;
    (void)flags; /* The assembly reads the selected mesh's flags instead. */
    q->below.found=FALSE; q->above.found=FALSE;
    while (m && m->object!=object) m=m->next;
    if (!m) return FALSE;
    q->below.level=q->pos.y-220.0f;
    q->above.level=q->pos.y+220.0f;
    p=m->polygons; lo=q->pos.z-m->span; hi=q->pos.z+m->span;
    /* Empty native meshes are harmless; valid assembly inputs have polygons. */
    if (!p) return FALSE;
    if (lo>p->center.z) {
        if (m->last && m->last->center.z>hi) {
            do { p=p->next; } while (p && lo>p->center.z);
        } else { p=m->last; backwards=1; }
    }
    while (p) {
        if (backwards ? lo>p->center.z : !(hi>p->center.z)) break;
        reach=p->radius+900.0f;
        dx=p->center.x-q->pos.x; distance=dx*dx;
        if (!(distance>reach)) {
            dy=p->center.y-q->pos.y; distance=dy*dy+distance;
            if (!(distance>reach)) {
                dz=p->center.z-q->pos.z; distance=dz*dz+distance;
                if (!(distance>reach)) found |= test_height(q,p,m->flags);
            }
        }
        p=backwards?p->prev:p->next;
    }
    return found;
}
