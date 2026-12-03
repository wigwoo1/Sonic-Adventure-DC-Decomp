/* Included only in the private original world translation unit, so fixture
 * setup/restoration uses the actual static owner rather than substitute APIs. */
static int ground_checks;
__declspec(dllexport) int jp_test_ground_world_checks(void){return ground_checks;}
__declspec(dllexport) int jp_test_ground_world(void){
    struct world_object saved_objects[WORLD_OBJECTS],saved_added[ADDED],saved_near[NEAR_ADDED];
    struct land_entry saved_land[NEAR_LAND];
    struct land_table *saved_table=world_land,table={0};
    struct collision_mesh *saved_mesh=collision_mesh_list,mesh={0};
    int saved_enabled=world_land_enabled,saved_na=world_near_added_count,saved_nl=world_near_land_count;
    Sint16 saved_count=world_count,saved_ac=world_added_count;
    NJS_MODEL model={0};NJS_OBJECT object={0};struct polygon polygon={0};
    struct land_entry entry={0};struct angles slope={0};
    struct task task={0};struct task_work work={0};struct task_force force={0};
    int result=0;float height;ground_checks=0;
    memcpy(saved_objects,world_objects,sizeof(saved_objects));memcpy(saved_added,world_added,sizeof(saved_added));
    memcpy(saved_near,world_near_added,sizeof(saved_near));memcpy(saved_land,world_near_land,sizeof(saved_land));
#define GW_CHECK(x) do{if(!(x)){result=__LINE__;goto done;}ground_checks++;}while(0)
    world_added_count=world_near_added_count=world_near_land_count=world_count=0;
    world_land=0;world_land_enabled=TRUE;collision_mesh_list=&mesh;
    object.model=&model;object.scl[0]=object.scl[1]=object.scl[2]=1;model.r=100;
    polygon.vertex[0]=(NJS_POINT3){-20,3,-20};polygon.vertex[1]=(NJS_POINT3){0,3,20};polygon.vertex[2]=(NJS_POINT3){20,3,-20};
    polygon.center=(NJS_POINT3){0,3,0};polygon.radius=1000;
    mesh.object=&object;mesh.flags=WORLD_SOLID;mesh.polygons=mesh.last=&polygon;mesh.span=40;
    task.work=&work;task.force=&force;
    slope.x=123;slope.z=456;height=ground_below(0,10,0,&slope);
    GW_CHECK(height==-GROUND_FAR && !slope.x && !slope.z);
    world_add(WORLD_SOLID,&task,&object);GW_CHECK(work.flags&WORLD_TESTED);
    world_collect_all();GW_CHECK(world_count==1 && world_objects[0].owner==&task);
    height=ground_below(0,10,0,&slope);GW_CHECK(height==3 && !slope.x && !slope.z);
    force.speed.y=2;height=ground_below(0,10,0,&slope);GW_CHECK(height==5);
    height=ground_below(0,4,0,&slope);GW_CHECK(height==-GROUND_FAR);
    height=ground_below(500,10,0,&slope);GW_CHECK(height==-GROUND_FAR && world_count==0);
    world_added[0].flags=WORLD_WATER;world_collect_all();
    GW_CHECK(ground_below(0,10,0,&slope)==-GROUND_FAR);
    world_added_count=0;entry.object=&object;entry.flags=WORLD_SOLID;entry.radius=100;
    entry.center=(NJS_POINT3){0,3,0};table.entries=&entry;table.count=1;world_land=&table;
    world_collect_all();GW_CHECK(world_count==1 && !world_objects[0].owner);
    GW_CHECK(ground_below(0,10,0,&slope)==3); /* Land ignores moving-task force. */
#ifdef JP_TEST_EVENT_PATHS
    {
        struct event_path_point points[2]={{0},{0}};struct event_path path={2,points};
        points[0].pos=(NJS_POINT3){0,10,0};points[1].pos=(NJS_POINT3){2,10,2};
        event_alloc(&work);event_paths_add(&work,&path,0.25f,0);
        event_paths_step(&work);GW_CHECK(work.pos.y==3 && work.ang.x==0 && work.ang.z==0);
        event_paths_step(&work);GW_CHECK(work.pos.x==0.5f && work.pos.z==0.5f && work.pos.y==3);
        event_free(&work);
    }
#endif
    world_land_enabled=FALSE;world_collect_all();GW_CHECK(world_count==0);
    GW_CHECK(ground_below(0,10,0,&slope)==-GROUND_FAR);
done:
#ifdef JP_TEST_EVENT_PATHS
    if(work.event)event_free(&work);
#endif
    memcpy(world_objects,saved_objects,sizeof(saved_objects));memcpy(world_added,saved_added,sizeof(saved_added));
    memcpy(world_near_added,saved_near,sizeof(saved_near));memcpy(world_near_land,saved_land,sizeof(saved_land));
    world_land=saved_table;world_land_enabled=saved_enabled;world_count=saved_count;world_added_count=saved_ac;
    world_near_added_count=saved_na;world_near_land_count=saved_nl;collision_mesh_list=saved_mesh;
#undef GW_CHECK
    return result;
}
