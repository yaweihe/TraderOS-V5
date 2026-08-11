alter table trade_plans add column idempotency_key varchar(64), add column request_hash char(64);
alter table trade_plans add unique key uk_plan_user_idempotency (user_id, idempotency_key);

alter table trade_records add column idempotency_key varchar(64), add column request_hash char(64);
alter table trade_records add unique key uk_record_user_idempotency (user_id, idempotency_key);
