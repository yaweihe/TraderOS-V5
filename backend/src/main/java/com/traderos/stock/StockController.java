package com.traderos.stock;

import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1")
public class StockController {
    private final JdbcClient jdbc;

    public StockController(JdbcClient jdbc) { this.jdbc = jdbc; }

    @GetMapping("/stocks")
    public ApiResponse<List<Stock>> search(@RequestParam(defaultValue = "") String keyword) {
        var rows = jdbc.sql("select id, market, symbol, name from stocks where status='ACTIVE' and " +
                        "(symbol like :keyword or name like :keyword) order by symbol limit 30")
                .param("keyword", "%" + keyword + "%").query(Stock.class).list();
        return ApiResponse.ok(rows);
    }

    @GetMapping("/watchlist")
    public ApiResponse<List<Stock>> watchlist(@AuthenticationPrincipal UserPrincipal user) {
        var rows = jdbc.sql("select s.id, s.market, s.symbol, s.name from stocks s " +
                        "join watchlist_items w on w.stock_id=s.id where w.user_id=:userId order by w.created_at")
                .param("userId", user.id()).query(Stock.class).list();
        return ApiResponse.ok(rows);
    }

    @PostMapping("/watchlist/{stockId}")
    public ApiResponse<Map<String, Boolean>> add(@AuthenticationPrincipal UserPrincipal user,
                                                  @PathVariable long stockId) {
        jdbc.sql("insert ignore into watchlist_items(user_id, stock_id) values (:userId, :stockId)")
                .param("userId", user.id()).param("stockId", stockId).update();
        return ApiResponse.ok(Map.of("added", true));
    }

    @DeleteMapping("/watchlist/{stockId}")
    public ApiResponse<Map<String, Boolean>> remove(@AuthenticationPrincipal UserPrincipal user,
                                                     @PathVariable long stockId) {
        jdbc.sql("delete from watchlist_items where user_id=:userId and stock_id=:stockId")
                .param("userId", user.id()).param("stockId", stockId).update();
        return ApiResponse.ok(Map.of("removed", true));
    }

    public record Stock(long id, String market, String symbol, String name) {}
}

