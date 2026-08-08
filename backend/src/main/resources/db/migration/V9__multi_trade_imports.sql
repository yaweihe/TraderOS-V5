create table trade_import_records (
  import_id bigint not null,
  trade_record_id bigint not null,
  ordinal_index int not null,
  primary key (import_id, ordinal_index),
  unique key uk_import_record (trade_record_id),
  constraint fk_import_records_import foreign key (import_id) references trade_imports(id),
  constraint fk_import_records_record foreign key (trade_record_id) references trade_records(id)
);

insert ignore into trade_import_records(import_id,trade_record_id,ordinal_index)
select id,trade_record_id,0 from trade_imports where trade_record_id is not null;

insert ignore into stocks(market,symbol,name) values ('CN','000657','中钨高新');
