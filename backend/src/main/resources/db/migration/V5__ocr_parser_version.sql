alter table trade_imports add column parser_version int not null default 1;

insert ignore into stocks(market, symbol, name) values ('CN', '002281', '光迅科技');
