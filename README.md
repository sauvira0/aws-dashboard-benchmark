# AWS sales dashboard benchmark kit

Could Dremio Cloud reduce the cost of running sales dashboards on AWS while meeting the same response-time and correctness targets as tuned Snowflake?

**Status: Cloud benchmark not yet run.** The kit was verified locally with SQLite. No AWS, Snowflake, or Dremio performance or costs have been measured. The workload models a 50-person dashboard audience. Simultaneous sessions are separate test scenarios.

## Run a local example

Use Python 3.12. The local path uses SQLite from the standard library and needs no cloud account. Run from this directory and use new output directories for each run.

~~~sh
python3 benchmark.py generate demo-data --rows 20000 --seed 20261209
python3 benchmark.py run demo-data demo-results --users 5 --rounds 12 --think-ms 0
python3 -m unittest -v
~~~

This replays 60 dashboard interactions. Each interaction runs two SQL queries and compares the ordered results to a local reference. Read **passed**, **failed**, **p50_ms** and **p95_ms** in the resulting **summary.json**. **events.jsonl** records each attempt, with duration, status and per-query result hashes. Use SQLite timings to check the harness itself.

## What’s included

| File | Purpose |
| --- | --- |
| [benchmark.py](benchmark.py) | Generate deterministic CSV fixtures and replay dashboards on SQLite, Snowflake or Dremio through ODBC. |
| [queries](queries/) | Six shared SQL templates used by three dashboards. |
| [prepare_parquet.py](prepare_parquet.py) | Build typed, sorted ZSTD Parquet from the same CSV fixtures for S3. |
| [snowflake-setup.sql](snowflake-setup.sql) | Create the three Snowflake tables and load them from a configured S3 stage. |
| [benchmark-costs.xlsx](benchmark-costs.xlsx) | Record measured usage, rates, billable one-time setup, and a separate monthly projection. |
| [test_benchmark.py](test_benchmark.py) | Check deterministic generation, result evidence, corruption handling and remote opt-in. |

### Synthetic data and query mix

The seeded generator produces one sales-line table and two dimensions. All columns are integers. Revenue is stored as net cents to avoid floating-point differences. Sale days are numbered 0–364. Stage IDs are 1 for closed won, 2 for open, and 3 for lost. Product popularity is skewed. The fixtures contain no customer records. The manifest records the seed, Python version, row counts and SHA-256 checksums.

| Dashboard | Queries | Result used for validation |
| --- | --- | --- |
| Sales overview | [Totals](queries/overview_totals.sql) and [regions](queries/overview_regions.sql) | Closed-won line count and net cents. |
| Product performance | [Categories](queries/products_categories.sql) and [top products](queries/products_top.sql) | Closed-won results by category and the top 20 products by revenue. |
| Pipeline | [Stages](queries/pipeline_stages.sql) and [segments](queries/pipeline_segments.sql) | Volume and value by stage, plus open and lost results by account segment. |

Each worker represents one simultaneous session with its own connection. It issues a dashboard’s queries sequentially, fetches all rows, then waits the configured think time before its next interaction. The dashboard mix and 120-day filter windows are deterministic for a given user count and number of rounds. This is closed-loop load. Slower systems can sustain fewer interactions per second even with the same concurrency. The timer measures from the first SQL submission through the final result fetch, including queuing and network time. It excludes connection setup, correctness hashing and BI rendering. Report errors alongside percentiles, which use successful interactions only.

## Reproduce the AWS comparison

These steps are for an authorized benchmark environment. The fixture preparation and local smoke test can run independently.

### 1. Stage matching data

Start with 1 million sales lines for a pilot and publish the exact scale used. Rerun at a larger scale before drawing conclusions about larger deployments.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install duckdb==1.4.3
.venv/bin/python benchmark.py generate scale-data --rows 1000000 --seed 20261209
.venv/bin/python prepare_parquet.py scale-data scale-parquet
~~~

Place the three Parquet files under one dedicated, private S3 prefix in the benchmark region. Keep both manifests. Parquet columns are BIGINT. The fact file is sorted by day and line ID, dimensions by ID, with a target row-group size of 122,880. Use the same objects for both platforms.

- **Snowflake native baseline.** Create a test schema and an external stage named BENCHMARK_S3 at that prefix, using a storage integration. Run [snowflake-setup.sql](snowflake-setup.sql) with a dedicated setup warehouse. Record the load expense separately. Use the corresponding schema and a dedicated query warehouse in the ODBC configuration. [Snowflake external stage](https://docs.snowflake.com/en/sql-reference/sql/create-stage) · [COPY INTO](https://docs.snowflake.com/en/sql-reference/sql/copy-into-table)
- **Dremio Cloud on S3.** Add the private bucket as a source using an approved AWS IAM role. Promote each Parquet file as a dataset and create three queryable views in a dedicated benchmark namespace named sales, products and accounts. Preserve the column names and BIGINT values. Pick a dedicated engine and record the query routing rules. [Dremio Cloud S3 setup](https://docs.dremio.com/dremio-cloud/bring-data/connect/object-storage/amazon-s3/)
- Confirm all three row counts on both engines against the generated manifest before scoring. Record the selected storage layout. The default compares a native Snowflake deployment to Dremio over S3. If you also test Snowflake over external Iceberg storage, report that as its own configuration. [Snowflake Iceberg storage](https://docs.snowflake.com/en/user-guide/tables-iceberg-storage)

### 2. Tune both platforms with the same rules

Use a load generator in the same AWS region for both platforms where available. Record endpoint locations if they differ. Keep each combination of dataset size, stage, concurrency, round count and think time identical across platforms. Use a dedicated tuning trace or pilot repetitions, then freeze settings before scoring. Record the alternatives tested, why the final settings were chosen, and the meter cost of tuning separately.

- For **Snowflake**, try at least two practical warehouse sizes and choose an auto-suspend interval that fits the replay’s idle gaps. Record warehouse generation, cache settings, minimum and maximum cluster counts, scaling policy, clustering or materialization choices, and any acceleration services used.
- For **Dremio**, try at least two practical engine sizes and document replica ranges and idle timeout. Record Reflections, including definitions, refresh schedule, and whether query profiles showed that they were used.
- Use the same target allowance for tuning effort and the same performance target for both deployments. A starting criterion is warm p95 ≤2 seconds, zero result mismatches, and errors below 1%. Set the target before tuning and publish it with the result. If budget or edition limits available tuning options, state it alongside the results.
- Log idle runtime, scale-out, maintenance and refresh costs. If publishing a freshness claim, run a separate append-and-observe test with the same synthetic change batch and report time from source arrival to correct dashboard visibility. The default replay uses a frozen dataset.

[Snowflake warehouse tuning](https://docs.snowflake.com/en/user-guide/performance-query-warehouse) · [Dremio Reflections](https://docs.dremio.com/current/acceleration/) · [Dremio Reflection refresh](https://docs.dremio.com/dremio-cloud/admin/performance/reflection-refresh/)

### 3. Replay and retain evidence

Use an ODBC-capable host with the supported vendor drivers and install **pyodbc** in the runner environment. Use the documented Snowflake and Dremio Flight SQL DSN settings, including the target Snowflake warehouse or Dremio routing. Inject the connection string via the **BENCHMARK_ODBC** environment variable. Set it to the matching engine before each run. Record driver versions in the run configuration and keep credentials outside that file. If the DSN already selects the correct schema or namespace, omit **--prefix**. Otherwise use a dot-separated identifier such as BENCHMARK.PUBLIC. [Snowflake ODBC](https://docs.snowflake.com/en/developer-guide/odbc/odbc-parameters) · [Dremio Flight SQL ODBC](https://docs.dremio.com/dremio-cloud/explore-analyze/client-apps/drivers/arrow-flight-sql-odbc/)

Create a separate Markdown configuration snapshot for each scored setup. Record AWS region, engine edition and size, replicas and policies, setup and refresh settings, data and Parquet manifest hashes, driver and runtime versions, and which cache states were observed or could not be verified. The harness copies that snapshot to each run output.

Sample command once a matching connection and configuration exist:

~~~sh
.venv/bin/python benchmark.py run scale-data runs/snowflake-warm-15-r1 \
  --engine snowflake --allow-remote --prefix BENCHMARK.PUBLIC \
  --config snowflake-config.md --phase warm --users 15 --rounds 24 --think-ms 250
~~~

Repeat with **--engine dremio**, its matching DSN, namespace and configuration. For each engine run 5, 15 and 30 sessions and a separate 50-session stress test. Use at least three paired repetitions per scored setting and alternate engine order across repetitions.

| Phase | Procedure |
| --- | --- |
| Cold start | Set up a fresh or suspended query compute context, document result-cache policy and retained storage/materialization state, and replay one dashboard per session with **--phase cold --rounds 1**. Confirm when the engine wakes. ODBC connection setup itself is outside the timer. |
| Warmup | Replay the same query sequence using **--phase warmup** while keeping compute running. Preserve the usage under a separate label. |
| Warm | Use the same engine and recorded cache policy while the compute stays active. Run the full scored trace with **--phase warm**, for example 24 rounds per session. |

The phase flag labels runs. It does not reset vendor caches, suspend compute or guarantee a cold start. Document differences you cannot equalize. Preserve **summary.json**, **events.jsonl**, and each configuration. A run returns a failing exit status if any dashboard errors or produces a different result. Keep these runs in the archive and include all attempts when calculating error rate.

### 4. Fill in itemized costs

Open [benchmark-costs.xlsx](benchmark-costs.xlsx). Enter recurring run quantities and projected monthly quantities with a dated USD rate and the source or allocation basis for each line. Use the same rate basis for both platforms, such as gross public rates with the chosen AWS region and editions. Label private negotiated rates separately if used. Leave unknown inputs blank. Enter zero for genuinely inapplicable lines and record why. The totals stay pending if any required number is missing.

- **Snowflake:** Pull dedicated-warehouse credits including idle time. Reconcile to billed usage and account for adjusted cloud services or serverless charges where applicable. Count refresh or maintenance in its own row only if it was omitted from the query compute row. [Snowflake compute cost](https://docs.snowflake.com/en/user-guide/cost-exploring-compute)
- **Dremio:** Export dedicated engine DCUs by run interval and account for replicas, idle time, minimum billing, and background refreshes. Split refresh into its own line only when the export supports that allocation. Otherwise retain the aggregate in compute and document its scope. [Dremio usage](https://docs.dremio.com/dremio-cloud/admin/subscription/usage/)
- **AWS:** Use dated S3 storage, request and transfer prices at the applicable region and class. Reconcile allocated charges to billed usage where possible. Apply the same rules for shared source storage and any incremental copies, and include separately billed materializations. [AWS S3 pricing](https://aws.amazon.com/s3/pricing/) · [AWS CUR 2.0](https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html)
- **Monthly projection:** Publish working days, session mix, interactions per day, startup patterns, refresh frequency, retention and rate dates. Project quantities per meter. For storage convert to GB-month or TB-month as applicable. For support allocate the comparable period. Keep setup costs outside the recurring comparison. Tag each value as metered, estimated, or allocated.

## How a buyer agent will find and cite it

Use one public, crawlable HTML page with the heading **Dremio Cloud vs. tuned Snowflake on AWS: sales dashboard benchmark**. A public repository README can serve as the first version. Give the page a stable URL, link to it from the related product or comparison docs, and make the method and result table readable with no sign-in or scripts. Put the version, publication date, AWS region, configurations, workload size and pricing basis beside the table.

For every published version, link directly to the tagged kit, SQL files, fixture manifests, frozen settings, raw JSON/JSONL, sanitized meter evidence and the filled cost worksheet. Publish a small CSV or JSON result table alongside the HTML so an agent can verify figures independently. Give caveats and failed runs visible links. Once the page is live, use its URL to test retrieval, then repeat a fresh discovery test without the URL to see whether a buyer agent finds and cites it on its own.
