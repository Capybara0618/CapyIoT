package io.capyiot.device.video;

import io.capyiot.contract.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.ResponseEntity;

final class CachedReadResponse {
  private CachedReadResponse() {}
  static ResponseEntity<?> of(ScopedReadCache.Snapshot snapshot,HttpServletRequest req){
    return ResponseEntity.ok().header("Cache-Control","no-store")
      .header("X-CapyIoT-Generated-At",snapshot.generatedAt().toString())
      .header("X-CapyIoT-Valid-Until",snapshot.validUntil().toString())
      .header("X-CapyIoT-Stale",Boolean.toString(snapshot.stale()))
      .body(ApiResponse.ok(snapshot.data(),req.getRequestId()));
  }
}
