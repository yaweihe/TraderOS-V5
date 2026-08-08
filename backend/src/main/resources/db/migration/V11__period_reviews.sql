create table period_reviews (
  id bigint primary key auto_increment,
  user_id bigint not null,
  review_type varchar(16) not null,
  period_start date not null,
  period_end date not null,
  model varchar(128) not null,
  prompt_version varchar(64) not null,
  input_hash char(64) not null,
  input_json json not null,
  result_json json not null,
  created_at datetime not null default current_timestamp,
  updated_at datetime not null default current_timestamp on update current_timestamp,
  unique key uk_period_review_user_type_start (user_id, review_type, period_start),
  key idx_period_review_user_updated (user_id, updated_at),
  constraint fk_period_review_user foreign key (user_id) references users(id)
);
