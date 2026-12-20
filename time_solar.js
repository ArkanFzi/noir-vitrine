// Pure dynamic solar-phase, timezone, and weather modulation helpers for noir-vitrine.
// Extracted so GJS unit tests and runtime vitrine.js share identical deterministic logic.

export const PHASE_SUN_PROPS = {
  morning:   { str: 0.64, col: [1.00, 0.851, 0.659] },
  afternoon: { str: 0.58, col: [1.00, 0.878, 0.714] },
  golden:    { str: 0.92, col: [1.00, 0.663, 0.329] },
  night:     { str: 0.0,  col: [0.231, 0.357, 0.541] },
};

const DEFAULT_SUNRISE_HR = 6.0;
const DEFAULT_SUNSET_HR = 18.0;

function smoothstep(a, b, x) {
  const t = Math.max(0, Math.min(1, (x - a) / Math.max(b - a, 1e-4)));
  return t * t * (3 - 2 * t);
}

/** Parse ISO timestamp string (e.g. '2026-12-07T05:18[:SS]') to fractional hour [0, 24). */
export function parseIsoLocalHour(isoStr) {
  if (typeof isoStr !== 'string')
    return null;
  const m = isoStr.match(/T(\d{2}):(\d{2})(?::(\d{2}))?/);
  if (!m)
    return null;
  const hh = parseInt(m[1], 10);
  const mm = parseInt(m[2], 10);
  const ss = m[3] ? parseInt(m[3], 10) : 0;
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59 || ss < 0 || ss > 59)
    return null;
  return hh + mm / 60.0 + ss / 3600.0;
}

/** Return fractional local hour [0, 24) using UTC offset seconds when available, else OS local time. */
export function computeSolarHour(nowDate = new Date(), utcOffsetSec = null) {
  if (typeof utcOffsetSec === 'number' && Number.isFinite(utcOffsetSec)) {
    const shifted = new Date(nowDate.getTime() + utcOffsetSec * 1000);
    return shifted.getUTCHours() + shifted.getUTCMinutes() / 60.0 + shifted.getUTCSeconds() / 3600.0;
  }
  return nowDate.getHours() + nowDate.getMinutes() / 60.0 + nowDate.getSeconds() / 3600.0;
}

function computeSolarAnchors(sunriseHr, sunsetHr) {
  const sr = (typeof sunriseHr === 'number' && Number.isFinite(sunriseHr)) ? sunriseHr : DEFAULT_SUNRISE_HR;
  const ss = (typeof sunsetHr === 'number' && Number.isFinite(sunsetHr) && sunsetHr > sr + 1.5)
    ? sunsetHr
    : Math.max(sr + 2.0, DEFAULT_SUNSET_HR);

  const dawnStart = sr - 0.50;
  const dawnEnd = sr + 0.50;
  const goldStart = Math.max(dawnEnd + 0.50, ss - 0.75);
  const goldEnd = ss + 0.10;
  const duskEnd = ss + 1.50;

  const midSpan = Math.max(goldStart - dawnEnd, 0.50);
  const mornEnd = Math.min(dawnEnd + 3.25, dawnEnd + midSpan * 0.42);
  const aftStart = Math.min(mornEnd + 1.0, dawnEnd + midSpan * 0.58);
  const aftEnd = Math.max(aftStart, goldStart - 1.0);
  return { dawnStart, dawnEnd, mornEnd, aftStart, aftEnd, goldStart, goldEnd, duskEnd };
}

/** Compute continuous 4-phase lighting + weather overcast modulation for HeroStage shader. */
export function computeDynamicTimeOfDayState(mode = 'auto', nowDate = new Date(), solarData = null, weatherData = null) {
  const m = String(mode || 'auto').toLowerCase();
  if (m in PHASE_SUN_PROPS) {
    const p = PHASE_SUN_PROPS[m];
    return {
      phaseA: m,
      phaseB: m,
      mix: 0.0,
      nightMix: m === 'night' ? 1.0 : 0.0,
      sunStr: p.str,
      sunCol: [...p.col],
    };
  }

  const h = computeSolarHour(nowDate, solarData?.utcOffsetSec ?? null);
  const {
    dawnStart, dawnEnd, mornEnd, aftStart, aftEnd, goldStart, goldEnd, duskEnd,
  } = computeSolarAnchors(solarData?.sunriseHr, solarData?.sunsetHr);

  let phaseA = 'night', phaseB = 'night', mix = 0.0;
  if (h >= dawnStart && h < dawnEnd) {
    phaseA = 'night'; phaseB = 'morning'; mix = smoothstep(dawnStart, dawnEnd, h);
  } else if (h >= dawnEnd && h < mornEnd) {
    phaseA = 'morning'; phaseB = 'morning'; mix = 0.0;
  } else if (h >= mornEnd && h < aftStart) {
    phaseA = 'morning'; phaseB = 'afternoon'; mix = smoothstep(mornEnd, aftStart, h);
  } else if (h >= aftStart && h < aftEnd) {
    phaseA = 'afternoon'; phaseB = 'afternoon'; mix = 0.0;
  } else if (h >= aftEnd && h < goldStart) {
    phaseA = 'afternoon'; phaseB = 'golden'; mix = smoothstep(aftEnd, goldStart, h);
  } else if (h >= goldStart && h < goldEnd) {
    phaseA = 'golden'; phaseB = 'golden'; mix = 0.0;
  } else if (h >= goldEnd && h < duskEnd) {
    phaseA = 'golden'; phaseB = 'night'; mix = smoothstep(goldEnd, duskEnd, h);
  }

  const aP = PHASE_SUN_PROPS[phaseA];
  const bP = PHASE_SUN_PROPS[phaseB];
  const nightMix = (phaseA === 'night' ? (1.0 - mix) : 0.0) + (phaseB === 'night' ? mix : 0.0);

  let sunStr = aP.str + (bP.str - aP.str) * mix;
  const sunCol = [
    aP.col[0] + (bP.col[0] - aP.col[0]) * mix,
    aP.col[1] + (bP.col[1] - aP.col[1]) * mix,
    aP.col[2] + (bP.col[2] - aP.col[2]) * mix,
  ];

  // Dynamic overcast & storm attenuation from Open-Meteo cloud_cover (0..100) + rainIntensity
  if (weatherData && sunStr > 0.0) {
    const cloud = Math.max(0, Math.min(100, Number(weatherData.cloudCover) || 0));
    const rain = Math.max(0, Math.min(1, Number(weatherData.rainIntensity) || 0));
    const cloudFrac = Math.max(0.0, (cloud - 40.0) / 60.0);
    const atten = Math.min(0.42, cloudFrac * 0.28 + rain * 0.14);
    sunStr *= (1.0 - atten);
    if (cloudFrac > 0.0) {
      const cool = cloudFrac * 0.16;
      sunCol[0] = sunCol[0] * (1.0 - cool) + 0.82 * cool;
      sunCol[1] = sunCol[1] * (1.0 - cool) + 0.86 * cool;
      sunCol[2] = sunCol[2] * (1.0 - cool) + 0.94 * cool;
    }
  }

  return { phaseA, phaseB, mix, nightMix, sunStr, sunCol };
}

/** Map Open-Meteo current WMO code & rain/precip values to [0.0, 1.0] shader uRain intensity. */
export function computeWeatherIntensity(current) {
  if (!current || typeof current !== 'object')
    return 0.0;
  const code = current.weather_code || 0;
  const rain = current.rain || 0.0;
  const precip = current.precipitation || 0.0;
  if (code >= 95)
    return 1.0;
  if (code >= 80 || code >= 63)
    return 0.8;
  if (code >= 61 || code >= 53)
    return 0.5;
  if (code >= 51 || rain > 0.0 || precip > 0.0)
    return 0.3;
  return 0.0;
}

/** Parse 'lat, lon' coordinate override text cleanly. */
export function parseLocationCoords(rawText) {
  if (typeof rawText !== 'string')
    return null;
  const parts = rawText.trim().split(/[,\s]+/).filter(Boolean);
  if (parts.length < 2)
    return null;
  const lat = Number(parts[0]);
  const lon = Number(parts[1]);
  if (!Number.isFinite(lat) || !Number.isFinite(lon))
    return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180)
    return null;
  return { lat, lon };
}
