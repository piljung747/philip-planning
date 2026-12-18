package harness.devdocs.capture;

import org.junit.jupiter.api.extension.AfterEachCallback;
import org.junit.jupiter.api.extension.BeforeEachCallback;
import org.junit.jupiter.api.extension.ExtensionContext;

import java.lang.annotation.Annotation;
import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 지금 도는 테스트 메서드와 그 결과, 그리고 테스트가 가짜로 바꾼 빈 타입을 기록한다 (스펙 0050).
 *
 * <p>JUnit 확장 자동 탐지로 붙는다(init script 가 {@code junit.jupiter.extensions.autodetection.enabled} 를 켠다).
 * 가짜 빈 목록은 응답이 실제 이웃 서비스·벤더가 아니라 Mock 이 만든 것인지 가르는 재료다.
 */
public class CaptureExtension implements BeforeEachCallback, AfterEachCallback {

    private static final Set<String> MOCK_ANNOTATIONS = Set.of("MockBean", "MockitoBean", "SpyBean", "MockitoSpyBean");

    @Override
    public void beforeEach(ExtensionContext ctx) {
        CaptureState.enter(ctx.getRequiredTestClass().getName(), ctx.getRequiredTestMethod().getName(),
                ctx.getDisplayName(), mockTypes(ctx.getRequiredTestClass()));
    }

    @Override
    public void afterEach(ExtensionContext ctx) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("kind", "test");
        row.put("testClass", ctx.getRequiredTestClass().getName());
        row.put("testMethod", ctx.getRequiredTestMethod().getName());
        row.put("display", ctx.getDisplayName());
        row.put("ok", ctx.getExecutionException().isEmpty());
        ctx.getExecutionException().ifPresent(e -> {
            String msg = CaptureState.scrub(e.getClass().getSimpleName() + ": " + e.getMessage());
            row.put("error", msg.length() > 300 ? msg.substring(0, 300) : msg);
        });
        row.put("mocks", CaptureState.mocks());
        CaptureState.write(row);
        CaptureState.leave();
    }

    private static List<String> mockTypes(Class<?> c) {
        List<String> out = new ArrayList<>();
        for (Class<?> k = c; k != null && k != Object.class; k = k.getSuperclass()) {
            for (Field f : k.getDeclaredFields()) {
                for (Annotation a : f.getAnnotations()) {
                    if (MOCK_ANNOTATIONS.contains(a.annotationType().getSimpleName())) {
                        out.add(f.getType().getSimpleName());
                    }
                }
            }
        }
        return out;
    }
}
