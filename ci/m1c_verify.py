"""Bounded real-host verification. No original assertion is replaced.
Raw pytest/service output is not retained. Only sanitized JUnit identities,
counts, exception classes/source locations and hashes are published.
"""
from pathlib import Path
import hashlib
import base64
import zlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
IDE=ROOT/'.ci/ide/workspace'
BASE=ROOT/'.ci/bridge-baseline'
OUT=ROOT/'.ci/m1c-sanitized'
PRIVATE=ROOT/'.ci/m1c-private'
CORE=['aether_policy_bridge.py','executor.py','bridge.py','actions.py','runtime.py']
EXISTING=['test_executor_v01.py','test_executor_v02.py','test_policy_deny_gate.py',
 'test_policy_hardening_codex.py','test_sandbox_adversarial.py','test_actions_intake.py',
 'test_events_approval.py','test_external_approvals.py','test_modes_approval.py',
 'test_action_id_uniqueness.py','test_runtime_v05.py','test_runtime_api.py']


def hashes(folder,paths):
 return {str(p):hashlib.sha256((folder/p).read_bytes()).hexdigest() for p in paths}


def stop(proc):
 if os.name=='nt':
  # Test invocation owns this PID and its descendants, never unrelated workers.
  if proc.poll() is None:
   subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
 else:
  try:os.killpg(proc.pid,signal.SIGTERM)
  except ProcessLookupError:pass
 try:proc.wait(timeout=5)
 except subprocess.TimeoutExpired:
  if os.name!='nt':
   try:os.killpg(proc.pid,signal.SIGKILL)
   except ProcessLookupError:pass
  else:proc.kill()
  proc.wait(timeout=5)


def run(label,cwd,selections,bridge,timeout=180,expected_failure=False):
 env=os.environ.copy()
 for k in ('PYTHONPATH','M1B_OBSERVE_DIR','M1B_CASE'):env.pop(k,None)
 env['AGENT_BRIDGE_ROOT']=str(bridge)
 env['PYTHONPATH']=str(ROOT/'ci')  # result reporter only; no Bridge modules here
 progress=OUT/(label+'-progress.jsonl');env['M1C_PROGRESS_FILE']=str(progress)
 xml=PRIVATE/(label+'.xml')
 args=[sys.executable,'-m','pytest',*selections,'-q','-p','no:cacheprovider','-p','m1c_progress','--junitxml='+str(xml)]
 proc=subprocess.Popen(args,cwd=cwd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
     **({'start_new_session':True} if os.name!='nt' else {}))
 timed_out=False
 try:rc=proc.wait(timeout=timeout)
 except subprocess.TimeoutExpired:rc=None;timed_out=True
 finally:stop(proc)
 cases=[]
 if xml.exists():
  try:
   for c in ET.parse(xml).getroot().iter('testcase'):
    status='FAIL' if c.find('failure') is not None else 'ERROR' if c.find('error') is not None else 'SKIP' if c.find('skipped') is not None else 'PASS'
    r={'class':c.get('classname'),'name':c.get('name'),'status':status}
    for tag in ('failure','error','skipped'):
     e=c.find(tag)
     if e is not None:
      r['detail_sha256']=hashlib.sha256((e.text or '').encode()).hexdigest()
      r['exception_type']=re.sub('[^A-Za-z0-9_.]','',e.get('type',''))[:80]
      r['source_locations']=sorted(set(re.findall(r'(?:tests/|tests\\)(test_[A-Za-z0-9_]+\.py):([0-9]+)',e.text or '')))
    cases.append(r)
  finally:xml.unlink()
 counts={s:sum(c['status']==s for c in cases) for s in ('PASS','FAIL','ERROR','SKIP')}
 status=('TIMED_OUT' if timed_out else 'ERROR' if not cases else 'FAIL' if rc!=0 else 'PARTIAL' if counts['SKIP'] else 'PASS')
 progress_rows=[json.loads(l) for l in progress.read_text().splitlines()] if progress.exists() else []
 d={'label':label,'exit_code':rc,'timed_out':timed_out,'counts':counts if cases else None,'classification':status,
    'expected_baseline_failure':expected_failure,'cases':cases,'case_counts_complete':not timed_out and bool(cases),
    'pytest_started':True,'progress_reporting_available':bool(progress_rows),'progress_tail':progress_rows[-20:]}
 (OUT/(label+'.json')).write_text(json.dumps(d,indent=2)+'\n')
 notice={k:v for k,v in d.items() if k!='cases'};notice['failed_cases']=[c for c in cases if c['status'] in ('FAIL','ERROR')][:7]
 print('suite finished: '+label+' '+status,flush=True)
 return d


def main():
 OUT.mkdir(parents=True,exist_ok=True);PRIVATE.mkdir(parents=True,exist_ok=True)
 ide_paths=[p.relative_to(IDE) for p in (IDE/'integration').rglob('*.py')]
 verified_paths=CORE+['tests/test_m1c_policy_evidence.py','ci/m1c_verify.py',
  'ci/m1c_progress.py','ci/m1c_expected_ide_cases.json','.github/workflows/m1c-verification.yml','requirements-lock.txt']
 ide_before=hashes(IDE,ide_paths);source_before=hashes(ROOT,verified_paths)
 tree=subprocess.run(['git','-C',str(IDE.parent),'rev-parse','HEAD:workspace/integration'],capture_output=True,text=True,check=True,timeout=15).stdout.strip()
 if tree!='65454c006de82e92b9977ceb536c8800d956ebf3':raise RuntimeError('UNCHANGED_IDE_TREE_REQUIRED')
 env={'os':platform.system(),'release':platform.release(),'machine':platform.machine(),
      'python':platform.python_version(),'implementation':platform.python_implementation(),
      'image_os':os.environ.get('ImageOS'),'image_version':os.environ.get('ImageVersion'),
      'packages':{p:importlib.metadata.version(p) for p in ('pytest','psutil','PyYAML','pluggy','packaging')},
      'candidate_commit':os.environ.get('GITHUB_SHA'),'ide_commit':'14c3315bb04c3f62eaf1f54208a22a1910a3e2cd',
      'integration_tree':tree,'source_sha256':source_before,'ide_working_python_sha256':ide_before}
 if sys.version_info<(3,13):raise RuntimeError('SUPPORTED_PYTHON_REQUIRED')
 (OUT/'environment.json').write_text(json.dumps(env,indent=2)+'\n')
 print('::notice title=M1C evidence::'+json.dumps({'kind':'environment',**{k:v for k,v in env.items() if k not in ('source_sha256','ide_working_python_sha256')}}),flush=True)
 results=[]
 if BASE.exists():
  results.append(run('baseline-ide',IDE,['integration/tests'],BASE,180,True))
  results.append(run('baseline-existing-relevant',BASE,['tests/'+p for p in EXISTING],BASE,300,True))
 results.append(run('candidate-ide',IDE,['integration/tests'],ROOT,180))
 results.append(run('new-security-regressions',ROOT,['tests/test_m1c_policy_evidence.py'],ROOT,180))
 results.append(run('existing-relevant',ROOT,['tests/'+p for p in EXISTING],ROOT,300))
 sensitivity=None
 if BASE.exists():
  # Add only the new test fixture to disposable baseline, never change a prior
  # source/test/assertion. Existing baseline suite ran before this addition.
  shutil.copyfile(ROOT/'tests/test_m1c_policy_evidence.py',BASE/'tests/test_m1c_policy_evidence.py')
  sensitivity=run('baseline-regression-sensitivity',BASE,[
    'tests/test_m1c_policy_evidence.py::TestM1CPolicy::test_exact_posix_or_native_write_query_matches',
    'tests/test_m1c_policy_evidence.py::TestM1COutcome::test_prelaunch_refusal_survives_misleading_legacy_history_flag',
    'tests/test_m1c_policy_evidence.py::TestM1CLiveApproval::test_approval_id_is_consumed_before_worker_can_drain'],BASE,60,True)
  results.append(sensitivity)
 unchanged=(source_before==hashes(ROOT,verified_paths) and ide_before==hashes(IDE,ide_paths))
 target=next(x for x in results if x['label']=='candidate-ide')
 required=[r for r in results if not r['expected_baseline_failure']]
 sensitivity_ok=(sensitivity is None or sensitivity['counts']=={'PASS':0,'FAIL':3,'ERROR':0,'SKIP':0})
 expected=json.loads((ROOT/'ci/m1c_expected_ide_cases.json').read_text())
 actual=['.'.join(c['class'].split('.')[-2:])+'::'+c['name'] for c in target['cases']]
 identities_ok=(sorted(actual)==expected and len(set(actual))==48)
 accepted=(unchanged and identities_ok and target['counts']=={'PASS':48,'FAIL':0,'ERROR':0,'SKIP':0}
           and all(r['classification']=='PASS' for r in required) and sensitivity_ok)
 summary={'kind':'M1C-verification','accepted':accepted,'sources_unchanged':unchanged,'original_48_identities_match':identities_ok,
          'new_tests_detect_old_defects':sensitivity_ok if sensitivity else 'NOT RUN on this matrix row',
          'environment':env,'suites':[{k:v for k,v in r.items() if k!='cases'} for r in results]}
 (OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
 print('::notice title=M1C evidence::'+json.dumps({k:v for k,v in summary.items() if k!='environment'},separators=(',',':')),flush=True)
 # Bounded, checksum-protected transport of COMPLETE sanitized JSON, not raw
 # logs. GitHub truncates a notice at 4096 chars and permits ten per step.
 packet=json.dumps({'environment':env,'summary':summary,'suites':results},separators=(',',':')).encode()
 digest=hashlib.sha256(packet).hexdigest();packed=base64.b64encode(zlib.compress(packet,9)).decode()
 chunks=[packed[n:n+3400] for n in range(0,len(packed),3400)]
 if len(chunks)>7:raise RuntimeError('EVIDENCE_NOTICE_BUDGET_EXCEEDED; use retained artifact')
 for n,data in enumerate(chunks):
  print('::notice title=M1C evidence::'+json.dumps({'kind':'M1C-evidence-chunk','index':n,'total':len(chunks),'sha256':digest,'data':data},separators=(',',':')),flush=True)
 return 0 if accepted else 1

if __name__=='__main__':raise SystemExit(main())
