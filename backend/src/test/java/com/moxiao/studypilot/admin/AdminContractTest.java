package com.moxiao.studypilot.admin;

import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

@Target(ElementType.TYPE)
@Retention(RetentionPolicy.RUNTIME)
@SpringBootTest(properties = {
        "studypilot.admin.default-password=adm01-fixture-password",
        "spring.datasource.url=jdbc:h2:mem:admin-contract-${random.uuid};MODE=MySQL;DB_CLOSE_DELAY=-1",
        "spring.jpa.hibernate.ddl-auto=none",
        "studypilot.admin-resource.storage-root=target/admin-contract-resources"
})
@AutoConfigureMockMvc
@Import(AdminMigrationFixture.class)
@interface AdminContractTest {}
