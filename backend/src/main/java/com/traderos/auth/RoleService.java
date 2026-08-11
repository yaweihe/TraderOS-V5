package com.traderos.auth;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;

import java.util.LinkedHashSet;
import java.util.Set;

@Service
/** 从数据库读取当前角色，供登录与刷新时生成短期权限快照。 */
public class RoleService {
    private final JdbcClient jdbc;

    public RoleService(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    public Set<String> rolesForUser(long userId) {
        return new LinkedHashSet<>(jdbc.sql("""
                        select r.code
                        from roles r join user_roles ur on ur.role_id = r.id
                        where ur.user_id = :userId
                        order by r.code
                        """)
                .param("userId", userId)
                .query(String.class)
                .list());
    }
}
