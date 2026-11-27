"""Order Desk, a small WSGI application."""
import hmac
import json
import logging
import re
import secrets
import subprocess
import time
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from urllib.parse import parse_qs
import bcrypt
from jinja2 import Environment, FileSystemLoader, select_autoescape
import backend as db
from purchase import COLUMNS, FIELDS, extract, validate, stored, restored

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
views = Environment(loader=FileSystemLoader(db.ROOT/'templates'), autoescape=select_autoescape())
LIMIT = 5 * 1024 * 1024
def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def response(body, status=200, mime='text/html; charset=utf-8', headers=()):
    return status, [('Content-Type',mime),*headers], body if isinstance(body,bytes) else body.encode()

def page(template, status=200, **values):
    return response(views.get_template(template+'.html').render(**values),status)

def jump(path,headers=()):
    return response('',303,headers=[('Location',path),*headers])

def payload(env, limit):
    length = int(env.get('CONTENT_LENGTH') or '0')
    if not 0 < length <= limit:
        raise Problem(413,'Choose a file or request within the size limit.')
    return env['wsgi.input'].read(length)

def cookie(token, age):
    return ('Set-Cookie',f'session={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict'+('; Secure' if db.HOSTED else ''))

def event(q, oid, user, action, remark=''):
    q('INSERT INTO history VALUES (?,?,?,?,?,?)',(uuid.uuid4().hex,oid,user,action,now(),remark))

def dispatch(env):
    path, method = env['PATH_INFO'], env['REQUEST_METHOD']
    if method=='GET' and path in ('/static/style.css','/static/desk.js'):
        mime = 'text/css' if path.endswith('css') else 'application/javascript'
        return response((db.ROOT/path[1:]).read_bytes(),mime=mime)
    if path=='/health':
        try:
            with db.transaction() as q:
                q('SELECT 1').fetchone()
            return response('OK',mime='text/plain')
        except Exception:
            logging.exception('Database health check failed')
            return response('Database unavailable',503,'text/plain')
    cookies = SimpleCookie()
    cookies.load(env.get('HTTP_COOKIE',''))
    token = cookies['session'].value if 'session' in cookies else ''
    if method=='POST':
        origin = env.get('HTTP_ORIGIN')
        if origin and origin.split('://',1)[-1]!=env.get('HTTP_HOST'):
            raise Problem(403,'This request came from another site.')
    if path=='/login':
        if method=='GET':
            return page('login')
        if method!='POST':
            raise Problem(405,'Use the sign-in form.')
        form = parse_qs(payload(env,4096).decode())
        name = form.get('name',[''])[0]
        password = form.get('password',[''])[0].encode()
        with db.transaction() as q:
            user = q('SELECT * FROM users WHERE name=?',(name,)).fetchone()
            if not user or len(password)>72 or not bcrypt.checkpw(password,user['hash'].encode()):
                return page('login',401,error='Check your username and password.')
            token = secrets.token_urlsafe(32)
            q('DELETE FROM sessions WHERE expires<?',(int(time.time()),))
            q('INSERT INTO sessions VALUES (?,?,?)',(db.token_hash(token),name,int(time.time())+28800))
        return jump('/',[cookie(token,28800)])
    with db.transaction() as q:
        user = q('SELECT u.name,u.role FROM users u JOIN sessions s ON s.name=u.name WHERE token=? AND expires>?',(db.token_hash(token),int(time.time()))).fetchone()
        if not user:
            return page('login',401)
        name, role = user['name'],user['role']
        creator, approver = role in ('creator','both'), role in ('approver','both')
        csrf = hmac.digest(token.encode(),b'order-desk-csrf','sha256').hex()
        common = dict(name=name,role=role,creator=creator,approver=approver,csrf=csrf)
        if method=='POST' and not hmac.compare_digest(csrf,env.get('HTTP_X_CSRF_TOKEN','')):
            raise Problem(403,'Refresh this page before trying again.')
        if path=='/logout' and method=='POST':
            q('DELETE FROM sessions WHERE token=?',(db.token_hash(token),))
            return jump('/login',[cookie('',0)])
        if path=='/' and method=='GET':
            rows = q("SELECT * FROM orders WHERE owner=? OR (?=1 AND status='SUBMITTED') ORDER BY created DESC",(name,int(approver))).fetchall()
            return page('desk',orders=[dict(r)|{'fields':restored(r['data'])} for r in rows],**common)
        if path=='/upload' and method=='POST':
            if not creator:
                raise Problem(403,'A Creator account is required.')
            pdf = payload(env,LIMIT)
            if not pdf.startswith(b'%PDF-'):
                raise Problem(400,'Choose a PDF document.')
            try:
                fields, method_used = extract(pdf)
            except (ValueError,subprocess.TimeoutExpired) as exc:
                raise Problem(400,'Could not read this PDF. Check that it opens and is unlocked.') from exc
            oid = uuid.uuid4().hex
            q('INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)',(oid,name,fields['number'] or None,stored(fields),method_used,'DRAFT',1,now()))
            event(q,oid,name,'CREATED')
            db.object_file('POST',oid,pdf)
            env['uploaded_oid'] = oid
            return jump('/orders/'+oid)
        match = re.fullmatch(r'/orders/([0-9a-f]{32})(?:/(pdf|save|submit|approve|reject))?',path)
        if not match:
            raise Problem(404,'Page not found.')
        oid, action = match.groups()
        decision = action in ('approve','reject')
        if decision and not approver:
            raise Problem(403,'Only an Approver may decide a purchase order.')
        row = q('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
        if not row:
            raise Problem(404,'Purchase order not found.')
        own = row['owner']==name
        status = row['status']
        editable = own and creator and status in ('DRAFT','REJECTED')
        if decision and own:
            raise Problem(403,'A different approver must decide your order.')
        if not own and not (approver and (status=='SUBMITTED' or decision)):
            raise Problem(404,'Purchase order not found.')
        data = restored(row['data'])
        if action=='pdf' and method=='GET':
            return response(db.object_file('GET',oid),mime='application/pdf',headers=[('Content-Disposition','inline; filename="purchase-order.pdf"'),('Content-Security-Policy','sandbox')])
        if not action and method=='GET':
            history = q('SELECT * FROM history WHERE po=? ORDER BY stamp,id',(oid,)).fetchall()
            return page('detail',po=row,data=data,history=history,editable=editable,can_decide=approver and not own and status=='SUBMITTED',errors=validate(data),**common)
        if method!='POST' or action not in ('save','submit','approve','reject'):
            raise Problem(405,'Action unavailable.')
        try:
            body = json.loads(payload(env,300000))
            version = int(body['version'])
        except (TypeError,KeyError,ValueError):
            raise Problem(400,'Invalid request. Refresh the order.')
        remark = ''
        if decision:
            if status!='SUBMITTED':
                raise Problem(409,'This order is no longer waiting for approval.')
            remark = str(body.get('remark','')).strip()[:2000]
            if action=='reject' and not remark:
                raise Problem(400,'Enter a reason for rejection.')
            target = 'APPROVED' if action=='approve' else 'REJECTED'
            label = target
        else:
            if not own or not creator:
                raise Problem(403,'Only the creator can edit this order.')
            if not editable:
                raise Problem(409,'This order is locked.')
            raw = body.get('fields')
            if not isinstance(raw,dict) or not isinstance(raw.get('lines'),list) or len(raw['lines'])>500:
                raise Problem(400,'Invalid order fields.')
            def clean(source,keys):
                if not isinstance(source,dict) or any(not isinstance(source.get(k,''),str) or len(source.get(k,''))>1000 for k in keys):
                    raise Problem(400,'Invalid field value.')
                return {k:source.get(k,'').strip() for k in keys}
            data = clean(raw,FIELDS)
            data['number'] = data['number'].upper()
            if re.fullmatch(r'\d{2}-\d{2}-\d{4}',data['date']):
                data['date'] = '-'.join(reversed(data['date'].split('-')))
            data['lines'] = [clean(r,COLUMNS) for r in raw['lines']]
            errors = validate(data)
            if action=='submit' and errors:
                return response(json.dumps({'message':'Correct the highlighted fields.', 'errors':errors}),422,'application/json')
            target = 'SUBMITTED' if action=='submit' else status
            label = ('RESUBMITTED' if status=='REJECTED' else 'SUBMITTED') if action=='submit' else 'EDITED'
        changed = q('UPDATE orders SET data=?,number=?,status=?,version=version+1 WHERE id=? AND status=? AND version=?',(stored(data),data['number'] or None,target,oid,status,version))
        if changed.rowcount!=1:
            raise Problem(409,'Another change was saved. Refresh the order.')
        event(q,oid,name,label,remark)
        return jump('/' if decision else '/orders/'+oid)

def application(env,start):
    try:
        result = dispatch(env)
    except Exception as exc:
        if env.get('uploaded_oid'):
            try:
                db.object_file('DELETE',env['uploaded_oid'])
            except Exception:
                logging.exception('Original cleanup failed')
        if isinstance(exc,Problem):
            code,message = exc.status, exc.message
        elif isinstance(exc,db.UNIQUE):
            code,message = 409,'That PO number already exists.'
        else:
            logging.exception('Request failed: %s %s',env['REQUEST_METHOD'],env['PATH_INFO'])
            code,message = 500,'Something went wrong. Please try again.'
        result = response(json.dumps({'message':message}),code,'application/json') if env['REQUEST_METHOD']=='POST' else page('error',code,message=message)
    status,headers,body = result
    start(f'{status} {HTTPStatus(status).phrase}', headers+[('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','same-origin')])
    return [body]

if __name__=='__main__':
    from wsgiref.simple_server import make_server
    db.initialize()
    import os
    with make_server(os.getenv('BIND','127.0.0.1'),int(os.getenv('PORT','8000')),application) as server:
        print('Order Desk running. Local test passwords are in .local/test-logins.txt',flush=True)
        server.serve_forever()
