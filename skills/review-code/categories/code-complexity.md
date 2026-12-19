# Code Complexity Guidelines

## Core Principles

1. Functions should be cohesive and focused on a clear responsibility
2. Prefer correctness and readability over strict metrics
3. Functions should be pure when possible
4. Avoid side effects and global state dependencies

Do not split cohesive
logic, hide dependencies, or move work into the wrong layer to satisfy a metric.

## Guidelines

- Prefer at most 3 independent parameters. Group related values or options
  when that reflects their meaning, not merely to hide the parameter count.
- Prefer at most 3 nesting levels. Use early returns and guard clauses when
  they clarify control flow without changing behavior.
- **Target under 30 lines per function**, longer is fine if cohesive and clear
- **Target cyclomatic complexity under 15**, higher is fine if the logic is
  simple and related

## Key Patterns

**Use early returns to reduce nesting:**

```javascript
// Bad: Deep nesting
function process(order) {
  if (order.isValid) {
    if (order.items.length > 0) {
      if (order.customer.isActive) {
        return doWork(order)
      }
    }
  }
  return null
}

// Good: Guard clauses
function process(order) {
  if (!order.isValid) {
    return null
  }
  if (order.items.length === 0) {
    return null
  }
  if (!order.customer.isActive) {
    return null
  }
  return doWork(order)
}
```

**Use object parameters for related data:**

```javascript
// Bad: Too many params
function createUser(name, email, age, address, phone) {}

// Good: Grouped params
function createUser(userData) {
  const { name, email, age, address, phone } = userData
}
```

**Extract by responsibility, not line count:**

An orchestration function can coordinate validation, persistence, and
notifications as one cohesive operation. Extract a helper when it isolates a
meaningful rule or boundary, not just to shorten the caller. Preserve every
required step, its ordering, and its error and side-effect contracts.

**Remove structure that adds reader load without adding meaning:**

- Collapse a layer that only forwards calls to another layer.
- Derive a value from its source instead of keeping a copy of state that must
  be updated by hand to stay in sync.
- Replace a growing branch chain or paired flags with a table, union or state
  machine, only when that removes branches or invalid states.

Boring code is fine when its shape is local and clear.

## Review Checklist

- [ ] Single responsibility
- [ ] Parameters express meaningful inputs without hiding dependencies
- [ ] Control flow is clear; metric exceptions preserve cohesion
- [ ] No layer that only forwards calls, and no hand-synchronized copy of state
- [ ] Clear, descriptive names
- [ ] No global state dependencies
