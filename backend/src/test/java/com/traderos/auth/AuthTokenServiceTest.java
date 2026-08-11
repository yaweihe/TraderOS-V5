package com.traderos.auth;

import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.server.ResponseStatusException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class AuthTokenServiceTest {
    private JdbcClient jdbc;
    private AuthTokenService service;

    @BeforeEach
    void setUp() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:auth-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table users (
                  id bigint primary key auto_increment,
                  username varchar(64) not null,
                  status varchar(16) not null
                )
                """).update();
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
        jdbc.sql("create table roles (id bigint primary key auto_increment, code varchar(32) not null unique)").update();
        jdbc.sql("create table user_roles (user_id bigint not null, role_id bigint not null, primary key (user_id, role_id))").update();
        jdbc.sql("insert into users(id, username, status) values (1, 'tester', 'ACTIVE')").update();
        jdbc.sql("insert into roles(id, code) values (1, 'USER'), (2, 'ADMIN')").update();
        jdbc.sql("insert into user_roles(user_id, role_id) values (1, 1)").update();
        service = new AuthTokenService(
                jdbc,
                new JwtService("test-secret-with-at-least-thirty-two-characters", 60),
                new RoleService(jdbc),
                3600
        );
    }

    @Test
    void refreshTokenIsStoredAsHashAndRotatedOnlyOnce() {
        var issued = service.issue(1, "tester");

        String storedHash = jdbc.sql("select token_hash from refresh_tokens where user_id = 1")
                .query(String.class).single();
        assertThat(storedHash).isEqualTo(AuthTokenService.hash(issued.refreshToken()));
        assertThat(storedHash).doesNotContain(issued.refreshToken());
        assertThat(issued.roles()).containsExactly("USER");

        jdbc.sql("insert into user_roles(user_id, role_id) values (1, 2)").update();
        var rotated = service.rotate(issued.refreshToken());
        assertThat(rotated.refreshToken()).isNotEqualTo(issued.refreshToken());
        assertThat(rotated.roles()).containsExactly("ADMIN", "USER");
        assertThatThrownBy(() -> service.rotate(issued.refreshToken()))
                .isInstanceOf(ResponseStatusException.class)
                .hasMessageContaining("401");
    }

    @Test
    void revokedRefreshTokenCannotBeUsed() {
        var issued = service.issue(1, "tester");

        service.revoke(issued.refreshToken());

        assertThatThrownBy(() -> service.rotate(issued.refreshToken()))
                .isInstanceOf(ResponseStatusException.class)
                .hasMessageContaining("401");
    }
}
