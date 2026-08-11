create table roles (
  id bigint primary key auto_increment,
  code varchar(32) not null unique,
  name varchar(64) not null
);

create table user_roles (
  user_id bigint not null,
  role_id bigint not null,
  created_at datetime not null default current_timestamp,
  primary key (user_id, role_id),
  constraint fk_user_role_user foreign key (user_id) references users(id),
  constraint fk_user_role_role foreign key (role_id) references roles(id)
);

insert into roles(code, name) values ('ADMIN', '管理员'), ('USER', '普通用户');

insert into user_roles(user_id, role_id)
select u.id, r.id from users u join roles r on r.code in ('ADMIN', 'USER') where u.username = 'admin';
