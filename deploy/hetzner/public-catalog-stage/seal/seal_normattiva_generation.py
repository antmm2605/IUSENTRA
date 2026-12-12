"""Attest and move one approved stage into an exact reader-group directory, without activation."""
from hashlib import file_digest,sha256
import json
import os
from pathlib import Path
import stat

VECTOR_NAMES={"vettori.i8","scale.f32","ids.i64","impronte.u64","meta.json"}
NAME="normattiva.sqlite"
VECTOR="vettori_normattiva"
MANIFEST="manifest.json"


def fact(p,directory,uid):
    s=p.lstat()
    if s.st_uid!=uid or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise ValueError("unapproved generation component type/owner")
    if not directory and s.st_nlink!=1:
        raise ValueError("generation file has other links")
    return s


def content_hash(p):
    with os.fdopen(os.open(p,os.O_NOFOLLOW|os.O_RDONLY),"rb") as f:
        return file_digest(f,"sha256").hexdigest()


def sync_dir(p):
    fd=os.open(p,os.O_NOFOLLOW|os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def seal(stage,published,receipt,prove,*,owner=0,group=101):
    """Call under producer lock; previous generations and any pointer stay untouched."""
    outer=fact(stage.parent,True,owner)
    start=fact(stage,True,owner)
    if stat.S_IMODE(outer.st_mode)!=0o700 or stat.S_IMODE(start.st_mode)!=0o700:
        raise ValueError("source stage is not private")
    if len(receipt)!=64 or any(c not in "0123456789abcdef" for c in receipt):
        raise ValueError("invalid pinned receipt")
    if {p.name for p in stage.iterdir()}!={NAME,VECTOR,MANIFEST}:
        raise ValueError("unregistered stage entries")
    fact(stage/VECTOR,True,owner)
    if {p.name for p in (stage/VECTOR).iterdir()}!=VECTOR_NAMES:
        raise ValueError("unregistered vector entries")
    dirs=[stage,stage/VECTOR]
    files=[stage/NAME,stage/MANIFEST,*[stage/VECTOR/name for name in sorted(VECTOR_NAMES)]]
    facts=[(p,fact(p,p in dirs,owner)) for p in dirs+files]
    if (stage/MANIFEST).stat().st_size>16384:
        raise ValueError("oversized manifest")
    raw=(stage/MANIFEST).read_bytes()
    if sha256(raw).hexdigest()!=receipt:
        raise ValueError("stage receipt differs")
    record=json.loads(raw)
    if (record.get("format")!="lex-public-serving-generation-v1" or
        set(record["vector_sha256"])!=VECTOR_NAMES or
        record["proof"]["matching_vectors"]!=record["proof"]["chunks"] or
        record["proof"]["chunks"]<=0):
        raise ValueError("invalid stage attestation")
    if content_hash(stage/NAME)!=record["catalogue_sha256"] or any(
        content_hash(stage/VECTOR/k)!=v for k,v in record["vector_sha256"].items()):
        raise ValueError("stage contents differ from receipt")
    if [fact(p,p in dirs,owner) for p,_ in facts]!=[s for _,s in facts]:
        # File access time may change during verification; compare stable fields.
        for p,s in facts:
            now=fact(p,p in dirs,owner)
            if (now.st_dev,now.st_ino,now.st_size,now.st_mtime_ns,now.st_ctime_ns)!=(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns):
                raise ValueError("stage moved during attestation")
    try:
        published.mkdir(mode=0o750)
        os.chown(published,owner,group)
        os.chmod(published,0o750)
        sync_dir(published.parent)
    except FileExistsError:
        pass
    root=fact(published,True,owner)
    if (root.st_gid,stat.S_IMODE(root.st_mode))!=(group,0o750) or root.st_dev!=start.st_dev:
        raise ValueError("unsafe public reader parent")
    target=published/("gen-"+receipt[:20])
    if os.path.lexists(target):
        raise FileExistsError("generation already exists; refuse second move")
    moved=False
    try:
        # Move the 0700 directory first. It cannot be traversed by
        # readers until its exact file/directory modes have been sealed.
        os.rename(stage,target)
        moved=True
        for p in files+[stage/VECTOR,stage]:
            new_path=target/p.relative_to(stage)
            os.chown(new_path,owner,group)
            os.chmod(new_path,0o550 if p in dirs else 0o440)
        sync_dir(target/VECTOR); sync_dir(target)
        sync_dir(published); sync_dir(stage.parent)
        proof=prove(target)
        if not proof:
            raise RuntimeError("no serving proof")
        return target,proof
    except BaseException:
        if moved:
            os.chmod(target,0o700)
            os.rename(target,stage)
            sync_dir(published)
        for p,s in reversed(facts):
            os.chown(p,s.st_uid,s.st_gid)
            os.chmod(p,stat.S_IMODE(s.st_mode))
        sync_dir(stage.parent)
        raise
