package io.capyiot.collector;

/** Transitions require repeated samples. Authentication/configuration errors stay explicit. */
final class EvidenceGate {
  private String candidate="",stable="VERIFYING";
  private int count;
  String accept(String value) {
    if(value.equals("AUTH_FAILED")||value.equals("ERROR")||value.equals("NOT_CHECKED")) {
      candidate="";count=0;stable="VERIFYING";return value;
    }
    count=value.equals(candidate)?count+1:1;candidate=value;
    int threshold=value.equals("AVAILABLE")?2:3;
    if(count>=threshold)stable=value;
    // Never keep presenting a successful old result while a contrary sample is being checked.
    return stable.equals(value)?stable:"VERIFYING";
  }
}
