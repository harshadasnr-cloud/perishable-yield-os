const GEOHASH_BASE32 = '0123456789bcdefghjkmnpqrstuvwxyz';

/** Encode a location locally to a coarse six-character neighborhood cell. */
export function toNeighborhoodGeohash(latitude: number, longitude: number): string {
  if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
    throw new Error('Location latitude is invalid.');
  }
  if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
    throw new Error('Location longitude is invalid.');
  }

  let latRange: [number, number] = [-90, 90];
  let lonRange: [number, number] = [-180, 180];
  let bits = 0;
  let value = 0;
  let useLongitude = true;
  let hash = '';

  while (hash.length < 6) {
    const range = useLongitude ? lonRange : latRange;
    const coordinate = useLongitude ? longitude : latitude;
    const midpoint = (range[0] + range[1]) / 2;
    value <<= 1;
    if (coordinate >= midpoint) {
      value |= 1;
      range[0] = midpoint;
    } else {
      range[1] = midpoint;
    }
    useLongitude = !useLongitude;
    bits += 1;

    if (bits === 5) {
      hash += GEOHASH_BASE32[value];
      bits = 0;
      value = 0;
    }
  }

  return hash;
}
