---
name: Task
about: One buildable piece (about 400 lines or less). Child of a feature.
title: "task: "
labels: task
---

## Parent
Feature: #

## Goal
One sentence.

## Done means
- [ ] Checkable results
- [ ] `make check` passes

## Test first
The failing test you will write before the code.

## Likely files
Only these folders: `src/`, `tests/`. Guard files (`Makefile`, `scripts/`, `pyproject.toml`, `.github/`, `PROTECTED`) are changed by a human.

## Reuse
What already exists that this should reuse or extend.

## Subtasks
Create sub-issues (Subtask template) only if this is still too big for one PR.
