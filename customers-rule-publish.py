#!/usr/bin/env python3
"""Add the customers rule to the LIVE Firestore rules of the AN-NOOR shop.

Reads the rules that are live right now, adds the one customers block, and
publishes the result as a new ruleset. It never uploads a stored copy. It stops,
and publishes nothing, if anything is not exactly as expected.
"""
import json, re, subprocess, sys, os, hashlib, datetime, urllib.request, urllib.error

PROJ = 'annoor-mobile-service-point'
BLOCK_LINES = """// A customer's own record: they may create and update only their own row,
// and only with their name, phone, email and a timestamp. The shop and its
// staff can read every row. Nobody can delete one from a client.
match /customers/{uid} {
  allow get, list: if request.auth != null
    && (request.auth.uid == uid || isOwner(legacyOwner()) || staffOf('annoor-mobile-service-point'));
  allow create, update: if request.auth != null
    && request.auth.uid == uid
    && request.resource.data.keys().hasOnly(['name', 'phone', 'email', 'updatedAt'])
    && request.resource.data.name is string
    && request.resource.data.name.size() <= 60
    && request.resource.data.phone is string
    && request.resource.data.phone.size() <= 16
    && request.resource.data.email == request.auth.token.email
    && request.resource.data.updatedAt is string;
  allow delete: if false;
}
"""

def stop(msg):
    print('STOP: ' + msg)
    print('Nothing was published. The live rules are unchanged.')
    sys.exit(1)

def token():
    try:
        return subprocess.check_output(['gcloud', 'auth', 'print-access-token'], text=True).strip()
    except Exception as e:
        stop('could not get a gcloud access token (%s)' % e)

def call(tok, method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or '{}')

def main():
    tok = token()
    st, rel = call(tok, 'GET', 'https://firebaserules.googleapis.com/v1/projects/%s/releases/cloud.firestore' % PROJ)
    if st != 200:
        stop('could not read the live release (HTTP %s)' % st)
    old_id = rel.get('rulesetName', '').split('/')[-1]
    st, rs = call(tok, 'GET', 'https://firebaserules.googleapis.com/v1/projects/%s/rulesets/%s' % (PROJ, old_id))
    if st != 200:
        stop('could not read the live ruleset %s (HTTP %s)' % (old_id, st))
    rules = ''.join(f.get('content', '') for f in rs.get('source', {}).get('files', []))
    if not rules.strip():
        stop('the live ruleset came back empty')

    stamp = datetime.datetime.utcnow().strftime('%Y%m%d-%H%M%S')
    for path in ['/tmp/noor-rules-before-%s.txt' % stamp, os.path.expanduser('~/noor-rules-before-%s.txt' % stamp)]:
        try:
            open(path, 'w').write(rules)
            print('backup of the live rules:', path)
        except Exception as e:
            print('backup note: could not write %s (%s)' % (path, e))

    if 'match /customers/' in rules:
        stop('a customers rule is already in the live rules')
    found = list(re.finditer(r'^([ \t]*)match /publicShops/\{shop\} \{', rules, re.M))
    if len(found) != 1:
        stop('the publicShops anchor line was found %d times, expected exactly once' % len(found))
    indent = found[0].group(1)
    block = ''.join((indent + line if line.strip() else line) + '\n' for line in BLOCK_LINES.split('\n') if line.strip())
    at = found[0].start()
    new = rules[:at] + block + rules[at:]
    if new.count('{') != rules.count('{') + block.count('{') or new.count('}') != rules.count('}') + block.count('}'):
        stop('the braces stopped balancing while adding the block')
    if new.count('match /customers/') != 1:
        stop('the customers block did not land exactly once')

    print('live ruleset before:', old_id)
    print('rules before:', len(rules), 'bytes, sha256', hashlib.sha256(rules.encode()).hexdigest())
    print('rules after :', len(new), 'bytes, sha256', hashlib.sha256(new.encode()).hexdigest())

    st, created = call(tok, 'POST', 'https://firebaserules.googleapis.com/v1/projects/%s/rulesets' % PROJ,
                       {'source': {'files': [{'name': 'firestore.rules', 'content': new}]}})
    if st != 200 or not created.get('name'):
        stop('the new ruleset was refused (HTTP %s): %s' % (st, json.dumps(created)[:300]))
    new_id = created['name'].split('/')[-1]
    print('new ruleset created:', new_id)

    st, upd = call(tok, 'PATCH',
                   'https://firebaserules.googleapis.com/v1/projects/%s/releases/cloud.firestore?updateMask=rulesetName' % PROJ,
                   {'release': {'name': 'projects/%s/releases/cloud.firestore' % PROJ,
                                'rulesetName': 'projects/%s/rulesets/%s' % (PROJ, new_id)},
                    'updateMask': 'rulesetName'})
    if st != 200:
        stop('the release was not updated (HTTP %s): %s' % (st, json.dumps(upd)[:300]))

    st, now = call(tok, 'GET', 'https://firebaserules.googleapis.com/v1/projects/%s/releases/cloud.firestore' % PROJ)
    live = now.get('rulesetName', '').split('/')[-1]
    print('live ruleset now   :', live)
    if live == new_id:
        print('PUBLISHED: the customers rule is live.')
    else:
        print('WARNING: the live ruleset reads %s, expected %s. Tell the shop before trusting it.' % (live, new_id))

main()
