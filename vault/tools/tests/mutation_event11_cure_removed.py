"""Load the validator with the cure REMOVED, in memory, and require the WARN cases to flip."""
import json, sys, tempfile, types
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]  # never a user-account path: this file ships
sys.path.insert(0, str(ROOT / ".tropo" / "scripts"))
sys.path.insert(0, str(ROOT / "vault" / "tools"))
src_path = ROOT / ".tropo/scripts/lib/event_validators.py"
src = src_path.read_text(encoding="utf-8")

TARGET = "if _before_terminal_reply_guard(ev):"
assert TARGET in src, "MUTATION TARGET NOT FOUND — the cure was never there"
mutated = src.replace(TARGET, "if False:  # MUTATION: cure removed", 1)
assert mutated != src

mod = types.ModuleType("ev_mutated")
mod.__file__ = str(src_path)          # so VAULT_ROOT = parents[3] still resolves
sys.modules["ev_mutated"] = mod
exec(compile(mutated, str(src_path), "exec"), mod.__dict__)

def sev(when, uid):
    ev = {"specversion":"1.0","type":"tropo.message.replied","source":"/agents/test",
          "source_uid":"34cf0f1c","lifecycle":"evergreen","id":uid,"event_uid":uid,
          "time":when,"correlationid":"evt_prior",
          "data":{"final":True,"message":"prose where body belongs"}}
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td); d=tmp/"vault"/"events"; d.mkdir(parents=True)
        (d/"00-events.jsonl").write_text(json.dumps(ev)+"\n",encoding="utf-8")
        findings,_,_ = mod.run_all_event_checks(tmp)
    for f in findings:
        if f.check_id=="event-11": return f.severity.name
    return None

print("WITH THE CURE REMOVED (every case must be ERROR again):")
ok=True
for when,label in [("2026-07-15T10:00:00Z","pre-cutover history"),
                   ("2026-08-01T06:00:00-04:00","pre-cutover, offset form"),
                   ("2026-09-18T15:40:20Z","one second before cutover")]:
    got=sev(when,"m")
    flipped = got=="ERROR"
    ok = ok and flipped
    print(f"  {label:<30} -> {got:<6} {'ok, flipped back' if flipped else '*** DID NOT FLIP ***'}")
print("\nMUTATION VISIBLE — the cure is what produces the WARN" if ok
      else "\nMUTATION INVISIBLE — the tests do not prove the cure")
sys.exit(0 if ok else 1)
