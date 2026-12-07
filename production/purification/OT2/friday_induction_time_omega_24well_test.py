from opentrons import protocol_api
from opentrons.motion_planning.waypoints import MINIMUM_Z_MARGIN
from opentrons.types import Mount
import time

metadata = {
    'protocolName': 'Friday induction Omega 24-well Test',
    'author': 'Shawn Laursen',
    'description': '''Incubate 12 cultures at 15 mL each.
    Delay to expression X number of hours.
    Sample every 3 hours over 24 hours and mixing them into lysis buffer.
    Collecting samples to run a dot blot on Monday.
    Have to use cutoff tip, just wash in between. 
    Lying about 10ml 24 well plate and 300µL 96 well for height (use 25 and 2ml plates).''',
    'apiLevel': '2.26'}

def add_parameters(parameters: protocol_api.Parameters):
    parameters.add_int(
        variable_name='express_time',
        display_name='Time to expression',
        description='Number of hours it took to start expressing sfGFP (maybe add 1)',
        default=1,
        minimum=1,
        maximum=48,
        unit='hours')

def define_liquids(protocol, plate24):
    protein_colors = [
        '#009E73', '#E69F00', '#0072B2', '#D55E00',
        '#CC79A7', '#F0E442', '#56B4E9', '#8A2BE2',
        '#FF6B6B', '#4169E1', '#50C878', '#D81B60']
    for index, well in enumerate(plate24.wells()[:12], start=1):
        culture = protocol.define_liquid(
            name=f'Protein {index}',
            description=f'Culture expressing protein {index}',
            display_color=protein_colors[index - 1])
        well.load_liquid(liquid=culture, volume=15000)

def run(protocol: protocol_api.ProtocolContext):
    tips300 = protocol.load_labware('opentrons_96_tiprack_300ul', 3)
    p300 = protocol.load_instrument('p300_single_gen2', 'left', tip_racks=[tips300])
    hs_mod = protocol.load_module('heaterShakerModuleV1', 1)
    plate24 = hs_mod.load_labware('thomsoninstrument_24_wellplate_10400ul')
    plate96 = protocol.load_labware('greiner_96_wellplate_300ul', 8)
    res = protocol.load_labware('nest_1_reservoir_195ml', 7)
    define_liquids(protocol, plate24)
    
    protocol.set_rail_lights(True)
    hs_mod.close_labware_latch()
    hs_mod.set_target_temperature(celsius=45) # heat transfer makes it roughly 10 degrees off
    hs_mod.set_and_wait_for_shake_speed(900)
    p300.pick_up_tip()

    if not protocol.is_simulating():
        protocol.delay(hours=protocol.params.express_time)

    hs_mod.set_target_temperature(celsius=25) # hopefully this is close to 25
    hs_mod.deactivate_shaker()

    start_time = time.time()

    for hour in range(0,24,3):
        if not protocol.is_simulating():
            while time.time() - start_time < hour*3600:
                protocol.delay(60)
        
        hs_mod.deactivate_shaker()

        for well in range(0,12):

            # pull from 15ml 
            p300.move_to(plate24.wells()[well].top(35))
            p300.aspirate(40, plate24.wells()[well].bottom(10))
            p300.move_to(plate24.wells()[well].top(35))

            # put into 96 well
            p300.move_to(plate96.columns()[well][int(hour/3)].top(35))
            p300.dispense(40, plate96.columns()[well][int(hour/3)].bottom(-15))
            p300.mix(3,100, plate96.columns()[well][int(hour/3)])

            # wash tip off
            p300.mix(5,100, res['A1'].bottom(-15))
            p300.move_to(res['A1'].top(35))

        hs_mod.set_and_wait_for_shake_speed(900)

    hs_mod.deactivate_heater() 
    hs_mod.deactivate_shaker() 
    protocol.set_rail_lights(False)
