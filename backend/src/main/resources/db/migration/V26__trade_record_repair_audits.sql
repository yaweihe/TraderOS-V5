create table trade_record_repair_audits (
  id bigint primary key auto_increment,
  user_id bigint not null,
  canonical_record_id bigint not null,
  removed_record_id bigint not null,
  snapshot_json json not null,
  created_at datetime not null default current_timestamp,
  key idx_record_repair_user_created (user_id, created_at),
  constraint fk_record_repair_user foreign key (user_id) references users(id)
);
