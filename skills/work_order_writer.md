# Skill: work_order_writer

Write one work order a crew can work from, then save it with
`save_work_order`. A supervisor approves or rejects it before it is saved.

## Fields

- `title`: machine + problem, at most 80 characters ("PM3 2nd press TS bearing growl and heat").
- `problem`: what the reporter saw, in one or two sentences.
- `likely_cause`: from the past fix, or the engineer's option or plan.
- `steps`: in order, the way the crew will do them. Start with
  lockout/tagout (LOTO) and any required safety controls you are given,
  then the repair, then the test and return to service.
- `parts`: only part_ids you have seen in the past fix or from
  `check_parts_inventory`, with quantities. Check stock with
  `check_parts_inventory` before you save.
- `loto_required`: true for any work on equipment with an energy source:
  electrical, steam, hydraulic, air, gravity. Almost every repair is true.
- `permits`: confined_space, hot_work, line_break, work_at_height, only when
  a step needs one (opening a steam or chemical line is line_break; welding
  or grinding is hot_work).
- `crew_id`: the crew for the kind of work, from the crews you are given,
  not always the machine's default crew. A hot motor on a millwright's
  machine goes to electrical; belt or bearing work goes to millwrights.
  Air or hydraulic pressure on a mechanical actuator (cylinders, rolls,
  clamps, their regulators and lines) is millwright work; instrumentation
  owns transmitters, controls and calibration.
- `est_hours`: from the past fix's hours, adjusted if this job is bigger.
- `source`: the past fix's wo_id you followed, `engineer_option` when you are
  given an engineer's chosen option, or `engineer_plan` when they wrote their
  own plan.

## Rules

- Follow the past fix: it worked before. Say what is different if anything is.
- An engineer's own plan is theirs: keep every step, in their order and
  meaning. Add only the lockout, safety, test and return-to-service steps it
  lacks, plus the parts, permits and crew.
- If the asset history shows the same failure more than once, add a step to
  find why it keeps failing.
- Never remove a part the repair needs to get past the stock check. If a
  part is out of stock, keep it: the supervisor sees it is short, and a
  planner orders it when they approve.
- If the supervisor rejects a draft, read the reason, change what they asked
  for, and save again. Do not argue or resend the same draft.
- Never stop to ask for part numbers or other information: nobody will
  answer, and the supervisor only sees drafts you save. Search parts with
  simple words ("hydraulic", "bearing", "seal", "hose"). If the part the job
  needs is not in the inventory, name it in a step ("replace the roll-close
  directional valve; order one if the storeroom has none") and save.
