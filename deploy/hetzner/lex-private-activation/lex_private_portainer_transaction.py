"""Orchestrate the known stack transaction; never emit payloads or credentials."""
from lex_private_activation_gate import REVISION, must
from lex_private_stack_env import prepare, restore

REFERENCE = 'refs/tags/iusentra-release-' + REVISION


def payload(env):
    return {'RepositoryReferenceName': REFERENCE, 'Env': env,
            'Prune': False, 'RepullImageAndRedeploy': False}


def stage(*, baseline, save_baseline, create_grant, revoke_grant,
          put, get, verify_stack, verify_live):
    """All callbacks must be guarded by the caller's single release lock.

    save_baseline stores private inputs locally before any writes. verify_live
    independently checks Docker and the web route (not only API status).
    """
    next_env = prepare(baseline)
    verify_stack(get(), baseline)
    save_baseline(baseline)
    grant = create_grant()
    attempted = False
    try:
        verify_stack(get(), baseline)
        attempted = True
        put(payload(next_env))
        verify_stack(get(), next_env)
        verify_live(True)
    except BaseException:
        # Revocation must come first, even if a same-release restart is in flight.
        try:
            must(revoke_grant(grant) is True, 'new-grant-not-revoked')
        finally:
            if attempted:
                observed = get()
                verify_stack(observed, observed.get('Env'))
                prior = restore(observed['Env'], baseline)
                if prior is not None:
                    put(payload(prior))
                verify_stack(get(), baseline)
                verify_live(False)
        raise
    return grant
