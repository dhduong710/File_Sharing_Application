/* Real provider tests for Volume II 5.4; no mock DB/path/ACL implementation. */
#include "db.h"
#include "path.h"
#include "resource.h"
#include "fsp_context.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "line %d: %s\n", __LINE__, #expr); exit(1); \
} } while (0)

static int scalar(Db *db, const char *sql) {
    sqlite3_stmt *q = NULL;
    CHECK(sqlite3_prepare_v2(db_sql(db), sql, -1, &q, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(q) == SQLITE_ROW);
    int value = sqlite3_column_int(q, 0);
    CHECK(sqlite3_finalize(q) == SQLITE_OK);
    return value;
}

static void insert_user(Db *db) {
    CHECK(sqlite3_exec(db_sql(db),
        "INSERT INTO users(id,username,salt,password_hash,kdf_iterations,created_at) "
        "VALUES(1,'alice',zeroblob(16),zeroblob(32),600000,'2026-11-30T00:00:00Z')",
        NULL, NULL, NULL) == SQLITE_OK);
}

static void connection_settings(Db *db) {
    CHECK(scalar(db, "PRAGMA foreign_keys") == 1);
    CHECK(scalar(db, "PRAGMA synchronous") == 2);
    CHECK(scalar(db, "PRAGMA busy_timeout") == 3000);
    CHECK(scalar(db, "PRAGMA user_version") == 1);
    sqlite3_stmt *q = NULL;
    CHECK(sqlite3_prepare_v2(db_sql(db), "PRAGMA journal_mode", -1, &q, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(q) == SQLITE_ROW);
    CHECK(!strcmp((const char *)sqlite3_column_text(q, 0), "wal"));
    CHECK(sqlite3_finalize(q) == SQLITE_OK);
}

static void database_contract(Db *db, const char *directory) {
    Db *other = NULL;
    CHECK(db_open(directory, &other) == FSP_OK);
    CHECK(db_sql(db) != db_sql(other));
    connection_settings(db);
    connection_settings(other);
    namespace_lock();
    CHECK(db_begin(db) == FSP_OK);
    insert_user(db);
    CHECK(resource_create_root(db, 1) == FSP_OK);
    CHECK(!sqlite3_get_autocommit(db_sql(db)));
    CHECK(scalar(other, "SELECT count(*) FROM users") == 0);
    CHECK(resource_create_root(db, 1) == FSP_ALREADY_EXISTS);
    db_rollback(db);
    CHECK(scalar(db, "SELECT count(*) FROM users") == 0);
    CHECK(scalar(db, "SELECT count(*) FROM resources") == 0);
    CHECK(db_begin(db) == FSP_OK);
    insert_user(db);
    CHECK(resource_create_root(db, 1) == FSP_OK);
    CHECK(db_commit(db) == FSP_OK);
    CHECK(scalar(other, "SELECT count(*) FROM resources") == 1);
    Node root = {0};
    CHECK(node_root(db, 1, &root) == FSP_OK);
    CHECK(root.parent_id == 0 && root.version == 1 && root.name[0] == 0);
    namespace_unlock();
    db_close(other);
}

static void parent_contract(Db *db) {
    namespace_lock();
    CHECK(db_begin(db) == FSP_OK);
    insert_user(db);
    CHECK(resource_create_root(db, 1) == FSP_OK);
    CHECK(db_commit(db) == FSP_OK);
    Session session = {.uid = 1};
    CHECK(resolve(db, &session, "/", &session.cwd) == FSP_OK);
    const char *invalid[] = {"/missing/child", "/shared/child", "/shared"};
    const FspCode expected[] = {FSP_NOT_FOUND, FSP_INVALID_PATH, FSP_INVALID_PATH};
    for (size_t i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        ResourceRef parent, zero = {0};
        char name[256];
        memset(&parent, 0xa5, sizeof parent);
        memset(name, 0xa5, sizeof name);
        CHECK(resolve_parent(db, &session, invalid[i], &parent, name) == expected[i]);
        CHECK(memcmp(&parent, &zero, sizeof parent) == 0);
        CHECK(name[0] == 0);
    }
    ResourceRef parent;
    char name[256];
    CHECK(resolve_parent(db, &session, "/docs/", &parent, name) == FSP_OK);
    CHECK(parent.id == session.cwd.id && !strcmp(parent.path, "/"));
    CHECK(!strcmp(name, "docs"));
    namespace_unlock();
}

int main(int argc, char **argv) {
    CHECK(argc == 3);
    CHECK(db_init(argv[2]) == FSP_OK);
    Db *db = NULL;
    CHECK(db_open(argv[2], &db) == FSP_OK);
    if (!strcmp(argv[1], "database")) database_contract(db, argv[2]);
    else { CHECK(!strcmp(argv[1], "parent")); parent_contract(db); }
    db_close(db);
    return 0;
}
