# Benchmark results

Pass = parses as BigQuery, uses only BigQuery functions and constructs, and returns the same result set as the Hive source on generated test data (both executed on DuckDB).

## Development set (rules written against these)

**sqlglot only: 11/20 (55%) · agent: 20/20 (100%)**

| Query | sqlglot only | Agent | Rules applied |
|---|---|---|---|
| `01_simple_agg` | ✅ | ✅ | - |
| `02_nvl` | ✅ | ✅ | - |
| `03_collect_set` | ❌ | ✅ | collect_set->array_agg_distinct_ignore_nulls |
| `04_collect_list_size` | ❌ | ✅ | collect_list->array_agg_ignore_nulls |
| `05_lateral_view` | ❌ | ✅ | lateral_view_explode->unnest |
| `06_lateral_view_agg` | ❌ | ✅ | lateral_view_explode->unnest |
| `07_lateral_view_outer` | ❌ | ✅ | lateral_view_explode->unnest |
| `08_from_unixtime_fmt` | ❌ | ✅ | from_unixtime_format |
| `09_from_unixtime_hour` | ❌ | ✅ | from_unixtime_format |
| `10_concat_ws` | ❌ | ✅ | concat_ws->array_to_string |
| `11_regexp_extract` | ✅ | ✅ | - |
| `12_case_when` | ✅ | ✅ | - |
| `13_window_rank` | ✅ | ✅ | - |
| `14_join` | ✅ | ✅ | - |
| `15_distribute_sort` | ✅ | ✅ | - |
| `16_if_coalesce` | ✅ | ✅ | - |
| `17_string_funcs` | ✅ | ✅ | - |
| `18_having_subquery` | ✅ | ✅ | - |
| `19_insert_overwrite_partition` | ❌ | ✅ | insert_overwrite->delete_insert |
| `20_cte_union` | ✅ | ✅ | - |

## Held-out set (never used for rule design)

**sqlglot only: 2/10 (20%) · agent: 7/10 (70%)**

| Query | sqlglot only | Agent | Rules applied |
|---|---|---|---|
| `h01_collect_set_join` | ❌ | ✅ | collect_set->array_agg_distinct_ignore_nulls |
| `h02_explode_filter` | ❌ | ✅ | lateral_view_explode->unnest |
| `h03_unix_timestamp` | ❌ | ❌ not a BigQuery function: STR_TO_UNIX | - |
| `h04_to_date` | ❌ | ✅ | from_unixtime_default |
| `h05_percentile` | ✅ | ✅ | - |
| `h06_split_index` | ❌ | ❌ not a BigQuery function: REGEXP_SPLIT | - |
| `h07_concat_ws_array` | ❌ | ❌ not a BigQuery function: ARRAY_UNIQUE_AGG | concat_ws->array_to_string |
| `h08_datediff` | ❌ | ✅ | from_unixtime_format |
| `h09_lead_lag` | ✅ | ✅ | - |
| `h10_insert_overwrite_select_star` | ❌ | ✅ | insert_overwrite->delete_insert |
