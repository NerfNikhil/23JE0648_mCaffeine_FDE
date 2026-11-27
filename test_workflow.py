"""Exercise the WSGI entry point using the four assignment fixtures."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
import app
import backend as db
from purchase import extract, validate, stored, restored

class Workflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        from unittest.mock import patch
        import os
        for mock in (patch.object(db,'LOCAL',Path(self.temp.name)), patch.object(db,'DB_URL',None),
                     patch.object(db,'HOSTED',False), patch.dict(os.environ,clear=True)):
            mock.start()
            self.addCleanup(mock.stop)
        db.initialize()
        passwords = dict(line.split() for line in (db.LOCAL/'test-logins.txt').read_text().splitlines())
        self.cookies = {}
        for name,pw in passwords.items():
            code,headers,_ = self.req('/login',body=urlencode({'name':name,'password':pw}).encode())
            self.assertEqual(code,303)
            self.cookies[name] = headers['Set-Cookie'].split(';')[0]
    def req(self,path,name=None,body=None):
        import hmac
        cookie = self.cookies.get(name,'')
        token = cookie.partition('=')[2]
        env = {'PATH_INFO':path,'REQUEST_METHOD':'GET' if body is None else 'POST',
               'HTTP_COOKIE':cookie,'HTTP_X_CSRF_TOKEN':hmac.digest(token.encode(),b'order-desk-csrf','sha256').hex(),
               'wsgi.input':io.BytesIO(body or b''),'CONTENT_LENGTH':str(len(body or b''))}
        result = []
        content = b''.join(app.application(env,lambda s,h:result.extend([int(s[:3]),dict(h)])))
        return *result,content
    def sample(self, name):
        return (db.ROOT/'samples'/name).read_bytes()
    def action(self,path,name,version,data=None,remark=''):
        return self.req(path,name,json.dumps(dict(version=version,fields=data,remark=remark)).encode())[0]
    def test_flow(self):
        self.assertEqual(self.req('/')[0],401)
        self.assertEqual(self.req('/health')[0],200)
        pdf = self.sample('sample_1_digital.pdf')
        fields, _ = extract(pdf)
        self.assertEqual(len(fields['lines']),5)
        self.assertIn('Walnut Shell',fields['lines'][3]['description'])
        self.assertEqual(json.loads(stored(fields))['total'],25420000)
        code,headers,_ = self.req('/upload','lead1',pdf)
        self.assertEqual(code,303)
        path = headers['Location']
        self.assertEqual(self.req(path,'lead1')[0],200)
        self.assertEqual(self.req(path+'/pdf','lead1')[2],pdf)
        self.assertEqual(self.req(path,'creator2')[0],404)
        self.assertEqual(self.req(path+'/pdf','approver1')[0],404)
        self.assertEqual(self.req('/upload','creator2',self.sample('sample_3_resent.pdf'))[0],409)
        self.assertEqual(self.action(path+'/submit','lead1',1,fields),303)
        self.assertEqual(self.action(path+'/approve','lead1',2),403)
        self.assertEqual(self.action(path+'/approve','creator2',2),403)
        self.assertEqual(self.action(path+'/save','lead1',2,fields),409)
        self.assertEqual(self.action(path+'/reject','approver1',2),400)
        self.assertEqual(self.action(path+'/reject','approver1',2,remark='Check freight'),303)
        self.assertEqual(self.action(path+'/submit','lead1',3,fields),303)
        self.assertEqual(self.action(path+'/approve','approver1',4),303)
        self.assertEqual(self.action(path+'/approve','approver1',4),409)
        self.assertEqual(self.action(path+'/save','lead1',5,fields),409)
        with db.transaction() as q:
            events=q('SELECT action FROM history ORDER BY stamp').fetchall()
        self.assertEqual([e['action'] for e in events],['CREATED','SUBMITTED','REJECTED','RESUBMITTED','APPROVED'])
    def test_mismatch_and_manual(self):
        pdf = self.sample('sample_2_mismatch.pdf')
        fields,_ = extract(pdf)
        path=self.req('/upload','creator1',pdf)[1]['Location']
        self.assertEqual(self.action(path+'/submit','creator1',1,fields),422)
        fields['total']='Rs. 124500'
        self.assertEqual(self.action(path+'/save','creator1',1,fields),303)
        self.assertEqual(self.action(path+'/submit','creator1',1,fields),409)
        self.assertEqual(self.action(path+'/submit','creator1',2,fields),303)
        pdf=self.sample('sample_4_garbled.pdf')
        fields,method=extract(pdf)
        self.assertEqual(method,'manual')
        path=self.req('/upload','creator2',pdf)[1]['Location']
        self.assertIn(b'Line items not checked',self.req(path,'creator2')[2])
        self.assertEqual(self.action(path+'/submit','creator2',1,fields),422)
        fields.update(number='MY-001',vendor='Test vendor',date='27-11-2026',total='100')
        self.assertEqual(self.action(path+'/submit','creator2',1,fields),303)
    def test_currency_and_tolerance(self):
        data, _ = extract(self.sample('sample_2_mismatch.pdf'))
        for total in ('₹1,24,500.00','Rs. 124500','INR 1,24,500','124,500'):
            data['total']=total
            self.assertFalse(validate(data))
            self.assertEqual(restored(stored(data))['total'],'124500.00')
        data['total']='124501.00'
        self.assertFalse(validate(data))
        data['total']='124501.01'
        self.assertIn('total',validate(data))
        data['lines'][0]['quantity']='0'
        self.assertIn('0.quantity',validate(data))
if __name__=='__main__':
    unittest.main()
