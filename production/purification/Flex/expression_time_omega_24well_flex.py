import time

from opentrons import protocol_api
from opentrons.types import Point


metadata = {
    'protocolName': 'Expression time Omega 24-well - Flex',
    'author': 'Shawn Laursen',
    'description': (
        'Six proteins, four cultures each; eight 1 mL samples per protein. '
        'The Omega definition and 96-channel head clearance are unverified.')}
requirements = {'robotType': 'Flex', 'apiLevel': '2.28'}


def add_parameters(parameters: protocol_api.Parameters):
    parameters.add_int(
        variable_name='express_time',
        display_name='Time to expression',
        description='Hours before sampling starts',
        default=28,
        minimum=0,
        maximum=48,
        unit='hours')
    parameters.add_bool(
        variable_name='testing',
        display_name='Testing',
        description='Use seconds instead of hours and buffer only A1 and H6.',
        default=False)
    parameters.add_bool(
        variable_name='fill_plate',
        display_name='Fill plate',
        description='Fill all 24 culture wells with 15 mL medium before inoculation.',
        default=False)


def run(protocol: protocol_api.ProtocolContext):
    protocol.load_trash_bin('D1')
    tips = protocol.load_labware('opentrons_flex_96_tiprack_1000ul', 'D3')
    pipette = protocol.load_instrument('flex_96channel_1000')
    pipette.configure_nozzle_layout(style=protocol_api.SINGLE, start='H12', tip_racks=[tips])

    heater_shaker = protocol.load_module('heaterShakerModuleV1', 'B1')
    adapter = heater_shaker.load_adapter('opentrons_universal_flat_adapter')
    cultures = adapter.load_labware('omega_24_wellplate_25000ul', namespace='custom_beta', version=1)
    samples = protocol.load_labware('nest_96_wellplate_2ml_deep', 'D2')
    buffer = protocol.load_labware('nest_1_reservoir_195ml', 'C3')
    if protocol.params.fill_plate:
        media = protocol.load_labware('omega_1_reservoir_600ml', 'A2', namespace='custom_beta', version=1)
        fill_adapter = protocol.load_adapter('opentrons_flex_96_tiprack_adapter', 'A3')
        fill_tips = fill_adapter.load_labware('opentrons_flex_96_tiprack_1000ul')
        medium = protocol.define_liquid(name='Culture medium', description='Medium for 24 cultures', display_color='#D4AD32')
        media['A1'].load_liquid(liquid=medium, volume=420000)

    lysis = protocol.define_liquid(name='Lysis buffer', description='Lysis buffer for samples',display_color='#D4AD32')
    buffer['A1'].load_liquid(liquid=lysis, volume=60000)
    protocol.set_rail_lights(True)
    heater_shaker.close_labware_latch()

    if protocol.params.fill_plate:
        pipette.configure_nozzle_layout(style=protocol_api.ALL, tip_racks=[fill_tips])
        pipette.pick_up_tip()
        dispense_location = cultures['A1'].top(-20).move(Point(
            x=(cultures['A6'].top().point.x - cultures['A1'].top().point.x) / 2 - 49.5,
            y=(cultures['D1'].top().point.y - cultures['A1'].top().point.y) / 2 + 31.5))
        for volume in (1000, 1000, 1000, 750):
            pipette.aspirate(volume, media['A1'].bottom(3))
            pipette.dispense(volume, dispense_location)
        pipette.drop_tip()
        pipette.configure_nozzle_layout(style=protocol_api.SINGLE, start='H12', tip_racks=[tips])
        heater_shaker.open_labware_latch()
        protocol.pause('Inoculate all 24 wells on the heater-shaker, then resume.')
        heater_shaker.close_labware_latch()

    for column in range(1, 7):
        liquid = protocol.define_liquid(
            name=f'Protein {column}', description=f'Protein {column} culture',
            display_color=('#009E73', '#E69F00', '#0072B2', '#D55E00', '#CC79A7', '#F0E442')[column - 1])
        for row in 'ABCD':
            cultures[f'{row}{column}'].load_liquid(liquid=liquid, volume=15000)

    buffer_wells = [samples['A1'], samples['H6']] if protocol.params.testing else samples.wells()[:48]
    pipette.transfer(500, buffer['A1'].bottom(3), buffer_wells, new_tip='once')

    heater_shaker.set_target_temperature(celsius=45) # roughly 37C
    heater_shaker.set_and_wait_for_shake_speed(900)
    if not protocol.is_simulating():
        if protocol.params.testing:
            protocol.delay(seconds=protocol.params.express_time)
        else:
            protocol.delay(minutes=protocol.params.express_time * 60)

    heater_shaker.set_target_temperature(celsius=25)
    heater_shaker.deactivate_shaker()
    start_time = time.monotonic()

    for hour in range(0, 24, 3):
        if not protocol.is_simulating():
            while time.monotonic() - start_time < hour * (1 if protocol.params.testing else 3600):
                protocol.delay(seconds=1 if protocol.params.testing else 60)

        heater_shaker.deactivate_shaker()
        source_row = 'ABCD'[hour // 6]
        destination_row = 'ABCDEFGH'[hour // 3]
        for column in range(1, 7):
            source = cultures[f'{source_row}{column}']
            destination = samples[f'{destination_row}{column}']
            pipette.transfer(1000, source.bottom(10), destination.bottom(3), mix_after=(3, 500), new_tip='once')
        heater_shaker.set_and_wait_for_shake_speed(900)

    heater_shaker.deactivate_heater()
    heater_shaker.deactivate_shaker()
    protocol.set_rail_lights(False)
