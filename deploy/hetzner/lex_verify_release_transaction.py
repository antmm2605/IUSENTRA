from pathlib import Path
import ast
import hashlib

path = Path(__file__).with_name("lex_restore_portainer.sh")
source = path.read_text().split("<<'PY_RESTORE'\n", 1)[1].rsplit("\nPY_RESTORE", 1)[0]
parsed = ast.parse(source)
last = parsed.body.pop()
assert isinstance(last, ast.If)
exec(compile(parsed, str(path), "exec"), globals())

prior = b"VALUE=fictitious\n"
assert revert_bytes(append_bytes(prior), hashlib.sha256(prior).hexdigest()) == prior
try:
    revert_bytes(append_bytes(b"ALTERED=1\n" + prior), hashlib.sha256(prior).hexdigest())
except ValueError:
    pass
else:
    raise AssertionError("environment guard bypassed")

a, b = "a"*40, "b"*40
snapshot = dict(old_sha=a, redeploy={"Env": [{"name": "KEEP", "value": "match"}]})
stack = dict(Name="iusentra", EntryPoint=ENTRY, AdditionalFiles=[ADDON],
             GitConfig={"ConfigHash":a, "ReferenceName":f"refs/tags/iusentra-release-{b}", "URL":REPO},
             Env=[{"name":"KEEP","value":"match"},{"name":FLAG,"value":"100:101"}])
assert recovery_stack_in_scope(stack, snapshot, b)==a
stack['Env'][0]['value']='changed'
try:
    recovery_stack_in_scope(stack, snapshot, b)
except ValueError:
    pass
else:
    raise AssertionError("unrelated Env overwritten")
print("LEX_SYNTHETIC_ENV_AND_PORTAINER_ROLLBACK_GUARDS_OK")
