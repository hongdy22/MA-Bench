"""Library-feature clusters of the MSL example models."""
TIERS = {
    'T1': 'Blocks Electrical.Analog Electrical.Spice3 Electrical.Batteries Mechanics.Rotational '
          'Mechanics.Translational Thermal.HeatTransfer Thermal.FluidHeatFlow Magnetic.FluxTubes Math Utilities',
    'T2': 'Clocked StateGraph Electrical.Digital',
    'T3': 'ComplexBlocks Electrical.QuasiStatic Magnetic.QuasiStatic Magnetic.FundamentalWave '
          'Electrical.Machines Electrical.PowerConverters Electrical.Polyphase',
    'T4': 'Mechanics.MultiBody',
    'T5': 'Fluid Media',
}
TIER_NAMES = ('T1', 'T2', 'T3', 'T4', 'T5')


def tier_of(model):
    s = model[len('Modelica.'):]
    for k in TIER_NAMES:
        for p in TIERS[k].split():
            if s == p or s.startswith(p + '.'):
                return k
    raise ValueError(f'no tier for {model}')
