alter table trade_imports add column batch_hash char(64);
update trade_imports set batch_hash = sha2(concat('legacy-', id), 256) where batch_hash is null;
alter table trade_imports modify batch_hash char(64) not null;
alter table trade_imports add unique key uk_import_user_batch (user_id, batch_hash);

