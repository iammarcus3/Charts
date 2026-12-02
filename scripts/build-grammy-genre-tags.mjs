import fs from 'node:fs/promises';
const API = 'https://musicbrainz.org/ws/2/artist/';
const USER_AGENT = 'YourHot100GenreTagBuilder/1.0 (https://github.com/iammarcus3/Charts)';
const WAIT_MS = 1100;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const norm = value => String(value || '').toLowerCase().normalize('NFKD').replace(/[\\u0300-\\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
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
function artistIds(track) {
  let values = track.credited_artist_ids ?? track.artist_ids ?? track.artist_id ?? track.primary_artist_id ?? [];
  if (!Array.isArray(values)) values = [values];
  return [...new Set(values.map(value => String(typeof value === 'object' ? value.id ?? value.artist_id ?? '' : value)).filter(Boolean))];
}
function artistTagsFromResult(result, artistName) {
  const matches = (result.artists || []).filter(item => norm(item.name) === norm(artistName));
  if (!matches.length) return [];
  matches.sort((a, b) => Number(b.score || 0) - Number(a.score || 0));
  const entries = [...(matches[0].genres || []), ...(matches[0].tags || [])];
  const counts = new Map();
  for (const entry of entries) {
    const name = String(entry?.name ?? '').trim();
    if (!name) continue;
    const key = name.toLowerCase();
    counts.set(key, { name, count: (counts.get(key)?.count || 0) + Number(entry.count || 1) });
  }
  return [...counts.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)).slice(0, 10).map(item => item.name);
}
async function lookupArtist(name) {
  const url = new URL(API);
  url.searchParams.set('query', 'artist:' + JSON.stringify(String(name)));
  url.searchParams.set('fmt', 'json');
  url.searchParams.set('limit', '10');
  let lastError;
  for (let attempt = 0; attempt < 5; attempt++) {
    try {
      const response = await fetch(url, { headers: { 'User-Agent': USER_AGENT, 'Accept': 'application/json' } });
      if (response.status === 503 || response.status === 429) {
        const retryAfter = Number(response.headers.get('Retry-After') || 0);
        await sleep(Math.max(2000 * (attempt + 1), retryAfter * 1000));
        continue;
      }
      if (!response.ok) throw new Error('MusicBrainz HTTP ' + response.status + ' while looking up ' + name);
      const data = await response.json();
      await sleep(WAIT_MS);
      return artistTagsFromResult(data, name);
    } catch (error) {
      lastError = error;
      if (attempt < 4) await sleep(2000 * (attempt + 1));
    }
  }
  throw lastError || new Error('MusicBrainz lookup failed for ' + name);
}
const tracks = asMap(JSON.parse(await fs.readFile('vault/tracks.json', 'utf8')));
const artists = asMap(JSON.parse(await fs.readFile('vault/artists.json', 'utf8')));
const history = (await fs.readFile('vault/listening_history.jsonl', 'utf8')).split(/\\r?\\n/).filter(Boolean).map(line => {
  try { return JSON.parse(line); } catch { return null; }
}).filter(Boolean);
const wanted = new Set();
for (const event of history) {
  if (toSeconds(event.timestamp) == null) continue;
  const id = String(event.track_id ?? '');
  if (tracks.has(id)) wanted.add(id);
}
const namesByTrack = new Map();
const allNames = new Map();
for (const id of wanted) {
  const track = tracks.get(id);
  const names = artistIds(track).map(artistId => artists.get(artistId)?.name).filter(Boolean);
  namesByTrack.set(id, [...new Set(names)]);
  for (const name of names) if (!allNames.has(norm(name))) allNames.set(norm(name), name);
}
let existing = { version: 1, tracks: {}, artistTags: {} };
try { existing = JSON.parse(await fs.readFile('vault/genre_tags.json', 'utf8')); } catch {}
existing.artistTags ||= {};
const artistNames = [...allNames.entries()];
console.log('Timestamped tracks:', wanted.size, '| unique credited artists:', artistNames.length);
let lookedUp = 0;
let failedLookups = 0;
for (const [key, name] of artistNames) {
  if (Object.prototype.hasOwnProperty.call(existing.artistTags, key)) continue;
  try {
    existing.artistTags[key] = await lookupArtist(name);
  } catch (error) {
    // One missing MusicBrainz artist must never abort the entire genre build.
    failedLookups++;
    existing.artistTags[key] = [];
    console.warn('Skipping unavailable MusicBrainz artist:', name, '-', error?.message || error);
    await sleep(WAIT_MS);
  }
  lookedUp++;
  if (lookedUp % 25 === 0 || lookedUp === artistNames.length) console.log('MusicBrainz artist tags:', lookedUp, 'new lookups /', artistNames.length, 'unique artists; failed:', failedLookups);
}
const output = {};
let tracksWithTags = 0;
for (const [id, names] of namesByTrack) {
  const combined = [];
  for (const name of names) {
    const tags = existing.artistTags[norm(name)] || [];
    for (const tag of tags) if (!combined.some(item => item.toLowerCase() === String(tag).toLowerCase())) combined.push(tag);
  }
  output[id] = combined.slice(0, 10);
  if (output[id].length) tracksWithTags++;
}
existing.version = 1;
existing.source = 'MusicBrainz artist tags and genres';
existing.status = 'complete';
existing.generatedAt = new Date().toISOString();
existing.tracks = output;
existing.stats = { candidateTracks: wanted.size, taggedTracks: Object.keys(output).length, tracksWithTags, uniqueArtists: artistNames.length, artistsLookedUpThisRun: lookedUp, failedArtistLookups: failedLookups };
await fs.writeFile('vault/genre_tags.json', JSON.stringify(existing));
console.log('Saved static MusicBrainz genre tags:', JSON.stringify(existing.stats));
