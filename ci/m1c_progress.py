"""Read-only pytest reporter: no test, policy, executor or result substitution."""
import hashlib
import json
import os
from pathlib import Path
import re
import time


def emit(nodeid,phase,outcome):
    dest=os.environ.get('M1C_PROGRESS_FILE')
    if not dest:return
    node=str(nodeid)
    if not re.fullmatch(r'[A-Za-z0-9_./:\\-]{1,500}',node):
        node='redacted-node-sha256:'+hashlib.sha256(node.encode()).hexdigest()
    try:
        with open(Path(dest),'a',encoding='utf-8') as f:
            f.write(json.dumps({'nodeid':node,'phase':phase,'outcome':outcome,
                                'monotonic':time.monotonic()},separators=(',',':'))+'\n')
    except OSError:
        pass  # missing progress is unavailable evidence, never test success


def pytest_runtest_logstart(nodeid,location):
    emit(nodeid,'start','RUNNING')


def pytest_runtest_logreport(report):
    emit(report.nodeid,report.when,report.outcome)
