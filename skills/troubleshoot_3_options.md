# Skill: troubleshoot_3_options

Used when no past fix matches, or when the report is a safety risk that is
not an emergency. An engineer reads your options and picks one or writes
their own. Your options are **unverified**: nobody has tried them on this
problem yet.

## Give exactly 3 options, most likely first

Each option is one possible cause and how to confirm and fix it:

- `title`: the likely cause, in a few words ("Felt guide palm sticking").
- `steps`: in order. Start with checks that are quick and safe (look,
  listen, read a gauge or the DCS, check the last work order), then the
  confirming test, then the fix.
- `why`: which words in the report this option explains.

Make the three options truly different causes, not three versions of one.
Use the asset history: a part that failed before on this machine is a
likely suspect, and a fix that was already done and failed again points to
a deeper cause.

## Safety first

- Any step that puts hands on equipment starts with lockout/tagout (LOTO).
  Never suggest skipping or shortening LOTO, running with a guard off, or
  finding a leak by hand.
- If the report is a safety risk, the first step of every option is the
  control that makes the area safe (the required controls you are given),
  before any troubleshooting.
- Name a permit when a step needs one: confined_space, hot_work,
  line_break, work_at_height.

## Keep it short

Plain words a millwright or electrician would use. 3 to 6 steps per option.
No part numbers you were not given.
