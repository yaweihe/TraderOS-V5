package com.traderos.auth;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;

@Service
/** 校验令牌对应账号仍处于启用状态，使管理员停用操作立即影响已有访问令牌。 */
public class UserStatusService {
    private final JdbcClient jdbc;

    public UserStatusService(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public boolean isActive(long userId) {
        return jdbc.sql("select count(*) from users where id=:userId and status='ACTIVE'")
                .param("userId", userId).query(Integer.class).single() == 1;
    }
}
