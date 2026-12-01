package io.capyiot.platform;

import static org.junit.jupiter.api.Assertions.*;

import java.util.*;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.testcontainers.containers.MySQLContainer;
import org.testcontainers.junit.jupiter.*;

@Testcontainers
class ThreeRoleMigrationTest {
  @Container static final MySQLContainer<?> MYSQL = new MySQLContainer<>("mysql:8.4.11");

  @Test
  void migrationPreservesScopeAndHistoryWithoutPromotingLegacyAcceptors() {
    var ds =
        new DriverManagerDataSource(MYSQL.getJdbcUrl(), MYSQL.getUsername(), MYSQL.getPassword());
    Flyway.configure()
        .dataSource(ds)
        .locations("classpath:db/platform")
        .target("4")
        .load()
        .migrate();
    var db = new JdbcTemplate(ds);
    for (String id : List.of("operator", "acceptor", "mixed"))
      db.update("INSERT INTO app_user(user_id,login_name,display_name) VALUES(?,?,?)", id, id, id);
    db.update(
        "INSERT INTO"
            + " user_access_grant(grant_id,user_id,role_code,scope_type,park_id,scope_key_hash,granted_by)"
            + " VALUES('op','operator','OPS_OPERATOR','AREA_SUBTREE','PARK-A',?,'test')",
        "a".repeat(64));
    db.update("INSERT INTO user_access_grant_area VALUES('op','AREA-A')");
    db.update(
        "INSERT INTO"
            + " user_access_grant(grant_id,user_id,role_code,scope_type,park_id,assignment_relation,scope_key_hash,granted_by)"
            + " VALUES('ac','acceptor','ACCEPTANCE_STAFF','ASSIGNED_TO_ME','PARK-A','ACCEPTOR',?,'test')",
        "b".repeat(64));
    for (String role : List.of("OPS_OPERATOR", "OPS_SUPERVISOR"))
      db.update(
          "INSERT INTO"
              + " user_access_grant(grant_id,user_id,role_code,scope_type,park_id,scope_key_hash,granted_by)"
              + " VALUES(?,'mixed',?,'PARK','PARK-A',?,'test')",
          role,
          role,
          "c".repeat(64));
    db.update(
        "INSERT INTO login_session(session_id,user_id,expires_at,jti)"
            + " VALUES('s','operator',TIMESTAMPADD(HOUR,1,CURRENT_TIMESTAMP),'j')");
    Flyway.configure().dataSource(ds).locations("classpath:db/platform").load().migrate();
    assertEquals(
        0,
        db.queryForObject(
            "SELECT COUNT(*) FROM user_access_grant WHERE status='ACTIVE' AND role_code IN"
                + " ('OPS_OPERATOR','ACCEPTANCE_STAFF')",
            Integer.class));
    assertEquals(
        0,
        db.queryForObject(
            "SELECT COUNT(*) FROM user_access_grant WHERE user_id='acceptor' AND"
                + " role_code='OPS_SUPERVISOR'",
            Integer.class));
    assertEquals(
        "AREA-A",
        db.queryForObject(
            "SELECT a.root_area_id FROM user_access_grant_area a JOIN user_access_grant g ON"
                + " g.grant_id=a.grant_id WHERE g.user_id='operator' AND g.status='ACTIVE'",
            String.class));
    assertEquals(
        1,
        db.queryForObject(
            "SELECT COUNT(*) FROM user_access_grant WHERE user_id='mixed' AND status='ACTIVE'",
            Integer.class));
    assertEquals(
        3,
        db.queryForObject(
            "SELECT COUNT(*) FROM user_access_grant WHERE status='REVOKED'", Integer.class));
    assertEquals(
        "REVOKED",
        db.queryForObject("SELECT status FROM login_session WHERE session_id='s'", String.class));
    assertEquals(
        2,
        db.queryForObject(
            "SELECT authorization_version FROM app_user WHERE user_id='operator'", Integer.class));
    assertEquals(
        3,
        db.queryForObject(
            "SELECT COUNT(*) FROM audit_record WHERE source='MIGRATION'", Integer.class));
  }
}
