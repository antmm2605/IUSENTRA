import unittest
from lex_private_portainer_transaction import stage
from lex_private_stack_env import validated

class Transaction(unittest.TestCase):
    def plan(self, failure, drift=False):
        base=[{"name":"IUSENTRA_WEB_UID_GID","value":"'100:101'"},{"name":"ANOTHER_SETTING","value":"literal"}]
        observed=base
        calls=[]
        def get(): return {"Env":observed}
        def put(payload):
            nonlocal observed
            self.assertFalse(payload["Prune"])
            self.assertFalse(payload["RepullImageAndRedeploy"])
            observed=payload["Env"]
            calls.append("put")
        def verify_stack(obs,want):
            self.assertEqual(validated(obs["Env"]),validated(want))
        def verify_live(enabled):
            nonlocal observed
            if enabled and failure:
                if drift: observed=[*observed,{"name":"FOREIGN_CHANGE","value":"preserve"}]
                raise RuntimeError("forced")
        def revoke(grant):
            calls.append("revoked")
            return grant=="exact-fixture"
        action=lambda: stage(baseline=base,save_baseline=lambda env:calls.append("saved"),
                             create_grant=lambda:"exact-fixture",revoke_grant=revoke,
                             put=put,get=get,verify_stack=verify_stack,verify_live=verify_live)
        return action,calls,get,base
    def test_scoped_success(self):
        action,calls,get,base=self.plan(False)
        self.assertEqual(action(),"exact-fixture")
        self.assertEqual(calls,["saved","put"])
        self.assertEqual(validated(get()["Env"])["ANOTHER_SETTING"],"literal")
    def test_failure_revokes_before_restore(self):
        action,calls,get,base=self.plan(True)
        with self.assertRaises(RuntimeError): action()
        self.assertEqual(calls,["saved","put","revoked","put"])
        self.assertEqual(validated(get()["Env"]),validated(base))
    def test_drift_revokes_but_refuses_stack_overwrite(self):
        action,calls,get,_=self.plan(True,True)
        with self.assertRaises(ValueError): action()
        self.assertEqual(calls,["saved","put","revoked"])
        self.assertEqual(validated(get()["Env"])["FOREIGN_CHANGE"],"preserve")
if __name__=="__main__": unittest.main()
