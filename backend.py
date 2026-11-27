import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen
import bcrypt
import psycopg2
from psycopg2.extras import RealDictCursor

ROOT = Path(__file__).resolve().parent
LOCAL = Path(os.environ.get('DATA_DIR', ROOT / '.local'))
DB_URL = os.environ.get('DATABASE_URL')
HOSTED = os.environ.get('APP_MODE') == 'production'
ACCOUNTS = {'creator1':'creator','creator2':'creator','approver1':'approver','lead1':'both'}
UNIQUE = (sqlite3.IntegrityError, psycopg2.errors.UniqueViolation)

@contextmanager
def transaction():
    if DB_URL:
        con = psycopg2.connect(DB_URL, connect_timeout=5, cursor_factory=RealDictCursor,
                               options="-c search_path=order_desk")
    else:
        if HOSTED:
            raise RuntimeError('DATABASE_URL is required')
        LOCAL.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(LOCAL/'desk.sqlite', timeout=10)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
    try:
        def query(sql, args=()):
            cur = con.cursor()
            cur.execute(sql.replace('?', '%s') if DB_URL else sql, args)
            return cur
        yield query
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()

def initialize():
    if HOSTED:
        for name in ('DATABASE_URL','STORAGE_URL','STORAGE_KEY','STORAGE_BUCKET'):
            if not os.environ.get(name):
                raise RuntimeError(f'Configure {name} before startup')
    with transaction() as q:
        if DB_URL:
            q("CREATE SCHEMA IF NOT EXISTS order_desk")
        for ddl in (
            'users (name TEXT PRIMARY KEY, role TEXT NOT NULL, hash TEXT NOT NULL)',
            'sessions (token TEXT PRIMARY KEY, name TEXT NOT NULL REFERENCES users(name), expires BIGINT NOT NULL)',
            'orders (id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(name), number TEXT UNIQUE, data TEXT NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL, created TEXT NOT NULL)',
            'history (id TEXT PRIMARY KEY, po TEXT NOT NULL REFERENCES orders(id), actor TEXT NOT NULL REFERENCES users(name), action TEXT NOT NULL, stamp TEXT NOT NULL, remark TEXT NOT NULL)'
        ):
            q('CREATE TABLE IF NOT EXISTS '+ddl)
        for name, role in ACCOUNTS.items():
            if q('SELECT name FROM users WHERE name=?',(name,)).fetchone():
                continue
            password = os.environ.get(name.upper()+'_PASSWORD')
            if not password:
                if HOSTED:
                    raise RuntimeError('Configure '+name.upper()+'_PASSWORD')
                password = secrets.token_urlsafe(12)
                LOCAL.mkdir(exist_ok=True,parents=True)
                with (LOCAL/'test-logins.txt').open('a') as logins:
                    logins.write(f'{name} {password}\n')
            digest = bcrypt.hashpw(password.encode(),bcrypt.gensalt()).decode()
            q('INSERT INTO users VALUES (?,?,?) ON CONFLICT (name) DO NOTHING',(name,role,digest))

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def object_file(method, oid, payload=None):
    url = os.environ.get('STORAGE_URL')
    if url:
        key = os.environ['STORAGE_KEY']
        target = url.rstrip('/')+'/storage/v1/object/'+os.environ['STORAGE_BUCKET']+'/'+oid+'.pdf'
        req = Request(target,method=method,data=payload,headers={'Authorization':'Bearer '+key,'apikey':key,'Content-Type':'application/pdf'})
        with urlopen(req,timeout=15) as response:
            return response.read()
    if HOSTED:
        raise RuntimeError('Object storage is required')
    directory = LOCAL/'originals'
    directory.mkdir(parents=True,exist_ok=True)
    path = directory/(oid+'.pdf')
    if method=='POST':
        path.write_bytes(payload)
    elif method=='DELETE':
        path.unlink(missing_ok=True)
    else:
        return path.read_bytes()
