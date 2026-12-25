import assert from "node:assert/strict";
import test from "node:test";
import {
  addDays,
  addMonths,
  dayOfWeek,
  monthWeeks,
} from "../src/lib/calendar.ts";

test("days move across months, years and clock changes", () => {
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(addDays("2028-03-01", -1), "2028-02-29");
  assert.equal(addDays("2026-03-28", 2), "2026-03-30");
});

test("a shorter month keeps the choice on its last day", () => {
  assert.equal(addMonths("2026-01-31", 1), "2026-02-28");
  assert.equal(addMonths("2026-01-15", -1), "2025-12-15");
  assert.equal(addMonths("2026-12-31", 12), "2027-12-31");
});

test("a month always shows six whole weeks from the first weekday", () => {
  for (const firstDay of [1, 6, 7]) {
    const weeks = monthWeeks("2026-12-25", firstDay);
    assert.equal(weeks.length, 6);
    assert.ok(weeks.every((week) => week.length === 7));
    assert.equal(dayOfWeek(weeks[0]![0]!, firstDay), 0);
    assert.ok(weeks[0]!.includes("2026-12-01"));
    assert.ok(weeks.flat().includes("2026-12-31"));
  }
  assert.equal(monthWeeks("2026-12-25", 1)[0]![0], "2026-11-30");
  assert.equal(monthWeeks("2026-12-25", 7)[0]![0], "2026-11-29");
});
