import fs from 'node:fs/promises';

const API_KEY = process.env.LASTFM_API_KEY;
if (!API_KEY) throw new Error('Missing LASTFM_API_KEY. Add it as a GitHub Actions repository secret.');
const BASE = 'https://ws.audioscrobbler.com/2.0/';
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
  const raw = value == null ? [] : Array.isArray(value) ? value : [value];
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
  for (const [key, value] of Object.entries({ ...params, method, api_key: API_KEY, format: 'json' })) url.searchParams.set(key, value);
  const response = await fetch(url);
  if (response.status === 403) throw new Error('Last.fm returned HTTP 403. Rotate the API key and update the LASTFM_API_KEY GitHub secret.');
  if (!response.ok) throw new Error('Last.fm HTTP ' + response.status);
  const data = await response.json();
  if (data.error) throw new Error('Last.fm API error ' + data.error + ': ' + (data.message || 'unknown error'));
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
      if (/HTTP 403|API error 4/.test(error.message)) throw error;
      if (attempt < 3) await sleep(1000 * (attempt + 1));
    }
  }
  throw lastError;
}
const tracks = asMap(JSON.parse(await fs.readFile('vault/tracks.json', 'utf8')));
const artists = asMap(JSON.parse(await fs.readFile('vault/artists.json', 'utf8')));
const history = (await fs.readFile('vault/listening_history.jsonl', 'utf8')).split(/\r?\n/).filter(Boolean).map(line => {
  try { return JSON.parse(line); } catch { return null; }
}).filter(Boolean);
const wanted = new Set();
for (const event of history) {
  const timestamp = toSeconds(event.timestamp);
  const id = String(event.track_id ?? '');
  if (timestamp != null && tracks.has(id)) wanted.add(id);
}
let existing = { version: 1, tracks: {} };
try { existing = JSON.parse(await fs.readFile('vault/genre_tags.json', 'utf8')); } catch {}
existing.tracks ||= {};
const ids = [...wanted].filter(id => !Object.prototype.hasOwnProperty.call(existing.tracks, id));
const artistTagCache = new Map();
console.log('Unique genre candidates:', wanted.size, '| already tagged:', wanted.size - ids.length, '| to tag:', ids.length);
await requestWithRetry('chart.getTopTags', {});
let added = 0;
for (let index = 0; index < ids.length; index++) {
  const id = ids[index], track = tracks.get(id);
  const artist = firstArtist(track, artists), title = track?.title || track?.name || '';
  let tags = [];
  if (artist && title) {
    const result = await requestWithRetry('track.getTopTags', { artist, track: title });
    tags = unpackTags(result.toptags?.tag);
    if (tags.length < 2) {
      const cacheKey = artist.toLowerCase();
      if (!artistTagCache.has(cacheKey)) {
        const artistResult = await requestWithRetry('artist.getTopTags', { artist });
        artistTagCache.set(cacheKey, unpackTags(artistResult.toptags?.tag));
      }
      tags = [...new Set([...tags, ...artistTagCache.get(cacheKey)])].slice(0, 10);
    }
  }
  existing.tracks[id] = tags;
  added++;
  if ((index + 1) % 50 === 0 || index + 1 === ids.length) console.log('Progress:', index + 1, '/', ids.length, '| successfully processed:', added);
}
existing.version = 1;
existing.status = 'complete';
existing.generatedAt = new Date().toISOString();
existing.stats = {
  candidateTracks: wanted.size,
  taggedTracks: Object.keys(existing.tracks).length,
  tracksProcessedThisRun: added,
  tracksWithTags: Object.values(existing.tracks).filter(tags => Array.isArray(tags) && tags.length > 0).length
};
await fs.writeFile('vault/genre_tags.json', JSON.stringify(existing));
console.log('Genre tag data saved successfully:', JSON.stringify(existing.stats));
