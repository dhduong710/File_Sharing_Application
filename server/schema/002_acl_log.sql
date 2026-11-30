CREATE TABLE IF NOT EXISTS acl (
 resource_id INTEGER NOT NULL REFERENCES resources(id)
   ON DELETE CASCADE,
 grantee_id INTEGER NOT NULL REFERENCES users(id)
   ON DELETE CASCADE,
 access TEXT NOT NULL CHECK(access IN ('none','read','read_write')),
 PRIMARY KEY(resource_id,grantee_id)
);
CREATE INDEX IF NOT EXISTS acl_grantee ON acl(grantee_id);
CREATE TABLE IF NOT EXISTS activity_log (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 ts_utc TEXT NOT NULL,
 session_id TEXT NOT NULL CHECK(length(session_id)=16),
 user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
 op TEXT NOT NULL, path TEXT,
 outcome TEXT NOT NULL CHECK(outcome IN ('ok','error','sent')),
 code TEXT, bytes INTEGER CHECK(bytes>=0),
 CHECK(id BETWEEN 1 AND 9007199254740991)
);
CREATE INDEX IF NOT EXISTS activity_user_id ON activity_log(user_id,id);
