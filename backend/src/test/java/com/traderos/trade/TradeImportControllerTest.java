package com.traderos.trade;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.traderos.auth.UserPrincipal;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class TradeImportControllerTest {
    private final ObjectMapper mapper = new ObjectMapper().findAndRegisterModules()
            .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);

    @Test
    void recognizedTradesKeepReferencesToResponseTree() throws Exception {
        JsonNode recognized = mapper.readTree("""
                {"trades":[{"symbol":"688825","name":"长盘科技"}]}
                """);

        List<JsonNode> trades = TradeImportController.recognizedTrades(recognized);
        ((ObjectNode) trades.get(0)).put("name", "长鑫科技");

        assertThat(recognized.path("trades").get(0).path("name").asText()).isEqualTo("长鑫科技");
    }

    @Test
    void detailReturnsAllDraftTradesForOwnerOnly() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:trade_import_detail-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table trade_imports(
                  id bigint primary key,user_id bigint,status varchar(32),confidence decimal(6,4),
                  fields_json varchar(2000),trades_json varchar(4000),warnings_json varchar(2000),
                  parser_version int,task_id varchar(64),created_at timestamp,confirmed_at timestamp
                )
                """).update();
        jdbc.sql("create table trade_import_records(import_id bigint,trade_record_id bigint,ordinal_index int)").update();
        jdbc.sql("""
                insert into trade_imports values(
                  7,1,'NEEDS_CONFIRMATION',0.88,'{}',
                  '[{"symbol":"688825","name":"长鑫科技"},{"symbol":"688825","name":"长鑫科技"}]',
                  '["待确认"]',7,'task-import-test',current_timestamp,null)
                """).update();
        jdbc.sql("insert into trade_import_records values(7,101,0),(7,102,1)").update();
        TradeImportController controller = new TradeImportController(RestClient.create(), jdbc, mapper);

        TradeImportController.ImportDetail detail = controller
                .detail(new UserPrincipal(1, "owner", Set.of("USER")), 7).data();

        assertThat(detail.trades()).hasSize(2);
        assertThat(detail.taskId()).isEqualTo("task-import-test");
        assertThat(detail.tradeRecordIds()).containsExactly(101L, 102L);
        assertThat(controller.history(new UserPrincipal(1, "owner", Set.of("USER"))).data())
                .singleElement().satisfies(summary -> assertThat(summary.tradeCount()).isEqualTo(2));
        assertThat(controller.history(new UserPrincipal(2, "other", Set.of("USER"))).data()).isEmpty();
        assertThatThrownBy(() -> controller.detail(new UserPrincipal(2, "other", Set.of("USER")), 7))
                .isInstanceOf(ResponseStatusException.class)
                .hasMessageContaining("404");
    }

    @Test
    void confirmedLegacyImportRebuildsCompleteTradesFromLinkedRecords() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:legacy_import_detail-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table trade_imports(
                  id bigint primary key,user_id bigint,status varchar(32),confidence decimal(6,4),
                  fields_json varchar(2000),trades_json varchar(4000),warnings_json varchar(2000),
                  parser_version int,task_id varchar(64),created_at timestamp,confirmed_at timestamp
                )
                """).update();
        jdbc.sql("create table stocks(id bigint primary key,symbol varchar(16),name varchar(64))").update();
        jdbc.sql("""
                create table trade_records(
                  id bigint primary key,user_id bigint,stock_id bigint,side varchar(8),price decimal(18,4),
                  quantity decimal(18,4),fee decimal(18,4),traded_at timestamp
                )
                """).update();
        jdbc.sql("create table trade_import_records(import_id bigint,trade_record_id bigint,ordinal_index int)").update();
        jdbc.sql("insert into stocks values(1,'688825','长鑫科技')").update();
        jdbc.sql("insert into trade_imports values(8,1,'CONFIRMED',0.9,'{}','[{}]','[]',6,'task-legacy-test',current_timestamp,current_timestamp)").update();
        jdbc.sql("""
                insert into trade_records values
                  (201,1,1,'BUY',51.10,200,5.10,current_timestamp),
                  (202,1,1,'SELL',52.22,200,10.32,current_timestamp)
                """).update();
        jdbc.sql("insert into trade_import_records values(8,201,0),(8,202,1)").update();
        TradeImportController controller = new TradeImportController(RestClient.create(), jdbc, mapper);

        TradeImportController.ImportDetail detail = controller
                .detail(new UserPrincipal(1, "owner", Set.of("USER")), 8).data();

        assertThat(detail.trades()).hasSize(2);
        assertThat(detail.trades().get(0).path("name").asText()).isEqualTo("长鑫科技");
        assertThat(detail.trades().get(1).path("side").asText()).isEqualTo("SELL");
    }

    @Test
    void confirmationReusesOnlyExistingRowsAndCreatesMissingRows() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:partial_duplicate_confirm-" + System.nanoTime()
                + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("""
                create table stocks(
                  id bigint primary key,symbol varchar(16),name varchar(64),status varchar(16)
                )
                """).update();
        jdbc.sql("""
                create table trade_imports(
                  id bigint primary key,user_id bigint,status varchar(32),confidence decimal(6,4),
                  fields_json varchar(2000),trades_json varchar(4000),warnings_json varchar(2000),
                  parser_version int,task_id varchar(64),trade_record_id bigint,
                  created_at timestamp,confirmed_at timestamp
                )
                """).update();
        jdbc.sql("""
                create table trade_records(
                  id bigint primary key auto_increment,user_id bigint,stock_id bigint,side varchar(8),
                  price decimal(18,4),quantity decimal(18,4),fee decimal(18,4),traded_at timestamp,
                  note varchar(1000)
                )
                """).update();
        jdbc.sql("""
                create table trade_import_records(
                  import_id bigint,trade_record_id bigint,ordinal_index int,
                  unique(import_id,ordinal_index)
                )
                """).update();
        jdbc.sql("insert into stocks values(1,'688825','长鑫科技','ACTIVE')").update();
        jdbc.sql("insert into trade_imports values(9,1,'NEEDS_CONFIRMATION',0.9,'{}','[]','[]',7," +
                "'task-partial-duplicate',null,current_timestamp,null)").update();
        jdbc.sql("""
                insert into trade_records(user_id,stock_id,side,price,quantity,fee,traded_at,note)
                values(1,1,'BUY',51.10,200,5.10,'2026-08-10 10:08:10','existing')
                """).update();
        long existingId = jdbc.sql("select id from trade_records").query(Long.class).single();
        TradeImportController controller = new TradeImportController(RestClient.create(), jdbc, mapper);
        var request = new TradeImportController.ConfirmBatchRequest(List.of(
                new TradeImportController.ConfirmRequest(
                        "688825", "长盘科技", "BUY", new BigDecimal("51.10"),
                        new BigDecimal("200"), new BigDecimal("5.10"),
                        LocalDateTime.parse("2026-08-10T10:08:10")),
                new TradeImportController.ConfirmRequest(
                        "688825", "长盘科技", "SELL", new BigDecimal("52.22"),
                        new BigDecimal("200"), new BigDecimal("10.32"),
                        LocalDateTime.parse("2026-08-10T09:49:19"))
        ));

        var result = controller.confirm(
                new UserPrincipal(1, "owner", Set.of("USER")), 9, request).data();

        assertThat(result.get("duplicateTradeCount")).isEqualTo(1);
        assertThat((List<?>) result.get("ids")).hasSize(2).first().isEqualTo(existingId);
        assertThat(jdbc.sql("select count(*) from trade_records").query(Integer.class).single()).isEqualTo(2);
        assertThat(jdbc.sql("select count(*) from trade_import_records").query(Integer.class).single()).isEqualTo(2);
        assertThat(controller.detail(new UserPrincipal(1, "owner", Set.of("USER")), 9).data().trades())
                .allSatisfy(trade -> assertThat(trade.path("name").asText()).isEqualTo("长鑫科技"));
    }
}
