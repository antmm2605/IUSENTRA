"""Plan only the two allowed web-only Lex stack environment opt-ins."""
SHARED = frozenset({
    "IUSENTRA_LEX_PRIVATE_DEMO",
    "IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT",
    "IUSENTRA_LEX_PRIVATE_DEMO_GRANT",
})
OWN = {
    "IUSENTRA_WEB_LEX_PRIVATE_DEMO": "'1'",
    "IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT": "'portainer-bind'",
}

class ScopeRefused(ValueError):
    """Emit only coarse reasons because the complete stack environment is private."""

def validated(entries):
    if not isinstance(entries, list):
        raise ScopeRefused("stack-env-shape")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"name", "value"}:
            raise ScopeRefused("stack-env-entry-shape")
        name, value = entry["name"], entry["value"]
        if not isinstance(name, str) or not isinstance(value, str) or not name or name in result:
            raise ScopeRefused("stack-env-entry-value")
        result[name] = value
    if SHARED & result.keys():
        raise ScopeRefused("raw-pilot-values-in-shared-environment")
    if result.get("IUSENTRA_WEB_UID_GID") not in {"100:101", "'100:101'"}:
        raise ScopeRefused("web-identity-not-verified")
    return result

def entry_rows(mapping):
    return [{"name": name, "value": val} for name, val in sorted(mapping.items())]

def _verify_off(baseline):
    if baseline.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO") not in {None, "0", "'0'"}:
        raise ScopeRefused("existing-pilot-configuration")
    if baseline.get("IUSENTRA_WEB_LEX_PRIVATE_DEMO_TRANSPORT") not in {None, "portainer-bind", "'portainer-bind'"}:
        raise ScopeRefused("unexpected-off-transport")

def prepare(entries):
    baseline = validated(entries)
    _verify_off(baseline)
    return entry_rows(baseline | OWN)

def restore(current, prior):
    observed, approved = validated(current), validated(prior)
    _verify_off(approved)
    if observed == approved:  # no redeploy necessary
        return None
    if observed != approved | OWN:
        raise ScopeRefused("unrelated-stack-environment-drift")
    return entry_rows(approved)
