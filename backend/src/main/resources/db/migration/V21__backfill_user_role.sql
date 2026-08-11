insert ignore into user_roles(user_id, role_id)
select u.id, r.id
from users u
join roles r on r.code = 'USER';
