alter table trade_imports add column task_id varchar(64), add key idx_import_task (task_id);
alter table holding_snapshots add column task_id varchar(64), add key idx_holding_task (task_id);
