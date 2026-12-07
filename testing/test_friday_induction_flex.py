"""Simulation checks, not physical qualification of the Omega setup."""

import importlib.util
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from opentrons import simulate
from opentrons.protocol_api import InstrumentContext


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'production/purification/flex/expression_time_omega_24well_flex.py'


class FridayInductionFlexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with PROTOCOL.open() as protocol_file:
            log, _ = simulate.simulate(
                protocol_file, custom_labware_paths=[str(ROOT / 'custom_labware')])
        cls.commands = []
        in_transfer = False
        for entry in log:
            text = entry.get('payload', {}).get('text')
            if not text:
                continue
            if entry['level'] == 0:
                in_transfer = text.startswith('Transferring ')
            if entry['level'] == 0 or (in_transfer and entry['level'] == 1):
                cls.commands.append(text)

    def test_buffer_destinations(self):
        buffer_aspirations = [
            command for command in self.commands
            if command.startswith('Aspirating 500.0 uL from A1 of NEST 1 Well Reservoir')
        ]
        destinations = [
            re.search(r'into ([A-H]\d+) of NEST 96 Deep', command).group(1)
            for command in self.commands
            if command.startswith('Dispensing 500.0 uL into')
        ]
        self.assertEqual(len(buffer_aspirations), 48)
        self.assertEqual(destinations, [
            f'{row}{column}' for column in range(1, 7) for row in 'ABCDEFGH'])

    def test_sample_mapping_and_fresh_tips(self):
        commands = [
            command for command in self.commands
            if command.startswith((
                'Picking up tip', 'Dropping tip', 'Aspirating 1000.0 uL',
                'Dispensing 1000.0 uL', 'Mixing 3 times'))
        ]
        self.assertTrue(commands[0].startswith('Picking up tip'))
        self.assertTrue(commands[1].startswith('Dropping tip'))
        self.assertEqual(len(commands[2:]), 48 * 5)
        for index in range(48):
            pickup, aspirate, dispense, mix, drop = commands[2 + index * 5:7 + index * 5]
            timepoint, protein = divmod(index, 6)
            source = f'{"ABCD"[timepoint // 2]}{protein + 1}'
            destination = f'{"ABCDEFGH"[timepoint]}{protein + 1}'
            self.assertTrue(pickup.startswith('Picking up tip'), pickup)
            self.assertIn(f'from {source} of Omega', aspirate)
            self.assertIn(f'into {destination} of NEST 96 Deep', dispense)
            self.assertTrue(mix.startswith('Mixing 3 times with a volume of 500'), mix)
            self.assertTrue(drop.startswith('Dropping tip'), drop)

    def test_testing_mode_buffers_only_first_and_last_sample_wells(self):
        module = load_protocol()
        plate = json.loads(
            (ROOT / 'custom_labware/omega_24_wellplate_25000ul.json').read_text())
        ctx = simulate.get_protocol_api(
            '2.28', robot_type='Flex',
            extra_labware={'omega_24_wellplate_25000ul': plate})
        ctx.params._initialize_parameter('testing', True)
        ctx.params._initialize_parameter('fill_plate', False)
        ctx.params._initialize_parameter('express_time', 1)
        module.run(ctx)
        commands = ctx.commands()
        buffer_commands = commands[:next(
            i for i, command in enumerate(commands)
            if command.startswith('Setting Target Temperature'))]
        buffer_destinations = [
            re.search(r'into ([A-H]\d+) of NEST 96 Deep', command).group(1)
            for command in buffer_commands if command.startswith('Dispensing 500.0 uL into')
        ]
        self.assertEqual(buffer_destinations, ['A1', 'H6'])
        self.assertEqual(sum(
            command.startswith('Aspirating 1000.0 uL from') for command in commands), 48)
        self.assertEqual(sum(command.startswith('Picking up tip') for command in commands), 49)

    def test_testing_and_normal_timing(self):
        module = load_protocol()
        for testing in (False, True):
            with self.subTest(testing=testing):
                ctx = MagicMock()
                ctx.params = SimpleNamespace(testing=testing, fill_plate=False, express_time=2)
                ctx.is_simulating.return_value = False
                clock = [0]
                sample_times = []

                def delay(*, seconds=0, minutes=0):
                    clock[0] += seconds + 60 * minutes

                def transfer(volume, *args, **kwargs):
                    if volume == 1000:
                        sample_times.append(clock[0])

                ctx.delay.side_effect = delay
                ctx.load_instrument.return_value.transfer.side_effect = transfer
                with patch.object(module.time, 'monotonic', side_effect=lambda: clock[0]):
                    module.run(ctx)
                unit = 1 if testing else 3600
                self.assertEqual(sample_times, [
                    2 * unit + hour * unit
                    for hour in range(0, 24, 3) for _ in range(6)])

    def test_fill_plate_with_both_testing_modes(self):
        definitions = {
            name: json.loads((ROOT / 'custom_labware' / f'{name}.json').read_text())
            for name in ('omega_24_wellplate_25000ul', 'omega_1_reservoir_600ml')
        }
        original_dispense = InstrumentContext.dispense
        for testing in (False, True):
            with self.subTest(testing=testing):
                ctx = simulate.get_protocol_api(
                    '2.28', robot_type='Flex', extra_labware=definitions)
                ctx.params._initialize_parameter('testing', testing)
                ctx.params._initialize_parameter('fill_plate', True)
                ctx.params._initialize_parameter('express_time', 1)
                dispenses = []

                def record_dispense(instrument, volume, location, *args, **kwargs):
                    if len(dispenses) < 4:
                        dispenses.append((volume, location))
                    return original_dispense(instrument, volume, location, *args, **kwargs)

                with patch.object(InstrumentContext, 'dispense', record_dispense):
                    load_protocol().run(ctx)

                self.assertEqual([volume for volume, _ in dispenses], [1000, 1000, 1000, 750])
                self.assertEqual(4 * sum(volume for volume, _ in dispenses), 15000)
                point = dispenses[0][1].point
                self.assertTrue(all(location.point == point for _, location in dispenses))
                wells = next(iter(ctx.loaded_modules.values())).labware.child
                for row in range(8):
                    for column in range(12):
                        well = wells[f'{"ABCD"[row // 2]}{column // 2 + 1}']
                        centre = well.top().point
                        self.assertLess(abs(point.x + 9 * column - centre.x), 8.6)
                        self.assertLess(abs(point.y - 9 * row - centre.y), 8.6)
                        self.assertAlmostEqual(point.z, centre.z - 20)
                commands = ctx.commands()
                medium_aspirations = [
                    command for command in commands
                    if 'from A1 of Omega 1 Well Reservoir 600 mL' in command
                    and command.startswith('Aspirating')
                ]
                self.assertEqual([
                    float(command.split()[1]) for command in medium_aspirations
                ], [1000, 1000, 1000, 750])
                open_latch = next(i for i, c in enumerate(commands) if c.startswith('Unlatching'))
                inoculate = next(i for i, c in enumerate(commands) if c.startswith('Pausing robot operation: Inoculate'))
                close_latch = next(i for i, c in enumerate(commands[open_latch + 1:], open_latch + 1) if c.startswith('Latching'))
                self.assertLess(open_latch, inoculate)
                self.assertLess(inoculate, close_latch)
                self.assertEqual(sum(c.startswith('Aspirating 1000.0 uL from') and 'Omega E-Z Select' in c for c in commands), 48)


def load_protocol():
    spec = importlib.util.spec_from_file_location('expression_time_flex', PROTOCOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    unittest.main()
