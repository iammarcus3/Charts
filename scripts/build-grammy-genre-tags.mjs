import fs from 'node:fs/promises';

const API_KEY = 'ed9c6dcac73ea1adcd3750efeea9b822';
const BASE = new URL('https://ws.audioscrobbler.com/2.0/');
const TRACK_LIMIT_PER_YEAR = 400;
const WAIT_MS = 180;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function toSeconds(value) {
  if (value && typeof value === 'object') value = value.uts ?? value.timestamp ?? value.played_at ?? value.date ?? value['#text'];
  if (value == null) return null;
  const n = Number(value);
  if (Number.isFinite(n)) return n > 1e12 ? Math.floor(n / 1000) : Math.floor(n);
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? Math.floor(parsed / 1000) : null;
}
function asMap(data) {
  if (Array.isArray(data)) return new Map(data.filter(x => x && x.id != null).map(x => [String(x.id), x]));
  return new Map(Object.entries(data || {}).map(([id, item]) => [String(id), item]));
}
function firstArtist(track, artists) {
  let id = track.primary_artist_id ?? track.artist_id ?? track.artist_ids?.[0] ?? track.credited_artist_ids?.[0];
  if (Array.isArray(id)) id = id[0];
  if (id && typeof id === 'object') id = id.id ?? id.artist_id;
  return artists.get(String(id))?.name || track.artist || track.artist_name || '';
}
function unpackTags(value) {
  if (!value) return [];
  const raw = Array.isArray(value) ? value : [value];
  const seen = new Set();
  return raw.map(tag => String(tag?.name ?? tag ?? '').trim()).filter(tag => {
    const key = tag.toLowerCase();
    if (!tag || seen.has(key)) return false;
    seen.add(key);
    return true;
  }).slice(0, 10);
}
async function request(method, params) {
  const url = new URL(BASE);
  for (const [key, value] of Object.entries({ ...params, method, api_key: API_KEY, format: 'json' })) {
    url.searchParams.set(key, value);
  }
  const response = await fetch(url);
  if (!response.ok) throw new Error('Last.fm HTTP ' + response.status);
  const data = await response.json();
  if (data.error) throw new Error(data.message || 'Last.fm error ' + data.error);
  return data;
}
async function requestWithRetry(method, params) {
  let lastError;
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const data = await request(method, params);
      await sleep(WAIT_MS);
      return data;
    } catch (error) {
      lastError = error;
      if (attempt < 3) await sleep(1000 * (attempt + 1));
    }
  }
  throw lastError;
}

const tracks = asMap(JSON.parse(await fs.readFile('vault/tracks.json', 'utf8')));
const artists = asMap(JSON.parse(await fs.readFile('vault/artists.json', 'utf8')));
const history = (await fs.readFile('vault/listening_history.jsonl', 'utf8'))
  .split(/\r?\n/).filter(Boolean).map(line => {
    try { return JSON.parse(line); } catch { return null; }
  }).filter(Boolean);

const yearly = new Map();
for (const event of history) {
  const timestamp = toSeconds(event.timestamp);
  const id = String(event.track_id ?? '');
  if (timestamp == null || !tracks.has(id)) continue;
  const year = new Date(timestamp * 1000).getUTCFullYear();
  if (!yearly.has(year)) yearly.set(year, new Map());
  const counts = yearly.get(year);
  counts.set(id, (counts.get(id) || 0) + 1);
}
const wanted = new Set();
for (const counts of yearly.values()) {
  [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, TRACK_LIMIT_PER_YEAR).forEach(([id]) => wanted.add(id));
}

let existing = { version: 1, tracks: {} };
try { existing = JSON.parse(await fs.readFile('vault/genre_tags.json', 'utf8')); } catch {}
existing.tracks ||= {};
const artistTagCache = new Map();
let added = 0, failed = 0;
const ids = [...wanted].filter(id => !Object.prototype.hasOwnProperty.call(existing.tracks, id));
console.log('Unique genre candidates:', wanted.size, '| already tagged:', wanted.size - ids.length, '| to tag:', ids.length);

for (let index = 0; index < ids.length; index++) {
  const id = ids[index];
  const track = tracks.get(id);
  const artist = firstArtist(track, artists);
  const title = track?.title || track?.name || '';
  try {
    let tags = [];
    if (artist && title) {
      try {
        const result = await requestWithRetry('track.getTopTags', { artist, track: title });
        tags = unpackTags(result.toptags?.tag);
      } catch (error) {
        console.warn('Track tag lookup failed:', title, '-', error.message);
      }
      if (tags.length < 2 && artist) {
        let artistTags = artistTagCache.get(artist.toLowerCase());
        if (!artistTags) {
          try {
            const result = await requestWithRetry('artist.getTopTags', { artist });
            artistTags = unpackTags(result.toptags?.tag);
          } catch {
            artistTags = [];
          }
          artistTagCache.set(artist.toLowerCase(), artistTags);
        }
        tags = [...new Set([...tags, ...artistTags])].slice(0, 10);
      }
    }
    existing.tracks[id] = tags;
    added++;
  } catch (error) {
    failed++;
    console.warn('Could not tag track:', id, error.message);
  }
  if ((index + 1) % 50 === 0 || index + 1 === ids.length) {
    existing.version = 1;
    existing.generatedAt = new Date().toISOString();
    existing.stats = { candidateTracks: wanted.size, taggedTracks: Object.keys(existing.tracks).length, failedLookups: failed };
    await fs.writeFile('vault/genre_tags.json', JSON.stringify(existing));
    console.log('Progress:', index + 1, '/', ids.length, '| saved:', added, '| failed:', failed);
  }
}
existing.version = 1;
existing.generatedAt = new Date().toISOString();
existing.stats = { candidateTracks: wanted.size, taggedTracks: Object.keys(existing.tracks).length, failedLookups: failed };
await fs.writeFile('vault/genre_tags.json', JSON.stringify(existing));
console.log('Genre tag data saved. New tags:', added, '| failed lookups:', failed);
