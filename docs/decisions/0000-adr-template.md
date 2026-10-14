<!-- [TEMPLATE:FILE id=01KR6NJHCCZJPEKE2YE8NVY87N] -->
# 0000 — ADR Template

> Copy this file to `NNNN-slug.md` (4-digit monotonic number, kebab-case slug) when recording a new decision. The NNNN example `0000` is NOT a real decision — do not use in the decision log. First real ADR starts at `0001-foo.md`.

- **Status**: proposed | accepted | deprecated | superseded by [NNNN](NNNN-slug.md)
- **Date**: YYYY-MM-DD
- **Deciders**: @handle, @handle
- **Consulted**: @handle (optional)
- **Informed**: @handle (optional)

## Context and Problem Statement

<What is the issue? Why does a decision need to be made? Include 2-5 sentences of context so a reader picking this up cold understands the stakes.>

## Decision Drivers

- <Driver 1>
- <Driver 2>
- <Driver 3>

## Considered Options

- <Option 1>
- <Option 2>
- <Option 3>

## Decision Outcome

**Chosen option**: "<Option X>"

**Rationale**: <Why this option vs. the alternatives?>

### Consequences

**Good, because** <positive consequence>
**Good, because** <positive consequence>
**Bad, because** <negative consequence>
**Bad, because** <negative consequence>

## Pros and Cons of the Options

### <Option 1>

<Optional description>

- Good, because <argument>
- Good, because <argument>
- Bad, because <argument>
- Neutral, because <argument>

### <Option 2>

<Optional description>

- Good, because <argument>
- Bad, because <argument>

### <Option 3>

<Optional description>

- Good, because <argument>
- Bad, because <argument>

## More Information

<Links to related ADRs, external references, follow-up tasks.>

---

## Minimal variant

For small decisions (no real trade-offs to compare), use this shorter form — drop "Decision Drivers", "Considered Options", "Pros and Cons". Keep:

- Status, Date, Deciders header
- Context and Problem Statement
- Decision Outcome (chosen option + rationale + consequences)

Do not use the minimal variant for anything non-obvious; the long form is the default.
