package com.moxiao.studypilot.roadmap.application;

import com.moxiao.studypilot.roadmap.config.RoadmapCatalogConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoMoreInteractions;

class CatalogStartupOrderTest {

    @Test
    void springDiscoversAndRunsRoadmapCatalogRunner() {
        RoadmapCatalogImporter roadmapImporter = mock(RoadmapCatalogImporter.class);
        new ApplicationContextRunner()
                .withBean(RoadmapCatalogImporter.class, () -> roadmapImporter)
                .withUserConfiguration(RoadmapCatalogConfiguration.class)
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBeansOfType(ApplicationRunner.class))
                            .containsOnlyKeys("roadmapCatalogRunner");
                    context.getBean("roadmapCatalogRunner", ApplicationRunner.class).run(null);
                    verify(roadmapImporter).importCatalog();
                    verifyNoMoreInteractions(roadmapImporter);
                });
    }
}
