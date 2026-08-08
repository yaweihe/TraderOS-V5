create table analysis_results (
  id bigint primary key auto_increment,
  user_id bigint not null,
  stock_id bigint not null,
  strategy_key varchar(128) not null,
  strategy_version int not null,
  decimal_score decimal(8,2),
  rating varchar(8),
  data_quality decimal(6,4) not null,
  status varchar(32) not null,
  result_json json not null,
  created_at datetime not null default current_timestamp,
  key idx_analysis_user_created (user_id, created_at),
  constraint fk_analysis_user foreign key (user_id) references users(id),
  constraint fk_analysis_stock foreign key (stock_id) references stocks(id)
);

create table trade_plans (
  id bigint primary key auto_increment,
  user_id bigint not null,
  stock_id bigint not null,
  analysis_result_id bigint,
  trade_type varchar(32) not null,
  thesis varchar(1000) not null,
  target_price decimal(18,4),
  stop_price decimal(18,4) not null,
  planned_position_pct decimal(6,2) not null,
  status varchar(16) not null default 'DRAFT',
  created_at datetime not null default current_timestamp,
  updated_at datetime not null default current_timestamp on update current_timestamp,
  key idx_plan_user_status (user_id, status),
  constraint fk_plan_user foreign key (user_id) references users(id),
  constraint fk_plan_stock foreign key (stock_id) references stocks(id),
  constraint fk_plan_analysis foreign key (analysis_result_id) references analysis_results(id)
);

create table trade_records (
  id bigint primary key auto_increment,
  user_id bigint not null,
  stock_id bigint not null,
  trade_plan_id bigint,
  side varchar(8) not null,
  price decimal(18,4) not null,
  quantity decimal(18,4) not null,
  fee decimal(18,4) not null default 0,
  traded_at datetime not null,
  note varchar(1000),
  created_at datetime not null default current_timestamp,
  key idx_record_user_time (user_id, traded_at),
  constraint fk_record_user foreign key (user_id) references users(id),
  constraint fk_record_stock foreign key (stock_id) references stocks(id),
  constraint fk_record_plan foreign key (trade_plan_id) references trade_plans(id)
);

create table trade_attachments (
  id bigint primary key auto_increment,
  user_id bigint not null,
  trade_record_id bigint not null,
  object_key varchar(512) not null,
  original_name varchar(255) not null,
  content_type varchar(128) not null,
  size_bytes bigint not null,
  created_at datetime not null default current_timestamp,
  constraint fk_attachment_user foreign key (user_id) references users(id),
  constraint fk_attachment_record foreign key (trade_record_id) references trade_records(id)
);

