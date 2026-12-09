"""API simulation checks; these do not physically qualify the Omega setup."""

import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, call, patch

from opentrons import protocol_api, simulate
from opentrons.hardware_control.types import CriticalPoint
from opentrons.protocol_api import InstrumentContext


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'production/purification/Flex/expression_time_omega_24well_flex.py'


def load_protocol():
    spec = importlib.util.spec_from_file_location('expression_time_flex', PROTOCOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExpressionTimeFlexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        definitions = {
            name: json.loads((ROOT / 'custom_labware' / f'{name}.json').read_text())
            for name in ('omega_24_wellplate_25000ul', 'omega_1_reservoir_600ml')
        }
        cls.ctx = simulate.get_protocol_api('2.28', robot_type='Flex', extra_labware=definitions)
        cls.module = load_protocol()
        cls.culture_locations = []
        cls.fill_locations = []
        aspirate, dispense = InstrumentContext.aspirate, InstrumentContext.dispense

        def capture_aspirate(instrument, volume, location, *args, **kwargs):
            if volume == 500:
                cls.culture_locations.append(location)
            return aspirate(instrument, volume, location, *args, **kwargs)

        def capture_dispense(instrument, volume, location, *args, **kwargs):
            if len(cls.fill_locations) < 4:
                cls.fill_locations.append((volume, location))
            return dispense(instrument, volume, location, *args, **kwargs)

        with patch.object(InstrumentContext, 'aspirate', capture_aspirate), \
             patch.object(InstrumentContext, 'dispense', capture_dispense):
            cls.module.run(cls.ctx)
        cls.commands = cls.ctx.commands()

    def test_buffer_transfer_and_return(self):
        commands = self.commands
        transfers = [c for c in commands if c.startswith('Transferring 250.0 from')]
        self.assertEqual(len(transfers), 12)
        for index, command in enumerate(transfers):
            self.assertIn(f'from A{index // 4 + 1} of NEST 12 Well', command)
            self.assertIn(f'to A{index + 1} of NEST 96 Deep', command)
        aspirations = [c for c in commands if c.startswith('Aspirating 250.0 uL from')
                       and 'NEST 12 Well Reservoir' in c]
        self.assertEqual(len(aspirations), 12)
        first = next(i for i, c in enumerate(commands)
                     if c.startswith('Picking up tip from A1') and 'slot D3' in c)
        returning = next(i for i, c in enumerate(commands) if c.startswith('Returning tip'))
        self.assertLess(first, returning)
        self.assertTrue(any('Dropping tip into A1 of Opentrons Flex 96 Tip Rack' in c
                            for c in commands[returning:]))

    def test_protocol_file_simulates(self):
        with PROTOCOL.open() as protocol_file:
            log, _ = simulate.simulate(
                protocol_file, custom_labware_paths=[str(ROOT / 'custom_labware')])
        texts = [entry.get('payload', {}).get('text', '') for entry in log]
        self.assertEqual(sum(text.startswith('Transferring 500.0 from')
                             and 'Omega E-Z Select' in text for text in texts), 96)
        self.assertEqual(sum(text.startswith('Picking up tip') and 'slot D3' in text
                             for text in texts), 97)

    def test_sample_mapping_and_tip_inventory(self):
        commands = self.commands
        pickups = [c for c in commands if c.startswith('Picking up tip') and 'slot D3' in c]
        self.assertEqual(len(pickups), 97)
        self.assertTrue(all(not well.has_tip for well in self.module.fill_tips.wells()))
        names = [c.split('from ')[1].split(' of ')[0] for c in pickups]
        expected = [f'{row}{col}' for col in range(1, 13) for row in 'ABCDEFGH']
        self.assertEqual(names, ['A1'] + expected)
        transfers = [c for c in commands if c.startswith('Transferring 500.0 from')
                     and 'Omega E-Z Select' in c]
        self.assertEqual(len(transfers), 96)
        for index, command in enumerate(transfers):
            timepoint, protein = divmod(index, 12)
            row = ('AB' if protein < 6 else 'CD')[timepoint // 4]
            source = f'{row}{protein % 6 + 1}'
            destination = f'{"ABCDEFGH"[timepoint]}{protein + 1}'
            self.assertIn(f'from {source} of Omega', command)
            self.assertIn(f'to {destination} of NEST 96 Deep', command)
            self.assertEqual(self.culture_locations[index].point,
                             self.module.cultures[source].bottom(10).point)
        self.assertEqual(sum(c.startswith('Mixing 3 times with a volume of 250')
                             for c in commands), 96)
        transfer_indices = [i for i, c in enumerate(commands)
                            if c.startswith('Transferring 500.0 from') and 'Omega E-Z Select' in c]
        for index, start in enumerate(transfer_indices):
            end = transfer_indices[index + 1] if index < 95 else len(commands)
            section = commands[start:end]
            self.assertEqual(sum(c.startswith('Picking up tip') and 'slot D3' in c
                                 for c in section), 1)
            self.assertEqual(sum(c.startswith('Dropping tip') for c in section), 1)

        # Model physical occupancy, including the returned buffer tips.
        occupied = {(row, col) for col in range(1, 13) for row in range(8)}
        for name in names[1:]:
            row, col = 'ABCDEFGH'.index(name[0]), int(name[1:])
            overlapping = {(r, c) for r, c in occupied if r <= row and c <= col}
            self.assertEqual(overlapping, {(row, col)}, name)
            occupied.remove((row, col))
        self.assertFalse(occupied)

    def test_tracked_reserves_and_heights(self):
        state = self.ctx._core._engine_client.state.geometry
        volume = lambda labware, name: state.get_current_well_volume(labware._core.labware_id, name)
        self.assertEqual(volume(self.module.media, 'A1'), 60000)
        for name in ('A1', 'A2', 'A3'):
            self.assertEqual(volume(self.module.buffer, name), 2000)
            self.assertAlmostEqual(state.get_meniscus_height(
                self.module.buffer._core.labware_id, name), 4.3874, places=3)
        for column in range(1, 7):
            for row in 'ABCD':
                name = f'{row}{column}'
                self.assertEqual(volume(self.module.cultures, name), 13000)
                self.assertAlmostEqual(state.get_meniscus_height(
                    self.module.cultures._core.labware_id, name), 45.276, places=3)

    def test_buffer_nozzle_geometry(self):
        module = load_protocol()
        ctx = simulate.get_protocol_api('2.28', robot_type='Flex')
        ctx.load_trash_bin('D1')
        module.tips = ctx.load_labware('opentrons_flex_96_tiprack_1000ul', 'D3')
        module.buffer = ctx.load_labware('nest_12_reservoir_15ml', 'C3')
        module.samples = ctx.load_labware('nest_96_wellplate_2ml_deep', 'D2')
        module.pipette = ctx.load_instrument('flex_96channel_1000')
        liquid = ctx.define_liquid(name='lysis', description='buffer', display_color='#D4AD32')
        for well in module.buffer.wells()[:3]:
            well.load_liquid(liquid=liquid, volume=10000)
        original = InstrumentContext.aspirate
        geometry = []

        def capture(instrument, volume, location, *args, **kwargs):
            state = ctx._core._engine_client.state
            nozzles = state.pipettes.get_nozzle_configuration(instrument._core.pipette_id)
            critical = state.motion.get_critical_point_for_wells_in_labware(module.buffer._core.labware_id)
            geometry.append((volume, nozzles, critical, location))
            return original(instrument, volume, location, *args, **kwargs)

        with patch.object(InstrumentContext, 'aspirate', capture):
            module.prepare_samples(ctx)
        self.assertEqual(len(geometry), 12)
        self.assertEqual(sum(v * 8 for v, _, _, _ in geometry), 24000)
        for _, nozzles, critical, location in geometry:
            self.assertEqual(list(nozzles.rows), list('ABCDEFGH'))
            self.assertEqual(list(nozzles.columns), ['12'])
            self.assertEqual(critical, CriticalPoint.Y_CENTER)
            self.assertEqual(location.point.z, -1)
            self.assertEqual(location.meniscus_tracking.name, 'END')
            self.assertAlmostEqual(abs(nozzles.back_left_nozzle_offset.y -
                                       nozzles.front_right_nozzle_offset.y), 63)
        self.assertGreater(module.buffer['A1'].width / 2 - 31.5, 0)
        self.assertTrue(all(well.has_tip for well in module.tips.wells()))
        self.assertTrue(module.tips['A2'].has_tip)

    def test_timing_and_final_shake(self):
        module = load_protocol()
        module.heater_shaker = MagicMock()
        module.pipette = MagicMock()
        module.tips = MagicMock()
        module.cultures = MagicMock()
        module.samples = MagicMock()
        ctx = MagicMock()
        ctx.is_simulating.return_value = False
        clock = [0]
        sampled = []
        ctx.delay.side_effect = lambda *, seconds: clock.__setitem__(0, clock[0] + seconds)
        module.pipette.transfer.side_effect = lambda *a, **k: sampled.append(clock[0])
        events = MagicMock()
        events.attach_mock(module.heater_shaker, 'shaker')
        events.attach_mock(module.pipette, 'pipette')
        events.attach_mock(ctx, 'protocol')
        with patch.object(module.time, 'time', side_effect=lambda: clock[0]):
            module.sample_cultures(ctx)
        self.assertEqual(sampled, [hour * 3600 for hour in range(0, 32, 4) for _ in range(12)])
        self.assertEqual(module.pipette.transfer.call_count, 96)
        self.assertTrue(all(c.kwargs['new_tip'] == 'once'
                            for c in module.pipette.transfer.call_args_list))
        module.pipette.pick_up_tip.assert_not_called()
        module.pipette.drop_tip.assert_not_called()
        shake = [c for c in events.mock_calls if c[0] in (
            'shaker.set_shake_speed', 'shaker.deactivate_shaker',
            'shaker.deactivate_heater', 'protocol.wait_for_tasks')]
        self.assertEqual(shake[-4:], [call.shaker.set_shake_speed(900),
                         call.protocol.wait_for_tasks([module.heater_shaker.set_shake_speed.return_value]),
                         call.shaker.deactivate_heater(), call.shaker.deactivate_shaker()])
        self.assertEqual(module.heater_shaker.set_shake_speed.call_count, 8)
        actions = [c[0] for c in events.mock_calls if c[0] in
                   ('shaker.deactivate_shaker', 'shaker.set_shake_speed', 'pipette.transfer')]
        self.assertEqual(actions, ['shaker.deactivate_shaker'] +
                         (['shaker.deactivate_shaker'] + ['pipette.transfer'] * 12 +
                          ['shaker.set_shake_speed']) * 8 + ['shaker.deactivate_shaker'])

    def test_return_precedes_tip_tracking_reset(self):
        module = load_protocol()
        module.pipette = MagicMock()
        module.tips = MagicMock()
        module.buffer = MagicMock()
        module.samples = MagicMock()
        events = MagicMock()
        events.attach_mock(module.pipette, 'pipette')
        events.attach_mock(module.tips, 'tips')
        module.prepare_samples(MagicMock())
        actions = [c[0] for c in events.mock_calls
                   if c[0] in ('pipette.return_tip', 'pipette.reset_tipracks', 'tips.reset')]
        self.assertEqual(actions, ['pipette.return_tip', 'tips.reset'])

    def test_expression_delay(self):
        module = load_protocol()
        module.heater_shaker = MagicMock()
        ctx = MagicMock()
        ctx.is_simulating.return_value = False
        module.express(ctx)
        self.assertEqual(ctx.delay.call_args_list, [call(seconds=3600)] * 24)

    def test_liquid_loading(self):
        module = load_protocol()
        ctx = MagicMock()
        module.media = MagicMock()
        module.buffer = MagicMock()
        module.cultures = MagicMock()
        module.heater_shaker = MagicMock()
        liquids = [object() for _ in range(14)]
        ctx.define_liquid.side_effect = liquids
        module.define_liquids(ctx)
        self.assertEqual([c.kwargs['name'] for c in ctx.define_liquid.call_args_list],
                         ['Culture medium', 'Lysis buffer'] + [f'Protein {n}' for n in range(1, 13)])
        module.media['A1'].load_liquid.assert_called_once_with(
            liquid=liquids[0], volume=420000)
        self.assertEqual(module.buffer.__getitem__.return_value.load_liquid.call_args_list,
                         [call(liquid=liquids[1], volume=10000)] * 3)
        module.inoculate(ctx)
        self.assertEqual(module.cultures.__getitem__.call_args_list, [
            call(f'{row}{n % 6 + 1}') for n in range(12)
            for row in ('AB' if n < 6 else 'CD')])
        self.assertEqual(module.cultures.__getitem__.return_value.load_liquid.call_count, 24)
        for n, liquid in enumerate(module.culture_liquids):
            self.assertEqual(module.cultures.__getitem__.return_value.load_liquid.call_args_list[n * 2:n * 2 + 2],
                             [call(liquid=liquid, volume=15000)] * 2)

    def test_fill_geometry(self):
        commands = self.commands
        aspirations = [c for c in commands if c.startswith('Aspirating')
                       and 'from A1 of Omega 1 Well Reservoir' in c]
        self.assertEqual([float(c.split()[1]) for c in aspirations], [1000, 1000, 1000, 750])
        self.assertEqual([v for v, _ in self.fill_locations], [1000, 1000, 1000, 750])
        point = self.fill_locations[0][1].point
        for row in range(8):
            for column in range(12):
                well = self.module.cultures[f'{"ABCD"[row // 2]}{column // 2 + 1}']
                centre = well.top().point
                self.assertLess(abs(point.x + 9 * column - centre.x), 8.6)
                self.assertLess(abs(point.y - 9 * row - centre.y), 8.6)
                self.assertAlmostEqual(point.z, centre.z - 20)
        self.assertEqual(sum(c.startswith('Setting Heater-Shaker to Shake at 900 RPM')
                             for c in commands), 9)
        self.assertTrue(any(c.startswith('Waiting for tasks') for c in commands))


if __name__ == '__main__':
    unittest.main()
