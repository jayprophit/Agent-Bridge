"""Self-contained HTML control panel for the engineering bridge.

render_control_panel(status) returns a complete HTML document (inline CSS/JS,
no external assets) that works in a phone-sized card (show_html) and inside
the Pi app. Buttons send short command strings back through pi.prompt():

    EB: pause <programme_id>
    EB: resume <programme_id>
    EB: emergency_stop <programme_id>
    EB: clear_emergency_stop <programme_id>
    EB: run <programme_id>
    EB: recover <programme_id>
    EB: checkpoint <programme_id>
    EB: reserve <programme_id>

Everything rendered is HTML-escaped. The panel is a VIEW: it cannot change the
config by itself, it only asks Pi (the agent) to apply a command.
"""
from __future__ import annotations

import html
import json
from typing import Any

from .protocol import STAGES

_CSS = """
:root{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--ink:#111827;--muted:#6b7280;
--line:#e5e7eb;--good:#0a7f4b;--warn:#b45309;--bad:#b91c1c;--accent:#2563eb}
@media (prefers-color-scheme:dark){:root{--bg:#0b0f14;--card:#121821;--ink:#e5e7eb;
--muted:#9ca3af;--line:#243044;--good:#34d399;--warn:#fbbf24;--bad:#f87171;--accent:#60a5fa}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;padding:12px}
h1{font-size:17px;margin:0 0 2px}h2{font-size:13px;margin:16px 0 6px;color:var(--muted);
text-transform:uppercase;letter-spacing:.04em}
.sub{color:var(--muted);font-size:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:10px}
.row{display:flex;justify-content:space-between;gap:8px;align-items:center;padding:3px 0}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;border:1px solid var(--line)}
.good{color:var(--good);border-color:var(--good)}.warn{color:var(--warn);border-color:var(--warn)}
.bad{color:var(--bad);border-color:var(--bad)}
.stages{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin-top:8px}
.stage{font-size:9.5px;text-align:center;padding:4px 2px;border-radius:6px;border:1px solid var(--line);color:var(--muted)}
.stage.done{color:var(--good);border-color:var(--good)}.stage.now{background:var(--accent);color:#fff;border-color:var(--accent)}
.btns{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
button{font:inherit;padding:10px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
button.danger{background:var(--bad);color:#fff;border-color:var(--bad)}
.bar{height:8px;border-radius:999px;background:var(--line);overflow:hidden;margin-top:4px}
.bar>div{height:100%;background:var(--accent)}
ul{margin:4px 0 0;padding-left:16px}li{margin:2px 0}
code{font-size:11px;word-break:break-all}
.log{font-size:11.5px;color:var(--muted);max-height:180px;overflow:auto}
"""

_JS = """
function send(cmd){ if (window.pi && pi.prompt) { pi.prompt(cmd); } else { alert(cmd); } }
"""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _pill(text: str, cls: str = "") -> str:
    return f'<span class="pill {cls}">{_e(text)}</span>'


def render_control_panel(status: dict[str, Any], *, title: str = "AI Engineering Loop") -> str:
    p = status.get("programme", {})
    pid = p.get("programme_id", "")
    cfg = status.get("config", {})
    cyc = status.get("cycle") or {}
    tasks = status.get("tasks", {})
    exp = status.get("expenditure", {})
    ck = status.get("checkpoints", {})
    controls = cfg.get("controls", {})
    adapters = status.get("adapters", [])
    messages = status.get("messages", [])
    events = status.get("events", [])

    stopped = status.get("emergency_stop")
    paused = status.get("paused")
    if stopped:
        state_txt, state_cls = "EMERGENCY STOP", "bad"
    elif paused:
        state_txt, state_cls = "PAUSED", "warn"
    elif cyc.get("status") == "awaiting_review":
        state_txt, state_cls = "AWAITING REVIEW", "warn"
    elif cyc.get("status") == "awaiting_owner":
        state_txt, state_cls = "OWNER GATE", "warn"
    elif cyc.get("status") == "complete":
        state_txt, state_cls = "CYCLE COMPLETE", "good"
    else:
        state_txt, state_cls = "RUNNING", "good"

    cur_stage = cyc.get("stage", "DISCOVER")
    try:
        cur_idx = STAGES.index(cur_stage)
    except ValueError:
        cur_idx = 0
    stages_html = "".join(
        f'<div class="stage {"now" if i == cur_idx else ("done" if i < cur_idx else "")}">'
        f'{_e(s.replace("_", " "))}</div>'
        for i, s in enumerate(STAGES))

    pct = float(tasks.get("completion_pct") or 0.0)
    limit = float(exp.get("limit_gbp") or 0.0)
    spent = float(exp.get("spent_gbp") or 0.0)

    ctrl_rows = "".join(
        f'<div class="row"><span>{_e(k.replace("_", " "))}</span>'
        f'{_pill("on" if v else "off", "good" if v else "")}</div>'
        for k, v in controls.items())

    adapter_rows = "".join(
        f'<div class="row"><span>{_e(a.get("name"))} '
        f'<span class="sub">({_e(a.get("kind"))})</span></span>'
        f'{_pill("live-tested" if a.get("live_tested") else "implemented", "good" if a.get("live_tested") else "")}</div>'
        for a in adapters)

    msg_rows = "".join(
        f'<div class="row"><span>{_e(m.get("direction"))} · {_e(m.get("kind"))} '
        f'<span class="sub">{_e(m.get("transport"))}</span></span>'
        f'{_pill(str(m.get("status")), "good" if m.get("status") in ("accepted","delivered","OK") else "warn")}</div>'
        for m in messages[:8]) or '<div class="sub">no messages yet</div>'

    event_rows = "".join(
        f'<div>{_e(e.get("kind"))} <span class="sub">{_e(e.get("ts"))}</span></div>'
        for e in events[:12]) or '<div class="sub">no events yet</div>'

    by_status = tasks.get("by_status") or {}
    task_rows = "".join(f'<div class="row"><span>{_e(k)}</span><span>{_e(v)}</span></div>'
                        for k, v in sorted(by_status.items())) or '<div class="sub">no tasks registered</div>'

    proto = f'{p.get("protocol_id")} v{p.get("protocol_version")}'
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(title)}</title><style>{_CSS}</style></head>
<body>
<h1>{_e(title)}</h1>
<div class="sub">{_e(p.get("name"))} · {_e(pid)} · {_e(proto)}</div>

<div class="card">
  <div class="row"><strong>Programme state</strong>{_pill(state_txt, state_cls)}</div>
  <div class="row"><span class="sub">Cycle {_e(cyc.get("seq", "—"))} · stage</span><strong>{_e(cur_stage)}</strong></div>
  <div class="stages">{stages_html}</div>
</div>

<div class="card">
  <h2>Execution</h2>
  <div class="row"><span>Mode</span>{_pill(cfg.get("execution_mode", ""))}</div>
  <div class="row"><span>Designated reviewer</span>{_pill(cfg.get("designated_reviewer", ""))}</div>
  <div class="row"><span>Reviewer chain</span><span class="sub">{_e(", ".join(cfg.get("reviewer_chain") or []))}</span></div>
  <div class="row"><span>Executor</span>{_pill(cfg.get("executor", ""))}</div>
  <div class="row"><span>Independent review required</span>{_pill("yes" if cfg.get("independence_required") else "no")}</div>
  <div class="btns">
    <button class="primary" onclick="send('EB: run {_e(pid)}')">Run / continue</button>
    <button onclick="send('EB: pause {_e(pid)}')">Pause</button>
    <button onclick="send('EB: resume {_e(pid)}')">Resume</button>
    <button onclick="send('EB: checkpoint {_e(pid)}')">Checkpoint</button>
    <button onclick="send('EB: recover {_e(pid)}')">Recover</button>
    <button class="danger" onclick="send('EB: emergency_stop {_e(pid)}')">Emergency stop</button>
  </div>
</div>

<div class="card">
  <h2>Engineering controls</h2>
  {ctrl_rows}
</div>

<div class="card">
  <h2>Tasks &amp; completion</h2>
  <div class="bar"><div style="width:{pct:.1f}%"></div></div>
  <div class="sub">{pct:.1f}% verified or done · {int(tasks.get("total") or 0)} tasks</div>
  {task_rows}
</div>

<div class="card">
  <h2>Expenditure</h2>
  <div class="row"><span>Additional spend limit</span><strong>£{limit:.2f}</strong></div>
  <div class="row"><span>Recorded spend</span><strong>£{spent:.4f}</strong></div>
  <div class="row"><span>Remaining</span>{_pill("£%.4f" % max(limit - spent, 0.0), "good" if limit - spent > 0 else "warn")}</div>
  <div class="sub">Default additional expenditure is £0. No purchase is ever automatic.</div>
</div>

<div class="card">
  <h2>Checkpoints</h2>
  <div class="row"><span>Chain verified</span>{_pill("verified" if ck.get("ok") else "FAILED", "good" if ck.get("ok") else "bad")}</div>
  <div class="row"><span>Checkpoints stored</span><span>{_e(ck.get("count", 0))}</span></div>
  <div class="sub">head sha256: <code>{_e(ck.get("head_sha256", "—"))}</code></div>
</div>

<div class="card">
  <h2>Communication adapters</h2>
  {adapter_rows}
  <div class="sub">{_e(status.get("features_note", ""))}</div>
</div>

<div class="card">
  <h2>Live communication history</h2>
  {msg_rows}
</div>

<div class="card">
  <h2>Event log</h2>
  <div class="log">{event_rows}</div>
</div>

<div class="card">
  <h2>Browser policy</h2>
  <div class="sub">{_e((status.get("browser_policy") or {}).get("reason", ""))}</div>
</div>

<script>{_JS}</script>
</body></html>"""
    return doc


def render_control_panel_from_state_json(state_json: str, **kw: Any) -> str:
    return render_control_panel(json.loads(state_json), **kw)
