"use strict";

const menuStorage = (() => {
  const key = "edapro.menu";
  const draftKey = "edapro.personal-menu";
  const version = 1;

  function record(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function clear() {
    try {
      localStorage.removeItem(key);
      return true;
    } catch {
      return false;
    }
  }

  function load(planVersion) {
    let raw;
    try {
      raw = localStorage.getItem(key);
    } catch {
      return {available: false, choices: null};
    }
    if (raw === null) return {available: true, choices: null};

    let saved;
    try {
      saved = JSON.parse(raw);
    } catch {
      return {available: clear(), choices: null};
    }
    const choices = saved?.choices;
    if (
      saved?.version !== version || saved.planVersion !== planVersion || !record(choices)
      || !record(choices.portions) || !record(choices.pantry)
      || (choices.replacement !== null && !record(choices.replacement))
      || (choices.profile !== undefined && !record(choices.profile))
      || (choices.recipes !== undefined && !record(choices.recipes))
    ) {
      return {available: clear(), choices: null};
    }
    return {available: true, choices};
  }

  function save(planVersion, choices) {
    try {
      localStorage.setItem(key, JSON.stringify({version, planVersion, choices}));
      return true;
    } catch {
      return false;
    }
  }

  function loadDraft(planVersion) {
    try {
      const saved = JSON.parse(localStorage.getItem(draftKey));
      const profile = saved?.profile;
      if (saved?.version !== version || saved.planVersion !== planVersion || !record(profile)
          || !Array.isArray(profile.stores) || !Array.isArray(profile.exclude_ingredients)
          || !Number.isInteger(profile.servings) || !Number.isInteger(profile.max_minutes)
          || !Number.isFinite(profile.budget)
          || (saved.selection !== null && !Array.isArray(saved.selection))) {
        return null;
      }
      return {profile, selection: saved.selection, servings: record(saved.servings) ? saved.servings : {}};
    } catch {
      return null;
    }
  }

  function saveDraft(planVersion, profile, selection, servings = {}) {
    try {
      localStorage.setItem(draftKey, JSON.stringify({version, planVersion, profile, selection, servings}));
      return true;
    } catch {
      return false;
    }
  }

  return {load, save, clear, loadDraft, saveDraft};
})();
