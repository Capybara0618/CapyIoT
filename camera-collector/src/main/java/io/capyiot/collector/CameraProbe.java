package io.capyiot.collector;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.util.*;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;

final class CameraProbe {
  record Result(String access,String stream,String model,String firmware,String serial) {
    @Override public String toString(){return "ProbeResult[access="+access+",stream="+stream+"]";}
  }
  Result inspect(CameraConfig config,String password) {
    String model=null,firmware=null,serial=null;
    try {
      var uri=config.infoUri();
      HttpURLConnection response=request(uri,null);
      if(response.getResponseCode()==401) {
        String challenge=response.getHeaderField("www-authenticate");
        response.disconnect();
        response=request(uri,DigestAuth.authorization(challenge,"GET",uri.getRawPath(),config.username(),password));
      }
      try {
        int status=response.getResponseCode();
        if(status==401||status==403)return new Result("AUTH_FAILED","NOT_CHECKED",null,null,null);
        if(status!=200)return new Result("ERROR","NOT_CHECKED",null,null,null);
        byte[] data;
        try(var body=response.getInputStream()) {
          var buffer=new ByteArrayOutputStream();byte[] chunk=new byte[4096];int count;
          long deadline=System.nanoTime()+4_000_000_000L;
          while((count=body.read(chunk))!=-1) {
            if(buffer.size()+count>65536||System.nanoTime()>deadline)throw new IOException("DEVICE_RESPONSE_LIMIT");
            buffer.write(chunk,0,count);
          }
          data=buffer.toByteArray();
        }
        var factory=DocumentBuilderFactory.newInstance();factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl",true);
        factory.setFeature("http://xml.org/sax/features/external-general-entities",false);
        factory.setFeature("http://xml.org/sax/features/external-parameter-entities",false);
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD,"");factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA,"");
        var builder=factory.newDocumentBuilder();
        builder.setErrorHandler(new org.xml.sax.helpers.DefaultHandler());
        var xml=builder.parse(new ByteArrayInputStream(data));
        if(!"DeviceInfo".equals(xml.getDocumentElement().getLocalName()))throw new IOException("INVALID_DEVICE_INFO");
        model=field(xml,"model",100);firmware=field(xml,"firmwareVersion",100);serial=field(xml,"serialNumber",128);
        if(serial==null||!serial.equals(config.expectedSerial()))return new Result("ERROR","NOT_CHECKED",model,firmware,serial);
      } finally {response.disconnect();}
    }catch(SocketTimeoutException|ConnectException|NoRouteToHostException e){return new Result("UNREACHABLE","NOT_CHECKED",null,null,null);}
    catch(Exception e){if(e instanceof InterruptedException)Thread.currentThread().interrupt();return new Result("ERROR","NOT_CHECKED",null,null,null);}
    String stream;
    try { stream=new RtspProbe(config,password).receiveVideo(); }
    catch(SocketTimeoutException|ConnectException|NoRouteToHostException e){stream="UNAVAILABLE";}
    catch(Exception e){stream="ERROR";}
    return new Result("AVAILABLE",stream,model,firmware,serial);
  }
  private HttpURLConnection request(URI uri,String authorization)throws IOException {
    var connection=(HttpURLConnection)uri.toURL().openConnection(Proxy.NO_PROXY);
    connection.setConnectTimeout(2000);connection.setReadTimeout(2000);connection.setInstanceFollowRedirects(false);
    connection.setRequestProperty("Accept","application/xml");
    if(authorization!=null)connection.setRequestProperty("Authorization",authorization);
    return connection;
  }
  private static String field(org.w3c.dom.Document doc,String name,int max)throws IOException {
    var nodes=doc.getElementsByTagNameNS("*",name);if(nodes.getLength()!=1)return null;
    String value=nodes.item(0).getTextContent().trim();
    if(value.length()>max||value.chars().anyMatch(Character::isISOControl))throw new IOException("INVALID_DEVICE_INFO");
    return value;
  }
}
