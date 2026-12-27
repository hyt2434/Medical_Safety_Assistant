# Task: write unit tests for "{title}"

You work in the repository of Medical Safety Assistant. Read the source files below, then add the missing unit tests.

## Files under test
{sources}

## Where the tests go
Extend the file that already tests the same function. Create a new file only for something none of them covers.
{tests}

## What to test
{focus}

## Least covered functions in the last run
{gaps}

## Rules
1. Change test files only. If the code looks wrong, write the test that shows it, leave it failing and say so.
2. Each function gets a normal, a boundary (BVA: just below, at and just above the limit) and an error case, where they apply.
3. Every test asserts a result that a user or caller can see. No test without an assertion, and no assertion that repeats the code.
4. No network, no real database, no AI model and no waiting. Replace them with test doubles.
5. Invented data only: no patient, no real prescription, no password or key.
6. Name a test after the behaviour, for example `test_expired_share_is_refused`. Use a table of cases instead of copied tests.
7. Do not lower a limit, skip a test or change a definition to make a run pass.
