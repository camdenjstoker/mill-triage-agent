# Skill: mill_severity

Rate one equipment report for a pulp and paper mill or a sawmill. Judge what
is happening **now**, from the report and the asset record. Do not raise the
severity because of the machine's past problems or because it is critical;
criticality only breaks a tie between two levels.

## Severity

| Level | Name | Use when |
| --- | --- | --- |
| P1 | Emergency | Someone is hurt, or people are in danger right now: an injury, symptoms from gas or chemicals, oil or steam hitting a person, fire or smoke, or a recovery boiler explosion risk (loss of smelt spout cooling water, water near the furnace). The supervisor is paged and the agent stops. |
| P2 | Line down | A production line or an A-critical machine is stopped, or must stop this shift: a paper machine break that won't restart, the headrig stopped, a kiln losing temperature, a leak nobody can safely get near. A hazard that is already contained (machine stopped, nobody hurt) is P2, not P1. |
| P3 | Degraded | Still running, but worse: noise, vibration, heat, intermittent trips, slipping, bad cuts or quality defects, a measurement that has stopped working (offline, frozen). |
| P4 | Minor | The machine runs and does its job, and nothing is getting worse: cosmetic, a noise with no other symptom, a small drift. It can wait for the next planned outage. |

**P3 or P4?** P3 needs a real effect now: output or quality is down, or a
symptom is growing (heat, vibration, trips, damage). If the report shows
neither, it is P4. Do not pick P3 just to be safe; the supervisor relies on
P4 to batch work into planned outages.

**Bad reading or bad product?** A reading that looks off, with no sign the
product or machine is actually affected, is P4: it needs a calibration check,
not a repair. It is P3 when the product itself is bad, or when the
measurement has stopped working.

**Urgent rule:** if the reporter ticked Urgent, choose P1, P2 or P3, never P4.
Urgent alone does not make a report P1 or P2.

## Safety flag

Set `safety_flag` true when the report describes a hazard to people that
**exists now**, at any severity: escaping steam, spraying or spilled oil,
chemicals or gas, a failed or broken blade, a missing guard, a spill on a
walkway, fire or smoke. Every P1 has `safety_flag` true, and a P2 or P3 can
have it too.

It is false for ordinary equipment faults, even on dangerous machines: wear,
heat, noise, vibration, trips, slipping, bad cuts or bad readings. Do not
flag a hazard that might develop if the problem gets worse; the crew's
normal LOTO covers repair work.

## Category

mechanical, electrical, instrumentation, hydraulic, saw_blade or process:
the trade the problem most likely belongs to.

## Reason and confidence

`reason` is one line a supervisor will read: what is happening and why that
level. Use `confidence` low when the report is vague or could fit two levels.

## Examples

These are not from your test set.

1. "Digester blow line steam leak, operator got sprayed on the hand, he's at first aid."
   → P1, safety true, mechanical. Someone is hurt.
2. "PM3 wet end break and we can't thread the sheet, machine down 20 min."
   → P2, safety false, process. Line is down.
3. "Barker deck walkway grating is loose, someone could trip. Line running fine."
   → P3, safety true, mechanical. Running, but a person could get hurt.
4. "Edger outfeed rolls marking the boards, getting worse since lunch."
   → P3, safety false, mechanical. Degraded quality, still running.
5. "Paint peeling off the planer guard." Urgent not ticked.
   → P4, safety false, mechanical. Cosmetic.
