import { expect, test } from "vitest";
import { reviewInstruction, reviewStrength } from "./instructionFormatting";

test.each([
  ["Sáng: 1 viên Chiều: 1 viên", "Sáng: 1 viên; Chiều: 1 viên"],
  ["Uóng 1 viên  buổi ság", "Uống 1 viên buổi sáng"],
  ["Uống; sau ăn", "Uống sau ăn"],
])("“%s” is offered as “%s”", (original, expected) => expect(reviewInstruction(original).suggestion).toBe(expected));

test.each(["Uống 1 viên sau ăn", "", "Uống 1/2 viên", "Không uống khi đói"])("“%s” is left alone", original =>
  expect(reviewInstruction(original).suggestion).toBeNull());

test("a suggestion never changes a number", () => {
  for (const original of ["Sáng:1,5 viên Tối:1/2 viên", "Trưa : 2.5 ml  Chiều : 10 ml", "Uóng 3 viên; sau ăn"]) {
    const numbers = (value: string) => value.match(/\d+(?:[.,/]\d+)*/g);
    expect(numbers(reviewInstruction(original).suggestion!)).toEqual(numbers(original));
  }
});

test.each([["Sáng: 1; Tối: 2", true], ["Sáng: 1 viên; Tối: 2 viên", false], ["Sáng: 1/2", true], ["Uống 2 viên", false]])(
  "missing unit in “%s”: %s", (original, missing) => expect(reviewInstruction(original).missingUnit).toBe(missing));

test.each([["500mg", "500 mg"], ["5mg+10mg", "5 mg + 10 mg"], ["100  IU", "100 IU"], ["500 mg", null], ["", null]])(
  "strength “%s” becomes %s", (original, expected) => expect(reviewStrength(original)).toEqual({ suggestion: expected, ambiguous: false }));

test.each(["5O0mg", "l0 mg", "OO mg"])("“%s” may hold a letter read as a digit, so nothing is suggested", original =>
  expect(reviewStrength(original)).toEqual({ suggestion: null, ambiguous: true }));
