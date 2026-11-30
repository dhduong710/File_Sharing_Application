#include "db.h"
#include "dispatch.h"
#include "session.h"
#include "frame.h"
#include "net.h"
#include "audit.h"
#include "transfer.h"
#include "internal.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct { pthread_t thread; int fd,state; const char *data_dir; } Worker;
static Worker workers[FSP_CLIENT_MAX];
static pthread_mutex_t workers_lock=PTHREAD_MUTEX_INITIALIZER;
static int wake_pipe[2]={-1,-1};
static volatile sig_atomic_t stopping;
static void signal_stop(int signo) {
    (void)signo; int saved=errno; stopping=1;
    unsigned char byte=1; ssize_t ignored=write(wake_pipe[1],&byte,1); (void)ignored; errno=saved;
}
static void audit_summary(Db *db,const Session *s,const char *op,FspCode code,const char *path) {
    if (!db) return;
    AuditEvent event={.sid=s->sid,.uid=s->uid,.op=op,.path=path,.outcome=code==FSP_OK?"ok":"error",.code=code};
    if ((!strcmp(op,"LOGIN") || !strcmp(op,"REGISTER")) && code!=FSP_OK) event.uid=0;
    (void)audit_write(db,&event);
}
static void *serve(void *arg) {
    Worker *w=arg; Session session; Db *db=NULL;
    FspCode code=session_init(&session,w->fd);
    if (code==FSP_OK) code=db_open(w->data_dir,&db);
    bool logout=false; unsigned failed_logins=0;
    while (code==FSP_OK && !stopping) {
        Frame frame; FspCode why;
        IoResult io=frame_read(session.fd,&frame,&why,monotonic_ms()+(session.state==RECEIVING?FSP_PROGRESS_MS:FSP_IDLE_MS));
        if (io!=IO_OK) { code=why!=FSP_OK?why:io==IO_EOF?FSP_OK:FSP_IO_ERROR; break; }
        if (frame.kind==FSP_DATA) {
            code=transfer_data(&session,db,&frame); frame_free(&frame);
            if (code!=FSP_OK) break;
            continue;
        }
        Request request; cJSON *root=NULL;
        code=request_parse(&frame,&root,&request); frame_free(&frame);
        if (code!=FSP_OK) break;
        Reply reply={0}; code=dispatch(&session,db,&request,&reply);
        bool login_limit=!strcmp(request.op,"LOGIN") && code==FSP_AUTH_FAILED && ++failed_logins>=5;
        bool fatal=session.state==CLOSED && !(code==FSP_OK && !strcmp(request.op,"LOGOUT"));
        const char *audit_op=code==FSP_UNKNOWN_OP?"UNKNOWN":request.op[0]?request.op:"INVALID_REQUEST";
        const char *audit_path=NULL;
        if (code==FSP_OK) {
            const cJSON *entry=cJSON_GetObjectItemCaseSensitive(reply.data,"entry");
            const cJSON *path=entry?cJSON_GetObjectItemCaseSensitive(entry,"path"):cJSON_GetObjectItemCaseSensitive(request.args,"path");
            if (cJSON_IsString(path)) audit_path=path->valuestring;
        }
        if (strcmp(request.op,"LOG_LIST") && strcmp(request.op,"UPLOAD_COMMIT") && strcmp(request.op,"TRANSFER_ABORT") &&
            (code!=FSP_OK || (strcmp(request.op,"UPLOAD_INIT") && strcmp(request.op,"DOWNLOAD_INIT"))))
            audit_summary(db,&session,audit_op,code,audit_path);
        logout=code==FSP_OK && !strcmp(request.op,"LOGOUT");
        if (!fatal) io=reply_send(session.fd,request.rid,&reply);
        reply_free(&reply); cJSON_Delete(root);
        if (fatal || io!=IO_OK || logout || login_limit) break;
        if (session.state==SENDING && transfer_stream_download(&session,db)!=IO_OK) { code=FSP_IO_ERROR; break; }
        code=FSP_OK; /* Recoverable ERROR preserves the connection. */
    }
    if (!logout) audit_summary(db,&session,"DISCONNECT",code,NULL);
    transfer_record_failure(&session,db,code);
    transfer_cleanup(&session,db);
    session_release(&session); db_close(db);
    pthread_mutex_lock(&workers_lock);
    close(w->fd); w->fd=-1; w->state=2;
    pthread_mutex_unlock(&workers_lock);
    unsigned char byte=0; ssize_t ignored=write(wake_pipe[1],&byte,1); (void)ignored;
    return NULL;
}
static void reap(void) {
    for (unsigned i=0;i<FSP_CLIENT_MAX;++i) {
        pthread_mutex_lock(&workers_lock); bool finished=workers[i].state==2;
        pthread_mutex_unlock(&workers_lock);
        if (finished) {
            pthread_join(workers[i].thread,NULL);
            pthread_mutex_lock(&workers_lock); workers[i].state=0; pthread_mutex_unlock(&workers_lock);
        }
    }
}
static bool port_value(const char *text,uint16_t *out) {
    if (!*text || strspn(text,"0123456789")!=strlen(text) || strlen(text)>5) return false;
    unsigned long value=strtoul(text,NULL,10); if (value>65535) return false;
    *out=(uint16_t)value; return true;
}
int main(int argc,char **argv) {
    const char *host="127.0.0.1",*data_dir="./data"; uint16_t port=FSP_PORT;
    for (int i=1;i<argc;++i) {
        if (i+1>=argc) goto usage;
        if (!strcmp(argv[i],"--host")) host=argv[++i];
        else if (!strcmp(argv[i],"--data-dir")) data_dir=argv[++i];
        else if (!strcmp(argv[i],"--port")) { if (!port_value(argv[++i],&port)) goto usage; }
        else goto usage;
    }
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=htons(port)};
    if (inet_pton(AF_INET,host,&addr.sin_addr)!=1 || !*data_dir) goto usage;
    umask(0077);
    FspCode code=db_init(data_dir);
    if (code!=FSP_OK) { fprintf(stderr,"startup: %s\n",fsp_code_name(code)); return 1; }
    if (dispatch_init()!=FSP_OK) { fprintf(stderr,"startup: schema initialization failed\n"); return 1; }
    if (pipe(wake_pipe)) { perror("pipe"); dispatch_destroy(); return 1; }
    for (unsigned i=0;i<2;++i) {
        if (fcntl(wake_pipe[i],F_SETFL,O_NONBLOCK)<0 || fcntl(wake_pipe[i],F_SETFD,FD_CLOEXEC)<0) { perror("fcntl"); return 1; }
    }
    struct sigaction action={0}; action.sa_handler=signal_stop; sigemptyset(&action.sa_mask);
    sigaction(SIGINT,&action,NULL); sigaction(SIGTERM,&action,NULL);
    int listener=socket(AF_INET,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
    if (listener<0) { perror("socket"); return 1; }
    int reuse=1; setsockopt(listener,SOL_SOCKET,SO_REUSEADDR,&reuse,sizeof reuse);
    if (bind(listener,(struct sockaddr *)&addr,sizeof addr) || listen(listener,32)) { perror("listen"); close(listener); return 1; }
    socklen_t len=sizeof addr;
    if (getsockname(listener,(struct sockaddr *)&addr,&len)) { perror("getsockname"); return 1; }
    printf("READY %u\n",(unsigned)ntohs(addr.sin_port)); fflush(stdout);
    int exit_code=0;
    while (!stopping) {
        reap(); struct pollfd fds[2]={{.fd=listener,.events=POLLIN},{.fd=wake_pipe[0],.events=POLLIN}};
        int rc=poll(fds,2,-1);
        if (rc<0) { if (errno==EINTR) continue; exit_code=1; break; }
        if (fds[1].revents&POLLIN) { unsigned char bytes[128]; while (read(wake_pipe[0],bytes,sizeof bytes)>0) {} }
        if (stopping) break;
        reap();
        if (!(fds[0].revents&POLLIN)) continue;
        int fd=accept(listener,NULL,NULL);
        if (fd<0) { if (errno==EINTR || errno==EAGAIN || errno==EWOULDBLOCK) continue; perror("accept"); continue; }
        if (fcntl(fd,F_SETFD,FD_CLOEXEC)<0) { close(fd); continue; }
        pthread_mutex_lock(&workers_lock);
        unsigned slot=0; while (slot<FSP_CLIENT_MAX && workers[slot].state) ++slot;
        if (slot==FSP_CLIENT_MAX) close(fd);
        else {
            Worker *w=&workers[slot]; w->fd=fd; w->state=1; w->data_dir=data_dir;
            int error=pthread_create(&w->thread,NULL,serve,w);
            if (error) { fprintf(stderr,"pthread_create: %s\n",strerror(error)); close(fd); w->fd=-1; w->state=0; }
        }
        pthread_mutex_unlock(&workers_lock);
    }
    stopping=1; close(listener);
    pthread_mutex_lock(&workers_lock);
    for (unsigned i=0;i<FSP_CLIENT_MAX;++i) if (workers[i].state==1) shutdown(workers[i].fd,SHUT_RDWR);
    pthread_mutex_unlock(&workers_lock);
    for (unsigned i=0;i<FSP_CLIENT_MAX;++i) {
        pthread_mutex_lock(&workers_lock); bool exists=workers[i].state!=0; pthread_mutex_unlock(&workers_lock);
        if (exists) pthread_join(workers[i].thread,NULL);
    }
    close(wake_pipe[0]); close(wake_pipe[1]); dispatch_destroy(); return exit_code;
usage:
    fprintf(stderr,"Usage: fsp_server [--host IPv4] [--port 0..65535] [--data-dir PATH]\n"); return 2;
}
