---
id: "ENG-A-102"
title: "Zero-Downtime Database Migrations Checklist"
project: "Engineering Playbook"
project_slug: "engineering-playbook"
folder: "Architecture/Database"
author: "Platform Team"
updated_by: "Platform Team"
created_at: "2026-12-03T18:39:23Z"
updated_at: "2026-12-03T18:39:23Z"
status: "published"
visibility: "Visible to article readers"
tags: ["postgres", "migrations", "runbook"]
order: 100
---
## Expand & Contract Pattern

Never run breaking schema drops in a single deploy when old application replicas are still serving traffic.

1. **Expand**: Add the new column as nullable (or create the new table).
2. **Dual-write**: Deploy code writing to both old and new columns, and backfill historical rows in batches.
3. **Switch reads**: Read from the new column after verification.
4. **Contract**: Drop the legacy column in a subsequent release.

```sql
-- Step 1: Safe additive migration
ALTER TABLE users ADD COLUMN display_name TEXT;
```

> [!WARNING]
> Always set `lock_timeout = '3s'` before executing DDL on high-traffic Postgres tables.
