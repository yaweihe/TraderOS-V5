package com.traderos.trade;

import com.traderos.auth.UserPrincipal;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class TradeControllerTest {
    @Test
    void recordCreationIsIdempotentPerUserAndRejectsChangedPayload() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:trade_idempotency-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("create table stocks(id bigint primary key,status varchar(16))").update();
        jdbc.sql("""
                create table trade_plans(
                  id bigint auto_increment primary key,user_id bigint,stock_id bigint,analysis_result_id bigint,
                  trade_type varchar(32),thesis varchar(1000),target_price decimal(18,4),stop_price decimal(18,4),
                  planned_position_pct decimal(6,2),status varchar(16),idempotency_key varchar(64),request_hash char(64),
                  unique(user_id,idempotency_key)
                )
                """).update();
        jdbc.sql("""
                create table trade_records(
                  id bigint auto_increment primary key,user_id bigint,stock_id bigint,trade_plan_id bigint,
                  side varchar(8),price decimal(18,4),quantity decimal(18,4),fee decimal(18,4),traded_at timestamp,
                  note varchar(1000),idempotency_key varchar(64),request_hash char(64),
                  unique(user_id,idempotency_key)
                )
                """).update();
        jdbc.sql("insert into stocks values(1,'ACTIVE')").update();
        TradeController controller = new TradeController(jdbc);
        UserPrincipal user = new UserPrincipal(1, "owner", Set.of("USER"));
        LocalDateTime tradedAt = LocalDateTime.of(2026, 8, 11, 10, 30);
        TradeController.RecordRequest request = new TradeController.RecordRequest(
                1, null, "BUY", new BigDecimal("10.20"), new BigDecimal("100"),
                new BigDecimal("5"), tradedAt, "manual");

        long firstId = controller.createRecord(user, "record-test-key", request).data().get("id");
        long retriedId = controller.createRecord(user, "record-test-key", request).data().get("id");

        assertThat(retriedId).isEqualTo(firstId);
        assertThat(jdbc.sql("select count(*) from trade_records").query(Integer.class).single()).isEqualTo(1);
        TradeController.RecordRequest changed = new TradeController.RecordRequest(
                1, null, "BUY", new BigDecimal("10.30"), new BigDecimal("100"),
                new BigDecimal("5"), tradedAt, "manual");
        assertThatThrownBy(() -> controller.createRecord(user, "record-test-key", changed))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("409");

        TradeController.PlanRequest plan = new TradeController.PlanRequest(
                1, null, "SWING", "等待回踩确认", null, new BigDecimal("9.50"), new BigDecimal("10"));
        long planId = controller.createPlan(user, "plan-test-key", plan).data().get("id");
        long retriedPlanId = controller.createPlan(user, "plan-test-key", plan).data().get("id");
        assertThat(retriedPlanId).isEqualTo(planId);
        assertThat(jdbc.sql("select count(*) from trade_plans").query(Integer.class).single()).isEqualTo(1);
    }
}
