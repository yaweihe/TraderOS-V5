package com.traderos.auth;

import org.junit.jupiter.api.Test;

import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;

class JwtServiceTest {
    @Test
    void issuedTokenRestoresUserIdentity() {
        var service = new JwtService("test-secret-with-at-least-thirty-two-characters", 60);

        var principal = service.parse(service.issue(42L, "tester", Set.of("USER")));

        assertThat(principal.id()).isEqualTo(42L);
        assertThat(principal.username()).isEqualTo("tester");
        assertThat(principal.roles()).containsExactly("USER");
    }
}
