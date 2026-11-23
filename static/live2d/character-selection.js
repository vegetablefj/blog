import { pickNextIndex, selectionModes } from "./selection.js";

const historyKey = "blog-live2d-recent-characters";
const historyLimit = 4;

function restoreRecentCharacters() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(historyKey));
    if (Array.isArray(saved)) {
      const ids = saved.filter(id => typeof id === "string" && id);
      return [...new Set(ids)].slice(0, historyLimit);
    }
  } catch {
    // Keep using memory if session storage is unavailable.
  }
  return [];
}

let recentCharacterIds = restoreRecentCharacters();

export function rememberCharacter(id) {
  if (!id || recentCharacterIds[0] === id) return;
  recentCharacterIds = [id, ...recentCharacterIds.filter(previous => previous !== id)].slice(0, historyLimit);
  try {
    sessionStorage.setItem(historyKey, JSON.stringify(recentCharacterIds));
  } catch {
    // The current page can still avoid recently displayed characters.
  }
}

export function pickNextCharacterIndex(characterIds, current) {
  const count = characterIds.length;
  if (count < 2 || selectionModes.model === "sequential") return pickNextIndex(count, current, "model");

  const roster = new Set(characterIds);
  const mostRecent = [characterIds[current], ...recentCharacterIds].filter(id => roster.has(id));
  // Short rosters release the oldest exclusions so a switch is always possible.
  const excluded = new Set([...new Set(mostRecent)].slice(0, Math.min(historyLimit, count - 1)));
  const candidates = characterIds.flatMap((id, index) => excluded.has(id) ? [] : [index]);
  return candidates[pickNextIndex(candidates.length, -1, "model")];
}
