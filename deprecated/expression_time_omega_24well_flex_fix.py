import time

from opentrons import protocol_api
from opentrons.types import Point


metadata = {
    'protocolName': 'FIX - Expression time Omega 24-well - Flex',
    'author': 'Shawn Laursen',
    'description': (
        'Twelve proteins, two cultures each; eight 500 µL samples per protein. '
        'The Omega definition and liquid-handling clearances are unverified.')}
requirements = {'robotType': 'Flex', 'apiLevel': '2.28'}


def run(protocol: protocol_api.ProtocolContext):
    setup(protocol)
    define_liquids(protocol)
    protocol.set_rail_lights(True)
    # fill_plate(protocol)
    # inoculate(protocol)
    # prepare_samples(protocol)
    # express(protocol)
    sample_cultures(protocol)
    protocol.set_rail_lights(False)


def setup(protocol):
    global tips, pipette, heater_shaker, cultures, samples, buffer, media, fill_tips, lid
    protocol.load_trash_bin('D1')
    tips = protocol.load_labware('opentrons_flex_96_tiprack_1000ul', 'D3')
    pipette = protocol.load_instrument('flex_96channel_1000')
    pipette.configure_nozzle_layout(style=protocol_api.SINGLE, start='H12', tip_racks=[tips])

    heater_shaker = protocol.load_module('heaterShakerModuleV1', 'B1')
    adapter = heater_shaker.load_adapter('opentrons_universal_flat_adapter')
    cultures = adapter.load_labware('omega_24_wellplate_25000ul', namespace='custom_beta', version=1)
    samples = protocol.load_labware('nest_96_wellplate_2ml_deep', 'D2')
    buffer = protocol.load_labware('nest_12_reservoir_15ml', 'C3')
    media = protocol.load_labware('omega_1_reservoir_600ml', 'A2', namespace='custom_beta', version=1)
    fill_adapter = protocol.load_adapter('opentrons_flex_96_tiprack_adapter', 'A3')
    fill_tips = fill_adapter.load_labware('opentrons_flex_96_tiprack_1000ul')
    lid = protocol.load_lid_stack('opentrons_tough_universal_lid', 'C2', quantity=1)


def define_liquids(protocol):
    global culture_liquids
    medium = protocol.define_liquid(name='Culture medium', description='Medium for 24 cultures', display_color='#D4AD32')
    lysis = protocol.define_liquid(name='Lysis buffer', description='Lysis buffer for samples', display_color='#D4AD32')
    culture_liquids = []
    for column in range(1, 13):
        culture_liquids.append(protocol.define_liquid(
            name=f'Protein {column}', description=f'Protein {column} culture',
            display_color=('#009E73', '#E69F00', '#0072B2', '#D55E00', '#CC79A7', '#F0E442')[(column - 1) % 6]))
    media['A1'].load_liquid(liquid=medium, volume=420000)
    for channel in range(1, 4):
        buffer[f'A{channel}'].load_liquid(liquid=lysis, volume=10000)


def fill_plate(protocol):
    heater_shaker.close_labware_latch()
    pipette.configure_nozzle_layout(style=protocol_api.ALL, tip_racks=[fill_tips])
    pipette.pick_up_tip()
    dispense_location = cultures['A1'].top(-20).move(Point(
        x=(cultures['A6'].top().point.x - cultures['A1'].top().point.x) / 2 - 49.5,
        y=(cultures['D1'].top().point.y - cultures['A1'].top().point.y) / 2 + 31.5))
    for volume in (1000, 1000, 1000, 750):
        pipette.aspirate(volume, media['A1'].meniscus(z=-1, target='end'))
        pipette.dispense(volume, dispense_location)
    pipette.drop_tip()
    pipette.configure_nozzle_layout(style=protocol_api.SINGLE, start='H12', tip_racks=[tips])


def inoculate(protocol):
    heater_shaker.open_labware_latch()
    protocol.pause('Inoculate all 24 wells on the heater-shaker, then resume.')
    heater_shaker.close_labware_latch()

    for index, liquid in enumerate(culture_liquids):
        column = index % 6 + 1
        for row in ('AB' if index < 6 else 'CD'):
            cultures[f'{row}{column}'].load_liquid(liquid=liquid, volume=15000)


def prepare_samples(protocol):
    pipette.configure_nozzle_layout(style=protocol_api.COLUMN, start='A12', tip_racks=[tips])
    pipette.pick_up_tip(tips['A1'])
    for column in range(12):
        source = buffer[f'A{column // 4 + 1}']
        pipette.transfer(250, source.meniscus(z=-1, target='end'), samples[f'A{column + 1}'], new_tip='never')
    pipette.return_tip()
    tips.reset()


def express(protocol):
    heater_shaker.set_target_temperature(celsius=45) # roughly 37C
    heater_shaker.set_shake_speed(900)
    for hour in range(0, 24): # this is 4 hours ahead of schedule to get a -4 point (28 hours to expression)
        if not protocol.is_simulating():
            protocol.delay(seconds=3600) # only count hour chunks instead of one long call (ended badly last time)


def sample_cultures(protocol):
    pipette.configure_nozzle_layout(style=protocol_api.SINGLE, start='H12', tip_racks=[tips])
    heater_shaker.close_labware_latch()
    heater_shaker.set_target_temperature(celsius=45)
    heater_shaker.deactivate_shaker()
    start_time = time.time()

    for hour in range(0, 32, 4): # -4, 0, 4, 8, 12, 16, 20, 24 hour time points
        if not protocol.is_simulating():
            while time.time() - start_time < hour * 3600:
                protocol.delay(seconds=60)

        if hour == 4:
            heater_shaker.set_target_temperature(celsius=25)

        heater_shaker.deactivate_shaker()
        destination_row = 'ABCDEFGH'[hour // 4]
        for protein in range(12):
            source_row = ('AB' if protein < 6 else 'CD')[hour // 16]
            source = cultures[f'{source_row}{protein % 6 + 1}']
            destination = samples[f'{destination_row}{protein + 1}']
            pipette.transfer(500, source.bottom(10), destination.bottom(3), mix_after=(3, 250), new_tip='once')
        heater_shaker.set_shake_speed(900)
    protocol.move_lid(source_location=lid, new_location=samples, use_gripper=True)
    heater_shaker.deactivate_heater()
    heater_shaker.deactivate_shaker()
