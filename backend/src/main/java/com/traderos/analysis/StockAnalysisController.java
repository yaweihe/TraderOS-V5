package com.traderos.analysis;

import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/v1/stocks")
/** 按标的查询当前用户的分析历史，不暴露其他用户结果。 */
public class StockAnalysisController {
    private final JdbcClient jdbc;

    public StockAnalysisController(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    @GetMapping("/{symbol}/analyses")
    public ApiResponse<List<AnalysisController.AnalysisSummary>> list(
            @AuthenticationPrincipal UserPrincipal user,
            @PathVariable String symbol,
            @RequestParam(defaultValue = "20") int limit) {
        int safeLimit = Math.min(100, Math.max(1, limit));
        return ApiResponse.ok(jdbc.sql("""
                        select a.id,s.symbol,s.name,a.decimal_score,a.rating,a.data_quality,a.status,a.created_at
                        from analysis_results a
                        join stocks s on s.id=a.stock_id
                        where a.user_id=:userId and s.symbol=:symbol
                        order by a.created_at desc limit :limit
                        """)
                .param("userId", user.id()).param("symbol", symbol).param("limit", safeLimit)
                .query(AnalysisController.AnalysisSummary.class).list());
    }
}
