import json,subprocess,urllib.request,hashlib,sys,os
P='projects/annoor-mobile-service-point'
MARK='resource.data.customerUid == request.auth.uid'
BLOCK=("    // A signed-in customer reads exactly the orders that carry their own uid.\n"
       "    match /publicShops/{shop}/orders/{order} {\n"
       "      allow get, list: if request.auth != null && "+MARK+";\n"
       "    }\n")
def tok():
    return subprocess.check_output(['gcloud','auth','print-access-token']).decode().strip()
def call(url,method='GET',body=None):
    data=json.dumps(body).encode() if body is not None else None
    r=urllib.request.Request(url,data=data,method=method,
        headers={'Authorization':'Bearer '+tok(),'Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(r))
def releases():
    return call('https://firebaserules.googleapis.com/v1/'+P+'/releases')
def active():
    rel=releases()['releases']
    t=[r for r in rel if r['name'].endswith('/cloud.firestore')][0]
    rs=call('https://firebaserules.googleapis.com/v1/'+t['rulesetName'])
    return t,rs['source']['files'][0]['content']
def compilecheck(src):
    r=call('https://firebaserules.googleapis.com/v1/'+P+':test','POST',
        {'source':{'files':[{'name':'firestore.rules','content':src}]}})
    issues=r.get('issues') or []
    return issues
def publish(src):
    rs=call('https://firebaserules.googleapis.com/v1/'+P+'/rulesets','POST',
        {'source':{'files':[{'name':'firestore.rules','content':src}]}})
    name=rs['name']
    print('NEW-RULESET',name.split('/')[-1])
    rel=P+'/releases/cloud.firestore'
    try:
        call('https://firebaserules.googleapis.com/v1/'+rel,'PATCH',
            {'release':{'name':rel,'rulesetName':name},'updateMask':'rulesetName'})
    except urllib.error.HTTPError as e:
        print('PATCH-ERROR',e.code,e.read().decode()[:400]); raise
    return name
if len(sys.argv)>1 and sys.argv[1]=='restore':
    src=open('/tmp/rules-before.rules').read()
    print('RESTORE-SHA',hashlib.sha256(src.encode()).hexdigest()[:16])
    n=publish(src); print('RESTORED-TO',n.split('/')[-1]); sys.exit(0)
t,src=active()
open('/tmp/rules-before.rules','w').write(src)
print('BEFORE-RULESET',t['rulesetName'].split('/')[-1])
print('BEFORE-LINES',len(src.splitlines()),'SHA',hashlib.sha256(src.encode()).hexdigest()[:16])
print('BEFORE-TAIL',repr(src[-40:]))
base = src
if BLOCK in base:
    base = base.replace(BLOCK, '', 1)
    print('REMOVED-OLD-INSERTION')
anchor = '\n  }'
j = base.rstrip().rfind(anchor)
dbopen = base.find('match /databases/{database}/documents')
if j < 0 or dbopen < 0 or j < dbopen:
    print('NO-INSERT-POINT', j, dbopen); sys.exit(1)
after = base[:j+1] + BLOCK + base[j+1:]
assert after.replace(BLOCK,'',1) == base, 'DIFF-NOT-EXACTLY-THE-BLOCK'
print('INSERTED-AT', j, 'INSIDE-DOCUMENTS-MATCH', j > dbopen)
print('AFTER-LINES', len(after.splitlines()))
iss = compilecheck(after)
if iss:
    print('COMPILE-ISSUES', json.dumps(iss)[:800]); sys.exit(1)
print('COMPILE-CLEAN')
n = publish(after)
print('PUBLISHED-RULESET', n.split('/')[-1])
t2, src2 = active()
print('VERIFY-ACTIVE', t2['rulesetName'].split('/')[-1])
print('VERIFY-HAS-MARK', MARK in src2)
print('VERIFY-ONLY-INSERT', src2.replace(BLOCK,'',1) == base)
