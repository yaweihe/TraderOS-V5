package com.traderos.auth;

import org.junit.jupiter.api.Test;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

import static org.assertj.core.api.Assertions.assertThat;

class DevelopmentSeedPasswordTest {
    @Test
    void documentedPasswordMatchesMigrationHash() {
        var hash = "$2a$10$cvgj73zjjNpYfaPPYriIreih501YLFNMyG5pesPL9Mp2snx/BQcaC";

        assertThat(new BCryptPasswordEncoder().matches("password", hash)).isTrue();
    }
}
