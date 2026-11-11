# Migration wiki

## Rules applied (all runs)

| Rule | Times applied |
|---|---|
| `insert_overwrite->delete_insert` | 1 |
| `collect_set->array_agg_distinct_ignore_nulls` | 1 |
| `lateral_view_explode->unnest` | 1 |

## Open failure patterns

| Signature | Count | Example query |
|---|---|---|

## Verified fixes (0)
