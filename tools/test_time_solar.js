// Unit tests for time_solar.js — dynamic solar breakpoints, timezone offsets, and overcast modulation
import {
  PHASE_SUN_PROPS,
  parseIsoLocalHour,
  computeSolarHour,
  computeDynamicTimeOfDayState,
  computeWeatherIntensity,
  parseLocationCoords,
} from '../time_solar.js';

let passed = 0;
function assert(cond, msg) {
  if (!cond)
    throw new Error(`FAIL: ${msg}`);
  passed++;
}

function assertClose(actual, expected, tol, msg) {
  if (Math.abs(actual - expected) > tol)
    throw new Error(`FAIL: ${msg} — got ${actual}, expected ${expected} (±${tol})`);
  passed++;
}

function assertEq(actual, expected, msg) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a !== e)
    throw new Error(`FAIL: ${msg} — got ${a}, expected ${e}`);
  passed++;
}

// 1. parseIsoLocalHour
assertClose(parseIsoLocalHour('2026-12-07T05:18'), 5.3, 1e-4, '05:18 parses to 5.3h');
assertClose(parseIsoLocalHour('2026-12-07T17:45:30'), 17.7583, 1e-3, '17:45:30 parses cleanly');
assertEq(parseIsoLocalHour('bad-date'), null, 'invalid ISO returns null');
assertEq(parseIsoLocalHour(null), null, 'null returns null');

// 2. computeSolarHour respects utcOffsetSec independent of host timezone
{
  const utc8am = new Date('2026-12-07T08:00:00Z');
  assertClose(computeSolarHour(utc8am, 25200), 15.0, 1e-4, '08:00Z + 7h offset = 15.0h');
  assertClose(computeSolarHour(utc8am, -18000), 3.0, 1e-4, '08:00Z - 5h offset = 3.0h');
  assert(typeof computeSolarHour(utc8am, null) === 'number', 'null offset falls back cleanly');
}

// 3. Forced manual phase ignores solar clock & overcast cloud cover
{
  const dt = new Date('2026-12-07T06:00:00Z');
  const stGolden = computeDynamicTimeOfDayState('golden', dt, {sunriseHr: 5.3, sunsetHr: 17.75, utcOffsetSec: 25200}, {cloudCover: 100, rainIntensity: 1.0});
  assertEq(stGolden.phaseA, 'golden', 'forced golden stays golden');
  assertClose(stGolden.sunStr, PHASE_SUN_PROPS.golden.str, 1e-4, 'forced golden keeps exact sunStr');
  const stNight = computeDynamicTimeOfDayState('night', dt, null, null);
  assertClose(stNight.nightMix, 1.0, 1e-4, 'forced night has nightMix=1.0');
}

// 4. Dynamic Malang solar schedule (sunrise=5.30, sunset=17.75, UTC+7)
{
  const solar = {sunriseHr: 5.30, sunsetHr: 17.75, utcOffsetSec: 25200};
  const dawn = computeDynamicTimeOfDayState('auto', new Date('2026-12-06T22:18:00Z'), solar, null); // 05:18 WIB
  assertEq([dawn.phaseA, dawn.phaseB], ['night', 'morning'], 'at sunrise transitioning night->morning');
  assertClose(dawn.mix, 0.5, 0.05, 'sunrise sits mid-dawn blend');

  const morn = computeDynamicTimeOfDayState('auto', new Date('2026-12-07T00:30:00Z'), solar, null); // 07:30 WIB
  assertEq([morn.phaseA, morn.phaseB], ['morning', 'morning'], '07:30 WIB is morning');

  const aft = computeDynamicTimeOfDayState('auto', new Date('2026-12-07T07:00:00Z'), solar, null); // 14:00 WIB
  assertEq([aft.phaseA, aft.phaseB], ['afternoon', 'afternoon'], '14:00 WIB is afternoon');

  const gold = computeDynamicTimeOfDayState('auto', new Date('2026-12-07T10:30:00Z'), solar, null); // 17:30 WIB
  assertEq([gold.phaseA, gold.phaseB], ['golden', 'golden'], '17:30 WIB (sunset - 0.25h) is golden');
  assertClose(gold.sunStr, PHASE_SUN_PROPS.golden.str, 1e-4, 'clear sky golden preserves full sunStr');

  const night = computeDynamicTimeOfDayState('auto', new Date('2026-12-07T13:00:00Z'), solar, null); // 20:00 WIB
  assertEq([night.phaseA, night.phaseB], ['night', 'night'], '20:00 WIB is night');
  assertClose(night.nightMix, 1.0, 1e-4, 'night phase nightMix=1.0');
  assertClose(night.sunStr, 0.0, 1e-4, 'night phase zero sunStr');
}

// 5. High-latitude summer shift (sunrise=4.5, sunset=21.2) — 18:30 must stay afternoon, not night!
{
  const maranelloSummer = {sunriseHr: 4.5, sunsetHr: 21.2, utcOffsetSec: 7200};
  const dt1830 = new Date('2026-06-21T16:30:00Z'); // 18:30 CEST
  const st1830 = computeDynamicTimeOfDayState('auto', dt1830, maranelloSummer, null);
  assertEq([st1830.phaseA, st1830.phaseB], ['afternoon', 'afternoon'], 'high-latitude summer 18:30 stays afternoon');

  const dt2050 = new Date('2026-06-21T18:50:00Z'); // 20:50 CEST (20m before 21.2 sunset)
  const st2050 = computeDynamicTimeOfDayState('auto', dt2050, maranelloSummer, null);
  assertEq([st2050.phaseA, st2050.phaseB], ['golden', 'golden'], 'high-latitude summer 20:50 hits golden hour');
}

// 6. Short winter day clamp keeps ordered non-NaN keyframes
{
  const shortDay = {sunriseHr: 9.0, sunsetHr: 14.5, utcOffsetSec: 3600};
  for (let hr = 0; hr < 24; hr += 0.5) {
    const ms = Date.UTC(2026, 11, 21, 0, 0, 0) + (hr - 1) * 3600000;
    const st = computeDynamicTimeOfDayState('auto', new Date(ms), shortDay, null);
    assert(st.mix >= 0 && st.mix <= 1 && !Number.isNaN(st.sunStr), `valid state at hr=${hr}`);
  }
}

// 7. Overcast cloud cover attenuation
{
  const solar = {sunriseHr: 5.5, sunsetHr: 17.75, utcOffsetSec: 25200};
  const dt1400 = new Date('2026-12-07T07:00:00Z');
  const clear = computeDynamicTimeOfDayState('auto', dt1400, solar, {cloudCover: 10, rainIntensity: 0.0});
  const overcast = computeDynamicTimeOfDayState('auto', dt1400, solar, {cloudCover: 100, rainIntensity: 0.8});
  assert(overcast.sunStr < clear.sunStr * 0.75 && overcast.sunStr > 0.25, `overcast dims sunStr smoothly (${clear.sunStr} -> ${overcast.sunStr})`);
}

// 8. computeWeatherIntensity & parseLocationCoords
assertClose(computeWeatherIntensity({weather_code: 95, rain: 4.0, precipitation: 4.0}), 1.0, 1e-4, 'thunderstorm code 95 -> 1.0');
assertClose(computeWeatherIntensity({weather_code: 63, rain: 1.2, precipitation: 1.2}), 0.8, 1e-4, 'moderate rain code 63 -> 0.8');
assertClose(computeWeatherIntensity({weather_code: 3, rain: 0.0, precipitation: 0.0}), 0.0, 1e-4, 'cloudy without rain -> 0.0');
assertEq(parseLocationCoords('44.5326, 10.8640'), {lat: 44.5326, lon: 10.864}, 'parses lat,lon string');
assertEq(parseLocationCoords('invalid'), null, 'rejects invalid coords');

print(`ALL ${passed} TIME_SOLAR TESTS PASSED`);
