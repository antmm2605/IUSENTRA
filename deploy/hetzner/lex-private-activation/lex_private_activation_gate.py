"""Pure checks for a two-variable, app-only activation on an unchanged release."""
from lex_private_stack_env import validated

WEB = "100:101"
PUBLIC_PAIR = "/data/normativa/.lex-read-catalogue/gen-1b15bba9e900938972cc"
PUBLIC_LIBRARY = "/data/normativa/biblioteca-20261030-1cd5fa4a/codici_leggi.sqlite"
REVISION = "1e73d207feb40579a6df6452645cd84103567164"
SERVICES = {"app", "static-assets", "scheduler-worker", "ocr-worker"}
FLAG = "IUSENTRA_LEX_PRIVATE_DEMO"
TRANSPORT = "IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT"
GRANT = "IUSENTRA_LEX_PRIVATE_DEMO_GRANT"


class ActivationRefused(ValueError):
    """Emit only assertion names, never configuration or identifiers."""


def must(value, name):
    if not value:
        raise ActivationRefused(name)


def stack_fingerprint(stack, endpoint, expected_env):
    git = stack.get("GitConfig") or {}
    must(stack.get("Name") == "iusentra" and stack.get("EndpointId") == endpoint, "wrong-stack")
    must(git.get("ConfigHash") == REVISION, "wrong-release")
    must(git.get("URL") in ("https://github.com/antmm2605/IUSENTRA",
                            "https://github.com/antmm2605/IUSENTRA.git"), "wrong-repository")
    must(git.get("ReferenceName") == "refs/tags/iusentra-release-" + REVISION, "wrong-reference")
    must(stack.get("AdditionalFiles") == ["deploy/hetzner/docker-compose.portainer-release.yml"],
         "wrong-release-overlay")
    stack_env = validated(stack.get("Env"))
    must(stack_env == validated(expected_env), "unexpected-env")
    for key, path in (("IUSENTRA_WEB_NORMATTIVA_DB", PUBLIC_PAIR + "/normattiva.sqlite"),
                      ("IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR", PUBLIC_PAIR + "/vettori_normattiva"),
                      ("PCT_CODICI_LEGGI_DB", PUBLIC_LIBRARY)):
        must(stack_env.get(key) in {path, repr(path)}, "public-catalogue-stack-config-changed")
    return stack["Id"]


def verify_services(services, immutable_image, enabled, *, previous=None):
    must(set(services) == SERVICES, "unverified-service-scope")
    for name,obj in services.items():
        state,config=obj["State"],obj["Config"]
        must(state["Running"] and state["Health"]["Status"]=="healthy", "service-not-healthy")
        must(obj["Image"] == immutable_image, "image-change")
        env = {}
        for kv in config.get("Env", []):
            key, sep, value = kv.partition("=")
            must(sep and key not in env, "unexpected-container-env")
            env[key] = value
        must(GRANT not in env, "grant-in-environment")
        if name == "app":
            must(config.get("User")==WEB and obj.get("Name")=="/iusentra-app", "web-identity")
            must(env.get("PCT_NORMATTIVA_DB") == PUBLIC_PAIR + "/normattiva.sqlite"
                 and env.get("LEX_NORMATTIVA_VETTORI_DIR") == PUBLIC_PAIR + "/vettori_normattiva"
                 and env.get("PCT_CODICI_LEGGI_DB") == PUBLIC_LIBRARY, "public-catalogue-web-config-changed")
            must(env.get(FLAG, "0")==("1" if enabled else "0"), "web-feature-state")
            must(env.get(TRANSPORT, "portainer-bind")=="portainer-bind", "web-transport")
            for leaf in ("control", "socket"):
                target = "/run/iusentra-lex-voice-private/" + leaf
                binds = [m for m in obj.get("Mounts",[]) if m["Destination"]==target]
                must(len(binds)==1 and binds[0]["Source"]=="/opt/iusentra/lex-voice-private/"+leaf
                     and binds[0]["Type"]=="bind" and binds[0]["RW"] is False, "web-narrow-bind-scope")
        else:
            if name in {"scheduler-worker", "ocr-worker"}:
                must(env.get("PCT_NORMATTIVA_DB") == "/data/normativa/normattiva.sqlite"
                     and env.get("LEX_NORMATTIVA_VETTORI_DIR","") in {"", "/data/normativa/vettori_normattiva"},
                     "public-catalogue-worker-config-changed")
            must(not {FLAG,TRANSPORT}.intersection(env), "voice-leaked-to-other-service")
            must(not any(m["Destination"].startswith("/run/iusentra-lex-voice-private/")
                         for m in obj.get("Mounts",[])), "private-bind-leaked-to-other-service")
            if previous is not None:
                must(obj["Id"]==previous[name]["Id"], "unrelated-service-recreated")
    return True
