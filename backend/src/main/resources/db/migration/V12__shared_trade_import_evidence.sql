create index idx_import_trade_record on trade_import_records(trade_record_id);
alter table trade_import_records drop index uk_import_record;
