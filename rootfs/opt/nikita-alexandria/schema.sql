-- One private, independently disposable file per source. Unix times in seconds.
CREATE TABLE state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    policy TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0,
    phase TEXT NOT NULL DEFAULT 'initial',
    ceiling INTEGER NOT NULL DEFAULT 0,
    scanned INTEGER NOT NULL DEFAULT 0,
    feed INTEGER NOT NULL DEFAULT 0,
    synced INTEGER,
    audited INTEGER,
    problem TEXT,
    serial INTEGER NOT NULL DEFAULT 0,
    forgotten INTEGER NOT NULL DEFAULT 0,
    cutoff INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE gaps (lo INTEGER PRIMARY KEY, hi INTEGER NOT NULL CHECK(hi >= lo));
CREATE TABLE messages (
    mid INTEGER PRIMARY KEY CHECK(mid>0),
    sent INTEGER NOT NULL,
    author INTEGER,
    name TEXT NOT NULL,
    text TEXT NOT NULL,
    parent INTEGER CHECK(parent IS NULL OR (parent > 0 AND parent < mid)),
    topic INTEGER,
    edited INTEGER,
    kind TEXT NOT NULL,
    media INTEGER NOT NULL,
    forwarded INTEGER NOT NULL,
    quote TEXT NOT NULL,
    lemmas TEXT NOT NULL
);
CREATE INDEX by_author ON messages(author,mid);
CREATE INDEX by_author_date ON messages(author,sent,mid);
CREATE INDEX by_date ON messages(sent,mid);
CREATE INDEX by_parent ON messages(parent,mid);
CREATE INDEX by_topic ON messages(topic,mid);
CREATE VIRTUAL TABLE words USING fts5(text, lemmas, content='messages',content_rowid='mid',tokenize='unicode61');
INSERT INTO words(words,rank) VALUES('secure-delete',1);

-- Compact the change stream to the most recent change per message. Never store
-- previous text. A serial, not max(message id), detects edits of old messages.
CREATE TABLE delta (
    mid INTEGER PRIMARY KEY, born INTEGER NOT NULL,
    seq INTEGER NOT NULL UNIQUE, removed INTEGER NOT NULL, stamp INTEGER NOT NULL
);
CREATE INDEX expire_tombstones ON delta(stamp) WHERE removed=1;
CREATE TABLE marks (
    actor INTEGER, destination INTEGER, task TEXT, stage TEXT CHECK(stage IN ('research','report')),
    seq INTEGER NOT NULL, PRIMARY KEY(actor,destination,task,stage)
) WITHOUT ROWID;
CREATE TRIGGER added AFTER INSERT ON messages BEGIN
    INSERT INTO words(rowid,text,lemmas) VALUES(new.mid,new.text,new.lemmas);
    UPDATE state SET serial=serial+1;
    INSERT OR REPLACE INTO delta SELECT new.mid,serial,serial,0,new.sent FROM state;
END;
CREATE TRIGGER modified AFTER UPDATE ON messages BEGIN
    INSERT INTO words(words,rowid,text,lemmas) VALUES('delete',old.mid,old.text,old.lemmas);
    INSERT INTO words(rowid,text,lemmas) VALUES(new.mid,new.text,new.lemmas);
    UPDATE state SET serial=serial+1;
    UPDATE delta SET seq=(SELECT serial FROM state) WHERE mid=new.mid;
END;
CREATE TRIGGER removed AFTER DELETE ON messages BEGIN
    INSERT INTO words(words,rowid,text,lemmas) VALUES('delete',old.mid,old.text,old.lemmas);
    UPDATE state SET serial=serial+1;
    UPDATE delta SET seq=(SELECT serial FROM state),removed=1 WHERE mid=old.mid;
    -- Do not keep a manually copied fragment when its known parent disappears.
    UPDATE messages SET quote='' WHERE parent=old.mid AND quote<>'';
END;
PRAGMA user_version=1;
