import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as F from "../docs/forecast.js";

const fx = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url)));
const range = { levels: [0, 10, 20, 30, 45, 60, 999], ahead: [0, 2, 4, 8, 16, 99], table: Array(5).fill(Array(6).fill([-10, 12])) };

test("browser forecast equals the Python forecast", () => {
  let n = 0;
  for (const c of fx.cases) {
    const got = F.reforecast(fx.trees, range, c.plan, c.seen, c.now, fx.park, fx.hours, c.holiday, c.weekend);
    c.want.forEach((row, r) => row.forEach((w, s) => {
      if (w === null) return assert.equal(got.value[r][s], null);
      assert.ok(Math.abs(got.value[r][s] - w) < 0.01, `now ${c.now} ride ${r} slot ${s}: ${got.value[r][s]} vs ${w}`);
      n++;
    }));
  }
  assert.ok(n > 500);
});

test("Paris time does not depend on the device zone", () => {
  assert.deepEqual(F.parisNow(new Date("2027-01-05T08:30:00Z")), { date: "2027-01-05", minutes: 570 });
  assert.deepEqual(F.parisNow(new Date("2027-07-05T22:30:00Z")), { date: "2027-07-06", minutes: 30 });
  assert.equal(F.slotOf(570), 4);
  assert.equal(new Date(F.slotEpoch("2027-01-05", 4)).toISOString(), "2027-01-05T08:30:00.000Z");
  assert.equal(new Date(F.slotEpoch("2026-08-25", 4)).toISOString(), "2026-08-25T07:30:00.000Z");
});

const rides = [{ id: "a" }, { id: "b" }];
const at = (t, status, w) => ({ time: `2027-01-05T${t}Z`, status, queue: { STANDBY: { waitTime: w } } });

test("today's earlier waits load, and breakdowns are gaps", () => {
  const h = [{ entities: [{ id: "a", opening: at("00:00:00", "CLOSED", null),
    history: [at("08:20:00", "OPERATING", 20), at("08:50:00", "OPERATING", 35), at("09:10:00", "DOWN", null), at("09:40:00", "OPERATING", 25)] }] }];
  const s = F.seenFromHistory(h, rides, "2027-01-05", 9);
  assert.deepEqual(s[0].slice(3, 11), [null, 20, 20, 35, null, null, 25, null]);
  assert.ok(s[1].every((v) => v === null));
});

test("missing or broken live data never throws", () => {
  assert.equal(F.seenFromHistory([null, {}], rides, "2027-01-05", 9)[0][4], null);
  assert.deepEqual(F.liveNow([null], rides)[0], { status: "UNKNOWN", wait: null });
  assert.deepEqual(F.liveNow([{ liveData: [{ id: "a", status: "OPERATING" }, { id: "b", status: "DOWN", queue: { STANDBY: { waitTime: 40 } } }] }], rides),
    [{ status: "OPERATING", wait: null }, { status: "DOWN", wait: null }]);
});

test("a ride that breaks down keeps a forecast for later", () => {
  const c = structuredClone(fx.cases[3]);
  c.seen[0] = c.seen[0].map(() => null);
  const got = F.reforecast(fx.trees, range, c.plan, c.seen, c.now, fx.park, fx.hours, false, false);
  assert.ok(got.value[0][c.now + 3] > 0 && got.low[0][c.now + 3] <= got.value[0][c.now + 3]);
});

test("best hour is the cheapest full hour still ahead", () => {
  const row = Array(F.NSLOT).fill(40);
  row.fill(10, 6, 10); row.fill(15, 30, 34); row[52] = null;
  assert.deepEqual(F.bestHour(row, 4, 50), { slot: 6, wait: 10 });
  assert.deepEqual(F.bestHour(row, 12, 50), { slot: 30, wait: 15 });
  assert.equal(F.bestHour(Array(F.NSLOT).fill(null), 4, 50), null);
});
