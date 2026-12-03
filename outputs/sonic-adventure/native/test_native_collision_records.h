static int collision_checks;
__declspec(dllexport) int jp_test_collision_records_checks(void){return collision_checks;}
__declspec(dllexport) int jp_test_collision_records(void){
    struct task *task=0;struct collision_shape shape={0};struct collision_work *c;
    int result=0,saved_redraw=frame_redrawing;Sint16 saved_edit=edit_mode;collision_checks=0;
#define CCHECK(x) do{if(!(x)){result=__LINE__;goto done;}collision_checks++;}while(0)
    CCHECK(collision_object_count==0 && collision_player_count==0);
    task=task_create(TASK_WORK,1,0);CCHECK(task!=0);
    shape.flags=SHAPE_SPHERE;collision_init(task,&shape,COLLISION_OBJECT,1,1);c=task->work->collision;
    CCHECK(c && c->owner==task && c->count==1 && c->kind==COLLISION_OBJECT);
    CCHECK(c->shapes!=&shape && (c->flags&COLLISION_OWN_SHAPES) && c->radius==25);
    { unsigned char bytes[4]={1,2,3,4};njMemCopy(bytes+1,bytes,3);CCHECK(bytes[0]==1 && bytes[1]==1 && bytes[2]==1 && bytes[3]==1); }
    c->shapes->radius=2;CCHECK(shape.radius==0); /* Deep copied shape. */
    c->shapes->center=(NJS_POINT3){3,4,0};collision_set_radius(c);
    CCHECK(c->radius>7.069f && c->radius<7.071f);
    c->shapes->flags=SHAPE_CAPSULE;c->shapes->size_y=3;collision_set_radius(c);
    CCHECK(c->radius>10.099f && c->radius<10.101f);
    c->hit=c;c->own_shape=2;c->hit_shape=3;c->flags|=COLLISION_HIT;
    frame_redrawing=1;edit_mode=0;collision_register(task->work);
    CCHECK(!collision_object_count && c->hit==c);
    frame_redrawing=0;edit_mode=1;collision_register(task->work);
    CCHECK(!collision_object_count && c->hit==c);
    edit_mode=0;collision_register(task->work);
    CCHECK(collision_object_count==1 && collision_objects[0]==c);
    CCHECK(!c->hit && c->own_shape==-1 && c->hit_shape==-1 && !(c->flags&COLLISION_HIT));
    for(int i=1;i<512;i++)collision_register(task->work);
    CCHECK(collision_object_count==512 && collision_objects[511]==c);
    c->hit=c;collision_register(task->work);CCHECK(collision_object_count==512 && !c->hit);
    collision_clear_lists();CCHECK(!collision_object_count);
    c->kind=COLLISION_PLAYER;collision_register(task->work);
    CCHECK(collision_player_count==1 && collision_players[0]==c);
    collision_clear_lists();
    { struct task_work empty={0};collision_register(&empty);CCHECK(!collision_object_count && !collision_player_count); }
done:
    collision_clear_lists();frame_redrawing=saved_redraw;edit_mode=saved_edit;
    if(task)task_destroy(task);
#undef CCHECK
    return result;
}
