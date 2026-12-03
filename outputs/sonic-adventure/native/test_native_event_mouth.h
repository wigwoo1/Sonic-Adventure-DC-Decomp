/* Native fixture included after original mouth helpers, sharing their owner. */
static int mouth_checks;
__declspec(dllexport) int jp_test_event_mouth_checks(void){return mouth_checks;}
__declspec(dllexport) int jp_test_event_mouth(void){
    struct task *task=task_create(TASK_WORK,1,0);struct task_work *w=0;
    struct event_mouth *m;struct event_mouth_key *keys;
    char bytes[2]={0};int result=0;mouth_checks=0;
#define MCHECK(x) do{if(!(x)){result=__LINE__;goto done;}mouth_checks++;}while(0)
    MCHECK(task!=0);w=task->work;event_alloc(w);m=&w->event->mouth;
    event_mouth_step(w);MCHECK(!m->steps && !m->timer);
    /* Decode bytes without selecting scripts: this covers signed-char mapping
     * without ever indexing outside the actual 31-element script table. */
    for(int code=1;code<256;code++){
        int expected=(signed char)code;
        if(code>='A' && code<='Z')expected=code-'A';
        else if(code>='a' && code<='z')expected=code-'a'+26;
        else if(code=='0')expected=-1;
        bytes[0]=(char)code;m->text=bytes;
        MCHECK(mouth_next_script(w)==expected && m->text==bytes+1);
        MCHECK(mouth_next_script(w)==0 && !m->text);
    }
    event_mouth_start(w,"C0");MCHECK(m->steps==1 && !m->timer && !m->shape && !m->next_shape);
    event_mouth_step(w);keys=event_mouth_scripts[2];
    MCHECK(m->script==keys+1 && m->steps==keys[0].steps && m->next_shape==keys[0].shape);
    /* Verify each key holds for its duration, then becomes the visible shape.
     * Script data remains private and is not embedded in this fixture. */
    for(int i=0;keys[i].steps;i++){
        int duration=keys[i].steps;
        for(int t=1;t<duration;t++){
            event_mouth_step(w);MCHECK(m->timer==t && m->steps==duration);
        }
        event_mouth_step(w);MCHECK(m->shape==keys[i].shape && !m->timer);
    }
    MCHECK(!m->steps && !m->script && !m->text); /* '0' stops at script end. */
    event_mouth_step(w);MCHECK(!m->steps);
    event_mouth_start(w,"D");event_mouth_step(w);
    { int steps=m->steps,timer=m->timer;const struct event_mouth_key *script=m->script;
      event_mouth_start(w,"E0");MCHECK(m->steps==steps && m->timer==timer && m->script==script); }
    event_mouth_stop(w);MCHECK(!m->text && !m->script && !m->steps);
    event_mouth_stop(w);event_mouth_step(w);MCHECK(!m->steps);
done:
    if(task)task_destroy(task);
#undef MCHECK
    return result;
}
