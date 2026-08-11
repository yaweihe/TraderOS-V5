package com.traderos.trade;

import com.traderos.auth.UserPrincipal;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;

class TradingProfileControllerTest {
    @Test
    void buildsProfileFromCurrentUsersRecentTradesOnly() {
        JdbcDataSource dataSource = new JdbcDataSource();
        dataSource.setURL("jdbc:h2:mem:trading_profile;MODE=MySQL;DB_CLOSE_DELAY=-1");
        JdbcClient jdbc = JdbcClient.create(dataSource);
        jdbc.sql("create table stocks(id bigint primary key, symbol varchar(16), name varchar(64))").update();
        jdbc.sql("""
                create table trade_records(
                  id bigint primary key, user_id bigint, stock_id bigint, trade_plan_id bigint,
                  side varchar(8), price decimal(18,4), quantity decimal(18,4), fee decimal(18,4), traded_at timestamp
                )
                """).update();
        jdbc.sql("insert into stocks(id,symbol,name) values(1,'000001','平安银行'),(2,'002407','多氟多')").update();
        LocalDateTime now = LocalDateTime.now();
        insertTrade(jdbc, 1, 1, 1, 11L, "BUY", "10", "100", "5", now.minusDays(2));
        insertTrade(jdbc, 2, 1, 1, null, "SELL", "12", "100", "6", now.minusDays(1));
        insertTrade(jdbc, 3, 1, 2, 12L, "BUY", "20", "50", "3", now.minusHours(2));
        insertTrade(jdbc, 4, 2, 1, null, "BUY", "999", "999", "1", now.minusHours(1));
        insertTrade(jdbc, 5, 1, 1, null, "BUY", "8", "100", "1", now.minusDays(91));

        TradingProfileController.TradingProfile profile = new TradingProfileController(jdbc)
                .profile(new UserPrincipal(1, "tester", Set.of("USER"))).data();

        assertThat(profile.windowDays()).isEqualTo(90);
        assertThat(profile.overview().tradeCount()).isEqualTo(3);
        assertThat(profile.overview().activeDays()).isEqualTo(3);
        assertThat(profile.overview().buyAmount()).isEqualByComparingTo("2000.00");
        assertThat(profile.overview().sellAmount()).isEqualByComparingTo("1200.00");
        assertThat(profile.overview().totalFee()).isEqualByComparingTo("14");
        assertThat(profile.discipline().plannedTradeRate()).isEqualByComparingTo(new BigDecimal("0.6667"));
        assertThat(profile.discipline().level()).isEqualTo("NEEDS_ATTENTION");
        assertThat(profile.topSymbols()).extracting(TradingProfileController.SymbolProfile::symbol)
                .containsExactly("000001", "002407");
    }

    private static void insertTrade(JdbcClient jdbc, long id, long userId, long stockId, Long planId,
                                    String side, String price, String quantity, String fee, LocalDateTime tradedAt) {
        jdbc.sql("""
                        insert into trade_records(id,user_id,stock_id,trade_plan_id,side,price,quantity,fee,traded_at)
                        values(:id,:userId,:stockId,:planId,:side,:price,:quantity,:fee,:tradedAt)
                        """)
                .param("id", id).param("userId", userId).param("stockId", stockId).param("planId", planId)
                .param("side", side).param("price", new BigDecimal(price)).param("quantity", new BigDecimal(quantity))
                .param("fee", new BigDecimal(fee)).param("tradedAt", tradedAt).update();
    }
}
