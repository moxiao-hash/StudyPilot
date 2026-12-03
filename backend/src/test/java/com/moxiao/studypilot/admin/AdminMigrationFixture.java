package com.moxiao.studypilot.admin;

import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.Resource;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.jdbc.datasource.init.DataSourceInitializer;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

import javax.sql.DataSource;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Comparator;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

@TestConfiguration(proxyBeanMethods = false)
class AdminMigrationFixture {
    private static final Pattern LEGACY_MULTI_ADD = Pattern.compile(
            "(?is)(ALTER TABLE\\s+\\w+)(\\s+ADD COLUMN\\b[^;]*);");

    private static final Pattern LEGACY_MODIFY = Pattern.compile("(?is)ALTER TABLE\\s+(\\w+)\\s+(MODIFY\\b[^;]*);");
    private static final Pattern COLUMN_NAME = Pattern.compile("(?i)MODIFY\\s+(?:COLUMN\\s+)?(\\w+)\\s+[\\w()0-9]+\\s+(NOT NULL|NULL)");

    @Bean
    DataSourceInitializer adminMigrationInitializer(DataSource dataSource) throws IOException {
        Resource[] migrations = new PathMatchingResourcePatternResolver().getResources("classpath:db/migration/V*__*.sql");
        Arrays.sort(migrations, Comparator.comparingInt(AdminMigrationFixture::version));
        ResourceDatabasePopulator populator = new ResourceDatabasePopulator();
        for (Resource migration : migrations) {
            if (version(migration) >= 49) {
                populator.addScript(migration);
            } else {
                // H2 cannot parse comma-separated ADD COLUMN clauses in historical MySQL migrations.
                String sql = migration.getContentAsString(StandardCharsets.UTF_8);
                String compatible = legacyDdlForH2(sql);
                populator.addScript(new ByteArrayResource(compatible.getBytes(StandardCharsets.UTF_8), migration.getFilename()));
            }
        }
        DataSourceInitializer initializer = new DataSourceInitializer();
        initializer.setDataSource(dataSource);
        initializer.setDatabasePopulator(populator);
        return initializer;
    }

    private static String legacyDdlForH2(String sql) {
        String singleAdds = LEGACY_MULTI_ADD.matcher(sql).replaceAll(match ->
                Matcher.quoteReplacement(match.group(1)
                        + match.group(2).replaceAll("(?i),\\s*(?=ADD COLUMN\\b)", ";\n" + match.group(1) + " ") + ";"));
        return LEGACY_MODIFY.matcher(singleAdds).replaceAll(match -> Matcher.quoteReplacement(
                COLUMN_NAME.matcher(match.group(2)).results()
                        .map(column -> "ALTER TABLE " + match.group(1) + " ALTER COLUMN " + column.group(1)
                                + (column.group(2).equalsIgnoreCase("NULL") ? " DROP NOT NULL;" : " SET NOT NULL;"))
                        .collect(java.util.stream.Collectors.joining("\n"))))
                .replaceAll("(?i)DROP CHECK", "DROP CONSTRAINT")
                .replaceAll("(?is)UPDATE task_changes tc\\s+JOIN .*?WHERE tc.from_scheduled_date IS NULL;", """
                        UPDATE task_changes tc SET
                            from_scheduled_date = (SELECT scheduled_date FROM learning_tasks WHERE id = tc.task_id),
                            to_scheduled_date = (SELECT scheduled_date FROM learning_tasks WHERE id = tc.task_id)
                        WHERE tc.from_scheduled_date IS NULL;
                        """);
    }

    private static int version(Resource migration) {
        String filename = migration.getFilename();
        return Integer.parseInt(filename.substring(1, filename.indexOf("__")));
    }
}
