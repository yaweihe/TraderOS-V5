package com.traderos.trade;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.traderos.auth.UserPrincipal;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class TradeImportControllerTest {
    private final ObjectMapper mapper = new ObjectMapper();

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
}
