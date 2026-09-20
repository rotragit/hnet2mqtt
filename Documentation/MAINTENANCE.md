# Documentation maintenance policy

Effective from v0.5.5.

## Required with every release

A release that changes protocol understanding, MQTT semantics, control behavior, firmware requirements, energy calculations, or model-specific assumptions must update the documentation in the same package.

Use this checklist:

```text
[ ] topical document updated
[ ] PROJECT_HISTORY updated if understanding changed
[ ] PROTOCOL_CURRENT_STATE reflects current names/semantics
[ ] OPEN_QUESTIONS closed/added as appropriate
[ ] release notes added under Documentation/Releases
[ ] migration note added when upgrade behavior changes
[ ] source/evidence traceability updated
[ ] validation/replay artifacts copied under Documentation/Validation
[ ] package manifest regenerated
```

## Naming discipline

Use `candidate` in MQTT/document names whenever the unit, scale or semantic is not formally demonstrated. Installation-specific calibrated numbers belong in model profiles or configuration, never hard-coded as universal protocol truths.

## Corrections

When a previous interpretation is disproved:

1. change the runtime semantic;
2. tombstone/rename misleading retained MQTT/HA entities if necessary;
3. document the old interpretation as WITHDRAWN;
4. record the controlled evidence for the replacement mapping;
5. add a regression test where feasible.
