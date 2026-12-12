import { DatabaseSync } from 'node:sqlite';

// This database belongs to the pilot, never to the panel or a Telegram profile.
export function openState(path) {
  const db = new DatabaseSync(path);
  db.exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
    CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS oidc (model TEXT NOT NULL, id TEXT NOT NULL,
      data TEXT NOT NULL, valid_until INTEGER, consumed INTEGER,
      PRIMARY KEY(model,id));
    CREATE INDEX IF NOT EXISTS grants ON oidc(model,json_extract(data,'$.grantId'));`);
  const sql = (text) => db.prepare(text);
  const load = sql('SELECT value FROM kv WHERE key=?');
  const write = sql('INSERT INTO kv VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value');
  const remove = sql('DELETE FROM kv WHERE key=?');
  const find = (row) => row ? { ...JSON.parse(row.data), ...(row.consumed ? { consumed: row.consumed } : {}) } : undefined;
  const now = () => Math.floor(Date.now()/1000);
  const active = ' AND (valid_until IS NULL OR valid_until>?)';
  class Adapter {
    constructor(model) { this.model=model; }
    async upsert(id, data, expiresIn) {
      sql(`INSERT INTO oidc VALUES (?,?,?,?,NULL) ON CONFLICT(model,id)
        DO UPDATE SET data=excluded.data, valid_until=excluded.valid_until`).run(this.model,id,JSON.stringify(data),expiresIn ? now()+expiresIn : null);
    }
    async find(id) { return find(sql('SELECT * FROM oidc WHERE model=? AND id=?'+active).get(this.model,id,now())); }
    async findByUid(uid) { return find(sql("SELECT * FROM oidc WHERE model=? AND json_extract(data,'$.uid')=?"+active).get(this.model,uid,now())); }
    async findByUserCode(code) { return find(sql("SELECT * FROM oidc WHERE model=? AND json_extract(data,'$.userCode')=?"+active).get(this.model,code,now())); }
    async consume(id) { sql('UPDATE oidc SET consumed=? WHERE model=? AND id=?').run(now(),this.model,id); }
    async destroy(id) { sql('DELETE FROM oidc WHERE model=? AND id=?').run(this.model,id); }
    async revokeByGrantId(id) { sql("DELETE FROM oidc WHERE model=? AND json_extract(data,'$.grantId')=?").run(this.model,id); }
  }
  return { Adapter, get(key) { const row=load.get(key); return row && JSON.parse(row.value); }, put(key,value) { write.run(key,JSON.stringify(value)); }, delete(key) { remove.run(key); }, close() { db.close(); } };
}
