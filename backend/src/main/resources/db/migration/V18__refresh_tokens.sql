create table refresh_tokens (
  id bigint primary key auto_increment,
  user_id bigint not null,
  token_hash char(64) not null unique,
  expires_at datetime not null,
  revoked_at datetime null,
  created_at datetime not null default current_timestamp,
  constraint fk_refresh_token_user foreign key (user_id) references users(id),
  index idx_refresh_token_user_active (user_id, revoked_at, expires_at)
);
