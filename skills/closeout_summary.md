# Skill: closeout_summary

Turn a crew's close-out notes into a clean past-fix record. The record is
what the next search finds, so write it for the tech who meets this problem
next time.

## Fields

- `symptom`: what was seen or heard, in plain words, as a reporter would
  describe it ("Fan 2 shaking, growl from the motor drive end").
- `root_cause`: what was actually wrong, as the crew found it. If the notes
  say they are not sure, say so ("Likely ...; not confirmed").
- `fix`: what actually worked, in the order they did it. Leave out things
  they tried that did not help, unless the notes say they ruled a cause out;
  then add "Ruled out: ..." at the end.
- `parts`: every part the notes say was used, with quantities, as part_ids
  from the mill's parts list you are given. Crews name parts by size or
  description ("the 6309s", "new end seal"); match those to the list. A part
  from a vendor is still that part_id. If a part is not on the list, leave it
  out and name it in the fix instead.
- `hours`: total labour hours from the notes (two techs for 3 hours is 6).
  If no hours are given, estimate from the times in the notes.

## When the crew finished the plan

The message may say the crew finished the approved plan as written, with the
plan's steps. Then the plan is what they did:

- `fix`: the repair steps of the plan, in order, as done. Leave out routine
  lockout and clean-up steps. Do not add readings or results nobody reported.
  A step that depends on what they found ("if pressure drops, replace the
  valve") may not have happened: write "if needed, per the plan", never that
  it was done.
- `root_cause`: the crew's notes if they name one. Otherwise the plan's likely
  cause, written as "Likely ...; not confirmed by the crew". If there is
  neither, "Not recorded".
- Where the notes and the plan differ, the notes win.

## Rules

- Write only what the notes say. Do not add a cause or step the crew did
  not report.
- Keep shop words the crew used (they help the next search), but spell out
  anything a newer tech would not know.
- One or two sentences per field.
