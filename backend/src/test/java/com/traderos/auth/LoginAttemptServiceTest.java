package com.traderos.auth;

import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.web.server.ResponseStatusException;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class LoginAttemptServiceTest {
    private JdbcClient jdbc;
    private LoginAttemptService service;

    @BeforeEach
    void setUp() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:login-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table users (
                  id bigint primary key auto_increment,
                  username varchar(64) not null,
                  password_hash varchar(100) not null,
                  status varchar(16) not null
                )
                """).update();
        jdbc.sql("""
                create table login_attempt_throttles (
                  identifier_hash char(64) primary key,
                  failed_attempts int not null,
                  locked_until timestamp null,
                  updated_at timestamp not null default current_timestamp
                )
                """).update();
        jdbc.sql("""
                insert into users(id, username, password_hash, status)
                values (1, 'tester', '$2a$10$cvgj73zjjNpYfaPPYriIreih501YLFNMyG5pesPL9Mp2snx/BQcaC', 'ACTIVE')
                """).update();
        service = new LoginAttemptService(jdbc, new BCryptPasswordEncoder(), 5, 900);
    }

    @Test
    void fifthFailureLocksKnownAccount() {
        for (int attempt = 1; attempt < 5; attempt++) {
            assertThatThrownBy(() -> service.authenticate("tester", "wrong"))
                    .isInstanceOf(ResponseStatusException.class)
                    .hasMessageContaining("401");
        }

        assertThatThrownBy(() -> service.authenticate("tester", "wrong"))
                .isInstanceOf(ResponseStatusException.class)
                .hasMessageContaining("429");
        assertThatThrownBy(() -> service.authenticate("tester", "password"))
                .isInstanceOf(ResponseStatusException.class)
                .hasMessageContaining("429");
    }

    @Test
    void successfulLoginClearsPreviousFailures() {
        assertThatThrownBy(() -> service.authenticate("tester", "wrong"));
        assertThatThrownBy(() -> service.authenticate("tester", "wrong"));

        var user = service.authenticate("tester", "password");

        assertThat(user.id()).isEqualTo(1);
        Integer throttleCount = jdbc.sql("select count(*) from login_attempt_throttles")
                .query(Integer.class).single();
        assertThat(throttleCount).isZero();
    }

    @Test
    void unknownUsernameIsStoredOnlyAsHash() {
        assertThatThrownBy(() -> service.authenticate("missing-user", "wrong"));

        String storedIdentifier = jdbc.sql("select identifier_hash from login_attempt_throttles")
                .query(String.class).single();
        assertThat(storedIdentifier).hasSize(64).doesNotContain("missing-user");
    }
}
