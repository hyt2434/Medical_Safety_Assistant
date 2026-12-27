import { expect, test } from "vitest";
import { demoGrants, grantIsOpen, initials, openGrants, permissionsFor, rolePermissions, workspaceFor } from "./access";
import type { RoleCode, RoleGrant } from "./access";

const now = Date.parse("2026-12-27T00:00:00Z");
const grant = (change: Partial<RoleGrant> = {}): RoleGrant =>
  ({ userId: "u", roleCode: "patient", grantedAt: "2026-01-01T00:00:00Z", expiresAt: null, revokedAt: null, ...change });

test.each([
  [{}, true],
  [{ expiresAt: "2026-12-27T00:00:01Z" }, true],
  [{ expiresAt: "2026-12-27T00:00:00Z" }, false],
  [{ expiresAt: "2026-12-26T23:59:59Z" }, false],
  [{ revokedAt: "2026-12-01T00:00:00Z" }, false],
])("a grant %j is open: %s", (change, open) => {
  expect(grantIsOpen(grant(change), now)).toBe(open);
});

test("permissions come only from the open grants of that user, without repeats", () => {
  const grants = [grant(), grant(), grant({ roleCode: "admin", revokedAt: "2026-01-02T00:00:00Z" }), grant({ userId: "other", roleCode: "hcp" })];
  expect(openGrants(grants, "u")).toHaveLength(2);
  expect(permissionsFor(grants, "u")).toEqual(["patient.workspace"]);
  expect(permissionsFor(grants, "nobody")).toEqual([]);
});

test("only a data reviewer can edit the catalog and only an administrator manages roles", () => {
  const holders = (permission: string) => (Object.keys(rolePermissions) as RoleCode[]).filter(role => (rolePermissions[role] as string[]).includes(permission));
  expect(holders("catalog.edit")).toEqual(["medical_reviewer"]);
  expect(holders("admin.roles")).toEqual(["admin"]);
  expect(holders("patient.workspace")).toEqual(["patient"]);
  expect(new Set(demoGrants.map(item => item.roleCode)).size).toBe(5);
});

test.each([["patient", "/dashboard"], ["hcp", "/hcp"], ["medical_reviewer", "/reviewer"], ["admin", "/admin"], ["technical_support", "/staff"], [null, "/login"]] as const)(
  "%s starts at %s", (role, path) => expect(workspaceFor(role)).toBe(path));

test.each([["Trần Thị Mai", "TM"], ["  đỗ  ", "Đ"], ["", "•"]])("initials of “%s” are %s", (name, expected) => expect(initials(name)).toBe(expected));
