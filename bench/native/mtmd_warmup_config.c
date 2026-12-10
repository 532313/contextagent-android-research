/* Study-only configuration adapter. Pinned to llama.cpp19cce691/GenieX0.10.0.
 * Changes allocation warmup only, never image pixels, weights, or encoder math.
 * Used through LD_PRELOAD only in explicitly marked standalone test processes.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mtmd.h"

struct mtmd_context_params mtmd_context_params_default(void) {
    typedef struct mtmd_context_params (*factory_fn)(void);
    const char *library=getenv("CONTEXTAGENT_MTMD_LIBRARY");
    if(!library){fprintf(stderr,"CONFIG_ADAPTER_ERROR: missing pinned library path\n");abort();}
    void *handle=dlopen(library,RTLD_NOW|RTLD_NOLOAD);
    if(!handle){fprintf(stderr,"CONFIG_ADAPTER_ERROR: original library not already loaded: %s\n",dlerror());abort();}
    factory_fn original=(factory_fn)dlsym(handle,"mtmd_context_params_default");
    if(!original || original==mtmd_context_params_default){fprintf(stderr,"CONFIG_ADAPTER_ERROR: invalid original factory\n");abort();}
    struct mtmd_context_params value=original();
    dlclose(handle);
    const char *flag=getenv("CONTEXTAGENT_DISABLE_VISION_WARMUP");
    if(flag && strcmp(flag,"1")==0){
        if(value.n_threads!=4 || value.image_min_tokens!=-1 || value.image_max_tokens!=-1 || value.batch_max_tokens!=1024){
            fprintf(stderr,"CONFIG_ADAPTER_ERROR: pinned defaults mismatch\n");abort();
        }
        value.warmup=false;
        fprintf(stderr,"CONFIG_ADAPTER: vision warmup disabled; all other defaults unchanged; struct_bytes=%zu\n",sizeof(value));
    }
    return value;
}
