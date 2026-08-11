package com.traderos.auth;

import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.web.server.ResponseStatusException;

import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class UserManagementServiceTest {
    private JdbcClient jdbc;
    private UserManagementService service;

    @BeforeEach
    void setUp() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:users-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table users (
                  id bigint primary key auto_increment,
                  username varchar(64) not null unique,
                  password_hash varchar(100) not null,
                  status varchar(16) not null default 'ACTIVE',
                  created_at timestamp not null default current_timestamp
                )
                """).update();
        jdbc.sql("create table roles (id bigint primary key auto_increment, code varchar(32) not null unique)").update();
        jdbc.sql("create table user_roles (user_id bigint not null, role_id bigint not null, primary key(user_id, role_id))").update();
        jdbc.sql("""
                create table refresh_tokens (
                  id bigint primary key auto_increment,
                  user_id bigint not null,
                  token_hash char(64) not null unique,
                  expires_at timestamp not null,
                  revoked_at timestamp null,
                  created_at timestamp not null default current_timestamp
                )
                """).update();
        jdbc.sql("insert into roles(id, code) values (1, 'USER'), (2, 'ADMIN')").update();
        jdbc.sql("insert into users(id, username, password_hash) values (1, 'admin', 'hash')").update();
        jdbc.sql("insert into user_roles(user_id, role_id) values (1, 1), (1, 2)").update();
        service = new UserManagementService(jdbc, new BCryptPasswordEncoder(), new RoleService(jdbc));
    }

    @Test
    void createsUserWithRequestedRolesAndHashedPassword() {
        var created = service.create(1, "trader_one", "password123", true);

        assertThat(created.roles()).containsExactly("ADMIN", "USER");
        String passwordHash = jdbc.sql("select password_hash from users where id=:id")
                .param("id", created.id()).query(String.class).single();
        assertThat(passwordHash).isNotEqualTo("password123");
        assertThat(new BCryptPasswordEncoder().matches("password123", passwordHash)).isTrue();
    }

    @Test
    void protectsCurrentAdministratorFromSelfDemotionOrDisablement() {
        assertThatThrownBy(() -> service.updateRoles(1, 1, Set.of("USER")))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("400");
        assertThatThrownBy(() -> service.updateStatus(1, 1, "DISABLED"))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("400");
    }

    @Test
    void passwordResetRevokesExistingRefreshTokens() {
        var created = service.create(1, "trader_two", "password123", false);
        jdbc.sql("insert into refresh_tokens(user_id, token_hash, expires_at) values (:userId, 'token', current_timestamp)")
                .param("userId", created.id()).update();

        service.resetPassword(created.id(), "newPassword123");

        assertThat(jdbc.sql("select revoked_at from refresh_tokens where user_id=:userId")
                .param("userId", created.id()).query(java.time.LocalDateTime.class).single()).isNotNull();
    }
}
