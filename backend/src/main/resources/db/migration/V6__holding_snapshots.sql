create table holding_snapshots (
  id bigint primary key auto_increment,
  user_id bigint not null,
  source varchar(32) not null,
  file_hash char(64) not null,
  captured_at datetime not null default current_timestamp,
  created_at datetime not null default current_timestamp,
  unique key uk_holding_snapshot_user_file (user_id, file_hash),
  key idx_holding_snapshot_user_time (user_id, captured_at),
  constraint fk_holding_snapshot_user foreign key (user_id) references users(id)
);

create table holding_snapshot_items (
  id bigint primary key auto_increment,
  snapshot_id bigint not null,
  symbol varchar(16) not null,
  name varchar(100) not null,
  quantity decimal(18,4) not null,
  available_quantity decimal(18,4),
  frozen_quantity decimal(18,4),
  cost_price decimal(18,4) not null,
  current_price decimal(18,4) not null,
  market_value decimal(18,4) not null,
  profit_loss decimal(18,4),
  profit_loss_pct decimal(12,4),
  position_pct decimal(12,4),
  key idx_holding_item_snapshot (snapshot_id),
  constraint fk_holding_item_snapshot foreign key (snapshot_id) references holding_snapshots(id)
);
