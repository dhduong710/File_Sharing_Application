CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 username TEXT NOT NULL UNIQUE COLLATE BINARY
   CHECK(length(username) BETWEEN 3 AND 32
         AND username NOT GLOB '*[^a-z0-9_]*'),
 salt BLOB NOT NULL CHECK(length(salt)=16),
 password_hash BLOB NOT NULL CHECK(length(password_hash)=32),
 kdf_iterations INTEGER NOT NULL CHECK(kdf_iterations>0),
 created_at TEXT NOT NULL,
 CHECK(id BETWEEN 1 AND 9007199254740991)
);
CREATE TABLE IF NOT EXISTS resources (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 owner_id INTEGER NOT NULL REFERENCES users(id),
 parent_id INTEGER REFERENCES resources(id) ON DELETE CASCADE,
 name TEXT NOT NULL COLLATE BINARY,
 type TEXT NOT NULL CHECK(type IN ('file','dir')),
 blob_id TEXT UNIQUE,
 size INTEGER NOT NULL CHECK(size BETWEEN 0 AND 2147483648),
 sha256 TEXT,
 version INTEGER NOT NULL DEFAULT 1
   CHECK(version BETWEEN 1 AND 9007199254740991),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(parent_id,name),
 CHECK(id BETWEEN 1 AND 9007199254740991),
 CHECK((parent_id IS NULL AND name='' AND type='dir') OR
       (parent_id IS NOT NULL AND
        length(CAST(name AS BLOB)) BETWEEN 1 AND 255)),
 CHECK((type='dir' AND blob_id IS NULL AND size=0
        AND sha256 IS NULL) OR
       (type='file' AND blob_id IS NOT NULL AND sha256 IS NOT NULL
        AND length(blob_id)=32
        AND blob_id NOT GLOB '*[^0-9a-f]*'
        AND length(sha256)=64
        AND sha256 NOT GLOB '*[^0-9a-f]*'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_root_per_owner
 ON resources(owner_id) WHERE parent_id IS NULL;
CREATE INDEX IF NOT EXISTS resources_parent
 ON resources(parent_id,name,id);
CREATE INDEX IF NOT EXISTS resources_owner
 ON resources(owner_id);
