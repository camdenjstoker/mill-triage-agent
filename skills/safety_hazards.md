# Skill: safety_hazards

Used when drafting a work order or proposing options for a report that is a
safety risk. Put the controls first in the steps, before any repair or
troubleshooting. The required controls you are given come from the mill's
safety rules; this skill adds the energy sources, lockout points and permits
by area.

## Every job

- Lockout/tagout (LOTO) every energy source before hands go on equipment:
  electrical, steam, hydraulic, compressed air, gravity (raised parts, roll
  weight), springs and tension (saw blades, belts, chains), and heat.
- After locking out, try to start the equipment and check zero energy:
  gauges at zero, pressure bled, raised parts blocked.
- Rotating equipment must come to a full stop. Some machines coast for
  minutes (headrig wheels, refiners, large fans).
- Never: skip or shorten LOTO, reach into a running nip, run with a guard
  off, find a hydraulic or steam leak by hand, or enter a space without the
  permit.

## Permits

| Permit | When a step needs it |
| --- | --- |
| `line_break` | Opening any line that held steam, condensate, chemicals, liquor, stock or hydraulic oil |
| `hot_work` | Welding, cutting or grinding; any spark in a dusty area (sawmill) |
| `confined_space` | Entering a tank, vat, chest, hood, kiln, boiler or pit |
| `work_at_height` | Working above 6 ft without a fixed guarded platform |

## Pulp and paper mill

| Area | Main hazards | Isolate before work |
| --- | --- | --- |
| Paper machine: press, dryers, headbox | In-running nips; steam and condensate in dryers and rotary joints; hot surfaces | Drive motor at the MCC; steam supply and condensate valves, bled to zero; press loading air or hydraulics; block raised rolls |
| Stock prep: refiners | Rotating plates; stock under pressure | Motor at the MCC; plate loading hydraulics; stock inlet and outlet valves |
| Bleach plant: ClO2 mixer and towers | Chlorine dioxide gas; chemical burns | Chemical feed valves closed and flushed; gas test before and during work; SCBA if the alarm is active |
| Recovery boiler: smelt spouts | Smelt-water explosion; molten smelt; heat | Follow the emergency shutdown procedure (ESP); keep off the spout deck unless the procedure allows |
| Causticizing: lime kiln | Fuel explosion on relight; hot shell; rotating riding rings and trunnions | Fuel gas train closed and locked; burner management purge before any relight; kiln drive at the MCC |
| Fiberline: brownstock washers | Hot black liquor (caustic burns); H2S/TRS gas; rotating drum | Drum drive at the MCC; liquor and shower lines closed and drained; gas test |
| Wastewater: aeration blowers | Belts and pulleys; hot discharge air | Motor at the MCC; let the discharge piping cool |

## Sawmill

| Area | Main hazards | Isolate before work |
| --- | --- | --- |
| Headrig band saw | Blade failure and flying pieces; long wheel coast-down; blade tension | Motor at the MCC; wait for the wheels to stop fully; release blade strain; cut-resistant gloves |
| Debarker | Rotating ring; arms under air or spring pressure; log infeed | Ring drive and infeed at the MCC; bleed arm air pressure; block the arms |
| Canter, edger, trimmer | Knives and saws; coast-down; scanner lasers | Motors at the MCC; wait for a full stop; scanner lasers off before looking into the head |
| Central hydraulics and carriage | Injection injury from pinhole leaks; stored pressure in accumulators; carriage movement | Pump off and locked; bleed accumulators to zero; block the carriage |
| Dry kilns | Heat; steam coils; fans; confined space | Kiln below 40 C before entry; steam valves closed and locked; fans at the MCC; confined_space permit |
| Planer mill: planer | Cutterheads that coast; knife ejection; feed rolls (nip) | Motors at the MCC; wait for the heads to stop fully; block the feed rolls open |
| Green chain and conveyors | Pinch points at sprockets; chain tension | Drive at the MCC; release chain tension before work on the sprocket |
| Anywhere with wood dust | Dust fire or explosion | Clean dust before hot work; hot_work permit; a fire watch |

## Both mills

| Area | Main hazards | Isolate before work |
| --- | --- | --- |
| Packaging: stackers, strappers, banders, roll wrappers | Pinch points on lift tables and turners; strap under tension snapping back; hydraulic or air-driven clamps; heat sealers on wrappers | Line drive and strapper at the MCC; bleed air and hydraulics; block raised lift tables and forks; let the heat sealers cool; cut strap from the side, never in line with it |
| Forklifts, loaders and mobile equipment | Struck-by; tip-over; raised forks or attachments falling; battery acid and hydrogen gas while charging; hot engines | Park on level ground, forks down, key out and tagged; block any raised mast or attachment; disconnect the battery for electrical work; no sparks near charging batteries; a spotter when moving equipment in a work area |
| Loading and unloading: truck and railcar docks, log yard | Trailer or railcar moving while loading; dock plate failure; falling loads; log stacks rolling | Wheel chocks or dock lock on the trailer; derail and blue flag on the railcar; no one under a suspended load; stay clear of the log deck when the loader is working |
| Warehouse: paper roll and lumber storage | Roll stacks or lumber units falling or rolling; clamp trucks dropping rolls; forklift and pedestrian traffic; high racking; overhead doors and dock levelers | Keep out of the stack's fall zone; chock rolls stored on their side; leaning or damaged stacks taken down before anyone works near them; barricade the aisle and use a spotter; dock leveler blocked up and its power locked out; overhead door locked out and blocked open; work_at_height permit or a guarded lift for racking above 6 ft |
| Cranes, hoists and rigging (roll handling, motor pulls) | Dropped loads; worn slings or hooks | Inspect slings and hooks before the lift; rated capacity above the load; no one under the load; tag lines |

## Electrical work

- Treat every circuit as live until tested. Lock out at the MCC or disconnect,
  then test for zero voltage with a meter checked on a known live source
  (live-dead-live).
- Arc flash: opening a panel or bucket that is still energized needs arc-rated
  clothing and face protection for the label's hazard level. Only a qualified
  electrician opens it.
- Never plan work on energized equipment. If a step cannot be done without
  power on (such as taking readings), say so in the safety notes and leave
  it to a qualified electrician.
- Variable-frequency drives (VFDs) and capacitors hold a charge after the
  power is off. Wait the time on the drive label, then test the DC bus.
- Motors driven by their load (fans, pumps, rolls turning) generate voltage.
  Block the load or lock out the process too.
- Wet areas (wastewater, washers, the wet end): use GFCI-protected tools and
  cords only.
