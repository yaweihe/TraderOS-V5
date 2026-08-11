package com.traderos.trade;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.traderos.auth.UserPrincipal;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class TradeRecordIntegrityControllerTest {
    private JdbcClient jdbc;
    private TradeRecordIntegrityController controller;
    private final UserPrincipal owner = new UserPrincipal(1, "owner", Set.of("USER"));

    @BeforeEach
    void setUp() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:record-integrity-" + System.nanoTime() + ";MODE=MySQL;DB_CLOSE_DELAY=-1");
        jdbc = JdbcClient.create(dataSource);
        jdbc.sql("create table stocks(id bigint primary key,symbol varchar(16),name varchar(64))").update();
        jdbc.sql("""
                create table trade_records(
                  id bigint primary key,user_id bigint,stock_id bigint,trade_plan_id bigint,side varchar(8),
                  price decimal(18,4),quantity decimal(18,4),fee decimal(18,4),traded_at timestamp,note varchar(1000),
                  idempotency_key varchar(64),request_hash varchar(64),created_at timestamp
                )
                """).update();
        jdbc.sql("create table trade_import_records(import_id bigint,trade_record_id bigint,ordinal_index int)").update();
        jdbc.sql("create table trade_imports(id bigint primary key,trade_record_id bigint)").update();
        jdbc.sql("create table trade_attachments(id bigint primary key,trade_record_id bigint)").update();
        jdbc.sql("""
                create table trade_record_repair_audits(
                  id bigint primary key auto_increment,user_id bigint,canonical_record_id bigint,
                  removed_record_id bigint,snapshot_json varchar(8000),created_at timestamp default current_timestamp
                )
                """).update();
        jdbc.sql("insert into stocks values(1,'300759','康龙化成')").update();
        ObjectMapper mapper = new ObjectMapper().findAndRegisterModules()
                .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);
        controller = new TradeRecordIntegrityController(jdbc, mapper);
    }

    @Test
    void listsOnlyExactDuplicatesForCurrentUser() {
        insertRecord(10, 1, "5.09", "截图 OCR 人工确认");
        insertRecord(11, 1, "5.0900", "截图 OCR 人工确认");
        insertRecord(12, 1, "5.10", "截图 OCR 人工确认");
        insertRecord(13, 2, "5.09", "截图 OCR 人工确认");

        var groups = controller.duplicates(owner).data();

        assertThat(groups).singleElement().satisfies(group -> {
            assertThat(group.canonicalId()).isEqualTo(10);
            assertThat(group.duplicateIds()).containsExactly(11L);
            assertThat(group.recordCount()).isEqualTo(2);
        });
    }

    @Test
    void mergeRewiresEvidenceAndStoresAuditSnapshot() {
        insertRecord(20, 1, "5.09", "截图 OCR 人工确认");
        insertRecord(21, 1, "5.0900", "截图 OCR 人工确认");
        jdbc.sql("insert into trade_import_records values(7,21,1)").update();
        jdbc.sql("insert into trade_imports values(7,21)").update();
        jdbc.sql("insert into trade_attachments values(8,21)").update();

        var result = controller.merge(owner,
                new TradeRecordIntegrityController.MergeRequest(20, List.of(21L))).data();

        assertThat(result.mergedCount()).isEqualTo(1);
        assertThat(jdbc.sql("select count(*) from trade_records where id=21").query(Integer.class).single()).isZero();
        assertThat(jdbc.sql("select trade_record_id from trade_import_records where import_id=7")
                .query(Long.class).single()).isEqualTo(20);
        assertThat(jdbc.sql("select trade_record_id from trade_imports where id=7")
                .query(Long.class).single()).isEqualTo(20);
        assertThat(jdbc.sql("select trade_record_id from trade_attachments where id=8")
                .query(Long.class).single()).isEqualTo(20);
        String snapshot = jdbc.sql("select snapshot_json from trade_record_repair_audits where removed_record_id=21")
                .query(String.class).single();
        assertThat(snapshot).contains("tradeImportRecords", "attachmentIds", "21");
    }

    @Test
    void mergeRejectsNearDuplicateAndOtherUsersRecord() {
        insertRecord(30, 1, "5.09", "first");
        insertRecord(31, 1, "5.10", "first");
        insertRecord(32, 2, "5.09", "first");

        assertThatThrownBy(() -> controller.merge(owner,
                new TradeRecordIntegrityController.MergeRequest(30, List.of(31L))))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("422");
        assertThatThrownBy(() -> controller.merge(owner,
                new TradeRecordIntegrityController.MergeRequest(30, List.of(32L))))
                .isInstanceOf(ResponseStatusException.class).hasMessageContaining("404");
    }

    private void insertRecord(long id, long userId, String fee, String note) {
        jdbc.sql("""
                insert into trade_records values(
                  :id,:userId,1,null,'BUY',45.28,200,:fee,'2026-08-07 15:00:00',:note,null,null,current_timestamp
                )
                """).param("id", id).param("userId", userId).param("fee", fee).param("note", note).update();
    }
}
