"""Consumer-side work on the entity register: `mlops register verify` (dataset plan, MLOps step 6).

The register is its own project (datasets/entity_register). MLOps only reads its snapshots and
writes its `intake/observations/` through the `entity_register.observations@1` contract.
"""
