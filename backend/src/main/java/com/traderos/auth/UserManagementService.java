package com.traderos.auth;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

@Service
/** 管理用户生命周期；密码始终哈希保存，并保护当前管理员不被自行降权或停用。 */
public class UserManagementService {
    private static final Set<String> ALLOWED_ROLES = Set.of("ADMIN", "USER");
    private final JdbcClient jdbc;
    private final PasswordEncoder passwordEncoder;
    private final RoleService roleService;

    public UserManagementService(JdbcClient jdbc, PasswordEncoder passwordEncoder, RoleService roleService) {
        this.jdbc = jdbc;
        this.passwordEncoder = passwordEncoder;
        this.roleService = roleService;
    }

    public List<ManagedUser> list(long currentUserId) {
        return jdbc.sql("select id, username, status, created_at from users order by id")
                .query(UserRow.class).list().stream()
                .map(user -> new ManagedUser(user.id(), user.username(), user.status(),
                        roleService.rolesForUser(user.id()), user.createdAt(), user.id() == currentUserId))
                .toList();
    }

    @Transactional
    public ManagedUser create(long currentUserId, String username, String password, boolean admin) {
        try {
            jdbc.sql("insert into users(username, password_hash) values (:username, :passwordHash)")
                    .param("username", username.trim())
                    .param("passwordHash", passwordEncoder.encode(password))
                    .update();
        } catch (DuplicateKeyException exception) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "用户名已存在");
        }
        long userId = jdbc.sql("select id from users where username=:username")
                .param("username", username.trim()).query(Long.class).single();
        replaceRoles(userId, admin ? Set.of("USER", "ADMIN") : Set.of("USER"));
        return list(currentUserId).stream().filter(user -> user.id() == userId).findFirst().orElseThrow();
    }

    @Transactional
    public void updateStatus(long currentUserId, long userId, String status) {
        requireUser(userId);
        if (!Set.of("ACTIVE", "DISABLED").contains(status)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "无效账号状态");
        }
        if (currentUserId == userId && "DISABLED".equals(status)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "不能停用当前登录账号");
        }
        jdbc.sql("update users set status=:status where id=:userId")
                .param("status", status).param("userId", userId).update();
        if ("DISABLED".equals(status)) revokeRefreshTokens(userId);
    }

    @Transactional
    public void updateRoles(long currentUserId, long userId, Set<String> requestedRoles) {
        requireUser(userId);
        Set<String> roles = new LinkedHashSet<>(requestedRoles);
        if (!ALLOWED_ROLES.containsAll(roles)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "包含未知角色");
        }
        roles.add("USER");
        if (currentUserId == userId && !roles.contains("ADMIN")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "不能移除当前账号的管理员角色");
        }
        replaceRoles(userId, roles);
        revokeRefreshTokens(userId);
    }

    @Transactional
    public void resetPassword(long userId, String password) {
        requireUser(userId);
        jdbc.sql("update users set password_hash=:passwordHash where id=:userId")
                .param("passwordHash", passwordEncoder.encode(password)).param("userId", userId).update();
        revokeRefreshTokens(userId);
    }

    private void replaceRoles(long userId, Set<String> roles) {
        jdbc.sql("delete from user_roles where user_id=:userId").param("userId", userId).update();
        roles.forEach(role -> jdbc.sql("""
                        insert into user_roles(user_id, role_id)
                        select :userId, id from roles where code=:role
                        """).param("userId", userId).param("role", role).update());
    }

    private void requireUser(long userId) {
        if (jdbc.sql("select count(*) from users where id=:userId").param("userId", userId)
                .query(Integer.class).single() == 0) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "用户不存在");
        }
    }

    private void revokeRefreshTokens(long userId) {
        jdbc.sql("update refresh_tokens set revoked_at=current_timestamp where user_id=:userId and revoked_at is null")
                .param("userId", userId).update();
    }

    private record UserRow(long id, String username, String status, java.time.LocalDateTime createdAt) {}
    public record ManagedUser(long id, String username, String status, Set<String> roles,
                              java.time.LocalDateTime createdAt, boolean currentUser) {}
}
