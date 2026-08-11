create table login_attempt_throttles (
  identifier_hash char(64) primary key,
  failed_attempts int not null,
  locked_until datetime null,
  updated_at datetime not null default current_timestamp on update current_timestamp
);
