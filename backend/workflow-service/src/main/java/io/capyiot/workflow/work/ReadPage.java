package io.capyiot.workflow.work;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import java.util.function.Function;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.*;

/** Predicates include complete resource visibility before COUNT and LIMIT. */
final class ReadPage {
  final MapSqlParameterSource params=new MapSqlParameterSource();
  final StringBuilder where=new StringBuilder(" WHERE 1=1");
  ReadPage eq(String column,String name,Object value){if(value!=null){where.append(" AND ").append(column).append("=:").append(name);params.addValue(name,value);}return this;}
  ReadPage range(String column,Instant from,Instant to){
    if(from!=null&&to!=null&&!from.isBefore(to))throw ApiProblem.invalid("时间范围无效");
    if(from!=null){where.append(" AND ").append(column).append(">=:from");params.addValue("from",Timestamp.from(from));}
    if(to!=null){where.append(" AND ").append(column).append("<:to");params.addValue("to",Timestamp.from(to));}return this;
  }
  Map<String,Object> fetch(JdbcTemplate db,String table,String columns,String order,int page,int size,Function<Map<String,Object>,Map<String,Object>> view){
    if(page<1||size<1||size>100)throw ApiProblem.invalid("分页范围无效");
    var jdbc=new NamedParameterJdbcTemplate(db);
    long total=jdbc.queryForObject("SELECT COUNT(*) FROM "+table+where,params,Long.class);
    params.addValue("limit",size).addValue("offset",(long)(page-1)*size);
    var rows=jdbc.queryForList("SELECT "+columns+" FROM "+table+where+" ORDER BY "+order+" LIMIT :limit OFFSET :offset",params).stream().map(view).toList();
    return Map.of("items",rows,"total",total,"page",page,"size",size);
  }
  static void park(AuthorizationContext actor,String permission,String park){if(park!=null&&actor.require(permission).stream().noneMatch(g->park.equals(g.parkId())))throw ApiProblem.forbidden();}
}

