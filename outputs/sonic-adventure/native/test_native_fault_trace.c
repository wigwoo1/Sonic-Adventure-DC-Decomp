/* Read-only crash evidence; never handles/retries a faulting game operation. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
static HANDLE output=INVALID_HANDLE_VALUE;
static void *handler;
static void line(const char *s){DWORD written;if(output!=INVALID_HANDLE_VALUE){WriteFile(output,s,(DWORD)strlen(s),&written,0);FlushFileBuffers(output);}}
static void address(uint64_t pc){
    HMODULE module=0;char name[MAX_PATH]={0},buffer[512];
    GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS|GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,(const char *)(uintptr_t)pc,&module);
    if(module)GetModuleFileNameA(module,name,sizeof(name));
    const char *base=strrchr(name,'\\');base=base?base+1:name;
    snprintf(buffer,sizeof(buffer),"pc=%llx module=%s offset=%llx\n",(unsigned long long)pc,base,(unsigned long long)(pc-(uintptr_t)module));line(buffer);
}
static LONG CALLBACK trace(EXCEPTION_POINTERS *info){
    if(info->ExceptionRecord->ExceptionCode!=EXCEPTION_ACCESS_VIOLATION)return EXCEPTION_CONTINUE_SEARCH;
    char buffer[512];CONTEXT context=*info->ContextRecord;
    snprintf(buffer,sizeof(buffer),"access=%llu target=%llx rcx=%llx rdx=%llx r8=%llx r9=%llx\n",
        (unsigned long long)info->ExceptionRecord->ExceptionInformation[0],(unsigned long long)info->ExceptionRecord->ExceptionInformation[1],
        (unsigned long long)context.Rcx,(unsigned long long)context.Rdx,(unsigned long long)context.R8,(unsigned long long)context.R9);line(buffer);
    __try{
        for(unsigned i=0;i<24 && context.Rip;i++){
            address(context.Rip);DWORD64 image=0,establisher=0;void *data=0;
            PRUNTIME_FUNCTION entry=RtlLookupFunctionEntry(context.Rip,&image,0);
            if(entry)RtlVirtualUnwind(UNW_FLAG_NHANDLER,image,context.Rip,entry,&context,&data,&establisher,0);
            else{context.Rip=*(DWORD64 *)(uintptr_t)context.Rsp;context.Rsp+=8;}
        }
    }__except(EXCEPTION_EXECUTE_HANDLER){line("stack walk unavailable\n");}
    return EXCEPTION_CONTINUE_SEARCH;
}
__declspec(dllexport) int jp_fault_trace_begin(const wchar_t *path){
    if(handler || output!=INVALID_HANDLE_VALUE || !path)return 1;
    output=CreateFileW(path,GENERIC_WRITE,FILE_SHARE_READ,0,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,0);if(output==INVALID_HANDLE_VALUE)return 2;
    handler=AddVectoredExceptionHandler(1,trace);if(!handler){CloseHandle(output);output=INVALID_HANDLE_VALUE;return 3;}return 0;
}
__declspec(dllexport) void jp_fault_trace_end(void){if(handler)RemoveVectoredExceptionHandler(handler);handler=0;if(output!=INVALID_HANDLE_VALUE)CloseHandle(output);output=INVALID_HANDLE_VALUE;}
