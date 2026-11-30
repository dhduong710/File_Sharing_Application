/* Test-only LD_PRELOAD shim. Never linked into or loaded by production targets.
 * A disposable control file contains "point action". It is consumed once.
 * Failures cross the same libc/SQLite boundary as the real error. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER;
static ssize_t (*real_write)(int,const void *,size_t);
static int (*real_fsync)(int);
static int (*real_linkat)(int,const char *,int,const char *,int);
static int (*real_exec)(sqlite3 *,const char *,int (*)(void *,int,char **,char **),void *,char **);
static int (*real_step)(sqlite3_stmt *);
static void *(*real_json_object)(void);
static _Thread_local int fail_json_object;
__attribute__((constructor)) static void initialize(void) {
    real_write=dlsym(RTLD_NEXT,"write"); real_fsync=dlsym(RTLD_NEXT,"fsync");
    real_json_object=dlsym(RTLD_NEXT,"cJSON_CreateObject");
    real_linkat=dlsym(RTLD_NEXT,"linkat"); real_exec=dlsym(RTLD_NEXT,"sqlite3_exec"); real_step=dlsym(RTLD_NEXT,"sqlite3_step");
}
static int trigger(const char *point) {
    const char *control=getenv("FSP_TEST_CONTROL"); if (!control) return 0;
    pthread_mutex_lock(&gate);
    int fd=open(control,O_RDONLY|O_CLOEXEC); char input[160]={0},want[80],action[40];
    ssize_t n=fd<0?-1:read(fd,input,sizeof input-1); if (fd>=0) close(fd);
    if (n<=0 || sscanf(input,"%79s %39s",want,action)!=2 || strcmp(want,point)) { pthread_mutex_unlock(&gate); return 0; }
    unlink(control);
    char marker[4096]; snprintf(marker,sizeof marker,"%s.seen",control);
    fd=open(marker,O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0600);
    if (fd>=0) { (void)real_write(fd,point,strlen(point)); close(fd); }
    pthread_mutex_unlock(&gate);
    if (!strcmp(action,"crash")) _exit(86);
    if (!strcmp(action,"pause")) {
        snprintf(marker,sizeof marker,"%s.resume",control);
        for (unsigned i=0;i<3000 && access(marker,F_OK);++i) usleep(10000);
        return 0;
    }
    return !strcmp(action,"alloc")?ENOMEM:!strcmp(action,"ENOSPC")?ENOSPC:!strcmp(action,"EACCES")?EACCES:EIO;
}
static int classify(int fd) {
    char link[64],path[4096]; snprintf(link,sizeof link,"/proc/self/fd/%d",fd);
    ssize_t n=readlink(link,path,sizeof path-1); if (n<0) return 0; path[n]=0;
    if (strstr(path,"/staging/") && strstr(path,".part")) return 1;
    size_t len=strlen(path); if (len>=6 && !strcmp(path+len-6,"/blobs")) return 2;
    return 0;
}
ssize_t write(int fd,const void *buf,size_t count) {
    int type=classify(fd),error=type==1?trigger("stage_write"):0;
    if (error) { errno=error; return -1; }
    ssize_t n=real_write(fd,buf,count);
    if (n>=0 && type==1) (void)trigger("stage_written");
    return n;
}
int fsync(int fd) {
    int type=classify(fd),error=type?trigger(type==1?"stage_sync":"blob_sync"):0;
    if (error) { errno=error; return -1; }
    int rc=real_fsync(fd);
    if (!rc && type) (void)trigger(type==1?"stage_synced":"blob_synced");
    return rc;
}
int linkat(int oldfd,const char *old,int newfd,const char *new,int flags) {
    int error=trigger("blob_link"); if (error) { errno=error; return -1; }
    int rc=real_linkat(oldfd,old,newfd,new,flags);
    if (!rc) (void)trigger("blob_linked");
    return rc;
}
int sqlite3_exec(sqlite3 *db,const char *sql,int (*cb)(void *,int,char **,char **),void *arg,char **error) {
    int commit=!strcmp(sql,"COMMIT"),failure=commit?trigger("commit_before"):0;
    if (failure) return failure==ENOSPC?SQLITE_FULL:SQLITE_IOERR;
    int rc=real_exec(db,sql,cb,arg,error);
    if (commit && rc==SQLITE_OK && trigger("commit_after")==ENOMEM) fail_json_object=1;
    return rc;
}
int sqlite3_step(sqlite3_stmt *stmt) {
    int rc=real_step(stmt); const char *sql=sqlite3_sql(stmt);
    if (rc==SQLITE_DONE && sql && !strncmp(sql,"INSERT INTO resources",21) && trigger("insert_after")==ENOMEM) fail_json_object=1;
    if (rc==SQLITE_DONE && sql && !strncmp(sql,"UPDATE resources SET parent_id",30) && trigger("mutation_staged")==ENOMEM) fail_json_object=1;
    return rc;
}

void *cJSON_CreateObject(void) {
    if (fail_json_object) { fail_json_object=0; return NULL; }
    return real_json_object();
}
