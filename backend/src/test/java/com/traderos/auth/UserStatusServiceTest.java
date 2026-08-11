package com.traderos.auth;

import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;

import static org.assertj.core.api.Assertions.assertThat;

class UserStatusServiceTest {
    @Test
    void onlyActiveExistingUserIsAccepted() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:user-status-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("create table users (id bigint primary key, status varchar(16) not null)").update();
        jdbc.sql("insert into users(id, status) values (1, 'ACTIVE'), (2, 'DISABLED')").update();
        UserStatusService service = new UserStatusService(jdbc);

        assertThat(service.isActive(1)).isTrue();
        assertThat(service.isActive(2)).isFalse();
        assertThat(service.isActive(3)).isFalse();
    }
}
