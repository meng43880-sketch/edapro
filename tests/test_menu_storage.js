"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const {runInNewContext} = require("node:vm");

const script = readFileSync(join(__dirname, "../edapro/static/menu-storage.js"), "utf8");
const key = "edapro.menu";
const choices = {
  portions: {"dinner-3": 3},
  pantry: {oil: "12.125"},
  replacement: {dinner_id: "dinner-3", recipe_id: "rice-with-lentils"},
};

function openStorage(entries, {denied = false, full = false} = {}) {
  const storage = {
    getItem: (name) => entries.get(name) ?? null,
    setItem(name, value) {
      if (full) throw new Error("QuotaExceededError");
      entries.set(name, value);
    },
    removeItem: (name) => entries.delete(name),
  };
  return runInNewContext(`${script}\nmenuStorage;`, {
    get localStorage() {
      if (denied) throw new Error("SecurityError");
      return storage;
    },
  });
}

test("restores all choices after reload and clears them on reset", () => {
  const entries = new Map([["other-app", "kept"]]);
  assert.equal(openStorage(entries).save(1, choices), true);
  const reloaded = openStorage(entries);
  assert.deepEqual(JSON.parse(JSON.stringify(reloaded.load(1).choices)), choices);
  assert.equal(reloaded.clear(), true);
  assert.equal(openStorage(entries).load(1).choices, null);
  assert.deepEqual([...entries], [["other-app", "kept"]]);
});

test("discards broken records and unsupported versions", () => {
  const badRecords = [
    "{broken",
    JSON.stringify({version: 2, planVersion: 1, choices}),
    JSON.stringify({version: 1, planVersion: 2, choices}),
    JSON.stringify({version: 1, planVersion: 1, choices: null}),
    JSON.stringify({version: 1, planVersion: 1, choices: {...choices, pantry: []}}),
    JSON.stringify({version: 1, planVersion: 1, choices: {...choices, replacement: false}}),
  ];
  for (const raw of badRecords) {
    const entries = new Map([[key, raw]]);
    const result = openStorage(entries).load(1);
    assert.equal(result.available, true);
    assert.equal(result.choices, null);
    assert.equal(entries.has(key), false);
  }
});

test("a blocked store or a full quota leaves the menu usable without persistence", () => {
  const entries = new Map();
  const blocked = openStorage(entries, {denied: true});
  assert.equal(blocked.load(1).available, false);
  assert.equal(blocked.load(1).choices, null);
  assert.equal(blocked.save(1, choices), false);
  assert.equal(blocked.clear(), false);
  const full = openStorage(entries, {full: true});
  assert.equal(full.save(1, choices), false);
  assert.equal(full.load(1).choices, null);
});
