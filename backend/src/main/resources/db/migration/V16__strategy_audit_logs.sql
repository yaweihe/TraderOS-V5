create table strategy_audit_logs (
  id bigint primary key auto_increment,
  user_id bigint not null,
  strategy_config_id bigint not null,
  action varchar(32) not null,
  details_json json not null,
  created_at datetime not null default current_timestamp,
  key idx_strategy_audit_user_time (user_id, created_at),
  constraint fk_strategy_audit_user foreign key (user_id) references users(id),
  constraint fk_strategy_audit_config foreign key (strategy_config_id) references strategy_configs(id)
);
