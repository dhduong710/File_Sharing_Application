#include "db.h"
#include "internal.h"
#include "assets.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

struct Db { sqlite3 *sql; int root, blobs, staging; };
int storage_dir(Db *db, bool staging) { return staging?db->staging:db->blobs; }
static int instance_lock = -1;

FspCode sql_code(int rc) {
    switch (rc & 0xff) {
    case SQLITE_OK: case SQLITE_ROW: case SQLITE_DONE: return FSP_OK;
    case SQLITE_BUSY: case SQLITE_LOCKED: return FSP_SERVER_BUSY;
    case SQLITE_FULL: return FSP_NO_SPACE;
    case SQLITE_CONSTRAINT: return FSP_ALREADY_EXISTS;
    default: return FSP_IO_ERROR;
    }
}
sqlite3 *db_sql(Db *db) { return db->sql; }
FspCode sql_prepare(Db *db, const char *sql, sqlite3_stmt **stmt) {
    *stmt = NULL;
    return sql_code(sqlite3_prepare_v2(db->sql, sql, -1, stmt, NULL));
}
static FspCode execute(Db *db, const char *sql) {
    return sql_code(sqlite3_exec(db->sql, sql, NULL, NULL, NULL));
}
FspCode db_begin(Db *db) { return execute(db, "BEGIN IMMEDIATE"); }
FspCode db_commit(Db *db) { return execute(db, "COMMIT"); }
void db_rollback(Db *db) { (void)execute(db, "ROLLBACK"); }
void utc_now(char out[21]) {
    time_t now = time(NULL); struct tm tm;
    gmtime_r(&now, &tm); strftime(out, 21, "%Y-%m-%dT%H:%M:%SZ", &tm);
}
void db_close(Db *db) {
    if (!db) return;
    if (db->sql) sqlite3_close(db->sql);
    if (db->staging >= 0) close(db->staging);
    if (db->blobs >= 0) close(db->blobs);
    if (db->root >= 0) close(db->root);
    free(db);
}
FspCode db_open(const char *data_dir, Db **out) {
    *out = NULL;
    Db *db = calloc(1, sizeof *db);
    if (!db) return FSP_IO_ERROR;
    db->root = db->blobs = db->staging = -1;
    db->root = open(data_dir, O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (db->root < 0) goto fail;
    db->blobs = openat(db->root, "blobs", O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    db->staging = openat(db->root, "staging", O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (db->blobs < 0 || db->staging < 0) goto fail;
    /* SQLite NOFOLLOW also rejects symlinked parent components. Resolve the
     * already-open directory descriptor, rather than passing /proc's symlink
     * to SQLite or disabling its protection for app.db and its parents. */
    char descriptor[64], path[PATH_MAX + sizeof "/app.db"];
    snprintf(descriptor, sizeof descriptor, "/proc/self/fd/%d", db->root);
    ssize_t length = readlink(descriptor, path, PATH_MAX);
    if (length < 0 || length >= PATH_MAX) goto fail;
    memcpy(path + length, "/app.db", sizeof "/app.db");
    int rc = sqlite3_open_v2(path, &db->sql,
        SQLITE_OPEN_READWRITE|SQLITE_OPEN_CREATE|SQLITE_OPEN_NOFOLLOW, NULL);
    if (rc != SQLITE_OK) goto fail;
    sqlite3_busy_timeout(db->sql, FSP_DB_BUSY_MS);
    if (execute(db, "PRAGMA foreign_keys=ON; PRAGMA synchronous=FULL;") != FSP_OK) goto fail;
    *out = db; return FSP_OK;
fail:
    db_close(db); return FSP_IO_ERROR;
}

static bool blob_name(const char *s) {
    return strlen(s) == 32 && strspn(s, "0123456789abcdef") == 32;
}
static FspCode sweep(Db *db, int dirfd, bool staging) {
    DIR *dir = fdopendir(dup(dirfd));
    if (!dir) return FSP_IO_ERROR;
    FspCode code = FSP_OK; struct dirent *entry;
    errno = 0;
    while ((entry = readdir(dir))) {
        const char *name = entry->d_name;
        if (!strcmp(name,".") || !strcmp(name,"..")) continue;
        struct stat st;
        if (fstatat(dirfd, name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode)) {
            code=FSP_IO_ERROR; break;
        }
        bool remove = staging;
        if (!staging) {
            if (!blob_name(name)) { code=FSP_IO_ERROR; break; }
            sqlite3_stmt *q=NULL;
            code=sql_prepare(db,"SELECT 1 FROM resources WHERE blob_id=?",&q);
            if (code != FSP_OK) break;
            sqlite3_bind_text(q,1,name,-1,SQLITE_TRANSIENT);
            int rc=sqlite3_step(q); remove=rc==SQLITE_DONE;
            code=sql_code(rc); sqlite3_finalize(q);
            if (code != FSP_OK) break;
        }
        if (remove && unlinkat(dirfd,name,0)) { code=FSP_IO_ERROR; break; }
        errno = 0;
    }
    if (code==FSP_OK && errno) code=FSP_IO_ERROR;
    closedir(dir); return code;
}
static FspCode verify_blobs(Db *db) {
    sqlite3_stmt *q=NULL;
    FspCode code=sql_prepare(db,"SELECT blob_id,size FROM resources WHERE type='file'",&q);
    if (code != FSP_OK) return code;
    int rc;
    while ((rc=sqlite3_step(q))==SQLITE_ROW) {
        const char *name=(const char *)sqlite3_column_text(q,0);
        /* Reach fstat even if a damaged data directory contains a FIFO. */
        int fd=blob_name(name) ? openat(db->blobs,name,O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC) : -1;
        struct stat st;
        bool valid=fd>=0 && !fstat(fd,&st) && S_ISREG(st.st_mode) &&
                   st.st_size==sqlite3_column_int64(q,1);
        if (fd>=0) close(fd);
        if (!valid) { code=FSP_IO_ERROR; break; }
    }
    if (code==FSP_OK) code=sql_code(rc);
    sqlite3_finalize(q); return code;
}
FspCode db_init(const char *data_dir) {
    if (mkdir(data_dir,0700) && errno!=EEXIST) return FSP_IO_ERROR;
    int root=open(data_dir,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (root<0) return FSP_IO_ERROR;
    if (fchmod(root,0700)) { close(root); return FSP_IO_ERROR; }
    instance_lock=openat(root,"server.lock",O_CREAT|O_RDWR|O_NOFOLLOW|O_CLOEXEC,0600);
    if (instance_lock<0 || flock(instance_lock,LOCK_EX|LOCK_NB)) {
        if (instance_lock>=0) close(instance_lock);
        instance_lock=-1; close(root); return FSP_SERVER_BUSY;
    }
    const char *dirs[]={"blobs","staging"};
    for (size_t i=0;i<2;++i) {
        if (mkdirat(root,dirs[i],0700) && errno!=EEXIST) { close(root); return FSP_IO_ERROR; }
        int fd=openat(root,dirs[i],O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        if (fd<0) { close(root); return FSP_IO_ERROR; }
        int rc=fchmod(fd,0700); close(fd);
        if (rc) { close(root); return FSP_IO_ERROR; }
    }
    close(root);
    Db *db=NULL; FspCode code=db_open(data_dir,&db);
    if (code!=FSP_OK) return code;
    sqlite3_stmt *q=NULL;
    code=sql_prepare(db,"PRAGMA user_version",&q);
    int version=-1;
    if (code==FSP_OK && sqlite3_step(q)==SQLITE_ROW) version=sqlite3_column_int(q,0);
    sqlite3_finalize(q);
    if (version!=0 && version!=1) code=FSP_IO_ERROR;
    if (code==FSP_OK) code=execute(db,"PRAGMA journal_mode=WAL");
    if (code==FSP_OK) code=db_begin(db);
    if (code==FSP_OK) code=execute(db,fsp_core_sql);
    if (code==FSP_OK) code=execute(db,fsp_acl_sql);
    if (code==FSP_OK) code=execute(db,"PRAGMA user_version=1");
    if (code==FSP_OK) code=db_commit(db);
    if (code!=FSP_OK) db_rollback(db);
    if (code==FSP_OK) code=verify_blobs(db);
    if (code==FSP_OK) code=sweep(db,db->staging,true);
    if (code==FSP_OK) code=sweep(db,db->blobs,false);
    db_close(db); return code;
}
