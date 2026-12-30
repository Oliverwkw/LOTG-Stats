/* Trial builds only: shifts the wall clock by CLK_OFF seconds (LD_PRELOAD). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <time.h>
#include <sys/time.h>
#include <stdlib.h>
static long off(void){static long o=-1; if(o<0){char*e=getenv("CLK_OFF"); o=e?atol(e):0;} return o;}
int clock_gettime(clockid_t c, struct timespec*t){static int(*r)(clockid_t,struct timespec*); if(!r) r=dlsym(RTLD_NEXT,"clock_gettime"); int x=r(c,t); if(c==CLOCK_REALTIME) t->tv_sec+=off(); return x;}
time_t time(time_t*p){struct timespec t; clock_gettime(CLOCK_REALTIME,&t); if(p)*p=t.tv_sec; return t.tv_sec;}
int gettimeofday(struct timeval*v, void*z){struct timespec t; clock_gettime(CLOCK_REALTIME,&t); v->tv_sec=t.tv_sec; v->tv_usec=t.tv_nsec/1000; return 0;}
