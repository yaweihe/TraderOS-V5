package com.traderos.common;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;

/** 为每个 HTTP 请求建立安全的链路标识，并确保线程复用前清理上下文。 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RequestTraceFilter extends OncePerRequestFilter {
    public static final String HEADER = "X-Request-ID";
    public static final String TASK_HEADER = "X-Task-ID";
    private static final ThreadLocal<String> CURRENT = new ThreadLocal<>();
    private static final ThreadLocal<String> CURRENT_TASK = new ThreadLocal<>();

    public static String currentRequestId() {
        return CURRENT.get();
    }

    public static String currentTaskId() {
        return CURRENT_TASK.get();
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String requestId = safeRequestId(request.getHeader(HEADER));
        String taskId = safeTaskId(request.getHeader(TASK_HEADER));
        CURRENT.set(requestId);
        CURRENT_TASK.set(taskId);
        MDC.put("requestId", requestId);
        MDC.put("taskId", taskId);
        response.setHeader(HEADER, requestId);
        response.setHeader(TASK_HEADER, taskId);
        try {
            chain.doFilter(request, response);
        } finally {
            CURRENT.remove();
            CURRENT_TASK.remove();
            MDC.remove("requestId");
            MDC.remove("taskId");
        }
    }

    /** 只接受短 ASCII 标识，防止控制字符或超长内容进入响应头与日志。 */
    private static String safeRequestId(String candidate) {
        if (candidate != null && candidate.matches("[A-Za-z0-9._:-]{8,64}")) return candidate;
        return UUID.randomUUID().toString();
    }

    private static String safeTaskId(String candidate) {
        if (candidate != null && candidate.matches("[A-Za-z0-9._:-]{8,64}")) return candidate;
        return "task-" + UUID.randomUUID();
    }
}
