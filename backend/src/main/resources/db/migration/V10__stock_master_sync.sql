alter table stocks add column exchange varchar(8);
alter table stocks add column data_source varchar(32) not null default 'FIXTURE';
alter table stocks add column source_updated_at datetime;

create table stock_sync_runs (
  id bigint primary key auto_increment,
  source varchar(32) not null,
  status varchar(16) not null,
  fetched_count int not null default 0,
  upserted_count int not null default 0,
  error_message varchar(500),
  started_at datetime not null,
  finished_at datetime not null,
  key idx_stock_sync_finished (finished_at)
);
