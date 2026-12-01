# Skylark X2 — Technical Specification

## Flight performance

- Maximum payload: 4.5 kg
- Range: 38 km at full payload, 52 km with no payload
- Cruise speed: 72 km/h
- Maximum wind resistance: 12 m/s sustained
- Maximum operating altitude: 120 m above ground level (regulatory limit)
- Operating temperature: -10 °C to 45 °C
- Takeoff weight without payload: 9.8 kg
- Noise: 58 dB measured at 30 m

## Power

The Skylark X2 uses two hot-swappable 22,000 mAh batteries. On a Nestbox station the batteries charge from 0% to 80% in 35 minutes; a full charge takes 55 minutes. The Nestbox can also perform an automatic battery swap in 90 seconds.

## Safety systems

- Ballistic parachute with automatic deployment on critical failure
- Geofencing with automatic return-to-home when approaching restricted airspace
- Triple-redundant IMU and dual GPS receivers
- IP54 weather protection (dust protected, splash resistant); not rated for heavy rain

## Firmware

The current stable firmware version is 4.7.2. Firmware updates are pushed through Flightdeck and installed only while the drone is docked on a Nestbox.

## Error codes

- **E14** — GPS signal degraded. The drone holds position and waits up to 60 seconds for signal recovery, then returns home.
- **E22** — Battery cell imbalance. Complete the current delivery, then land at the nearest Nestbox for inspection.
- **E31** — Propeller obstruction detected. The drone performs an immediate controlled landing.
- **E40** — Parachute system fault. The drone is grounded and cannot take off until a certified technician clears the fault. Report E40 faults to the 24/7 emergency support line.
