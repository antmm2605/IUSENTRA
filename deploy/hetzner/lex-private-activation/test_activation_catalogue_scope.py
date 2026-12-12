from copy import deepcopy
import unittest

from lex_private_activation_gate import (
    REVISION, SERVICES, PUBLIC_PAIR, PUBLIC_LIBRARY, ActivationRefused,
    stack_fingerprint, verify_services,
)
from lex_private_stack_env import entry_rows


class CatalogueScope(unittest.TestCase):
    def stack(self):
        env = entry_rows({
            "IUSENTRA_WEB_UID_GID": "100:101",
            "IUSENTRA_WEB_NORMATTIVA_DB": repr(PUBLIC_PAIR + "/normattiva.sqlite"),
            "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR": repr(PUBLIC_PAIR + "/vettori_normattiva"),
            "PCT_CODICI_LEGGI_DB": repr(PUBLIC_LIBRARY),
        })
        return {"Id": 4, "Name": "iusentra", "EndpointId": 2, "Env": env,
                "GitConfig": {"ConfigHash": REVISION,
                              "URL": "https://github.com/antmm2605/IUSENTRA",
                              "ReferenceName": "refs/tags/iusentra-release-" + REVISION},
                "AdditionalFiles": ["deploy/hetzner/docker-compose.portainer-release.yml"]}

    def services(self):
        rows = {}
        for name in SERVICES:
            env, mounts, user = [], [], "root"
            if name in {"scheduler-worker", "ocr-worker"}:
                env += ["PCT_NORMATTIVA_DB=/data/normativa/normattiva.sqlite",
                        "LEX_NORMATTIVA_VETTORI_DIR="]
            if name == "app":
                user = "100:101"
                env += ["PCT_NORMATTIVA_DB=" + PUBLIC_PAIR + "/normattiva.sqlite",
                        "LEX_NORMATTIVA_VETTORI_DIR=" + PUBLIC_PAIR + "/vettori_normattiva",
                        "PCT_CODICI_LEGGI_DB=" + PUBLIC_LIBRARY]
                mounts = [{"Type": "bind", "RW": False,
                           "Destination": "/run/iusentra-lex-voice-private/" + leaf,
                           "Source": "/opt/iusentra/lex-voice-private/" + leaf}
                          for leaf in ("control", "socket")]
            rows[name] = {"Id": name, "Name": "/iusentra-" + name, "Image": "sha256:test",
                          "State": {"Running": True, "Health": {"Status": "healthy"}},
                          "Config": {"Env": env, "User": user}, "Mounts": mounts}
        return rows

    def test_stack_rejects_expected_and_observed_consistently_wrong_pair(self):
        stack = self.stack()
        self.assertEqual(stack_fingerprint(stack, 2, stack["Env"]), 4)
        other = deepcopy(stack)
        for row in other["Env"]:
            if row["name"] == "IUSENTRA_WEB_NORMATTIVA_VETTORI_DIR":
                row["value"] = "/wrong/vettori_normattiva"
        with self.assertRaisesRegex(ActivationRefused, "public-catalogue-stack"):
            stack_fingerprint(other, 2, other["Env"])

    def test_activation_preserves_app_catalogue_worker_configuration_and_ids(self):
        baseline = self.services()
        self.assertTrue(verify_services(baseline, "sha256:test", False))
        active = deepcopy(baseline)
        active["app"]["Id"] += "-new"
        active["app"]["Config"]["Env"] += ["IUSENTRA_LEX_PRIVATE_DEMO=1"]
        self.assertTrue(verify_services(active, "sha256:test", True, previous=baseline))
        wrong = deepcopy(active)
        wrong["app"]["Config"]["Env"][0] = "PCT_NORMATTIVA_DB=/data/normativa/normattiva.sqlite"
        with self.assertRaisesRegex(ActivationRefused, "public-catalogue-web"):
            verify_services(wrong, "sha256:test", True, previous=baseline)
        wrong = deepcopy(active)
        wrong["scheduler-worker"]["Config"]["Env"][0] = "PCT_NORMATTIVA_DB=" + PUBLIC_PAIR + "/normattiva.sqlite"
        with self.assertRaisesRegex(ActivationRefused, "public-catalogue-worker"):
            verify_services(wrong, "sha256:test", True, previous=baseline)
