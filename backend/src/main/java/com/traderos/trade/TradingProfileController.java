package com.traderos.trade;

import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDateTime;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/trading-profile")
/** 基于当前用户近 90 日结构化成交生成描述性交易画像，不作收益预测。 */
public class TradingProfileController {
    private static final int WINDOW_DAYS = 90;
    private final JdbcClient jdbc;

    public TradingProfileController(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    @GetMapping
    public ApiResponse<TradingProfile> profile(@AuthenticationPrincipal UserPrincipal user) {
        LocalDateTime calculatedAt = LocalDateTime.now();
        LocalDateTime windowStart = calculatedAt.minusDays(WINDOW_DAYS);
        List<TradeFact> trades = jdbc.sql("""
                        select s.symbol,s.name,r.side,r.price,r.quantity,r.fee,r.traded_at,
                               case when r.trade_plan_id is null then false else true end planned
                        from trade_records r join stocks s on s.id=r.stock_id
                        where r.user_id=:userId and r.traded_at>=:windowStart
                        order by r.traded_at
                        """).param("userId", user.id()).param("windowStart", windowStart)
                .query(TradeFact.class).list();

        BigDecimal buyAmount = amount(trades, "BUY");
        BigDecimal sellAmount = amount(trades, "SELL");
        BigDecimal totalFee = trades.stream().map(TradeFact::fee).reduce(BigDecimal.ZERO, BigDecimal::add);
        long plannedCount = trades.stream().filter(TradeFact::planned).count();
        long activeDays = trades.stream().map(row -> row.tradedAt().toLocalDate()).distinct().count();
        BigDecimal plannedRate = ratio(plannedCount, trades.size());
        BigDecimal averageAmount = trades.isEmpty() ? BigDecimal.ZERO
                : buyAmount.add(sellAmount).divide(BigDecimal.valueOf(trades.size()), 2, RoundingMode.HALF_UP);

        Overview overview = new Overview(trades.size(), activeDays,
                trades.stream().filter(row -> "BUY".equals(row.side())).count(),
                trades.stream().filter(row -> "SELL".equals(row.side())).count(),
                buyAmount, sellAmount, totalFee, averageAmount);
        Discipline discipline = new Discipline(plannedCount, trades.size() - plannedCount, plannedRate,
                plannedRate.compareTo(new BigDecimal("0.8")) >= 0 ? "GOOD"
                        : plannedRate.compareTo(new BigDecimal("0.5")) >= 0 ? "NEEDS_ATTENTION" : "WEAK");
        return ApiResponse.ok(new TradingProfile(windowStart, calculatedAt, WINDOW_DAYS, overview,
                discipline, topSymbols(trades), activityLabel(trades.size()),
                "画像仅描述已记录成交；缺失或未导入的交易会影响结果，不构成投资建议。"));
    }

    private static BigDecimal amount(List<TradeFact> trades, String side) {
        return trades.stream().filter(row -> side.equals(row.side()))
                .map(row -> row.price().multiply(row.quantity()).abs())
                .reduce(BigDecimal.ZERO, BigDecimal::add).setScale(2, RoundingMode.HALF_UP);
    }

    private static BigDecimal ratio(long numerator, long denominator) {
        return denominator == 0 ? BigDecimal.ZERO
                : BigDecimal.valueOf(numerator).divide(BigDecimal.valueOf(denominator), 4, RoundingMode.HALF_UP);
    }

    private static List<SymbolProfile> topSymbols(List<TradeFact> trades) {
        Map<String, SymbolAccumulator> grouped = new LinkedHashMap<>();
        for (TradeFact trade : trades) {
            SymbolAccumulator value = grouped.computeIfAbsent(trade.symbol(), ignored ->
                    new SymbolAccumulator(trade.symbol(), trade.name()));
            value.tradeCount++;
            value.turnover = value.turnover.add(trade.price().multiply(trade.quantity()).abs());
        }
        return grouped.values().stream()
                .sorted(Comparator.comparing((SymbolAccumulator item) -> item.turnover).reversed())
                .limit(5)
                .map(item -> new SymbolProfile(item.symbol, item.name, item.tradeCount,
                        item.turnover.setScale(2, RoundingMode.HALF_UP)))
                .toList();
    }

    private static String activityLabel(int tradeCount) {
        return tradeCount > 30 ? "HIGH" : tradeCount > 10 ? "MODERATE" : "LOW";
    }

    private static final class SymbolAccumulator {
        private final String symbol;
        private final String name;
        private int tradeCount;
        private BigDecimal turnover = BigDecimal.ZERO;

        private SymbolAccumulator(String symbol, String name) {
            this.symbol = symbol;
            this.name = name;
        }
    }

    record TradeFact(String symbol, String name, String side, BigDecimal price, BigDecimal quantity,
                     BigDecimal fee, LocalDateTime tradedAt, boolean planned) {}
    public record Overview(int tradeCount, long activeDays, long buyCount, long sellCount,
                           BigDecimal buyAmount, BigDecimal sellAmount, BigDecimal totalFee,
                           BigDecimal averageTradeAmount) {}
    public record Discipline(long plannedTradeCount, long unplannedTradeCount,
                             BigDecimal plannedTradeRate, String level) {}
    public record SymbolProfile(String symbol, String name, int tradeCount, BigDecimal turnover) {}
    public record TradingProfile(LocalDateTime windowStart, LocalDateTime calculatedAt, int windowDays,
                                 Overview overview, Discipline discipline, List<SymbolProfile> topSymbols,
                                 String activityLevel, String disclaimer) {}
}
