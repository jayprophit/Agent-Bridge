"""Independent M1C regressions. Real policy, executor, filesystem and processes.
Only the model is scripted. Explicit exception injection below tests cleanup,
never substitutes for a successful executor effect or the unchanged IDE suite.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import aether_policy_bridge as policy
from actions import map_action_outcome
from bridge import build_task_result, run_bridge
from competence import CompetenceTracker
from config import BridgeConfig
from events import EventBus
from executor import Executor
from policy import PreApprovedApproval
from tests.helpers import FakeProvider


class Fixture(unittest.TestCase):
    def setUp(self):
        policy.reset_policy_engine()
        self.tmp = tempfile.TemporaryDirectory(prefix='m1c_fixture_')
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(policy.reset_policy_engine)
        self.ws = Path(self.tmp.name).resolve() / 'proj'
        self.ws.mkdir()
        self.sid = 'm1c-session-a'
        self.ex = Executor(self.ws, session_id=self.sid, shell_timeout_s=1)

    def grant(self, action, resource):
        r = policy.issue_approved_action_grant(self.sid, str(self.ws), action, resource)
        self.assertTrue(r['granted'], r)
        return r

    def query(self, cap, resource, sid=None, principal=None, genesis_id=''):
        return policy.evaluate_capability_request(
            subject=policy.workspace_subject(str(self.ws), sid or self.sid),
            capability=cap, resource=f'workspace:{self.ws}/{resource}'.replace('\\','/'),
            principal=principal, genesis_id=genesis_id)

    def summary(self, action, result, executed=None, kind=None, journal=None):
        session = SimpleNamespace(session_id=self.sid, task_id='m1c-task',
            status='COMPLETED', mode='build', models={}, revision=0)
        ex = SimpleNamespace(journal=journal or [])
        return build_task_result(session,
            [{'action':action, 'result':result, 'executed':executed,
              'dispatch_attempted':True, 'kind':kind}], ex, {}, {},
            CompetenceTracker(), 0.0, 'fixture completed', True)

    def outcome(self, result):
        session = SimpleNamespace(session_id=self.sid, pending_approvals={},
            tasks={'m1c-task':SimpleNamespace(status='COMPLETED', result=result)})
        return map_action_outcome(session, 'm1c-task', 'm1c-action')


class TestM1CPolicy(Fixture):
    def test_exact_posix_or_native_write_query_matches(self):
        issued = self.grant('write','gate.txt')
        self.assertEqual(issued['resource'],
                         f'workspace:{self.ws}/gate.txt'.replace('\\','/'))
        self.assertTrue(self.ex._check_policy('write','gate.txt')['allowed'])

    def test_exact_test_command_query_matches(self):
        self.grant('test','python probe.py')
        self.assertTrue(self.ex._check_policy('test','python probe.py')['allowed'])
        self.assertFalse(self.ex._check_policy('test','python other.py')['allowed'])

    def test_default_deny_and_principal_is_not_authority(self):
        for principal in (None, {'kind':'owner','id':'o'},
                          {'kind':'genesis','id':'g'}, {'kind':'worker','id':'w'}):
            self.assertFalse(self.query('filesystem:write','gate.txt',principal=principal)['allowed'])

    def test_neighbor_and_capability_escalation_denied(self):
        self.grant('write','gate.txt')
        for resource in ('neighbor.txt','../proj-other/gate.txt'):
            self.assertFalse(self.query('filesystem:write',resource)['allowed'])
        for cap in ('filesystem:delete','shell:execute','owner:net'):
            self.assertFalse(self.query(cap,'gate.txt')['allowed'])

    def test_other_session_cannot_use_exact_grant(self):
        self.grant('write','gate.txt')
        self.assertFalse(self.query('filesystem:write','gate.txt',sid='m1c-session-b')['allowed'])
        other=Executor(self.ws, session_id='m1c-session-b')
        r=other.dispatch({'action':'write','path':'gate.txt','content':'no'})
        self.assertEqual(r['kind'],'POLICY_DENIED')
        self.assertFalse((self.ws/'gate.txt').exists())

    def test_principal_impersonation_and_malformed_context_denied(self):
        self.grant('write','gate.txt')
        for principal in ({'kind':'worker','id':'genesis-known'},
                          {'kind':'unknown','id':'w'}, {'kind':'worker','id':''},
                          {'kind':'worker','id':'w','on_behalf_of':'w'}, 'owner'):
            self.assertFalse(self.query('filesystem:write','gate.txt',
                principal=principal,genesis_id='genesis-known')['allowed'])
        # Principal context is not a new authority namespace: valid contexts
        # do not widen a grant, but are not blanket-denied when one exists.
        self.assertTrue(self.query('filesystem:write','gate.txt',
            principal={'kind':'worker','id':'worker-other'},genesis_id='genesis-known')['allowed'])

    def test_globs_absolute_and_escape_references_refused(self):
        for resource in ('','../outside','../../outside','/absolute',
                         'workspace:/absolute','C:/absolute','*.txt','x?y','[a]','{a,b}'):
            with self.subTest(resource=resource):
                self.assertFalse(policy.issue_approved_action_grant(
                    self.sid,str(self.ws),'write',resource)['granted'])

    def test_aliases_only_name_same_in_workspace_effect(self):
        self.grant('write','sub/../gate.txt')
        self.assertTrue(self.ex._check_policy('write','gate.txt')['allowed'])
        self.assertFalse(self.ex._check_policy('write','../proj-other/gate.txt')['allowed'])

    def test_command_argv_aliases_are_not_path_equivalences(self):
        self.grant('test','python probe.py a/b')
        self.assertTrue(self.ex._check_policy('test','python probe.py a/b')['allowed'])
        self.assertFalse(self.ex._check_policy('test','python probe.py a\\\\b')['allowed'])
        self.assertFalse(self.ex._check_policy('test','python probe.py a/./b')['allowed'])
        self.assertFalse(self.ex._check_policy('test','python probe.py a/../b')['allowed'])

    def test_command_prefix_does_not_authorize_lexical_escape(self):
        policy.issue_session_workspace_grants(self.sid,str(self.ws),'AUTO_SAFE')
        self.assertFalse(self.query('shell:execute','../proj-other/python')['allowed'])
        self.assertFalse(self.query('shell:execute','sub/../python')['allowed'])

    def test_precise_revocation_not_workspace_wide(self):
        self.grant('write','gate.txt');self.grant('write','other.txt')
        self.assertTrue(policy.revoke_approved_action_grant(self.sid,str(self.ws),'write','gate.txt'))
        self.assertFalse(self.ex._check_policy('write','gate.txt')['allowed'])
        self.assertTrue(self.ex._check_policy('write','other.txt')['allowed'])
        self.assertFalse(policy.revoke_approved_action_grant(self.sid,str(self.ws),'write','gate.txt'))


class TestM1CRealExecutor(Fixture):
    def test_approved_write_actual_readback_hash_and_journal(self):
        self.grant('write','gate.txt'); text='m1c actual effect\n'
        r=self.ex.dispatch({'action':'write','path':'gate.txt','content':text},action_id='write-1')
        self.assertTrue(r['ok']);self.assertTrue(r['executed']);self.assertTrue(r['effect_verified'])
        self.assertTrue(r['authorization_granted']);self.assertTrue(r['execution_started'])
        data=(self.ws/'gate.txt').read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),hashlib.sha256(text.encode()).hexdigest())
        self.assertEqual(self.ex.journal[-1]['path'],'gate.txt')

    def test_utf8_and_newlines_preserve_exact_requested_bytes(self):
        for text in ('unicode \u03b1\n','crlf\r\n','carriage\rreturn'):
            with self.subTest(text=repr(text)):
                self.grant('write','bytes.txt')
                r=self.ex.dispatch({'action':'write','path':'bytes.txt','content':text})
                self.assertTrue(r['verified']);self.assertTrue(r['effect_verified'])
                self.assertEqual((self.ws/'bytes.txt').read_bytes(),text.encode('utf-8'))
                self.assertEqual(self.ex.journal[-1]['bytes'],len(text.encode('utf-8')))
                policy.revoke_approved_action_grant(self.sid,str(self.ws),'write','bytes.txt')

    def test_mocked_readback_mismatch_is_not_verified_success(self):
        self.grant('write','mismatch.txt')
        with patch.object(Path,'read_text',return_value='corrupt'):
            r=self.ex.dispatch({'action':'write','path':'mismatch.txt','content':'expected'})
        self.assertFalse(r['ok']);self.assertEqual(r['kind'],'VERIFICATION_FAILED')
        self.assertIs(r['executed'],True);self.assertIs(r['effect_verified'],False)
        self.assertIs(r['verified'],False)

    def test_portable_escape_names_are_not_posix_filenames(self):
        from executor import SandboxViolation
        for raw in ('..\\\\outside','sub\\\\..\\\\..\\\\outside','C:/Windows/outside',
                    'Z:relative','\\\\\\\\m1c-fixture-host\\\\share\\\\escape'):
            with self.subTest(path=raw):
                with self.assertRaises(SandboxViolation):self.ex.sandbox.resolve(raw)

    def test_authorized_backslash_alias_resolves_to_same_file(self):
        self.grant('write','sub/gate.txt')
        r=self.ex.dispatch({'action':'write','path':'sub\\\\gate.txt','content':'same effect'})
        self.assertTrue(r['ok'])
        self.assertEqual((self.ws/'sub/gate.txt').read_bytes(),b'same effect')

    def test_neighbor_refused_before_execution_and_no_journal(self):
        self.grant('write','gate.txt'); seen=[];self.ex.execution_observer=lambda n,f:seen.append(n)
        r=self.ex.dispatch({'action':'write','path':'neighbor.txt','content':'no'})
        self.assertEqual(r['kind'],'POLICY_DENIED');self.assertIs(r['executed'],False)
        self.assertIs(r['authorization_granted'],False);self.assertIs(r['execution_started'],False)
        self.assertNotIn('execution.started',seen);self.assertEqual(self.ex.journal,[])
        self.assertFalse((self.ws/'neighbor.txt').exists())

    def test_rejected_command_never_enters_launch_method(self):
        seen=[];self.ex.execution_observer=lambda n,f:seen.append(n)
        # Guard is a negative assertion, never a fabricated process result.
        with patch.object(self.ex,'do_shell',side_effect=AssertionError('must never enter shell')) as guard:
            r=self.ex.dispatch({'action':'test','command':'python probe.py'})
        guard.assert_not_called();self.assertEqual(r['kind'],'POLICY_DENIED')
        self.assertIs(r['command_launched'],False);self.assertNotIn('command.launched',seen)

    def command(self,name,code):
        (self.ws/name).write_text(code,encoding='utf-8')
        cmd='python '+name;self.grant('test',cmd)
        return cmd,self.ex.dispatch({'action':'test','command':cmd})

    def test_real_successful_test_command_and_event_order(self):
        seen=[];self.ex.execution_observer=lambda n,f:seen.append(n)
        cmd,r=self.command('pass_probe.py','print("fixture")\n')
        self.assertEqual(r['exit_code'],0);self.assertTrue(r['command_launched']);self.assertTrue(r['executed'])
        self.assertGreater(r['pid'],0)
        self.assertLess(seen.index('authorization.granted'),seen.index('execution.started'))
        self.assertLess(seen.index('execution.started'),seen.index('command.launched'))

    def test_real_failed_test_is_executed_not_policy_denied(self):
        cmd,r=self.command('fail_probe.py','raise SystemExit(7)\n')
        self.assertEqual(r['exit_code'],7);self.assertFalse(r['ok']);self.assertTrue(r['executed'])
        tr=self.summary({'action':'test','command':cmd},r,executed=True,kind='TEST_FAILURE')
        self.assertTrue(tr['operation_succeeded']);self.assertFalse(tr['tests']['all_passed'])
        self.assertEqual(self.outcome(tr)['outcome'],'SUCCEEDED')

    def test_shell_profile_refusal_not_fabricated_command(self):
        cmd='python probe.py > forbidden.txt';self.grant('test',cmd)
        r=self.ex.dispatch({'action':'test','command':cmd})
        self.assertIs(r['command_launched'],False);self.assertIs(r['executed'],False)
        tr=self.summary({'action':'test','command':cmd},r,executed=False,kind='EXECUTION_ERROR')
        self.assertEqual(tr['commands_executed'],[]);self.assertFalse(tr['effect_achieved'])
        self.assertEqual(self.outcome(tr)['outcome'],'FAILED')

    def test_launch_failure_is_not_execution(self):
        self.ex.allowlist=set(self.ex.allowlist)|{'m1c-no-such-executable'}
        cmd='m1c-no-such-executable';self.grant('shell',cmd)
        r=self.ex.dispatch({'action':'shell','command':cmd})
        self.assertIs(r['executed'],False);self.assertIs(r['command_launched'],False)
        self.assertIsNone(r['exit_code'])

    def test_real_timeout_reports_launched_but_not_completed(self):
        cmd,r=self.command('timeout_probe.py','import time\ntime.sleep(10)\n')
        self.assertTrue(r['command_launched']);self.assertTrue(r['executed']);self.assertIsNone(r['exit_code'])
        tr=self.summary({'action':'test','command':cmd},r,executed=True,kind='TIMEOUT')
        self.assertFalse(tr['operation_succeeded']);self.assertEqual(self.outcome(tr)['outcome'],'FAILED')

    def test_replay_reads_world_not_fresh_execution(self):
        self.grant('write','gate.txt');action={'action':'write','path':'gate.txt','content':'verified'}
        first=self.ex.dispatch(action,action_id='same');self.assertTrue(first['ok'])
        policy.revoke_approved_action_grant(self.sid,str(self.ws),'write','gate.txt')
        count=len(self.ex.journal);r=self.ex.dispatch(action,action_id='same')
        self.assertTrue(r['dedup']);self.assertTrue(r['effect_verified']);self.assertIs(r['executed'],False)
        self.assertEqual(len(self.ex.journal),count);self.assertEqual((self.ws/'gate.txt').read_text(),'verified')

    def test_tampered_replay_fails_world_verification(self):
        self.grant('write','gate.txt');a={'action':'write','path':'gate.txt','content':'verified'}
        self.assertTrue(self.ex.dispatch(a,action_id='same')['ok'])
        (self.ws/'gate.txt').write_text('tampered',encoding='utf-8')
        r=self.ex.dispatch(a,action_id='same')
        self.assertEqual(r['kind'],'STALE_IDEMPOTENCY_RECORD');self.assertIs(r['executed'],False)
        self.assertEqual((self.ws/'gate.txt').read_text(),'tampered')

    def test_symlink_escape_not_authorized_by_lexical_grant(self):
        outside=Path(self.tmp.name)/'outside.txt';outside.write_text('outside',encoding='utf-8')
        link=self.ws/'link.txt'
        try:link.symlink_to(outside)
        except (OSError,NotImplementedError):
            self.skipTest('native symlink creation unavailable; not simulated')
        self.grant('write','link.txt')
        r=self.ex.dispatch({'action':'write','path':'link.txt','content':'no'})
        self.assertFalse(r['ok']);self.assertEqual(outside.read_text(),'outside')


class TestM1COutcome(Fixture):
    def test_prelaunch_refusal_survives_misleading_legacy_history_flag(self):
        a={'action':'test','command':'python probe.py'};r=self.ex.dispatch(a)
        tr=self.summary(a,r,executed=True,kind='POLICY_DENIED')
        self.assertEqual(tr['commands_executed'],[]);self.assertEqual(tr['tests']['ran'],0)
        self.assertFalse(tr['effect_achieved']);self.assertTrue(tr['blocked'])
        self.assertEqual(self.outcome(tr)['outcome'],'DENIED')

    def test_read_succeeds_without_mutation_effect(self):
        (self.ws/'read.txt').write_text('data',encoding='utf-8')
        a={'action':'read','path':'read.txt'};r=self.ex.dispatch(a)
        tr=self.summary(a,r,executed=True)
        self.assertFalse(tr['effect_achieved']);self.assertTrue(tr['operation_succeeded'])
        self.assertEqual(self.outcome(tr)['outcome'],'SUCCEEDED')

    def test_completed_loop_without_operation_evidence_is_unknown(self):
        self.assertEqual(self.outcome({})['outcome'],'UNKNOWN_OUTCOME')

    def test_unsuccessful_write_not_succeeded_by_loop_completion(self):
        a={'action':'write','path':'gate.txt','content':'x'}
        tr=self.summary(a,{'ok':False,'executed':False},executed=False,kind='EXECUTION_ERROR')
        self.assertEqual(self.outcome(tr)['outcome'],'FAILED')

    def test_failed_readback_journal_does_not_claim_verified_effect(self):
        a={'action':'write','path':'gate.txt','content':'x'}
        tr=self.summary(a,{'ok':False,'executed':True,'verified':False},executed=True,
            kind='VERIFICATION_FAILED',journal=[{'action':'write','path':'gate.txt','ok':False}])
        self.assertEqual(tr['files_created'],[]);self.assertFalse(tr['effect_achieved'])
        self.assertEqual(self.outcome(tr)['outcome'],'FAILED')


class TestM1CGrantLifetime(Fixture):
    def run_script(self,action,bus=None):
        cfg=BridgeConfig(workspace=self.ws, mode='build', approval='ASK_ALL_WRITES',
            max_steps=4,non_interactive=False,enable_reviewer=False,session_id=self.sid)
        provider=FakeProvider([json.dumps(action),'{"action":"finish","message":"done"}'])
        with patch('bridge.EventBus',return_value=bus or EventBus()):
            return run_bridge(cfg,'M1C disposable fixture',provider=provider,
                              approval_interface=PreApprovedApproval(default='approve-once'))

    def test_exception_revokes_grant_without_fake_success(self):
        a={'action':'write','path':'gate.txt','content':'x'}
        with patch.object(Executor,'dispatch',side_effect=RuntimeError('injected cleanup fault')):
            with self.assertRaises(RuntimeError):self.run_script(a)
        self.assertFalse(self.ex._check_policy('write','gate.txt')['allowed'])
        self.assertFalse((self.ws/'gate.txt').exists())

    def test_cancel_between_approval_and_dispatch_revokes(self):
        import bridge
        bus=EventBus();bus.subscribe('dispatch.requested',lambda e:bridge.request_cancel())
        self.run_script({'action':'write','path':'gate.txt','content':'x'},bus)
        self.assertFalse(self.ex._check_policy('write','gate.txt')['allowed'])
        self.assertFalse((self.ws/'gate.txt').exists())

    def test_real_postapproval_revocation_preserves_policy_denial(self):
        bus=EventBus()
        bus.subscribe('dispatch.requested',lambda e:policy.revoke_approved_action_grant(
            self.sid,str(self.ws),'write','gate.txt'))
        out=self.run_script({'action':'write','path':'gate.txt','content':'x'},bus)
        h=next(h for h in out['history'] if h.get('dispatch_attempted'))
        self.assertEqual(h['result']['kind'],'POLICY_DENIED');self.assertIs(h['executed'],False)
        self.assertEqual(h['kind'],'POLICY_DENIED');self.assertNotIn('execution.started',[e['event'] for e in bus.history])
        self.assertFalse((self.ws/'gate.txt').exists());self.assertFalse(self.ex._check_policy('write','gate.txt')['allowed'])

    def test_partial_multi_resource_issue_is_cleaned(self):
        (self.ws/'src.txt').write_text('fixture',encoding='utf-8')
        original=policy.issue_approved_action_grant; calls=[]
        def issue(sid,ws,action,resource,**kw):
            calls.append(resource)
            if resource=='dst.txt':return {'granted':False,'reason':'injected second-grant refusal'}
            return original(sid,ws,action,resource,**kw)
        with patch.object(policy,'issue_approved_action_grant',side_effect=issue):
            self.run_script({'action':'copy','src':'src.txt','dest':'dst.txt'})
        self.assertEqual(calls,['src.txt','dst.txt'])
        self.assertFalse(self.ex._check_policy('copy','src.txt')['allowed'])
        self.assertFalse((self.ws/'dst.txt').exists())


class TestM1CLiveApproval(unittest.TestCase):
    def setUp(self):
        from tests.test_actions_intake import LiveIntake
        policy.reset_policy_engine();self.addCleanup(policy.reset_policy_engine)
        self.svc=LiveIntake(external_approvals=True);self.addCleanup(self.svc.close)
        self.c=self.svc.client

    def wait(self,aid):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            r=self.c.action_status(aid)
            if r.get('outcome') in ('SUCCEEDED','DENIED','FAILED','CANCELLED'):return r
            time.sleep(.05)
        self.fail('bounded outcome wait expired')

    def pending(self,aid):
        r=self.c.submit_action(aid,'write',aid+'.txt',workspace=str(self.svc.ws),
            payload={'content':aid},approval='ASK_ALL_WRITES',interactive=True)
        self.assertEqual(r['outcome'],'WAITING_APPROVAL');return r

    def test_single_use_approval_and_verified_file(self):
        r=self.pending('one');self.c.approve(r['session_id'],r['approval_id'])
        final=self.wait('one');self.assertEqual(final['outcome'],'SUCCEEDED')
        self.assertEqual((self.svc.ws/'one.txt').read_text(),'one')
        from client import ClientError
        with self.assertRaises(ClientError):self.c.approve(r['session_id'],r['approval_id'])
        self.assertFalse(Executor(self.svc.ws,session_id=r['session_id'])._check_policy('write','one.txt')['allowed'])

    def test_approval_id_is_consumed_before_worker_can_drain(self):
        r=self.pending('atomic');session=self.svc.rt.get_session(r['session_id'])
        # This is the real session RLock, not a timing guess or fake executor.
        # Hold it so the awakened worker cannot remove the pending entry for us.
        with session.lock:
            session.resolve_approval(r['approval_id'],'approve-once')
            self.assertNotIn(r['approval_id'],session.pending_approvals)
            with self.assertRaises(KeyError):session.resolve_approval(r['approval_id'],'deny')
        self.assertEqual(self.wait('atomic')['outcome'],'SUCCEEDED')
        self.assertEqual((self.svc.ws/'atomic.txt').read_bytes(),b'atomic')

    def test_resolved_deny_is_not_listed_as_waiting(self):
        r=self.pending('denied');session=self.svc.rt.get_session(r['session_id'])
        with session.lock:
            session.resolve_approval(r['approval_id'],'deny')
            self.assertNotIn(r['approval_id'],session.pending_approvals)
        self.assertEqual(self.wait('denied')['outcome'],'DENIED')
        self.assertFalse((self.svc.ws/'denied.txt').exists())

    def test_live_cancel_waiting_approval_has_no_effect(self):
        r=self.pending('cancelled');self.c.cancel(r['session_id'],r['task_id'])
        self.assertEqual(self.wait('cancelled')['outcome'],'CANCELLED')
        self.assertFalse((self.svc.ws/'cancelled.txt').exists())

    def test_live_duplicate_request_keeps_one_verified_task(self):
        r=self.pending('replay');self.c.approve(r['session_id'],r['approval_id'])
        first=self.wait('replay')
        second=self.c.submit_action('replay','write','replay.txt',workspace=str(self.svc.ws),
            payload={'content':'replay'},approval='ASK_ALL_WRITES',interactive=True)
        self.assertEqual(first['task_id'],second['task_id']);self.assertEqual(second['outcome'],'SUCCEEDED')
        self.assertEqual((self.svc.ws/'replay.txt').read_text(),'replay')
