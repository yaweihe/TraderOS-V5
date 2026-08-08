create table strategy_configs (
  id bigint primary key auto_increment,
  owner_user_id bigint not null,
  strategy_key varchar(128) not null,
  name varchar(128) not null,
  status varchar(16) not null default 'DRAFT',
  draft_json json not null,
  created_at datetime not null default current_timestamp,
  updated_at datetime not null default current_timestamp on update current_timestamp,
  unique key uk_strategy_owner_key (owner_user_id, strategy_key),
  constraint fk_strategy_config_user foreign key (owner_user_id) references users(id)
);

create table strategy_versions (
  id bigint primary key auto_increment,
  strategy_config_id bigint not null,
  version_no int not null,
  config_json json not null,
  config_hash char(64) not null,
  status varchar(16) not null default 'PUBLISHED',
  published_at datetime not null default current_timestamp,
  unique key uk_strategy_version (strategy_config_id, version_no),
  constraint fk_strategy_version_config foreign key (strategy_config_id) references strategy_configs(id)
);
