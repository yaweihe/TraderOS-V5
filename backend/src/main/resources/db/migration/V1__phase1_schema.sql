create table users (
  id bigint primary key auto_increment,
  username varchar(64) not null unique,
  password_hash varchar(100) not null,
  status varchar(16) not null default 'ACTIVE',
  created_at datetime not null default current_timestamp,
  updated_at datetime not null default current_timestamp on update current_timestamp
);

create table stocks (
  id bigint primary key auto_increment,
  market varchar(16) not null,
  symbol varchar(32) not null,
  name varchar(128) not null,
  status varchar(16) not null default 'ACTIVE',
  created_at datetime not null default current_timestamp,
  unique key uk_stock_market_symbol (market, symbol)
);

create table watchlist_items (
  id bigint primary key auto_increment,
  user_id bigint not null,
  stock_id bigint not null,
  created_at datetime not null default current_timestamp,
  unique key uk_watchlist_user_stock (user_id, stock_id),
  constraint fk_watchlist_user foreign key (user_id) references users(id),
  constraint fk_watchlist_stock foreign key (stock_id) references stocks(id)
);

insert into users(username, password_hash) values
  ('admin', '$2a$10$cvgj73zjjNpYfaPPYriIreih501YLFNMyG5pesPL9Mp2snx/BQcaC');
insert into stocks(market, symbol, name) values
  ('CN', '000001', '平安银行'),
  ('CN', '000002', '万科A'),
  ('CN', '600000', '浦发银行'),
  ('CN', '600519', '贵州茅台');
insert into watchlist_items(user_id, stock_id) values (1, 1), (1, 2), (1, 4);
