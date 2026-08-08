create table daily_reviews (
  id bigint primary key auto_increment,
  user_id bigint not null,
  review_date date not null,
  model varchar(128) not null,
  prompt_version varchar(64) not null,
  input_hash char(64) not null,
  input_json json not null,
  result_json json not null,
  created_at datetime not null default current_timestamp,
  updated_at datetime not null default current_timestamp on update current_timestamp,
  unique key uk_daily_review_user_date (user_id, review_date),
  key idx_daily_review_user_updated (user_id, updated_at),
  constraint fk_daily_review_user foreign key (user_id) references users(id)
);
