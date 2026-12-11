import errno,json,os,stat,subprocess,sys
from pathlib import Path
root=Path('/opt/iusentra')
s=root.lstat()
assert root.resolve(strict=True)==root and stat.S_ISDIR(s.st_mode)
assert (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))==(0,0,0o750)
app=sys.argv[1]
def call(args): return subprocess.check_output(['docker',*args],stderr=subprocess.DEVNULL,timeout=10)
meta=json.loads(call(['inspect',app]))[0]
bind=[m for m in meta['Mounts'] if m['Destination']=='/host/opt/iusentra']
assert len(bind)==1 and bind[0]['Source']==str(root) and bind[0]['RW'] is False
user,gid,groups=json.loads(call(['exec',app,'python','-c','import json,os; print(json.dumps([os.geteuid(),os.getegid(),os.getgroups()]))']))
assert (user,gid)==(100,101)
groups=set(groups)|{gid}
counts={'entries':0,'potential_read_files':0,'potential_traverse_dirs':0,'unknown_or_acl':0}
sensitive=[]
for child in root.iterdir():
    if child.name=='lex-voice-private': continue
    counts['entries']+=1
    assert counts['entries']<2000
    info=child.lstat()
    try:
        os.getxattr(child,'system.posix_acl_access',follow_symlinks=False)
        has_acl=True
    except OSError as e:
        if e.errno not in (errno.ENODATA,errno.ENOTSUP): raise
        has_acl=False
    mode=stat.S_IMODE(info.st_mode)
    rights=(mode>>6 if info.st_uid==user else (mode>>3 if info.st_gid in groups else mode))&7
    if has_acl or stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        counts['unknown_or_acl']+=1
    if stat.S_ISDIR(info.st_mode) and rights&1: counts['potential_traverse_dirs']+=1
    if stat.S_ISREG(info.st_mode) and rights&4: counts['potential_read_files']+=1
    if child.name in {'.env.hetzner','portainer','repo','backups','backup'}:
        sensitive.append([child.name,oct(mode),bool(rights&1),bool(rights&4),has_acl])
print('LEX_HOST_BIND_EFFECTIVE_ACCESS_SIMULATION',json.dumps(counts))
print('LEX_HOST_BIND_EXPECTED_CLASSES',json.dumps(sensitive))
print('LEX_HOST_BIND_CANNOT_SAFELY_GRANT_TRAVERSE' if any(counts[k] for k in ('potential_read_files','potential_traverse_dirs','unknown_or_acl')) else 'LEX_HOST_BIND_SIBLINGS_REQUIRE_NO_NEW_RIGHTS')
