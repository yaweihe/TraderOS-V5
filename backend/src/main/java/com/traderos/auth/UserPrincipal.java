package com.traderos.auth;

import java.util.Set;

public record UserPrincipal(long id, String username, Set<String> roles) {
    public UserPrincipal {
        roles = Set.copyOf(roles);
    }
}
