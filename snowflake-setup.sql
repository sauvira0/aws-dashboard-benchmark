-- Run in an isolated benchmark schema with the dedicated setup warehouse.
-- BENCHMARK_S3 is a preconfigured external stage rooted at the fixture prefix.
CREATE TABLE accounts (
  account_id BIGINT NOT NULL,
  region_id BIGINT NOT NULL,
  segment_id BIGINT NOT NULL
);
CREATE TABLE products (
  product_id BIGINT NOT NULL,
  category_id BIGINT NOT NULL
);
CREATE TABLE sales (
  line_id BIGINT NOT NULL,
  sale_day BIGINT NOT NULL,
  account_id BIGINT NOT NULL,
  product_id BIGINT NOT NULL,
  stage_id BIGINT NOT NULL,
  net_cents BIGINT NOT NULL
);

COPY INTO accounts FROM @BENCHMARK_S3 FILES = ('accounts.parquet')
  FILE_FORMAT = (TYPE = PARQUET) MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE
  ON_ERROR = ABORT_STATEMENT;
COPY INTO products FROM @BENCHMARK_S3 FILES = ('products.parquet')
  FILE_FORMAT = (TYPE = PARQUET) MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE
  ON_ERROR = ABORT_STATEMENT;
COPY INTO sales FROM @BENCHMARK_S3 FILES = ('sales.parquet')
  FILE_FORMAT = (TYPE = PARQUET) MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE
  ON_ERROR = ABORT_STATEMENT;
