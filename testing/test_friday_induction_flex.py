"""Simulation checks, not physical qualification of the Omega setup."""

import importlib.util
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from opentrons import protocol_api, simulate
from opentrons.hardware_control.types import CriticalPoint
from opentrons.protocol_api import InstrumentContext


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'production/purification/Flex/expression_time_omega_24well_flex.py'


class FridayInductionFlexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with PROTOCOL.open() as protocol_file:
            log, _ = simulate.simulate(
                protocol_file, custom_labware_paths=[str(ROOT / 'custom_labware')])
        cls.commands = []
        operation = ''
        for entry in log:
            text = entry.get('payload', {}).get('text')
            if not text:
                continue
            if entry['level'] == 0:
                operation = text.split(' ', 1)[0]
            if (entry['level'] == 0
                    or (operation == 'Transferring' and entry['level'] == 1)
                    or (operation == 'Distributing' and entry['level'] <= 2)):
                cls.commands.append(text)

    def test_buffer_destinations(self):
        buffer_aspirations = [
            command for command in self.commands
            if command.startswith('Aspirating 500.0 uL from A')
            and 'of NEST 12 Well Reservoir 15 mL' in command
        ]
        destinations = [
            re.search(r'into ([A-H]\d+) of NEST 96 Deep', command).group(1)
            for command in self.commands
            if command.startswith('Dispensing 500.0 uL into')
        ]
        self.assertEqual(len(buffer_aspirations), 6)
        expected_sources = ('A1', 'A1', 'A2', 'A2', 'A3', 'A3')
        self.assertTrue(all(f'from {source} of NEST 12 Well Reservoir 15 mL' in command
                            for source, command in zip(expected_sources, buffer_aspirations)))
        self.assertEqual(destinations, [f'A{column}' for column in range(1, 7)])
        transfers = [
            command for command in self.commands if command.startswith('Transferring 500.0')
        ]
        self.assertEqual(len(transfers), 1)
        self.assertIn('from A1 of NEST 12 Well Reservoir 15 mL', transfers[0])
        self.assertIn('to A1 of NEST 96 Deep Well Plate 2 mL', transfers[0])

    def test_buffer_column_geometry_and_tip_inventory(self):
        module = load_protocol()
        ctx = simulate.get_protocol_api('2.28', robot_type='Flex')
        ctx.load_trash_bin('D1')
        module.tips = ctx.load_labware('opentrons_flex_96_tiprack_1000ul', 'D3')
        module.buffer = ctx.load_labware('nest_12_reservoir_15ml', 'C3')
        module.samples = ctx.load_labware('nest_96_wellplate_2ml_deep', 'D2')
        module.pipette = ctx.load_instrument('flex_96channel_1000')
        state = ctx._core._engine_client.state
        original_aspirate = InstrumentContext.aspirate
        positions = []

        def record_aspirate(instrument, volume, location, *args, **kwargs):
            nozzle_map = state.pipettes.get_nozzle_configuration(instrument._core.pipette_id)
            positions.append((volume, location, nozzle_map,
                              state.motion.get_critical_point_for_wells_in_labware(
                                  module.buffer._core.labware_id)))
            return original_aspirate(instrument, volume, location, *args, **kwargs)

        with patch.object(InstrumentContext, 'aspirate', record_aspirate):
            module.prepare_samples(ctx)
        self.assertEqual([volume for volume, *_ in positions], [500] * 6)
        self.assertEqual(sum(volume * 8 for volume, *_ in positions), 24000)
        expected_sources = ('A1', 'A1', 'A2', 'A2', 'A3', 'A3')
        for source, (_, location, nozzles, critical_point) in zip(expected_sources, positions):
            well = module.buffer[source]
            self.assertEqual(location.point, well.bottom(3).point)
            self.assertEqual(critical_point, CriticalPoint.Y_CENTER)
            self.assertEqual(list(nozzles.rows), list('ABCDEFGH'))
            self.assertEqual(list(nozzles.columns), ['12'])
            self.assertAlmostEqual(
                abs(nozzles.back_left_nozzle_offset.y - nozzles.front_right_nozzle_offset.y), 63)
            self.assertGreater(well.width / 2 - 31.5, 0)
        commands = ctx.commands()
        pickups = [command for command in commands if command.startswith('Picking up tip')]
        self.assertEqual(len(pickups), 1)
        self.assertIn('from A1 of Opentrons Flex 96 Tip Rack', pickups[0])
        self.assertEqual(sum(command.startswith('Dispensing 500.0 uL into') for command in commands), 6)
        self.assertIn('NozzleLayout.SINGLE', commands[-1])

    def test_sample_mapping_and_fresh_tips(self):
        commands = [
            command for command in self.commands
            if command.startswith((
                'Picking up tip', 'Dropping tip', 'Aspirating 1000.0 uL',
                'Dispensing 1000.0 uL', 'Mixing 3 times'))
        ]
        first_sample = next(
            i - 1 for i, command in enumerate(commands)
            if command.startswith('Aspirating 1000.0 uL from')
            and 'Omega E-Z Select' in command)
        self.assertEqual(len(commands[first_sample:]), 48 * 5)
        for index in range(48):
            start = first_sample + index * 5
            pickup, aspirate, dispense, mix, drop = commands[start:start + 5]
            timepoint, protein = divmod(index, 6)
            source = f'{"ABCD"[timepoint // 2]}{protein + 1}'
            destination = f'{"ABCDEFGH"[timepoint]}{protein + 1}'
            self.assertTrue(pickup.startswith('Picking up tip'), pickup)
            self.assertIn(f'from {source} of Omega', aspirate)
            self.assertIn(f'into {destination} of NEST 96 Deep', dispense)
            self.assertTrue(mix.startswith('Mixing 3 times with a volume of 500'), mix)
            self.assertTrue(drop.startswith('Dropping tip'), drop)
            tip = f'{"ABCDEFGH"[index % 8]}{index // 8 + 2}'
            self.assertIn(f'from {tip} of Opentrons Flex 96 Tip Rack', pickup)
        pickups = [
            command for command in self.commands if command.startswith('Picking up tip')
        ]
        self.assertEqual(len(pickups), 50)
        protocol_pickups = [command for command in pickups if 'on slot D3' in command]
        self.assertEqual(len(protocol_pickups), 49)
        self.assertIn('from A1 of Opentrons Flex 96 Tip Rack', protocol_pickups[0])

    def test_expression_parameter_only(self):
        parameters = MagicMock()
        load_protocol().add_parameters(parameters)
        parameters.add_int.assert_called_once_with(
            variable_name='express_time', display_name='Time to expression',
            description='Hours before sampling starts', default=28, minimum=0,
            maximum=48, unit='hours')
        parameters.add_bool.assert_not_called()

    def test_normal_timing(self):
        module = load_protocol()
        ctx = MagicMock()
        ctx.params = SimpleNamespace(express_time=2)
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
        self.assertEqual(sample_times, [
            2 * 3600 + hour * 3600
            for hour in range(0, 24, 3) for _ in range(6)])
        self.assertEqual([call.kwargs for call in ctx.delay.call_args_list[:2]],
                         [{'seconds': 3600}, {'seconds': 3600}])
        self.assertTrue(all(call.kwargs == {'seconds': 60}
                            for call in ctx.delay.call_args_list[2:]))

    def test_expression_starts_without_waiting_for_targets(self):
        module = load_protocol()
        module.heater_shaker = MagicMock()
        ctx = MagicMock()
        ctx.params = SimpleNamespace(express_time=2)
        ctx.is_simulating.return_value = False
        events = MagicMock()
        events.attach_mock(module.heater_shaker, 'shaker')
        events.attach_mock(ctx, 'protocol')

        module.express(ctx)

        self.assertEqual(events.mock_calls, [
            unittest.mock.call.shaker.set_target_temperature(celsius=45),
            unittest.mock.call.shaker.set_shake_speed(900),
            unittest.mock.call.protocol.is_simulating(),
            unittest.mock.call.protocol.delay(seconds=3600),
            unittest.mock.call.protocol.is_simulating(),
            unittest.mock.call.protocol.delay(seconds=3600),
        ])

    def test_sampling_restarts_after_each_six_sample_group(self):
        module = load_protocol()
        module.heater_shaker = MagicMock()
        module.pipette = MagicMock()
        module.tips = MagicMock()
        module.cultures = MagicMock()
        module.samples = MagicMock()
        ctx = MagicMock()
        ctx.is_simulating.return_value = True
        events = MagicMock()
        events.attach_mock(module.heater_shaker, 'shaker')
        events.attach_mock(module.pipette, 'pipette')
        events.attach_mock(ctx, 'protocol')

        module.sample_cultures(ctx)

        calls = [call for call in events.mock_calls
                 if call[0] in ('shaker.set_target_temperature', 'shaker.deactivate_shaker',
                                'shaker.set_shake_speed', 'shaker.deactivate_heater',
                                'pipette.transfer', 'protocol.wait_for_tasks')]
        self.assertEqual(calls[:2], [
            unittest.mock.call.shaker.set_target_temperature(celsius=25),
            unittest.mock.call.shaker.deactivate_shaker()])
        index = 2
        for timepoint in range(8):
            self.assertEqual(calls[index], unittest.mock.call.shaker.deactivate_shaker())
            self.assertTrue(all(call[0] == 'pipette.transfer'
                                for call in calls[index + 1:index + 7]))
            index += 7
            self.assertEqual(calls[index], unittest.mock.call.shaker.set_shake_speed(900))
            index += 1
        self.assertEqual(
            calls[index], unittest.mock.call.protocol.wait_for_tasks([
                module.heater_shaker.set_shake_speed.return_value]))
        index += 1
        self.assertEqual(calls[index:], [
            unittest.mock.call.shaker.deactivate_heater(),
            unittest.mock.call.shaker.deactivate_shaker()])
        module.heater_shaker.set_shake_speed.assert_has_calls(
            [unittest.mock.call(900)] * 8)
        module.heater_shaker.set_and_wait_for_shake_speed.assert_not_called()
        ctx.wait_for_tasks.assert_called_once_with([
            module.heater_shaker.set_shake_speed.return_value])

    def test_simulated_shake_commands_end_with_shutdown(self):
        commands = [command for command in self.commands
                    if command.startswith(('Setting Heater-Shaker to Shake',
                                           'Deactivating Shaker', 'Deactivating Heater',
                                           'Waiting for tasks'))]
        self.assertEqual(commands.count('Setting Heater-Shaker to Shake at 900 RPM'), 9)
        self.assertEqual(commands[-2:], ['Deactivating Heater', 'Deactivating Shaker'])
        self.assertEqual(commands[-4], 'Setting Heater-Shaker to Shake at 900 RPM')
        self.assertTrue(commands[-3].startswith('Waiting for tasks'))

    def test_liquid_declarations_and_loading_stages(self):
        module = load_protocol()
        ctx = MagicMock()
        ctx.params = SimpleNamespace(express_time=0)
        ctx.is_simulating.return_value = True
        media = MagicMock()
        buffer = MagicMock()
        buffer_wells = {f'A{channel}': MagicMock() for channel in range(1, 4)}
        buffer.__getitem__.side_effect = buffer_wells.__getitem__
        cultures = MagicMock()
        wells = {f'{row}{column}': MagicMock() for column in range(1, 7) for row in 'ABCD'}
        cultures.__getitem__.side_effect = wells.__getitem__
        liquids = {name: object() for name in (
            'Culture medium', 'Lysis buffer', *(f'Protein {i}' for i in range(1, 7)))}
        events = []
        ctx.define_liquid.side_effect = lambda **kwargs: (
            events.append(('define', kwargs['name'])) or liquids[kwargs['name']])
        media['A1'].load_liquid.side_effect = lambda **kwargs: events.append(('medium', kwargs))
        for channel, well in buffer_wells.items():
            well.load_liquid.side_effect = (
                lambda channel=channel, **kwargs: events.append(('lysis', channel, kwargs)))
        for name, well in wells.items():
            well.load_liquid.side_effect = lambda name=name, **kwargs: events.append(('culture', name, kwargs))
        ctx.pause.side_effect = lambda *_: events.append(('pause',))

        def setup(_):
            module.media = media
            module.buffer = buffer
            module.cultures = cultures
            module.samples = MagicMock()
            module.heater_shaker = MagicMock()
            module.pipette = MagicMock()
            module.pipette.pick_up_tip.side_effect = lambda: events.append(('fill',))
            module.tips = MagicMock()
            module.fill_tips = MagicMock()

        with patch.object(module, 'setup', side_effect=setup):
            module.run(ctx)
        self.assertEqual(events[:8], [('define', name) for name in liquids])
        self.assertEqual(events[8], ('medium', {'liquid': liquids['Culture medium'], 'volume': 420000}))
        self.assertEqual(events[9:12], [
            ('lysis', f'A{channel}', {'liquid': liquids['Lysis buffer'], 'volume': 10000})
            for channel in range(1, 4)])
        self.assertEqual(events[12:14], [('fill',), ('pause',)])
        self.assertEqual(events[14:], [
            ('culture', f'{row}{column}', {'liquid': liquids[f'Protein {column}'], 'volume': 15000})
            for column in range(1, 7) for row in 'ABCD'])

    def test_fill_plate(self):
        definitions = {
            name: json.loads((ROOT / 'custom_labware' / f'{name}.json').read_text())
            for name in ('omega_24_wellplate_25000ul', 'omega_1_reservoir_600ml')
        }
        original_dispense = InstrumentContext.dispense
        ctx = simulate.get_protocol_api(
            '2.28', robot_type='Flex', extra_labware=definitions)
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
