package com.traderos.common;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;

class RequestTraceFilterTest {
    private final RequestTraceFilter filter = new RequestTraceFilter();

    @Test
    void acceptedRequestIdIsReturnedInHeaderAndBodyThenCleared() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.addHeader(RequestTraceFilter.HEADER, "trade-request-123");
        request.addHeader(RequestTraceFilter.TASK_HEADER, "ocr-task-123456");
        MockHttpServletResponse response = new MockHttpServletResponse();
        AtomicReference<ApiResponse<String>> body = new AtomicReference<>();

        filter.doFilter(request, response, (ignoredRequest, ignoredResponse) -> body.set(ApiResponse.ok("done")));

        assertThat(response.getHeader(RequestTraceFilter.HEADER)).isEqualTo("trade-request-123");
        assertThat(response.getHeader(RequestTraceFilter.TASK_HEADER)).isEqualTo("ocr-task-123456");
        assertThat(body.get().requestId()).isEqualTo("trade-request-123");
        assertThat(RequestTraceFilter.currentRequestId()).isNull();
        assertThat(RequestTraceFilter.currentTaskId()).isNull();
    }

    @Test
    void unsafeRequestIdIsReplaced() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.addHeader(RequestTraceFilter.HEADER, "bad\nvalue");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, (ignoredRequest, ignoredResponse) -> {});

        assertThat(response.getHeader(RequestTraceFilter.HEADER)).matches("[0-9a-f-]{36}");
        assertThat(response.getHeader(RequestTraceFilter.TASK_HEADER)).matches("task-[0-9a-f-]{36}");
    }
}
