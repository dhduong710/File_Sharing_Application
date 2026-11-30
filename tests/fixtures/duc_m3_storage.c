/* Real storage provider: a FIFO must fail validation without waiting for a writer. */
#include "db.h"
#include "resource.h"
#include "internal.h"
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 2 || db_init(argv[1]) != FSP_OK) return 1;
    Db *db = NULL;
    if (db_open(argv[1], &db) != FSP_OK) return 2;
    const char *stage = "0123456789abcdef0123456789abcdef.part";
    if (mkfifoat(storage_dir(db, true), stage, 0600)) return 3;
    char blob[33] = "unchanged";
    FspCode code = storage_promote(db, stage, 0, blob);
    struct stat st;
    int failed = code != FSP_IO_ERROR || blob[0] != 0 ||
        fstatat(storage_dir(db, true), stage, &st, 0) || !S_ISFIFO(st.st_mode);
    staging_discard(db, stage);
    db_close(db);
    if (failed) fprintf(stderr, "invalid staging object was not rejected cleanly\n");
    return failed;
}
