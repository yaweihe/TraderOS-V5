insert ignore into stocks(market, symbol, name) values ('CN', '688008', '澜起科技');

create table trade_imports (
  id bigint primary key auto_increment,
  user_id bigint not null,
  trade_record_id bigint,
  status varchar(32) not null,
  confidence decimal(6,4) not null,
  fields_json json not null,
  warnings_json json not null,
  file_hashes_json json not null,
  created_at datetime not null default current_timestamp,
  confirmed_at datetime,
  key idx_import_user_created (user_id, created_at),
  constraint fk_import_user foreign key (user_id) references users(id),
  constraint fk_import_record foreign key (trade_record_id) references trade_records(id)
);
