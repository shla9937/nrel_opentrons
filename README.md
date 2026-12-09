# nrel_opentrons

This repository is all of Shawn Laursen's scripts for Opentrons robots at NREL.

## Flex Omega induction sampling

[expression_time_omega_24well_flex.py](production/purification/Flex/expression_time_omega_24well_flex.py)
is an **unvalidated draft**, not a robot-qualified protocol. Import
[omega_24_wellplate_25000ul.json](custom_labware/omega_24_wellplate_25000ul.json)
and [omega_1_reservoir_600ml.json](custom_labware/omega_1_reservoir_600ml.json)
and use API 2.28. The real Omega definition still contains estimated well
positions, dimensions and adapter overlap; the official adapter does not
validate those values. Confirm the plate's centre positions and seated height,
and verify full-length tips and the complete 96-channel head clear the plate,
adapter, heater-shaker and surrounding labware at every position before use.
Simulation cannot establish physical clearance; do not run the protocol until
the setup is qualified. The plate is
uncovered: assess splash and aerosol risks and validate 900 rpm shaking before
running it.

| Flex slot | Contents |
| --- | --- |
| B1 | Heater-shaker, Opentrons Universal Flat Adapter, uncovered Omega plate |
| A2 | Omega 600 mL reservoir with 420 mL medium |
| A3 | Flex 96-tip adapter with a full 1000 uL tip rack |
| C3 | NEST 12-channel 15 mL reservoir, channels A1-A3 each with 10 mL lysis buffer |
| D1 | Trash bin |
| D2 | Empty NEST 96-well 2 mL deep-well sample plate |
| D3 | Full Flex 1000 uL tip rack, all 96 full-length tips |

Start with an empty plate and load 420 mL medium in the Omega reservoir.
The 96-channel head uses four tips per well, dispensing 1000 uL
per tip three times and 750 uL once: 15 mL per well, 360 mL total, with
60 mL remaining. Dispensing is 20 mm below the well tops. The robot opens
the latch and pauses for manual inoculation
on the heater-shaker; resume after inoculating to close the latch.

The reservoir's liquid-height model assumes a flat bottom and a single
108.7 × 71.3 mm rectangular section. The model reaches the rated 600 mL at
77.42 mm above the well bottom, below the 83.3 mm well depth. It is an
approximation, not a measured profile. Replace the old reservoir definition
by reimporting the updated JSON before reanalysing the protocol. Media
aspiration targets 1 mm below the predicted end-of-aspiration meniscus.
At 60 mL remaining, the predicted tip position is 6.74 mm above the
assumed flat bottom; that is not a verified clearance.

The full-head fill is **not physically verified**. The plate definition uses
an estimated 18.7 mm pitch while the tip groups are spaced 18 mm apart.
Check every tip's clearance inside the plate wells at 20 mm depth. Verify
reservoir liquid heights and clearance and submersion for all 96 tips across
the four aspirations, as well as medium reserve, dead volume, tip pickup and
full-head disposal. Simulation does not establish these; do not run until
the setup is qualified.

Proteins 1–6 occupy paired culture wells A/B in columns 1–6; proteins 7–12
occupy paired wells C/D in columns 1–6. After 24 hours of expression the
robot samples at nominal timepoints **−4, 0, 4, 8, 12, 16, 20 and 24 hours**:
the first well of each pair supplies the first four timepoints, and the second
supplies the last four. Sample-plate columns 1–12 correspond to proteins
1–12, with rows A–H corresponding to the eight timepoints.

The robot uses the eight tips in D3 column 1 to add 250 uL lysis buffer per
sample well. Reservoir A1 supplies sample columns 1–4, A2 supplies 5–8 and
A3 supplies 9–12. Each source supplies 8 mL, leaving 2 mL nominally. The
end-of-aspiration meniscus target is 1 mm below the modelled surface; for
the final draw from each source the NEST definition predicts a surface
4.39 mm above the bottom and a target at 3.39 mm. Verify submersion for
**all eight tips**, source geometry, dead volume and usable reserve physically;
simulation does not establish them.

The robot returns those eight buffer tips to D3 column 1, resets the rack's
software tip tracking, and automatically repicks them singly for the
**first eight samples** (proteins 1–8 at −4 h).
Buffer residue can enter those culture wells. The remaining 88 samples use
fresh tips from columns 2–12, in column-wise order. Each tip is discarded
after its sample. The ordering clears earlier positions before the
partial head passes over them; verify pickup, return and inactive-nozzle
clearance physically. See the [Opentrons tip-return documentation](https://docs.opentrons.com/python-api/building-block-commands/pipette-tips/#working-with-used-tips).

Each sample adds 500 uL culture and mixes three times at 250 uL, for a
nominal total of 750 uL. Each culture well supplies four samples and ends
with 13 mL. The estimated Omega geometry predicts a 45.28 mm liquid height
at 13 mL, above the 10 mm source pickup height; neither this geometry nor
actual submersion, tip clearance or mixing performance has been verified
physically.

As in the OT-2 protocol, the heater-shaker target is 45 °C during expression,
then 25 °C during sampling, with 900 rpm shaking between timepoints; these
are module targets, not measured culture temperatures. Temperature and shake
speed commands do not wait for their targets: the expression delay begins
before the module necessarily reaches 45 °C or 900 rpm, and sampling begins
before it necessarily reaches 25 °C. Shaking stops before each sample and
restarts without waiting for 900 rpm after each twelve-sample group. After the
final twelve samples it starts again, waits for that asynchronous shake task to
complete, then stops the shaker to avoid a start/stop race. Stopping waits for
the shaker to stop and home.
Subsequent timepoints are scheduled relative to the first; individual
transfers take time. The plate remains at ambient deck
conditions after the heater is turned off at the end.

## Flex 96-well inoculation

[innoculation_96well_flex.py](production/purification/Flex/innoculation_96well_flex.py) is a standalone protocol using the Flex 96-channel head, chilled PCR plate and NEST 96-well 2 mL culture plate. Select the DNA start well, construct count and reconstitution setting at runtime. Well numbering is column-wise: A1=1, B1=2, H1=8, A2=9. Selections cannot extend beyond H12.

### Transfer modes

- **96 constructs:** direct full-rack pickup on the A3 adapter. DNA reconstitution, DNA transfer and inoculation each treat the whole plate simultaneously. Fresh racks are preloaded in A4 and C4 and automatically moved onto A3 before media and inoculation. Four gripper moves replace both spent racks; there are no manual refill pauses.
- **48-95 constructs:** the robot prepares the selected tip pattern automatically, using columns and edge singles, then picks it up with `ALL`. Each liquid-handling step treats all selected wells together, including shifted selections. Fresh patterns are prepared for DNA, media and inoculation.
- **1-47 constructs:** the existing column/single-tip DNA and inoculation workflow remains. Media uses the selected tips together.

Cell distribution uses one tip across all stock tubes, discarding it only after all selected PCR wells receive cells. A separate stock tube supplies each batch of up to 24 constructs; all tubes should contain the same cell suspension. Tip staging is still required for partial plates because the API has no native half-plate nozzle layout.

### Starting deck

| Slot | Labware |
| --- | --- |
| A1 | Full Flex 1000 uL column-tip rack for fewer than 96 constructs; empty for 96 |
| A2 | Empty parking position |
| A3 | Flex tip-rack adapter; full 1000 uL rack for 96 constructs, physically empty pickup rack otherwise |
| A4 | Full Flex 1000 uL spare rack when at least five complete DNA columns are selected |
| B1 | Additional Omega 600 mL water reservoir for 96 constructs; empty otherwise |
| B2 | Full Flex 1000 uL single-tip rack, without an adapter |
| B3 | NEST 12-channel 15 mL water reservoir for 1-47 constructs; empty for larger runs |
| B4 | Additional Omega 600 mL water reservoir for 48-95 constructs; unused otherwise |
| C1 | Temperature module with `opentrons_96_aluminumblock_biorad_wellplate_200ul` |
| C2 | Greiner 96-well 300 uL DNA plate |
| C3 | Opentrons 24-position Eppendorf 1.5 mL snap-cap tube rack; cell stocks |
| C4 | Second full Flex 1000 uL spare rack when at least nine complete DNA columns are selected |
| D1 | Trash bin; no waste chute required |
| D2 | NEST 96-well 2 mL deep-well culture plate |
| D3 | Omega 600 mL media reservoir |
| D4 | Empty parking position for the first spent tip rack |

Install/configure the column-four staging fixtures used by the selected layout, including D4 whenever a spare rack is loaded. Leave D4 empty initially. For 48-95 constructs, B4 holds water, which moves B4 -> B1 only after the DNA tip pattern is prepared, then returns to B4 after DNA transfer. No pipetting occurs in staging slots and no gripper moves occur with tips attached. Culture and media stay in D2 and D3 for all runs of 48 or more constructs.

Full 96-well runs start with full racks in A3, A4, C4 and B2. The B2 rack supplies the single cell-dispensing tip. Before media, the gripper moves the spent A3 rack to D4 and the fresh A4 rack onto A3. Before inoculation, it moves the spent A3 rack to the now-empty A4 and the fresh C4 rack onto A3.

For other counts, the protocol preloads only the required column-tip spares. Each complete selected DNA column needs three sets of eight tips across DNA, media and inoculation: up to four columns need no spare, five to eight need A4, and nine to twelve need both A4 and C4. Column-tip racks are swapped automatically at their current pickup position, using D4 first and then the vacated spare slot for spent racks. The original B2 rack has enough single tips for cells and all edge wells. No rack is refilled or reset in software. Do not prefill the empty pickup rack: it must contain only the tips staged by the protocol.

For fewer than 48 constructs, the existing clearance moves remain: media may park in A2 for DNA edge transfers, and tip racks swap positions for column handling. After media addition, culture moves to B1, media to D2 and the single-tip rack to D3; the column-tip rack moves through B2 and A1 for inoculation.

### Liquids and mapping

- Load 1500 uL cells per stock tube: A1 for samples 1-24, B1 for 25-48, C1 for 49-72 and D1 for 73-96. These are sample numbers within the selected range, not absolute DNA well numbers. Half plates use two tubes; full plates use four.
- With reconstitution enabled, load **30 mL water in the additional Omega reservoir for 48-96 constructs**, or **10 mL in NEST reservoir channel A1 for 1-47 constructs**. The full-width Omega allows simultaneous aspiration. Do not substitute the 12-channel reservoir in the large-run layout. With reconstitution off, DNA wells are assumed to contain 50 uL hydrated DNA each.
- Load media at 1 mL per selected construct plus a 20 mL reservoir allowance: 68 mL for 48 constructs or 116 mL for 96. Confirm water and media loading allowances against actual reservoir dead volume and aspiration height.
- PCR wells start empty. The protocol waits for 4 C, then distributes 50 uL cells per selected well, with a small source mix and no disposal volume. Reconstitution adds 50 uL water per DNA well; 5 uL DNA is transferred to each matching PCR position.
- DNA, PCR and culture positions match exactly. Sparse `ALL` pickup retains the selected positions; unselected wells are not pipetted. Inoculation transfers 50 uL per culture well, giving 1050 uL final volume. There is no additional incubation or heat-shock step.

Import the Greiner and Omega definitions from [custom_labware](custom_labware). Eleven representative Opentrons 10.0.0/API 2.28 simulations passed, including full/half plates, shifted ranges and small-run rack swaps. A tip-inventory model checked all 9312 valid start/count/reconstitution combinations using only preloaded racks, verifying selected positions, fresh tips, slot occupancy and gripper timing. These checks do not establish physical clearance, sparse pickup or liquid-handling performance: perform a supervised dry run, especially for staged rack swaps, partial racks and the water reservoir.

## Flex 24-well base

Load the 24-well base script's media reservoir in **D4**, with the D4 staging fixture installed and **D3 initially empty**. The gripper moves it to D3 after DNA addition and before media-tip pickup, clearing the single-nozzle approach to the DNA plate in C2. Verify filled-reservoir handling and pickup clearance with a supervised dry run.

The separate 24-well base is [innoculation_flex.py](production/purification/Flex/innoculation_flex.py), adapted to a PCR plate with rows A/C/E/G and columns 1/3/5/7/9/11 for its 24-tip arrangement. It is not changed by the 96-well acceleration. The experimental [innoculation_24well_flex.py](production/purification/Flex/innoculation_24well_flex.py) is not the current 24-well base; the 96-well loading instructions above do not apply to either 24-well script.

## Omega 24-well prototype lid definition

Import both [Omega plate](custom_labware/omega_24_wellplate_25000ul.json) and [estimated-fit lid](custom_labware/omega_24well_gripper_lid.json) JSON files into the Opentrons App's custom labware library. Use **Opentrons software 10.1.0 and Python API 2.28 or 2.31** for the checked configuration; App import/UI has not been separately tested. Native lid loading/movement requires API 2.23, and explicit `lid_namespace`/`lid_version` requires 2.26. The lid uses schema 3 to grip its true bounding-box centre rather than schema 2's slot centre. The existing schema-2 plate is unchanged, including all wells, its 88.3 mm height, 5.575 mm Universal Flat Adapter overlap, and `gripperIncompatible`/`touchTipDisabled` restrictions.

For loading only (not an approved production protocol), with an existing Flex Heater-Shaker `hs` in **B1**, load the adapter separately:

```python
adapter = hs.load_adapter("opentrons_universal_flat_adapter")
plate = adapter.load_labware(
    "omega_24_wellplate_25000ul", namespace="custom_beta", version=1,
    lid="omega_24well_gripper_lid", lid_namespace="custom_beta", lid_version=1,
)
```

The lid has **no liquid wells**. Its CAD envelope is 116.4 × 88 × 23.15 mm, with a seated bottom/front-left at plate-relative `(5.5, -1.5, 67.55)` mm, top at 90.7 mm, and jaw centre at `(63.7, 42.5, 87.8)` mm (20.25 mm above the lowest clip feet). Schema 3 uses a back-left origin and negative local Y; `legacyStackingOffsetWithLabware` supplies the actual XY placement and 20.75 mm overlap on the schema-2 Omega parent. Breathable-film/adhesive thickness is excluded. Do not add a caddy offset: the SDK's Flex module position already includes its translation.

For simulated removal/replacement, stop shaking with `hs.deactivate_shaker()` and keep `hs.close_labware_latch()` closed; the tested SDK exempts **lid** movement from the closed-latch restriction, not plate movement. Use the parent plate as the `move_lid` source. Park only on a **second empty Omega plate**, e.g. `parking` loaded in D2; the two clip feet are unstable on bare deck and the lid cannot stack on itself. In SDK 10.1.0, `protocol.move_lid(plate, parking, use_gripper=True, drop_offset={"x": 0, "y": 0, "z": 0.75})` cancels the **−0.75 mm deck drop bias** and returns to nominal seating without overtravel. Returning via `protocol.move_lid(parking, plate, use_gripper=True)` uses **no added offset** on the B1 Heater-Shaker/adapter. These offsets are configuration/version-specific software corrections, not physical calibration. No tips may be attached during these checks; revalidate other layouts/software before use.

**Not robot-ready or OEM-approved.** The 3 mm collars are splash barriers, not seals. The explicit **15 N grip force is the SDK default, provisional and uncalibrated**, not a measured requirement. Actual plate/ledge geometry, film adhesion/thickness, snap retention/release force, seating, paddle/deck collisions and PETG creep remain unqualified. Verify these physically before robot use, including the proposed 15 mL/well, 37 °C, 900 rpm, 48 h conditions. Simulation cannot certify fit or shaking performance, nor guarantee that a future protocol stops shaking.

Run `python -m unittest testing.test_omega_lid_definition -v` in an environment with `opentrons==10.1.0`. Five focused tests validate both official schemas/Pydantic models, the existing STL envelope, API 2.28/2.31 closed-latch round trips and actual execution grip targets/waypoints, prohibited destinations and covered-well access, plus unchanged bare-plate OT-2 loading. OT-2 pipetting at the 163 mm rim is **not** certified by that loading check. Sources: [Opentrons lid movement](https://docs.opentrons.com/v2/moving_labware.html), [schema 3](https://github.com/Opentrons/opentrons/blob/v10.1.0/shared-data/labware/schemas/3.json), and [SDK origin/gripper calculations](https://github.com/Opentrons/opentrons/blob/v10.1.0/api/src/opentrons/protocol_engine/state/labware_origin_math/stackup_origin_to_labware_origin.py).